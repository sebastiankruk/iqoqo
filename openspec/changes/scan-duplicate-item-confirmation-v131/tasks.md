## 1. Backend Owned-Copy Duplicate Guard (`app/api/scanner.py`, `app/api/docs.py`)

- [ ] 1.1 Add `confirm_duplicate: bool = False` to `ScanBarcodeSchema` and implement caller-scoped `Manifestation` + `Work` duplicate checks in `_scan_to_library()` returning HTTP `409 duplicate_item_confirmation_required` with `existing_items` details (while allowing `confirm_duplicate=True` to insert); update OpenAPI 3.1 schema in `app/api/docs.py` and verify with Pytest tests

## 2. Single & Batch Scanner Confirmation UI (`frontend/`)

- [ ] 2.1 Update `frontend/components/scanner/success-card.tsx`, `frontend/app/scan/page.tsx`, `frontend/components/scanner/batch-scan-toggle.tsx`, and `frontend/messages/{en,pl}.json` (sentence-case Polish) to intercept `409 duplicate_item_confirmation_required` in both single and batch modes with `"Open existing"`, `"Skip"`, and `"Add another copy"` (`confirm_duplicate: true`) + warning haptic; verify with Vitest unit tests
- [ ] 2.2 Add Playwright E2E test covering single-scan and batch-scan duplicate warning, cancel/open existing, and confirmed second-copy creation

## 3. Full Verification

- [ ] 3.1 Run `IQOQO_AI_MODE=1 make lint`, `IQOQO_AI_MODE=1 make test-parallel`, and `IQOQO_AI_MODE=1 make secret-scan` and confirm zero errors
