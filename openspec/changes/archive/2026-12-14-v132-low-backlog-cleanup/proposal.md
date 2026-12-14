# Proposal: v1.3.2 Low-Severity Backlog Cleanup

## Why

The final code review of `release/1.3.2` (`.context/notes/review/1.3.2/final-release-review.md`) confirmed all critical, security, SRE, and test gates pass, while logging three non-blocking `LOW` backlog items across the frontend cover editor, barcode resolver, and admin ETL plugin listing endpoint. Addressing these in a focused post-release cleanup keeps the codebase free of dead branches, unhandled UI promise rejections, and per-plugin query loops.

## What Changes

- Wrap `cancelAdminBatchCoverRefetch(batchTaskId)` in `try/catch` with a user-visible `toast.error` in `frontend/components/admin/cover-editor/cover-art-editor-wrapper.tsx`.
- Remove the unreachable `570201` LEGO fallback branch in `app/core/barcode_resolver.py` (already dispatched earlier via `category_hint = "lego"`).
- Consolidate the per-plugin `SELECT ... LIMIT 1` queries in `list_etl_plugins` (`app/api/admin.py`) into a single batched/grouped query.

## Capabilities

### New Capabilities

- `v132-low-backlog-cleanup`: Clean error handling on batch cover recheck cancellation, dead-branch removal in barcode resolution, and single-query latest-run lookup in `list_etl_plugins`.

### Modified Capabilities

- None.

## Impact

- `frontend/components/admin/cover-editor/cover-art-editor-wrapper.tsx`
- `app/core/barcode_resolver.py`
- `app/api/admin.py`
- Unit tests covering `handleCancelBatchRecheck` error handling, `ingest_by_hint`, and `list_etl_plugins`.
