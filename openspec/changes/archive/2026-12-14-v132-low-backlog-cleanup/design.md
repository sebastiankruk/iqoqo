# Design: v1.3.2 Low-Severity Backlog Cleanup

## Architecture & Implementation Notes

1. **Frontend (`cover-art-editor-wrapper.tsx`)**:
   - In `handleCancelBatchRecheck`, wrap `await cancelAdminBatchCoverRefetch(batchTaskId)` in `try/catch`. Only call `setBatchStatus("revoked")` on success; on error, call `toast.error(err instanceof Error ? err.message : tCover("failed"))`.
2. **Backend Barcode Resolver (`app/core/barcode_resolver.py`)**:
   - Delete lines 93–97 (`if len(barcode) == 13 and barcode.startswith("570201"): ...`) because lines 77–78 already set `category_hint = "lego"`, which is unconditionally returned at lines 86–88.
3. **Backend Admin ETL Listing (`app/api/admin.py`)**:
   - In `list_etl_plugins`, query the max `(started_at, id)` or latest `ETLPluginRun.id` per `plugin_name` via a grouped subquery (`func.max(ETLPluginRun.id)` grouped by `plugin_name` or window/subquery), then fetch those `ETLPluginRun` rows in one `SELECT ... WHERE id IN (...)` and map by `plugin_name`.
