## Why

Post-`v1.3.0` `/test-craftsman` audit across all four testing tiers surfaced pre-existing Playwright E2E failures/flakes (`ux_audit.spec.ts` deterministic navbar timeout, `maps_workflow.spec.ts` DOM detachment flake), React SSR hydration mismatch errors (`Navbar` mobile profile link and `/collection` `JsonLdScript`), missing E2E coverage for `C172` and `C170`, Vitest unit-test gaps (`CompactMediaTile`, `WorkEditor`, `FRBRRelationGraph`, `SemanticLinks`, `BatchControl`) plus `vitest.config.ts` deprecation warning, and three completely untested operational scripts (`scripts/validate_nginx_example.py`, `scripts/verify_ai_cover_bindings.py`, `scripts/install.sh`) (`C183` — target `v1.3.0`).

## What Changes

- Fix SSR/client hydration mismatches in `frontend/components/dashboard/navbar.tsx` (mobile bottom bar auth link guarded by `mounted`) and `frontend/app/collection/page.tsx` (`<JsonLdScript />` gated on `mounted`), adding Vitest unmounted SSR parity tests.
- Stabilize failing/flaky Playwright E2E specs (`frontend/__tests__/e2e/ux_audit.spec.ts`, `frontend/__tests__/e2e/maps_workflow.spec.ts`), extend `frontend/__tests__/e2e/admin-lod.spec.ts` for `C172` stale-task recovery, and add a real-backend `C170` `frbrer:embodimentOf` SPARQL E2E test.
- Close `v1.3.0` Vitest coverage gaps (`compact-media-tile.test.tsx`, `work-editor` `>= 85%`, `frbr-relation-graph`, `semantic-links`, `batch-control` reset/cancel handlers) and replace `__dirname` with `import.meta.dirname` in `frontend/vitest.config.ts`.
- Add comprehensive Tier 4 script tests (`tests/test_validate_nginx_example.py`, `tests/test_verify_ai_cover_bindings.py`, `tests/bash/install_sh.bats`) and Tier 1 backend edge-case tests for `v1.3.0` services/endpoints.

## Capabilities

### New Capabilities

- `v130-test-coverage-and-e2e-hardening`: Four-tier QA hardening covering React SSR hydration parity, Playwright E2E flake elimination, `v1.3.0` workflow coverage, Vitest unit completeness, and operational script test safety.

### Modified Capabilities

<!-- None -->

## Impact

- Frontend SSR fixes & config: `frontend/components/dashboard/navbar.tsx`, `frontend/app/collection/page.tsx`, `frontend/vitest.config.ts`
- Frontend Vitest suites: `frontend/__tests__/components/dashboard/compact-media-tile.test.tsx`, `frontend/__tests__/components/dashboard/navbar.test.tsx` (or equivalent), `frontend/__tests__/components/admin/frbr/`, `frontend/__tests__/components/admin/`, `frontend/__tests__/components/graph/`, `frontend/__tests__/components/manifestation/semantic-links.test.tsx`
- Playwright E2E specs: `frontend/__tests__/e2e/ux_audit.spec.ts`, `frontend/__tests__/e2e/maps_workflow.spec.ts`, `frontend/__tests__/e2e/admin-lod.spec.ts`, `frontend/__tests__/e2e/sparql_explorer.spec.ts`
- Backend & script tests: `tests/test_validate_nginx_example.py`, `tests/test_verify_ai_cover_bindings.py`, `tests/bash/install_sh.bats`, and existing `v1.3.0` backend test suites (`clean_frbr_meta_drift`, `admin_lod`, `lod_linking_api`, `graph_and_wishlist_services`)
