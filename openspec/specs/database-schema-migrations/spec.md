# database-schema-migrations Specification

## Purpose

Defines requirements for consolidating database migration history into a single baseline, providing an automated upgrade bridge for clean 0.7.17 production databases, isolating configuration settings, and extracting data backfills.

## Requirements

### Requirement: Consolidated Baseline Migration
The system SHALL consolidate all historical database migrations into a single linear baseline migration `v0_7_18_baseline` that represents the canonical v0.7.18 schema.

#### Scenario: Initializing fresh database

- **WHEN** `flask db upgrade` is executed on an empty database
- **THEN** all schemas, tables, indexes, and constraints are created directly from `v0_7_18_baseline` in a single pass

### Requirement: Automated Production Upgrade Bridge for Head f65648a6aaf4
The system SHALL detect existing production databases at revision `f65648a6aaf4` (clean v0.7.17 head) and stamp them to `v0_7_18_baseline` without executing duplicate DDL or raising missing-revision errors.

#### Scenario: Upgrading clean v0.7.17 production database

- **WHEN** a production instance at revision `f65648a6aaf4` executes the upgrade process
- **THEN** the upgrade bridge stamps the database to `v0_7_18_baseline` without error, preserving all data and preparing for subsequent migrations

### Requirement: Decoupling Data Migrations from Schema DDL
The system SHALL execute heavy data repairs and backfills through standalone operational scripts rather than within Alembic migration transactions.

#### Scenario: Running schema migrations during container deployment

- **WHEN** database migration commands run during deployment
- **THEN** only structural schema DDL is executed and no unbounded table scans or mass row updates occur inside migration transactions

### Requirement: Configuration Schema Isolation and Foreign Key Integrity
The system SHALL place instance settings in a dedicated `config` schema and declare explicit cascading or nullifying behaviors on foreign keys.

#### Scenario: Deleting referenced user or entity

- **WHEN** an entity referenced by optional relationships is deleted
- **THEN** referencing foreign keys are safely set to NULL rather than causing integrity constraint violations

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
