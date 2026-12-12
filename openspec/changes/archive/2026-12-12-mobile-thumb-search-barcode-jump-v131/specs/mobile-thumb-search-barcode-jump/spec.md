# mobile-thumb-search-barcode-jump Specification

## Purpose

Enable mobile users to launch a quick barcode scan directly from the bottom-bar thumb search popup and jump immediately to an owned `Item`, a catalog `Manifestation`, or a prefilled scan fallback while supporting offline cache lookup.

## ADDED Requirements

### Requirement: Barcode-to-Owned-Item Resolution Endpoint

The backend MUST provide a fast, visibility-safe barcode resolution endpoint prioritizing the caller's owned `Item` copies before falling back to catalog `Manifestation` records.

#### Scenario: Owned item resolved via local barcode or manifestation identifier

- **GIVEN** an authenticated user owning an `Item` whose `local_barcode` or parent `Manifestation` (`isbn13`, `ean`, `upc`, `barcode`) matches `<barcode>`
- **WHEN** `GET /api/items/by-barcode/<barcode>` is called
- **THEN** the endpoint MUST return HTTP `200` with the owned `item_id` (and `items[]` list when multiple owned copies exist) plus `manifestation_id`
- **AND** it MUST never leak private `Item`s owned by other users

#### Scenario: Catalog-only or unknown barcode resolution

- **GIVEN** a `<barcode>` matching an existing catalog `Manifestation` not owned by the caller, or no catalog record at all
- **WHEN** `GET /api/items/by-barcode/<barcode>` is called
- **THEN** it MUST return `found: true` with `item_id: null` and `manifestation_id` for catalog-only hits, or `found: false` with the normalized barcode otherwise

### Requirement: Thumb Search Popup Barcode Jump UI and Offline Fallback

The mobile thumb search popup (`Navbar`) MUST expose a `"Barcode scan"` trigger that scans a physical barcode, queries server or offline cache, and navigates directly to the resolved resource.

#### Scenario: Scanning an owned item jumps directly to item detail

- **GIVEN** a mobile user opens the thumb search popup from the bottom navigation bar and taps `"Barcode scan"`
- **WHEN** a barcode matching a single owned `Item` is scanned online (or matched via `findOfflineDuplicate` when offline)
- **THEN** the scanner closes cleanly and routes the user directly to `/item/<id>` (or a copy selector / `/collection?q=<barcode>` when multiple owned copies exist)

#### Scenario: Uncataloged barcode offers scan handoff respecting Federation Hub mode

- **GIVEN** a scanned barcode has no owned or catalog match
- **WHEN** the lookup completes on a standard instance vs a `FEDERATION_HEAD_MODE` instance
- **THEN** the UI MUST notify the user and offer a 1-tap `/scan?q=<barcode>` handoff on standard instances while hiding physical item creation CTAs under `FEDERATION_HEAD_MODE`
