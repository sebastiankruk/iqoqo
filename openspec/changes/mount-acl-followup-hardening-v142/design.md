## Context

During the `v1.4.1` pre-merge review (`code-reviewer` + `tech-comm-expert` SVG audit), `nonroot-mount-acl-hardening-v141` passed with zero critical blockers, leaving targeted correctness, DRY, and diagram updates deferred to `v1.4.2`.

## Goals / Non-Goals

**Goals:**
- Fix numeric UID ACL detection (`getfacl -nc`) and pair it with `--force` restore normalization so fast-skip never leaves restored `umask 077` files unreadable by UID `10001`.
- Close fallback-branch gaps in `scripts/restore.sh`, `scripts/pre_deploy_mounts.py`, `scripts/clone.sh`, and `scripts/iqoqo-status.sh`.
- Eliminate ~310 lines of duplicated ACL logic in `scripts/install.sh`.
- Keep architecture diagram `12-deployment-contract-backup-dr.svg` aligned with `v1.4.1+` mount hardening.

**Non-Goals:**
- Changing container runtime UID (`10001`) or altering `v1.4.1` shipped CLI/Compose contracts.
- Automated SVG markup edits by agents (human regenerates `12-deployment-contract-backup-dr.svg`).

## Decisions

### Decision 1: Pair `getfacl -nc` Fix with `--force` Flag (Atomic Change)
- **Choice:** Change `getfacl -c` -> `getfacl -nc` in `scripts/ensure_mount_perms.sh:82,104` (and `scripts/install.sh` if fallback remains) **in the same commit** that adds `--force` (bypassing `dir_has_expected_acls`) and updates `scripts/restore.sh` to invoke `ensure_mount_perms.sh --force "${PROJECT_ROOT}"`.
- **Rationale:** Fixing `-n` alone would activate fast-skip for the first time on real Linux hosts, silently skipping newly extracted `umask 077` files inside already-ACL'd directories during disaster recovery.

### Decision 2: Deduplicate `scripts/install.sh` Standalone Helper
- **Choice:** When `scripts/ensure_mount_perms.sh` is not present locally during `curl | bash`, download `scripts/ensure_mount_perms.sh` from the matching `BRANCH`/tag ref into a temp file (clean up via `trap`) and execute it (or embed from a single generated source with a drift check test). Retain a compact minimal fallback only if offline.
- **Rationale:** Prevents silent divergence between `scripts/ensure_mount_perms.sh` and `scripts/install.sh`.

### Decision 3: Hardening Parity in `restore.sh`, `pre_deploy_mounts.py`, `clone.sh`, and `iqoqo-status.sh`
- `restore.sh`: Add `exports` and `[ ! -L ]` guards to fallback branch, add `feedback_screenshots` to header comment, and clarify ACL-mask log wording (`0700`/`0600` base, `other::---`).
- `pre_deploy_mounts.py`: Explicitly set traversal mode on `app/static` (`0o755`) and `app/static/uploads` (`0o750` + `u:10001:rx,m::rx` or `0o755` fallback) after `mkdir(parents=True)`, skip symlinks on `*.pem`, and quote `target_dir` with `shlex.quote()`.
- `ensure_mount_perms.sh`: Set `HAD_ERROR=1` in `prepare_dir_root` when required directory is missing (matching `prepare_dir_nonroot`).
- `clone.sh`: Emit missing-`setfacl` hint on non-root Linux when `ensure_mount_perms.sh` is absent.
- `iqoqo-status.sh`: Move container mount writability and `setfacl` checks outside the `[[ -d "$covers_dir" ]]` guard.

## Risks / Trade-offs

- **[Risk] `install.sh` fetching `ensure_mount_perms.sh` via curl adds a second network request** → Mitigation: Pin to exact `REPO`/`BRANCH` ref and verify non-empty + bash syntax (`bash -n`) before executing.
- **[Risk] `restore.sh` calling `--force` traverses large `covers/` trees** → Mitigation: Only runs during disaster recovery (infrequent), never on routine `make start`.
