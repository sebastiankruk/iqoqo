# lod-context-disambiguation-and-task-state-recovery Specification

## Purpose

Ensure Contributor/Person Linked Open Data resolution validates role and creative-work context to prevent homonym mislinking, and guarantee batch LOD reconciliation task tracking recovers automatically from expired or stale Celery task states.

## ADDED Requirements

### Requirement: Context-Aware Contributor LOD Authority Disambiguation

External authority resolution for `Contributor` / `Person` entities MUST evaluate contributor context (`role`, associated `work_titles`, and `media_categories`) alongside ontology subclass constraints so homonymous names do not link to unrelated public figures.

#### Scenario: Literary author homonym rejected against creative-work context

- **GIVEN** a `Work` titled `"The Shining"` with `media_category="book"` and `Contributor` `"Stephen King"` in role `"author"`
- **WHEN** external authority lookup returns both an unrelated person candidate (such as a footballer or politician) and the American horror/fiction novelist
- **THEN** the resolver MUST validate ontology subclasses compatible with literary authorship and corroborate creative domain/work context
- **AND** it MUST reject unrelated homonym candidates below confidence threshold rather than accepting a `LIMIT 1` match

#### Scenario: Context-partitioned person resolution cache

- **GIVEN** two contributors sharing the same display name across different creative domains (for example author vs musician)
- **WHEN** authority lookup caches resolution outcomes
- **THEN** cache keys MUST include domain/role context so cached misses or matches from one domain do not leak into another

### Requirement: Heartbeat-Backed Stale Batch LOD Task State Recovery

Batch LOD reconciliation task status endpoints and the `/admin/lod` control dashboard MUST detect and recover automatically from expired Celery result TTLs or dead workers so stale `PENDING`/`STARTED` task IDs never leave the UI permanently stuck or block new runs.

#### Scenario: Expired Celery PENDING task auto-expires and unblocks reconciliation

- **GIVEN** `ACTIVE_LOD_TASK_ID` points to a task whose Celery state reverted to `"PENDING"` after `result_expires` or worker restart with no active heartbeat past the pending grace window
- **WHEN** an authorized user calls `GET /api/admin/lod/tasks/active` or `POST /api/admin/lod/reconcile`
- **THEN** the server MUST clear the stale active lock, preserve diagnostic `stale_expired` status metadata without reporting an infinite `0%` running job, and allow a new reconciliation run to start (`202`)

#### Scenario: Stale heartbeat recovery in Admin LOD dashboard

- **GIVEN** `/admin/lod` loads or polls a stale or orphaned task status (`stale_expired` or dead `localStorage` task pointer)
- **WHEN** `BatchControl` and `AuditLogStream` render task state
- **THEN** the UI MUST set `isProcessing` to `false`, clear stale browser task storage, stop the disabled `"Reconciling catalog..."` progress bar and stuck `"Waiting for the first resolution event..."` spinner, display an actionable expiration notice, and allow starting a fresh scan or manually resetting state
