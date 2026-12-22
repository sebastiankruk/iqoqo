## 1. Numeric ACL Fast-Skip & Restore Normalization

- [x] 1.1 Update `getfacl -c` to `getfacl -nc` in `scripts/ensure_mount_perms.sh` (L82, L104) so UID matching compares numeric IDs instead of usernames on real Linux hosts.
- [x] 1.2 Add `--force` (bypass `dir_has_expected_acls`) option to `scripts/ensure_mount_perms.sh` and set `HAD_ERROR=1` in `prepare_dir_root` when a required directory does not exist.
- [x] 1.3 Update `scripts/restore.sh` to invoke `scripts/ensure_mount_perms.sh --force "${PROJECT_ROOT}"`, add `exports` and `[ ! -L ]` symlink guards to its fallback branch, add `feedback_screenshots` to header comment, and clarify ACL-mask log wording (`0700`/`0600` base, `other::---`).

## 2. Pre-Deploy, Installer Deduplication & Diagnostics

- [x] 2.1 Update `scripts/pre_deploy_mounts.py` to enforce traversal mode on `app/static` and `app/static/uploads` (strict `umask 0027`/`0077` safe), guard `not pem.is_symlink()` before `os.chmod`/`setfacl`, and `shlex.quote(str(target_dir))` in remediation hints.
- [x] 2.2 Deduplicate `ensure_mount_perms_standalone` (~310 lines) in `scripts/install.sh` (fetch `scripts/ensure_mount_perms.sh` from matching ref with `bash -n` check, or single-source generation); ensure any remaining `getfacl` call uses `-nc`.
- [x] 2.3 Add missing-`setfacl` Linux hint to `scripts/clone.sh` fallback branch when `ensure_mount_perms.sh` is absent.
- [x] 2.4 Decouple container mount writability and non-root Linux `setfacl` checks in `scripts/iqoqo-status.sh` from the `[[ -d "$covers_dir" ]]` guard.

## 3. Architecture Diagram & Tests

- [x] 3.1 Human: Regenerate `docs/images/architecture/12-deployment-contract-backup-dr.svg` to include `app/static/feedback_screenshots/`, `data/federation_keys/`, `scripts/ensure_mount_perms.sh`, POSIX ACLs (`setfacl`, `u:10001:rwx`, `m::rwx`, sticky `1777` fallback), and `scripts/install.sh` delegation (and align AGPL header text in `.context/notes/docs/architecture/*.svg`).
- [x] 3.2 Update tests (`tests/bash/ensure_mount_perms.bats`, `tests/bash/cloud_backup.bats`, `tests/bash/install_sh.bats`, `tests/bash/iqoqo_status.bats`, `tests/test_pre_deploy_mounts.py`) covering `getfacl -nc`, `--force` restore normalization, `restore.sh` fallback `exports` + symlink guards, strict-`umask` `app/static/uploads` traversal, symlinked `.pem` skip, and `iqoqo-status.sh` running without host `covers_dir`.
- [x] 3.3 Run `IQOQO_AI_MODE=1 make lint`, `make lint-shell`, `make secret-scan`, `make test-scripts`, and verify CI green. (lint, lint-shell, secret-scan, test-scripts, and `release/1.4.2` CI `8481703c` all green)
