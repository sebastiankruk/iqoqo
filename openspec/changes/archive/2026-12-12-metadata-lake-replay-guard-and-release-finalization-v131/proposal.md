## Why

The `v1.3.1` Principal Code Review (`.context/notes/review/1.3.1/principal-review-release-1.3.1.md`) flagged one remaining `🟡 MODERATE` operational-safety issue and four `🟢 LOW` polish/release-hygiene items across `C160`, `C174`, and release documentation: `scripts/replay_metadata_lake.py` mutates the database by default when invoked without `--dry-run` and lacks a `FLASK_ENV=production` typed confirmation guard; `MetadataLakeService.replay_snapshot()` mirrors `"publisher"` into `Manifestation.meta` alongside `Manifestation.publisher`; `ThumbBarcodeJumpModal` decodes ZXing canvas frames unthrottled at 60fps and lacks `Escape` key dismissal; `docs/CHANGELOG.md` still carries `TBD` date placeholders; and the completed `v1.3.1` OpenSpecs remain unarchived in `openspec/changes/`. Resolving these items completes pre-merge hardening and finalizes `release/1.3.1` (`C193` — target `v1.3.1`).

## What Changes

- **Safe Dry-Run Default & Production Guard for `scripts/replay_metadata_lake.py` (`⚙️ 🟡 MODERATE` + `🏗️ 🟢 LOW`):** Default `scripts/replay_metadata_lake.py` to non-mutating dry-run unless `--apply` is explicitly passed (retaining `--dry-run` as an explicit flag), enforce a `FLASK_ENV=production` confirmation guard requiring typed target database-name confirmation (or `--confirm-db <db_name>`) when `--apply` is used, skip internal `source == "import_preview"` rows when `--source` is omitted, and stop mirroring `"publisher"` into `Manifestation.meta` in `MetadataLakeService.replay_snapshot()`.
- **Mobile `ThumbBarcodeJumpModal` Frame Throttling & `Escape` Dismissal (`👁️ 🟢 LOW`):** Throttle ZXing `decodeFromCanvas` invocations in `frontend/components/dashboard/thumb-barcode-jump-modal.tsx` to ~`100ms` (~10 fps) instead of every `requestAnimationFrame` tick, and close the modal cleanly when the user presses `Escape`.
- **`v1.3.1` Changelog Date Stamp & OpenSpec Archive Finalization (`⚙️ / 🏗️ 🟢 LOW`):** Replace `TBD` release date headers in `docs/CHANGELOG.md` (`[1.3.1]` and `[1.3.0]`), and sync + archive all completed `v1.3.1` OpenSpec changes (`C160`, `C161`, `C174`, `C175`, `C185`–`C187`, `C191`–`C193`) into `openspec/specs/` and `openspec/changes/archive/` while preserving future `*-v132` and `*-v140` changes untouched.

## Capabilities

### New Capabilities

- `metadata-lake-replay-guard-and-release-finalization`: Enforces dry-run-by-default and production database confirmation on `scripts/replay_metadata_lake.py`, canonical `Manifestation.publisher` replay, throttled/keyboard-accessible mobile barcode scanning, and `v1.3.1` changelog/OpenSpec release finalization (`C193` — target `v1.3.1`).

### Modified Capabilities

<!-- None -->

## Impact

- Backend & Scripts: `scripts/replay_metadata_lake.py`, `app/core/metadata_lake_service.py`
- Frontend: `frontend/components/dashboard/thumb-barcode-jump-modal.tsx`, `frontend/__tests__/components/dashboard/thumb-barcode-jump-modal.test.tsx` (or navbar/barcode tests)
- Release Docs & Specs: `docs/CHANGELOG.md`, `openspec/changes/*-v131`, `openspec/specs/`
- Tests: `tests/test_metadata_lake.py`, Vitest mobile barcode modal tests
