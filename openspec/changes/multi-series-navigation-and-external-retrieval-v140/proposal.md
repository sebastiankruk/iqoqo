## Why

Although `WorkSeriesMembership` already supports assigning a single FRBR `Work` to multiple series containers with integer `sequence` numbers, iqoqo lacks decimal ordering (`1.5` novellas, `0.5` prequels), per-series `← Previous` / `Next →` navigation across Work/Manifestation/Item views, an ordered Series Shelf view with collector progress, inline non-admin curator controls, and any automated external series retrieval across books, movies, board games, or comics (`C189` — target `v1.4.0`).

## What Changes

- **Schema & Decimal Ordering (`app/db/contributions.py`, Alembic `v1_4_0_series_decimal_order`):** Extend `catalog.work_series_memberships` with decimal `sequence_order = Numeric(10, 3)` (backfilled from `sequence`), `volume_label`, `source` (`manual | wikidata | tmdb | openlibrary | bn_marc | google_books`), and `external_series_id`, plus composite ordering index `(series_work_id, sequence_order, work_id)`.
- **Dynamic Per-Series Navigation & Series Shelf API (`app/core/series_service.py`, `app/api/works.py`, `app/api/docs.py`, `app/core/frbr_service.py`, `ontology/`):**
  - Compute independent `previous_work` and `next_work` neighbors scoped per `series_work_id` on `GET /api/works/<id>` and `GET /api/works/<id>/series` (with `WorkRelation(sequel_to)` fallback when uncontained), add paginated `GET /api/works/<series_work_id>/series-entries`, support decimal/label/`series_title` auto-resolution on `POST /api/works/<id>/series` + `PATCH /api/works/<series_work_id>/series-entries/reorder`, and emit scoped `schema:CreativeWorkSeries` / `schema:ListItem` RDF/JSON-LD triples (`owl`/`shacl` synced).
- **Multi-Provider External Series Retrieval (`app/core/series_enrichment_service.py`, `app/utils/tmdb.py`, `app/utils/isbn.py`, `app/core/ingest.py`, `C176` ETL plugin):**
  - Query SSRF-safe Wikidata (`P179` part of series, `P1545` series ordinal, `P155`/`P156`), TMDB `/collection/{id}` (`belongs_to_collection`), and OpenLibrary/BN MARC (`490`/`830`) without hallucinating missing data or overwriting `source="manual"` curated memberships, staging raw payloads in `C160` Metadata Lake when present and running across ingestion hints, a pluggable `"series"` job in `C176` Nightly ETL, and on-demand `POST /api/works/<id>/series/fetch`.
- **Frontend Series Navigation & Series Shelf (`frontend/components/work/`, `frontend/components/item/`, `frontend/components/manifestation/`):**
  - Render per-series `← Previous | Series #1.5 | Next →` navigation bars on `/work/[id]`, `/manifestation/[id]`, and `/item/[id]`, plus a full ordered **Series Shelf** section on series container Work pages with ownership/reading/wishlist badges, completion bar, inline curator add/reorder/remove controls, and `"Fetch Series Info"`.

## Capabilities

### New Capabilities

- `multi-series-navigation-and-external-retrieval`: Decimal multi-series ordering, dynamic per-series `Prev / Next` navigation, ordered Series Shelf UI, scoped RDF/graph edges, and multi-provider external series discovery (`Wikidata`, `TMDB`, `OpenLibrary`, `BN MARC`).

### Modified Capabilities

<!-- None -->

## Impact

- Backend & DB: `app/db/contributions.py`, `migrations/versions/v1_4_0_series_decimal_order.py`, `app/core/series_service.py`, `app/core/series_enrichment_service.py`, `app/api/works.py`, `app/api/docs.py`, `app/core/frbr_service.py`, `app/core/graph_service.py`, `app/core/ingest.py`, `app/utils/tmdb.py`, `app/utils/isbn.py`, `docs/ontology/iqoqo.ttl`, `docs/ontology/iqoqo-shapes.ttl`
- Frontend: `frontend/components/work/series-navigation-bar.tsx`, `frontend/components/work/series-shelf-section.tsx`, `frontend/components/work/work-detail-client.tsx`, `frontend/components/item/*`, `frontend/components/manifestation/*`, `frontend/messages/en.json`, `frontend/messages/pl.json`, `frontend/lib/help-articles.ts`
- Tests: Pytest (`tests/test_series_navigation_and_enrichment.py`), Vitest (`series-navigation-bar.test.tsx`, `series-shelf-section.test.tsx`, `work-detail-client.test.tsx`), Playwright E2E multi-series navigation & curator suite
