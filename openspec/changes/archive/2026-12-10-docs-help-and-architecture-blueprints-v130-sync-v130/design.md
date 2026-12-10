## Context

See `proposal.md` for the `v1.3.0` documentation, `/help`, and architecture SVG drift findings.

## Goals / Non-Goals

**Goals:**

- Bring every `v1.3.0` behavioral contract (`C166`, `C170`, `C172`, `C173`, `C179`, `C180`) accurately into `README.md`, `docs/*.md`, bilingual EN/PL `frontend/lib/help-articles.ts`, `.context/notes/docs/docs-iqoqo-*.md`, and `.context/notes/docs/docs-iqoqo-architecture-blueprints.md`.
- Establish a deterministic sync & verification path when the human supplies regenerated `v1.3.0` SVG files for Blueprints `01`, `02`, `07`, and `08`.

**Non-Goals:**

- **Strictly forbidden:** Directly editing or redrawing SVG markup in `docs/images/architecture/*.svg` or `frontend/public/images/help/*.svg` via AI tools (`tech-comm-expert/SKILL.md` rule).
- Rewriting unrelated historical archive files in `docs/archive/`.

## Decisions

1. **Concrete Per-Doc `v1.3.0` Deltas:**
   - `README.md` & `docs/ARCHITECTURE.md`: replace `1–4 hop` / `MAX_GRAPH_DEPTH=4` / `150/600` graph bounds with `1–6 hop` / `MAX_GRAPH_DEPTH=6` (`220` nodes, `800` edge ceiling, `MAX_NEIGHBORS_PER_NODE_ULTRA_DEEP=15` at `hop >= 4`, `MIN_GRAPH_ZOOM=0.22`), document `C180` `CompactMediaTile`, `C166` 4-tier manual LOD + `custom_url`, and `C172` disambiguation & heartbeat recovery.
   - `docs/API.md`: add `GET`/`POST /api/semantic-links`, `DELETE /api/semantic-links/<id>` (`C166`), `format_type` + `format` on `GET /api/v1/admin/frbr/tree/manifestation/<id>` (`C179`), `stale_expired` recovery fields on `GET /api/admin/lod/tasks/active` (`C172`), and `depth 1..6` + `max_nodes <= 220` + `max_edges <= 800` on `GET /api/catalog/graph`.
   - `docs/SEMANTIC_WEB.md` & `docs/SPARQL_EXECUTION_SERVICE.md`: update `v1.0.3–v1.2.0` section header to `v1.0.3–v1.3.0`, document `C166` `custom_url` (`rdfs:seeAlso` + `schema:sameAs`, never `owl:sameAs`) vs formal authorities, and cross-link the `v1.3.0` `frbrer:embodimentOf` migration guide from `SPARQL_EXECUTION_SERVICE.md`.
   - `docs/OPERATIONS.md`: replace the stale `v0.8.2` LOD section (3 authorities, 2 legacy routes) with `C166` + `C172` (9 authorities + `custom_url`, `/api/semantic-links`, context-aware disambiguation, `lod:active_task_meta:<task_id>` heartbeats, `"Reset / Cancel"`) and add `scripts/clean_frbr_meta_drift.py` (`--dry-run` / `--apply`, `C170`).
2. **Exact Architectural Deltas for Human SVG Regeneration (`Blueprints 01, 02, 07, 08`):**
   - **Blueprint 01 (`01-system-container-topology.svg`):** Update worker / LOD box from `v1.2.0` to include Valkey `lod:active_task_meta` worker heartbeats, stale task expiry (`C172`), and `v1.3.0` manual 4-tier LOD curation (`C166`); note Blueprints `03`–`06`, `09`–`12` remain architecturally accurate for `v1.3.0` (only remove lingering `v1.2.0 NEW` pill styling if cosmetic refresh desired).
   - **Blueprint 02 (`02-frbr-domain-ontology.svg`):** Update `F2 Expression` vs `F3 Manifestation` property ownership (`schema:inLanguage`, `sioc:topic`, `schema:MusicEvent` strictly on `Expression`), add `ItemStatusLog` / `ReadingSession` (`C170`), and expand `SemanticLink` box to cover all `4` tiers (`Work`, `Expression`, `Manifestation`, `Contributor`) + `custom_url` (`rdfs:seeAlso`, `C166`).
   - **Blueprint 07 (`07-semantic-web-sparql-feeds.svg`):** Update title/tags from `v1.2.0` to `v1.3.0`, show strict `F2` (`inLanguage`/`topic`/`MusicEvent`) vs `F3` separation + `frbrer:embodimentOf` SPARQL join note (`C170`), and annotate `owl:sameAs` (formal LOD) vs `rdfs:seeAlso` (`custom_url`) triple split (`C166`).
   - **Blueprint 08 (`08-frbr-visual-relation-graph.svg`, also mirrored in `/help`):** Raise `depth 1..4` (`MAX_GRAPH_DEPTH = 4`, `150` nodes / `600` ceiling, `hop 3–4` radial rings) to `depth 1..6` (`MAX_GRAPH_DEPTH = 6`, `220` deep nodes / `800` ceiling, `MAX_NEIGHBORS_PER_NODE_ULTRA_DEEP = 15`, `hop 5–6` concentric rings `MIN_GRAPH_ZOOM = 0.22`), include `ContainerAggregation` `FederationConsent` pruning (`C173`), and distinguish `same_as` (`owl:sameAs`) vs `see_also` (`custom_url`, `C166`) LOD edges.
3. **Human SVG Handoff & License/Byte-Parity Sync:**
   - When the human places regenerated `.svg` files into `.context/notes/docs/architecture/`, sync copies into `docs/images/architecture/` and `frontend/public/images/help/`, inject the canonical AGPL XML header immediately after `<?xml version="1.0" encoding="UTF-8"?>` across both copies identically, and verify `sha256sum` parity + `./scripts/check_license.sh`.

## Risks / Trade-offs

- **Risk:** Bilingual EN/PL `/help` edits fall out of sync with `.context/notes/docs/docs-iqoqo-*.md` or break ESLint/Vitest help page rendering tests. → **Mitigation:** Update EN & PL side-by-side along with matching `.context/notes/docs/` notes and run `make lint` + `frontend/__tests__/e2e/help_hub_workflow.spec.ts` (and related help unit tests).
- **Risk:** Missing AGPL XML headers or differing byte hashes between `docs/images/architecture/` and `frontend/public/images/help/` after human SVG drop. → **Mitigation:** Scripted/explicit `sha256sum` comparison and `./scripts/check_license.sh` verification task.
