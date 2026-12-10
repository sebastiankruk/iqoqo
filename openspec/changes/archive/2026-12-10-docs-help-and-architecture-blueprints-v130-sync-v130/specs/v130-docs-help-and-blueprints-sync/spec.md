# v130-docs-help-and-blueprints-sync Specification

## Purpose

Synchronize all repository Markdown documentation, bilingual EN/PL in-product `/help` guides, local blueprint specifications, and human-regenerated architecture diagrams with the `v1.3.0` implementation (`C166`, `C170`, `C172`, `C173`, `C179`, `C180`).

## ADDED Requirements

### Requirement: Repository Docs Accurately Reflect v1.3.0 Endpoints and Ontology Rules

`README.md`, `docs/ARCHITECTURE.md`, `docs/API.md`, `docs/SEMANTIC_WEB.md`, `docs/SPARQL_EXECUTION_SERVICE.md`, and `docs/OPERATIONS.md` MUST accurately describe `v1.3.0` graph bounds, manual LOD/URL linking semantics, Expression-vs-Manifestation RDF separation, FRBR editor type sync, stale LOD recovery, and meta-drift cleanup tooling.

#### Scenario: Reader consults Graph and Semantic Web docs on release/1.3.0

- **GIVEN** the updated documentation under `README.md` and `docs/*.md`
- **WHEN** a developer or operator checks `/graph` depth bounds, `GET`/`POST /api/semantic-links`, `GET /api/v1/admin/frbr/tree/manifestation/<id>`, `/api/admin/lod/tasks/active`, `scripts/clean_frbr_meta_drift.py`, or `custom_url` RDF predicates
- **THEN** every documented limit (`1..6` hops, `220` deep nodes, `800` edges), predicate (`rdfs:seeAlso` for `custom_url`, `frbrer:embodimentOf` for Expression triples), and operational procedure MUST match `v1.3.0` behavior

### Requirement: Bilingual Help Guides and Source Blueprints Match v1.3.0 Architecture

Bilingual EN/PL help articles (`frontend/lib/help-articles.ts`), local help notes (`.context/notes/docs/docs-iqoqo-*.md`), and `.context/notes/docs/docs-iqoqo-architecture-blueprints.md` MUST align with `v1.3.0` curator workflows, graph depths, and compact dashboard shelves.

#### Scenario: English and Polish Curator Handbook and FRBR articles reflect v1.3.0

- **GIVEN** `frontend/lib/help-articles.ts` and matching `.context/notes/docs/docs-iqoqo-*.md` notes
- **WHEN** an English or Polish curator reads `curators-handbook` or `frbr-hierarchy`
- **THEN** both languages MUST consistently describe `1–6` hop traversal, manual LOD/URL curation across all 4 FRBR tiers, stale LOD recovery, `format_type`/category alignment in FRBR Editor, and `F2` vs `F3` RDF purity

### Requirement: Human-Regenerated SVG Architecture Diagrams Remain Byte-Identical and License-Valid

Updated vector SVG blueprints MUST be author-supplied (never hand-edited by an AI agent), kept byte-identical between `docs/images/architecture/` and `frontend/public/images/help/`, and preserve valid AGPL XML license headers.

#### Scenario: Synchronizing human-supplied SVG blueprints after regeneration

- **GIVEN** human-regenerated `.svg` diagrams placed in `.context/notes/docs/architecture/` for Blueprints `01`, `02`, `07`, and `08`
- **WHEN** synchronized into `docs/images/architecture/` and `frontend/public/images/help/`
- **THEN** shared SVGs MUST have identical SHA-256 checksums across tracked directories, valid AGPL XML comments after `<?xml version="1.0" encoding="UTF-8"?>`, and pass `./scripts/check_license.sh`
