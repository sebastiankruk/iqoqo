# iqoqo — The Library of Everything

<img src="resources/images/iqoqo-logo.svg" alt="iqoqo logo" width="200" class="iqoqo-logo">

<div align="center">

[![GitHub Sponsors](https://img.shields.io/badge/Sponsor-GitHub-EA4AAA.svg?style=flat&logo=github-sponsors&logoColor=white)](https://github.com/sponsors/sebastiankruk)
[![Buy Me a Coffee](https://img.shields.io/badge/Buy%20Me%20a%20Coffee-Support-FFDD00.svg?style=flat&logo=buy-me-a-coffee&logoColor=black)](https://buymeacoffee.com/iqoqo)
[![Latest Release](https://img.shields.io/github/v/release/sebastiankruk/iqoqo?color=blue&label=version)](https://github.com/sebastiankruk/iqoqo/releases)
[![CI Quality](https://github.com/sebastiankruk/iqoqo/actions/workflows/quality.yml/badge.svg)](https://github.com/sebastiankruk/iqoqo/actions/workflows/quality.yml)
[![License: AGPL v3](https://img.shields.io/badge/License-AGPL_v3-red.svg)](LICENSE)

[![Python Version](https://img.shields.io/badge/Python-3.14%2B-blue.svg?logo=python&logoColor=white)](https://www.python.org/)
[![Flask Version](https://img.shields.io/badge/Flask-3.1-black.svg?logo=flask&logoColor=white)](https://flask.palletsprojects.com/)
[![Next.js Version](https://img.shields.io/badge/Next.js-16.4-black.svg?logo=next.js&logoColor=white)](https://nextjs.org/)
[![React Version](https://img.shields.io/badge/React-19.2-61DAFB.svg?logo=react&logoColor=black)](https://react.dev/)
[![Tailwind CSS Version](https://img.shields.io/badge/Tailwind_CSS-v4-38B2AC.svg?logo=tailwind-css&logoColor=white)](https://tailwindcss.com/)
[![TypeScript Version](https://img.shields.io/badge/TypeScript-5%2B-3178C6.svg?logo=typescript&logoColor=white)](https://www.typescriptlang.org/)
[![PostgreSQL Version](https://img.shields.io/badge/PostgreSQL-18-336791.svg?logo=postgresql&logoColor=white)](https://www.postgresql.org/)
[![Valkey Version](https://img.shields.io/badge/Valkey-8_(Redis_Compatible)-4E56A6.svg)](https://valkey.io/)
[![Docker](https://img.shields.io/badge/Docker-Enabled-2496ED.svg?logo=docker&logoColor=white)](https://www.docker.com/)
[![OpenTelemetry](https://img.shields.io/badge/OpenTelemetry-Enabled-742299.svg?logo=opentelemetry&logoColor=white)](https://opentelemetry.io/)

</div>

**iqoqo** is a distributed, semantic, and federated library system designed to catalog physical and digital collections—spanning books, vinyl, board games, and beyond.

Unlike "flat" catalogs, iqoqo is built on the **[FRBR (Functional Requirements for Bibliographic Records)](https://www.ifla.org/publications/functional-requirements-for-bibliographic-records/)** ontology, allowing for a deep understanding of the relationship between a _Work_ (e.g., "The Hobbit"), its _Expression_ (the English text), its _Manifestation_ (the 1937 hardcover), and your specific _Item_ (the copy on your shelf).

## 🚀 Key Features

- **FRBR & FRBRoo Domain Core:** Full `Work -> Expression -> Manifestation -> Item` hierarchy spanning Books, Magazines & Academic Serials (`F18_Serial_Work` with Modulo-11 ISSN & GS1 `977`), Vinyl/CD/Audio Pressings, Video (`vcd`, `bluray`, `dvd`, `cd_dvd_combo`), Board Games & LEGO Sets (`F16_Container_Work`), Cross-Media `WorkRelation` derivatives, Puzzles, and Cartographic Maps & Supplements (`MapViewerModal`).
- **Interactive FRBR Visual Relation Graph (`/graph`):** Explore 1–6 hop neighborhoods (`MAX_GRAPH_NODES_DEEP=220`, `MAX_GRAPH_EDGES_CEILING=800`, plus `?mode=library` & root picker search) across 7 edge categories (`frbr`, `series`, `parts_expansions`, `contributors`, `maps`, `lod`, `derivatives`), with canonical `lod:<digest>` deduplication and strict visibility enforcement.
- **Minimalist Dashboard Shelves & Smart Scanner:** Cover-first Currently Reading & Wishlist strips (`CompactMediaTile`), streamlined `/scan` UX supporting 8 scan formats, ISBN/EAN/UPC, `977` periodical + EAN-2/5 add-on disambiguation, Biblioteka Narodowa Primo VE fallback, LEGO set lookup, 50MP client/server image downscaling, 3-tier AI Vision & offline Polish/English Tesseract OCR, plus Manifestation covers gallery (`ManifestationCoversGallery`) & anonymized reading stats (`ManifestationStatsCard`).
- **Privacy, Physical Location & AI-Readable Sharing:** Three-tier visibility (`public`, `friends_only`, `private`), structured `Item.physical_location` filtering + bulk location/visibility toolbars (`PATCH /api/items/bulk-location`, `/bulk-visibility`), tokenized filtered share views (`/share/<token>`) with configurable visibility scopes + Friend Bonus, and query-free `/share/<token>/jsonld/1..N` mini-pages paired with ready-to-use AI Gem templates (`docs/gems/`).
- **Reading Rollups, Sessions & Auto-Fulfilled Wishlists:** User-scoped Work reading progress badges (`<WorkRollupBadge />`), personal reading session logs (`POST /api/items/<id>/reading-sessions`), and Work/Manifestation wishlists (`UserWorkIntent`) that auto-fulfill on acquisition.
- **Federated Discovery & Multi-Server Native Mobile:** ActivityPub Server-to-Server federation, cross-instance lending, Read-Only Federation Showcase Hub mode (`FEDERATION_HEAD_MODE`), native Android & iOS Capacitor 7 apps with **multi-server profile switching** (`ServerProfile[]`), isolated Keychain/Keystore credentials, and offline collection cache.
- **Linked Open Data & Isolated SPARQL:** Open CORS JSON-LD/Turtle/N-Triples (`F2` Expression vs `F3` Manifestation separation + `iqoqo:ItemStatusLog` / `iqoqo:ReadingSession`), Schema.org SEO, manual 4-tier LOD & `Simple URL` linking (`GET`/`POST`/`DELETE /api/semantic-links`), OpenCollections.org & context-aware DBpedia/Wikidata/GeoNames reconciliation with stale-task recovery, and a hardened RDFLib `sparql-runner` execution service.

## 🛠 Tech Stack

- **Frontend:** React 19, Next.js 16.4 (App Router + static Capacitor 7 export for iOS & Android), TypeScript 5, Tailwind CSS v4, shadcn/ui
- **Backend:** Python 3.14+, Flask 3.1, SQLAlchemy 2.0, Celery, Pydantic v2
- **Database & Broker/Cache:** PostgreSQL 18 (Full-Text Search & JSONB), Valkey 8 (`valkey/valkey:8-alpine`, Redis-compatible)
- **Observability:** 8-layer OpenTelemetry (`http/protobuf` OTLP) & OpenObserve
- **Ontology:** RDFLib, FRBRoo, SHACL, Schema.org, Isolated Python SPARQL Execution Service (`sparql-runner`)
- **Vision & OCR:** Google Gemini Vision, Local Ollama (`llava`), Multi-zone Pillow + Tesseract OCR (`eng+pol`)
- **Deployment:** Docker & Docker Compose, Source-free `DEPLOY_DIR` contract, Cloudflare WAF rules

## 📖 Documentation

- **[Installation Guide](docs/INSTALL.md)** - Complete setup instructions, CLI wizard, and Redis-to-Valkey upgrade notes
- **[Deployment Guide](docs/DEPLOYMENT.md)** - Self-contained deployment directory contract, mount guards, and Cloudflare WAF checklist
- **[Architecture Guide](docs/ARCHITECTURE.md)** - System topology, FRBRoo ontology, ingestion pipelines, privacy matrix, and 12 SVG architecture diagrams
- **[Semantic Web Guide](docs/SEMANTIC_WEB.md)** - SPARQL, Linked Data, Serials/Audio RDF triples, OpenCollections, and Schema.org
- **[Isolated SPARQL Service](docs/SPARQL_EXECUTION_SERVICE.md)** - Hardened `sparql-runner` protocol and HMAC-SHA256 boundary
- **[Federation Architecture](docs/FEDERATION.md)** - ActivityPub S2S, 3-tier trust model, and cross-instance lending
- **[AI Agent & Gem Templates](docs/gems/iqoqo-librarian-gem.md)** - Hardware-agnostic Markdown skills for Gemini, ChatGPT, and Claude
- **[API Reference](docs/API.md)** - Complete REST, Semantic Web, Graph, Bulk Visibility, and Scanner API docs
- **[Operations Runbook](docs/OPERATIONS.md)** - FRBR ETL, ontology sync, LLM telemetry audits (`llm_usage_report.py`), and `make status`
- **[Monitoring & Observability](docs/MONITORING.md)** - 8-layer OpenTelemetry, OpenObserve SQL queries, and Browser RUM
- **[Backups & Recovery](docs/BACKUPS.md)** - Multi-tier daily rclone sync and S3 Glacier cold archiving
- **[Security Policy](docs/SECURITY.md)** - Cryptographic standards, SSRF/BOLA hardening, and release advisories
- **[Contributing Guide](docs/CONTRIBUTING.md)** - Development workflow and coding standards
- **[Mobile Sideloading Guide](docs/MOBILE_SIDELOAD.md)** - Android & iOS sideload and build instructions
- **[Mobile Platform Targets](docs/MOBILE_TARGETS.md)** - Operating systems baseline & native capabilities
- **[App Store & Play Store Guide](docs/STORE_SUBMISSION.md)** - Privacy manifests and store review questionnaires
- **[Cover & Vision Setup](docs/COVERS_SETUP.md)** - 50MP resize, 3-tier OCR/Vision waterfall, AI cover generation, and `pHash` filtering
- **[Changelog](docs/CHANGELOG.md)** - Recent updates and version history
- **[FRBR Ontology](docs/ontology/iqoqo.ttl)** - The semantic model powering iqoqo
- **[Simplified Interactive Diagrams (v1.3.2)](docs/diagrams/README.md)** - Linked Archify HTML counterparts of the architecture blueprints plus sequence and lifecycle views

![iqoqo System and Container Topology](docs/images/architecture/01-system-container-topology.svg)

## 🚀 Quick Start

Get iqoqo running in minutes with Docker:

```bash
# 1. Clone the repository
git clone https://github.com/sebastiankruk/iqoqo.git
cd iqoqo

# 2. Configure environment
cp .env.example .env

# 3. Start services
docker compose up -d
```

For detailed installation, port configuration, and seed data initialization, see the **[Installation Guide](docs/INSTALL.md)**.

### Standalone CLI (`iqoqo-cli`)

Manage one or multiple iqoqo instances from anywhere using the standalone Python 3.11+ CLI:

```bash
# Verified bootstrap installer (SHA-256 checked)
curl -fsSL https://github.com/sebastiankruk/iqoqo/releases/latest/download/install_cli.sh | bash

# Or install the release wheel with pipx
pipx install https://github.com/sebastiankruk/iqoqo/releases/latest/download/iqoqo_cli-1.4.2-py3-none-any.whl
```

See **[Deployment Guide](docs/DEPLOYMENT.md#7-standalone-multi-instance-cli-iqoqo-cli)** for `.pyz` zipapp and multi-instance (`--dir`, `--project`) usage.

## 📦 Data & Artefact Management

iqoqo provides comprehensive tools for managing your library's data and media assets:

- **Data Import/Export:** Export your catalog to JSON or import from other instances. See **[Data Import/Export](docs/INSTALL.md#data-importexport)**.
- **Artefact Management:** Backup or transfer cover art and generated images. See **[Importing Covers](docs/COVERS_SETUP.md#6-importing-covers-to-a-remote-iqoqo-instance)**.
- **Seed Data:** Initialize your library with example books. See **[Quick Start Data](docs/INSTALL.md#quick-start-docker)**.

## AI Cover Generation

Automate the creation of missing covers using local or cloud LLMs (Ollama, OpenAI, Gemini) and apply watermarks to indicate AI origin.

See the **[AI Cover Generation Guide](docs/AI_COVERS.md)** for details on configuration, circuit breakers, and batch processing.

## 🌐 Semantic Web & Linked Open Data

iqoqo is a first-class Semantic Web citizen. Every entity in your collection is a dereferenceable Linked Data resource:

- **SPARQL Endpoint:** Query your collection with standard SPARQL at `/api/sparql` — supports SELECT, CONSTRUCT, ASK, and DESCRIBE with content negotiation for JSON, XML, Turtle, and CSV.
- **Public Linked Data:** Every Work, Expression, Manifestation, and Item is available as JSON-LD, Turtle, or N-Triples at `/api/public/{entity}/{id}` — open CORS for AI agents and crawlers.
- **Schema.org SEO:** Automatic Schema.org structured data for rich search engine snippets (Book, Audiobook, Movie, Game, MusicAlbum).
- **Data Sovereignty Export:** Export your complete library as JSON-LD, Turtle, or JSON at `/api/items/export` — you own your data.
- **Canonical IRIs:** Every entity gets a stable IRI via `BASE_URL` configuration (e.g., `https://iqoqo.cc/works/42`).

See the **[Semantic Web Guide](docs/SEMANTIC_WEB.md)** for SPARQL examples, Linked Data integration, and AI agent usage.

## 🎯 Roadmap

- [x] Multi-user authentication and authorization
- [x] Support for different types of media (books, vinyl, board games, etc.)
- [x] Admin web UI for data management
- [x] Socializing collections with sharing and recommendations
- [x] Semantic Web & Linked Open Data (SPARQL, JSON-LD, Turtle)
- [x] Schema.org SEO and structured data
- [x] Data sovereignty export (JSON-LD, Turtle, JSON)
- [x] Mobile apps (iOS & Android)
- [x] Federation protocol for cross-instance discovery (ActivityPub)

## 💖 Support & Upstream Sustainability

iqoqo is, and always will be, free and open-source software. However, maintaining the infrastructure, running global semantic validation tests, and paying localized gatekeeper tolls (such as the annual Apple Developer Program fee to allow distributed mobile PWA configurations or standalone builds) costs money.

If you find value in this project or are running a public deployment for your community, please consider backing the upstream development ecosystem:

- **GitHub Sponsors:** [Sponsor on GitHub](https://github.com/sponsors/sebastiankruk) (Best for recurring developer support)
- **Buy Me a Coffee:** [Support on Buy Me a Coffee](https://buymeacoffee.com/iqoqo) (Best for quick, one-off micro-donations)

Your support directly covers operational toll fees to keep target deployment channels open and unencumbered.

## 📜 License

This project is licensed under the GNU Affero General Public License v3.0 (AGPL-3.0-only). See [LICENSE](LICENSE) for full details.

## 🤠 The iqoqo Gathering: Silicon & Soul

<img src="resources/images/iqoqo-team.gif" alt="the iqoqo gathering" width="700" class="iqoqo-git">

> Deep in the heart of the digital savannah at dusk—amidst the glow of retro-neon oranges, purples, and deep blues—lives a tribe of retro digital hunter-gatherers. Under the shade of blocky, LED-lit Baobab trees and circular thatched-roof "Database" kraals, this team works tirelessly to organize and protect the world's cultural metadata.

Meet the crew keeping the **iqoqo** fires burning:

| Character             |     Role     | G                                                     | A                                                | Tribal Duty                                                      |
|-----------------------|:------------:|-------------------------------------------------------|--------------------------------------------------|------------------------------------------------------------------|
| **Sebastian**         | The Inventor |                                                       |                                                  | The mastermind raven guiding the flock.                          |
| **Batch-One Penny**   |   Product    | [G](.gemini/gems/product-manager.md)                  | [A](.agents/workflows/opsx-propose.md)           | Keeping the sprints on schedule and batches rolling.             |
| **Sidekick Silas**    |    Coding    | [G](.gemini/gems/software-engineer.md)                | [A](.agents/workflows/implementator.md)          | Spinning coffee and prompt tokens into clean Next.js/Flask code. |
| **Red-Team Ricky**    |      QA      | [G](.gemini/gems/quality-assurance.md)                | [A](.agents/workflows/test-automation-wizard.md) | Smashin' pesky crawler bugs before they reach prod.              |
| **Sam Semantic**      |  Ontologist  | [G](.gemini/gems/information-architect-ontologist.md) | [A](.agents/workflows/ontologist.md)             | Ensuring absolute FRBR-compliant database purity.                |
| **Density Denise**    |    UX/UI     | [G](.gemini/gems/ux-expert.md)                        | [A](.agents/workflows/ux-audit.md)               | Aligning the pixel grids so the interface feels like home.       |
| **White-Hat Wally**   |   Security   | [G](.gemini/gems/security-and-stability.md)           | [A](.agents/workflows/security-auditor.md)       | Outsmarting SSRF and locking out unauthenticated crawlers.       |
| **SRE Stan**          |    DevOps    | [G](.gemini/gems/site-reliability-engineering.md)     | [A](.agents/workflows/sre-expert.md)             | Tuning the PostgreSQL connection pools and Celery queues.        |
| **Doc Architect Dan** |   TechComm   | [G](.gemini/gems/technical-communications.md)         | [A](.agents/workflows/tech-comm.md)              | Documenting the tribal laws, API specs, and schemas.             |
| **Growth Gabe**       |  Marketing   | [G](.gemini/gems/launch-and-growth.md)                | [A](.agents/workflows/growth-strategist.md)      | Spreading the word of data ownership to the masses.              |

---

### Tribal Lore & Capabilities

> _"We don't build flat libraries. We map the conceptual soul of media."_

- **Local-First Sovereignty:** This tribe rejects corporate clouds. Your data stays in your self-hosted Kraal (`docker-compose`).
- **Semantic Precision:** Guided by the **FRBR** star, we separate the abstract _Work_ from the physical _Item_.
- **The Hunt for Metadata:** Armed with cascading API strategies, our scanners track down missing records across the digital wilderness.

## 🙏 Acknowledgments

Built on the shoulders of giants: FRBR, Linked Data, and the Semantic Web community.
