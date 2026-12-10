# pluggable-timeboxed-nightly-etl-and-offline-queue Specification

## Purpose

Provide a pluggable, time-boxed nightly Celery Beat ETL scheduler with configurable per-plugin daily time budgets, distributed lock protection, priority-ordered metadata and LOD plugins atop `RawMetadataSnapshot`, and an offline barcode-only mobile scan stub queue enriched overnight.

## ADDED Requirements

### Requirement: Pluggable Time-Boxed Nightly ETL Orchestration

The ETL orchestrator MUST execute registered plugins nightly under configurable per-plugin `budget_minutes` limits, prevent overlapping executions with a distributed lock, persist audit runs in `inventory.etl_plugin_runs`, and halt processing cleanly when elapsed duration reaches a plugin's time box.

#### Scenario: Per-plugin time box halts work gracefully and records run summary

- **GIVEN** an enabled ETL plugin (`metadata`, `lod`, `covers`, `duplicates`, or future plugin) configured with `budget_minutes`
- **WHEN** the nightly orchestrator (or an admin `"Run Now"` trigger) executes the plugin and elapsed duration reaches its budget
- **THEN** the plugin MUST stop processing further items without losing completed item commits, persist a completed `ETLPluginRun` row with `timed_out: true` and counters, and proceed to the next enabled plugin
- **AND** concurrent scheduled/manual orchestrator triggers MUST NOT run the same nightly lock simultaneously

### Requirement: Offline Barcode Stub Queueing and Priority Enrichment

Mobile clients MUST be able to queue bare barcodes offline and flush them as `pending_enrichment` stubs upon reconnection, and the nightly `metadata` ETL plugin MUST prioritize offline stubs and failed records before round-robin catalog refreshes.

#### Scenario: Offline barcode stub flushes online and enriches in nightly metadata plugin

- **GIVEN** a mobile user scanning bare barcodes while offline into `OFFLINE_BARCODE_QUEUE_KEY` (namespaced per `serverId`)
- **WHEN** connectivity returns and `POST /api/scan/offline-stubs` persists `OfflineScanStub` rows (`pending_enrichment`) and the `metadata` ETL plugin runs
- **THEN** Priority 1 MUST process `pending_enrichment` stubs and failed-metadata items before Priority 2 round-robin `meta["metadata_recheck_at"]` refreshes, record raw payloads in `RawMetadataSnapshot`, create the owning user's `Item` respecting `default_item_visibility`, and mark the stub `resolved`
- **AND** `POST /api/scan/offline-stubs` MUST enforce `PermissionName.WRITE_ITEM` and reject physical `Item` creation under `FEDERATION_HEAD_MODE` with HTTP `403`

### Requirement: Admin ETL Plugin Configuration and Observability

Administrators MUST be able to view ETL plugin run history, toggle plugins, adjust per-plugin daily time boxes (`budget_minutes`), and trigger an individual plugin run on demand.

#### Scenario: Admin updates plugin budget and views run metrics

- **GIVEN** an authenticated admin accessing the Admin ETL settings endpoint and UI
- **WHEN** they set `budget_minutes` (e.g., `30` minutes) for `covers`, `lod`, `metadata`, or `duplicates` and trigger a manual plugin run
- **THEN** the updated configuration MUST persist in `InstanceSettings`, enforce positive integer bounds (`>= 1`, `<= 240`), and expose paginated `ETLPluginRun` history (`LIMIT`/`OFFSET`) without exposing secrets
