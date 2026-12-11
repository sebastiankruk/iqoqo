# external-imports-isolation-and-scale-hardening Specification

## Purpose

Enforce per-user tenant isolation on asynchronous import task polling, resilient multi-page Discogs collection fetching, batched SQL preview matching free of placeholder catalog-number collisions, and automatic cleanup of temporary `import_preview` staging snapshots (`C192`).

## ADDED Requirements

### Requirement: Per-User Tenant Isolation on Import Task Status Polling

`GET /api/imports/tasks/<task_id>` MUST allow only the authenticated user who dispatched the import commit task to inspect its progress or result summary.

#### Scenario: Another authenticated user cannot read a foreign import task

- **GIVEN** User A commits an import preview via `POST /api/imports/commit` and receives `task_id`
- **WHEN** authenticated User B (also holding `write:item` permission) calls `GET /api/imports/tasks/<task_id>`
- **THEN** the endpoint MUST return HTTP `404` without exposing User A's import counts, status, or error messages

### Requirement: Resilient Multi-Page Discogs API Collection Retrieval

When previewing a `discogs_api` import, the backend MUST paginate across multiple Discogs collection pages up to the configured row ceiling and MUST translate upstream network or HTTP transport failures into structured `502`/`503` JSON responses rather than unhandled `500` errors.

#### Scenario: Discogs collection with more than 100 releases paginates beyond page 1

- **GIVEN** a Discogs user collection whose page 1 response reports `pagination.pages > 1`
- **WHEN** `POST /api/imports/preview` fetches `source="discogs_api"`
- **THEN** the importer MUST fetch subsequent SSRF-validated pages until all releases or `max_rows` are collected

#### Scenario: Upstream Discogs timeout or connection error returns structured 502 or 503

- **GIVEN** `api.discogs.com` times out or raises a transport error during `POST /api/imports/preview`
- **WHEN** the endpoint handles the failure
- **THEN** it MUST return a structured JSON error with HTTP `502` or `503` instead of an unhandled `500` exception

### Requirement: Batched Preview Matching, Placeholder Catalog Number Filtering, and Staging Snapshot Cleanup

Import dry-run previews MUST classify rows using batched SQL lookups rather than per-row queries, MUST ignore placeholder catalog numbers (`"none"`, `"n/a"`, `"-"`) during deduplication, MUST NOT duplicate `publisher` into `Manifestation.meta`, and MUST purge `source="import_preview"` staging rows after commit while hiding them from unfiltered admin Metadata Lake listings.

#### Scenario: Catalog-less Discogs releases with `"none"` catalog numbers do not collide

- **GIVEN** an existing `Manifestation` and an incoming Discogs import row with a distinct title whose `Catalog#` column is `"none"` or `"N/A"`
- **WHEN** the import is previewed and committed
- **THEN** the importer MUST treat the placeholder catalog number as empty (`None`) and MUST NOT match unrelated releases by `catalog_number == "none"`

#### Scenario: Completed import commit purges transient `import_preview` Metadata Lake snapshot

- **GIVEN** a preview staged in Valkey and `catalog.raw_metadata_snapshots` (`source="import_preview"`)
- **WHEN** `import_external_collection_task` finishes committing the preview (or when an admin lists `GET /api/admin/metadata-lake` without `source=import_preview`)
- **THEN** the committed `import_preview` staging snapshot MUST be deleted, stale expired `import_preview` blobs MUST be purged, and unfiltered admin Metadata Lake queries MUST exclude `source="import_preview"` rows
