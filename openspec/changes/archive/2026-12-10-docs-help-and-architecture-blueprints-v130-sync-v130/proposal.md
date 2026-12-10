## Why

Post-`v1.3.0` `/tech-comm-expert` audit across repository Markdown docs, bilingual EN/PL `/help` articles, `.context/notes/docs/` blueprints, and all 12 architecture SVGs revealed significant documentation drift after `v1.3.0` shipped (`C166`, `C170`, `C172`, `C173`, `C179`, `C180`): `README.md`, `docs/ARCHITECTURE.md`, `docs/API.md`, `frontend/lib/help-articles.ts`, and `08-frbr-visual-relation-graph.svg` still state `1–4` graph hops instead of `1–6`; `docs/OPERATIONS.md` LOD docs are stuck on `v0.8.2`; `docs/SEMANTIC_WEB.md` and `docs/SPARQL_EXECUTION_SERVICE.md` omit `C166` `custom_url` `rdfs:seeAlso` vs `owl:sameAs` semantics and migration cross-links; and 4 architecture SVGs (`01`, `02`, `07`, `08`) carry `v1.2.0`-only details requiring human regeneration (`C184` — target `v1.3.0`).

## What Changes

- Update core repository documentation (`README.md`, `docs/ARCHITECTURE.md`, `docs/API.md`, `docs/SEMANTIC_WEB.md`, `docs/SPARQL_EXECUTION_SERVICE.md`, `docs/OPERATIONS.md`) with accurate `v1.3.0` specs across `C166`, `C170`, `C172`, `C173`, `C179`, and `C180`.
- Update bilingual EN/PL in-product `/help` guides (`frontend/lib/help-articles.ts`, specifically `curators-handbook` and `frbr-hierarchy`) and synchronize the 5 local Markdown source copies under `.context/notes/docs/docs-iqoqo-*.md`.
- Update `.context/notes/docs/docs-iqoqo-architecture-blueprints.md` for Blueprints `01`, `02`, `07`, and `08` with exact `v1.3.0` node/edge/limit deltas so the human can regenerate the 4 affected vector SVGs, and provide the byte-parity + AGPL XML header verification workflow once supplied (strictly never hand-editing `.svg` files).

## Capabilities

### New Capabilities

- `v130-docs-help-and-blueprints-sync`: Accurate `v1.3.0` technical docs, bilingual EN/PL `/help` knowledge base, blueprint specifications, and human-regenerated SVG synchronization hygiene.

### Modified Capabilities

<!-- None -->

## Impact

- Repository Markdown docs: `README.md`, `docs/ARCHITECTURE.md`, `docs/API.md`, `docs/SEMANTIC_WEB.md`, `docs/SPARQL_EXECUTION_SERVICE.md`, `docs/OPERATIONS.md`
- Bilingual `/help` & local notes: `frontend/lib/help-articles.ts`, `.context/notes/docs/docs-iqoqo-*.md`, `.context/notes/docs/docs-iqoqo-architecture-blueprints.md`
- Human-regenerated SVG sync targets (synced from `.context/notes/docs/architecture/` once provided, NEVER agent-edited): `docs/images/architecture/{01-system-container-topology,02-frbr-domain-ontology,07-semantic-web-sparql-feeds,08-frbr-visual-relation-graph}.svg` and matching mirrors in `frontend/public/images/help/`
