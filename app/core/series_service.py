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
"""Multi-series ordering, dynamic per-series navigation, and Series Shelf services (C189)."""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import selectinload

from app.core.frbr_service import compute_work_reading_rollup, derive_sort_title
from app.db import db
from app.db.contributions import WorkContribution, WorkPart, WorkSeriesMembership
from app.db.core import (
    EntityAuditLog,
    Expression,
    Item,
    Manifestation,
    UserWorkIntent,
    Work,
    WorkRelation,
)

ALLOWED_SERIES_SOURCES: frozenset[str] = frozenset(
    {
        "manual",
        "wikidata",
        "tmdb",
        "openlibrary",
        "bn_marc",
        "google_books",
        "legacy_part",
    }
)

_QUANT_3 = Decimal("0.001")
_MAX_SEQUENCE_ABS = Decimal("9999999.999")
_COMPLETED_WORK_STATUSES: frozenset[str] = frozenset({"read", "completed"})


def parse_sequence_order(raw_order: Any, *, raw_sequence: Any = None) -> tuple[Decimal, int]:
    """Parse decimal or integer sequence ordering into ``(Decimal, int)``."""
    candidate = raw_order if raw_order is not None else raw_sequence
    if candidate is None:
        return Decimal("0.000"), 0
    if isinstance(candidate, bool):
        raise ValueError("sequence_order must be numeric")
    try:
        dec = Decimal(str(candidate)).quantize(_QUANT_3, rounding=ROUND_HALF_UP)
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ValueError("sequence_order must be a valid decimal number") from exc
    if not dec.is_finite() or abs(dec) > _MAX_SEQUENCE_ABS:
        raise ValueError("sequence_order is out of supported range")
    return dec, int(dec)


def format_sequence_display(sequence_order: Any, volume_label: str | None = None) -> str:
    """Format a user-facing label such as ``#1.5`` or custom ``volume_label``."""
    if volume_label and volume_label.strip():
        return volume_label.strip()
    dec = Decimal(str(sequence_order or 0)).normalize()
    text = format(dec, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def _normalize_source(raw_source: str | None, *, default: str = "manual") -> str:
    cleaned = (raw_source or default).strip().lower()
    if cleaned not in ALLOWED_SERIES_SOURCES:
        raise ValueError(f"Unsupported series membership source: {cleaned}")
    return cleaned


def _fetch_work_preview_map(work_ids: list[int]) -> dict[int, dict[str, Any]]:
    """Batch-load title, cover_url, authors, and primary manifestation_id for a list of Works."""
    unique_ids = list({wid for wid in work_ids if wid})
    if not unique_ids:
        return {}

    works = db.session.execute(select(Work).where(Work.id.in_(unique_ids))).scalars().all()
    preview: dict[int, dict[str, Any]] = {}
    for w in works:
        raw_authors = w.meta.get("authors", []) if isinstance(w.meta, dict) else []
        authors = [a for a in raw_authors if isinstance(a, str) and a.strip()]
        preview[w.id] = {
            "id": w.id,
            "title": w.title,
            "work_kind": w.work_kind,
            "authors": authors,
            "cover_url": None,
            "manifestation_id": None,
            "content_type": None,
        }

    # Populate missing authors from normalized WorkContribution
    contrib_rows = (
        db.session.execute(
            select(WorkContribution)
            .options(selectinload(WorkContribution.contributor))
            .where(WorkContribution.work_id.in_(unique_ids))
            .order_by(WorkContribution.sequence.asc(), WorkContribution.id.asc())
        )
        .scalars()
        .all()
    )
    for wc in contrib_rows:
        entry = preview.get(wc.work_id)
        if entry is not None and wc.contributor and wc.contributor.name:
            if wc.contributor.name not in entry["authors"]:
                entry["authors"].append(wc.contributor.name)

    # Pick deterministic primary cover & manifestation per work
    manif_rows = db.session.execute(
        select(
            Expression.work_id,
            Expression.content_type,
            Manifestation.id,
            Manifestation.cover_url,
            Manifestation.meta,
        )
        .join(Expression, Manifestation.expression_id == Expression.id)
        .where(Expression.work_id.in_(unique_ids))
        .order_by(Manifestation.id.asc())
    ).all()
    for wid, content_type, mid, cover_url, meta in manif_rows:
        entry = preview.get(wid)
        if not entry:
            continue
        resolved_cover = cover_url or (meta.get("cover_url") if isinstance(meta, dict) else None)
        if entry["manifestation_id"] is None:
            entry["manifestation_id"] = mid
            entry["content_type"] = content_type
        if not entry["cover_url"] and resolved_cover:
            entry["cover_url"] = resolved_cover
            entry["manifestation_id"] = mid
            entry["content_type"] = content_type

    return preview


def _serialize_neighbor(
    neighbor_id: int | None,
    neighbor_membership: WorkSeriesMembership | None,
    previews: dict[int, dict[str, Any]],
) -> dict[str, Any] | None:
    if not neighbor_id or neighbor_id not in previews:
        return None
    p = previews[neighbor_id]
    seq_order = float(neighbor_membership.sequence_order) if neighbor_membership and neighbor_membership.sequence_order is not None else 0.0
    return {
        "id": neighbor_id,
        "title": p["title"],
        "cover_url": p["cover_url"],
        "manifestation_id": p["manifestation_id"],
        "sequence": neighbor_membership.sequence if neighbor_membership else int(seq_order),
        "sequence_order": seq_order,
        "volume_label": neighbor_membership.volume_label if neighbor_membership else None,
    }


def get_work_series_navigation(work_id: int) -> dict[str, Any]:
    """Return ordered series memberships with independent per-series Prev/Next neighbors."""
    series_rows = (
        db.session.execute(select(WorkSeriesMembership.series_work_id).where(WorkSeriesMembership.work_id == work_id).distinct())
        .scalars()
        .all()
    )
    series_ids = list(series_rows)

    memberships_payload: list[dict[str, Any]] = []
    if series_ids:
        count_col = func.count(WorkSeriesMembership.id)  # pylint: disable=not-callable
        ranked = (
            select(
                WorkSeriesMembership.id.label("membership_id"),
                WorkSeriesMembership.work_id.label("work_id"),
                WorkSeriesMembership.series_work_id.label("series_work_id"),
                WorkSeriesMembership.sequence.label("sequence"),
                WorkSeriesMembership.sequence_order.label("sequence_order"),
                WorkSeriesMembership.volume_label.label("volume_label"),
                WorkSeriesMembership.source.label("source"),
                WorkSeriesMembership.external_series_id.label("external_series_id"),
                func.lag(WorkSeriesMembership.work_id)
                .over(
                    partition_by=WorkSeriesMembership.series_work_id,
                    order_by=[WorkSeriesMembership.sequence_order.asc(), WorkSeriesMembership.work_id.asc()],
                )
                .label("prev_work_id"),
                func.lead(WorkSeriesMembership.work_id)
                .over(
                    partition_by=WorkSeriesMembership.series_work_id,
                    order_by=[WorkSeriesMembership.sequence_order.asc(), WorkSeriesMembership.work_id.asc()],
                )
                .label("next_work_id"),
                count_col.over(partition_by=WorkSeriesMembership.series_work_id).label("total_entries"),
            )
            .where(WorkSeriesMembership.series_work_id.in_(series_ids))
            .subquery()
        )

        target_rows = db.session.execute(
            select(
                ranked.c.membership_id,
                ranked.c.series_work_id,
                ranked.c.sequence,
                ranked.c.sequence_order,
                ranked.c.volume_label,
                ranked.c.source,
                ranked.c.external_series_id,
                ranked.c.prev_work_id,
                ranked.c.next_work_id,
                ranked.c.total_entries,
            )
            .where(ranked.c.work_id == work_id)
            .order_by(ranked.c.sequence_order.asc(), ranked.c.membership_id.asc())
        ).all()

        neighbor_work_ids: list[int] = []
        for row in target_rows:
            if row.prev_work_id:
                neighbor_work_ids.append(int(row.prev_work_id))
            if row.next_work_id:
                neighbor_work_ids.append(int(row.next_work_id))

        all_preview_ids = list({*series_ids, *neighbor_work_ids})
        previews = _fetch_work_preview_map(all_preview_ids)

        neighbor_memberships: dict[tuple[int, int], WorkSeriesMembership] = {}
        if neighbor_work_ids:
            nm_rows = (
                db.session.execute(
                    select(WorkSeriesMembership).where(
                        WorkSeriesMembership.series_work_id.in_(series_ids),
                        WorkSeriesMembership.work_id.in_(list(set(neighbor_work_ids))),
                    )
                )
                .scalars()
                .all()
            )
            neighbor_memberships = {(nm.series_work_id, nm.work_id): nm for nm in nm_rows}

        for row in target_rows:
            sid = int(row.series_work_id)
            prev_id = int(row.prev_work_id) if row.prev_work_id else None
            next_id = int(row.next_work_id) if row.next_work_id else None
            seq_order_float = float(row.sequence_order) if row.sequence_order is not None else float(row.sequence or 0)
            series_preview = previews.get(sid, {})
            memberships_payload.append(
                {
                    "id": int(row.membership_id),
                    "series_work_id": sid,
                    "title": series_preview.get("title", ""),
                    "sequence": int(row.sequence or 0),
                    "sequence_order": seq_order_float,
                    "volume_label": row.volume_label,
                    "source": row.source or "manual",
                    "external_series_id": row.external_series_id,
                    "total_entries": int(row.total_entries or 0),
                    "previous_work": _serialize_neighbor(prev_id, neighbor_memberships.get((sid, prev_id or -1)), previews),
                    "next_work": _serialize_neighbor(next_id, neighbor_memberships.get((sid, next_id or -1)), previews),
                }
            )

    # Fallback / supplemental sequel_to relations for ungrouped or loosely linked works
    rel_rows = (
        db.session.execute(
            select(WorkRelation).where(
                WorkRelation.relation_type == "sequel_to",
                or_(WorkRelation.source_work_id == work_id, WorkRelation.target_work_id == work_id),
            )
        )
        .scalars()
        .all()
    )
    predecessor_ids = [rel.target_work_id for rel in rel_rows if rel.source_work_id == work_id]
    successor_ids = [rel.source_work_id for rel in rel_rows if rel.target_work_id == work_id]
    rel_previews = _fetch_work_preview_map(predecessor_ids + successor_ids)

    predecessors = [
        {"id": wid, "title": rel_previews[wid]["title"], "cover_url": rel_previews[wid]["cover_url"]}
        for wid in predecessor_ids
        if wid in rel_previews
    ]
    successors = [
        {"id": wid, "title": rel_previews[wid]["title"], "cover_url": rel_previews[wid]["cover_url"]}
        for wid in successor_ids
        if wid in rel_previews
    ]

    return {
        "series_memberships": memberships_payload,
        "related_sequence_links": {
            "predecessors": predecessors,
            "successors": successors,
        },
    }


def get_series_entries(
    series_work_id: int,
    *,
    user_id: Any = None,
    limit: int = 24,
    offset: int = 0,
) -> dict[str, Any] | None:
    """Return a SQL-paginated ordered Series Shelf payload for ``series_work_id``."""
    series_work = db.session.get(Work, series_work_id)
    if not series_work:
        return None

    limit = max(1, min(100, int(limit)))
    offset = max(0, int(offset))

    total_stmt = (
        select(func.count()).select_from(WorkSeriesMembership).where(WorkSeriesMembership.series_work_id == series_work_id)
    )  # pylint: disable=not-callable
    total_entries = int(db.session.execute(total_stmt).scalar_one() or 0)

    # All member work IDs for bounded aggregate ownership / completion totals
    all_member_ids = list(
        db.session.execute(select(WorkSeriesMembership.work_id).where(WorkSeriesMembership.series_work_id == series_work_id))
        .scalars()
        .all()
    )

    owned_count = 0
    read_count = 0
    wishlist_count = 0
    owned_map: dict[int, dict[str, int]] = {}
    wishlist_set: set[int] = set()
    rollup_map: dict[int, dict[str, Any]] = {}

    if user_id and all_member_ids:
        owned_rows = db.session.execute(
            select(Expression.work_id, Item.id, Item.manifestation_id)
            .join(Manifestation, Item.manifestation_id == Manifestation.id)
            .join(Expression, Manifestation.expression_id == Expression.id)
            .where(
                Expression.work_id.in_(all_member_ids),
                Item.owner_id == user_id,
                Item.is_hidden.is_(False),
            )
            .order_by(Item.id.asc())
        ).all()
        for wid, iid, mid in owned_rows:
            if wid not in owned_map:
                owned_map[wid] = {"item_id": iid, "manifestation_id": mid}
        owned_count = len(owned_map)

        intent_rows = (
            db.session.execute(
                select(UserWorkIntent.work_id).where(
                    UserWorkIntent.user_id == user_id,
                    UserWorkIntent.work_id.in_(all_member_ids),
                )
            )
            .scalars()
            .all()
        )
        wishlist_set = set(intent_rows)
        wishlist_count = len(wishlist_set)

        rollup_map = compute_work_reading_rollup(user_id, all_member_ids)
        read_count = sum(1 for info in rollup_map.values() if info.get("work_reading_status") in _COMPLETED_WORK_STATUSES)

    page_rows = (
        db.session.execute(
            select(WorkSeriesMembership)
            .where(WorkSeriesMembership.series_work_id == series_work_id)
            .order_by(WorkSeriesMembership.sequence_order.asc(), WorkSeriesMembership.work_id.asc())
            .offset(offset)
            .limit(limit)
        )
        .scalars()
        .all()
    )

    page_work_ids = [row.work_id for row in page_rows]
    previews = _fetch_work_preview_map(page_work_ids)

    entries: list[dict[str, Any]] = []
    for row in page_rows:
        preview = previews.get(row.work_id, {})
        owned_info = owned_map.get(row.work_id)
        rollup = rollup_map.get(row.work_id)
        seq_order_float = float(row.sequence_order) if row.sequence_order is not None else float(row.sequence or 0)
        entries.append(
            {
                "id": row.id,
                "work_id": row.work_id,
                "series_work_id": row.series_work_id,
                "title": preview.get("title", ""),
                "authors": preview.get("authors", []),
                "cover_url": preview.get("cover_url"),
                "manifestation_id": owned_info["manifestation_id"] if owned_info else preview.get("manifestation_id"),
                "content_type": preview.get("content_type"),
                "sequence": row.sequence,
                "sequence_order": seq_order_float,
                "volume_label": row.volume_label,
                "source": row.source or "manual",
                "external_series_id": row.external_series_id,
                "user_owns": row.work_id in owned_map,
                "owned_item_id": owned_info["item_id"] if owned_info else None,
                "work_reading_status": rollup.get("work_reading_status") if rollup else None,
                "in_wishlist": row.work_id in wishlist_set,
            }
        )

    return {
        "series": {
            "id": series_work.id,
            "title": series_work.title,
            "work_kind": series_work.work_kind,
            "meta": series_work.meta,
        },
        "entries": entries,
        "summary": {
            "total_entries": total_entries,
            "owned_count": owned_count,
            "read_count": read_count,
            "wishlist_count": wishlist_count,
        },
        "pagination": {
            "total": total_entries,
            "limit": limit,
            "offset": offset,
            "has_more": (offset + limit) < total_entries,
        },
    }


def _find_or_create_series_work(series_title: str, *, actor_id: Any = None) -> Work:
    cleaned = series_title.strip()
    if not cleaned:
        raise ValueError("series_title must not be empty")

    existing = (
        db.session.execute(
            select(Work).where(func.lower(Work.title) == cleaned.lower(), Work.work_kind == "series").order_by(Work.id.asc()).limit(1)
        )
        .scalars()
        .first()
    )
    if existing:
        return existing

    series_work = Work(
        title=cleaned,
        sort_title=derive_sort_title(cleaned),
        work_kind="series",
        meta={"is_series_container": True},
    )
    db.session.add(series_work)
    db.session.flush()
    db.session.add(
        EntityAuditLog(
            entity_type="work",
            entity_id=series_work.id,
            actor_id=actor_id,
            change_type="series_container_created",
            diff={"title": cleaned, "work_kind": "series"},
        )
    )
    return series_work


def upsert_work_series_membership(
    work_id: int,
    *,
    series_work_id: int | None = None,
    series_title: str | None = None,
    sequence_order: Any = None,
    sequence: Any = None,
    volume_label: str | None = None,
    source: str | None = "manual",
    external_series_id: str | None = None,
    actor_id: Any = None,
) -> dict[str, Any]:
    """Attach or update a Work in a series container with decimal order and provenance."""
    work = db.session.get(Work, work_id)
    if not work:
        raise LookupError("Work not found")

    if series_work_id is not None:
        series_work = db.session.get(Work, series_work_id)
        if not series_work:
            raise LookupError("Series Work not found")
        if series_work.work_kind is None:
            series_work.work_kind = "series"
    elif series_title:
        series_work = _find_or_create_series_work(series_title, actor_id=actor_id)
    else:
        raise ValueError("Either series_work_id or series_title is required")

    if work.id == series_work.id:
        raise ValueError("A work cannot be its own series container")

    dec_order, int_seq = parse_sequence_order(sequence_order, raw_sequence=sequence)
    norm_source = _normalize_source(source, default="manual")
    cleaned_label = volume_label.strip()[:64] if isinstance(volume_label, str) and volume_label.strip() else None
    cleaned_ext_id = external_series_id.strip()[:255] if isinstance(external_series_id, str) and external_series_id.strip() else None

    membership = (
        db.session.execute(
            select(WorkSeriesMembership).where(
                WorkSeriesMembership.work_id == work.id,
                WorkSeriesMembership.series_work_id == series_work.id,
            )
        )
        .scalars()
        .first()
    )

    old_diff: dict[str, Any] | None = None
    if membership is None:
        membership = WorkSeriesMembership(
            work_id=work.id,
            series_work_id=series_work.id,
            sequence=int_seq,
            sequence_order=dec_order,
            volume_label=cleaned_label,
            source=norm_source,
            external_series_id=cleaned_ext_id,
        )
        db.session.add(membership)
        db.session.flush()
    else:
        old_diff = {
            "sequence": membership.sequence,
            "sequence_order": float(membership.sequence_order),
            "volume_label": membership.volume_label,
            "source": membership.source,
        }
        membership.sequence = int_seq
        membership.sequence_order = dec_order
        if volume_label is not None:
            membership.volume_label = cleaned_label
        membership.source = norm_source
        if external_series_id is not None:
            membership.external_series_id = cleaned_ext_id

    # Keep legacy WorkPart synchronized for integer consumers
    wp = (
        db.session.execute(
            select(WorkPart).where(
                WorkPart.container_work_id == series_work.id,
                WorkPart.part_work_id == work.id,
            )
        )
        .scalars()
        .first()
    )
    if wp is None:
        db.session.add(WorkPart(container_work_id=series_work.id, part_work_id=work.id, sequence=int_seq))
    else:
        wp.sequence = int_seq

    db.session.add(
        EntityAuditLog(
            entity_type="work",
            entity_id=work.id,
            actor_id=actor_id,
            change_type="series_membership_upsert",
            diff={
                "series_work_id": series_work.id,
                "old": old_diff,
                "new": {
                    "sequence": int_seq,
                    "sequence_order": float(dec_order),
                    "volume_label": membership.volume_label,
                    "source": membership.source,
                    "external_series_id": membership.external_series_id,
                },
            },
        )
    )
    db.session.commit()
    return {
        "id": membership.id,
        "series_work_id": series_work.id,
        "title": series_work.title,
        "sequence": membership.sequence,
        "sequence_order": float(membership.sequence_order),
        "volume_label": membership.volume_label,
        "source": membership.source,
        "external_series_id": membership.external_series_id,
    }


def remove_work_series_membership(work_id: int, series_work_id: int, *, actor_id: Any = None) -> bool:
    """Detach a work from a series container and write audit provenance."""
    membership = (
        db.session.execute(
            select(WorkSeriesMembership).where(
                WorkSeriesMembership.work_id == work_id,
                WorkSeriesMembership.series_work_id == series_work_id,
            )
        )
        .scalars()
        .first()
    )
    wp = (
        db.session.execute(
            select(WorkPart).where(
                WorkPart.container_work_id == series_work_id,
                WorkPart.part_work_id == work_id,
            )
        )
        .scalars()
        .first()
    )

    existed = membership is not None or wp is not None
    if membership is not None:
        old_snap = {
            "series_work_id": series_work_id,
            "sequence": membership.sequence,
            "sequence_order": float(membership.sequence_order),
            "volume_label": membership.volume_label,
            "source": membership.source,
        }
        db.session.delete(membership)
        db.session.add(
            EntityAuditLog(
                entity_type="work",
                entity_id=work_id,
                actor_id=actor_id,
                change_type="series_membership_removed",
                diff={"removed": old_snap},
            )
        )
    if wp is not None:
        db.session.delete(wp)

    db.session.commit()
    return existed


def reorder_series_entries(
    series_work_id: int,
    entries: list[dict[str, Any]],
    *,
    actor_id: Any = None,
) -> list[dict[str, Any]]:
    """Atomically update fractional sequence ordering and volume labels on a series shelf."""
    series_work = db.session.get(Work, series_work_id)
    if not series_work:
        raise LookupError("Series Work not found")
    if not entries:
        raise ValueError("entries must be a non-empty list")

    existing_rows = (
        db.session.execute(select(WorkSeriesMembership).where(WorkSeriesMembership.series_work_id == series_work_id)).scalars().all()
    )
    by_work_id = {row.work_id: row for row in existing_rows}

    legacy_rows = db.session.execute(select(WorkPart).where(WorkPart.container_work_id == series_work_id)).scalars().all()
    wp_by_work_id = {wp.part_work_id: wp for wp in legacy_rows}

    changes: list[dict[str, Any]] = []
    for item in entries:
        if not isinstance(item, dict) or "work_id" not in item:
            raise ValueError("Each entry must include work_id")
        raw_wid = item["work_id"]
        if isinstance(raw_wid, bool) or not isinstance(raw_wid, int) or raw_wid not in by_work_id:
            raise ValueError(f"Work {raw_wid} is not a member of series {series_work_id}")

        dec_order, int_seq = parse_sequence_order(
            item.get("sequence_order"),
            raw_sequence=item.get("sequence"),
        )
        row = by_work_id[raw_wid]
        old_order = float(row.sequence_order)
        old_label = row.volume_label

        row.sequence_order = dec_order
        row.sequence = int_seq
        if "volume_label" in item:
            raw_lbl = item.get("volume_label")
            row.volume_label = raw_lbl.strip()[:64] if isinstance(raw_lbl, str) and raw_lbl.strip() else None
        # Curator reorder protects entry from future automatic overwrites
        row.source = "manual"

        if raw_wid in wp_by_work_id:
            wp_by_work_id[raw_wid].sequence = int_seq

        changes.append(
            {
                "work_id": raw_wid,
                "old_sequence_order": old_order,
                "new_sequence_order": float(dec_order),
                "old_volume_label": old_label,
                "new_volume_label": row.volume_label,
            }
        )

    db.session.add(
        EntityAuditLog(
            entity_type="work",
            entity_id=series_work_id,
            actor_id=actor_id,
            change_type="series_entries_reordered",
            diff={"series_work_id": series_work_id, "changes": changes},
        )
    )
    db.session.commit()

    refreshed = (
        db.session.execute(
            select(WorkSeriesMembership)
            .where(WorkSeriesMembership.series_work_id == series_work_id)
            .order_by(WorkSeriesMembership.sequence_order.asc(), WorkSeriesMembership.work_id.asc())
        )
        .scalars()
        .all()
    )
    return [
        {
            "id": r.id,
            "work_id": r.work_id,
            "series_work_id": r.series_work_id,
            "sequence": r.sequence,
            "sequence_order": float(r.sequence_order),
            "volume_label": r.volume_label,
            "source": r.source,
        }
        for r in refreshed
    ]
