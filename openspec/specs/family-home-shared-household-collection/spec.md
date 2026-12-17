# family-home-shared-household-collection Specification

## Purpose

Enable first-class `Household` (Family / Home) shared collections where physical `F5 Item` copies keep their individual `owner_id` provenance while gaining unified `Home / Family` browsing, collaborative shelf location updates, household-aware `/scan` duplicate alerts, and isolated per-member reading tracking without formal loan requests (`C190`).

## Requirements

### Requirement: FRBR-Pure Household Membership and Non-Mutating Invite Flow

The system MUST model `Household`, `HouseholdMember` (`owner` / `member`), and SHA-256 hashed `HouseholdInvite` tokens (`256-bit` entropy), preserve non-null individual `Item.owner_id` on every physical copy, reject `GET` invite mutations, and clear `Item.household_id` for a departing user's items when they leave or are removed.

#### Scenario: Creating and accepting a household invite safely across scanners and browsers

- **GIVEN** a household owner generating an invite link via `POST /api/households/<id>/invites`
- **WHEN** an automated mail scanner or browser prefetch performs `GET /api/households/invites/<token>` (or renders `/household/join/<token>`)
- **THEN** the system MUST store only the SHA-256 hash (`token_hash`) in `auth.household_invites`, serve `/household/join/<token>` with `Referrer-Policy: no-referrer`, and perform zero database mutations on `GET`
- **AND WHEN** an authenticated invitee explicitly invokes `POST /api/households/invites/<token>/accept`
- **THEN** the invitee MUST become an active `HouseholdMember` (`uses_count` incremented atomically) and must fail cleanly with `404`/`410` if expired, exhausted, or revoked

#### Scenario: Leaving a household preserves individual F5 Item ownership

- **GIVEN** User B owning 10 physical `Item` rows linked to `Household H` (`owner_id=User B`, `household_id=H`)
- **WHEN** User B leaves `Household H` (or is removed by an owner)
- **THEN** all of User B's items MUST retain `owner_id=User B` while having `household_id` set to `NULL`, removing them from `Household H`'s shared view without data loss

### Requirement: Unified `Home / Family` Scope, Shared Shelf Editing, and Household Scan Guard

Active household members MUST be able to browse all household-shared items via `scope=household` (SQL-paginated), edit shared `Item.physical_location` without gaining destructive ownership rights, and receive household duplicate warnings during `/scan`.

#### Scenario: Household member edits shelf location without gaining delete permission

- **GIVEN** User A and User B are members of `Household H`, and User A owns `Item I` with `household_id=H`
- **WHEN** User B requests `GET /api/items?scope=household` or updates `Item I.physical_location`
- **THEN** `GET /api/items?scope=household` MUST return `Item I` (SQL `LIMIT`/`OFFSET` paginated) and User B's `physical_location` update MUST succeed with audit logging
- **AND WHEN** User B attempts to delete `Item I`, transfer ownership, or change its `visibility`, or when non-member User C queries `scope=household`
- **THEN** the API MUST reject the unauthorized action with HTTP `403` (or empty/403 for User C)

#### Scenario: `/scan` warns when another household member already owns a copy

- **GIVEN** User A owns a household-shared copy of `Manifestation M` located at `"Living Room Shelf 2"`
- **WHEN** household member User B scans `Manifestation M`'s barcode (`C175` duplicate check)
- **THEN** the scan check MUST return `household_matches` identifying User A and `"Living Room Shelf 2"`, prompting `"Open Household Copy"` vs `"Add My Own Copy"`

### Requirement: Independent Per-Member Personal Reading State on Household Copies

Each household member MUST be able to track independent reading status (`want_to_read`, `reading`, `read`, etc.) and `reading_sessions` on any household-shared `Item` without mutating the copy owner's `Item.status` or requiring a formal Loan request.

#### Scenario: Spouse logs independent reading progress on partner's physical book

- **GIVEN** User A owns `Item I` (`status="read"`, `household_id=H`) and spouse User B is a member of `Household H`
- **WHEN** User B calls `PUT /api/items/<I>/my-reading` (`status="reading"`) and `POST /api/items/<I>/my-reading/sessions`
- **THEN** User B's `UserItemReadingState` MUST record `status="reading"` and session minutes for User B's Work reading rollup (`compute_work_reading_rollup`)
- **AND** User A's `Item.status` (`"read"`) and User A's reading sessions MUST remain completely unchanged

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
