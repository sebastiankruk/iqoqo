## 1. Backend Single-Item Household API Support

- [x] 1.1 Add optional `household_id: int | None = Field(default=None, ge=1)` to `ItemUpdateSchema` (`app/api/schemas.py`) and handle `"household_id" in payload.model_fields_set` inside `_update_physical_item` (`app/api/items.py`), enforcing ownership + active household membership (`403` otherwise) and facet cache invalidation; verify via `tests/test_households_api.py`.
- [x] 1.2 Add backend pytest regression cases in `tests/test_households_api.py` covering owner assign, move between households, clear (`null`), non-member `403`, and non-owner household co-member `403` on `PUT/PATCH /api/items/<id>`, verifying all tests fail first then pass cleanly.

## 2. Frontend Bulk & Single-Item Household Assignment UI

- [x] 2.1 Extend `BulkItemVisibilityToolbar` (`frontend/components/collection/bulk-item-visibility-toolbar.tsx`) with a **Household** menu powered by `getHouseholds()` and `bulkSetItemsHousehold` (hidden when user belongs to zero households) supporting household assignment and `"Remove from Household"` (`null`); verify with `frontend/__tests__/components/collection/bulk-item-visibility.test.tsx`.
- [x] 2.2 Enable multi-select item checkboxes and `BulkItemVisibilityToolbar` across `personal` and `household` scopes in `frontend/app/collection/page.tsx` while updating `CollectionGrid` (`frontend/components/collection/collection-grid.tsx`) so non-owned (`is_owner === false`) partner copies never show selection controls; verify via Vitest collection selection tests.
- [x] 2.3 Add `#item-household` select control inside `EditItemDialog` (`frontend/components/item/edit-item-dialog.tsx`) for item owners with >= 1 active household (saving `household_id` when changed) and add EN/PL localization keys in `frontend/messages/{en,pl}.json`; verify with `frontend/__tests__/components/item/edit-item-dialog.test.tsx`.

## 3. Verification, Pretest Docs & Archive Readiness

- [x] 3.1 Update `.context/notes/tests/v1.4.0-manual-pretest-walkthrough.md` with bulk and single-item household assignment checks, run formatting/linters/typecheck/`make validate-openspec` and `IQOQO_AI_MODE=1 make test-parallel`, and confirm zero failures.
- [x] 3.2 Archive completed `household-item-assignment-ui` OpenSpec change cleanly (`openspec archive household-item-assignment-ui --yes`), commit, push `origin release/1.4.0`, and run `make knowledge-sync`.
