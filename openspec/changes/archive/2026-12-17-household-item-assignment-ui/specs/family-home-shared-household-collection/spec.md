## ADDED Requirements

### Requirement: Bulk and Per-Item Household Assignment for Owned Physical Copies

Item owners who belong to one or more active households MUST be able to assign, move, or unshare specific owned physical `F5 Item` copies directly from the `/collection` bulk toolbar and from the single-item edit dialog without altering individual `Item.owner_id` ownership or `Item.visibility`.

#### Scenario: Assigning selected items to a chosen household from `/collection`

- **WHEN** an authenticated collector selects one or more owned items on `/collection` (in `personal` or `household` scope) and picks a target household in the bulk toolbar **Household** selector
- **THEN** the frontend MUST invoke `PATCH /api/items/bulk/household` with `{ item_ids, household_id }`
- **AND** the selected items MUST be linked to that household (`Item.household_id = household_id`) while preserving `Item.owner_id` and invalidating item and facet queries

#### Scenario: Unsharing or moving items from `household` scope while protecting partner copies

- **WHEN** a member views `/collection?scope=household`
- **THEN** multi-select checkboxes MUST be rendered only for physical items owned by the current user (`is_owner !== false`), hiding selection controls for other household members' copies
- **AND WHEN** the user selects their own copies and chooses **Remove from Household** (`household_id = null`) or another joined household
- **THEN** only the user's selected copies MUST be detached or reassigned while partner-owned items remain untouched

#### Scenario: Assigning or clearing a household inside single-item edit (`PUT/PATCH /api/items/<id>`)

- **GIVEN** an authenticated item owner belonging to at least one household who opens the item edit dialog on `/item/[id]`
- **WHEN** the owner selects a target household (or `"None (Personal Only)"`) and submits the form (`PUT /api/items/<id>`)
- **THEN** the backend MUST validate that the caller owns the item and is an active member of any non-null `household_id`, persist `Item.household_id`, invalidate user facet caches, and return the serialized `Item`

#### Scenario: Rejecting unauthorized `household_id` mutations on `/api/items/<id>`

- **WHEN** a borrower, non-owner household member, non-member of target `household_id`, or non-owner attempts to send `household_id` in `PUT/PATCH /api/items/<id>`
- **THEN** the backend MUST reject the mutation with HTTP `403` (or `404` for unauthorized item access) without modifying `Item.household_id`
