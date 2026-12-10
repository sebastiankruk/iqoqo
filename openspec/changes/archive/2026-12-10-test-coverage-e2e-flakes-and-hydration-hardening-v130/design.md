## Context

See `proposal.md` for all findings across the four invariant testing tiers (`pytest`, `Vitest`, `Playwright`, `bats` + operational script pytest) from the post-`v1.3.0` QA audit.

## Goals / Non-Goals

**Goals:**

- Achieve zero React SSR hydration mismatch console errors across `Navbar` and `/collection`.
- Make `ux_audit.spec.ts` and `maps_workflow.spec.ts` reliably pass across desktop and mobile viewports while adding E2E safety nets for `C172` and `C170`.
- Bring `v1.3.0` frontend component test coverage (notably `compact-media-tile.tsx` and `work-editor.tsx`) up to project quality bars and ensure zero untested Python/Bash files in `scripts/`.

**Non-Goals:**

- Refactoring unrelated application features or changing authentication storage mechanisms.
- Running live `docker`, `nginx`, or destructive host installers during automated test runs (all script tests MUST isolate via mocks/stubs/tempdirs).

## Decisions

1. **Client-Mounted Guard for CSR Auth/Profile UI (`navbar.tsx`, `collection/page.tsx`):**
   - Desktop nav in `navbar.tsx` (lines 233, 271) already gates `profile` links behind `mounted && profile`; mobile bottom bar (lines 489–509) omitted `mounted`, causing server-rendered `/login` HTML to diverge from client-hydrated `/profile` HTML when authenticated cache/session exists immediately.
   - Similarly, `/collection` renders `<JsonLdScript data={collectionJsonLd} />` right before the `<div aria-live="polite">` node only when `profile` is truthy. Deferring `collectionJsonLd` rendering until `mounted === true` guarantees identical SSR and initial client DOM structure (and SEO public shares already use dedicated SSR routes).
2. **Playwright Selector Visibility & Hydration Waiting (`ux_audit.spec.ts`, `maps_workflow.spec.ts`):**
   - In `ux_audit.spec.ts`, filter `nav button, nav a` to visible controls (`:visible` / `await btn.isVisible()`) before reading `innerText()`, avoiding 30s timeouts on hidden mobile/desktop responsive controls.
   - In `maps_workflow.spec.ts`, await `/api/stats/facets` and `/api/items` settling after `page.goto("/collection")` and re-acquire the checkbox locator inside Playwright's retrying assertion loop before `.check()`, eliminating React re-render element detachment.
3. **Real-Backend SPARQL Check for `C170` alongside Route-Tested Admin LOD Recovery:**
   - Keep `admin-lod.spec.ts` UI state recovery assertions deterministic (including seeded `stale_expired` metadata + `"Reset / Cancel"` recovery), while adding a real-backend `POST /api/sparql` Playwright test (authenticated via seeded E2E account) exercising `frbrer:embodimentOf` for Expression-scoped `schema:inLanguage` and `sioc:topic`.
4. **Tier 4 Isolated Script Harnesses:**
   - Stub `subprocess.run` / `shutil.which` in `tests/test_validate_nginx_example.py`, use in-memory/test SQLAlchemy `Manifestation`/`Item`/`EntityAuditLog` fixtures in `tests/test_verify_ai_cover_bindings.py`, and use `PATH`-injected `curl`/`docker`/`sha256sum` stubs inside temporary directories for `tests/bash/install_sh.bats`.

## Risks / Trade-offs

- **Risk:** Gating `<JsonLdScript />` behind `mounted` in `app/collection/page.tsx` skips `<script type="application/ld+json">` during unauthenticated client-route SSR. → **Mitigation:** `/collection` already depends on authenticated client `profile` state (unauthenticated SSR has `profile === undefined` anyway), whereas public crawler routes (`/share/*`, `/work/*`, `/api/public/*`) generate server-side JSON-LD directly.
- **Risk:** Adding stricter unit/script tests exposes latent bugs in `validate_nginx_example.py`, `verify_ai_cover_bindings.py`, or `install.sh`. → **Mitigation:** Fix any genuine argument-parsing or exit-code defects uncovered while keeping script contracts backward-compatible.
