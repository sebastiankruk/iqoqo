## Why

When exploring the FRBR relation graph starting from a `Person` or `Contributor` root (`C143`), reaching owned physical shelf copies requires at least 5 hops (`Person -> Contributor -> Work -> Expression -> Manifestation -> Item`) and 6 hops when crossing `Series`, `WorkPart`, or `WorkRelation` edges. Today `MAX_GRAPH_DEPTH = 4` (`app/core/graph_service.py:61`) and the `/graph` depth switcher (`1..4`) cut traversal short at `Manifestation`, hiding owned `Item` nodes (`C173` — target `v1.3.0`).

## What Changes

- Raise `MAX_GRAPH_DEPTH` from `4` to `6` in `app/core/graph_service.py` and `GET /api/catalog/graph` (`app/api/works.py`, OpenAPI `app/api/docs.py`), preserving bounded per-hop fan-out, safe node/edge ceilings with explicit `truncated: true` signaling, and strict 3-tier `Item` visibility + `FederationConsent` redaction at all hops.
- Extend `/graph` (`frontend/app/graph/page.tsx`) depth selector to `1..6` with `?depth=5`/`?depth=6` URL query persistence and surface clear truncation feedback when deep traversals reach ceiling limits.
- Extend `computeRadialLayout()` in `frontend/components/graph/frbr-relation-graph.tsx` with explicit non-overlapping concentric ring specs and zoom-fit spacing for `hop = 5` and `hop = 6`.

## Capabilities

### New Capabilities

- `graph-deep-traversal`: Bounded 5-to-6 hop FRBR neighborhood graph traversal from `Person`/`Contributor` through `Item` with visibility enforcement, truncation metadata, and concentric radial ring layout.

### Modified Capabilities

<!-- None -->

## Impact

- Backend: `app/core/graph_service.py`, `app/api/works.py`, `app/api/docs.py`
- Frontend: `frontend/app/graph/page.tsx`, `frontend/components/graph/frbr-relation-graph.tsx`, `frontend/messages/en.json`, `frontend/messages/pl.json`
- Tests: `tests/test_catalog_graph_api.py`, `tests/test_graph_and_wishlist_services.py`, Vitest graph explorer/canvas tests, Playwright E2E deep graph flow
