## 1. Security & Concurrency Hardening

- [x] 1.1 Update `app/api/system.py` (L92, L114) to keep `?check_drift=1` rate-limited (exempt only plain liveness probes) and pass `.encode("utf-8")` bytes to `hmac.compare_digest()`.
- [x] 1.2 Move `init_celery(app)` in `app/__init__.py` (L230) to the end of `create_app()` after `limiter`, `cache`, and blueprint registration so `ContextTask._flask_app` is never published half-initialized.

## 2. Installer & Operational Script Hardening

- [x] 2.1 Update `scripts/install.sh` (L151-L191) root offline fallback to restore `0755`/`0644` (public), `0750`/`0640` (private), `0700`/`0600` (keys + `*.pem`), add `[[ ! -L ]]` symlink guards, and clean up `${FETCHED_MOUNT_PERMS}` via `trap`.
- [x] 2.2 Tighten `scripts/ensure_mount_perms.sh` (L35-L44, L306) to reject unknown flags / extra positional args and single-quote paths in remediation output.
- [x] 2.3 Update `scripts/pre_deploy_mounts.py` (L258-L289) to fall back to `0o755` on `setfacl` `OSError` for `app/static/uploads` and guard `not pem.is_dir()` in `keys_dir.glob("*.pem")`.
- [x] 2.4 Update `scripts/restore.sh` (L277) to emit a non-root warning if `ensure_mount_perms.sh` is absent even when `setfacl` is installed.

## 3. Behavioral Test Coverage

- [x] 3.1 Harden `tests/test_celery_app_lock_deadlock.py` with `threading.Barrier`, captured thread exceptions, `ContextTask.__call__` without app context, soft-limit telemetry span assertion, `>1000` `/api/health` calls (or lowered test limit), and exact `{status, service, version, api_version}` keyset + non-ASCII/repeated unauth `?check_drift=1` tests.
- [x] 3.2 Replace grep-only `restore.sh` test in `tests/bash/cloud_backup.bats` (L1008-L1017) with behavioral `--force` normalization (`umask 077` files in pre-ACL'd dirs) and fallback `exports`/symlink tests.
- [x] 3.3 Expand `tests/bash/install_sh.bats` with offline (`curl` exit 22 / empty download), root fallback (`chown`/symlink/`0700`/`0600`), and temp-file cleanup-on-failure tests.
- [x] 3.4 Add missing-`setfacl` fallback warning test to `tests/bash/clone.bats`, add `scripts/install.sh` & `scripts/restore.sh` to `tests/bash/scripts_syntax.bats`, expand `tests/bash/ensure_mount_perms.bats` (`--no-skip`, `--force` after target arg, `-n` mock differentiation) and `tests/bash/iqoqo_status.bats` (exit code, `IQOQO_AI_MODE=1`, missing `covers_dir` + missing `setfacl`), and expand `tests/test_pre_deploy_mounts.py` (`umask 0o027`, `uploads` `setfacl` branches, avoid global `Path.stat` patch).

## 4. Documentation Polish & Verification

- [x] 4.1 Document `restore.sh --force` and `scripts/install.sh` matching-ref fetch in `docs/BACKUPS.md`, `docs/INSTALL.md`, and `docs/DEPLOYMENT.md`; update stale `1.3.1`/`1.2.0` example strings in `docs/INSTALL.md` (L38, L76).
- [x] 4.2 Align AGPL header text in `.context/notes/docs/architecture/01..11.svg` (match `(dev@kruk.me)` format used in `docs/images/architecture/`).
- [x] 4.3 Run `IQOQO_AI_MODE=1 make lint`, `make lint-shell`, `make secret-scan`, `make test-scripts`, and targeted `pytest`, and verify CI green.
