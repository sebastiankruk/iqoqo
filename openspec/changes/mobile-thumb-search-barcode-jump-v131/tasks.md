## 1. Backend Barcode Jump Lookup (`app/api/items.py`, `app/api/docs.py`)

- [ ] 1.1 Implement `GET /api/items/by-barcode/<barcode>` (`@optional_auth`, rate-limited) in `app/api/items.py` checking caller's `Item.local_barcode` and owned `Manifestation` identifiers (`isbn13`, `ean`, `upc`, `barcode`, `full_barcode`), falling back to catalog `Manifestation` when unowned without leaking other users' private items; document OpenAPI 3.1 contract in `app/api/docs.py` and verify with Pytest unit/privacy tests

## 2. Mobile Thumb Search Barcode UI & Offline Fallback (`frontend/`)

- [ ] 2.1 Add `"Barcode scan"` button and native/web camera scan modal inside the mobile thumb search popup in `frontend/components/dashboard/navbar.tsx` (with clean stream cleanup, `findOfflineDuplicate` offline fallback, multi-copy picker, `/scan?q=<barcode>` miss CTA respecting `FEDERATION_HEAD_MODE`, and EN + sentence-case PL strings in `frontend/messages/{en,pl}.json`); verify with Vitest tests in `frontend/__tests__/components/dashboard/mobile-bottom-nav.test.tsx`
- [ ] 2.2 Add Playwright mobile viewport E2E test verifying thumb search barcode jump to `/item/<id>`, catalog-only `/manifestation/<id>`, and uncataloged `/scan` handoff

## 3. Full Verification

- [ ] 3.1 Run `IQOQO_AI_MODE=1 make lint`, `IQOQO_AI_MODE=1 make test-parallel`, and `IQOQO_AI_MODE=1 make secret-scan` and confirm zero errors
