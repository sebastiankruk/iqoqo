## Why

`app/core/duplicate_service.py` flags duplicate `Work`, `Expression`, and `Manifestation` (`F1`–`F3`) candidates for human review in `/admin/duplicates`, requiring one-by-one confirmation for every pair — even deterministic exact-identifier or exact-title+author heuristic matches — and offering no multi-select bulk actions for queued fuzzy/LLM pairs. Collocating deterministic heuristic auto-deduplication as a `"duplicates"` plugin inside `C176`'s time-boxed nightly ETL while adding multi-select bulk Merge/Dismiss in `/admin/duplicates` keeps shared FRBR catalogs clean without risking false merges (`C177` — target `v1.3.2`).

## What Changes

- Register `DuplicatesAutoMergeETLPlugin` as the `"duplicates"` plugin inside `C176`'s `ETLPluginRegistry` backed by `run_heuristic_auto_merge(budget_seconds, tier, limit, dry_run)` in `app/core/duplicate_service.py`: runs deterministic heuristic detection (`engine="heuristic"`) and auto-merges ONLY `resolution_source == "heuristic"` (`CLASSIFICATION_AUTO_ACCEPT`) pairs using deterministic survivor selection, per-pair transactional isolation, `EntityAuditLog` provenance (`change_type="auto_duplicate_merge"`), and strict `budget_seconds` capping — strictly leaving `llama` / fuzzy pairs untouched.
- Add custodian bulk actions `POST /api/admin/duplicates/bulk-dismiss` and `POST /api/admin/duplicates/bulk-merge` (`app/api/admin.py`, OpenAPI `app/api/docs.py`, capped at `50` items/request, gated by `PermissionName.WRITE_METADATA`).
- Upgrade `DuplicateReviewer` (`frontend/components/admin/duplicate-reviewer.tsx`) with row checkboxes, `"Select all visible"`, sticky bulk toolbar, and confirmation `AlertDialog`s for `"Bulk Merge Selected"` and `"Bulk Dismiss Selected"` with EN + sentence-case PL strings.

## Capabilities

### New Capabilities

- `frbr-auto-dedup-and-bulk-duplicate-review`: Time-boxed deterministic heuristic shared FRBR auto-deduplication (`C176` `"duplicates"` ETL plugin) plus multi-select bulk Merge/Dismiss in `/admin/duplicates`.

### Modified Capabilities

<!-- None -->

## Impact

- Backend: `app/core/duplicate_service.py`, `app/core/etl_orchestrator.py` (`"duplicates"` plugin registration), `app/api/admin.py`, `app/api/docs.py`
- Frontend: `frontend/components/admin/duplicate-reviewer.tsx`, `frontend/lib/api/admin.ts`, `frontend/messages/en.json`, `frontend/messages/pl.json`
- Tests: Pytest heuristic auto-merge, `llama` safety immunity, per-pair rollback, `C176` plugin contract, bulk API cap/RBAC tests; Vitest `duplicate-reviewer` multi-select tests; Playwright E2E bulk review flow
