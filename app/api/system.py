"""(Handles health, stats, and admin actions)"""

# Copyright (C) 2026 Sebastian Ryszard Kruk (dev@kruk.me)
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU Affero General Public License as published
# by the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU Affero General Public License for more details.
#
# You should have received a copy of the GNU Affero General Public License
# along with this program.  If not, see <https://www.gnu.org/licenses/>
#
import hmac
import json
import logging
import os
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

from flask import Response, current_app, g, jsonify, make_response, request, send_from_directory, stream_with_context
from sqlalchemy.exc import DBAPIError, SQLAlchemyError

from app.api.core import api_bp, invalid_json_payload_response, parse_optional_positive_int
from app.api.decorators import admin_required, optional_auth, require_auth
from app.api.filters import parse_csv_param
from app.config import Config
from app.core.data_manager import DataManager
from app.core.item_access import _is_admin
from app.core.limiter import limiter
from app.core.shacl_service import validate_rdf_string
from app.db.models import Item, Manifestation, User, Work, db
from app.utils.covers import COVERS_DIR, GALLERY_DIR

logger = logging.getLogger(__name__)


@api_bp.route("/static/covers/<path:filename>", methods=["GET", "HEAD"])
@limiter.exempt
def serve_cover(filename: str):
    """Serve a cover image from the covers directory."""
    response = make_response(send_from_directory(COVERS_DIR, filename))

    wants_provenance = request.args.get("include") == "provenance" or request.headers.get("X-Include-Provenance", "").strip() in (
        "1",
        "true",
        "yes",
    )
    if wants_provenance:
        from sqlalchemy import or_

        isbn_prefix = filename.split("_")[0].split(".")[0]

        m = (
            db.session.query(Manifestation.id, Manifestation.meta)
            .filter(
                or_(
                    Manifestation.cover_url == filename,
                    Manifestation.cover_url == f"/static/covers/{filename}",
                    Manifestation.cover_url == f"{Config.COVERS_BASE_URL}/{filename}",
                    Manifestation.isbn13 == isbn_prefix,
                )
            )
            .first()
        )

        if m:
            response.headers["X-Manifestation-ID"] = str(m.id)
            if m.meta and "cover_source" in m.meta:
                response.headers["X-Image-Source"] = str(m.meta["cover_source"])

        response.headers["Access-Control-Expose-Headers"] = "X-Manifestation-ID, X-Image-Source"

    return response


@api_bp.route("/static/gallery/<path:filename>", methods=["GET"])
@limiter.exempt
def serve_gallery_image(filename: str):
    """Serve a gallery image from the gallery directory."""
    if os.path.basename(filename).startswith("feedback-"):
        return jsonify({"success": False, "error": "Not found"}), 404
    return send_from_directory(GALLERY_DIR, filename)


def _wants_drift_check() -> bool:
    """Return True when the request asks for the privileged column/meta drift check."""
    return request.args.get("check_drift", "false").lower() in ("1", "true", "yes")


def _is_plain_health_probe() -> bool:
    """Exempt plain container liveness probes from rate limiting."""
    return not _wants_drift_check()


@api_bp.route("/health", methods=["GET"])
@limiter.limit("30 per minute", exempt_when=_is_plain_health_probe)
def health_check():
    """Health check endpoint.

    Returns basic service health information.
    Optionally checks for column/meta data drift when ``?check_drift=1``.

    The drift check is an expensive analytical query and MUST be protected
    by a valid ``X-Deploy-Token`` header to prevent unauthenticated DoS.
    """
    check_drift = _wants_drift_check()
    drift_info = None
    status = "ok"
    status_code = 200

    if check_drift:
        # SECURITY: Prevent unauthenticated DoS via health endpoint
        deploy_token = request.headers.get("X-Deploy-Token")
        expected_token = current_app.config.get("DEPLOY_TOKEN") or os.environ.get("DEPLOY_TOKEN")

        token_valid = False
        if isinstance(deploy_token, str) and isinstance(expected_token, str) and deploy_token and expected_token:
            try:
                token_valid = hmac.compare_digest(deploy_token.encode("utf-8"), expected_token.encode("utf-8"))
            except UnicodeEncodeError:
                logger.warning("Deploy token comparison failed due to invalid UTF-8 encoding")
                token_valid = False

        if not token_valid:
            return jsonify({"error": "Unauthorized to perform drift check", "code": 401}), 401

        drift_info = DataManager.verify_column_meta_drift()
        if drift_info.get("total_drift", 0) > 0:
            status = "degraded"
            status_code = 500

    payload = {
        "status": status,
        "service": "iqoqo-api",
        "version": Config.VERSION,
        "api_version": "v1",
    }
    if drift_info is not None:
        payload["drift"] = drift_info

    return jsonify(payload), status_code


@api_bp.route("/config", methods=["GET"])
def get_config():
    """Return public application configuration for the frontend (non-sensitive)."""
    from app.core.config_service import is_federation_head_mode
    from app.db.models import InstanceSettings

    def is_true(v):
        if isinstance(v, bool):
            return v
        return str(v or "").lower() == "true"

    return jsonify(
        {
            "success": True,
            "data": {
                "federation_enabled": Config.FEDERATION_ENABLED,
                "federation_head_mode": is_federation_head_mode(),
                "version": Config.VERSION,
                "maintenance_mode": is_true(InstanceSettings.get_value("MAINTENANCE_MODE", False)),
            },
            "error": None,
        }
    )


@api_bp.route("/system/status", methods=["GET"])
@require_auth
def get_system_status():
    """Return system health and integration status (e.g., Allegro, Twitch/IGDB, BGG, Discogs, TMDB, etc.)."""
    from app.db.models import InstanceSettings
    from app.utils.allegro import get_allegro_token_status
    from app.utils.discogs import get_discogs_status
    from app.utils.igdb import get_igdb_token_status
    from app.utils.vision import get_llm_vision_status

    probe_remote = request.args.get("probe", "false").lower() in ("1", "true", "yes")
    if probe_remote:
        user = db.session.get(User, g.user_id) if getattr(g, "user_id", None) else None
        is_admin = any(role.name == "admin" for role in getattr(user, "roles", [])) if user else False
        if not is_admin:
            probe_remote = False

    allegro_status = get_allegro_token_status(probe_remote=probe_remote)
    igdb_status = get_igdb_token_status(probe_remote=probe_remote)

    configured_keys = set(InstanceSettings.get_configured_keys())

    # BGG status
    bgg_db = "BGG_API_TOKEN" in configured_keys
    bgg_env = bool(os.getenv("BGG_API_TOKEN"))
    bgg_source = "db" if bgg_db else ("env" if bgg_env else "missing")
    bgg_configured = bgg_db or bgg_env
    bgg_status = {
        "configured": bgg_configured,
        "source": bgg_source,
        "status": "CONFIGURED_VALID" if bgg_configured else "DISABLED",
    }

    # Discogs status
    discogs_status = get_discogs_status()

    # TMDB status
    tmdb_key_db = "TMDB_API_KEY" in configured_keys
    tmdb_token_db = "TMDB_API_READ_ACCESS_TOKEN" in configured_keys
    tmdb_key_env = bool(os.getenv("TMDB_API_KEY"))
    tmdb_token_env = bool(os.getenv("TMDB_API_READ_ACCESS_TOKEN"))
    tmdb_source = "db" if (tmdb_key_db or tmdb_token_db) else ("env" if (tmdb_key_env or tmdb_token_env) else "missing")
    tmdb_configured = tmdb_key_db or tmdb_token_db or tmdb_key_env or tmdb_token_env
    tmdb_auth_mode = "bearer" if (tmdb_token_db or tmdb_token_env) else ("api_key" if (tmdb_key_db or tmdb_key_env) else "none")
    tmdb_status = {
        "configured": tmdb_configured,
        "source": tmdb_source,
        "auth_mode": tmdb_auth_mode,
        "status": "CONFIGURED_VALID" if tmdb_configured else "DISABLED",
    }

    # Google Books status
    gb_db = "GOOGLE_BOOKS_API_KEY" in configured_keys
    gb_env = bool(os.getenv("GOOGLE_BOOKS_API_KEY"))
    gb_source = "db" if gb_db else ("env" if gb_env else "missing")
    gb_configured = gb_db or gb_env
    google_books_status = {
        "configured": gb_configured,
        "source": gb_source,
        "status": "CONFIGURED_VALID" if gb_configured else "DISABLED",
    }

    # UPC status
    upc_org_db = "UPC_DATABASE_ORG_KEY" in configured_keys
    upc_item_db = "UPC_ITEM_DB_KEY" in configured_keys
    upc_org_env = bool(os.getenv("UPC_DATABASE_ORG_KEY"))
    upc_item_env = bool(os.getenv("UPC_ITEM_DB_KEY"))
    upc_source = "db" if (upc_org_db or upc_item_db) else ("env" if (upc_org_env or upc_item_env) else "missing")
    upc_configured = upc_org_db or upc_item_db or upc_org_env or upc_item_env
    upc_status = {
        "configured": upc_configured,
        "source": upc_source,
        "upcdatabase_org": upc_org_db or upc_org_env,
        "upcitemdb": upc_item_db or upc_item_env,
        "status": "CONFIGURED_VALID" if upc_configured else "DISABLED",
    }

    # Rebrickable status
    reb_db = "REBRICKABLE_API_KEY" in configured_keys
    reb_env = bool(os.getenv("REBRICKABLE_API_KEY"))
    reb_source = "db" if reb_db else ("env" if reb_env else "missing")
    reb_configured = reb_db or reb_env
    rebrickable_status = {
        "configured": reb_configured,
        "source": reb_source,
        "status": "CONFIGURED_VALID" if reb_configured else "DISABLED",
    }

    llm_vision_status = get_llm_vision_status(probe_ollama=probe_remote)

    payload = {
        "status": "ok",
        "version": Config.VERSION,
        "allegro_token_active": allegro_status.get("allegro_token_active", False),
        "allegro": allegro_status,
        "igdb": igdb_status,
        "twitch_igdb_status": igdb_status.get("status"),
        "bgg": bgg_status,
        "discogs": discogs_status,
        "tmdb": tmdb_status,
        "google_books": google_books_status,
        "upc": upc_status,
        "rebrickable": rebrickable_status,
        "llm_vision": llm_vision_status,
    }
    return jsonify({"success": True, "data": payload, "error": None}), 200


@api_bp.route("/stats", methods=["GET"])
@require_auth
def get_dashboard_stats():
    """Return aggregate counts for the caller's dashboard.

    ``scope=global`` aggregates public catalog totals (plus caller's own items) for standard users
    and full instance totals for admins; ``scope=friends`` returns counts across caller's friends;
    otherwise the counts are the caller's own."""
    scope = request.args.get("scope", "personal")
    caller_id = getattr(g, "user_id", None)
    owner_id = caller_id if scope != "global" else None
    caller_user = db.session.get(User, caller_id) if caller_id else None
    stats = DataManager.get_stats(
        owner_id=owner_id,
        scope=scope,
        viewer_id=caller_id,
        include_private_global=_is_admin(caller_user),
    )
    return jsonify({"success": True, "data": stats, "error": None})


@api_bp.route("/stats/facets", methods=["GET"])
@optional_auth
@limiter.limit("60 per minute")
def get_faceted_stats():
    """Return cross-filtered per-facet counts for the faceted navigation sidebar.

    Accepts the same filter query params as /api/items to narrow counts.
    When ``scope=user``, counts are filtered to the authenticated user's items.
    When ``scope=global``, counts reflect all entities in the catalog
    (unauthenticated users see public catalog-level counts).

    The ``view`` param controls the FRBR level at which counts are aggregated:
    ``items``, ``manifestations``, ``expressions``, or ``works``.

    Caching lives in :meth:`DataManager.get_faceted_stats`, which owns the
    normalized, user-scoped cache key and the invalidation hooks.  Caching at
    the view layer instead would key on raw query strings and could not be
    invalidated when an item is created, deleted or transferred.
    """
    scope_param = request.args.get("scope", "user").strip().lower()
    friend_ids_list = None
    household_ids_list = None
    if scope_param in ("all", "global"):
        resolved_scope = "all"
        owner_id = None
    elif scope_param == "friends":
        resolved_scope = "friends"
        owner_id = getattr(g, "user_id", None)
        owner_username = (request.args.get("owner_username") or "").strip() or None
        if owner_username:
            from app.core.friend_service import resolve_scoped_friend_ids

            friend_ids_list, friend_err, friend_status = resolve_scoped_friend_ids(owner_id, owner_username)
            if friend_err:
                return jsonify({"error": friend_err, "code": friend_status}), friend_status
    elif scope_param == "household":
        resolved_scope = "household"
        owner_id = getattr(g, "user_id", None)
        household_id_param, valid_hh = parse_optional_positive_int(request.args.get("household_id"))
        if not valid_hh:
            return jsonify({"error": "Invalid household_id parameter", "code": 400}), 400
        from app.core.household_service import resolve_scoped_household_ids

        household_ids_list, hh_err, hh_status = resolve_scoped_household_ids(owner_id, household_id_param)
        if hh_err:
            return jsonify({"error": hh_err, "code": hh_status}), hh_status
    else:
        resolved_scope = "own"
        owner_id = getattr(g, "user_id", None)

    view = request.args.get("view", "items")
    category_str = request.args.get("category")
    fmt_str = request.args.get("format")
    tags_str = request.args.get("tags")
    collections_str = request.args.get("collections")
    genres_str = request.args.get("genres")
    publishers_str = request.args.get("publishers")
    statuses_str = request.args.get("statuses")
    ownership_str = request.args.get("ownership")
    borrowed_only = request.args.get("borrowed", "false").lower() == "true"
    missing_cover = request.args.get("missing_cover", "false").lower() == "true"
    missing_id = request.args.get("missing_id", "false").lower() == "true"
    lod_authority = request.args.get("lod_authority")
    lod_status = request.args.get("lod_status")
    has_map = request.args.get("has_map", "false").lower() in ("true", "1")
    locations_list = parse_csv_param(request.args.get("location"))

    category_list = parse_csv_param(category_str)
    expression_kind_list = parse_csv_param(request.args.get("expression_kind"))
    fmt_list_raw = parse_csv_param(fmt_str)
    from app.core.format_normalizer import expand_format_filter

    fmt_list = expand_format_filter(fmt_list_raw)
    tags_list = parse_csv_param(tags_str)
    collections_list = parse_csv_param(collections_str)
    genres_list = parse_csv_param(genres_str)
    publishers_list = parse_csv_param(publishers_str)
    statuses_list = parse_csv_param(statuses_str)
    raw_ownership = parse_csv_param(ownership_str)
    ownership_list = [v for v in raw_ownership if v in {"owned", "not_owned"}] if raw_ownership else None

    stats = DataManager.get_faceted_stats(
        owner_id=owner_id,
        category=category_list,
        expression_kind=expression_kind_list,
        fmt=fmt_list,
        tags=tags_list,
        collections=collections_list,
        genres=genres_list,
        publishers=publishers_list,
        statuses=statuses_list,
        borrowed_only=borrowed_only,
        missing_cover=missing_cover,
        missing_id=missing_id,
        view=view,
        ownership=ownership_list,
        lod_authority=lod_authority,
        lod_status=lod_status,
        has_map=has_map,
        locations=locations_list,
        scope=resolved_scope,
        friend_ids=friend_ids_list,
        household_ids=household_ids_list,
    )
    return jsonify({"success": True, "data": stats, "error": None})


@api_bp.route("/stats/global", methods=["GET"])
@limiter.limit("30 per minute")
def get_global_stats():
    """Public aggregate counts only; rate-limited by client IP to mitigate scraping."""
    try:
        works_count = db.session.query(Work).count()
        manifestations_count = db.session.query(Manifestation).count()
        items_count = db.session.query(Item).count()
        users_count = db.session.query(User).count()

        return (
            jsonify(
                {
                    "success": True,
                    "data": {
                        "works": works_count,
                        "manifestations": manifestations_count,
                        "items": items_count,
                        "users": users_count,
                    },
                    "error": None,
                }
            ),
            200,
        )
    except (SQLAlchemyError, DBAPIError):
        logger.exception("Failed to load public global statistics")
        return jsonify({"error": "Unable to load global statistics"}), 500


@api_bp.route("/admin/stats", methods=["GET"])
@require_auth
@admin_required
def get_stats():
    """Return instance-wide catalogue statistics."""
    stats = DataManager.get_stats()
    return jsonify(stats)


@api_bp.route("/admin/export", methods=["GET"])
@require_auth
@admin_required
def export_data():
    """Stream the full catalog export as incrementally encoded JSON.

    Chunks are emitted as they are produced rather than buffering the whole
    catalog in memory, so peak memory stays constant regardless of catalog
    size.  ``stream_with_context`` keeps the request context (and therefore the
    database session) alive for the lifetime of the stream.
    """
    exported_at = datetime.now(UTC).isoformat()
    filename = f"iqoqo_export_{exported_at}.json"

    def _generate() -> Iterator[str]:
        try:
            yield from DataManager.stream_export_all()
        except (SQLAlchemyError, DBAPIError):
            # The response is already committed and partially written, so an
            # error cannot be signalled with a status code.  Abort the stream
            # so the client sees truncated JSON and can retry, and log for the
            # operator.
            logger.exception("Streaming catalog export failed")
            raise

    response = Response(stream_with_context(_generate()), mimetype="application/json")
    response.headers["Content-Disposition"] = f'attachment; filename="{filename}"'
    # Exports are point-in-time snapshots; never let a proxy cache one.
    response.headers["Cache-Control"] = "no-store"
    return response


def _rdf_graph_to_import_data(rdf_graph: Any) -> dict[str, Any]:
    """Convert an SHACL-validated RDF graph into native DataManager.import_data JSON shape."""
    from rdflib import RDF, RDFS, Namespace

    schema_ns = Namespace("https://schema.org/")
    schema_http = Namespace("http://schema.org/")
    dcterms = Namespace("http://purl.org/dc/terms/")
    frbr = Namespace("http://purl.org/vocab/frbr/core#")
    frbrer = Namespace("http://iflastandards.info/ns/frbr/frbrer/")

    work_types = {frbr.Work, frbrer.Work}
    expr_types = {frbr.Expression, frbrer.Expression}
    manif_types = {
        frbr.Manifestation,
        frbrer.Manifestation,
        schema_ns.CreativeWork,
        schema_ns.Book,
        schema_http.CreativeWork,
        schema_http.Book,
    }

    def _first_lit(subject: Any, *predicates: Any) -> str | None:
        for pred in predicates:
            for obj in rdf_graph.objects(subject, pred):
                text = str(obj).strip()
                if text:
                    return text
        return None

    def _first_ref(subject: Any, *predicates: Any) -> Any:
        for pred in predicates:
            for obj in rdf_graph.objects(subject, pred):
                return obj
        return None

    typed_subjects: dict[Any, set[Any]] = {}
    for subj, _, rdf_type in rdf_graph.triples((None, RDF.type, None)):
        typed_subjects.setdefault(subj, set()).add(rdf_type)

    work_nodes: list[Any] = []
    expr_nodes: list[Any] = []
    manif_nodes: list[Any] = []
    for subj, types in typed_subjects.items():
        if types & manif_types and not (types & expr_types) and not (types & work_types):
            manif_nodes.append(subj)
        elif types & expr_types:
            expr_nodes.append(subj)
        elif types & work_types:
            work_nodes.append(subj)

    work_map = {node: idx for idx, node in enumerate(work_nodes, start=1)}
    expr_map = {node: idx for idx, node in enumerate(expr_nodes, start=1)}

    # Collect manifestation titles for Works that omit a standalone title triple
    work_fallback_title: dict[Any, str] = {}
    manifestations_out: list[dict[str, Any]] = []
    for idx, m_node in enumerate(manif_nodes, start=1):
        expr_ref = _first_ref(m_node, frbrer.embodimentOf, frbr.embodimentOf)
        if expr_ref is None:
            continue
        if expr_ref not in expr_map:
            expr_nodes.append(expr_ref)
            expr_map[expr_ref] = len(expr_nodes)
        title = _first_lit(m_node, schema_ns.name, schema_http.name, dcterms.title, RDFS.label) or "Untitled"
        work_ref = _first_ref(expr_ref, frbrer.expressionOf, frbr.realizationOf, frbr.expressionOf)
        if work_ref is not None and work_ref not in work_fallback_title:
            work_fallback_title[work_ref] = title
        manifestations_out.append(
            {
                "id": idx,
                "expression_id": expr_map[expr_ref],
                "isbn13": _first_lit(m_node, schema_ns.isbn, schema_http.isbn),
                "title": title,
                "publisher": _first_lit(m_node, schema_ns.publisher, schema_http.publisher),
            }
        )

    expressions_out: list[dict[str, Any]] = []
    for expr_node in expr_nodes:
        work_ref = _first_ref(expr_node, frbrer.expressionOf, frbr.realizationOf, frbr.expressionOf)
        if work_ref is None:
            continue
        if work_ref not in work_map:
            work_nodes.append(work_ref)
            work_map[work_ref] = len(work_nodes)
        expressions_out.append(
            {
                "id": expr_map[expr_node],
                "work_id": work_map[work_ref],
                "language": _first_lit(expr_node, schema_ns.inLanguage, schema_http.inLanguage, dcterms.language) or "en",
                "expression_type": "text",
            }
        )

    works_out: list[dict[str, Any]] = []
    for w_node in work_nodes:
        w_title = (
            _first_lit(w_node, schema_ns.name, schema_http.name, dcterms.title, RDFS.label)
            or work_fallback_title.get(w_node)
            or "Untitled Work"
        )
        works_out.append({"id": work_map[w_node], "title": w_title})

    return {
        "works": works_out,
        "expressions": expressions_out,
        "manifestations": manifestations_out,
        "items": [],
    }


@api_bp.route("/admin/import", methods=["POST"])
@require_auth
@admin_required
def import_data():
    """Import a data file into the instance."""
    try:
        clear_existing = request.args.get("clear_existing", "false").lower() == "true"

        # Detect RDF format imports and validate with SHACL
        content_type = (request.content_type or "").split(";", 1)[0].strip().lower()
        fmt_arg = (request.args.get("format") or "").strip().lower()
        is_rdf_request = content_type in ("text/turtle", "application/ld+json") or fmt_arg in ("turtle", "json-ld")
        if is_rdf_request:
            rdf_format = "turtle" if ("turtle" in content_type or fmt_arg == "turtle") else "json-ld"
            if "file" in request.files:
                rdf_data = request.files["file"].read().decode("utf-8", errors="replace")
            else:
                rdf_data = request.get_data(as_text=True)
            if not rdf_data or not rdf_data.strip():
                return jsonify({"error": "No RDF data provided"}), 400
            from rdflib import Graph
            from rdflib.exceptions import Error as RdflibError

            conforms, report = validate_rdf_string(rdf_data, rdf_format)
            if not conforms:
                return jsonify({"error": "SHACL validation failed", "report": report}), 422
            rdf_graph = Graph()
            try:
                rdf_graph.parse(data=rdf_data, format=rdf_format)
            except (RdflibError, ValueError, SyntaxError, TypeError, LookupError) as parse_exc:
                logger.warning("Failed to parse %s RDF payload after SHACL check: %s", rdf_format, parse_exc)
                return jsonify({"error": f"Invalid {rdf_format} RDF payload"}), 400
            data = _rdf_graph_to_import_data(rdf_graph)
            if not any(data.get(k) for k in ("works", "expressions", "manifestations")):
                return jsonify({"error": "No importable FRBR entities found in RDF payload"}), 400
            counts = DataManager.import_data(data, clear_existing=clear_existing, default_owner_id=g.user_id)
            return jsonify({"status": "success", "imported": counts})

        if request.is_json:
            data = request.get_json(silent=True)
            if not isinstance(data, dict):
                return invalid_json_payload_response()
        elif "file" in request.files:
            file = request.files["file"]
            data = json.load(file)
        else:
            return jsonify({"error": "No data provided"}), 400

        counts = DataManager.import_data(data, clear_existing=clear_existing, default_owner_id=g.user_id)
        return jsonify({"status": "success", "imported": counts})
    except ValueError as e:
        db.session.rollback()
        logger.warning("Data import validation error: %s", e)
        return jsonify({"error": "Invalid import data"}), 400
    except (TypeError, KeyError, SQLAlchemyError) as e:
        db.session.rollback()
        logger.exception("Data import failed: %s", e)
        return jsonify({"error": "Import failed due to a server error"}), 500


@api_bp.route("/admin/clear", methods=["DELETE"])
@require_auth
@admin_required
def clear_data():
    """Purge instance data.

    Irreversible, so it requires the admin permission and an explicit confirmation
    flag in the request body."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return invalid_json_payload_response()

    if not data.get("confirm"):
        return jsonify({"error": 'Confirmation required. Send {"confirm": true} to proceed.'}), 400

    try:
        DataManager.clear_all_data()
        return jsonify({"status": "success", "message": "All data cleared"})
    except (SQLAlchemyError, DBAPIError) as e:
        db.session.rollback()
        logger.exception("Failed clearing instance data: %s", e)
        return jsonify({"error": "Failed to clear data due to a database error"}), 500
