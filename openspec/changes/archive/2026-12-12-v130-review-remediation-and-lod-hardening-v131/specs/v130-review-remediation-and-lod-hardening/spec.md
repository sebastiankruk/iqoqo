# v130-review-remediation-and-lod-hardening Specification

## Purpose

Resolve all four moderate and six actionable low engineering findings identified in the `v1.3.0` Principal Code Review (`C185`), hardening polymorphic `SemanticLink` lifecycle integrity, Federation Head write guards, batch LOD failure semantics, DBpedia disambiguation caching, graph layout modularization, and single-driver `psycopg` v3 packaging for `v1.3.1`.

## ADDED Requirements

### Requirement: Polymorphic SemanticLink Delete-Orphan Integrity Across All Four Tiers

`Expression` and `Contributor` ORM models MUST cascade-delete attached polymorphic `SemanticLink` rows on entity deletion identically to `Work` and `Manifestation`, and drift maintenance tooling MUST support idempotent cleanup of any historic orphaned `SemanticLink` rows.

#### Scenario: Deleting an Expression or Contributor removes attached SemanticLink rows

- **GIVEN** an `Expression` or `Contributor` with one or more attached `SemanticLink` rows (`entity_type="expression"` or `entity_type="contributor"`)
- **WHEN** the `Expression` (or its parent `Work`) or `Contributor` is deleted via ORM session deletion or `DELETE /api/admin/frbr/<entity_type>/<id>`
- **THEN** all `SemanticLink` rows referencing that `(entity_type, entity_id)` MUST be deleted in the same transaction without leaving orphaned rows in `catalog.semantic_links`

#### Scenario: Drift cleanup purges legacy orphaned SemanticLink rows

- **GIVEN** historic `SemanticLink` rows whose `(entity_type, entity_id)` no longer matches a live `Work`, `Expression`, `Manifestation`, or `Contributor`
- **WHEN** `scripts/clean_frbr_meta_drift.py --apply` runs (using single-sourced `WORK_DISALLOWED_META_KEYS` and `MANIFESTATION_DISALLOWED_META_KEYS`)
- **THEN** the script MUST count orphaned `SemanticLink` rows in `--dry-run` mode and delete them in bounded batches in `--apply` mode

### Requirement: Uniform Federation Head Read-Only Enforcement on All SemanticLink Mutations

Every HTTP endpoint that creates, updates, deletes, or triggers background reconciliation of `SemanticLink` records MUST enforce `FEDERATION_HEAD_MODE` read-only protection, and `<SemanticLinks />` MUST delete links through the unified `DELETE /api/semantic-links/<link_id>` endpoint.

#### Scenario: Legacy manifestation semantic-link mutation routes reject writes in Federation Head mode

- **GIVEN** an instance configured with `FEDERATION_HEAD_MODE=true` and an authenticated curator with `write:metadata`
- **WHEN** the client calls `POST /api/manifestations/<id>/semantic-links/relink`, `PATCH /api/manifestations/<id>/semantic-links/<link_id>`, or `DELETE /api/manifestations/<id>/semantic-links/<link_id>`
- **THEN** each route MUST reject the mutation with HTTP `403` and the canonical `FEDERATION_HEAD_READONLY_MESSAGE` without modifying `SemanticLink` rows or enqueuing tasks

#### Scenario: SemanticLinks UI deletes links across all four tiers via unified endpoint

- **GIVEN** `<SemanticLinks />` mounted either with `manifestationId` (`/manifestation/[id]`, `/item/[id]`) or with direct `(entityType, entityId)` (`/work/[id]`, `/expression/[id]`)
- **WHEN** a curator clicks Delete on a link row
- **THEN** the component MUST invoke `DELETE /api/semantic-links/<link_id>` and invalidate both manifestation-scoped and entity-scoped TanStack Query caches

### Requirement: Safe Admin Batch LOD Dispatch Validation and Broker-Outage Behaviour

`POST /api/admin/lod/reconcile` MUST validate request payload bounds before enqueuing Celery tasks and MUST NOT lock `LOD_ACTIVE_TASK_CACHE_KEY` with a synthetic task ID when Celery dispatch fails.

#### Scenario: Invalid batch LOD parameters return HTTP 400

- **GIVEN** an authenticated admin or curator calling `POST /api/admin/lod/reconcile`
- **WHEN** `throttle_delay` is non-numeric or outside `0.0..10.0`, `chunk_size` is non-numeric or outside `1..500`, or `manifestation_ids` is not a list of positive integers (up to `5000` IDs)
- **THEN** the endpoint MUST return HTTP `400` with a structured JSON error and MUST NOT dispatch a Celery task

#### Scenario: Celery broker outage returns HTTP 503 without poisoning active task pointer

- **GIVEN** Valkey/Celery task dispatch raises an exception during `batch_link_catalog_lod_task.delay(...)`
- **WHEN** `POST /api/admin/lod/reconcile` handles the broker error
- **THEN** it MUST NOT call `record_lod_task_dispatched()` with a fake task ID, MUST leave `LOD_ACTIVE_TASK_CACHE_KEY` unlocked so subsequent retries are not blocked by `409 Conflict`, and MUST return HTTP `503`

### Requirement: Context-Keyed DBpedia Caching, Sentinel Negative Cache, Batch Preloading, and Dynamic User-Agent

External LOD clients MUST isolate same-bucket homonym cache entries by corroborating work context, distinguish confirmed lookup misses from transient network errors, preload contributor titles per batch chunk, and emit the live package version in outbound `User-Agent` headers.

#### Scenario: Same-bucket homonymous creators do not collide in Valkey cache

- **GIVEN** two distinct authors with the same normalized name and `"literature"` domain bucket but different `work_titles`
- **WHEN** `DBpediaClient.resolve_person()` resolves Author A followed by Author B
- **THEN** their cache keys MUST incorporate a deterministic `work_titles` context fingerprint so Author B is evaluated against Author B's works rather than inheriting Author A's cached URI

#### Scenario: Confirmed lookup miss uses sentinel negative cache while transient HTTP error is not cached

- **GIVEN** an external LOD lookup (`DBpediaClient`, `GeoNamesClient`, or `WordNetClient`)
- **WHEN** upstream responds cleanly with zero qualifying matches
- **THEN** the client MUST cache a sentinel miss marker (preventing repeated upstream queries during the negative-cache TTL) and return `None`
- **AND WHEN** upstream fails with a transient `RequestException` / HTTP 5xx timeout
- **THEN** the client MUST NOT write a negative-cache entry so subsequent retries can recover immediately

#### Scenario: Batch LOD preloads contributor work titles per chunk and sends dynamic User-Agent

- **GIVEN** `batch_link_catalog_lod()` processing a chunk of manifestations
- **WHEN** contributor links are resolved
- **THEN** contributor `work_titles` MUST be preloaded in a grouped SQL query for the chunk rather than N+1 per-contributor queries, and outbound HTTP headers MUST report `iqoqo/<installed-version>`

### Requirement: Connected-Only Mixed Library Graph LOD Nodes and Modular Graph Layout Math

`GraphService.build_library_graph()` MUST NOT add disconnected floating LOD nodes when non-LOD catalog tiers are active, and `FrbrRelationGraph` layout calculations MUST reside in a dedicated testable helper module.

#### Scenario: Mixed full-library graph omits unanchored fallback LOD nodes

- **GIVEN** a `?mode=library` graph request where `"lod"` and at least one catalog tier (`"work"`, `"expression"`, `"manifestation"`, `"contributor"`, `"item"`, `"series"`, `"map"`) are enabled
- **WHEN** fewer than `lod_quota` accepted `SemanticLink` rows attach to present catalog nodes
- **THEN** `build_library_graph()` MUST include only `SemanticLink` nodes connected to present catalog nodes and MUST only run unanchored fallback `SemanticLink` queries when `"lod"` is the sole active entity filter

#### Scenario: Extracted graph layout module computes deterministic coordinates

- **GIVEN** multi-hop (`1..6`) neighborhood and library graph node/edge payloads
- **WHEN** `frontend/components/graph/graph-layout.ts` computes node positions
- **THEN** radial ring radii, angular distribution, and collision spacing MUST behave identically to `v1.3.0` while keeping `frbr-relation-graph.tsx` focused on rendering and interaction

### Requirement: Single PostgreSQL psycopg v3 Driver Consolidation and Container Budget Update

The backend MUST execute all SQLAlchemy, Alembic, script, and test PostgreSQL connections exclusively through `psycopg` v3 (`postgresql+psycopg://`), removing `psycopg2-binary` and lowering the recorded container image size budget accordingly.

#### Scenario: Bare postgresql URLs normalize to psycopg v3 for SQLAlchemy and Alembic

- **GIVEN** `DATABASE_URL` configured with `postgresql://...` or `postgres://...` (or derived from `POSTGRES_*` environment variables)
- **WHEN** Flask-SQLAlchemy (`app/__init__.py`) or Alembic (`migrations/env.py`) initializes its engine and `scripts/fix_alembic.py` connects
- **THEN** SQLAlchemy/Alembic URLs MUST normalize transparently to `postgresql+psycopg://...`, `scripts/fix_alembic.py` MUST connect via `psycopg` v3 without importing `psycopg2`, `psycopg2-binary` MUST be absent from `pyproject.toml` and `requirements.txt`, and `deploy/image-size-budget.txt` + `docs/RELEASE_PROCESS.md` MUST reflect the reduced image measurement and ceiling
