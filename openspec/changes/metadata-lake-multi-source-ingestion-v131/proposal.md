## Why

External provider lookups (Google Books, Open Library, Biblioteka Narodowa, Discogs, MusicBrainz, TMDB, BGG, Rebrickable, Allegro, OpenCollections) currently discard raw API responses after initial FRBR extraction. Without a durable raw-payload staging layer, parser improvements cannot be replayed offline, bulk importers lack unified provenance (`C161`), and scheduled nightly ETL (`C176`) cannot re-normalize historical payloads without repeating outbound API calls (`C160` — target `v1.3.1`).

## What Changes

- Add PostgreSQL JSONB raw-payload staging table `catalog.raw_metadata_snapshots` (`RawMetadataSnapshot` in `app/db/core.py`) via single linear Alembic migration `v1_3_1_metadata_lake_snapshots` (`len == 30 <= 32`) with SHA-256 content deduplication and `frbr_merge.py` FK reparenting coverage.
- Add `MetadataLakeService` (`app/core/metadata_lake_service.py`) providing idempotent `record_snapshot()` (stripping sensitive auth/key fields), non-blocking capture hooks in `IngestService` (`app/core/ingest.py`), and zero-egress `replay_snapshot()` re-normalization.
- Expose SQL-paginated custodian endpoints (`GET /api/admin/metadata-lake`, `POST /api/admin/metadata-lake/<id>/replay`, OpenAPI `app/api/docs.py`) gated by `PermissionName.WRITE_METADATA` plus CLI helper `scripts/replay_metadata_lake.py`.

## Capabilities

### New Capabilities

- `metadata-lake-multi-source-ingestion`: PostgreSQL JSONB raw metadata snapshot staging, SHA-256 deduplication, ingestion capture, FRBR merge reparenting, and zero-egress replay normalization.

### Modified Capabilities

<!-- None -->

## Impact

- Database: `app/db/core.py`, `migrations/versions/v1_3_1_metadata_lake_snapshots.py`, `app/core/frbr_merge.py`, `tests/test_frbr_merge_coverage.py`
- Backend: `app/core/metadata_lake_service.py`, `app/core/ingest.py`, `app/api/admin.py`, `app/api/docs.py`, `scripts/replay_metadata_lake.py`
- Tests: Pytest migration, SHA-256 idempotency, secret sanitization, SQL pagination, FRBR merge coverage, and dry-run/apply replay tests
