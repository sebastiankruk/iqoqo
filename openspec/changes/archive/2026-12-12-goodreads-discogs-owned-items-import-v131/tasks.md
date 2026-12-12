## 1. Import Service, Metadata Lake Staging & Celery Task (`app/`)

- [x] 1.1 Implement Goodreads CSV and Discogs CSV/API parsers + formula sanitization + FRBR dry-run classifier in `app/core/import_service.py` storing raw rows in `MetadataLakeService` (`C160`); verify with unit tests on Goodreads and Discogs fixture CSVs
- [x] 1.2 Implement `POST /api/imports/preview`, `POST /api/imports/commit`, and `GET /api/imports/tasks/<task_id>` in `app/api/imports.py` (`PermissionName.WRITE_ITEM`, `FEDERATION_HEAD_MODE` guard, OpenAPI `app/api/docs.py`) + `import_external_collection_task` in `app/core/tasks.py` mapping FRBR tiers, `ItemStatusLog`, `SocialFeedback`, `UserWorkIntent`, and `skip_owned` deduplication; verify via Pytest RBAC, idempotency, and task tests

## 2. Frontend Guided Import Wizard (`frontend/`)

- [x] 2.1 Build 3-step `/import` wizard (`frontend/app/import/page.tsx`) with source selector, options (`skip_owned`, `to-read` as wishlist, visibility), dry-run summary table, async progress bar, navigation links, and EN + sentence-case PL strings in `frontend/messages/{en,pl}.json`; verify with Vitest unit tests
- [x] 2.2 Add Playwright E2E test verifying CSV preview, duplicate detection, and async commit into `/collection`

## 3. Full Verification

- [x] 3.1 Run `IQOQO_AI_MODE=1 make lint`, `IQOQO_AI_MODE=1 make test-parallel`, and `IQOQO_AI_MODE=1 make secret-scan` and confirm zero errors
