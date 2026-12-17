## Why

All planned `v1.4.0` feature streams (`C188` Social Discovery Hub, `C190` Family/Home Shared Household Collections, and `C189` Multi-Series Navigation & External Retrieval, building on `v133` review remediation) are implemented and green in CI. Post-implementation audits via `/dependabot-updater`, `/test-craftsman`, and `/tech-comm-expert` identified one critical open Dependabot alert (`#380` `vite`) plus `semver` audit advisories in `frontend/package-lock.json`, cross-tier test coverage gaps (`ManifestationDetailClient`/`ItemPageClient` series bar rendering & series media-bucket collision guard), and `v1.4.0` documentation/changelog/blueprint prose drift (including cataloged SVG update deltas for manual regeneration).

## What Changes

- **Dependabot & NPM Audit Remediation (`frontend/package.json`, `frontend/package-lock.json`):** Upgrade `vite` (`>= 8.3.7`) to fix Dependabot alert `#380` and patch `semver` (`>= 6.3.2` / `>= 7.8.6`) so `npm audit` returns `0` vulnerabilities without breaking Capacitor 7 or ESLint.
- **QA & Coverage Hardening (`tests/`, `frontend/__tests__/`):** Add backend regression tests for homonymous series media-bucket isolation, pagination validation, and SSRF failure handling, plus frontend unit tests verifying `SeriesNavigationBar` integration across `/manifestation/[id]` and `/item/[id]` and detach error states.
- **Documentation & Blueprint Synchronization (`docs/CHANGELOG.md`, `docs/ARCHITECTURE.md`, `docs/API.md`, `docs/SEMANTIC_WEB.md`, `docs/SECURITY.md`, `.context/notes/docs/docs-iqoqo-architecture-blueprints.md`):** Document all `v1.4.0` features, API routes, RDF schemas, security invariants, and textual blueprint updates while cataloging outdated architecture SVG diagrams for human regeneration (strictly without direct `.svg` edits).

## Capabilities

### New Capabilities

- `v140-post-impl-deps-qa-and-docs`: Post-implementation dependency vulnerability patching, cross-tier series test coverage hardening, and `v1.4.0` documentation/blueprint alignment.

### Modified Capabilities

<!-- None -->

## Impact

- Frontend manifests: `frontend/package.json`, `frontend/package-lock.json`
- Tests: `tests/test_series_navigation_and_enrichment.py`, `frontend/__tests__/components/work/series-cross-tier-navigation.test.tsx`
- Docs: `docs/CHANGELOG.md`, `docs/ARCHITECTURE.md`, `docs/API.md`, `docs/SEMANTIC_WEB.md`, `docs/SECURITY.md`, `.context/notes/docs/docs-iqoqo-architecture-blueprints.md`
