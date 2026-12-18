# Design: Household Item Assignment UI (`C190` UX Completion)

## Context

See `proposal.md` for motivation. The backend already implements `PATCH /api/items/bulk/household` (`app/api/items.py`) and the frontend client already defines `bulkSetItemsHousehold` (`frontend/lib/api/households.ts`), while `/collection` (`frontend/app/collection/page.tsx`) supports filtering by `scope=household&household_id=<id>`. However, neither `BulkItemVisibilityToolbar` nor `EditItemDialog` currently exposes household selection, and `ItemUpdateSchema` (`PUT/PATCH /api/items/<id>`) lacks `household_id`.

## Goals / Non-Goals

**Goals:**
- Surface a **Household** bulk action in `BulkItemVisibilityToolbar` on `/collection` for owned items across `personal` and `household` scopes whenever the signed-in user belongs to at least one household.
- Prevent selection of partner-owned items when viewing `scope=household` in `CollectionGrid` / `ItemCard`.
- Support `household_id: int | None` in `ItemUpdateSchema` and `_update_physical_item` (`PUT/PATCH /api/items/<id>`) with strict owner + household membership validation.
- Surface a **Household** `<select>` control in `EditItemDialog` for item owners belonging to at least one household.
- Provide full unit/API test coverage (pytest + Vitest) and update pretest walkthrough docs.

**Non-Goals:**
- Allowing non-owner household members or borrowers to change `Item.household_id` on someone else's copy.
- Supporting multi-household membership per individual physical `Item` copy (`Item.household_id` remains a nullable single FK, preserving unambiguous shelf custody).

## Decisions

1. **Extend `BulkItemVisibilityToolbar` instead of duplicating a second floating toolbar**
   - *Rationale:* A single bottom floating pill already hosts Visibility and Location bulk controls on `/collection`. Adding a third compact popover button (**Household**) when `households.length > 0` reuses query invalidation (`["items"]`, `["stats"]`, `["facetStats"]`, `["households"]`), keyboard escape/outside-click handling, and obeys `/iqoqo-ux-auditor` floating clutter boundaries.
   - *Alternative considered:* Adding a separate toolbar on `/household` or duplicating `BulkAddToolbar`. Rejected to avoid dual selection models and extra visual clutter.

2. **Guard card selection by ownership at both `CollectionGrid` and `toggleItemSelection`**
   - *Rationale:* In `scope=household`, items from multiple owners appear together. Enabling `selectedIds` / `onToggleSelect` on `/collection` for `currentScope === "household"` must skip passing `onToggleSelect` into `ItemCard` whenever `!isManifestationView && item.is_owner === false` so non-owned cards do not render dead checkboxes. `toggleItemSelection` continues enforcing `entry.is_owner !== false` as defense in depth.

3. **Allow `household_id` on `PUT/PATCH /api/items/<id>` strictly for item owners who belong to the target household**
   - *Rationale:* Using `payload.model_fields_set` distinguishes omitted `household_id` (no-op) from explicit `"household_id": null` (unshare). Enforcing `str(item.owner_id) == str(user_id)` and `is_household_member(payload.household_id, user_id)` guarantees an admin or household co-member cannot attach another user's copy to a foreign household, while invalidating facets cache on both old/new household contexts for the owner.
   - *Alternative considered:* Only patching via `PATCH /api/items/bulk/household` in `EditItemDialog`. Rejected because saving other item attributes (`visibility`, `physical_location`, `condition`) together in one atomic `PUT /api/items/<id>` request avoids partial save states.

4. **Lazy-fetch `getHouseholds()` inside `BulkItemVisibilityToolbar` and `EditItemDialog` via React Query**
   - *Rationale:* Shares the cached `["households"]` / `["households", "scope-selector"]` data pattern, avoids plumbing extra props through intermediate wrappers, and gracefully hides the household control if the user has `0` households.

## Risks / Trade-offs

- **Selection checkbox on grouped items in `Items` view** → Already handled by existing `CollectionGrid` item grouping; no change in grouping semantics.
- **Outside-click closing popovers in `BulkItemVisibilityToolbar`** → Keep unified `menuContainerRef` (or per-popover open state resetting sibling popovers when clicked) so only one popover is open at a time and Escape closes whichever popover is active.
