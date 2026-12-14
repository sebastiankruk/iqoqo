## 1. Frontend Cover Editor

- [x] 1.1 Wrap `cancelAdminBatchCoverRefetch(batchTaskId)` in `try/catch` with `toast.error` in `frontend/components/admin/cover-editor/cover-art-editor-wrapper.tsx`
- [x] 1.2 Add unit test verifying failed cancellation shows `toast.error` and preserves `batchStatus`

## 2. Backend Cleanup

- [x] 2.1 Remove unreachable `570201` fallback branch in `app/core/barcode_resolver.py`
- [x] 2.2 Consolidate per-plugin latest `ETLPluginRun` lookup in `list_etl_plugins` (`app/api/admin.py`) into a single query
- [x] 2.3 Verify existing & new backend/frontend tests and linters pass (`make test-parallel`, `make lint`, `make secret-scan`)
