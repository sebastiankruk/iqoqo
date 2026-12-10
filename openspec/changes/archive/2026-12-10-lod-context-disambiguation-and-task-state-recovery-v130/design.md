## Context

See `proposal.md` for problem motivation. Two distinct reliability defects affect Linked Open Data curation in `app/core/lod_linking_service.py`, `app/core/tasks.py`, `app/api/admin.py`, and `frontend/app/admin/lod/`.

## Goals / Non-Goals

**Goals:**

- Eliminate false-positive DBpedia person links caused by name-only `resolve_person()` queries and blind `LIMIT 1` SPARQL fallbacks.
- Guarantee bounded, self-healing lifecycle recovery for `ACTIVE_LOD_TASK_ID` across worker restarts, `time_limit` kills, and Celery `result_expires=3600` expiration.

**Non-Goals:**

- Replacing DBpedia/GeoNames/WordNet with a paid external entity-linking API.
- Moving LOD batch execution onto a scheduler daemon (scheduled nightly ETL arrives in `v1.3.1` `C176`).

## Decisions

1. **Role & Work Context Injection into `DBpediaClient.resolve_person()`:**
   - Extend `resolve_person(name, *, role=None, work_titles=None, media_categories=None, fast_mode=False)` (preserving backward-compatible defaults for existing callers/tests).
   - Map contributor roles and `media_categories` to preferred DBpedia ontology subclasses (`dbo:Writer`, `dbo:Author`, `dbo:MusicalArtist`, `dbo:Band`, `dbo:FilmDirector`, `dbo:Actor`, `dbo:GameDesigner`, etc.) and penalize/reject candidates whose `rdf:type` / `rdfs:comment` contradicts creative domains (e.g., `dbo:Athlete`, `dbo:Politician`, `dbo:MilitaryPerson`) when no work title or creative keyword corroborates them.
   - Change `DBpediaClient._query_sparql()` from `LIMIT 1` to `LIMIT 5` fetching `rdfs:comment` and `rdf:type` so candidates pass through the same disambiguation + context-corroboration scoring pipeline without an artificial `0.80` score floor.
   - Key the Redis cache on `(normalized_name, domain_bucket)` so author vs musician lookups never collide.
2. **Task Dispatch Timestamp + Rolling Worker Heartbeat (`ACTIVE_LOD_TASK_ID`):**
   - Store structured active-task metadata (`task_id`, `dispatched_at`, `last_heartbeat`, `last_processed`, `total`) in cache (`lod:active_task_meta:<task_id>`) alongside `ACTIVE_LOD_TASK_ID` (`InstanceSettings`), updating `last_heartbeat` inside every chunk loop of `batch_link_catalog_lod_task`.
   - In `GET /api/admin/lod/tasks/active`, `GET /api/admin/lod/tasks/<task_id>`, and `POST /api/admin/lod/reconcile`:
     - If Celery state is `PENDING` and `(now - dispatched_at) > LOD_PENDING_GRACE_SECONDS` (default `120s`) with no worker heartbeat, treat the task as expired/orphaned rather than queued.
     - If Celery state is `STARTED`/`PROGRESS` and `(now - last_heartbeat) > LOD_HEARTBEAT_TIMEOUT_SECONDS` (default `180s`), treat the task as stalled/dead.
     - Clear `ACTIVE_LOD_TASK_ID` + cache pointer and persist a short-lived `lod:last_stale_summary` (`status: "stale_expired"`, last processed count, timestamp) so `/admin/lod` explains why the previous job ended and immediately re-enables `"Start Scan"`.
   - Expose `"stale_expired"` handling in `frontend/app/admin/lod/page.tsx`, `frontend/components/admin/lod/batch-control.tsx`, and `frontend/components/admin/lod/audit-log-stream.tsx`: set `isProcessing` to `false` on terminal or `"stale_expired"` states, clear `localStorage("iqoqo_active_lod_task_id")` cleanly, restore the `"Reconcile catalog"` trigger button, and stop `AuditLogStream` from spinning on `"Waiting for the first resolution event..."` (as observed in `/home/sebastiankruk/Downloads/iqoqo/Screenshot_20261128-190558.png`).

## Risks / Trade-offs

- **Risk:** Strict subclass filtering could drop obscure indie authors whose DBpedia resource only carries generic `dbo:Person` without `dbo:Writer`. → **Mitigation:** Allow generic `dbo:Person` ONLY when work title or creative keyword corroborates `rdfs:comment`; reject only non-creative occupational subclasses or uncorroborated homonyms below threshold.
- **Risk:** Legitimate queued tasks behind heavy backlog could wait longer than `120s` before starting. → **Mitigation:** Make `LOD_PENDING_GRACE_SECONDS` / `LOD_HEARTBEAT_TIMEOUT_SECONDS` configurable via `ConfigService` / env and keep `"Reset / Cancel"` explicit in UI.
