## Context

In `v1.4.0`, `Makefile` (`ensure-mount-perms`, `preview-up`), `scripts/clone.sh`, and `scripts/restore.sh` tightened host bind-mount permissions to eliminate `chmod -R a+rwX` (`0755`/`0644` for `covers`/`gallery`, `0750`/`0640` for `raw_covers`, `exports`, and `data`), while gating `chown -R 10001:10001` behind `[ "$(id -u)" -eq 0 ]`.

On non-root Linux hosts (where operators run `make start preview prebuilt` or `make start prod prebuilt` under UID `1000`), two distinct failure modes surfaced:
1. Host-owned directories (`/opt/pre.iqoqo` after `make clone` or `git checkout`) remained owned by UID `1000`, while `0755`/`0750` stripped write (and read/execute on `0750`) permissions from container `appuser` (`UID 10001`), causing `web` and `worker` to crash-loop in `deploy/docker-entrypoint.sh`.
2. Existing production deployments (`/opt/iqoqo`, currently on `v1.3.2` with `10001:10001` ownership on `covers`, `gallery`, `raw_covers`, `data`, `exports` and `sebastiankruk:sebastiankruk` `1777` on `data/keys`) also lack `app/static/feedback_screenshots` in `ensure-mount-perms`, risking Docker creating it as `root:root` (`0755`) on upgrade to `1.4.0+`.

Additionally, `setfacl` was not installed on the host, and no diagnostic warned about it.

## Goals / Non-Goals

**Goals:**
- Allow non-root Linux operators (UID `1000`) and container `appuser` (UID `10001`) to share read/write access on bind mounts securely via POSIX ACLs (`setfacl`) without `chmod -R a+rwX` and without breaking host backup scripts (`scripts/cloud_backup.sh`).
- Preserve existing `10001`-owned production trees (`/opt/iqoqo`) untouched when non-root operators run `make start prod prebuilt`.
- Cover `app/static/feedback_screenshots` and `app/static/uploads/raw_covers` uniformly across `Makefile`, `deploy/docker-entrypoint.sh`, `scripts/pre_deploy_mounts.py`, and `scripts/iqoqo-status.sh`.
- Remain portable across macOS (Docker Desktop / Colima, where `setfacl` does not exist) and CI runners (`tests/bash/*.bats`).

**Non-Goals:**
- Requiring `setfacl` as a hard failure gate on macOS or non-Linux dev environments.
- Running `docker run --user 0:0 chown` inside `Makefile` `ensure-mount-perms` (avoids pulling/requiring images before `docker compose pull` and avoids unexpected host ownership mutation on `/opt/iqoqo`).
- Changing the container runtime UID (`10001`) in `deploy/Dockerfile`.

## Decisions

### Decision 1: POSIX ACLs (`setfacl`) as Preferred Linux Non-Root Mechanism, Not Hard Global Dependency
- **Choice:** Detect `command -v setfacl` at runtime. When running as non-root (`id -u != 0`) on Linux with `setfacl` present, apply POSIX ACLs to host-owned directories (`u:10001:rwX`, default `d:u:10001:rwx`, default `d:u:<host_uid>:rwx`, and `m::rwx` after any `chmod`) while keeping `o::rx` on `covers`/`gallery` (`nginx` UID `101` read) and `o::---` on `raw_covers`, `feedback_screenshots`, `exports`, `data`, `data/keys`, and `data/federation_keys`.
- **Rationale:** `setfacl` works without `sudo` for directories owned by the invoking user, avoids `0777`/`1777` world-write on `exports` and `data`, and keeps host backup tools (`cloud_backup.sh`) able to read files created by UID `10001`. Making it preferred (with warning + safe fallback when missing) preserves macOS/CI compatibility.
- **Alternatives considered:**
  - *Docker helper container `chown 10001:<host_gid>`:* Rejected because `ensure-mount-perms` runs before `pull`, mutates ownership on existing trees, and can lock out host backup scripts if `0750`/`0600` is combined with `10001:10001`.
  - *Hard-failing when `setfacl` missing:* Rejected for macOS (`Darwin` lacks `setfacl`) and offline/minimal CI BATS tests; instead emit an explicit Linux warning recommending `sudo apt-get install -y acl`.

### Decision 2: Apply `setfacl` *After* `chmod`, and Guard Non-Owner Directories
- **Choice:** Base `chmod` (`0755`/`0644` for `covers`/`gallery`, `0750`/`0640` for private mounts, `0700`/`0600` for key dirs) MUST run *before* `setfacl` (or never overwrite ACL `mask`), because POSIX `chmod` sets the ACL `mask` to the group bits (`0750` -> `mask::r-x`, stripping write from `u:10001`). Always pass `-m m::rwx` (and `-R` carefully or per-dir/file with `X`) when setting `setfacl`.
- **Choice:** Before mutating permissions as non-root, check directory owner (`stat -c '%u'` on Linux / `stat -f '%u'` on macOS):
  - If owned by `10001`: skip host-side `setfacl`/`chmod` (already container-owned, e.g. `/opt/iqoqo`), avoiding spurious failures.
  - If owned by another non-invoking UID (e.g., `nobody` or `root`, as observed on `/opt/pre.iqoqo/app/static/feedback_screenshots`): emit a clear actionable error/warning (`sudo chown -R $(id -un):$(id -gn) <dir>`).

### Decision 3: Extract Shared Helper Script `scripts/ensure_mount_perms.sh`
- **Choice:** Consolidate the duplicated permission logic from `Makefile` (`ensure-mount-perms` and `preview-up`), `scripts/clone.sh`, and `scripts/restore.sh` into a single POSIX/bash helper `scripts/ensure_mount_perms.sh <target_dir>`, invoked by `Makefile` and `clone.sh` (and compatible with `make -n ensure-mount-perms` and `tests/bash/makefile_tooling.bats`, which asserts no `a+rwX` in `Makefile`).
- **Rationale:** Eliminates drift between `ensure-mount-perms`, `preview-up`, `clone.sh`, and `restore.sh`, and keeps `Makefile` concise and testable.

### Decision 4: Include `app/static/feedback_screenshots` Everywhere Mounts Are Checked
- **Choice:** Add `app/static/feedback_screenshots` to `scripts/ensure_mount_perms.sh`, `deploy/docker-entrypoint.sh` (`STORAGE_MOUNT_DIRS`), `scripts/pre_deploy_mounts.py` (`DIRECTORY_MOUNTS` / `WRITABLE_MOUNTS`), and `scripts/iqoqo-status.sh`.
- **Rationale:** `v1.4.0` added `./app/static/feedback_screenshots:/usr/src/app/app/static/feedback_screenshots` to `docker-compose.yml` and `docker-compose.prebuilt.yml`; without pre-creation, Docker creates it as `root:root` (`0755`) and feedback screenshot uploads fail with `PermissionError`.

## Risks / Trade-offs

- **[Risk] Non-root host lacks `acl` package (`setfacl`) and runs `make start` on host-owned directories** → Mitigation: Detect Linux + missing `setfacl`, print `sudo apt-get install -y acl`, and apply sticky `1777` fallback on host-owned writable directories (matching `data/keys` and `pre_deploy_mounts.py`) rather than silently applying `0750` and crash-looping containers.
- **[Risk] Existing `clone.bats` grep assertions (`0755`/`0644` in `clone.sh`) or `makefile_tooling.bats` (`!= a+rwX`)** → Mitigation: Keep `clone.sh` / helper free of `a+rwX`, update `clone.bats` and `docker_entrypoint.bats` cleanly where remediation text or helper delegation changes.
- **[Risk] `setfacl -R` on large `app/static/covers` directories (thousands of files)** → Mitigation: Only recurse when directory lacks `user:10001:rwx` or `default:user:10001:rwx` (or run targeted `setfacl` check first) so repeated `make start` invocations stay fast.

## Migration Plan

1. Operators on Debian/Ubuntu hosts install `acl` (`sudo apt-get update && sudo apt-get install -y acl`).
2. Fix any pre-existing `nobody`/`root`-owned empty directories (e.g., `sudo chown -R $USER:$USER /opt/pre.iqoqo/app/static/feedback_screenshots`).
3. Ship `v1.4.1` images and repo updates; `/opt/pre.iqoqo` runs `make start preview prebuilt` to verify `web`, `worker`, `nginx`, `frontend`, and `make status STACK=preview` all report healthy.
4. Existing `/opt/iqoqo` production (`10001`-owned dirs) upgrades cleanly to `1.4.1` without ownership breakage, and automatically gains `app/static/feedback_screenshots` preparation.
