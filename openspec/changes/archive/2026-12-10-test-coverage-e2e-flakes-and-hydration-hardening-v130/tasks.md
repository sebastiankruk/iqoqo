## 1. React SSR Hydration Parity (`frontend/`)

- [x] 1.1 Guard the mobile bottom-bar auth link in `frontend/components/dashboard/navbar.tsx` (lines 489–509) and `<JsonLdScript data={collectionJsonLd} />` in `frontend/app/collection/page.tsx` (lines 555–575, 837) behind `mounted` state; add Vitest SSR unmounted parity assertions in navbar and collection unit tests
- [x] 1.2 Replace `__dirname` with `import.meta.dirname` in `frontend/vitest.config.ts` and verify `npx vitest run` emits zero native configLoader deprecation warnings

## 2. Frontend Vitest Coverage Hardening (`frontend/__tests__/`)

- [x] 2.1 Create `frontend/__tests__/components/dashboard/compact-media-tile.test.tsx` covering `CompactMediaTile`, `formatDashboardCreatorCaption`, `resolveCompactMediaPresentation`, and `resolveSafeHttpCoverFallback` (including invalid/non-HTTP URLs)
- [x] 2.2 Expand `frontend/__tests__/components/admin/frbr/` so `work-editor.tsx` coverage reaches `>= 85%`, and add branch tests for `frbr-relation-graph.tsx`, `semantic-links.tsx` (duplicate/invalid/delete failure states), and `batch-control.tsx` (reset/cancel recovery handlers); verify with `IQOQO_AI_MODE=1 make test-stream-frontend`

## 3. Playwright E2E Stabilization & v1.3.0 Gaps (`frontend/__tests__/e2e/`)

- [x] 3.1 Fix `frontend/__tests__/e2e/ux_audit.spec.ts` (filter navbar controls by visibility) and `frontend/__tests__/e2e/maps_workflow.spec.ts` (wait for facet/item hydration before toggling `Includes Map`); verify both specs pass repeatedly under `IQOQO_AI_MODE=1 make test-e2e`
- [x] 3.2 Extend `frontend/__tests__/e2e/admin-lod.spec.ts` for `C172` `stale_expired` banner, `localStorage` cleanup, and `"Reset / Cancel"` recovery, and add a real-backend `C170` `frbrer:embodimentOf` SPARQL E2E scenario in `frontend/__tests__/e2e/sparql_explorer.spec.ts`; verify with `IQOQO_AI_MODE=1 make test-e2e`

## 4. Tier 1 Backend Edge Cases & Tier 4 Script Tests (`tests/`)

- [x] 4.1 Add backend edge-case pytest coverage for multi-batch `scripts/clean_frbr_meta_drift.py`, malformed heartbeat timestamps in `detect_and_expire_stale_lod_task`, `POST /api/semantic-links` (`FEDERATION_HEAD_MODE` + SSRF private IP across all 4 entity tiers), and `GraphService` depth-6 `ContainerAggregation` `FederationConsent` pruning + edge truncation
- [x] 4.2 Add `tests/test_validate_nginx_example.py`, `tests/test_verify_ai_cover_bindings_cli.py`, and `tests/bash/install_sh.bats` with stubbed/isolated environments; verify via `IQOQO_AI_MODE=1 make test-parallel` and `IQOQO_AI_MODE=1 make lint`
