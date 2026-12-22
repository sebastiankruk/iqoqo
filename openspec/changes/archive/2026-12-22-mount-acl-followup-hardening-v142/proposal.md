## Why

The `v1.4.1` pre-merge code review (`release/1.4.1`, `nonroot-mount-acl-hardening-v141` + `scripts/install.sh` hardening) passed with zero critical blockers, but identified four moderate and several low-severity follow-ups across `scripts/ensure_mount_perms.sh`, `scripts/restore.sh`, `scripts/pre_deploy_mounts.py`, `scripts/install.sh`, `scripts/clone.sh`, `scripts/iqoqo-status.sh`, and architecture diagram `12-deployment-contract-backup-dr.svg` scheduled for `v1.4.2`.

## What Changes

- Switch `getfacl -c` to `getfacl -nc` in `scripts/ensure_mount_perms.sh` and `scripts/install.sh` so numeric UID matching works reliably on real Linux hosts (avoiding unnecessary recursive re-runs), and add a `--force` / `--no-skip` flag used by `scripts/restore.sh` so files restored under `umask 077` inside already-ACL'd directories are always normalized.
- Harden `scripts/restore.sh` fallback branch (when `setfacl` is unavailable or `ensure_mount_perms.sh` is absent) to include `exports` and `[ ! -L ]` symlink guards across `app/static*` and `data*`, update header comment to list `feedback_screenshots`, and clarify key-permission log text when POSIX ACL masks show `0770`/`0660` (`other::---`).
- Ensure parent traversal mode on `app/static/uploads` in `scripts/pre_deploy_mounts.py` (even under strict `umask 0027`/`0077`), guard `not pem.is_symlink()` before `os.chmod`/`setfacl`, and `shlex.quote()` paths in `sudo chown -R` remediation hints.
- Deduplicate `ensure_mount_perms_standalone` (~310 lines) in `scripts/install.sh` by fetching `scripts/ensure_mount_perms.sh` from the matching release/branch ref (or generating from a single source) with a minimal safe fallback.
- Address low-severity parity items: `prepare_dir_root` missing-dir error parity (`HAD_ERROR=1`) in `scripts/ensure_mount_perms.sh`, missing-`setfacl` hint in `scripts/clone.sh` fallback, decoupling container mount writability checks from `[[ -d "$covers_dir" ]]` in `scripts/iqoqo-status.sh`, and regenerating `docs/images/architecture/12-deployment-contract-backup-dr.svg` (plus syncing scratch license headers in `.context/notes/docs/architecture/*.svg`).

## Capabilities

### New Capabilities

<!-- None: all changes refine existing mount permission hardening requirements. -->

### Modified Capabilities

- `container-mount-permissions-hardening`: Add numeric `getfacl -nc` matching with `--force` restore normalization, symlink & `exports` parity in `restore.sh` fallback, strict-`umask` parent traversal and symlink guards in `pre_deploy_mounts.py`, deduplicated `install.sh` helper reuse, decoupled status mount checks, and updated `12-deployment-contract-backup-dr.svg` diagram.

## Impact

- Target release: **`v1.4.2`**
- `scripts/ensure_mount_perms.sh`
- `scripts/restore.sh`
- `scripts/pre_deploy_mounts.py`
- `scripts/install.sh`
- `scripts/clone.sh`
- `scripts/iqoqo-status.sh`
- `docs/images/architecture/12-deployment-contract-backup-dr.svg` (human-regenerated SVG)
- Tests: `tests/bash/ensure_mount_perms.bats`, `tests/bash/cloud_backup.bats`, `tests/bash/install_sh.bats`, `tests/bash/iqoqo_status.bats`, `tests/test_pre_deploy_mounts.py`
