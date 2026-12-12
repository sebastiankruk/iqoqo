## 1. Per-User Task Isolation & Discogs Multi-Page / Transport Resilience

- [x] 1.1 Bind `import:task_owner:{task_id}` in cache on `POST /api/imports/commit` (`app/api/imports.py`) and include `owner_id` in `import_external_collection_task` progress/result metadata (`app/core/tasks.py`), enforcing `404` on cross-user `GET /api/imports/tasks/<task_id>` polling; verify with a two-user isolation test in `tests/test_external_imports.py`
- [x] 1.2 Add `ExternalImportUpstreamError` handling (`502`/`503` JSON response + OpenAPI response entry in `app/api/docs.py`) and multi-page (`page=1..pages` up to `max_rows`) SSRF-checked pagination to `fetch_discogs_user_collection()` (`app/core/import_service.py`, `app/api/imports.py`), verified via mocked multi-page and timeout tests in `tests/test_external_imports.py`

## 2. Batched Preview SQL Prefetch, Catalog# Hygiene & Staging Cleanup

- [x] 2.1 Normalize placeholder catalog numbers (`"none"`, `"n/a"`, `"-"`, `"null"`) to `None`, replace per-row SQL lookups in `preview_import_rows()` with chunked `IN (...)` batch prefetching, and remove redundant `Manifestation.meta["publisher"]` writes in `app/core/import_service.py`; verify query-count bound and `"none"` non-collision in `tests/test_external_imports.py`
- [x] 2.2 Purge `RawMetadataSnapshot(source="import_preview")` staging blobs (and expired `import_preview` rows) after commit in `app/core/import_service.py` / `app/core/tasks.py`, exclude `source == "import_preview"` by default in `GET /api/admin/metadata-lake` (`app/api/admin.py`), and verify in `tests/test_external_imports.py` & `tests/test_metadata_lake.py`

## 3. Verification

- [x] 3.1 Run `IQOQO_AI_MODE=1 pytest tests/test_external_imports.py tests/test_metadata_lake.py`, `IQOQO_AI_MODE=1 make lint`, and `IQOQO_AI_MODE=1 make secret-scan` with zero errors
