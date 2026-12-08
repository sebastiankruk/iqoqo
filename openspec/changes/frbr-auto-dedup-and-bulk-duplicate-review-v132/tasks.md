## 1. Heuristic Auto-Dedup Engine & `C176` `"duplicates"` Plugin (`app/core/`)

- [ ] 1.1 Implement `run_heuristic_auto_merge()` in `app/core/duplicate_service.py` (deterministic survivor tie-break, `DUPLICATE_RESOLUTION_HEURISTIC`-only filter, strict `llama` exclusion, per-pair transaction/rollback isolation, `EntityAuditLog`, `budget_seconds` enforcement) and register `DuplicatesAutoMergeETLPlugin` (`"duplicates"`) in `C176` `ETLPluginRegistry` (`app/core/etl_orchestrator.py`); verify with Pytest unit tests

## 2. Bulk Admin Endpoints & Multi-Select Duplicate UI (`app/api/`, `frontend/`)

- [ ] 2.1 Add `POST /api/admin/duplicates/bulk-dismiss` and `POST /api/admin/duplicates/bulk-merge` (`<= 50` cap, per-item transactional isolation, `_DUPLICATE_WRITE_PERMISSION`, OpenAPI `app/api/docs.py`); verify via Pytest RBAC, cap `400`, and rollback tests
- [ ] 2.2 Upgrade `frontend/components/admin/duplicate-reviewer.tsx`, `frontend/lib/api/admin.ts`, and `frontend/messages/{en,pl}.json` (sentence-case Polish) with checkboxes, `"Select all visible"`, sticky bulk toolbar, and confirmation `AlertDialog`s for bulk Merge/Dismiss; verify with Vitest unit tests
- [ ] 2.3 Add Playwright E2E test verifying multi-select bulk Dismiss and bulk Merge in `/admin/duplicates`

## 3. Full Verification

- [ ] 3.1 Run `IQOQO_AI_MODE=1 make lint`, `IQOQO_AI_MODE=1 make test-parallel`, and `IQOQO_AI_MODE=1 make secret-scan` and confirm zero errors
