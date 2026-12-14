## Context

See `proposal.md` for motivation. `app/core/celery_app.py` defines `beat_schedule`, while `docker-compose.yml` only starts the Celery `worker` service (`L237`). `frontend/lib/capacitor/offline-cache.ts` caches `OfflineManualEntry` forms (`OFFLINE_MANUAL_QUEUE_KEY`) per `serverId`, and `C160` provides `catalog.raw_metadata_snapshots` for durable raw payload storage.

## Goals / Non-Goals

**Goals:**

- Run Celery Beat in `docker-compose.yml` triggering a single orchestrator task protected by a Valkey distributed lock.
- Define a uniform `ETLPlugin` protocol & `ETLPluginRegistry` so `metadata`, `lod`, `covers` (`C165`), `duplicates` (`C177`), and future plugins share configurable per-plugin daily time boxes (`budget_minutes`).
- Support bare-barcode offline scanning (`OFFLINE_BARCODE_QUEUE_KEY`) synced as `OfflineScanStub` rows and enriched first by the nightly `metadata` plugin into `C160` Metadata Lake and user `Item`s.

**Non-Goals:**

- Replacing per-plugin manual triggers (`POST /api/admin/lod/reconcile`, etc.) — they continue working independently alongside nightly schedules.
- Running heavy LLM models during foreground HTTP `/scan` calls.

## Decisions

1. **Pluggable Registry & Time-Boxed Runner (`app/core/etl_orchestrator.py`):**
   - `ETLPlugin` protocol exposes `name`, `description`, `default_budget_minutes` (`30`), and `run(budget_seconds: float, context: ETLRunContext) -> ETLPluginResult`.
   - `ETLPluginRegistry` registers built-in `metadata`, `lod` (and provides clean extension points for `C165` `"covers"` and `C177` `"duplicates"`).
   - Nightly orchestrator acquires a Valkey lock (`etl:nightly_lock`, TTL capped cleanly) so overlapping Celery Beat / manual triggers exit safely.
   - Each enabled plugin reads `ETL_PLUGIN_<NAME>_ENABLED` and `ETL_PLUGIN_<NAME>_BUDGET_MINUTES` (1..240) from `InstanceSettings` / `ConfigService`, runs under a hard `time.monotonic()` deadline, and writes an `ETLPluginRun` audit row (`inventory.etl_plugin_runs`).
2. **Linear Migration & Models (`v1_3_2_nightly_etl_and_stubs`, `28 <= 32` chars):**
   - Chains off `v1_3_1_metadata_lake_snapshots`.
   - `ETLPluginRun` (`inventory.etl_plugin_runs`): execution timestamps, `budget_seconds`, `status`, item counters, `timed_out`, and bounded `summary_json`.
   - `OfflineScanStub` (`inventory.offline_scan_stubs`): `user_id` FK, `barcode`, `format_hint`, `policy`, `client_stub_id`, `status` (`pending_enrichment`, `resolved`, `failed_permanent`, `cancelled`), `attempts`, `last_error`, `resolved_manifestation_id` (nullable FK -> `catalog.manifestations.id` `ON DELETE SET NULL`), `resolved_item_id` (nullable FK -> `inventory.items.id` `ON DELETE SET NULL`).
   - Register `(OfflineScanStub, "resolved_manifestation_id")` in `app/core/frbr_merge.py:REFPOINTS_BY_TIER` so `tests/test_frbr_merge_coverage.py` passes cleanly.
3. **Offline Barcode Stubs & Priority 1 / Priority 2 `metadata` Plugin:**
   - Extend `offline-cache.ts` (`scopedCacheKey(OFFLINE_BARCODE_QUEUE_KEY, serverId)`) with mutex-protected `flushOfflineBarcodeQueue()` calling `POST /api/scan/offline-stubs` (`@require_auth`, `PermissionName.WRITE_ITEM`, `FEDERATION_HEAD_MODE` guard).
   - Nightly `metadata` ETL plugin enforces Priority 1 (`OfflineScanStub.status == "pending_enrichment"` + failed-metadata manifestations via SQL keyset pagination) before Priority 2 (oldest `meta["metadata_recheck_at"]` manifestations), recording fetched provider payloads via `MetadataLakeService.record_snapshot()` (`C160`) and creating owned `Item`s (honoring `user.default_item_visibility`).

## Risks / Trade-offs

- **Risk:** Adding a `celery-beat` container could trigger duplicate schedules if scaled >1 replica. → **Mitigation:** Document single-replica `celery-beat` in `docker-compose.yml` AND enforce a Valkey distributed lock inside the orchestrator task.
- **Risk:** Unresolvable offline stub barcodes retry endlessly every night. → **Mitigation:** Cap `OfflineScanStub.attempts` (e.g., max `5` attempts) before transitioning to `failed_permanent` surfaced to the user in `/scan` / offline stub status view.
