# v132-review-remediation Specification

## Purpose

Harden `v1.3.2` (`C176`, `C165`, `C177`) across Celery timeouts, prebuilt compose parity, distributed locking, API/core layering, error sanitization, rate limiting, and frontend offline-queue/polling reliability prior to release merge.

## ADDED Requirements

### Requirement: Long-Running ETL Celery Limits and Prebuilt Compose Parity

Long-running ETL and cover-recheck Celery tasks MUST override the 10-minute default task time limit, finalize audit state on soft timeout, and `docker-compose.prebuilt.yml` MUST configure `celery-beat` to use the prebuilt backend image without local builds.

#### Scenario: Nightly ETL and prebuilt deployment operate cleanly

- **GIVEN** `run_nightly_etl_task`, `run_etl_plugin_task`, or `refetch_ai_covers_task` executing with multi-plugin budgets and a prebuilt compose deployment
- **WHEN** tasks run beyond 10 minutes or `docker-compose.prebuilt.yml` starts services
- **THEN** Celery MUST allow execution up to the configured per-task ceiling (`>= 14400s`), mark `ETLPluginRun` as `timed_out` on `SoftTimeLimitExceeded`, and `celery-beat` MUST pull the prebuilt backend image with `build: !reset null`

### Requirement: Atomic Locking, Core Layering, and Memory/Path Safety

The ETL orchestrator, cover recheck service, and heuristic auto-merge MUST release distributed locks atomically, keep core services decoupled from Flask API modules, bound heap usage during catalog scans, enforce `COVERS_DIR` realpath containment, and commit auto-merge audit records atomically.

#### Scenario: Concurrent lock safety and atomic auto-merge audit

- **GIVEN** a nightly ETL run holding `etl:nightly_lock` and a heuristic duplicate merge
- **WHEN** the lock releases or a heuristic candidate merges
- **THEN** Redis lock release MUST verify ownership token atomically via Lua script, `_remove_superseded_generated_file` MUST reject paths outside `COVERS_DIR`, and `auto_duplicate_merge` `EntityAuditLog` MUST commit in the same transaction as `resolve_candidate_merge`

### Requirement: API Sanitization, Rate Limiting, and Frontend Queue Resilience

Admin/scanner/cover endpoints MUST sanitize internal errors, validate tracked cover-recheck task IDs, enforce rate limits and `math.isfinite` bounds, and frontend offline barcode flushing MUST preserve mid-flush scans and chunk batches `<= 100`.

#### Scenario: Safe offline flush and tracked cover recheck polling

- **GIVEN** a user scanning a new barcode while `flushOfflineBarcodeQueue` is in flight, or an admin polling a batch cover recheck job
- **WHEN** the flush completes or the batch job finishes asynchronously
- **THEN** newly scanned stubs MUST remain in local storage, batches MUST be chunked `<= 100`, `scan/page.tsx` MUST preserve selected `policy`, and `CoverArtEditorWrapper` MUST poll tracked task IDs until completion
