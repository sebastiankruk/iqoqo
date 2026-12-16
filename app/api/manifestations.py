"""Handles Global Catalog, ISBN parsing, Covers, and Fresh Arrivals"""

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
import logging
import os
import uuid
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlparse

from flask import Response, current_app, g, jsonify, request
from kombu.exceptions import KombuError
from redis.exceptions import RedisError
from sqlalchemy import func, select
from sqlalchemy.orm import selectinload
from sqlalchemy.orm.attributes import flag_modified
from werkzeug.utils import secure_filename

import app.utils.isbn as isbn_utils
from app.api.core import api_bp, invalid_json_payload_response
from app.api.decorators import optional_auth, require_auth, require_permission
from app.api.federation_guard import reject_if_federation_head_item_write
from app.api.filters import CatalogFilterBuilder, parse_csv_param
from app.core.events import publish_transition_event
from app.core.frbr_service import normalize_authors_list
from app.core.limiter import limiter
from app.core.meta_display import build_display_projection
from app.core.permissions import PermissionName
from app.core.tasks import enqueue_fts_reindex
from app.db.models import EntityAuditLog, Expression, ImageScan, Item, Manifestation, User, Work, db
from app.utils.covers import RAW_DIR, process_fast_cover, start_cover_processing
from app.utils.http_client import is_safe_url
from app.utils.images import optimize_and_save_image, save_upload_image, validate_upload_file
from app.utils.pagination import (
    CURSOR_START,
    InvalidCursorError,
    decode_manifestation_cursor,
    encode_manifestation_cursor,
)

#: Upper bound on a single keyset page, so one request cannot ask the server
#: to materialise an unbounded result set.
MAX_CURSOR_PAGE_SIZE = 100

logger = logging.getLogger(__name__)


def _filter_real_authors(raw: Any) -> list[str]:
    """Normalize author candidates and drop empty or placeholder values like 'Unknown'."""
    return [a for a in normalize_authors_list(raw) if a.strip().lower() not in {"unknown", "n/a", "none", ""}]


def _resolve_manifestation_display_author(m: Manifestation) -> list[str]:
    """Resolve author list for a manifestation with graceful fallbacks across FRBR hierarchy."""
    if m.expression and m.expression.work:
        work = m.expression.work
        if work.meta:
            authors = _filter_real_authors(work.meta.get("authors"))
            if authors:
                return authors

        # Fallback to relational contributions if work.meta['authors'] is empty
        relational_authors = [
            c.contributor.name
            for c in getattr(work, "contributions", [])
            if c.contributor
            and c.role == "author"
            and c.contributor.name
            and c.contributor.name.strip().lower() not in {"unknown", "n/a", "none"}
        ]
        if relational_authors:
            return relational_authors

        # Also check other key creative contributor roles if no author role exists
        creative_contributors = [
            c.contributor.name
            for c in getattr(work, "contributions", [])
            if c.contributor
            and c.role in ("director", "designer", "artist", "composer", "creator")
            and c.contributor.name
            and c.contributor.name.strip().lower() not in {"unknown", "n/a", "none"}
        ]
        if creative_contributors:
            return creative_contributors

    if m.meta:
        m_authors = _filter_real_authors(m.meta.get("authors") or m.meta.get("author") or m.meta.get("Artist"))
        if m_authors:
            return m_authors

    author_prop = getattr(m, "author", None)
    if author_prop and str(author_prop).strip().lower() not in {"unknown", "n/a", "none", ""}:
        return [author_prop]

    if m.raw_payload and isinstance(m.raw_payload, dict) and "parameters" in m.raw_payload:
        from app.utils.allegro import _extract_allegro_parameters

        ext = _extract_allegro_parameters(m.raw_payload.get("parameters", []))
        if ext.get("authors"):
            return _filter_real_authors(ext["authors"])

    return []


def _manifestation_order_clauses(sort_by: str, user_id: Any) -> tuple[Any, ...]:
    """Build SQLAlchemy ORDER BY clauses for manifestation listings.

    When an authenticated caller browses by ``added`` or ``updated`` (default),
    manifestations for which the caller recently added or updated a copy bubble
    to the top, followed by remaining catalog entries in descending ID order.
    """
    if sort_by == "title":
        return (func.lower(Work.title).asc(), Manifestation.id.desc())
    if sort_by == "title-desc":
        return (func.lower(Work.title).desc(), Manifestation.id.desc())
    if sort_by == "author":
        return (func.lower(db.cast(Work.meta["authors"], db.String)).asc(), func.lower(Work.title).asc(), Manifestation.id.desc())
    if sort_by == "newest":
        return (Manifestation.id.desc(),)

    if user_id is not None:
        ts_expr = func.max(Item.added_at) if sort_by == "added" else func.max(func.coalesce(Item.updated_at, Item.added_at))
        latest_copy_subq = (
            select(ts_expr)
            .where(Item.manifestation_id == Manifestation.id, Item.owner_id == user_id)
            .correlate(Manifestation)
            .scalar_subquery()
        )
        return (latest_copy_subq.desc().nulls_last(), Manifestation.id.desc())

    return (Manifestation.id.desc(),)


@api_bp.route("/manifestations", methods=["GET"])
@optional_auth
def get_manifestations() -> tuple[Response, int]:
    """List manifestations with filtering, sorting and pagination.

    The main catalogue browse endpoint. Pagination is offset-based and the total
    count is computed separately, so a large collection costs two queries rather
    than materialising every row."""
    user_id = getattr(g, "user_id", None)
    page_param = request.args.get("page", "1")
    limit_param = request.args.get("limit", "20")
    q = request.args.get("q", "").strip()
    category_filter = request.args.get("category")
    expression_kind_filter = request.args.get("expression_kind")
    format_filter = request.args.get("format")
    lod_authority = (request.args.get("lod_authority") or "").strip().lower()
    lod_status = (request.args.get("lod_status") or "").strip().lower()
    category_list = parse_csv_param(category_filter)
    expression_kind_list = parse_csv_param(expression_kind_filter)
    format_list_raw = parse_csv_param(format_filter)
    from app.core.format_normalizer import expand_format_filter

    format_list = expand_format_filter(format_list_raw)
    missing_cover = request.args.get("missing_cover") == "true"
    missing_id = request.args.get("missing_id") == "true"
    has_map = request.args.get("has_map", "false").lower() in ("true", "1")
    tags_filter = request.args.get("tags")
    collections_filter = request.args.get("collections")
    genres_filter = request.args.get("genres")
    publishers_filter = request.args.get("publishers")
    statuses_filter = request.args.get("statuses")
    ownership_filter = request.args.get("ownership")

    tags_list = parse_csv_param(tags_filter)
    collections_list = parse_csv_param(collections_filter)
    genres_list = parse_csv_param(genres_filter)
    publishers_list = parse_csv_param(publishers_filter)
    statuses_list = parse_csv_param(statuses_filter)
    raw_ownership = parse_csv_param(ownership_filter)
    ownership_list = [value for value in raw_ownership if value in {"owned", "not_owned"}] if raw_ownership else None

    try:
        page = int(page_param)
        limit = int(limit_param)
    except (TypeError, ValueError):
        return jsonify({"success": False, "data": None, "error": "Invalid pagination parameters"}), 400

    if page < 1 or limit < 1:
        return jsonify({"success": False, "data": None, "error": "Invalid pagination parameters"}), 400

    # ── Keyset (cursor) pagination ─────────────────────────────────────
    # When a ``cursor`` is supplied the endpoint switches from offset to keyset
    # pagination: ``WHERE id < :cursor_id ORDER BY id DESC LIMIT limit + 1``.
    # This makes page depth irrelevant to query cost, at the price of dropping
    # the total/page-count metadata, which would otherwise require a second
    # full-table COUNT on every page.
    cursor_param = request.args.get("cursor")
    use_cursor = cursor_param is not None
    if use_cursor:
        # The FTS path is relevance-ranked, so a monotonic id bound is not a
        # meaningful position within it.  Reject rather than silently ignore.
        if q:
            return (
                jsonify({"success": False, "data": None, "error": "Cursor pagination cannot be combined with full-text search"}),
                400,
            )
        try:
            cursor_id = decode_manifestation_cursor(cursor_param)
        except InvalidCursorError as e:
            return jsonify({"success": False, "data": None, "error": f"Invalid cursor: {e}"}), 400
        # Bound the page size so a single request cannot ask the server to
        # materialise an unbounded result set.
        limit = min(limit, MAX_CURSOR_PAGE_SIZE)
    else:
        cursor_id = None

    offset = (page - 1) * limit

    if q:
        from app.core.search_service import SearchService

        total, result_ids = SearchService.search_manifestations(
            q,
            limit,
            offset,
            category=category_list,
            expression_kind=expression_kind_list,
            format_filter=format_list,
            missing_cover=missing_cover,
            missing_id=missing_id,
            tags=tags_list,
            collections=collections_list,
            genres=genres_list,
            publishers=publishers_list,
            statuses=statuses_list,
            ownership=ownership_list,
            user_id=user_id,
            lod_authority=lod_authority or None,
            lod_status=lod_status or None,
            has_map=has_map,
        )

        if result_ids:
            manifestations_unordered = (
                db.session.execute(
                    select(Manifestation)
                    .options(selectinload(Manifestation.expression).selectinload(Expression.work))
                    .filter(Manifestation.id.in_(result_ids))
                )
                .scalars()
                .all()
            )
            m_dict = {m.id: m for m in manifestations_unordered}
            manifestations = [m_dict[m_id] for m_id in result_ids if m_id in m_dict]
        else:
            manifestations = []
        # The relevance-ranked search path is always offset-paginated; a
        # cursor was already rejected above when ``q`` is present.
        next_cursor = None
        has_more = bool(result_ids) and (offset + limit) < total
    else:
        query = (
            Manifestation.query.options(selectinload(Manifestation.expression).selectinload(Expression.work)).join(Expression).join(Work)
        )

        query = CatalogFilterBuilder(query, user_id=user_id).apply(
            category=category_list,
            expression_kind=expression_kind_list,
            fmt=format_list,
            tags=tags_list,
            collections=collections_list,
            genres=genres_list,
            publishers=publishers_list,
            statuses=statuses_list,
            ownership=ownership_list,
            missing_cover=missing_cover,
            missing_id=missing_id,
            lod_authority=lod_authority or None,
            lod_status=lod_status or None,
            has_map=has_map,
        )

        if use_cursor:
            query = query.order_by(Manifestation.id.desc())
            # CURSOR_START is the sentinel for "no lower bound yet".
            if cursor_id > CURSOR_START:
                query = query.filter(Manifestation.id < cursor_id)
            # Fetch one extra row to detect whether a further page exists
            # without a COUNT query.
            rows = query.limit(limit + 1).all()
            has_more = len(rows) > limit
            manifestations = rows[:limit]
            next_cursor = encode_manifestation_cursor(manifestations[-1].id) if has_more and manifestations else None
            total = None
        else:
            sort_by = request.args.get("sort", "updated")
            query = query.order_by(*_manifestation_order_clauses(sort_by, user_id))
            total = query.count()
            manifestations = query.offset(offset).limit(limit).all()
            next_cursor = None
            has_more = False

    owned_manifestation_map = {}
    if user_id and manifestations:
        manifestation_ids = [m.id for m in manifestations]
        owned_items_stmt = select(Item.manifestation_id, Item.id).filter(
            Item.owner_id == user_id, Item.manifestation_id.in_(manifestation_ids)
        )
        for m_id, item_id in db.session.execute(owned_items_stmt).all():
            owned_manifestation_map[m_id] = item_id

    data = []
    for m in manifestations:
        work_title = (m.expression.work.title if (m.expression and m.expression.work and m.expression.work.title) else m.title) or ""
        authors = _resolve_manifestation_display_author(m)

        user_owns = False
        item_id = None
        if user_id:
            user_owns = m.id in owned_manifestation_map
            item_id = owned_manifestation_map.get(m.id)

        resolved_year = (
            m.publication_year
            or (m.publication_date.year if getattr(m, "publication_date", None) else None)
            or ((m.meta.get("Year") or m.meta.get("year")) if m.meta else None)
        )

        data.append(
            {
                "id": m.id,
                "expression_id": m.expression_id,
                "work_id": m.expression.work.id if (m.expression and m.expression.work) else None,
                "container_work_id": (
                    m.expression.work.member_of[0].container_work_id
                    if (m.expression and m.expression.work and m.expression.work.member_of)
                    else None
                ),
                "isbn13": m.isbn13,
                "ean": m.ean,
                "ean_addon": m.ean_addon,
                "full_barcode": m.full_barcode,
                "issue_number": m.issue_number,
                "cumulative_issue_number": m.cumulative_issue_number,
                "volume": m.volume,
                "publication_year": m.publication_year,
                "publication_month": m.publication_month,
                "issn": m.expression.work.issn if (m.expression and m.expression.work) else None,
                "work_kind": m.expression.work.work_kind if (m.expression and m.expression.work) else None,
                "publisher": m.publisher
                or ((m.meta.get("publisher") or m.meta.get("Publisher")) if m.meta else None)
                or (m.expression.work.meta.get("publisher") if (m.expression and m.expression.work and m.expression.work.meta) else None),
                "format_type": m.format_type,
                "format": m.format_type or m.format,
                "year": resolved_year,
                "meta": m.meta,
                "title": work_title,
                "authors": authors,
                "cover_url": m.cover_url,
                "cover_status": m.meta.get("cover_status") if m.meta else None,
                "user_owns": user_owns,
                "item_id": item_id,
                "content_type": m.expression.content_type if m.expression else None,
            }
        )

    if use_cursor:
        # Keyset mode: total/pages are intentionally omitted (they would
        # require a full COUNT) and traversal state is carried by the cursor.
        pagination_meta = {
            "limit": limit,
            "has_more": has_more,
            "next_cursor": next_cursor,
        }
    else:
        pagination_meta = {
            "page": page,
            "limit": limit,
            "total": total,
            "pages": (total + limit - 1) // limit if limit > 0 else 0,
            "has_more": has_more,
            "next_cursor": None,
        }

    return (
        jsonify(
            {
                "success": True,
                "data": data,
                "meta": pagination_meta,
                "error": None,
            }
        ),
        200,
    )


@api_bp.route("/manifestations/<int:manifestation_id>", methods=["GET"])
@optional_auth
def get_manifestation_detail(manifestation_id: int) -> tuple[Response, int]:
    """Return one manifestation with its full FRBR ancestry and works.

    The ancestry is needed by nearly every client view, so it is assembled here
    rather than making the frontend issue four follow-up requests."""
    user_id = getattr(g, "user_id", None)
    m = db.session.get(Manifestation, manifestation_id)

    if not m:
        return jsonify({"success": False, "data": None, "error": "Manifestation not found"}), 404

    work_title = (m.expression.work.title if (m.expression and m.expression.work and m.expression.work.title) else m.title) or ""
    authors = _resolve_manifestation_display_author(m)

    user_owns = False
    item_id: int | None = None
    wishlist_item_id: int | None = None
    owner_count = 0
    if user_id:
        from app.db.models import UserWorkIntent

        owned_item = db.session.execute(select(Item).filter_by(manifestation_id=m.id, owner_id=user_id)).scalars().first()
        if owned_item and owned_item.collection_status != "wish_list":
            user_owns = True
            item_id = owned_item.id

        if not user_owns:
            intent = (
                db.session.execute(
                    select(UserWorkIntent).filter(
                        UserWorkIntent.user_id == user_id,
                        UserWorkIntent.manifestation_id == m.id,
                        UserWorkIntent.status != "fulfilled",
                    )
                )
                .scalars()
                .first()
            )
            if not intent and m.expression and m.expression.work:
                intent = (
                    db.session.execute(
                        select(UserWorkIntent).filter(
                            UserWorkIntent.user_id == user_id,
                            UserWorkIntent.work_id == m.expression.work.id,
                            UserWorkIntent.status != "fulfilled",
                        )
                    )
                    .scalars()
                    .first()
                )
            if intent:
                wishlist_item_id = intent.id
            elif owned_item and owned_item.collection_status == "wish_list":
                wishlist_item_id = owned_item.id

    owner_count = (
        db.session.execute(
            select(func.count(Item.id)).filter(  # pylint: disable=not-callable
                Item.manifestation_id == m.id, Item.is_hidden.is_(False), Item.visibility == "public"
            )
        ).scalar()
        or 0
    )

    bind = db.session.get_bind()
    dialect_name = bind.dialect.name if bind is not None else "sqlite"
    minutes_expr = _safe_total_reading_minutes_expr(dialect_name)

    avg_reading_raw = db.session.execute(
        select(func.avg(minutes_expr)).filter(
            Item.manifestation_id == m.id,
            Item.is_hidden.is_(False),
            Item.visibility == "public",
            minutes_expr.isnot(None),
            minutes_expr > 0,
        )
    ).scalar()
    average_reading_minutes = round(float(avg_reading_raw), 1) if avg_reading_raw is not None else None

    resolved_year = (
        m.publication_year
        or (m.publication_date.year if getattr(m, "publication_date", None) else None)
        or ((m.meta.get("Year") or m.meta.get("year")) if m.meta else None)
    )

    # FRBRoo event contributions (creators / performers / publishers) +
    # expression kind so the UI can badge live performances distinctly.
    from app.core.frbr_service import (
        compute_work_reading_rollup,
        is_live_performance,
        serialize_container_aggregation,
        serialize_contributions,
    )

    expression = m.expression
    work = expression.work if expression else None
    contributions = serialize_contributions(work=work, expression=expression, manifestation=m)
    expression_kind = expression.kind if expression else None

    work_rollup_entry = compute_work_reading_rollup(user_id, [work.id]).get(work.id) if (user_id and work is not None) else None
    work_reading_status = work_rollup_entry["work_reading_status"] if work_rollup_entry else None
    completed_manifestation_ids = work_rollup_entry["completed_manifestation_ids"] if work_rollup_entry else []
    completed_via_other_edition = bool(user_id and completed_manifestation_ids and m.id not in completed_manifestation_ids)

    # F16 Container Work contents (board games): if this manifestation's Work
    # is itself a container, surface its aggregated rulebook Work + physical
    # components.  If it's a member Work, surface the container's contents.
    container_aggregation: dict[str, Any] = {"works": [], "items": []}
    container_work_obj: Work | None = None
    if work is not None:
        if getattr(work, "aggregates", None) and work.aggregates.count() > 0:
            container_work_obj = work
        elif getattr(work, "member_of", None):
            for membership in work.member_of:
                candidate = membership.container
                if candidate is not None:
                    container_work_obj = candidate
                    break
    if container_work_obj is not None:
        container_aggregation = serialize_container_aggregation(container_work_obj)

    data = {
        "id": m.id,
        "expression_id": m.expression_id,
        "work_id": m.expression.work.id if (m.expression and m.expression.work) else None,
        "container_work_id": (
            m.expression.work.member_of[0].container_work_id
            if (m.expression and m.expression.work and m.expression.work.member_of)
            else None
        ),
        "isbn13": m.isbn13,
        "upc": m.upc,
        "ean": m.ean,
        "ean_addon": m.ean_addon,
        "full_barcode": m.full_barcode,
        "issue_number": m.issue_number,
        "cumulative_issue_number": m.cumulative_issue_number,
        "volume": m.volume,
        "publication_year": m.publication_year,
        "publication_month": m.publication_month,
        "issn": work.issn if work else None,
        "eissn": work.eissn if work else None,
        "work_kind": work.work_kind if work else None,
        "publisher": m.publisher
        or ((m.meta.get("publisher") or m.meta.get("Publisher")) if m.meta else None)
        or (work.meta.get("publisher") if (work and work.meta) else None),
        "publication_date": m.publication_date.isoformat() if getattr(m, "publication_date", None) else None,
        "format_type": m.format_type,
        "format": m.format_type or m.format,
        "year": resolved_year,
        "meta": m.meta,
        "display": build_display_projection(m.meta),
        "title": work_title,
        "authors": authors,
        "cover_url": m.cover_url,
        "cover_status": m.meta.get("cover_status") if m.meta else None,
        "user_owns": user_owns,
        "item_id": item_id,
        "wishlist_item_id": wishlist_item_id,
        "owner_count": owner_count,
        "average_reading_minutes": average_reading_minutes,
        "content_type": m.expression.content_type if m.expression else None,
        "expression_kind": expression_kind,
        "is_live_performance": is_live_performance(expression),
        "contributions": contributions,
        "container_aggregation": container_aggregation,
        "work_reading_status": work_reading_status,
        "completed_manifestation_ids": completed_manifestation_ids,
        "completed_via_other_edition": completed_via_other_edition,
        "tags": [
            (
                t
                if isinstance(t, dict)
                else {"name": t, "source": (m.meta or {}).get("tag_sources", {}).get(t, (m.meta or {}).get("data_source") or "catalog")}
            )
            for t in ((m.meta or {}).get("tags") or (m.meta or {}).get("genres") or [])
            if isinstance(t, (str, dict))
        ],
    }
    return jsonify({"success": True, "data": data, "error": None}), 200


@api_bp.route("/manifestations/recent", methods=["GET"])
@optional_auth
def get_recent_manifestations() -> tuple[Response, int]:
    """Return the most recently added manifestations for the caller.

    Used by the dashboard. Scoped to the caller's own library."""
    try:
        user_id = getattr(g, "user_id", None)
        limit = request.args.get("limit", 10, type=int)

        recent = (
            db.session.execute(
                select(Manifestation)
                .join(Expression)
                .join(Work)
                .options(selectinload(Manifestation.expression).selectinload(Expression.work))
                .order_by(*_manifestation_order_clauses("added", user_id))
                .limit(limit)
            )
            .scalars()
            .all()
        )

        result = []
        for m in recent:
            work = m.expression.work if (m.expression and m.expression.work) else None
            title = work.title if work else (m.meta.get("Title") if m.meta else None)
            authors = _resolve_manifestation_display_author(m)
            author = authors[0] if authors else None
            resolved_year = (
                m.publication_year
                or (m.publication_date.year if getattr(m, "publication_date", None) else None)
                or ((m.meta.get("Year") or m.meta.get("year")) if m.meta else None)
            )
            publisher = (
                m.publisher
                or ((m.meta.get("publisher") or m.meta.get("Publisher")) if m.meta else None)
                or (work.meta.get("publisher") if (work and work.meta) else None)
            )

            result.append(
                {
                    "id": m.id,
                    "title": title,
                    "cover_url": m.cover_url or (m.meta.get("cover_url") if m.meta else None),
                    "cover_status": m.meta.get("cover_status") if m.meta else None,
                    "meta": m.meta,
                    "author": author,
                    "authors": authors,
                    "publisher": publisher,
                    "format": m.format_type or m.format,
                    "year": resolved_year,
                    "issn": work.issn if work else None,
                    "work_kind": work.work_kind if work else None,
                    "issue_number": m.issue_number,
                    "cumulative_issue_number": m.cumulative_issue_number,
                    "volume": m.volume,
                    "publication_year": m.publication_year,
                    "publication_month": m.publication_month,
                }
            )

        return jsonify({"success": True, "data": result, "error": None}), 200
    except (db.exc.SQLAlchemyError, db.exc.DBAPIError):
        logger.exception("Failed to load recent manifestations")
        return jsonify({"success": False, "data": None, "error": "Unable to load recent manifestations"}), 500


@api_bp.route("/isbn/<isbn>", methods=["GET"])
def lookup_isbn(isbn: str) -> tuple[Response, int]:
    """Read-only ISBN metadata lookup (RFC 9110 safe/idempotent).

    Returns local metadata for a catalogued ISBN, otherwise fetches and returns
    external provider metadata.  This handler performs **no** database writes
    and dispatches **no** background tasks: creating the Work/Expression/
    Manifestation hierarchy and scheduling cover processing is the
    responsibility of the explicit POST endpoints (``POST /item/<isbn>``,
    ``POST /api/isbn/<isbn>``).

    Previously this GET persisted new FRBR entities and enqueued cover and LOD
    jobs, which meant any crawler or prefetch traffic mutated the catalog and
    could be used to exhaust worker capacity.
    """
    manifestation = db.session.execute(select(Manifestation).filter_by(isbn13=isbn)).scalars().first()
    if manifestation and manifestation.meta and manifestation.meta.get("Title"):
        return jsonify(**manifestation.meta), 200

    if manifestation and manifestation.expression and manifestation.expression.work:
        work = manifestation.expression.work
        work_metadata = {
            "Title": work.title or "",
            "Authors": normalize_authors_list(work.meta.get("authors")) if work.meta else [],
        }
        if work_metadata["Title"]:
            # Read straight from the FRBR hierarchy; do not persist the
            # derived metadata back onto the manifestation.
            return jsonify(**work_metadata), 200

    canonical_isbn = isbn_utils.canonicalize_isbn(isbn)
    if not canonical_isbn:
        return jsonify({"success": False, "data": None, "error": "Invalid ISBN"}), 400

    try:
        metadata: dict[str, Any] | None = isbn_utils.fetch_isbn_metadata(canonical_isbn)
    except Exception:
        logger.exception("External provider failed during ISBN metadata lookup")
        return jsonify({"success": False, "data": None, "error": "Unable to retrieve ISBN metadata"}), 502

    if not metadata:
        return jsonify({"success": False, "data": None, "error": "Metadata not found"}), 404

    # A locally-catalogued manifestation gets its work-level fields refreshed
    # in the response payload only; the database is left untouched.
    if manifestation and manifestation.expression and manifestation.expression.work:
        work = manifestation.expression.work
        if not work.title:
            metadata = {**metadata, "Title": work.title or metadata.get("Title", "")}
        if not work.meta or not work.meta.get("authors"):
            metadata = {
                **metadata,
                "Authors": (
                    normalize_authors_list(work.meta.get("authors"))
                    if (work.meta and work.meta.get("authors"))
                    else metadata.get("Authors", [])
                ),
            }

    return jsonify(**metadata), 200


def persist_isbn_manifestation(canonical_isbn: str, metadata: dict[str, Any]) -> Manifestation:
    """Create/persist the FRBR hierarchy for a looked-up ISBN.

    Explicit ingestion counterpart to the read-only :func:`lookup_isbn`.
    Performs the database writes (Work -> Expression -> Manifestation) and
    schedules cover processing that a GET must never do.

    Parameters
    ----------
    canonical_isbn:
        Normalized ISBN-13 to catalog under.
    metadata:
        Provider metadata dict; must contain a ``Title`` key.

    Returns:
        The existing or newly created :class:`Manifestation`.
    """
    manifestation = db.session.execute(select(Manifestation).filter_by(isbn13=canonical_isbn)).scalars().first()
    if manifestation:
        manifestation.update_meta(**metadata)
        if manifestation.expression and manifestation.expression.work:
            manifestation.expression.work.title = metadata["Title"]
            if not manifestation.expression.work.meta:
                manifestation.expression.work.meta = {}
            manifestation.expression.work.meta["authors"] = normalize_authors_list(metadata.get("Authors"))
        db.session.commit()

        from app.core.events import publish_transition_event
        from app.core.tasks import enqueue_fts_reindex

        enqueue_fts_reindex("manifestation", manifestation.id)
        publish_transition_event("manifestation_updated", {"manifestation_id": manifestation.id})
        return manifestation

    from app.core.ingest import _extract_genres

    work_genres = _extract_genres(metadata)
    work_meta: dict[str, object] = {"authors": normalize_authors_list(metadata.get("Authors"))}
    if work_genres:
        work_meta["genres"] = work_genres

    work = Work(title=metadata["Title"], meta=work_meta)
    db.session.add(work)
    db.session.flush()

    expression = Expression(work_id=work.id, content_type="text", language="en", meta={})
    db.session.add(expression)
    db.session.flush()

    manifestation = Manifestation(expression_id=expression.id, isbn13=canonical_isbn, meta=metadata)
    db.session.add(manifestation)
    db.session.commit()

    found_cover = process_fast_cover(manifestation, canonical_isbn)
    if not found_cover:
        manifestation.update_meta(cover_status="pending")
        title = work.title or "Unknown"
        work_authors = normalize_authors_list(work.meta.get("authors")) if work.meta else []
        author = work_authors[0] if work_authors else "Unknown"
        user_id = getattr(g, "user_id", None)
        user_id_str = str(user_id) if user_id else "anonymous"
        user = db.session.get(User, user_id) if user_id else None
        llm_permissions = User.list_llm_permissions(user)
        start_cover_processing(manifestation.id, canonical_isbn, title, author, user_id_str, llm_permissions=llm_permissions)
    db.session.commit()

    try:
        from app.core.tasks import link_manifestation_lod_task

        link_manifestation_lod_task.delay(manifestation.id)
    except Exception as exc:  # pylint: disable=broad-except
        logger.debug("Failed to dispatch LOD task: %s", exc)

    return manifestation


@api_bp.route("/isbn/<isbn>", methods=["POST"])
@require_auth
@require_permission(PermissionName.WRITE_METADATA)
def update_manifestation(isbn: str) -> tuple[Response, int]:
    """Update manifestation metadata, cascading shared fields.

    A title or author change also updates the parent Work and sibling Expressions,
    because those fields are shared across the FRBR hierarchy. The propagation is
    delegated to :mod:`app.core.frbr_service` so the API and the admin editor apply
    identical rules."""
    head_guard = reject_if_federation_head_item_write()
    if head_guard is not None:
        return head_guard

    manifestation = db.session.execute(select(Manifestation).filter_by(isbn13=isbn)).scalars().first()
    if not manifestation:
        return jsonify({"error": "Manifestation not found"}), 404

    payload_json = request.get_json(silent=True)
    if not isinstance(payload_json, dict):
        return invalid_json_payload_response()

    from pydantic import ValidationError

    from app.api.schemas import ManifestationUpdateSchema

    try:
        payload = ManifestationUpdateSchema(**payload_json)
    except (ValidationError, TypeError) as e:
        return (
            jsonify(
                {
                    "success": False,
                    "error": "Invalid payload",
                    "details": str(e) if isinstance(e, TypeError) else e.errors(),
                }
            ),
            400,
        )

    metadata = payload.model_dump(exclude_unset=True)

    if metadata:
        if "publisher" in metadata:
            pub_val = metadata.pop("publisher")
            manifestation.publisher = pub_val.strip()[:255] if pub_val else None
        if "format_type" in metadata:
            fmt_val = metadata.pop("format_type")
            manifestation.format_type = fmt_val.strip().lower()[:50] if fmt_val else None
        if "format" in metadata:
            fmt_val = metadata.pop("format")
            manifestation.format = fmt_val
            if not manifestation.format_type and fmt_val:
                manifestation.format_type = fmt_val.strip().lower()[:50]
        if "isbn13" in metadata:
            isbn_val = metadata.pop("isbn13")
            if isbn_val:
                manifestation.isbn13 = isbn_val.replace("-", "").replace(" ", "").strip()
        for serial_col in (
            "issue_number",
            "cumulative_issue_number",
            "volume",
            "publication_year",
            "publication_month",
            "ean_addon",
            "full_barcode",
        ):
            if serial_col in metadata:
                setattr(manifestation, serial_col, metadata[serial_col])

        manifestation.update_meta(**metadata)
        if manifestation.expression and manifestation.expression.work:
            if "Title" in metadata:
                manifestation.expression.work.title = metadata["Title"]
            if "Authors" in metadata:
                if not manifestation.expression.work.meta:
                    manifestation.expression.work.meta = {}
                work_meta = dict(manifestation.expression.work.meta)
                work_meta["authors"] = metadata["Authors"]
                manifestation.expression.work.meta = work_meta
        db.session.commit()

        from app.core.events import publish_transition_event
        from app.core.tasks import enqueue_fts_reindex

        enqueue_fts_reindex("manifestation", manifestation.id)
        publish_transition_event("manifestation_updated", {"manifestation_id": manifestation.id})

        try:
            from app.core.federation_dispatch import dispatch_metadata_update
            from app.db.models import User

            user_id = getattr(g, "user_id", None)
            user_obj = db.session.get(User, user_id) if user_id else None
            if user_obj:
                dispatch_metadata_update(user_obj, manifestation)
        except Exception as fed_exc:
            current_app.logger.warning("Federation metadata update dispatch failed: %s", fed_exc)

        return jsonify({"status": "ok"}), 200

    return jsonify({"error": "No metadata provided"}), 400


@api_bp.route("/manifestations/<int:manifestation_id>/refetch-metadata", methods=["POST"])
@require_auth
@require_permission(PermissionName.REFETCH_METADATA)
def refetch_metadata(manifestation_id: int) -> tuple[Response, int]:
    """Re-query the providers for one manifestation's metadata.

    Overwrites the cached provider values. Rate-limited per user, because this is
    the one endpoint that fans out to third-party APIs on demand."""
    head_guard = reject_if_federation_head_item_write()
    if head_guard is not None:
        return head_guard

    manif = db.get_or_404(Manifestation, manifestation_id)
    isbn_val = manif.isbn13
    if not isbn_val and manif.meta:
        isbn_val = manif.meta.get("isbn") or manif.meta.get("barcode") or manif.meta.get("identifier")

    if not isbn_val:
        return jsonify({"success": False, "data": None, "error": "No ISBN to fetch metadata for"}), 400

    canonical_isbn = isbn_utils.canonicalize_isbn(str(isbn_val))
    if not canonical_isbn:
        return jsonify({"success": False, "data": None, "error": "Invalid ISBN"}), 400

    metadata = isbn_utils.fetch_isbn_metadata(canonical_isbn)
    if not metadata:
        return jsonify({"success": False, "data": None, "error": "No upstream metadata found"}), 404

    manif.update_meta(**metadata)
    if not manif.isbn13:
        manif.isbn13 = canonical_isbn

    if manif.expression and manif.expression.work:
        if "Title" in metadata:
            manif.expression.work.title = metadata["Title"]
        if "Authors" in metadata:
            work_meta = dict(manif.expression.work.meta or {})
            work_meta["authors"] = metadata["Authors"]
            manif.expression.work.meta = work_meta

    db.session.commit()

    try:
        from app.core.tasks import link_manifestation_lod_task

        link_manifestation_lod_task.delay(manif.id)
    except Exception as exc:  # pylint: disable=broad-except
        logger.debug("Failed to dispatch LOD task on refetch: %s", exc)

    return jsonify({"success": True, "data": {"id": manif.id}, "error": None}), 200


@api_bp.route("/manifestations/<int:manifestation_id>/cover", methods=["POST"])
@require_auth
@require_permission(PermissionName.UPLOAD_COVER)
def upload_cover(manifestation_id: int) -> tuple[Response, int]:
    """Attach an uploaded image as the manifestation's cover.

    Validates and re-encodes the upload before storing it, and rebinds any existing
    cover file so the old one does not linger."""
    head_guard = reject_if_federation_head_item_write()
    if head_guard is not None:
        return head_guard

    if "cover" not in request.files:
        return jsonify({"error": "No file provided"}), 400

    file = request.files["cover"]
    if not file.filename:
        return jsonify({"error": "No selected file"}), 400

    try:
        validate_upload_file(file)
    except ValueError as e:
        error_message = str(e)
        status_code = 413 if "too large" in error_message.lower() else 400
        return jsonify({"error": error_message}), status_code

    manifestation = db.get_or_404(Manifestation, manifestation_id)
    identifier = manifestation.isbn13 or manifestation.ean or manifestation.upc or f"item_{manifestation_id}"

    filename = secure_filename(f"{identifier}_raw.jpg")
    os.makedirs(RAW_DIR, exist_ok=True)
    filepath = os.path.join(RAW_DIR, filename)
    file.seek(0)
    from PIL import Image

    try:
        optimize_and_save_image(file.read(), filepath)
    except (OSError, ValueError, Image.DecompressionBombError):
        return jsonify({"error": "Invalid or corrupted image file"}), 400

    manifestation.update_meta(cover_status="processing")
    db.session.commit()

    work = manifestation.expression.work if (manifestation.expression and manifestation.expression.work) else None
    title = work.title if work else "Unknown Title"
    work_authors = normalize_authors_list(work.meta.get("authors")) if (work and work.meta) else []
    author = work_authors[0] if work_authors else "Unknown Author"

    user_id = getattr(g, "user_id", None)
    user_id_str = str(user_id) if user_id else "anonymous"
    user_obj = db.session.get(User, user_id) if user_id else None
    llm_permissions = User.list_llm_permissions(user_obj)

    # Record as a scan event if source is provided (e.g., scanner_camera)
    image_source = request.form.get("source", "user_upload")
    scan = ImageScan(
        manifestation_id=manifestation.id,
        file_path=f"/static/uploads/raw_covers/{filename}",  # Record raw for now, processing will update cover_url
        scan_type="front",
        source=image_source,
    )
    db.session.add(scan)
    db.session.commit()

    task_id = start_cover_processing(
        manifestation.id, identifier, title, author, user_id_str, llm_permissions=llm_permissions, user_image_path=filepath
    )

    if task_id is None:
        # Queue unavailable (e.g. Redis down): execute Tier 1 user-photo processing
        # synchronously so the cover is immediately ready rather than stranded in RAW_DIR.
        from app.core.events import publish_transition_event
        from app.core.tasks import enqueue_fts_reindex
        from app.utils.covers import process_cover_pipeline

        process_cover_pipeline(
            manifestation.id,
            identifier,
            title,
            author,
            llm_permissions={},
            user_id=user_id_str,
            user_image_path=filepath,
        )
        db.session.refresh(manifestation)
        meta = manifestation.meta or {}
        cover_status = meta.get("cover_status", "ready")

        enqueue_fts_reindex("manifestation", manifestation.id)
        publish_transition_event("manifestation_updated", {"manifestation_id": manifestation.id})
        return (
            jsonify(
                {
                    "success": True,
                    "data": {
                        "task_id": None,
                        "cover_url": manifestation.cover_url,
                        "cover_source": meta.get("cover_source"),
                        "cover_status": cover_status,
                        "cover_status_updated_at": meta.get("cover_status_updated_at"),
                        "message": "Cover uploaded and processed synchronously",
                    },
                    "error": None,
                }
            ),
            200,
        )

    return jsonify({"success": True, "data": {"task_id": task_id, "message": "Cover upload processing started"}, "error": None}), 202


@api_bp.route("/manifestations/<int:manifestation_id>/images", methods=["GET"])
@optional_auth
def get_manifestation_images(manifestation_id: int) -> tuple[Response, int]:
    """Get all additional scans for a manifestation."""
    scans = (
        db.session.execute(select(ImageScan).filter_by(manifestation_id=manifestation_id).order_by(ImageScan.created_at.desc()))
        .scalars()
        .all()
    )
    return (
        jsonify(
            {
                "success": True,
                "data": [
                    {
                        "id": s.id,
                        "url": s.file_path,
                        "label": s.scan_type,
                        "source": s.source,
                        "added_at": s.created_at.isoformat(),
                    }
                    for s in scans
                ],
                "error": None,
            }
        ),
        200,
    )


def _month_bucket_expr(dialect_name: str, column: Any) -> Any:
    """Return a dialect-portable YYYY-MM SQL expression for grouping timestamps by month."""
    if dialect_name == "postgresql":
        return func.to_char(column, "YYYY-MM")
    return func.strftime("%Y-%m", column)


_ACTIVE_READER_STATUSES = ("reading", "read", "listening", "listened", "watching", "watched", "playing", "played", "building", "built")
_STARTED_READER_STATUSES = ("reading", "currently_reading", "listening", "watching", "playing", "building")
_COMPLETED_STATUSES = ("read", "listened", "watched", "played", "built")


def _safe_total_reading_minutes_expr(dialect_name: str) -> Any:
    """Return a dialect-safe integer expression for ``Item.meta['total_reading_minutes']``.

    Non-numeric strings, decimals, negatives, and overlong integers yield ``NULL``
    so malformed metadata never triggers PostgreSQL ``DataError`` HTTP 500s.
    """
    if dialect_name == "postgresql":
        raw_val = Item.meta["total_reading_minutes"].as_string()
        return db.case(
            (db.and_(raw_val.isnot(None), raw_val.op("~")(r"^[0-9]{1,9}$")), db.cast(raw_val, db.Integer)),
            else_=None,
        )

    raw_val = func.json_extract(Item.meta, "$.total_reading_minutes")
    val_type = func.typeof(raw_val)
    return db.case(
        (val_type == "integer", db.cast(raw_val, db.Integer)),
        (
            db.and_(
                val_type == "text",
                raw_val != "",
                func.length(raw_val) <= 9,
                db.not_(raw_val.op("GLOB")("*[^0-9]*")),
            ),
            db.cast(raw_val, db.Integer),
        ),
        else_=None,
    )


def _compute_manifestation_stats(manifestation_id: int) -> dict[str, Any]:
    """Compute anonymized, visibility-safe GROUP BY reading and popularity stats for a Manifestation."""
    from app.db.core import ItemStatusLog

    bind = db.session.get_bind()
    dialect_name = bind.dialect.name if bind is not None else "sqlite"
    public_filter = (
        Item.manifestation_id == manifestation_id,
        Item.is_hidden.is_(False),
        Item.visibility == "public",
    )

    # 1. Status distribution via single GROUP BY
    status_rows = db.session.execute(
        select(Item.status, func.count(Item.id).label("cnt")).where(*public_filter).group_by(Item.status)  # pylint: disable=not-callable
    ).all()

    total_items = 0
    reader_count = 0
    completed_count = 0
    for st, cnt in status_rows:
        total_items += cnt
        if st in _ACTIVE_READER_STATUSES:
            reader_count += cnt
        if st in _COMPLETED_STATUSES:
            completed_count += cnt

    # 2. Average session minutes across public items
    minutes_expr = _safe_total_reading_minutes_expr(dialect_name)

    avg_minutes_raw = db.session.execute(
        select(func.avg(minutes_expr)).where(
            *public_filter,
            minutes_expr.isnot(None),
            minutes_expr > 0,
        )
    ).scalar()
    avg_session_minutes = round(float(avg_minutes_raw), 1) if avg_minutes_raw is not None else None

    # 3. Average elapsed reading days via single GROUP BY over ItemStatusLog
    log_span_rows = db.session.execute(
        select(
            ItemStatusLog.item_id,
            func.min(db.case((ItemStatusLog.new_status.in_(_STARTED_READER_STATUSES), ItemStatusLog.changed_at))).label("started_at"),
            func.max(db.case((ItemStatusLog.new_status.in_(_COMPLETED_STATUSES), ItemStatusLog.changed_at))).label("finished_at"),
        )
        .join(Item, ItemStatusLog.item_id == Item.id)
        .where(*public_filter)
        .group_by(ItemStatusLog.item_id)
    ).all()

    elapsed_days_list = [
        max(0, (row.finished_at - row.started_at).days)
        for row in log_span_rows
        if row.started_at is not None and row.finished_at is not None and row.finished_at >= row.started_at
    ]
    avg_reading_days = round(sum(elapsed_days_list) / len(elapsed_days_list), 1) if elapsed_days_list else None

    # 4. Monthly popularity over time via GROUP BY
    added_month_expr = _month_bucket_expr(dialect_name, Item.added_at)
    added_rows = db.session.execute(
        select(added_month_expr.label("month"), func.count(Item.id).label("cnt"))  # pylint: disable=not-callable
        .where(*public_filter, Item.added_at.isnot(None))
        .group_by(added_month_expr)
    ).all()

    completed_month_expr = _month_bucket_expr(dialect_name, ItemStatusLog.changed_at)
    completed_rows = db.session.execute(
        select(
            completed_month_expr.label("month"), func.count(func.distinct(ItemStatusLog.item_id)).label("cnt")
        )  # pylint: disable=not-callable
        .join(Item, ItemStatusLog.item_id == Item.id)
        .where(*public_filter, ItemStatusLog.new_status.in_(_COMPLETED_STATUSES), ItemStatusLog.changed_at.isnot(None))
        .group_by(completed_month_expr)
    ).all()

    monthly: dict[str, dict[str, int]] = {}
    for row in added_rows:
        if row.month:
            monthly.setdefault(row.month, {"added_count": 0, "completed_count": 0})["added_count"] = int(row.cnt)
    for row in completed_rows:
        if row.month:
            monthly.setdefault(row.month, {"added_count": 0, "completed_count": 0})["completed_count"] = int(row.cnt)

    popularity_over_time = [
        {"month": m, "added_count": vals["added_count"], "completed_count": vals["completed_count"]}
        for m, vals in sorted(monthly.items())[-12:]
    ]

    return {
        "manifestation_id": manifestation_id,
        "total_items": total_items,
        "reader_count": reader_count,
        "completed_count": completed_count,
        "avg_session_minutes": avg_session_minutes,
        "avg_reading_days": avg_reading_days,
        "popularity_over_time": popularity_over_time,
    }


@api_bp.route("/manifestations/<int:manifestation_id>/stats", methods=["GET"])
@optional_auth
def get_manifestation_stats(manifestation_id: int) -> tuple[Response, int]:
    """Return anonymized GROUP BY reading statistics and popularity over time for a manifestation."""
    manifestation = db.session.get(Manifestation, manifestation_id)
    if not manifestation:
        return jsonify({"success": False, "data": None, "error": "Manifestation not found"}), 404

    stats = _compute_manifestation_stats(manifestation_id)
    return jsonify({"success": True, "data": stats, "error": None}), 200


@api_bp.route("/manifestations/<int:manifestation_id>/images", methods=["POST"])
@require_auth
@require_permission(PermissionName.WRITE_METADATA)
def upload_manifestation_image(manifestation_id: int) -> tuple[Response, int]:
    """Upload an additional image (inlay, disc, back) for a manifestation."""
    head_guard = reject_if_federation_head_item_write()
    if head_guard is not None:
        return head_guard

    manifestation = db.session.get(Manifestation, manifestation_id)
    if not manifestation:
        return jsonify({"success": False, "error": "Manifestation not found"}), 404

    file = request.files.get("image")
    if not file or not file.filename:
        return jsonify({"success": False, "error": "No selected file"}), 400

    try:
        validate_upload_file(file)
        image_label = request.form.get("label", "other")
        # QA/Tech-Debt Fix: Accept dynamic source from caller (scanner vs manual upload),
        # avoiding hardcoded "user_upload" that prevented scanner auto-fallback from being recorded.
        image_source = request.form.get("source", "user_upload")
        if len(image_source) > 100:
            return jsonify({"success": False, "error": "Source identifier too long (max 100)"}), 400
        filename = secure_filename(f"manifestation_{manifestation_id}_{image_label}_{file.filename}")
        image_url = save_upload_image(file, subfolder="gallery", filename=filename)
    except ValueError as e:
        msg = str(e)
        return jsonify({"success": False, "error": msg}), (413 if "too large" in msg.lower() else 400)
    except (OSError, SyntaxError):
        return jsonify({"success": False, "error": "Invalid or corrupted image file"}), 400

    # Save to ImageScan table with dynamic source
    scan = ImageScan(manifestation_id=manifestation_id, file_path=image_url, scan_type=image_label, source=image_source)
    db.session.add(scan)

    # Keep compatibility with old JSONB field for now
    meta = dict(manifestation.meta or {})
    additional_images = meta.get("additional_images", [])
    additional_images.append({"url": image_url, "label": image_label, "added_at": datetime.now(UTC).isoformat()})
    meta["additional_images"] = additional_images
    manifestation.meta = meta
    flag_modified(manifestation, "meta")

    db.session.commit()

    return (
        jsonify(
            {
                "success": True,
                "data": {
                    "url": image_url,
                    "label": image_label,
                    "added_at": scan.created_at.isoformat(),
                },
            }
        ),
        201,
    )


ALLOWED_MAP_TYPES = {"world_map", "fold_out_insert", "cloth_map", "game_board", "topographic"}


@api_bp.route("/manifestations/<int:manifestation_id>/map-attachments", methods=["GET"])
@optional_auth
def get_map_attachments(manifestation_id: int) -> tuple[Response, int]:
    """Get all map attachments for a manifestation."""
    manifestation = db.session.get(Manifestation, manifestation_id)
    if not manifestation:
        return jsonify({"success": False, "error": "Manifestation not found"}), 404

    meta = manifestation.meta or {}
    attachments = meta.get("map_attachments") or []
    return (
        jsonify(
            {
                "success": True,
                "data": {
                    "has_map": bool(meta.get("has_map") or attachments),
                    "map_scale": meta.get("map_scale"),
                    "map_projection": meta.get("map_projection"),
                    "attachments": attachments,
                },
                "error": None,
            }
        ),
        200,
    )


#: Maximum number of supplemental map attachments allowed per manifestation.
MAX_MAP_ATTACHMENTS_PER_MANIFESTATION = 20


def _validate_map_attachment_url(raw_url: str | None) -> tuple[str | None, str | None]:
    """Validate map attachment image_url to prevent stored XSS, SSRF, or unbounded strings.

    Returns (clean_url, error_message).
    """
    if not raw_url:
        return None, None
    url = raw_url.strip()
    if not url:
        return None, None
    if len(url) > 500:
        return None, "image_url exceeds maximum allowed length of 500 characters"
    if any(ord(c) < 32 or ord(c) == 127 for c in url):
        return None, "image_url contains invalid control characters"

    if url.startswith("/"):
        if url.startswith("//") or ".." in url:
            return None, "image_url cannot be protocol-relative or contain path traversal"
        if url.startswith(("/static/gallery/", "/api/static/", "/uploads/")):
            return url, None
        return None, "Internal image_url must point to /static/gallery/, /api/static/, or /uploads/"

    parsed = urlparse(url)
    if parsed.scheme.lower() not in ("http", "https"):
        return None, f"Invalid URL scheme '{parsed.scheme}'. Only http and https URLs are allowed."
    if not parsed.hostname:
        return None, "image_url missing valid hostname"
    if not is_safe_url(url):
        return None, "image_url targets a restricted, private, or non-routable address"

    return url, None


@api_bp.route("/manifestations/<int:manifestation_id>/map-attachments", methods=["POST"])
@require_auth
def add_map_attachment(manifestation_id: int) -> tuple[Response, int]:
    """Attach a map supplement (file upload or structured JSON metadata) to a manifestation."""
    head_guard = reject_if_federation_head_item_write()
    if head_guard is not None:
        return head_guard

    manifestation = db.session.get(Manifestation, manifestation_id)
    if not manifestation:
        return jsonify({"success": False, "error": "Manifestation not found"}), 404

    user_id = getattr(g, "user_id", None)
    user_obj = db.session.get(User, user_id) if user_id else None
    is_admin = any(role.name == "admin" for role in getattr(user_obj, "roles", [])) if user_obj else False
    has_perm = user_obj.has_permission(PermissionName.WRITE_METADATA) if user_obj else False
    user_owns = (
        db.session.execute(select(Item.id).where(Item.manifestation_id == manifestation.id, Item.owner_id == user_id)).first() is not None
        if user_id
        else False
    )

    if not (is_admin or has_perm or user_owns):
        return jsonify({"success": False, "error": "Forbidden"}), 403

    meta = dict(manifestation.meta or {})
    attachments = list(meta.get("map_attachments") or [])
    if len(attachments) >= MAX_MAP_ATTACHMENTS_PER_MANIFESTATION:
        return (
            jsonify(
                {
                    "success": False,
                    "error": f"Cannot exceed {MAX_MAP_ATTACHMENTS_PER_MANIFESTATION} map attachments per manifestation",
                }
            ),
            400,
        )

    image_url: str | None = None
    title: str = "Map Supplement"
    map_type: str = "fold_out_insert"
    scale: str | None = None
    projection: str | None = None

    if request.is_json or (request.content_type and "application/json" in request.content_type):
        data = request.get_json(silent=True) or {}
        title = data.get("title") or title
        map_type = data.get("type") or map_type
        image_url = data.get("image_url")
        scale = data.get("scale") or data.get("map_scale")
        projection = data.get("projection") or data.get("map_projection")
    else:
        title = request.form.get("title") or title
        map_type = request.form.get("type") or map_type
        scale = request.form.get("scale") or request.form.get("map_scale")
        projection = request.form.get("projection") or request.form.get("map_projection")
        image_url = request.form.get("image_url")

    # String bounds and sanitization
    title = str(title).strip()
    if not title:
        title = "Map Supplement"
    if len(title) > 200:
        return jsonify({"success": False, "error": "Title exceeds maximum length of 200 characters"}), 400
    if any(ord(c) < 32 or ord(c) == 127 for c in title):
        title = "".join(c for c in title if ord(c) >= 32 and ord(c) != 127).strip()

    if scale:
        scale = str(scale).strip()
        if len(scale) > 100:
            return jsonify({"success": False, "error": "Scale exceeds maximum length of 100 characters"}), 400
        if any(ord(c) < 32 or ord(c) == 127 for c in scale):
            scale = "".join(c for c in scale if ord(c) >= 32 and ord(c) != 127).strip()
        if not scale:
            scale = None

    if projection:
        projection = str(projection).strip()
        if len(projection) > 100:
            return jsonify({"success": False, "error": "Projection exceeds maximum length of 100 characters"}), 400
        if any(ord(c) < 32 or ord(c) == 127 for c in projection):
            projection = "".join(c for c in projection if ord(c) >= 32 and ord(c) != 127).strip()
        if not projection:
            projection = None

    attachment_id = str(uuid.uuid4())[:8]

    if not request.is_json:
        file = request.files.get("file") or request.files.get("image") or request.files.get("map")
        if file and file.filename:
            try:
                validate_upload_file(file)
                filename = secure_filename(f"manifestation_{manifestation_id}_map_{attachment_id}_{file.filename}")
                image_url = save_upload_image(file, subfolder="gallery", filename=filename)
            except ValueError as e:
                msg = str(e)
                return jsonify({"success": False, "error": msg}), (413 if "too large" in msg.lower() else 400)
            except (OSError, SyntaxError):
                return jsonify({"success": False, "error": "Invalid or corrupted image file"}), 400

    clean_img_url, img_err = _validate_map_attachment_url(image_url)
    if img_err:
        return jsonify({"success": False, "error": img_err}), 400
    image_url = clean_img_url

    if map_type not in ALLOWED_MAP_TYPES:
        return (
            jsonify(
                {
                    "success": False,
                    "error": f"Invalid map type '{map_type}'. Must be one of: {sorted(ALLOWED_MAP_TYPES)}",
                }
            ),
            400,
        )

    attachment = {
        "id": attachment_id,
        "title": title,
        "type": map_type,
        "image_url": image_url,
        "scale": scale,
        "projection": projection,
        "created_at": datetime.now(UTC).isoformat(),
    }

    attachments.append(attachment)
    meta["map_attachments"] = attachments
    meta["has_map"] = True
    if scale:
        meta["map_scale"] = scale
    if projection:
        meta["map_projection"] = projection

    manifestation.meta = meta
    flag_modified(manifestation, "meta")

    audit_entry = EntityAuditLog(
        entity_type="manifestation",
        entity_id=manifestation.id,
        actor_id=user_id,
        change_type="map_attachment_added",
        diff={"attachment": attachment},
    )
    db.session.add(audit_entry)
    db.session.commit()

    return jsonify({"success": True, "data": attachment}), 201


@api_bp.route("/manifestations/<int:manifestation_id>/map-attachments/<string:attachment_id>", methods=["DELETE"])
@require_auth
def delete_map_attachment(manifestation_id: int, attachment_id: str) -> tuple[Response, int]:
    """Remove a map supplement from a manifestation."""
    head_guard = reject_if_federation_head_item_write()
    if head_guard is not None:
        return head_guard

    manifestation = db.session.get(Manifestation, manifestation_id)
    if not manifestation:
        return jsonify({"success": False, "error": "Manifestation not found"}), 404

    user_id = getattr(g, "user_id", None)
    user_obj = db.session.get(User, user_id) if user_id else None
    is_admin = any(role.name == "admin" for role in getattr(user_obj, "roles", [])) if user_obj else False
    has_perm = user_obj.has_permission(PermissionName.WRITE_METADATA) if user_obj else False
    user_owns = (
        db.session.execute(select(Item.id).where(Item.manifestation_id == manifestation.id, Item.owner_id == user_id)).first() is not None
        if user_id
        else False
    )

    if not (is_admin or has_perm or user_owns):
        return jsonify({"success": False, "error": "Forbidden"}), 403

    meta = dict(manifestation.meta or {})
    attachments = list(meta.get("map_attachments") or [])
    updated_attachments = [a for a in attachments if str(a.get("id")) != attachment_id]

    if len(updated_attachments) == len(attachments):
        return jsonify({"success": False, "error": "Map attachment not found"}), 404

    is_standalone_map = (
        manifestation.format_type in ("cartographic_map", "atlas")
        or manifestation.format in ("cartographic_map", "atlas")
        or meta.get("format") in ("cartographic_map", "atlas")
    )

    meta["map_attachments"] = updated_attachments
    meta["has_map"] = bool(updated_attachments) or is_standalone_map
    manifestation.meta = meta
    flag_modified(manifestation, "meta")

    audit_entry = EntityAuditLog(
        entity_type="manifestation",
        entity_id=manifestation.id,
        actor_id=user_id,
        change_type="map_attachment_deleted",
        diff={"attachment_id": attachment_id},
    )
    db.session.add(audit_entry)
    db.session.commit()

    return jsonify({"success": True, "message": "Map attachment removed"}), 200


@api_bp.route("/manifestations/<int:manifestation_id>/regenerate-cover", methods=["POST"])
@require_auth
@require_permission(PermissionName.REGENERATE_COVER)
def regenerate_cover(manifestation_id: int) -> tuple[Response, int]:
    """Regenerate the cover through the full provider and LLM pipeline.

    Ignores the current cover entirely, unlike refetch which only refreshes
    metadata. Expensive, so it is permission-gated separately."""
    head_guard = reject_if_federation_head_item_write()
    if head_guard is not None:
        return head_guard

    manif = db.get_or_404(Manifestation, manifestation_id)
    manif.update_meta(cover_status="pending")
    db.session.commit()

    work = manif.expression.work if manif.expression else None
    title = work.title if work else "Unknown"
    work_authors = normalize_authors_list(work.meta.get("authors")) if (work and work.meta) else []
    author = work_authors[0] if work_authors else "Unknown"
    identifier = manif.resolved_identifier

    meta = manif.meta or {}
    description = meta.get("Description", "")
    categories = meta.get("Categories", [])
    genre = ", ".join(categories) if isinstance(categories, list) else str(categories)
    user_id = getattr(g, "user_id", None)
    user_id_str = str(user_id) if user_id else "anonymous"
    user_obj = db.session.get(User, user_id) if user_id else None
    llm_permissions = User.list_llm_permissions(user_obj)
    task_id = start_cover_processing(
        manif.id,
        identifier,
        title,
        author,
        user_id_str,
        llm_permissions=llm_permissions,
        description=description,
        genre=genre,
    )

    if task_id is None:
        # Queue unavailable: reset cover_status so the user can retry later.
        manif.update_meta(cover_status="failed")
        db.session.commit()

        from app.core.events import publish_transition_event
        from app.core.tasks import enqueue_fts_reindex

        enqueue_fts_reindex("manifestation", manif.id)
        publish_transition_event("manifestation_updated", {"manifestation_id": manif.id})
        return (
            jsonify({"success": False, "data": None, "error": "Background queue unavailable. Please try again later."}),
            503,
        )

    return (
        jsonify(
            {"success": True, "data": {"task_id": task_id, "message": "Cover regeneration scheduled", "status": "pending"}, "error": None}
        ),
        202,
    )


@api_bp.route("/manifestations/<int:manifestation_id>/refetch-cover", methods=["POST"])
@require_auth
@require_permission(PermissionName.REFETCH_COVER)
def refetch_cover(manifestation_id: int) -> tuple[Response, int]:
    """Re-fetch a cover from providers without invoking the LLM tiers.

    Cheaper than :func:`regenerate_cover`: it retries only the provider lookups, so
    it does not spend money when a provider image was merely missing."""
    head_guard = reject_if_federation_head_item_write()
    if head_guard is not None:
        return head_guard

    manif = db.get_or_404(Manifestation, manifestation_id)
    manif.update_meta(cover_status="pending")
    db.session.commit()

    work = manif.expression.work if manif.expression else None
    title = work.title if work else "Unknown"
    work_authors = normalize_authors_list(work.meta.get("authors")) if (work and work.meta) else []
    author = work_authors[0] if work_authors else "Unknown"
    identifier = manif.resolved_identifier

    meta = manif.meta or {}
    description = meta.get("Description", "")
    categories = meta.get("Categories", [])
    genre = ", ".join(categories) if isinstance(categories, list) else str(categories)
    user_id = getattr(g, "user_id", None)
    user_id_str = str(user_id) if user_id else "anonymous"

    # Disable LLM options to force fetching from upstream metadata sources only
    llm_permissions = {
        "allow_generate_cover": False,
        "allow_cloud_llm": False,
    }

    task_id = start_cover_processing(
        manif.id,
        identifier,
        title,
        author,
        user_id_str,
        llm_permissions=llm_permissions,
        description=description,
        genre=genre,
    )

    if task_id is None:
        manif.update_meta(cover_status="failed")
        db.session.commit()

        enqueue_fts_reindex("manifestation", manif.id)
        publish_transition_event("manifestation_updated", {"manifestation_id": manif.id})
        return (
            jsonify({"success": False, "data": None, "error": "Background queue unavailable. Please try again later."}),
            503,
        )

    return (
        jsonify({"success": True, "data": {"task_id": task_id, "message": "Cover refetch scheduled", "status": "pending"}, "error": None}),
        202,
    )


@api_bp.route("/manifestations/<int:manifestation_id>/cover-status", methods=["GET"])
@require_auth
def get_cover_status(manifestation_id: int):
    """Polling endpoint for async cover generation task."""
    task_id = request.args.get("task_id")
    if not task_id:
        # Fallback to DB status if no specific task ID provided
        m = db.session.get(Manifestation, manifestation_id)
        if not m:
            return jsonify({"success": False, "data": None, "error": "Manifestation not found"}), 404
        return (
            jsonify(
                {
                    "success": True,
                    "data": {
                        "cover_url": m.cover_url,
                        "status": m.meta.get("cover_status") if m.meta else None,
                    },
                    "error": None,
                }
            ),
            200,
        )

    from app.core.tasks import get_task_result

    user_id = getattr(g, "user_id", None)
    result = get_task_result(task_id, user_id=str(user_id) if user_id else None)

    if not result:
        return jsonify({"success": False, "data": None, "error": "Task not found"}), 404

    status = result.get("status")
    if status == "completed":
        m = db.session.get(Manifestation, manifestation_id)
        return (
            jsonify(
                {
                    "success": True,
                    "data": {
                        "cover_url": m.cover_url if m else None,
                        "status": "ready",
                    },
                    "error": None,
                }
            ),
            200,
        )

    if status == "failed":
        return (
            jsonify({"success": False, "data": {"status": status}, "error": result.get("error") or "Cover processing failed"}),
            200,
        )

    return (
        jsonify(
            {
                "success": True,
                "data": {"status": status, "error": result.get("error")},
                "error": None,
            }
        ),
        202,
    )


@api_bp.route("/manifestations/<int:manifestation_id>", methods=["DELETE"])
@require_auth
@require_permission(PermissionName.DELETE_MANIFESTATION)
def delete_manifestation(manifestation_id: int) -> tuple[Response, int]:
    """Delete a manifestation and every item referencing it.

    Destructive and cascade-heavy, so it is admin-only and the response reports what
    was removed. Items are deleted with the manifestation because an item cannot
    exist without one."""
    head_guard = reject_if_federation_head_item_write()
    if head_guard is not None:
        return head_guard

    manif = db.session.get(Manifestation, manifestation_id)
    if not manif:
        return jsonify({"success": False, "data": None, "error": "Manifestation not found"}), 404

    work_id = manif.expression.work_id if (manif.expression and manif.expression.work_id) else None

    try:
        # Manually nullify scan telemetry to avoid ForeignKeyViolation on delete
        from sqlalchemy import update

        from app.db.models import ScanTelemetry

        db.session.execute(update(ScanTelemetry).where(ScanTelemetry.manifestation_id == manifestation_id).values(manifestation_id=None))

        db.session.delete(manif)
        db.session.commit()

        if work_id:
            enqueue_fts_reindex("work", work_id)
        publish_transition_event("manifestation_deleted", {"manifestation_id": manifestation_id})
        return jsonify({"success": True, "data": {"id": manifestation_id}, "error": None}), 200
    except (db.exc.SQLAlchemyError, db.exc.DBAPIError) as e:
        db.session.rollback()
        err_msg = str(e).lower()
        if "roadmap_items" in err_msg or "fk_roadmap_items" in err_msg or "foreign key" in err_msg:
            return (
                jsonify(
                    {
                        "success": False,
                        "data": None,
                        "error": "Manifestation cannot be deleted because it is referenced by a reading roadmap. Remove the roadmap entry first.",
                        "code": 409,
                    }
                ),
                409,
            )
        logger.exception("Failed to delete manifestation")
        return jsonify({"success": False, "data": None, "error": "Unable to delete manifestation"}), 500


@api_bp.route("/manifestations/<int:manifestation_id>/semantic-links", methods=["GET"])
@optional_auth
def get_manifestation_semantic_links(manifestation_id: int) -> tuple[Response, int]:
    """Fetch grouped Linked Open Data links for a manifestation and its parent work."""
    from app.core.lod_linking_service import get_manifestation_semantic_links_dict

    manif = db.session.get(Manifestation, manifestation_id)
    if not manif:
        return jsonify({"success": False, "data": None, "error": "Manifestation not found"}), 404

    data = get_manifestation_semantic_links_dict(manifestation_id)
    return jsonify({"success": True, "data": data, "error": None}), 200


@api_bp.route("/manifestations/<int:manifestation_id>/semantic-links/relink", methods=["POST"])
@require_auth
@require_permission(PermissionName.WRITE_METADATA)
def trigger_manifestation_semantic_relink(manifestation_id: int) -> tuple[Response, int]:
    """Trigger an on-demand asynchronous background LOD reconciliation task.

    Custodian-scoped, not merely authenticated. The task reaches out to
    DBpedia, GeoNames and WordNet, so this is an egress trigger: left open to
    any signed-in user it lets one standard account schedule outbound lookups
    against every manifestation id in the instance. That is the same
    amplification the SSRF egress allowlist exists to prevent, reached from the
    inside instead of the outside. `write:metadata` matches the duplicate-review
    endpoints, which mutate the same catalog.
    """
    head_guard = reject_if_federation_head_item_write()
    if head_guard is not None:
        return head_guard

    manif = db.session.get(Manifestation, manifestation_id)
    if not manif:
        return jsonify({"success": False, "data": None, "error": "Manifestation not found"}), 404

    from app.core.tasks import link_manifestation_lod_task

    try:
        task = link_manifestation_lod_task.delay(manifestation_id)
        task_id = str(task.id)
    except (KombuError, RedisError, OSError, RuntimeError, ConnectionError) as exc:
        logger.warning("Failed to enqueue LOD relink task for manifestation %d: %s", manifestation_id, exc)
        return (
            jsonify(
                {
                    "success": False,
                    "data": None,
                    "error": "Task queue unavailable; LOD linking could not be scheduled",
                }
            ),
            503,
        )

    return (
        jsonify(
            {
                "success": True,
                "data": {
                    "task_id": task_id,
                    "message": "Background LOD linking scheduled",
                    "status": "pending",
                },
                "error": None,
            }
        ),
        202,
    )


def _is_valid_manifestation_semantic_link(manif: Any, link: Any) -> bool:
    """Return True when ``link`` belongs to ``manif`` or its FRBR/Contributor graph."""
    if link.entity_type == "manifestation":
        return bool(link.entity_id == manif.id)
    if link.entity_type == "expression":
        return bool(manif.expression_id is not None and link.entity_id == manif.expression_id)
    work_id = manif.expression.work_id if manif.expression else None
    if link.entity_type == "work":
        return bool(work_id is not None and link.entity_id == work_id)
    if link.entity_type == "contributor":
        contributor_ids: set[int] = {mc.contributor_id for mc in (manif.contributions or []) if mc.contributor_id}
        if manif.expression:
            contributor_ids.update(ec.contributor_id for ec in (manif.expression.contributions or []) if ec.contributor_id)
            if manif.expression.work:
                contributor_ids.update(wc.contributor_id for wc in (manif.expression.work.contributions or []) if wc.contributor_id)
        return link.entity_id in contributor_ids
    return False


@api_bp.route("/manifestations/<int:manifestation_id>/semantic-links/<int:link_id>", methods=["PATCH"])
@require_auth
@require_permission(PermissionName.WRITE_METADATA)
def update_manifestation_semantic_link(manifestation_id: int, link_id: int) -> tuple[Response, int]:
    """Accept or reject a suggested semantic link associated with a manifestation hierarchy.

    Requires `write:metadata`. Payload must specify `status: 'accepted' | 'rejected'`.
    """
    head_guard = reject_if_federation_head_item_write()
    if head_guard is not None:
        return head_guard

    from app.db.core import EntityAuditLog, SemanticLink

    manif = db.session.get(Manifestation, manifestation_id)
    if not manif:
        return jsonify({"success": False, "data": None, "error": "Manifestation not found"}), 404

    link = db.session.get(SemanticLink, link_id)
    if not link:
        return jsonify({"success": False, "data": None, "error": "Semantic link not found"}), 404

    if not _is_valid_manifestation_semantic_link(manif, link):
        return jsonify({"success": False, "data": None, "error": "Link does not belong to this entity"}), 400

    payload = request.get_json(silent=True) or {}
    new_status = payload.get("status")
    if new_status not in ("accepted", "rejected"):
        return jsonify({"success": False, "data": None, "error": "Invalid status. Must be 'accepted' or 'rejected'"}), 400

    old_status = link.status
    link.status = new_status
    if new_status == "accepted":
        link.verified = True

    actor_id = getattr(g, "user_id", None)
    audit_entry = EntityAuditLog(
        entity_type=link.entity_type,
        entity_id=link.entity_id,
        actor_id=actor_id,
        change_type=f"semantic_link_{new_status}",
        diff={
            "link_id": link.id,
            "authority": link.authority,
            "external_uri": link.external_uri,
            "old_status": old_status,
            "new_status": new_status,
        },
    )
    db.session.add(audit_entry)
    db.session.commit()

    return jsonify({"success": True, "data": link.to_dict(), "error": None}), 200


@api_bp.route("/manifestations/<int:manifestation_id>/semantic-links/<int:link_id>", methods=["DELETE"])
@require_auth
@require_permission(PermissionName.WRITE_METADATA)
def delete_manifestation_semantic_link(manifestation_id: int, link_id: int) -> tuple[Response | str, int]:
    """Dismiss or delete an incorrect semantic link associated with a manifestation hierarchy.

    Requires `write:metadata`: this is a catalog mutation, and a standard user
    who can reach it can remove links the reconciler established from any
    manifestation, not only their own.
    """
    head_guard = reject_if_federation_head_item_write()
    if head_guard is not None:
        return head_guard

    from app.db.core import EntityAuditLog, SemanticLink

    manif = db.session.get(Manifestation, manifestation_id)
    if not manif:
        return jsonify({"success": False, "data": None, "error": "Manifestation not found"}), 404

    link = db.session.get(SemanticLink, link_id)
    if not link:
        return jsonify({"success": False, "data": None, "error": "Semantic link not found"}), 404

    if not _is_valid_manifestation_semantic_link(manif, link):
        return jsonify({"success": False, "data": None, "error": "Link does not belong to this entity"}), 400

    actor_id = getattr(g, "user_id", None)
    audit_entry = EntityAuditLog(
        entity_type=link.entity_type,
        entity_id=link.entity_id,
        actor_id=actor_id,
        change_type="semantic_link_deleted",
        diff={
            "link_id": link.id,
            "authority": link.authority,
            "external_uri": link.external_uri,
            "old_status": link.status,
            "new_status": "deleted",
        },
    )
    db.session.add(audit_entry)
    db.session.delete(link)
    db.session.commit()
    return "", 204


@api_bp.route("/semantic-links", methods=["GET"])
@optional_auth
def get_semantic_links_by_entity() -> tuple[Response, int]:
    """Fetch grouped semantic links for a Work, Expression, Manifestation, or Contributor."""
    from app.core.lod_linking_service import SemanticLinkError, get_entity_semantic_links_dict

    entity_type = (request.args.get("entity_type") or "").strip().lower()
    raw_id = request.args.get("entity_id")
    if not entity_type or raw_id is None:
        return (
            jsonify(
                {
                    "success": False,
                    "data": None,
                    "error": "entity_type and entity_id query parameters are required",
                    "code": 400,
                }
            ),
            400,
        )
    try:
        entity_id = int(raw_id)
    except ValueError:
        return jsonify({"success": False, "data": None, "error": "entity_id must be a positive integer", "code": 400}), 400

    try:
        data = get_entity_semantic_links_dict(entity_type, entity_id)
    except SemanticLinkError as exc:
        return jsonify({"success": False, "data": None, "error": str(exc), "code": exc.status_code}), exc.status_code

    return jsonify({"success": True, "data": data, "error": None}), 200


@api_bp.route("/semantic-links", methods=["POST"])
@require_auth
@require_permission(PermissionName.WRITE_METADATA)
def create_manual_semantic_link_route() -> tuple[Response, int]:
    """Attach a manually verified LOD authority URI or custom reference URL onto an FRBR/Contributor entity."""
    from app.core.lod_linking_service import SemanticLinkError, create_manual_semantic_link

    head_guard = reject_if_federation_head_item_write()
    if head_guard is not None:
        return head_guard

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return invalid_json_payload_response()

    actor_id = getattr(g, "user_id", None)
    try:
        link = create_manual_semantic_link(
            entity_type=payload.get("entity_type"),
            entity_id=payload.get("entity_id"),
            authority=payload.get("authority"),
            external_uri=payload.get("external_uri"),
            pref_label=payload.get("pref_label"),
            actor_id=actor_id,
        )
    except SemanticLinkError as exc:
        return jsonify({"success": False, "data": None, "error": str(exc), "code": exc.status_code}), exc.status_code

    return jsonify({"success": True, "data": link.to_dict(), "error": None}), 201


@api_bp.route("/semantic-links/<int:link_id>", methods=["DELETE"])
@require_auth
@require_permission(PermissionName.WRITE_METADATA)
def delete_semantic_link_route(link_id: int) -> tuple[Response | str, int]:
    """Delete a manual or automated SemanticLink by ID."""
    from app.core.lod_linking_service import SemanticLinkError, delete_semantic_link_by_id

    head_guard = reject_if_federation_head_item_write()
    if head_guard is not None:
        return head_guard

    actor_id = getattr(g, "user_id", None)
    try:
        delete_semantic_link_by_id(link_id, actor_id=actor_id)
    except SemanticLinkError as exc:
        return jsonify({"success": False, "data": None, "error": str(exc), "code": exc.status_code}), exc.status_code

    return "", 204


@api_bp.route("/manifestations/<int:manifestation_id>/cover/refetch", methods=["POST"])
@require_auth
@require_permission(PermissionName.EDIT_COVER)
@limiter.limit("20 per minute", override_defaults=True)
def refetch_manifestation_real_cover_route(manifestation_id: int) -> tuple[Response, int]:
    """Refetch a real authoritative cover for a missing, placeholder, or AI-generated cover (C165)."""
    from app.core.cover_recheck_service import classify_cover_recheck_tier, refetch_manifestation_real_cover

    head_guard = reject_if_federation_head_item_write()
    if head_guard is not None:
        return head_guard

    manif = db.session.get(Manifestation, manifestation_id)
    if manif is None:
        return jsonify({"success": False, "data": None, "error": "Manifestation not found", "code": 404}), 404

    if classify_cover_recheck_tier(manif) is None:
        return (
            jsonify(
                {
                    "success": False,
                    "data": None,
                    "error": "Manifestation already has a user-uploaded or authoritative provider cover",
                    "code": 409,
                }
            ),
            409,
        )

    actor_id = getattr(g, "user_id", None)
    outcome = refetch_manifestation_real_cover(manif, actor_id=actor_id)
    return (
        jsonify(
            {
                "success": True,
                "data": {
                    "manifestation_id": manif.id,
                    "outcome": outcome,
                    "cover_url": manif.cover_url,
                    "cover_source": (manif.meta or {}).get("cover_source"),
                },
                "error": None,
            }
        ),
        200,
    )
