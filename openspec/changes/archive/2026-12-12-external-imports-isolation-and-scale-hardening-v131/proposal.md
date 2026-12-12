## Why

The `v1.3.1` Principal Code Review (`.context/notes/review/1.3.1/principal-review-release-1.3.1.md`) identified three `🟡 MODERATE` and one `🟢 LOW` finding in `C161` external collection imports (`app/api/imports.py`, `app/core/import_service.py`, `app/core/tasks.py`): `GET /api/imports/tasks/<task_id>` does not verify that `task_id` belongs to `g.user_id`; `fetch_discogs_user_collection()` leaves `requests.RequestException` uncaught (causing `500` errors on upstream timeouts) and fetches only `page=1` (`100` items max); and `preview_import_rows()` executes per-row synchronous SQL queries (up to `10,000` queries for `5,000` CSV rows), matches literal `"none"` Discogs catalog numbers across unrelated vinyl releases, leaves `RawMetadataSnapshot(source="import_preview")` blobs unpurged after task completion, and duplicates `publisher` into `Manifestation.meta`. Hardening these paths makes `C161` tenant-isolated, resilient, and fast on real multi-thousand-item Goodreads and Discogs libraries (`C192` — target `v1.3.1`).

## What Changes

- **Per-User Import Task Ownership Isolation (`🔒 🟡 MODERATE`):** Persist `import:task_owner:{task_id} -> str(g.user_id)` in cache on `POST /api/imports/commit` (and include `owner_id` in Celery task progress/result payloads as fallback), and enforce caller ownership on `GET /api/imports/tasks/<task_id>` (returning HTTP `404` when queried by any other user).
- **Discogs Transport Error Handling & Multi-Page Collection Pagination (`⚙️ 🟡 MODERATE`):** Catch `requests.RequestException` and invalid JSON responses in `fetch_discogs_user_collection()`, raising a structured upstream error mapped to HTTP `502`/`503` JSON responses in `POST /api/imports/preview` (plus OpenAPI spec update), and iterate Discogs collection pages `page=1..pagination.pages` (`per_page=100`, SSRF-checked via `is_safe_url()`) up to `max_rows`.
- **Batched Preview SQL Prefetch, Placeholder Catalog# Filtering, Preview Snapshot Cleanup & Canonical Publisher Storage (`⚙️ 🟡 MODERATE` + `🏗️ 🟢 LOW`):**
  - Replace N+1 per-row `_find_matching_manifestation()` calls in `preview_import_rows()` with chunked `IN (...)` batch prefetching (`<= 500` values per chunk) for ISBNs, non-placeholder catalog numbers, and `(Work.title, Manifestation.format)` pairs.
  - Ignore placeholder catalog numbers (`"none"`, `"n/a"`, `"na"`, `"-"`, `"null"`, case-insensitive) during Discogs parsing/matching so catalog-less releases never collide.
  - Delete `RawMetadataSnapshot(source="import_preview", external_id=f"{user_id}:{preview_id}")` staging rows (plus stale `import_preview` rows older than `PREVIEW_TTL_SECONDS`) when `import_external_collection_task` finishes, exclude `source == "import_preview"` from `GET /api/admin/metadata-lake` unless `source=import_preview` is explicitly requested, and stop mirroring `"publisher"` into `Manifestation.meta` during import creation.

## Capabilities

### New Capabilities

- `external-imports-isolation-and-scale-hardening`: Enforces per-user task status isolation, upstream error resilience and multi-page pagination for Discogs API imports, batched SQL preview matching without `"none"` catalog collisions, and automatic cleanup of transient `import_preview` Metadata Lake blobs (`C192` — target `v1.3.1`).

### Modified Capabilities

<!-- None -->

## Impact

- Backend API & Services: `app/api/imports.py`, `app/core/import_service.py`, `app/core/tasks.py`, `app/api/admin.py`, `app/api/docs.py`
- Tests: `tests/test_external_imports.py`, `tests/test_metadata_lake.py`
