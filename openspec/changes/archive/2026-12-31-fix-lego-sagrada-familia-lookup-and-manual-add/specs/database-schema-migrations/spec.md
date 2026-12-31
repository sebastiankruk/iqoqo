## ADDED Requirements

### Requirement: Status Check Constraint Parity with Taxonomy

PostgreSQL and SQLite database `CHECK` constraints for item progress, work intent, and reading-state statuses MUST accept every canonical value defined in `app/db/core.py` (`ITEM_STATUSES` and `WORK_INTENT_STATUSES`), including LEGO build statuses (`want_to_build`, `building`, `built`), following an Alembic upgrade to head.

#### Scenario: Inserting a LEGO item with default status succeeds

- **WHEN** a LEGO manifestation is added to inventory via `POST /api/scan` or `POST /api/items/manual` on an Alembic-upgraded PostgreSQL database
- **THEN** inserting the `inventory.items` row with `status = 'want_to_build'` and `collection_status = 'available'` succeeds without violating `ck_items_status`
- **AND** updating the item status to `'building'` or `'built'` succeeds

#### Scenario: Wishlisting a LEGO work succeeds

- **WHEN** a user adds a LEGO set to their wishlist (`policy = 'wishlist'` or `collection_status = 'wish_list'`)
- **THEN** inserting or updating `inventory.user_work_intents` with `status = 'want_to_build'` succeeds without violating `ck_user_work_intents_status`

#### Scenario: Reading-state constraint stays aligned with canonical item statuses

- **WHEN** Alembic migrates `inventory.user_item_reading_states` to head
- **THEN** `ck_user_item_reading_states_status` accepts every value in `ITEM_STATUSES` (including `want_to_build`, `building`, `built`, `ordered`, `damaged`, `unread`, and media-specific `want_to_*` / progress statuses) while preserving compatibility with existing rows

#### Scenario: Automated migration parity test prevents future drift

- **WHEN** the test suite runs against a database migrated through Alembic head
- **THEN** a parity test verifies `ck_items_status`, `ck_user_work_intents_status`, and `ck_user_item_reading_states_status` accept every status in `ITEM_STATUSES` and `WORK_INTENT_STATUSES`
