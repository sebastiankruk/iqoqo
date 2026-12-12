## Context

`iqoqo-standards.md` mandates Operational Script Guards for catalog-mutating operational scripts (dry-run by default with explicit `--apply`, plus typed confirmation of the target database name under `FLASK_ENV=production`, matching `scripts/clean_frbr_meta_drift.py`). In `C160`, `scripts/replay_metadata_lake.py` defined `replay_snapshots_batch(..., dry_run: bool = True)`, yet `argparse` configured `--dry-run` with `action="store_true"`, inverting the CLI default to live DB writes (`dry_run=False`). Meanwhile, `ThumbBarcodeJumpModal` (`C174`) runs synchronous 2D canvas draws + ZXing decoding on every `requestAnimationFrame`, and `docs/CHANGELOG.md` + `openspec/changes/*-v131` await final release-cut stamping and archival.

## Goals / Non-Goals

**Goals:**

- Guarantee `python scripts/replay_metadata_lake.py` is 100% read-only unless `--apply` is explicitly supplied, and block unconfirmed `--apply` runs when `FLASK_ENV=production`.
- Keep `Manifestation.publisher` purely relational on replay, exclude `import_preview` staging rows from unfiltered replay batches, lower mobile CPU draw in `ThumbBarcodeJumpModal` via `100ms` decode throttling + `Escape` dismissal, and finalize `docs/CHANGELOG.md` + `v1.3.1` OpenSpec archives.

**Non-Goals:**

- Archiving or altering any `*-v132` (`C165`, `C176`, `C177`) or `*-v140` (`C188`–`C190`) proposed OpenSpec directories.

## Decisions

1. **Dry-Run Default & Production DB Confirmation in `scripts/replay_metadata_lake.py`:**
   - Add `--apply` (`action="store_true"`) and keep `--dry-run` (`action="store_true"`) so `effective_dry_run = not args.apply or args.dry_run` (defaulting to `True` when neither flag is passed; rejecting `--apply` + `--dry-run` conflict or letting `--dry-run` win safely with a clear error if both passed).
   - Add `--confirm-db` optional string flag. When `not effective_dry_run` and `os.environ.get("FLASK_ENV", "").strip().lower() == "production"`, resolve expected database name from `app.config["SQLALCHEMY_DATABASE_URI"]` (`make_url(uri).database`); if `--confirm-db` does not match, prompt via `input(...)` when `sys.stdin.isatty()`, otherwise abort with exit code `1` without mutating rows.
   - In `replay_snapshots_batch()`, filter `RawMetadataSnapshot.source != "import_preview"` whenever `source is None`.
   - In `MetadataLakeService.replay_snapshot()` (`app/core/metadata_lake_service.py:242`), populate `manif.publisher = publisher` without writing `meta["publisher"] = publisher`.
2. **Throttled Decode & `Escape` Listener in `ThumbBarcodeJumpModal` (`frontend/components/dashboard/thumb-barcode-jump-modal.tsx`):**
   - Track `lastDecodeAtRef` (`performance.now()`) inside the `requestAnimationFrame` loop and run `canvas` draw + `reader.decodeFromCanvas(canvas)` at most once every `100ms` (~10 fps).
   - Attach a `window.addEventListener("keydown", ...)` effect while `open` is `true` that calls `stopCamera()` and `onClose()` on `event.key === "Escape"`.
3. **Changelog Date Stamp & `v1.3.1` OpenSpec Sync/Archive (`docs/CHANGELOG.md`, `openspec/`):**
   - Stamp `## [1.3.1] - 2026-12-11` (and `## [1.3.0] - 2026-12-10` matching tag `v1.3.0`) in `docs/CHANGELOG.md`, adding a bullet summarizing `C191`–`C193` pre-merge hardening.
   - Once all tasks across `C191`–`C193` pass local lint/tests, sync and archive the 10 completed `*-v131` OpenSpecs (`openspec archive <change> --yes`), leaving `*-v132` and `*-v140` changes intact.

## Risks / Trade-offs

- **Risk:** Existing tests in `tests/test_metadata_lake.py` calling `scripts.replay_metadata_lake.main(["--limit", "10"])` might expect live writes without `--apply`. -> **Mitigation:** Update `test_metadata_lake.py` to test both the new safe read-only default (no flags -> `DryRun=True`, zero DB mutations) and explicit `--apply` + `FLASK_ENV=production` guard enforcement.
