## ADDED Requirements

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
