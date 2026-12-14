# Simplified Interactive Diagrams (Archify)

These standalone HTML diagrams are simplified, interactive counterparts to the detailed SVG blueprints in [`docs/images/architecture/`](../images/architecture/), plus three new sequence/lifecycle views (`13`–`15`). Each diagram is built from a declarative JSON candidate and rendered via [Archify](../../.agents/skills/archify/SKILL.md) with dark/light theme support.

> [!NOTE]
> All 15 diagrams passed Archify `deliver --quality standard` (9/9 artifact checks). Browser-check was not run locally because this host lacks a Chromium userns sandbox; verify in a sandboxed browser or CI if needed.

## Diagram Index

| # | Title | Type | Interactive HTML | Source JSON |
| --- | --- | --- | --- | --- |
| 01 | System & Container Topology | `architecture` | [01-system-container-topology.html](01-system-container-topology.html) | [01-system-container-topology.json](01-system-container-topology.json) |
| 02 | FRBR & FRBRoo Domain Ontology | `architecture` | [02-frbr-domain-ontology.html](02-frbr-domain-ontology.html) | [02-frbr-domain-ontology.json](02-frbr-domain-ontology.json) |
| 03 | PostgreSQL 18 Multi-Schema Physical DB | `architecture` | [03-postgresql-multi-schema.html](03-postgresql-multi-schema.html) | [03-postgresql-multi-schema.json](03-postgresql-multi-schema.json) |
| 04 | Barcode, 977 Serial & Ingestion Pipeline | `dataflow` | [04-barcode-serial-ingestion.html](04-barcode-serial-ingestion.html) | [04-barcode-serial-ingestion.json](04-barcode-serial-ingestion.json) |
| 05 | Vision/OCR & 7-Tier Cover Pipeline | `dataflow` | [05-vision-ocr-cover-pipeline.html](05-vision-ocr-cover-pipeline.html) | [05-vision-ocr-cover-pipeline.json](05-vision-ocr-cover-pipeline.json) |
| 06 | Privacy Gate, Bulk Visibility & Share Matrix | `architecture` | [06-privacy-bulk-share-matrix.html](06-privacy-bulk-share-matrix.html) | [06-privacy-bulk-share-matrix.json](06-privacy-bulk-share-matrix.json) |
| 07 | Semantic Web, Isolated SPARQL & AI Feeds | `architecture` | [07-semantic-web-sparql-feeds.html](07-semantic-web-sparql-feeds.html) | [07-semantic-web-sparql-feeds.json](07-semantic-web-sparql-feeds.json) |
| 08 | Interactive Visual Relation Graph (`/graph`) | `architecture` | [08-frbr-visual-relation-graph.html](08-frbr-visual-relation-graph.html) | [08-frbr-visual-relation-graph.json](08-frbr-visual-relation-graph.json) |
| 09 | ActivityPub S2S Federation & Lending | `architecture` | [09-activitypub-federation-lending.html](09-activitypub-federation-lending.html) | [09-activitypub-federation-lending.json](09-activitypub-federation-lending.json) |
| 10 | Hybrid Web SSR & Capacitor 7 Mobile | `architecture` | [10-hybrid-web-ssr-capacitor-mobile.html](10-hybrid-web-ssr-capacitor-mobile.html) | [10-hybrid-web-ssr-capacitor-mobile.json](10-hybrid-web-ssr-capacitor-mobile.json) |
| 11 | OTel & OpenObserve 8-Layer Telemetry | `dataflow` | [11-otel-openobserve-8-layer.html](11-otel-openobserve-8-layer.html) | [11-otel-openobserve-8-layer.json](11-otel-openobserve-8-layer.json) |
| 12 | Deployment Contract & Backup/DR | `architecture` | [12-deployment-contract-backup-dr.html](12-deployment-contract-backup-dr.html) | [12-deployment-contract-backup-dr.json](12-deployment-contract-backup-dr.json) |
| 13 | Barcode Scan & Ingestion Sequence | `sequence` | [13-barcode-scan-sequence.html](13-barcode-scan-sequence.html) | [13-barcode-scan-sequence.json](13-barcode-scan-sequence.json) |
| 14 | ActivityPub Federation Follow Sequence | `sequence` | [14-federation-follow-sequence.html](14-federation-follow-sequence.html) | [14-federation-follow-sequence.json](14-federation-follow-sequence.json) |
| 15 | Release Lifecycle (`v1.3.2`) | `lifecycle` | [15-release-lifecycle.html](15-release-lifecycle.html) | [15-release-lifecycle.json](15-release-lifecycle.json) |
