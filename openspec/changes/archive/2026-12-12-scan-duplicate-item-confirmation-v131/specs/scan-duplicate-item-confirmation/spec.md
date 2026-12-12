# scan-duplicate-item-confirmation Specification

## Purpose

Prevent accidental duplicate personal copies (`F5_Item`) during single and continuous batch scanning by detecting already-owned items on the same `Manifestation` or `Work` and requiring explicit user confirmation before adding another copy.

## ADDED Requirements

### Requirement: Owned-Item Duplicate Guard on Scan Ingestion

`POST /api/scan` MUST detect whether the authenticated user already owns a physical `Item` for the resolved `Manifestation` or parent `Work` during inventory scans and require explicit `confirm_duplicate: true` confirmation before inserting a duplicate copy.

#### Scenario: Exact manifestation or work-level duplicate returns confirmation prompt

- **GIVEN** an authenticated user who already owns an `Item` linked to a `Manifestation` (or a sibling `Manifestation` under the same `Work`)
- **WHEN** they call `POST /api/scan` with `policy="inventory"` and `confirm_duplicate` omitted or `false`
- **THEN** the endpoint MUST NOT create a new `Item` row and MUST return HTTP `409` with `status: "duplicate_item_confirmation_required"`, `match_level` (`"manifestation"` or `"work"`), and `existing_items` summaries
- **AND** items owned by other users MUST NOT trigger a duplicate warning for the caller

#### Scenario: Confirmed duplicate adds second copy cleanly

- **GIVEN** the same user explicitly confirms they want an additional physical copy
- **WHEN** `POST /api/scan` is re-submitted with `confirm_duplicate: true`
- **THEN** the endpoint MUST create the additional `Item` and return HTTP `201` without altering `wishlist` or `catalog` policy behavior

### Requirement: Single and Batch Scanner Confirmation UI

`/scan` MUST surface owned-item duplicate warnings in both single-scan (`SuccessCard`) and continuous batch-scan modes without silently inserting duplicate copies.

#### Scenario: Batch mode pauses duplicate barcode for user decision

- **GIVEN** a user scanning a stack of items in continuous batch mode
- **WHEN** a scanned barcode triggers HTTP `409` `duplicate_item_confirmation_required`
- **THEN** batch mode MUST trigger a warning haptic, halt automatic insertion for that barcode, prompt `"Open existing"` / `"Skip"` / `"Add copy anyway"`, and keep prior queued scans intact
