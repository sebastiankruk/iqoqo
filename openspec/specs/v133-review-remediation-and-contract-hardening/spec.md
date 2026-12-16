# v133-review-remediation-and-contract-hardening Specification

## Purpose

Enforces cross-layer access control, privacy visibility, SSRF and SPARQL sandbox isolation, FRBR four-tier data and search integrity, runtime Valkey/Celery/database resilience, Flask-to-Next.js API contract parity, and disaster-recovery/release safety across iqoqo ahead of `v1.4.0`.

## Requirements

### Requirement: Strict Per-Item Ownership, Visibility, and PII Protection

The API MUST enforce per-item ownership (`owner_id`) and four-tier visibility (`public`, `friends_only`, `shared`, `private`) across all authenticated, optional-auth, and public endpoints without leaking raw user email addresses or unlisted share tokens.

#### Scenario: Standard user cannot modify or inspect another user's private item

- **WHEN** an authenticated non-admin user requests an item update, visibility toggle, or status/audit log on an `Item` they neither own nor currently borrow
- **THEN** the API MUST reject the request with `403` or `404` regardless of general role permissions, and MUST NOT overwrite shared `Work` or `Manifestation` catalog records unless the caller holds curator/admin metadata-write authorization

#### Scenario: Admin FRBR tree and public endpoints withhold private items, emails, and share tokens

- **WHEN** a non-custodian requests `/api/admin/frbr/*` or an unauthenticated/friend caller queries `/api/items*`, `/api/public/*`, `/api/works*`, `/api/taxonomies*`, `/api/social/*`, `/api/sparql`, `/api/stats`, `/api/vision/extract/<task_id>`, or `/api/public/sitemap.xml`
- **THEN** custodian endpoints MUST require curator/admin authorization and omit raw `owner.email` values, non-owners MUST only see items whose `visibility` and direct (non-transitive) friendship or share scope permit access, Vision task polling MUST bind strictly to the authenticated caller's `user_id`, feedback screenshots MUST require authenticated ticket access, and `/api/public/sitemap.xml` MUST exclude capability `share_token` URLs and XML-escape all emitted locators

### Requirement: Fail-Closed Auth, CSRF, and Secret Key Hygiene

Authentication, registration, cookie-authenticated mutations, and at-rest credential encryption MUST fail closed when secrets or required verification parameters are missing.

#### Scenario: Registration, OAuth, logout, CSRF, and Fernet secret enforcement

- **WHEN** the application runs outside explicit test mode or processes local registration, OAuth callbacks, logout, or cookie-authenticated account verification/deletion requests
- **THEN** Fernet settings/TOTP encryption and OAuth state signing MUST refuse to fall back to hardcoded default secrets when `SECRET_KEY` is absent, local registration MUST honor instance registration policy with normalized emails and bounded password lengths, OAuth flows MUST require a stored state cookie, configured public origin, and verified provider email before linking, cookie-authenticated verification/deletion request routes MUST enforce CSRF tokens, and logout MUST handle malformed `Authorization` headers gracefully while clearing session cookies

### Requirement: Outbound SSRF Defense and Isolated SPARQL Execution

All outbound HTTP requests and SPARQL evaluations MUST prevent Server-Side Request Forgery (SSRF), secret exposure, and multithreaded process deadlocks.

#### Scenario: SPARQL SERVICE rejection and sandbox isolation

- **WHEN** a caller submits a SPARQL query containing a `SERVICE` clause or the `sparql-runner` service boots in production
- **THEN** query validation MUST reject remote `SERVICE` federation before execution, `sparql-runner` MUST operate without full `.env` database/cloud secrets or direct database/broker network routes, reject default shared secrets in production, avoid `fork` inside multithreaded workers, enforce child memory limits below container bounds, and prevent cross-worker replay of signed envelopes

#### Scenario: Uniform SSRF validation on external metadata, cover, vision, and federation requests

- **WHEN** the backend fetches external metadata, cover images, vision/SD endpoints, or ActivityPub actors/inboxes
- **THEN** the HTTP client MUST block private, loopback (unless explicitly enabled for test peers without substring domain bypass), link-local, unspecified, multicast, reserved, CGNAT, and IPv4-mapped IPv6 addresses with `trust_env=False`, close sessions cleanly, strip sensitive headers on cross-origin redirects, verify remote `inbox` origin alignment before signed `POST` delivery, redact query API keys from logged errors, and reject synchronous S2S inbox processing when the background broker is down

### Requirement: FRBR Four-Tier Integrity, Portable Constraints, and Bounded Queries

Database migrations, entity merges, duplicate detection, full-text search, and catalog/ETL queries MUST preserve FRBR four-tier purity, cross-dialect schema portability, atomic transactions, and bounded memory usage.

#### Scenario: Portable schema constraints, cascade-safe lifecycle deletes, and atomic merges

- **WHEN** migrations execute on PostgreSQL or SQLite, an account or dataset is deleted, or duplicate FRBR entities are scanned and merged
- **THEN** JSONB columns and PostgreSQL URL checks (`postgresql://` and `postgres://`) MUST compile cleanly across supported dialects, `SemanticLink` and `UserWorkIntent` uniqueness and stub/ETL status constraints MUST prevent duplicate rows, `RoadmapItem` references MUST NOT block account deletion or data resets, `FOR UPDATE` locks MUST refresh session state within a single atomic merge-and-candidate transaction, and duplicate blocking MUST match candidates across the entire catalog rather than only within 200-ID pages

#### Scenario: Promoted F3 Manifestation indexing and bounded SQL pagination

- **WHEN** manifestations are ingested, imported, re-indexed for FTS, exported as RDF, or queried for facets, graphs, or nightly ETL
- **THEN** physical attributes (`isbn13`, `publisher`, `format`, `format_type`, `publication_date`) MUST populate promoted `Manifestation` columns with `immutable_unaccent` FTS parity rather than leaking Work/physical fields into `Manifestation.meta`, Turtle streaming MUST emit `@prefix` declarations once, multi-worker watchdogs MUST coordinate via distributed locks without premature transaction commits, and list/export/facet/ETL paths MUST use SQL pagination and `GROUP BY`/`selectinload` without unbounded `.all()` loads or mid-request `db.session.remove()` calls

### Requirement: Graceful Runtime Degradation Across Valkey, Celery, Database, and API Boundaries

The backend MUST degrade gracefully during runtime Valkey or Celery broker outages, bound database/SSE resource usage, and uphold the JSON-only Flask API contract.

#### Scenario: Valkey or Celery outage after startup and JSON-only API errors

- **WHEN** Valkey or the Celery broker becomes unreachable after application boot, or an API route hits a validation, not-found, rate-limit, `FEDERATION_HEAD_MODE`, or unexpected error
- **THEN** rate limiting, caching, and distributed locks MUST fail safely within bounded socket timeouts without returning unhandled `500` errors or evicting broker queues under `allkeys-lru`, task dispatch endpoints MUST catch broker errors and return `503` (never fake `202` task IDs), Celery app initialization MUST be thread-safe with enforced execution deadlines, database pools and SSE streams MUST enforce connection/statement timeouts and concurrency caps, `FEDERATION_HEAD_MODE` guards and authenticated `actor_id` audit attribution MUST apply across all mutating endpoints, and Flask MUST return sanitized JSON error payloads aligned with the OpenAPI 3.1 specification

### Requirement: Aligned Flask-to-Next.js API Contracts, URL State, and Capacitor Mobile Parity

The Next.js web application and Capacitor mobile shell MUST unwrap Flask response envelopes accurately, preserve collection scope across URL state updates, and route authenticated/offline operations safely on both web and native runtimes.

#### Scenario: Envelope unwrapping, shared query caches, and collection scope URL stability

- **WHEN** the frontend loads `/api/system/status`, `/api/config` (including from `WishlistCard`), `/api/federation/lookup`, `/api/federation/follow`, user profiles, user collections, or updates filters/sorting on `/collection` while viewing `scope=friends` or `scope=global`
- **THEN** each client helper MUST unwrap enveloped (`{success, data}`) versus flat responses without throwing on `200 OK` or poisoning shared React Query keys (`["config"]`, `["collections"]`), `UserProfile` types MUST include `"friends_only"`, and `buildCollectionUrl` MUST preserve the active `scope` query parameter

#### Scenario: Secure web/native auth, deep links, exports, offline queue flushes, and error states

- **WHEN** a user authenticates via `/auth-exchange`, opens a deep link, logs out from `/profile`, exports their collection, browses paginated public shares on native mobile, flushes the manual offline queue, or encounters a failed profile/login/admin fetch
- **THEN** web auth exchange MUST establish the `httpOnly` session cookie without leaving tokens in `localStorage` or downgrading `Secure` via spoofed headers, deep-link routing MUST reject protocol-relative (`//`) and backslash redirects, native exports and profile logout MUST use authenticated Capacitor-aware clients and token cleanup, offline manual queue flushes MUST preserve items added mid-flush, and failed page queries MUST render explicit error states instead of infinite spinners

### Requirement: Safe Disaster Recovery, Release Version Parity, and Fail-Closed CI Gates

Operational scripts, backup/restore workflows, Nginx/Compose configs, release pipelines, and CI test suites MUST enforce production confirmation guards, least-privilege file/container permissions, version synchronization, and fail-closed live E2E assertions.

#### Scenario: Production guards, container-readable restore, and key protection

- **WHEN** destructive scripts or `restore.sh`, `cloud_backup*.sh`, `clone.sh`, `ensure-mount-perms`, or CLI `.env` writers execute
- **THEN** production runs (`FLASK_ENV=production`) MUST require interactive database-name confirmation without `--yes` bypass, `restore.sh` MUST validate archive paths, stop on SQL errors (`ON_ERROR_STOP=1`), and restore media/key directories readable by container UID `10001` without world-readable `a+rwX` permissions on `data/federation_keys` or `exports`, secret `.env` files MUST be created atomically with `0600` permissions, and backup scripts MUST avoid root `eval`, Docker `/etc/cron.d` host mounts, and spurious empty `rclone.conf` creation

#### Scenario: Release CLI/image version sync, Nginx route parity, and non-skipping CI E2E

- **WHEN** versions are bumped/validated, reference Nginx/Compose deployments run, or CI executes lint, PostgreSQL 18, and E2E workflows
- **THEN** `sync_version.py` and `validate_release.py` MUST synchronize `cli/pyproject.toml` and pass `APP_VERSION` into Docker image builds, `deploy/nginx.conf.example` and `deploy/nginx.conf` MUST route `/api/auth-exchange` and `/api/auth/logout` to Next.js while capping `/rum/` and `/v1/traces` body sizes, GitHub Actions workflows MUST prevent script injection and enforce least-privilege `permissions`, `cli/` and `deploy/*.sh` MUST be linted without runtime package-install side effects, `playwright.config.ts` MUST refuse ambient `DATABASE_URL`, and CI E2E/PostgreSQL jobs MUST fail closed rather than silently skipping unreachable federation or port-5002 backend services
