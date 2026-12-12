## Context

See `proposal.md` for motivation. Both `C161` (Goodreads/Discogs importers) and `C176` (nightly ETL + offline scan stub enrichment) depend on a unified raw-payload staging store so imported rows and provider lookups are traceable, replayable, and insulated from upstream provider outages or parser upgrades.

## Goals / Non-Goals

**Goals:**

- Store unmodified external metadata JSON payloads inside PostgreSQL (`catalog.raw_metadata_snapshots`) with zero extra DB containers and full ACID backup parity.
- Guarantee deduplicated storage via `(source, external_id, payload_sha256)`, automated secret scrubbing, and complete `frbr_merge.py` FK coverage (`tests/test_frbr_merge_coverage.py`).

**Non-Goals:**

- Introducing MongoDB/FerretDB or external object storage dependencies for raw metadata snapshots.
- Replacing normalized FRBR tables (`Work`, `Expression`, `Manifestation`) as the primary query model.

## Decisions

1. **PostgreSQL JSONB Staging Model & Linear Migration (`v1_3_1_metadata_lake_snapshots`):**
   - Revision ID `v1_3_1_metadata_lake_snapshots` (`30 <= 32` chars) chaining off `v1_2_0_item_physical_location`.
   - `RawMetadataSnapshot` in `app/db/core.py` (`catalog` schema on PG, `None` on SQLite): `id`, `source` (`String(64)`), `external_id` (`String(255)`), `identifier_norm` (`String(64)`, nullable), `media_category` (`String(64)`, nullable), `schema_version` (`String(16)`, default `"1.0"`), `payload` (`sa.JSON().with_variant(JSONB, "postgresql")`), `payload_sha256` (`String(64)`), `fetched_at`, `last_seen_at`, `manifestation_id` (`FK catalog.manifestations.id ON DELETE SET NULL`), `work_id` (`FK catalog.works.id ON DELETE SET NULL`).
   - Unique index on `(source, external_id, payload_sha256)` + indexes on `identifier_norm`, `manifestation_id`, `work_id`.
   - Register `(RawMetadataSnapshot, "work_id")` and `(RawMetadataSnapshot, "manifestation_id")` in `app/core/frbr_merge.py:REFPOINTS_BY_TIER` so `tests/test_frbr_merge_coverage.py` passes cleanly.
2. **Secret Scrubbing & Non-Blocking Recording (`app/core/metadata_lake_service.py`):**
   - Deep-scrub keys matching credential/header patterns (`api_key`, `apikey`, `token`, `secret`, `password`, `authorization`, `cookie`) before canonical JSON serialization (`sort_keys=True`) and SHA-256 hashing.
   - Wrap live `IngestService` capture calls so DB errors inside snapshot logging emit a warning without breaking interactive `/scan` or `/lookup`.
3. **Zero-Egress Replay (`replay_snapshot`) & Custodian API:**
   - Replay feeds sanitized raw `payload` directly into the provider-specific normalizer / `IngestService` gap-filler (`_provenance` tracked) with zero outbound HTTP calls.
   - `GET /api/admin/metadata-lake` enforces SQL `LIMIT`/`OFFSET` pagination (max page size `100`).

## Risks / Trade-offs

- **Risk:** JSONB storage growth if identical provider responses are stored repeatedly on re-scans. → **Mitigation:** Canonicalized `(source, external_id, payload_sha256)` deduplication updates `last_seen_at` in place when payload bytes are unchanged.
- **Risk:** Failing `tests/test_frbr_merge_coverage.py` if new FK columns on `Work`/`Manifestation` lack merge mappings. → **Mitigation:** Add `RawMetadataSnapshot` directly into `REFPOINTS_BY_TIER["work"]` and `REFPOINTS_BY_TIER["manifestation"]`.
