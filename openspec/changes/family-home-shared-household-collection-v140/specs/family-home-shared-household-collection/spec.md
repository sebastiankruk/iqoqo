# family-home-shared-household-collection Specification

## Purpose

Enable first-class `Household` (Family / Home) shared collections where physical `F5 Item` copies keep their individual `owner_id` provenance while gaining unified `Home / Family` browsing, collaborative shelf location updates, household-aware `/scan` duplicate alerts, and isolated per-member reading tracking without formal loan requests (`C190`).

## ADDED Requirements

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
