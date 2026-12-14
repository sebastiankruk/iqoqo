## 1. Critical Celery, Prebuilt Compose & Lock/Layering Fixes

- [x] 1.1 Override `time_limit`/`soft_time_limit` (`>= 14400s`) and handle `SoftTimeLimitExceeded` on `run_nightly_etl_task`, `run_etl_plugin_task`, and `refetch_ai_covers_task` in `app/core/tasks.py`; add `celery-beat` prebuilt image override (`build: !reset null`) in `docker-compose.prebuilt.yml` and OTEL env parity in `docker-compose.yml`; verify in `tests/test_infra_config.py` and `tests/test_nightly_etl_and_offline_stubs.py`
- [x] 1.2 Make `acquire_nightly_lock()` release atomic via Redis Lua compare-and-delete with dynamic TTL in `app/core/etl_orchestrator.py`; extract `_find_locally` and `_ingest_by_hint` from `app/api/scanner.py` into `app/core/barcode_resolver.py`

## 2. Moderate Core Service Hardening (`app/core/`)

- [x] 2.1 Replace full-ORM accumulation in `MetadataETLPlugin._process_round_robin_staleness()` with lightweight `(timestamp, id)` tuples and support non-ISBN media in `_refresh_manifestation_metadata()` (`app/core/etl_orchestrator.py`)
- [x] 2.2 Add query-string stripping + `os.path.realpath` `COVERS_DIR` containment check in `_remove_superseded_generated_file()` and deadline check in `run_cover_recheck()` scan loop (`app/core/cover_recheck_service.py`)
- [x] 2.3 Commit `auto_duplicate_merge` `EntityAuditLog` atomically inside `resolve_candidate_merge()` and bound `run_detection` phase in `run_heuristic_auto_merge()` (`app/core/duplicate_service.py`)

## 3. Moderate API Security, Rate Limiting & CLI Parity (`app/api/`, `Makefile`)

- [x] 3.1 Sanitize `SQLAlchemyError`/broker/Celery failure strings in `app/api/admin.py`; track dispatched cover-recheck `task_id`s in cache before polling/revoking; add `math.isfinite` + `FEDERATION_HEAD_MODE` guard to `trigger_batch_cover_recheck`
- [x] 3.2 Add `@limiter.limit` + per-user pending stub cap (`<= 1000`) to `POST /api/scan/offline-stubs` (`app/api/scanner.py`) and `@limiter.limit` to `POST /api/manifestations/<id>/cover/refetch` (`app/api/manifestations.py`)
- [x] 3.3 Align `Makefile` `refetch-ai-covers` Docker `DATABASE_URL` rewrite with `sync-ontology` and add BATS test in `tests/bash/`

## 4. Moderate Frontend Offline Queue & Admin UX (`frontend/`)

- [x] 4.1 Fix `flushOfflineBarcodeQueue` in `frontend/lib/capacitor/offline-cache.ts` to filter only flushed `client_stub_id`s (preserving mid-flush scans) and chunk submissions `<= 100`; pass active `policy` and localize toasts in `frontend/app/scan/page.tsx`
- [x] 4.2 Add bounded status polling loop (with unmount cleanup) in `frontend/components/admin/cover-editor/cover-art-editor-wrapper.tsx`; gate `"Nightly ETL"` sidebar link on `isAdmin` in `frontend/components/admin/admin-sidebar.tsx`

## 5. Verification

- [x] 5.1 Run `IQOQO_AI_MODE=1 make lint`, `IQOQO_AI_MODE=1 make test-parallel`, and `IQOQO_AI_MODE=1 make secret-scan` and confirm zero errors
