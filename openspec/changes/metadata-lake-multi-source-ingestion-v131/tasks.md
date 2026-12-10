## 1. Database Model, Migration & FRBR Merge Coverage (`app/db/`, `migrations/`, `app/core/frbr_merge.py`)

- [ ] 1.1 Add `RawMetadataSnapshot` (`catalog.raw_metadata_snapshots`) to `app/db/core.py` and create linear Alembic migration `migrations/versions/v1_3_1_metadata_lake_snapshots.py` (`down_revision="v1_2_0_item_physical_location"`, `len(revision) == 30 <= 32`); verify upgrade and downgrade cycles
- [ ] 1.2 Register `RawMetadataSnapshot.work_id` and `RawMetadataSnapshot.manifestation_id` in `app/core/frbr_merge.py` (`REFPOINTS_BY_TIER`) and verify `tests/test_frbr_merge_coverage.py` and `tests/test_frbr_merge_integrity.py` pass

## 2. Metadata Lake Service, Ingestion Capture & Custodian Replay (`app/`, `scripts/`)

- [ ] 2.1 Implement `MetadataLakeService` (`app/core/metadata_lake_service.py`) with secret scrubbing, SHA-256 `(source, external_id, payload_sha256)` idempotent upsert, non-blocking `IngestService` capture hooks (`app/core/ingest.py`), and zero-egress `replay_snapshot()`; verify via Pytest unit tests
- [ ] 2.2 Add SQL-paginated `GET /api/admin/metadata-lake` and `POST /api/admin/metadata-lake/<id>/replay` (`PermissionName.WRITE_METADATA`, OpenAPI `app/api/docs.py`) plus CLI `scripts/replay_metadata_lake.py` (`--dry-run`, `--source`, `--limit`); verify via Pytest RBAC, pagination, and replay tests

## 3. Full Verification

- [ ] 3.1 Run `IQOQO_AI_MODE=1 make lint`, `IQOQO_AI_MODE=1 make test-parallel`, and `IQOQO_AI_MODE=1 make secret-scan` and confirm zero errors
