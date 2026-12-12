## Why

During both single-item and continuous batch scanning on `/scan`, `POST /api/scan` (`app/api/scanner.py:_scan_to_library`) unconditionally creates a new `Item` (`F5`) even when the current user already owns a physical copy on the same `Manifestation` or sibling `Work`. Collectors accidentally scanning shelf duplicates end up with polluted personal inventory counts (`C175` — target `v1.3.1`).

## What Changes

- Extend `ScanBarcodeSchema` and `POST /api/scan` (`app/api/scanner.py`, OpenAPI `app/api/docs.py`) with `confirm_duplicate: bool = False`.
- Check caller's owned `Item`s on matching `Manifestation` (`match_level="manifestation"`) or sibling `Manifestation`s under the same `Work` (`match_level="work"`) whenever `policy == "inventory"` and `collection_status != "wish_list"`; return HTTP `409 Conflict` (`status: "duplicate_item_confirmation_required"`) listing `existing_items` unless `confirm_duplicate=True`.
- Update `/scan` (`frontend/app/scan/page.tsx`, `frontend/components/scanner/success-card.tsx`, `frontend/components/scanner/batch-scan-toggle.tsx`) to warn and request explicit confirmation (`"Open existing item"` / `"Skip"` / `"Add another copy"`) in both single and batch modes, with distinct warning haptics on native mobile.

## Capabilities

### New Capabilities

- `scan-duplicate-item-confirmation`: Real-time `F5_Item` owned-copy duplicate detection and explicit confirmation workflow across single and continuous batch scanning.

### Modified Capabilities

<!-- None -->

## Impact

- Backend: `app/api/scanner.py`, `app/api/docs.py`
- Frontend: `frontend/app/scan/page.tsx`, `frontend/components/scanner/success-card.tsx`, `frontend/components/scanner/batch-scan-toggle.tsx`, `frontend/messages/en.json`, `frontend/messages/pl.json`
- Tests: Pytest duplicate confirmation & isolation tests, Vitest single & batch scan tests, Playwright E2E duplicate scan flow
