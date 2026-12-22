# container-mount-permissions-hardening Specification

## Purpose

Preflight verification and runtime assertion of write permissions for container bind-mounted volumes under unprivileged execution.

## Requirements

### Requirement: Container Entrypoint Volume Writability Assertion
The system container entrypoint script (`deploy/docker-entrypoint.sh`) MUST verify writability for all host bind-mounted asset, cache, feedback, and data directories (`app/static/covers`, `app/static/gallery`, `app/static/uploads/raw_covers`, `app/static/feedback_screenshots`, `exports`, and `data`) before executing application server processes. If any directory is not writable by the executing unprivileged container user (`appuser`, UID 10001), the entrypoint MUST log an error detailing which paths failed, output host remediation instructions (recommending `make ensure-mount-perms` and Linux `setfacl` or `chown 10001` remediation without unsafe `a+rwX` on secrets/exports), and terminate execution immediately with a non-zero exit code.

#### Scenario: Container starts with writable mounted volumes

- **WHEN** the backend application container initializes
- **AND** all mounted directories (`app/static/covers`, `app/static/gallery`, `app/static/uploads/raw_covers`, `app/static/feedback_screenshots`, `exports`, and `data`) are writable by UID 10001
- **THEN** the entrypoint logs successful verification and continues execution without aborting

#### Scenario: Container starts with unwritable mounted volumes

- **WHEN** the backend application container initializes
- **AND** one or more mounted directories (including `app/static/uploads/raw_covers` or `app/static/feedback_screenshots`) are not writable by the non-root container user
- **THEN** the entrypoint logs an error listing each unwritable directory
- **THEN** the entrypoint prints host remediation guidance (`make ensure-mount-perms` and `setfacl` / `chown` commands) and exits with a non-zero exit code before starting Gunicorn or Celery

### Requirement: Orchestration Startup Permission Preparation
The orchestration automation in `Makefile` (`ensure-mount-perms`, `preview-up`) and host sync/restore scripts (`scripts/clone.sh`, `scripts/restore.sh`) MUST ensure that all host bind-mount directories (`app/static/covers`, `app/static/gallery`, `app/static/uploads/raw_covers`, `app/static/feedback_screenshots`, `exports`, `data`, `data/keys`, `data/federation_keys`) exist and are accessible to container UID `10001` (plus `nginx` read access on `covers` and `gallery`) without breaking existing `10001`-owned production directories or requiring `chmod -R a+rwX`.

#### Scenario: Orchestration startup prepares mount permissions as root

- **WHEN** an operator invokes `make start`, `make preview-up`, `scripts/clone.sh`, or `scripts/restore.sh` as `root` (`id -u == 0`)
- **THEN** the target creates missing mount directories and sets ownership to `10001:10001`
- **THEN** public media (`app/static/covers`, `app/static/gallery`) receives `0755`/`0644` (`nginx`-readable), internal media/data (`app/static/uploads/raw_covers`, `app/static/feedback_screenshots`, `exports`, `data`) receives `0750`/`0640`, and key directories (`data/keys`, `data/federation_keys`) receive `0700`/`0600`

#### Scenario: Non-root Linux host with `setfacl` (`acl` package) prepares host-owned mounts

- **WHEN** an operator invokes `make start`, `make preview-up`, `scripts/clone.sh`, or `scripts/restore.sh` as a non-root user (`id -u != 0`) on a Linux host with `setfacl` installed
- **THEN** for host-owned directories, the script applies POSIX ACLs granting `u:10001:rwX` and default ACLs (`d:u:10001:rwx`, `d:u:<host_uid>:rwx`) AFTER any base `chmod` so the ACL mask preserves write access for UID `10001` while keeping `o::rx` on `covers`/`gallery` and `o::---` on `raw_covers`, `feedback_screenshots`, `exports`, `data`, `data/keys`, and `data/federation_keys`
- **THEN** directories already owned by UID `10001` (such as an existing production tree) MUST NOT have ownership overwritten or non-owner `chmod` failures abort startup

#### Scenario: Non-root host without `setfacl` falls back safely without silent lockout

- **WHEN** an operator invokes `make ensure-mount-perms` or `make start` as a non-root user (`id -u != 0`) on a host without `setfacl` (e.g., macOS or minimal Linux without `acl`)
- **THEN** on Linux hosts, the command emits a clear diagnostic recommending `acl` installation (`sudo apt-get install -y acl`)
- **THEN** for host-owned directories that cannot be granted ACLs or `chown`ed, the command MUST NOT strip write access with `0755`/`0750` (applying sticky `1777` fallback on `data/keys` and writable mount dirs or preserving existing `10001`-owned permissions) so container UID `10001` is never silently locked out

#### Scenario: Directory owned by third-party UID (e.g., `nobody` or `root`) cannot be modified by non-root operator

- **WHEN** a required mount directory such as `app/static/feedback_screenshots` exists on the host owned by another non-`10001` UID (e.g., `nobody` or `root`) and the operator runs as non-root
- **THEN** `ensure-mount-perms` MUST detect that UID `10001` lacks write access and emit an explicit remediation command (`sudo chown -R <host_user>:<host_group> ...`) instead of failing silently

### Requirement: Operational Diagnostic Mount Writability Verification
The diagnostic inspection script (`scripts/iqoqo-status.sh`) MUST test container-level write permissions for all bind-mounted runtime directories (`app/static/covers`, `app/static/gallery`, `app/static/uploads/raw_covers`, `app/static/feedback_screenshots`, `exports`, and `data`) and report missing `setfacl` (`acl`) tooling on non-root Linux hosts when inspecting active container stacks.

#### Scenario: Diagnostic check succeeds when all container mounts are writable

- **WHEN** `scripts/iqoqo-status.sh` is executed against an active container stack (`STACK=prod` or `STACK=preview`)
- **AND** the `web` container user can write to all six mounted directories
- **THEN** the status check marks volume mount writability as passing

#### Scenario: Diagnostic check warns when container mounts are unwritable or `acl` is missing on Linux

- **WHEN** `scripts/iqoqo-status.sh` is executed against an active container stack
- **AND** a mounted directory cannot be written by the container user (or `setfacl` is missing on a non-root Linux host with host-owned mounts)
- **THEN** the status check outputs an error/warning diagnostic highlighting the unwritable path and recommends `sudo apt-get install -y acl` and `make ensure-mount-perms` (or `chown`) rather than `chmod -R a+rwX`

### Requirement: Numeric ACL Fast-Skip and Forced Restore Normalization
`scripts/ensure_mount_perms.sh`, `scripts/restore.sh`, `scripts/pre_deploy_mounts.py`, `scripts/install.sh`, and `scripts/clone.sh` MUST apply numeric POSIX ACL checks (`getfacl -nc`), normalize restored files inside already-ACL'd directories when invoked with `--force`, enforce symlink guards on files and fallback paths, ensure traversal permissions on `app/static/uploads` even under strict `umask`, and avoid duplicating the full ACL helper implementation in `scripts/install.sh`.

#### Scenario: Numeric `getfacl -nc` fast-skip works on real Linux hosts

- **WHEN** `scripts/ensure_mount_perms.sh` inspects a host-owned directory whose POSIX ACLs already match numeric UID `10001` and host numeric UID `$(id -u)`
- **THEN** `getfacl -nc` matches `default:user:<host_uid>:rwx` numerically (not by username) and skips recursive `chmod`/`setfacl`

#### Scenario: Restore forces permission normalization on `umask 077` extracted files

- **WHEN** `scripts/restore.sh` extracts archive files (under `umask 077`) into directories that already carry expected top-level ACLs
- **THEN** `scripts/restore.sh` invokes `scripts/ensure_mount_perms.sh --force` so newly extracted files do not remain stuck at `0600` without UID `10001` access

#### Scenario: Restore fallback guards `exports` and symlinks

- **WHEN** `scripts/restore.sh` executes its non-ACL / missing-helper fallback branch
- **THEN** it includes `exports` alongside static/data mounts and skips symlinks (`[ ! -L ]`) before changing permissions or ownership

#### Scenario: Pre-deploy mounts handle strict `umask` and symlinked PEM files safely

- **WHEN** `scripts/pre_deploy_mounts.py` prepares a deployment directory under `umask 0027` or `0077`
- **THEN** parent directories `app/static` and `app/static/uploads` grant traversal to UID `10001`, symlinked `*.pem` files are skipped before `chmod`/`setfacl`, and `sudo chown -R` hints shell-quote paths via `shlex.quote()`

### Requirement: Independent Container Mount Diagnostic Probe
`scripts/iqoqo-status.sh` MUST execute container-level mount writability checks for all six runtime directories even when the host `covers_dir` directory is absent or unreadable.

#### Scenario: Status check probes container mounts independently of host `covers_dir`

- **WHEN** `scripts/iqoqo-status.sh` runs against an active stack with a running `web` container
- **THEN** container mount writability and non-root Linux `setfacl` checks run regardless of whether `$covers_dir` exists on the host
