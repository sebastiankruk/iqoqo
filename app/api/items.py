# pylint: disable=too-many-lines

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
# along with this program.  If not, see <https://www.gnu.org/licenses/>.
#
"""Physical item endpoints: create, update, lend, and cover management.

Items are the physical layer of the FRBR model, so every endpoint here acts on
an existing manifestation rather than creating bibliographic records."""

import logging
import re
import uuid
from datetime import UTC, datetime
from typing import Any

from flask import Response, current_app, g, jsonify, request, send_file, stream_with_context
from pydantic import ValidationError
from sqlalchemy import func, or_, select
from sqlalchemy.orm import selectinload
from sqlalchemy.orm.attributes import flag_modified

from app.api.core import api_bp, invalid_json_payload_response, parse_optional_positive_int
from app.api.decorators import optional_auth, require_auth, require_permission, require_physical_item
from app.api.federation_guard import reject_if_federation_head_item_write
from app.api.filters import CatalogFilterBuilder, normalize_visibility_filter, parse_csv_param
from app.api.manifestations import persist_isbn_manifestation
from app.api.schemas import (
    BulkItemHouseholdSchema,
    BulkItemLocationSchema,
    BulkItemVisibilitySchema,
    ItemBulkCreateSchema,
    ItemCollectionLinkSchema,
    ItemCreateSchema,
    ItemManualCreateSchema,
    ItemUpdateSchema,
    MyReadingUpdateSchema,
    ReadingSessionCreateSchema,
)
from app.core.data_manager import invalidate_facets_cache
from app.core.events import publish_transition_event
from app.core.export_service import ExportService
from app.core.iri import get_lod_base_url
from app.core.item_access import (
    can_edit_household_location,
    can_mutate_item,
    can_read_item,
    friend_item_filter,
    public_item_filter,
    require_item_access,
    verify_item_ownership,
)
from app.core.limiter import limiter
from app.core.meta_display import build_display_projection
from app.core.permissions import PermissionName
from app.core.tasks import enqueue_fts_reindex
from app.core.wishlist_service import fulfill_wishlist_intent_for_manifestation, upsert_wishlist_intent_for_manifestation
from app.db.models import (
    Expression,
    Item,
    ItemStatusLog,
    ItemTag,
    Manifestation,
    Tag,
    User,
    UserCollection,
    UserCollectionItem,
    Work,
    db,
)
from app.utils import isbn as isbn_utils

logger = logging.getLogger(__name__)


def sync_tags(item_id: int, user_id, tags: list[str] | None):
    """Replace an item's tag set with *tags*.

    Replaces rather than merges, so a caller can clear tags by sending an empty
    list. Unknown tags are created on demand."""
    if tags is None:
        return
    existing_links = db.session.execute(select(ItemTag).where(ItemTag.item_id == item_id)).scalars().all()
    existing_tag_ids = {link.tag_id: link for link in existing_links}
    desired_tag_names = {t.strip() for t in tags if t.strip()}

    db_tags = []
    for name in desired_tag_names:
        tag = db.session.execute(select(Tag).where(Tag.name == name)).scalars().first()
        if not tag:
            tag = Tag(name=name)
            db.session.add(tag)
            db.session.flush()
        db_tags.append(tag)

    desired_tag_ids = {t.id for t in db_tags}

    for tag_id, link in existing_tag_ids.items():
        if tag_id not in desired_tag_ids:
            db.session.delete(link)

    for tag in db_tags:
        if tag.id not in existing_tag_ids:
            link = ItemTag(item_id=item_id, tag_id=tag.id, added_by_id=user_id)
            db.session.add(link)


def log_initial_item_status(item_id: int, user_id: uuid.UUID, status: str, collection_status: str | None = None) -> None:
    """Helper to log initial item status and collection status when item is added."""
    progress_log = ItemStatusLog(item_id=item_id, user_id=user_id, old_status=None, new_status=status)
    db.session.add(progress_log)
    if collection_status:
        collection_log = ItemStatusLog(item_id=item_id, user_id=user_id, old_status=None, new_status=collection_status)
        db.session.add(collection_log)


def _extract_intent_media_info(work: Any, primary_expr: Any, manifestation: Any) -> tuple[str | None, str | None]:
    """Extract work_type and medium_type from FRBR hierarchy for virtual/physical items."""
    # 1. work_type resolution
    work_type = None
    if work and work.meta:
        work_type = work.meta.get("work_type")
    if not work_type and work:
        work_type = getattr(work, "work_type", None)
    if not work_type and primary_expr and primary_expr.meta:
        work_type = primary_expr.meta.get("work_type")
    if not work_type and primary_expr:
        work_type = getattr(primary_expr, "work_type", None)

    # Inferred work_type from content_type or manifestation format if not explicitly set
    if not work_type:
        content_type = primary_expr.content_type.lower() if (primary_expr and primary_expr.content_type) else None
        if content_type in ("music", "sound", "audio"):
            work_type = "AudioWork"
        elif content_type in ("board_game", "game", "puzzle", "boardgame"):
            work_type = "GameWork"
        elif content_type in ("movie", "video", "film", "moving image"):
            work_type = "VideoWork"
        elif content_type == "audiobook":
            work_type = "AudioWork"
        elif content_type in ("text", "book"):
            work_type = "TextWork"
        elif manifestation and manifestation.format:
            fmt = manifestation.format.lower()
            if fmt in (
                "vinyl",
                "cd",
                "sacd",
                "cassette",
                "minidisc",
                "audiobook_cd",
                "audiobook_cassette",
                "audiobook_digital",
                "bluray_audio",
            ):
                work_type = "AudioWork"
            elif fmt in (
                "board_game",
                "cards",
                "rpg_manual",
                "miniatures",
                "jigsaw_puzzle",
                "mechanical_puzzle",
                "game",
                "puzzle",
            ):
                work_type = "GameWork"
            elif fmt in ("dvd", "bluray", "4k_uhd", "vcd", "vhs", "laserdisc"):
                work_type = "VideoWork"
            elif fmt in ("book", "graphic_novel", "comic_book", "magazine", "ebook"):
                work_type = "TextWork"

    # 2. medium_type resolution
    medium_type = None
    if primary_expr and primary_expr.meta:
        medium_type = primary_expr.meta.get("medium_type") or primary_expr.meta.get("medium")
    if not medium_type and primary_expr:
        medium_type = getattr(primary_expr, "medium_type", None)
    if not medium_type and manifestation and manifestation.meta:
        medium_type = manifestation.meta.get("medium_type") or manifestation.meta.get("medium")
    if not medium_type and manifestation:
        medium_type = getattr(manifestation, "medium_type", None)
    if not medium_type and manifestation and manifestation.format:
        medium_type = manifestation.format
    if not medium_type and primary_expr and primary_expr.meta:
        medium_type = primary_expr.meta.get("format")
    if not medium_type and work and work.meta:
        medium_type = work.meta.get("medium_type") or work.meta.get("medium") or work.meta.get("format")

    return work_type, medium_type


@api_bp.route("/v1/items/export", methods=["GET"])
@api_bp.route("/items/export", methods=["GET"])
@require_auth
def export_user_items():
    """Stream export of the authenticated user's library items in Linked Data or JSON format.

    Query parameter:
        format: 'json-ld' (default), 'turtle', 'nt', or 'json'
    """
    export_format = request.args.get("format", "json-ld").lower().strip()
    valid_formats = {"json-ld", "turtle", "nt", "n-triples", "json"}
    if export_format == "n-triples":
        export_format = "nt"
    if export_format not in valid_formats:
        return (
            jsonify(
                {
                    "error": f"Invalid export format '{export_format}'. Supported formats: {', '.join(sorted(valid_formats))}",
                    "code": 400,
                }
            ),
            400,
        )

    user_id = getattr(g, "user_id", None) or getattr(getattr(g, "current_user", None), "id", None)
    if not user_id:
        return jsonify({"error": "Unauthorized", "code": 401}), 401

    timestamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    format_metadata = {
        "json-ld": ("application/ld+json", "jsonld"),
        "turtle": ("text/turtle", "ttl"),
        "nt": ("application/n-triples", "nt"),
        "json": ("application/json", "json"),
    }
    content_type, ext = format_metadata[export_format]
    filename = f"iqoqo-export-{timestamp}.{ext}"

    generator = ExportService.stream_user_collection(
        user_id=user_id,
        export_format=export_format,
        base_url=current_app.config.get("BASE_URL") or get_lod_base_url(),
    )

    return Response(
        stream_with_context(generator),
        mimetype=content_type,
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "X-Accel-Buffering": "no",
        },
    )


@api_bp.route("/items", methods=["GET"])
@require_auth
def get_items():
    """List the caller's physical items with filtering and pagination.

    Scoped to the caller unless the request carries a permission that allows seeing
    another user's items."""
    user_id = getattr(g, "user_id", None)
    if not user_id:
        return (
            jsonify({"success": False, "data": [], "meta": {"page": 1, "limit": 20, "total": 0, "pages": 0}, "error": "Unauthorized"}),
            401,
        )

    page_param = request.args.get("page", "1")
    limit_param = request.args.get("limit", "20")
    statuses_filter = request.args.get("statuses", None)
    category_filter = request.args.get("category", None)
    expression_kind_filter = request.args.get("expression_kind", None)
    format_filter = request.args.get("format", None)
    category_list = parse_csv_param(category_filter)
    expression_kind_list = parse_csv_param(expression_kind_filter)
    format_list_raw = parse_csv_param(format_filter)
    from app.core.format_normalizer import expand_format_filter

    format_list = expand_format_filter(format_list_raw)
    q = request.args.get("q", request.args.get("search", "")).strip()
    sort_by = request.args.get("sort", "updated")
    scope = request.args.get("scope", "personal").lower()
    owner_username = (request.args.get("owner_username") or "").strip() or None
    borrowed_only = request.args.get("borrowed", "false").lower() == "true"
    owner_only = request.args.get("owner_only", "false").lower() == "true"
    missing_cover = request.args.get("missing_cover", "false").lower() == "true"
    missing_id = request.args.get("missing_id", "false").lower() == "true"
    has_map = request.args.get("has_map", "false").lower() in ("true", "1")
    # When include_public=true, also include non-hidden available items from other users.
    # This enables the social lending catalogue: borrowers can discover lendable items.
    include_public = request.args.get("include_public", "false").lower() == "true"
    tags_filter = request.args.get("tags", None)
    collections_filter = request.args.get("collections", None)
    genres_filter = request.args.get("genres", None)
    publishers_filter = request.args.get("publishers", None)
    lod_authority = (request.args.get("lod_authority") or "").strip().lower()
    lod_status = (request.args.get("lod_status") or "").strip().lower()
    visibility_list = normalize_visibility_filter(parse_csv_param(request.args.get("visibility")))
    location_list = parse_csv_param(request.args.get("location"))

    tags_list = parse_csv_param(tags_filter)
    collections_list = parse_csv_param(collections_filter)
    genres_list = parse_csv_param(genres_filter)
    publishers_list = parse_csv_param(publishers_filter)

    try:
        page = int(page_param)
        limit = int(limit_param)
    except (TypeError, ValueError):
        return jsonify({"success": False, "data": None, "error": "Invalid pagination parameters"}), 400

    limit = min(max(limit, 1), 100)
    page = max(page, 1)
    offset = (page - 1) * limit

    combined_items_data = []
    friend_ids_list: list[Any] | None = None
    household_ids_list: list[int] | None = None
    if scope == "friends":
        from app.core.friend_service import resolve_scoped_friend_ids

        friend_ids_list, friend_err, friend_status = resolve_scoped_friend_ids(user_id, owner_username)
        if friend_err:
            return jsonify({"success": False, "data": [], "error": friend_err, "code": friend_status}), friend_status
    elif scope == "household":
        from app.core.household_service import resolve_scoped_household_ids

        household_id_param, valid_hh = parse_optional_positive_int(request.args.get("household_id"))
        if not valid_hh:
            return jsonify({"success": False, "data": [], "error": "Invalid household_id parameter", "code": 400}), 400
        household_ids_list, hh_err, hh_status = resolve_scoped_household_ids(user_id, household_id_param)
        if hh_err:
            return jsonify({"success": False, "data": [], "error": hh_err, "code": hh_status}), hh_status

    if q:
        from app.core.search_service import SearchService

        statuses_list = parse_csv_param(statuses_filter)
        total_count, results = SearchService.search_items(
            q,
            user_id,
            limit,
            offset,
            statuses=statuses_list,
            category=category_list,
            expression_kind=expression_kind_list,
            format_filter=format_list,
            borrowed_only=borrowed_only,
            owner_only=owner_only,
            missing_cover=missing_cover,
            missing_id=missing_id,
            tags=tags_list,
            collections=collections_list,
            genres=genres_list,
            publishers=publishers_list,
            lod_authority=lod_authority or None,
            lod_status=lod_status or None,
            has_map=has_map,
            scope=scope,
            friend_ids=friend_ids_list,
            household_ids=household_ids_list,
            visibility=visibility_list,
            locations=location_list,
        )

        for row in results:
            is_owner = str(row["owner_id"]) == str(g.user_id) if hasattr(g, "user_id") else False
            can_see_location = is_owner or scope == "household"
            combined_items_data.append(
                {
                    "id": row["item_id"],
                    "owner_id": str(row["owner_id"]) if row["owner_id"] else None,
                    "household_id": row.get("household_id"),
                    "status": row["status"],
                    "collection_status": row["collection_status"],
                    "visibility": row.get("visibility"),
                    "is_hidden": row.get("is_hidden"),
                    "local_barcode": row.get("local_barcode"),
                    "physical_location": row.get("physical_location") if can_see_location else None,
                    "lent_to_user_id": row.get("lent_to_user_id"),
                    "lent_to_name": row.get("lent_to_name"),
                    "manifestation_id": row["manifestation_id"],
                    "work_id": row.get("work_id"),
                    "work_title": row.get("title"),
                    "expression_id": row.get("expression_id"),
                    "isbn": row.get("isbn13") or row.get("isbn"),
                    "title": row["title"],
                    "publisher": row.get("publisher"),
                    "cover_url": row["cover_url"],
                    "cover_status": (row.get("manifestation_meta") or {}).get("cover_status"),
                    "manifestation_meta": row.get("manifestation_meta"),
                    "authors": (row.get("work_meta") or {}).get("authors", []),
                    "content_type": row.get("content_type"),
                    "is_owner": str(row["owner_id"]) == str(g.user_id) if hasattr(g, "user_id") else False,
                    "is_borrowed": str(row["owner_id"]) != str(g.user_id) if hasattr(g, "user_id") else False,
                    "added_at": row["added_at"].isoformat() if hasattr(row["added_at"], "isoformat") else row["added_at"],
                    "updated_at": (
                        (row.get("updated_at") or row["added_at"]).isoformat()
                        if hasattr((row.get("updated_at") or row["added_at"]), "isoformat")
                        else (row.get("updated_at") or row["added_at"])
                    ),
                }
            )
    else:
        stmt = select(Item).options(selectinload(Item.manifestation).selectinload(Manifestation.expression).selectinload(Expression.work))

        if scope == "friends":
            if friend_ids_list:
                stmt = stmt.where(
                    Item.owner_id.in_(friend_ids_list),
                    friend_item_filter(),
                )
            else:
                stmt = stmt.where(db.false())
        elif scope == "household":
            if household_ids_list:
                stmt = stmt.where(Item.household_id.in_(household_ids_list))
            else:
                stmt = stmt.where(db.false())
        elif borrowed_only:
            stmt = stmt.where(Item.lent_to_user_id == user_id)
        elif owner_only:
            stmt = stmt.where(Item.owner_id == user_id)
        elif include_public:
            # Social lending catalogue: include own items, borrowed items, AND public
            # available items from other users so borrowers can discover lendable items.
            stmt = stmt.where(
                db.or_(
                    Item.owner_id == user_id,
                    Item.lent_to_user_id == user_id,
                    db.and_(
                        Item.owner_id != user_id,
                        public_item_filter(),
                        Item.collection_status == "available",
                    ),
                )
            )
        else:
            stmt = stmt.where(db.or_(Item.owner_id == user_id, Item.lent_to_user_id == user_id))

        if visibility_list:
            if scope == "friends":
                friend_vis = [v for v in visibility_list if v in ("public", "friends_only", "shared")]
                stmt = stmt.where(Item.visibility.in_(friend_vis)) if friend_vis else stmt.where(db.false())
            elif include_public:
                stmt = stmt.where(
                    db.or_(
                        db.and_(Item.owner_id == user_id, Item.visibility.in_(visibility_list)),
                        db.and_(
                            Item.owner_id != user_id,
                            Item.is_hidden.is_(False),
                            Item.visibility == "public",
                            Item.visibility.in_(visibility_list),
                        ),
                    )
                )
            else:
                stmt = stmt.where(Item.visibility.in_(visibility_list))

        if location_list:
            if scope == "household":
                stmt = stmt.where(Item.physical_location.in_(location_list))
            else:
                stmt = stmt.where(Item.owner_id == user_id, Item.physical_location.in_(location_list))

        needs_mfn_join = bool(
            category_list or expression_kind_list or format_list or missing_cover or missing_id or has_map or lod_authority or lod_status
        )
        needs_work_join = bool(
            genres_list or publishers_list or sort_by in ("title", "title-desc", "author") or lod_authority or lod_status
        )
        builder = CatalogFilterBuilder(
            stmt,
            root=CatalogFilterBuilder.ROOT_ITEM,
            user_id=user_id,
            borrowed_only=borrowed_only,
            ensure_frbr_join=True,
            frbr_join_outer=True,
        )
        if needs_mfn_join or needs_work_join:
            # Sorting by work title requires the FRBR chain even when no
            # filter does, so the join is requested explicitly.
            stmt = builder.ensure_frbr_joins()

        stmt = builder.apply(
            category=category_list,
            expression_kind=expression_kind_list,
            fmt=format_list,
            tags=tags_list,
            collections=collections_list,
            genres=genres_list,
            publishers=publishers_list,
            statuses=parse_csv_param(statuses_filter),
            missing_cover=missing_cover,
            missing_id=missing_id,
            lod_authority=lod_authority or None,
            lod_status=lod_status or None,
            has_map=has_map,
        )

        filtered_subq = stmt.order_by(None).subquery()
        total_physical = db.session.execute(
            select(func.count(func.distinct(filtered_subq.c.id)))  # pylint: disable=not-callable
        ).scalar_one()

        if sort_by == "title":
            stmt = stmt.order_by(func.lower(Work.title).asc())
        elif sort_by == "title-desc":
            stmt = stmt.order_by(func.lower(Work.title).desc())
        elif sort_by == "author":
            stmt = stmt.order_by(func.lower(db.cast(Work.meta["authors"], db.String)).asc(), func.lower(Work.title).asc())
        elif sort_by == "added":
            stmt = stmt.order_by(Item.added_at.desc())
        else:
            stmt = stmt.order_by(func.coalesce(Item.updated_at, Item.added_at).desc())

        physical_items = db.session.execute(stmt.limit(limit).offset(offset)).scalars().unique().all()

        for item in physical_items:
            manifestation = item.manifestation
            work_title = ""
            authors = []
            work = None
            phys_expr = None
            if manifestation and manifestation.expression and manifestation.expression.work:
                work = manifestation.expression.work
                phys_expr = manifestation.expression
                work_title = work.title or ""
                authors = [
                    a
                    for a in (work.meta.get("authors", []) if work.meta else [])
                    if isinstance(a, str) and a.strip().lower() not in {"unknown", "n/a", "none", ""}
                ]

            phys_work_type, phys_medium_type = _extract_intent_media_info(work, phys_expr, manifestation)
            resolved_publisher = (
                manifestation.publisher
                or ((manifestation.meta.get("publisher") or manifestation.meta.get("Publisher")) if manifestation.meta else None)
                or (work.meta.get("publisher") if (work and work.meta) else None)
                if manifestation
                else None
            )

            is_owner = str(item.owner_id) == str(g.user_id) if hasattr(g, "user_id") else False
            is_borrowed = bool(item.lent_to_user_id and str(item.lent_to_user_id) == str(g.user_id)) if hasattr(g, "user_id") else False
            can_see_location = is_owner or (scope == "household")
            combined_items_data.append(
                {
                    "id": item.id,
                    "owner_id": item.owner_id,
                    "household_id": item.household_id,
                    "status": item.status,
                    "collection_status": item.collection_status,
                    "visibility": item.visibility,
                    "is_hidden": item.is_hidden,
                    "local_barcode": item.local_barcode,
                    "physical_location": item.physical_location if can_see_location else None,
                    "lent_to_user_id": item.lent_to_user_id,
                    "lent_to_name": item.lent_to_name,
                    "manifestation_id": item.manifestation_id,
                    "work_id": work.id if work else None,
                    "work_title": work_title or (work.title if work else None),
                    "work_kind": work.work_kind if work else None,
                    "issn": work.issn if work else None,
                    "expression_id": phys_expr.id if phys_expr else None,
                    "isbn": manifestation.isbn13 if manifestation else None,
                    "ean": manifestation.ean if manifestation else None,
                    "issue_number": manifestation.issue_number if manifestation else None,
                    "cumulative_issue_number": manifestation.cumulative_issue_number if manifestation else None,
                    "volume": manifestation.volume if manifestation else None,
                    "publication_year": manifestation.publication_year if manifestation else None,
                    "publication_month": manifestation.publication_month if manifestation else None,
                    "format": (manifestation.format_type or manifestation.format) if manifestation else None,
                    "title": work_title,
                    "publisher": resolved_publisher,
                    "cover_url": manifestation.cover_url
                    or (manifestation.meta.get("cover_url") if manifestation and manifestation.meta else None),
                    "cover_status": manifestation.meta.get("cover_status") if manifestation and manifestation.meta else None,
                    "manifestation_meta": manifestation.meta if manifestation else None,
                    "authors": authors,
                    "content_type": manifestation.expression.content_type if manifestation and manifestation.expression else None,
                    "work_type": phys_work_type,
                    "medium_type": phys_medium_type,
                    "is_owner": is_owner,
                    "is_borrowed": is_borrowed,
                    "tags": [link.tag.name for link in getattr(item, "tag_links", [])],
                    "added_at": item.added_at.isoformat() if item.added_at else None,
                    "updated_at": (item.updated_at or item.added_at).isoformat() if (item.updated_at or item.added_at) else None,
                }
            )

    total = total_count if q else total_physical
    if scope in ("friends", "household") and combined_items_data:
        owner_uuids_for_labels = []
        for entry in combined_items_data:
            raw_oid = entry.get("owner_id")
            if raw_oid:
                try:
                    owner_uuids_for_labels.append(raw_oid if isinstance(raw_oid, uuid.UUID) else uuid.UUID(str(raw_oid)))
                except (ValueError, TypeError):
                    pass
        if owner_uuids_for_labels:
            owners_by_id = {
                str(u.id): u for u in db.session.execute(select(User).where(User.id.in_(list(set(owner_uuids_for_labels))))).scalars().all()
            }
            for entry in combined_items_data:
                owner_obj = owners_by_id.get(str(entry.get("owner_id")))
                if owner_obj:
                    entry["owner_username"] = owner_obj.public_username
                    entry["owner_display_name"] = owner_obj.display_name or owner_obj.public_username

    paginated_items = combined_items_data

    return jsonify(
        {
            "success": True,
            "data": paginated_items,
            "meta": {"page": page, "limit": limit, "total": total, "pages": (total + limit - 1) // limit if limit > 0 else 0},
            "pagination": {"total": total, "limit": limit, "offset": offset, "has_more": (offset + limit) < total},
            "error": None,
        }
    )


def _get_physical_item_detail(item_id: int) -> tuple[Response, int] | Response:
    item = db.session.get(Item, item_id)
    if not item:
        return jsonify({"success": False, "data": None, "error": "Item not found"}), 404

    user_id = getattr(g, "user_id", None)
    is_owner = (str(item.owner_id) == str(user_id)) if user_id else False
    is_borrowed = user_id and str(item.lent_to_user_id) == str(user_id)
    is_admin = False
    has_read_owners = False

    from app.core.friend_service import is_friend_of
    from app.core.household_service import get_or_build_my_reading_summary, is_household_member

    is_friend = is_friend_of(user_id, item.owner_id) if user_id else False
    is_household_companion = bool(user_id and item.household_id and is_household_member(item.household_id, user_id))

    user = db.session.get(User, user_id) if user_id else None
    is_admin = bool(user and any(role.name == "admin" for role in getattr(user, "roles", [])))

    if not can_read_item(user or user_id, item):
        return jsonify({"success": False, "data": None, "error": "Item not found"}), 404

    manifestation = item.manifestation
    owner_count = (
        db.session.execute(
            select(func.count(Item.id)).where(  # pylint: disable=not-callable
                Item.manifestation_id == item.manifestation_id, public_item_filter()
            )
        ).scalar()
        or 0
    )

    item_meta_payload = item.meta
    if not (is_owner or is_admin) and isinstance(item.meta, dict) and "reading_sessions" in item.meta:
        item_meta_payload = {k: v for k, v in item.meta.items() if k != "reading_sessions"}

    owner_duration_summary = _compute_reading_duration_summary(item)
    household_name = None
    if item.household_id and (is_owner or is_household_companion or is_admin):
        from app.db.auth import Household

        hh = db.session.get(Household, item.household_id)
        household_name = hh.name if hh else None

    item_data = {
        "id": item.id,
        "owner_id": str(item.owner_id) if (is_owner or is_admin or is_borrowed or is_friend or is_household_companion) else "Unavailable",
        "is_owner": is_owner,
        "is_borrowed": is_borrowed,
        "is_friend": is_friend,
        "household_id": item.household_id if (is_owner or is_household_companion or is_admin) else None,
        "household_name": household_name,
        "is_household_member": is_household_companion,
        "owner_name": None,
        "owner_count": owner_count,
        "status": item.status,
        "collection_status": item.collection_status,
        "condition": item.condition,
        "local_barcode": item.local_barcode,
        "physical_location": item.physical_location if (is_owner or is_admin or is_household_companion) else None,
        "visibility": item.visibility,
        "is_hidden": item.is_hidden,
        "manifestation_id": item.manifestation_id,
        "tags": [link.tag.name for link in getattr(item, "tag_links", [])],
        "meta": item_meta_payload,
        "map_insert_present": (item.meta or {}).get("map_insert_present"),
        "reading_duration_summary": owner_duration_summary,
        "my_reading_summary": (
            get_or_build_my_reading_summary(item, user_id, owner_summary_fallback=owner_duration_summary)
            if (user_id and (is_owner or is_household_companion or is_borrowed))
            else None
        ),
    }

    if is_owner or is_admin or is_borrowed:
        item_data["lent_to_user_id"] = item.lent_to_user_id
        item_data["lent_to_name"] = item.lent_to_name

    if is_owner or is_admin or has_read_owners or is_borrowed or is_friend or is_household_companion:
        owner = db.session.get(User, item.owner_id)
        if owner:
            item_data["owner_name"] = owner.display_name or owner.email

    if manifestation:
        item_data["isbn"] = manifestation.isbn13
        item_data["ean"] = manifestation.ean
        item_data["ean_addon"] = manifestation.ean_addon
        item_data["full_barcode"] = manifestation.full_barcode
        item_data["issue_number"] = manifestation.issue_number
        item_data["cumulative_issue_number"] = manifestation.cumulative_issue_number
        item_data["volume"] = manifestation.volume
        item_data["publication_year"] = manifestation.publication_year
        item_data["publication_month"] = manifestation.publication_month
        item_data["manifestation_meta"] = manifestation.meta
        item_data["display"] = build_display_projection(manifestation.meta, item.meta)
        item_data["publisher"] = (
            manifestation.publisher
            or ((manifestation.meta.get("publisher") or manifestation.meta.get("Publisher")) if manifestation.meta else None)
            or (
                manifestation.expression.work.meta.get("publisher")
                if (manifestation.expression.work and manifestation.expression.work.meta)
                else None
            )
            if manifestation.expression
            else manifestation.publisher
        )
        item_data["publication_date"] = manifestation.publication_date.isoformat() if manifestation.publication_date else None
        item_data["cover_url"] = manifestation.cover_url or (manifestation.meta.get("cover_url") if manifestation.meta else None)
        item_data["cover_status"] = manifestation.meta.get("cover_status") if manifestation.meta else None

        if manifestation.expression:
            expression = manifestation.expression
            item_data["expression"] = {
                "id": expression.id,
                "content_type": expression.content_type,
                "language": expression.language,
                "kind": expression.kind,
            }

            if expression.work:
                work = expression.work
                container_work_id = work.member_of[0].container_work_id if work.member_of else None
                item_data["work"] = {
                    "id": work.id,
                    "title": work.title,
                    "issn": work.issn,
                    "eissn": work.eissn,
                    "work_kind": work.work_kind,
                    "authors": [
                        a
                        for a in (work.meta.get("authors", []) if work.meta else [])
                        if isinstance(a, str) and a.strip().lower() not in {"unknown", "n/a", "none", ""}
                    ],
                    "meta": work.meta,
                    "container_work_id": container_work_id,
                    "series_memberships": [
                        {
                            "id": sm.id,
                            "series_work_id": sm.series_work_id,
                            "title": sm.series.title if sm.series else "",
                            "sequence": sm.sequence,
                        }
                        for sm in getattr(work, "series_memberships", [])
                    ],
                }

    return jsonify({"success": True, "data": item_data, "error": None})


@api_bp.route("/items/<int:item_id>", methods=["GET"])
@limiter.limit("300 per hour", override_defaults=True)
@optional_auth
def get_item_detail(item_id: int):
    """Return one item with its manifestation, expression and work."""
    if item_id <= 0:
        return jsonify({"success": False, "data": None, "error": "Item not found"}), 404
    return _get_physical_item_detail(item_id)


_MAX_READING_SESSIONS_STORED = 200


def _safe_nonneg_int(value: Any, default: int = 0) -> int:
    """Parse non-negative integers safely, ignoring booleans and malformed strings."""
    if isinstance(value, bool):
        return default
    if isinstance(value, int):
        return value if value >= 0 else default
    if isinstance(value, str):
        stripped = value.strip()
        if stripped.isdigit():
            return int(stripped)
    return default


def _compute_reading_duration_summary(item: Item) -> dict[str, Any]:
    """Build FRBR Item-scoped reading duration and transition elapsed-days summary."""
    meta = item.meta if isinstance(item.meta, dict) else {}
    raw_sessions = meta.get("reading_sessions")
    sessions = raw_sessions if isinstance(raw_sessions, list) else []
    total_minutes = _safe_nonneg_int(meta.get("total_reading_minutes"), 0)
    raw_sessions_count = meta.get("reading_sessions_count")
    sessions_count = _safe_nonneg_int(raw_sessions_count, len(sessions)) if raw_sessions_count else len(sessions)

    logs = (
        db.session.execute(
            select(ItemStatusLog)
            .filter(ItemStatusLog.item_id == item.id, ItemStatusLog.new_status.in_(["reading", "currently_reading", "read"]))
            .order_by(ItemStatusLog.changed_at.asc())
        )
        .scalars()
        .all()
    )

    started_dt: datetime | None = None
    finished_dt: datetime | None = None
    for log in logs:
        if log.new_status in ("reading", "currently_reading") and started_dt is None:
            started_dt = log.changed_at
        elif log.new_status == "read":
            finished_dt = log.changed_at

    elapsed_days: int | None = None
    if started_dt is not None and finished_dt is not None and finished_dt >= started_dt:
        elapsed_days = max(0, (finished_dt - started_dt).days)

    return {
        "total_minutes": total_minutes,
        "sessions_count": sessions_count,
        "started_at": started_dt.isoformat() if started_dt is not None else None,
        "finished_at": finished_dt.isoformat() if finished_dt is not None else None,
        "elapsed_days": elapsed_days,
    }


@api_bp.route("/items/<int:item_id>/reading-sessions", methods=["POST"])
@limiter.limit("60 per hour", override_defaults=True)
@require_auth
@require_permission(PermissionName.WRITE_ITEM)
def log_reading_session(item_id: int) -> tuple[Response, int]:
    """Log an active reading session on an owned physical Item."""
    guard_err = reject_if_federation_head_item_write()
    if guard_err:
        return guard_err

    if item_id <= 0:
        return jsonify({"error": "Item not found", "code": 404}), 404

    item = db.session.get(Item, item_id)
    if not item:
        return jsonify({"error": "Item not found", "code": 404}), 404

    user_id = getattr(g, "user_id", None)
    if not user_id or str(item.owner_id) != str(user_id):
        return jsonify({"error": "Forbidden: you do not own this item.", "code": 403}), 403

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return invalid_json_payload_response()

    try:
        payload = ReadingSessionCreateSchema(**data)
    except ValidationError as exc:
        return jsonify({"error": f"Invalid payload: {exc}", "code": 400}), 400

    meta = dict(item.meta) if isinstance(item.meta, dict) else {}
    raw_sessions = meta.get("reading_sessions")
    sessions = list(raw_sessions) if isinstance(raw_sessions, list) else []
    sessions.append(
        {
            "duration_minutes": payload.duration_minutes,
            "pages_read": payload.pages_read,
            "note": payload.note,
            "logged_at": datetime.now(UTC).isoformat(),
        }
    )
    if len(sessions) > _MAX_READING_SESSIONS_STORED:
        sessions = sessions[-_MAX_READING_SESSIONS_STORED:]

    meta["reading_sessions"] = sessions
    meta["total_reading_minutes"] = _safe_nonneg_int(meta.get("total_reading_minutes"), 0) + payload.duration_minutes
    meta["reading_sessions_count"] = _safe_nonneg_int(meta.get("reading_sessions_count"), 0) + 1
    item.meta = meta
    flag_modified(item, "meta")
    db.session.commit()

    return (
        jsonify(
            {
                "success": True,
                "data": {"reading_duration_summary": _compute_reading_duration_summary(item)},
                "error": None,
            }
        ),
        201,
    )


def _parse_update_payload(req) -> tuple[ItemUpdateSchema | None, Response | tuple[Response, int] | None]:
    """Helper to parse and validate request payload."""
    data = req.get_json(silent=True)
    if not isinstance(data, dict):
        return None, invalid_json_payload_response()

    try:
        return ItemUpdateSchema(**data), None
    except ValidationError as e:
        return None, (jsonify({"error": f"Invalid payload: {str(e)}", "code": 400}), 400)


def _update_physical_item(item_id: int, user_id: uuid.UUID | None, user: User | None) -> tuple[Response, int] | Response:
    item = db.session.get(Item, item_id)
    allowed, is_borrower_only = can_mutate_item(user or user_id, item, allow_borrower_status_only=True)
    is_household_location_editor = (not allowed) and can_edit_household_location(user or user_id, item)
    if not allowed and not is_household_location_editor:
        return jsonify({"success": False, "data": None, "error": "Item not found"}), 404

    assert item is not None
    payload, err = _parse_update_payload(request)
    if err:
        return err
    assert payload is not None

    if is_household_location_editor:
        extra_keys = set(payload.model_extra or {})
        disallowed = [f for f in payload.model_fields_set if f != "physical_location"]
        if disallowed or extra_keys or "physical_location" not in payload.model_fields_set:
            return (
                jsonify(
                    {
                        "success": False,
                        "data": None,
                        "error": "Forbidden: household members may only update physical_location on shared copies",
                    }
                ),
                403,
            )
        old_loc = item.physical_location
        new_loc = payload.physical_location.strip() if (payload.physical_location and payload.physical_location.strip()) else None
        item.physical_location = new_loc
        from app.db.core import EntityAuditLog

        db.session.add(
            EntityAuditLog(
                entity_type="item",
                entity_id=item.id,
                actor_id=user_id,
                change_type="household_location_update",
                diff={"physical_location": {"before": old_loc, "after": new_loc}},
            )
        )
        db.session.commit()
        invalidate_facets_cache(user_id)
        if item.owner_id:
            invalidate_facets_cache(item.owner_id)
        enqueue_fts_reindex("item", item.id)
        return jsonify({"success": True, "data": {"id": item.id, "physical_location": item.physical_location}, "error": None})

    if is_borrower_only:
        # Must be borrower. Borrowers can only update progress status.
        disallowed = [f for f in payload.model_fields_set if f != "status"]
        if disallowed:
            return jsonify({"success": False, "data": None, "error": "Item not found"}), 404

    if payload.status and payload.status != item.status:
        old_status = item.status
        item.status = payload.status
        log = ItemStatusLog(item_id=item.id, user_id=user_id, old_status=old_status, new_status=item.status)
        db.session.add(log)

    # Check if final status will be "lent"
    final_collection_status = payload.collection_status if payload.collection_status is not None else item.collection_status
    validation_error = None
    if final_collection_status == "lent":
        final_lent_to_user_id = payload.lent_to_user_id if "lent_to_user_id" in payload.model_fields_set else item.lent_to_user_id
        final_lent_to_name = payload.lent_to_name if "lent_to_name" in payload.model_fields_set else item.lent_to_name
        if not final_lent_to_user_id and not (final_lent_to_name and final_lent_to_name.strip()):
            validation_error = jsonify({"error": "Lent items require either a borrower user ID or a name.", "code": 400}), 400

    if payload.collection_status and payload.collection_status != item.collection_status:
        old_c_status = item.collection_status
        item.collection_status = payload.collection_status
        log = ItemStatusLog(item_id=item.id, user_id=user_id, old_status=old_c_status, new_status=item.collection_status)
        db.session.add(log)
        # If we transition away from "lent", auto-clear borrower details
        if old_c_status == "lent" and payload.collection_status != "lent":
            if "lent_to_user_id" not in payload.model_fields_set:
                item.lent_to_user_id = None
            if "lent_to_name" not in payload.model_fields_set:
                item.lent_to_name = None

    if "lent_to_user_id" in payload.model_fields_set:
        item.lent_to_user_id = uuid.UUID(payload.lent_to_user_id) if payload.lent_to_user_id else None
    if "lent_to_name" in payload.model_fields_set:
        item.lent_to_name = payload.lent_to_name
    if "local_barcode" in payload.model_fields_set:
        item.local_barcode = payload.local_barcode.strip() if (payload.local_barcode and payload.local_barcode.strip()) else None
    if "physical_location" in payload.model_fields_set:
        item.physical_location = (
            payload.physical_location.strip() if (payload.physical_location and payload.physical_location.strip()) else None
        )
    if "condition" in payload.model_fields_set:
        item.condition = payload.condition.strip() if (payload.condition and payload.condition.strip()) else None
    if payload.visibility is not None:
        item.set_visibility(payload.visibility)
    elif payload.is_hidden is not None:
        item.is_hidden = payload.is_hidden
        item.visibility = "private" if payload.is_hidden else "public"
    prev_household_id = item.household_id
    if "household_id" in payload.model_fields_set:
        if not user_id or str(item.owner_id) != str(user_id):
            return (
                jsonify(
                    {
                        "success": False,
                        "data": None,
                        "error": "Forbidden: only the item owner can update household membership",
                    }
                ),
                403,
            )
        if payload.household_id is not None:
            from app.core.household_service import is_household_member

            if not is_household_member(payload.household_id, user_id):
                return (
                    jsonify(
                        {
                            "success": False,
                            "data": None,
                            "error": "Forbidden: not a member of target household",
                        }
                    ),
                    403,
                )
        item.household_id = payload.household_id

    # Optional metadata update from extra fields or meta field
    metadata = payload.model_extra or {}
    if isinstance(payload.meta, dict):
        metadata.update(payload.meta)

    # BOLA protection: block sensitive fields
    forbidden = {"owner_id", "id", "created_at"}
    if validation_error is None and any(k in metadata for k in forbidden):
        validation_error = jsonify({"success": False, "error": "Invalid payload: forbidden fields"}), 400

    if validation_error is not None:
        return validation_error

    _ITEM_ONLY_KEYS = {
        "build_status",
        "missing_pieces_count",
        "instructions_included",
        "box_condition",
        "map_insert_present",
    }
    _DISALLOWED_ITEM_META_KEYS = {"format", "Format", "type", "isbn", "isbn13", "publisher", "Publisher", "format_type"}
    _DERIVED_ITEM_META_KEYS = {"total_reading_minutes", "reading_sessions_count", "reading_sessions"}

    item_meta = dict(item.meta or {})
    if payload.build_status is not None:
        item_meta["build_status"] = payload.build_status
    if payload.missing_pieces_count is not None:
        item_meta["missing_pieces_count"] = payload.missing_pieces_count
    if payload.instructions_included is not None:
        item_meta["instructions_included"] = payload.instructions_included
    if payload.box_condition is not None:
        item_meta["box_condition"] = payload.box_condition
    if payload.map_insert_present is not None:
        item_meta["map_insert_present"] = payload.map_insert_present

    for k in _ITEM_ONLY_KEYS:
        if k in metadata:
            item_meta[k] = metadata[k]

    # Persist item-scoped metadata strictly to Item; never mutate shared Manifestation.meta,
    # copy carrier/format fields into item.meta (FRBR F5 <-> F3 boundary), or overwrite
    # session-derived reading totals directly via item edits.
    allowed_meta = {
        k: v for k, v in metadata.items() if k not in forbidden and k not in _DISALLOWED_ITEM_META_KEYS and k not in _DERIVED_ITEM_META_KEYS
    }
    item_meta.update(allowed_meta)
    for key in _DISALLOWED_ITEM_META_KEYS:
        item_meta.pop(key, None)
    item.meta = item_meta
    flag_modified(item, "meta")

    sync_tags(item.id, user_id, payload.tags)

    try:
        db.session.commit()
        # Tag/status changes alter this user's facet counts.
        if prev_household_id != item.household_id:
            from app.core.household_service import invalidate_household_facets_cache

            for hid in {prev_household_id, item.household_id}:
                if hid is not None:
                    invalidate_household_facets_cache(hid, extra_user_ids=[user_id])
            invalidate_facets_cache(user_id)
        else:
            invalidate_facets_cache(user_id)
        enqueue_fts_reindex("item", item.id)
        publish_transition_event(
            "item_updated",
            {
                "item_id": item.id,
                "manifestation_id": item.manifestation_id,
                "user_id": str(user_id) if user_id else None,
                "status": item.status,
                "collection_status": item.collection_status,
            },
        )
        return jsonify(
            {
                "success": True,
                "data": {
                    "id": item.id,
                    "local_barcode": item.local_barcode,
                    "physical_location": item.physical_location,
                    "condition": item.condition,
                    "visibility": item.visibility,
                    "is_hidden": item.is_hidden,
                    "household_id": item.household_id,
                    "map_insert_present": (item.meta or {}).get("map_insert_present"),
                    "build_status": (item.meta or {}).get("build_status"),
                    "missing_pieces_count": (item.meta or {}).get("missing_pieces_count"),
                    "instructions_included": (item.meta or {}).get("instructions_included"),
                    "box_condition": (item.meta or {}).get("box_condition"),
                },
                "error": None,
            }
        )
    except (db.exc.SQLAlchemyError, db.exc.DBAPIError) as e:
        db.session.rollback()
        logger.exception("Failed to update physical item %s: %s", item_id, e)
        return jsonify({"success": False, "data": None, "error": "An internal database error occurred while processing the request."}), 500


@api_bp.route("/items/<int:item_id>", methods=["PUT", "PATCH"])
@require_auth
@require_physical_item
def update_item(item_id: int):
    """Update a physical item by ID.

    Only positive IDs are accepted. Wishlist operations are handled by
    the dedicated ``/api/wishlist`` blueprint.
    """
    head_guard = reject_if_federation_head_item_write()
    if head_guard is not None:
        return head_guard

    user_id = getattr(g, "user_id", None)
    user = db.session.get(User, user_id) if user_id else None
    return _update_physical_item(item_id, user_id, user)


def _delete_physical_item(item_id: int, user_id: uuid.UUID | None) -> tuple[Response, int] | Response:
    item = db.session.get(Item, item_id)
    if not item:
        return jsonify({"success": False, "data": None, "error": "Item not found"}), 404

    if not user_id or not verify_item_ownership(item_id, user_id):
        return jsonify({"success": False, "data": None, "error": "Forbidden"}), 403

    from app.db.roadmap import RoadmapItem

    referenced = db.session.execute(select(RoadmapItem.id).where(RoadmapItem.item_id == item_id).limit(1)).scalar_one_or_none()
    if referenced is not None:
        return (
            jsonify(
                {
                    "success": False,
                    "data": None,
                    "error": "Item cannot be deleted because it is referenced by a reading roadmap. Remove the roadmap entry first.",
                    "code": 409,
                }
            ),
            409,
        )

    user_obj = db.session.get(User, user_id)
    item_clone = Item(id=item.id, is_hidden=item.is_hidden, manifestation_id=item.manifestation_id)

    db.session.delete(item)
    db.session.commit()
    # Facet counts for this user changed; drop the cached entries.
    invalidate_facets_cache(user_id)

    if item_clone.manifestation_id:
        enqueue_fts_reindex("manifestation", item_clone.manifestation_id)
    publish_transition_event(
        "item_deleted",
        {
            "item_id": item_id,
            "manifestation_id": item_clone.manifestation_id,
            "user_id": str(user_id) if user_id else None,
        },
    )

    try:
        from app.core.federation_dispatch import dispatch_collection_update

        if user_obj:
            dispatch_collection_update(user_obj, item_clone, action="Delete")
    except Exception as fed_exc:
        current_app.logger.warning("Federation collection delete dispatch failed: %s", fed_exc)

    return jsonify({"success": True, "data": {"id": item_id}, "error": None})


@api_bp.route("/items/<int:item_id>", methods=["DELETE"])
@require_auth
@require_permission(PermissionName.DELETE_ITEM)
@require_physical_item
@require_item_access()
def delete_item(item_id: int):
    """Delete a physical item.

    Only the item is removed; the manifestation it referenced is left intact,
    because a work may still be shelved on another copy."""
    head_guard = reject_if_federation_head_item_write()
    if head_guard is not None:
        return head_guard

    user_id = getattr(g, "user_id", None)
    try:
        return _delete_physical_item(item_id, user_id)
    except (db.exc.SQLAlchemyError, db.exc.DBAPIError) as e:
        db.session.rollback()
        err_msg = str(e).lower()
        if "roadmap_items" in err_msg or "fk_roadmap_items" in err_msg or "foreign key" in err_msg:
            return (
                jsonify(
                    {
                        "success": False,
                        "data": None,
                        "error": "Item cannot be deleted because it is referenced by a reading roadmap. Remove the roadmap entry first.",
                        "code": 409,
                    }
                ),
                409,
            )
        logger.exception("Failed to delete physical item %s: %s", item_id, e)
        return jsonify({"success": False, "data": None, "error": "An internal database error occurred while processing the request."}), 500


@api_bp.route("/items/<int(signed=True):item_id>/collections", methods=["GET"])
@require_auth
@require_physical_item
@require_item_access()
def get_item_collections(item_id: int) -> Response | tuple[Response, int]:
    """List the named collections an item belongs to."""
    user_id = getattr(g, "user_id", None)
    item = db.session.get(Item, item_id)
    if not item:
        return jsonify({"success": False, "error": "Item not found"}), 404
    if not user_id or not verify_item_ownership(item_id, user_id):
        return jsonify({"success": False, "error": "Forbidden"}), 403

    links = (
        db.session.execute(
            select(UserCollection)
            .join(UserCollectionItem, UserCollectionItem.collection_id == UserCollection.id)
            .where(UserCollectionItem.item_id == item_id)
        )
        .scalars()
        .all()
    )
    collections_data = [{"id": c.id, "name": c.name, "parent_id": c.parent_id} for c in links]
    return jsonify({"success": True, "data": {"collections": collections_data}, "error": None})


def _guard_add_item_to_collection(item_id: int) -> tuple[dict | None, tuple[Response, int] | None]:
    """Validate preconditions for adding an item to a collection.

    Returns:
        (dict, None) on success with validated payload data.
        (None, tuple[Response, int]) on validation failure.
    """
    user_id = getattr(g, "user_id", None)

    payload_json = request.get_json(silent=True)
    try:
        payload = ItemCollectionLinkSchema(**(payload_json or {}))
    except ValidationError as e:
        return None, (jsonify({"success": False, "error": e.errors()}), 400)

    item = db.session.get(Item, item_id)
    if not item:
        return None, (jsonify({"success": False, "error": "Item not found"}), 404)
    if not user_id or not verify_item_ownership(item_id, user_id):
        return None, (jsonify({"success": False, "error": "Forbidden"}), 403)

    collection = (
        db.session.execute(
            select(UserCollection).where(
                UserCollection.id == payload.collection_id,
                UserCollection.owner_id == item.owner_id,
            )
        )
        .scalars()
        .first()
    )
    if not collection:
        return None, (jsonify({"success": False, "error": "Collection not found"}), 404)

    existing = (
        db.session.execute(
            select(UserCollectionItem).where(
                UserCollectionItem.collection_id == payload.collection_id,
                UserCollectionItem.item_id == item_id,
            )
        )
        .scalars()
        .first()
    )
    if existing:
        return None, (jsonify({"success": False, "error": "Item is already in this collection"}), 409)

    return {"collection_id": payload.collection_id}, None


@api_bp.route("/items/<int(signed=True):item_id>/collections", methods=["POST"])
@limiter.limit("60 per minute", override_defaults=True)
@require_auth
@require_permission(PermissionName.WRITE_ITEM)
@require_physical_item
@require_item_access()
def add_item_to_collection(item_id: int) -> Response | tuple[Response, int]:
    """Link an owned item to a named collection.

    Creates a UserCollectionItem association. The item must belong to the
    authenticated user. Virtual wishlist items (item_id < 0) are rejected
    because they have no physical copy to shelve.
    """
    head_guard = reject_if_federation_head_item_write()
    if head_guard is not None:
        return head_guard

    validated, err = _guard_add_item_to_collection(item_id)
    if err is not None:
        return err
    assert validated is not None  # Narrowed by err check above

    collection_id = validated["collection_id"]

    try:
        link = UserCollectionItem(collection_id=collection_id, item_id=item_id)
        db.session.add(link)
        db.session.commit()
        return jsonify({"success": True, "data": {"item_id": item_id, "collection_id": collection_id}})
    except (db.exc.SQLAlchemyError, db.exc.DBAPIError) as e:
        db.session.rollback()
        logger.error("Database error linking item %s to collection %s: %s", item_id, collection_id, str(e))
        return jsonify({"success": False, "error": "An internal database error occurred while processing the request."}), 500


@api_bp.route("/items/<int(signed=True):item_id>/collections/<int:collection_id>", methods=["DELETE"])
@limiter.limit("60 per minute", override_defaults=True)
@require_auth
@require_permission(PermissionName.WRITE_ITEM)
@require_physical_item
@require_item_access()
def remove_item_from_collection(item_id: int, collection_id: int) -> Response | tuple[Response, int]:
    """Unlink an owned item from a named collection.

    Removes the UserCollectionItem association without deleting the Item itself.
    """
    head_guard = reject_if_federation_head_item_write()
    if head_guard is not None:
        return head_guard

    user_id = getattr(g, "user_id", None)

    item = db.session.get(Item, item_id)
    if not item:
        return jsonify({"success": False, "error": "Item not found"}), 404
    if not user_id or not verify_item_ownership(item_id, user_id):
        return jsonify({"success": False, "error": "Forbidden"}), 403

    link = (
        db.session.execute(
            select(UserCollectionItem).where(
                UserCollectionItem.collection_id == collection_id,
                UserCollectionItem.item_id == item_id,
            )
        )
        .scalars()
        .first()
    )
    if not link:
        return jsonify({"success": False, "error": "Item is not in this collection"}), 404

    try:
        db.session.delete(link)
        db.session.commit()
        return jsonify({"success": True, "data": {"item_id": item_id, "collection_id": collection_id}})
    except (db.exc.SQLAlchemyError, db.exc.DBAPIError) as e:
        db.session.rollback()
        logger.error("Database error unlinking item %s from collection %s: %s", item_id, collection_id, str(e))
        return jsonify({"success": False, "error": "An internal database error occurred while processing the request."}), 500


@api_bp.route("/item/<isbn>", methods=["GET"])
@optional_auth
def get_items_by_isbn(isbn: str) -> Response | tuple[Response, int]:
    """List every physical item of the manifestation with this ISBN.

    The endpoint a scanner uses to decide whether a code is already shelved."""
    manifestation = db.session.execute(select(Manifestation).where(Manifestation.isbn13 == isbn)).scalars().first()
    if not manifestation:
        return jsonify({"error": f"Manifestation not found for ISBN = {isbn}"}), 404

    user_id = getattr(g, "user_id", None)
    vis_filter = db.or_(Item.owner_id == user_id, public_item_filter()) if user_id else public_item_filter()
    items = db.session.execute(select(Item).where(Item.manifestation_id == manifestation.id, vis_filter)).scalars().all()
    if not items:
        return jsonify({"error": f"No items found for ISBN = {isbn}"}), 404

    return jsonify({"ids": [item.id for item in items]})


def _resolve_item_visibility_and_hidden(
    user_id: uuid.UUID | str | None,
    payload_json: dict | None,
    schema_is_hidden: bool | None = None,
    schema_visibility: str | None = None,
) -> tuple[str, bool]:
    """Determine (visibility, is_hidden) for an item based on payload and user defaults.

    Priority:
    1. Explicit `visibility` in payload JSON or schema.
    2. Explicit `is_public` boolean in the payload JSON.
    3. Explicit `is_hidden` boolean in the payload JSON or schema.
    4. User's configured `default_item_visibility` (defaults to 'friends_only').
    """
    raw_vis = None
    if payload_json and "visibility" in payload_json and payload_json["visibility"]:
        raw_vis = payload_json["visibility"]
    elif schema_visibility:
        raw_vis = schema_visibility

    from app.db.core import ITEM_VISIBILITIES

    if raw_vis in ITEM_VISIBILITIES:
        return raw_vis, (raw_vis != "public")

    if payload_json and "is_public" in payload_json:
        is_pub = bool(payload_json["is_public"])
        return ("public" if is_pub else "private"), not is_pub

    if payload_json and "is_hidden" in payload_json:
        is_hid = bool(payload_json["is_hidden"])
        return ("private" if is_hid else "public"), is_hid

    if schema_is_hidden is not None:
        is_hid = bool(schema_is_hidden)
        return ("private" if is_hid else "public"), is_hid

    if user_id:
        u_id = uuid.UUID(str(user_id)) if not isinstance(user_id, uuid.UUID) else user_id
        user = db.session.get(User, u_id)
        if user and getattr(user, "default_item_visibility", None):
            vis = user.default_item_visibility
            return vis, (vis != "public")

    return "friends_only", True


def _resolve_item_hidden_state(
    user_id: uuid.UUID | str | None,
    payload_json: dict | None,
    schema_is_hidden: bool | None,
) -> bool:
    """Determine whether an item should be hidden (private) or visible (public)."""
    _, is_hidden = _resolve_item_visibility_and_hidden(user_id, payload_json, schema_is_hidden)
    return is_hidden


@api_bp.route("/item/<isbn>", methods=["POST"])
@require_auth
@require_permission(PermissionName.WRITE_ITEM)
def add_item(isbn: str) -> Response | tuple[Response, int]:
    """Shelve a physical copy of the manifestation with this ISBN.

    Creates the item against an existing manifestation; it does not create
    bibliographic records, which is what ingest does."""
    user_id = getattr(g, "user_id", None)
    if not user_id:
        return jsonify({"success": False, "data": None, "error": "Unauthorized"}), 401

    manifestation = db.session.execute(select(Manifestation).where(Manifestation.isbn13 == isbn)).scalars().first()

    if not manifestation:
        # Explicit ingestion. `GET /api/isbn/<isbn>` is read-only by design, so
        # the POST endpoint owns creating the FRBR hierarchy and scheduling
        # background cover/LOD work.
        canonical_isbn = isbn_utils.canonicalize_isbn(isbn)
        if not canonical_isbn:
            return jsonify({"success": False, "data": None, "error": f"Manifestation not found for ISBN = {isbn}"}), 404

        try:
            metadata = isbn_utils.fetch_isbn_metadata(canonical_isbn)
        except Exception:
            current_app.logger.exception("External provider failed during ISBN metadata lookup for %s", isbn)
            return jsonify({"success": False, "data": None, "error": f"Manifestation not found for ISBN = {isbn}"}), 404

        if not metadata:
            return jsonify({"success": False, "data": None, "error": f"Manifestation not found for ISBN = {isbn}"}), 404

        manifestation = persist_isbn_manifestation(canonical_isbn, metadata)

    payload_json = request.get_json(silent=True)
    payload = None
    error_response = None
    if not isinstance(payload_json, dict):
        if payload_json is None and not request.data:
            payload_json = {}
        else:
            error_response = invalid_json_payload_response()

    if not error_response:
        assert isinstance(payload_json, dict)
        try:
            payload = ItemCreateSchema(**payload_json)
        except (ValidationError, TypeError) as e:
            error_response = jsonify({"error": f"Invalid payload: {str(e)}", "code": 400}), 400

    if error_response:
        return error_response
    assert payload is not None

    if payload.collection_status == "wish_list":
        return _add_wishlist_by_manifestation(user_id, manifestation, payload)

    guard_err = reject_if_federation_head_item_write()
    if guard_err:
        return guard_err

    metadata = payload.model_extra or {}
    if isinstance(payload.meta, dict):
        metadata.update(payload.meta)

    if metadata:
        current_user = db.session.get(User, user_id)
        can_edit_catalog = bool(
            current_user
            and (
                any(role.name == "admin" for role in getattr(current_user, "roles", []))
                or current_user.has_permission(PermissionName.WRITE_METADATA)
            )
        )
        if can_edit_catalog:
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

    if payload.collection_status == "lent":
        if not payload.lent_to_user_id and not (payload.lent_to_name or "").strip():
            return jsonify({"error": "Lent items require either a borrower user ID or a name.", "code": 400}), 400

    from app.core.household_service import resolve_default_household_id_for_user

    visibility, is_hidden = _resolve_item_visibility_and_hidden(user_id, payload_json, payload.is_hidden, payload.visibility)
    item = Item(
        manifestation_id=manifestation.id,
        owner_id=user_id,
        household_id=resolve_default_household_id_for_user(user_id),
        status=payload.status or "want_to_read",
        collection_status=payload.collection_status,
        local_barcode=payload.local_barcode,
        lent_to_user_id=uuid.UUID(payload.lent_to_user_id) if payload.lent_to_user_id else None,
        lent_to_name=payload.lent_to_name,
        visibility=visibility,
        is_hidden=is_hidden,
        meta={},
    )
    db.session.add(item)
    try:
        db.session.flush()
        log_initial_item_status(item.id, user_id, item.status, item.collection_status)
        sync_tags(item.id, user_id, payload.tags)
        fulfill_wishlist_intent_for_manifestation(user_id, manifestation)
        db.session.commit()
        # A new item changes this user's facet counts.
        invalidate_facets_cache(user_id)
        from app.core.events import publish_transition_event
        from app.core.tasks import enqueue_fts_reindex

        enqueue_fts_reindex("item", item.id)
        publish_transition_event(
            "item_created",
            {
                "item_id": item.id,
                "manifestation_id": manifestation.id,
                "user_id": str(user_id) if user_id else None,
                "status": item.status,
                "collection_status": item.collection_status,
            },
        )
        return jsonify(
            {
                "success": True,
                "data": {
                    "item_id": item.id,
                    "manifestation_id": manifestation.id,
                    "local_barcode": item.local_barcode,
                },
                "error": None,
            }
        )
    except (db.exc.SQLAlchemyError, db.exc.DBAPIError) as e:
        db.session.rollback()
        current_app.logger.exception("Failed to add item for ISBN %s for user %s: %s", isbn, user_id, e)
        return jsonify({"success": False, "data": None, "error": "Failed to create item"}), 500


def _add_wishlist_by_manifestation(
    user_id: uuid.UUID,
    manifestation: Manifestation,
    payload: ItemCreateSchema | ItemManualCreateSchema,
) -> tuple[Response, int]:
    """Helper to route wishlist creation to UserWorkIntent."""
    intent = upsert_wishlist_intent_for_manifestation(
        user_id,
        manifestation,
        status=payload.status,
        is_hidden=bool(payload.is_hidden),
    )
    if not intent:
        return (
            jsonify({"success": False, "data": None, "error": "Work not found for manifestation"}),
            500,
        )

    db.session.commit()
    return (
        jsonify(
            {
                "success": True,
                "data": {"item_id": None, "intent_id": intent.id, "manifestation_id": manifestation.id},
                "error": None,
            }
        ),
        200,
    )


@api_bp.route("/manifestations/<int:manifestation_id>/add", methods=["POST"])
@require_auth
@require_permission(PermissionName.WRITE_ITEM)
def add_item_by_manifestation(manifestation_id: int) -> Response | tuple[Response, int]:
    """Add a new item to the user collection by manifestation ID (no ISBN required)."""
    user_id = getattr(g, "user_id", None)
    if not user_id:
        return jsonify({"success": False, "data": None, "error": "Unauthorized"}), 401

    manifestation = db.session.get(Manifestation, manifestation_id)
    if not manifestation:
        return jsonify({"success": False, "data": None, "error": "Manifestation not found"}), 404

    payload_json = request.get_json(silent=True)
    payload = None
    error_response = None
    if not isinstance(payload_json, dict):
        if payload_json is None and not request.data:
            payload_json = {}
        else:
            error_response = invalid_json_payload_response()

    if not error_response:
        try:
            assert isinstance(payload_json, dict)
            payload = ItemCreateSchema(**payload_json)
        except (ValidationError, TypeError) as e:
            error_response = jsonify({"error": f"Invalid payload: {str(e)}", "code": 400}), 400

    if error_response:
        return error_response
    assert payload is not None

    if payload.collection_status == "lent":
        if not payload.lent_to_user_id and not (payload.lent_to_name or "").strip():
            return jsonify({"error": "Lent items require either a borrower user ID or a name.", "code": 400}), 400

    if payload.collection_status == "wish_list":
        return _add_wishlist_by_manifestation(user_id, manifestation, payload)

    guard_err = reject_if_federation_head_item_write()
    if guard_err:
        return guard_err

    from app.core.household_service import resolve_default_household_id_for_user

    visibility, is_hidden = _resolve_item_visibility_and_hidden(user_id, payload_json, payload.is_hidden, payload.visibility)
    item = Item(
        manifestation_id=manifestation.id,
        owner_id=user_id,
        household_id=resolve_default_household_id_for_user(user_id),
        status=payload.status or "want_to_read",
        collection_status=payload.collection_status,
        local_barcode=payload.local_barcode,
        lent_to_user_id=uuid.UUID(payload.lent_to_user_id) if payload.lent_to_user_id else None,
        lent_to_name=payload.lent_to_name,
        visibility=visibility,
        is_hidden=is_hidden,
        meta={},
    )
    db.session.add(item)
    db.session.flush()
    log_initial_item_status(item.id, user_id, item.status, item.collection_status)
    if payload.collection_id:
        collection = (
            db.session.execute(
                select(UserCollection).where(
                    UserCollection.id == payload.collection_id,
                    UserCollection.owner_id == user_id,
                )
            )
            .scalars()
            .first()
        )
        if not collection:
            return jsonify({"error": "Collection not found", "code": 404}), 404
        link = UserCollectionItem(collection_id=payload.collection_id, item_id=item.id)
        db.session.add(link)
    sync_tags(item.id, user_id, payload.tags)
    fulfill_wishlist_intent_for_manifestation(user_id, manifestation)
    db.session.commit()
    invalidate_facets_cache(user_id)
    from app.core.events import publish_transition_event
    from app.core.tasks import enqueue_fts_reindex

    enqueue_fts_reindex("item", item.id)
    publish_transition_event(
        "item_created",
        {
            "item_id": item.id,
            "manifestation_id": manifestation.id,
            "user_id": str(user_id) if user_id else None,
            "status": item.status,
            "collection_status": item.collection_status,
        },
    )

    return jsonify(
        {
            "success": True,
            "data": {
                "item_id": item.id,
                "manifestation_id": manifestation.id,
                "local_barcode": item.local_barcode,
            },
            "error": None,
        }
    )


@api_bp.route("/items/bulk", methods=["POST"])
@require_auth
def add_items_bulk() -> Response | tuple[Response, int]:
    """Bulk add multiple manifestations to user's collection."""
    user_id = getattr(g, "user_id", None)
    if not user_id:
        return jsonify({"success": False, "data": None, "error": "Unauthorized"}), 401

    payload_json = request.get_json(silent=True)
    payload = None
    error_response = None
    if not isinstance(payload_json, dict):
        error_response = invalid_json_payload_response()
    else:
        try:
            payload = ItemBulkCreateSchema(**payload_json)
        except ValidationError as e:
            error_response = jsonify({"error": f"Invalid payload: {str(e)}", "code": 400}), 400

    if error_response:
        return error_response
    assert payload is not None

    if payload.collection_status != "wish_list":
        guard_err = reject_if_federation_head_item_write()
        if guard_err:
            return guard_err

    if payload.collection_status == "lent":
        return jsonify({"error": "Lent items require either a borrower user ID or a name.", "code": 400}), 400

    manifestations = db.session.execute(select(Manifestation).where(Manifestation.id.in_(payload.manifestation_ids))).scalars().all()
    if not manifestations:
        return jsonify({"success": False, "data": None, "error": "No valid manifestations found"}), 404

    if payload.collection_status == "wish_list":
        intents = []
        for man in manifestations:
            intent = upsert_wishlist_intent_for_manifestation(
                user_id,
                man,
                status=payload.status,
                is_hidden=bool(payload.is_hidden),
            )
            if intent is not None:
                intents.append(intent)
        db.session.commit()
        return jsonify(
            {
                "success": True,
                "data": {"item_ids": [], "intent_ids": [i.id for i in intents], "manifestation_ids": [m.id for m in manifestations]},
                "error": None,
            }
        )

    bulk_visibility, bulk_is_hidden = _resolve_item_visibility_and_hidden(
        user_id, payload_json, schema_is_hidden=payload.is_hidden, schema_visibility=payload.visibility
    )
    from app.core.household_service import resolve_default_household_id_for_user

    auto_household_id = resolve_default_household_id_for_user(user_id)
    created_items = []
    for man in manifestations:
        status = payload.status
        if not status:
            content_type = man.expression.content_type if man.expression else "text"
            from app.core.taxonomy import CATEGORY_PROGRESS_STATUSES, FORMAT_ALIAS_TO_CATEGORY, MediaCategory

            _fmt_lower = (content_type or "").lower()
            category = _fmt_lower if _fmt_lower in MediaCategory.ALL else FORMAT_ALIAS_TO_CATEGORY.get(_fmt_lower, MediaCategory.TEXT)
            statuses = CATEGORY_PROGRESS_STATUSES.get(category, ("want_to_read",))
            status = statuses[0]

        item = Item(
            manifestation_id=man.id,
            owner_id=user_id,
            household_id=auto_household_id,
            status=status,
            collection_status=payload.collection_status,
            visibility=bulk_visibility,
            is_hidden=bulk_is_hidden,
            meta={},
        )
        db.session.add(item)
        created_items.append(item)

    try:
        db.session.flush()
        for item in created_items:
            log_initial_item_status(item.id, user_id, item.status, item.collection_status)
        for man in manifestations:
            fulfill_wishlist_intent_for_manifestation(user_id, man)
        db.session.commit()
        invalidate_facets_cache(user_id)
        return jsonify(
            {
                "success": True,
                "data": {"item_ids": [i.id for i in created_items], "manifestation_ids": [m.id for m in manifestations]},
                "error": None,
            }
        )
    except (db.exc.SQLAlchemyError, db.exc.DBAPIError) as e:
        db.session.rollback()
        current_app.logger.exception("Failed to bulk add items for user %s: %s", user_id, e)
        return jsonify({"success": False, "data": None, "error": "Failed to create items"}), 500


@api_bp.route("/items/manual", methods=["POST"])
@require_auth
@require_permission(PermissionName.WRITE_ITEM)
def add_item_manual() -> Response | tuple[Response, int]:
    """Add a new item manually when ISBN is not available. Expects JSON with Title, Authors, Format."""
    user_id = getattr(g, "user_id", None)
    if not user_id:
        return jsonify({"success": False, "data": None, "error": "Unauthorized"}), 401

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return invalid_json_payload_response()

    try:
        payload = ItemManualCreateSchema(**data)
    except (ValidationError, TypeError) as e:
        return jsonify({"error": f"Invalid payload: {str(e)}", "code": 400}), 400

    if payload.collection_status != "wish_list":
        guard_err = reject_if_federation_head_item_write()
        if guard_err:
            return guard_err

    title = payload.Title
    raw_authors = payload.Authors
    if isinstance(raw_authors, str):
        raw_authors = [raw_authors]
    authors = [
        str(a).strip()
        for a in (raw_authors or [])
        if isinstance(a, str) and a.strip() and a.strip().lower() not in {"unknown", "n/a", "none"}
    ]
    content_type = payload.Format
    isbn = payload.ISBN
    pub_date_str = payload.PublicationDate

    # Derive a sensible default progress status from the media format using canonical mapping.
    from app.core.taxonomy import CATEGORY_PROGRESS_STATUSES, MediaCategory

    _fmt_lower = (content_type or "").lower()
    if _fmt_lower in MediaCategory.ALL:
        category = _fmt_lower
    else:
        from app.core.taxonomy import FORMAT_ALIAS_TO_CATEGORY

        category = FORMAT_ALIAS_TO_CATEGORY.get(_fmt_lower, MediaCategory.TEXT)

    statuses = CATEGORY_PROGRESS_STATUSES.get(category, ("want_to_read",))
    if payload.collection_status == "wish_list":
        default_status = next((s for s in statuses if s.startswith("want_to_")), statuses[0])
    else:
        default_status = statuses[0]

    try:
        from app.utils.issn import is_977_periodical_barcode, is_valid_issn

        item_only_keys = {
            "collection_status",
            "status",
            "local_barcode",
            "lent_to_user_id",
            "lent_to_name",
            "visibility",
            "is_hidden",
            "tags",
        }
        extra_dump = {k: v for k, v in payload.model_dump().items() if k not in item_only_keys and v is not None}
        if "Publisher" in extra_dump and not extra_dump.get("publisher"):
            extra_dump["publisher"] = extra_dump["Publisher"]
        extra_dump["Authors"] = authors
        is_serial_manual = (
            _fmt_lower in ("magazine", "journal", "periodical", "serial")
            or extra_dump.get("work_kind") == "serial"
            or bool(extra_dump.get("issn"))
            or is_977_periodical_barcode(isbn)
            or is_valid_issn(isbn)
        )

        # --- Try to reuse an existing manifestation when identifier clashes (retry scenario) ---
        existing_manifestation: Manifestation | None = None
        normalised_isbn: str | None = None
        is_lego_manual = category == MediaCategory.LEGO
        if is_serial_manual:
            from app.core.ingest import IngestService

            serial_meta = dict(extra_dump)
            serial_meta.setdefault("title", title)
            serial_meta["authors"] = authors
            if isbn:
                if is_valid_issn(isbn) and not serial_meta.get("issn"):
                    serial_meta["issn"] = isbn
                else:
                    serial_meta.setdefault("barcode", isbn)
            if pub_date_str and not serial_meta.get("publication_year"):
                year_part = str(pub_date_str).split("-")[0]
                if year_part.isdigit():
                    serial_meta["publication_year"] = int(year_part)
            try:
                manifestation = IngestService.ingest_serial_from_meta(serial_meta, commit=False)
            except ValueError as exc:
                db.session.rollback()
                return jsonify({"error": str(exc), "code": 400}), 400
        elif is_lego_manual:
            from app.core.taxonomy import FORMAT_TO_CATEGORY, MediaFormat

            lego_format = _fmt_lower if FORMAT_TO_CATEGORY.get(_fmt_lower) == MediaCategory.LEGO else MediaFormat.STANDARD_SET
            raw_set_num = str(isbn or extra_dump.get("set_number") or extra_dump.get("set_num") or "").strip()
            base_set_num = raw_set_num.split("-", 1)[0] if "-" in raw_set_num else raw_set_num
            if raw_set_num:
                escaped_base = base_set_num.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
                lego_conditions = [
                    Manifestation.barcode == raw_set_num,
                    Manifestation.barcode == base_set_num,
                    Manifestation.meta["set_number"].as_string() == raw_set_num,
                    Manifestation.meta["set_number"].as_string() == base_set_num,
                    Manifestation.meta["set_number"].as_string().like(f"{escaped_base}-%", escape="\\"),
                ]
                existing_manifestation = (
                    db.session.execute(
                        select(Manifestation).join(Expression).where(Expression.content_type == MediaCategory.LEGO, or_(*lego_conditions))
                    )
                    .scalars()
                    .first()
                )

            if existing_manifestation:
                manifestation = existing_manifestation
            else:
                work = Work(title=title, meta={"authors": authors, "description": payload.Description})
                db.session.add(work)
                db.session.flush()

                expression = Expression(work_id=work.id, content_type=MediaCategory.LEGO, language="en", meta={})
                db.session.add(expression)
                db.session.flush()

                lego_meta = dict(extra_dump)
                lego_meta.pop("ISBN", None)
                lego_meta.pop("isbn", None)
                lego_meta["format"] = lego_format
                lego_meta["category"] = MediaCategory.LEGO
                if raw_set_num:
                    lego_meta["set_number"] = raw_set_num
                    lego_meta.setdefault("barcode", raw_set_num)

                manifestation = Manifestation(
                    expression_id=expression.id,
                    format=lego_format,
                    format_type=lego_format,
                    barcode=raw_set_num[:50] if raw_set_num else None,
                    meta=lego_meta,
                )
                if pub_date_str:
                    from datetime import date

                    try:
                        manifestation.publication_date = date.fromisoformat(pub_date_str)
                    except (ValueError, TypeError):
                        pass
                db.session.add(manifestation)
                db.session.flush()
        else:
            if isbn:
                normalised_isbn = str(isbn).replace("-", "").replace(" ", "").strip()
                existing_manifestation = (
                    db.session.execute(select(Manifestation).where(Manifestation.isbn13 == normalised_isbn)).scalars().first()
                )

            if existing_manifestation:
                # Manifestation already exists — just create a new Item linked to it
                manifestation = existing_manifestation
            else:
                work = Work(title=title, meta={"authors": authors, "description": payload.Description})
                db.session.add(work)
                db.session.flush()

                expression = Expression(work_id=work.id, content_type=content_type, language="en", meta={})
                db.session.add(expression)
                db.session.flush()

                # Store all extra fields in meta
                manifestation = Manifestation(expression_id=expression.id, meta=extra_dump)
                if normalised_isbn:
                    manifestation.isbn13 = normalised_isbn
                if pub_date_str:
                    from datetime import date

                    try:
                        manifestation.publication_date = date.fromisoformat(pub_date_str)
                    except (ValueError, TypeError):
                        pass
                db.session.add(manifestation)
                db.session.flush()

        if payload.collection_status == "wish_list":
            return _add_wishlist_by_manifestation(user_id, manifestation, payload)

        if payload.collection_status == "lent":
            lent_to_name = payload.lent_to_name
            if not payload.lent_to_user_id and not (lent_to_name and lent_to_name.strip()):
                db.session.rollback()
                return jsonify({"error": "Lent items require either a borrower user ID or a name.", "code": 400}), 400

        visibility, is_hidden = _resolve_item_visibility_and_hidden(
            user_id, data, getattr(payload, "is_hidden", None), getattr(payload, "visibility", None)
        )
        from app.core.household_service import resolve_default_household_id_for_user

        item = Item(
            manifestation_id=manifestation.id,
            owner_id=user_id,
            household_id=resolve_default_household_id_for_user(user_id),
            status=payload.status or default_status,
            collection_status=payload.collection_status,
            local_barcode=payload.local_barcode,
            lent_to_user_id=uuid.UUID(payload.lent_to_user_id) if payload.lent_to_user_id else None,
            lent_to_name=payload.lent_to_name,
            visibility=visibility,
            is_hidden=is_hidden,
            meta={},
        )
        db.session.add(item)
        db.session.flush()
        log_initial_item_status(item.id, user_id, item.status, item.collection_status)
        sync_tags(item.id, user_id, payload.tags)
        fulfill_wishlist_intent_for_manifestation(user_id, manifestation)
        db.session.commit()
        invalidate_facets_cache(user_id)

        return jsonify(
            {
                "success": True,
                "data": {
                    "item_id": item.id,
                    "manifestation_id": manifestation.id,
                    "local_barcode": item.local_barcode,
                },
                "error": None,
            }
        )
    except (db.exc.SQLAlchemyError, db.exc.DBAPIError) as e:
        db.session.rollback()
        current_app.logger.exception("Failed to create manual item for user %s: %s", user_id, e)
        return jsonify({"success": False, "data": None, "error": "Failed to create item"}), 500


@api_bp.route("/items", methods=["POST"])
@require_auth
@require_permission(PermissionName.WRITE_ITEM)
def create_item() -> Response | tuple[Response, int]:
    """Create a new physical item under an existing manifestation."""
    user_id = getattr(g, "user_id", None)
    if not user_id:
        return jsonify({"success": False, "data": None, "error": "Unauthorized"}), 401

    payload_json = request.get_json(silent=True)
    if not isinstance(payload_json, dict):
        return invalid_json_payload_response()

    try:
        payload = ItemCreateSchema(**payload_json)
    except (ValidationError, TypeError) as e:
        return jsonify({"error": f"Invalid payload: {str(e)}", "code": 400}), 400

    manifestation_id = payload.manifestation_id
    if not manifestation_id:
        return jsonify({"error": "manifestation_id is required", "code": 400}), 400

    manifestation = db.session.get(Manifestation, manifestation_id)
    if not manifestation:
        return jsonify({"success": False, "data": None, "error": "Manifestation not found"}), 404

    if payload.collection_status == "wish_list":
        return _add_wishlist_by_manifestation(user_id, manifestation, payload)

    guard_err = reject_if_federation_head_item_write()
    if guard_err:
        return guard_err

    if payload.collection_status == "lent":
        if not payload.lent_to_user_id and not (payload.lent_to_name or "").strip():
            return jsonify({"error": "Lent items require either a borrower user ID or a name.", "code": 400}), 400

    from app.core.household_service import resolve_default_household_id_for_user

    visibility, is_hidden = _resolve_item_visibility_and_hidden(user_id, payload_json, payload.is_hidden, payload.visibility)
    item = Item(
        manifestation_id=manifestation.id,
        owner_id=user_id,
        household_id=resolve_default_household_id_for_user(user_id),
        status=payload.status or "want_to_read",
        collection_status=payload.collection_status or "available",
        local_barcode=payload.local_barcode,
        lent_to_user_id=uuid.UUID(payload.lent_to_user_id) if payload.lent_to_user_id else None,
        lent_to_name=payload.lent_to_name,
        visibility=visibility,
        is_hidden=is_hidden,
        meta=payload.meta or {},
    )
    db.session.add(item)
    db.session.flush()
    log_initial_item_status(item.id, user_id, item.status, item.collection_status)
    if payload.collection_id:
        collection = (
            db.session.execute(
                select(UserCollection).where(
                    UserCollection.id == payload.collection_id,
                    UserCollection.owner_id == user_id,
                )
            )
            .scalars()
            .first()
        )
        if not collection:
            return jsonify({"error": "Collection not found", "code": 404}), 404
        link = UserCollectionItem(collection_id=payload.collection_id, item_id=item.id)
        db.session.add(link)
    sync_tags(item.id, user_id, payload.tags)
    fulfill_wishlist_intent_for_manifestation(user_id, manifestation)
    db.session.commit()
    invalidate_facets_cache(user_id)
    from app.core.events import publish_transition_event
    from app.core.tasks import enqueue_fts_reindex

    enqueue_fts_reindex("item", item.id)
    publish_transition_event(
        "item_created",
        {
            "item_id": item.id,
            "manifestation_id": manifestation.id,
            "user_id": str(user_id) if user_id else None,
            "status": item.status,
            "collection_status": item.collection_status,
        },
    )

    try:
        from app.core.federation_dispatch import dispatch_collection_update

        user_obj = db.session.get(User, user_id)
        if user_obj:
            dispatch_collection_update(user_obj, item, action="Create")
    except Exception as fed_exc:
        current_app.logger.warning("Federation collection dispatch failed: %s", fed_exc)

    res_data = item.to_dict()
    res_data["item_id"] = item.id
    res_data["manifestation_id"] = manifestation.id
    return jsonify({"success": True, "data": res_data, "error": None}), 201


@api_bp.route("/items/<int:item_id>/logs", methods=["GET"])
@require_auth
def get_item_logs(item_id: int) -> Response | tuple[Response, int]:
    """Get the status timeline for an item."""
    item = db.session.get(Item, item_id)
    if not item:
        return jsonify({"success": False, "data": None, "error": "Item not found"}), 404

    user_id = getattr(g, "user_id", None)
    if not user_id:
        return jsonify({"success": False, "data": None, "error": "Unauthorized"}), 401

    user = db.session.get(User, user_id)
    allowed, _ = can_mutate_item(user or user_id, item, allow_borrower_status_only=True)
    if not allowed:
        return jsonify({"success": False, "data": None, "error": "Forbidden"}), 403

    from app.core.taxonomy import PROGRESS_STATUSES

    logs = (
        db.session.execute(
            select(ItemStatusLog).where(ItemStatusLog.item_id == item_id).order_by(ItemStatusLog.changed_at.desc(), ItemStatusLog.id.desc())
        )
        .scalars()
        .all()
    )

    category = "text"
    if item.manifestation and item.manifestation.expression:
        category = item.manifestation.expression.content_type or "text"

    data = []
    for entry in logs:
        if entry.old_status is None:
            if entry.new_status in PROGRESS_STATUSES:
                log_type = "creation"
            else:
                log_type = "collection"
        elif entry.new_status in PROGRESS_STATUSES:
            log_type = "progress"
        else:
            log_type = "collection"

        operator_name = "System"
        if entry.user:
            if str(entry.user_id) == str(user_id):
                operator_name = "You"
            else:
                operator_name = entry.user.display_name or entry.user.public_username or "Unknown User"

        data.append(
            {
                "old_status": entry.old_status,
                "new_status": entry.new_status,
                "changed_at": entry.changed_at.isoformat(),
                "log_type": log_type,
                "operator_name": operator_name,
                "category": category,
            }
        )

    return jsonify({"success": True, "data": data, "error": None})


@api_bp.route("/items/<int:item_id>/visibility", methods=["PATCH"])
@require_auth
def toggle_item_visibility(item_id: int):
    """
    Toggles the is_hidden flag for a specific item or wishlist entry.
    Hidden items/entries do not appear to other authenticated users (e.g. on a
    shared wishlist or public profile).
    """
    user_id = getattr(g, "user_id", None)
    hub_guard = reject_if_federation_head_item_write()
    if hub_guard is not None:
        return hub_guard

    data = request.get_json() or {}
    if "is_hidden" not in data:
        return jsonify({"error": "Missing 'is_hidden' boolean field.", "code": 400}), 400

    new_val = data["is_hidden"]
    if not isinstance(new_val, bool):
        return jsonify({"error": "Field 'is_hidden' must be a boolean.", "code": 400}), 400

    item = db.session.get(Item, item_id)
    allowed, _ = can_mutate_item(user_id, item)
    if not allowed or item is None:
        if item is not None and can_edit_household_location(user_id, item):
            return jsonify({"success": False, "data": None, "error": "Forbidden: only the item owner may change visibility"}), 403
        # Return 404 even if forbidden to prevent data leakage (BOLA protection)
        return jsonify({"success": False, "data": None, "error": "Item not found"}), 404

    item.set_visibility("private" if new_val else "public")
    db.session.commit()
    invalidate_facets_cache(item.owner_id)
    enqueue_fts_reindex("item", item.id)

    return jsonify(
        {
            "success": True,
            "message": f"Item visibility updated to {'hidden' if item.is_hidden else 'public'}.",
            "is_hidden": item.is_hidden,
        }
    )


@api_bp.route("/items/bulk-visibility", methods=["PATCH"])
@limiter.limit("30 per minute", override_defaults=True)
@require_auth
@require_permission(PermissionName.WRITE_ITEM)
def bulk_update_item_visibility() -> Response | tuple[Response, int]:
    """Update visibility across a bounded batch of owned physical items."""
    user_id = getattr(g, "user_id", None)
    if not user_id:
        return jsonify({"success": False, "data": None, "error": "Unauthorized"}), 401

    hub_guard = reject_if_federation_head_item_write()
    if hub_guard is not None:
        return hub_guard

    payload_json = request.get_json(silent=True)
    if not isinstance(payload_json, dict):
        return invalid_json_payload_response()

    try:
        payload = BulkItemVisibilitySchema(**payload_json)
    except ValidationError as exc:
        return jsonify({"success": False, "data": None, "error": "Invalid payload", "details": str(exc)}), 400

    unique_ids = list(dict.fromkeys(payload.item_ids))
    items = db.session.execute(select(Item).where(Item.id.in_(unique_ids), Item.owner_id == user_id)).scalars().all()
    if len(items) != len(unique_ids):
        return jsonify({"success": False, "data": None, "error": "One or more items not found"}), 404

    previous_states = {item.id: (item.visibility, item.is_hidden) for item in items}
    for item in items:
        item.set_visibility(payload.visibility)

    db.session.commit()
    invalidate_facets_cache(user_id)

    user_obj = db.session.get(User, user_id)
    for item in items:
        old_vis, old_hidden = previous_states[item.id]
        if old_vis != payload.visibility or old_hidden != item.is_hidden:
            enqueue_fts_reindex("item", item.id)
            if user_obj:
                try:
                    from app.core.federation_dispatch import dispatch_collection_update

                    dispatch_collection_update(user_obj, item, action="Update" if not item.is_hidden else "Delete")
                except (RuntimeError, ValueError, OSError) as fed_exc:
                    current_app.logger.warning("Federation collection visibility dispatch failed: %s", fed_exc)
        publish_transition_event(
            "item_visibility_updated",
            {
                "item_id": item.id,
                "visibility": payload.visibility,
                "user_id": str(user_id),
            },
        )

    return (
        jsonify(
            {
                "success": True,
                "data": {
                    "updated_count": len(items),
                    "visibility": payload.visibility,
                    "item_ids": unique_ids,
                },
            }
        ),
        200,
    )


@api_bp.route("/items/bulk-location", methods=["PATCH"])
@limiter.limit("30 per minute", override_defaults=True)
@require_auth
@require_permission(PermissionName.WRITE_ITEM)
def bulk_update_item_location() -> Response | tuple[Response, int]:
    """Update physical_location across a bounded batch of owned physical items (FRBR F5)."""
    user_id = getattr(g, "user_id", None)
    if not user_id:
        return jsonify({"success": False, "data": None, "error": "Unauthorized"}), 401

    hub_guard = reject_if_federation_head_item_write()
    if hub_guard is not None:
        return hub_guard

    payload_json = request.get_json(silent=True)
    if not isinstance(payload_json, dict):
        return invalid_json_payload_response()

    try:
        payload = BulkItemLocationSchema(**payload_json)
    except ValidationError as exc:
        return jsonify({"success": False, "data": None, "error": "Invalid payload", "details": str(exc)}), 400

    unique_ids = list(dict.fromkeys(payload.item_ids))
    all_found = db.session.execute(select(Item).where(Item.id.in_(unique_ids))).scalars().all()
    if len(all_found) != len(unique_ids):
        return jsonify({"success": False, "data": None, "error": "One or more items not found"}), 404

    if any(str(item.owner_id) != str(user_id) for item in all_found):
        return jsonify({"success": False, "data": None, "error": "Forbidden: you do not own all selected items"}), 403

    for item in all_found:
        item.physical_location = payload.physical_location

    db.session.commit()
    invalidate_facets_cache(user_id)

    for item in all_found:
        enqueue_fts_reindex("item", item.id)

    return (
        jsonify(
            {
                "success": True,
                "data": {
                    "updated_count": len(all_found),
                    "physical_location": payload.physical_location,
                    "item_ids": unique_ids,
                },
            }
        ),
        200,
    )


@api_bp.route("/qrcode/<int:item_id>", methods=["GET"])
@require_auth
@require_item_access(bola=True)
def get_item_qrcode(item_id: int) -> Response | tuple[Response, int]:
    """
    Generates a QR code image for a specific item to allow physical copy tracking.
    Supports ?format=svg and ?format=png (default).
    """
    from app.db.env import resolve_frontend_url
    from app.utils.qrcode import generate_item_qrcode

    item = db.session.get(Item, item_id)
    if not item:
        return jsonify({"success": False, "data": None, "error": "Item not found"}), 404

    frontend_url = resolve_frontend_url()
    item_url = f"{frontend_url}/item/{item_id}"
    img_format = request.args.get("format", "png").lower()

    img_io, mimetype = generate_item_qrcode(item_id, item_url, img_format=img_format)
    return send_file(img_io, mimetype=mimetype)


@api_bp.route("/items/by-barcode/<string:barcode>", methods=["GET"])
@optional_auth
@limiter.limit("120 per minute")
def get_item_by_barcode(barcode: str) -> tuple[Response, int]:
    """Resolve a scanned barcode to caller-owned Item(s) or a catalog Manifestation.

    Strictly scoped to the authenticated caller's own ``Item`` records; when
    unauthenticated or when the caller owns no copy, falls back to catalog
    ``Manifestation`` metadata without leaking other users' private items.
    """
    from urllib.parse import quote

    from sqlalchemy import or_

    clean_code = (barcode or "").strip()
    if not clean_code or len(clean_code) > 64:
        return jsonify({"success": False, "data": None, "error": "Invalid barcode", "code": 400}), 400

    candidates: list[str] = [clean_code]
    if re.fullmatch(r"[\dXx\-\s]+", clean_code):
        compact = re.sub(r"[-\s]+", "", clean_code)
        if compact and compact not in candidates:
            candidates.append(compact)

    manif_match_clause = or_(
        Manifestation.isbn13.in_(candidates),
        Manifestation.ean.in_(candidates),
        Manifestation.upc.in_(candidates),
        Manifestation.barcode.in_(candidates),
        Manifestation.full_barcode.in_(candidates),
    )

    caller_id = getattr(g, "user_id", None)
    if caller_id is not None:
        owned_items = (
            db.session.execute(
                select(Item)
                .outerjoin(Manifestation, Item.manifestation_id == Manifestation.id)
                .options(selectinload(Item.manifestation).selectinload(Manifestation.expression).selectinload(Expression.work))
                .where(
                    Item.owner_id == caller_id,
                    or_(Item.local_barcode.in_(candidates), manif_match_clause),
                )
                .order_by(Item.id.asc())
                .limit(20)
            )
            .scalars()
            .all()
        )
        if owned_items:
            first = owned_items[0]
            items_payload = [
                {
                    "id": it.id,
                    "manifestation_id": it.manifestation_id,
                    "title": it.manifestation.title if it.manifestation else None,
                    "physical_location": it.physical_location,
                    "status": it.status,
                    "local_barcode": it.local_barcode,
                }
                for it in owned_items
            ]
            route = f"/item/{first.id}" if len(owned_items) == 1 else f"/collection?q={quote(clean_code, safe='')}"
            return (
                jsonify(
                    {
                        "success": True,
                        "data": {
                            "found": True,
                            "barcode": clean_code,
                            "item_id": first.id,
                            "manifestation_id": first.manifestation_id,
                            "route": route,
                            "items": items_payload,
                            "owned_count": len(owned_items),
                        },
                        "error": None,
                    }
                ),
                200,
            )

    manif = db.session.execute(
        select(Manifestation).where(manif_match_clause).order_by(Manifestation.id.asc()).limit(1)
    ).scalar_one_or_none()
    if manif is not None:
        return (
            jsonify(
                {
                    "success": True,
                    "data": {
                        "found": True,
                        "barcode": clean_code,
                        "item_id": None,
                        "manifestation_id": manif.id,
                        "route": f"/manifestation/{manif.id}",
                        "items": [],
                        "owned_count": 0,
                    },
                    "error": None,
                }
            ),
            200,
        )

    return (
        jsonify(
            {
                "success": True,
                "data": {
                    "found": False,
                    "barcode": clean_code,
                    "item_id": None,
                    "manifestation_id": None,
                    "route": None,
                    "items": [],
                    "owned_count": 0,
                },
                "error": None,
            }
        ),
        200,
    )


@api_bp.route("/items/bulk/household", methods=["PATCH"])
@limiter.limit("30 per minute", override_defaults=True)
@require_auth
@require_permission(PermissionName.WRITE_ITEM)
def bulk_update_item_household() -> Response | tuple[Response, int]:
    """Link or unlink owned items to/from an active Household (C190)."""
    user_id = getattr(g, "user_id", None)
    if not user_id:
        return jsonify({"success": False, "data": None, "error": "Unauthorized"}), 401

    hub_guard = reject_if_federation_head_item_write()
    if hub_guard is not None:
        return hub_guard

    payload_json = request.get_json(silent=True)
    if not isinstance(payload_json, dict):
        return invalid_json_payload_response()

    try:
        payload = BulkItemHouseholdSchema(**payload_json)
    except ValidationError as exc:
        return jsonify({"success": False, "data": None, "error": "Invalid payload", "details": str(exc)}), 400

    from app.core.household_service import is_household_member

    if payload.household_id is not None and not is_household_member(payload.household_id, user_id):
        return jsonify({"success": False, "data": None, "error": "Forbidden: not a member of target household"}), 403

    unique_ids = list(dict.fromkeys(payload.item_ids))
    all_found = db.session.execute(select(Item).where(Item.id.in_(unique_ids))).scalars().all()
    if len(all_found) != len(unique_ids):
        return jsonify({"success": False, "data": None, "error": "One or more items not found"}), 404

    if any(str(item.owner_id) != str(user_id) for item in all_found):
        return jsonify({"success": False, "data": None, "error": "Forbidden: you do not own all selected items"}), 403

    affected_hids = {it.household_id for it in all_found if it.household_id is not None}
    if payload.household_id is not None:
        affected_hids.add(payload.household_id)
    for item in all_found:
        item.household_id = payload.household_id

    db.session.commit()
    if affected_hids:
        from app.core.household_service import invalidate_household_facets_cache

        for hid in affected_hids:
            invalidate_household_facets_cache(hid, extra_user_ids=[user_id])
    invalidate_facets_cache(user_id)

    return (
        jsonify(
            {
                "success": True,
                "data": {
                    "updated_count": len(all_found),
                    "household_id": payload.household_id,
                    "item_ids": unique_ids,
                },
                "error": None,
            }
        ),
        200,
    )


def _authorize_personal_reading_access(
    item_id: int, *, write: bool = False
) -> tuple[Item | None, uuid.UUID | None, tuple[Response, int] | None]:
    user_id = getattr(g, "user_id", None)
    if not user_id:
        return None, None, (jsonify({"error": "Unauthorized", "code": 401}), 401)
    if item_id <= 0:
        return None, None, (jsonify({"error": "Item not found", "code": 404}), 404)

    item = db.session.get(Item, item_id)
    if item is None:
        return None, None, (jsonify({"error": "Item not found", "code": 404}), 404)

    user = db.session.get(User, user_id)
    if not can_read_item(user or user_id, item):
        return None, None, (jsonify({"error": "Item not found", "code": 404}), 404)

    if write:
        from app.core.household_service import is_household_member

        is_owner = str(item.owner_id) == str(user_id)
        is_borrower = bool(item.lent_to_user_id and str(item.lent_to_user_id) == str(user_id))
        is_hh = bool(item.household_id and is_household_member(item.household_id, user_id))
        if not (is_owner or is_borrower or is_hh):
            return (
                None,
                None,
                (
                    jsonify(
                        {"error": "Forbidden: only owner, borrower, or household members may track personal reading here", "code": 403}
                    ),
                    403,
                ),
            )

    uid = user_id if isinstance(user_id, uuid.UUID) else uuid.UUID(str(user_id))
    return item, uid, None


@api_bp.route("/items/<int:item_id>/my-reading", methods=["GET"])
@limiter.limit("120 per minute", override_defaults=True)
@require_auth
def get_my_item_reading(item_id: int) -> tuple[Response, int]:
    """Return caller's isolated personal reading progress on an accessible physical Item."""
    item, uid, err = _authorize_personal_reading_access(item_id, write=False)
    if err or item is None or uid is None:
        assert err is not None
        return err

    from app.core.household_service import get_or_build_my_reading_summary

    owner_summary = _compute_reading_duration_summary(item)
    summary = get_or_build_my_reading_summary(item, uid, owner_summary_fallback=owner_summary)
    return jsonify({"success": True, "data": summary, "error": None}), 200


@api_bp.route("/items/<int:item_id>/my-reading", methods=["PUT"])
@limiter.limit("60 per minute", override_defaults=True)
@require_auth
def update_my_item_reading(item_id: int) -> tuple[Response, int]:
    """Update caller's isolated personal reading status on an accessible/household Item."""
    guard_err = reject_if_federation_head_item_write()
    if guard_err:
        return guard_err

    item, uid, err = _authorize_personal_reading_access(item_id, write=True)
    if err or item is None or uid is None:
        assert err is not None
        return err

    raw = request.get_json(silent=True)
    if not isinstance(raw, dict):
        return invalid_json_payload_response()
    try:
        payload = MyReadingUpdateSchema(**raw)
    except ValidationError as exc:
        return jsonify({"error": f"Invalid payload: {exc}", "code": 400}), 400

    from app.core.household_service import upsert_my_reading_status

    summary = upsert_my_reading_status(item, uid, payload.status)
    return jsonify({"success": True, "data": summary, "error": None}), 200


@api_bp.route("/items/<int:item_id>/my-reading/sessions", methods=["POST"])
@limiter.limit("60 per hour", override_defaults=True)
@require_auth
def log_my_item_reading_session(item_id: int) -> tuple[Response, int]:
    """Log an isolated personal reading session on an accessible/household Item."""
    guard_err = reject_if_federation_head_item_write()
    if guard_err:
        return guard_err

    item, uid, err = _authorize_personal_reading_access(item_id, write=True)
    if err or item is None or uid is None:
        assert err is not None
        return err

    raw = request.get_json(silent=True)
    if not isinstance(raw, dict):
        return invalid_json_payload_response()
    try:
        payload = ReadingSessionCreateSchema(**raw)
    except ValidationError as exc:
        return jsonify({"error": f"Invalid payload: {exc}", "code": 400}), 400

    from app.core.household_service import append_my_reading_session

    summary = append_my_reading_session(
        item,
        uid,
        duration_minutes=payload.duration_minutes,
        pages_read=payload.pages_read,
        note=payload.note,
        max_sessions=_MAX_READING_SESSIONS_STORED,
    )
    return jsonify({"success": True, "data": {"reading_duration_summary": summary, "my_reading": summary}, "error": None}), 201
