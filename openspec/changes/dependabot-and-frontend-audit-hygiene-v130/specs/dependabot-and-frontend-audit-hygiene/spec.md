# dependabot-and-frontend-audit-hygiene Specification

## Purpose

Ensure frontend dependency manifests report zero known vulnerabilities under `npm audit`, align Vitest and its V8 coverage provider to matching package versions, and guarantee `.github/tools/get_alerts.sh` fetches all open Dependabot alerts without pagination truncation.

## ADDED Requirements

### Requirement: Zero-Vulnerability Frontend Lockfile on Capacitor 7

The frontend workspace (`frontend/package.json` and `frontend/package-lock.json`) MUST resolve patched releases of `glob` (`>= 14.0.2`) and `rimraf` (`>= 6.1.4`) within the Capacitor 7 toolchain so `npm audit` reports zero vulnerabilities.

#### Scenario: Frontend dependency audit reports zero vulnerabilities

- **GIVEN** the updated `frontend/package.json` and `frontend/package-lock.json`
- **WHEN** an operator runs `cd frontend && npm audit`
- **THEN** the audit MUST report `0` low, moderate, high, or critical vulnerabilities while retaining Capacitor 7 compatibility

### Requirement: Aligned Vitest Coverage Provider Version

The installed `vitest`, `@vitest/coverage-v8`, and `@vitest/browser` packages MUST resolve to the exact same version so running coverage diagnostics produces no mixed-version warning.

#### Scenario: Running Vitest with V8 coverage emits zero version mismatch warnings

- **GIVEN** synchronized Vitest dependencies in `frontend/package-lock.json`
- **WHEN** an operator or CI job executes `cd frontend && npx vitest run --coverage`
- **THEN** Vitest and `@vitest/coverage-v8` MUST share identical `major.minor.patch` versions and emit zero mixed-version mismatch warnings

### Requirement: Paginated Open-State Dependabot Alert Fetcher

`.github/tools/get_alerts.sh` MUST default to fetching only `open` Dependabot alerts with full pagination (`per_page=100` and `--paginate`), while optionally allowing `--all` to retrieve historical closed alerts.

#### Scenario: Historical closed alerts cannot hide open alerts

- **GIVEN** a repository with more than 30 closed Dependabot alerts and one or more older open alerts
- **WHEN** `.github/tools/get_alerts.sh` is executed without `--all`
- **THEN** it MUST invoke `gh api` with `state=open`, `per_page=100`, and `--paginate` and write all open alerts to `.alerts.json` without truncating after 30 alerts

#### Scenario: Optional full history retrieval via flag

- **GIVEN** an operator wants both open and closed alerts for an audit trail
- **WHEN** `.github/tools/get_alerts.sh --all` is executed
- **THEN** it MUST query `/repos/sebastiankruk/iqoqo/dependabot/alerts?per_page=100` with `--paginate` and write every page to `.alerts.json`
