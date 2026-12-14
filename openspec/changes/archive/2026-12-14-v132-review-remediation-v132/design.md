## Context

See `.context/notes/review/1.3.2/chunk-01-db-and-migrations.md` through `chunk-04-frontend-and-tests.md` for full file-by-file findings.

## Goals / Non-Goals

**Goals:**
- Resolve all 4 🔴 CRITICAL and 16 🟡 MODERATE findings before `v1.3.2` release merge without introducing schema migrations.

**Non-Goals:**
- Adding new user-facing features beyond hardening `C176`, `C165`, and `C177`.

## Decisions

1. **Celery Task Timeouts & Prebuilt Compose:**
   - Decorate `run_nightly_etl_task`, `run_etl_plugin_task`, and `refetch_ai_covers_task` with `time_limit=15000, soft_time_limit=14700` (4h+) and catch `SoftTimeLimitExceeded` to mark `ETLPluginRun(status="timed_out", timed_out=True)`.
   - Add `celery-beat` service override (`image: ${IMAGE_PREFIX:-ghcr.io/sebastiankruk/}iqoqo-backend:${APP_VERSION:-latest}`, `build: !reset null`) in `docker-compose.prebuilt.yml`.
2. **Atomic Valkey Lock & Core Layering:**
   - Replace `GET` + `DELETE` in `acquire_nightly_lock()` with Redis Lua script `if redis.call("get", KEYS[1]) == ARGV[1] then return redis.call("del", KEYS[1]) else return 0 end`, computing TTL from sum of enabled plugin budgets + 300s.
   - Move `_find_locally` and `_ingest_by_hint` into `app/core/barcode_resolver.py` imported by both `app/api/scanner.py` and `app/core/etl_orchestrator.py`.
3. **Memory Bounds, Path Containment & Atomic Audit:**
   - Store `(timestamp, manif_id)` tuples instead of ORM instances in `MetadataETLPlugin._process_round_robin_staleness()` and check deadline during `run_cover_recheck()` scan loop.
   - Strip query strings and enforce `os.path.realpath(candidate_path).startswith(os.path.realpath(COVERS_DIR) + os.sep)` in `_remove_superseded_generated_file()`.
   - Accept optional `audit_change_type: str | None = None` in `resolve_candidate_merge()` so `auto_duplicate_merge` commits atomically with the merge.
4. **API Error Sanitization, Task Ownership & Rate Limits:**
   - Return sanitized generic errors for `SQLAlchemyError`/broker/Celery `FAILURE` responses in `admin.py`.
   - Record dispatched cover-recheck `task_id` in cache (`cover_recheck:task:<id>`) and return `404` on status/cancel for unknown/foreign task IDs.
   - Add `math.isfinite(raw_budget)` + `reject_if_federation_head_item_write()` to `trigger_batch_cover_recheck`, `@limiter.limit` + pending cap (`1000`) to `create_offline_scan_stubs`, and `@limiter.limit` to `refetch_manifestation_real_cover_route`.
5. **Frontend Queue Race & Polling:**
   - In `flushOfflineBarcodeQueue`, chunk submissions by `100` and remove only flushed `client_stub_id`s from current storage so stubs added mid-flush are never lost.
   - Pass active `policy` in `scan/page.tsx` and poll `getAdminBatchCoverRefetchStatus` on a 3s interval (with unmount cleanup) until terminal state in `cover-art-editor-wrapper.tsx`.
