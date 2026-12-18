## Context

See `proposal.md` for motivation. `app/db/contributions.py` already defines `WorkSeriesMembership(work_id, series_work_id, sequence)` (added in `v0_8_4_work_series_memberships.py`), and `app/api/works.py` exposes `GET`/`POST`/`DELETE /api/works/<id>/series` (syncing legacy `WorkPart`). `app/utils/tmdb.py`, `app/utils/isbn.py`, and `app/core/lod_linking_service.py` fetch external metadata but ignore series attributes (`P179`, `belongs_to_collection`, MARC `490`/`830`).

## Goals / Non-Goals

**Goals:**

- Support fractional reading/release positions (`0.5`, `1.5`, etc.) and human-readable `volume_label` strings without breaking existing integer `sequence` readers.
- Compute independent `previous_work` and `next_work` neighbors scoped per `series_work_id`, with `WorkRelation(sequel_to)` fallback when ungrouped.
- Retrieve series memberships across books, movies, TV, board games, and comics via Wikidata, TMDB, and OpenLibrary/BN MARC while strictly preserving manual curator edits and staging raw responses in `C160` Metadata Lake.
- Integrate cleanly as a time-boxed `"series"` plugin inside the `C176` Nightly ETL orchestrator.

**Non-Goals:**

- Replacing `WorkPart` (box-set physical containment `F15`) with `WorkSeriesMembership` — `WorkPart` continues serving physical anthology/box-set parts while `WorkSeriesMembership` serves conceptual series ordering.
- Guessing or hallucinating series relationships via LLM fabrication when external authoritative providers return no match.

## Decisions

1. **Backwards-Compatible Decimal Column Migration (`v1_4_0_series_decimal_order`):**
   - **Choice:** Add `sequence_order = Numeric(10, 3)` (backfilled from `sequence`), `volume_label = String(64)`, `source = String(50)` (default `"manual"`), and `external_series_id = String(255)` on `catalog.work_series_memberships`, keeping integer `sequence` populated as `int(sequence_order)` on writes. Migration revision ID `"v1_4_0_series_decimal_order"` is 27 chars (`<= 32`).
   - **Rationale:** Preserves backward compatibility with `AdminFrbr` or existing exports reading `sequence` while enabling exact fractional sorting (`(sequence_order ASC, work_id ASC)`).
2. **Dynamic Per-Series Prev/Next vs Stored `prev_work_id`/`next_work_id`:**
   - **Choice:** Compute `previous_work` and `next_work` dynamically per `series_work_id` via SQL window/neighbor lookup indexed on `(series_work_id, sequence_order, work_id)` rather than maintaining brittle doubly-linked FKs on rows.
   - **Rationale:** Inserting a novella `#1.5` or deleting a duplicate work never leaves stale pointer chains; a single indexed lookup computes neighbors cleanly across N series.
3. **Scoped RDF Modeling for Multi-Series Works (`app/core/frbr_service.py`, `docs/ontology/`):**
   - **Choice:** Emit `schema:CreativeWorkSeries` on series `Work` IRIs, `schema:isPartOf` + `schema:position` on member Works, and scoped `schema:ListItem` nodes (`<series_uri>#entry-<work_id>`) carrying `schema:item`, `schema:position`, `schema:previousItem`, and `schema:nextItem`.
   - **Rationale:** Putting `schema:previousItem` directly on `work_uri` would scramble predecessors/successors when a book belongs to two series (e.g., *Cosmere* vs *Mistborn*). Scoped `ListItem` nodes preserve pure semantic clarity.
4. **Multi-Provider Retrieval Priority & Precedence (`app/core/series_enrichment_service.py`):**
   - **Choice:** Query providers via `safe_get()` in deterministic preference: (a) **Wikidata** (`P179` series + `P1545` qualifier + `P155`/`P156`, resolved via existing `SemanticLink` QID, DBpedia-to-Wikidata sameAs, or identifier/title match), (b) **TMDB** (`/movie/{tmdb_id}` -> `belongs_to_collection` -> `/collection/{id}` parts sorted by `release_date`), (c) **OpenLibrary / BN MARC** (`series`, MARC `490`/`830` `$a`/`$v`). Never modify or delete rows with `source == "manual"`.
   - **Rationale:** Covers all major media types in iqoqo (books, movies, TV, board games, video games) with deterministic provenance.

## Risks / Trade-offs

- **Risk:** Ambiguous series name collisions (e.g., two unrelated series named `"Foundation"` or `"Origins"` across media types). → **Mitigation:** Match existing series `Work` containers by `(external_series_id)` first, then normalized title scoped by compatible `Expression.content_type` bucket before creating a new Series `Work`.
- **Risk:** Rate limits on Wikidata/TMDB during nightly batch enrichment. → **Mitigation:** Implement `C176`-compatible `run_series_enrichment(budget_seconds, ...)` using SQL keyset cursors, `meta["series_checked_at"]` cooldown stamps (`30d`), and `time.monotonic()` deadline enforcement.
