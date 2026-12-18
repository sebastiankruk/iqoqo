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
"""API routes for Work and Expression level specialized views."""

from typing import Any, cast

from flask import Response, g, jsonify, request
from sqlalchemy import select
from sqlalchemy.orm import joinedload, selectinload

from app.api.core import api_bp, invalid_json_payload_response
from app.api.decorators import optional_auth, require_auth, require_permission
from app.api.federation_guard import reject_if_federation_head_item_write
from app.api.filters import apply_genre_filter, apply_statuses_filter, parse_csv_param
from app.core.limiter import limiter
from app.core.permissions import PermissionName
from app.db.models import Expression, Item, Manifestation, UserWorkIntent, Work, WorkPart, db


@api_bp.route("/works/shelf", methods=["GET"])
@optional_auth
def get_works_catalog() -> Response:
    """
    Return a global catalog view of all Conceptual Works with optional
    filtering.  When the user is authenticated their owned items and
    work-level intents are annotated onto each result so the frontend can
    show an "already owned" badge.

    Query parameters: q, category, tags, collections, genres, publishers,
    limit, offset.
    """
    user_id = getattr(g, "user_id", None)
    search_q = (request.args.get("q") or "").strip().lower()
    category = (request.args.get("category") or "").strip().lower()
    tags_filter = request.args.get("tags")
    collections_filter = request.args.get("collections")
    genres_filter = request.args.get("genres")
    publishers_filter = request.args.get("publishers")
    statuses_filter = request.args.get("statuses")
    formats_filter = request.args.get("formats")
    ownership_filter = request.args.get("ownership")
    work_read_status = (request.args.get("work_read_status") or "").strip().lower()

    tags_list = [t.strip() for t in tags_filter.split(",") if t.strip()] if tags_filter else None
    collections_list = [c.strip() for c in collections_filter.split(",") if c.strip()] if collections_filter else None
    genres_list = [gen.strip() for gen in genres_filter.split(",") if gen.strip()] if genres_filter else None
    publishers_list = [p.strip() for p in publishers_filter.split(",") if p.strip()] if publishers_filter else None
    statuses_list = [s.strip() for s in statuses_filter.split(",") if s.strip()] if statuses_filter else None
    formats_list = [f.strip() for f in formats_filter.split(",") if f.strip()] if formats_filter else None
    raw_ownership = parse_csv_param(ownership_filter)
    ownership_list = [v for v in raw_ownership if v in {"owned", "not_owned"}] if raw_ownership is not None else None

    limit_arg = request.args.get("limit", type=int)
    limit = 50 if limit_arg is None else min(max(limit_arg, 1), 100)

    offset = request.args.get("offset", 0, type=int)
    offset = max(offset, 0)

    # Always use the global catalog query (no owner-scope filter).
    # User-owned annotations (items, intents) are attached later.
    base_query = (
        db.session.query(Work.id)
        .join(Expression, Expression.work_id == Work.id)
        .join(Manifestation, Manifestation.expression_id == Expression.id)
    )
    has_item_joined = False

    if category:
        base_query = base_query.filter(Expression.content_type == category)

    if search_q:
        pattern = f"%{search_q}%"
        base_query = base_query.filter(
            db.or_(
                Work.title.ilike(pattern),
                db.cast(Work.meta["authors"], db.String).ilike(pattern),
                db.cast(Work.meta["creators"], db.String).ilike(pattern),
            )
        )

    if tags_list:
        from app.db.models import ItemTag, Tag

        if not has_item_joined:
            if user_id:
                base_query = base_query.join(Item, db.and_(Manifestation.id == Item.manifestation_id, Item.owner_id == user_id))
            else:
                base_query = base_query.join(
                    Item,
                    db.and_(Manifestation.id == Item.manifestation_id, Item.is_hidden.is_(False), Item.visibility == "public"),
                )
            has_item_joined = True
        base_query = base_query.join(ItemTag, Item.id == ItemTag.item_id).join(Tag, ItemTag.tag_id == Tag.id)
        tags_conditions = [Tag.name.ilike(f.strip()) for f in tags_list]
        base_query = base_query.filter(db.or_(*tags_conditions))

    if collections_list and user_id:
        from app.db.models import UserCollection, UserCollectionItem

        if not has_item_joined:
            base_query = base_query.join(Item, db.and_(Manifestation.id == Item.manifestation_id, Item.owner_id == user_id))
            has_item_joined = True
        base_query = base_query.join(UserCollectionItem, Item.id == UserCollectionItem.item_id).join(
            UserCollection, UserCollectionItem.collection_id == UserCollection.id
        )
        coll_conditions = [UserCollection.name.ilike(c.strip()) for c in collections_list]
        base_query = base_query.filter(db.or_(*coll_conditions), UserCollection.owner_id == user_id)

    if genres_list:
        base_query = apply_genre_filter(base_query, genres_list)

    if publishers_list:
        pubs_conditions = []
        for p in publishers_list:
            p_term = f"%{p.strip()}%"
            pubs_conditions.append(
                db.or_(
                    Manifestation.publisher.ilike(p_term),
                    Manifestation.meta["Publisher"].as_string().ilike(p_term),
                    Manifestation.meta["publisher"].as_string().ilike(p_term),
                    db.and_(Expression.content_type == "music", Manifestation.meta["label"].as_string().ilike(p_term)),
                )
            )
        base_query = base_query.filter(db.or_(*pubs_conditions))

    if statuses_list and user_id:
        if not has_item_joined:
            base_query = base_query.join(Item, db.and_(Manifestation.id == Item.manifestation_id, Item.owner_id == user_id))
            has_item_joined = True
        base_query = apply_statuses_filter(base_query, statuses_list, user_id=user_id)

    if formats_list:
        base_query = base_query.filter(Manifestation.meta["format"].as_string().in_(formats_list))

    if ownership_list and user_id:
        ownership_conditions = []
        owned_exists = (
            db.session.query(Item.id)
            .join(Manifestation, Item.manifestation_id == Manifestation.id)
            .join(Expression, Manifestation.expression_id == Expression.id)
            .filter(Expression.work_id == Work.id, Item.owner_id == user_id)
            .exists()
        )
        if "owned" in ownership_list:
            ownership_conditions.append(owned_exists)
        if "not_owned" in ownership_list:
            ownership_conditions.append(~owned_exists)
        if ownership_conditions:
            base_query = base_query.filter(db.or_(*ownership_conditions))

    if work_read_status and user_id and work_read_status in {"completed", "in_progress", "unread"}:
        from app.core.frbr_service import COMPLETED_ROLLUP_STATUSES, IN_PROGRESS_ROLLUP_STATUSES

        completed_exists = (
            select(Item.id)
            .select_from(Item)
            .join(Manifestation, Item.manifestation_id == Manifestation.id)
            .join(Expression, Manifestation.expression_id == Expression.id)
            .where(
                Expression.work_id == Work.id,
                Item.owner_id == user_id,
                Item.status.in_(COMPLETED_ROLLUP_STATUSES),
            )
            .exists()
        )
        in_progress_exists = (
            select(Item.id)
            .select_from(Item)
            .join(Manifestation, Item.manifestation_id == Manifestation.id)
            .join(Expression, Manifestation.expression_id == Expression.id)
            .where(
                Expression.work_id == Work.id,
                Item.owner_id == user_id,
                Item.status.in_(IN_PROGRESS_ROLLUP_STATUSES),
            )
            .exists()
        )
        if work_read_status == "completed":
            base_query = base_query.filter(completed_exists)
        elif work_read_status == "in_progress":
            base_query = base_query.filter(~completed_exists, in_progress_exists)
        elif work_read_status == "unread":
            base_query = base_query.filter(~completed_exists, ~in_progress_exists)

    # Get the total count of distinct works matching the filters
    total_count = base_query.with_entities(Work.id).distinct().count()

    # Get the paginated list of work IDs
    work_ids = [
        row[0]
        for row in base_query.with_entities(Work.id, Work.title).distinct().order_by(Work.title.asc()).offset(offset).limit(limit).all()
    ]

    from app.core.frbr_service import compute_work_reading_rollup

    rollup_map = compute_work_reading_rollup(user_id, work_ids) if (user_id and work_ids) else {}

    works = (
        db.session.query(Work)
        .options(selectinload(Work.expressions).selectinload(Expression.manifestations))  # type: ignore[arg-type]
        .filter(Work.id.in_(work_ids))
        .all()
    )

    manifestation_ids = []
    for w in works:
        for expr in w.expressions:  # type: ignore[attr-defined]
            for manif in expr.manifestations:
                manifestation_ids.append(manif.id)

    owned_items = []
    if user_id and manifestation_ids:
        owned_items = db.session.query(Item).filter(Item.owner_id == user_id, Item.manifestation_id.in_(manifestation_ids)).all()

    owned_items_map = {item.manifestation_id: item for item in owned_items}

    # Fetch user work intents for the loaded works
    intents = []
    if user_id and work_ids:
        intents = db.session.query(UserWorkIntent).filter(UserWorkIntent.user_id == user_id, UserWorkIntent.work_id.in_(work_ids)).all()
    intents_map = {intent.work_id: intent for intent in intents}

    works_map: dict[int, dict] = {}
    for work in works:
        creators: list[str] = []
        if work.meta:
            creators = work.meta.get("creators") or work.meta.get("authors") or []

        owned_manifestations = []
        total_items = 0
        has_intent = work.id in intents_map

        for expr in work.expressions:  # type: ignore[attr-defined]
            if category and (expr.content_type or "").lower() != category:
                continue

            for manif in expr.manifestations:
                owned_item = owned_items_map.get(manif.id)
                effective_cover = manif.cover_url or (manif.meta.get("cover_url") if manif.meta else None)

                if owned_item:
                    if not effective_cover and owned_item.meta:
                        effective_cover = owned_item.meta.get("cover_url")

                    owned_manifestations.append(
                        {
                            "manifestation_id": manif.id,
                            "item_id": owned_item.id,
                            "format": manif.meta.get("format", "Unknown") if manif.meta else "Unknown",
                            "cover_url": effective_cover,
                        }
                    )
                    total_items += 1
                else:
                    owned_manifestations.append(
                        {
                            "manifestation_id": manif.id,
                            "item_id": None,
                            "format": manif.meta.get("format", "Unknown") if manif.meta else "Unknown",
                            "cover_url": effective_cover,
                            "intent_status": intents_map[work.id].status if has_intent else None,
                        }
                    )

        work_rollup = rollup_map.get(work.id)
        works_map[work.id] = {
            "work_id": work.id,
            "title": work.title,
            "creators": creators,
            "owned_manifestations": owned_manifestations,
            "total_items": total_items,
            "work_reading_status": work_rollup["work_reading_status"] if work_rollup else None,
            "completed_manifestation_ids": work_rollup["completed_manifestation_ids"] if work_rollup else [],
        }

    # Sort the resulting list by title to match the ID query order
    result_data = sorted(works_map.values(), key=lambda x: x["title"].lower())

    return jsonify(
        {
            "success": True,
            "data": result_data,
            "total": total_count,
            "pagination": {
                "total": total_count,
                "limit": limit,
                "offset": offset,
                "has_more": (offset + limit) < total_count,
            },
        }
    )


@api_bp.route("/expressions/shelf", methods=["GET"])
@optional_auth
def get_expressions_catalog() -> Response:
    """
    Return a global catalog view of all Expressions with optional
    filtering.  When the user is authenticated their owned items and
    work-level intents are annotated onto each result so the frontend can
    show an "already owned" badge.

    Query parameters: q, category, tags, collections, genres, publishers,
    limit, offset.
    """
    user_id = getattr(g, "user_id", None)
    search_q = (request.args.get("q") or "").strip().lower()
    category = (request.args.get("category") or "").strip().lower()
    tags_filter = request.args.get("tags")
    collections_filter = request.args.get("collections")
    genres_filter = request.args.get("genres")
    publishers_filter = request.args.get("publishers")
    statuses_filter = request.args.get("statuses")
    formats_filter = request.args.get("formats")
    ownership_filter = request.args.get("ownership")

    tags_list = [t.strip() for t in tags_filter.split(",") if t.strip()] if tags_filter else None
    collections_list = [c.strip() for c in collections_filter.split(",") if c.strip()] if collections_filter else None
    genres_list = [gen.strip() for gen in genres_filter.split(",") if gen.strip()] if genres_filter else None
    publishers_list = [p.strip() for p in publishers_filter.split(",") if p.strip()] if publishers_filter else None
    statuses_list = [s.strip() for s in statuses_filter.split(",") if s.strip()] if statuses_filter else None
    formats_list = [f.strip() for f in formats_filter.split(",") if f.strip()] if formats_filter else None
    raw_ownership = parse_csv_param(ownership_filter)
    ownership_list = [v for v in raw_ownership if v in {"owned", "not_owned"}] if raw_ownership is not None else None

    limit_arg = request.args.get("limit", type=int)
    limit = 50 if limit_arg is None else min(max(limit_arg, 1), 100)

    offset = request.args.get("offset", 0, type=int)
    offset = max(offset, 0)

    # Always use the global catalog query (no owner-scope filter).
    # User-owned annotations (items, intents) are attached later.
    base_query = (
        db.session.query(Expression.id)
        .join(Work, Expression.work_id == Work.id)
        .join(Manifestation, Manifestation.expression_id == Expression.id)
    )
    has_item_joined = False

    if category:
        base_query = base_query.filter(Expression.content_type == category)

    if search_q:
        pattern = f"%{search_q}%"
        base_query = base_query.filter(
            db.or_(
                Work.title.ilike(pattern),
                db.cast(Work.meta["authors"], db.String).ilike(pattern),
                db.cast(Work.meta["creators"], db.String).ilike(pattern),
            )
        )

    if tags_list:
        from app.db.models import ItemTag, Tag

        if not has_item_joined:
            if user_id:
                base_query = base_query.join(Item, db.and_(Manifestation.id == Item.manifestation_id, Item.owner_id == user_id))
            else:
                base_query = base_query.join(
                    Item,
                    db.and_(Manifestation.id == Item.manifestation_id, Item.is_hidden.is_(False), Item.visibility == "public"),
                )
            has_item_joined = True
        base_query = base_query.join(ItemTag, Item.id == ItemTag.item_id).join(Tag, ItemTag.tag_id == Tag.id)
        tags_conditions = [Tag.name.ilike(f.strip()) for f in tags_list]
        base_query = base_query.filter(db.or_(*tags_conditions))

    if collections_list and user_id:
        from app.db.models import UserCollection, UserCollectionItem

        if not has_item_joined:
            base_query = base_query.join(Item, db.and_(Manifestation.id == Item.manifestation_id, Item.owner_id == user_id))
            has_item_joined = True
        base_query = base_query.join(UserCollectionItem, Item.id == UserCollectionItem.item_id).join(
            UserCollection, UserCollectionItem.collection_id == UserCollection.id
        )
        coll_conditions = [UserCollection.name.ilike(c.strip()) for c in collections_list]
        base_query = base_query.filter(db.or_(*coll_conditions), UserCollection.owner_id == user_id)

    if genres_list:
        base_query = apply_genre_filter(base_query, genres_list)

    if publishers_list:
        pubs_conditions = []
        for p in publishers_list:
            p_term = f"%{p.strip()}%"
            pubs_conditions.append(
                db.or_(
                    Manifestation.publisher.ilike(p_term),
                    Manifestation.meta["Publisher"].as_string().ilike(p_term),
                    Manifestation.meta["publisher"].as_string().ilike(p_term),
                    db.and_(Expression.content_type == "music", Manifestation.meta["label"].as_string().ilike(p_term)),
                )
            )
        base_query = base_query.filter(db.or_(*pubs_conditions))

    if statuses_list and user_id:
        if not has_item_joined:
            base_query = base_query.join(Item, db.and_(Manifestation.id == Item.manifestation_id, Item.owner_id == user_id))
            has_item_joined = True
        base_query = apply_statuses_filter(base_query, statuses_list, user_id=user_id)

    if formats_list:
        base_query = base_query.filter(Manifestation.meta["format"].as_string().in_(formats_list))

    if ownership_list and user_id:
        ownership_conditions = []
        owned_exists = (
            db.session.query(Item.id)
            .join(Manifestation, Item.manifestation_id == Manifestation.id)
            .filter(Manifestation.expression_id == Expression.id, Item.owner_id == user_id)
            .exists()
        )
        if "owned" in ownership_list:
            ownership_conditions.append(owned_exists)
        if "not_owned" in ownership_list:
            ownership_conditions.append(~owned_exists)
        if ownership_conditions:
            base_query = base_query.filter(db.or_(*ownership_conditions))

    # Base query for distinct expression IDs
    base_expr_query = base_query.with_entities(Expression.id).distinct()
    total_count = base_expr_query.count()

    expr_ids = [row[0] for row in base_expr_query.order_by(Expression.id.asc()).offset(offset).limit(limit).all()]

    expressions = (
        db.session.query(Expression)
        .options(selectinload(Expression.work), selectinload(Expression.manifestations))  # type: ignore[arg-type]
        .filter(Expression.id.in_(expr_ids))
        .all()
    )

    manifestation_ids = []
    for expr in expressions:
        for manif in expr.manifestations:  # type: ignore[attr-defined]
            manifestation_ids.append(manif.id)

    owned_items = []
    if user_id and manifestation_ids:
        owned_items = db.session.query(Item).filter(Item.owner_id == user_id, Item.manifestation_id.in_(manifestation_ids)).all()

    owned_items_map = {item.manifestation_id: item for item in owned_items}

    # Fetch user work intents for the loaded expressions
    work_ids = [expr.work_id for expr in expressions if expr.work_id]
    intents = []
    if user_id and work_ids:
        intents = db.session.query(UserWorkIntent).filter(UserWorkIntent.user_id == user_id, UserWorkIntent.work_id.in_(work_ids)).all()
    intents_map = {intent.work_id: intent for intent in intents}

    expr_map: dict[int, dict] = {}
    for expr in expressions:
        work = expr.work
        creators: list[str] = []
        if work and work.meta:
            creators = work.meta.get("creators") or work.meta.get("authors") or []
        work_title = work.title if work else "Unknown"

        owned_manifestations = []
        total_items = 0
        has_intent = work and work.id in intents_map

        for manif in expr.manifestations:  # type: ignore[attr-defined]
            owned_item = owned_items_map.get(manif.id)
            effective_cover = manif.cover_url or (manif.meta.get("cover_url") if manif.meta else None)

            if owned_item:
                if not effective_cover and owned_item.meta:
                    effective_cover = owned_item.meta.get("cover_url")

                owned_manifestations.append(
                    {
                        "manifestation_id": manif.id,
                        "item_id": owned_item.id,
                        "format": manif.meta.get("format", "Unknown") if manif.meta else "Unknown",
                        "cover_url": effective_cover,
                    }
                )
                total_items += 1
            else:
                owned_manifestations.append(
                    {
                        "manifestation_id": manif.id,
                        "item_id": None,
                        "format": manif.meta.get("format", "Unknown") if manif.meta else "Unknown",
                        "cover_url": effective_cover,
                        "intent_status": intents_map[work.id].status if has_intent else None,
                    }
                )

        expr_map[expr.id] = {
            "expression_id": expr.id,
            "content_type": expr.content_type,
            "language": expr.language,
            "kind": expr.kind,
            "is_live_performance": expr.kind == "live_performance",
            "work_title": work_title,
            "creators": creators,
            "owned_manifestations": owned_manifestations,
            "total_items": total_items,
        }

    # Sort by work title for consistent display
    result_data = sorted(expr_map.values(), key=lambda x: x["work_title"].lower())

    return jsonify(
        {
            "success": True,
            "data": result_data,
            "total": total_count,
            "pagination": {
                "total": total_count,
                "limit": limit,
                "offset": offset,
                "has_more": (offset + limit) < total_count,
            },
        }
    )


@api_bp.route("/works/<int:work_id>/parts", methods=["GET"])
@optional_auth
def get_work_parts(work_id: int) -> Response | tuple[Response, int]:
    """Get the series/parts associated with a given complex work."""
    work = db.session.get(Work, work_id)
    if not work:
        return jsonify({"error": "Work not found", "code": 404}), 404

    user_id = getattr(g, "user_id", None)
    part_manif_ids = [
        manif.id
        for wp in getattr(work, "parts", [])
        for expr in getattr(wp.part, "expressions", [])
        for manif in getattr(expr, "manifestations", [])
    ]
    owned_items_map: dict[int, int] = {}
    if user_id and part_manif_ids:
        owned_rows = db.session.execute(
            select(Item.manifestation_id, Item.id).where(
                Item.owner_id == user_id,
                Item.manifestation_id.in_(part_manif_ids),
            )
        ).all()
        for manif_id, owned_item_id in owned_rows:
            owned_items_map[manif_id] = owned_item_id

    parts = []
    for wp in work.parts:  # type: ignore[attr-defined]
        part_work = wp.part

        manifestation_id = None
        cover_url = None
        item_id = None

        for expr in part_work.expressions:
            for manif in expr.manifestations:
                if not manifestation_id:
                    manifestation_id = manif.id
                    cover_url = manif.cover_url or (manif.meta.get("cover_url") if manif.meta else None)

                if manif.id in owned_items_map:
                    item_id = owned_items_map[manif.id]
                    m_cover = manif.cover_url or (manif.meta.get("cover_url") if manif.meta else None)
                    if m_cover:
                        cover_url = m_cover
                    manifestation_id = manif.id
                    break
            if item_id:
                break

        parts.append(
            {
                "part_work_id": part_work.id,
                "title": part_work.title,
                "sequence": wp.sequence,
                "manifestation_id": manifestation_id,
                "cover_url": cover_url,
                "item_id": item_id,
            }
        )

    return jsonify({"success": True, "data": sorted(parts, key=lambda x: x["sequence"])})


@api_bp.route("/works/<int:work_id>/parts", methods=["POST"])
@limiter.limit("60 per minute")
@require_auth
@require_permission(PermissionName.WRITE_METADATA)
def add_work_part(work_id: int) -> Response | tuple[Response, int]:
    """Add a part to a complex work (series/anthology)."""
    head_guard = reject_if_federation_head_item_write()
    if head_guard is not None:
        return head_guard

    data = request.get_json(silent=True)
    if not isinstance(data, dict) or "part_work_id" not in data:
        return invalid_json_payload_response()

    part_id = data["part_work_id"]
    if isinstance(part_id, bool) or not isinstance(part_id, int) or part_id <= 0:
        return jsonify({"error": "part_work_id must be a positive integer", "code": 400}), 400
    seq = data.get("sequence", 0)
    if isinstance(seq, bool) or not isinstance(seq, int):
        return jsonify({"error": "sequence must be an integer", "code": 400}), 400

    if work_id == part_id:
        return jsonify({"error": "A work cannot be its own part", "code": 400}), 400

    container = db.session.get(Work, work_id)
    part = db.session.get(Work, part_id)

    if not container or not part:
        return jsonify({"error": "Work not found", "code": 404}), 404

    wp = WorkPart.query.filter_by(container_work_id=work_id, part_work_id=part_id).first()
    if not wp:
        wp = WorkPart(container_work_id=work_id, part_work_id=part_id, sequence=seq)
        db.session.add(wp)
    else:
        wp.sequence = seq

    db.session.commit()
    return jsonify({"success": True})


@api_bp.route("/works/<int:work_id>/parts/<int:part_id>", methods=["DELETE"])
@limiter.limit("60 per minute")
@require_auth
@require_permission(PermissionName.WRITE_METADATA)
def remove_work_part(work_id: int, part_id: int) -> Response | tuple[Response, int]:
    """Remove a part from a complex work."""
    head_guard = reject_if_federation_head_item_write()
    if head_guard is not None:
        return head_guard

    wp = WorkPart.query.filter_by(container_work_id=work_id, part_work_id=part_id).first()
    if wp:
        db.session.delete(wp)
        db.session.commit()
    return jsonify({"success": True})


@api_bp.route("/works/<int:work_id>/series", methods=["GET"])
@optional_auth
def get_work_series(work_id: int) -> Response | tuple[Response, int]:
    """Get all ordered series memberships with per-series Prev/Next neighbors for a given work."""
    work = db.session.get(Work, work_id)
    if not work:
        return jsonify({"error": "Work not found", "code": 404}), 404

    from app.core.series_service import get_work_series_navigation

    nav = get_work_series_navigation(work_id)
    return jsonify(
        {
            "success": True,
            "data": nav["series_memberships"],
            "related_sequence_links": nav["related_sequence_links"],
        }
    )


@api_bp.route("/works/<int:work_id>/series", methods=["POST"])
@limiter.limit("60 per minute")
@require_auth
@require_permission(PermissionName.WRITE_METADATA)
def add_work_series(work_id: int) -> Response | tuple[Response, int]:
    """Attach a work to a series container (with optional decimal order and volume label)."""
    head_guard = reject_if_federation_head_item_write()
    if head_guard is not None:
        return head_guard

    data = request.get_json(silent=True)
    if not isinstance(data, dict) or ("series_work_id" not in data and "series_title" not in data):
        return invalid_json_payload_response()

    series_work_id = data.get("series_work_id")
    if series_work_id is not None and (isinstance(series_work_id, bool) or not isinstance(series_work_id, int) or series_work_id <= 0):
        return jsonify({"error": "series_work_id must be a positive integer", "code": 400}), 400

    series_title = data.get("series_title")
    if series_work_id is None and (not isinstance(series_title, str) or not series_title.strip()):
        return jsonify({"error": "series_title must be a non-empty string", "code": 400}), 400

    raw_seq_order = data.get("sequence_order")
    raw_seq = data.get("sequence")
    if raw_seq_order is None and raw_seq is not None and (isinstance(raw_seq, bool) or not isinstance(raw_seq, (int, float, str))):
        return jsonify({"error": "sequence must be numeric", "code": 400}), 400

    from app.core.series_service import upsert_work_series_membership

    try:
        result = upsert_work_series_membership(
            work_id,
            series_work_id=series_work_id,
            series_title=series_title if isinstance(series_title, str) else None,
            sequence_order=raw_seq_order,
            sequence=raw_seq if raw_seq is not None else 0,
            volume_label=data.get("volume_label") if isinstance(data.get("volume_label"), str) else None,
            source=data.get("source") if isinstance(data.get("source"), str) else "manual",
            external_series_id=data.get("external_series_id") if isinstance(data.get("external_series_id"), str) else None,
            actor_id=getattr(g, "user_id", None),
        )
    except LookupError as exc:
        return jsonify({"error": str(exc), "code": 404}), 404
    except ValueError as exc:
        return jsonify({"error": str(exc), "code": 400}), 400

    return jsonify({"success": True, "data": result})


@api_bp.route("/works/<int:work_id>/series/<int:series_work_id>", methods=["DELETE"])
@limiter.limit("60 per minute")
@require_auth
@require_permission(PermissionName.WRITE_METADATA)
def remove_work_series(work_id: int, series_work_id: int) -> Response | tuple[Response, int]:
    """Detach a work from a series container."""
    head_guard = reject_if_federation_head_item_write()
    if head_guard is not None:
        return head_guard

    from app.core.series_service import remove_work_series_membership

    remove_work_series_membership(work_id, series_work_id, actor_id=getattr(g, "user_id", None))
    return jsonify({"success": True})


@api_bp.route("/works/<int:series_id>/series-entries", methods=["GET"])
@optional_auth
def get_series_entries_route(series_id: int) -> Response | tuple[Response, int]:
    """List paginated works belonging to a series container with collector progress badges."""
    raw_limit = request.args.get("limit", default="24")
    raw_offset = request.args.get("offset", default="0")
    try:
        limit = int(raw_limit)
        offset = int(raw_offset)
    except ValueError:
        return jsonify({"error": "limit and offset must be integers", "code": 400}), 400

    from app.core.series_service import get_series_entries

    payload = get_series_entries(
        series_id,
        user_id=getattr(g, "user_id", None),
        limit=limit,
        offset=offset,
    )
    if payload is None:
        return jsonify({"error": "Series work not found", "code": 404}), 404
    return jsonify({"success": True, "data": payload}), 200


@api_bp.route("/works/<int:series_id>/series-entries/reorder", methods=["PATCH"])
@limiter.limit("60 per minute")
@require_auth
@require_permission(PermissionName.WRITE_METADATA)
def reorder_series_entries_route(series_id: int) -> Response | tuple[Response, int]:
    """Atomically reorder decimal positions and volume labels within a series shelf."""
    head_guard = reject_if_federation_head_item_write()
    if head_guard is not None:
        return head_guard

    data = request.get_json(silent=True)
    if not isinstance(data, dict) or not isinstance(data.get("entries"), list):
        return invalid_json_payload_response()
    if len(data["entries"]) > 200:
        return jsonify({"error": "entries list exceeds maximum batch size of 200", "code": 400}), 400

    from app.core.series_service import reorder_series_entries

    try:
        updated = reorder_series_entries(
            series_id,
            data["entries"],
            actor_id=getattr(g, "user_id", None),
        )
    except LookupError as exc:
        return jsonify({"error": str(exc), "code": 404}), 404
    except ValueError as exc:
        return jsonify({"error": str(exc), "code": 400}), 400

    return jsonify({"success": True, "data": updated}), 200


@api_bp.route("/works/<int:work_id>/series/fetch", methods=["POST"])
@limiter.limit("20 per minute")
@require_auth
@require_permission(PermissionName.WRITE_METADATA)
def fetch_work_series_route(work_id: int) -> Response | tuple[Response, int]:
    """Fetch external series memberships for a Work across Wikidata, TMDB, and ISBN/MARC."""
    head_guard = reject_if_federation_head_item_write()
    if head_guard is not None:
        return head_guard

    from app.core.series_enrichment_service import enrich_work_series_from_providers

    try:
        summary = enrich_work_series_from_providers(
            work_id,
            actor_id=getattr(g, "user_id", None),
        )
    except LookupError as exc:
        return jsonify({"error": str(exc), "code": 404}), 404

    return jsonify({"success": True, "data": summary}), 200


@api_bp.route("/works/<int:work_id>/intent", methods=["GET"])
@require_auth
def get_work_intent(work_id: int) -> Response | tuple[Response, int]:
    """Get the current user's intent for a given Conceptual Work (F1)."""
    user_id = getattr(g, "user_id", None)
    work = db.session.get(Work, work_id)
    if not work:
        return jsonify({"error": "Work not found", "code": 404}), 404

    intent = UserWorkIntent.query.filter_by(user_id=user_id, work_id=work_id).first()
    status = intent.status if intent else None
    return jsonify({"success": True, "data": {"status": status}})


@api_bp.route("/works/<int:work_id>/intent", methods=["POST"])
@limiter.limit("60 per minute")
@require_auth
def set_work_intent(work_id: int) -> Response | tuple[Response, int]:
    """Set or update the current user's intent for a given Conceptual Work (F1)."""
    user_id = getattr(g, "user_id", None)
    work = db.session.get(Work, work_id)
    if not work:
        return jsonify({"error": "Work not found", "code": 404}), 404

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return invalid_json_payload_response()

    status = data.get("status")
    if not status:
        intent = UserWorkIntent.query.filter_by(user_id=user_id, work_id=work_id).first()
        if intent:
            db.session.delete(intent)
            db.session.commit()
        return jsonify({"success": True, "data": {"status": None}})

    from app.core.taxonomy import PROGRESS_STATUSES

    if status not in PROGRESS_STATUSES:
        return jsonify({"error": f"Invalid intent status. Valid values: {list(PROGRESS_STATUSES)}", "code": 400}), 400

    intent = UserWorkIntent.query.filter_by(user_id=user_id, work_id=work_id).first()
    if intent:
        intent.status = status
    else:
        intent = UserWorkIntent(user_id=user_id, work_id=work_id, status=status)
        db.session.add(intent)

    db.session.commit()
    return jsonify({"success": True, "data": {"status": status}})


@api_bp.route("/works/<int:work_id>/intent", methods=["DELETE"])
@limiter.limit("60 per minute")
@require_auth
def delete_work_intent(work_id: int) -> Response | tuple[Response, int]:
    """Delete the current user's intent for a given Conceptual Work (F1)."""
    user_id = getattr(g, "user_id", None)
    work = db.session.get(Work, work_id)
    if not work:
        return jsonify({"error": "Work not found", "code": 404}), 404

    intent = UserWorkIntent.query.filter_by(user_id=user_id, work_id=work_id).first()
    if intent:
        db.session.delete(intent)
        db.session.commit()

    return jsonify({"success": True, "data": {"status": None}})


@api_bp.route("/works/<int:work_id>", methods=["GET"])
@optional_auth
def get_work_detail(work_id: int) -> tuple[Response, int]:
    """Retrieve detailed information for a single Work, including its expressions and manifestations."""
    stmt = (
        select(Work)
        .options(
            selectinload(cast(Any, Work.expressions)).selectinload(cast(Any, Expression.manifestations)),
        )
        .where(Work.id == work_id)
    )
    work = db.session.execute(stmt).scalars().first()
    if not work:
        return jsonify({"success": False, "data": None, "error": "Work not found"}), 404

    from app.core.frbr_service import compute_work_reading_rollup, is_live_performance, serialize_contributions

    user_id = getattr(g, "user_id", None)
    rollup_entry = compute_work_reading_rollup(user_id, [work.id]).get(work.id) if user_id else None
    owned_manifestation_ids: set[int] = set()
    if user_id:
        manif_ids = [m.id for expr in getattr(work, "expressions", []) for m in getattr(expr, "manifestations", [])]
        if manif_ids:
            stmt_items = select(Item.manifestation_id).where(
                Item.manifestation_id.in_(manif_ids),
                Item.owner_id == user_id,
                Item.is_hidden.is_(False),
            )
            owned = db.session.execute(stmt_items).scalars().all()
            owned_manifestation_ids = set(owned)

    expressions_data = []
    for expr in getattr(work, "expressions", []):
        manifestations_data = []
        for m in getattr(expr, "manifestations", []):
            resolved_year = m.publication_date.year if getattr(m, "publication_date", None) else (m.meta.get("Year") if m.meta else None)
            cover_url = m.cover_url or (m.meta.get("cover_url") if m.meta else None)
            manifestations_data.append(
                {
                    "id": m.id,
                    "expression_id": expr.id,
                    "work_id": work.id,
                    "title": work.title,
                    "isbn13": m.isbn13,
                    "ean": m.ean,
                    "upc": m.upc,
                    "publisher": m.publisher,
                    "format": m.format_type or m.format,
                    "format_type": m.format_type,
                    "year": resolved_year,
                    "issue_number": m.issue_number,
                    "cumulative_issue_number": m.cumulative_issue_number,
                    "volume": m.volume,
                    "publication_year": m.publication_year,
                    "publication_month": m.publication_month,
                    "ean_addon": m.ean_addon,
                    "full_barcode": m.full_barcode,
                    "cover_url": cover_url,
                    "user_owns": m.id in owned_manifestation_ids,
                    "meta": m.meta,
                }
            )

        expressions_data.append(
            {
                "id": expr.id,
                "work_id": work.id,
                "content_type": expr.content_type,
                "language": expr.language,
                "kind": expr.kind,
                "is_live_performance": is_live_performance(expr),
                "manifestations": manifestations_data,
            }
        )

    raw_authors = work.meta.get("authors", []) if work.meta else []
    authors = [a for a in raw_authors if isinstance(a, str) and a.strip().lower() not in {"unknown", "n/a", "none", ""}]
    from app.core.series_service import get_work_series_navigation

    contributions = serialize_contributions(work=work)
    series_nav = get_work_series_navigation(work.id)

    data = {
        "id": work.id,
        "title": work.title,
        "authors": authors,
        "issn": work.issn,
        "eissn": work.eissn,
        "work_kind": work.work_kind,
        "meta": work.meta,
        "contributions": contributions,
        "expressions": expressions_data,
        "series_memberships": series_nav["series_memberships"],
        "related_sequence_links": series_nav["related_sequence_links"],
        "work_reading_status": rollup_entry["work_reading_status"] if rollup_entry else None,
        "completed_manifestation_ids": rollup_entry["completed_manifestation_ids"] if rollup_entry else [],
    }
    return jsonify({"success": True, "data": data, "error": None}), 200


@api_bp.route("/expressions/<int:expression_id>", methods=["GET"])
@optional_auth
def get_expression_detail(expression_id: int) -> tuple[Response, int]:
    """Retrieve detailed information for a single Expression."""
    stmt = (
        select(Expression)
        .options(
            joinedload(cast(Any, Expression.work)),
            selectinload(cast(Any, Expression.manifestations)),
        )
        .where(Expression.id == expression_id)
    )
    expr = db.session.execute(stmt).scalars().first()
    if not expr:
        return jsonify({"success": False, "data": None, "error": "Expression not found"}), 404

    from app.core.frbr_service import is_live_performance, serialize_contributions

    work = getattr(expr, "work", None)
    raw_authors = work.meta.get("authors", []) if (work and work.meta) else []
    authors = [a for a in raw_authors if isinstance(a, str) and a.strip().lower() not in {"unknown", "n/a", "none", ""}]

    manifestations_data = []
    for m in getattr(expr, "manifestations", []):
        resolved_year = m.publication_date.year if getattr(m, "publication_date", None) else (m.meta.get("Year") if m.meta else None)
        cover_url = m.cover_url or (m.meta.get("cover_url") if m.meta else None)
        manifestations_data.append(
            {
                "id": m.id,
                "expression_id": expr.id,
                "work_id": work.id if work else None,
                "title": work.title if work else "",
                "isbn13": m.isbn13,
                "ean": m.ean,
                "upc": m.upc,
                "publisher": m.publisher,
                "format": m.format_type or m.format,
                "format_type": m.format_type,
                "year": resolved_year,
                "cover_url": cover_url,
                "meta": m.meta,
            }
        )

    contributions = serialize_contributions(work=work, expression=expr)

    data = {
        "id": expr.id,
        "work_id": expr.work_id,
        "work_title": work.title if work else "",
        "authors": authors,
        "content_type": expr.content_type,
        "language": expr.language,
        "kind": expr.kind,
        "is_live_performance": is_live_performance(expr),
        "contributions": contributions,
        "manifestations": manifestations_data,
    }
    return jsonify({"success": True, "data": data, "error": None}), 200


@api_bp.route("/catalog/graph", methods=["GET"])
@limiter.limit("60 per minute")
@optional_auth
def get_catalog_graph() -> tuple[Response, int]:
    """Return a bounded (1..6 hops), visibility-safe neighborhood or full-library FRBR concept graph."""
    from app.core.graph_service import (
        MAX_GRAPH_EDGES,
        MAX_GRAPH_NODES,
        VALID_EDGE_CATEGORIES,
        VALID_GRAPH_ENTITY_TYPES,
        VALID_LIBRARY_ENTITY_TYPES,
        GraphService,
    )

    mode = (request.args.get("mode") or "neighborhood").strip().lower()
    if mode not in ("neighborhood", "library"):
        return (
            jsonify({"success": False, "data": None, "error": "Invalid mode. Expected 'neighborhood' or 'library'."}),
            400,
        )

    max_nodes_arg = request.args.get("max_nodes", default=MAX_GRAPH_NODES, type=int)
    max_edges_arg = request.args.get("max_edges", default=MAX_GRAPH_EDGES, type=int)

    raw_edge_types = request.args.get("edge_types")
    edge_categories: set[str] | None = None
    if raw_edge_types is not None:
        parsed_cats = {part.strip().lower() for part in raw_edge_types.split(",") if part.strip()}
        invalid = parsed_cats - set(VALID_EDGE_CATEGORIES)
        if invalid:
            return (
                jsonify(
                    {
                        "success": False,
                        "data": None,
                        "error": f"Invalid edge_types: {', '.join(sorted(invalid))}",
                    }
                ),
                400,
            )
        edge_categories = parsed_cats

    viewer_user_id = getattr(g, "user_id", None)

    if mode == "library":
        raw_entity_types = request.args.get("entity_types")
        entity_types: set[str] | None = None
        if raw_entity_types is not None:
            parsed_ents = {part.strip().lower() for part in raw_entity_types.split(",") if part.strip()}
            invalid_ents = parsed_ents - set(VALID_LIBRARY_ENTITY_TYPES)
            if invalid_ents:
                return (
                    jsonify(
                        {
                            "success": False,
                            "data": None,
                            "error": f"Invalid entity_types: {', '.join(sorted(invalid_ents))}",
                        }
                    ),
                    400,
                )
            entity_types = parsed_ents

        graph = GraphService.build_library_graph(
            viewer_user_id=viewer_user_id,
            entity_types=entity_types,
            edge_categories=edge_categories,
            max_nodes=max_nodes_arg if max_nodes_arg is not None else MAX_GRAPH_NODES,
            max_edges=max_edges_arg if max_edges_arg is not None else MAX_GRAPH_EDGES,
        )
        return jsonify({"success": True, "data": graph, "error": None}), 200

    entity_type = (request.args.get("entity_type") or "").strip().lower()
    if entity_type not in VALID_GRAPH_ENTITY_TYPES:
        return (
            jsonify(
                {
                    "success": False,
                    "data": None,
                    "error": f"Invalid or missing entity_type. Expected one of: {', '.join(VALID_GRAPH_ENTITY_TYPES)}",
                }
            ),
            400,
        )

    entity_id = request.args.get("entity_id", type=int)
    if entity_id is None or entity_id <= 0:
        return (
            jsonify({"success": False, "data": None, "error": "Invalid or missing entity_id parameter"}),
            400,
        )

    depth_arg = request.args.get("depth", default=1, type=int)

    graph = GraphService.build_neighborhood(
        entity_type=entity_type,
        entity_id=entity_id,
        viewer_user_id=viewer_user_id,
        depth=depth_arg if depth_arg is not None else 1,
        max_nodes=max_nodes_arg if max_nodes_arg is not None else MAX_GRAPH_NODES,
        max_edges=max_edges_arg if max_edges_arg is not None else MAX_GRAPH_EDGES,
        edge_categories=edge_categories,
    )
    if graph is None:
        return jsonify({"success": False, "data": None, "error": "Entity not found"}), 404

    return jsonify({"success": True, "data": graph, "error": None}), 200


@api_bp.route("/catalog/graph/search", methods=["GET"])
@limiter.limit("60 per minute")
@optional_auth
def search_catalog_graph_roots() -> tuple[Response, int]:
    """Search visibility-safe FRBR and contributor root candidates for the graph picker."""
    from app.core.graph_service import VALID_GRAPH_SEARCH_TYPES, GraphService

    query = (request.args.get("q") or "").strip()[:200]
    raw_types = request.args.get("types")
    parsed_types: list[str] | None = None
    if raw_types is not None and raw_types.strip():
        parsed_types = [part.strip().lower() for part in raw_types.split(",") if part.strip()]
        invalid = [t for t in parsed_types if t not in VALID_GRAPH_SEARCH_TYPES]
        if invalid:
            return (
                jsonify(
                    {
                        "success": False,
                        "data": None,
                        "error": f"Invalid types: {', '.join(sorted(set(invalid)))}",
                    }
                ),
                400,
            )

    limit_arg = request.args.get("limit", default=10, type=int)
    effective_limit = 10 if limit_arg is None else limit_arg
    viewer_user_id = getattr(g, "user_id", None)

    candidates = GraphService.search_root_candidates(
        query,
        types=parsed_types,
        limit=effective_limit,
        viewer_user_id=viewer_user_id,
    )
    return jsonify({"success": True, "data": candidates, "error": None}), 200
