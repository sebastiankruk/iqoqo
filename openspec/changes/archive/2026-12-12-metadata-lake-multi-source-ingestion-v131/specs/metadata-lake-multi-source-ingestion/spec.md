# metadata-lake-multi-source-ingestion Specification

## Purpose

Provide a durable PostgreSQL JSONB raw metadata staging layer (`catalog.raw_metadata_snapshots`) that stores deduplicated third-party provider payloads with FRBR links so external importers and nightly ETL jobs can audit and replay normalization without external network requests.

## ADDED Requirements

### Requirement: Idempotent Raw Metadata Snapshot Persistence

`MetadataLakeService` MUST persist raw third-party metadata payloads into `catalog.raw_metadata_snapshots` using SHA-256 deduplication, secret sanitization, and non-blocking error isolation.

#### Scenario: Repeated identical payload deduplicates cleanly and strips secrets

- **GIVEN** an ingestion or importer response from a provider (`source`, `external_id`, `payload`) containing transient secret headers or credentials
- **WHEN** `record_snapshot()` runs twice with identical sanitized payload content
- **THEN** sensitive credential/auth fields MUST be stripped prior to storage, only one `(source, external_id, payload_sha256)` row MUST exist with updated `last_seen_at`, and transient lake storage failures MUST NOT fail foreground barcode scans

#### Scenario: FRBR entity merge reparents linked metadata snapshots

- **GIVEN** a `Work` or `Manifestation` merged via `frbr_merge` that has linked `RawMetadataSnapshot` rows
- **WHEN** consolidation executes
- **THEN** `RawMetadataSnapshot.work_id` and `RawMetadataSnapshot.manifestation_id` MUST repoint cleanly to the surviving entity without violating foreign keys

### Requirement: Zero-Egress Snapshot Inspection and Replay

Custodians MUST be able to browse staged snapshots using SQL-paginated filters and replay normalization from stored payloads without issuing outbound HTTP requests.

#### Scenario: Paginated listing and dry-run replay

- **GIVEN** an authorized custodian holding `PermissionName.WRITE_METADATA`
- **WHEN** they query `GET /api/admin/metadata-lake?source=...&limit=20&offset=0` or trigger `POST /api/admin/metadata-lake/<id>/replay`
- **THEN** listing MUST enforce database-level `LIMIT`/`OFFSET` pagination, replay MUST normalize FRBR metadata strictly from the stored JSONB `payload` without network egress, and callers lacking `PermissionName.WRITE_METADATA` MUST receive HTTP `403`
