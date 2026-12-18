# pylint: disable=too-many-lines
"""
Data Import/Export Manager for iqoqo.

Handles exporting and importing database content in a standardized JSON format.
Supports both full database dumps and selective exports.
"""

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

import json
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import and_, distinct, func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.core.item_access import friend_item_filter, public_item_filter
from app.db import db
from app.db.models import (
    COLLECTION_STATUSES,
    ITEM_STATUSES,
    Expression,
    Item,
    ItemTag,
    Manifestation,
    SemanticLink,
    Tag,
    User,
    UserCollection,
    UserCollectionItem,
    UserWorkIntent,
    Work,
)

#: Time-to-live for cached faceted-navigation statistics, in seconds.
#: Kept short because facet counts are invalidated explicitly on item
#: mutation; the TTL is a backstop against unbounded staleness (for example
#: after a bulk import that bypasses the mutation hooks).
FACETS_CACHE_TTL_SECONDS = 300

#: Prefix for faceted-stats cache keys.  Scoping by prefix makes selective
#: invalidation of a single user's entries possible via ``delete_many``.
FACETS_CACHE_PREFIX = "stats_facets:v2"


def normalize_facet_cache_key(params: dict[str, Any], owner_id: uuid.UUID | None) -> str:
    """Build a deterministic cache key for a faceted-stats query.

    Filter lists are sorted and whitespace-stripped so that semantically
    identical requests (``?genres=Fantasy,SciFi`` and ``?genres=SciFi,Fantasy``)
    share one cache entry instead of fragmenting the cache.

    Parameters
    ----------
    params:
        Filter parameters for the facet request.
    owner_id:
        Scoping user, or ``None`` for global/unauthenticated requests.

    Returns:
        A stable cache key string.
    """

    def _normalize(value: Any) -> Any:
        if isinstance(value, (list, tuple, set)):
            # Filter tokens are matched case-insensitively (ILIKE), so
            # differing case denotes the same filter and must share an entry.
            return sorted(str(v).strip().lower() for v in value)
        if isinstance(value, str):
            return value.strip().lower()
        if value is None:
            return None
        return value

    normalized = {key: _normalize(value) for key, value in sorted(params.items())}
    owner_part = str(owner_id) if owner_id is not None else "global"
    payload = json.dumps({"owner": owner_part, "params": normalized}, sort_keys=True, default=str)
    return f"{FACETS_CACHE_PREFIX}:{owner_part}:{payload}"


def _invalidate_redis_facets(backend: Any, prefixes: tuple[str, ...]) -> None:
    """Sweep matching faceted-stats keys in Redis/Valkey backends."""
    client = getattr(backend, "_write_client", None) or getattr(backend, "_client", None)
    if client is None or not hasattr(client, "scan_iter"):
        return
    key_prefix = getattr(backend, "key_prefix", "") or ""
    for prefix in prefixes:
        pattern = f"{key_prefix}{prefix}*"
        batch: list[Any] = []
        for key in client.scan_iter(match=pattern, count=200):
            batch.append(key)
            if len(batch) >= 200:
                client.delete(*batch)
                batch.clear()
        if batch:
            client.delete(*batch)


def invalidate_facets_cache(owner_id: uuid.UUID | str | None = None) -> None:
    """Invalidate cached faceted statistics.

    Called on item creation, deletion and ownership transfer.  When
    ``owner_id`` is given, only that user's entries are dropped; otherwise the
    global (unscoped) entries are dropped too.

    On cache backends without wildcard ``delete_many`` support the entries are
    simply allowed to expire via :data:`FACETS_CACHE_TTL_SECONDS`; correctness
    is never compromised because callers must not depend on cache presence.
    """
    from app.core.cache import cache

    prefixes: list[str] = [f"{FACETS_CACHE_PREFIX}:global:"]
    if owner_id is not None:
        prefixes.insert(0, f"{FACETS_CACHE_PREFIX}:{owner_id}:")

    try:
        backend = getattr(cache, "cache", None)
        if backend is None:
            return
        local_store = getattr(backend, "_cache", None)
        if isinstance(local_store, dict):
            for key in list(local_store.keys()):
                if isinstance(key, str) and any(key.startswith(pfx) for pfx in prefixes):
                    cache.delete(key)
        else:
            _invalidate_redis_facets(backend, tuple(prefixes))
    except (AttributeError, TypeError, RuntimeError, OSError):
        # Redis unavailable or a backend without key introspection: the TTL
        # remains the correctness backstop.
        return


def _export_work_row(work: Any) -> dict[str, Any]:
    """Serialize a Work for export, matching :meth:`DataManager.export_all`."""
    return {
        "id": work.id,
        "title": work.title,
        "sort_title": work.sort_title or (work.meta.get("sort_title") if work.meta else None),
        "meta": work.meta,
        "raw_payload": work.raw_payload,
    }


def _export_expression_row(expr: Any) -> dict[str, Any]:
    """Serialize an Expression for export, matching :meth:`DataManager.export_all`."""
    return {
        "id": expr.id,
        "work_id": expr.work_id,
        "content_type": expr.content_type,
        "language": expr.language,
        "kind": expr.kind or (expr.meta.get("kind") if expr.meta else None),
        "meta": expr.meta,
        "raw_payload": expr.raw_payload,
    }


def _export_manifestation_row(manif: Any) -> dict[str, Any]:
    """Serialize a Manifestation for export, matching :meth:`DataManager.export_all`."""
    return {
        "id": manif.id,
        "expression_id": manif.expression_id,
        "isbn13": manif.isbn13,
        "upc": manif.upc,
        "ean": manif.ean,
        "publisher": manif.publisher or (manif.meta.get("publisher") if manif.meta else None),
        "publication_date": (manif.publication_date.isoformat() if manif.publication_date else None),
        "cover_url": manif.cover_url,
        "format": manif.format or (manif.meta.get("format") if manif.meta else None),
        "label": manif.label or (manif.meta.get("label") if manif.meta else None),
        "barcode": manif.barcode or (manif.meta.get("barcode") if manif.meta else None),
        "catalog_number": manif.catalog_number or (manif.meta.get("catalog_number") if manif.meta else None),
        "meta": manif.meta,
        "raw_payload": manif.raw_payload,
    }


def _export_item_row(item: Any) -> dict[str, Any]:
    """Serialize an Item for export, matching :meth:`DataManager.export_all`."""
    return {
        "id": item.id,
        "manifestation_id": item.manifestation_id,
        "owner_id": str(item.owner_id) if item.owner_id else None,
        "status": item.status,
        "collection_status": item.collection_status,
        "condition": item.condition,
        "added_at": item.added_at.isoformat() if item.added_at else None,
        "meta": item.meta,
        "raw_payload": item.raw_payload,
    }


def _build_format_facet_query(target_clause: Any, from_clause: Any, filter_column: Any, filtered_ids: Any):
    """Build a format-count query with a single shared JSON key bind parameter.

    PostgreSQL requires the grouped expression to be structurally identical to
    the selected expression. Reusing this SQLAlchemy expression ensures both
    occurrences compile with the same JSON path bind parameter.
    """
    format_expression = func.coalesce(
        Manifestation.format,
        Manifestation.format_type,
        Manifestation.meta["format"].as_string(),
    )
    return (
        select(
            format_expression,
            func.count(distinct(target_clause)).label("cnt"),
        )
        .select_from(from_clause)
        .where(filter_column.in_(select(filtered_ids)))
        .group_by(format_expression)
    )


def _build_collection_status_facet_query(target_clause: Any, from_clause: Any, filter_column: Any, filtered_ids: Any):
    """Build the collection-status count query with one shared COALESCE expression."""
    status_expression = func.coalesce(Item.collection_status, "available")
    return (
        select(
            status_expression.label("c_status"),
            func.count(distinct(target_clause)).label("cnt"),
        )
        .select_from(from_clause)
        .where(filter_column.in_(select(filtered_ids)))
        .group_by(status_expression)
    )


class DataManager:
    """Manages import and export of iqoqo database content."""

    @staticmethod
    def export_all() -> dict[str, Any]:
        """
        Export all data from the database in JSON format.

        Returns:
            Dict containing all works, expressions, manifestations, and items.
        """
        data: dict[str, Any] = {
            "version": "1.0",
            "exported_at": datetime.now(UTC).isoformat(),
            "works": [],
            "expressions": [],
            "manifestations": [],
            "items": [],
        }

        for section_key, model_cls, serializer in (
            ("works", Work, _export_work_row),
            ("expressions", Expression, _export_expression_row),
            ("manifestations", Manifestation, _export_manifestation_row),
            ("items", Item, _export_item_row),
        ):
            last_id = 0
            while True:
                rows = (
                    db.session.execute(select(model_cls).where(model_cls.id > last_id).order_by(model_cls.id.asc()).limit(1000))
                    .scalars()
                    .all()
                )
                if not rows:
                    break
                for row in rows:
                    data[section_key].append(serializer(row))
                last_id = rows[-1].id

        return data

    @staticmethod
    def stream_export_all(batch_size: int = 1000) -> Iterator[str]:
        """Yield the full catalog export as incrementally encoded JSON chunks.

        Produces byte-for-byte the same document as :meth:`export_all`, but
        never holds more than ``batch_size`` entities in memory, giving
        ``O(1)`` memory complexity regardless of catalog size.

        The generator is written so that the emitted stream is always valid
        JSON, even if the consumer aborts part-way through: a client
        disconnect closes the generator, and the ``finally`` block releases the
        server-side cursor and transaction rather than leaving them pinned.

        Parameters
        ----------
        batch_size:
            Rows fetched per server-side cursor batch.  Larger batches mean
            fewer round-trips at the cost of a larger per-batch buffer.

        Yields
        ------
        str
            Successive JSON fragments.  Concatenating them yields a complete
            document identical to ``json.dumps(export_all(), indent=2)``.

        Raises
        ------
        Exception
            Database errors propagate to the caller, which is responsible for
            aborting the response rather than emitting truncated JSON.
        """
        exported_at = datetime.now(UTC).isoformat()

        # Open a dedicated connection-scoped session so the streaming cursor
        # is independent of the request-scoped session's lifecycle.  This is
        # what lets the ``finally`` clause below guarantee cleanup on abort.
        connection = db.engine.connect()
        session = Session(bind=connection)

        # The header keys must match export_all() exactly, in order.
        entity_streams = (
            ("works", Work, _export_work_row),
            ("expressions", Expression, _export_expression_row),
            ("manifestations", Manifestation, _export_manifestation_row),
            ("items", Item, _export_item_row),
        )

        try:
            yield "{\n"
            yield f'  "version": {json.dumps("1.0")},\n'
            yield f'  "exported_at": {json.dumps(exported_at)},\n'

            for index, (key, model, serializer) in enumerate(entity_streams):
                yield f"  {json.dumps(key)}: ["
                first = True
                query = session.query(model).order_by(model.id)
                for row in query.yield_per(batch_size):
                    # Separator is prefixed rather than suffixed so that an
                    # empty array emits "[]" with no dangling comma, and a
                    # non-empty one never ends with a trailing comma.
                    yield "" if first else ",\n"
                    yield "    " + json.dumps(serializer(row), ensure_ascii=False, indent=2).replace("\n", "\n    ")
                    first = False
                yield "\n  ]" + (",\n" if index < len(entity_streams) - 1 else "\n")

            yield "}\n"
        finally:
            # Runs on normal completion *and* on GeneratorExit when the client
            # disconnects mid-stream: roll back the streaming read and release
            # the connection so the pool is not drained by aborted exports.
            try:
                session.rollback()
            finally:
                session.close()
                connection.close()

    @staticmethod
    def export_to_file(filepath: str) -> None:
        """
        Export all data to a JSON file.

        Args:
            filepath: Path to the output JSON file.
        """
        data = DataManager.export_all()
        with open(filepath, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)

    @staticmethod
    def import_data(
        data: dict[str, Any],
        clear_existing: bool = False,
        default_owner_id: uuid.UUID | str | None = None,
    ) -> dict[str, int]:
        """
        Import data from a JSON structure.

        Args:
            data: Dictionary containing works, expressions, manifestations, and items.
            clear_existing: If True, clears all existing data before importing.
            default_owner_id: Existing user ID used only for Items whose imported
                owner is missing, invalid, or does not resolve to a user.

        Returns:
            Dictionary with counts of imported records.
        """
        try:
            # Resolve ownership before adding or deleting any catalog data. A
            # missing/unresolvable owner must never silently become an
            # arbitrary account, nor leave a partially imported catalog.
            imported_items = data.get("items", [])
            parsed_owners: list[uuid.UUID | None] = []
            candidate_ids: set[uuid.UUID] = set()
            for item_data in imported_items:
                raw_owner_id = item_data.get("owner_id")
                try:
                    owner_id = uuid.UUID(str(raw_owner_id)) if raw_owner_id is not None else None
                except (ValueError, TypeError, AttributeError):
                    owner_id = None
                parsed_owners.append(owner_id)
                if owner_id is not None:
                    candidate_ids.add(owner_id)

            existing_owner_ids: set[uuid.UUID] = set()
            # Keep bind parameter usage bounded for large backup files.
            candidate_list = list(candidate_ids)
            for start in range(0, len(candidate_list), 500):
                owner_batch = candidate_list[start : start + 500]
                existing_owner_ids.update(db.session.execute(select(User.id).where(User.id.in_(owner_batch))).scalars())

            resolved_owners = [owner_id if owner_id in existing_owner_ids else None for owner_id in parsed_owners]
            fallback_needed = any(owner_id is None for owner_id in resolved_owners)
            fallback_owner_id: uuid.UUID | None = None
            if fallback_needed:
                if default_owner_id is None:
                    raise ValueError("Imported Items require an existing default_owner_id when an owner is missing or unresolved.")
                try:
                    fallback_owner_id = uuid.UUID(str(default_owner_id))
                except (ValueError, TypeError, AttributeError) as exc:
                    raise ValueError("default_owner_id must be a valid UUID for an existing user.") from exc
                if db.session.get(User, fallback_owner_id) is None:
                    raise ValueError("default_owner_id does not identify an existing user.")

            if clear_existing:
                DataManager.clear_all_data(commit=False)

            # Track ID mappings (old_id -> new_id)
            work_id_map: dict[int, int] = {}
            expr_id_map: dict[int, int] = {}
            manif_id_map: dict[int, int] = {}

            def resolve(
                mapping: dict[int, int],
                raw_ref: Any,
                entity: str,
                collection: str,
                record_id: Any,
            ) -> int:
                """Map a payload's reference onto the row this import created.

                The previous code used ``mapping.get(raw, raw)``. That made a
                payload which omitted a referenced row fall back to the *raw
                id from the file*, and because ``work_id``/``expression_id``/
                ``manifestation_id`` are real foreign keys, an id that happened
                to match a pre-existing row attached the record to that
                unrelated row and the import committed -- silently corrupting the
                catalog rather than failing. When nothing matched, the violation
                only surfaced at commit, far from the payload entry at fault.

                A reference must be satisfied by the map, never by coincidence.

                @param mapping: Old-id to new-id map built so far.
                @param raw_ref: The reference value from the payload.
                @param entity: Entity name, for the error message.
                @param collection: Payload key the parent lives under.
                @param record_id: Identifier of the record being imported.
                @returns: The id of the row created earlier in this import.
                @raises ValueError: If the reference cannot be resolved.
                """
                if raw_ref is None:
                    raise ValueError(f"Cannot import {entity} {record_id}: it has no {entity}_id reference.")
                try:
                    resolved = mapping.get(raw_ref)
                except TypeError as exc:
                    raise ValueError(f"Cannot import {entity} {record_id}: {entity} reference {raw_ref!r} is not a valid id.") from exc
                if resolved is None:
                    raise ValueError(
                        f"Cannot import {entity} {record_id}: {entity} reference {raw_ref!r} does not match any "
                        f"record in the payload's '{collection}' list. Export and import a complete catalog "
                        f"rather than a fragment, or omit records whose parent is not included."
                    )
                return resolved

            counts = {"works": 0, "expressions": 0, "manifestations": 0, "items": 0}

            # Import works
            for index, work_data in enumerate(data.get("works", [])):
                old_id = work_data.get("id")
                title = work_data.get("title")
                if not isinstance(title, str) or not title.strip():
                    raise ValueError(f"Cannot import work at position {index}: 'title' is required and must be a non-empty string.")
                work = Work(title=title, meta=work_data.get("meta", {}))
                db.session.add(work)
                db.session.flush()
                if old_id is not None:
                    work_id_map[old_id] = work.id
                counts["works"] += 1

            # Import expressions
            for expr_data in data.get("expressions", []):
                old_id = expr_data.get("id")
                new_work_id = resolve(work_id_map, expr_data.get("work_id"), "work", "works", old_id)
                expr = Expression(
                    work_id=new_work_id,
                    content_type=expr_data.get("content_type"),
                    language=expr_data.get("language"),
                    meta=expr_data.get("meta", {}),
                )
                db.session.add(expr)
                db.session.flush()
                if old_id is not None:
                    expr_id_map[old_id] = expr.id
                counts["expressions"] += 1

            # Import manifestations
            for manif_data in data.get("manifestations", []):
                old_id = manif_data.get("id")
                new_expr_id = resolve(expr_id_map, manif_data.get("expression_id"), "expression", "expressions", old_id)
                pub_date = None
                if manif_data.get("publication_date"):
                    try:
                        pub_date = datetime.fromisoformat(manif_data["publication_date"]).date()
                    except (TypeError, ValueError) as exc:
                        raise ValueError(
                            f"Cannot import manifestation {old_id}: 'publication_date' must be an ISO-8601 date, "
                            f"got {manif_data['publication_date']!r}."
                        ) from exc
                manifestation_meta = dict(manif_data.get("meta") or {})
                cover_url = manif_data.get("cover_url")
                local_cover_url = cover_url if isinstance(cover_url, str) and cover_url.startswith("/static/covers/") else None
                if isinstance(cover_url, str) and cover_url and local_cover_url is None:
                    manifestation_meta.setdefault("cover_url", cover_url)
                manif = Manifestation(
                    expression_id=new_expr_id,
                    isbn13=manif_data.get("isbn13"),
                    upc=manif_data.get("upc"),
                    ean=manif_data.get("ean"),
                    publisher=manif_data.get("publisher"),
                    publication_date=pub_date,
                    cover_url=local_cover_url,
                    meta=manifestation_meta,
                )
                db.session.add(manif)
                db.session.flush()
                if old_id is not None:
                    manif_id_map[old_id] = manif.id
                counts["manifestations"] += 1

            # Import items
            for item_data, owner_id in zip(imported_items, resolved_owners, strict=True):
                new_manif_id = resolve(
                    manif_id_map,
                    item_data.get("manifestation_id"),
                    "manifestation",
                    "manifestations",
                    item_data.get("id"),
                )
                added_at = None
                if item_data.get("added_at"):
                    try:
                        added_at = datetime.fromisoformat(item_data["added_at"])
                    except (TypeError, ValueError) as exc:
                        raise ValueError(
                            f"Cannot import item {item_data.get('id')}: 'added_at' must be an ISO-8601 "
                            f"timestamp, got {item_data['added_at']!r}."
                        ) from exc
                status = item_data.get("status", "want_to_read")
                if status not in ITEM_STATUSES:
                    raise ValueError(
                        f"Cannot import item {item_data.get('id')}: 'status' {status!r} is not one of {sorted(ITEM_STATUSES)}."
                    )
                collection_status = item_data.get("collection_status", "available")
                if collection_status not in COLLECTION_STATUSES:
                    raise ValueError(
                        f"Cannot import item {item_data.get('id')}: 'collection_status' {collection_status!r} "
                        f"is not one of {sorted(COLLECTION_STATUSES)}."
                    )
                item = Item(
                    manifestation_id=new_manif_id,
                    owner_id=owner_id or fallback_owner_id,
                    status=status,
                    collection_status=collection_status,
                    condition=item_data.get("condition"),
                    added_at=added_at,
                    meta=item_data.get("meta", {}),
                )
                db.session.add(item)
                counts["items"] += 1

            db.session.commit()
            # A bulk import rewrites ownership in bulk; drop every cached facet
            # entry rather than trying to work out which users were affected.
            invalidate_facets_cache()
            return counts
        except Exception:
            db.session.rollback()
            raise

    @staticmethod
    def import_from_file(
        filepath: str,
        clear_existing: bool = False,
        default_owner_id: uuid.UUID | str | None = None,
    ) -> dict[str, int]:
        """
        Import data from a JSON file.

        Args:
            filepath: Path to the input JSON file.
            clear_existing: If True, clears all existing data before importing.
            default_owner_id: Existing user ID used only for Items with an unresolved owner.

        Returns:
            Dictionary with counts of imported records.
        """
        with open(filepath, encoding="utf-8") as f:
            data = json.load(f)
        return DataManager.import_data(data, clear_existing=clear_existing, default_owner_id=default_owner_id)

    @staticmethod
    def clear_all_data(commit: bool = True) -> None:
        """Clear all data from the database. Use with caution!"""
        from app.db.roadmap import ReadingRoadmap, RoadmapItem

        RoadmapItem.query.delete()
        ReadingRoadmap.query.delete()
        Item.query.delete()
        Manifestation.query.delete()
        Expression.query.delete()
        Work.query.delete()
        if commit:
            db.session.commit()
            # Every user's facet counts are now void.
            invalidate_facets_cache()

    @staticmethod
    def verify_column_meta_drift() -> dict[str, Any]:
        """
        Post-migration verification query health check.

        Compares relational column values against historical ``meta`` JSON keys.
        Returns a dict summarizing any non-zero drift counts.

        All drift computation is performed at the database level using
        ``func.count()`` with JSONB operators to prevent OOM exhaustion
        on large catalogs.
        """
        is_pg = db.engine.dialect.name == "postgresql"

        if is_pg:
            format_cond = [
                Manifestation.meta.has_key("format"),  # noqa: W601
                Manifestation.format != Manifestation.meta["format"].as_string(),
            ]
            label_cond = [
                Manifestation.meta.has_key("label"),  # noqa: W601
                Manifestation.label != Manifestation.meta["label"].as_string(),
            ]
            barcode_cond = [
                Manifestation.meta.has_key("barcode"),  # noqa: W601
                Manifestation.barcode != Manifestation.meta["barcode"].as_string(),
            ]
        else:
            fmt_ext = func.json_extract(Manifestation.meta, "$.format")
            format_cond = [fmt_ext.is_not(None), Manifestation.format != fmt_ext]
            lbl_ext = func.json_extract(Manifestation.meta, "$.label")
            label_cond = [lbl_ext.is_not(None), Manifestation.label != lbl_ext]
            bar_ext = func.json_extract(Manifestation.meta, "$.barcode")
            barcode_cond = [bar_ext.is_not(None), Manifestation.barcode != bar_ext]

        # Format Drift
        format_drift = (
            db.session.query(func.count(Manifestation.id))  # pylint: disable=not-callable
            .filter(
                Manifestation.meta.is_not(None),
                *format_cond,
            )
            .scalar()
            or 0
        )

        # Label Drift
        label_drift = (
            db.session.query(func.count(Manifestation.id))  # pylint: disable=not-callable
            .filter(
                Manifestation.meta.is_not(None),
                *label_cond,
            )
            .scalar()
            or 0
        )

        # Barcode Drift
        barcode_drift = (
            db.session.query(func.count(Manifestation.id))  # pylint: disable=not-callable
            .filter(
                Manifestation.meta.is_not(None),
                *barcode_cond,
            )
            .scalar()
            or 0
        )

        # Sort Title Drift
        sort_title_drift = (
            db.session.query(func.count(Work.id))  # pylint: disable=not-callable
            .filter(
                Work.title.is_not(None),
                Work.sort_title.is_(None),
            )
            .scalar()
            or 0
        )

        total_drift = format_drift + label_drift + barcode_drift + sort_title_drift

        return {
            "format_drift": format_drift,
            "label_drift": label_drift,
            "barcode_drift": barcode_drift,
            "sort_title_drift": sort_title_drift,
            "total_drift": total_drift,
        }

    @staticmethod
    def get_stats(
        owner_id: uuid.UUID | None = None,
        scope: str = "personal",
        *,
        viewer_id: uuid.UUID | None = None,
        include_private_global: bool = True,
    ) -> dict[str, int]:
        """
        Get database statistics.

        When ``owner_id`` is provided all counts — including the FRBR entity
        counts for works, expressions, and manifestations — are scoped to that
        user's collection by walking the join chain
        ``Item → Manifestation → Expression → Work`` with ``distinct()``.
        This ensures the response is fully user-scoped rather than mixing
        user-scoped item counts with global FRBR counts.

        When ``scope="friends"``, counts are aggregated across items owned by the
        user's accepted friends whose visibility is public or friends_only.

        When ``owner_id`` is ``None`` all counts reflect the full database
        (restricted to own + public items when ``include_private_global`` is False).

        Args:
            owner_id: Optional ID of the owner to filter their specific collection.
            scope: Data scope ('personal', 'friends', 'global').
            viewer_id: Optional caller ID for scoping non-admin global stats.
            include_private_global: Whether global scope includes other users' private items.

        Returns:
            Dictionary with counts for each FRBR entity type plus UI-friendly
            derived fields (``total_items``, ``lent_items``, ``to_read``) used
            by the React dashboard, and per-status counts keyed as
            ``items_<status>`` for every value in ``ITEM_STATUSES``.
        """
        friend_ids: list[uuid.UUID] = []
        if scope == "friends" and owner_id:
            from app.core.friend_service import get_friend_user_ids

            friend_ids = list(get_friend_user_ids(owner_id))
            if friend_ids:
                owner_filter = [
                    Item.owner_id.in_(friend_ids),
                    friend_item_filter(),
                ]
            else:
                owner_filter = [db.false()]
        elif scope == "household" and owner_id:
            from app.core.household_service import get_user_household_ids

            household_ids = get_user_household_ids(owner_id)
            owner_filter = [Item.household_id.in_(household_ids)] if household_ids else [db.false()]
        elif owner_id:
            owner_filter = [Item.owner_id == owner_id]
        elif not include_private_global:
            owner_filter = [or_(Item.owner_id == viewer_id, public_item_filter())] if viewer_id else [public_item_filter()]
        else:
            owner_filter = []
        status_rows = db.session.execute(
            select(Item.status, func.count(Item.id).label("cnt")).where(*owner_filter).group_by(Item.status)  # pylint: disable=not-callable
        ).all()
        collection_status_rows = db.session.execute(
            select(Item.collection_status, func.count(Item.id).label("cnt"))  # pylint: disable=not-callable
            .where(*owner_filter)
            .group_by(Item.collection_status)
        ).all()

        format_rows = db.session.execute(
            select(Expression.content_type, func.count(Item.id).label("cnt"))  # pylint: disable=not-callable
            .select_from(Item)
            .join(Manifestation, Item.manifestation_id == Manifestation.id)
            .join(Expression, Manifestation.expression_id == Expression.id)
            .where(*owner_filter)
            .group_by(Expression.content_type)
        ).all()

        borrowed_count = 0
        if owner_id:
            borrowed_count = (
                db.session.execute(
                    select(func.count(Item.id)).where(Item.lent_to_user_id == owner_id)  # pylint: disable=not-callable
                ).scalar()
                or 0
            )
        else:
            borrowed_count = (
                db.session.execute(
                    select(func.count(Item.id)).where(Item.lent_to_user_id.isnot(None), *owner_filter)  # pylint: disable=not-callable
                ).scalar()
                or 0
            )

        status_counts: dict[str, int] = dict.fromkeys(ITEM_STATUSES, 0)
        total = 0

        for status, cnt in status_rows:
            if status in status_counts:
                status_counts[status] += cnt
            total += cnt

        for c_status, cnt in collection_status_rows:
            if c_status in status_counts:
                status_counts[c_status] += cnt

        intent_count = 0
        if scope != "friends" and owner_id:
            intent_filter = [UserWorkIntent.user_id == owner_id, UserWorkIntent.status != "fulfilled"]
            intent_count = (
                db.session.execute(select(func.count(UserWorkIntent.id)).where(*intent_filter)).scalar()
                or 0  # pylint: disable=not-callable
            )
        status_counts["wish_list"] += intent_count

        if scope == "friends":
            if friend_ids:
                item_join = db.and_(
                    Item.manifestation_id == Manifestation.id,
                    Item.owner_id.in_(friend_ids),
                    db.or_(Item.is_hidden.is_(False), Item.visibility.in_(["public", "friends_only", "shared"])),
                )
                works_count = (
                    db.session.execute(
                        select(func.count(distinct(Work.id)))  # pylint: disable=not-callable
                        .select_from(Work)
                        .join(Expression, Expression.work_id == Work.id)
                        .join(Manifestation, Manifestation.expression_id == Expression.id)
                        .join(Item, item_join)
                    ).scalar()
                    or 0
                )
                expressions_count = (
                    db.session.execute(
                        select(func.count(distinct(Expression.id)))  # pylint: disable=not-callable
                        .select_from(Expression)
                        .join(Manifestation, Manifestation.expression_id == Expression.id)
                        .join(Item, item_join)
                    ).scalar()
                    or 0
                )
                manifestations_count = (
                    db.session.execute(
                        select(func.count(distinct(Manifestation.id)))  # pylint: disable=not-callable
                        .select_from(Manifestation)
                        .join(Item, item_join)
                    ).scalar()
                    or 0
                )
            else:
                works_count = 0
                expressions_count = 0
                manifestations_count = 0
        elif owner_id:
            works_count = (
                db.session.execute(
                    select(func.count(distinct(Work.id)))  # pylint: disable=not-callable
                    .select_from(Work)
                    .outerjoin(Expression, Expression.work_id == Work.id)
                    .outerjoin(Manifestation, Manifestation.expression_id == Expression.id)
                    .outerjoin(Item, db.and_(Item.manifestation_id == Manifestation.id, Item.owner_id == owner_id))
                    .outerjoin(UserWorkIntent, db.and_(UserWorkIntent.work_id == Work.id, UserWorkIntent.user_id == owner_id))
                    .where(db.or_(Item.id.isnot(None), UserWorkIntent.id.isnot(None)))
                ).scalar()
                or 0
            )

            expressions_count = (
                db.session.execute(
                    select(func.count(distinct(Expression.id)))  # pylint: disable=not-callable
                    .select_from(Expression)
                    .join(Work, Expression.work_id == Work.id)
                    .outerjoin(Manifestation, Manifestation.expression_id == Expression.id)
                    .outerjoin(Item, db.and_(Item.manifestation_id == Manifestation.id, Item.owner_id == owner_id))
                    .outerjoin(UserWorkIntent, db.and_(UserWorkIntent.work_id == Work.id, UserWorkIntent.user_id == owner_id))
                    .where(db.or_(Item.id.isnot(None), UserWorkIntent.id.isnot(None)))
                ).scalar()
                or 0
            )

            manifestations_count = (
                db.session.execute(
                    select(func.count(distinct(Manifestation.id)))  # pylint: disable=not-callable
                    .select_from(Manifestation)
                    .join(Expression, Manifestation.expression_id == Expression.id)
                    .join(Work, Expression.work_id == Work.id)
                    .outerjoin(Item, db.and_(Item.manifestation_id == Manifestation.id, Item.owner_id == owner_id))
                    .outerjoin(UserWorkIntent, db.and_(UserWorkIntent.work_id == Work.id, UserWorkIntent.user_id == owner_id))
                    .where(db.or_(Item.id.isnot(None), UserWorkIntent.id.isnot(None)))
                ).scalar()
                or 0
            )
        else:
            works_count = Work.query.count()
            expressions_count = Expression.query.count()
            manifestations_count = Manifestation.query.count()

        return {
            # FRBR entity counts (user-scoped when owner_id is set)
            "works": works_count,
            "expressions": expressions_count,
            "manifestations": manifestations_count,
            "items": total,
            # UI-friendly aliases expected by the React dashboard
            "total_items": total,
            "lent_items": status_counts["lent"],
            "borrowed_items": borrowed_count,
            "items_borrowed": borrowed_count,
            "to_read": status_counts["wish_list"],
            # Per-status counts (items_available, items_lent, …)
            **{f"items_{s}": count for s, count in status_counts.items()},
            # Per-format counts
            **{f"format_{f}": count for f, count in format_rows},
        }

    @staticmethod
    def _build_owned_ids_subq(owner_id: uuid.UUID, target_entity: str = "items"):
        """Return a set-based subquery of entity ids owned by ``owner_id``.

        Replaces the per-facet correlated ``EXISTS`` subqueries that previously
        walked ``Item -> Manifestation -> Expression -> Work`` once per facet
        group.  Computing the owned-id set once and reusing it as a plain
        ``IN`` predicate lets the planner evaluate it a single time, instead of
        re-executing the correlated join for every facet dimension.

        Parameters
        ----------
        owner_id:
            The owning user.
        target_entity:
            FRBR level to return ids for: ``"items"``, ``"manifestations"``,
            ``"expressions"`` or ``"works"``.

        Returns:
            A ``SELECT`` statement yielding distinct owned entity ids.
        """
        if target_entity == "items":
            return select(Item.id).where(Item.owner_id == owner_id)

        if target_entity == "manifestations":
            return (
                select(distinct(Manifestation.id))
                .select_from(Manifestation)
                .join(Item, Item.manifestation_id == Manifestation.id)
                .where(Item.owner_id == owner_id)
            )

        if target_entity == "expressions":
            return (
                select(distinct(Expression.id))
                .select_from(Expression)
                .join(Manifestation, Manifestation.expression_id == Expression.id)
                .join(Item, Item.manifestation_id == Manifestation.id)
                .where(Item.owner_id == owner_id)
            )

        # "works"
        return (
            select(distinct(Work.id))
            .select_from(Work)
            .join(Expression, Expression.work_id == Work.id)
            .join(Manifestation, Manifestation.expression_id == Expression.id)
            .join(Item, Item.manifestation_id == Manifestation.id)
            .where(Item.owner_id == owner_id)
        )

    @staticmethod
    # pylint: disable=too-many-arguments,too-many-positional-arguments,too-many-locals
    def _build_item_ids_subq(
        owner_id: uuid.UUID | None = None,
        category: list[str] | None = None,
        fmt: list[str] | None = None,
        tags: list[str] | None = None,
        collections: list[str] | None = None,
        genres: list[str] | None = None,
        publishers: list[str] | None = None,
        statuses: list[str] | None = None,
        borrowed_only: bool = False,
        missing_cover: bool = False,
        missing_id: bool = False,
        target_entity: str = "items",
        ownership: list[str] | None = None,
        lod_authority: str | None = None,
        lod_status: str | None = None,
        has_map: bool = False,
        scope: str = "own",
        friend_ids: list[uuid.UUID] | None = None,
        household_ids: list[int] | None = None,
        expression_kind: list[str] | None = None,
        locations: list[str] | None = None,
    ):
        """Build a subquery of entity IDs matching the given filters.

        The ``target_entity`` parameter controls which FRBR-level entity IDs
        are returned in the subquery: ``"items"``, ``"manifestations"``,
        ``"expressions"``, or ``"works"``.  For non-Item targets the query
        starts from the target entity and joins down through the FRBR
        hierarchy to apply lower-level filters (statuses, tags, etc.).

        Each filter group can be independently enabled or disabled via its
        parameter, allowing callers to exclude a particular facet group's
        own filters when computing that group's counts for multi-select
        faceted navigation.

        User-specific filters (tags, collections, statuses) are only applied
        when an owner_id is provided (authenticated user).
        """
        # Map target entity to class and ID column
        _target_map = {
            "items": (Item, Item.id),
            "manifestations": (Manifestation, Manifestation.id),
            "expressions": (Expression, Expression.id),
            "works": (Work, Work.id),
        }
        target_cls, target_id_col = _target_map.get(target_entity, (Item, Item.id))

        _has_user_filters = (
            scope not in ("friends", "household")
            and owner_id is not None
            and (tags is not None or collections is not None or statuses is not None or locations is not None or borrowed_only)
        )

        _needs_item_join = _has_user_filters or (missing_cover is True) or (missing_id is True) or (scope in ("friends", "household"))

        # Build base query starting from the target entity and joining down
        if target_entity == "works":
            base_query = (
                select(distinct(target_id_col).label("id"))
                .select_from(target_cls)
                .join(Expression, Expression.work_id == Work.id)
                .join(Manifestation, Manifestation.expression_id == Expression.id)
            )
            # Item join: LEFT if no item-level filters, otherwise INNER
            if _needs_item_join:
                base_query = base_query.join(Item, Item.manifestation_id == Manifestation.id)
            else:
                base_query = base_query.outerjoin(Item, Item.manifestation_id == Manifestation.id)
        elif target_entity == "expressions":
            base_query = (
                select(distinct(target_id_col).label("id"))
                .select_from(target_cls)
                .join(Work, Expression.work_id == Work.id)
                .join(Manifestation, Manifestation.expression_id == Expression.id)
            )
            if _needs_item_join:
                base_query = base_query.join(Item, Item.manifestation_id == Manifestation.id)
            else:
                base_query = base_query.outerjoin(Item, Item.manifestation_id == Manifestation.id)
        elif target_entity == "manifestations":
            base_query = (
                select(distinct(target_id_col).label("id"))
                .select_from(target_cls)
                .join(Expression, Manifestation.expression_id == Expression.id)
                .join(Work, Expression.work_id == Work.id)
            )
            if _needs_item_join:
                base_query = base_query.join(Item, Item.manifestation_id == Manifestation.id)
            else:
                base_query = base_query.outerjoin(Item, Item.manifestation_id == Manifestation.id)
        else:  # "items"
            base_query = (
                select(distinct(target_id_col).label("id"))
                .select_from(target_cls)
                .join(Manifestation, Item.manifestation_id == Manifestation.id)
                .join(Expression, Manifestation.expression_id == Expression.id)
                .join(Work, Expression.work_id == Work.id)
            )

        _apply_owner_filter = (
            scope not in ("friends", "household") and owner_id is not None and (target_entity == "items" or _has_user_filters)
        )

        if scope == "friends":
            if friend_ids:
                base_query = base_query.where(
                    Item.owner_id.in_(friend_ids),
                    or_(
                        Item.is_hidden.is_(False),
                        Item.visibility.in_(["public", "friends_only", "shared"]),
                    ),
                    Item.visibility != "private",
                )
            else:
                base_query = base_query.where(db.false())
        elif scope == "household":
            if household_ids:
                base_query = base_query.where(Item.household_id.in_(household_ids))
            else:
                base_query = base_query.where(db.false())
        elif _apply_owner_filter:
            base_query = base_query.where(Item.owner_id == owner_id)

        if borrowed_only and owner_id:
            base_query = base_query.where(Item.lent_to_user_id == owner_id)

        if category:
            from app.api.filters import CatalogFilterBuilder

            base_query = base_query.where(CatalogFilterBuilder.build_category_clause(category))
        if expression_kind:
            from app.api.filters import CatalogFilterBuilder

            base_query = base_query.where(CatalogFilterBuilder.build_expression_kind_clause(expression_kind))
        if fmt:
            from app.core.format_normalizer import expand_format_filter, filter_includes_null_format

            fmt_list = [fmt] if isinstance(fmt, str) else list(fmt)
            expanded_fmt = [str(f).strip().lower() for f in (expand_format_filter(fmt_list) or fmt_list) if str(f).strip()]
            resolved_fmt = func.lower(
                func.coalesce(Manifestation.format, Manifestation.format_type, Manifestation.meta["format"].as_string())
            )
            if filter_includes_null_format(fmt_list):
                base_query = base_query.where(
                    or_(
                        resolved_fmt.in_(expanded_fmt),
                        and_(
                            Manifestation.format.is_(None),
                            Manifestation.format_type.is_(None),
                            Manifestation.meta["format"].as_string().is_(None),
                        ),
                    )
                )
            else:
                base_query = base_query.where(resolved_fmt.in_(expanded_fmt))
        if missing_cover:
            base_query = base_query.where(
                or_(
                    Manifestation.cover_url.is_(None),
                    Manifestation.cover_url == "",
                )
            )
        if missing_id:
            base_query = base_query.where(
                or_(
                    Manifestation.isbn13.is_(None),
                    Manifestation.isbn13 == "",
                )
            )

        # User-specific filters: only applied when owner_id is present
        if tags and owner_id:
            base_query = base_query.join(ItemTag, Item.id == ItemTag.item_id).join(Tag, ItemTag.tag_id == Tag.id)
            tag_conds = [Tag.name.ilike(t.strip()) for t in tags]
            base_query = base_query.where(or_(*tag_conds))

        if collections and owner_id:
            base_query = base_query.join(UserCollectionItem, Item.id == UserCollectionItem.item_id).join(
                UserCollection, UserCollectionItem.collection_id == UserCollection.id
            )
            coll_conds = [UserCollection.name.ilike(c.strip()) for c in collections]
            base_query = base_query.where(or_(*coll_conds))
            base_query = base_query.where(UserCollection.owner_id == owner_id)

        if genres:
            from app.api.filters import apply_genre_filter as _apply_genre_filter

            # Apply genre filter directly on the base query using its Work join
            base_query = _apply_genre_filter(base_query, genres)

        if publishers:
            pub_conds = []
            for p in publishers:
                p_term = f"%{p.strip()}%"
                pub_conds.append(
                    or_(
                        Manifestation.publisher.ilike(p_term),
                        db.case((Expression.content_type == "music", Manifestation.label), else_=None).ilike(p_term),
                        Manifestation.meta["Publisher"].as_string().ilike(p_term),
                        Manifestation.meta["publisher"].as_string().ilike(p_term),
                        db.and_(Expression.content_type == "music", Manifestation.meta["label"].as_string().ilike(p_term)),
                    )
                )
            base_query = base_query.where(or_(*pub_conds))

        if statuses and owner_id:
            status_conds = [Item.status.in_(statuses), Item.collection_status.in_(statuses)]
            base_query = base_query.where(or_(*status_conds))

        if ownership and owner_id and target_entity in ("works", "expressions", "manifestations"):
            # Set-based rather than correlated: the owned-id set is derived
            # once per facet request instead of re-walking the FRBR chain for
            # every facet dimension.  ``in_()`` against a subquery stays a
            # single semi-join in the generated SQL.
            owned_ids = DataManager._build_owned_ids_subq(owner_id, target_entity)
            ownership_conds: list[Any] = []
            if "owned" in ownership:
                ownership_conds.append(target_id_col.in_(owned_ids))
            if "not_owned" in ownership:
                ownership_conds.append(~target_id_col.in_(owned_ids))
            if ownership_conds:
                base_query = base_query.where(or_(*ownership_conds))

        if lod_authority:
            manif_auth_subq = select(SemanticLink.entity_id).where(
                SemanticLink.entity_type == "manifestation",
                func.lower(SemanticLink.authority) == lod_authority.lower(),
                SemanticLink.status == "accepted",
            )
            work_auth_subq = select(SemanticLink.entity_id).where(
                SemanticLink.entity_type == "work",
                func.lower(SemanticLink.authority) == lod_authority.lower(),
                SemanticLink.status == "accepted",
            )
            base_query = base_query.where(
                or_(
                    Manifestation.id.in_(manif_auth_subq),
                    Work.id.in_(work_auth_subq),
                )
            )

        if lod_status == "linked":
            manif_subq = select(SemanticLink.entity_id).where(
                SemanticLink.entity_type == "manifestation",
                SemanticLink.status == "accepted",
            )
            work_subq = select(SemanticLink.entity_id).where(
                SemanticLink.entity_type == "work",
                SemanticLink.status == "accepted",
            )
            base_query = base_query.where(
                or_(
                    Manifestation.id.in_(manif_subq),
                    Work.id.in_(work_subq),
                )
            )
        elif lod_status == "unlinked":
            manif_subq = select(SemanticLink.entity_id).where(
                SemanticLink.entity_type == "manifestation",
                SemanticLink.status == "accepted",
            )
            work_subq = select(SemanticLink.entity_id).where(
                SemanticLink.entity_type == "work",
                SemanticLink.status == "accepted",
            )
            base_query = base_query.where(
                and_(
                    ~Manifestation.id.in_(manif_subq),
                    ~Work.id.in_(work_subq),
                )
            )

        if has_map:
            has_map_cond = or_(
                Manifestation.meta["has_map"].as_string().in_(["true", "1"]),
                Manifestation.meta["format"].as_string().in_(["cartographic_map", "atlas"]),
                Manifestation.format_type.in_(["cartographic_map", "atlas"]),
                Manifestation.format.in_(["cartographic_map", "atlas"]),
                and_(
                    Manifestation.meta["map_attachments"].isnot(None),
                    Manifestation.meta["map_attachments"].as_string() != "[]",
                    Manifestation.meta["map_attachments"].as_string() != "null",
                    Manifestation.meta["map_attachments"].as_string() != "",
                ),
            )
            if target_entity == "items":
                has_map_cond = or_(
                    has_map_cond,
                    Item.meta["map_insert_present"].as_string().in_(["true", "1"]),
                )
            base_query = base_query.where(has_map_cond)

        if locations and owner_id and scope != "friends":
            clean_locs = [str(loc).strip() for loc in locations if str(loc).strip()]
            if clean_locs:
                if scope == "household":
                    base_query = base_query.where(Item.physical_location.in_(clean_locs))
                else:
                    base_query = base_query.where(Item.owner_id == owner_id, Item.physical_location.in_(clean_locs))

        return base_query.subquery()

    @staticmethod
    # pylint: disable=too-many-arguments,too-many-positional-arguments,too-many-locals
    def get_faceted_stats(
        owner_id: uuid.UUID | None = None,
        category: list[str] | None = None,
        expression_kind: list[str] | None = None,
        fmt: list[str] | None = None,
        tags: list[str] | None = None,
        collections: list[str] | None = None,
        genres: list[str] | None = None,
        publishers: list[str] | None = None,
        statuses: list[str] | None = None,
        borrowed_only: bool = False,
        missing_cover: bool = False,
        missing_id: bool = False,
        view: str = "items",
        ownership: list[str] | None = None,
        lod_authority: str | None = None,
        lod_status: str | None = None,
        has_map: bool = False,
        locations: list[str] | None = None,
        scope: str = "own",
        friend_ids: list[uuid.UUID] | None = None,
        household_ids: list[int] | None = None,
    ) -> dict[str, Any]:
        """Return cross-filtered per-facet counts for sidebar faceted navigation.

        The ``view`` parameter controls which FRBR-level entity is counted:
        ``"items"``, ``"manifestations"``, ``"expressions"``, or ``"works"``.
        When no filters are passed, returns global/unfiltered counts at the
        requested level.

        Each facet group's counts are computed excluding that group's own
        filters so that selecting a value within a group (e.g. a genre) does
        not zero out counts for other values in the same group.  All other
        groups' filters are still applied to provide cross-facet narrowing.

        Returns a dict with keys:
          category_counts, format_counts, status_counts,
          collection_counts, tag_counts, genre_counts, publisher_counts

        Results are cached in Redis (or the configured cache backend) under a
        normalized, user-scoped key.  Ownership-scoped requests benefit most,
        since their facet calculation issues the largest number of correlated
        subqueries.
        """
        if scope == "friends":
            if friend_ids is None and owner_id:
                from app.core.friend_service import get_friend_user_ids

                friend_ids = list(get_friend_user_ids(owner_id))
            elif friend_ids is None:
                friend_ids = []
        elif scope == "household":
            if household_ids is None and owner_id:
                from app.core.household_service import get_user_household_ids

                household_ids = get_user_household_ids(owner_id)
            elif household_ids is None:
                household_ids = []

        cache_params = {
            "borrowed_only": borrowed_only,
            "category": category,
            "collections": collections,
            "fmt": fmt,
            "genres": genres,
            "lod_authority": lod_authority,
            "lod_status": lod_status,
            "missing_cover": missing_cover,
            "missing_id": missing_id,
            "ownership": ownership,
            "publishers": publishers,
            "statuses": statuses,
            "tags": tags,
            "view": view,
        }
        if expression_kind:
            cache_params["expression_kind"] = expression_kind
        if has_map:
            cache_params["has_map"] = True
        if locations:
            cache_params["locations"] = sorted(locations)
        if scope != "own":
            cache_params["scope"] = scope
        if scope == "friends":
            cache_params["friend_ids"] = sorted(str(fid) for fid in (friend_ids or []))
        elif scope == "household":
            cache_params["household_ids"] = sorted(int(hid) for hid in (household_ids or []))
        cache_key = normalize_facet_cache_key(cache_params, owner_id)

        from app.core.cache import cache

        cached = cache.get(cache_key)
        if cached is not None:
            return cached

        stats = DataManager._compute_faceted_stats(
            owner_id=owner_id,
            category=category,
            expression_kind=expression_kind,
            fmt=fmt,
            tags=tags,
            collections=collections,
            genres=genres,
            publishers=publishers,
            statuses=statuses,
            borrowed_only=borrowed_only,
            missing_cover=missing_cover,
            missing_id=missing_id,
            view=view,
            ownership=ownership,
            lod_authority=lod_authority,
            lod_status=lod_status,
            has_map=has_map,
            locations=locations,
            scope=scope,
            friend_ids=friend_ids,
            household_ids=household_ids,
        )
        cache.set(cache_key, stats, timeout=FACETS_CACHE_TTL_SECONDS)
        return stats

    @staticmethod
    # pylint: disable=too-many-arguments,too-many-positional-arguments,too-many-locals
    def _compute_faceted_stats(  # noqa: PLR0913
        owner_id: uuid.UUID | None = None,
        category: list[str] | None = None,
        expression_kind: list[str] | None = None,
        fmt: list[str] | None = None,
        tags: list[str] | None = None,
        collections: list[str] | None = None,
        genres: list[str] | None = None,
        publishers: list[str] | None = None,
        statuses: list[str] | None = None,
        borrowed_only: bool = False,
        missing_cover: bool = False,
        missing_id: bool = False,
        view: str = "items",
        ownership: list[str] | None = None,
        lod_authority: str | None = None,
        lod_status: str | None = None,
        has_map: bool = False,
        locations: list[str] | None = None,
        scope: str = "own",
        friend_ids: list[uuid.UUID] | None = None,
        household_ids: list[int] | None = None,
    ) -> dict[str, Any]:
        """Uncached implementation behind :meth:`get_faceted_stats`."""
        sa_distinct = distinct
        from sqlalchemy import text

        # Map view to target entity class, ID column, and canonical join path
        _view_config = {
            "works": {
                "cls": Work,
                "from_clause": Work,
                "joins": [
                    (Expression, Expression.work_id == Work.id),
                    (Manifestation, Manifestation.expression_id == Expression.id),
                    (Item, Item.manifestation_id == Manifestation.id),
                ],
                "target_col": Work.id,
                "target_clause": Work.id,
                "subq_col": Work.id,
            },
            "expressions": {
                "cls": Expression,
                "from_clause": Expression,
                "joins": [
                    (Work, Expression.work_id == Work.id),
                    (Manifestation, Manifestation.expression_id == Expression.id),
                    (Item, Item.manifestation_id == Manifestation.id),
                ],
                "target_col": Expression.id,
                "target_clause": Expression.id,
                "subq_col": Expression.id,
            },
            "manifestations": {
                "cls": Manifestation,
                "from_clause": Manifestation,
                "joins": [
                    (Expression, Manifestation.expression_id == Expression.id),
                    (Work, Expression.work_id == Work.id),
                    (Item, Item.manifestation_id == Manifestation.id),
                ],
                "target_col": Manifestation.id,
                "target_clause": Manifestation.id,
                "subq_col": Manifestation.id,
            },
            "items": {
                "cls": Item,
                "from_clause": Item,
                "joins": [
                    (Manifestation, Item.manifestation_id == Manifestation.id),
                    (Expression, Manifestation.expression_id == Expression.id),
                    (Work, Expression.work_id == Work.id),
                ],
                "target_col": Item.id,
                "target_clause": Item.id,
                "subq_col": Item.id,
            },
        }
        cfg = _view_config.get(view, _view_config["items"])
        target_entity = view if view in ("items", "manifestations", "works", "expressions") else "items"

        def _subq(
            exclude_category: bool = False,
            exclude_expression_kind: bool = False,
            exclude_fmt: bool = False,
            exclude_tags: bool = False,
            exclude_collections: bool = False,
            exclude_genres: bool = False,
            exclude_publishers: bool = False,
            exclude_statuses: bool = False,
            exclude_lod: bool = False,
            exclude_locations: bool = False,
        ):
            """Build entity-id subquery with the specified facet groups excluded."""
            # For user-specific facets when unauthenticated, no subquery filtering is possible
            _tags = None if (exclude_tags or not owner_id) else tags
            _collections = None if (exclude_collections or not owner_id) else collections
            _statuses = None if (exclude_statuses or not owner_id) else statuses
            _locations = None if (exclude_locations or not owner_id) else locations
            return DataManager._build_item_ids_subq(
                owner_id=owner_id,
                category=None if exclude_category else category,
                expression_kind=None if exclude_expression_kind else expression_kind,
                fmt=None if exclude_fmt else fmt,
                tags=_tags,
                collections=_collections,
                genres=None if exclude_genres else genres,
                publishers=None if exclude_publishers else publishers,
                statuses=_statuses,
                borrowed_only=borrowed_only,
                missing_cover=missing_cover,
                missing_id=missing_id,
                target_entity=target_entity,
                ownership=ownership,
                lod_authority=None if exclude_lod else lod_authority,
                lod_status=None if exclude_lod else lod_status,
                has_map=has_map,
                scope=scope,
                friend_ids=friend_ids,
                household_ids=household_ids,
                locations=_locations,
            )

        cat_subq = _subq(exclude_category=True)
        kind_subq = _subq(exclude_expression_kind=True)
        fmt_subq = _subq(exclude_fmt=True)
        tag_subq = _subq(exclude_tags=True)
        coll_subq = _subq(exclude_collections=True)
        genre_subq = _subq(exclude_genres=True)
        pub_subq = _subq(exclude_publishers=True)
        status_subq = _subq(exclude_statuses=True)
        lod_subq = _subq(exclude_lod=True)
        loc_subq = _subq(exclude_locations=True)

        # ── Join to Expression (needed for category counts) ───────────
        def _join_to_expression(q):
            if target_entity == "works":
                return q.join(Expression, Expression.work_id == Work.id)
            if target_entity == "expressions":
                return q  # Expression is already the from_clause
            if target_entity == "manifestations":
                return q.join(Expression, Manifestation.expression_id == Expression.id)
            return q.join(Manifestation, Item.manifestation_id == Manifestation.id).join(
                Expression, Manifestation.expression_id == Expression.id
            )

        # ── Join to Manifestation (needed for format/publisher counts) ─
        def _join_to_manifestation(q):
            if target_entity == "works":
                return q.join(Expression, Expression.work_id == Work.id).join(Manifestation, Manifestation.expression_id == Expression.id)
            if target_entity == "expressions":
                return q.join(Manifestation, Manifestation.expression_id == Expression.id)
            if target_entity == "manifestations":
                return q  # Manifestation already the from_clause
            return q.join(Manifestation, Item.manifestation_id == Manifestation.id)

        # ── Join to Work (needed for genre counts) ────────────────────
        def _join_to_work(q):
            if target_entity == "works":
                return q  # Work is already the from_clause
            if target_entity == "expressions":
                return q.join(Work, Expression.work_id == Work.id)
            if target_entity == "manifestations":
                return q.join(Expression, Manifestation.expression_id == Expression.id).join(Work, Expression.work_id == Work.id)
            return (
                q.join(Manifestation, Item.manifestation_id == Manifestation.id)
                .join(Expression, Manifestation.expression_id == Expression.id)
                .join(Work, Expression.work_id == Work.id)
            )

        # ── Full join chain (target → Item, for status/collection/tag) ─
        def _join_full_chain(q):
            if target_entity == "works":
                res = (
                    q.join(Expression, Expression.work_id == Work.id)
                    .join(Manifestation, Manifestation.expression_id == Expression.id)
                    .join(Item, Item.manifestation_id == Manifestation.id)
                )
            elif target_entity == "expressions":
                res = q.join(Manifestation, Manifestation.expression_id == Expression.id).join(
                    Item, Item.manifestation_id == Manifestation.id
                )
            elif target_entity == "manifestations":
                res = q.join(Item, Item.manifestation_id == Manifestation.id)
            else:
                res = q.join(Manifestation, Item.manifestation_id == Manifestation.id)
            if scope == "friends":
                if friend_ids:
                    res = res.where(
                        Item.owner_id.in_(friend_ids),
                        or_(
                            Item.is_hidden.is_(False),
                            Item.visibility.in_(["public", "friends_only", "shared"]),
                        ),
                        Item.visibility != "private",
                    )
                else:
                    res = res.where(db.false())
            elif scope == "household":
                if household_ids:
                    res = res.where(Item.household_id.in_(household_ids))
                else:
                    res = res.where(db.false())
            elif owner_id:
                res = res.where(Item.owner_id == owner_id)
            return res

        # ── LOD join path (target → Manifestation & Work) ─────────────
        def _join_for_lod(q):
            if target_entity == "works":
                return q.outerjoin(Expression, Expression.work_id == Work.id).outerjoin(
                    Manifestation, Manifestation.expression_id == Expression.id
                )
            if target_entity == "expressions":
                return q.outerjoin(Work, Expression.work_id == Work.id).outerjoin(
                    Manifestation, Manifestation.expression_id == Expression.id
                )
            if target_entity == "manifestations":
                return q.outerjoin(Expression, Manifestation.expression_id == Expression.id).outerjoin(Work, Expression.work_id == Work.id)
            return (
                q.outerjoin(Manifestation, Item.manifestation_id == Manifestation.id)
                .outerjoin(Expression, Manifestation.expression_id == Expression.id)
                .outerjoin(Work, Expression.work_id == Work.id)
            )

        subq_filter_col = cfg["subq_col"]

        # ── Category counts (grouped by Expression.content_type) ──────────
        cat_query = (
            select(Expression.content_type, func.count(sa_distinct(cfg["target_clause"])).label("cnt"))  # pylint: disable=not-callable
            .select_from(cfg["from_clause"])
            .where(subq_filter_col.in_(select(cat_subq.c.id)))
            .group_by(Expression.content_type)
        )
        cat_query = _join_to_expression(cat_query)
        cat_rows = db.session.execute(cat_query).all()
        category_counts: dict[str, int] = {}
        for ct, cnt in cat_rows:
            if ct:
                category_counts[ct] = cnt

        # Credit multi-carrier formats (e.g., cd_dvd_combo -> music + movie) in secondary categories
        from app.core.taxonomy import MIXED_MEDIA_FORMAT_CATEGORIES

        if MIXED_MEDIA_FORMAT_CATEGORIES:
            mixed_fmt_expr = func.lower(
                func.coalesce(Manifestation.format, Manifestation.format_type, Manifestation.meta["format"].as_string())
            )
            mixed_q = (
                select(sa_distinct(cfg["target_clause"]), Expression.content_type, mixed_fmt_expr)
                .select_from(cfg["from_clause"])
                .where(
                    subq_filter_col.in_(select(cat_subq.c.id)),
                    mixed_fmt_expr.in_(list(MIXED_MEDIA_FORMAT_CATEGORIES.keys())),
                )
            )
            if target_entity == "works":
                mixed_q = mixed_q.join(Expression, Expression.work_id == Work.id).join(
                    Manifestation, Manifestation.expression_id == Expression.id
                )
            elif target_entity == "expressions":
                mixed_q = mixed_q.join(Manifestation, Manifestation.expression_id == Expression.id)
            elif target_entity == "manifestations":
                mixed_q = mixed_q.join(Expression, Manifestation.expression_id == Expression.id)
            else:
                mixed_q = mixed_q.join(Manifestation, Item.manifestation_id == Manifestation.id).join(
                    Expression, Manifestation.expression_id == Expression.id
                )
            primary_work_cats: dict[int, set[str]] = {}
            if target_entity == "works":
                for w_id, w_ct in db.session.execute(
                    select(Expression.work_id, func.lower(Expression.content_type)).where(
                        Expression.work_id.in_(select(cat_subq.c.id)),
                        Expression.content_type.isnot(None),
                    )
                ).all():
                    if w_ct:
                        primary_work_cats.setdefault(w_id, set()).add(str(w_ct))
            seen_secondary: dict[str, set[Any]] = {}
            for entity_id_val, ct_val, m_fmt in db.session.execute(mixed_q).all():
                for sec_cat in MIXED_MEDIA_FORMAT_CATEGORIES.get(m_fmt, ()):
                    if sec_cat != ct_val and sec_cat not in primary_work_cats.get(entity_id_val, ()):
                        seen_secondary.setdefault(sec_cat, set()).add(entity_id_val)
            for sec_cat, sec_ids in seen_secondary.items():
                category_counts[sec_cat] = category_counts.get(sec_cat, 0) + len(sec_ids)

        # ── Expression kind counts (live_performance vs studio) ───────────
        kind_expr = func.coalesce(Expression.kind, "studio")
        kind_query = (
            select(kind_expr.label("kind"), func.count(sa_distinct(cfg["target_clause"])).label("cnt"))  # pylint: disable=not-callable
            .select_from(cfg["from_clause"])
            .where(subq_filter_col.in_(select(kind_subq.c.id)))
            .group_by(kind_expr)
        )
        kind_query = _join_to_expression(kind_query)
        kind_rows = db.session.execute(kind_query).all()
        expression_kind_counts: dict[str, int] = {str(k): cnt for k, cnt in kind_rows if k}

        # ── Format counts (grouped by Manifestation.meta->'format') ───────
        fmt_query = _build_format_facet_query(cfg["target_clause"], cfg["from_clause"], subq_filter_col, fmt_subq.c.id)
        fmt_query = _join_to_manifestation(fmt_query)
        fmt_rows = db.session.execute(fmt_query).all()
        format_counts: dict[str, int] = {}
        for f_val, cnt in fmt_rows:
            if f_val:
                format_counts[f_val] = cnt

        # Normalize format counts: non-canonical raw values are resolved to
        # canonical MediaFormat identifiers and their counts are merged.
        from app.core.format_normalizer import normalize_format_counts

        format_counts = normalize_format_counts(format_counts)

        # ── Status counts (grouped by Item.status + collection_status) ────
        db_statuses = dict.fromkeys(ITEM_STATUSES, 0)
        if owner_id or scope == "friends":
            status_query = (
                select(Item.status, func.count(sa_distinct(cfg["target_clause"])).label("cnt"))  # pylint: disable=not-callable
                .select_from(cfg["from_clause"])
                .where(subq_filter_col.in_(select(status_subq.c.id)))
                .group_by(Item.status)
            )
            status_query = _join_full_chain(status_query)
            status_rows = db.session.execute(status_query).all()
            for s, cnt in status_rows:
                if s in db_statuses:
                    db_statuses[s] += cnt

            coll_status_query = _build_collection_status_facet_query(
                cfg["target_clause"],
                cfg["from_clause"],
                subq_filter_col,
                status_subq.c.id,
            )
            coll_status_query = _join_full_chain(coll_status_query)
            coll_status_rows = db.session.execute(coll_status_query).all()
            for cs, cnt in coll_status_rows:
                if cs in db_statuses:
                    db_statuses[cs] += cnt

        borrowed_count = 0
        if owner_id and scope != "friends":
            borrowed_query = (
                select(func.count(sa_distinct(cfg["target_clause"])))  # pylint: disable=not-callable
                .select_from(cfg["from_clause"])
                .where(Item.lent_to_user_id == owner_id)
                .where(subq_filter_col.in_(select(status_subq.c.id)))
            )
            borrowed_query = _join_full_chain(borrowed_query)
            borrowed_count = db.session.execute(borrowed_query).scalar() or 0

        # ── Collection counts ─────────────────────────────────────────────
        collection_counts: dict[str, int] = {}
        if owner_id and scope != "friends":
            coll_query = (
                select(UserCollection.name, func.count(sa_distinct(cfg["target_clause"])).label("cnt"))  # pylint: disable=not-callable
                .select_from(cfg["from_clause"])
                .where(subq_filter_col.in_(select(coll_subq.c.id)))
                .group_by(UserCollection.name)
            )
            coll_query = _join_full_chain(coll_query)
            coll_query = coll_query.join(UserCollectionItem, Item.id == UserCollectionItem.item_id).join(
                UserCollection, UserCollectionItem.collection_id == UserCollection.id
            )
            coll_rows = db.session.execute(coll_query).all()
            collection_counts = {c: cnt for c, cnt in coll_rows if c}

        # ── Tag counts ────────────────────────────────────────────────────
        tag_counts: dict[str, int] = {}
        if owner_id and scope != "friends":
            tag_query = (
                select(Tag.name, func.count(sa_distinct(cfg["target_clause"])).label("cnt"))  # pylint: disable=not-callable
                .select_from(cfg["from_clause"])
                .where(subq_filter_col.in_(select(tag_subq.c.id)))
                .group_by(Tag.name)
            )
            tag_query = _join_full_chain(tag_query)
            tag_query = tag_query.join(ItemTag, Item.id == ItemTag.item_id).join(Tag, ItemTag.tag_id == Tag.id)
            tag_rows = db.session.execute(tag_query).all()
            tag_counts = {t: cnt for t, cnt in tag_rows if t}

        # ── Physical location counts (owner or household scoped) ──────────
        location_counts: dict[str, int] = {}
        if owner_id and scope != "friends":
            loc_scope_cond = (
                [Item.household_id.in_(household_ids)]
                if (scope == "household" and household_ids)
                else ([db.false()] if scope == "household" else [Item.owner_id == owner_id])
            )
            loc_query = (
                select(Item.physical_location, func.count(sa_distinct(cfg["target_clause"])).label("cnt"))  # pylint: disable=not-callable
                .select_from(cfg["from_clause"])
                .where(
                    *loc_scope_cond,
                    Item.physical_location.isnot(None),
                    Item.physical_location != "",
                    subq_filter_col.in_(select(loc_subq.c.id)),
                )
                .group_by(Item.physical_location)
            )
            loc_query = _join_full_chain(loc_query)
            loc_rows = db.session.execute(loc_query).all()
            location_counts = {loc: cnt for loc, cnt in loc_rows if loc}

        # ── Genre counts ──────────────────────────────────────────────────
        genre_counts: dict[str, int] = {}
        _is_pg = db.engine.dialect.name == "postgresql"

        if _is_pg:
            genre_query = (
                select(
                    func.jsonb_array_elements_text(text("works.meta::jsonb->'genres'")).label("genre"),
                    func.count(sa_distinct(cfg["target_clause"])).label("cnt"),  # pylint: disable=not-callable
                )
                .select_from(cfg["from_clause"])
                .where(
                    subq_filter_col.in_(select(genre_subq.c.id)),
                    Work.meta.isnot(None),
                    text("jsonb_typeof(works.meta::jsonb->'genres') = 'array'"),
                )
                .group_by(text("genre"))
                .order_by(func.count(sa_distinct(cfg["target_clause"])).desc())  # pylint: disable=not-callable
            )
            genre_query = _join_to_work(genre_query)
            genre_rows = db.session.execute(genre_query).all()
            genre_counts = {g.strip(): cnt for g, cnt in genre_rows if g and g.strip()}
        else:
            # SQLite fallback: in-memory Counter aggregation.
            from collections import Counter

            # Get target entity IDs from the subquery
            target_ids_result = db.session.execute(select(genre_subq.c.id)).all()
            target_ids = [r[0] for r in target_ids_result]

            if target_ids:
                if target_entity == "works":
                    w_ids = target_ids
                else:
                    w_ids_query = db.session.execute(
                        select(Work.id)
                        .join(Expression, Expression.work_id == Work.id)
                        .join(Manifestation, Manifestation.expression_id == Expression.id)
                        .join(Item, Item.manifestation_id == Manifestation.id)
                        .where(subq_filter_col.in_(target_ids))
                        .distinct()
                    ).all()
                    w_ids = [r[0] for r in w_ids_query]
                if w_ids:
                    works_meta = db.session.execute(select(Work.meta).where(Work.id.in_(w_ids))).all()
                    genre_counter: Counter[str] = Counter()
                    for (meta,) in works_meta:
                        if meta:
                            raw = meta.get("genres") or meta.get("genre")
                            if isinstance(raw, list):
                                for g_val in raw:
                                    if isinstance(g_val, str) and g_val.strip():
                                        genre_counter[g_val.strip()] += 1
                            elif isinstance(raw, str) and raw.strip():
                                genre_counter[raw.strip()] += 1
                    genre_counts = dict(genre_counter.most_common())

        # ── Publisher counts ──────────────────────────────────────────────
        coalesced_pub = func.coalesce(  # pylint: disable=assignment-from-no-return
            Manifestation.publisher,
            db.case((Expression.content_type == "music", Manifestation.label), else_=None),
            Manifestation.meta["Publisher"].as_string(),
            Manifestation.meta["publisher"].as_string(),
            db.case((Expression.content_type == "music", Manifestation.meta["label"].as_string()), else_=None),
        )
        pub_query = (
            select(
                coalesced_pub.label("publisher"),
                func.count(sa_distinct(cfg["target_clause"])).label("cnt"),  # pylint: disable=not-callable
            )
            .select_from(cfg["from_clause"])
            .where(
                subq_filter_col.in_(select(pub_subq.c.id)),
                coalesced_pub.isnot(None),
                coalesced_pub != "",
            )
            .group_by(coalesced_pub)
        )

        def _join_to_expr_and_man(q):
            if target_entity == "works":
                return q.join(Expression, Expression.work_id == Work.id).join(Manifestation, Manifestation.expression_id == Expression.id)
            if target_entity == "expressions":
                return q.join(Manifestation, Manifestation.expression_id == Expression.id)
            if target_entity == "manifestations":
                return q.join(Expression, Manifestation.expression_id == Expression.id)
            return q.join(Manifestation, Item.manifestation_id == Manifestation.id).join(
                Expression, Manifestation.expression_id == Expression.id
            )

        pub_query = _join_to_expr_and_man(pub_query)
        pub_rows = db.session.execute(pub_query).all()
        publisher_counts: dict[str, int] = {p.strip(): cnt for p, cnt in pub_rows if p and p.strip()}

        # ── LOD counts ────────────────────────────────────────────────────
        lod_counts: dict[str, int] = {}
        total_lod_q = (
            select(func.count(sa_distinct(cfg["target_clause"])))  # pylint: disable=not-callable
            .select_from(cfg["from_clause"])
            .where(subq_filter_col.in_(select(lod_subq.c.id)))
        )
        total_lod_count = db.session.execute(total_lod_q).scalar() or 0

        all_manif_links = select(SemanticLink.entity_id).where(
            SemanticLink.entity_type == "manifestation",
            SemanticLink.status == "accepted",
        )
        all_work_links = select(SemanticLink.entity_id).where(
            SemanticLink.entity_type == "work",
            SemanticLink.status == "accepted",
        )

        linked_lod_q = (
            select(func.count(sa_distinct(cfg["target_clause"])))  # pylint: disable=not-callable
            .select_from(cfg["from_clause"])
            .where(
                subq_filter_col.in_(select(lod_subq.c.id)),
                or_(
                    Manifestation.id.in_(all_manif_links),
                    Work.id.in_(all_work_links),
                ),
            )
        )
        linked_lod_q = _join_for_lod(linked_lod_q)
        linked_lod_count = db.session.execute(linked_lod_q).scalar() or 0
        lod_counts["linked"] = linked_lod_count
        lod_counts["unlinked"] = max(0, total_lod_count - linked_lod_count)

        for auth in ["dbpedia", "geonames", "wordnet"]:
            auth_manif_links = select(SemanticLink.entity_id).where(
                SemanticLink.entity_type == "manifestation",
                func.lower(SemanticLink.authority) == auth,
                SemanticLink.status == "accepted",
            )
            auth_work_links = select(SemanticLink.entity_id).where(
                SemanticLink.entity_type == "work",
                func.lower(SemanticLink.authority) == auth,
                SemanticLink.status == "accepted",
            )
            auth_lod_q = (
                select(func.count(sa_distinct(cfg["target_clause"])))  # pylint: disable=not-callable
                .select_from(cfg["from_clause"])
                .where(
                    subq_filter_col.in_(select(lod_subq.c.id)),
                    or_(
                        Manifestation.id.in_(auth_manif_links),
                        Work.id.in_(auth_work_links),
                    ),
                )
            )
            auth_lod_q = _join_for_lod(auth_lod_q)
            lod_counts[auth] = db.session.execute(auth_lod_q).scalar() or 0

        # ── Append Virtual Intents to counts (when view == 'items' and own personal library) ──
        if owner_id and view == "items" and scope == "own":
            intents = (
                db.session.execute(
                    select(UserWorkIntent)
                    .options(selectinload(UserWorkIntent.work).selectinload(Work.expressions).selectinload(Expression.manifestations))
                    .where(UserWorkIntent.user_id == owner_id, UserWorkIntent.status != "fulfilled")
                )
                .scalars()
                .all()
            )

            # Prefetch SemanticLinks for works and manifestations of user intents
            intent_work_links: dict[Any, set[str]] = {}
            intent_manif_links: dict[Any, set[str]] = {}
            if intents:
                all_w_ids = [it.work_id for it in intents if it.work_id]
                all_m_ids = [man.id for it in intents if it.work for expr in it.work.expressions for man in expr.manifestations if man.id]
                sem_clauses = []
                if all_w_ids:
                    sem_clauses.append(and_(SemanticLink.entity_type == "work", SemanticLink.entity_id.in_(all_w_ids)))
                if all_m_ids:
                    sem_clauses.append(and_(SemanticLink.entity_type == "manifestation", SemanticLink.entity_id.in_(all_m_ids)))
                if sem_clauses:
                    sem_rows = db.session.execute(
                        select(SemanticLink.entity_type, SemanticLink.entity_id, SemanticLink.authority).where(
                            or_(*sem_clauses),
                            SemanticLink.status == "accepted",
                        )
                    ).all()
                    for ent_type, ent_id, auth in sem_rows:
                        auth_lower = auth.lower() if auth else ""
                        if ent_type == "work":
                            intent_work_links.setdefault(ent_id, set()).add(auth_lower)
                        elif ent_type == "manifestation":
                            intent_manif_links.setdefault(ent_id, set()).add(auth_lower)

            def match_filter(f_list, item_vals):
                if not f_list:
                    return True
                if not item_vals:
                    return False
                f_list_lower = [f.strip().lower() for f in f_list]
                return any(any(f in v.lower() for f in f_list_lower) for v in item_vals if v)

            _INTENT_STATUSES = {"want_to_read", "want_to_listen", "want_to_watch", "want_to_play"}

            for intent in intents:
                work = intent.work
                if not work:
                    continue
                intent_cats = set()
                intent_formats = set()
                intent_pubs = set()
                for expr in work.expressions:
                    if expr.content_type:
                        intent_cats.add(expr.content_type)
                    for man in expr.manifestations:
                        if man.publisher:
                            intent_pubs.add(man.publisher)
                        if expr.content_type == "music" and man.label:
                            intent_pubs.add(man.label)
                        if man.meta:
                            for key in ["Publisher", "publisher", "label"]:
                                if key == "label" and expr.content_type != "music":
                                    continue
                                val = man.meta.get(key)
                                if isinstance(val, list):
                                    intent_pubs.update(v for v in val if isinstance(v, str))
                                elif isinstance(val, str):
                                    intent_pubs.add(val)
                        fmt_val = man.format or man.format_type or (man.meta.get("format") if man.meta else None)
                        if fmt_val:
                            intent_formats.add(fmt_val)

                intent_genres: set[str] = set()
                if work.meta:
                    raw_g = work.meta.get("genres") or work.meta.get("genre")
                    if isinstance(raw_g, list):
                        intent_genres.update(g.strip() for g in raw_g if isinstance(g, str) and g.strip())
                    elif isinstance(raw_g, str) and raw_g.strip():
                        intent_genres.add(raw_g.strip())

                intent_status_match = False
                if not statuses:
                    intent_status_match = True
                else:
                    req_intents = [s for s in statuses if s in _INTENT_STATUSES]
                    if req_intents:
                        intent_status_match = intent.status in req_intents
                    elif "wish_list" in statuses:
                        intent_status_match = True

                # LOD match condition
                intent_auths: set[str] = set(intent_work_links.get(work.id, set()))
                for expr in work.expressions:
                    for man in expr.manifestations:
                        intent_auths.update(intent_manif_links.get(man.id, set()))

                lod_match = True
                if lod_authority:
                    lod_match = lod_authority.lower() in intent_auths
                elif lod_status == "linked":
                    lod_match = len(intent_auths) > 0
                elif lod_status == "unlinked":
                    lod_match = len(intent_auths) == 0

                # Cross-filter conditions
                cat_match = match_filter(category, intent_cats)
                fmt_match = match_filter(fmt, intent_formats)
                pub_match = match_filter(publishers, intent_pubs)
                genre_match = match_filter(genres, intent_genres)

                # category counts
                if fmt_match and pub_match and genre_match and intent_status_match and lod_match:
                    for c in intent_cats:
                        category_counts[c] = category_counts.get(c, 0) + 1

                # status counts
                if cat_match and fmt_match and pub_match and genre_match and lod_match:
                    if intent.status in db_statuses:
                        db_statuses[intent.status] += 1
                    if "wish_list" in db_statuses:
                        db_statuses["wish_list"] += 1

                # genre counts
                if cat_match and fmt_match and pub_match and intent_status_match and lod_match:
                    for g in intent_genres:
                        genre_counts[g] = genre_counts.get(g, 0) + 1

                # format counts
                if cat_match and pub_match and genre_match and intent_status_match and lod_match:
                    for f in intent_formats:
                        format_counts[f] = format_counts.get(f, 0) + 1

                # publisher counts
                if cat_match and fmt_match and genre_match and intent_status_match and lod_match:
                    for p in intent_pubs:
                        publisher_counts[p] = publisher_counts.get(p, 0) + 1

                # lod counts (cross-filtered against other active facets)
                if cat_match and fmt_match and pub_match and genre_match and intent_status_match:
                    if intent_auths:
                        lod_counts["linked"] = lod_counts.get("linked", 0) + 1
                        for a in intent_auths:
                            if a in lod_counts:
                                lod_counts[a] = lod_counts.get(a, 0) + 1
                    else:
                        lod_counts["unlinked"] = lod_counts.get("unlinked", 0) + 1

        return {
            "category_counts": category_counts,
            "expression_kind_counts": expression_kind_counts,
            "format_counts": format_counts,
            "status_counts": db_statuses,
            "collection_counts": collection_counts,
            "tag_counts": tag_counts,
            "location_counts": location_counts,
            "genre_counts": genre_counts,
            "publisher_counts": publisher_counts,
            "lod_counts": lod_counts,
            "borrowed_count": borrowed_count,
        }


def get_velocity_stats(owner_id: Any = None) -> list[dict[str, Any]]:
    """Returns monthly item acquisition count for the last 12 months for a given user or globally."""
    owner_val: Any = None
    if owner_id is not None:
        if isinstance(owner_id, str):
            try:
                owner_val = uuid.UUID(owner_id)
            except ValueError:
                owner_val = owner_id
        else:
            owner_val = owner_id

    now = datetime.now(UTC)
    months = []
    for i in range(11, -1, -1):
        year = now.year
        month = now.month - i
        while month <= 0:
            month += 12
            year -= 1
        months.append(f"{year:04d}-{month:02d}")

    cutoff_date = datetime(int(months[0].split("-")[0]), int(months[0].split("-")[1]), 1, tzinfo=UTC)

    bind = db.session.get_bind()
    dialect_name = bind.dialect.name if bind else "sqlite"
    if dialect_name == "sqlite":
        month_expr = func.strftime("%Y-%m", Item.added_at)
    else:
        month_expr = func.to_char(func.date_trunc("month", Item.added_at), "YYYY-MM")

    where_clauses = [Item.added_at >= cutoff_date]
    if owner_val is not None:
        where_clauses.append(Item.owner_id == owner_val)

    stmt = (
        select(month_expr.label("month"), func.count(Item.id).label("count"))  # pylint: disable=not-callable
        .where(*where_clauses)
        .group_by(month_expr)
    )

    results = db.session.execute(stmt).all()
    count_map = {r.month: r.count for r in results if r.month}

    return [{"month": m, "count": count_map.get(m, 0)} for m in months]


def get_distribution_stats(owner_id: Any = None) -> dict[str, list[dict[str, Any]]]:
    """Returns collection items breakdown by content_type and physical format for a given user or globally."""
    owner_val: Any = None
    if owner_id is not None:
        if isinstance(owner_id, str):
            try:
                owner_val = uuid.UUID(owner_id)
            except ValueError:
                owner_val = owner_id
        else:
            owner_val = owner_id

    type_where = [Item.owner_id == owner_val] if owner_val is not None else []
    # 1. By type (Expression.content_type)
    stmt_type = (
        select(Expression.content_type.label("type"), func.count(Item.id).label("count"))  # pylint: disable=not-callable
        .select_from(Item)
        .join(Manifestation, Item.manifestation_id == Manifestation.id)
        .join(Expression, Manifestation.expression_id == Expression.id)
        .where(*type_where)
        .group_by(Expression.content_type)
    )
    type_results = db.session.execute(stmt_type).all()
    by_type = [{"type": r.type or "unknown", "count": r.count} for r in type_results]

    # 2. By format (promoted format/format_type with Manifestation.meta['format'] fallback)
    format_expr = func.coalesce(Manifestation.format, Manifestation.format_type, Manifestation.meta["format"].as_string())
    stmt_format = (
        select(format_expr.label("format"), func.count(Item.id).label("count"))  # pylint: disable=not-callable
        .select_from(Item)
        .join(Manifestation, Item.manifestation_id == Manifestation.id)
        .where(*type_where)
        .group_by(format_expr)
    )
    format_results = db.session.execute(stmt_format).all()
    by_format = [{"format": r.format or "book", "count": r.count} for r in format_results]

    return {
        "by_type": by_type,
        "by_format": by_format,
    }
