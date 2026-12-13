## Why

Manual scripts (`scripts/etl_frbr_safe.py`, `scripts/refetch_metadata.py`, batch LOD scans) run only when invoked by hand, while offline mobile scanning requires full manual title/author forms when disconnected (`frontend/lib/capacitor/offline-cache.ts`). Without a pluggable, time-boxed nightly ETL scheduler built atop `C160` (`RawMetadataSnapshot`), offline barcode scans cannot sync as lightweight stubs for overnight enrichment and periodic LOD, metadata, cover (`C165`), and deduplication (`C177`) maintenance cannot share bounded daily runtime budgets (`C176` — target `v1.3.2`).

## What Changes

- Add Celery Beat orchestration in `docker-compose.yml` (`celery -A app.core.celery_app:celery beat`) and `app/core/etl_orchestrator.py` with a central `ETLPlugin` / `ETLPluginRegistry` supporting per-plugin `InstanceSettings` configuration (`enabled`, `budget_minutes` defaulting to `30`, schedule hour, cooldown days), Valkey distributed locking, and bounded `time.monotonic()` execution.
- Add linear Alembic migration `v1_3_2_nightly_etl_and_stubs` (`len == 28 <= 32`, chained after `v1_3_1_metadata_lake_snapshots`) introducing `inventory.etl_plugin_runs` (`ETLPluginRun`) and `inventory.offline_scan_stubs` (`OfflineScanStub`, covered in `app/core/frbr_merge.py`).
- Add lightweight offline barcode-only scanning (`OFFLINE_BARCODE_QUEUE_KEY` in `frontend/lib/capacitor/offline-cache.ts`, `frontend/app/scan/page.tsx`) flushing on reconnect to `POST /api/scan/offline-stubs` (`pending_enrichment`) and readable via `GET /api/scan/offline-stubs`.
- Implement built-in `metadata` (Priority 1 offline stubs + failed metadata before Priority 2 round-robin staleness cursor writing to `C160` `RawMetadataSnapshot`) and `lod` (Priority 1 unlinked + Priority 2 stalest LOD refresh) ETL plugins, plus Admin ETL configuration, manual `"Run Now"`, and run-history UI (`/admin/etl` or `/admin/settings`).

## Capabilities

### New Capabilities

- `pluggable-timeboxed-nightly-etl-and-offline-queue`: Pluggable, per-plugin time-boxed Celery Beat nightly ETL orchestrator, `metadata`/`lod` plugins over `RawMetadataSnapshot`, and offline barcode-only scan stub queueing and enrichment.

### Modified Capabilities

<!-- None -->

## Impact

- Database & Infra: `app/db/core.py`, `migrations/versions/v1_3_2_nightly_etl_and_stubs.py`, `app/core/frbr_merge.py`, `tests/test_frbr_merge_coverage.py`, `docker-compose.yml`, `tests/test_infra_config.py`
- Backend: `app/core/etl_orchestrator.py`, `app/core/celery_app.py`, `app/core/tasks.py`, `app/api/scanner.py`, `app/api/admin.py`, `app/api/docs.py`
- Frontend: `frontend/lib/capacitor/offline-cache.ts`, `frontend/app/scan/page.tsx`, `frontend/components/admin/`, `frontend/messages/en.json`, `frontend/messages/pl.json`
- Tests: Pytest migration, plugin budget halt, lock non-overlap, offline stub enrichment -> `Item` flow, RBAC/`FEDERATION_HEAD_MODE` tests; Vitest offline queue & Admin ETL tests
