## 1. Standalone CLI Package & Installer Refactor

- [ ] 1.1 Scaffold `cli/pyproject.toml` (`iqoqo-cli`, `requires-python = ">=3.11"`, zero third-party runtime dependencies, console scripts `iqoqo`, `iqoqo-installer`, `iqopresync`) and stdlib-only `cli/iqoqo_cli/` modules (`__init__.py`, `env_ops.py`, `presync.py`, `compose_ops.py`, `main.py`), verifying `python3 -m pip install --no-deps --editable cli/` succeeds
- [ ] 1.2 Implement multi-instance subcommands (`init`/`install`, `presync`, `up`, `down`, `status`, `logs`, `upgrade`, `backup`) honoring `--dir`/`-C`, `--project`, `0600` `.env` secret creation, production typed-domain overwrite/upgrade guards, pre-upgrade DB backup + migration + `/api/health` checks, and `IQOQO_AI_MODE=1` concise output, verified via `tests/cli/test_iqoqo_cli.py`
- [ ] 1.3 Refactor `scripts/iqoqo_installer.py` to delegate `.env` generation, overwrite guards, and `iqopresync` checks to `cli/iqoqo_cli` while maintaining full CLI parity for `make install-wizard` and `make presync-check`, verified via `tests/scripts/test_iqoqo_installer.py`

## 2. Build Tooling, Bootstrap Script & Release Pipeline

- [ ] 2.1 Create `scripts/build_cli_package.py` and `Makefile` `build-cli-package` target producing `iqoqo_cli-<version>-py3-none-any.whl`, `iqoqo_cli-<version>.tar.gz`, executable `iqoqo-<version>.pyz` zipapp, and `SHA256SUMS.txt` under `dist/cli/`, verified by running `make build-cli-package` and executing `python3 dist/cli/iqoqo-*.pyz --help` and `presync` smoke tests
- [ ] 2.2 Create `scripts/install_cli.sh` supporting `--version`, `--prefix`, `--dry-run`, and strict SHA-256 verification against `SHA256SUMS.txt`, and verify with BATS tests (`tests/bash/install_cli_sh.bats`) plus `make lint-shell`
- [ ] 2.3 Update `.github/workflows/release.yml` to build/smoke-test `dist/cli/*` and attach wheel, tarball, `.pyz`, `SHA256SUMS.txt`, and `scripts/install_cli.sh` to GitHub Releases, and document multi-instance `pipx`, `.pyz`, and `curl | sh` installation in `docs/DEPLOYMENT.md` and `README.md`

## 3. Full Verification

- [ ] 3.1 Run `IQOQO_AI_MODE=1 make lint`, `IQOQO_AI_MODE=1 make test-parallel`, and `IQOQO_AI_MODE=1 make secret-scan` and confirm zero errors
