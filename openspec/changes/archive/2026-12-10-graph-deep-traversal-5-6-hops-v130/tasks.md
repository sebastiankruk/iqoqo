## 1. Backend Deep Traversal & Caps (`app/core/graph_service.py`, `app/api/works.py`)

- [x] 1.1 Raise `MAX_GRAPH_DEPTH` from `4` to `6` in `app/core/graph_service.py`, tighten per-node deep neighbor limits at `hop >= 4` and deep node/edge ceilings (`truncated: true` metadata), update `GET /api/catalog/graph` validation and `app/api/docs.py` OpenAPI schema for `depth` `1..6`; verify with `Person -> Contributor -> Work -> Expression -> Manifestation -> Item` reachability, visibility, and truncation tests in `tests/test_catalog_graph_api.py` and `tests/test_graph_and_wishlist_services.py`

## 2. Frontend Depth 1–6 Explorer & Radial Layout (`frontend/`)

- [x] 2.1 Extend depth buttons from `1..4` to `1..6` in `frontend/app/graph/page.tsx` with `?depth=5`/`?depth=6` URL sync and display a translated truncation notice when `graph.meta.truncated === true` (already wired on `truncatedEdgesBanner`/`truncatedBanner`); verify with Vitest explorer tests
- [x] 2.2 Extend `computeRadialLayout()` ring specs and `fitToView()` min-zoom bounds in `frontend/components/graph/frbr-relation-graph.tsx` for hops `5` and `6`, plus EN/PL strings (`frontend/messages/{en,pl}.json`); verify with Vitest canvas layout tests and Playwright E2E deep graph traversal spec

## 3. Full Verification

- [x] 3.1 Run `IQOQO_AI_MODE=1 make lint`, `IQOQO_AI_MODE=1 make test-parallel`, and `IQOQO_AI_MODE=1 make secret-scan` and confirm zero errors
