# rebrickable-lego-ingestion-and-ui Specification

## Purpose

Enable automated ingestion of LEGO sets via Rebrickable (by barcode or LEGO Set Number) and project LEGO-specific attributes across the UI.

## Requirements

### Requirement: Rebrickable LEGO Lookup Strategy & Graceful Fallback

The scanner API (`/api/scanner/lookup`) SHALL support `lego` media lookups by EAN/UPC barcode and by LEGO Set Number (`10318` or `10318-1`) via `app/utils/rebrickable.py` (routed through SSRF-safe `http_client.py`), and SHALL fall back gracefully to manual entry with pre-filled identifiers if Rebrickable is unconfigured or returns no match.

#### Scenario: Collector looks up LEGO set `10318`

- **GIVEN** `REBRICKABLE_API_KEY` is configured (Fernet-encrypted at rest)
- **WHEN** the user queries `10318` with `media_type="lego"`
- **THEN** `LegoLookupStrategy` normalizes `10318` to `10318-1`, fetches the set metadata (`title`, `piece_count`, `minifig_count`, `year`, `cover_url`), and records `prov:wasDerivedFrom` `"rebrickable"`.

#### Scenario: Rebrickable lookup fails or API key is unconfigured

- **GIVEN** `REBRICKABLE_API_KEY` is unset or external lookup fails
- **WHEN** the user scans a LEGO barcode
- **THEN** the API returns a graceful not-found response without generating fake metadata, pre-filling the scanned barcode in the manual entry form.

### Requirement: Rebrickable Set Number Validation, N+1 Elimination, and First-Class LEGO FRBR Columns (`C-02`, `C-03`)

`app/utils/rebrickable.py`, `app/core/ingest.py`, and `app/api/scanner.py` MUST prevent URL path traversal on set numbers, avoid per-candidate N+1 `/minifigs/` HTTP requests during search, populate first-class `Manifestation` columns (`ean`, `upc`, `format_type`), and prioritize `570201` LEGO GS1 barcodes.

#### Scenario: Reject path-traversal or free-text strings in `fetch_rebrickable_set`

- **GIVEN** a non-set-number query such as `"../../users/profile"` or `"Star Wars Millennium Falcon"`
- **WHEN** `fetch_rebrickable_set()` or `_fetch_minifig_count()` is called
- **THEN** it MUST validate the normalized string against `^\d{3,7}(?:-\d{1,2})?$` and return `None` / `0` without issuing an outbound HTTP request with an unvalidated path segment.

#### Scenario: Avoid N+1 `/minifigs/` requests during `search_rebrickable_sets`

- **GIVEN** a search query returning 10 candidate sets from `GET /api/v3/lego/sets/`
- **WHEN** `search_rebrickable_sets()` formats the candidate list
- **THEN** it MUST NOT execute per-candidate `/minifigs/` HTTP requests, keeping candidate search latency bounded.

#### Scenario: Populate `Manifestation.ean`, `Manifestation.upc`, `Manifestation.format_type`, and `Work.meta["theme"]` for LEGO sets

- **GIVEN** LEGO metadata ingested via either `IngestService.ingest_lego_from_barcode()` or `IngestService.ingest_from_meta()`
- **WHEN** the FRBR Work, Expression, and Manifestation are persisted
- **THEN** `Expression.content_type` MUST equal `"lego"`, `Manifestation.format_type` MUST be populated (e.g. `"standard_set"`), `Manifestation.ean` (13-digit) or `Manifestation.upc` (12-digit) MUST be set, and `Work.meta["theme"]` MUST be preserved.

#### Scenario: Route `570201xxxxxxx` LEGO GS1 barcode to LEGO even when scanner tab defaults to `book`

- **GIVEN** a 13-digit barcode starting with `"570201"` (e.g. `"5702018068229"`)
- **WHEN** `GET /api/scanner/lookup/5702018068229?format=book` is called
- **THEN** the scanner endpoint MUST recognize the official LEGO GS1 prefix, query `LegoLookupStrategy`, and return/store `category: "lego"` and `format: "standard_set"`.

### Requirement: Scanner SuccessCard Preserves LEGO Format and Set Number

When `/api/lookup/<query>` returns a LEGO manifestation (such as Rebrickable `category: "lego"`, `format: "standard_set"`, `set_number: "21065-1"`), the scanner UI MUST display it as a LEGO set and preserve both its LEGO format and set number when submitting `POST /api/scan`.

#### Scenario: Rebrickable standard_set displays as LEGO and submits LEGO metadata

- **WHEN** `GET /api/lookup/21065?format=lego` returns `{ title: "Sagrada Família", category: "lego", format: "standard_set", set_number: "21065-1" }`
- **THEN** `SuccessCard` renders a LEGO badge and icon (not `"Book / Text"` or `BookOpen`)
- **AND** the format selector includes LEGO format options and selects the LEGO format instead of falling back to `"book"`
- **AND** the identifier display shows the LEGO set number (`21065-1` / `21065`) rather than hiding it under the 8–14 digit barcode rule
- **AND** clicking Add sends `POST /api/scan` with the LEGO format and set number preserved

### Requirement: Manual LEGO Creation Persists LEGO Taxonomy and Set Number

Manual entry and inline lookup MUST propagate the selected LEGO format and persist LEGO-specific fields accurately without polluting `isbn13`.

#### Scenario: Inline lookup in ManualEntryForm sends format hint

- **WHEN** a user selects format `lego` (or a LEGO sub-format) in `ManualEntryForm`, enters identifier `21065`, and clicks Lookup
- **THEN** the client calls `/api/lookup/21065?format=<selected_format>` so `LegoLookupStrategy` is invoked
- **AND** submitting the form from `ScanPage` preserves specific LEGO sub-formats rather than collapsing them to generic `"lego"`

#### Scenario: POST /api/items/manual stores LEGO fields and creates item

- **WHEN** a user submits `POST /api/items/manual` with a LEGO format and identifier `21065`
- **THEN** the backend stores `21065` in `Manifestation.barcode` and `meta["set_number"]`, NOT in `Manifestation.isbn13`
- **AND** `Manifestation.format` and `Manifestation.format_type` are populated with the LEGO format (defaulting to `standard_set`)
- **AND** deduplication checks existing LEGO manifestations by `set_number` and `barcode` before creating a new `Work`/`Expression`/`Manifestation`
- **AND** the created `Item` is saved with `status = 'want_to_build'` and returns HTTP `200`/`201`

### Requirement: Scanner Protects LEGO Numeric Set Numbers and Transaction Atomicity

`POST /api/scan` MUST not hijack numeric LEGO set numbers as Discogs Release IDs and MUST avoid leaving orphaned catalog records if item creation fails.

#### Scenario: Numeric LEGO set number is not hijacked by Discogs lookup

- **WHEN** `POST /api/scan` receives `barcode: "21065"` alongside `payload.meta` (or a LEGO format hint)
- **THEN** the endpoint does not call `fetch_discogs_by_id("21065")` before using `payload.meta` or `_ingest_by_hint`

#### Scenario: Failed Item insert rolls back Manifestation creation

- **WHEN** `_scan_to_library()` fails to insert an `Item` (for example due to a database constraint error)
- **THEN** any newly created `Work`, `Expression`, and `Manifestation` from the same request are rolled back so no orphan catalog records remain
