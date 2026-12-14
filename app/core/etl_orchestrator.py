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
"""Pluggable, time-boxed nightly ETL orchestrator and built-in plugins (C176)."""

from __future__ import annotations

import logging
import threading
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol, runtime_checkable

from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError

from app.core.cache import cache
from app.core.cover_recheck_service import CoverRecheckETLPlugin
from app.core.duplicate_service import DuplicatesAutoMergeETLPlugin
from app.db import db
from app.db.auth import User
from app.db.core import (
    CATEGORY_PROGRESS_STATUSES,
    ETLPluginRun,
    Expression,
    Item,
    ItemStatusLog,
    Manifestation,
    OfflineScanStub,
    SemanticLink,
    UserWorkIntent,
)
from app.db.settings import InstanceSettings

logger = logging.getLogger(__name__)

ETL_NIGHTLY_LOCK_KEY = "etl:nightly_lock"
DEFAULT_BUDGET_MINUTES = 30
MIN_BUDGET_MINUTES = 1
MAX_BUDGET_MINUTES = 240
DEFAULT_COOLDOWN_DAYS = 7
MAX_OFFLINE_STUB_ATTEMPTS = 5
_BATCH_SIZE = 50
_ITEM_ETL_ERRORS = (
    SQLAlchemyError,
    ValueError,
    RuntimeError,
    OSError,
    LookupError,
    ConnectionError,
    TypeError,
    AttributeError,
    PermissionError,
    KeyError,
)

_local_etl_lock = threading.Lock()


@dataclass
class ETLPluginResult:
    """Summary counters and status returned by an ETL plugin execution."""

    processed: int = 0
    updated: int = 0
    failed: int = 0
    skipped: int = 0
    timed_out: bool = False
    summary: dict[str, Any] = field(default_factory=dict)
    error: str | None = None


@dataclass
class ETLRunContext:
    """Execution context and monotonic deadline passed to each ETL plugin."""

    trigger: str = "nightly"
    budget_seconds: float = 1800.0
    started_monotonic: float = field(default_factory=time.monotonic)
    deadline_monotonic: float | None = None
    dry_run: bool = False
    force: bool = False
    cooldown_days: int = DEFAULT_COOLDOWN_DAYS

    def __post_init__(self) -> None:
        if self.deadline_monotonic is None:
            self.deadline_monotonic = self.started_monotonic + max(0.0, self.budget_seconds)

    def remaining_seconds(self) -> float:
        """Return remaining seconds before the plugin budget expires."""
        assert self.deadline_monotonic is not None
        return max(0.0, self.deadline_monotonic - time.monotonic())

    def is_expired(self) -> bool:
        """Return True once monotonic wall time reaches the plugin deadline."""
        assert self.deadline_monotonic is not None
        return time.monotonic() >= self.deadline_monotonic


@runtime_checkable
class ETLPlugin(Protocol):
    """Protocol implemented by all pluggable nightly ETL jobs."""

    name: str
    description: str
    default_budget_minutes: int

    def run(self, budget_seconds: float, context: ETLRunContext) -> ETLPluginResult:
        """Execute bounded maintenance work within ``budget_seconds``."""


class ETLPluginRegistry:
    """Central registry of pluggable ETL maintenance jobs."""

    def __init__(self) -> None:
        self._plugins: dict[str, ETLPlugin] = {}

    def register(self, plugin: ETLPlugin) -> None:
        """Register or replace an ETL plugin by its unique ``name``."""
        self._plugins[plugin.name] = plugin

    def unregister(self, name: str) -> None:
        """Remove a registered ETL plugin by name if present."""
        self._plugins.pop(name, None)

    def get(self, name: str) -> ETLPlugin | None:
        """Look up a registered plugin by name."""
        return self._plugins.get(name)

    def list_plugins(self) -> list[ETLPlugin]:
        """Return all registered plugins in registration order."""
        return list(self._plugins.values())

    def names(self) -> list[str]:
        """Return registered plugin names in registration order."""
        return list(self._plugins.keys())


def _setting_prefix(name: str) -> str:
    return f"ETL_PLUGIN_{name.upper()}"


def _parse_bool(raw: Any, default: bool = True) -> bool:
    if raw is None:
        return default
    if isinstance(raw, bool):
        return raw
    return str(raw).strip().lower() in {"1", "true", "yes", "on"}


def _parse_int(raw: Any, default: int) -> int:
    if raw is None:
        return default
    try:
        return int(raw)
    except (TypeError, ValueError):
        return default


def get_plugin_config(name: str) -> dict[str, Any]:
    """Return effective InstanceSettings configuration for a registered ETL plugin."""
    plugin = etl_registry.get(name)
    default_budget = plugin.default_budget_minutes if plugin else DEFAULT_BUDGET_MINUTES
    prefix = _setting_prefix(name)
    enabled = _parse_bool(InstanceSettings.get_value(f"{prefix}_ENABLED", True), default=True)
    budget_minutes = _parse_int(InstanceSettings.get_value(f"{prefix}_BUDGET_MINUTES", default_budget), default_budget)
    budget_minutes = max(MIN_BUDGET_MINUTES, min(MAX_BUDGET_MINUTES, budget_minutes))
    cooldown_days = _parse_int(
        InstanceSettings.get_value(f"{prefix}_COOLDOWN_DAYS", DEFAULT_COOLDOWN_DAYS),
        DEFAULT_COOLDOWN_DAYS,
    )
    cooldown_days = max(0, min(365, cooldown_days))
    return {
        "name": name,
        "description": plugin.description if plugin else "",
        "enabled": enabled,
        "budget_minutes": budget_minutes,
        "cooldown_days": cooldown_days,
    }


def update_plugin_config(
    name: str,
    *,
    enabled: bool | None = None,
    budget_minutes: int | None = None,
    cooldown_days: int | None = None,
) -> dict[str, Any]:
    """Validate and persist ETL plugin configuration in InstanceSettings."""
    if etl_registry.get(name) is None:
        raise KeyError(f"Unknown ETL plugin: {name}")

    prefix = _setting_prefix(name)
    if budget_minutes is not None:
        if isinstance(budget_minutes, bool) or not isinstance(budget_minutes, int):
            raise ValueError("budget_minutes must be an integer")
        if budget_minutes < MIN_BUDGET_MINUTES or budget_minutes > MAX_BUDGET_MINUTES:
            raise ValueError(f"budget_minutes must be between {MIN_BUDGET_MINUTES} and {MAX_BUDGET_MINUTES}")
        InstanceSettings.set_value(f"{prefix}_BUDGET_MINUTES", budget_minutes)

    if cooldown_days is not None:
        if isinstance(cooldown_days, bool) or not isinstance(cooldown_days, int):
            raise ValueError("cooldown_days must be an integer")
        if cooldown_days < 0 or cooldown_days > 365:
            raise ValueError("cooldown_days must be between 0 and 365")
        InstanceSettings.set_value(f"{prefix}_COOLDOWN_DAYS", cooldown_days)

    if enabled is not None:
        if not isinstance(enabled, bool):
            raise ValueError("enabled must be a boolean")
        InstanceSettings.set_value(f"{prefix}_ENABLED", enabled)

    return get_plugin_config(name)


def _get_redis_client() -> Any:
    try:
        backend = getattr(cache, "cache", None)
        return getattr(backend, "_write_client", None) or getattr(backend, "_client", None)
    except (AttributeError, RuntimeError):
        return None


_RELEASE_LOCK_LUA = "if redis.call('get', KEYS[1]) == ARGV[1] then return redis.call('del', KEYS[1]) else return 0 end"


@contextmanager
def acquire_nightly_lock(ttl_seconds: int = 7200):
    """Non-blocking distributed lock preventing overlapping nightly ETL runs."""
    client = _get_redis_client()
    token = str(uuid.uuid4())
    if client and hasattr(client, "set") and hasattr(client, "delete"):
        acquired = bool(client.set(ETL_NIGHTLY_LOCK_KEY, token, nx=True, ex=max(60, ttl_seconds)))
        if not acquired:
            yield False
            return
        try:
            yield True
        finally:
            try:
                if hasattr(client, "eval"):
                    client.eval(_RELEASE_LOCK_LUA, 1, ETL_NIGHTLY_LOCK_KEY, token)
                else:
                    current = client.get(ETL_NIGHTLY_LOCK_KEY)
                    if isinstance(current, bytes):
                        current = current.decode("utf-8", errors="ignore")
                    if current == token:
                        client.delete(ETL_NIGHTLY_LOCK_KEY)
            except _ITEM_ETL_ERRORS as exc:
                logger.warning("Failed to release Redis ETL lock: %s", exc)
        return

    acquired = _local_etl_lock.acquire(blocking=False)
    if not acquired:
        yield False
        return
    try:
        yield True
    finally:
        _local_etl_lock.release()


def _resolve_stub_barcode(barcode: str, format_hint: str | None) -> Manifestation:
    """Resolve a bare barcode using local lookup first, then external ingest providers."""
    from app.core.barcode_resolver import find_manifestation_locally, ingest_by_hint
    from app.core.ingest import IngestService
    from app.core.metadata_lake_service import MetadataLakeService
    from app.core.taxonomy import FORMAT_ALIAS_TO_CATEGORY
    from app.utils.discogs import fetch_discogs_by_id

    existing = find_manifestation_locally(barcode)
    if existing is not None:
        return existing

    category_hint = FORMAT_ALIAS_TO_CATEGORY.get(format_hint) if format_hint else None
    manifestation: Manifestation | None = None

    if barcode.isdigit() and len(barcode) <= 8 and (category_hint == "music" or format_hint is None):
        meta = fetch_discogs_by_id(barcode)
        if meta:
            manifestation = IngestService.ingest_from_meta(meta)

    if manifestation is None:
        manifestation = ingest_by_hint(barcode, category_hint, format_hint)

    if manifestation.raw_payload and isinstance(manifestation.raw_payload, (dict, list)):
        MetadataLakeService.record_snapshot(
            source=str((manifestation.meta or {}).get("source") or format_hint or "etl_stub"),
            external_id=barcode,
            payload=manifestation.raw_payload,
            identifier_norm=barcode,
            manifestation_id=manifestation.id,
            work_id=manifestation.expression.work_id if manifestation.expression else None,
            commit=False,
        )

    return manifestation


def _create_stub_ownership(stub: OfflineScanStub, manifestation: Manifestation) -> int | None:
    """Create Item or UserWorkIntent for a resolved offline stub respecting user defaults."""
    from app.core.config_service import is_federation_head_mode

    if stub.policy in ("catalog", "catalog_only"):
        return None

    user = db.session.get(User, stub.user_id)
    default_vis = getattr(user, "default_item_visibility", None) or "private"
    content_type = manifestation.expression.content_type if manifestation.expression else "text"
    statuses = CATEGORY_PROGRESS_STATUSES.get(content_type, ("want_to_read",))

    if stub.policy == "wishlist":
        if manifestation.expression and manifestation.expression.work_id:
            existing_intent = (
                db.session.execute(
                    select(UserWorkIntent).where(
                        UserWorkIntent.user_id == stub.user_id,
                        UserWorkIntent.work_id == manifestation.expression.work_id,
                    )
                )
                .scalars()
                .first()
            )
            if existing_intent is None:
                want_status = next((s for s in statuses if s.startswith("want_to_")), statuses[0])
                intent = UserWorkIntent(
                    user_id=stub.user_id,
                    work_id=manifestation.expression.work_id,
                    expression_id=manifestation.expression_id,
                    manifestation_id=manifestation.id,
                    status=want_status,
                )
                db.session.add(intent)
        return None

    if is_federation_head_mode():
        raise PermissionError("FEDERATION_HEAD_MODE blocks physical Item creation")

    item = Item(
        owner_id=stub.user_id,
        manifestation_id=manifestation.id,
        local_barcode=stub.barcode,
        collection_status="available",
        status=statuses[0],
        visibility=default_vis,
    )
    db.session.add(item)
    db.session.flush()

    db.session.add(
        ItemStatusLog(
            item_id=item.id,
            user_id=stub.user_id,
            old_status=None,
            new_status="available",
        )
    )
    return int(item.id)


def _refresh_manifestation_metadata(manif: Manifestation) -> bool:
    """Refresh a manifestation's metadata via external lookup and record a C160 snapshot."""
    from app.core.barcode_resolver import ingest_by_hint
    from app.core.ingest import IngestService
    from app.core.metadata_lake_service import MetadataLakeService

    identifier = manif.isbn13 or manif.ean or manif.upc or manif.barcode
    updated = False
    if identifier:
        ident_str = str(identifier).strip()
        if manif.isbn13 or (len(ident_str) in (10, 13) and ident_str.isdigit() and ident_str.startswith(("978", "979"))):
            refreshed = IngestService.ingest_from_isbn(ident_str)
        else:
            category_hint = manif.expression.content_type if manif.expression else None
            refreshed = ingest_by_hint(ident_str, category_hint, manif.format_type)
        if refreshed is not None and refreshed.raw_payload and isinstance(refreshed.raw_payload, (dict, list)):
            MetadataLakeService.record_snapshot(
                source=str((refreshed.meta or {}).get("source") or "etl_metadata"),
                external_id=ident_str,
                payload=refreshed.raw_payload,
                identifier_norm=ident_str,
                manifestation_id=manif.id,
                work_id=manif.expression.work_id if manif.expression else None,
                commit=False,
            )
            updated = True

    meta = dict(manif.meta or {})
    meta["metadata_recheck_at"] = datetime.now(UTC).isoformat()
    if meta.get("metadata_status") == "failed" and updated:
        meta["metadata_status"] = "resolved"
    manif.meta = meta
    return updated


class MetadataETLPlugin:
    """Priority-ordered metadata enrichment plugin (offline stubs -> failed -> round-robin)."""

    name = "metadata"
    description = "Enrich offline barcode stubs, retry failed metadata, and refresh stale records."
    default_budget_minutes = DEFAULT_BUDGET_MINUTES

    def _process_offline_stubs(self, context: ETLRunContext, result: ETLPluginResult) -> None:
        last_id = 0
        while not context.is_expired():
            stubs = (
                db.session.execute(
                    select(OfflineScanStub)
                    .where(
                        OfflineScanStub.status == "pending_enrichment",
                        OfflineScanStub.id > last_id,
                    )
                    .order_by(OfflineScanStub.id.asc())
                    .limit(_BATCH_SIZE)
                )
                .scalars()
                .all()
            )
            if not stubs:
                break
            for stub in stubs:
                last_id = stub.id
                if context.is_expired():
                    result.timed_out = True
                    return
                result.processed += 1
                if context.dry_run:
                    result.skipped += 1
                    continue
                try:
                    manifestation = _resolve_stub_barcode(stub.barcode, stub.format_hint)
                    item_id = _create_stub_ownership(stub, manifestation)
                    stub.status = "resolved"
                    stub.resolved_manifestation_id = manifestation.id
                    stub.resolved_item_id = item_id
                    stub.resolved_at = datetime.now(UTC)
                    stub.last_error = None
                    db.session.commit()
                    result.updated += 1
                except _ITEM_ETL_ERRORS as exc:
                    db.session.rollback()
                    stub.attempts += 1
                    stub.last_error = str(exc)[:1000]
                    if stub.attempts >= MAX_OFFLINE_STUB_ATTEMPTS:
                        stub.status = "failed_permanent"
                    db.session.commit()
                    result.failed += 1

    def _process_failed_manifestations(self, context: ETLRunContext, result: ETLPluginResult) -> None:
        last_id = 0
        while not context.is_expired():
            rows = (
                db.session.execute(
                    select(Manifestation).where(Manifestation.id > last_id).order_by(Manifestation.id.asc()).limit(_BATCH_SIZE)
                )
                .scalars()
                .all()
            )
            if not rows:
                break
            for manif in rows:
                last_id = manif.id
                if context.is_expired():
                    result.timed_out = True
                    return
                meta = manif.meta or {}
                if meta.get("metadata_status") != "failed":
                    continue
                result.processed += 1
                if context.dry_run:
                    result.skipped += 1
                    continue
                try:
                    if _refresh_manifestation_metadata(manif):
                        result.updated += 1
                    else:
                        result.skipped += 1
                    db.session.commit()
                except _ITEM_ETL_ERRORS as exc:
                    db.session.rollback()
                    logger.warning("Failed metadata refresh for manifestation %s: %s", manif.id, exc)
                    result.failed += 1

    def _process_round_robin_staleness(self, context: ETLRunContext, result: ETLPluginResult) -> None:
        cutoff = datetime.now(UTC) - timedelta(days=context.cooldown_days)
        last_id = 0
        candidates: list[tuple[datetime, int]] = []

        while not context.is_expired():
            rows = db.session.execute(
                select(Manifestation.id, Manifestation.meta)
                .where(Manifestation.id > last_id)
                .order_by(Manifestation.id.asc())
                .limit(_BATCH_SIZE)
            ).all()
            if not rows:
                break
            for mid, meta in rows:
                last_id = mid
                meta = meta or {}
                raw_ts = meta.get("metadata_recheck_at")
                if raw_ts and not context.force:
                    try:
                        parsed = datetime.fromisoformat(str(raw_ts).replace("Z", "+00:00"))
                        if parsed.tzinfo is None:
                            parsed = parsed.replace(tzinfo=UTC)
                        if parsed > cutoff:
                            continue
                        candidates.append((parsed, mid))
                        continue
                    except ValueError:
                        pass
                candidates.append((datetime.min.replace(tzinfo=UTC), mid))

        candidates.sort(key=lambda pair: (pair[0], pair[1]))
        for _, mid in candidates:
            if context.is_expired():
                result.timed_out = True
                return
            manif = db.session.get(Manifestation, mid)
            if manif is None:
                continue
            result.processed += 1
            if context.dry_run:
                result.skipped += 1
                continue
            try:
                if _refresh_manifestation_metadata(manif):
                    result.updated += 1
                else:
                    result.skipped += 1
                db.session.commit()
            except _ITEM_ETL_ERRORS as exc:
                db.session.rollback()
                logger.warning("Round-robin metadata refresh failed for manifestation %s: %s", mid, exc)
                result.failed += 1

    def run(self, budget_seconds: float, context: ETLRunContext) -> ETLPluginResult:
        """Run Priority 1 (offline stubs + failed) then Priority 2 (round-robin staleness)."""
        result = ETLPluginResult()
        self._process_offline_stubs(context, result)
        if not result.timed_out:
            self._process_failed_manifestations(context, result)
        if not result.timed_out:
            self._process_round_robin_staleness(context, result)
        result.summary = {
            "processed": result.processed,
            "updated": result.updated,
            "failed": result.failed,
            "skipped": result.skipped,
            "timed_out": result.timed_out,
        }
        return result


class LodETLPlugin:
    """Time-boxed LOD reconciliation plugin (Priority 1 unlinked -> Priority 2 stalest)."""

    name = "lod"
    description = "Reconcile Linked Open Data links for unlinked and stale catalog records."
    default_budget_minutes = DEFAULT_BUDGET_MINUTES

    def run(self, budget_seconds: float, context: ETLRunContext) -> ETLPluginResult:
        """Execute time-boxed LOD linking across unlinked then linked manifestations."""
        from app.core.lod_linking_service import preload_contributor_work_titles, resolve_manifestation_links

        result = ETLPluginResult()
        manif_subq = select(1).where(
            SemanticLink.entity_type == "manifestation",
            SemanticLink.entity_id == Manifestation.id,
            SemanticLink.status == "accepted",
        )
        work_subq = (
            select(1)
            .select_from(Expression)
            .where(
                Expression.id == Manifestation.expression_id,
                SemanticLink.entity_type == "work",
                SemanticLink.entity_id == Expression.work_id,
                SemanticLink.status == "accepted",
            )
        )

        # Priority 1: unlinked manifestations (keyset paginated)
        unlinked_ids: list[int] = []
        last_id = 0
        while not context.is_expired():
            batch = list(
                db.session.execute(
                    select(Manifestation.id)
                    .where(Manifestation.id > last_id)
                    .where(~manif_subq.exists())
                    .where(~work_subq.exists())
                    .order_by(Manifestation.id.asc())
                    .limit(_BATCH_SIZE)
                )
                .scalars()
                .all()
            )
            if not batch:
                break
            last_id = batch[-1]
            unlinked_ids.extend(batch)

        # Priority 2: remaining manifestations
        unlinked_set = set(unlinked_ids)
        linked_ids: list[int] = []
        last_id = 0
        while not context.is_expired():
            batch = list(
                db.session.execute(
                    select(Manifestation.id).where(Manifestation.id > last_id).order_by(Manifestation.id.asc()).limit(_BATCH_SIZE)
                )
                .scalars()
                .all()
            )
            if not batch:
                break
            last_id = batch[-1]
            linked_ids.extend(mid for mid in batch if mid not in unlinked_set)

        ordered_ids = unlinked_ids + linked_ids
        preloaded = preload_contributor_work_titles(ordered_ids) if ordered_ids and not context.dry_run else {}

        for mid in ordered_ids:
            if context.is_expired():
                result.timed_out = True
                break
            result.processed += 1
            if context.dry_run:
                result.skipped += 1
                continue
            try:
                links = resolve_manifestation_links(
                    mid,
                    fast_mode=True,
                    preloaded_contributor_titles=preloaded,
                )
                db.session.commit()
                if links:
                    result.updated += 1
                else:
                    result.skipped += 1
            except _ITEM_ETL_ERRORS as exc:
                db.session.rollback()
                logger.warning("LOD ETL plugin failed for manifestation %s: %s", mid, exc)
                result.failed += 1

        result.summary = {
            "processed": result.processed,
            "updated": result.updated,
            "failed": result.failed,
            "skipped": result.skipped,
            "timed_out": result.timed_out,
        }
        return result


etl_registry = ETLPluginRegistry()
etl_registry.register(MetadataETLPlugin())
etl_registry.register(LodETLPlugin())
etl_registry.register(CoverRecheckETLPlugin())
etl_registry.register(DuplicatesAutoMergeETLPlugin())


def run_plugin(
    plugin_name: str,
    *,
    trigger: str = "manual",
    budget_seconds: float | None = None,
    dry_run: bool = False,
    force: bool = False,
) -> ETLPluginRun:
    """Execute a single registered ETL plugin under a hard monotonic time box."""
    plugin = etl_registry.get(plugin_name)
    if plugin is None:
        raise KeyError(f"Unknown ETL plugin: {plugin_name}")

    cfg = get_plugin_config(plugin_name)
    effective_budget = float(budget_seconds if budget_seconds is not None else cfg["budget_minutes"] * 60)

    run_row = ETLPluginRun(
        plugin_name=plugin_name,
        trigger=trigger,
        status="running",
        started_at=datetime.now(UTC),
        budget_seconds=int(effective_budget),
    )
    db.session.add(run_row)
    db.session.commit()

    context = ETLRunContext(
        trigger=trigger,
        budget_seconds=effective_budget,
        dry_run=dry_run,
        force=force,
        cooldown_days=int(cfg["cooldown_days"]),
    )

    try:
        res = plugin.run(effective_budget, context)
        run_row.finished_at = datetime.now(UTC)
        run_row.processed_count = res.processed
        run_row.updated_count = res.updated
        run_row.failed_count = res.failed
        run_row.skipped_count = res.skipped
        run_row.timed_out = res.timed_out
        run_row.error = res.error
        run_row.status = "timed_out" if res.timed_out else "completed"
        run_row.summary_json = res.summary
        db.session.commit()
    except _ITEM_ETL_ERRORS as exc:
        db.session.rollback()
        run_row.finished_at = datetime.now(UTC)
        run_row.status = "failed"
        run_row.error = str(exc)[:2000]
        db.session.commit()

    return run_row


def finalize_stale_running_etl_runs(
    *,
    plugin_name: str | None = None,
    reason: str = "Task exceeded time limit",
) -> int:
    """Finalize any ETLPluginRun rows still marked 'running' so they do not stay stranded."""
    stmt = select(ETLPluginRun).where(ETLPluginRun.status == "running")
    if plugin_name:
        stmt = stmt.where(ETLPluginRun.plugin_name == plugin_name)
    rows = db.session.execute(stmt).scalars().all()
    now = datetime.now(UTC)
    for row in rows:
        row.status = "timed_out"
        row.timed_out = True
        row.finished_at = now
        row.error = reason[:2000]
    if rows:
        db.session.commit()
    return len(rows)


def run_nightly_etl(
    *,
    trigger: str = "nightly",
    plugin_names: list[str] | None = None,
) -> dict[str, Any]:
    """Run all enabled ETL plugins sequentially under a single distributed lock."""
    names = plugin_names if plugin_names is not None else etl_registry.names()
    enabled_names = [
        name for name in names if etl_registry.get(name) is not None and (plugin_names is not None or get_plugin_config(name)["enabled"])
    ]
    total_budget_seconds = sum(int(get_plugin_config(name)["budget_minutes"]) * 60 for name in enabled_names)
    lock_ttl = max(3600, total_budget_seconds + 300)

    with acquire_nightly_lock(ttl_seconds=lock_ttl) as acquired:
        if not acquired:
            return {"status": "skipped_locked", "runs": []}

        runs: list[dict[str, Any]] = []
        for name in enabled_names:
            run_row = run_plugin(name, trigger=trigger)
            runs.append(run_row.to_dict())

        return {"status": "completed", "runs": runs}


def list_etl_runs_paginated(
    *,
    plugin_name: str | None = None,
    page: int = 1,
    per_page: int = 20,
) -> dict[str, Any]:
    """Return SQL-paginated ETLPluginRun history."""
    page = max(1, page)
    per_page = max(1, min(100, per_page))
    stmt = select(ETLPluginRun)
    count_stmt = select(func.count()).select_from(ETLPluginRun)  # pylint: disable=not-callable
    if plugin_name:
        stmt = stmt.where(ETLPluginRun.plugin_name == plugin_name)
        count_stmt = count_stmt.where(ETLPluginRun.plugin_name == plugin_name)

    total = int(db.session.execute(count_stmt).scalar_one() or 0)
    rows = (
        db.session.execute(
            stmt.order_by(ETLPluginRun.started_at.desc(), ETLPluginRun.id.desc()).offset((page - 1) * per_page).limit(per_page)
        )
        .scalars()
        .all()
    )
    return {
        "items": [row.to_dict() for row in rows],
        "total": total,
        "page": page,
        "per_page": per_page,
        "pages": max(1, (total + per_page - 1) // per_page),
    }
