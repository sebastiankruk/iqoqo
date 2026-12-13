## Context

See `proposal.md` for motivation. `app/core/duplicate_service.py` already distinguishes deterministic exact-rule detections (`DUPLICATE_RESOLUTION_HEURISTIC = "heuristic"`, `CLASSIFICATION_AUTO_ACCEPT`) from grey-zone LLM detections (`DUPLICATE_RESOLUTION_LLAMA = "llama"`), while `app/api/admin.py` (`L1686-1834`) and `frontend/components/admin/duplicate-reviewer.tsx` only support single-candidate Merge and Dismiss actions.

## Goals / Non-Goals

**Goals:**

- Register a safe `"duplicates"` ETL plugin (`DuplicatesAutoMergeETLPlugin`) inside `C176`'s `ETLPluginRegistry` that consolidates deterministic `heuristic` shared FRBR pairs within `budget_seconds`.
- Upgrade `/admin/duplicates` with multi-select bulk Merge and bulk Dismiss actions (capped at 50 items per request) for reviewing fuzzy/`llama` candidates efficiently.

**Non-Goals:**

- Unattended auto-merging of `llama` / fuzzy duplicate candidates — LLM detections always require human custodian confirmation.
- Handling personal `Item` (`F5`) scan-time duplicate copies (owned by `C175` in `v1.3.1`).

## Decisions

1. **Deterministic Heuristic-Only Auto-Merge & Survivor Policy (`app/core/duplicate_service.py`):**
   - Implement `run_heuristic_auto_merge(budget_seconds, tier=TIER_ALL, limit=None, dry_run=False)`:
     - Run `run_detection(engine=ENGINE_HEURISTIC, ...)` to refresh exact-rule candidates, then iterate pending `DuplicateCandidate` rows where `resolution_source == DUPLICATE_RESOLUTION_HEURISTIC` using bounded SQL pagination (`SCAN_PAGE_SIZE`).
     - Select survivor deterministically: higher `Item` count (for `Manifestation`) or higher child `Manifestation`/`Expression` count (for `Work`/`Expression`), breaking ties by lowest numeric `id`.
     - Execute `resolve_candidate_merge()` inside a per-pair `try/except` with explicit `db.session.rollback()` on failure so one conflict never corrupts earlier merges or aborts the run; record `EntityAuditLog` (`change_type="auto_duplicate_merge"`).
     - Stop cleanly when `time.monotonic() - start_ts >= budget_seconds`.
   - Register `DuplicatesAutoMergeETLPlugin(name="duplicates", default_budget_minutes=30)` in `app/core/etl_orchestrator.py`.
2. **Bounded Bulk Admin Endpoints & UI (`app/api/admin.py`, `duplicate-reviewer.tsx`):**
   - `POST /api/admin/duplicates/bulk-dismiss` (`candidate_ids: list[int]`, `1 <= len <= 50`) and `POST /api/admin/duplicates/bulk-merge` (`items: list[{candidate_id, primary_id}]`, `1 <= len <= 50`) gated by `_DUPLICATE_WRITE_PERMISSION` (`PermissionName.WRITE_METADATA`).
   - Run each bulk item in its own commit/rollback boundary returning `{succeeded_count, failed_count, errors[]}`.
   - In `DuplicateReviewer`, add per-card selection checkboxes, `"Select all visible"`, floating/sticky bulk action bar, and confirmation `AlertDialog`s for bulk merge and bulk dismiss.

## Risks / Trade-offs

- **Risk:** Heuristic false-positive merge on malformed edition metadata could lose distinct editions if rules loosen. → **Mitigation:** Restrict auto-merge strictly to `DUPLICATE_RESOLUTION_HEURISTIC` exact-identifier (`ean`/`upc`/`barcode`/`isbn13`) and exact normalized title + shared creator matches already classified `CLASSIFICATION_AUTO_ACCEPT`, with `EntityAuditLog` + tombstone audit trail.
- **Risk:** Large bulk merge requests exceed WSGI request timeouts. → **Mitigation:** Enforce hard `<= 50` item limit per synchronous bulk HTTP request (`400` above 50).
