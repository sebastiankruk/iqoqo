## 1. Migration, Models & Compose Beat Service (`app/db/`, `migrations/`, `docker-compose.yml`)

- [ ] 1.1 Add `ETLPluginRun` (`inventory.etl_plugin_runs`) and `OfflineScanStub` (`inventory.offline_scan_stubs`) in `app/db/core.py`, create linear Alembic migration `migrations/versions/v1_3_2_nightly_etl_and_stubs.py` (`down_revision="v1_3_1_metadata_lake_snapshots"`, `len(revision) == 28 <= 32`), and register `OfflineScanStub.resolved_manifestation_id` in `app/core/frbr_merge.py`; verify upgrade/downgrade and `tests/test_frbr_merge_coverage.py`
- [ ] 1.2 Add `celery-beat` service in `docker-compose.yml` and nightly schedule entry in `app/core/celery_app.py`; verify `tests/test_infra_config.py` passes

## 2. Pluggable Time-Boxed ETL Orchestrator & Built-in Plugins (`app/core/`)

- [ ] 2.1 Implement `ETLPlugin` protocol, `ETLPluginRegistry`, Valkey distributed lock, `InstanceSettings` per-plugin budget config (`budget_minutes` default `30`), and `run_nightly_etl_task` in `app/core/etl_orchestrator.py` and `app/core/tasks.py`, implementing built-in `metadata` (Priority 1 offline stubs + failed metadata -> `C160` lake -> Priority 2 round-robin cursor) and `lod` plugins; verify with Pytest budget-halt, priority-order, and lock tests

## 3. Offline Barcode Stub Queue & Admin ETL UI (`app/api/`, `frontend/`)

- [ ] 3.1 Add `POST /api/scan/offline-stubs` & `GET /api/scan/offline-stubs` (`PermissionName.WRITE_ITEM`, `FEDERATION_HEAD_MODE` guard) in `app/api/scanner.py` plus Admin ETL config/history/run endpoints in `app/api/admin.py` (SQL-paginated `ETLPluginRun`, OpenAPI `app/api/docs.py`); verify with Pytest RBAC and API tests
- [ ] 3.2 Extend `frontend/lib/capacitor/offline-cache.ts` (`OFFLINE_BARCODE_QUEUE_KEY` scoped by `serverId` + mutex flush) & `frontend/app/scan/page.tsx` for offline barcode queueing/status, add Admin ETL budget & run-history panel (`frontend/messages/{en,pl}.json` sentence-case Polish), and verify with Vitest tests

## 4. Full Verification

- [ ] 4.1 Run `IQOQO_AI_MODE=1 make lint`, `IQOQO_AI_MODE=1 make test-parallel`, and `IQOQO_AI_MODE=1 make secret-scan` and confirm zero errors
