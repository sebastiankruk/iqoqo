## Why

Upgrading a non-root Docker host (e.g., UID `1000`) to `v1.4.0` causes `make start preview prebuilt` (and `make start prod prebuilt` on host-owned trees) to crash-loop `web` and `worker`. In `v1.4.0`, `Makefile`'s `ensure-mount-perms` replaced `chmod -R a+rwX` with `0755`/`0750` while gating `chown -R 10001:10001` behind `id -u == 0`, locking container `appuser` (`UID 10001`) out of host-owned bind mounts and failing `deploy/docker-entrypoint.sh` volume writability checks; `app/static/feedback_screenshots` (added in `v1.4.0`) is also omitted from host mount preparation and entrypoint checks.

## What Changes

- Replace the broken non-root permission path in `Makefile` (`ensure-mount-perms` and `preview-up`) and `scripts/clone.sh` with a POSIX-ACL-first strategy (`setfacl`) on Linux hosts, plus safe ownership-aware fallbacks when `setfacl` is unavailable (e.g., macOS/Docker Desktop, minimal CI, or missing `acl` package).
- Add `app/static/feedback_screenshots` to host mount preparation (`ensure-mount-perms`, `preview-up`), `deploy/docker-entrypoint.sh` writability verification, and `scripts/iqoqo-status.sh` mount diagnostics alongside `app/static/uploads/raw_covers`.
- Ensure `data/federation_keys` and `data/keys` preserve `appuser` (`UID 10001`) access and host backup readability (`scripts/cloud_backup.sh`) without resetting ACL masks via subsequent `chmod` calls or mutating permissions on directories already owned by `10001` (protecting existing `/opt/iqoqo` production deployments).
- Document `acl` (`setfacl`) as the recommended Linux host package in `docs/INSTALL.md` and `docs/DEPLOYMENT.md`, and surface missing-`acl` / non-writable-mount diagnostics in `scripts/iqoqo-status.sh`.

## Capabilities

### New Capabilities

<!-- None: all changes refine existing mount permission hardening requirements. -->

### Modified Capabilities

- `container-mount-permissions-hardening`: Update `Orchestration Startup Permission Preparation`, `Container Entrypoint Volume Writability Assertion`, and `Operational Diagnostic Mount Writability Verification` to support non-root Linux hosts via POSIX ACLs (`setfacl`) with cross-platform fallbacks, protect `10001`-owned production directories, remove stale `a+rwX` remediation language where replaced, and cover `app/static/feedback_screenshots` and `app/static/uploads/raw_covers`.

## Impact

- `Makefile` (`ensure-mount-perms`, `preview-up`)
- `deploy/docker-entrypoint.sh`
- `scripts/clone.sh`
- `scripts/restore.sh`
- `scripts/pre_deploy_mounts.py`
- `scripts/iqoqo-status.sh`
- `docs/INSTALL.md`, `docs/DEPLOYMENT.md`
- Tests: `tests/bash/makefile_tooling.bats`, `tests/bash/docker_entrypoint.bats`, `tests/bash/iqoqo_status.bats`, `tests/bash/clone.bats`, `tests/test_pre_deploy_mounts.py`
