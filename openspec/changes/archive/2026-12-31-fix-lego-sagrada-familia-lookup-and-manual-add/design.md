# Design: Fix LEGO Set Ingestion, Status Check Constraints & Scanner Classification

## Verified Incident Timeline (Prod, `2026-12-31 UTC`)

Evidence gathered from `iqoqo-web-1` logs, `inventory.scan_telemetry`, and `catalog`/`inventory` tables (Alembic head `v1_4_0_friends_only_defaults`):

| Time (UTC) | Event | Outcome / Telemetry |
| --- | --- | --- |
| `14:22:24` | `GET /api/lookup/21065?format=lego` | `404` (`REBRICKABLE_API_KEY` not yet configured; Allegro `/sale/products` returned `403` with `auth_mode=client_credentials`). Telemetry ID `1464`. |
| `14:24:22–14:24:25` | `GET /api/lookup/800969516602?format=lego` | `404` (Allegro `/sale/products` `403`). Telemetry ID `1465`. |
| `14:25:02–14:25:03` | `GET /api/lookup/sagrada%20familia?format=lego` | `404` (Allegro `/sale/products` `403`). Telemetry ID `1466`. |
| `14:25:49–14:25:58` | Admin completed Allegro device flow | `auth_mode=user_context` activated. |
| `14:28:28` | `PUT /api/v1/admin/settings?category=external_apis` | `REBRICKABLE_API_KEY` saved. |
| `14:28:37` | `GET /api/lookup/sagrada%20familia?format=lego` | `200` (`search`, 128 KB candidate payload). Telemetry ID `1467`. |
| `14:28:55–14:28:58` | `GET /api/lookup/800969516602?format=lego` | `404` (Allegro `/offers/listing` `403` under `auth_mode=user_context`; barcode is neither EU GS1 `570201...` nor US UPC `673419...`). Telemetry ID `1468`. |
| `14:29:09` | `GET /api/lookup/21065?format=lego` | `200` from Rebrickable (`Sagrada Família`, `set_number: "21065-1"`, `format: "standard_set"`, `category: "lego"`). Telemetry ID `1469`. |
| `14:29:32` | `POST /api/scan` | **`500`** `CheckViolation` on `ck_items_status` (`status='want_to_build'`, `collection_status='available'`, `manifestation_id=10021`). |
| `14:29:51` | `GET /api/lookup/21065?format=lego` | `200` from `database` (orphaned `Manifestation 10021`). Telemetry ID `1470`. |
| `14:29:53` | `POST /api/scan` | **`500`** `CheckViolation` on `ck_items_status` (`status='want_to_build'`, `manifestation_id=10021`). |
| `14:32:41` | `POST /api/items/manual` | **`500`** `CheckViolation` on `ck_items_status` (`status='want_to_build'`, `manifestation_id=10022` rolled back). |
| `14:32:51` | `POST /api/items/manual` | **`500`** `CheckViolation` on `ck_items_status` (`status='want_to_build'`, `manifestation_id=10023` rolled back). |

### Current Prod DB Orphan State

- `Work 10297` (`"Sagrada Família"`) → `Expression 10030` (`content_type='lego'`) → `Manifestation 10021` (`format='standard_set'`, `format_type='standard_set'`, `barcode='21065'`, `meta.set_number='21065-1'`, `meta.category='lego'`, `meta.data_source='rebrickable'`).
- **0 items** attached. Once the migration runs, re-adding `21065` via scanner or dedup-aware manual entry will reuse `Manifestation 10021` cleanly.
- Manual attempts (`10022`, `10023`) were created inside the `add_item_manual()` transaction and rolled back on failure.

## Architecture & Fix Design

### 1. Alembic Migration (P0)

- **Revision metadata**:
  - `down_revision = "v1_4_0_friends_only_defaults"`
  - `revision = "v1_4_5_lego_status_checks"` (25 chars, strictly `<= 32` for PostgreSQL `alembic_version.version_num` `VARCHAR(32)`).
  - Single linear DAG head preserved.
- **Constraint updates (idempotent drop-if-exists + create)**:
  1. `inventory.items.ck_items_status`: replace 20-value legacy check with full canonical `ITEM_STATUSES` (`COLLECTION_STATUSES + PROGRESS_STATUSES`, including `'want_to_build'`, `'building'`, `'built'`).
  2. `inventory.user_work_intents.ck_user_work_intents_status`: replace 15-value legacy check with full canonical `WORK_INTENT_STATUSES` (`(*PROGRESS_STATUSES, "fulfilled")`, including `'want_to_build'`, `'building'`, `'built'`).
  3. `inventory.user_item_reading_states.ck_user_item_reading_states_status`: `v1_4_0_households_and_reading.py` hardcoded a legacy `_ITEM_STATUSES` tuple missing 14 canonical statuses (`'want_to_build'`, `'building'`, `'built'`, `'ordered'`, `'damaged'`, `'unread'`, `'want_to_listen'`, `'listening'`, `'listened'`, `'want_to_watch'`, `'watching'`, `'watched'`, `'want_to_play'`, `'played'`). Drop and recreate with the canonical `ITEM_STATUSES` unioned with any legacy values still present in existing rows (or migrate legacy rows first to canonical values before tightening).
- **Important**: Inline the frozen status tuples inside the migration (do not import mutable live taxonomy constants) so future migrations remain deterministic.
- **Reversibility**: `downgrade()` restores the previous constraint expressions safely (checking/handling any rows using the new values or documenting rollback requirements).
- **Orphan handling**: Leave `Manifestation 10021` intact; after `flask db upgrade`, retry adds reuse it cleanly.

### 2. Frontend Scanner & Manual Entry (P1)

- **`frontend/components/scanner/success-card.tsx`**:
  - Derive format normalization, display labels, icons, and `<select>` options from `MEDIA_REGISTRY` / `SCAN_FORMATS` (or explicitly map all LEGO formats: `lego`, `standard_set`, `ucs_collector_set`, `technic_set`, `minifigure_series`, `polybag`, `modular_building`, `unknown_lego`, plus `magazine` and `audiobook`) so `SuccessCard` never silently collapses them to `"book"`.
  - Extend `identifier` / `machineIdentifier` check beyond `isBarcodelike = /^[\dX]{8,14}$/i` to recognize 3–7 digit LEGO set numbers (`^\d{3,7}(?:-\d{1,2})?$`) whenever `meta.category === "lego"` or `meta.set_number` / `meta.set_num` is present, so the set number displays on the card and is submitted in `POST /api/scan` instead of `barcode: ""`.
  - Ensure `POST /api/scan` never overwrites a LEGO format with `"book"`.
- **`frontend/components/scanner/disambiguation-sheet.tsx`**:
  - Add LEGO and puzzle icon branches and human-readable format badges instead of falling back to `BookOpen`.
- **`frontend/components/scanner/manual-entry-form.tsx`**:
  - Update `handleLookup()` (L185) to pass `?format=${encodeURIComponent(formData.format)}` so inline manual lookup invokes `LegoLookupStrategy` when format is `lego` (or a LEGO sub-format).
  - Preserve LEGO format (and sub-format) when populating from lookup responses.
- **`frontend/app/scan/page.tsx`**:
  - Preserve specific LEGO sub-formats (e.g. `technic_set`, `ucs_collector_set`) in `handleManualSubmit()` (L529) instead of collapsing them via `mapFormatToApi(data.format)` to generic `"lego"`.

### 3. Backend Manual Add & Scanner Fixes (P1 / P2)

- **`app/api/items.py::add_item_manual()` (L1974–2002)**:
  - When resolved `category == "lego"`, persist `payload.ISBN` (or explicit set number) into `meta["set_number"]` and `Manifestation.barcode` — **not** `Manifestation.isbn13`.
  - Persist `Manifestation.format` and `Manifestation.format_type` (defaulting to `MediaFormat.STANDARD_SET` or the validated LEGO sub-format) instead of leaving them `NULL`.
  - Deduplicate existing LEGO manifestations by `set_number` (including hyphenated base match) and `barcode` before creating a new `Work`/`Expression`/`Manifestation` (allowing reuse of `Manifestation 10021`).
- **`app/api/scanner.py` (L367–386, L533–565, L979–986)**:
  - Guard the pure-numeric Discogs Release ID shortcut (`len(barcode) <= 8`) so it never preempts `payload.meta` or LEGO format hints.
  - Ensure unset `format_hint` lookup does not silently default non-book results or LEGO set numbers to `"BOOK"`.
- **Transaction atomicity (`app/core/ingest.py::ingest_from_meta()` & `app/api/scanner.py::_scan_to_library()`)**:
  - Avoid committing `Work`/`Expression`/`Manifestation` before `_scan_to_library()` inserts the `Item` (pass `commit=False` or wrap in a single transaction) so a failed `Item` insert rolls back cleanly without creating orphaned catalog records.

### 4. Operational Note (P3)

- Allegro `/offers/listing` returned HTTP 403 on prod even after completing device flow (`auth_mode=user_context`) for `800969516602`. Verify Allegro app OAuth scopes/marketplace permissions separately; note that `800969516602` does not match LEGO's EU GS1 prefix (`570201...`) or US UPC prefix (`673419...`).

### 5. Test & CI Guardrails

- **Migration / Schema Parity Test**: Upgrade a fresh DB through Alembic head and assert that `ck_items_status`, `ck_user_work_intents_status`, and `ck_user_item_reading_states_status` accept every value in `ITEM_STATUSES` / `WORK_INTENT_STATUSES` (including `want_to_build`, `building`, `built`) so future taxonomy additions cannot drift silently again.
- **Backend `pytest` tests**:
  - `POST /api/scan` with LEGO `21065` metadata (both inventory `available` + `want_to_build` and wishlist `wish_list` + `want_to_build`).
  - `POST /api/scan` does not hijack numeric `21065` as Discogs ID when `payload.meta` or `format="lego"` is present.
  - `POST /api/scan` rolls back cleanly without orphaned `Manifestation` when `Item` creation fails.
  - `POST /api/items/manual` with LEGO `21065` persists `format`/`format_type`, `set_number`, `barcode` (not `isbn13`), deduplicates existing `Manifestation`, and succeeds with `want_to_build`.
- **Frontend `Vitest` tests**:
  - `SuccessCard` renders Rebrickable `standard_set` payload with LEGO badge/option, displays set number `21065-1`, and sends `format` + `barcode` (not `"book"` / `""`) to `POST /api/scan`.
  - `ManualEntryForm` passes `?format=lego` on inline lookup and preserves LEGO format/sub-format on submit.
