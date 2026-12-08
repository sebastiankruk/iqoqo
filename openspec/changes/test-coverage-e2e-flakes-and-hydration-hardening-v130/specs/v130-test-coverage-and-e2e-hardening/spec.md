# v130-test-coverage-and-e2e-hardening Specification

## Purpose

Harden quality assurance across all four testing tiers by eliminating React SSR hydration mismatches, repairing failing or flaky Playwright E2E suites, closing `v1.3.0` unit and backend edge-case coverage gaps, and adding isolated tests for remaining uncovered operational scripts.

## ADDED Requirements

### Requirement: SSR Hydration Parity on Navigation and Collection Views

Client-authenticated navigation controls on the mobile bottom bar and client-derived collection JSON-LD script injection MUST render identical initial DOM nodes on the server and on first client mount before post-mount effects run.

#### Scenario: Authenticated client mounts navigation bar without hydration mismatch

- **GIVEN** an SSR render where authentication profile data is only resolved on the client
- **WHEN** `Navbar` hydrates in the browser for a signed-in session
- **THEN** the mobile bottom bar auth link MUST defer profile-specific `/profile` switching until mounted so React produces zero SSR hydration mismatch warnings

#### Scenario: Collection page defers client-derived JSON-LD until mounted

- **GIVEN** a collector opening `/collection`
- **WHEN** React hydrates the initial page tree
- **THEN** the JSON-LD script tag MUST wait for mounted state so child node indices around the `aria-live="polite"` region match SSR HTML cleanly

### Requirement: Reliable Cross-Tier E2E Workflows and v1.3.0 End-to-End Verification

Existing Playwright E2E specs MUST execute deterministically across viewports and re-renders, and `v1.3.0` `C172` stale-task recovery and `C170` Expression-level SPARQL queries MUST have passing end-to-end verification.

#### Scenario: UX audit navbar inspection skips viewport-hidden controls

- **GIVEN** the sticky navigation bar containing viewport-responsive mobile and desktop actions
- **WHEN** `ux_audit.spec.ts` audits rendered navbar controls
- **THEN** it MUST only read visible controls and complete without timing out on viewport-hidden links or buttons

#### Scenario: Maps collection filter survives facet rehydration

- **GIVEN** a collector opening `/collection` to filter by `Includes Map`
- **WHEN** initial catalog and facet requests settle in Playwright
- **THEN** checking `Includes Map` MUST update the URL with `has_map=true` without throwing an element-detachment error

#### Scenario: Stale LOD recovery and Expression-scoped SPARQL execute end-to-end

- **GIVEN** an authenticated custodian inspecting `/admin/lod` or executing `POST /api/sparql` against the E2E backend
- **WHEN** a stale task recovery or `frbrer:embodimentOf` Expression property query runs
- **THEN** `/admin/lod` MUST surface `stale_expired` recovery and clear the stuck lock, and SPARQL MUST resolve `schema:inLanguage`/`sioc:topic` via the `Expression` tier

### Requirement: Complete Unit, Backend Edge-Case, and Operational Script Test Coverage

`v1.3.0` UI components, backend edge cases, and remaining uncovered Python/Bash operational scripts MUST have isolated automated tests running under `IQOQO_AI_MODE=1` without host mutation.

#### Scenario: Operational scripts verify flags and error handling under isolation

- **GIVEN** `scripts/validate_nginx_example.py`, `scripts/verify_ai_cover_bindings.py`, and `scripts/install.sh`
- **WHEN** their pytest and BATS suites run inside temporary/mocked test environments
- **THEN** all argument paths, dry-run/apply transitions, mismatch diagnostics, and non-zero failure exits MUST be verified without modifying host Docker, Nginx, or system directories
