## Why

Operators installing or maintaining iqoqo currently must clone the full repository and run raw Python scripts (`scripts/iqoqo_installer.py`), because root `pyproject.toml` packages only the Flask server (`app`) and `.github/workflows/release.yml` publishes only GHCR Docker images. An installable, zero-dependency, multi-instance CLI package (`pipx`/wheel, single-file `iqoqo.pyz` zipapp, and SHA-256 verified `install_cli.sh` bootstrap) lets operators provision and manage co-located production and preview stacks across Ubuntu, Debian, and macOS without FHS single-instance collisions (`C186` — target `v1.3.1`).

## What Changes

- Add a standalone, Python stdlib-only CLI package under `cli/` (`cli/pyproject.toml`, `cli/iqoqo_cli/`) exposing console entrypoints `iqoqo`, `iqoqo-installer`, and `iqopresync` compatible with host Python `>=3.11` and multi-instance `--dir` / `-C` and `--project` flags.
- Implement full instance lifecycle subcommands (`init` / `install`, `presync`, `up`, `down`, `status`, `logs`, `upgrade`, `backup`) wrapping `docker compose -p <project> -f <compose> --env-file <env>` safely with `0600` `.env` secret creation, production typed-domain overwrite/upgrade guards, and `IQOQO_AI_MODE=1` terse output.
- Refactor `scripts/iqoqo_installer.py` to delegate `.env` generation, secret checks, and `iqopresync` diagnostics to `iqoqo_cli` (or share a clean stdlib core) while keeping existing `make install-wizard`, `make presync-check`, and direct script flags fully backward-compatible.
- Add `scripts/build_cli_package.py`, `Makefile` `build-cli-package` target, `scripts/install_cli.sh` (`curl` bootstrap with strict SHA-256 verification, `--version`, `--prefix`, `--dry-run`), and `.github/workflows/release.yml` release-asset packaging/upload (`wheel`, `sdist`, `.pyz` zipapp, `SHA256SUMS.txt`, and `install_cli.sh`), plus `docs/DEPLOYMENT.md` and `README.md` documentation updates.

## Capabilities

### New Capabilities

- `cli-installer-wrapper-package`: Standalone stdlib-only multi-instance Python CLI package (`wheel`, `.tar.gz`, single-file `.pyz` zipapp, and verified `install_cli.sh` bootstrap) wrapping instance initialization, `iqopresync`, Compose lifecycle, guarded upgrades, and backups.

### Modified Capabilities

<!-- None -->

## Impact

- Packaging & CLI: `cli/pyproject.toml`, `cli/iqoqo_cli/*`, `scripts/iqoqo_installer.py`, `scripts/build_cli_package.py`, `scripts/install_cli.sh`, `Makefile`
- CI & Docs: `.github/workflows/release.yml`, `.github/workflows/quality.yml` (optional lint/CLI test wiring), `docs/DEPLOYMENT.md`, `README.md`
- Tests: Pytest (`tests/cli/test_iqoqo_cli.py`, `tests/scripts/test_iqoqo_installer.py`), BATS (`tests/bash/install_cli_sh.bats`), shell lint (`make lint-shell`), secret scan (`make secret-scan`)
