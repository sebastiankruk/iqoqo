# Tasks: Fix LEGO Set Ingestion, Status Check Constraints & Scanner Classification

## Database Migration & Guardrails (P0)

- [x] Add linear Alembic migration (`down_revision = "v1_4_0_friends_only_defaults"`, `revision = "v1_4_5_lego_status_checks"`, `<= 32` chars) updating:
  - `inventory.items.ck_items_status` with full canonical `ITEM_STATUSES` (including `want_to_build`, `building`, `built`).
  - `inventory.user_work_intents.ck_user_work_intents_status` with full canonical `WORK_INTENT_STATUSES` (including `want_to_build`, `building`, `built`).
  - `inventory.user_item_reading_states.ck_user_item_reading_states_status` to align with canonical `ITEM_STATUSES` (preserving/migrating any legacy rows).
- [x] Add Alembic-head schema parity test verifying `ck_items_status`, `ck_user_work_intents_status`, and `ck_user_item_reading_states_status` accept every value in `ITEM_STATUSES` / `WORK_INTENT_STATUSES`.

## Frontend Scanner & Manual Entry (P1)

- [x] Update `frontend/components/scanner/success-card.tsx` to map all LEGO formats (`lego`, `standard_set`, `ucs_collector_set`, `technic_set`, `minifigure_series`, `polybag`, `modular_building`, `unknown_lego`) plus `magazine`/`audiobook` via `MEDIA_REGISTRY` / `SCAN_FORMATS` (badge, icon, `<select>` options, and `normalizeFormat()`).
- [x] Update `SuccessCard` identifier handling (`isBarcodelike`) to recognize 3–7 digit LEGO set numbers (`^\d{3,7}(?:-\d{1,2})?$`) when `meta.category === "lego"` or `meta.set_number`/`meta.set_num` is present, and avoid sending `format: "book"` / `barcode: ""` on `POST /api/scan`.
- [x] Update `frontend/components/scanner/disambiguation-sheet.tsx` to render LEGO/puzzle icons and human-readable format badges.
- [x] Update `frontend/components/scanner/manual-entry-form.tsx::handleLookup()` to pass `?format=${encodeURIComponent(formData.format)}` and preserve LEGO format on lookup response.
- [x] Update `frontend/app/scan/page.tsx::handleManualSubmit()` to preserve specific LEGO sub-formats (e.g. `technic_set`) instead of collapsing them via `mapFormatToApi()`.

## Backend Manual Add & Scanner (P1 / P2)

- [x] Update `app/api/items.py::add_item_manual()` for `category == "lego"` to store `set_number` in `meta["set_number"]`, `barcode` (not `isbn13`), populate `format` / `format_type` (default `MediaFormat.STANDARD_SET`), and deduplicate by `set_number` / `barcode`.
- [x] Update `app/api/scanner.py` to guard the numeric Discogs Release ID shortcut (`len <= 8`, L979–986) against preempting `payload.meta` or LEGO format hints, and handle unset `format_hint` LEGO queries without defaulting to `"BOOK"` (L367–386, L533–565).
- [x] Make `ingest_from_meta()` + `_scan_to_library()` transactional (defer commit until `Item` insert succeeds) so failed scans do not leave orphaned `Work`/`Expression`/`Manifestation` rows.

## Regression Tests

- [x] Add backend `pytest` tests covering `POST /api/scan` (inventory + wishlist + Discogs guard + rollback atomicity) and `POST /api/items/manual` (LEGO `21065` persistence & dedup reusing existing manifestation).
- [x] Add frontend `Vitest` tests covering `SuccessCard` (Rebrickable `standard_set` payload with `21065-1`) and `ManualEntryForm` (inline lookup `?format=lego` + sub-format preservation).

## Verification & Prod Follow-up

- [x] Run `make secret-scan`, `make lint`, and `make test-parallel` on dev machine before pushing and archiving this OpenSpec change.
- [ ] On prod after deploy: run `flask db upgrade`, retry adding LEGO set `21065` (should reuse orphaned `Manifestation 10021` cleanly) and verify manual LEGO add succeeds. *(Tracked in PR post-deploy checklist.)*
- [ ] Optional P3 follow-up: investigate Allegro `/offers/listing` HTTP `403` under `auth_mode=user_context` observed for barcode `800969516602` (`14:28:55–14:28:58`). *(Tracked as separate P3 follow-up.)*
