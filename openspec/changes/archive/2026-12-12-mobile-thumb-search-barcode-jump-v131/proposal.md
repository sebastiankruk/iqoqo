## Why

When standing in front of physical shelves or record crates, mobile users often open the thumb search popup (`Navbar`) from the bottom Search button and want to jump straight to the exact copy in their hands by scanning its barcode rather than typing a title (`C174` — target `v1.3.1`).

## What Changes

- Add `GET /api/items/by-barcode/<barcode>` (`app/api/items.py`, OpenAPI `app/api/docs.py`) resolving: (1) the caller's owned `Item`(s) via `Item.local_barcode` or `Manifestation` ISBN/EAN/UPC/barcode; (2) catalog-only `Manifestation` matches when unowned; or (3) `found: false` with normalized identifier.
- Add a `"Barcode scan"` quick-jump button inside the mobile thumb search popup (`frontend/components/dashboard/navbar.tsx`) supporting native Capacitor scanning and mobile web camera fallback, plus offline fallback via `findOfflineDuplicate()` (`frontend/lib/capacitor/offline-cache.ts`).
- Route directly to `/item/<id>` (single owned copy), copy chooser / `/collection?q=<barcode>` (multiple copies), `/manifestation/<id>` (catalog-only), or 1-tap CTA to `/scan?q=<barcode>` when absent (hidden under `FEDERATION_HEAD_MODE`).

## Capabilities

### New Capabilities

- `mobile-thumb-search-barcode-jump`: Quick barcode lookup button inside the mobile thumb search popup jumping directly to matching owned `Item`s, catalog `Manifestation`s, or offline cached copies.

### Modified Capabilities

<!-- None -->

## Impact

- Backend: `app/api/items.py`, `app/api/docs.py`
- Frontend: `frontend/components/dashboard/navbar.tsx`, `frontend/lib/capacitor/offline-cache.ts`, `frontend/lib/api/`, `frontend/messages/en.json`, `frontend/messages/pl.json`
- Tests: Pytest endpoint & privacy isolation tests, Vitest `mobile-bottom-nav.test.tsx` + offline fallback tests, Playwright mobile viewport E2E test
