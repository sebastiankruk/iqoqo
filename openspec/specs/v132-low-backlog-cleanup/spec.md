# v132-low-backlog-cleanup Specification

## Purpose
TBD - created by archiving change v132-low-backlog-cleanup. Update Purpose after archive.

## Requirements

### Requirement: Safe batch cover recheck cancellation in CoverArtEditorWrapper
`CoverArtEditorWrapper.handleCancelBatchRecheck` SHALL wrap `cancelAdminBatchCoverRefetch(batchTaskId)` in `try/catch`, preserve the active task state on failure, and display a user-visible `toast.error` notification.

#### Scenario: Cancellation API request fails

- **WHEN** the administrator clicks Cancel on an active batch cover recheck and `cancelAdminBatchCoverRefetch` rejects
- **THEN** `toast.error` is shown and `batchStatus` is not falsely overwritten to `"revoked"`

### Requirement: Dead-branch-free barcode ingestion dispatch
`app/core/barcode_resolver.py:ingest_by_hint` SHALL NOT contain unreachable duplicate `570201` LEGO prefix checks after `category_hint` dispatch.

#### Scenario: LEGO 570201 barcode ingested

- **WHEN** `ingest_by_hint("5702017123456", None, None)` is called
- **THEN** it dispatches directly through `ingest_map["lego"]` without redundant fallback code

### Requirement: Single-query latest ETL run lookup in list_etl_plugins
`app/api/admin.py:list_etl_plugins` SHALL fetch the latest `ETLPluginRun` per registered plugin without issuing N+1 per-plugin queries.

#### Scenario: Listing registered ETL plugins

- **WHEN** `GET /api/v1/admin/etl/plugins` is called with multiple registered plugins
- **THEN** each plugin entry includes its latest `ETLPluginRun` (or `null`) using a single SQL query
