## 1. Repository Markdown Documentation (`README.md`, `docs/*.md`)

- [x] 1.1 Update `README.md`, `docs/ARCHITECTURE.md`, and `docs/API.md` for `v1.3.0` (`1–6` hop graph bounds, `CompactMediaTile`, `GET`/`POST`/`DELETE /api/semantic-links`, `C172` disambiguation & `stale_expired` recovery schema, and `C179` FRBR tree `format_type`/`format` serialization)
- [x] 1.2 Update `docs/SEMANTIC_WEB.md` (`v1.0.3–v1.3.0` heading + `C166` `custom_url` `rdfs:seeAlso` vs `owl:sameAs`), `docs/SPARQL_EXECUTION_SERVICE.md` (cross-link `v1.3.0` `frbrer:embodimentOf` migration guide), and `docs/OPERATIONS.md` (modernize `v0.8.2` LOD section for `C166`/`C172` and document `scripts/clean_frbr_meta_drift.py`); verify `npx markdownlint-cli2 "README.md" "docs/**/*.md"` passes cleanly

## 2. Bilingual In-Product Help & Blueprint Notes (`frontend/lib/help-articles.ts`, `.context/notes/docs/`)

- [x] 2.1 Update EN and PL `curators-handbook` and `frbr-hierarchy` articles in `frontend/lib/help-articles.ts` and sync `.context/notes/docs/docs-iqoqo-*.md` for `1–6` hop `/graph`, manual 4-tier LOD/`Simple URL` linking, `C172` stale recovery, `C179` editor type hygiene, `C170` `F2`/`F3` separation, and `C180` compact dashboard shelves; verify via `make lint` and help Vitest/Playwright checks
- [x] 2.2 Update `.context/notes/docs/docs-iqoqo-architecture-blueprints.md` for Blueprints `01`, `02`, `07`, and `08` with complete `v1.3.0` architectural deltas (never editing `.svg` files directly)

## 3. Human-Regenerated SVG Synchronization & Final Verification

- [ ] 3.1 Confirm human has regenerated `01-system-container-topology.svg`, `02-frbr-domain-ontology.svg`, `07-semantic-web-sparql-feeds.svg`, and `08-frbr-visual-relation-graph.svg` into `.context/notes/docs/architecture/`, sync copies into `docs/images/architecture/` and `frontend/public/images/help/` with AGPL XML headers right after `<?xml version="1.0" encoding="UTF-8"?>`, and verify byte-parity via `sha256sum`
- [x] 3.2 Run `./scripts/check_license.sh`, `IQOQO_AI_MODE=1 make secret-scan`, `IQOQO_AI_MODE=1 make lint`, and `IQOQO_AI_MODE=1 npx markdownlint-cli2` to confirm zero errors
