# user-visibility-defaults-and-consent Specification

## Purpose
User-level default item visibility settings and profile Federation Consent UI.

## Requirements

### Requirement: Default Item Visibility Scoping

The system SHALL default newly registered accounts to `visibility='friends_only'` and `default_item_visibility='friends_only'`, and SHALL apply the user's `default_item_visibility` setting when new items are ingested or scanned.

#### Scenario: New user defaults to friends_only profile and item visibility

- **WHEN** A new `User` account is created without explicit `visibility` or `default_item_visibility`
- **THEN** Both `visibility` and `default_item_visibility` default to `'friends_only'`
- **AND** New scanned or manual items inherit `'friends_only'` (`is_hidden=True`, `is_public=False`) unless overridden

#### Scenario: New item inherits user default visibility

- **WHEN** A user with default_item_visibility='private' scans a barcode
- **THEN** The created Item record has is_public=False.

#### Scenario: Manual item inherits user default visibility

- **WHEN** A user with default_item_visibility='private' adds an item via `POST /api/items/manual` without explicit visibility flags
- **THEN** The created Item record has `is_hidden=True` and `is_public=False`.

### Requirement: Federation Opt-In Consent

The system SHALL require explicit user consent before exposing actor profile or collection data via federation, without bypass based on public user profile visibility.

#### Scenario: Non-consented user returns 404 on WebFinger

- **WHEN** A WebFinger query targets a user with federated_profile=False
- **THEN** The endpoint returns 404 Not Found.

#### Scenario: Public user profile without federation consent is rejected

- **WHEN** A WebFinger or Actor query targets a user with visibility='public' but federated_profile=False (or no consent record)
- **THEN** The endpoint returns 404 Not Found.
