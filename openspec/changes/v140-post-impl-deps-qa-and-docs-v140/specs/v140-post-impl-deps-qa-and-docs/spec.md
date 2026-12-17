# v140-post-impl-deps-qa-and-docs Specification

## Purpose

Resolve open post-implementation Dependabot and npm audit advisories (`#380` `vite >= 8.3.7` and `semver`), close backend/frontend QA coverage gaps across `v1.4.0` features, and synchronize `docs/` and architecture blueprint prose for release `1.4.0` without directly mutating tracked `.svg` assets.

## ADDED Requirements

### Requirement: Zero-Vulnerability Frontend Lockfile After `vite` and `semver` Patching

The `frontend/` workspace MUST update `vite` (`>= 8.3.7`) and `semver` (`>= 6.3.2` for v6 chains / `>= 7.8.6` for v7 chains) so `npm audit` reports `0` vulnerabilities while preserving full compatibility with `eslint`, `tsc --noEmit`, `vitest`, and `next build`.

#### Scenario: Running npm audit after lockfile refresh returns zero advisories

- **GIVEN** updated `frontend/package.json` and `frontend/package-lock.json`
- **WHEN** `cd frontend && npm audit` executes
- **THEN** `metadata.vulnerabilities.total` MUST be `0` (resolving `#380` `vite` critical and `semver` moderate)
- **AND** `eslint`, `tsc --noEmit`, and `vitest` MUST pass cleanly

### Requirement: Cross-Tier Series Verification & Release 1.4.0 Documentation Parity

Automated tests MUST verify `SeriesNavigationBar` integration across `ManifestationDetailClient` and `ItemPageClient` alongside backend homonymous series bucket isolation, and `docs/` plus `.context/notes/docs/docs-iqoqo-architecture-blueprints.md` MUST reflect all `v1.4.0` capabilities while leaving `.svg` files unmodified.

#### Scenario: Release validation, docs linting, and cross-tier series tests pass cleanly

- **GIVEN** updated test suites and `v1.4.0` documentation in `docs/`
- **WHEN** `make lint`, `make validate-nginx`, `make validate-release`, `make test-parallel`, and `make validate-openspec` run
- **THEN** every gate MUST pass with zero warnings/errors and `git status` MUST show zero edits to `*.svg` files
