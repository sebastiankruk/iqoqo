## Why

Principal Code Review of the `v1.3.2` release (`C176`, `C165`, `C177`) surfaced 4 critical production defects and 16 moderate hardening/correctness issues across Celery task time limits, `docker-compose.prebuilt.yml` parity, Valkey lock atomicity, API/core layering, error sanitization, rate limiting, and frontend offline-queue/polling behavior. Fixing these before merging `release/1.3.2` prevents nightly ETL jobs from being killed at 10 minutes, prebuilt deployments from failing to start `celery-beat`, and mid-flush offline barcode scans from being silently dropped.

## What Changes

- **Celery & Compose Hardening (`app/core/tasks.py`, `docker-compose.prebuilt.yml`, `docker-compose.yml`):** Override `time_limit`/`soft_time_limit` and handle `SoftTimeLimitExceeded` on `run_nightly_etl_task`, `run_etl_plugin_task`, and `refetch_ai_covers_task`; add `celery-beat` prebuilt image override (`build: !reset null`) in `docker-compose.prebuilt.yml` and OTEL env parity in `docker-compose.yml`.
- **ETL Orchestrator, Cover Recheck & Auto-Dedup Hardening (`app/core/`):** Replace non-atomic Redis lock release with atomic Lua compare-and-delete + dynamic TTL; extract `_find_locally` / `_ingest_by_hint` from `app/api/scanner.py` into `app/core/barcode_resolver.py`; eliminate full-ORM accumulation in `_process_round_robin_staleness` and support non-ISBN metadata refresh; enforce `realpath` containment + query-string stripping in `_remove_superseded_generated_file` and deadline check during cover scan; make `auto_duplicate_merge` `EntityAuditLog` atomic with `resolve_candidate_merge`.
- **API Security, Rate Limiting & CLI Parity (`app/api/`, `Makefile`):** Sanitize `SQLAlchemyError`/broker/Celery failure strings in `admin.py`; track cover-recheck task IDs in cache before polling/revoking; add `math.isfinite` + `FEDERATION_HEAD_MODE` guard on `trigger_batch_cover_recheck`; add `@limiter.limit` + per-user pending stub cap on `POST /api/scan/offline-stubs` and `@limiter.limit` on `POST /api/manifestations/<id>/cover/refetch`; align `Makefile` `refetch-ai-covers` `DATABASE_URL` rewrite and add BATS test.
- **Frontend Offline Queue & Admin UX (`frontend/`):** Filter flushed `client_stub_id`s (preserving mid-flush scans) and chunk flushes `<= 100` in `offline-cache.ts`; pass active `policy` and localized toasts in `scan/page.tsx`; add bounded status polling loop in `cover-art-editor-wrapper.tsx`; gate `"Nightly ETL"` sidebar item on `isAdmin`.

## Capabilities

### New Capabilities

- `v132-review-remediation`: Production hardening, security, SRE, and frontend reliability fixes for `v1.3.2` (`C176`, `C165`, `C177`).

### Modified Capabilities

<!-- None -->

## Impact

- Infra & Celery: `docker-compose.prebuilt.yml`, `docker-compose.yml`, `app/core/tasks.py`, `Makefile`, `tests/test_infra_config.py`, `tests/bash/`
- Backend Core & API: `app/core/barcode_resolver.py`, `app/core/etl_orchestrator.py`, `app/core/cover_recheck_service.py`, `app/core/duplicate_service.py`, `app/api/scanner.py`, `app/api/admin.py`, `app/api/manifestations.py`
- Frontend: `frontend/lib/capacitor/offline-cache.ts`, `frontend/app/scan/page.tsx`, `frontend/components/admin/cover-editor/cover-art-editor-wrapper.tsx`, `frontend/components/admin/admin-sidebar.tsx`, `frontend/messages/{en,pl}.json`
- Tests: Pytest, Vitest, and BATS regression tests for every critical and moderate fix
