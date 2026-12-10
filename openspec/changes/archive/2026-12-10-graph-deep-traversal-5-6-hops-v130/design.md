## Context

See `proposal.md` for why `MAX_GRAPH_DEPTH = 4` stops one hop short of `Item` when anchoring on a `Person` or `Contributor`.

## Goals / Non-Goals

**Goals:**

- Raise `MAX_GRAPH_DEPTH` to `6` in `GraphService` (`app/core/graph_service.py`) and `GET /api/catalog/graph` (`app/api/works.py`, OpenAPI `app/api/docs.py`).
- Keep query volume, response latency, and browser SVG node counts tightly bounded even on dense catalogs.
- Support explicit ring spacing for hops `5` and `6` in `FRBRRelationGraph`.

**Non-Goals:**

- Unbounded graph queries or server-side force-directed physics simulation.
- Changing full-library mode (`?mode=library`), which uses direct anchor seeding rather than hop depth.

## Decisions

1. **Depth Ceiling `6` with Adaptive Deep Ceilings (`app/core/graph_service.py`):**
   - Increase `MAX_GRAPH_DEPTH = 6`.
   - Retain `MAX_NEIGHBORS_PER_NODE_DEEP = 25` for `hop >= 3` (and clamp deep expansions at `hop >= 4` cleanly, e.g., `15`, so a prolific author with dozens of editions does not explode hop 5/6 before reaching representative `Item`s).
   - Keep `MAX_GRAPH_NODES = 150` default, allowing deep-hop ceilings up to e.g. `220` nodes and `MAX_GRAPH_EDGES_CEILING = 800` when `depth >= 5`, returning `truncated: bool` (already or explicitly exposed on graph metadata) whenever caps truncate expansion.
2. **Concentric Ring Expansion & Auto-Fit (`frontend/app/graph/page.tsx`, `frontend/components/graph/frbr-relation-graph.tsx`):**
   - Expand depth selector array from `[1, 2, 3, 4]` to `[1, 2, 3, 4, 5, 6]`.
   - Add explicit `ringSpec[5]` and `ringSpec[6]` radii (`~1150` and `~1400` px with stagger) in `computeRadialLayout()` and keep `fitToView()` zoom lower bound comfortable (`Math.max(0.22, ...)` when spanning 6 rings) so outer `Item` nodes fit inside the SVG viewport cleanly.
   - Surface a subtle translated badge/banner when `graph.truncated === true` advising the user to filter edge categories or recenter on an intermediate `Work`.

## Risks / Trade-offs

- **Risk:** Exploring `depth=6` on a prolific contributor hits `max_nodes` on early siblings and truncates before showing a specific `Item`. → **Mitigation:** Deterministic ordering (`order_by(id)` / FRBR hierarchy priority at deep hops) plus `truncated: true` banner advising recentering on the `Work` or narrowing edge filters.
- **Risk:** Wide 6-ring layouts shrink text at initial 1.0 zoom. → **Mitigation:** Existing `fitToView()` button + zoom controls scale down cleanly to `0.22` when fitting 6 rings.
