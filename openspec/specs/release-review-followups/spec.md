# release-review-followups Specification

## Purpose

Defines security, concurrency, installer/restore script fallback hardening, and behavioral test requirements addressing non-blocking findings deferred from the v1.4.2 pre-merge readiness audit to v1.4.4.

## Requirements

### Requirement: Health Endpoint Drift Path Protection

The `GET /api/health` liveness probe SHALL remain exempt from Flask-Limiter, while the `?check_drift=1` path SHALL remain rate-limited (or served on a separate non-exempt route) and compare `X-Deploy-Token` as UTF-8 `bytes` via `hmac.compare_digest()` so non-ASCII tokens return HTTP 401 rather than HTTP 500.

#### Scenario: Non-ASCII deploy token returns 401

- **WHEN** a client requests `GET /api/health?check_drift=1` with a non-ASCII `X-Deploy-Token` header
- **THEN** the endpoint returns HTTP 401 without raising `TypeError` or HTTP 500

#### Scenario: Repeated unauthenticated drift checks remain rate-limited

- **WHEN** a client repeatedly requests `GET /api/health?check_drift=1` without a valid deploy token
- **THEN** Flask-Limiter enforces rate limiting (HTTP 429 after exceeding limit) while plain `GET /api/health` remains exempt

### Requirement: Late Celery Initialization in App Factory

`create_app()` SHALL invoke `init_celery(app)` only after extensions (`limiter`, `cache`) and blueprints are registered so concurrent threads calling `ContextTask.get_app()` never observe a partially initialized Flask application.

#### Scenario: Concurrent cold-start never observes half-initialized app

- **WHEN** multiple threads call `ContextTask.get_app()` simultaneously across a `threading.Barrier` during cold start
- **THEN** exactly one fully initialized Flask app (with blueprints and extensions registered) is returned and any thread exception fails the test

### Requirement: Hardened Offline Installer Fallback and Temp Cleanup

`scripts/install.sh` root offline fallback SHALL enforce explicit directory/file modes (`0755`/`0644` public, `0750`/`0640` private, `0700`/`0600` keys + `*.pem`) and `[[ ! -L ]]` symlink guards, and `scripts/install.sh` SHALL remove `${FETCHED_MOUNT_PERMS}` via a `trap` on exit/error/signal.

#### Scenario: Fetched helper failure cleans up temporary file

- **WHEN** `scripts/install.sh` fetches `ensure_mount_perms.sh` to a temp file and execution fails or receives `SIGINT`/`SIGTERM`
- **THEN** the temporary file is removed before `install.sh` exits

#### Scenario: Root offline fallback preserves key and symlink security

- **WHEN** `scripts/install.sh` runs as root without network access and executes its minimal offline fallback
- **THEN** symlinks are skipped, `data/keys` and `data/federation_keys` receive `0700` with `0600` on `*.pem`, and public/private mounts receive `0755`/`0644` and `0750`/`0640`

### Requirement: Behavioral Test Coverage for v1.4.2 Hardening Paths

Automated tests SHALL behaviorally execute (not merely grep) `restore.sh` `--force` normalization and fallback `exports`/symlink handling, `install.sh` offline/root fallbacks, `clone.sh` missing-`setfacl` fallback warning, `GET /api/health` exemption beyond the default limit, and exact `/api/health` response keysets.

#### Scenario: Behavioral restore and health exemption verification

- **WHEN** the test suite runs against `scripts/restore.sh` and `GET /api/health`
- **THEN** `restore.sh` execution tests confirm `--force` normalization on `umask 077` files and fallback symlink/`exports` guards, and `/api/health` tests confirm exemption beyond the configured limit plus exact `{status, service, version, api_version}` response keys
