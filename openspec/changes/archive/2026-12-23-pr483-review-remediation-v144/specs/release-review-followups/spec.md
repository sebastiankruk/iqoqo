## MODIFIED Requirements

### Requirement: Hardened Offline Installer Fallback and Temp Cleanup

`scripts/install.sh` SHALL validate `BRANCH_OR_TAG` against a strict ref allowlist (rejecting `..`, leading `/`, and `//`), verify fetched helper integrity before execution, assign `FETCHED_MOUNT_PERMS` immediately after `mktemp` so `EXIT`/`SIGINT`/`SIGTERM` always clean it up, enforce `$# -ge 2` on `-d`/`-b`, and in root offline fallback enforce explicit directory/file modes (`0755`/`0644` public, `0750`/`0640` private including `data/` while protecting nested `*.pem` at `0600`, `0700`/`0600` keys) with `[[ ! -L ]]` symlink guards and explicit `chown -RP`.

#### Scenario: Invalid ref value rejected before downloading

- **WHEN** `scripts/install.sh` is invoked with `-b "../evil/repo"` or `IQOQO_BRANCH` containing `..` or `//`
- **THEN** it exits non-zero without executing `curl` against the malformed URL

#### Scenario: Fetched helper failure cleans up temporary file

- **WHEN** `scripts/install.sh` fetches `ensure_mount_perms.sh` to a temp file and execution fails or receives `SIGINT`/`SIGTERM`
- **THEN** the temporary file is removed before `install.sh` exits

#### Scenario: Signal during curl cleans up temporary file

- **WHEN** `scripts/install.sh` receives `SIGINT` or `SIGTERM` while downloading or executing `ensure_mount_perms.sh`
- **THEN** the temporary file is removed and the script exits with code `130` or `143`

#### Scenario: Root offline fallback preserves key and symlink security

- **WHEN** `scripts/install.sh` runs as root without network access and executes its minimal offline fallback
- **THEN** symlinks are skipped, `data/keys` and `data/federation_keys` receive `0700` with `0600` on files, `*.pem` under `data/` receives `0600`, and public/private mounts receive `0755`/`0644` and `0750`/`0640`

### Requirement: Behavioral Test Coverage for v1.4.2 Hardening Paths

Automated tests SHALL behaviorally execute (not merely grep) `scripts/restore.sh` invoking `scripts/ensure_mount_perms.sh --force` (and fallback `exports`/symlink/allowlist/root/non-root/non-Linux handling), `install.sh` offline/root/signal-trap fallbacks, `clone.sh` missing-`setfacl` fallback warning, `GET /api/health` exemption beyond the default limit, valid/non-ASCII `DEPLOY_TOKEN` reaching `hmac.compare_digest()`, and exact `/api/health` response keysets.

#### Scenario: Behavioral restore and health exemption verification

- **WHEN** the test suite runs against `scripts/restore.sh` and `GET /api/health`
- **THEN** `restore.sh` execution tests confirm `ensure_mount_perms.sh --force` normalizes `umask 077` files, rejects unallowlisted tar paths, and guards symlinks across non-`0700` outside targets; `/api/health` tests confirm exemption beyond 1000 requests, exact `{status, service, version, api_version}` keys, valid token HTTP 200, non-ASCII token HTTP 401, and exact rate-limit boundary HTTP 429
