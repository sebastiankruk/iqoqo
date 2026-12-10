## 1. Schema, Per-Series Navigation & Scoped RDF

- [ ] 1.1 Extend `WorkSeriesMembership` (`app/db/contributions.py`) with `sequence_order` (`Numeric(10, 3)`), `volume_label`, `source`, `external_series_id`, and composite index `(series_work_id, sequence_order, work_id)` via linear Alembic migration `v1_4_0_series_decimal_order` (`len(revision) <= 32`) backfilling from integer `sequence`, verified via migration & `flask db heads` single-head test
- [ ] 1.2 Implement `app/core/series_service.py` computing dynamic per-series `previous_work`/`next_work` neighbors (with `WorkRelation(sequel_to)` fallback) and paginated series shelf listings; update `GET /api/works/<id>`, `GET`/`POST /api/works/<id>/series`, `GET /api/works/<series_id>/series-entries`, `PATCH /api/works/<series_id>/series-entries/reorder` (`WRITE_METADATA`, `FEDERATION_HEAD_MODE`, `EntityAuditLog`), and `app/api/docs.py`
- [ ] 1.3 Update RDF/JSON-LD (`app/core/frbr_service.py`), graph edge payloads (`app/core/graph_service.py`), and `docs/ontology/iqoqo.ttl` + `docs/ontology/iqoqo-shapes.ttl` to emit `schema:CreativeWorkSeries` and scoped `schema:ListItem` (`schema:previousItem`/`schema:nextItem`), passing `make sync-ontology` and RDF/SHACL tests

## 2. Multi-Provider External Series Retrieval & Nightly ETL Plugin

- [ ] 2.1 Implement SSRF-safe series extractors in `app/core/series_enrichment_service.py`, `app/utils/tmdb.py` (`belongs_to_collection` + `/collection/{id}`), and `app/utils/isbn.py` (OpenLibrary `series` + BN MARC `490`/`830`), plus Wikidata (`P179`/`P1545`/`P155`/`P156`) resolver preserving `source="manual"` links and staging raw payloads into `C160` Metadata Lake when present
- [ ] 2.2 Wire lightweight series hints into `app/core/ingest.py`, register the time-boxed `"series"` plugin (`run_series_enrichment(budget_seconds, ...)`) in the `C176` Nightly ETL orchestrator, and add `POST /api/works/<id>/series/fetch` (`WRITE_METADATA`, `FEDERATION_HEAD_MODE`), verified in `tests/test_series_navigation_and_enrichment.py`

## 3. Frontend Series Navigation, Series Shelf & Verification

- [ ] 3.1 Build `SeriesNavigationBar` (`/work/[id]`, `/manifestation/[id]`, `/item/[id]`) and `SeriesShelfSection` (ordered entries, owned/read/wishlist badges, completion bar, inline curator add/reorder/remove & `"Fetch Series Info"`) with EN/PL translations and `help-articles.ts` updates
- [ ] 3.2 Add Vitest tests (`series-navigation-bar.test.tsx`, `series-shelf-section.test.tsx`, `work-detail-client.test.tsx`) and Playwright E2E multi-series `Prev / Next` & curator reorder tests, then run `IQOQO_AI_MODE=1 make lint`, `IQOQO_AI_MODE=1 make test-parallel`, and `IQOQO_AI_MODE=1 make secret-scan`
