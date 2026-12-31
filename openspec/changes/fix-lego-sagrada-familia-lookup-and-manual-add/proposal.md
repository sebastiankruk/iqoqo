# Proposal: Fix LEGO Set Lookup Misclassification & Manual Add Failure (Sagrada Família 21065)

## Problem Statement

On **prod**, adding LEGO set **Sagrada Família 21065** fails through both ingestion paths:

1. **Scanner / lookup misclassified as a book**: Searching / scanning `Sagrada Família 21065` (or `21065`) returned a result classified as a **book** instead of a LEGO set.
2. **Manual add failed too**: Attempting to add the LEGO set manually also failed.

This issue was reported from prod (`2026-12-31`), where live container logs and OpenObserve were not accessible from the diagnostic sandbox. No code changes were made here; this change records the findings for investigation and fix on the dev machine.

## Preliminary Root-Cause Findings (from Static Code Inspection)

1. **Text lookup skips `LegoLookupStrategy` when `format_hint` is unset** — `app/api/scanner.py` lines 367–386:
   - When `format_hint` is `None` or `""`, `/api/lookup/<query>` only queries Discogs (`music`) and Google Books + Allegro (`text`/`book`).
   - `LegoLookupStrategy` is only invoked when `category_hint == "lego"` or `format_hint in ("lego", "construction_set")`.
   - As a result, a free-text query like `Sagrada Família 21065` falls straight into Google Books / Allegro and gets normalized as a book.
2. **Default fallback format is `"BOOK"`** — `app/api/scanner.py` lines 533–565:
   - `_normalize_preview_meta()` defaults missing `format` to `"BOOK"` whenever `category != "lego"`, `set_number`/`set_num` is absent, and `format_hint` is unset.
3. **Pure numeric set numbers (`<= 8` digits) hijacked as Discogs Release IDs** — `app/api/scanner.py` lines 979–986:
   - In `POST /api/scan`, any numeric `barcode` with `len <= 8` (such as `21065`) and `format_hint is None` triggers `fetch_discogs_by_id("21065")` before `IngestService.ingest_from_meta(payload.meta)` or `_ingest_by_hint`.
4. **Silent Rebrickable skip when API key missing** — `app/utils/rebrickable.py` lines 196–200:
   - `fetch_rebrickable_set()` returns `None` silently (debug log only) if `REBRICKABLE_API_KEY` is not configured in `InstanceSettings` / env.
5. **Manual add path still needs dev reproduction**:
   - Capture the exact request payload and HTTP status/response body for manual LEGO add on dev/prod (e.g., `POST /api/scan` or manual item creation route), and verify `IngestService.ingest_from_meta()` handling of `MediaCategory.LEGO` / `MediaFormat.STANDARD_SET` / `set_number`.

## Goals

- Ensure LEGO set queries (both `Sagrada Família 21065` and bare `21065`) resolve to `category: "lego"` / `format: "standard_set"` instead of being misclassified as `book` or hijacked as a Discogs ID.
- Ensure manual creation of a LEGO set succeeds end-to-end with `set_number` and LEGO taxonomy fields persisted properly.
- Add regression tests covering both the lookup/classification path and the manual add path for LEGO set `21065`.

## Non-Goals

- No code changes are included in this OpenSpec record yet.
