# Proposal: Household Item Assignment UI (`C190` UX Completion)

## Why

Users can currently filter `/collection` by a selected household and backfill all unshared items on `/household`, but they have no UI control to assign specific selected items—or reassign individual copies between multiple households—from `/collection` or `/item/[id]`. Completing both flows closes the remaining UX gap on top of the existing `PATCH /api/items/bulk/household` contract and extends `PUT/PATCH /api/items/<id>` cleanly for single-item editing.

## What Changes

- **Bulk Item Household Assignment (`/collection`)**:
  - Extend `BulkItemVisibilityToolbar` with a **Household** selector popover wired to `bulkSetItemsHousehold` (`PATCH /api/items/bulk/household`) when the user belongs to at least one household, supporting assignment to any joined household or unsharing (`household_id = null`).
  - Enable multi-select item checkboxes cleanly on `/collection` for owned items in both **My Items** (`personal`) and **Home / Family** (`household`) scopes (strictly guarding non-owned household items from selection so users cannot accidentally target partner copies).
- **Single-Item Household Assignment (`PUT/PATCH /api/items/<id>` & `EditItemDialog`)**:
  - Add optional `household_id: int | None` support to `ItemUpdateSchema` and `_update_physical_item` strictly for item owners (`allowed=True`), validating household membership (`403` if non-member) and preserving FRBR/borrower/household-location guardrails.
  - Add a **Household** dropdown (`#item-household`) inside `EditItemDialog` (`frontend/components/item/edit-item-dialog.tsx`) when the signed-in owner belongs to at least one household (with `"None (Personal Only)"` plus each active household).
- **Tests & Documentation**:
  - Add backend pytest coverage for single-item `PUT/PATCH /api/items/<id>` `household_id` validation, membership enforcement, borrower/household-member `403` guards, and facet cache invalidation.
  - Add frontend Vitest tests for `BulkItemVisibilityToolbar` household assignment/unsharing, `EditItemDialog` household selection, and `/collection` scope selection guards.
  - Update `.context/notes/tests/v1.4.0-manual-pretest-walkthrough.md` and EN/PL translation files.

## Capabilities

### New Capabilities

<!-- None; extends the existing family-home-shared-household-collection capability -->

### Modified Capabilities

- `family-home-shared-household-collection`: Add requirements covering bulk selection and per-item assignment/unsharing of owned `F5 Item` copies into specific households across `/collection` and `/item/[id]`, including ownership and membership authorization guards.

## Impact

- Backend: `app/api/schemas.py` (`ItemUpdateSchema`), `app/api/items.py` (`_update_physical_item`), `tests/test_households_api.py`.
- Frontend: `frontend/components/collection/bulk-item-visibility-toolbar.tsx`, `frontend/app/collection/page.tsx`, `frontend/components/item/edit-item-dialog.tsx`, `frontend/messages/{en,pl}.json`, Vitest specs (`frontend/__tests__/components/collection/bulk-item-visibility.test.tsx`, `frontend/__tests__/components/item/edit-item-dialog.test.tsx`).
- OpenSpec: `openspec/changes/household-item-assignment-ui/` (`proposal.md`, `specs/family-home-shared-household-collection/spec.md`, `design.md`, `tasks.md`), ready to archive cleanly into `openspec/specs/family-home-shared-household-collection/spec.md`.
