# multi-series-navigation-and-external-retrieval Specification

## Purpose

Upgrade multi-series FRBR `Work` memberships to support decimal ordering, dynamic per-series `← Previous / Next →` navigation across Work/Manifestation/Item detail pages, an ordered Series Shelf UI with collector progress and inline curation, and automatic non-hallucinating series retrieval from Wikidata, TMDB, OpenLibrary, and BN MARC (`C189`).

## Requirements

### Requirement: Decimal Multi-Series Ordering and Independent Per-Series Prev/Next Navigation

`WorkSeriesMembership` MUST support decimal sequence ordering (`sequence_order`) alongside optional display labels (`volume_label`), and every series membership returned for a `Work` MUST compute `previous_work` and `next_work` strictly within that series container (with `WorkRelation(sequel_to)` fallback when uncontained).

#### Scenario: Work belonging to two series exposes independent Prev/Next neighbors per series

- **GIVEN** `Work W` belonging to `Series A` at `sequence_order=2.0` (between `A1` and `A3`) and `Series B` at `sequence_order=1.5` (between `B1` at `1.0` and `B2` at `2.0`)
- **WHEN** a client requests `GET /api/works/<W>` or `GET /api/works/<W>/series`
- **THEN** `series_memberships` MUST return two distinct entries with `previous_work=A1`/`next_work=A3` for `Series A` and `previous_work=B1`/`next_work=B2` for `Series B`, preserving decimal sort order (`1.0 < 1.5 < 2.0`)

#### Scenario: Uncontained Work with `sequel_to` relation exposes fallback predecessor/successor links

- **GIVEN** `Work W2` linked to `Work W1` via confirmed `WorkRelation(source_work_id=W2, target_work_id=W1, relation_type="sequel_to")` with no shared series container
- **WHEN** `GET /api/works/<W2>` resolves
- **THEN** `related_sequence_links` MUST include `W1` under `predecessors` (and `W2` under `successors` for `W1`)

### Requirement: Ordered Series Shelf API, Inline Curation, and Scoped RDF Serialization

Series `Work` pages MUST expose a paginated ordered entry list (`GET /api/works/<series_id>/series-entries`) with ownership/reading/wishlist annotations, support curator reordering (`PATCH /api/works/<series_id>/series-entries/reorder`) guarded by `WRITE_METADATA` and `FEDERATION_HEAD_MODE`, and emit non-colliding `schema:CreativeWorkSeries` / `schema:ListItem` RDF triples.

#### Scenario: Curator fetches ordered Series Shelf and reorders entries

- **GIVEN** a series container `Work` with member works across decimal positions
- **WHEN** a user views `GET /api/works/<series_id>/series-entries?limit=24&offset=0`
- **THEN** entries MUST return in ascending `(sequence_order, work_id)` order with `user_owns`, `work_reading_status`, `in_wishlist`, and aggregate owned/read totals
- **AND WHEN** a curator submits `PATCH /api/works/<series_id>/series-entries/reorder` (with `FEDERATION_HEAD_MODE=false`)
- **THEN** sequences MUST update atomically and record `EntityAuditLog` provenance

### Requirement: Multi-Provider Non-Hallucinating External Series Retrieval

The system MUST retrieve series titles and ordinal positions from Wikidata (`P179`/`P1545`/`P155`/`P156`), TMDB (`belongs_to_collection` / `/collection/{id}`), and OpenLibrary/BN MARC (`490`/`830`) across ingest hints, a pluggable `"series"` `C176` Nightly ETL plugin, and `POST /api/works/<id>/series/fetch`, without overwriting `source="manual"` links or fabricating missing series data.

#### Scenario: Automated series fetch attaches external series without overwriting manual edits

- **GIVEN** a `Work` with a Wikidata QID or TMDB movie ID and an existing `source="manual"` series link in `Series X`
- **WHEN** `POST /api/works/<id>/series/fetch` (or the `C176` `"series"` ETL plugin within `budget_seconds`) discovers `Series Y` ordinal `3` from Wikidata/TMDB
- **THEN** the service MUST fetch via SSRF-safe HTTP (`safe_get`), record raw payload snapshots in `C160` Metadata Lake when available, create or reuse `Series Y` and attach `(work_id, series_y_id, sequence_order=3.0, source="wikidata"|"tmdb")`, leave `Series X` (`source="manual"`) untouched, and silently skip series creation when providers return no match
