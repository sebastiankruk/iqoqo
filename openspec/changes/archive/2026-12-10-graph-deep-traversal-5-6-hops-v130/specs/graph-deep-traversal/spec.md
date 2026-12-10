# graph-deep-traversal Specification

## Purpose

Extend bounded FRBR relation graph traversal from 4 to 6 hops across the backend API and `/graph` explorer UI so `Person` and `Contributor` roots can traverse down to owned physical `Item` nodes with strict visibility, cap, and layout guarantees.

## ADDED Requirements

### Requirement: Bounded 5-to-6 Hop FRBR Graph Traversal

`GraphService` and `GET /api/catalog/graph` MUST support neighborhood traversal depths up to `6` hops while enforcing per-hop fan-out limits, node/edge ceilings, and three-tier `Item` visibility plus `FederationConsent` filtering.

#### Scenario: Person root reaches owned physical Item at depth 5 or 6

- **GIVEN** a `Person` / `Contributor` linked via `WorkContribution` -> `Work` -> `Expression` -> `Manifestation` -> visible physical `Item` (5 hops, or 6 hops through `Series` / `WorkPart` / `WorkRelation`)
- **WHEN** `GET /api/catalog/graph?entity_type=person&entity_id=<id>&depth=5` (or `depth=6`) is called by an authorized viewer
- **THEN** the response MUST include the reachable `Work`, `Expression`, `Manifestation`, and visible `Item` nodes along with their connecting edges
- **AND** any private or `FederationConsent` opted-out `Item`s not visible to the viewer MUST remain excluded

#### Scenario: Deep traversal respects ceilings and signals truncation

- **GIVEN** a dense catalog graph where a depth 5 or 6 traversal exceeds the configured node or edge ceiling
- **WHEN** `GET /api/catalog/graph` completes bounded BFS
- **THEN** traversal MUST stop cleanly within bounded node/edge caps without unbounded queries and MUST set truncation metadata (`truncated: true`) in the response

### Requirement: Deep Hop UI Controls and Concentric Radial Layout

The `/graph` explorer page and `FRBRRelationGraph` canvas MUST expose depth options `1` through `6`, preserve deep `depth` values in URL query state, and position hop 5 and hop 6 nodes on distinct outer concentric rings without overlapping inner rings.

#### Scenario: User switches graph depth to 5 or 6 hops

- **GIVEN** a user viewing `/graph?type=person&id=<id>&depth=2`
- **WHEN** they select depth `5` or `6`
- **THEN** the URL updates to reflect `depth=5` or `depth=6`, `FRBRRelationGraph` renders concentric radial rings for hops 1–6 with proportional fit-to-view bounds, and any `truncated` flag displays an informative cap banner
