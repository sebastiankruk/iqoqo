## ADDED Requirements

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
