## Context

`C186` introduced the standalone stdlib-only `iqoqo-cli` wrapper (`cli/iqoqo_cli/`). During the `v1.3.1` Principal Code Review of `cli/iqoqo_cli/compose_ops.py`, two runtime contract mismatches were identified in `upgrade_instance()`:
1. `docker-compose.prebuilt.yml` resolves all six prebuilt service tags via `${APP_VERSION:-latest}` and `.github/workflows/release.yml` publishes GHCR tags without a leading `v` (`ghcr.io/sebastiankruk/iqoqo-backend:1.3.1`), whereas `upgrade_instance()` wrote `IQOQO_VERSION=v1.3.1`.
2. `upgrade_instance()` ran `docker compose exec -T backend flask db upgrade`, whereas the Flask service in `docker-compose.yml` and `docker-compose.prebuilt.yml` is `web` (with one-shot `migration` running on `up -d`).
Additionally, `backup_instance_db()` used `subprocess.run(..., text=True, capture_output=True)`, loading multi-hundred-megabyte PostgreSQL dumps (including `catalog.raw_metadata_snapshots` JSONB rows) into Python strings.

## Goals / Non-Goals

**Goals:**

- Make `iqoqo upgrade --version v1.3.1` (or `--version 1.3.1`) pull and start the exact GHCR release images via `APP_VERSION=1.3.1` and run database migrations against `web`.
- Bound `iqoqo backup` Python memory usage to `O(1)` regardless of PostgreSQL database size while guaranteeing `0600` permissions from file creation and zero leftover partial files on `pg_dump` failure.
- Prevent future CLI/Compose drift by asserting `compose_ops.py` service names and version variable names directly against `docker-compose.prebuilt.yml` and `docker-compose.yml`.

**Non-Goals:**

- Adding third-party YAML parsers or runtime dependencies to `cli/pyproject.toml` (`cli/` remains 100% Python `>=3.11` stdlib; `PyYAML` is used only inside server-venv `tests/test_iqoqo_cli.py`).

## Decisions

1. **Version Tag Normalization & `APP_VERSION` Pinning (`cli/iqoqo_cli/compose_ops.py`):**
   - Add helper `normalize_app_version(raw: str) -> str`: strip whitespace, and if the value matches `^[vV]\d+` (e.g., `v1.3.1`), strip the leading `v`/`V` (`1.3.1`); leave symbolic tags (`latest`, `preview`, `edge`) unchanged; reject empty or whitespace/newline-containing values with `ValueError`.
   - Update `upgrade_instance()` to call `update_or_append_env_line(lines, "APP_VERSION", normalize_app_version(version))` (removing any stale `IQOQO_VERSION` write).
2. **Compose Migration Execution on `web` (`cli/iqoqo_cli/compose_ops.py`):**
   - Execute `["pull"]`, `["up", "-d"]`, and `["exec", "-T", "web", "flask", "db", "upgrade"]`. During `up -d`, Compose runs the `migration` one-shot container (`scripts/fix_alembic.py && flask db upgrade`), and running `exec -T web flask db upgrade` afterward idempotently guarantees schema head convergence even when containers were already running.
3. **Zero-Buffer Streaming `pg_dump` with Atomic `0600` Creation (`cli/iqoqo_cli/compose_ops.py`):**
   - Open `output_path` via `fd = os.open(output_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)` so the dump file never exists with world-readable permissions even transiently during dumping.
   - Wrap `fd` with `os.fdopen(fd, "wb") as out_fh` and call `subprocess.run(cmd, cwd=str(instance_dir), check=False, stdout=out_fh, stderr=subprocess.PIPE)`.
   - If `res.returncode != 0`, unlink `output_path` (`missing_ok=True`) and raise `RuntimeError` containing decoded `res.stderr`.
4. **Compose Template Contract Test (`tests/test_iqoqo_cli.py`):**
   - Load `docker-compose.prebuilt.yml` and `docker-compose.yml` in `tests/test_iqoqo_cli.py`, assert `${APP_VERSION` is the image tag variable across prebuilt services, and assert every Compose service invoked in `compose_ops.py` (`db`, `web`) is defined in the Compose service map.

## Risks / Trade-offs

- **Risk:** Existing unit tests using mocked `subprocess.run` inspect `res.stdout` or expect `capture_output=True` kwargs in `backup_instance_db()`. -> **Mitigation:** Update `test_iqoqo_cli.py` backup mock helper to write SQL bytes to the `stdout` file handle passed to `subprocess.run`, exercising real file descriptor streaming and `0600` permission checks, plus a failure-cleanup test verifying partial dump deletion.
