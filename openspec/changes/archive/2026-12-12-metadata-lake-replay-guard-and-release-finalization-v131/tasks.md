## 1. Metadata Lake Replay CLI Guard & Canonical Publisher Replay

- [x] 1.1 Update `scripts/replay_metadata_lake.py` to default to dry-run unless `--apply` is passed, enforce `FLASK_ENV=production` database-name confirmation (`--confirm-db` or interactive prompt), and exclude `source == "import_preview"` when `--source` is omitted; stop mirroring `"publisher"` into `Manifestation.meta` in `app/core/metadata_lake_service.py`, and verify in `tests/test_metadata_lake.py`

## 2. Mobile Barcode Modal Throttling & Keyboard Accessibility

- [x] 2.1 Throttle ZXing `decodeFromCanvas` frame decoding to `>= 100ms` intervals and add an `Escape` keydown listener stopping camera tracks and closing `ThumbBarcodeJumpModal` (`frontend/components/dashboard/thumb-barcode-jump-modal.tsx`), verified via Vitest unit tests

## 3. Release Changelog Stamp, OpenSpec Archive & Full Gate Verification

- [x] 3.1 Stamp `## [1.3.1] - 2026-12-12` and `## [1.3.0] - 2026-12-10` (plus `C191`–`C193` summary bullets) in `docs/CHANGELOG.md`, and sync + archive all 10 completed `*-v131` OpenSpec changes via `openspec archive <name> --yes` while leaving `*-v132` and `*-v140` changes untouched
- [x] 3.2 Run `IQOQO_AI_MODE=1 make lint`, `IQOQO_AI_MODE=1 make test-parallel`, and `IQOQO_AI_MODE=1 make secret-scan` and confirm zero errors
