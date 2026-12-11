## 1. CLI Upgrade Contract & Streaming Backup Fixes

- [ ] 1.1 Add `normalize_app_version()` in `cli/iqoqo_cli/compose_ops.py`, update `upgrade_instance()` to pin `APP_VERSION` (instead of `IQOQO_VERSION`) and execute `["exec", "-T", "web", "flask", "db", "upgrade"]`, and verify via `tests/test_iqoqo_cli.py`
- [ ] 1.2 Refactor `backup_instance_db()` in `cli/iqoqo_cli/compose_ops.py` to open the output file via `os.open(..., 0o600)` and stream `pg_dump` `stdout` directly to the file descriptor while capturing `stderr` and unlinking partial files on error, verified via unit tests for streaming success, `0600` mode, and partial-file cleanup

## 2. Compose Template Contract Tests & Artifact Verification

- [ ] 2.1 Add a Compose contract test in `tests/test_iqoqo_cli.py` parsing `docker-compose.prebuilt.yml` and `docker-compose.yml` to assert `${APP_VERSION` tag usage and confirm `db` and `web` services exist in the real Compose definitions
- [ ] 2.2 Rebuild CLI distribution artifacts with `IQOQO_AI_MODE=1 make build-cli-package` and run `IQOQO_AI_MODE=1 pytest tests/test_iqoqo_cli.py`, `IQOQO_AI_MODE=1 bats tests/scripts/install_cli.bats`, `IQOQO_AI_MODE=1 make lint`, and `IQOQO_AI_MODE=1 make secret-scan`
