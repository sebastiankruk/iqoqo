# frbr-auto-dedup-and-bulk-duplicate-review Specification

## Purpose

Automate safe, audited consolidation of deterministic exact-rule shared FRBR duplicates (`Work`, `Expression`, `Manifestation`) via the `C176` `"duplicates"` nightly ETL plugin while equipping `/admin/duplicates` with multi-select bulk Merge and Dismiss workflows for fuzzy/LLM candidates.

## ADDED Requirements

### Requirement: Deterministic Heuristic-Only FRBR Auto-Deduplication ETL Plugin

The `"duplicates"` ETL plugin (`run_heuristic_auto_merge()`) MUST auto-merge only deterministic `resolution_source == "heuristic"` shared FRBR candidates (`Work`, `Expression`, `Manifestation`), isolate each merge transactionally with full `EntityAuditLog` provenance, enforce `budget_seconds`, and never auto-merge `llama` or probabilistic candidates.

#### Scenario: Heuristic exact-rule duplicate merges while LLM candidate stays queued

- **GIVEN** a catalog containing one `resolution_source="heuristic"` duplicate pair and one `resolution_source="llama"` pending pair
- **WHEN** the `"duplicates"` ETL plugin executes within `budget_seconds`
- **THEN** the heuristic pair MUST be merged transactionally into the deterministic survivor entity with `EntityAuditLog` provenance (`change_type="auto_duplicate_merge"`)
- **AND** the `llama` pair MUST remain `"pending"` for human review in `/admin/duplicates`

#### Scenario: Per-pair rollback isolation and budget termination

- **GIVEN** multiple heuristic candidate pairs where one pair raises a merge conflict error
- **WHEN** `run_heuristic_auto_merge()` processes the queue
- **THEN** the failing pair MUST roll back cleanly without corrupting prior/subsequent merges, and processing MUST halt cleanly at `budget_seconds`

### Requirement: Multi-Select Bulk Merge and Dismiss in Admin Duplicate Review

`/admin/duplicates` and the admin duplicates API MUST allow custodians with `PermissionName.WRITE_METADATA` to select multiple visible candidates and execute bounded bulk Merge or bulk Dismiss operations.

#### Scenario: Custodian bulk-dismisses or bulk-merges up to 50 selected candidates

- **GIVEN** an authenticated custodian in `/admin/duplicates` selecting multiple pending candidates
- **WHEN** they confirm `"Bulk Merge Selected"` or `"Bulk Dismiss Selected"` (submitting `<= 50` items to `/api/admin/duplicates/bulk-merge` or `/bulk-dismiss`)
- **THEN** each item MUST execute in its own transaction returning summary counts (`merged`/`dismissed`, `failed`, `errors`), batches `> 50` MUST be rejected with HTTP `400`, and unauthorized callers MUST receive HTTP `403`
