## 1. Context-Aware Contributor LOD Disambiguation (`app/core/lod_linking_service.py`)

- [x] 1.1 Extend `DBpediaClient.resolve_person()` signature and `_query_lookup()` / `_query_sparql()` with `role`, `work_titles`, and `media_categories` context, validating role-compatible DBpedia subclasses and replacing `LIMIT 1` SPARQL blind acceptance; verify with targeted unit tests in `tests/test_lod_linking_precision.py`
- [x] 1.2 Partition person lookup Redis cache keys by context domain (`lod:dbpedia:person:<name>:<domain>`) and pass contributor role, work title(s), and media category from `resolve_manifestation_links()`; verify with Stephen King homonym vs author precision tests in `tests/test_lod_linking_precision.py`

## 2. Stale Batch LOD Task Recovery (`app/core/tasks.py`, `app/api/admin.py`, `frontend/`)

- [x] 2.1 Record `dispatched_at` and rolling per-chunk worker heartbeats (`lod:active_task_meta:<task_id>`) in `batch_link_catalog_lod_task()` and `trigger_lod_reconciliation()`, auto-expiring stale `PENDING` or stalled `STARTED`/`PROGRESS` tasks into a `"stale_expired"` diagnostic summary in `GET /api/admin/lod/tasks/active` and unblocking `POST /api/admin/lod/reconcile`; register OpenAPI schema updates in `app/api/docs.py` and verify via `tests/test_admin_lod.py` and `tests/test_tasks_celery.py`
- [x] 2.2 Update `frontend/app/admin/lod/page.tsx`, `frontend/components/admin/lod/batch-control.tsx`, `frontend/components/admin/lod/audit-log-stream.tsx`, `frontend/types/admin.ts`, and `frontend/messages/{en,pl}.json` (sentence-case Polish) to render `"stale_expired"` status clearly, set `isProcessing` to `false` (clearing both `"Reconciling catalog..."` and the stuck `AuditLogStream` `"Waiting for the first resolution event..."` spinner shown in `/home/sebastiankruk/Downloads/iqoqo/Screenshot_20261128-190558.png`), clear stale `localStorage` keys, and keep `"Reset / Cancel"` available; verify with Vitest unit tests

## 3. Full Verification

- [x] 3.1 Run `IQOQO_AI_MODE=1 make lint`, `IQOQO_AI_MODE=1 make test-parallel`, and `IQOQO_AI_MODE=1 make secret-scan` and confirm zero errors
