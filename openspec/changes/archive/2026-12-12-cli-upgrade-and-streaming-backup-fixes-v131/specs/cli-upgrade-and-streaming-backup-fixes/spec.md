# cli-upgrade-and-streaming-backup-fixes Specification

## Purpose

Ensure `iqoqo-cli` instance upgrades pin the canonical `APP_VERSION` image tag and target valid Docker Compose services while streaming PostgreSQL database backups directly to `0600`-protected files in constant memory (`C191`).

## ADDED Requirements

### Requirement: Canonical `APP_VERSION` Pinning and Valid Compose Migration Target During CLI Upgrades

When an operator upgrades an instance via `iqoqo upgrade`, the CLI MUST normalize version tags to match published GHCR image tags, persist `APP_VERSION` in the target `.env` file, and execute database migrations against an existing application Compose service.

#### Scenario: Upgrading with a `v`-prefixed release tag pins `APP_VERSION` and migrates via `web`

- **GIVEN** an initialized instance directory containing `.env` and `docker-compose.prebuilt.yml`
- **WHEN** an operator runs `iqoqo upgrade --dir <instance_dir> --project <project> --version v1.3.1` (passing production domain confirmation when `FLASK_ENV=production`)
- **THEN** the CLI MUST write `APP_VERSION=1.3.1` into `<instance_dir>/.env` (preserving `0600` permissions), pull images, bring services up, execute `flask db upgrade` on the `web` Compose service without referencing non-existent service names, and verify `/api/health`

#### Scenario: Symbolic channel tags remain intact during upgrade pinning

- **GIVEN** an initialized instance directory
- **WHEN** an operator runs `iqoqo upgrade --version preview` or `--version latest`
- **THEN** the CLI MUST write `APP_VERSION=preview` or `APP_VERSION=latest` verbatim without stripping leading letters

### Requirement: Constant-Memory Streaming PostgreSQL Backup with Strict `0600` Creation Permissions

`iqoqo backup` (and pre-upgrade automatic backups) MUST stream `pg_dump` output directly to disk with `0600` permissions from file creation without buffering the full SQL dump in Python memory, and MUST remove partial dump files if `pg_dump` fails.

#### Scenario: Successful database backup streams directly to a `0600` file

- **GIVEN** a running instance with a `db` Compose service
- **WHEN** `iqoqo backup --dir <instance_dir> --project <project>` executes
- **THEN** the CLI MUST create the target `.sql` file with `0600` permissions before streaming `pg_dump` stdout directly into the file descriptor without `capture_output` heap buffering

#### Scenario: Failed `pg_dump` cleans up partial backup artifact

- **GIVEN** `pg_dump` exits with a non-zero status code during `iqoqo backup` or pre-upgrade backup
- **WHEN** the CLI handles the failure
- **THEN** it MUST remove any incomplete output `.sql` file and surface the `pg_dump` stderr message with a non-zero exit status
