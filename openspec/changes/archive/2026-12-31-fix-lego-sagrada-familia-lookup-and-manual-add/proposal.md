# Proposal: Fix LEGO Set Ingestion, Status Check Constraints & Scanner Classification (Sagrada Família 21065)

## Problem Statement

On **prod** (`2026-12-31 14:22–14:33 UTC`, Alembic head `v1_4_0_friends_only_defaults`), adding LEGO set **Sagrada Família (`21065`)** failed through both ingestion paths:

1. **Both scanner add (`POST /api/scan`) and manual add (`POST /api/items/manual`) returned HTTP 500**: Four consecutive `psycopg.errors.CheckViolation` errors on `inventory.items` constraint `ck_items_status` rejected the canonical LEGO default status `'want_to_build'`.
2. **Scanner UI misclassified the Rebrickable LEGO lookup result as `"Book / Text"`**: `GET /api/lookup/21065?format=lego` returned HTTP 200 with valid LEGO metadata (`format: "standard_set"`, `category: "lego"`, `set_number: "21065-1"`), but `SuccessCard` rendered it as `"Book / Text"` and dropped the set number.

This change updates the OpenSpec record with the verified live-prod forensic findings. No application code, migrations, or prod DB rows were modified here.

## Root Causes (Verified)

- **P0 — Stale PostgreSQL `CHECK` constraints reject LEGO statuses (`want_to_build`, `building`, `built`)**:
  - `inventory.items.ck_items_status` (`migrations/versions/v0_7_18_fixes.py`) allows only 20 pre-LEGO values — missing `'want_to_build'`, `'building'`, `'built'`.
  - `inventory.user_work_intents.ck_user_work_intents_status` (`migrations/versions/v0_7_18_fixes.py`) allows only 15 pre-LEGO values — missing `'want_to_build'`, `'building'`, `'built'` (breaks LEGO wishlisting too).
  - `inventory.user_item_reading_states.ck_user_item_reading_states_status` (`migrations/versions/v1_4_0_households_and_reading.py`, hardcoded legacy `_ITEM_STATUSES` tuple) misses `'want_to_build'`, `'building'`, `'built'` plus `'ordered'`, `'damaged'`, `'unread'`, `'want_to_listen'`, `'listening'`, `'listened'`, `'want_to_watch'`, `'watching'`, `'watched'`, `'want_to_play'`, `'played'` relative to `app/db/core.py::ITEM_STATUSES`.
  - No migration updated these constraints when LEGO statuses were added to `shared/taxonomy.yaml` / `app/core/taxonomy.py`. SQLite `pytest` runs `db.create_all()` from `app/db/core.py`, and `tests/test_ontology.py::test_model_check_constraints_defined` only checks constraint names, so CI missed the Alembic drift.
- **P1 — Scanner UI misclassifies LEGO lookup as `"Book / Text"`**:
  - `frontend/components/scanner/success-card.tsx` lacks LEGO format mappings in `normalizeFormat()` (L77–91), `formatDisplay` (L152–156), fallback icon (L292–302), and `<select>` options (L356–371); `isBarcodelike = /^[\dX]{8,14}$/i` (L113) rejects 3–7 digit set numbers (`21065`, `21065-1`), sending `barcode: ""` and `format: "book"`.
  - `frontend/components/scanner/disambiguation-sheet.tsx` (L62–98) also lacks LEGO/puzzle icon and label handling.
- **P1 — Manual entry mishandles LEGO metadata and inline lookup**:
  - `app/api/items.py::add_item_manual()` (L1974–2002) writes `payload.ISBN` (`"21065"`) to `Manifestation.isbn13` instead of `barcode` / `meta["set_number"]`, leaves `format` / `format_type` `NULL`, and deduplicates only on `isbn13`.
  - `frontend/components/scanner/manual-entry-form.tsx::handleLookup()` (L185) omits `?format=${formData.format}`, skipping `LegoLookupStrategy`.
  - `frontend/app/scan/page.tsx::handleManualSubmit()` (L529) collapses specific LEGO sub-formats (e.g. `technic_set`) via `mapFormatToApi()` to generic `"lego"`.
- **P2 — Scanner backend edge cases & transaction atomicity**:
  - `app/api/scanner.py` (L367–386, L533–565) skips `LegoLookupStrategy` on unset `format_hint` and defaults format to `"BOOK"`.
  - `app/api/scanner.py` (L979–986) treats numeric `barcode <= 8` digits with `format_hint is None` as a Discogs ID before `payload.meta` or `_ingest_by_hint`.
  - `app/core/ingest.py::ingest_from_meta()` commits `Work`/`Expression`/`Manifestation` before `_scan_to_library()` inserts `Item`, leaving orphaned `Work 10297` / `Expression 10030` / `Manifestation 10021` on prod.
- **P3 — Operational note (Allegro 403)**:
  - `GET /api/lookup/800969516602?format=lego` (`14:28:55–14:28:58`) hit HTTP 403 on Allegro `/offers/listing` even with `auth_mode=user_context` (and `800969516602` is neither EU LEGO GS1 `570201...` nor US LEGO UPC `673419...`).

## Goals

- Bring PostgreSQL `CHECK` constraints (`ck_items_status`, `ck_user_work_intents_status`, `ck_user_item_reading_states_status`) into full parity with canonical taxonomy statuses via a single linear Alembic migration, guarded by a CI parity test.
- Preserve LEGO format, icons, labels, and set numbers (`21065`, `21065-1`) in `SuccessCard`, `DisambiguationSheet`, and `ManualEntryForm`.
- Fix `POST /api/items/manual` and `POST /api/scan` handling of LEGO metadata, numeric set numbers, and transaction atomicity.

## Non-Goals

- No application code, Alembic migration, or prod DB modifications are performed in this planning update.
- Allegro marketplace `/offers/listing` 403 OAuth scope/access investigation is tracked as a separate P3 operational note and not fixed as part of this change.
