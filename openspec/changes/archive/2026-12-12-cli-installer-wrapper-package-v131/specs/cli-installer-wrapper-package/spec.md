# cli-installer-wrapper-package Specification

## Purpose

Provide a standalone, stdlib-only, multi-instance CLI wrapper package (`iqoqo`, `iqoqo-installer`, `iqopresync`) distributed as a Python wheel/sdist, single-file zipapp (`.pyz`), and checksum-verified `install_cli.sh` bootstrapper so operators can initialize, inspect, upgrade, and back up isolated iqoqo deployments without cloning the repository (`C186`).

## ADDED Requirements

### Requirement: Standalone Multi-Instance CLI Package with Zero External Runtime Dependencies

The CLI package MUST execute on host Python `>=3.11` using only the Python standard library, expose console entrypoints `iqoqo`, `iqoqo-installer`, and `iqopresync`, and isolate every operation by instance directory (`--dir` / `-C`) and explicit Compose project name (`--project`) so co-located production and preview stacks never collide.

#### Scenario: Initializing a fresh instance without a repository clone

- **GIVEN** an empty target directory on a fresh host with Docker, Compose, and Python 3 installed
- **WHEN** the operator runs `iqoqo init --dir /opt/iqoqo-prod --project iqoqo --domain library.example.com --mode standard --admin-email admin@example.com --non-interactive`
- **THEN** the CLI MUST stage `docker-compose.prebuilt.yml` and `.env.example` (if missing), generate unique 256-bit cryptographic secrets (`SECRET_KEY`, `JWT_SECRET_KEY`, `POSTGRES_PASSWORD`, `REDIS_PASSWORD`, `ADMIN_PASSWORD`), write `.env` with `0600` permissions, and never echo plaintext secrets to stdout

#### Scenario: Co-located production and preview instances stay strictly isolated

- **GIVEN** two directories `/opt/iqoqo` (`--project iqoqo`) and `/opt/pre.iqoqo` (`--project iqoqo-preview`) on the same host
- **WHEN** an operator executes `iqoqo status` or `iqoqo up` targeting one `--dir` and `--project`
- **THEN** the CLI MUST scope `.env` lookups and `docker compose` invocations exclusively to the targeted instance directory and project name without modifying sibling stacks

### Requirement: Full Lifecycle Wrapper with Production Confirmation Guards and AI Mode Support

The CLI MUST expose `init`/`install`, `presync`, `up`, `down`, `status`, `logs`, `upgrade`, and `backup` subcommands, enforce typed confirmation before destructive or production-mutating operations, support `IQOQO_AI_MODE=1` concise output, and keep `scripts/iqoqo_installer.py` backward-compatible.

#### Scenario: Production upgrade enforces confirmation guard and runs database migrations

- **GIVEN** an existing production instance whose `.env` defines `FLASK_ENV=production`
- **WHEN** an operator invokes `iqoqo upgrade --dir /opt/iqoqo --version v1.3.1` interactively without matching the configured hostname at the confirmation prompt (or non-interactively without `--confirm-domain <domain>`)
- **THEN** the CLI MUST abort with a non-zero exit code without pulling images or restarting containers
- **AND WHEN** confirmed with the exact hostname
- **THEN** the CLI MUST create a pre-upgrade database backup, pull the pinned GHCR images, restart services, run database migrations (`flask db upgrade`), and verify `/api/health`

#### Scenario: `iqopresync` checks `.env`, Docker, and endpoints concisely under `IQOQO_AI_MODE=1`

- **GIVEN** a configured instance directory with `.env`
- **WHEN** `IQOQO_AI_MODE=1 iqopresync --dir /opt/pre.iqoqo` or `iqoqo presync` executes
- **THEN** the command MUST validate `.env` permissions (`0600` warning if permissive) and secret entropy, probe Docker availability and `/api/health`, `/api/system/status`, `/.well-known/nodeinfo`, and `/.well-known/webfinger`, and emit concise status lines without decorative banners

### Requirement: Reproducible Release Artifacts and Checksum-Verified Bootstrap Installer

The repository build tooling and GitHub Release workflow MUST build wheel, source tarball, executable `.pyz` zipapp, and `SHA256SUMS.txt` artifacts, and `scripts/install_cli.sh` MUST verify artifact SHA-256 digests before installing.

#### Scenario: Bootstrap script rejects tampered or mismatched checksums

- **GIVEN** `scripts/install_cli.sh` downloading a `.pyz` release artifact alongside `SHA256SUMS.txt`
- **WHEN** the downloaded artifact digest does not match `SHA256SUMS.txt`
- **THEN** `scripts/install_cli.sh` MUST abort with a non-zero exit status and MUST NOT install an unverified binary into `--prefix`
