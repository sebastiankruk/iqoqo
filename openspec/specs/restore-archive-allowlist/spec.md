# restore-archive-allowlist Specification

## Purpose
Prevents arbitrary file overwrite, code execution, permission downgrade, and misleading success reporting during backup archive restoration via `scripts/restore.sh`.

## Requirements

### Requirement: Restore Archive Path Allowlist and Safe Extraction

`scripts/restore.sh` SHALL validate every asset archive member against an explicit relative path allowlist (`app/static/`, `exports/`, `data/`), reject symlinks, hardlinks, block/character devices, FIFOs, absolute paths, and `..` segments, refuse to extract through pre-existing directory symlinks, and extract without preserving archive owner or mode bits (`--no-same-owner --no-same-permissions`).

#### Scenario: Tampered archive attempting script overwrite is rejected

- **WHEN** an asset archive contains a member such as `scripts/ensure_mount_perms.sh`, `.env`, or `docker-compose.yml`
- **THEN** `scripts/restore.sh` aborts with a non-zero exit status before extracting any file or invoking `ensure_mount_perms.sh`

#### Scenario: Device or FIFO archive entry is rejected

- **WHEN** an archive contains a block device, character device, or FIFO entry
- **THEN** `scripts/restore.sh` aborts with a non-zero exit status prior to extraction

#### Scenario: Pre-existing symlink parent directory is not traversed

- **WHEN** a target directory such as `app/static/covers` is already a symlink pointing outside the deployment root
- **THEN** `scripts/restore.sh` refuses to extract files through the symlink into the outside directory

### Requirement: Honest DR Permission Reporting and Signal Handling

`scripts/restore.sh` SHALL normalize `data/` recursively (skipping `keys`/`federation_keys`) in fallback mode, terminate cleanly with exit codes `130`/`143` on `SIGINT`/`SIGTERM` after removing temp dirs, avoid printing `0700`/`0600` or unconditional success claims when permissions fall back to sticky `1777` or remain inaccessible to UID `10001`, emit actionable remediation when `ensure_mount_perms.sh` is missing (without telling the operator to run `make ensure-mount-perms`), and evaluate `FLASK_ENV` case-insensitively for the production confirmation guard.

#### Scenario: Non-root Linux restore without ACL tooling reports incomplete UID 10001 access

- **WHEN** `scripts/restore.sh` runs on non-root Linux without `setfacl` or `ensure_mount_perms.sh`
- **THEN** it warns clearly without claiming `ensure_mount_perms.sh` succeeded or suggesting `make ensure-mount-perms` when the helper script itself is absent

#### Scenario: SIGTERM cleans up temp directory and exits non-zero

- **WHEN** `scripts/restore.sh` receives `SIGTERM` during extraction
- **THEN** the temporary restore directory is removed and the process exits with code `143`
