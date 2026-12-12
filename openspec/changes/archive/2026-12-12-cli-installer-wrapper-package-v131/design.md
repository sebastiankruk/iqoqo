## Context

See `proposal.md` for motivation. Currently `scripts/iqoqo_installer.py` handles `.env` generation, `0600` secret permissions, production overwrite checks, and `iqopresync` HTTP/Docker checks, while root `pyproject.toml` packages the full Flask server (`app`) with heavy third-party dependencies (`rdflib`, `psycopg`, `celery`, etc.) and requires Python `>=3.14`. Operators provisioning fresh VPS hosts or maintaining co-located production and preview instances need a lightweight, host-compatible CLI package (`>=3.11`) without cloning the repo or causing single-instance Debian FHS path collisions.

## Goals / Non-Goals

**Goals:**

- Package a pure-stdlib CLI under `cli/` (`iqoqo_cli`) runnable via `pipx install`, `pip install`, or direct `python3 iqoqo-<ver>.pyz` zipapp on Ubuntu, Debian, and macOS (`Python >=3.11`).
- Support strict multi-instance isolation via `--dir` / `-C` and `--project` flags on all subcommands (`init`, `install`, `presync`, `up`, `down`, `status`, `logs`, `upgrade`, `backup`).
- Automate release artifact generation (`wheel`, `tar.gz`, `.pyz` zipapp, `SHA256SUMS.txt`) and `scripts/install_cli.sh` distribution in `.github/workflows/release.yml`.
- Preserve 100% compatibility with existing `scripts/iqoqo_installer.py`, `make install-wizard`, and `make presync-check` invocations.

**Non-Goals:**

- Shipping a system-wide single-instance `.deb` FHS package (`/etc/iqoqo`, global `systemd` unit) — parked in Unscheduled Backlog because single-instance paths collide with co-located preview and production stacks.
- Bundling third-party runtime Python packages (e.g., `click`, `rich`, `requests`) inside `cli/pyproject.toml` or `iqoqo.pyz`.

## Decisions

1. **Separate `cli/pyproject.toml` (`iqoqo-cli`) vs Extending Root `pyproject.toml`:**
   - **Choice:** Isolate the CLI package in `cli/` (`cli/pyproject.toml` + `cli/iqoqo_cli/`) with `dependencies = []` and `requires-python = ">=3.11"`.
   - **Rationale:** Root `pyproject.toml` requires `Python >=3.14` and server libraries (`psycopg`, `rdflib`, `pyshacl`), which fail or bloat `pipx` installs on standard Ubuntu/Debian hosts (`Python 3.11`/`3.12`/`3.13`). An isolated stdlib-only `cli/` package builds cleanly into a ~40 KB universal wheel and `.pyz` zipapp.
   - **Compatibility Bridge:** Refactor `scripts/iqoqo_installer.py` to import shared helpers from `cli/iqoqo_cli` (adding `cli/` to `sys.path` when run from a git checkout) so there is zero duplicated `.env` or `presync` logic.
2. **Distribution Formats (`pipx` / Wheel + Single-File `.pyz` Zipapp + `install_cli.sh`):**
   - **Choice:** Build standard `wheel` + `sdist` (`build` / `setuptools`), an executable `zipapp` (`iqoqo-<version>.pyz` with `#!/usr/bin/env python3` shebang via `scripts/build_cli_package.py`), and `scripts/install_cli.sh` supporting `--version`, `--prefix` (default `~/.local/bin`), `--dry-run`, and mandatory `sha256sum`/`shasum` verification against `SHA256SUMS.txt`.
   - **Rationale:** `curl ... | sh` or downloading one `.pyz` works even on minimal servers without `pipx` or `pip`, while `pipx install` serves Python power users cleanly.
3. **Subprocess & Compose Isolation + Production Guardrails:**
   - **Choice:** All Docker Compose commands pass explicit `["docker", "compose", "-p", project, "-f", compose_file, "--env-file", env_file, ...]` with array arguments (`shell=False`). Compose file resolution checks `--compose-file` -> `<dir>/docker-compose.prebuilt.yml` -> `<dir>/docker-compose.yml`. When `init`/`install` runs outside a repo checkout, it fetches pinned `docker-compose.prebuilt.yml` and `.env.example` over HTTPS from GitHub raw/release URLs (`urllib.request`) unless `--offline` or local templates exist.
   - **Production Guard:** `upgrade` and overwriting `init` check `FLASK_ENV=production` in target `.env`; interactive runs prompt for the configured hostname, while `--non-interactive` requires both `--yes` and `--confirm-domain <domain>`.

## Risks / Trade-offs

- **Risk:** Host Python version `<3.14` might stumble on `3.14`-only syntax if contributors add server-style typing constructs inside `cli/iqoqo_cli/`. → **Mitigation:** Enforce `from __future__ import annotations`, Ruff `target-version = "py311"` override on `cli/`, and smoke-test `iqoqo-<ver>.pyz` in CI and local pytest.
- **Risk:** `scripts/iqoqo_installer.py` executed standalone outside `PYTHONPATH=.` or when packaged scripts move. → **Mitigation:** Ensure `scripts/iqoqo_installer.py` inserts `Path(__file__).resolve().parents[1] / "cli"` into `sys.path` safely before importing `iqoqo_cli`, and verify both `tests/scripts/test_iqoqo_installer.py` and `tests/cli/test_iqoqo_cli.py`.
- **Risk:** Remote template fetch during `iqoqo init` in air-gapped environments. → **Mitigation:** Check local `dir` and bundled package templates first; fail with an actionable offline message pointing to `--template-dir` / local files if HTTPS fetch is unavailable.
