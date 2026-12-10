## Why

Two production LOD reconciliation bugs surfaced in post-`v1.2.0` curation testing (`C172` — target `v1.3.0`):

1. **Context-Free Contributor LOD False Positives (`app/core/lod_linking_service.py`):** `resolve_manifestation_links()` calls `DBpediaClient.resolve_person(author_name, fast_mode=fast_mode)` without passing contributor role (`author`, `director`, `musician`), work titles, or media category, while `DBpediaClient._query_sparql()` runs `LIMIT 1` and forces a `0.80` score floor on exact normalized labels. Homonymous names (for example `"Stephen King"`) therefore collapse onto unrelated DBpedia persons such as athletes or politicians.
2. **Stale Batch LOD Reconciliation Running Screen (`app/api/admin.py`, `app/core/tasks.py`, `frontend/app/admin/lod/page.tsx`):** `ACTIVE_LOD_TASK_ID` persists in `InstanceSettings` and cache for 24h while Celery expires results after `result_expires=3600` (`app/core/celery_app.py`) and enforces `time_limit=360`. When a task expires, crashes, or is evicted, `AsyncResult(active_task_id).state` reverts to `"PENDING"`, causing `GET /api/admin/lod/tasks/active` to return `status: "pending", percentage: 0` indefinitely and `POST /api/admin/lod/reconcile` to fail with `409 Conflict`. As confirmed in screenshot evidence (`/home/sebastiankruk/Downloads/iqoqo/Screenshot_20261128-190558.png`), `/admin/lod` freezes showing a disabled `"Reconciling catalog..."` spinner button, `"Queued"` badge, `"0 of 0 editions (0%)"` empty progress bar, and `AuditLogStream` stuck on `"Waiting for the first resolution event..."`.

## What Changes

- Extend `DBpediaClient.resolve_person()` and `resolve_manifestation_links()` to carry contributor context (`role`, `work_titles`, `media_categories`), enforce role-appropriate DBpedia ontology subclasses (`dbo:Writer`/`dbo:Author`, `dbo:MusicalArtist`, `dbo:FilmDirector`, etc.) and work/domain corroboration, replace `LIMIT 1` SPARQL fallback with multi-candidate context scoring, and key person caches by context domain.
- Persist dispatch metadata (`started_at`) and worker chunk heartbeats (`lod:task_heartbeat:<task_id>`) alongside `ACTIVE_LOD_TASK_ID`; automatically expire stale `PENDING` tasks (no heartbeat past grace window) and orphaned `STARTED`/`PROGRESS` tasks into a `"stale_expired"` diagnostic state that unblocks new batch scans.
- Update `/admin/lod` (`LodReconciliationPage`, `BatchControl`, and `AuditLogStream`) with clear stale-expiration messaging, `isProcessing` reset so the `"Waiting for the first resolution event..."` log spinner stops on stale/idle states, `localStorage` cleanup on terminal/stale states, and a reliable `"Reset / Cancel"` recovery action.

## Capabilities

### New Capabilities

- `lod-context-disambiguation-and-task-state-recovery`: Context-aware contributor/person LOD authority disambiguation and heartbeat-backed stale batch LOD task state recovery.

### Modified Capabilities

<!-- None -->

## Impact

- Backend: `app/core/lod_linking_service.py`, `app/core/tasks.py`, `app/api/admin.py`, `app/api/docs.py`
- Frontend: `frontend/app/admin/lod/page.tsx`, `frontend/components/admin/lod/batch-control.tsx`, `frontend/components/admin/lod/audit-log-stream.tsx`, `frontend/types/admin.ts`, `frontend/messages/en.json`, `frontend/messages/pl.json`
- Tests: `tests/test_lod_linking_precision.py`, `tests/test_admin_lod.py`, `tests/test_tasks_celery.py`, Vitest LOD batch control specs
