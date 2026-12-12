# metadata-lake-replay-guard-and-release-finalization Specification

## Purpose

Protect production catalogs during offline Metadata Lake CLI replay with dry-run defaults and database-name confirmation guards, optimize mobile barcode modal CPU and keyboard accessibility, and finalize `v1.3.1` changelog dates and OpenSpec archives (`C193`).

## ADDED Requirements

### Requirement: Dry-Run Default and Production Confirmation Guard on Metadata Lake Replay CLI

`scripts/replay_metadata_lake.py` MUST run in non-mutating dry-run mode unless `--apply` is explicitly supplied, MUST require target database-name confirmation before applying mutations when `FLASK_ENV=production`, MUST skip transient `import_preview` staging rows during unfiltered batch replay, and MUST NOT duplicate `publisher` into `Manifestation.meta`.

#### Scenario: Invoking replay CLI with no flags performs a non-mutating dry run

- **GIVEN** staged provider snapshots in `catalog.raw_metadata_snapshots` linked to manifestations with missing `publisher` or `work.description`
- **WHEN** an operator runs `python scripts/replay_metadata_lake.py` without `--apply`
- **THEN** the script MUST report `DryRun=True` candidate updates without committing changes to `Work` or `Manifestation` rows

#### Scenario: Production `--apply` aborts unless target database name is confirmed

- **GIVEN** `FLASK_ENV=production` in the process environment
- **WHEN** `python scripts/replay_metadata_lake.py --apply` is executed without matching interactive database-name confirmation or `--confirm-db <database_name>`
- **THEN** the script MUST exit with a non-zero status code and perform zero database writes

### Requirement: Throttled Mobile Barcode Frame Decoding and Keyboard `Escape` Dismissal

`ThumbBarcodeJumpModal` MUST throttle camera frame decoding to a bounded interval (~10 fps) rather than decoding on every animation frame, and MUST close cleanly and release camera tracks when the user presses `Escape`.

#### Scenario: Pressing `Escape` closes the mobile barcode jump modal and stops camera tracks

- **GIVEN** `ThumbBarcodeJumpModal` is open on a mobile viewport
- **WHEN** the user presses the `Escape` key
- **THEN** active `MediaStream` tracks MUST stop and the modal `onClose` callback MUST fire immediately

### Requirement: `v1.3.1` Release Changelog Date Stamp and Completed OpenSpec Archival

Before merging `release/1.3.1`, `docs/CHANGELOG.md` MUST carry concrete release dates in place of `TBD` headers, and all completed `*-v131` OpenSpec changes MUST be synced to `openspec/specs/` and archived while future `*-v132` and `*-v140` changes remain active.

#### Scenario: Release branch finalization archives only `v1.3.1` OpenSpec changes

- **GIVEN** all `v1.3.1` OpenSpec tasks (`C160`, `C161`, `C174`, `C175`, `C185`–`C187`, `C191`–`C193`) are implemented and verified
- **WHEN** release finalization completes
- **THEN** `docs/CHANGELOG.md` MUST replace `TBD` on `[1.3.1]` and `[1.3.0]` with concrete `YYYY-MM-DD` dates, all 10 `*-v131` changes MUST be synced and archived under `openspec/changes/archive/`, and `*-v132` / `*-v140` proposed changes MUST remain intact in `openspec/changes/`
