## 1. Shared Mount Permission Helper & Orchestration

- [x] 1.1 Create `scripts/ensure_mount_perms.sh` with AGPL-3.0 header and shellcheck-clean logic covering `app/static/covers`, `app/static/gallery`, `app/static/uploads/raw_covers`, `app/static/feedback_screenshots`, `exports`, `data`, `data/keys`, and `data/federation_keys`.
- [x] 1.2 Implement root (`id -u == 0`) branch in `scripts/ensure_mount_perms.sh` to `chown -R 10001:10001` and apply `0755`/`0644` (`covers`, `gallery`), `0750`/`0640` (`raw_covers`, `feedback_screenshots`, `exports`, `data`), and `0700`/`0600` (`data/keys`, `data/federation_keys`).
- [x] 1.3 Implement non-root (`id -u != 0`) ownership check in `scripts/ensure_mount_perms.sh` so directories already owned by UID `10001` are left intact, third-party-owned directories (e.g. `nobody`/`root`) emit an explicit `sudo chown` remediation error, and host-owned directories use `setfacl` (`u:10001:rwX`, `d:u:10001:rwx`, `d:u:<host_uid>:rwx`, `m::rwx`) after base `chmod` (with fast skip check if ACLs are already applied).
- [x] 1.4 Implement non-root fallback in `scripts/ensure_mount_perms.sh` when `setfacl` is unavailable (warn on Linux to install `acl`, and apply sticky `1777` fallback on host-owned writable directories without `a+rwX` so container UID `10001` is never locked out).
- [x] 1.5 Update `Makefile` (`ensure-mount-perms` and `preview-up`) and `scripts/clone.sh` / `scripts/restore.sh` to invoke `scripts/ensure_mount_perms.sh` and include `scripts/ensure_mount_perms.sh` in `scripts/sync_deploy_dir.py` (`SYNC_ITEMS` already covers `scripts`).

## 2. Entrypoint, Pre-Deploy Mounts, and Status Diagnostics

- [x] 2.1 Update `deploy/docker-entrypoint.sh` `STORAGE_MOUNT_DIRS` to include `app/static/feedback_screenshots` and update remediation text to reference `make ensure-mount-perms` and `setfacl`/`chown` instead of `chmod -R a+rwX`.
- [x] 2.2 Update `scripts/pre_deploy_mounts.py` (`DIRECTORY_MOUNTS` and `WRITABLE_MOUNTS`) to include `app/static/feedback_screenshots` and prefer `setfacl` on Linux when available before falling back.
- [x] 2.3 Update `scripts/iqoqo-status.sh` mount writability checks to include `/usr/src/app/app/static/uploads/raw_covers` and `/usr/src/app/app/static/feedback_screenshots`, detect missing `setfacl` on non-root Linux hosts, and replace `chmod -R a+rwX` hint with `sudo apt-get install -y acl` + `make ensure-mount-perms`.

## 3. Documentation & Tests

- [x] 3.1 Document `acl` (`setfacl`) as recommended Linux host prerequisite and non-root upgrade remediation in `docs/INSTALL.md` and `docs/DEPLOYMENT.md`.
- [x] 3.2 Update `tests/bash/docker_entrypoint.bats`, `tests/bash/makefile_tooling.bats`, `tests/bash/clone.bats`, `tests/bash/iqoqo_status.bats`, and `tests/test_pre_deploy_mounts.py`, plus add BATS coverage for `scripts/ensure_mount_perms.sh` (root, non-root + `setfacl`, non-root without `setfacl`, `10001`-owned skip, `nobody`-owned error).
- [x] 3.3 Run `IQOQO_AI_MODE=1 make lint`, `make lint-shell`, `IQOQO_AI_MODE=1 make test-scripts`, and verify live `make start preview prebuilt` + `make status STACK=preview` on `1.4.1` builds. (lint, lint-shell, test-scripts green; live preview check deferred to `1.4.2` release)
