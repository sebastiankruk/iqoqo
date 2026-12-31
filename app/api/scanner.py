"""Handles Barcode lookups and Vision-based metadata extraction."""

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
import copy
import hashlib
import io
import logging
import re
import uuid
from dataclasses import dataclass
from typing import Any

from flask import Response, current_app, g, jsonify, request
from PIL import Image
from pydantic import ValidationError
from sqlalchemy import or_, select
from sqlalchemy.exc import SQLAlchemyError

from app.api.core import api_bp, invalid_json_payload_response
from app.api.decorators import require_auth, require_permission
from app.api.federation_guard import reject_if_federation_head_item_write
from app.api.schemas import ScanBarcodeSchema
from app.core.ingest import IngestService
from app.core.limiter import limiter
from app.core.permissions import PermissionName
from app.core.tasks import get_task_result, submit_task
from app.core.wishlist_service import fulfill_wishlist_intent_for_manifestation, upsert_wishlist_intent_for_manifestation
from app.db.models import Expression, Item, Manifestation, ScanTelemetry, User, Work, db
from app.strategies import LookupStrategyFactory
from app.utils.covers import start_cover_processing
from app.utils.discogs import fetch_discogs_by_id, fetch_discogs_candidates
from app.utils.issn import parse_issn_or_977
from app.utils.vision import extract_metadata_from_cover

logger = logging.getLogger(__name__)

# Maximum allowed upload size for cover images (10 MB) and safe pixel bound (100 MP)
_MAX_COVER_SIZE = 10 * 1024 * 1024  # 10 MB
_MAX_COVER_PIXELS = 100_000_000  # 100 MP (supports 50MP+ phone camera photos)
_ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "webp"}


def _read_bounded(file_storage, max_bytes: int) -> bytes | None:
    """Read at most *max_bytes* from *file_storage*.

    Reads exactly ``max_bytes + 1`` bytes in a single call so that the result
        fits in one allocation and we can detect an oversized payload without
        buffering the whole stream first.

    Returns:
        The raw bytes when the payload is within the limit, or ``None`` when it
        exceeds *max_bytes*.
    """
    buf = file_storage.read(max_bytes + 1)
    return None if len(buf) > max_bytes else buf


def _record_scan_telemetry(
    barcode: str | None,
    format_hint: str | None,
    provider: str,
    status: str,
    manifestation_id: int | None = None,
    raw_request_url: str | None = None,
) -> None:
    """Helper to persist a scan-lookup record safely."""
    try:
        effective_barcode = barcode
        effective_status = status
        if barcode and len(barcode) > 128:
            current_app.logger.warning("Barcode too long (%d chars), recording truncated telemetry", len(barcode))
            effective_barcode = f"{barcode[:120]}...({len(barcode)})"
            effective_status = "rejected_oversized"

        # Create a savepoint to prevent rollback of outer transactions
        with db.session.begin_nested():
            telemetry = ScanTelemetry(
                barcode=effective_barcode,
                format_hint=format_hint,
                provider=provider,
                status=effective_status,
                manifestation_id=manifestation_id,
                raw_request_url=raw_request_url,
            )
            db.session.add(telemetry)
        db.session.commit()
    except Exception:  # pylint: disable=broad-except
        # The savepoint is automatically rolled back, main transaction is safe
        current_app.logger.exception("Failed to record scan telemetry")


def _get_manifestation_filters(code: str):
    """Unified filters to find manifestation by ANY identifier."""
    from app.core.barcode_resolver import get_manifestation_filters

    return get_manifestation_filters(code)


def _serialize_serial_issue_summary(m: Manifestation) -> dict[str, Any]:
    """Serialize one existing issue Manifestation for serial scan disambiguation."""
    meta = m.meta if isinstance(m.meta, dict) else {}
    return {
        "manifestation_id": m.id,
        "title": m.title,
        "issue_number": m.issue_number,
        "cumulative_issue_number": m.cumulative_issue_number,
        "volume": m.volume,
        "publication_year": m.publication_year,
        "publication_month": m.publication_month,
        "ean": m.ean,
        "ean_addon": m.ean_addon,
        "full_barcode": m.full_barcode,
        "cover_headline": meta.get("cover_headline"),
        "cover_url": m.cover_url or meta.get("cover_url"),
    }


def _build_serial_disambiguation_payload(parsed_serial: dict[str, Any], raw_query: str) -> dict[str, Any]:
    """Resolve parent F18 Serial Work and existing issues without auto-picking an arbitrary issue."""
    issn = parsed_serial.get("issn")
    ean = parsed_serial.get("ean")

    parent_work: Work | None = None
    if issn:
        parent_work = db.session.execute(select(Work).where(Work.issn == issn)).scalars().first()
    if parent_work is None and ean:
        parent_work = (
            db.session.execute(
                select(Work)
                .join(Expression, Expression.work_id == Work.id)
                .join(Manifestation, Manifestation.expression_id == Expression.id)
                .where(Manifestation.ean == ean, Work.work_kind == "serial")
            )
            .scalars()
            .first()
        )

    existing_manifestations: list[Manifestation] = []
    if parent_work is not None:
        existing_manifestations = list(
            db.session.execute(
                select(Manifestation)
                .join(Expression, Manifestation.expression_id == Expression.id)
                .where(Expression.work_id == parent_work.id)
                .order_by(
                    Manifestation.publication_year.asc().nullslast(),
                    Manifestation.publication_month.asc().nullslast(),
                    Manifestation.issue_number.asc().nullslast(),
                    Manifestation.id.asc(),
                )
            )
            .scalars()
            .all()
        )
    elif ean:
        existing_manifestations = list(
            db.session.execute(
                select(Manifestation)
                .where(Manifestation.ean == ean)
                .order_by(
                    Manifestation.publication_year.asc().nullslast(),
                    Manifestation.publication_month.asc().nullslast(),
                    Manifestation.id.asc(),
                )
            )
            .scalars()
            .all()
        )

    resolved_title = parent_work.title if parent_work else ""
    resolved_publisher: str | None = (parent_work.meta or {}).get("publisher") if parent_work and parent_work.meta else None
    data_source = "database" if parent_work else "serial_parser"

    if parent_work is None:
        from app.strategies.serials import SerialLookupStrategy

        ext_meta, ext_provider = SerialLookupStrategy().lookup(raw_query)
        if isinstance(ext_meta, dict):
            resolved_title = str(ext_meta.get("title") or ext_meta.get("Title") or "").strip()
            resolved_publisher = ext_meta.get("publisher") or resolved_publisher
            data_source = ext_provider or data_source

    work_payload = (
        {
            "id": parent_work.id,
            "title": parent_work.title,
            "issn": parent_work.issn or issn,
            "eissn": parent_work.eissn,
            "work_kind": parent_work.work_kind or "serial",
            "publisher": resolved_publisher,
        }
        if parent_work
        else None
    )

    prefill = {
        "title": resolved_title,
        "issn": issn,
        "ean": ean,
        "publisher": resolved_publisher,
        "work_kind": "serial",
        "format": "magazine",
        "format_type": "magazine",
    }

    return {
        "status": "serial_disambiguation",
        "serial_disambiguation": True,
        "already_in_db": bool(existing_manifestations),
        "already_in_collection": False,
        "identifier": raw_query,
        "issn": issn,
        "ean": ean,
        "work_kind": "serial",
        "format": "magazine",
        "title": resolved_title or (f"ISSN {issn}" if issn else raw_query),
        "publisher": resolved_publisher,
        "data_source": data_source,
        "work": work_payload,
        "existing_issues": [_serialize_serial_issue_summary(m) for m in existing_manifestations],
        "prefill": prefill,
    }


def _find_locally(code: str) -> Manifestation | None:
    """Unified helper to find manifestation by identifier or item local barcode."""
    from app.core.barcode_resolver import find_manifestation_locally

    return find_manifestation_locally(code, user_id=getattr(g, "user_id", None))


def _ingest_by_hint(barcode: str, category_hint: str | None, format_hint: str | None) -> Manifestation:
    """Waterfall helper to ingest based on format hint."""
    from app.core.barcode_resolver import ingest_by_hint

    return ingest_by_hint(barcode, category_hint, format_hint)


@api_bp.route("/lookup/<query>", methods=["GET"])
@api_bp.route("/scanner/preview/<query>", methods=["GET"])
@require_auth
@limiter.limit("30 per minute", override_defaults=True)
def lookup_barcode_preview(query: str) -> Response | tuple[Response, int]:
    """Generic identifier lookup for preview (barcode, ISBN, or name hash)."""
    # Enforce query length cap to prevent upstream API quota exhaustion
    MAX_QUERY_LENGTH = 128
    query = re.sub(r"[\x00-\x1f\x7f-\x9f]", "", query)  # Strip control characters
    if len(query) > MAX_QUERY_LENGTH:
        return jsonify({"error": f"Query too long (max {MAX_QUERY_LENGTH} characters)"}), 400

    format_hint = request.args.get("format")

    # Heuristic: if query has spaces or no digits, treat as name and hash it
    is_barcode = any(char.isdigit() for char in query) and " " not in query
    canonical_id = query

    if not is_barcode:
        # Create deterministic hash for name-lookup
        normalized_name = query.strip().lower()
        canonical_id = hashlib.sha256(normalized_name.encode()).hexdigest()[:16]
        current_app.logger.debug(f"Hashed search '{query}' to {canonical_id}")

    # Special-case GS1 977 periodical barcodes and ISSNs before generic EAN lookups
    # so bare 13-digit 977 codes never auto-match an arbitrary existing issue.
    cleaned_query = query.strip()
    parsed_serial = parse_issn_or_977(cleaned_query) if is_barcode else None
    if parsed_serial is not None and not parsed_serial.get("full_barcode"):
        disambig_payload = _build_serial_disambiguation_payload(parsed_serial, cleaned_query)
        _record_scan_telemetry(cleaned_query, format_hint or "magazine", "serial_disambiguation", "success")
        return jsonify({"success": True, "data": disambig_payload, "error": None}), 200

    # Check DB first
    if parsed_serial is not None and parsed_serial.get("full_barcode"):
        stmt_manifestations = select(Manifestation).join(Expression).filter(Manifestation.full_barcode == parsed_serial["full_barcode"])
    else:
        stmt_manifestations = select(Manifestation).join(Expression).filter(or_(*_get_manifestation_filters(canonical_id)))

    from app.core.taxonomy import FORMAT_ALIAS_TO_CATEGORY

    is_lego_gs1 = len(cleaned_query) == 13 and cleaned_query.startswith("570201")
    if is_lego_gs1:
        category_hint = "lego"
    elif parsed_serial is not None or format_hint == "magazine":
        category_hint = "magazine"
    else:
        category_hint = FORMAT_ALIAS_TO_CATEGORY.get(format_hint) if format_hint else None

    # Filter by format if hint is provided to avoid cross-media collisions
    if category_hint and parsed_serial is None:
        effective_ct = "text" if category_hint == "magazine" else category_hint
        stmt_manifestations = stmt_manifestations.filter(Expression.content_type == effective_ct)

    all_manifestations = db.session.execute(stmt_manifestations).scalars().all()
    matched_item: Item | None = None
    if not all_manifestations:
        user_id = getattr(g, "user_id", None)
        if user_id:
            stmt = select(Item).where(Item.local_barcode == query.strip(), Item.owner_id == user_id)
            matched_item = db.session.execute(stmt).scalars().first()
            if matched_item and matched_item.manifestation:
                all_manifestations = [matched_item.manifestation]

    manifestation = all_manifestations[0] if all_manifestations else None

    if manifestation and manifestation.meta:
        # Check if we have multiple candidates
        candidates = []
        if len(all_manifestations) > 1:
            user_id = getattr(g, "user_id", None)
            # Fetch all items owned by user for these manifestations in one go
            m_ids = [m.id for m in all_manifestations]
            user_items = db.session.execute(select(Item).filter(Item.manifestation_id.in_(m_ids), Item.owner_id == user_id)).scalars().all()
            owned_ids = {i.manifestation_id: i.id for i in user_items}

            for m in all_manifestations:
                if not m.meta:
                    continue
                cand = dict(m.meta)
                cand = _normalize_preview_meta(cand, format_hint)
                cand["manifestation_id"] = m.id
                cand["already_in_db"] = True
                cand["already_in_collection"] = m.id in owned_ids
                cand["item_id"] = owned_ids.get(m.id)
                candidates.append(cand)

        data = dict(manifestation.meta)
        data = _normalize_preview_meta(data, format_hint)

        # If the DB metadata is hopelessly broken (legacy ingest bug),
        # pretend we didn't find it so we can re-fetch rich data from external APIs.
        if data.get("title") == "Unknown Title" and not data.get("author"):
            manifestation = None
        else:
            data["manifestation_id"] = manifestation.id
            data["already_in_db"] = True
            # Show the original human-readable query, not the internal hash
            data["identifier"] = query
            if candidates:
                data["candidates"] = candidates

            # Check if user owns it
            user_id = getattr(g, "user_id", None)
            item = db.session.execute(select(Item).filter_by(manifestation_id=manifestation.id, owner_id=user_id)).scalars().first()
            data["already_in_collection"] = item is not None or matched_item is not None
            data["item_id"] = item.id if item else (matched_item.id if matched_item else None)
            if matched_item:
                data["local_barcode"] = matched_item.local_barcode

            _record_scan_telemetry(canonical_id, format_hint, "database", "success", manifestation.id)
            return jsonify({"success": True, "data": data, "error": None}), 200

    barcode = query if not is_barcode else canonical_id

    # For non-barcode text queries, fetch candidates based on format
    if not is_barcode:
        candidates = []
        if category_hint == "music" or format_hint in (None, ""):
            candidates.extend(fetch_discogs_candidates(query, max_results=10))

        if category_hint in ("text", "book") or format_hint in ("book", "text", None, ""):
            from app.utils.allegro import fetch_allegro_candidates
            from app.utils.isbn import fetch_google_books_candidates

            gb_cands = fetch_google_books_candidates(query, max_results=10)
            candidates.extend(gb_cands)
            if len(candidates) < 10:
                allegro_cands = fetch_allegro_candidates(query, max_results=10 - len(candidates))
                candidates.extend(allegro_cands)

        if (
            category_hint == "lego"
            or format_hint in ("lego", "construction_set")
            or (format_hint in (None, "") and "lego" in query.lower())
        ):
            from app.strategies.lego import LegoLookupStrategy

            lego_strategy = LegoLookupStrategy()
            candidates.extend(lego_strategy.lookup_candidates(query, max_results=10))

        if len(candidates) >= 1:
            normalized_candidates = [_normalize_preview_meta(copy.deepcopy(c), format_hint) for c in candidates]
            for cand in normalized_candidates:
                cand.setdefault("data_source", "search")
                if "already_in_collection" not in cand:
                    cand["already_in_collection"] = False
                if "item_id" not in cand:
                    cand["item_id"] = None
            response_data = copy.deepcopy(normalized_candidates[0])
            response_data["candidates"] = normalized_candidates
            response_data["identifier"] = query
            response_data["already_in_collection"] = False
            response_data["item_id"] = None
            response_data["data_source"] = response_data.get("data_source", "search")
            _record_scan_telemetry(query, format_hint, "search", "success")
            return jsonify({"success": True, "data": response_data, "error": None}), 200

    # Leverage the Strategy Pattern for format-specific metadata lookups
    # (e.g., ISBN for books, UPC for music/movies, BGG for games, Rebrickable/Allegro for LEGO)
    if is_lego_gs1 or (len(barcode) == 13 and barcode.startswith("570201")):
        effective_category = "lego"
    else:
        effective_category = category_hint
    strategy = LookupStrategyFactory.get_strategy(effective_category)
    meta, provider = strategy.lookup(barcode, query)

    if not meta:
        _record_scan_telemetry(barcode, format_hint, provider=format_hint or "unknown", status="failed")
        return jsonify({"success": False, "data": None, "error": f"No metadata found for barcode {barcode}"}), 404

    candidates_list = meta.pop("candidates", None)
    meta = _normalize_preview_meta(meta, format_hint)
    if candidates_list and isinstance(candidates_list, list):
        meta["candidates"] = [_normalize_preview_meta(copy.deepcopy(c), format_hint) for c in candidates_list]

    # Add identifier to meta
    meta["identifier"] = query
    meta["already_in_collection"] = False

    # Auto-save to catalog so the user never has to click an extra button.
    manifestation_id: int | None = None
    try:
        meta_to_store = {k: v for k, v in meta.items() if k not in ("already_in_collection", "item_id", "candidates", "already_in_db")}
        if not is_barcode and canonical_id:
            meta_to_store["hash_id"] = canonical_id
        if is_barcode and canonical_id and "barcode" not in meta_to_store:
            meta_to_store["barcode"] = canonical_id
        saved = IngestService.ingest_from_meta(meta_to_store)
        manifestation_id = saved.id
    except Exception:  # pylint: disable=broad-except
        current_app.logger.debug("Auto-save to catalog skipped (manifestation may already exist or error occurred)")
        # Try finding it in case it already exists
        existing = _find_locally(canonical_id)
        if existing:
            manifestation_id = existing.id

    meta["manifestation_id"] = manifestation_id

    # Check collection ownership with the now-known manifestation_id
    if manifestation_id:
        user_id = getattr(g, "user_id", None)
        item = db.session.execute(select(Item).filter_by(manifestation_id=manifestation_id, owner_id=user_id)).scalars().first()
        meta["already_in_collection"] = item is not None
        meta["item_id"] = item.id if item else None

    # Record successful external lookup
    _record_scan_telemetry(barcode, format_hint, provider=provider or "external", status="success", manifestation_id=manifestation_id)

    return jsonify({"success": True, "data": meta, "error": None}), 200


def _normalize_preview_meta(meta: dict[str, Any], format_hint: str | None = None) -> dict[str, Any]:
    """Normalize metadata from external providers for the frontend preview."""
    # 1. Title
    if "title" not in meta:
        meta["title"] = meta.get("Title") or meta.get("title") or "Unknown Title"

    # 2. Authors list
    raw_authors = meta.get("Authors") or meta.get("authors")
    normalized_authors: list[str] = []
    if isinstance(raw_authors, list):
        for a in raw_authors:
            if isinstance(a, dict):
                name = a.get("name")
                if name:
                    normalized_authors.append(str(name))
            elif a:
                normalized_authors.append(str(a))
    elif isinstance(raw_authors, str) and raw_authors:
        normalized_authors.append(raw_authors)
    elif isinstance(raw_authors, dict):
        name = raw_authors.get("name")
        if name:
            normalized_authors.append(str(name))

    if normalized_authors:
        meta["Authors"] = normalized_authors
    else:
        meta.pop("Authors", None)
    meta.pop("authors", None)

    # 3. Resolve single "author" string
    if "author" not in meta or not meta["author"]:
        potential_author = (
            meta.get("artist")
            or meta.get("Artist")
            or meta.get("director")
            or meta.get("Director")
            or meta.get("designer")
            or meta.get("Designer")
            or meta.get("manufacturer")
            or meta.get("brand")
        )
        if not potential_author and normalized_authors:
            potential_author = normalized_authors[0]

        if isinstance(potential_author, dict):
            meta["author"] = potential_author.get("name")
        elif potential_author:
            meta["author"] = str(potential_author)
        else:
            meta["author"] = None
    elif isinstance(meta["author"], dict):
        meta["author"] = meta["author"].get("name")
    else:
        meta["author"] = str(meta["author"])

    # 4. Cover URL
    if "cover_url" not in meta or not meta["cover_url"]:
        cover_val = meta.get("cover_url") or meta.get("thumb") or meta.get("cover") or meta.get("thumbnail")
        if isinstance(cover_val, dict):
            meta["cover_url"] = cover_val.get("large") or cover_val.get("medium") or cover_val.get("small")
        elif isinstance(cover_val, list) and len(cover_val) > 0:
            meta["cover_url"] = cover_val[0]
        else:
            meta["cover_url"] = cover_val

    # 5. Format
    has_lego_set_num = bool(
        (isinstance(meta.get("set_number"), str) and meta["set_number"].strip())
        or (isinstance(meta.get("set_num"), str) and meta["set_num"].strip())
        or (isinstance(meta.get("set_number"), (int, float)) and not isinstance(meta.get("set_number"), bool))
        or (isinstance(meta.get("set_num"), (int, float)) and not isinstance(meta.get("set_num"), bool))
    )
    non_lego_hints = {"video", "movie", "book", "text", "audio", "music", "game", "boardgame", "puzzle", "jigsaw", "audiobook"}
    if meta.get("category") == "lego" or (has_lego_set_num and format_hint not in non_lego_hints):
        from app.db.core import MediaFormat

        if not meta.get("format") or (meta.get("category") == "lego" and meta.get("format") in ("BOOK", "book", "audio", "music", "movie")):
            meta["format"] = MediaFormat.STANDARD_SET
    elif "format" not in meta or not meta["format"]:
        if format_hint:
            from app.core.taxonomy import FORMAT_TO_CATEGORY
            from app.db.core import MediaFormat

            canonical_format = format_hint if format_hint in FORMAT_TO_CATEGORY else format_hint.upper()

            hint_to_format = {
                "audio": MediaFormat.CD,
                "music": MediaFormat.CD,
                "video": MediaFormat.DVD,
                "movie": MediaFormat.DVD,
                "game": MediaFormat.BOARD_GAME,
                "boardgame": MediaFormat.BOARD_GAME,
                "book": MediaFormat.BOOK,
                "magazine": MediaFormat.MAGAZINE,
                "journal": MediaFormat.MAGAZINE,
                "periodical": MediaFormat.MAGAZINE,
                "text": MediaFormat.BOOK,
                "puzzle": MediaFormat.JIGSAW_PUZZLE,
                "jigsaw": MediaFormat.JIGSAW_PUZZLE,
                "audiobook": MediaFormat.AUDIOBOOK_CD,
                "lego": MediaFormat.STANDARD_SET,
                "construction_set": MediaFormat.STANDARD_SET,
            }
            meta["format"] = hint_to_format.get(format_hint, canonical_format)
        else:
            meta["format"] = "BOOK"

    return meta


def _validate_scan_request(payload: ScanBarcodeSchema) -> str | None:
    """Validate barcode and collection status."""
    barcode = payload.barcode
    manifestation_id = payload.manifestation_id
    collection_status = payload.collection_status
    meta = payload.meta

    from app.core.taxonomy import COLLECTION_STATUSES

    has_valid_meta = isinstance(meta, dict) and bool(meta.get("title") or meta.get("Title"))

    if not barcode and not manifestation_id and not has_valid_meta:
        return "Barcode or Manifestation ID is required"
    if collection_status not in COLLECTION_STATUSES:
        return f"Invalid collection_status. Valid values: {list(COLLECTION_STATUSES)}"
    return None


def _parse_scan_payload(req) -> tuple[ScanBarcodeSchema | None, Response | tuple[Response, int] | None]:
    """Parse JSON payload into ScanBarcodeSchema."""
    payload_json = req.get_json(silent=True)
    if not isinstance(payload_json, dict):
        return None, invalid_json_payload_response()

    try:
        payload = ScanBarcodeSchema(**payload_json)
        # Normalize legacy 'wishlist' to canonical 'wish_list'
        STATUS_ALIASES = {"wishlist": "wish_list"}
        if payload.collection_status in STATUS_ALIASES:
            payload.collection_status = STATUS_ALIASES[payload.collection_status]
        return payload, None
    except (ValidationError, TypeError) as e:
        return None, (
            jsonify(
                {
                    "success": False,
                    "error": "Invalid payload",
                    "details": str(e),
                }
            ),
            400,
        )


def _parse_and_validate_scan(req) -> tuple[ScanBarcodeSchema | None, Response | tuple[Response, int] | None]:
    """Consolidated helper to parse and validate scan request."""
    payload, err = _parse_scan_payload(req)
    if err:
        return None, err
    assert payload is not None

    validation_error = _validate_scan_request(payload)
    if validation_error:
        return None, (jsonify({"success": False, "data": None, "error": validation_error}), 400)

    return payload, None


def _get_manifestation_author(manifestation: Manifestation) -> str | None:
    """Helper to safely extract the author string from a manifestation's metadata or direct property."""
    if not manifestation.meta:
        return manifestation.author

    author = manifestation.meta.get("author")
    if author:
        if isinstance(author, dict):
            val = author.get("name")
            return str(val) if val is not None else None
        return str(author)

    authors = manifestation.meta.get("Authors") or manifestation.meta.get("authors")
    if authors and isinstance(authors, list):
        first = authors[0]
        if isinstance(first, dict):
            val = first.get("name")
            return str(val) if val is not None else None
        return str(first) if first is not None else None

    return None


def _scan_to_wishlist(
    barcode: str | None,
    manifestation: Manifestation,
    format_hint: str | None,
    is_new_manifestation: bool,
    default_progress: str,
    user_id: uuid.UUID | None,
) -> tuple[Response, int]:
    """Helper to save intent to wishlist."""
    if not user_id:
        return jsonify({"success": False, "data": None, "error": "Unauthorized"}), 401
    intent = upsert_wishlist_intent_for_manifestation(user_id, manifestation, status=default_progress)
    if not intent:
        return jsonify({"success": False, "data": None, "error": "Work not found for manifestation"}), 500

    # For name-based lookups (no barcode), store the hash_id in meta
    if barcode:
        is_barcode_like = bool(re.match(r"^[\dX]{8,14}$", barcode.strip().upper()))
        if not is_barcode_like and manifestation.meta and not manifestation.meta.get("hash_id"):
            computed_hash = hashlib.sha256(barcode.strip().lower().encode()).hexdigest()[:16]
            updated_meta = dict(manifestation.meta)
            updated_meta["hash_id"] = computed_hash
            manifestation.meta = updated_meta

    db.session.commit()

    # Success: record telemetry with manifestation_id
    _record_scan_telemetry(
        barcode or manifestation.title,
        format_hint,
        provider=format_hint or "ingest",
        status="success",
        manifestation_id=manifestation.id,
    )

    return (
        jsonify(
            {
                "success": True,
                "data": {
                    "message": "Item successfully added to your collection",
                    "identifier_label": "ISBN" if (manifestation.meta.get("isbn") or "").strip() else "Barcode",
                    "identifier_value": manifestation.meta.get("isbn") or manifestation.meta.get("barcode"),
                    "item_id": None,
                    "intent_id": intent.id,
                    "manifestation_id": manifestation.id,
                    "title": (
                        manifestation.meta.get("title") or manifestation.meta.get("Title") if manifestation.meta else manifestation.title
                    ),
                    "author": _get_manifestation_author(manifestation),
                    "cover_url": (
                        manifestation.meta.get("cover_url") or manifestation.meta.get("thumb")
                        if manifestation.meta
                        else manifestation.cover_url
                    ),
                    "is_new_manifestation": is_new_manifestation,
                    "action": "added_to_wishlist",
                },
                "error": None,
            }
        ),
        201,
    )


@dataclass(frozen=True)
class ScanLibraryContext:
    """How this particular scan should be filed into the library.

    These five values all come from the request and the resolved manifestation
    rather than from the scan itself, and they were previously five positional
    parameters. Two of them (``collection_status`` and ``default_progress``) are
    plain strings drawn from the same vocabulary, so passing them in the wrong
    order produced a library item filed under the wrong status with no error.
    """

    format_hint: str | None = None
    collection_status: str = "available"
    is_new_manifestation: bool = False
    default_progress: str = "in_progress"
    user_id: uuid.UUID | None = None


def _scan_to_library(
    barcode: str | None,
    manifestation: Manifestation,
    payload: ScanBarcodeSchema,
    context: ScanLibraryContext,
) -> tuple[Response, int]:
    """Helper to save physical item to library.

    Args:
        barcode: The scanned code, or ``None`` for a non-barcode scan.
        manifestation: The resolved or newly created manifestation.
        payload: The validated request body.
        context: The scan-mode settings that decide where the item lands.
    """
    format_hint = context.format_hint
    collection_status = context.collection_status
    is_new_manifestation = context.is_new_manifestation
    default_progress = context.default_progress
    user_id = context.user_id

    if (
        not payload.confirm_duplicate
        and (payload.policy or "inventory") == "inventory"
        and collection_status != "wish_list"
        and user_id is not None
        and isinstance(manifestation.id, int)
    ):
        existing_items: list[Item] = []
        match_level = "manifestation"
        existing_manif_items = (
            db.session.execute(
                select(Item)
                .where(
                    Item.owner_id == user_id,
                    Item.collection_status != "wish_list",
                    Item.manifestation_id == manifestation.id,
                )
                .order_by(Item.id.asc())
                .limit(10)
            )
            .scalars()
            .all()
        )
        if existing_manif_items:
            existing_items = list(existing_manif_items)
            match_level = "manifestation"
        elif manifestation.expression and isinstance(getattr(manifestation.expression, "work_id", None), int):
            work_id = manifestation.expression.work_id
            existing_work_items = (
                db.session.execute(
                    select(Item)
                    .join(Manifestation, Item.manifestation_id == Manifestation.id)
                    .join(Expression, Manifestation.expression_id == Expression.id)
                    .where(
                        Item.owner_id == user_id,
                        Item.collection_status != "wish_list",
                        Expression.work_id == work_id,
                    )
                    .order_by(Item.id.asc())
                    .limit(10)
                )
                .scalars()
                .all()
            )
            if existing_work_items:
                existing_items = list(existing_work_items)
                match_level = "work"

        from app.core.household_service import build_household_scan_matches

        work_id_for_scan = (
            manifestation.expression.work_id
            if manifestation.expression and isinstance(getattr(manifestation.expression, "work_id", None), int)
            else None
        )
        household_matches = build_household_scan_matches(user_id, manifestation.id, work_id=work_id_for_scan)

        if existing_items or household_matches:
            existing_payload = [
                {
                    "id": it.id,
                    "manifestation_id": it.manifestation_id,
                    "title": it.manifestation.title if it.manifestation else manifestation.title,
                    "format": it.manifestation.format if it.manifestation else manifestation.format,
                    "physical_location": it.physical_location,
                    "status": it.status,
                    "collection_status": it.collection_status,
                }
                for it in existing_items
            ]
            dup_status = "duplicate_item_confirmation_required" if existing_items else "household_duplicate_confirmation_required"
            dup_msg = "You already own a copy of this item" if existing_items else "A household member already owns a copy of this item"
            return (
                jsonify(
                    {
                        "success": False,
                        "error": dup_msg,
                        "code": 409,
                        "data": {
                            "status": dup_status,
                            "match_level": (
                                match_level
                                if existing_items
                                else ("manifestation" if any(m["exact_manifestation"] for m in household_matches) else "work")
                            ),
                            "manifestation_id": manifestation.id,
                            "existing_items": existing_payload,
                            "household_matches": household_matches,
                        },
                    }
                ),
                409,
            )

    user = db.session.get(User, user_id) if user_id else None
    user_default_visibility = getattr(user, "default_item_visibility", "friends_only") if user else "friends_only"
    if payload.visibility is not None:
        visibility = payload.visibility
        is_hidden = visibility != "public"
    elif payload.is_public is not None:
        is_hidden = not payload.is_public
        visibility = "public" if payload.is_public else "private"
    elif payload.is_hidden is not None:
        is_hidden = payload.is_hidden
        visibility = "private" if payload.is_hidden else "public"
    else:
        visibility = user_default_visibility or "friends_only"
        is_hidden = visibility != "public"

    from app.core.household_service import resolve_default_household_id_for_user

    auto_household_id = resolve_default_household_id_for_user(user_id) if (user_id and collection_status != "wish_list") else None

    # Assign dynamically passed collection_status (Library vs Wishlist)
    new_item = Item(
        manifestation_id=manifestation.id,
        owner_id=user_id,
        household_id=auto_household_id,
        status=default_progress,
        collection_status=collection_status,
        lent_to_user_id=uuid.UUID(payload.lent_to_user_id) if payload.lent_to_user_id else None,
        lent_to_name=payload.lent_to_name,
        visibility=visibility,
        is_hidden=is_hidden,
    )
    db.session.add(new_item)

    # For name-based lookups (no barcode), store the hash_id in meta
    if barcode:
        is_barcode_like = bool(re.match(r"^[\dX]{8,14}$", barcode.strip().upper()))
        if not is_barcode_like and manifestation.meta and not manifestation.meta.get("hash_id"):
            computed_hash = hashlib.sha256(barcode.strip().lower().encode()).hexdigest()[:16]
            updated_meta = dict(manifestation.meta)
            updated_meta["hash_id"] = computed_hash
            manifestation.meta = updated_meta

    if collection_status != "wish_list":
        fulfill_wishlist_intent_for_manifestation(user_id, manifestation)

    db.session.commit()

    # Success: record telemetry with manifestation_id
    _record_scan_telemetry(
        barcode or manifestation.title, format_hint, provider=format_hint or "ingest", status="success", manifestation_id=manifestation.id
    )

    return (
        jsonify(
            {
                "success": True,
                "data": {
                    "message": "Item successfully added to your collection",
                    "identifier_label": "ISBN" if (manifestation.meta.get("isbn") or "").strip() else "Barcode",
                    "identifier_value": manifestation.meta.get("isbn") or manifestation.meta.get("barcode"),
                    "item_id": new_item.id,
                    "manifestation_id": manifestation.id,
                    "title": (
                        manifestation.meta.get("title") or manifestation.meta.get("Title") if manifestation.meta else manifestation.title
                    ),
                    "author": _get_manifestation_author(manifestation),
                    "cover_url": (
                        manifestation.meta.get("cover_url") or manifestation.meta.get("thumb")
                        if manifestation.meta
                        else manifestation.cover_url
                    ),
                    "is_new_manifestation": is_new_manifestation,
                    "action": "added_to_inventory",
                },
                "error": None,
            }
        ),
        201,
    )


@api_bp.route("/scan", methods=["POST"])
@require_auth
@require_permission(PermissionName.WRITE_ITEM)
@limiter.limit("20 per minute", override_defaults=True)
def scan_barcode() -> Response | tuple[Response, int]:  # pylint: disable=too-many-return-statements
    """Scan a barcode and add the corresponding item to the authenticated user's collection."""
    payload, err = _parse_and_validate_scan(request)
    if err:
        return err
    assert payload is not None

    barcode: str | None = payload.barcode
    manifestation_id: int | None = payload.manifestation_id
    format_hint: str | None = payload.format
    collection_status: str | None = payload.collection_status
    policy: str | None = payload.policy
    assert collection_status is not None

    is_new_manifestation = False
    manifestation = None
    if manifestation_id:
        manifestation = db.session.get(Manifestation, manifestation_id)

    if not manifestation and (barcode or payload.meta):
        parsed_serial = parse_issn_or_977(barcode) if barcode else None
        meta_has_issue = bool(
            payload.meta and (payload.meta.get("issue_number") or payload.meta.get("ean_addon") or payload.meta.get("full_barcode"))
        )
        if parsed_serial and not parsed_serial.get("full_barcode") and not meta_has_issue:
            disambig_payload = _build_serial_disambiguation_payload(parsed_serial, barcode or "")
            return (
                jsonify(
                    {
                        "success": False,
                        "status": "serial_disambiguation",
                        "data": disambig_payload,
                        "error": "Serial issue disambiguation required for bare 977 barcode",
                    }
                ),
                409,
            )

        manifestation = _find_locally(barcode) if barcode else None
        if not manifestation:
            try:
                from app.core.taxonomy import FORMAT_ALIAS_TO_CATEGORY

                category_hint = FORMAT_ALIAS_TO_CATEGORY.get(format_hint) if format_hint else None

                # Support pure numeric Discogs Release IDs without preempting explicit metadata or non-music hints
                is_discogs_numeric = bool(barcode and barcode.isdigit() and len(barcode) <= 8)

                if is_discogs_numeric and barcode and not payload.meta and (category_hint == "music" or format_hint is None):
                    meta = fetch_discogs_by_id(barcode)
                    if meta:
                        manifestation = IngestService.ingest_from_meta(meta, commit=False)

                if not manifestation and payload.meta:
                    manifestation = IngestService.ingest_from_meta(payload.meta, commit=False)

                if not manifestation and barcode:
                    manifestation = _ingest_by_hint(barcode, category_hint, format_hint)

                is_new_manifestation = True

            except (ValueError, ConnectionError, KeyError, AttributeError, TypeError, OSError, RuntimeError) as e:
                db.session.rollback()
                _record_scan_telemetry(barcode, format_hint, provider=format_hint or "ingest", status="failed")
                logger.warning("Barcode resolution failed for %s: %s", barcode, e)
                code = 404
                err_msg = "Could not resolve barcode"
                if isinstance(e, ConnectionError):
                    code = 503
                    err_msg = "Upstream metadata service unavailable"
                elif isinstance(e, ValueError):
                    code = 400
                    err_msg = "Invalid barcode payload"
                return jsonify({"success": False, "data": None, "error": err_msg}), code

    if not manifestation:
        db.session.rollback()
        _record_scan_telemetry(barcode, format_hint, provider=format_hint or "ingest", status="failed")
        return jsonify({"success": False, "data": None, "error": "Could not resolve barcode"}), 404

    from app.db.core import CATEGORY_PROGRESS_STATUSES

    content_type = manifestation.expression.content_type if manifestation.expression else "text"
    statuses = CATEGORY_PROGRESS_STATUSES.get(content_type, ("want_to_read",))
    if policy == "wishlist" or collection_status == "wish_list":
        default_progress = next((s for s in statuses if s.startswith("want_to_")), statuses[0])
    else:
        default_progress = statuses[0]

    if collection_status == "lent":
        if not payload.lent_to_user_id and not (payload.lent_to_name and payload.lent_to_name.strip()):
            if is_new_manifestation:
                db.session.rollback()
            return jsonify({"error": "Lent items require either a borrower user ID or a name.", "code": 400}), 400

    user_id = getattr(g, "user_id", None)

    def _finalize_cover_task() -> None:
        if not is_new_manifestation or not manifestation:
            return
        man_meta = manifestation.meta or {}
        identifier = str(man_meta.get("identifier") or man_meta.get("barcode") or man_meta.get("isbn") or manifestation.title or "")
        author_name = _get_manifestation_author(manifestation) or ""
        try:
            start_cover_processing(
                manifestation_id=manifestation.id,
                identifier=identifier,
                title=manifestation.title or "",
                author=author_name,
            )
        except (OSError, RuntimeError, ValueError, TypeError, SQLAlchemyError) as cover_exc:
            logger.debug("Deferred cover processing skipped for manifestation %s: %s", manifestation.id, cover_exc)

    if policy in ("catalog", "catalog_only"):
        try:
            if is_new_manifestation:
                db.session.commit()
                _finalize_cover_task()
        except SQLAlchemyError:
            db.session.rollback()
            raise
        _record_scan_telemetry(
            barcode or manifestation.title,
            format_hint,
            provider=format_hint or "ingest",
            status="success",
            manifestation_id=manifestation.id,
        )
        return (
            jsonify(
                {
                    "success": True,
                    "data": {
                        "message": "Item successfully added to catalog",
                        "identifier_label": "ISBN" if (manifestation.meta.get("isbn") or "").strip() else "Barcode",
                        "identifier_value": manifestation.meta.get("isbn") or manifestation.meta.get("barcode"),
                        "item_id": None,
                        "intent_id": None,
                        "manifestation_id": manifestation.id,
                        "title": (
                            manifestation.meta.get("title") or manifestation.meta.get("Title")
                            if manifestation.meta
                            else manifestation.title
                        ),
                        "author": _get_manifestation_author(manifestation),
                        "cover_url": (
                            manifestation.meta.get("cover_url") or manifestation.meta.get("thumb")
                            if manifestation.meta
                            else manifestation.cover_url
                        ),
                        "is_new_manifestation": is_new_manifestation,
                        "action": "cataloged",
                    },
                    "error": None,
                }
            ),
            201,
        )

    if policy == "wishlist" or collection_status == "wish_list":
        try:
            resp, status_code = _scan_to_wishlist(barcode, manifestation, format_hint, is_new_manifestation, default_progress, user_id)
        except SQLAlchemyError:
            db.session.rollback()
            raise
        if status_code >= 400 and is_new_manifestation:
            db.session.rollback()
        elif status_code < 400:
            _finalize_cover_task()
        return resp, status_code

    guard_err = reject_if_federation_head_item_write()
    if guard_err:
        if is_new_manifestation:
            db.session.rollback()
        return guard_err

    try:
        resp, status_code = _scan_to_library(
            barcode,
            manifestation,
            payload,
            ScanLibraryContext(
                format_hint=format_hint,
                collection_status=collection_status,
                is_new_manifestation=is_new_manifestation,
                default_progress=default_progress,
                user_id=user_id,
            ),
        )
    except SQLAlchemyError:
        db.session.rollback()
        raise
    if status_code >= 400 and is_new_manifestation:
        db.session.rollback()
    elif status_code < 400:
        _finalize_cover_task()
    return resp, status_code


@api_bp.route("/vision/extract", methods=["POST"])
@require_auth
@require_permission(PermissionName.LLM_GENERATE_METADATA)
def extract_from_cover():
    """Submit a cover image for asynchronous metadata extraction."""
    file = request.files.get("cover")
    if not file or not file.filename:
        return jsonify({"success": False, "data": None, "error": "No file provided"}), 400

    ext = file.filename.rsplit(".", 1)[-1].lower() if "." in file.filename else ""
    if ext not in _ALLOWED_EXTENSIONS:
        return jsonify({"success": False, "data": None, "error": f"Invalid file type: {ext}"}), 400

    too_large = request.content_length and request.content_length > _MAX_COVER_SIZE
    image_bytes = None if too_large else _read_bounded(file, _MAX_COVER_SIZE)
    if image_bytes is None:
        return jsonify({"success": False, "data": None, "error": "File too large"}), 413

    try:
        Image.open(io.BytesIO(image_bytes)).verify()
    except (OSError, SyntaxError, Image.DecompressionBombError):
        return jsonify({"success": False, "data": None, "error": "Invalid or corrupted image file"}), 400

    mime_map = {"jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png", "webp": "image/webp"}
    mime_type = mime_map.get(ext, "image/jpeg")
    raw_user_id = getattr(g, "user_id", None)
    task_id = submit_task(
        extract_metadata_from_cover,
        image_bytes,
        mime_type=mime_type,
        user_id=str(raw_user_id) if raw_user_id else None,
    )

    if task_id is None:
        return jsonify({"success": False, "data": None, "error": "Background queue unavailable. Please try again later."}), 503

    return jsonify({"success": True, "data": {"task_id": task_id}, "error": None}), 202


@api_bp.route("/vision/extract/<task_id>", methods=["GET"])
@require_auth
def get_extract_status(task_id: str):
    """Poll for the status of an asynchronous cover extraction task."""
    user_id = getattr(g, "user_id", None)
    if not user_id:
        return jsonify({"success": False, "data": None, "error": "Unauthorized"}), 401
    result = get_task_result(task_id, user_id=str(user_id))

    if not result:
        return jsonify({"success": False, "data": None, "error": "Task not found"}), 404

    if result["status"] == "completed":
        data = result["result"]
        if data is None:
            return (
                jsonify(
                    {
                        "success": False,
                        "data": None,
                        "error": "Vision extraction failed. Fallback methods unconfigured or failed.",
                    }
                ),
                503,
            )
        return jsonify({"success": True, "data": data, "error": None}), 200

    if result["status"] == "failed":
        status_code = 503 if "Vision extraction failed" in str(result.get("error", "")) else 500
        return jsonify({"success": False, "data": None, "error": result["error"]}), status_code

    # Task is pending or processing
    return jsonify({"success": True, "data": {"status": result["status"]}, "error": None}), 202


@api_bp.route("/scan/offline-stubs", methods=["POST"])
@require_auth
@require_permission(PermissionName.WRITE_ITEM)
@limiter.limit("30 per minute", override_defaults=True)
def create_offline_scan_stubs() -> Response | tuple[Response, int]:
    """Queue bare-barcode offline scan stubs for overnight ETL enrichment (C176)."""
    from sqlalchemy import func

    from app.db.core import OfflineScanStub

    max_pending_per_user = 1000

    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return jsonify({"success": False, "data": None, "error": "Request body must be a JSON object"}), 400

    raw_stubs = body.get("stubs")
    if raw_stubs is None:
        raw_stubs = [body]
    elif not isinstance(raw_stubs, list) or not raw_stubs or len(raw_stubs) > 100:
        return (
            jsonify(
                {
                    "success": False,
                    "data": None,
                    "error": "stubs must be a non-empty list of at most 100 entries",
                }
            ),
            400,
        )

    user_id = getattr(g, "user_id", None)
    if user_id is None:
        return jsonify({"success": False, "data": None, "error": "Authentication required"}), 401

    pending_count = int(
        db.session.execute(
            select(func.count())  # pylint: disable=not-callable
            .select_from(OfflineScanStub)
            .where(OfflineScanStub.user_id == user_id, OfflineScanStub.status == "pending_enrichment")
        ).scalar_one()
        or 0
    )
    if pending_count + len(raw_stubs) > max_pending_per_user:
        return (
            jsonify(
                {
                    "success": False,
                    "data": None,
                    "error": f"Pending offline stub limit ({max_pending_per_user}) exceeded",
                }
            ),
            429,
        )

    parsed_entries: list[dict[str, str | None]] = []
    for entry in raw_stubs:
        if not isinstance(entry, dict):
            return jsonify({"success": False, "data": None, "error": "Each stub entry must be a JSON object"}), 400
        barcode = str(entry.get("barcode") or "").strip()
        client_stub_id = str(entry.get("client_stub_id") or entry.get("id") or "").strip()
        if not barcode or len(barcode) > 128:
            return jsonify({"success": False, "data": None, "error": "barcode is required (max 128 chars)"}), 400
        if not client_stub_id or len(client_stub_id) > 128:
            return jsonify({"success": False, "data": None, "error": "client_stub_id is required (max 128 chars)"}), 400
        policy = str(entry.get("policy") or "owned").strip()
        if policy not in ("owned", "wishlist", "catalog", "catalog_only"):
            return jsonify({"success": False, "data": None, "error": f"Invalid policy: {policy}"}), 400
        if policy not in ("wishlist", "catalog", "catalog_only"):
            guard_err = reject_if_federation_head_item_write()
            if guard_err:
                return guard_err
        raw_hint = entry.get("format_hint")
        format_hint = str(raw_hint).strip()[:64] if raw_hint else None
        parsed_entries.append(
            {
                "barcode": barcode,
                "client_stub_id": client_stub_id,
                "policy": policy,
                "format_hint": format_hint,
            }
        )

    created = 0
    existing = 0
    result_stubs: list[dict] = []
    for item in parsed_entries:
        found = (
            db.session.execute(
                select(OfflineScanStub).where(
                    OfflineScanStub.user_id == user_id,
                    OfflineScanStub.client_stub_id == item["client_stub_id"],
                )
            )
            .scalars()
            .first()
        )
        if found is not None:
            existing += 1
            result_stubs.append(found.to_dict())
            continue
        stub = OfflineScanStub(
            user_id=user_id,
            barcode=item["barcode"],
            format_hint=item["format_hint"],
            policy=item["policy"] or "owned",
            client_stub_id=item["client_stub_id"],
            status="pending_enrichment",
        )
        db.session.add(stub)
        db.session.flush()
        created += 1
        result_stubs.append(stub.to_dict())

    db.session.commit()
    return (
        jsonify(
            {
                "success": True,
                "data": {
                    "stubs": result_stubs,
                    "created": created,
                    "existing": existing,
                },
                "error": None,
            }
        ),
        201,
    )


@api_bp.route("/scan/offline-stubs", methods=["GET"])
@require_auth
@require_permission(PermissionName.WRITE_ITEM)
def list_offline_scan_stubs() -> Response | tuple[Response, int]:
    """List SQL-paginated offline scan stubs for the authenticated user (C176)."""
    from sqlalchemy import func

    from app.db.core import OFFLINE_STUB_STATUSES, OfflineScanStub

    user_id = getattr(g, "user_id", None)
    if user_id is None:
        return jsonify({"success": False, "data": None, "error": "Authentication required"}), 401

    page = max(1, request.args.get("page", 1, type=int) or 1)
    per_page = max(1, min(100, request.args.get("per_page", 20, type=int) or 20))
    status_filter = request.args.get("status", type=str)

    stmt = select(OfflineScanStub).where(OfflineScanStub.user_id == user_id)
    count_stmt = select(func.count()).select_from(OfflineScanStub).where(OfflineScanStub.user_id == user_id)  # pylint: disable=not-callable
    if status_filter:
        if status_filter not in OFFLINE_STUB_STATUSES:
            return jsonify({"success": False, "data": None, "error": f"Invalid status: {status_filter}"}), 400
        stmt = stmt.where(OfflineScanStub.status == status_filter)
        count_stmt = count_stmt.where(OfflineScanStub.status == status_filter)

    total = int(db.session.execute(count_stmt).scalar_one() or 0)
    rows = (
        db.session.execute(
            stmt.order_by(OfflineScanStub.created_at.desc(), OfflineScanStub.id.desc()).offset((page - 1) * per_page).limit(per_page)
        )
        .scalars()
        .all()
    )
    return (
        jsonify(
            {
                "success": True,
                "data": {
                    "stubs": [row.to_dict() for row in rows],
                    "total": total,
                    "page": page,
                    "per_page": per_page,
                },
                "error": None,
            }
        ),
        200,
    )
