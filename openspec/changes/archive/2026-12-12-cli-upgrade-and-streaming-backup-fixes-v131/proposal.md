## Why

The `v1.3.1` Principal Code Review (`.context/notes/review/1.3.1/principal-review-release-1.3.1.md`) uncovered a `🔴 CRITICAL` deployment defect in `iqoqo-cli` (`C186`): `iqoqo upgrade` pins an unused `IQOQO_VERSION` variable in `.env` (whereas `docker-compose.prebuilt.yml` resolves image tags exclusively from `APP_VERSION` without a leading `v` prefix) and executes `docker compose exec -T backend flask db upgrade` against a non-existent `backend` service (`docker-compose.yml` / `docker-compose.prebuilt.yml` name the Flask service `web` and run migrations via `migration`). In addition, `backup_instance_db()` buffers the entire `pg_dump` SQL output in Python heap memory (`🟡 MODERATE`), risking OOM kills on large catalogs, and CLI unit tests mocked `subprocess.run` without validating real Compose service/variable contracts (`🟢 LOW`). Fixing all three before merging PR `#463` ensures `iqoqo upgrade` and `iqoqo backup` work reliably on real deployments (`C191` — target `v1.3.1`).

## What Changes

- **Fix `iqoqo upgrade` Image Tag Pinning & Migration Service Target (`🔴 CRITICAL`):** Normalize `--version` tags in `cli/iqoqo_cli/compose_ops.py` (stripping a leading `v`/`V` on semver tags like `v1.3.1` -> `1.3.1` while preserving channel tags such as `latest` or `preview`), write `APP_VERSION` into `.env` (instead of `IQOQO_VERSION`), and execute `flask db upgrade` against the `web` Compose service (`["exec", "-T", "web", "flask", "db", "upgrade"]`).
- **Stream `pg_dump` Directly to `0600` Backup File (`🟡 MODERATE`):** Replace `capture_output=True` + `output_path.write_text(res.stdout)` in `backup_instance_db()` with direct streaming into an `0600` file descriptor (`os.open(..., 0o600)` passed as `stdout=fh`, capturing only `stderr`), unlinking partial output files on non-zero `pg_dump` exit.
- **Real Compose Contract Tests & CLI Package Rebuild (`🟢 LOW`):** Add contract assertions in `tests/test_iqoqo_cli.py` parsing `docker-compose.prebuilt.yml` and `docker-compose.yml` so the env variable (`APP_VERSION`) and service names (`db`, `web`) used by `compose_ops.py` cannot drift from real Compose templates, and verify `make build-cli-package` produces refreshed `.whl`, `.tar.gz`, `.pyz`, and `SHA256SUMS.txt` artifacts.

## Capabilities

### New Capabilities

- `cli-upgrade-and-streaming-backup-fixes`: Aligns `iqoqo-cli` `upgrade` with `APP_VERSION` GHCR image tags and the `web` Compose service, streams `pg_dump` backups in bounded memory to `0600` files, and enforces Compose template contract checks (`C191` — target `v1.3.1`).

### Modified Capabilities

<!-- None -->

## Impact

- CLI Package: `cli/iqoqo_cli/compose_ops.py`
- Build Verification: `scripts/build_cli_package.py` (`make build-cli-package`)
- Tests: `tests/test_iqoqo_cli.py`, `tests/scripts/install_cli.bats`
