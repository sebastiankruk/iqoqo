## Why

Collectors migrating existing book or vinyl/CD libraries from Goodreads or Discogs cannot import their owned shelves, reading history, ratings, or pressings in bulk into iqoqo's FRBR hierarchy with safe dry-run previews and duplicate protection (`C161` — target `v1.3.1`).

## What Changes

- Add `ImportService` (`app/core/import_service.py`), REST endpoints (`POST /api/imports/preview`, `POST /api/imports/commit`, `GET /api/imports/tasks/<task_id>` in `app/api/imports.py`, OpenAPI `app/api/docs.py`), and async Celery worker task `import_external_collection_task` (`app/core/tasks.py`).
- Support Goodreads CSV exports (ISBN-13/10 + title/author resolution, `Exclusive Shelf` -> `read`/`currently-reading`/`to-read` vs optional `UserWorkIntent` wishlist, `Date Read`, `Bookshelves` tags, `My Rating`) and Discogs CSV/API collections (Discogs `release_id`, catalog number, barcode, canonical `MediaFormat`, `CollectionFolder` -> `physical_location` / tag), persisting every raw row into `C160` `RawMetadataSnapshot`.
- Enforce CSV size/row caps (`<= 10 MB`, `<= 5,000` rows), formula-injection sanitization, `FEDERATION_HEAD_MODE` write blocking, `skip_owned` duplicate protection, and a guided 3-step `/import` wizard (`frontend/app/import/page.tsx`) with sentence-case Polish localization.

## Capabilities

### New Capabilities

- `goodreads-discogs-owned-items-import`: Two-phase preview-and-commit Goodreads and Discogs collection importer mapped to FRBR tiers via `RawMetadataSnapshot`.

### Modified Capabilities

<!-- None -->

## Impact

- Backend: `app/core/import_service.py`, `app/api/imports.py`, `app/core/tasks.py`, `app/api/__init__.py`, `app/api/docs.py`
- Frontend: `frontend/app/import/page.tsx`, `frontend/lib/api/`, `frontend/components/dashboard/navbar.tsx` (or `/collection`/`/profile` link), `frontend/messages/en.json`, `frontend/messages/pl.json`
- Tests: Pytest CSV/API parsing, formula neutralization, `C160` snapshot creation, FRBR tier purity, duplicate idempotency, RBAC/`FEDERATION_HEAD_MODE` tests; Vitest `/import` wizard tests; Playwright E2E flow
