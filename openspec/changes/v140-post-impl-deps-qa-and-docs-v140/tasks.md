## 1. Dependabot & Security Audit Remediation

- [x] 1.1 Patch `vite` (`>= 8.3.7`) and resolve `semver` (`GHSA-rfgr-cjwv-66j6`) in `frontend/package.json` & `frontend/package-lock.json`, verifying `cd frontend && npm audit` reports `0` vulnerabilities and `eslint` + `tsc --noEmit` + `vitest` pass

## 2. QA & Cross-Tier Test Hardening

- [x] 2.1 Add backend tests in `tests/test_series_navigation_and_enrichment.py` covering homonymous series media-bucket collision guard, `/series-entries` invalid pagination `400` & missing series `404`, and graceful SSRF error fallback
- [x] 2.2 Add `frontend/__tests__/components/work/series-cross-tier-navigation.test.tsx` verifying `SeriesNavigationBar` renders inside `ManifestationDetailClient` & `ItemPageClient` and handles detach errors cleanly

## 3. Documentation, Blueprint Sync & Release Verification

- [x] 3.1 Update `docs/CHANGELOG.md` (`## [1.4.0]`), `docs/ARCHITECTURE.md`, `docs/API.md`, `docs/SEMANTIC_WEB.md`, `docs/SECURITY.md`, and `.context/notes/docs/docs-iqoqo-architecture-blueprints.md` for `v133` hardening, `C188`, `C190`, `C189`, and SVG deltas without editing any `.svg` file
- [x] 3.2 Run `make validate-nginx`, `make validate-release`, `make secret-scan`, `make lint`, `make test-parallel`, and `make validate-openspec`, commit & push, and confirm green GitHub Actions CI before archiving
