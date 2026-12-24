## Why

The `v1.4.2` pre-merge readiness audit (`/code-reviewer`, `/tech-comm-expert`, `/test-craftsman`) cleared `release/1.4.2` with zero critical blockers, while recording several moderate and low-severity security, concurrency, installer-fallback, test-coverage, and documentation polish items scheduled for **`v1.4.4`**.

## What Changes

- **API / Security (`app/api/system.py`)**: Scope the Flask-Limiter exemption away from `?check_drift=1` (exempt only plain liveness probes, or split the drift check route) and pass `.encode("utf-8")` bytes to `hmac.compare_digest()` so non-ASCII `X-Deploy-Token` values return HTTP 401 instead of HTTP 500.
- **Celery Bootstrap (`app/__init__.py`, `app/core/celery_app.py`)**: Move `init_celery(app)` to the end of `create_app()` so `ContextTask._flask_app` is never exposed to concurrent threads before extensions (`limiter`, `cache`) and blueprints are registered.
- **Installer & Scripts Hardening (`scripts/install.sh`, `scripts/ensure_mount_perms.sh`, `scripts/restore.sh`, `scripts/pre_deploy_mounts.py`)**:
  - Restore private directory/file modes (`0755`/`0644` public, `0750`/`0640` private, `0700`/`0600` keys + `*.pem`) and `[[ ! -L ]]` symlink guards in `scripts/install.sh` root offline fallback, and add `trap` cleanup for `${FETCHED_MOUNT_PERMS}`.
  - Reject unknown flags / extra positional args in `scripts/ensure_mount_perms.sh` and single-quote paths in remediation output; handle rare `OSError` fallback after `chmod 0750` on `app/static/uploads` and `not pem.is_dir()` in `scripts/pre_deploy_mounts.py`; emit non-root warning in `scripts/restore.sh` when helper is absent even if `setfacl` exists.
- **Test Depth (`tests/`)**:
  - `tests/test_celery_app_lock_deadlock.py`: add `threading.Barrier`, capture thread exceptions, invoke `ContextTask.__call__` without app context, add soft-limit telemetry span assertion, and test `>1000` `/api/health` calls (or lowered test limit) plus exact `/api/health` keyset and repeated unauth `?check_drift=1` 401s.
  - `tests/bash/cloud_backup.bats`: replace grep-only restore test with behavioral `--force` normalization on `umask 077` files in pre-ACL'd dirs and fallback `exports`/symlink checks.
  - `tests/bash/install_sh.bats`: test offline (`curl` exit 22 / empty download) and root fallback branches plus temp-file cleanup on failure.
  - `tests/bash/clone.bats`, `tests/bash/scripts_syntax.bats`, `tests/bash/ensure_mount_perms.bats`, `tests/bash/iqoqo_status.bats`, `tests/test_pre_deploy_mounts.py`: cover missing-`setfacl` clone warning, `scripts/install.sh` & `scripts/restore.sh` syntax checks, `--no-skip` / `--force` after target arg / `-n` mock differentiation, `iqoqo-status.sh` exit code & `IQOQO_AI_MODE=1` without `covers_dir`, `umask 0o027` & `app/static/uploads` `setfacl` branches, and avoid global `Path.stat` monkeypatch.
- **Documentation Polish (`docs/`, `.context/notes/docs/architecture/`)**: Document `restore.sh --force` & `scripts/install.sh` matching-ref fetch in `docs/BACKUPS.md`, `docs/INSTALL.md`, and `docs/DEPLOYMENT.md`, update stale `1.3.1`/`1.2.0` example strings in `docs/INSTALL.md`, and align AGPL header text in `.context/notes/docs/architecture/01..11.svg`.

## Capabilities

### New Capabilities

- `release-review-followups`: Non-blocking security, concurrency, script-fallback, test-determinism, and docs polish findings from the `v1.4.2` pre-merge audit, scheduled for `v1.4.4`.

### Modified Capabilities

<!-- None: delta requirements live under release-review-followups to avoid colliding with archived v1.4.2 specs. -->

## Impact

- Target release: **`v1.4.4`**
- `app/api/system.py`, `app/__init__.py`, `app/core/celery_app.py`
- `scripts/install.sh`, `scripts/ensure_mount_perms.sh`, `scripts/restore.sh`, `scripts/pre_deploy_mounts.py`
- `docs/BACKUPS.md`, `docs/INSTALL.md`, `docs/DEPLOYMENT.md`, `.context/notes/docs/architecture/01..11.svg`
- `tests/test_celery_app_lock_deadlock.py`, `tests/test_pre_deploy_mounts.py`, `tests/bash/cloud_backup.bats`, `tests/bash/install_sh.bats`, `tests/bash/clone.bats`, `tests/bash/scripts_syntax.bats`, `tests/bash/ensure_mount_perms.bats`, `tests/bash/iqoqo_status.bats`
