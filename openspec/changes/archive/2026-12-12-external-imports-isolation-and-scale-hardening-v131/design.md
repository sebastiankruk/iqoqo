## Context

`C161` added Goodreads CSV, Discogs CSV, and Discogs API owned-items import with non-mutating dry-run previews (`POST /api/imports/preview`), async Celery commits (`POST /api/imports/commit`), and task polling (`GET /api/imports/tasks/<task_id>`). During pretest hardening, `RawMetadataSnapshot(source="import_preview")` was added as a durable cross-worker fallback alongside Valkey `cache`. The `v1.3.1` Principal Code Review highlighted four remaining security, scalability, and data-hygiene gaps before large real-world imports hit production.

## Goals / Non-Goals

**Goals:**

- Guarantee User B cannot read User A's import task status, counts, or error messages via `GET /api/imports/tasks/<task_id>`.
- Return clean HTTP `502`/`503` JSON errors when Discogs API times out or errors, and fetch multi-page Discogs collections beyond 100 items up to `max_rows`.
- Reduce `preview_import_rows()` SQL query count from `O(N)` (`<= 10,000` queries for `5,000` rows) to `O(chunks)` (`~10–30` chunked `IN` queries), prevent `Catalog# = "none"` false merges, purge transient `import_preview` blobs after commit, and keep `Manifestation.publisher` single-sourced on its relational column.

**Non-Goals:**

- Changing the `/import` frontend 3-step wizard UX or introducing new database schema migrations.

## Decisions

1. **Dual-Layer Task Ownership Binding (`app/api/imports.py`, `app/core/tasks.py`):**
   - On `POST /api/imports/commit`, store `cache.set(f"import:task_owner:{task_id}", str(g.user_id), timeout=86400)`.
   - Inside `import_external_collection_task`, include `"owner_id": str(user_id)` in both `update_state(state="PROGRESS", meta=...)` and the final returned summary dict.
   - On `GET /api/imports/tasks/<task_id>`, check `owner = cache.get(f"import:task_owner:{task_id}")` and `info_or_result.get("owner_id")`; if an owner record exists and does not match `str(g.user_id)` (or if `owner is None` and the task state is `PENDING` with no owner binding), return HTTP `404` (`{"success": False, "data": None, "error": "Import task not found", "code": 404}`), stripping internal `"owner_id"` before serializing client data.
2. **Discogs Transport Resilience & Bounded Multi-Page Fetch (`app/core/import_service.py`, `app/api/imports.py`, `app/api/docs.py`):**
   - Introduce `ExternalImportUpstreamError(RuntimeError)` (with `status_code: int = 502`). Catch `requests.Timeout` -> `ExternalImportUpstreamError(..., status_code=504/503)` and `requests.RequestException` / `ValueError` JSON decode failure -> `ExternalImportUpstreamError(..., status_code=502)`. Catch `ExternalImportUpstreamError` in `preview_external_import()` and return structured JSON with its HTTP status code (documented in `app/api/docs.py`).
   - Raise default `max_rows` on `fetch_discogs_user_collection()` to `min(MAX_IMPORT_ROWS, 1000)` (caller-overridable) and loop `page = 1..total_pages` (`per_page=100`, reading `payload.get("pagination", {}).get("pages", 1)`) while `len(releases) < max_rows`, validating `is_safe_url(url)` on each page.
3. **Chunked Bulk Matching & Catalog# Placeholder Normalization (`app/core/import_service.py`):**
   - Add `_normalize_catalog_number(val: str | None) -> str | None` returning `None` when stripped lowercase value is empty or in `{"none", "n/a", "na", "-", "null", "unknown"}`; apply during Discogs CSV/API row parsing AND inside `_find_matching_manifestation()`.
   - Add `_prefetch_matching_manifestations(rows)` in `preview_import_rows()` querying `Manifestation` in chunks of `500` identifiers for `isbn13.in_(...)`, `catalog_number.in_(...)`, and `(Work.title, Manifestation.format)` via `Work.title.in_(...)`, resolving all 5,000 preview rows from in-memory lookup dicts in constant query count.
4. **Preview Snapshot Lifecycle & Canonical `Manifestation.publisher` (`app/core/import_service.py`, `app/core/tasks.py`, `app/api/admin.py`):**
   - Add `cleanup_import_preview(user_id, preview_id)` deleting `cache.delete(cache_key)`, deleting `RawMetadataSnapshot` where `source == "import_preview"` and `external_id == f"{user_id}:{preview_id}"`, and opportunistically deleting expired `source == "import_preview"` rows with `fetched_at < now - PREVIEW_TTL_SECONDS`; invoke at the end of `commit_import_rows()` / `import_external_collection_task`.
   - In `GET /api/admin/metadata-lake` (`app/api/admin.py`), default to `RawMetadataSnapshot.source != "import_preview"` whenever `request.args.get("source")` is omitted so transient user preview blobs never clutter provider snapshot inspection.
   - Remove `"publisher": row.get("publisher")` from `Manifestation.meta` in `app/core/import_service.py:494` while keeping `Manifestation(publisher=row.get("publisher"))`.

## Risks / Trade-offs

- **Risk:** Multi-page Discogs fetches for huge public collections could hit Discogs rate limits (`60 req/min` authenticated, `25 req/min` unauthenticated). -> **Mitigation:** Cap default API collection fetch at `1,000` releases (`<= 10` requests of `per_page=100`), stop immediately on HTTP `429` with an actionable error advising CSV export or Personal Access Token, and enforce `timeout=10.0` per page.
