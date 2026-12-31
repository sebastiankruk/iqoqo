# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.4.5] - 2026-12-31

### Security

- **Dependabot npm alert remediations (5 medium alerts resolved)**:
  - Bumped `minimatch` override (`>=11.0.8` → `>=11.0.25`, resolved `11.0.31`, alerts `#389` & `#390`) in both root `package.json` and `frontend/package.json`.
  - Bumped `glob` override (`>=14.0.2` → `>=14.0.9`, resolved `15.0.20`, alerts `#391` & `#392`) and `tar` override (`>=8.0.2` → `>=8.1.9`, resolved `8.2.3`, alert `#388`) in `frontend/package.json`.
- **SQL `LIKE` wildcard escaping & F3 field hygiene (`app/api/items.py`, `app/core/ingest.py`)**: Escaped `\`, `%`, and `_` in LEGO `set_number` prefix matching (`escape="\\"`) so wildcard input cannot match unrelated sets, and stripped `ISBN`/`isbn` from `lego_meta` in manual LEGO entry.

### Fixed

- **LEGO status `CHECK` constraint parity (`migrations/versions/v1_4_5_lego_status_checks.py`, `tests/test_status_constraint_parity.py`)**:
  - Updated `inventory.items.ck_items_status`, `inventory.user_work_intents.ck_user_work_intents_status`, and `inventory.user_item_reading_states.ck_user_item_reading_states_status` to match canonical `ITEM_STATUSES` and `WORK_INTENT_STATUSES` (including `want_to_build`, `building`, and `built`), normalizing legacy reading-state values before tightening.
  - Added Alembic-head schema parity tests enforcing single linear head, `<= 32` character revision IDs, frozen-tuple parity with `app.db.core`, and live constraint acceptance/rejection checks across all canonical statuses.
- **Scanner LEGO classification & set number handling (`frontend/components/scanner/success-card.tsx`, `frontend/components/scanner/disambiguation-sheet.tsx`, `frontend/components/scanner/manual-entry-form.tsx`, `frontend/app/scan/page.tsx`)**:
  - Mapped all LEGO, magazine, audiobook, and puzzle formats via `MEDIA_REGISTRY` with accurate badges, icons, and `<select>` options instead of falling back to `"Book / Text"`.
  - Recognized 3–7 digit LEGO set numbers (`^\d{3,7}(?:-\d{1,2})?$`) in `SuccessCard` so Rebrickable sets (e.g., `21065-1`) display and submit accurately instead of sending `format: "book"` / `barcode: ""`.
  - Passed `?format=<selected_format>` during `ManualEntryForm` inline lookup and preserved specific LEGO sub-formats (e.g., `technic_set`) through `ScanPage::handleManualSubmit()`.
- **Manual LEGO persistence, Discogs guard & scan transaction atomicity (`app/api/items.py`, `app/api/scanner.py`, `app/core/ingest.py`)**:
  - Updated `add_item_manual()` for `category == "lego"` to store `set_number` in `barcode` and `meta["set_number"]` (not `isbn13`), populate `format`/`format_type` (default `standard_set`), and deduplicate against existing LEGO manifestations including hyphenated variants.
  - Guarded the numeric Discogs Release ID shortcut in `scan_barcode()` against preempting `payload.meta` or LEGO format hints, and queried LEGO candidates for unset-hint `"lego"` lookups.
  - Added `commit: bool = True` to `IngestService.ingest_from_meta()` and deferred commits/cover processing in `POST /api/scan` until `Item`/`UserWorkIntent` persistence succeeds so failed scans roll back cleanly without orphaned catalog records.
  - Added backend `pytest` (`tests/test_lego_allegro.py`) and frontend `Vitest` regression tests (`success-card.test.tsx`, `manual-entry-form.test.tsx`, `disambiguation-sheet.test.tsx`).

### Changed

- **Version & architecture diagram sync**: Bumped package versions to `1.4.5` (`package.json`, `frontend/package.json`, `pyproject.toml`, `cli/pyproject.toml`, `cli/iqoqo_cli/__init__.py`) and refreshed architecture SVG version footers.

## [1.4.4] - 2026-12-25

### Security

- **`GET /api/health?check_drift=1` hardening (`app/api/system.py`, `app/core/telemetry.py`)**: Scoped Flask-Limiter exemption to plain liveness probes only via `exempt_when`, keeping `?check_drift=1` (and truthy aliases `true`/`yes`) rate-limited (`30 per minute`), resolved `DEPLOY_TOKEN` from `current_app.config` with `os.environ` fallback, guarded non-string/non-UTF-8 tokens with HTTP `401` instead of HTTP `500`, and redacted `HTTP_X_DEPLOY_TOKEN` in OTel `request_hook`.
- **`scripts/restore.sh` archive extraction & DR fail-closed hardening**: Enforced strict relative path prefix allowlists (`app/static/`, `exports/`, `data/`), rejected device nodes/FIFOs (`b*`/`c*`/`p*`), added `--no-same-owner --no-same-permissions`, checked parent paths for symlinks before extraction, recursed `data/` (protecting `*.pem` at `0600`) in fallback mode, exited `130`/`143` on `INT`/`TERM` traps, and failed closed on non-root Linux hosts lacking `setfacl` or `scripts/ensure_mount_perms.sh`.
- **Fail-closed key directory ACLs (`scripts/ensure_mount_perms.sh`, `scripts/pre_deploy_mounts.py`)**: Refused sticky `1777` fallback on `data/keys` and `data/federation_keys` when `setfacl` is unavailable or fails on non-root Linux, switched `app/static/uploads` traversal fallback to execute-only `0o751`, stripped pre-existing `group::` ACL bits before raising mask on key files, and hardened `*.pem` handling with `O_NOFOLLOW` + `fstat` + `fchmod`/`fchown`.
- **`scripts/install.sh` ref validation & trap hygiene**: Validated `BRANCH_OR_TAG` against `^[A-Za-z0-9._/-]+$` (rejecting `..`, leading/trailing `/`, `//`), added `$# -ge 2` option guards, assigned `FETCHED_MOUNT_PERMS` immediately after `mktemp`, used `chown -RP`/`-P`, and included `ENV_FILE=.env.prod --env-file .env.prod` in the next-step compose command.

### Changed

- **Late Celery initialization (`app/__init__.py`)**: Moved `init_celery(app)` to the end of `create_app()` after `limiter`, `cache`, blueprint, telemetry, and error-handler registration so concurrent cold-start callers of `ContextTask.get_app()` never observe a partially initialized Flask app.
- **Backup coverage (`scripts/cloud_backup.sh`)**: Added `app/static/feedback_screenshots` to `ASSET_PATHS` to align backups with live screenshot storage.
- **Installer & script hardening (`scripts/install.sh`, `scripts/ensure_mount_perms.sh`, `scripts/pre_deploy_mounts.py`, `scripts/restore.sh`)**:
  - Updated `scripts/install.sh` root offline fallback to restore explicit `0755`/`0644` (public), `0750`/`0640` (private + `data/` skipping nested keys while keeping `*.pem` at `0600`), and `0700`/`0600` (`data/keys`, `data/federation_keys`) modes with symlink guards and `EXIT`/`INT`/`TERM` `trap` cleanup for `${FETCHED_MOUNT_PERMS}`.
  - Updated `scripts/ensure_mount_perms.sh` to support `--`, document `--no-skip`, reject unknown flags and extra positional arguments, and single-quote paths in `sudo chown -R` remediation hints.
- **Ontology & documentation alignment (`docs/BACKUPS.md`, `docs/INSTALL.md`, `docs/DEPLOYMENT.md`, `README.md`, `docs/ontology/`, `scripts/generate_taxonomy.py`)**: Documented `ensure_mount_perms.sh --force` invocation during `restore.sh`, `scripts/install.sh` matching-ref fetch, `ProxyFix` rate-limit caveat, and `app/static/feedback_screenshots/` backups; updated stale `1.3.1`/`1.2.0`/`1.4.3` CLI/deploy strings; fixed dangling `:MediaCategoryBook` / `:MediaCategoryMagazine` IRIs in `taxonomy.ttl` (and generator) to `:MediaCategoryText`; and added `owl:versionInfo "1.4.4"` to `iqoqo.ttl`.

### Fixed

- **Behavioral test depth (`tests/`)**: Hardened `tests/test_celery_app_lock_deadlock.py` (barrier, `ThreadPoolExecutor`, `ContextTask.__call__` cold start, `SoftTimeLimitExceeded` OTel span check, `1005` `/api/health` requests, exact keyset, valid/non-ASCII/missing/surrogate `DEPLOY_TOKEN`, exact `30/min` boundary), replaced grep-only restore checks in `tests/bash/cloud_backup.bats`, expanded `tests/bash/install_sh.bats`, `tests/bash/clone.bats`, `tests/bash/scripts_syntax.bats`, `tests/bash/ensure_mount_perms.bats`, `tests/bash/iqoqo_status.bats`, and `tests/test_pre_deploy_mounts.py` (fail-closed key dirs, `O_NOFOLLOW`, `0o751` fallback, literal single-quote quoting, no global `Path.stat` patch).

## [1.4.3] - 2026-12-23

### Fixed

- **Safe Staged Database Cloning (`scripts/clone.sh`)**:
  - Staged `pg_dump` into a `0600` temporary file (with `trap` cleanup) and verified exit `0` + non-empty dump **before** terminating connections or executing `DROP DATABASE` / `CREATE DATABASE` on the destination database, preventing data loss when the source PostgreSQL rejects connections (e.g., `sorry, too many clients already`).
  - Restores from the staged dump using `psql -v ON_ERROR_STOP=1` and prints an actionable hint when `too many clients` is detected; added 2 TDD regression tests in `tests/bash/clone.bats`.
- **Dependabot Security Updates (5 open npm alerts resolved)**:
  - Upgraded `axios` (`1.20.0` → `1.23.0`, alert `#384`, high) in `frontend/package.json`.
  - Added `es-toolkit` override (`^1.53.1` → `1.54.0`, alert `#382`, high) in `frontend/package.json`.
  - Bumped `postcss-selector-parser` override (`^7.1.8` / `>=7.1.8` → `7.2.1`, alerts `#385` & `#387`, medium) in both root `package.json` and `frontend/package.json`.
  - Bumped `hono` override (`^4.13.26` → `4.13.28`, alert `#386`, low) in `frontend/package.json`.
  - Updated CLI release download URLs (`1.4.2` → `1.4.3`) in `README.md`, `docs/INSTALL.md`, and `docs/DEPLOYMENT.md`.

## [1.4.2] - 2026-12-22

### Fixed

- **Celery worker deadlock & health probe 429s (`fix-celery-app-lock-deadlock`)**:
  - Made `ContextTask._app_lock` reentrant (`threading.RLock`) so a fresh Celery worker can run `get_app() -> create_app() -> init_celery()` without self-deadlocking (previously hung until the 540s soft time limit, leaving cover/FTS/taxonomy/token tasks unexecuted).
  - Exempted `GET /api/health` from Flask-Limiter so container/orchestrator probes never receive HTTP 429; the expensive `?check_drift=1` path remains protected by `X-Deploy-Token`.
  - Added `tests/test_celery_app_lock_deadlock.py` regression coverage for cold-start/concurrent `get_app()` and health-probe exemption, and moved `tests/test_rate_limiting.py` onto a default-limited probe route.
- **Mount ACL Follow-Up Hardening & Installer Deduplication (`mount-acl-followup-hardening-v142`)**:
  - Switched `getfacl -c` to `getfacl -nc` in `scripts/ensure_mount_perms.sh` for reliable numeric UID matching on real Linux hosts, added `--force` / `--no-skip` to bypass fast-skip during restores, and set `HAD_ERROR=1` when required directories are missing under root.
  - Updated `scripts/restore.sh` to invoke `scripts/ensure_mount_perms.sh --force`, added `exports` and `[ ! -L ]` symlink guards to its fallback branch, documented `feedback_screenshots` in the header comment, and clarified ACL-mask log wording (`0700`/`0600` base, `other::---`).
  - Deduplicated `ensure_mount_perms_standalone` (~310 lines) in `scripts/install.sh` by fetching `scripts/ensure_mount_perms.sh` from the matching release/branch ref with `bash -n` validation and a minimal offline fallback.
  - Updated `scripts/pre_deploy_mounts.py` to enforce strict-`umask` (`0027`/`0077`) traversal permissions on `app/static` and `app/static/uploads`, skip symlinked `*.pem` files before `chmod`/`setfacl`, and shell-quote paths via `shlex.quote()` in `sudo chown -R` hints.
  - Added the missing-`setfacl` Linux warning to `scripts/clone.sh`'s fallback branch, decoupled container mount writability and `setfacl` checks in `scripts/iqoqo-status.sh` from `[[ -d "$covers_dir" ]]`, expanded test coverage across `tests/bash/ensure_mount_perms.bats`, `tests/bash/install_sh.bats`, `tests/bash/cloud_backup.bats`, `tests/bash/iqoqo_status.bats`, and `tests/test_pre_deploy_mounts.py`, updated CLI download URLs to `1.4.2` (`README.md`, `docs/INSTALL.md`, `docs/DEPLOYMENT.md`), and refreshed architecture diagram `12-deployment-contract-backup-dr.svg`.

## [1.4.1] - 2026-12-18

### Fixed

- **Non-Root Host Bind-Mount POSIX ACL Hardening (`nonroot-mount-acl-hardening-v141`)**:
  - Added shared `scripts/ensure_mount_perms.sh` helper (wired into `Makefile` `ensure-mount-perms` / `preview-up`, `scripts/clone.sh`, and `scripts/restore.sh`) supporting root `chown -R 10001:10001`, non-root Linux POSIX ACLs (`setfacl` with `u:10001:rwx`, default ACLs for host user and UID `10001`, and `m::rwx` after base `chmod`), safe skip on already-`10001`-owned production directories, explicit `sudo chown -R` remediation on third-party-owned directories, and sticky `1777` fallback when `setfacl` is unavailable.
  - Added `app/static/feedback_screenshots` (and `app/static/uploads/raw_covers` in status checks) across `scripts/ensure_mount_perms.sh`, `deploy/docker-entrypoint.sh`, `scripts/pre_deploy_mounts.py`, and `scripts/iqoqo-status.sh`; replaced legacy `chmod -R a+rwX` guidance in `docs/OPERATIONS.md`, `docs/INSTALL.md`, and `docs/DEPLOYMENT.md` with `acl` (`setfacl`), `make ensure-mount-perms`, and `sudo chown -R` remediation (and fixed the archived `UPGRADE_0.8.0.md` link in `docs/CHANGELOG.md`).
  - Hardened `scripts/install.sh` (removed `chmod -R a+rwX` and `chmod 1777 data/keys`) to delegate to `scripts/ensure_mount_perms.sh` when present, with a standalone `curl | bash` fallback covering `app/static/feedback_screenshots`, `data/keys`, and `data/federation_keys` via root `chown 10001:10001` or non-root `setfacl` (with Linux `acl` install hint and sticky `1777` fallback).
  - Added `tests/bash/ensure_mount_perms.bats` and expanded `tests/bash/install_sh.bats`, `tests/bash/cloud_backup.bats`, and `tests/test_pre_deploy_mounts.py` (using real runner UIDs instead of hardcoded `1000`, covering symlink skips, `setfacl` runtime failure fallbacks, nested `data/keys`/`data/federation_keys` protection, third-party/`10001`/root branches, and `restore.sh` delegation/fallback), plus `docs/INSTALL.md` markdownlint fixes.

## [1.4.0] - 2026-12-18

### Added

- **Social Discovery & People Hub (`C188`)**:
  - Added `GET /api/profile/friends/search` (SQL `LIMIT`/`OFFSET` paginated, excludes private profiles and emails, supports federated `@user@domain` SSRF-safe WebFinger discovery) and `GET /api/public/directory/collectors`.
  - Added `/friends` People & Collections Hub with inline friendship actions (`Add Friend`, `Accept`, `Remove`, `Browse Collection`), contextual friendship buttons on `/u/<username>`, and `friend_username` / `friend_id` collection filtering.
- **Family / Home Shared Household Collections & Per-Member Reading (`C190`)**:
  - Added `auth.households`, `auth.household_members`, `auth.household_invites` (SHA-256 `256-bit` tokens, non-mutating `GET` invite preview, atomic `POST .../accept`), `Item.household_id`, and `inventory.user_item_reading_states` via Alembic migration `v1_4_0_households_and_reading`.
  - Added `/household` & `/household/join/[token]` routes (with `Referrer-Policy: no-referrer` headers and Capacitor dynamic prefix routing), `scope=household` across `/api/items`, `/api/stats`, `/api/stats/facets`, `SearchService`, `PATCH /api/items/bulk/household`, non-owner collaborative shelf location updates (`EntityAuditLog` provenance, owner-only delete/visibility guard), household duplicate alerts during `/scan`, and isolated per-member `PersonalReadingCard` (`/api/items/<id>/my-reading*`) rolled up in single-query SQL (`compute_work_reading_rollup()`).
- **Multi-Series Decimal Ordering, Series Shelf & External Retrieval (`C189`)**:
  - Extended `catalog.work_series_memberships` with decimal `sequence_order` (`Numeric(10,3)`), `volume_label`, `source`, `external_series_id`, and composite index `(series_work_id, sequence_order, work_id)` via Alembic migration `v1_4_0_series_decimal_order`.
  - Added `app/core/series_service.py` computing dynamic per-series SQL window `previous_work` / `next_work` neighbors (with `WorkRelation(sequel_to)` fallback), paginated `GET /api/works/<series_id>/series-entries`, curator `PATCH /api/works/<series_id>/series-entries/reorder`, and `POST /api/works/<id>/series/fetch`.
  - Updated RDF/JSON-LD serialization to emit `schema:CreativeWorkSeries` and scoped `schema:ListItem` nodes (`<series_uri>#entry-<work_id>`) alongside OWL/SHACL sync (`docs/ontology/iqoqo.ttl`, `docs/ontology/iqoqo-shapes.ttl`), graph edge labels, `<SeriesNavigationBar />` across `/work/[id]`, `/manifestation/[id]`, `/item/[id]`, and `<SeriesShelfSection />` on series container pages.
  - Added `app/core/series_enrichment_service.py` (`Wikidata P179/P1545/P155/P156`, `TMDB belongs_to_collection`, `OpenLibrary`/`Biblioteka Narodowa MARC 490/830` extractors) staging snapshots in C160 Metadata Lake, preserving `source="manual"` links, and registering the time-boxed `"series"` Nightly ETL plugin (`C176`).
- **Bulk & Per-Item Household Assignment (`C190` UX Completion)**:
  - Added **Set household** menu inside `BulkItemVisibilityToolbar` (`PATCH /api/items/bulk/household`) with responsive mobile flex-wrap layout and ownership-guarded selection checkboxes across both `personal` and `household` `/collection` scopes, single-household filtering (`/collection?scope=household&household_id=<id>`), confirmation dialogs for destructive household actions, and owner-only **Household Library** selection on `PUT/PATCH /api/items/<id>` / `EditItemDialog`.

### Changed

- **Privacy-by-Default Visibility (`v1_4_0_friends_only_defaults`)**: Switched default `User.visibility` and `User.default_item_visibility` from `public` / `private` to `friends_only` (backfilling unmodified accounts cleanly via Alembic `v1_4_0_friends_only_defaults`) so newly registered users and scanned items share safely with accepted friends without leaking emails in discovery or pending requests.
- **Navigation & Social Consolidation**: Removed the redundant `FriendsCard` from `/profile` (consolidating all friend discovery, requests, and collections into `/friends`) and routed friend/follow notifications directly to `/friends?tab=requests` and `/friends?tab=friends`, adding `user_id` friend requests and direct exact-handle invites on `/friends`.
- **Dependency & Supply Chain Security**: Upgraded `vite` (`8.3.5 -> 8.4.4`, fixing Dependabot `#380`) and `semver` (`6.3.1 -> 6.3.2`, `7.8.5 -> 7.8.6`) in `frontend/package.json` / `frontend/package-lock.json` (`0` npm audit vulnerabilities), and pruned 10 unused frontend dependencies alongside dead-code cleanup.
- **Infrastructure & Ops Alignment**: Configured Valkey `volatile-lru` with 2s socket timeouts, Celery `forkserver` worker pool, stripped `.env` mounts from `sparql-runner` and `frontend` in `docker-compose.yml`, stripped extras from `deploy/Dockerfile.sparql` pip constraints, bind-mounted `app/static/feedback_screenshots`, preserved the federation overlay across `preview-reconcile`, aligned `deploy/nginx.conf.example`, and made CI E2E & PostgreSQL-18 gates fail closed with least-privilege workflow permissions.

### Fixed

- **v1.4.0 Release Review & Operational Hardening (`v140`)**:
  - Fixed `upsert_my_reading_status()` to seed legacy owner `item.meta["reading_sessions"]`, allowed `friends_only`/private owned copies on Series Shelf (`series_service.py`), removed email fallbacks in `list_friends()`/`build_household_scan_matches()`, excluded inactive/shadow accounts from discovery, enforced `is_friend_of()` on `"shared"` ActivityPub loan offers, batched `list_user_households()` SQL queries, isolated personal wishlist intents from household/friends facets, sanitized remote outbox link schemes to `http(s)://`, fixed multi-step Series Shelf Move Up/Down sorting, and enforced Nginx-readable `0755`/`0644` cover/gallery permissions across `restore.sh`, `clone.sh`, and `fix_alembic.py` (`iqopretest.sh`).
- **v1.3.3 Review Remediation & Contract Hardening (`v133`)**:
  - Centralized `can_read_item()` / `can_mutate_item()` in `app/core/item_access.py`, rejected `SPARQL SERVICE` clauses at AST validation time, added Flask-Limiter fail-open in-memory fallback + thread-safe `ContextTask.get_app()` + `KombuError -> 503`, fixed `v0_7_17_baseline.py` JSONB SQLite compatibility, deduplicated unique constraint pairs in `v1_3_4_review_hardening`, fixed UID `10001` restore permissions + removed `a+rwX` hazards on `restore.sh`, and enforced `FLASK_ENV=production` typed DB confirmation on destructive scripts.
  - Aligned frontend/backend contracts in `getSystemStatus()`, `useAppConfig()`, `frontend/lib/api/federation.ts`, `buildCollectionUrl()`, `UserProfile`, `queryKeys.collections`, Next.js auth-exchange/deep-link flows, and Capacitor mobile routing.

## [1.3.3] - 2026-12-15

### Changed

- **Mobile Sideload CI**: Gated `build-android` in `.github/workflows/mobile-build.yml` to `workflow_dispatch` (manual-only) with Gradle caching to avoid transient Maven Central `429` rate-limit failures on `release/1.*` pushes.

### Fixed

- **OpenSpec Strict Validation**: Expanded `## Purpose` sections in 6 legacy specs (`backend-test-coverage`, `database-upgrade`, `dynamic-frbr-manifestation-formats`, `e2e-test-coverage`, `frontend-test-coverage`, `script-test-coverage`) so `openspec validate --all --strict` passes 299/299.

## [1.3.2] - 2026-12-14

### Added

- **Pluggable Time-Boxed Nightly ETL & Offline Barcode Stub Queue (`C176`)**:
  - Added `inventory.etl_plugin_runs` and `inventory.offline_scan_stubs` tables (Alembic revision `v1_3_2_nightly_etl_and_stubs`) with `ETLPluginOrchestrator`, Valkey distributed Lua lock, dynamic lock TTL, and Celery Beat `celery-beat` service.
  - Added `offline_stubs`, `metadata`, `lod`, `covers`, and `duplicates` ETL plugins, Admin Nightly ETL manager UI (`frontend/components/admin/etl-manager.tsx`), and Capacitor offline barcode stub queue (`POST`/`GET /api/scan/offline-stubs`).
- **Priority-Ordered Cover Recheck Engine & Triggers (`C165`)**:
  - Added `app/core/cover_recheck_service.py` (`"covers"` ETL plugin + `scripts/refetch_ai_covers.py` CLI) to upgrade missing, placeholder, and AI-generated covers non-destructively using authoritative providers.
  - Added `POST /api/manifestations/<id>/cover/refetch`, `POST /api/admin/covers/refetch-ai`, `GET`/`POST /api/admin/covers/refetch-ai/<task_id>` endpoints, and UI triggers in `ManifestationDetailClient` and `CoverArtEditorWrapper`.
- **FRBR Heuristic Auto-Dedup & Bulk Duplicate Review (`C177`)**:
  - Added deterministic heuristic auto-dedup `"duplicates"` ETL plugin (`run_heuristic_auto_merge`) for shared `Work`/`Expression`/`Manifestation` (`F1`–`F3`) pairs with `EntityAuditLog` auditing.
  - Added `POST /api/v1/admin/duplicates/bulk-dismiss` and `POST /api/v1/admin/duplicates/bulk-merge` (up to 50 items per request with per-item rollback isolation) and multi-select bulk review UI in `/admin/duplicates`.
- **ai-memory archival**: `scripts/archive_ai_memory.sh` and `make ai-memory-archive` pack old `.context/ai-memory` versions and non-version folders into verified `archive/versions/<name>.tar.gz` files (dry run by default); `scripts/sync_version.py` runs it on version bumps.
- **CodeGraph wrapper**: `scripts/codegraph.sh` resolves `.venv/bin/codegraph` then PATH with an actionable error, and the CodeGraph Makefile targets use it.

### Changed

- **Graphify removed**: the `iqoqo-graphify` skill, `graphify-*` Makefile targets, OpenCode plugin, `.graphifyignore` and rule block are gone; `make knowledge-sync` now runs CodeGraph only. The developer knowledge tooling is a duo: CodeGraph and MemPalace.
- MemPalace scope excludes `.context/ai-memory/archive/`; added a prune and re-mine procedure to the `iqoqo-mempalace` skill.
- Documented the Fluree evaluation (not adopted, revisit triggers) in `docs/SPARQL_EXECUTION_SERVICE.md`.

### Fixed

- **v1.3.2 Pre-Release Review Remediation & Orphaned Duplicate Cleanup**:
  - Hardened Celery ETL/cover tasks with explicit `time_limit`/`soft_time_limit` and `SoftTimeLimitExceeded` handling, `celery-beat` prebuilt Compose parity, `COVERS_DIR` realpath containment, `barcode_resolver.py` extraction, API rate limits/error sanitization, and `CoverArtEditorWrapper` bounded polling.
  - Auto-dismissed orphaned pairwise `DuplicateCandidate` rows when merging a cluster secondary entity in `resolve_candidate_merge()` and auto-dismissed pre-existing stale candidates in `run_heuristic_auto_merge()`.

## [1.3.1] - 2026-12-12

### Added

- **PostgreSQL JSONB Metadata Lake Staging (`C160`)**:
  - Added `catalog.raw_metadata_snapshots` PostgreSQL JSONB staging table (Alembic revision `v1_3_1_metadata_lake_snapshots`) with source/key/hash indexing and replay/retention helpers for external metadata ingestion and nightly ETL.
- **Goodreads & Discogs Owned-Items Import Wizard (`C161`)**:
  - Added Goodreads CSV and Discogs collection CSV/API owned-items importers backing staged ingestion through `catalog.raw_metadata_snapshots` into FRBR `Work` -> `Expression` -> `Manifestation` -> `Item` records, with frontend import wizard UI.
- **Scan Duplicate Owned-Item Confirmation (`C175`)**:
  - Added real-time `F5 Item` owned-copy duplicate detection and user confirmation prompts during single and batch `/scan` workflows so collectors do not accidentally catalog duplicate copies without confirmation.
- **Mobile Thumb-Search Barcode Scan Jump (`C174`)**:
  - Added a direct `"Barcode scan"` jump action inside the mobile thumb-search bar to launch `/scan` with one thumb tap.
- **Standalone Multi-Instance `iqoqo-cli` Package & Bootstrap Installer (`C186`)**:
  - Added zero-dependency Python 3.11+ `cli/` (`iqoqo-cli`) package exposing `iqoqo`, `iqoqo-installer`, and `iqopresync` commands with multi-instance `--dir`/`-C` and `--project` scoping, `0600` `.env` secret generation, production typed-domain guards, and `IQOQO_AI_MODE=1`.
  - Refactored `scripts/iqoqo_installer.py` to delegate `.env` and `iqopresync` checks to `iqoqo_cli`.
  - Added `scripts/build_cli_package.py` (`make build-cli-package`) to build wheel, sdist, executable `.pyz` zipapp, and `SHA256SUMS.txt` (with stdlib fallback), `scripts/install_cli.sh` with strict SHA-256 verification and BATS tests, `.github/workflows/release.yml` artifact publishing, and `docs/DEPLOYMENT.md` / `README.md` documentation.

### Changed

- **Navbar Search Width & Profile Pill Cleanup (`C187`)**:
  - Removed the redundant top-bar Profile pill and widened the Navbar search input for better desktop search ergonomics.
- **Dependency Security Updates**:
  - Updated `cross-spawn` (`>=7.1.1`), `minimatch` (`>=11.0.8`), `tar` (`>=8.0.2`), `dompurify` (`^3.5.0`), and `ws` in root and `frontend/` manifests/lockfiles (`0` `npm audit` vulnerabilities).

### Fixed

- **v1.3.0 Review Remediation & LOD/Driver Hardening (`C185`)**:
  - Addressed `v1.3.0` code review findings across LOD linking, deep graph traversal, and database/driver hardening.
- **v1.3.1 Pre-Merge Review Remediation (`C191`, `C192`, `C193`)**:
  - Fixed `iqoqo upgrade` `APP_VERSION` semver tag normalization and `web` Compose migration target, and streamed `pg_dump` backups directly to `0600` files in `O(1)` memory (`C191`).
  - Hardened `C161` external imports with per-user `GET /api/imports/tasks/<task_id>` isolation, multi-page Discogs pagination with `502`/`503` upstream error handling, chunked SQL preview prefetching, `"none"` catalog# filtering, and automatic `import_preview` Metadata Lake cleanup (`C192`).
  - Defaulted `scripts/replay_metadata_lake.py` to dry-run with `FLASK_ENV=production` database confirmation, dropped `meta["publisher"]` mirroring, and added 10fps throttling + `Escape` dismissal to `ThumbBarcodeJumpModal` (`C193`).

## [1.3.0] - 2026-12-10

### Added

- **Manual LOD & Simple Reference URL Linking (`C166`)**:
  - Extended unified `SemanticLink` service (`app/core/lod_linking_service.py`) and endpoints (`GET`/`POST /api/semantic-links`, `DELETE /api/semantic-links/<id>` in `app/api/manifestations.py`, OpenAPI 3.1 contract in `app/api/docs.py`) supporting curator manual linking across `work`, `expression`, `manifestation`, and `contributor` (`dbpedia`, `wikidata`, `viaf`, `musicbrainz`, `discogs`, `geonames`, `wordnet`, `opencollections`, `custom_url`) with `http://`/`https://` + `is_safe_url()` SSRF validation, `FEDERATION_HEAD_MODE` and `WRITE_METADATA` guards, duplicate conflict detection (`409`), and `EntityAuditLog` auditing.
  - Updated RDF serialization (`app/core/frbr_service.py`), `GraphService` (`see_also` vs `same_as` edges), and `SemanticLinkShape` (`docs/ontology/iqoqo.ttl`, `docs/ontology/iqoqo-shapes.ttl`) so `custom_url` links emit `rdfs:seeAlso` + `schema:sameAs` without `owl:sameAs`, while formal LOD authorities keep `owl:sameAs` + `schema:sameAs`.
  - Extended `SemanticLinks` (`frontend/components/manifestation/semantic-links.tsx`), types/hooks (`frontend/types/frbr.ts`, `frontend/lib/api/admin.ts`, `frontend/lib/api/hooks/catalog.ts`), EN/PL localization (`SemanticLinks`), and `WorkDetailClient` / `ExpressionDetailClient` / `ManifestationDetailClient` / `ItemSidebar` with an inline `"Add Link"` form and distinct `Simple URL` badges.
- **FRBR Consumption Activity Ontology & Meta Drift Cleanup Utility (`C170`)**:
  - Defined `iqoqo:ItemStatusLog` (`statusLogItem`, `statusLogActor`, `oldStatus`, `newStatus`, `statusChangedAt`) and `iqoqo:ReadingSession` (`sessionItem`, `sessionDurationMinutes`, `sessionStartedAt`, `sessionEndedAt`, `sessionNotes`) in `docs/ontology/iqoqo.ttl` with SHACL shapes in `docs/ontology/iqoqo-shapes.ttl` and registered them in `scripts/sync_ontology.py`.
  - Added idempotent keyset-paginated CLI utility [`scripts/clean_frbr_meta_drift.py`](../scripts/clean_frbr_meta_drift.py) (`--dry-run` / `--apply`) to purge legacy cross-tier keys (`publisher` from `Work.meta`; `Authors`, `mechanics`, `work_kind`, `issn` from `Manifestation.meta`).

### Changed

- **Documentation, Bilingual Help & Architecture Blueprints Sync (`C184`)**:
  - Updated [`README.md`](../README.md), [`docs/ARCHITECTURE.md`](ARCHITECTURE.md), [`docs/API.md`](API.md), [`docs/SEMANTIC_WEB.md`](SEMANTIC_WEB.md), [`docs/SPARQL_EXECUTION_SERVICE.md`](SPARQL_EXECUTION_SERVICE.md), and [`docs/OPERATIONS.md`](OPERATIONS.md) for `v1.3.0` (`1–6` hop graph bounds, `CompactMediaTile`, `GET`/`POST`/`DELETE /api/semantic-links`, `C166` `custom_url` `rdfs:seeAlso` vs `owl:sameAs`, `C170` `frbrer:embodimentOf` cross-link & `scripts/clean_frbr_meta_drift.py`, `C172` `stale_expired` recovery, and `C179` FRBR tree `format_type`/`format`).
  - Updated bilingual EN/PL in-product `/help` guides ([`frontend/lib/help-articles.ts`](../frontend/lib/help-articles.ts)), `.context/notes/docs/docs-iqoqo-*.md`, and `.context/notes/docs/docs-iqoqo-architecture-blueprints.md` (Blueprints `01`, `02`, `07`, `08`; `.svg` vector regeneration `Task 3.1` left pending human drop).
- **AI Persona & Meta-Skill Harmonization (`C182`)**:
  - Synchronized all 22 developer AI personas (10 `.gemini/gems/*.md` Gemini Gems and 12 `.agent/skills/*/SKILL.md` Skills) from `v1.0.2` / `v0.9.x` to `v1.3.0` shipped capabilities, `Valkey 8 (Redis-compatible)` stack context, and `v1.3.1`–`v1.4.0` roadmap milestones.
  - Updated `.agent/skills/ai-tools-harmonizer/SKILL.md` to discover active `.context/notes/plan/<major>.<minor>.x-release-plan.md` files dynamically and added drift-guard test [`tests/test_ai_personas_sync.py`](../tests/test_ai_personas_sync.py).
- **Compact Dashboard Currently Reading & Wishlist Cover Tiles (`C180`)**:
  - Added shared minimalist shelf tile component [`CompactMediaTile`](../frontend/components/dashboard/compact-media-tile.tsx) alongside reusable creator/serial caption helper `formatDashboardCreatorCaption()` (also shared with [`FreshArrivals`](../frontend/components/dashboard/fresh-arrivals.tsx)) rendering strictly `w-16 sm:w-20` covers (`aspect-square` vs `aspect-[2/3]`), `line-clamp-2` titles, and truncated creator captions beneath without inline buttons or metadata badges.
  - Refactored [`CurrentContext`](../frontend/components/dashboard/current-context.tsx) to render Currently Reading (`/item/<id>`) and Wish List (`/manifestation/<id>` with `/work/<id>` fallback) as horizontal cover-tile strips with view-all links (`/collection?status=reading`, `/wishlist`), keeping full interactive `ItemCard` and `WishlistCard` controls intact on library and wishlist pages.
- **Deep FRBR Relation Graph Traversal (`C173`)**:
  - Raised `MAX_GRAPH_DEPTH` from `4` to `6` in `app/core/graph_service.py` and `GET /api/catalog/graph` (`app/api/works.py`, OpenAPI `app/api/docs.py`), adding adaptive deep ceilings for depth `5..6` (`MAX_GRAPH_NODES_DEEP = 220`, `MAX_GRAPH_EDGES_CEILING = 800`, `MAX_NEIGHBORS_PER_NODE_ULTRA_DEEP = 15` at `hop >= 4`) while enforcing 3-tier `Item` visibility and `FederationConsent` across `_expand_manifestation` and `ContainerAggregation` items.
  - Extended `/graph` (`frontend/app/graph/page.tsx`) depth controls to `1..6` with `?depth=5`/`?depth=6` URL sync, updated `computeRadialLayout()` and `fitToView()` zoom bounds (`MIN_GRAPH_ZOOM = 0.22`) in `frontend/components/graph/frbr-relation-graph.tsx` for concentric rings 5 and 6, and added `hop5`/`hop6` EN/PL translations.
- **Strict `F2` Expression vs `F3` Manifestation RDF Separation & SPARQL Migration Guide (`C170`)**:
  - Moved `schema:inLanguage`, `sioc:topic`, and live-concert `schema:MusicEvent` (`schema:startDate`, `schema:location`, `schema:performer`) triples strictly onto canonical `Expression` IRIs (`<BASE_URL>/expressions/<id>`) in `app/core/frbr_service.py` (forbidding `schema:inLanguage` and `sioc:topic` on `Manifestation` in `iqoqo-shapes.ttl`). Downstream SPARQL queries starting from `Manifestation` must join `frbrer:embodimentOf ?e` (documented in `docs/SEMANTIC_WEB.md`).

### Fixed

- **SSR Hydration Parity, E2E Flakes, Vitest Coverage & Operational Script Tests (`C183`)**:
  - Guarded the mobile bottom-bar auth link in `frontend/components/dashboard/navbar.tsx` and `<JsonLdScript data={collectionJsonLd} />` in `frontend/app/collection/page.tsx` behind `mounted` state with SSR parity assertions (`renderToStaticMarkup`), and migrated `frontend/vitest.config.ts` from `__dirname` to `import.meta.dirname`.
  - Added [`frontend/__tests__/components/dashboard/compact-media-tile.test.tsx`](../frontend/__tests__/components/dashboard/compact-media-tile.test.tsx) and expanded Vitest branch coverage for `WorkEditor`, `FRBRRelationGraph`, `SemanticLinks`, and `BatchControl`.
  - Stabilized `ux_audit.spec.ts` and `maps_workflow.spec.ts` Playwright selectors/hydration waits, and added `C172` stale-task recovery E2E coverage in `admin-lod.spec.ts` and real-backend `C170` `frbrer:embodimentOf` SPARQL verification in `sparql_explorer.spec.ts`.
  - Added backend edge-case pytest coverage (`test_clean_frbr_meta_drift.py`, `test_admin_lod.py`, `test_lod_linking_api.py`, `test_graph_and_wishlist_services.py`) and isolated Tier 4 operational script tests ([`tests/test_validate_nginx_example.py`](../tests/test_validate_nginx_example.py), [`tests/test_verify_ai_cover_bindings_cli.py`](../tests/test_verify_ai_cover_bindings_cli.py), [`tests/bash/install_sh.bats`](../tests/bash/install_sh.bats)).
- **Frontend Dependency Audit Hygiene, Vitest Alignment & Alert Fetcher Pagination (`C181`)**:
  - Updated `@capacitor/cli` (`^7.6.11`), aligned `vitest` / `@vitest/coverage-v8` / `@vitest/browser` to `4.1.12`, and enforced `glob >= 14.0.2` and `rimraf >= 6.1.4` overrides in `frontend/package.json` and `frontend/package-lock.json` (`0` `npm audit` vulnerabilities, zero mixed-version warnings).
  - Hardened `.github/tools/get_alerts.sh` to filter `?state=open&per_page=100` with `--paginate` by default (plus optional `--all`), covered by mocked BATS tests in [`tests/bash/get_alerts.bats`](../tests/bash/get_alerts.bats).
- **FRBR Editor Type Sync, Stale Format Cleanup & Mobile Selector Fix (`C179`)**:
  - Serialized `Manifestation.format` and `Manifestation.format_type` in `GET /api/v1/admin/frbr/tree/manifestation/<id>` (`app/api/admin.py`) and updated `update_manifestation()` / `update_frbr_entity_type()` (`app/core/frbr_service.py`) to keep structural `format_type`/`format` synchronized while stripping stale `format`/`Format` keys from `Manifestation.meta`.
  - Updated `ExpressionEditor` to use canonical `MEDIA_CATEGORIES` / `MEDIA_HIERARCHY` labels with legacy compatibility options, upgraded `ManifestationEditor` to read `format_type`, filter carrier keys out of Dynamic Metadata, resync local state on server tree refreshes, and use a scroll-safe grouped native `<select>` (`<optgroup>`), and replaced the duplicate header level `<Select>` in `FrbrEditor` with a synchronized FRBR level tablist + highlighted `FRBRTreeView` selection (`AdminFrbr` EN/PL i18n keys).
- **Context-Aware Contributor LOD Disambiguation & Stale Task Recovery (`C172`)**:
  - Extended `DBpediaClient.resolve_person()` and `resolve_manifestation_links()` in `app/core/lod_linking_service.py` with role, work-title, and media-category context (`compute_person_composite_score`), context-partitioned cache keys (`lod:dbpedia:person:<name>:<domain>`), non-creative subclass rejection (`dbo:Athlete`, `dbo:Politician`, etc.), and `LIMIT 5` SPARQL fallback scoring without blind `0.80` score floors so homonymous names (e.g. `"Stephen King"`) do not mislink onto unrelated public figures.
  - Added dispatch timestamps and per-item worker heartbeats (`lod:active_task_meta:<task_id>`) in `app/core/tasks.py` and `app/api/admin.py` (`detect_and_expire_stale_lod_task`) to auto-expire stale `PENDING` / stalled `PROGRESS` batch LOD tasks into a diagnostic `"stale_expired"` summary, unblock `POST /api/admin/lod/reconcile`, document the schema in `app/api/docs.py`, and recover the `/admin/lod` UI cleanly (`BatchControl`, `AuditLogStream`, `localStorage` cleanup, and `"Reset / Cancel"` recovery).
- **Synthetic Tier IRI Aliasing, Work/Expression Enrichment & Ingestion Tier Purity (`C170`)**:
  - Removed synthetic `expression_id = item_id` / `work_id = expression_id` fallbacks in `app/core/frbr_service.py` (`build_collection_rdf_graph`, `_enrich_dict_item`) and `app/core/export_service.py`, and updated `_enrich_graph_from_db()` to recursively enrich child `Expression` and `Manifestation` entities when serializing `Work` or `Expression` anchors.
  - Stopped writing `publisher` onto `Work.meta` and `Authors`, `mechanics`, `work_kind`, and `issn` onto `Manifestation.meta` in `app/core/ingest.py` (`IngestService`) and `app/core/frbr_service.py` (`get_or_create_book_manifestation`).

## [1.2.0] - 2026-11-27

### Added

- **Manifestation Contributed Covers Gallery, Anonymized Read Stats & Popularity Timeline (C158)**:
  - Added dialect-aware `GROUP BY` analytics helper `_compute_manifestation_stats()` and `GET /api/manifestations/<id>/stats` (with OpenAPI 3.1 contract in `app/api/docs.py`), returning `total_items`, `reader_count`, `completed_count`, `avg_reading_days`, `avg_session_minutes`, and monthly `popularity_over_time` buckets with zero PII or private `Item`/session note exposure.
  - Added `useManifestationImages` / `useManifestationStats` hooks (`ManifestationImage`, `ManifestationStats`), `ManifestationCoversGallery` (primary cover deduplication, provenance badges, lightbox preview), and `ManifestationStatsCard` (KPI summary + responsive popularity timeline + graceful empty state) to `ManifestationDetailClient` with `en.json` and `pl.json` translations.
- **Physical Item Location Tagging, Bulk Update & Filtering (C157)**:
  - Added `Item.physical_location` (`inventory.items`, linear Alembic migration `v1_2_0_item_physical_location`), owner/admin-gated API serialization, `PATCH /api/items/<id>` & `PATCH /api/items/bulk-location` (`WRITE_ITEM`, `FEDERATION_HEAD_MODE`, strict ownership `403` check), SQL-paginated `?location=...` filtering across `GET /api/items` & `SearchService`, owner-scoped `location_counts` in `GET /api/stats/facets`, and owner-authorized `iqoqo:physicalLocation` / `schema:location` RDF/JSON-LD triples (`enrichment_profile="full"`).
  - Added structured Physical Location editing & one-click folksonomy tag promotion in `TaxonomyEditor`, `EditItemDialog` field, `BulkItemVisibilityToolbar` bulk location popover, and `/collection` `location` facet filtering.
- **Mobile Multi-Server Registry & Isolated Switching (C156)**:
  - Added `ServerProfile[]` multi-server storage (`iqoqo_servers_v1`, `iqoqo_active_server_id`) with automatic legacy single-server migration, per-server isolated `SecureStoragePlugin` auth tokens, and `serverId`-namespaced `offline-cache.ts` snapshots/queues.
  - Upgraded `ServerSelector` and `ServerSelectorModal` with saved-server switching, inline rename, and isolated removal, and wired the native mobile `Footer` connected-server indicator to open the quick switcher.

### Changed

- **Documentation Consolidation, Key Directory Alignment & Architecture Blueprint Sync (C168)**:
  - Aligned key backup directories across `scripts/cloud_backup.sh`, `scripts/restore.sh`, `docs/BACKUPS.md`, and `tests/bash/cloud_backup.bats` to prioritize `data/keys/` while preserving legacy `data/federation_keys/` compatibility and `0700`/`0600` restore permissions.
  - Archived `docs/UPGRADE_0.8.0.md` and `docs/UPGRADE_POSTGRES_18.md` under `docs/archive/`, trimmed cross-doc overlap (`ARCHITECTURE.md`, `INSTALL.md`, `API.md`, `OPERATIONS.md`, `SEMANTIC_WEB.md`, `COVERS_SETUP.md`, `AI_COVERS.md`), repaired broken Markdown escapes/tables and completed `COVERS_SETUP.md` Section 6, updated `Valkey 8`, PostgreSQL schema tables, FRBR Work merge counts (`19` FKs across `13` tables / `20` total), `v1.1.1`–`v1.2.0` endpoints/features, EN/PL `frontend/lib/help-articles.ts`, and `.context/notes/docs/docs-iqoqo-architecture-blueprints.md`, and synced all 12 regenerated `v1.2.0` architecture SVGs (`docs/images/architecture/`) and 7 shared help mirrors (`frontend/public/images/help/`) with AGPL XML headers and byte-parity.

### Fixed

- **Pre-Merge Security, Mobile Token Isolation, Stats & Release Polish (C171)**:
  - Guarded PostgreSQL `Item.meta["total_reading_minutes"]` casts via `_safe_total_reading_minutes_expr()` (`^[0-9]{1,9}$`) in `app/api/manifestations.py`, excluded `_DERIVED_ITEM_META_KEYS` from client item overwrites without deleting session totals in `app/api/items.py`, and hardened integer reads in `_compute_reading_duration_summary()` / `log_reading_session()`.
  - Expanded `_compute_manifestation_stats()` start statuses (`listening`, `watching`, `playing`, `building`) for non-book `avg_reading_days` parity.
  - Updated `frontend/lib/capacitor/storage.ts` (`getAuthToken`, `setAuthToken`, `removeAuthToken`) to await `getActiveServerId()`, block cross-server legacy token fallback, and clean stale legacy tokens on logout.
  - Synced `TaxonomyEditor` `locationInput` on external `item.physical_location` updates, added `Escape` lightbox dismissal in `ManifestationCoversGallery`, and updated `scripts/migrate_author_lod_to_contributors.py` to delete losing duplicates and flush before re-pointing surviving links (dropping the dead `--yes` flag).
  - Synced and archived completed `v1.2.0` OpenSpec changes into `openspec/specs/` (keeping `C168` open for user SVG regeneration and `C170` active for `v1.3.0`).
- **Author LOD Contributor Ownership, OWL/SHACL Synchronization & Tier Purity Guards (C169)**:
  - Fixed `owl:sameAs` author/work identity collapse by moving author DBpedia `SemanticLink` attachment onto `Contributor` (`app/core/lod_linking_service.py`), updating retrieval, curation (`PATCH`/`DELETE /api/manifestations/<id>/semantic-links`), filters, admin stats, cleanup tasks, and frontend badges (`Contributor Level` / `Poziom twórcy`, `Expression Level` / `Poziom ekspresji`), and adding idempotent backfill script [`scripts/migrate_author_lod_to_contributors.py`](../scripts/migrate_author_lod_to_contributors.py).
  - Updated `app/core/frbr_service.py` and `app/core/export_service.py` to emit dereferenceable `<BASE_URL>/contributors/<id>` IRIs instead of duplicate `BNode` creators, dual `FRBR.*`/`iqoqo:*` types, `iqoqo:SerialWork`/`iqoqo:PublicationIssue`, `iqoqo:User` types on custody/friend IRIs, and reified `iqoqo:ContainerAggregation` and full-profile `iqoqo:ImageScan` nodes.
  - Synchronized `docs/ontology/iqoqo.ttl`, `docs/ontology/iqoqo-shapes.ttl` (`SerialWorkShape`, `PublicationIssueShape`, `iqoqo:physicalLocation` restrictions, `SemanticLinkShape` `"expression"`, `frbrer:` message fixes), `scripts/sync_ontology.py`, and `docs/SEMANTIC_WEB.md`.
  - Removed carrier/type meta duplication onto `Work.meta`/`Item.meta` in `update_manifestation`, `_sync_manifestation_items_type`, and `update_frbr_entity_type`, and prevented `PUT /api/items/<id>` from mutating shared `Manifestation.meta`.
- **Search, Facets, URL Round-Trip, OpenAPI Envelope & QA Hardening (C167)**:
  - Fixed PostgreSQL FTS crash in `app/core/search_service.py` by binding `bindparam("location_filter", expanding=True)` and returning owner-scoped `physical_location` across FTS/ILIKE `GET /api/items?q=...` results.
  - Fixed `app/core/data_manager.py` (`_compute_faceted_stats` -> `_build_item_ids_subq`) so `GET /api/stats/facets?location=...` honors `locations` filtering across facet groups and `location_counts` queries `loc_subq`.
  - Fixed `frontend/lib/collection-url.ts` (`MULTI_VALUE_PARAMS`) to preserve `?location=...` on `/collection` URL serialization and hydration.
  - Aligned `app/api/docs.py` OpenAPI 3.1 schemas (`Item.physical_location`, `?location=` on `/items` & `/stats/facets`, `PATCH /api/items/bulk-location` `200`/`403` schemas, and `{success, data, error}` response envelopes on `/api/manifestations/{id}/stats` and `/images`), and hardened backend, frontend, BATS, and Playwright E2E coverage across `v1.2.0`.
- **Canonical Graph LOD Node Deduplication & Contributor Anchors (C164)**:
  - Updated `GraphService` in `app/core/graph_service.py` to normalize external LOD URIs (`_canonical_lod_uri`, `_canonical_lod_node_key`) into deterministic `lod:<digest>` node IDs and merge colliding `SemanticLink` rows onto a single canonical LOD node (preventing duplicate LOD nodes when expanding a `Person` across linked `Work`s or `http`/`https`/trailing-slash variants).
  - Updated `_build_full_library_graph` to include `SemanticLink.entity_type == "contributor"` in LOD anchor prioritization alongside works, expressions, and manifestations.
- **AWS S3 & Glacier Cold Archive Backup Repair (C163)**:
  - Fixed `Makefile` `archive-run` and `scripts/cloud_backup_cron.sh` (`archive-install`) to pass `--archive` without injecting `iqoqo-glacier:iqoqo-archive` when `S3_BACKEND=auto`, allowing S3-only hosts to archive cleanly without `rclone` hijacks.
  - Updated `scripts/cloud_backup.sh` and `scripts/cloud_backup_check.sh --archive` to initialize via `S3Service.from_environment("backup")` (preserving `S3_REGION_NAME`, `S3_ENDPOINT_URL`, `S3_ADDRESSING_STYLE`, and `AWS_SESSION_TOKEN`), support `S3_BUCKET_ARCHIVE`, `S3_ARCHIVE_PREFIX` (`archives/`), and `S3_ARCHIVE_STORAGE_CLASS` (`S3Service.upload_file(..., storage_class=...)`), and fall back to `rclone lsd` when `rclone about` is unsupported.
- **Preview Clone Re-Encryption Key Propagation & `APP_VERSION` Tag Parity (C155)**:
  - Extended `scripts/reconcile_preview_settings.py --dotenv-stdin` to pop an optional framed `__IQOQO_SRC_SECRET_KEY__=` first-line stdin header without persisting it to disk, argv, env, or DB, and to emit a `⚠️ Encrypted settings partially reconciled (..., preserved undecryptable: N)` warning whenever undecryptable rows remain.
  - Updated `Makefile` (`start` prebuilt preview, `preview-reconcile`, and `monitoring-reset-auth`) to default `SKIP_CLONE` to `0`, propagate optional `SRC_SECRET_KEY`/`SRC_LOC` via pure-shell `printf` stdin framing without host `python3` or `2>/dev/null`, force-recreate `web`/`worker`, and preserve running `web` container `APP_VERSION` tags.
  - Updated `scripts/clone.sh` preview follow-up instructions to include exact `SRC_LOC`, `SRC_NAME`, optional `SRC_HOST`, and `SKIP_CLONE=0`.
- **ISBN Lookup Wall-Clock Budget & Scanner Timeout Parity (C154)**:
  - Added configurable `max_retries` to `_make_session()` and provider outcome helpers in `app/utils/isbn.py`, enforced `max_retries=0` and minimum viable budget checks (`_MIN_ENRICHMENT_BUDGET = 1.0s`) for optional secondary gap-filling, and reserved viable read timeout budget (`>= 1.5s`) for Biblioteka Narodowa on Polish ISBNs.
  - Exported `API_TIMEOUT_MS = 15_000` from `frontend/lib/api/client.ts` and aligned `BottomSheet` and `/scan` quick-lookup `Promise.race` timeouts with `AbortController` cancellation so valid in-flight lookups are not dropped at 10s.

## [1.1.2] - 2026-11-25

### Added

- **Cross-Media FRBR Work Linking & Reconciliation (C144)**:
  - Added `WorkRelation` (`catalog.work_relations`) and `WorkLinkCandidate` (`inventory.work_link_candidates`) models, linear Alembic migration `v1_1_2_cross_media_work_links`, `frbr_merge` & ETL coverage, SHACL/ontology sync, heuristic + optional local Ollama reconciliation engine (`work_linking_service.py`, `scripts/reconcile_cross_media.py`), Custodian UI `/admin/work-links`, `/graph` `"derivatives"` edge category, and `frbroo:R2_is_derivative_of` / `schema:isBasedOn` RDF emission.
- **Graph Multi-Root Person, Contributor & Series Picker (C143)**:
  - Added `GET /api/catalog/graph/search` diacritic-insensitive picker endpoint, `Person` / `Contributor` / `Series` root support in `GraphService`, and `<GraphRootPicker />` on `/graph`.
- **Mixed Concert Types (`cd_dvd_combo` & `expression_kind`) (C150)**:
  - Added `mixed_media_categories` (`cd_dvd_combo` -> `music` + `movie`) in `shared/taxonomy.yaml`, `expression_kind` (`live_performance` / `studio`) faceted navigation, FTS/catalog filtering, and shared collection / wishlist parity.

### Changed

- **Item Detail UX Declutter, Compressed LOD & Unified Sidebar Accordion (C142, C151)**:
  - Reordered `/item/[id]` header (badge -> title/authors -> single-row Primary CTA + `Explore Graph` -> compact Quick Meta), compressed `SemanticLinks` (`compact` mode), and relocated both `Linked Open Data` and inline `Admin Actions` / `Help Requests` into the bottom sidebar accordion without nested dropdowns.
- **Graph Entry Placement & Scanner Destination Pill Harmony (C148, C149)**:
  - Aligned `"Explore Graph"` placement and `graph.exploreGraph` i18n across `/work/[id]`, `/expression/[id]`, `/manifestation/[id]`, and `/item/[id]`, and harmonized `/scan` `TopBar` destination pill styling.
- **Manifestation Browse & Recent Arrivals Copy-Date Sort**:
  - Updated `GET /api/manifestations` (default `updated` / `added` sort) and `GET /api/manifestations/recent` to rank manifestations with the caller's most recently added/updated physical copy first, and wired `sortBy` into `useInfiniteManifestations` and `/collection?view=manifestations`.

### Fixed

- **Allegro OAuth Visibility, Multi-Worker Token Sync, BN Primo VE Fallback & Preview Readiness (`allegro-oauth-refresh-failure-visibility-v112`, C153)**:
  - Persisted irreversible Allegro `refresh_failed` (`400 invalid_grant` / `401`) state on `ALLEGRO_TOKEN_DATA`, short-circuited dead refresh loops, surfaced `reauth_required` in `/api/system/status`, `make status`, and Admin Instance Settings, and prioritized PostgreSQL `InstanceSettings` over per-process `SimpleCache` in `load_allegro_token()`.
  - Added live Biblioteka Narodowa Primo VE REST fallback (`katalogi.bn.org.pl`) when `data.bn.org.pl` lags for new Alma ISBNs, normalized Open Library `cover` size dicts to string URLs before DB insert, disabled LLM fallback during synchronous `upload_cover()` Valkey outages, made `search_root_candidates()` `series`/`work` deduplication order-independent, updated Blueprint 8 SVG to `7` edge categories, and waited for post-reconcile `/api/health` readiness in `scripts/iqopretest.sh`.
- **Hardening, Merge Collision Integrity & Cross-Media Remediation (C152)**:
  - Fixed manual `Work` search envelope (`data` vs `results`) and added debounced `useCatalogGraphSearch`, direction swap, null confidence guard, and delete cancel in `WorkLinkReviewer`.
  - Fixed unordered `WorkLinkCandidate` reversed-pair `UniqueViolation` in `app/core/frbr_merge.py` and third-party `WorkRelation` + `WorkLinkCandidate` collisions in `scripts/etl/merge.py`.
  - Routed cross-media Ollama tie-breaking through `ConfigService` + `ALLOW_LLM` with `allow_redirects=False` and bounded sync HTTP scan budgets, added `"text"`/`"audiobook"` to `_MEDIA_DERIVATION_RANK`, and made `accept_candidate()` single-commit atomic with `409` status & pair-override validation.
  - Emitted `"derivatives"` edges in `GraphService.build_library_graph()`, balanced `search_root_candidates()` per-type quotas (`series` dedupe + `person` filter), added `cd_dvd_combo` parity to PostgreSQL `_pg_manifestation_fts()` and Capacitor offline `/collection` filtering, deduplicated multi-expression `Work` facet counts, gated `"Scan External LOD"` on `PermissionName.WRITE_METADATA`, and removed `iqoqo:sourceWork` `rdfs:subPropertyOf frbroo:R2_is_derivative_of` OWL domain clash.
- **Cover Upload & Shutdown Process Safety (C142, pre-OpenSpec)**:
  - Fixed `"Replace Cover"` end-to-end (`FormData` upload, React Query polling, and synchronous Redis-down fallback) and hardened `run.sh --stop` process termination safety.
- **E2E Help Requests & Graph Filter Selectors (C151)**:
  - Updated `frbr_type_change_workflow.spec.ts` to expand the `"Help Requests"` sidebar accordion before opening the escalation dialog, and updated `item_detail_ux.spec.ts` for inline `Admin Actions`.

## [1.1.1] - 2026-11-23

### Added

- **Full-Library FRBR Concept Graph & Depth 1–4 Explorer (C140, C146)**:
  - Extended `/graph` and `GET /api/catalog/graph` to support 1–4 hop bounded neighborhood traversal (`MAX_GRAPH_DEPTH=4`, `MAX_NEIGHBORS_PER_NODE_DEEP=25`), explicit `max_edges` bounds, radial outer-ring layouts for `hop >= 3`, and a filterable full-library concept graph explorer mode (`?mode=library`) with balanced multi-tier node budgeting and compact `<= 4` primary entity filter pills.
- **VCD Carrier & Polish Carrier Normalization (C141)**:
  - Added canonical `vcd` (`Video CD`) carrier format (`MediaFormat.VCD`) mapped to `schema:Movie` in JSON-LD/RDF and `shared/format_mappings.yaml` aliases (`płyta dvd`, `płyta blu-ray`, `płyta vcd`, `książka papierowa`, `moving image`).
- **Unified `make preview-reconcile` & Test Framework Integrity (C139, C145)**:
  - Added `preview-reconcile` entrypoint (`scripts/reconcile_preview_settings.py`, `scripts/iqopretest.sh --skip-build`) and expanded `tests/test_aiops_mode.py` + `tests/test_type_gate_and_suite_integrity.py` meta-tests to enforce `IQOQO_AI_MODE=1` dots-only output, zero orphaned suites, and coverage gates across all test streams.

### Changed

- **Prebuilt Preview Parity & Security Hygiene (C139, C146)**:
  - Aligned `make start preview prebuilt` with container-executed `ensure_env_secrets.py`, `reconcile_preview_settings.py --dotenv-stdin`, and `provision_rum_token.py` using host-UID directory mounts (`0600` safe) and safe `ABS_COMPOSE_ENV_FILE` resolution; switched `monitoring-reset-auth` to `stdin` credential piping; bumped base `nginx` image to `1.31.9` (#451).
- **RDF/SPARQL & Share Type Integrity (C140, C141, C146)**:
  - Eliminated N+1 visibility queries in `SparqlService`, unified friend `FederationConsent` exemptions across `GraphService` and `SparqlService`, and enforced `FORMAT_TO_CATEGORY` consistency and bound `UserWorkIntent` filtering across shared collections, PostgreSQL FTS, SQLite `ILIKE`, and `DataManager`.

### Fixed

- **Graph Starvation, Legacy Format Backfill & FTS Parity (C146)**:
  - Fixed `GraphService.build_library_graph()` 150-Work node budget starvation and emitted `WorkPart`, `WorkExpansionLink`, `ContainerAggregation`, `ExpressionContribution`, and `ManifestationContribution` edges in `mode=library`.
  - Fixed `v1_1_1_norm_legacy_formats.py` and `scripts/fix_physical_kinds.py` to backfill single-column/cross-column format drift, recover carriers from `raw_payload` on all-`NULL` rows, and repair mis-tagged `Expression.content_type` values on unambiguous video/book carriers.
  - Fixed PostgreSQL FTS (`LOWER(COALESCE(...))`, `unknown_*` `NULL` format matching, and pre-`LIMIT` `excluded_formats`) and `validate_format_type(..., strict=False)` alias normalization.

## [1.1.0] - 2026-11-20

### Added

- **Serial Ontology, ISSN Lookup & Magazine OCR (C131, C132)**:
  - Added FRBR F18 serial Work & issue Manifestation modeling (`migrations/versions/v1_1_0_serial_issn_issues.py`), ISSN validation/formatting (`app/utils/issn.py`), serial metadata strategies (`app/strategies/serials.py`), EAN-13/977 add-on disambiguation (`serial-disambiguation-modal.tsx`), and RDF serial triples.
- **FRBR Visual Relation Graph Explorer (C133)**:
  - Added visibility-scoped graph API (`app/core/graph_service.py`) and `/graph` interactive explorer (`frontend/app/graph/page.tsx`, `frbr-relation-graph.tsx`).
- **Work Reading Rollup & Collection Visibility Controls (C128, C129, C130)**:
  - Added collection visibility filtering and bulk item visibility updates (`bulk-item-visibility-toolbar.tsx`), configurable visibility scope and friend bonus on shared collections (`app/api/sharing.py`), and user-scoped Work-level reading status rollup (`work-rollup-badge.tsx`).
- **Vision Backend Execution Audit Report (C135)**:
  - Added `scripts/llm_usage_report.py` (`--docker dev|preview|prod`) to report executed LLM/vision providers from `llm_telemetry`.

### Changed

- **Scanner UX Declutter (C134)**:
  - Streamlined `/scan` TopBar into a single-line layout, full-width lookup bar, and 2-tab `BottomSheet`.
- **SQLAlchemy 2.0 Migration & UI Cleanup (C127)**:
  - Removed the Federation Coming Soon tab and migrated `app/api/items.py` queries to SQLAlchemy 2.0 `select()`.
- **Redis → Valkey 8 Drop-In Migration (C126)**:
  - Replaced `redis:8-alpine` with `valkey/valkey:8-alpine` (`BSD-3-Clause`) in `docker-compose.yml` using `valkey-server --maxmemory 256mb --maxmemory-policy allkeys-lru` and `valkey-cli ping` healthchecks, while preserving the `redis` Docker service name, `redis:6379` network alias, and `redis://` URI scheme.
  - Updated `scripts/iqoqo-status.sh` and `tests/bash/iqoqo_status.bats` to probe via `valkey-cli`.
  - **Upgrade note:** Cache and Celery broker state in Valkey is ephemeral; if you use a custom persistent `redis_data` volume overlay, recreate or flush it (`docker compose exec redis valkey-cli FLUSHALL`) when upgrading from Redis 8.
- **Security Dependency Updates (#442)**:
  - Updated `next` (`16.4.6`), `eslint-config-next` (`^16.4.6`), `hono` (`>=4.13.16`), and `@hono/node-server` (`>=2.1.6`) in `frontend/package.json`.
- **v1.1.0 Documentation, In-Product Help & Architecture Blueprints**:
  - Updated all 5 bilingual (`en`/`pl`) help guides in `frontend/lib/help-articles.ts` and `.context/notes/docs/docs-iqoqo-*.md`, expanded `README.md` and `docs/{ARCHITECTURE,API,BACKUPS,COVERS_SETUP,DEPLOYMENT,FEDERATION,MOBILE_TARGETS,MONITORING,OPERATIONS,SECURITY,SEMANTIC_WEB,SPARQL_EXECUTION_SERVICE}.md` with 12 vector SVG architecture diagrams under `docs/images/architecture/` and selected in-product diagrams under `frontend/public/images/help/`, wired `scripts/sync_version.py` to keep `iqoqo vX.Y.Z` SVG banners synced on `make bump-version`, and added 12 diagram-ready textual architecture blueprints in `.context/notes/docs/docs-iqoqo-architecture-blueprints.md`.

### Fixed

- **Serial Lookup, Cover Processing, Vision Telemetry & OTel Status (C135)**:
  - Fixed Biblioteka Narodowa ISSN lookup, resized large/50MP cover uploads (`frontend/lib/image-resize.ts`, `app/utils/images.py`), preserved serial edition metadata and stripped placeholder `"Unknown"` author labels, passed `unoptimized` on Work/Expression covers, recorded telemetry across `gemini`/`ollama`/`tesseract` in `app/utils/vision.py`, set `OTEL_EXPORTER_OTLP_PROTOCOL=http/protobuf` for `:4318` endpoints in `docker-compose.yml`, and surfaced OTLP export/protocol errors in `scripts/iqoqo-status.sh`.

## [1.0.3] - 2026-11-18

### Added

- **Reading Duration & Session Tracking (C115)**:
  - Added FRBR `Item`-scoped `POST /api/items/<id>/reading-sessions`, elapsed reading days from `ItemStatusLog`, `<ReadingDurationCard />` on `/item/[id]`, and anonymized `Manifestation` `average_reading_minutes` across public items.
- **OpenCollections.org Strategy & LOD Bridge (C116)**:
  - Added SSRF-safe `OpenCollectionsLookupStrategy` (`app/utils/opencollections.py`, `app/strategies/opencollections.py`) with `5.0s` timeout floor, Pydantic validation, `_provenance`, `ProviderMergeDialog` support, and `owl:sameAs` / `schema:sameAs` / `rdfs:seeAlso` RDF triples.
- **AI-Fetchable Shared Collections & Audio Pressing RDF Graph (C118, C118b)**:
  - Added `_emit_audio_rdf_triples()` in `app/core/frbr_service.py` for `schema:MusicAlbum` / `schema:MusicRelease`, label, catalog number, `gtin13`, `iqoqo:matrixRunout`, and Discogs/MusicBrainz `owl:sameAs` links.
  - Added `GET /api/public/rdf/share/<token>` (`?format=jsonld|turtle|rdfxml&limit<=2000`), SQL pagination (`48`/page, 10-page window), compact W3C RDF icon button, query-free `/share/<token>/jsonld/<page>` (`60`/page) AI mini-pages, and runtime `proxy.ts` / Nginx content negotiation + non-`/api/` `/share/<token>/catalog.jsonld` and `/feed.xml` feeds (`Disallow: /api/` preserved in `robots.txt`).
  - Documented Cloudflare WAF & AI Crawl Control setup in `deploy/cloudflare-semantic-federation-rules.md`, `scripts/verify_cloudflare_rules.sh`, and `docs/{DEPLOYMENT,SECURITY,OPERATIONS}.md`.
- **Connected Server Footer, Batch-Scan Indicator & Status Hygiene (C120)**:
  - Displayed connected server host in `Footer` (`en.json` / `pl.json`), added explicit `ON`/`OFF` badge + `aria-live="polite"` to `BatchScanToggle`, added `.env.status-classes`, and brought `scripts/iqopretest.sh` under version control.
- **User AI Agent Skill Templates (C124)**:
  - Published hardware-agnostic AI skill templates in `docs/gems/` (`hifi-music-advisor-skill.md`, `reading-curator-skill.md`, `boardgame-sommelier-skill.md`, `cinema-archivist-skill.md`), updated `iqoqo-librarian-gem.md` for zero-auth `/share/<token>/jsonld/1..N` traversal, and cross-linked `docs/SEMANTIC_WEB.md` and `docs/tutorials/linked-data-integration.md`.

### Changed

- **Wishlist Item Actions, Edition Binding & Auto-Fulfill Flow (C121)**:
  - Exposed positive `wishlist_item_id`, `"View Wishlist"` / `"Remove from Wishlist"` in `AddToCollectionDropdown`, touch-accessible `WishlistCard` `"Move to Library"` & `"Remove"` actions, `/wishlist` search/category/sort + `"+ Add to Wishlist"` CTA, `/work/[id]` wishlist toggle, automatic `UserWorkIntent` fulfillment on acquisition, and SSR `initialData` revalidation on mount.
- **v1.0.2 Review Deferrals & Polish (C117)**:
  - Cleaned up `scripts/install.sh` fallback branches, added secret-gated signing & installer SHA-256 checksums in `mobile-build.yml`, percent-encoded `POSTGRES_*` credentials in `DATABASE_URL`, added `iqopresync` `/api/system/status` & WebFinger probes, documented ownership query params in OpenAPI 3.1, fixed offline `collectionFilters`, and migrated `add_items_bulk` to SQLAlchemy 2.0 `select()`.

### Fixed

- **Prebuilt `ENV_FILE` Propagation & Secret Decrypt Drift Guard (C119)**:
  - Propagated `ENV_FILE=$(COMPOSE_ENV_FILE)` to `docker compose pull` / `up -d` in `Makefile` `prebuilt` targets, declared `APP_VERSION` on `web` and `worker`, added non-destructive startup `check_encrypted_settings_drift()` + `make status` probe, and updated `docs/INSTALL.md`.
- **Preview Clone Re-Encryption, RUM Provisioning & Manifestation PG Fix (C122)**:
  - Fixed PostgreSQL dialect resolution in `GET /api/manifestations/<id>` via `db.session.get_bind()`, added `scripts/reconcile_preview_settings.py` to re-encrypt cloned `InstanceSettings` in-memory, wired preview OpenObserve RUM provisioning, standardized `BASE_URL` / `DATABASE_URL` derivation (`app/db/env.py`, `deploy/docker-entrypoint.sh`), and quieted `make status` by default.
- **Extended Metadata Zero-Card Guards & LEGO Misdetection Fix (C123)**:
  - Tightened Allegro `Kod producenta` heuristic (`app/utils/allegro.py`), checked truthy `set_number` in `app/api/scanner.py`, suppressed empty extended metadata cards across all format subcomponents, and passed `display` in `ManifestationDetailClient`.
- **v1.0.3 Release Audit Remediation (C125)**:
  - Enforced `PermissionName.WRITE_ITEM` and `FEDERATION_HEAD_MODE` guard on `POST /api/items/<id>/reading-sessions` and redacted private `reading_sessions` notes from non-owners on `GET /api/items/<id>`.
  - Reactivated `"fulfilled"` `UserWorkIntent` rows and upgraded edition bindings on re-wishlist (`app/core/wishlist_service.py`), escaped backslashes via `escape_ilike_term()` in `GET /api/wishlist`, fixed PostgreSQL FTS pagination offset and `"want_to_build"` wishlist slicing on shared collections, completed OpenAPI 3.1 schemas for `v1.0.3` routes, and localized remaining wishlist UI strings.

## [1.0.2] - 2026-11-11

### Added

- **i18n & SQLAlchemy 2.0 Hardening (C111)**:
  - Standardized sentence-case Polish localization across all admin settings and user profile views.
  - Eliminated legacy SQLAlchemy `session.query()` patterns in favor of canonical `select()` queries.
- **Read-Only Federation Showcase Hub Instance Mode (C112)**:
  - Added `FEDERATION_HEAD_MODE` instance setting and `federation_head` deployment profile.
  - Rendered explicit read-only badges and disabled local item additions while allowing federated catalog exploration.
- **Ownership Reassignment Filtering & Single-Item Deep Link (C113)**:
  - Implemented SQL filtering on `GET /api/admin/ownership/items` by query, format, and collection status.
  - Added `"Reassign Owner"` deep-link button from `/item/[id]` to admin ownership manager.
- **Interactive CLI Setup Wizard & Pre-Sync Verification (C114)**:
  - Implemented `scripts/iqoqo_installer.py` standard-library CLI wizard with 256-bit secret generator, `0600` permission enforcement, and deployment profiles (`standard`, `preview`, `federation_head`).
  - Added standalone `scripts/install.sh` bootstrap installer for curl-pipe installation.
  - Added `--presync-check` readiness validator (`iqopresync`) and Makefile targets (`make install-wizard`, `make presync-check`).
- **Mobile Offline Collection Cache & Notification Deep-Links (C109)**:
  - Implemented read-only local caching of user collection and wishlist snapshots (`frontend/lib/capacitor/offline-cache.ts`).
  - Added offline fallback hydration and `"Offline Mode — Viewing Cached Library"` banner on `/collection`.
  - Added offline duplicate checking in barcode lookup and `/scan`.
  - Resolved `iqoqo://` notification deep links cleanly on native mobile.
  - Purged offline snapshots automatically on logout and server switch.
- **Mobile Store Submission Privacy Manifest & LTS Release Gate (C110)**:
  - Added Apple iOS 17+ privacy manifest `frontend/ios/App/App/PrivacyInfo.xcprivacy` with `NSPrivacyTracking = false` and `CA92.1` for `UserDefaults`.
  - Documented App Store Connect and Google Play Data Safety declaration questionnaires in `docs/STORE_SUBMISSION.md`.
- **Pre-Merge Review Security & Offline Hardening (C114b)**:
  - Closed `FEDERATION_HEAD_MODE` write bypasses in `add_item_by_manifestation` and `add_item` while allowing wishlists.
  - Parameterized `clone.sh` destination PostgreSQL password synchronization via `psql -v`.
  - Restored restrictive permissions (`1777` / `600`) for `data/keys` and federation key files.
  - Protected offline collection cache from being overwritten by filtered search queries and added in-flight mutex to offline queue flushes.
  - Narrowed credential masking heuristic and localized ownership management strings in Polish and English.
- **Prod Rate-Limiter Redis Storage & 429 Lockout Resilience (C114c)**:
  - Removed constructor `storage_uri="memory://"` from `Limiter` in `app/core/limiter.py` so Redis rate limiting configured in `create_app()` takes effect.
  - Enabled standard `X-RateLimit-*` and `Retry-After` headers via `RATELIMIT_HEADERS_ENABLED = True`.
  - Recalibrated default limits to `1000 per hour, 10000 per day` to accommodate SPA and mobile WebView traffic.
  - Exempted CORS `OPTIONS` preflight requests from consuming rate limit quota via `@limiter.request_filter`.
  - Hardened `useProfile()` with `staleTime: 30_000` and prevented HTTP `429`/`5xx` errors from triggering false-logout and infinite redirect loops.
  - Added automated 50-item morning scanning load scenario test asserting zero HTTP 429 lockouts with full CORS OPTIONS preflight exemption.
- **OpenObserve Telemetry Credential Sync, Status Verification & RUM Routing (C114d)**:
  - Stripped surrounding quotes and added `probe_openobserve_auth()` in `scripts/ensure_env_secrets.py` to detect credential drift against `openobserve_data` volume.
  - Added `make monitoring-reset-auth` to safely reset `/data/db` credentials while preserving `/data/stream` parquet telemetry.
  - Upgraded `scripts/iqoqo-status.sh` to run authenticated `POST /api/default/_search` probes and inspect `otel-collector` logs for recent export errors.
  - Resolved containerized `/v1/traces` and `/rum/:path*` rewrites dynamically in `frontend/next.config.ts`, `docker-compose.yml`, and edge/container Nginx proxies.

## [1.0.1] - 2026-11-08

### Added

- **LEGO & Construction Sets FRBRoo Ontology & Format Normalizer (C103)**:
  - Extended `docs/ontology/iqoqo.ttl`, `docs/ontology/iqoqo-shapes.ttl`, `docs/ontology/taxonomy.ttl`, and `shared/format_mappings.yaml` with `MediaCategory.LEGO` (`lego`) mapped to FRBRoo `F16_Container_Work` and `F3_Manifestation_Product_Type`.
  - Added canonical LEGO formats (`standard_set`, `ucs_collector_set`, `technic_set`, `modular_building`) and properties (`piece_count`, `minifig_count`, `set_number`, `theme`, `age_range`, and Item-level `build_status`: `sealed | built | incomplete | parted_out`).

- **Rebrickable LEGO Ingestion & UI Projections (C104)**:
  - Implemented SSRF-safe `app/utils/rebrickable.py` with Fernet-encrypted `REBRICKABLE_API_KEY` support in `InstanceSettings` and outbound telemetry.
  - Added `LegoLookupStrategy` (`app/strategies/lego.py`) supporting direct LEGO Set Number (`10318` / `10318-1`) and EAN/UPC barcode resolution.
  - Added LEGO metadata display projections (`app/core/meta_display.py`, `frontend/lib/meta.ts`), collection facets, and physical `build_status` controls.

- **Allegro Retail Catalog Fallback for LEGO Barcodes & Searches (C108b)**:
  - Extended `app/utils/allegro.py` (`_extract_allegro_parameters`) to extract LEGO set numbers (`Numer produktu`, `Numer zestawu`, 4–6 digit `Kod producenta`), piece counts (`Liczba elementów`, `Liczba klocków`), and themes (`Seria`, `Linia`) from Polish/European retail catalog listings.
  - Upgraded `LegoLookupStrategy.lookup()` and `lookup_candidates()` to fall back to Allegro when Rebrickable is unconfigured or does not index a European EAN-13 barcode (`570201...`), with secondary Rebrickable enrichment when a set number is discovered.
  - Enabled automatic LEGO strategy routing for official LEGO Group GS1 barcodes (`570201xxxxxxx`).

- **Cartographic Maps & Map Supplements (C105)**:
  - Extended FRBR ontology (`docs/ontology/iqoqo.ttl`, `docs/ontology/iqoqo-shapes.ttl`, `docs/ontology/taxonomy.ttl`) with standalone `cartographic_map` and `atlas` formats under `text`, `iqoqo:mapScale`, `iqoqo:mapProjection`, and `iqoqo:hasMapAttachment` linking to `iqoqo:MapAttachment` (`frbroo:R15_has_part`).
  - Added physical item exemplar tracking for map completeness via `iqoqo:mapInsertPresent` on `Item` (`F5`).
  - Implemented map attachment endpoints (`GET`, `POST`, `DELETE /manifestations/<id>/map-attachments`) with validated multipart image uploads, secure filename sanitization, and structured metadata.
  - Added physical item update support for `map_insert_present` on `PUT / PATCH /items/<id>`.
  - Extended metadata display projection (`app/core/meta_display.py` and `frontend/lib/meta.ts`) and RDF export (`app/core/frbr_service.py`) emitting full cartographic properties and `schema:Map` mapping.

- **Interactive Map Viewer & Collection Gallery Filter (C106)**:
  - Created `<MapViewerModal />` dialog supporting smooth zoom (`1x`–`5x`), pan/touch drag, 90-degree rotation, view reset, and multi-map navigation controls.
  - Added cartographic metadata section and map attachment cards in item detail tabs with "Inspect Map" button and map attachment upload dialog.
  - Implemented physical item `map_insert_present` toggle in `EditItemDialog`.
  - Added `has_map` query parameter and SQL filter support in `CatalogFilterBuilder` and `SearchService` (manifestation- and item-rooted queries).
  - Exposed `"Includes Map"` checkbox and filter chip in collection sidebar and filter bar with complete English and Polish localizations.

- **Requesting New Media Type Collector-to-Custodian Workflow (C107, C108)**:
  - Extended `EscalationRequest` (`app/db/social.py`, `app/api/social.py`) with `request_type="new_media_type"`, nullable `work_id`/`manifestation_id`, and structured ontology proposal validation (`proposed_category`, `proposed_format`, `parent_frbr_class`, `sample_identifier`, `rationale`).
  - Built `<RequestNewTypeModal />` wired into the Scanner bottom sheet, Manual Entry form, and `/help` header, paired with structured Custodian triage badges in `/admin/content` (`escalation-queue.tsx`).

- **Federation Peering Directionality & Bilateral Capabilities Matrix (C102)**:
  - Enhanced `frontend/components/admin/federation-instances.tsx` and `/help` with an interactive Peering Directionality & Effective Capabilities Matrix clarifying unilateral outbound trust vs. bilateral (reciprocal) peering for metadata sync, custodian review queue, friend follows, and cross-instance loans.

- **Security Hardening, FRBR Boundaries & Release Review Remediation (C108c)**:
  - Sanitized map attachment URLs against SSRF/XSS, generated collision-proof filenames with attachment UUIDs, added audit logging (`EntityAuditLog`), and enforced length/count bounds (`C-01`).
  - Guarded Rebrickable set lookups against path traversal via strict regex validation, URL-encoding, bounded theme cache (512 items), and eliminated search N+1 HTTP calls (`C-02`).
  - Hardened LEGO FRBR ingestion with deduplication by barcode/set number, populated first-class Manifestation columns, made set number extraction year-safe (`1990..2035` filter), and prioritized LEGO GS1 barcodes (`570201xxxxxxx`) over default book category (`C-03`).
  - Fixed LEGO Item-level update FRBR boundary violation (F5 copy-specific attributes like `build_status`, `missing_pieces_count` stored strictly in `item.meta`, stripped before manifestation updates) (`C-04`).
  - Replaced offset pagination with keyset pagination in AI cover repair script (`scripts/verify_ai_cover_bindings.py`) and guarded interactive TTY execution in `Makefile` (`M-01`).
  - Added unknown format placeholders for LEGO, Board Game, Puzzle, and Audiobook in `FormatNormalizer` (`M-02`).
  - Added suggested properties bounds validation, `F3_Manifestation_Product_Type` parent class support, rate limiting (10/min), and SQL pagination to escalation endpoints (`M-03`).
  - Anchored federation host matching to exact parsed hostnames and fixed untrusted peer reciprocity (`M-04`).
  - Added Rebrickable API key status tracking in `GET /api/system/status` and `scripts/iqoqo-status.sh` (`M-05`).
  - Synchronized OpenAPI 3.1 specification components with LEGO/board game/puzzle expression content types, map attachments, and escalation schemas (`M-06`).
  - Added `has_map` facet filtering in data manager, map attachment deletion UI, and map viewer keyboard shortcuts (`M-07`).

### Changed

- **In-Product Help Center Documentation (`frontend/lib/help-articles.ts`)**:
  - Updated `frbr-hierarchy`, `camera-to-catalog`, and `curators-handbook` in both English (`en`) and Polish (`pl`) with full guides for LEGO sets, Rebrickable + Allegro barcode resolution, standalone vs. attached Cartographic Maps, interactive `<MapViewerModal />`, and proposing/triaging new media types (`NEW_MEDIA_TYPE`).

### Fixed

- **Post-Migration AI Cover Manifestation Binding Audit & Repair (C101)**:
  - Added `scripts/verify_ai_cover_bindings.py` and `make fix-ai-covers` to detect, unbind, and re-queue AI-generated covers (`_gemini.jpg`, `_openai.jpg`, `_localsd.jpg`) attached to mismatched manifestations after database migration.

- **DB-Backed Lookup Credential Resolution & `make status` Visibility (C101b)**:
  - Fixed `ConfigService.get()` (`app/core/config_service.py`) so `None` attributes on `Config` never shadow `os.environ`, stripped surrounding quotes from sensitive string credentials in `app/db/settings.py`, and wired `discogs.py`, `tmdb.py`, `upc.py`, `igdb.py`, `bgg.py`, `vision.py`, `llm_covers.py`, and `scripts/allegro_auth.py` to resolve encrypted credentials from `InstanceSettings`.
  - Updated `GET /api/system/status` and `scripts/iqoqo-status.sh` (`make status`) to report DB-backed provider credentials (`db` vs `env`) accurately.

- **Scanner Quick-Lookup LEGO Format Preservation & Normalization (C108b)**:
  - Fixed `formatToApiParam()` in `frontend/app/scan/page.tsx` and `_normalize_preview_meta()` in `app/api/scanner.py` so scanning or looking up a LEGO barcode with the LEGO icon selected preserves `?format=lego` and normalizes to `standard_set` (`Expression.content_type = "lego"`) instead of defaulting to `book`.

## [1.0.0] - 2026-11-04

### Added

- **Native Android & iOS Mobile Ecosystem (C95–C99)**:
  - Integrated Capacitor 7 native shells with dedicated, version-controlled `frontend/android/` and `frontend/ios/` projects.
  - Implemented zero-URL-rewrite Next.js static export (`CAPACITOR_BUILD=true`) preserving all canonical FRBR dynamic path routes (`/item/[id]`, `/manifestation/[id]`, `/work/[id]`, `/expression/[id]`, `/u/[username]`, `/share/[token]`, `/help/[slug]`) via `generateStaticParams()` placeholder shells and client `useResolvedRouteParam()`.
  - Upgraded mobile bottom navigation to 5 persistent tabs (`Home`, `Scan`, `Collection`, `Search`, `Profile` / `Sign In`) with drawer-focus global library search and top-right avatar menu for settings/server controls.
  - Built Home Assistant-style native Server Selector (`ServerSelector`, `OnboardingGuard`) verifying `/api/health` and `/api/auth/providers` across self-hosted and cloud instances, supporting seamless multi-instance switching.
  - Implemented hardware-backed encrypted mobile credential storage using `@capacitor-community/secure-storage` (iOS Keychain / Android EncryptedSharedPreferences) for JWTs and `iqo_*` Personal Access Tokens, paired with `@capacitor/preferences` for instance URLs.
  - Added native Sign in with Apple with linear Alembic migration `v1_0_0_add_apple_id_to_users` and mobile Google OAuth pass-through with pure HTTP 302 redirects (**zero HTML in Flask**), branded frontend `/auth-exchange`, and `iqoqo://auth-exchange` deep-link routing.
  - Supported mobile TOTP 2FA challenge resolution and Personal Access Token native authentication.
  - Added native scanner hardware bridge with camera permissions, torch toggle, tactile `@capacitor/haptics` confirmation, continuous shelf cataloging `BatchScanToggle`, and unified quick-lookup search input on `/scan` reducing manual item ingestion to $\le 3$ clicks.
  - Added native mobile share sheet integration (`@capacitor/share`).
  - Created automated headless Ubuntu Android SDK & emulator setup scripts (`scripts/setup-android-sdk.sh`, `scripts/setup-android-emulator.sh`) and multi-platform GitHub CI (`.github/workflows/mobile-build.yml`) building debug `.apk`, release `.aab`, and unsigned macOS Xcode `.ipa`/`.xcarchive`.
  - Authored comprehensive mobile sideloading and platform target guides in `docs/MOBILE_SIDELOAD.md` and `docs/MOBILE_TARGETS.md`.

- **Google OAuth Admin Settings UI (C94x / C97b)**:
  - Added secret-masked, toggle-revealed Google OAuth client credentials management in `frontend/components/admin/instance-settings.tsx`.
  - Enabled dynamic encrypted persistence in `InstanceSettings` via `PUT /api/admin/settings` with immediate reflection across auth providers without server restarts.

- **AI Skills Architecture Reorganization & v1.0.x Harmonization (C100)**:
  - Created dedicated `.agent/skills/mobile-capacitor-expert/SKILL.md` covering mobile engineering workflows.
  - Retired `.agent/skills/cloud-backup-setup/` and consolidated S3/rclone runbooks into `.agent/skills/devops-observability-expert/SKILL.md`.
  - Refactored `.agent/skills/planning-expert/SKILL.md` into OpenSpec PRD & Release Stream Architect.
  - Synchronized `Current State` (v0.9.4 complete through C94) and `Upcoming` (v1.0.0 through v1.0.2) across all 13 persona skills and 10 Gemini Gems.
  - Authored `tests/test_ai_skills_integrity.py` testing skill frontmatter and roadmap context synchronization.

### Changed

- Replaced mobile bottom navigation `Login` tab with `Search` drawer trigger.
- Fixed circular loading spinner aspect ratio and SVG clipping across mobile viewports.
- Enhanced landing page hero CTA visual hierarchy and item card author touch-target sizing ($\ge 44\text{px}$).

### Fixed

- Branded native iOS AppIcon (1024x1024) and universal Splash screens with official iqoqo logo and added `make mobile-icons` asset generator.
- Resolved dynamic route navigation and Next.js flight data resolution failure on iOS native shell via custom `NextJSRouter` in `ViewController`.
- Added automated Android and iOS route parity tests (`tests/test_mobile_readiness.py`, `frontend/__tests__/lib/capacitor/mobile-routing-parity.test.ts`) and updated `mobile-capacitor-expert` skill guidelines for native shells and web UI soft-sync to prevent future drift.
- Resolved Dependabot security vulnerabilities across python backend and frontend dependencies.
- **Mobile Share URLs & External RSS Feed Routing**:
  - Replaced hardcoded `window.location.origin` / `localhost` references in `ShareCollectionDialog`, `ShareButton`, and `FreshArrivals` with `resolvePublicUrl(path)` dynamic resolution against active instance URL (`getSyncInstanceUrl()`).
  - Added native external browser routing (`@capacitor/browser`) for RSS feeds (`/api/public/feed.xml`) and external share links on mobile devices, preventing WebView crashes.
  - Added reusable `PublicFeedButton` on shared collection pages (`/share/[token]`).
- **Shared Collection Search Filtering**:
  - Fixed search clause builder in `app/api/public_items.py` and `app/core/search_service.py` to match barcode, UPC, catalog number, diacritic-normalized titles, and contributor names across shared collections.
- **Scanner ISBN Resolution & Biblioteka Narodowa Fallback**:
  - Added National Library of Poland (Biblioteka Narodowa, `data.bn.org.pl`) API integration as an authoritative fallback for Polish ISBNs (`978-83-...` / `979-83-...`).
  - Loaded Google Books API key from `ConfigService` / encrypted `InstanceSettings` in addition to environment variables to prevent HTTP 429 quota exhaustion.
- **Allegro Parameter Extraction & "Undefined" Author Repair**:
  - Extracted rich parameter structures (`Autor`, `Autorzy`, `Wykonawca`, `Twórca`, `Reżyser`, `Wydawnictwo`, clean `Tytuł`, `Rok wydania`) in `app/utils/allegro.py` for Allegro products and offers.
  - Added FRBR author resolution fallback in `app/api/manifestations.py` to display manifestation parameters and contributor names when `work.meta["authors"]` is empty.
  - Enhanced `scripts/repair_frbr_authors.py` to backfill missing authors from attached manifestations' `raw_payload["parameters"]` and committed repairs for all existing catalog items.
- **Mobile Auth Security, CORS & Token Isolation (C100d)**:
  - Verified Apple `id_token` RS256 signatures against Apple JWKS endpoints, enforced URLSafeTimedSerializer OAuth state, and eliminated long-lived JWT leakage over mobile redirects with single-use `OAuthExchangeCode` (`?code=...`).
  - Isolated credentialed CORS origins, enforced `withCredentials = false` on native Capacitor app clients, scrubbed protocol-relative (`//`) open redirects, and ensured mobile logout revokes tokens in `TokenBlocklist`.
- **Non-Destructive FRBR Author Repair & Shared Search Hardening (C100e)**:
  - Preserved non-author `WorkContribution` roles (`director`, `translator`, etc.) during author repair, added relational contributor fallback in manifestation display, and secured admin author maintenance with `EntityAuditLog`.
  - Pushed hidden-item exclusion into PostgreSQL FTS before `LIMIT`, normalized multi-status shared wishlist filters, and bounded ISBN provider timeouts with outbound telemetry.
- **Client-Hydrated Mobile Shells, Scanner Race Guards & Build Hardening (C100f)**:
  - Added client-hydrated shells `SharedCollectionClient` and `PublicProfileClient` for `/share/[token]` and `/u/[username]` on native mobile shells.
  - Added static placeholder guards preventing `/api/items/NaN` fetches during static export and wrapped fallback cover URLs in `getCoverUrl()`.
  - Added synchronous in-flight barcode locking in continuous batch scanner and resolved covers against active instance URL in `SuccessCard`.
  - Disabled Android cloud backup, raised `minSdkVersion` to 26, removed deprecated `armv7` slice from iOS plist, and sanitized build setup scripts.

## [0.9.4] - 2026-10-31

### Added

- **Pre-Merge Hardening, ActivityPub Lifecycle & WebFinger Robustness (C94)**:
  - Scoped inbound ActivityPub `Follow` activity queries in `app/core/friend_service.py` to target user actor IRIs and pending actor URIs, preventing cross-user inbound follow theft.
  - Implemented outbound ActivityPub `Reject(Follow)` and `Undo(Follow)` activity delivery on friend rejection and removal in `app/core/friend_service.py` and `app/core/federation_dispatch.py`.
  - Sanitized WebFinger SQL lookup queries against wildcard injection, prioritized exact `public_username` matches over unconsented email prefixes, and appended `@domain` on fallback discovery queries in `app/api/federation.py` and `app/core/friend_service.py`.
  - Hardened inbound `Accept` and `Reject` actor IRI checks in `app/core/federation_handlers.py` to require anchored `/u/<user_uuid>` suffix or canonical IRI matches, and hid notification action buttons on auto-accepted requests in `frontend/components/dashboard/notification-center.tsx`.
  - Synchronized dual-origin Playwright E2E placeholder expectations in `federation_pair_live.spec.ts` and `federation_matrix_workflows.spec.ts` with localized templates.
  - Normalized target domains before block checks, made RSA keypair generation idempotent against existing disk keys, rolled back transactions on key synchronization exceptions, normalized migration downgrade constraints, and safeguarded archive tar extraction in `scripts/restore.sh`.

- **REST API Test Coverage Hardening across Edge Boundaries (C93)**:
  - Authored comprehensive test suites closing test coverage gaps across residual REST endpoints in `v0.9.4`.
  - Added user library streaming export integration tests in `tests/test_streaming_export.py` verifying authenticated streaming across `json-ld`, `turtle`, `nt`, and `json`, 400 rejection for invalid formats, and 401 unauthenticated guard.
  - Added email verification resend tests in `tests/test_account_deletion.py` verifying 200 delivery dispatch, 3/hour account-scoped rate limiting (429), already-verified response, and 503 mail relay failure handling.
  - Added borrower loan status tests in `tests/test_api_items_lending.py` verifying requester active loan request serialization and null data when unrequested.
  - Added Linked Open Data admin stats and cleanup tests in `tests/test_lod_linking_api.py` verifying 403 for non-curator/admin users, 200 stats dictionary breakdown, and dry-run cleanup task execution.
  - Added static gallery asset traversal security tests in `tests/test_api.py` verifying legitimate asset serving and path traversal (`../`) rejection.

- **Orthogonal Federation Combinatorial Matrix & Multi-Origin E2E Suite (C92)**:
  - Authored comprehensive parametrized two-instance pytest test suite `tests/test_federation_combinatorial_matrix.py` verifying 92 cases across 4 orthogonal dimensions: 16 bilateral/asymmetric peering topologies ($T_{A \to B} \times T_{B \to A}$), 24 user consent and auto-acceptance combinations, 40 directional social follow and crossover states, and 12 resource visibility levels (`private`, `friends_only`, `shared`, `public`).
  - Authored zero-mock dual-origin Playwright E2E suite `frontend/__tests__/e2e/federation_matrix_workflows.spec.ts` exercising live bilateral trust, asymmetric approval, blocked instance isolation, and friends-only resource boundaries.
  - Hardened `send_friend_request` in `app/core/friend_service.py` to return HTTP 409 when a federated friend relationship already exists, preventing duplicate silent requests.
  - Updated `scripts/iqopretest.sh` to automatically reset secondary peer database volumes during paired staging clone operations, ensuring reproducible test states.

- **Federation Notification Actions & Worker Hardening (C91)**:
  - Added deep-link routing for `follow_request` notifications to `/profile?tab=incoming#friends` in `frontend/components/dashboard/notification-center.tsx`.
  - Added requester username, display name, and origin domain formatting to in-app notification payloads in `app/core/federation_handlers.py`.
  - Added inline Accept and Reject action buttons for incoming friend and follow requests directly inside `NotificationCenter` popover, resolving `fed:<id>` and local friendships via `/api/profile/friends/<id>/respond`.
  - Added bilingual localization for inline notification actions in `frontend/messages/en.json` and `frontend/messages/pl.json`.
  - Added `ADMIN_EMAIL` and `ADMIN_PASSWORD` environment variables to `peer-worker` service in `docker-compose.federation-preview.yml`, preventing Celery worker startup crash loops.

- **Dual-Backend Cloud Backup & Federation Key Preservation (C88)**:
  - Preserved dual-backend `S3_BACKEND=auto|rclone|s3` host backups in `scripts/cloud_backup.sh` supporting 40+ storage providers via `rclone` (Dropbox, Google Drive, OneDrive, WebDAV, SFTP) alongside native `boto3` S3 object storage.
  - Added `data/federation_keys` (`server.pem` instance RSA private key) to `ASSET_PATHS` in `scripts/cloud_backup.sh` so remote peer cryptographic pinning survives disaster recovery.
  - Authored `scripts/restore.sh` disaster-recovery restore workflow verifying SQL dump integrity, restoring PostgreSQL database schemas, and enforcing `0700`/`0600` permissions on restored federation keys.
  - Expanded `tests/bash/cloud_backup.bats` to 38 test cases covering federation key archiving, restore validation, and permissions enforcement.
  - Updated `docs/BACKUPS.md` with disaster-recovery restore guide.
- **v0.9.x Final Review & Mobile Readiness Gate (C90)**:
  - Authored `tests/test_ontology_validation.py` verifying runtime expansion guards (`validate_work_not_expansion_aggregated`, `validate_container_not_linked_as_expansion`) mirroring SHACL `ExpansionWorkShape`.
  - Authored `tests/test_federation_guard.py` verifying `@federation_required` and `is_federation_enabled`.
  - Authored `tests/test_search_types.py` verifying dialect-aware `SearchVector` compilation on PostgreSQL (`TSVECTOR`) and SQLite (`TEXT`).
  - Authored `frontend/__tests__/app/admin/lending.test.tsx` verifying custodian loan coordination and mutations on `/admin/lending`.
  - Authored component unit tests for `frontend/components/item/item-timeline.tsx` (provenance events and virtual item boundary), `frontend/components/social/star-rating.tsx` (interactive star rating and hover preview), and `frontend/components/admin/relation-management-dialog.tsx` (reassign, merge, and split workflows).
  - Authored operational script test suite `tests/test_operational_scripts.py` covering cover pipeline scheduling in `scripts/archive_orphans.py`, circuit-breaker batch processing in `scripts/generate_ai_covers.py`, and URL security/integrity verification in `scripts/init_geonames_db.py`.
  - Authored `tests/test_mobile_readiness.py` verifying NodeInfo 2.1 protocol links, auth providers discovery, and CORS preflight for upcoming v1.0.0 Capacitor apps.
  - Authored comprehensive federation architecture document `docs/FEDERATION.md` and finalized `docs/API.md`, `docs/SECURITY.md`, and `docs/OPERATIONS.md`.
- **Live Dual-Origin Federation E2E Suite & Automation Harness (C89b)**:
  - Added dual-origin live Playwright E2E suite `frontend/__tests__/e2e/federation_pair_live.spec.ts` exercising cross-instance trust graph peering, profile federation consent, social follow handshake, connected library directory, and ActivityPub loan/custody workflows across live paired application stacks.
  - Added `frontend/__tests__/e2e/help_hub_workflow.spec.ts` testing Help Hub guide discovery, markdown article rendering, and bilingual English/Polish switching.
  - Added `test-e2e-federation` target to `Makefile` and `test-federation-pair-e2e` CI job to `.github/workflows/quality.yml`.
  - Added CLI argument parsing, fixture seeding, and health verification in `scripts/verify_federation_preview.sh` with dedicated BATS test suite `tests/bash/verify_federation_preview.bats`.
- **Domain Migration to iqoqo.kruk.cc & Cloudflare Agent Rules (C89)**:
  - Migrated production deployment URLs and base entity IRI templates in `.env.example`, `docker-compose.yml`, and `deploy/otel-collector-*.yaml` to `iqoqo.kruk.cc`.
  - Added WebFinger migration domain aliasing in `app/api/federation.py` supporting concurrent resolution of `@user@iqoqo.kruk.cc` and `@user@iqoqo.cc`.
  - Codified Cloudflare WAF and Bot Management bypass rules in `deploy/cloudflare-semantic-federation-rules.md` allowing automated machine-to-machine traffic for ActivityPub, WebFinger, NodeInfo, and Linked Open Data crawlers.
  - Authored automated rule verification script `scripts/verify_cloudflare_rules.sh` with BATS syntax testing in `tests/bash/scripts_syntax.bats`.
- **Auxiliary Test Suites & Shell Script Syntax Guardrails (C87c)**:
  - Added BATS syntax validation (`bash -n`) in `tests/bash/scripts_syntax.bats` covering `scripts/iqopretest.sh`, `scripts/verify_federation_preview.sh`, and `deploy/wait-for-postgres.sh`.
  - Added unit test suite `tests/test_verify_http_signature.py` covering CLI argument parsing, SHA-256 Digest header verification, signing string assembly, clock-skew rejection, and RSA-SHA256 signature verification.
  - Added component unit tests `frontend/__tests__/components/cookie-consent.test.tsx` and `frontend/__tests__/components/mode-toggle.test.tsx` covering localStorage consent lifecycle and accessible theme switching.
- **Per-User Follow Auto-Acceptance & Federation Consent (C89c)**:
  - Added `auto_accept_follows` boolean column to `FederationConsent` model and schema via linear Alembic migration `v0_9_4_fed_trust_autoaccept`.
  - Added user toggle "Auto-Accept Follow Requests from Trusted Peers" on `/profile` federation settings, deprecating instance-wide auto-acceptance.
  - Added resilient Celery `RuntimeError` fallback in `submit_task` (`app/core/tasks.py`) so ActivityPub inbox operations gracefully execute synchronously if the task broker is unreachable.

### Changed

- **Federation Peering Trust Simplification (C89c)**:
  - Simplified instance trust model into 3 distinct tiers: `trusted`, `untrusted`, and `blocked` (merging legacy `pending` into `untrusted`).
  - Removed redundant "Pending Review" badge in Admin Peering dashboard and replaced technical peering banner with a plain-language explanation of trust tiers across catalog synchronization, friend requests, and lending.

### Fixed

- **Federated Friend Resolution & Profile Visibility (C89c)**:
  - Fixed WebFinger lookup and friend request dispatch to parse `@user@instance` handles with `.rsplit("@", 1)` and support username, full email, or email local-part resolution.
  - Fixed `PUT /api/profile/` rejecting `"friends_only"` and `"shared"` visibility options.
  - Removed dead "Public Profile" link from navigation bar dropdown and forwarded authenticated cookies in `/u/[username]` SSR.

## [0.9.3] - 2026-10-28

### Added

- **Review Enhancements & Deferred Items (C83e)**:
  - Friend-scoped facet statistics on `GET /api/stats/facets?scope=friends` aggregating confirmed friends' visible items (`public`, `friends_only`, `shared`, `is_hidden=False`).
  - Graceful degradation banner and local instance metadata on `/federation/directory` when S2S federation is disabled (`FEDERATION_ENABLED=False`).
  - Social and custody provenance serialization in `ExportService.export_rdf()` emitting `foaf:knows` for mutual friends and `iqoqo:custodyHolder` for public loans.
  - Rate limiting on notification endpoints (`GET /api/v1/notifications`, `PATCH /api/v1/notifications/read`, `POST /api/v1/notifications/read-all`) via `@limiter.limit("60 per minute")`.
  - Comprehensive English and Polish localization parity for `Notifications`, `FeedbackPage`, `Profile`, and `FederationDirectory`.
- **Async Transition Ingestion & Background FTS Re-indexing (C84)**: Decoupled PostgreSQL full-text search `tsvector` recomputations from synchronous HTTP writes by enqueuing entity updates into a Redis debounce queue coalesced across 5-second windows and processed via Celery background task `batch_fts_reindex`. Implemented Server-Sent Events (SSE) transition stream on `GET /api/v1/events/stream` and wired frontend `TransitionEventsListener` to invalidate TanStack Query caches reactively on transition completion without client polling (`async-transitions-and-fts-reindexing-v093`).
- **Personal Access Tokens (PATs) & TOTP 2FA Authentication (C85)**: Added Personal Access Tokens with `iqo_` prefix, SHA-256 one-way hashing, and scoped authorization (`read:catalog`, `write:catalog`, `admin`, `*`) across API endpoints with SQL pagination and revocation tracking. Added TOTP two-factor authentication via `pyotp` with Fernet-encrypted secret storage, 8 single-use recovery codes, QR code provisioning, login challenge validation with `mfa_required=True`, and management components (`PatManagement`, `TotpSetup`) on `/profile` (`auth-personal-access-tokens-and-totp-v093`).
- **BoardGameGeek Migration & Twitch/IGDB Verification (C86)**: Migrated `app/utils/bgg.py` and `app/strategies/boardgame.py` to `boardgamegeek` client with safe `defusedxml` parsing, exponential backoff retries on HTTP 429 Too Many Requests, and OpenTelemetry outbound tracing spans. Added 4-state health reporting (`DISABLED`, `CONFIGURED_VALID`, `EXPIRED_NEEDS_REFRESH`, `AUTH_ERROR`) for Twitch/IGDB in `app/utils/igdb.py` and `GET /api/system/status`, and integrated Twitch/IGDB and BoardGameGeek status reporting into `scripts/iqoqo-status.sh` (`bgg2-migration-and-twitch-igdb-verification-v093`).
- **OpenAPI 3.1 Complete Contract & AI Skills (C87)**: Upgraded `app/api/docs.py` to OpenAPI 3.1.0 standard covering 100% of application routes, with complete security schemes (`BearerAuth`, `PersonalAccessToken`, `DeployToken`) and FRBR entity component schemas. Added zero-drift parameter contract testing in `tests/test_openapi_contract_completeness.py`. Delivered `.agents/skills/federation-interop-tester/SKILL.md` (with `scripts/verify_http_signature.py`), `.agents/skills/openapi-contract-auditor/SKILL.md`, and published the Gemini Custom Gem template and Action schema in `docs/gems/iqoqo-librarian-gem.md` (`openapi-31-complete-contract-and-ai-skills-v093`).

### Changed

- **Dependency Security Updates**: Resolved 18 open Dependabot alerts across root and frontend workspaces: updated `next` (16.3.8 -> 16.4.3, addressing SVG image optimization and cache RCEs), `zod` (^4.3.6 -> ^4.6.6), `happy-dom` (^20.8.9 -> ^21.0.4), `markdownlint-cli2` (^0.23.3 -> ^0.24.0, resolving transitive `markdown-it` 15.0.3), and refreshed lockfiles for `fast-uri` (>= 3.1.9) and `undici` (>= 7.30.1).

### Fixed

- **Federated Friend Request Segregation & Peering Guidance (C87f)**:
  - Fixed direction inversion in `app/core/friend_service.py` where outbound federated friend requests were listed as incoming requests with Accept/Reject actions; cross-referenced outbound `FederationActivity` logs (`direction="outbound"`, `activity_type="Follow"`) to correctly list outbound requests under `outgoing` with a Cancel button.
  - Guarded `respond_friend_request` to reject self-responses to outbound follow requests with HTTP 400.
  - Added reciprocal peering guidance callout banner and domain caption to `frontend/components/admin/federation-instances.tsx` explaining unilateral ActivityPub peering and auto-accept trust requirements.
  - Added user hint to `frontend/components/profile/friends-card.tsx` on recipient federated profile consent requirements, with English and Polish translations.
  - Guarded with unit tests in `tests/test_friend_service.py`, component tests in `friends-card.test.tsx` and `federation-instances.test.tsx`, and Playwright E2E coverage in `federated_friend_request.spec.ts`.
- **Take 3 Principal Review Remediation & Concurrency Hardening (C87e)**:
  - Switched Gunicorn to `gthread --threads 8` in `docker-compose.yml`, clamped SSE stream `timeout <= 20s`, reused pooled Redis connections, and gated `TransitionEventsListener` on authenticated sessions to prevent worker starvation and `SIGABRT` timeouts.
  - Implemented real PostgreSQL `Work.search_vector` (`to_tsvector`) SQL recomputations in `batch_fts_reindex` with Redis `NX EX` debounce locks, `threading.Lock`, and owner-scoped `fts_reindexed` events.
  - Hardened BFF `X-Forwarded-Host` parsing via strict WHATWG `URL` parsing in `/api/auth-exchange` to eliminate open redirect vectors.
  - Enforced `clean_instance_domain` port-preserving lookups across ActivityPub inbox and mutation handlers; required conjunction of `FEDERATION_AUTO_ACCEPT_FOLLOWS=True` and `TrustLevel.TRUSTED` for follow auto-acceptance; and computed DER-derived `SubjectPublicKeyInfo` SHA-256 fingerprints in `compute_pem_fingerprint`.
  - Removed raw `?token=` query-string credential extraction from `/api/v1/events/stream`; throttled `last_used_at` updates and enforced PAT scopes in `optional_auth`; and blocked RFC 6238 TOTP replay within 90-second windows with audit logging.
  - Bounded `ExportService.export_rdf()` with `joinedload(Item.borrower)` and batch chunking; pinned `boardgamegeek>=0.13.0` with capped `Retry-After <= 10s`; and resolved OpenAPI 3.1 parameter and schema contract drift.
- **Federation Trust Graph, Settings RBAC & Instance Actor Hardening (C87d)**:
  - Eliminated follow request auto-acceptance bypass: `handle_follow` strictly holds inbound `Follow` activities in `pending` status unless `FEDERATION_AUTO_ACCEPT_FOLLOWS` is explicitly enabled in configuration or environment.
  - Hardened Federation Settings RBAC: `GET /api/v1/admin/settings?category=federation` surfaces authoritative values and origins; `PUT /api/v1/admin/settings` fails closed on unrecognized keys (HTTP 400), enforces `config:federation` permission (HTTP 403), rejects privileged `FEDERATION_DEFAULT_TRUST="trusted"` (HTTP 400), and records setting changes in `EntityAuditLog`.
  - Closed domain normalization blocklist bypass: normalized domains with explicit ports (`domain:8443`) uniformly across discovery, actor caching, and handler lookups; clamped safe default trust strictly to non-privileged levels (`untrusted`, `pending`).
  - Screened public directory: filtered non-routable hostnames (`web:5000`, `peer-web:5000`, loopbacks, RFC1918) from `GET /api/federation/directory`.
  - Removed insecure hardcoded fallback Fernet secret from `app/core/federation_keys.py`, raising `RuntimeError` when `SECRET_KEY` is unconfigured.
  - Implemented side-effect-free Instance Application Actor (`GET /api/federation/actor`, returning 404 when unprovisioned), provisioned idempotently via `scripts/init_auth.py` and authenticated `POST /api/v1/admin/federation/key-fingerprint/provision`.
  - Added bodyless outbound HTTP Signature signing (`(request-target) host date`) for Authorized Fetch support, advertised `metadata.instance_actor` in NodeInfo 2.1, and cached remote peer `Application` actors in `FederationActor` to display DER-derived `SHA256:...` `key_fingerprint` strings in the Admin Federation UI without N+1 queries.
  - SRE & preview hardening: mounted persistent `peer_data` volume in `docker-compose.federation-preview.yml`, cleaned up synthetic smoke test rows in `scripts/verify_federation_preview.sh` via `try ... finally`, and documented out-of-band fingerprint verification in `federation-manual-testing-walkthrough.md`.
- **Pre-Release Critical Fixes & Security Hardening (C87b)**:
  - Wrapped Server-Sent Events (SSE) generators and test client responses in `tests/test_sse_events.py` with explicit `.close()` calls in `try...finally` blocks to prevent unhandled Flask context tear-downs and `LookupError: <ContextVar name='flask.app_ctx'>` across subsequent test setups.
  - Blocked `read:catalog` Personal Access Tokens from accessing `@admin_required` and `@admin_or_custodian_required` routes; required session tokens (`iqo_*` PATs rejected with 403) for token and 2FA management (`/api/auth/tokens*`, `/api/auth/2fa/*`).
  - Prevented 2FA secret overwrites in `POST /api/auth/2fa/enroll` when 2FA is already active (`400 Bad Request`), and enforced role verification on `"admin"` / `"*"` scope requests in `create_token`.
  - Added MFA challenge step to `frontend/app/login/page.tsx` with English/Polish translations and Playwright E2E coverage (`pat_and_totp_workflow.spec.ts`).
  - Isolated Server-Sent Events (SSE) transition stream (`GET /api/v1/events/stream`) by `user_id` to prevent cross-tenant leakage of private item/custody events; clamped timeout bounds; ensured Redis cleanup; and expanded frontend `TransitionEventsListener` invalidations.
  - Aligned Linked Open Data Item IRIs to `/items/{id}` (plural), repaired `borrower` lookups and visibility guards in `ExportService.build_batch_rdf_graph`, and filtered `User.visibility == "public"` in `get_public_user_followers`.
  - Preserved `"all"` / `"global"` scope in Collection faceted navigation (`frontend/app/collection/page.tsx`), and restricted active Twitch OAuth probing (`GET /api/system/status?probe=true`) to administrators.

## [0.9.2] - 2026-10-23

### Added

- **Friends-Only Visibility & Unified Social Library (C83c)**: Added three-tier visibility (`private`, `friends_only`, `public`) on `User` and `Item` entities, bidirectional mutual friends graph (`social.user_friendships`), Friends card on `/profile`, per-item visibility overrides in `EditItemDialog`, and `Friends` scope filtering in Collection and Dashboard views (`friends-only-visibility-and-social-library-v092`).
- **Pre-Release Critical Fixes & Hardening (C83d)**: Fixed `FederationActor` attribute lookups (`.username`, `.actor_uri`, `.display_name`) and dual-table `fed:` ID disambiguation in `friend_service.py`; fixed `item.owner_id` (replacing `item.user_id`) and `/item/{item.id}` notification `target_iri` in `lending.py` & `federation_handlers.py`; enforced borrower item visibility and friend authorization checks on loans; set non-loginable `password_hash` sentinel on `@federated.local` shadow `User` rows; safeguarded federated `Accept`/`Reject` dispatch; emitted in-app notifications on loan `Accept`/`Reject`; scoped `_get_sparql_items` to confirmed friends without N+1 queries; made `probe_registered_instances` thread-safe; synchronized `Item.is_hidden` and `visibility`; scoped search `q` to friends; hardened `check_inventory`, `get_public_items`, and `serialize_user_collection_to_rdf`; and enabled `?tab=` deep-linking on `/feedback` (`v092-pre-release-critical-fixes`).
- **Connected Libraries Directory & In-App Documentation Hub (C83b)**: Added public federated directory API (`GET /api/federation/directory`) and frontend directory page (`/federation/directory`) showcasing connected peer libraries from the Trust Graph with public item counts. Built in-app documentation hub (`/help` and `/help/[slug]`) with localized articles (`en`, `pl`) covering FRBR hierarchy, barcode scanning, and federation privacy controls. Wired documentation and library directory links into navigation menus and footer.
- **SPARQL Federated Access Rights & Privacy Scoping (C83)**: Scoped SPARQL execution runner snapshots and public RDF exports to exclude private items, respects owner `default_item_visibility: 'private'`, and enforces `FederationConsent.federated_collection` opt-outs. Documented the Architectural Decision Record (ADR) in `docs/SPARQL_EXECUTION_SERVICE.md` explaining why `sparql-runner` was retained over Apache Jena Fuseki.
- **In-App Notification Center (C82)**: Introduced `social.notifications` table and Alembic migration `v0_9_2_notifications`, REST API endpoints (`GET /api/v1/notifications`, `PATCH /api/v1/notifications/read`, `POST /api/v1/notifications/read-all`), event dispatchers across ActivityPub follow requests, loan requests/approvals, and custodian escalation resolutions, along with a header `NotificationCenter` dropdown component with unread badges.

- **Federated Friends & Collection Browsing (C81)**: Enabled following remote Fediverse accounts (`@user@domain`), tracking outbound follower state, listing accepted friends via `GET /api/federation/friends`, and browsing friend collections and wishlists with local TTL caching in `GET /api/federation/friends/<actor_id>/collections`.
- **Federated Check-If-I-Have-It (C81)**: Added `include_friends` query parameter to `/api/public/u/<username>/check` and updated `frontend/components/public/check-inventory.tsx` with a toggle allowing collectors to query item availability across all accepted federated friends.
- **Cross-Instance ActivityStreams Loan Workflows & Custody Logging (C81)**: Implemented outbound loan requests (`POST /api/lending/federated-request`) dispatching ActivityPub `as:Offer` to remote inboxes, inbound `as:Offer` handlers in `app/core/federation_handlers.py` creating pending `LoanRequest`s, automated `as:Accept`/`as:Reject` delivery on owner resolution, and immutable `ItemCustodyEvent` logging on loan approval (`event_type="transfer"`) and item return (`POST /api/lending/items/<id>/return`, `event_type="return"`).
- **Social ActivityStreams & CIDOC CRM Ontology Mapping (C80)**: Extended `docs/ontology/iqoqo.ttl` and `docs/ontology/iqoqo-shapes.ttl` with formal Linked Open Data mappings for `UserCollection` (`as:OrderedCollection`), `FederationFollower` (`as:Follow`), mutual friends (`foaf:knows`), `UserWorkIntent` (`schema:WantAction`, `as:Collection`), `ItemCustodyEvent` (`crm:E10_Transfer_of_Custody`), and `LoanRequest` (`as:Offer`).
- **Public Social RDF Serialization & SHACL Validation (C80)**: Added public LOD endpoints for Item custody provenance (`/api/public/items/<id>/custody`), UserCollections (`/api/public/collections/<id>`), user wishlist intents (`/api/public/u/<username>/wishlist`), and follower/friend graphs (`/api/public/u/<username>/followers`) validated against SHACL shapes via `pyshacl` in `tests/test_social_ontology_shacl.py`.
- **Admin Federation Dashboard Unit Test Coverage (C79d)**: Authored unit test suites for `federation.ts` API functions (`listFederationInstances`, `addFederationInstance`, `updateFederationInstance`, `deleteFederationInstance`, `listFederationActivities`), `FederationInstancesManager` (`federation-instances.test.tsx`), and `FederationActivityLog` (`federation-activity.test.tsx`).
- **MusicBrainz & BoardGameGeek Identifier Matching (C79d)**: Extended `resolve_local_manifestation` in `app/core/federation_sync.py` to match MusicBrainz (`mbid`) and BoardGameGeek (`bgg_id`) identifiers across `Manifestation.meta` and parent `Work.meta`.
- **Multi-Tier Work & Expression Provenance Auto-Fill (C79d)**: Extended `sync_manifestation` to auto-fill empty `Expression.language` and `Work.description`/`original_release_year` from `trusted` federation peers while recording `meta["_provenance"]` and `prov:wasDerivedFrom` tracking.
- **Admin Federation Trust Audit Logging (C79d)**: Added `EntityAuditLog` entries on instance trust level mutations and deletions in `app/api/admin.py`, surfaced `probe_succeeded` on instance registration, and fetched canonical remote Actor JSON-LD inboxes via `FederationClient` in `_get_or_create_actor`.
- **Bounded Concurrency in Health Probes (C79d)**: Refactored `probe_registered_instances` in `app/core/federation_discovery.py` to use `ThreadPoolExecutor(max_workers=5)` with per-probe deadline guards, preventing slow peers from blocking scheduled jobs.

### Changed

- **Admin Federation Localization & Accessibility Polish (C79d)**: Replaced hardcoded English labels across `/admin/federation`, `federation-instances.tsx`, and `federation-activity.tsx` with `useTranslations("AdminFederation")` for English and Polish; added `aria-label`s to pagination and copy buttons; and constrained `FEDERATION_DEFAULT_TRUST` to a dropdown selector in `instance-settings.tsx`.

## [0.9.1] - 2026-10-20

### Added

- **ActivityPub S2S Inbox/Outbox Pipeline (C76)**: Implemented Actor Inboxes (`/actor/u/<uuid>/inbox`), Shared Inbox (`/inbox`), and paginated read-only Outbox `OrderedCollection` endpoints. Added asynchronous activity processing and delivery on dedicated `federation` Celery queues with `bleach` string sanitization and 100KB payload caps (`activitypub-inbox-outbox-pipeline-v091`).
- **Federation Trust Graph & Provenance Sync (C77)**: Built peer instance discovery (`/.well-known/nodeinfo`), background health checks, and provenance-aware metadata sync (`_provenance` and `prov:wasDerivedFrom` for `trusted` peers; `ProviderMergeDialog` for `pending` peers) (`federation-trust-graph-and-metadata-sync-v091`).
- **Admin Federation Dashboard (C78)**: Built full administration interface under `/admin/federation` including instance registry management, trust level transitions, and real-time federation activity log monitoring (`admin-federation-dashboard-v091`).
- **S2S Security Audit Gate & Multi-Instance Verification (C79)**: Added 2-instance live E2E simulation suites covering WebFinger discovery, Follow/Accept flows, metadata sync, SSRF defense, and Prometheus/OpenObserve metrics (`federation_sig_failures_total`, `federation_delivery_failures_total`) (`federation-s2s-security-audit-gate-v091`).

### Changed

- **Celery Worker Multi-Queue Consumption**: Configured Celery workers across Docker Compose configurations to consume both `celery` and `federation` queues (`-Q celery,federation`).
- **Outbound Activity Delivery Verification**: Updated `deliver_activity` to verify HTTP 2xx response status codes from remote inboxes, mark failed attempts as `ActivityStatus.FAILED`, and track delivery failure metrics.
- **Post-Commit Outbound Activity Fan-Out**: Refactored `_queue_and_deliver` to batch-fetch remote actors without N+1 queries and commit `FederationActivity` rows before enqueuing async delivery tasks.

### Fixed

- **Manual Text Search Book Ingestion**: Permitted `payload.meta` in scanner request validation when adding books from manual search without an 8–14 digit numeric barcode, unblocking text-search additions (`Barcode or Manifestation ID is required` regression).
- **Physical Barcode Isolation (IDOR)**: Scoped `Item.local_barcode` lookups in `_find_locally` and `lookup_barcode_preview` strictly to `Item.owner_id == g.user_id`, preventing exemplar identifier collisions from leaking private items.
- **ActivityPub Delete & Accept Spoofing**: Enforced `actor_uri == object_uri` in `handle_delete` to prevent unauthorized remote actor deletions, and validated follow direction in `handle_accept` / `handle_reject` to block self-approval of pending inbound follows.
- **Cross-Instance Manifestation Primary Key Collisions**: Verified remote entity IRI hostname matches the local instance before resolving `/manifestation/<id>` by integer primary key in `resolve_local_manifestation`.
- **Inbound Metadata Sanitization**: Enforced `bleach.clean` HTML tag stripping on remote metadata strings and validated `http(s)` scheme on `cover_url`.
- **Inbox Chunked Transfer Encoding Protection**: Added raw-byte payload length validation in `receive_inbox`, closing potential 100KB limit bypasses on chunked requests.
- **Audit Tombstone Mutation Safety**: Expunged `first_audit` from `db.session` before in-memory multi-hop tombstone resolution in `get_entity_tombstone`.
- **Public Key Re-Fetch Cooldown & Rotation Persistence**: Enforced a 60-second cooldown on remote actor key re-fetching and persisted newly rotated public keys back to `FederationActor`.
- **Followers Unique Migration Idempotency**: Added pre-migration deduplication of `(local_user_id, remote_actor_id)` pairs and constraint existence checks in `v0_9_1_followers_unique.py`.

## [0.9.0] - 2026-10-19

### Added

- **Physical Item Local Barcode Tracking (C71)**: Added `local_barcode` column to `Item` (F5), supporting physical library asset tags, shelf barcode labels, and inventory stickers across item creation, editing dialogs, and detail views (`semantic-gaps-and-inventory-tag-v090`).
- **Linked Open Data & Series RDF Serialization (C71)**: Serialized accepted external LOD `SemanticLink` rows into `owl:sameAs` / `schema:sameAs` triples for Manifestation and Work entities, serialized `WorkSeriesMembership` rows into `schema:partOfSeries` and `schema:position`, and emitted `iqoqo:local_barcode` on Item RDF nodes in `app/core/frbr_service.py`.
- **Ontology & SHACL Shape Synchronization (C71)**: Synchronized OWL classes (`:SemanticLink`, `:WorkSeriesMembership`, `:DuplicateCandidate`), `iqoqo:local_barcode`, and SHACL SPARQL self-reference constraints in `docs/ontology/iqoqo.ttl` and `iqoqo-shapes.ttl`.
- **Canonical URI Immutability & Merge Tombstones (C72)**: Decoupled canonical ActivityPub Actor URIs and FRBR Object URIs from mutable user profile handles, locking them to immutable permanent identifiers in `app/core/iri.py`. Emitted RDF `owl:sameAs` and ActivityStreams `Move` / `Tombstone` redirects on deduplication merges in `app/core/frbr_merge.py` and `app/api/public_rdf.py`.
- **PostgreSQL Federation Schema & Keypair Lifecycle (C73)**: Introduced dedicated `federation` PostgreSQL schema (`FederationInstance`, `FederationActor`, `FederationFollower`, `FederationActivity`, `FederationConsent`) and Fernet-encrypted RSA-2048 actor key lifecycle in `app/core/federation_keys.py`.
- **ActivityPub Discovery & HTTP Signatures (C74)**: Implemented RFC 7033 WebFinger, NodeInfo 2.1, and ActivityPub Person Actor JSON-LD endpoints in `app/api/federation.py`. Added `draft-cavage-12` HTTP Signature signing and verification in `app/core/http_signatures.py` and SSRF-safe outbound `FederationClient` utilizing socket-level IP pinning.
- **User Default Visibility & Federation Consent UI (C75)**: Added configurable `default_item_visibility` (`private` / `public`) to user accounts and built the Federation Consent management settings panel in `frontend/components/settings/federation-consent.tsx`.
- **Container Mount Permissions Hardening (C75b)**: Added non-root `appuser` (UID 10001) volume writability assertions in `deploy/docker-entrypoint.sh`, host orchestration preparation in `Makefile` (`ensure-mount-perms`), and runtime volume diagnostics in `scripts/iqoqo-status.sh`.
- **Dual-Source Contribute Cover Picker (C75c)**: Unified cover upload and camera capture in `CoverUploadPicker` across Manifestation and Item detail pages.
- **Dual-Instance Preview Sandbox (C75e)**: Provided Docker Compose preview overlay `docker-compose.federation-preview.yml`, `scripts/launch_federation_peer.py`, and automated dual-instance verification in `scripts/verify_federation_preview.sh`.

### Changed

- **Cryptographic Key Storage Permissions**: Excluded sensitive key directory (`data/keys`) from recursive `a+rwX` permission changes in `Makefile` and `scripts/pre_deploy_mounts.py`, strictly maintaining directory mode `0700` and private key PEM file mode `0600`.
- **Discovery CORS Isolation**: Restricted wildcard `Access-Control-Allow-Origin: *` headers exclusively to public read-only discovery routes (`/webfinger`, `/nodeinfo`, `/actor`), eliminating wildcard CORS on authenticated profile and state-changing endpoints.
- **Strict Federation Consent Enforcement**: Enforced explicit opt-in consent (`consent.federated_profile is True`), removing public user profile visibility fallback on federation endpoints.
- **Admin Settings Cleanup**: Removed placeholder/stubbed 'Coming soon' tabs for Monetization and Security from the Admin UI sidebar and settings page ahead of release.

### Fixed

- **HTTP Signature Mandatory Header Enforcement**: Enforced that `(request-target)`, `host`, `date`, and (when body is present) `digest` must be included in the signed header list of incoming HTTP signatures, preventing signature replay and payload tampering.
- **Horizontal Actor Impersonation**: Enforced strict equality between key owner and payload actor (`payload_actor == actor_uri`) in `verify_request` and verified actor consistency in `receive_inbox`, preventing same-domain user impersonation.
- **Federation Lookup SSRF & Port Downgrade**: Added `@require_auth` and rate limiting (`20/min`) to `GET /api/federation/lookup`, generic error strings without exception leakage, and eliminated cleartext HTTP downgrade on custom port lookups.
- **Inbound Inbox Protection**: Added rate limiting (`60/min`) and 100KB payload cap (`413 Payload Too Large`) on `/inbox` endpoints.
- **Collection Streaming Export Crashes**: Removed invalid `selectinload(*.semantic_links)` calls from `stream_user_collection` and `_eager_load_items_fallback`, unblocking collection streaming exports and restoring FRBR eager loading.
- **Collection Link Ownership Validation**: Enforced `UserCollection.owner_id == user_id` before attaching items to collections in `create_item` and `add_item_by_manifestation`, preventing IDOR and integrity errors.
- **Manual Item Privacy Inheritance**: Resolved privacy leak in `POST /api/items/manual` by inheriting user `default_item_visibility` when visibility is not explicitly specified.
- **Item Condition Persistence**: Supported `condition` in `ItemUpdateSchema`, persisted it in `_update_physical_item`, and included it in item detail responses.
- **WebFinger Cache Churn**: Removed unnecessary `db.session.expire_all()` on public WebFinger lookups.

### Database Migrations

- **`v0_8_4_item_local_barcode`**: Adds `local_barcode` column (`VARCHAR(128)`) to the `items` table in the `inventory` schema with index `ix_inventory_items_local_barcode`.
- **`v0_9_0_federation_schema`**: Introduces the dedicated `federation` PostgreSQL schema and creates `federation_instances`, `federation_actors`, `federation_followers`, `federation_activities`, and `federation_consent` tables.
- **`v0_9_0_user_default_visibility`**: Adds the `default_item_visibility` column (`VARCHAR(16)`, default `'private'`, non-nullable) to the `users` table in the `auth` schema.

## [0.8.4] - 2026-10-15

### Added

- **Multi-Provider Gap Fill Ingestion**: Enriched manifestation and expression metadata during ingestion by consulting secondary providers (such as Google Books, OpenLibrary, and Allegro) for missing identifiers, publication year, descriptions, and contributors when the primary provider returns incomplete records (`multi-provider-gap-fill-v084`).
- **FRBR Multi-Series Work Memberships (C67)**: Works can now belong to multiple series with explicit sequence positions via `work_series_memberships` table, serialized in `get_frbr_tree` and item detail endpoints, debounced autocomplete series search, and transactional set reconciliation in `update_work` (`frbr-multi-series-membership-v084`).
- **Custodian Item Ownership Reassignment (C69)**: Enabled custodians and contributors with `transfer:item` permission to reassign item ownership with audit logging, supported by SQL `LIMIT`/`OFFSET` pagination and search filtering in account discovery (`custodian-ownership-reassignment-v084`).
- **Custodian Provider Merge Workflow (C66)**: Added provider merge dialog for custodians to reconcile and consolidate metadata candidates across upstream providers, with canonical hierarchical locking (`Work -> Expression -> Manifestation`) and cover URL synchronization (`custodian-provider-merge-v084`).

### Changed

- **ItemSidebar Component Decomposition**: Decomposed the monolithic 838-line `ItemSidebar` component into 6 focused presentational components (`SidebarCover`, `SidebarStatusBadges`, `SidebarLendingInfo`, `SidebarIdentifiers`, `SidebarActions`, `SidebarFrbrInfo`) and a dedicated custom hook (`useItemSidebarActions`) in `frontend/components/item/sidebar/`. Preserves byte-identical presentation and contract with no dynamic import splits and zero provider wrappers. Added full unit and baseline test suites in `frontend/__tests__/components/item/sidebar/`.
- **Item Metadata Type & Carrier Synchronization**: When `update_frbr_entity_type` updates the carrier and entity type of a Work, Expression, or Manifestation, the update now descends into child Items holding carrier or format metadata (`format`, `Format`, or `type`) in `Item.meta`. The keys are updated in lockstep via `_sync_type_meta` while user-annotated metadata is preserved, resolving staleness across active entities and ensuring JSON data export parity without adding N+1 queries (`item-metadata-staleness-v084`, Direction D2). Note: historical rows modified prior to this update are not backfilled until their parent entity type is updated.
- **Suspended Account Login Status Code Enumeration**: Collapsed the HTTP response status code for suspended accounts on `POST /api/auth/login` from 403 to 401, matching the status code returned for unregistered emails and wrong passwords. The suspension check remains strictly evaluated after full password verification to avoid introducing a timing oracle. The response body retains the suspension reason `{"error": "Account suspended", "suspended": true}` to preserve clarity for legitimate users while narrowing automated status-code-based account enumeration (`suspended-account-status-enumeration-v084`).
- **Operational Author Repair Modernization**: Refactored `scripts/repair_frbr_authors.py` to use SQLAlchemy 2.0 `select(Work)` with `selectinload(Work.contributions)` and batch-based pagination, ensuring constant heap memory consumption and eliminating N+1 queries during bulk metadata repair (`v084-release-review-findings`).
- **Gazetteer Download Network Integrity**: Enforced strict HTTPS for GeoNames dump retrieval and eliminated cleartext HTTP fallback in `scripts/init_geonames_db.py`, with support for optional `--sha256` integrity verification (`v084-release-review-findings`).
- **Reverse Proxy SPARQL Timeouts**: Added explicit `/api/sparql` reverse proxy route with `proxy_read_timeout 45s;` in `deploy/nginx.conf.example`, accommodating the 30s SPARQL execution service deadline plus client transport buffers (`v084-release-review-findings`).
- **Production SPARQL Secret Healthcheck**: Added automated check in `scripts/iqoqo-status.sh` validating that `SPARQL_SERVICE_SECRET` is configured and not set to the default development secret in production deployments (`v084-release-review-findings`).

### Fixed

- **Security Vulnerability Updates (Dependabot)**: Updated root and frontend dependencies to patch 10 open security advisories across `next` (16.3.8; SSRF, cache poisoning, and draft mode leaks), `@modelcontextprotocol/sdk` (>=1.31.0), `sharp` (>=0.35.5), `proxy-addr` (>=2.0.8), `smol-toml` (^1.9.0), `katex` (^0.18.2), `source-map-js` (^1.2.2), and `postcss-selector-parser` (^7.1.6).
- **SPARQL Container Image Build in Release Pipeline**: Added the missing `Build and push SPARQL Runner Image` step in `.github/workflows/release.yml`, ensuring `iqoqo-sparql` is published to GHCR during release workflows so that prebuilt production deployments (`make prod start prebuilt`) find all required images.
- **AiOps Test Output Verbosity**: Wired `PYTEST_FLAGS` (`-q --tb=short --no-header`), `VITEST_FLAGS` (`--reporter=dot`), and `BATS_FLAGS` (`--formatter tap`) in `Makefile` under `IQOQO_AI_MODE=1` to provide terse, token-efficient output across test suites.
- **Frontend RichText SSR Sanitization**: Updated `sanitizeRichHtml` in `frontend/components/ui/rich-text.tsx` to safely strip HTML tags, script payloads, and style blocks when the DOMPurify `window` context is unavailable during SSR passes, entity-encoding residual angle brackets to prevent un-sanitized raw HTML emission during Next.js server-side rendering passes (`v084-release-review-findings`).
- **Metadata Display Duplication on Item Detail**: Fixed duplicate rendering of metadata fields (such as "Media Format", "Author", and "Publisher") when the "Additional Details" section is expanded on item detail pages. The duplication occurred on records using capitalized keys (such as `Format`, `Author`, or `Publisher` produced by OCR imports) because suppression against primary display sections was matched case-sensitively, causing values to appear twice across dedicated sections and the additional details panel (`metadata-display-projection-v084`).
- **Search With National Characters**: Front-page catalog search (`/api/manifestations?q=`) and item search now fold diacritics (`milosc` finds `miłość`, `Mroz` finds `Mróz`) across title, work/manifestation metadata, tags and contributors through one shared ILIKE clause. JSON `\uXXXX` escapes are decoded, PostgreSQL full-text search also covers authors, tags and genres, the `unaccent` extension is pinned to the `public` schema, `v0_8_4_fts_unaccent` is guarded to PostgreSQL, and admin `/works/search` and `/frbr/search` are accent-insensitive.
- **Metadata Display Projection & Interactive Navigation (C68)**: Restored interactive click-to-filter `<DiscoveryPivot>` links for category, genre, and board game mechanics chips across manifestation details while preserving responsive tag cloud folding (`TagCloud` with `pivotType` and `maxInitial={10}`), deduplicated tag clouds on item detail views, aligned metadata suppression tables with server-derived display projections case-insensitively, and emitted `display` projections on `GET /api/manifestations/<id>`.
- **Search Pagination Determinism**: Added deterministic tie-breakers (`id DESC`) on full-text search queries in `app/core/search_service.py` to ensure stable pagination across zero-ranked contributor matches.
- **Provider Time Budget Bounding**: Passed remaining time budgets down as socket timeouts to Google Books and OpenLibrary API adapters in `app/utils/isbn.py`, ensuring provider queries strictly observe `max_duration` limits.
- **Frontend Circular Module Dependencies**: Moved `STATUS_LABELS` out of `item-sidebar.tsx` into a dedicated `constants.ts` module to eliminate circular imports between `ItemSidebar` and its child action components.

### Database Migrations

- **`v0_8_4_work_series_memberships`**: Adds the `work_series_memberships` table with primary key `id`, foreign keys to `works.id` for both child work and container series work, and a `sequence` integer ordering column.
- **`v0_8_4_fts_unaccent`**: Introduces an immutable `immutable_unaccent()` wrapper in the `public` schema for PostgreSQL and builds accent-folded GIN full-text search expressions across titles, authors, and genres.
- **`v0_8_4_search_unaccent`**: Adds complementary SQL expressions enabling accent-folded title and creator queries across SQLite and PostgreSQL catalog search pathways.

## [0.8.3] - 2026-10-10

### Added

- **Isolated SPARQL Execution Service**: New dedicated `sparql-runner` container decouples RDF SPARQL query evaluation from web API workers. The service enforces a defense-in-depth security boundary: JWT authentication at the web API, HMAC-SHA256 signed scope envelopes, replay protection via TTL nonce cache, container hardening (non-root, read-only rootfs, bounded tmpfs, all capabilities dropped), and killable child processes with rlimits. Supports bounded queue/concurrency, query timeouts, and a preview canary/rollback switch. Configuration via `SPARQL_SERVICE_SECRET`, `SPARQL_SERVICE_URL`, `SPARQL_SERVICE_TIMEOUT`, and `SPARQL_PREVIEW_ENABLED`. New Dockerfile (`deploy/Dockerfile.sparql`), docker-compose service, and comprehensive test suites covering protocol, service, integration, load/security, and parity. Docs: `docs/SPARQL_EXECUTION_SERVICE.md`.
- **Item Ownership Reassignment & Custody Provenance**: New admin workflow (`POST /api/v1/admin/items/<id>/reassign`) enables custodians to transfer item ownership with full custody provenance tracking. Includes preview fingerprint conflict protection (prevents reassignment when the target user already owns a copy with a different fingerprint), collection link cleanup on transfer, and `EntityAuditLog` entries for every reassignment. New admin UI page (`/admin/ownership`) with item search, target user selection, and reassignment history. Backend: `app/services/item_reassignment.py`, migration `v0_8_3_item_custody_owners`. Frontend: `frontend/components/admin/ownership-management.tsx`, `frontend/app/admin/ownership/page.tsx`.
- **Manual Cover Picker & Camera Gallery**: New dual-source cover art picker in the manual entry form supports photo gallery selection and direct camera capture. Uses `URL.createObjectURL` for previews with proper cleanup via `URL.revokeObjectURL` on unmount or selection change. Sanitizes and validates image data URLs before submission. Frontend: `frontend/components/scanner/manual-entry-form.tsx`.
- **Sanitized Rich Text Component**: New `RichText` component renders user-supplied HTML with DOMPurify (frontend) and bleach (backend) sanitization, applied across FRBR entity descriptions. Prevents XSS while preserving safe formatting (bold, italic, links, lists). Frontend: `frontend/components/ui/rich-text.tsx`. Backend sanitization in `app/api/manifestations.py` and `app/api/items.py`.
- **SPARQL Memory Safety Bounding (`MAX_GRAPH_WORKS`)**: Added configurable `MAX_GRAPH_WORKS = 10000` constant in `app/core/sparql_service.py` to prevent memory exhaustion when materializing Works on catalogs with large Work counts. Covered by limit enforcement tests in `tests/test_sparql_hardening.py`.
- **Expression (F2) Duplicate Detection & Review Queue (C41)**: Widened duplicate candidate tier vocabulary to include `expression` (`duplicate_candidates` check constraint relaxed via linear migration `v_8_3_duplicate_expression_tier`). Implemented Expression-tier blocking keys derived strictly from `normalize_title(expression.label)` and `(language, content_type)` with no parent Work fallback, discarding cross-language or cross-content_type pairs during screening. Added self-describing `describe_expression()` payload generator, `DuplicateExpressionSide` in frontend API types, and Expression comparison rendering in `DuplicateReviewer` without changing candidate card action controls. Updated CLI `scripts/detect_duplicates.py` and API endpoints (`POST /duplicates/scan`, `GET /duplicates`, `POST /duplicates/<id>/merge`) to support Expression deduplication and transactional Expression merging with strict cross-language/cross-content_type merge refusal.
- **Collection & Item FRBR Hierarchy Navigation (C55)**: Added interactive Work and Expression navigation pills to collection item cards (vertical and horizontal variants) using delegated click handlers to prevent invalid nested anchor tags (`a a`). Added hierarchical FRBR tier breadcrumbs (`Work > Expression > Manifestation > Item`) to `ItemHeader` in the item detail view.
- **Public RDF Multi-Chunk E2E Streaming Suite**: New end-to-end test suite in `tests/test_public_rdf_streaming_e2e.py` verifying multi-chunk streaming outputs across JSON-LD (`@graph` container), Turtle (prefix deduplication across chunks), and N-Triples.
- **SPARQL Chaos & Stress Test Suite**: New stress test suite in `tests/test_sparql_chaos.py` verifying child process resilience under memory pressure, clean termination upon simulated OOM (SIGKILL), repeated concurrent timeout floods with zero zombie processes or semaphore leaks, and continued availability for subsequent queries.
- **ETL Performance & Memory Scaling Suite**: New scale test suite in `tests/test_etl_frbr_performance.py` verifying safe FRBR reconciliation completes within bounded execution time (<30s) and bounded memory (<150MB peak) on catalogs with 10,000+ manifestations.
- **Deployment Directory Contract Validator**: New `scripts/validate_deploy_dir.py` and `scripts/sync_deploy_dir.py` enforce a self-contained deployment directory with SHA-256 manifest synchronization, mount preflight checks, and maintenance debris reporting. New `scripts/pre_deploy_mounts.py` creates missing directories as the app user and tightens permissions. Validates against external symlinks and file-target directory mounts. Bats tests in `tests/bash/deployment_dir_contract.bats`.
- **Backup Resilience & Retry Logic**: `scripts/cloud_backup.sh` now uses kernel-level `flock` with configurable timeout (`BACKUP_LOCK_TIMEOUT`), pre-flight database connectivity checks with exponential backoff (`BACKUP_RETRY_ATTEMPTS`, `BACKUP_RETRY_DELAY_BASE`), and distinguishes permanent errors (missing role, auth failure) from transient ones (connection refused). Failed uploads preserve the local archive. New `scripts/cloud_backup_check.sh` health check script probes the active backup destination. Bats tests in `tests/bash/cloud_backup.bats` and `tests/bash/cloud_backup_check.bats`.
- **LOD GeoNames Gazetteer Resolver**: New offline local GeoNames resolver in `app/core/lod_linking_service.py` extracts and links geographic entities from titles, publishers, and places to GeoNames. Configurable via `GEONAMES_DB_PATH` and `GEONAMES_USERNAME`. New `scripts/init_geonames_db.py` bootstrap script. Supports docker container and preview stack in geonames sync and status.
- **LOD Semantic Link Status Lifecycle**: New `status` column (`accepted` | `suggested` | `rejected`) on `SemanticLink` with linear migration `v0_8_3_semantic_links_status`. Multi-signal composite confidence scoring with strict ontology class and disambiguation filtering. Catalog filters, collections, and RDF export enforce `status == 'accepted'`. New `PATCH /api/manifestations/<id>/semantic-links/<link_id>` endpoint for accepting/rejecting links with `EntityAuditLog` tracking. Dry-run and apply background cleanup task with audit demotions. Admin LOD dashboard surfaces suggested link count and cleanup control.
- **Roadmap Item-Level Targets**: New `roadmap_item_targets` table with linear migration `v0_8_3_roadmap_item_target` enables item-level reading roadmap targets. New admin API endpoints for roadmap management. Frontend: `frontend/components/collection/roadmap-view.tsx`, `frontend/components/collection/reading-roadmap.tsx`.
- **Google OAuth Runtime Provider Discovery**: New `GET /api/auth/providers` endpoint returns available authentication providers at runtime. Frontend `useAuthProviders` hook conditionally renders the Google OAuth button based on server-reported availability. Prevents login page errors when Google OAuth is not configured.
- **Allegro Status Healthcheck**: `scripts/iqoqo-status.sh` now reports Allegro API configuration status with token expiration validation. Distinguishes between not-configured, active token, and expired token states. Credentials propagated in status probe.

### Changed

- **JSON-LD Streaming Fallback Robustness**: Improved `stream_collection_to_rdf` in `app/core/frbr_service.py` to skip unparseable chunks with a logged warning instead of emitting raw fragments mid-stream, preserving valid JSON-LD document syntax across chunk failures. Unit test added in `tests/test_rdf_serialization.py`.
- **F3 format_type Validation Policy Documentation**: Added comprehensive documentation to `app/core/f3_validation.py` module and `validate_format_type()` detailing the strict vs. non-strict validation mode tradeoffs, forward compatibility with external metadata imports, and taxonomy pollution risks.
- **FRBR ETL Implicit Relationship Documentation**: Added clear inline and module-level documentation in `scripts/etl/merge.py`, `scripts/etl/reconcile.py`, and `scripts/etl_frbr_safe.py` explaining that `ItemTag` and `ItemStatusLog` are handled implicitly via Item reparenting (referencing `item_id`), distinguishing explicit vs. implicit relationships in the entity inventory.
- **Next.js Edge Runtime Warning Fix**: Replaced Node.js `crypto` and `url` module usage in frontend API routes with Web API standard equivalents, eliminating Edge runtime warnings. Proxy implementation in `frontend/lib/api/hooks/auth.ts`.
- **Feedback Screenshot Storage Retirement**: Local-only ticket screenshot storage with nightly host backup archiving. Retired `S3_BUCKET_FEEDBACK` and `RCLONE_FEEDBACK_REMOTE` environment variables. Feedback tickets now store screenshots locally with automatic archival.
- **LOD Batch Reconciliation Cancellation & Celery State**: Hardened batch reconciliation cancellation handling and Celery state deserialization in `app/core/lod_linking_service.py`. Added `fast_mode` to skip SPARQL and category fallbacks for 30x faster catalog reconciliation.
- **LOD DBpedia SPARQL Query Optimization**: Optimized DBpedia SPARQL query with indexed `bif:contains` and reduced network timeouts for faster reconciliation.
- **Docker Data Directory Mountpoint**: Changed from copying dockerignored data folder to creating data directory mountpoint, improving container startup reliability.

### Removed

- **myKG and the AI sandbox harness**: The `mykg` RDF/Turtle knowledge-graph compiler and the Dockerised AI sandbox built to run it are removed. myKG was an offline batch compiler (~US$4.36 and 15–60 minutes per full run) whose ontology duplicated knowledge the application already exposes as RDF/JSON-LD and that MemPalace and Graphify already index for navigation, while requiring a dedicated Compose project, an egress-filtering proxy, two agent daemons, their Python/BATS test suites, seven Makefile targets, an MCP registration, a scope config and a ~90 KB config file. Removed: `.agents/skills/iqoqo-mykg/`, `.agents/workflows/{mykg,iqoqo-mykg}.md`, `.opencode/commands/mykg.md`, `.agents/mcp_config.json`, `scripts/{mykg_sync,probe_opencode_harness}.sh`, `mykg_config.yaml`, `.iqoqo-mykg-scope.yaml`, `docker-compose.ai_sandbox.yml`, `deploy/sandbox_proxy/`, `tests/test_iqoqo_mykg.py`, `tests/bash/mykg_tooling.bats`, and `tests/test_sandbox_proxy.py`. `make knowledge-sync-full` now runs only the MemPalace index, and the six OpenSpec capabilities that described the compiler and the sandbox are retired. The developer knowledge tooling is now a trio — CodeGraph, Graphify and MemPalace. No application route, model, migration or deployment path referenced myKG.

### Fixed

- **Alembic Migration Lineage**: Updated Alembic head test assertion and removed unused `s_auth_pfx` reference to reflect v0.8.3 migration chain.
- **LOD Scan Button Overflow**: Fixed semantic links scan button label overflow with `shrink-0` and `truncate` CSS classes.
- **Author Normalization & Contribution Sync**: Added `normalize_authors_list` helper in `app/core/frbr_service.py` to handle strings, stringified JSON, and escapes. Synchronizes `work.meta['authors']` with `WorkContribution` rows in `update_work`. Hardens manifestation author serialization. New `scripts/repair_frbr_authors.py` with `--dry-run` and `--apply` modes.

## [0.8.2] - 2026-10-06

### Added

- **Confirmed Account Deletion**: Account deletion is now a two-step, mailbox-confirmed flow. `DeleteAccountDialog` initiates deletion and never performs it; nothing is deleted at request time. Confirmation is blocked for an unverified address and says why. `DeletionPendingNotice` leads with the fact that the account is intact. Mailbox control is treated as distinct from fresh authentication, which the UI states explicitly, because a link in an old inbox is not proof that the person asking is present. Frontend: `DeleteAccountDialog`, `DeletionPendingNotice`, `EmailVerificationCard` (also used to change a verified address), `frontend/lib/api/account.ts` (per-request CSRF cookie). Backend: `app/core/account_lifecycle.py`, migration `v0_8_3_account_lifecycle`. Docs: `docs/EMAIL_SETUP.md`.
- **Native S3 / S3-Compatible Storage Backend**: New `app/core/s3_service.py` (boto3) provides an in-container storage backend alongside rclone, for the backup retention rotation, the shared cross-instance cover cache, and the feedback screenshot archive. `S3_BACKEND=auto|rclone|s3` selects the backend, and `auto` prefers rclone when a remote already exists. Works against AWS S3, MinIO, Cloudflare R2, Wasabi, Backblaze B2 and Oracle Cloud Object Storage; leaving every value blank runs fully local, with each role degrading to a no-op. Server-side encryption via `S3_SSE`. **Behaviour change:** the containers no longer shell out to rclone or mount `rclone.conf`, because handing a plaintext credential file to the process that parses untrusted input was the risk; host-side backup scripts still use your existing rclone install, unchanged. `RCLONE_REMOTE_ARCHIVE` and `RCLONE_FEEDBACK_REMOTE` are deprecated in favour of `S3_BUCKET_*`, and the app warns by name when one is set without a replacement.
- **Linked Open Data Entity Linking & Reconciliation Dashboard**: New `app/core/lod_linking_service.py` links catalog entities to external authorities, with background ETL in Celery. A new `/admin/lod` dashboard (**LOD Reconciliation**) shows linking metrics, batch controls and a live audit-log stream, and appears in the Settings and Content admin pages. Manifestation detail gains a semantic-links panel. Gated by `ENABLE_LOD_LINKING` (default on); `GEONAMES_USERNAME` enables GeoNames linking. See `docs/OPERATIONS.md`.
- **Enforced Container Image Size Gate**: `scripts/build_docker_images.sh` now fails the build when the backend image exceeds the budget in `deploy/image-size-budget.txt`, and the failure output names the largest individual packages so the cause is identifiable without a second multi-minute build. The size target used to be `<500 MB` of prose in a spec — prose cannot fail, so it went unmet through an entire release (1019.2 MB → 826.7 MB) with nothing breaking. A budget pointing at a number nothing can reach is worse than no budget, because it only trains people to disable it, so the figure is now **650,000,000 bytes** against a recorded measurement of **635,350,015 bytes (605.8 MiB)**. `MAX_BYTES` and `MEASURED_BYTES` are the single source of truth, and `scripts/validate_release.py --image-size-only` (also `make validate-release`) fails if `docs/RELEASE_PROCESS.md` quotes anything else, so the build gate and the release plan cannot drift apart — the exact way the previous requirement was missed. `make validate-image-size IMAGE=<tag>` checks an image that was not built locally. A budget file that cannot be parsed, or that records a measurement already above its own ceiling, fails the build rather than being read as "no limit". A new `image-size-gate` CI job builds the backend image and runs the same gate on `main`, `release/*` and `hotfix/*`, because `deploy.yml` publishes with `push: true` and buildx leaves no local image for a local-only check to inspect. It is deliberately **not** run on feature-branch PRs: it builds a Docker image, which costs real runner minutes, and the size it measures is a property of the branch rather than of the change under review. Feature-branch PRs still get the budget enforced for free, via `scripts/validate_release.py --image-size-only`, which checks that the release plan and the budget agree without building anything.
- **`scripts/phash_cover.py`**: Prints the perceptual hash of cover images for `IQOQO_KNOWN_JUNK_PHASHES`. `--check` reports whether an image is currently blocked and exits non-zero if it is not, which is how an operator verifies that hashes stored before the `ImageHash` removal still resolve.
- **Perceptual Hash Without numpy/scipy**: New `app/utils/phash.py` computes the pHash on Pillow and a precomputed DCT cosine matrix, replacing `imagehash.phash` — one function call that pulled in `scipy` (111 MB), `numpy` (57 MB) and `PyWavelets` (9 MB), **178 MB or 20% of the production image**. The algorithm is unchanged, so stored hashes keep matching: the result is byte-identical to `imagehash` across a 55-image corpus of artwork, placeholders and edge cases, and across 3000 randomised images. The one exception is documented rather than hidden — for mathematically symmetric input whose DCT block has coefficients *exactly* tied at the median, `imagehash`'s answer was decided by scipy's float64 rounding (~1e-16 relative) and is not reproducible by any independent implementation; this implementation returns the exact result, and `KNOWN_DIVERGENCES` in `tests/test_phash.py` pins the scope so it cannot widen unnoticed. Effect if a stale hash of such an image misses: one placeholder cover is displayed where a real one was expected — no data loss. Malformed entries in `IQOQO_KNOWN_JUNK_PHASHES` are now reported and ignored rather than silently reinterpreted; `imagehash.hex_to_hash` inferred the hash shape from the string's own length, so a short value quietly dropped its high bits.
- **Deterministic Duplicate Classification (no inference required)**: Candidate pairs are now classified before any inference: a shared edition identifier (`isbn13`/`ean`/`upc`/`barcode`) or an identical normalized title corroborated by a shared creator is accepted outright, and a shared creator whose title similarity falls below the floor is rejected as same-author noise. Only the remaining grey zone can reach a model, and only when the operator asks for it. A new `--engine heuristic|llama` flag (CLI) and `engine` field (scan endpoint) defaults to `heuristic`, so **a scan no longer requires a running Ollama instance** — which also removes a GPU dependency from containerized deployments. The Ollama health pre-check is now a prerequisite of the `llama` engine only. Measured on a production clone (2001 Works, 2058 Manifestations): 658 candidate pairs resolved into 40 queued, 144 auto-rejected, and 474 left explicitly undecided, with zero inference calls, in seconds instead of the 1–6 hours the previous path would have needed at 9–45 s per pair.
- **Candidate Provenance (`resolution_source`)**: New `duplicate_candidates.resolution_source` column (`heuristic` or `llama`), with `confidence` made nullable. A classifier verdict is categorical rather than probabilistic, so the review UI can label it differently from a model verdict instead of presenting `1.0` (shared identifier) alongside `0.99` (model confidence) as if they meant the same thing. Migration `v0_8_2_duplicate_provenance` backfills existing rows from the presence of an LLM rationale.
- **Shared Admin Sidebar**: The administrative navigation was duplicated across four admin pages and the copies had already drifted — the groups and duplicates pages were missing "User Requests" and "LOD Reconciliation" and labelled the API section "API Keys" where the settings and content pages said "API Integrations", so a custodian's navigation depended on which admin page they landed on. The item list and its permission gating now live once in `frontend/components/admin/admin-sidebar.tsx`, which reads the viewer's own profile, and all four pages render it.
- **Shared FRBR Merge Core** (`app/core/frbr_merge.py`): one declarative map from each abstract FRBR tier to every table that references it — 13 foreign keys across 10 tables for Work, 7 for Expression, 9 for Manifestation, plus a polymorphic `SemanticLink` entry each. The manual merge endpoint and the duplicate-review queue now execute the same re-pointing logic, so the two cannot drift apart. A coverage test reflects the SQLAlchemy metadata for every foreign key targeting `works.id`/`expressions.id`/`manifestations.id` and fails, naming the offending `(table, column)`, if a referencing column is added without a map entry or a justified exclusion. Runs under `make test-merge-integrity-pg` against a real PostgreSQL instance, because SQLite does not enforce foreign keys and therefore cannot see this class of defect.
- **`make test-merge-integrity-pg`**: Runs the FRBR merge coverage, integrity, and duplicate-detection suites against a throwaway database inside the isolated E2E PostgreSQL service. The database is created and dropped by the target, so no default, preview, or production stack is touched.
- **FRBR Duplicate Detection Service (C15)**: New `app/core/duplicate_service.py` performing heuristic candidate screening (normalized title, title prefix/suffix, sort title, creator overlap, and EAN/UPC/barcode blocking keys) followed by pairwise scoring against a local Ollama model. Adds self-describing `describe_work()`/`describe_manifestation()` payload builders, a `POST {OLLAMA_URL}/api/chat` JSON-mode client with a health pre-check, and a two-tier `run_detection()` pipeline. New env var `OLLAMA_DEDUPE_MODEL` (default `llama3:latest`).
- **Atomic FRBR Entity Merge**: `merge_work()` re-parents child Expressions, reconciles Work contributions and expansion links, and records an `EntityAuditLog` entry. `merge_manifestation()` re-parents child Items, consolidates contributions, and keeps ISBNs strictly on the Manifestation tier — the primary wins, a source ISBN the primary lacks is adopted, and a conflicting ISBN is preserved as a list in `meta["alternate_isbn13"]` (same pattern for `meta["alternate_barcodes"]`). Both re-point **every** table that references the entity onto the survivor — 14 ref-points for Works and 10 for Manifestations (13 and 9 real foreign keys, plus the polymorphic `SemanticLink` entry each), covering `ON DELETE CASCADE` links (which would otherwise silently destroy user data) as well as `SET NULL` links (which would otherwise be orphaned) — collapsing onto the survivor where a natural-key unique constraint would collide. Everything happens in one transaction, so a failure anywhere rolls the whole consolidation back.
- **`DuplicateCandidate` Model & Migration**: New `duplicate_candidates` table (schema `inventory`) with indices on `(status, confidence)` and an order-insensitive unique index on `(entity_tier, source_id, target_id)` — expressed as parenthesized scalar `CASE` expressions so reversed pairs collide. Tracks `entity_tier` (`work`/`manifestation`), `confidence`, `llm_reasoning`, lifecycle `status` (`pending`/`merged`/`dismissed`), `created_at`, `resolved_at`, and `resolved_by_id`. Migration: `v0_8_2_duplicate_candidates`.
- **Duplicate Detection CLI**: New `scripts/detect_duplicates.py` supporting `--tier (work|manifestation|all)`, `--threshold`, `--limit`, `--apply` (default is a dry run), `--skip-health-check`, and `--quiet`, with progress reporting and distinct exit codes (0 success, 1 unexpected failure, 2 unreachable Ollama). Suitable for cron-based background scanning.
- **Duplicate Review Admin API**: Four new endpoints on `admin_bp` under `/api/v1/admin/duplicates` — `GET /` (paginated pending-candidate queue with tier/status/confidence filtering), `POST /scan` (trigger a detection run), `POST /<id>/dismiss` (mark a false positive), and `POST /<id>/merge` (execute a transactional merge for a chosen primary). All audit-logged with the acting user, and scoped to custodians rather than admins: listing requires `read:metadata` (matching `frbr/search` and the SPARQL endpoints), while scan/dismiss/merge require `write:metadata`. The `contributor` role holds every `*:metadata` permission, so custodians get the full workflow without needing the `admin` role.
- **Duplicate Review UI**: New `frontend/components/admin/duplicate-reviewer.tsx` and `frontend/app/admin/duplicates/page.tsx` providing side-by-side entity comparison (titles, creators, dates, child counts, covers, ISBNs), a primary-entity toggle, confidence badges, and a confirmation dialog before merging. A "Duplicate Review" entry was added to all three admin sidebars (settings, content, groups) behind the `write:metadata` custodian gate, and the page itself redirects non-custodians to `/profile` — the sidebar link is a convenience, not the access boundary.
- **Frontend API Client**: New `DuplicateCandidate`, `DuplicateWorkSide`, and `DuplicateManifestationSide` types (a discriminated union on `tier`, so the comparison table needs no casts) plus `getDuplicateCandidates()`, `runDuplicateScan()`, `mergeDuplicateCandidate()`, and `dismissDuplicateCandidate()` in `frontend/lib/api/admin.ts`.
- **myKG Agent Harness Reliability — opencode v2 CLI contract**: The daemon was passing v1-only flags (`--pure`, `--variant`) that the v2 CLI no longer accepts, and a model variant was appended in a way that could duplicate an already-present one. The variant is now rendered as a `#` suffix, replacing rather than repeating. The CLI is invoked with `--standalone` so no background `serve --service` process is spawned — that orphan was the cause of an intermittent 100%-CPU spin that hung tasks until they hit their timeout. stdout/stderr are captured through temp files rather than pipes, because opencode's internal IPC writes to stdout immediately after its `init` handshake and `capture_output=True` filled the pipe buffer and deadlocked the parent on EOF *after* the client had already exited. The runtime store is persisted so opencode's 48-migration schema bootstrap runs once rather than per task, and the probe waits for egress-proxy health (the sandbox agent starts with `--no-deps` and therefore bypasses compose's `service_healthy` gate). A bats guard asserts the daemon never passes v1-only flags, so the regression cannot silently return.
- **myKG Per-Model Variant Degradation**: The fixed effort→variant map has been replaced with ordered preference lists that always terminate at "no variant". The ladder is walked only on a *variant-unavailable* rejection; an unrelated failure is attempted exactly once, so a genuine error is not disguised as three different variant attempts.
- **myKG Credential Delivery**: Each provider is mapped to its catalogue-declared environment variable and the key is read from the read-only auth mount, then injected into the child process environment — so the key is delivered **without ever appearing in the argument vector** (where it would be visible in `ps`). A pre-set environment variable takes precedence over the mount, and an absent or malformed secret is tolerated with a warning naming the real consequence rather than fabricating a key or crashing the daemon.
- **myKG Retry Budget**: A single transient failure previously wrote a terminal `.error` envelope that `is_task_done()` never overwrote, so one bad task silently dropped that extraction from the graph *while the run still reported success*. Envelopes now carry an `attempts` counter and are rewritten while budget remains (`MYKG_MAX_TASK_ATTEMPTS`, default 3); the terminal envelope freezes once the budget is spent, so a permanently broken model cannot churn forever. The completion gate is budget-aware — a transient failure is not terminal, but a real answer always wins. Legacy envelopes with no `attempts` field are treated as a single attempt so pre-existing failures get the benefit of the budget instead of being stranded, and a stale failure marker is removed when a task is subsequently answered.
- **myKG Queue Drain**: `mykg_sync.sh` now waits for unfinished tasks to reach zero before its teardown trap removes the daemon — the teardown was previously racing the last tasks, which is exactly when the drain is needed. The wait is bounded (`MYKG_DRAIN_TIMEOUT`, default 900 s) and a timeout is reported as a backlog rather than a failed run; the wait is skipped when no daemon is running. Completions are reported alongside the outstanding count, and a stall is called out explicitly after 60 s with no completions, because an unchanged pending count is otherwise indistinguishable from progress. Daemon concurrency is raised above one so a single slow task cannot block the queue.
- **`make mykg-retry` — re-queue failed agent tasks**: Clears the failure markers for tasks that can actually be retried, **quarantining rather than deleting** them, and classifies before acting: markers are deliberately left on already-answered and payload-less tasks, and the two groups are reported separately. Supports an inspection mode and a named session, refuses to silently fall back to the latest session when given a bogus name, and follows a symlinked session store. `ARGS="--dry-run"` inspects without changing state.
- **`make mykg-probe` — sandboxed model probe**: Exercises real model calls **without touching mykg session state**, because every failed task writes a terminal `.error` envelope — `make mykg-update` is the wrong place to discover that a model is broken, because discovering it there poisons real extraction work. The probe uses the daemon's own credential path so it cannot drift from production behaviour, and includes a host control run so a failure is attributable to the environment rather than the model. Capture-hang diagnostics are collected from *inside* the container, since `compose run --rm` otherwise destroys the only evidence. A bats guard asserts the probe never references session inbox/outbox paths or the extraction runner. **Makes real (billed) API calls.**
- **myKG Egress Allowlist Tightened**: The `models.dev` egress rule added during diagnosis has been reverted, and the allowlist now documents why the host is deliberately absent — the catalogue is served from a permitted host, so the extra rule was unjustified egress.

### Security

The fixes below were released as security-relevant. Each entry names the concrete
failure mode, because "hardened the X" is not something a reader can verify.

- **Logging Out Never Revoked the Token** ⚠️ **Fix — security relevant.** `POST /api/auth/logout` in the browser resolved to the Next.js route handler at `frontend/app/api/auth/logout/route.ts`, which **deleted the session cookie and did nothing else**. Next route handlers take precedence over the `/api/:path*` rewrite in `next.config.ts`, and that file sits at exactly the rewritten path, so Flask's `/api/auth/logout` — the code that adds the token's `jti` to the blocklist — was unreachable from any browser request. The JWT in the cookie therefore stayed cryptographically valid until it expired: logout cleared the local cookie and redirected to `/login` while the token kept working, so any copy of it (a proxy log, a shared machine, an exfiltrated cookie) would still authenticate after sign-out. Two tests covering token revocation pass, because they call the Flask endpoint directly. The handler now forwards the token to Flask as a `Bearer` header before clearing the cookie. A failure to revoke is swallowed deliberately — keeping the cookie would leave the user signed in against an explicit request, which is worse than a token the backend failed to revoke.
- **Login Timed Differently Depending on Whether an Account Existed** ⚠️ **Fix.** `POST /api/auth/login` evaluated `if not user or not user.check_password(password)`, so an unknown email returned **without ever running the password hash**: measured **0.00 ms against 90.40 ms** for a registered address with a wrong password, on identical code. The KDF is scrypt, which dominates the request, so that gap enumerates every registered address far more reliably than the generic `"Invalid credentials"` body hides it — and the endpoint's own docstring claimed the failure response does not reveal whether an account exists. A second shape leaked identically: `password_hash` is nullable and permitted to be NULL for Google-linked accounts, and `check_password` returned `False` immediately for those, making them exactly as fast as an address that does not exist. Login now always performs a password verification, comparing against a throwaway hash of a fresh per-process random value when there is nothing to check. The measured gap is **−0.28 ms**, and a Google-only account is within **0.38 ms** of an unknown one. Rate limiting (5/minute) and the 8-character minimum were unaffected — neither mitigates a timing oracle. A suspended account still returns `403` where everything else returns `401`; that remains a deliberate product decision.
- **The Profile Bio Length Limit Was Not Enforced Everywhere** ⚠️ **Fix.** The bio limit was enforced on the primary profile-update path only, so other write paths accepted arbitrarily long biographies. Every path that writes a profile bio now enforces the same limit, with 50 lines of new coverage in `tests/test_profile.py`.
- **The Browser RUM Credential Is Provisioned, Not Shipped** ⚠️ **Fix.** The OpenObserve RUM ingest token was baked into the frontend bundle, where it was readable by anyone who loaded the page. It is now provisioned at deploy time by `scripts/provision_rum_token.py` (called from `run.sh`) and injected as a server-side variable, and `deploy/nginx.conf` proxies `/rum/` to `openobserve:5080`. Two topologies are supported: `loopback` (the browser RUM target is the host only) and `public-origin` (the deployment's own origin, over TLS). Provisioning is verified against `openobserve/openobserve:v0.91.5` and logs the image tag in use, so a route move on a future bump is diagnosable from the log line alone. See `docs/MONITORING.md`.
- **The Secret Scanner Was Exempting the Entire OpenSpec Tree** ⚠️ **Fix.** `.gitleaks.toml` carried an `openspec/.*` path allowlist intended to suppress three historical commits that quoted the OpenObserve default password removed in v0.8.1. Exempting the path silenced every credential ever added to a change proposal or delta spec, and it did not even work: CI reported 17 such findings on this branch at commit `7a4887d`, from the scan range rather than from the current text — which is already redacted. The allowlist is now keyed on the three commits, where matching is exact and does not depend on path-matching semantics that differ between the runner's bundled gitleaks and a local one. OpenSpec files remain in scope for every current and future commit. A regression test fails if a path exemption covering `openspec/` is reintroduced.
- **The Lending Test-Reset Helper Now Requires a Shared Secret** ⚠️ **Hardening, not a live vulnerability.** `POST /api/lending/test/reset` resets every lent Item and deletes every loan request, and it carries no authentication of its own. Its only gate was the `TESTING` flag, which is set solely through `create_app(config_override=...)` — no deployment path can set it today. The guard exists so that a *future* mistake in how `TESTING` is configured would no longer, by itself, expose an unauthenticated state-mutating endpoint. Requests must now present a matching `X-E2E-Reset-Secret`, compared in constant time; when `E2E_RESET_SECRET` is unset the endpoint refuses every request rather than falling open. Separately: the E2E lending spec was calling this endpoint and **discarding the response**, so the 403 it has always been returning was invisible — it now asserts the status. That reset was not in fact clearing lending state between runs.
- **New LOD Endpoints Authorized Any Authenticated User** ⚠️ **Fix.** `POST /api/manifestations/<id>/semantic-links/relink` and `DELETE /api/manifestations/<id>/semantic-links/<link_id>` shipped in this release declared only `@require_auth`, with no permission check, no ownership check and no rate limit — and `tests/test_lod_linking.py` asserted the resulting 202 and 204 as correct, using a user holding `write:item` and nothing else. Any signed-in standard account could enqueue background lookups against DBpedia, GeoNames and WordNet for **any** manifestation id in the instance, and delete links the reconciler had established. The relink route is an egress trigger reachable from the inside, which is the same amplification the SSRF egress allowlist exists to prevent from the outside, and it lands in a release whose own changelog decries a sidebar link "that led to a 403" for standard users. Both routes now require `write:metadata`, matching the duplicate-review endpoints that mutate the same catalog. The two happy-path tests moved to `custodian_headers`, and a new parametrised test asserts the 403 **and** that no link was deleted — so a future hardening reads as a deliberate change rather than a regression.
- **QR Label Print Executed Catalog Titles as Markup** ⚠️ **Fix.** The print path in `PrintQrCodeDialog` builds an HTML string and hands it to `document.write()` in a new window, interpolating the Work title and the authors line **raw**. Titles are user-supplied catalog data, so a title such as `</div><script>…` would close the label element and execute script in the print window's origin — and a Work title is exactly the field a contributor can set to anything. All three interpolation sites now pass through a new `escapeHtml()` helper (`frontend/lib/html.ts`) whose docstring states the boundary it is for: raw-string templates only, never ordinary JSX, since React already escapes and double-encoding would mangle every label.

### Changed

- **Collection Filters Round-Trip Through One Tested Module** (`frontend/lib/collection-url.ts`): the collection page's filter state was 145 lines inline — a read half built from ten `searchParams.get(...)` calls and a write half reassembling the same query string in a `useEffect` — and only the read half's *shape* was covered. `frontend/__tests__/lib/collection-url.test.ts` re-implemented both directions **inside the test file** and never called the page, so sabotaging the real writer (dropping `genres` from the output) left the entire frontend suite green. Both directions now live in pure functions the tests call directly, and a dropped filter group fails 3 tests. The writer's dependency list also shrank to `activeFilters` alone, since the eight per-type slices were all derived from it. The writer additionally emitted a `borrowed=true` parameter that **no reader anywhere ever read** — `borrowed` is a status *value*, so it already rides along in `statuses=borrowed` — and it is gone, shortening every borrowed-filter share link.
- **Metadata Field Reading Moved Behind One Module** (`frontend/lib/meta.ts`): the same concept arrives under inconsistent casing from different upstreams — `format`/`Format`, `categories`/`Categories`, `author`/`authors`/`Author`/`Authors` — and that was resolved by a chain of `||` fallbacks written independently at each read site. Six such chains existed across `item-header.tsx` and `extended-metadata.tsx`; a component that forgot a variant simply rendered a blank field, and no test covered the precedence. All of them now go through `readMeta()` / `readMetaChain()` / `hasMeta()` / `hasMetaChain()`, with the accepted spellings declared once in `FIELD_CHAINS`. Empty strings are skipped rather than returned, so an upstream writing `"format": ""` falls through to `"Format"` instead of rendering blank — while a meaningful falsy value such as `pages: 0` is preserved. The two components disagree on whether `label` or `publisher` wins when both are present; that is preserved rather than normalised, with the reasoning recorded at `LABEL_PUBLISHER_KEYS`.

### Fixed

- **Wishlist Card Cover Images Failed to Render Due to Missing `unoptimized` Prop**: Following the ESLint cleanup in commit `2273e72`, raw `<img>` tags in `WishlistCard` were migrated to Next.js `<Image>` components without `unoptimized`. This caused the Next.js image optimization service (`/_next/image`) to choke on legacy external URLs from unmigrated v0.7.x production data (host not permitted under `next.config.ts` `remotePatterns` or `http:` protocol) as well as local static cover paths inside containers where disk volumes are served by Nginx rather than Next.js. `WishlistCard` now sets `unoptimized` on all `<Image>` variants, resolves local cover paths via `getCoverUrl()` with timestamp cache busting, and falls back to `manifestation_meta.cover_url`. Guarded by unit tests in `wishlist-card.test.tsx`, dashboard component test in `current-context.test.tsx`, and a Playwright E2E spec in `wishlist_workflow.spec.ts`.
- **`REDIS_URL=None` Now Actually Disables Redis**: `create_app(config_override={"REDIS_URL": None})` was overridden by the ambient environment, because `None or os.environ[...]` *is* the environment value. Redis stayed enabled against an explicit instruction to disable it — which matters because that instruction is how a single-process or air-gapped deployment avoids depending on a service it has not got. `app.config` is now the single source of truth, and the environment is consulted only for a config class that does not define `REDIS_URL` at all.
- **Twenty-Three of Twenty-Four Invalid OpenSpec Specifications Repaired**: most main specs failed strict validation, which meant the specs describing this release could not be checked by anything. All now pass (`openspec validate --specs`: 172 capabilities, 0 failures), and `make validate-openspec` runs the check locally so the state cannot silently regress. The `Operations & Maintenance` duplicate-detection and `FRBR` merge-integrity capabilities were also absent from `openspec/specs/` entirely — archived as deltas but never synced — so `make validate-openspec` could report 170/170 green while being structurally unable to see the gap. Both are now published (`openspec validate operations/duplicate-detection --strict` and `frbr/merge-integrity --strict` each pass), taking the total from 170 to 172. The merge-integrity and duplicate-detection requirements for 0.8.2 were otherwise undocumented as published specs despite the code, the CLI, the admin API and the UI all shipping.
- **Residual XSS in the QR Print Path, One Field Over** The escaping fix for the QR label print window covered "all three interpolation sites", and covered three of the four. `expression.content_type` was spliced into the same `document.write()` template raw. It is a free-text column with no CHECK constraint, written verbatim from the request body by a `write:metadata` caller — a permission the `contributor` role holds — so a contributor could store `</div><script>…` as an Expression's `content_type` and have it execute in the print window's origin. The existing escaping test hardcoded `content_type: "text"` in its fixture, so that path was never exercised, and `item.id` (an integer) and `qrBlobUrl` (a `blob:` URL) are both safe — the gap was this one field alone. It is now escaped, the field is documented as untrusted at the point of use, and the test fixture carries a hostile `content_type` that must come back as `&lt;script&gt;`.
- **Ten Tests in the Account-Deletion Security Suite Were Defined and Never Ran** `tests/test_account_deletion.py` defined three of its classes **twice** — `TestCredentialsDieWithTheAccount`, `TestRateLimiting` and `TestStatusReporting` — in a superseded block and again at the foot of the file. Python binds the later definition, so `pytest` collected **56** tests from a file that declared **66**, and the ten unreachable copies sat in the repository's highest-risk security suite. Nothing reported it: collection is not an error, and the two copies being byte-identical meant no assertion was lost *today*. The trap is forward-facing — a maintainer editing the dead copy gets green tests as feedback while changing nothing. This came from a rewrite that appended a second copy of the file body instead of replacing it. The dead block is deleted, and `tests/test_type_gate_and_suite_integrity.py` now asserts both that no name is bound twice in the module and that its declared test count equals what pytest collects, so a future instance fails even in a file the check has not been pointed at.
- **Type Checking Was Checking Nothing** `make lint` has always reported mypy as non-blocking, matching the CI workflow's `continue-on-error`. It was also checking **zero files**, for two independent reasons nobody could see. First, `tests/` has no `__init__.py` (a valid pytest layout), so a test importing a sibling helper as `tests.phash_corpus` made mypy resolve that file under two module names and abort with `errors prevented further checking` — fatal rather than per-file, so **no** file was checked and a real type error was reported instead. `tests/test_phash.py` now imports it as a top-level module. Second, `scripts/run_lint.py` passed `scripts/` to mypy while `pyproject.toml`'s mypy `exclude` lists it, producing `There are no .py[i] files in directory 'scripts'` and a non-zero exit that read like a type error rather than an argument that inspects nothing; `scripts/` is now omitted, with a comment explaining why. With the collision cleared, mypy checks **303 files** and reports a backlog of **104 errors in 28 files** — a pre-existing debt that was invisible precisely because the gate had never run. It is not fixed here: `--strict` OpenSpec and mypy are both non-blocking, and closing 104 findings is not a same-commit change to a release branch. The backlog is real, so the gate is left *reporting* it rather than *hiding* it. Two new tests keep it alive — one forbids the `tests.`-prefixed import shape that kills the run, one asserts mypy gets past module resolution and reports a file count while tolerating type errors.
- **The PostgreSQL-Gated Suites Ran Nowhere Automated** The regression test for the mis-named schema-qualified indexes — the defect class this release shipped three instances of, invisible because "they persisted" in a SQLite-backed suite — was gated behind an E2E service at a hardcoded `127.0.0.1:55432` that no CI job starts. It passed locally only because a pre-existing stack happened to be up, and was skipped in every automated run. The changelog claimed the class was "covered rather than the three instances known today"; that was not true anywhere but one laptop. Related: the `test` job provisions a `postgres:18-alpine` service and sets `DATABASE_URL` to it, but `tests/conftest.py` forces `DATABASE_URL` back to `sqlite:///:memory:` unless `ENABLE_FTS_TESTS` is exactly `"true"` — so the whole backend suite runs on SQLite in CI and the container is unused. Flipping the main suite's dialect this late would change the meaning of 2,855 passing tests, so it is left alone deliberately and called out here. Instead `tests/test_migration_index_names.py` accepts `IQOQO_TEST_PG_ADMIN_URL`, joins `make test-merge-integrity-pg`, and a new `test-postgres-gated` CI job points it at that job's own service container. The job **fails closed** if PostgreSQL is unreachable, because a silent skip is the exact failure mode being removed — verified locally against an unreachable URL (exit 1) and against a real instance via the override (10 passed).
- **A Bash Test Asserted One Thing While Exercising Another** `mykg_tooling.bats` ran `make -n mykg-update` without pinning `AI_AGENT`, in a test named "preserves agy defaults when AI_AGENT=agy". The Makefile declares `AI_AGENT ?= agy`, which an ambient environment variable overrides, so the test asserted agy's defaults while quietly running whichever agent the developer's shell had selected — passing on a clean shell and failing on a machine with `AI_AGENT=opencode` exported, for a reason unrelated to agy. The sibling test pins the variable correctly. It is now pinned, and passes both with and without an ambient `AI_AGENT` set.
- **The ESLint Job Installed The Linter And Stopped** ⚠️ **Fix.** The `lint-javascript` CI job installed eslint, prettier and stylelint and then ended — it never ran eslint. So every rule in `frontend/eslint.config.mjs` was unenforced for the entire life of the file. The `jsdoc` rules were added with v0.0.7 and had accumulated **95 violations** that nobody was ever shown, which is why nobody could tell whether the tool was clean or simply unused. The job now installs `frontend/`'s dependencies with `npm ci` and runs the pinned eslint 9 — replacing a global install, which could not run at all: the flat config does `import { defineConfig, globalIgnores } from 'eslint/config'`, resolved relative to `frontend/eslint.config.mjs`, so a global eslint is not on that resolution path and the step died with `ERR_MODULE_NOT_FOUND` before linting a single file. `tests/test_lint_runner.py` pins all of it. Note that `tsc --noEmit` was **already** covered, by `test-frontend` via `npm run type-check`; no type coverage was missing.
- **ESLint Reported 29,009 Problems, 28,878 Of Them Generated Code** Running eslint for the first time produced a number that made the baseline meaningless. The cause: `make test-e2e` sets `IQOQO_E2E_NEXT_DIST_DIR` so concurrent runs do not fight over one Next.js dist directory, which means the directory on disk is named `.next-e2e-<uid>-<token>` — and the config ignored only the literal `.next-e2e/**`, matching none of them. A **206 MB** Playwright build left in the tree was being linted. `.next-e2e-*/**` is now ignored, which alone takes the count from 29,009 to **131**. The real findings underneath were four React correctness problems and three `jsdoc` policy decisions; the other ~28,800 were noise that had made the number impossible to act on.
- **Four React Defects The Unenforced Linter Had Been Finding Since v0.7.x** `relation-management-dialog.tsx` derived the only valid FRBR parent tier in a `useEffect`, so every render first displayed the *previously viewed* entity's tier — opening the dialog on a Manifestation showed a Work search box, and a search fired in that window queried the wrong tier. It is now a pure function of `entityType`, which makes an invalid target unrepresentable. The same file reset its form in an effect keyed on `open`, so reopening it rendered once with the previous session's search text and selection still on screen. `contributor-rows-editor.tsx` re-seeded its rows from props in an effect, flashing stale values whenever the parent switched entity. `admin/lod/page.tsx` copied the server's active-task id into state from an effect. All four now adjust state during render, which is the documented React pattern for deriving state from props, and the first is no longer state at all.
- **`jsdoc/require-param` Was Aspiring To Something The Codebase Does Not Do** With eslint actually running, the question became whether the 95 violations were defects or an unenforced aspiration. They were the latter, with one exception worth keeping. The rule demands a `@param` line per *destructured property*, so a component documenting its props on the `props` interface — the codebase convention, and enforced by `tsc` — was reported 4–6 times per block for a copy of a list already written one screen above, and `check-param-names` fired the same way with a "Missing @param" message that is about completeness rather than accuracy. The "require" family is now off, and `check-param-names` is scoped to `.ts` modules, where a hand-written `@param` can genuinely name a parameter that no longer exists. `require-jsdoc` stays on: the four undocumented functions it found in `app/api/auth-exchange/route.ts` are the open-redirect guard and the session-cookie writer on the OAuth callback, which is not where a missing comment should be found by accident. All ten now have comments that say what they defend.
- **The Broad-Exception Guard Could Not See Any Of Them** `tests/test_lint_safeguards.py` forbade suppressing `broad-exception-caught` (W0718) with an **anchored** regex — `^\s*#\s*pylint:disable=`. The overwhelmingly common form in this codebase is a *trailing* comment on the `except` line, `except Exception:  # pylint: disable=broad-except`, which an anchored pattern does not match at all. The guard reported zero findings against **20 real suppression sites** across `app/`, `scripts/` and `tests/`: not a clean codebase, a blind regex. It compounded with a second gap — W0703 `broad-except` and W0718 `broad-exception-caught` are two names for the same diagnostic, and only the second was forbidden, leaving `broad-except` (the spelling a developer reaches for) entirely unguarded. Both names are now forbidden, the regex uses `search`, and every site must appear in `JUSTIFIED_BROAD_EXCEPT_SITES` with its reasoning. All 20 are recorded and are legitimate — telemetry bookkeeping after a committed write, third-party authority lookups that degrade to "no links", auth paths that fail closed, cleanup in a `finally` — so none were removed; what changed is that the count is now 20 rather than an unmeasured unknown, and a 21st fails the build. Verified by injection: a new `broad-except` and the same site spelled `broad-exception-caught` both fail.
- **Three `too-many-return-statements` Suppressions Predate the Guard That Forbids Them** The same anchoring fix exposed three pre-existing suppressions in `app/api/wishlist.py` and `app/api/scanner.py`. They are guard-clause handlers — authenticate, validate, check hierarchy, detect duplicate, return — where the early return is the correct expression of "this request is finished"; collapsing them into a single exit would thread a result object through seven branches and read worse. They are recorded in `JUSTIFIED_TOO_MANY_RETURN_SITES` with that reasoning rather than refactored, because rewriting three HTTP handlers is not a same-commit change on a release branch.
- **A Concurrency Test That Could Not Test Concurrency** ⚠️ **Fix — release-blocking.** `test_concurrent_consumption_has_exactly_one_winner` is the only thing standing between a read-then-write token check and two simultaneous confirmations both proceeding with an account deletion. It ran against the suite-wide `sqlite:///:memory:` fixture, which Flask-SQLAlchemy backs with a `StaticPool` — a **single** connection shared process-wide. Threads therefore did not get independent transactions; they got four coroutines hammering one SQLite cursor at once, which `sqlite3` forbids. Measured **43 failures in 120 runs**, each surfacing as `InterfaceError`, `DatabaseError`, `SystemError` or `IndexError` — all swallowed by a bare `except Exception` that counted every harness error as a lost race. On the shared GitHub runner it failed outright: `expected exactly one winner, got [False, False, False, False]`. The test was reporting its own broken harness as a concurrency result. It now uses a file-backed database, which gets a real pool and one connection per thread, with a lock timeout so a blocked writer waits rather than failing. The bare `except` is gone too: a lost race returns `False`, while an exception propagates, because conflating those two outcomes is what allowed the broken harness to present itself as a passing test. Verified two ways — reverting `consume_token` to read-then-write makes the test fail, and 150 consecutive runs pass.
- **Nineteen Open Dependabot Alerts Closed** ⚠️ **Fix.** `next` 16.3.5 → 16.3.6 (**critical**, RCE in `next/og` `ImageResponse`, GHSA via Dependabot #256) and `axios` 1.19.0 → 1.20.0, the latter closing **twelve** advisories at once — two ReDoS paths, an HTTP/2 DNS/proxy control bypass, a `maxRedirects: 0` fetch-adapter SSRF, a Node adapter prototype-pollution request-socket hijack, and four prototype-pollution/header-injection gadgets (#257–#268). `dompurify` 3.4.15 → 3.4.16 (#269, detached-subtree event handlers surviving an `IN_PLACE` `afterSanitize` removal — a DOM XSS). `next` is pinned without a caret, so it required a manifest edit rather than a range refresh. Six transitive **dev-only** advisories were closed by lockfile refresh alone, every one already inside its parent's semver range: `markdown-it` 14.3.0 → 15.0.1, `ip-address` 10.4.0 → 10.7.3, `brace-expansion` 5.0.9 → 5.0.12 and 1.1.18 → 1.1.21, `undici` 7.29.0 → 7.30.0 / 8.9.0 → 8.11.2, `fast-uri` 3.1.7 → 3.1.8. Two of these were **not** in the fetched alert set and would have been missed by reading it alone: the nine `undici` advisories were absent from `.alerts.json` entirely, and the root `markdown-it` alert could not be closed by a lockfile refresh at all, because `markdownlint-cli2@0.23.2` pins `markdown-it@14.3.0` **exactly** — only bumping the linter to `0.23.3` (a patch, within the existing `^0.23.2`) moves it clear. Left open and not actionable: `braces@3.0.3` has **no published fix** — 3.0.3 is the newest release — so the eight remaining `npm audit` highs are dev-only and cannot be resolved upstream-ward.
- **The Secret Scanner Was Exempting the Entire OpenSpec Tree** ⚠️ **Fix.** `.gitleaks.toml` carried an `openspec/.*` path allowlist intended to suppress three historical commits that quoted the OpenObserve default password removed in v0.8.1. Exempting the path silenced every credential ever added to a change proposal or delta spec, and it did not even work: CI reported 17 such findings on `release/0.8.2` at commit `7a4887d`, from the scan range rather than from the current text — which is already redacted. The allowlist is now keyed on the three commits, where matching is exact and does not depend on path-matching semantics that differ between the runner's bundled gitleaks and a local one. OpenSpec files remain in scope for every current and future commit. A regression test fails if a path exemption covering `openspec/` is reintroduced.
- **myKG Antigravity Daemon Resource Limits** ⚠️ **Fix**: `mykg-agy-daemon` in `docker-compose.ai_sandbox.yml` was configured with a 512 MB memory limit and 0.50 CPU, causing large batch prompts (~25,000 tokens) with 2 workers to trigger the Linux cgroup OOM killer (`exit code -9` / `SIGKILL`). The container resource limits have been raised to 3 GB memory, 1.0 CPU, and 1 GB tmpfs to match `mykg-opencode-daemon`.
- **A SPARQL Performance Assertion Measured the Runner, Not the Code** `test_validate_query_performance` asserted 100 query validations complete in under one second. That takes 0.29s on a workstation and 1.57s on the shared GitHub runner — a 5.3× spread on identical code — so the assertion failed in CI without any code change. The bound is now 5.0s, set from the slowest environment observed, which keeps the regression signal while dropping the machine-speed assumption. The three load tests in the same file were measured and left alone: their whole-test wall times are 1.08s / 2.24s / 4.57s against 5s / 10s / 15s query-only bounds.
- **The Alembic Schema Allowlist Could Drift Unnoticed** `migrations/env.py` filters autogenerate through a literal `allowed_schemas` list. A schema missing from that list makes its tables invisible to autogenerate, so the migration that would create them is never proposed — a silent omission rather than an error. A guard test now reads the schema names out of the migrations themselves and fails if any is unlisted. Worth recording: the original framing of this task was wrong in two ways. The models declare **no** schemas at all — all 44 tables in `db.metadata` have `schema=None`, because the separation lives only in the migrations — so deriving the list from metadata would have produced an empty set, and the risk is a *migration* using an unlisted schema, not a model adding one. The literal is unchanged.
- **A Failed Roadmap Request Was Shown as "No Reading Roadmaps Yet"** The reading-roadmap view destructured its query for `data` and `isLoading` only, so a rejected request left the data undefined, the empty-array default applied, and the component told the user they had no roadmaps when the list simply could not be fetched. That state also invites them to create their first roadmap, which cannot succeed while the request is failing. Query failures now have their own message and a **Try again** button. The same defect shape as the public-inventory check that reported every failure as a miss.
- **Roadmap Create, Add and Reorder Failures Were Invisible** All three handlers caught their error, wrote it to the console and returned, so a failed save was indistinguishable from a click that did not register. Each now raises an error toast, keeping the console detail for operators.
- **Two Accessibility Assertions That Could Not Fail** The collection page's `aria-live="polite"` region is what tells a screen-reader user that filtering changed the result count. Its test file could not fail with that region deleted: `expect(screen.queryByRole("status")).toBeDefined()` passes for a missing element, because testing-library's `queryBy*` returns `null` and `null` is not `undefined`; and `expect(liveElements.length).toBeGreaterThanOrEqual(0)` is true for every possible length. The remaining three tests were each wrapped in `if (liveElements.length > 0)`, so they were skipped whenever the region was absent. The file's header also claimed to verify that the announcement "updates when filters are toggled" — no test did. All five now fail if the region is removed, and the filtered case is exercised in both directions through the `useSearchParams` mock.
- **The Stored-Secret Masking Test Tested a Function That Does Not Exist** `mask.test.ts` was named `_mask_api_key behavior` and defined its own `maskKey` *inside each test* — a local copy of a guess, never imported from anywhere, because masking is done server-side. The settings endpoint returns a value already beginning with `***`; the client detects that and asks the server to reveal the real value on demand. The old test would have kept passing if the UI stopped masking entirely. It now renders the settings component and verifies that the masked value is what is displayed, that a reveal control appears only for API-key settings, that revealing fetches the value from the server rather than reconstructing it in the browser, and that hiding does not re-fetch.
- **Every Rejected Cover Upload Left Its Image on Disk** ⚠️ **Fix.** `POST /api/v1/admin/media/upload-cover` writes the image to `app/static/covers/` *before* looking up the entity, and a missing entity did `return ... 404` from inside the `try` block rather than raising — so the `except` handler that unlinks the file never ran. Confirmed by measurement: `manifestation_<id>_cover.jpg` remained after every rejected upload, publicly served from `/static/covers/`, referenced by no row, and never garbage-collected. Cleanup is now shared by the 404 path and the exception path. The module's own docstring named this exact defect, and a test claimed to cover it — but it passed raw `bytes` instead of a stream, so Werkzeug parsed it as an ordinary form field and the endpoint rejected the request before saving anything; it also inspected `app.config["COVER_UPLOAD_DIR"]`, which is unset, rather than the directory the code writes to. It could not have failed.
- **Both Forbidden-Suppression Safeguards Could Be Bypassed** ⚠️ **Fix.** `tests/test_lint_safeguards.py` guards against `too-many-return-statements` and `broad-exception-caught` being disabled in `app/`, `scripts/` and `tests/`. Both patterns anchored the forbidden name to the start of the pylint code list, but pylint accepts those codes in **any order** — so appending the forbidden name to an unrelated directive suppressed it just as effectively while matching nothing. Measured six escapes, including the plain `# pylint: disable=broad-exception-caught, too-many-return-statements`, the same with no space after the comma, no space after the colon, spaces around `=`, an uppercased message name, and an indented directive inside a function. Both now parse the whole list and test membership, case-insensitively. A safeguard whose own pattern can be evaded is worse than none: it is reported as working while the code it excludes gets in. Nineteen tests cover it, six confirmed to fail against the old pattern, including seven lines that must *not* be flagged — the code inside a string literal, after `enable=`, and as a longer name — so the guard does not cry wolf, plus one asserting files were actually scanned so it cannot pass vacuously.
- **A Type Change Did Not Reach Items, and the Stale Metadata Escaped Into Exports** ⚠️ **Recorded, not fixed — see below.** `update_frbr_entity_type` walks Work → Expression → Manifestation, syncing each entity's `type`/`format`/`Format` and degrading a carrier that no longer applies to the new type's `unknown_*` placeholder. It does not descend into Items. Reclassifying an Expression from `text` to `music` therefore leaves `manifestation.format: unknown_audio` beside `item.meta: {type: text, format: book}`. `Item` has no `format` column, so the Manifestation is the structural authority and the item's copy — written by ingest — is a denormalised duplicate. It is not harmless: `DataManager._export_item_row` serialises `"meta": item.meta` verbatim, so a reclassified title is exported still claiming it is a book. The UI is unaffected only because `item-sidebar.tsx` reads the manifestation's copy first. No fix ships with this release: propagating means writing into a free-form dict that also holds user-annotated fields, for every Item under the changed Manifestation, in the same transaction as the type change — and not consulting the item copy at all is the other option. Both are production behaviour changes with their own trade-offs. A characterisation test pins the current boundary and asserts the two copies disagree, so this cannot quietly become expected behaviour.
- **Login Timed Differently Depending on Whether an Account Existed** ⚠️ **Fix.** `POST /api/auth/login` evaluated `if not user or not user.check_password(password)`, so an unknown email returned **without ever running the password hash**: measured **0.00 ms against 90.40 ms** for a registered address with a wrong password, on identical code. The KDF is scrypt, which dominates the request, so that gap enumerates every registered address far more reliably than the generic `"Invalid credentials"` body hides it — and the endpoint's own docstring claimed the failure response does not reveal whether an account exists. A second shape leaked identically: `password_hash` is nullable and permitted to be NULL for Google-linked accounts, and `check_password` returned `False` immediately for those, making them exactly as fast as an address that does not exist. Login now always performs a password verification, comparing against a throwaway hash of a fresh per-process random value when there is nothing to check. The measured gap is **−0.28 ms**, and a Google-only account is within **0.38 ms** of an unknown one. Rate limiting (5/minute) and the 8-character minimum were unaffected — neither mitigates a timing oracle. A suspended account still returns `403` where everything else returns `401`; that remains a deliberate product decision.
- **An Expression Escalation Rendered as Unclickable Text** ⚠️ **Fix**: both escalation link generators guarded on `expression_id && work_id`, but `create_escalation_request` writes only one target column and the database constraint allows at most one — so a real Expression escalation has `work_id` **NULL** and the guard never matched. Every Expression escalation fell through to `null`, and since the escalation list renders plain text instead of a link when there is no href, the person who filed it could no longer reach the entity they were escalating about. The custodian view had the same defect. Both now key on `expression_id` alone. The two pre-existing tests covered only the `work_id`-present shape, which the API never produces — they were rewritten, not deleted.
- **The Lending Test-Reset Helper Now Requires a Shared Secret** ⚠️ **Hardening, not a live vulnerability.** `POST /api/lending/test/reset` resets every lent Item and deletes every loan request, and it carries no authentication of its own. Its only gate is the `TESTING` flag, which is set solely through `create_app(config_override=...)` — no deployment path can set it today. The guard exists so that a *future* mistake in how `TESTING` is configured would no longer, by itself, expose an unauthenticated state-mutating endpoint. Requests must now present a matching `X-E2E-Reset-Secret`, compared in constant time; when `E2E_RESET_SECRET` is unset the endpoint refuses every request rather than falling open. Separately: the E2E lending spec was calling this endpoint and **discarding the response**, so the 403 it has always been returning was invisible — it now asserts the status. That reset was not in fact clearing lending state between runs.
- **Restoring Covers Could Write the Wrong Cover Onto the Wrong Record** ⚠️ **Fix**: `scripts/restore_covers.py` matched each archive entry with `filter_by(isbn13=...).first()`. An entry without an ISBN became `filter_by(isbn13=None)`, matching **every** ISBN-less manifestation, and `.first()` returned one of them by storage order — so the archive's cover was written onto an arbitrary record. Vinyl, board games and puzzles routinely have no ISBN. Restoration is also the moment a wrong cover is least likely to be noticed, since the operator has just restored the database and expects the covers to match it. Entries are now resolved strongest-identifier-first and only when present, accepted only when they narrow to exactly one row, and refused with a warning when two rows share a value rather than guessed at. A UPC that identifies a single record still restores — the defect was widening a query with an absent field, not an insufficient identifier.
- **Cover Maintenance Scripts Issued ~7.5 Queries Per Catalog Row** ⚠️ **Fix**: `fetch_covers.py`, `retry_missing_covers.py` and `generate_ai_covers.py` each walk `expression.work` for every manifestation in a batch. On a lazy graph that costs about 7.5 SELECTs per row, because `Work` pulls in semantic links, work parts and contributions — measured at **38 SELECTs for 5 rows**, growing with the batch. All three now eager-load the chain, making the count constant at 10 regardless of batch size.
- **A Corrupt Cover Archive Reported a Successful Import** ⚠️ **Fix**: `scripts/import_covers.sh` had no `set -e`, so a truncated or corrupt archive made `tar` fail while the script continued regardless — then ran the cover-rebinding step against a **half-extracted** directory and printed `✅ Import complete!`. Covers were silently lost. The script now uses `set -euo pipefail`, matching the nine other scripts that already do, validates the archive on the host with `tar -tzf` before the container is touched at all, and checks the extraction step explicitly so the message names what happened and confirms rebinding did not run. Two of its own bats tests were passing for the wrong reason: they built the test archive with `touch`, producing a zero-byte file that is not a gzip archive, so with nothing validating the input they asserted nothing about the success path.
- **A Catalog Backup Import Could Silently Attach Records to the Wrong Parent** ⚠️ **Fix**: `import_data()` remaps the ids in a backup as it inserts, but every lookup fell back to **the raw id from the file** when the mapping was missing. Because `work_id`, `expression_id` and `manifestation_id` are real foreign keys, a backup missing a referenced row would either fail at commit — far from the entry at fault — or, if a row happened to already exist at that id, quietly attach the record to an **unrelated** Work and report success. That is silent catalog corruption, and it is now refused with a message naming the entity, the offending reference, and the remedy. References are satisfied only by the map built earlier in the same import, never by coincidence.
- **Invalid Enum Values and Dates in a Backup Reached the Database** ⚠️ **Fix**: a backup carrying `status: "to_read"` (rather than `want_to_read`) or an unparseable `publication_date` was rejected by a CHECK or NOT NULL constraint with a driver error that never named the offending field. Values are now validated before insert, with the valid set printed in the error. A blank Work title is likewise caught by name. Owner resolution is unchanged and still runs before any catalog insert, so a rejected payload leaves the collection exactly as it was.
- **A Swallowed Error in the Security Migration Could Delete a User's Whole Collection** ⚠️ **Fix**: `v0_8_1_security_constraints` decides whether to **delete** or merely **disable** the transitional legacy system user, based on whether that user still owns items. It caught `Exception` and defaulted to "owns nothing" — the destructive direction, since `Item.owner_id` is `ON DELETE CASCADE`. A transient failure (dropped connection, permission error, typo) would therefore have deleted the `auth.users` row and taken the collection with it. The migration's own `check_user_auth_method` guard does not save the data: it counts rows in `auth.users`, and the deleted row is no longer there, so the migration would succeed. The probe now fails closed with an actionable message, matching the pattern the same migration already uses for its other guard — a false negative merely disables an account, which is reversible. The swallow had also been concealing a gap in two of the migration's own tests, which built `users` and `container_aggregations` but never `items`, so the probe was failing on a missing table and being absorbed; those fixtures are now complete.
- **Three Indexes Existed Under Names the Models Cannot Generate** ⚠️ **Fix**: new migration `v0_8_2_fk_index_names` renames them. `index=True` on a *schema-qualified* column makes SQLAlchemy produce a **schema-prefixed** name — `inventory.items.manifestation_id` yields `ix_inventory_items_manifestation_id`, not `ix_items_manifestation_id` — but the migrations hardcoded the schema-less names, which are correct on SQLite and wrong on PostgreSQL. The consequence: `flask db revision --autogenerate` against a migrated database proposed renaming **all three** indexes on `inventory.items`, including the two that were already correct, so autogenerate could never converge — each run emitted a migration undoing the previous one. Two of the three were introduced by `v0_8_2_fk_indexes_and_quantity`; the third (`instance_settings`) dates back to the baseline and survived that table's later move from `catalog` to `config`. All three are invisible to the SQLite-backed suite, which is why they persisted. A new PostgreSQL-gated test asserts that *every* model-declared index exists under exactly its generated name, so the class is covered rather than the three instances known today.
- **Admin Content Search Opened a Record Nobody Selected** ⚠️ **Fix**: the FRBR content editor auto-selected a manifestation whenever a search returned exactly one result. The search is a `%substring%` match (`app/api/admin.py:714`), so a half-typed query that happens to match one row — `dun` for *Dune*, or a prefix shared by one title — silently replaced the search UI with that row's editor. For a custodian, opening the wrong record to edit metadata is worse than one extra click, so selection is now always explicit. The result row is also a real `<button>` now: it was a `div` with an `onClick`, which made the results list unreachable by keyboard and left selection with no accessible path at all.
- **Shared Collection Links Silently Dropped Every Status But the First**: the collection page allows multi-select status filters, but the share dialog passed only `statuses[0]` — carrying a `// assuming single status for now` comment — so a link created from a view showing two statuses covered one of them. The dialog now sends the full list, and the shared-items endpoint accepts either a single status or a list, so existing links keep resolving. A malformed or empty status list now matches nothing rather than dropping the predicate and widening the link to the sharer's entire library.
- **Public Profiles Only Ever Showed the First 24 Items**: the profile page fetched `/public/u/<name>/items` with no pagination, but that endpoint paginates server-side (default 24, capped at 100). A collector with 500 public items had no route to the rest — the remainder was unreachable, not merely slow. The page now forwards the requested page and renders navigation that keeps the first and last pages reachable for long ranges, clamping malformed or hostile `?page=` values before they reach the API. Its `getItems` and translation fetches also run concurrently with the profile fetch rather than after it.
- **Public Profile JSON-LD Advertised the Wrong Item Count**: `publicItemCount` was populated from the length of the single fetched page, so a profile with 500 public items published `"publicItemCount": 24` to search engines. It now uses the API's own total.
- **The Same Item Could Render as a Film in One Place and a Book in Another**: "is this a video?" was written out in eight different spellings across six components, and the lists had already drifted — `extended-metadata.tsx` counted `movie`, `unknown_video` and `cards` as video/game carriers while the other five did not, so an Item's badge, icon and metadata panel could disagree about what it was. All of them now use `frontend/lib/media-classification.ts` as the single source of truth. (The scanner's success card keeps its own lists deliberately: it maps a *scan result* to a picker label, which is a different concern from classifying a catalog Item.)
- **Landing Page Stats Strip Shifted the Layout Below It**: `GlobalStats` returned `null` while its fetch was in flight, so the strip occupied no height until the data landed and then appeared, pushing everything beneath it down — Cumulative Layout Shift on the landing page, above the fold. It now renders a placeholder grid reserving the same four card slots as the real render, via a new `Skeleton` primitive (the project had none). The placeholder is `aria-hidden`, since a screen reader announcing four empty cards mid-load is worse than announcing nothing.
- **Deleting a Manifestation Scanned the Whole Items Table**: `inventory.items.manifestation_id` is `ON DELETE CASCADE` but had no index, and PostgreSQL does not create one for a foreign key. `EXPLAIN` confirmed a sequential scan even with sequential scans disabled. The same applied to `catalog.reading_roadmaps.user_id`, a UUID column, which made the absence easy to miss. Both are now indexed (`ix_items_manifestation_id`, `ix_reading_roadmaps_user_id`) and the planner uses an index scan.
- **A Box Could Record Zero Components Without Complaint**: `container_aggregations.quantity` had a Python-side `default=1`, which applies on insert only — an update could still store `NULL`. The serializer then emitted `quantity or 1`, so a `NULL` was indistinguishable from a genuine `1` at the API boundary: a data-entry bug became invisible rather than caught. The column is now `NOT NULL` with a server-side default and a `quantity > 0` check, since a box containing none of a component is not a meaningful state to persist. Migration `v0_8_2_fk_indexes_and_quantity` refuses to run — before touching the table — if existing rows would violate the constraint, and on PostgreSQL the whole thing rolls back cleanly rather than failing midway through a rebuild.
- **An Inert Flag Suggested a Redefinition That Never Happened**: `loan_requests.__table_args__` carried `extend_existing=True`, implying the table was being redefined somewhere. Reproducing the exact configuration with and without the flag produced an identical model, and no migration uses it. Removed.
- **QR Label Print Executed Catalog Titles as Markup**: the print path in `PrintQrCodeDialog` builds an HTML string and hands it to `document.write()` in a new window, interpolating the Work title and the authors line **raw**. Titles are user-supplied catalog data, so a title such as `</div><script>…` would close the label element and execute script in the print window's origin — and a Work title is exactly the field a contributor can set to anything. All three interpolation sites now pass through a new `escapeHtml()` helper (`frontend/lib/html.ts`) whose docstring states the boundary it is for: raw-string templates only, never ordinary JSX, since React already escapes and double-encoding would mangle every label.
- **Admin User List Reported an Outage as an Empty Tenant**: `UserManagement` caught a failed `getUsers()` call with `console.error` only, then rendered its empty state — the literal text "No users found." A 500 or a dropped connection was therefore indistinguishable from a deployment with no users, and an administrator looking at a broken admin page could reasonably conclude every account had been deleted. Failures now raise a `sonner` toast and render a distinct destructive row naming the failure, and the message clears once a later fetch succeeds so a transient 503 does not leave a stale banner. A genuinely empty result still says "No users found."
- **Cover Text Overlay Existed in Two Copies**: `add_text_overlay_bytes()` and `add_text_overlay()` in `app/utils/images.py` were ~84% line-identical — the font fallback ladder, iterative shrink-to-fit, text wrapping, centring and stroke logic were copy-pasted between them, so a layout fix had to be made twice and a fix applied to only one copy produced covers that differed depending on which pipeline generated them. They now delegate the drawing to a single `_draw_text_overlay()`, leaving each wrapper owning only whether it reads bytes or a path and writes to a buffer or a file. Both public signatures and their failure modes are unchanged: a font or decode problem still yields an unbranded cover rather than a lost image, and a file already on disk is never left truncated. Verified pixel-identical across both wrappers, including for text long enough to trigger the shrink-to-fit path.
- **Outbound Requests Identified the Wrong Client Version**: three provider clients sent a hardcoded `User-Agent` — `musicbrainz.py` and `bgg.py` both claimed `iqoqo/0.3.0`, `covers.py` claimed `iqoqo/0.7.1`, against an actual version of **0.8.2**. BGG's API policy asks callers to identify themselves so operators can contact them, so a wrong version makes bug reports originating there unactionable. All three now interpolate `Config.VERSION`, matching the pattern `discogs.py` already used. A test scans every module in `app/utils/` for a hardcoded `User-Agent` version, so a fourth stale site cannot be added without failing CI.
- **Cover Metadata Extraction Discarded Valid JSON**: `_parse_json_response()` in `app/utils/vision.py` accepted only a bare or fenced JSON payload, so a local vision model that wrapped its answer in prose — "Here is the result: `{...}` hope that helps" — produced `None` and the extraction silently fell through to Tesseract, which reads pixels rather than meaning and so returned a worse answer with no error surfaced. It now uses `json.JSONDecoder().raw_decode()` to consume exactly one complete object, tolerating surrounding prose, trailing braces, and a model that emits more than one object. (The obvious `re.search(r"\{.*\}")` fix is wrong: it spans sibling objects and swallows trailing braces.) The Ollama vision timeout also rises from 30s to 90s by default — the same model needed **45.7s cold and 9.1s warm** on a real run, so the old ceiling discarded cold starts that would have succeeded. It is overridable via `OLLAMA_VISION_TIMEOUT`, because the correct value depends on the host.
- **DNS Resolution Leaked a Thread Per Lookup**: `_resolve_with_timeout()` in `app/utils/http_client.py` is the SSRF guard — `socket.getaddrinfo()` has no native timeout, so the lookup runs in a thread with a hard 5-second ceiling. But it built a **new** `ThreadPoolExecutor(max_workers=1)` for every call and then called `shutdown(wait=False)`, which releases the executor *object* while leaving the worker thread alive. A burst of requests — or a burst of *timeout* responses — therefore spawned one unkillable thread each, with nothing capping the total. That is the opposite of the starvation defense the function was written to provide: rather than losing a bounded number of workers, a sustained DNS stall could exhaust the process's thread budget and take the web tier with it. The pool is now a process-wide singleton (`_DNS_MAX_WORKERS = 8`) behind a bounded slot semaphore (`_DNS_MAX_SLOTS = 16`), so 41 sequential lookups cost 1 thread instead of 41, and a stalled resolver pins exactly 8 workers rather than growing without limit. **Exhaustion now fails closed** with `SSRFError`: resolving unchecked to preserve availability would have defeated the SSRF protection the function exists to provide. The abandoned future is cancelled rather than the pool torn down, since a thread already inside the C-level resolver cannot be interrupted.
- **FRBR Work Merge Preserved Wishlist Entries**: `merge_work()` did not re-point `UserWorkIntent.work_id`, which is `ON DELETE CASCADE`, so merging a Work a user had on their wishlist silently deleted the wishlist row. All 13 Work-referencing and 9 Manifestation-referencing columns are now re-pointed, collapsing onto the survivor where a natural-key unique constraint would otherwise collide.
- **FRBR Work Merge No Longer Crashes on Box Sets**: `_repoint_unique_child()` detected natural-key collisions with `select(model.id)`, but `WorkPart` has a composite primary key and no `id` column, so any merge involving an F15 box set or anthology raised `AttributeError` and failed outright.
- ⚠️ **BREAKING (silent data loss): Manual FRBR Merge Destroyed Referencing Rows**: `merge_frbr_entities()` — the *Relation Management → Merge* action in the FRBR editor, shipped in v0.8.1 — re-pointed only 2 of the 13 columns referencing a Work. Because eleven of the unhandled columns are `ON DELETE CASCADE`, deleting the source row silently destroyed the reader's **wishlist entries**, **box-set memberships** (`WorkPart`), **work expansions** (`WorkExpansionLink`), **container aggregations**, **social feedback**, **social notes**, and **escalation requests**. Measured on PostgreSQL 18: 8 of 9 referencing rows destroyed, against 0 for the duplicate-review path. The endpoint now runs the shared merge core and preserves all of them.
- ⚠️ **BREAKING (silent data loss): Manual FRBR Merge Dropped Unique Contributors**: the same function removed the source entity with an ORM `db.session.delete()`. `Work.contributions` is declared `cascade="all, delete-orphan"` with `lazy="selectin"`, and re-pointing a child by assigning its foreign-key column does not update the parent's already-loaded collection — so a contributor that existed *only* on the source was deleted rather than migrated, leaving the merged Work with two contributors where three were correct. The shared core now removes the source row with a Core-level `DELETE`, which bypasses ORM cascade processing, and the invariant is documented and tested.
- **Manual FRBR Merge Is Transactional and Audited Consistently**: `merge_frbr_entities()` had no rollback wrapper, so a mid-merge failure could leave a partially flushed session. It now locks both rows in ascending id order, rolls back on any failure, writes the tier-specific `change_type` (`merge_work` / `merge_expression` / `merge_manifestation`) so one query reconstructs every merge regardless of origin, records the per-table re-point counters, reconciles edition identifiers on Manifestation merges, and is rate limited. Its signature and API response shape are unchanged.
- **Duplicate Detection No Longer Requires a Language Model**: `POST /api/v1/admin/duplicates/scan` and `scripts/detect_duplicates.py` returned a hard 409/exit 2 when Ollama was unreachable, even though the two-stage pipeline could not realistically use it: a local 8B model takes **45.7 s cold and 9.1 s warm** per pair against a 15 s client timeout, and the scan runs synchronously inside a request whose gunicorn worker times out at 30 s — so a multi-pair scan could never complete regardless of the timeout. The deterministic classifier now resolves most pairs without inference, and the model is consulted only for the grey zone when explicitly requested. A pair sharing a conclusive identifier no longer pays for a call it did not need.
- **Duplicate Candidate Tests Are Valid on PostgreSQL**: `test_duplicate_detection.py` created `Item` and `EntityAuditLog` rows referencing random `uuid4()` owner and actor ids that exist in no user table. SQLite does not enforce foreign keys, so this was never exercised; PostgreSQL rejected every insert. Tests now create a real owning user, and the SQLite-only `PRAGMA foreign_keys` calls are now dialect-aware.
- **Duplicate Detection CLI Has Test Coverage**: `scripts/detect_duplicates.py` had no automated tests at all — its flags and exit codes were only ever verified by hand. Added coverage for engine selection, the default engine not probing Ollama, `--skip-health-check`, unknown-engine rejection, and the exit-2 prerequisite path.
- **Test Fixture No Longer Blocks on PostgreSQL Teardown**: the shared `app` fixture issued `drop_all()` while the test's session was still `idle in transaction` and holding row locks, so `DROP TABLE` blocked indefinitely on PostgreSQL. The session is now closed before DDL.
- **myKG Agent Failures Were Undiagnosable**: the harness recorded the CLI's own stderr on the subprocess failure path, but the generic exception handler in **both** harnesses (`opencode_daemon.py`, `agy_daemon.py`) reduced a failure to its class name — an envelope read `Unexpected error: ValueError`, which identifies nothing. Six tasks from a 2,710-chunk run burned the full retry budget in exactly that state, and the real cause (`Expecting ',' delimiter: line 1 column 13`) was only recoverable by grepping a 9 MB `run.log`, which defeats the purpose of recording failures at all. Failures now carry the exception message, and a bare exception (the common `json.loads` case, whose `str()` is empty) reports the deepest traceback frame as `file.py:line in function()`. Redaction is unchanged: the message passes through the existing `sanitize_error_text()` on write, so paths, environment variables and token-shaped strings are still stripped.
- **Duplicate Review Access Scoped to Custodians**: The duplicate review endpoints were gated on the `admin` role rather than a permission, and the sidebar entry was gated on `read:metadata` — a permission the *standard user* role also holds, so every logged-in user saw a Duplicate Review link that led to a 403. Listing now requires `read:metadata`; scan, dismiss, and merge require `write:metadata`, which the `contributor` role holds. The page itself now redirects non-custodians instead of relying on a hidden link.

## [0.8.1] - 2026-09-26

### Added

- **FRBR Relation Management**: New admin API endpoints (`/api/v1/admin/frbr/relations/reassign`, `/merge`, `/split`) and backend services (`reassign_frbr_parent()`, `merge_frbr_entities()`, `split_frbr_entity()`) for restructuring FRBR entity relationships. Administrators can now reassign entities to different parents, merge duplicates, and split entities without manual DB interventions. All mutations are audit-logged via `EntityAuditLog`.
- **FRBR Relation Management UI**: New `RelationManagementDialog` component in `frontend/components/admin/relation-management-dialog.tsx` with three action tabs (Reassign, Merge, Split), entity search autocomplete, and TanStack Query cache invalidation. Wired into the FRBR editor tree view action menus.
- **FRBR Editor Decomposition**: Modularized the monolithic FRBR editor into dedicated subcomponents (`WorkEditor`, `ExpressionEditor`, `ManifestationEditor`, `ItemsManager`, `FrbrTreeView`, `ContributorRowsEditor`) under `frontend/components/admin/frbr/` for improved maintainability, reduced re-renders, and modular test coverage.
- **Contributor UX Overhaul**: Streamlined contributor management UI in the FRBR editor with structured row editing, role selection, and keyboard navigation.
- **Roadmap Expression Binding**: `RoadmapItem` model now supports `expression_id` FK for targeting specific Expressions (F2). Check constraint `check_roadmap_item_single_frbr_level` enforces exactly one FRBR level reference per roadmap item.
- **Dedicated Wishlist API (`/api/wishlist`)**: New REST blueprint providing full CRUD for `UserWorkIntent` with positive integer IDs, rich FRBR serialization, and F15/F16 binding support. Wishlist entries can now target specific Expressions (F2) and Manifestations (F3) via optional `expression_id` and `manifestation_id` fields. Includes FRBR hierarchy validation ensuring manifestation belongs to expression and expression belongs to work.
- **Wishlist Frontend Types & Hooks**: New `WishlistItem`, `WishlistCreateDTO`, `WishlistUpdateDTO` TypeScript interfaces in `frontend/types/frbr.ts`. New React Query hooks (`useWishlist`, `useCreateWishlistItem`, `useUpdateWishlistItem`, `useDeleteWishlistItem`) in `frontend/lib/api/wishlist.ts`.
- **Wishlist Card Component**: New `WishlistCard` component in `frontend/components/collection/wishlist-card.tsx` rendering edition and media badges without physical inventory actions.

### Security

- **Security & Authorization Hardening**: Added database constraints preventing self-borrowing on lending items (`v0_8_1_lending_self_borrow`), introduced secure one-time OAuth authorization exchange codes (`v0_8_1_oauth_exchange_codes`), added database security constraints (`v0_8_1_security_constraints`), and hardened public SSR JSON-LD endpoints against prototype pollution and script injection.
- **OpenObserve Credential Remediation**: Auto-provisioned monitoring credentials and enforced fail-closed Compose configuration validation to eliminate default or insecure credentials.
- **Linked Data Contract Hardening**: Enforced strict content-negotiation validation and error handling on public RDF endpoints (`/api/public/*`), ensuring correct MIME type routing and preventing schema leakage.

### Changed

- **Roadmap Schema Normalization**: `RoadmapItem` model extended with `expression_id` FK and `check_roadmap_item_single_frbr_level` CHECK constraint. Roadmap items must now reference exactly one FRBR level (Work, Expression, or Manifestation). Alembic migration `v0_8_1_frbr_relation_management` normalizes existing ambiguous rows.
- **BREAKING: Negative-ID Removal from `/api/items`**: Removed all negative-ID synthesis and routing from `/api/items` endpoints. The `/api/items` API now exclusively returns physical `Item` records (F4). Requests with negative IDs receive 404. Wishlist operations must use the dedicated `/api/wishlist` blueprint.
- **UserWorkIntent FRBR Binding**: Extended `UserWorkIntent` model with nullable `expression_id` and `manifestation_id` foreign keys for granular F2/F3 binding. Composite unique constraint updated to `(user_id, work_id, expression_id, manifestation_id)`.
- **Item Access Control Simplified**: `verify_item_ownership()` and `require_item_access()` in `app/core/item_access.py` now only handle physical Items. Wishlist authorization is managed by the `/api/wishlist` blueprint.
- **Schema Validation**: Pydantic schemas now reject non-positive IDs (`<= 0`) with "Item identifier must be a positive integer" error.
- **myKG Harness Reliability & Timeouts**: Increased daemon task execution timeouts and scaled Docker image specifications for myKG OpenCode and Antigravity extraction harnesses.
- **Python Code Quality & Cleanups**: Resolved Pylint and Mypy warnings across backend modules, cleaned imports, and removed redundant variable assignments.

### Fixed

- **FRBR Editor Manifestation Loading Bug**: Fixed issue where manifestation would not load after editing Work entities. The bug was caused by stale component keys (lastFetched state never updated), optimistic cache updates replacing entire meta objects instead of merging them, and excessive stale time (10s) delaying reconciliation. Updated lastFetched state after successful mutations, improved optimistic update logic to properly merge meta fields, and reduced staleTime to 1 second for faster UI updates.

## [0.8.0] - 2026-09-21

### Added

- **SPARQL Query Endpoint**: Read-only SPARQL Protocol endpoint at `/api/sparql` supporting GET (`?query=...`) and POST (body) with content negotiation for SPARQL results JSON, SPARQL results XML, Turtle, JSON-LD, CSV, and TSV. Resource isolation via subprocess execution with configurable timeout (15s), graph size limits (5,000 items, 100,000 triples), concurrency limits (4 concurrent queries), and query size caps (10KB). Protected by `@require_auth` and `read:metadata` permission. Rate limited to 10 queries per minute.
- **Public Linked Data Endpoints**: Public RDF endpoints at `/api/public/works/<id>`, `/api/public/expressions/<id>`, `/api/public/manifestations/<id>`, and `/api/public/items/<id>` serving FRBR/Schema.org semantic metadata with content negotiation (JSON-LD, Turtle, N-Triples) via `Accept` header or `?format=` query parameter. Open CORS headers (`Access-Control-Allow-Origin: *`) for AI agents and Linked Data crawlers. HTML requests redirect (303) to the frontend page. Rate limited to 120 requests per minute per endpoint.
- **Schema.org SEO Mappings**: Structured Schema.org metadata embedded in RDF serializations for search engine optimization. Maps FRBR entities to Schema.org types (`Book`, `Audiobook`, `MusicAlbum`, `Movie`, `Game`, `MusicEvent`, `CreativeWork`, `Collection`) with properties (`isbn`, `publisher`, `inLanguage`, `datePublished`, `image`, `author`, `contributor`, `numberOfPlayers`). Enables rich snippets in Google, Bing, and Yandex search results.
- **Data Sovereignty Export**: Streaming export endpoint at `/api/items/export` supporting JSON-LD, Turtle, and JSON formats. Authenticated users can export their complete library in Linked Data or hierarchical JSON adhering to FRBR Group 1 ontology. Chunked streaming serialization prevents memory pressure for large collections. Includes canonical JSON-LD `@context` with FRBR, Schema.org, Dublin Core, and iqoqo ontology namespaces.
- **Canonical Linked Open Data IRI Minting**: Implemented `iri` property on core FRBR models (`Work`, `Expression`, `Manifestation`, `Item`) minting canonical IRIs using `BASE_URL` environment variable (default: `https://iqoqo.cc`). Each entity receives a stable dereferenceable IRI (e.g., `https://iqoqo.cc/works/42`).
- **FRBR ETL Scripts**: Operational Makefile targets for FRBR data curation: `make audit-frbr` (integrity audit via `scripts/audit_frbr_integrity.py`, supports `ARGS="--json --verbose"`), `make etl-frbr` (strict cleanup via `scripts/etl_frbr_strict.py`, supports `ARGS="--dry-run --verbose"`), and `make sync-ontology` (ontology sync check via `scripts/sync_ontology.py`, supports `ARGS="--check"`). All targets support `USE_DOCKER=true` for production container execution.
- **OWL Ontology & SHACL Shapes Synchronization**: Synchronized canonical OWL domain ontology (`docs/ontology/iqoqo.ttl`) with post-v0.7.18 database schema, added comprehensive SHACL constraint shapes (`docs/ontology/iqoqo-shapes.ttl`), introduced centralized validation service (`app/core/shacl_service.py`), and operational sync verification script (`scripts/sync_ontology.py --check`).
- **mykg OpenCode Agent Harness**: Added sandboxed Docker harness for running the opencode CLI as an alternative LLM agent backend for mykg knowledge-graph indexing. New `opencode_daemon.py` mirrors `agy_daemon.py` with opencode-specific CLI invocation (`opencode run --auto -m <model> --variant <variant>`), credential bootstrap, and prompt sanitization. New `mykg-opencode-daemon` Docker Compose service with identical hardening (read-only rootfs, dropped caps, non-root user, resource limits). Agent-aware egress filtering via `AI_AGENT` env var selects between `allowlist.conf` (agy/Google) and `allowlist-opencode.conf` (opencode Go). Makefile `AI_AGENT` selector with per-agent default models (`agy`: `gemini-3.8-flash-low`, `opencode`: `opencode-go/muse-spark-1.3-contributor`) and minimal effort defaults. New `agent-opencode` profile in `mykg_config.yaml`.

### Changed

- **FRBR F3 Manifestation Column Promotion** ⚠️ **BREAKING**: Promoted core physical attributes (`isbn13`, `publisher`, `format_type`) from unstructured JSONB `meta` to indexed typed relational columns on `Manifestation` with linear Alembic migration `v0_7_19_f3_column_promotion`, data backfilling, metadata key pruning, and backward-compatible API serialization. Custom SQL queries referencing `meta->>'isbn13'` should be updated to use the `isbn13` column directly. See [archive/UPGRADE_0.8.0.md](archive/UPGRADE_0.8.0.md) for migration details.

### Fixed

- **XSS Prevention in Public Endpoints** (#295): Sanitized all user-controlled strings in public profile and shared collection responses to prevent reflected cross-site scripting via `bio`, `display_name`, and collection metadata fields.
- **SSRF Redirect Safety**: Hardened `safe_get` in `app/utils/covers.py` and `app/utils/http_client.py` with strict URL type coercion on redirect `Location` headers to prevent crashes and SSRF bypasses via non-string redirect targets.
- **Host Header Poisoning Defense**: Added strict domain validation and secure fallback hosts in frontend auth exchange routes (`frontend/app/api/auth-exchange/route.ts`) to prevent host poisoning and credential leakage via unvalidated `X-Forwarded-Host` headers.

## [0.7.18] - 2026-09-15

### Added

- **Automated .env Secret Migration Utility**: Added `scripts/migrate_env_secrets_to_db.py` and `make migrate-secrets` CLI target to safely migrate sensitive API keys and credentials from `.env` to encrypted database settings in `InstanceSettings`, automatically commenting out migrated variables.
- **Continuous Batch Scanning & Audio Feedback**: Introduced hands-free continuous barcode scanning mode in `frontend/app/scan/page.tsx` with synthesized audio beeps on successful capture, multi-candidate selection bottom sheet, and non-blocking Sonner toast feedback for queued items.
- **Session-Agnostic myKG Query Target**: Added `make mykg-ask Q="..."` target and `.agents/skills/iqoqo-mykg/scripts/ask.py` auto-resolving the latest session in `mykg_sessions/` for zero-friction CLI querying.
- **Decoupled Full Knowledge Sync Target**: Introduced `make knowledge-sync-full` for scheduled/manual off-peak execution of heavy batch indexing (`mempalace-index` and `mykg-update`).
- **Destructive Operation Guards**: Added interactive typed confirmation prompts and production environment checks (`FLASK_ENV=production`) to `scripts/clone.sh`, `scripts/init_db.py --reset`, and `scripts/migrate_legacy.py --clear` to prevent accidental database resets or drops.
- **Dedicated Migration Service in Docker Compose**: Decoupled database migrations into a dedicated one-shot `migration` container service in `docker-compose.yml` and `docker-compose.prebuilt.yml` that completes before `web` and `worker` services start.

### Changed

- **Secret Encryption at Rest**: Secured all sensitive API keys and tokens in `InstanceSettings` using symmetric Fernet encryption keyed from `SECRET_KEY`, with masked values (`sk-...`, `AIza...`) in the Admin UI and backend endpoints.
- **Two-Stage Linear Migration DAG Pipeline**: Consolidated legacy migration history into a canonical `v0_7_17_baseline.py` and linear `v0_7_18_fixes.py` with strict 32-character revision identifiers to prevent PostgreSQL `VARCHAR(32)` truncation.
- **Database-Level SQL Pagination & Memory Bounds**: Replaced in-memory Python slicing with strict SQL `LIMIT`/`OFFSET` pagination across `/api/items`, `/api/taxonomies`, and `/api/roadmap`, and optimized facet queries with single-pass `GROUP BY` aggregates to eliminate N+1 overhead.
- **Frontend TanStack Query Cache Harmonization**: Synchronized query invalidation keys across hooks, scanner cards, and dropdowns, replaced manual `setInterval` polling with TanStack Query `refetchInterval` in `ManifestationActions`, and pruned dead `getRecentManifestations` endpoints.
- **Interactive UI Safety Invariants**: Explicitly disabled unwired or planned controls with "Coming in v0.8.0" badges and tooltips across the FRBR editor and bulk toolbars.
- **Decoupled Fast Knowledge Sync**: Streamlined `make knowledge-sync` to execute only lightweight AST-based engines (`codegraph-sync` and `graphify-update`) in parallel (<45s, 0 LLM tokens). Excluded 15-minute MemPalace hallway traversal and myKG LLM daemon from routine interactive developer sessions.
- **Agent Memory & Navigation Standards**: Updated `.agent/rules/iqoqo-standards.md` to designate CodeGraph (`codegraph node` and `codegraph impact`) as the mandatory first-stop symbol navigation protocol before raw grep scans, and strictly prohibited automated execution of full memory syncs during interactive sessions.
- **Development Standards & Governance Rules**: Updated `.agent/rules/iqoqo-standards.md` and agent skills (`implementation-expert`, `security-auditor`, `test-craftsman`) with strict mandatory checks for symmetric Fernet secret encryption, SQL pagination bounds, interactive control wiring, and linear Alembic migration DAGs.
- **Deterministic Virtualenv Executable Paths**: Hardcoded `.venv/bin/` paths across `iqoqo-graphify`, `iqoqo-mykg`, and `iqoqo-mempalace` skills to prevent `exit 127` subshell execution errors.
- **MemPalace Retrieval & Ingestion Hardening**: Documented MiniLM keyword search best practices (prohibiting `head` truncation and stderr redirection) and added pre-mining credential and path sanitization (`.env*`, `*.key`, `*.pem`, `antigravity-oauth-token*`) to `.iqoqo-mempalace-scope.yaml`, `scan_scope.py`, and `run_mine.py`.

### Fixed

- **SSRF Redirect Vulnerability in Cover Fetching**: Hardened `safe_get` in `app/utils/covers.py` with strict URL type coercion on redirect `Location` headers to prevent crashes and SSRF bypasses.
- **Host Header Poisoning & Open Redirect Defense**: Added domain validation and secure fallback hosts in frontend auth exchange routes to prevent host poisoning and credential leakage.
- **Feedback Screenshot IDOR Containment**: Replaced loose permissions check with strict `all()` verification across matching tickets in `app/api/feedback.py`.
- **Database Check Constraint Alignment**: Added `fulfilled` status to `UserWorkIntent` check constraint in `app/db/core.py` and `v0_7_18_fixes.py`.
- **Board Game Mechanics Taxonomy Typing**: Resolved TypeScript interface mismatches for board game taxonomies and synchronized `/api/taxonomies/boardgame-mechanics` responses.
- **myKG Daemon SIGINT Teardown & Name Collision Prevention**: Added POSIX shell signal traps (`trap ... EXIT INT TERM`) and pre-flight container removal (`docker rm -f mykg-agy-daemon`) in `Makefile` targets `mykg-update` and `mykg-index`. Ensures `mykg-agy-daemon` and `sandbox-egress-proxy` are cleanly torn down on process interruption or termination, preventing Docker container name collisions on subsequent runs.
- **Zip Slip Vulnerability in Cover Restoration**: Fixed Zip Slip directory traversal vulnerability in `scripts/restore_covers.py` by validating canonical archive member paths before extraction.
- **Hardcoded Monitoring Credential Fallbacks**: Removed hardcoded `SuperSecret!123` fallback from `docker-compose.monitoring.yml` and required explicit `.env` configuration for `OPENOBSERVE_ROOT_PASSWORD`.
- **Frontend Test Mock Race Conditions**: Resolved module import race condition in `frontend/__tests__/components/collection/item-card.test.tsx` by hoisting `sonner` import to top-level module scope.
- **Deprecated Operational Scripts**: Pruned deprecated `scripts/allegro_auth.sh` wrapper script and updated `Makefile` to invoke `scripts/allegro_auth.py` directly.
- **Prebuilt Migration Volume Isolation**: Added `volumes: !reset []` to the `migration` service in `docker-compose.prebuilt.yml` to prevent inherited `./scripts` bind-mounts from shadowing internal container scripts with empty host directories during prebuilt/standalone deployments.

## [0.7.17] - 2026-09-07

### Added

- **In-Repo AI Memory Presync**: Replaced external `~/.local/bin/` binaries with an in-repo `scripts/sync_agy_memory.sh` script featuring single-loop version-filtered transcript conversion, automated daemon/task exclusion, and automatic `.iqoqo-mykg-scope.yaml` version patching.
- **AI Memory Sync BATS Test Suite**: Added 14 unit tests in `tests/bash/agy_memory_sync.bats` covering version filtering, myKG daemon prompt skipping, and scope YAML update idempotency.
- **Wishlist Media Disambiguation**: Added `work_type` and `medium_type` traversal and serialization to `UserWorkIntent` response payloads in `app/api/items.py` and dynamic polymorphic media type badges (Music, BoardGame, Movie, Book) with appropriate aspect ratios and icons (e.g., turntable/disc icon for vinyl) in `frontend/components/collection/item-card.tsx` and `frontend/lib/media-badge.ts`.
- **Wishlist Media Disambiguation Tests**: Added comprehensive backend unit tests in `tests/test_wishlist_media.py`, frontend utility tests in `frontend/__tests__/lib/media-badge.test.ts`, item card tests in `frontend/__tests__/components/collection/ItemCard.test.tsx`, and E2E scenario in `frontend/__tests__/e2e/wishlist_media_types.spec.ts`.
- **Scanner Multi-Candidate Disambiguation**: Added candidate disambiguation array returns for ambiguous title searches across Google Books and Allegro in `app/api/scanner.py`, with frontend selection modal in `frontend/components/scanner/candidate-selector-dialog.tsx` and end-to-end browser test verification in `frontend/__tests__/e2e/scanner_workflow.spec.ts`.
- **Scanner Scan Policies & Isolation**: Introduced explicit scan policies ("Add to Shelf", "Add to Wishlist", "Catalog Only") allowing cataloging works and manifestations without attaching them to personal shelves or user intents.
- **Decoupled Standalone Docker Packaging**: Added `deploy/Dockerfile.nginx` for standalone reverse proxy packaging, GitHub Container Registry publication for `iqoqo-nginx`, and local image build script `scripts/build_docker_images.sh` with Makefile target `make docker-build-preview`.
- **Allegro Token Centralization & Mutual Exclusion**: Reconciled Allegro OAuth token management with distributed Redis cache mutex locking to eliminate race conditions between worker and web instances.
- **Autonomous myKG Sandbox**: Added `docker-compose.ai_sandbox.yml` with tmpfs OAuth token bootstrap, `cap_drop: ALL`, `no-new-privileges:true`, and read-only rootfs for autonomous extraction via `gemini-3.8-flash-low`.
- **AI Sandbox Network Egress Filtering**: Added dual-network isolation in `docker-compose.ai_sandbox.yml` with an internal-only bridge network (`internal: true`) for `mykg-agy-daemon` and a dedicated `sandbox-egress-proxy` sidecar. Restricts outbound egress strictly to Google Gemini, Google OAuth, and Antigravity verification domains on port 443 with automated Bats and pytest regression suites.
- **Universal AiOps Terse Mode**: Introduced `IQOQO_AI_MODE=1` environment standard across pytest, vitest, and Makefile targets for concise, token-efficient developer outputs.
- **Release Regression Protections**: Added unit and script tests in `tests/test_migration.py` (Alembic 32-character limits and single-head lineage), `tests/test_wishlist_media.py` (non-book video intent serialization), `tests/test_feedback_tickets.py` (admin screenshot access), `tests/bash/test_docker_builds.bats` (docker layer secret exclusion), `tests/bash/mykg_tooling.bats` (ai sandbox capability drops), and `tests/bash/iqoqo_status.bats` (Allegro token checks).

### Changed

- **MemPalace Indexing Optimization**: Consolidated `.iqoqo-mempalace-scope.yaml` scopes from 24 fragmented subdirectories into high-level roots (`.` and `.context/notes`) and enhanced `scan_scope.py` with fast in-place directory pruning, reducing `make mempalace-index` execution time from ~50s down to ~4s (10x-15x speedup).
- **Makefile Knowledge Synchronization**: Updated `make memory-presync` and `make knowledge-sync` targets for fully self-contained execution without external system dependencies.
- **Scanner Metadata Zero-Refetch Pipeline**: Refactored scanner form initialization to preserve rich metadata and external cover image URLs directly from scanner lookup responses without triggering secondary external fetches.
- **Instance Settings Allegro Flow UX**: Moved the Allegro device flow button and configuration status indicator into the centralized Instance Settings panel.

### Fixed

- **Feedback Screenshot Access Permissions**: Relaxed IDOR restrictions on `GET /api/feedback/screenshots/<filename>` to query the associated `FeedbackItem` and authorize access for ticket authors, assigned custodians (`custodian` role), and platform admins (`tickets:admin`), while rejecting unauthorized requests with 403 and non-existent attachments with 404.
- **Feedback Screenshot Suffix & IDOR Collision**: Enforced strict `os.path.basename` matching, path traversal rejection, and verified ticket read authorization across all matching tickets in `app/api/feedback.py` to eliminate authorization bypass via suffix matching or filename collision.
- **Host Header Poisoning & Open Redirect**: Added strict domain allowlisting (`isAllowedHost`) in `frontend/app/api/auth-exchange/route.ts` to neutralize unvalidated `X-Forwarded-Host` poisoning and prevent auth token leakage.
- **Docker Image Layer Secret Excision**: Removed `COPY rclone.conf*` from `deploy/Dockerfile` to ensure cloud storage credentials and encryption keys are never baked into exported container image layers.
- **Orphaned Compose Mount Cleanup**: Removed obsolete `.allegro_token.json` volume mounts across `web` and `worker` services in `docker-compose.yml`.
- **Alembic Identifier PostgreSQL Truncation**: Shortened migration revision identifiers to 32 characters or fewer to prevent `StringDataRightTruncation` failures on PostgreSQL's `VARCHAR(32)` `alembic_version.version_num` column.
- **AI Memory & myKG Workspace Bloat**: Purged 379 intermediate `mykg` extraction task files and deleted the obsolete 125MB `.context/ai-memory/agy/` directory, preventing recursive self-indexing loops across Graphify, MemPalace, and myKG engines.
- **AI Sandbox Egress Allowlist Hardening & Daemon Sanitization (Review 4 Finding SEC-01)**: Surgically scoped `deploy/sandbox_proxy/allowlist.conf` to 12 verified endpoints required for `agy` CLI operation, completely removing broad wildcard domains (`*.google.com`, `*.googleapis.com`, `*.googleusercontent.com`, `*.google`, `*.goog`). Documented requirement of `www.googleapis.com:443` strictly for `agy` startup OAuth2 UserInfo token validation and `play.googleapis.com:443` for Google Clearcut streaming telemetry. Added prompt payload sanitization (`sanitize_task_payload`) in `.agents/skills/iqoqo-mykg/scripts/agy_daemon.py` to redact `googleapis.com`, Drive, Docs, cloud URLs, base64 data URIs, and large unbroken binary blobs, alongside injected execution guardrail policies to block exfiltration vectors in depth.

- **Feedback Screenshot Collision IDOR Containment (Review 4 Finding SEC-02)**: Replaced `any()` with `all()` in `_validate_screenshot_access` in `app/api/feedback.py`, ensuring screenshot access is strictly forbidden if any ticket referencing the attachment filename is unauthorized to the requesting user.
- **Host Header Poisoning & Open Redirect Fail-Closed Fallback (Review 4 Finding SEC-03)**: Replaced untrusted `url.host` fallback with secure fallback host (`NEXT_PUBLIC_FRONTEND_URL` or `"localhost:3000"`) in `frontend/app/api/auth-exchange/route.ts` so requests with invalid `Host` headers fail closed.
- **Allegro Status BATS Test in CI**: Unset `IQOQO_AI_MODE` during the Allegro status test in `tests/bash/iqoqo_status.bats` so the full status report is emitted reliably in headless CI environments without `.env`.
- **Clone Asset File Permissions for Non-Root Containers**: Updated `scripts/clone.sh` to ensure write permissions (`chmod -R a+rwX`) on destination static and export directories, preventing `PermissionError` when unprivileged containers (`appuser` UID `10001`) save user-submitted attachments, covers, or exported files.
- **Dependabot Security Vulnerabilities**: Resolved open Dependabot alerts across root and frontend lockfiles (`fast-uri`, `@humanfs/node`, `brace-expansion`, `browserslist`, `qs`).

## [0.7.16] - 2026-08-23

### Added

- **Feedback Screenshot Rclone Storage**: Added asynchronous cloud upload of feedback screenshot attachments via `rclone copyto` using `RCLONE_FEEDBACK_REMOTE` with graceful fallback to local volume storage.
- **Scanner Translations (i18n)**: Added comprehensive Polish and English translation strings across `frontend/messages/en.json` and `frontend/messages/pl.json` for scanner tabs, camera capture, and manual search.
- **Scanner i18n E2E Verification**: Added browser-based end-to-end test verifying that scanner UI strings (tab labels, manual search placeholder) switch correctly between English and Polish.
- **FRBR Work Expansion Links & Ontology**: Added backend support for FRBR F15 Complex Work decomposition via `work_expansion_links`, including `expansion_of` / `has_expansion` links, an `Expansion` work category, and SHACL validation preventing expansion Works from being aggregated into F16 Container Works.
- **Board Game Mechanics Vocabulary**: Introduced a canonical `boardgame_mechanics` taxonomy, seedable JSON (`data/bgg_mechanics.json`), Alembic migration, API endpoints (`/api/taxonomies/boardgame-mechanics`), and a reusable `MechanicBadge` component.
- **Feedback Escalation Target Entity**: Extended feedback tickets with a `target_entity` JSONB field and escalation rule so user-reported catalog issues can be linked to specific FRBR records.
- **Allegro Device Flow E2E Tests**: Added comprehensive Playwright E2E tests for `/allegro/device-flow` mocking external Allegro API network contracts.
- **Rclone Pre-Start Configuration Check**: Automatic directory creation check for `${HOME}/.config/rclone` in container entrypoints to prevent silent backup failures.

### Changed

- **Dashboard Scope Toggle UX**: Replaced the pill-button scope toggle with a minimalist icon-toggle next to the section heading, reducing viewport button density.
- **Feedback Page Mobile Filter Drawer**: Wrapped feedback page mobile filter sidebar in a collapsible drawer to eliminate vertical scrolling past filter controls.
- **Feedback Schema Validation**: Standardized `PATCH /api/feedback/<id>` endpoint using Marshmallow schema validation for robust input sanitation.
- **Feedback Comment Relational Normalization**: Normalized comments into a separate relational table and migrated `feedback_items` to the `social` database schema.
- **Incremental Alembic Migrations**: Refactored migration `e3f891ab45c2` to execute explicit transaction commits after each batch update loop to immediately release row locks.
- **OpenSpec CLI Syntax Normalization**: Updated command nomenclature across skills and workflows to use colon-delimited syntax.

### Fixed

- **Subprocess Command Injection Hardening**: Added POSIX `--` end-of-options delimiters to all rclone `subprocess.run` invocations across tasks, image processing, and LLM covers.
- **Scanner Telemetry Oversized Barcode Rejection**: Auditable rejection recording (`status='rejected_oversized'`) with barcode length warnings instead of silent returns.
- **HTTP Client Resilience**: Enforced explicit timeouts on DNS address lookups and type coercion on URLs to prevent DoS crashes.

## [0.7.15] - 2026-08-17

### Added

- **Dashboard Scope & View Toggles**: Introduced interactive view toggle between standard Top Tiles and FRBR Stats Tiles (Works, Expressions, Editions, Items), along with a Personal vs Global repository scope toggle.
- **Mobile Responsive Metric Tiles**: Enabled single-line horizontal scrolling with `overflow-x-auto flex-nowrap` for top metric tiles on mobile viewports.
- **Backend Query Scoping**: Added `scope` query parameter support (`?scope=personal|global`) to `/api/stats` and `/api/profile/insights/*`, ensuring proper `UserWorkIntent` joins for personal inventory vs global catalog aggregates.
- **In-App Feedback & Bug Reporting Flow**: Native feedback submission dialog accessible from user profile dropdown with screenshot attachment support, request type categorization, and rate-limiting protection.
- **Dedicated Feedback Management Dashboard**: Full-page `/feedback` interface with left-side status/type filters, pagination, interactive detail modals, and role-based access control (`tickets:admin` vs `tickets:creator`).
- **Ownership Facet Navigation**: Dedicated "Ownership" facet with "Owned" and "Not Owned" options for Manifestations, Expressions, and Works.
- **E2E Playwright UX Hotfix Tests**: End-to-end browser tests verifying ownership filter empty state defaults and feedback submission workflow.

### Changed

- **Single Help & Feedback Entry**: Consolidated user profile dropdown entries into a unified "Help & Feedback" link.
- **Nginx Static Attachment Proxying**: Configured direct `/static/gallery/` and `/api/static/gallery/` location blocks for instant static media resolution.
- **Nginx Reverse Proxy Body Size**: Increased `client_max_body_size` to `50M` in `deploy/nginx.conf` to accommodate multi-file feedback screenshots (up to 5 files at 10MB each); custom proxy deployments should update their client body size accordingly.

### Fixed

- **Filter Drawer Empty State Default**: Fixed ownership facet so unselected state defaults to displaying all catalog records without empty state regressions.
- **Feedback Page Navigation**: Embedded standard `Navbar` and `Footer` in `/feedback` page to prevent navigation dead-ends.
- **Feedback Detail Modal Optional Event Callback**: Made `onUpdated` prop optional in `FeedbackDetailModal` to prevent TypeScript compilation errors.

## [0.7.14] - 2026-08-13

### Added

- **PostgreSQL 16 → 18 Migration Script**: Added `deploy/migrate-postgres-16-to-18.sh` for safe major-version database upgrades across `dev`, `preview`, and `prod` stacks. Uses a standalone temporary container to dump v16 data regardless of `docker-compose.yml` state, backs up the old volume, and restores into v18. Includes `--dry-run` support and rollback documentation.
- **Database Upgrade Guide**: Added `docs/UPGRADE_POSTGRES_18.md` with step-by-step instructions for all deployment environments.
- **Multi-Tier Rclone Cloud Backups & S3 Glacier Guide**: Updated `docs/BACKUPS.md` detailing daily backups (`RCLONE_REMOTE_FAST`), AWS S3 Glacier cold archiving (`RCLONE_REMOTE_ARCHIVE`), and shared AI cover caching (`RCLONE_COVERS_REMOTE`).
- **SSRF-Safe HTTP Client**: Added `app/utils/http_client.py` wrapper for external resource fetching with pre-connection DNS resolution, restricted IP network blocking (localhost, RFC 1918, link-local, AWS metadata 169.254.169.254), and Host header preservation against DNS rebinding.
- **XXE Prevention**: Integrated `defusedxml` across XML parsing utilities (`app/utils/bgg.py`, `app/api/items.py`) to safely parse untrusted XML and prevent XML External Entity (XXE) and Billion Laughs DoS attacks.
- **Mapping Fragility Monitoring**: Added `mapping_parse_failures_total` OTel counter in `app/core/telemetry.py` to track invalid or missing format mappings in `shared/format_mappings.yaml`.
- **FTS Resilience Testing**: Added parameterized SQL injection chaos test suite to `tests/test_core_fixes.py`.

### Security

- **Critical Vulnerability Eradication**: Patched SSRF in image downloading and external metadata fetching, and XXE DoS in BGG and SVG QR code parsing.
- **Rclone Command Injection Prevention**: Hardened `subprocess.run()` calls in `app/core/tasks.py`, `app/utils/images.py`, and `app/utils/llm_covers.py` by placing flags before the POSIX `--` end-of-options delimiter to prevent path-based option injection.
- **DNS Resolution Timeout Thread Safety**: Refactored `_resolve_with_timeout` in `app/utils/http_client.py` to replace `ThreadPoolExecutor` context manager with explicit `executor.shutdown(wait=False)` to prevent Celery worker thread starvation DoS.
- **SSRF Redirect Type Safety**: Enforced `str()` coercion on redirect location header URLs in `safe_get()` (`app/utils/http_client.py`) to prevent `TypeError` DoS crashes on non-string redirect headers.

### Changed

- **Zero-Downtime Alembic Migration**: Updated `e3f891ab45c2` backfill loop to iterate by Primary Key in 1,000-row chunks with explicit `COMMIT` releases per batch on PostgreSQL to prevent row lock accumulation.
- **Host Volume Mount Directory Pre-creation**: Updated `Makefile` `start` target to pre-create `$(HOME)/.config/rclone` before Docker Compose execution, preventing root-owned directory creation.
- **E2E Playwright Mocking**: Added route interception for `/api/auth/allegro/**` in `frontend/__tests__/e2e/manual_verification_integration.spec.ts` to prevent CI test hangs during Allegro device flow polling.
- **PostgreSQL**: Upgraded from `16-alpine` to `18-alpine` in `docker-compose.yml` and CI workflows.
- **Redis**: Upgraded from `7-alpine` to `8-alpine` in `docker-compose.yml`.

### Fixed

- **Google Books Title Lookup Disambiguation**: Fixed a bug where scanning by title would only show a single candidate or bypass disambiguation entirely. The URL encoding in `fetch_google_books_candidates` was corrected, and the length check for candidates was fixed.
- **Missing Cover / Metadata on Added Items**: Fixed an issue where adding an item via title lookup would perform a secondary search using a fallback barcode, resulting in a loss of the original cover and ISBN data. The scanner API now respects the metadata payload forwarded by the `SuccessCard` component.
- **Cover Refetch Task Server Error & Infinite Polling**: Resolved a `TypeError` in the celery task scheduler where `user_id` was passed both positionally and as a keyword argument, preventing the cover refetch task from starting. Additionally, updated `get_cover_status` to return `200 OK` on task failure, breaking the frontend out of an infinite polling loop that caused the UI to show a perpetual waiting indicator.
- **Scanner Telemetry Audit Blind Spot**: Replaced silent telemetry drop for barcodes exceeding 128 characters with auditable rejection recording (`status='rejected_oversized'`) and truncated barcode logging in `app/api/scanner.py`.
- **Scanner Cache Discard for Corrupted Manifestations**: Updated `lookup_barcode_preview` in `app/api/scanner.py` to discard database cache hits if normalized manifestation metadata resolves to "Unknown Title" with no author. Automatically falls through to external metadata providers (Google Books, Open Library) to fetch rich metadata while preserving existing manifestation IDs.
- **Transient Provider Retry**: Added outcome-based transient failure retry logic to `fetch_isbn_metadata` (`app/utils/isbn.py`) for Google Books and Open Library fallbacks.

## [0.7.13] - 2026-07-31

### Added

- **Blu-ray Pure Audio Format Expansion**: Added `bluray_audio` format under the `music` category in `shared/taxonomy.yaml` with normalizations for `Blu-ray Audio`, `BD-A`, `BluRay HiFi`, `Pure Audio Blu-ray`. Added strategy rules for music Work on BD carrier vs concert movie BD.
- **Event-Based FRBRoo Modeling**: Integrated `expression.kind` (`live_performance`) for performance events. Concert ingest creates a Performance Event Expression with performers, venue, and date realized in video/audio manifestations.
- **F16 Container Aggregation**: Added board game container aggregation service (`ContainerAggregation` table + API surface) mapping rulebooks and component parts as aggregated works.
- **Relational FRBR Columns & Relational Promotion**: Promoted core `meta` keys to indexed relational columns on `Work` (`sort_title`), `Expression` (`raw_payload`), `Manifestation` (`format`, `label`, `barcode`, `catalog_number`, `raw_payload`), and `Item` (`raw_payload`). Added Alembic migration `e3f891ab45c2`.
- **Verbatim Provider Payloads**: All 5 external metadata provider utilities (Discogs, MusicBrainz, TMDB, BGG, Allegro) now return `raw_payload` for audit trail preservation.
- **Column-vs-Meta Health Check**: Added `DataManager.verify_column_meta_drift()` and updated `GET /api/health?check_drift=1` to fail deploy health on non-zero drift.
- **Apostrophe & Metacharacter Sanitization**: Canonicalized apostrophes (`’`, `‘`, `ʼ` → `'`) across search vectors, search query sanitization, and parameterized ILIKE metacharacter escaping (`%`, `_`, `\`).
- **Batch AI Cover Generation & Watermarking CLI**: Created `scripts/generate_ai_covers.py` supporting `--batch-all-unwatermarked`, `--dry-run`, `--limit`, and `--watermark-only`.
- **Data Correction Script**: Created idempotent `scripts/fix_manifestation_1984.py` remapping manifestation `1984` to `movie`/`bluray`.

### Changed

- **Allegro User-Agent**: Made Allegro API User-Agent header dynamic using `get_allegro_user_agent()` formatted as `${Config.ALLEGRO_APP_NAME}/${Config.VERSION} (+https://iqoqo.cc)`.
- **DataManager Export & Ingest**: `DataManager.export_all()` and `IngestService` read and output relational columns column-first with `meta` fallback.

## [0.7.12] - 2026-07-25

### Added

- **Escalation Queue Admin UI**: New `EscalationQueue` component mounted as a tab in the admin content page, visible to users with `escalate:resolve` permission. Custodians can view pending metadata correction requests, accept/reject/mark-duplicate with optional resolution notes.
- **Escalation Queue Status Filter**: Extended `GET /api/escalations/queue` endpoint with optional `?status=` query parameter (comma-separated statuses). Defaults to `pending` when absent for backward compatibility. Added `useResolvedEscalations()` hook for fetching non-pending requests.
- **Shared Escalation Utilities**: Extracted `getTargetHref()` and `getTargetLabel()` into `frontend/lib/escalation-utils.tsx` shared utility, used by both admin queue and my-escalations components.
- **Deletion Request Type**: Added `request_type` column to `EscalationRequest` model (default `"correction"`, supports `"correction"` and `"deletion"`) with Alembic migration. Enables distinguishing between metadata correction and entity deletion requests throughout the escalation pipeline.
- **Deletion Request Form**: Added request type selector (radio group) in the escalation trigger dialog, allowing users to toggle between "Metadata Correction" and "Request Deletion" modes. Form state clears on type switch to prevent stale data leakage between modes.
- **Accept & Delete Resolution**: Added entity deletion execution when accepting deletion-type escalation requests. Requires `delete:manifestation` or `delete:item` permission in addition to `escalate:resolve`. Entity deletion and escalation status update are wrapped in a single database transaction.
- **Deletion Request UI Badges**: Added `RequestTypeBadge` component displaying distinct "Deletion" (destructive/warning) vs "Correction" (neutral) styling on both admin queue tiles and user "My Help Requests" cards.

### Changed

- **User Requests UX Rename**: Renamed "Escalation Queue" to "User Requests" in admin tab, "Escalation" status card to "Help Request", "Duplicate" action to "Mark as Duplicate", and empty state messages from "escalation requests" to "user requests" throughout the UI.
- **Navbar "My Help Requests" Link**: Added "My Help Requests" dropdown menu item between "Manage Collections" and "Admin Configuration" with a pending-count badge using `useMyEscalations()` hook.
- **Processed Requests Section**: Added expandable "Processed Requests" section below the pending queue in the admin "User Requests" view — toggle button with chevron, fetching resolved escalations via the new `useResolvedEscalations()` hook.
- **Clickable Target Labels**: Target entity labels in the escalation queue are now clickable links to `/manifestation/{id}` or `/item/{id}`, matching the pattern from `my-escalations.tsx`.
- **Requests Accordion on Manifestation/Item Pages**: EscalationTrigger is now wrapped in a collapsible "Requests" accordion panel (ChevronUp/Down pattern) on manifestation and item pages, shown only to users without `write:metadata`. Pending request status is displayed outside the collapsed accordion; "Ask custodians" button is hidden until accordion expands.
- **Multi-Escalation Support**: EscalationTrigger now accepts pre-filtered escalations array prop, supporting multiple requests per target. All existing requests are listed inside the accordion while pending status is shown externally.
- **i18n Coverage**: Added full Polish and English translations (`HelpRequests` namespace) for all user-facing labels across escalation components, including dialog forms, action buttons, empty states, and status labels.
- **Card Padding Fix**: Fixed card padding in `my-escalations.tsx` from `p-3.5 space-y-2` to `p-4 space-y-3` for better visual breathing room.
- **FRBR Search Permission Gating**: The FRBR entity search endpoint now uses `@require_permission(READ_METADATA)` instead of `@admin_required`, allowing custodians (non-admins) with `read:metadata` to search FRBR entities.
- **Edit FRBR Button Gating**: The "Edit FRBR" button in item and manifestation action panels now requires `write:metadata` permission instead of `read:metadata`.
- **Fallback Cover Design**: Removed CTA text, enlarged "powered by iqoqo" footer to 28px bold, centered horizontally, added decorative separator line.
- **API Validation for Deletion Requests**: Extended `_validate_escalation_input()` to accept optional `request_type` field. When `request_type` is `"deletion"`, `field_name` and `suggested_value` become optional but `note` becomes required (max 2048 chars). Invalid `request_type` values are rejected with HTTP 400.
- **Resolve Endpoint Permission Gating**: Updated `PATCH /api/escalations/<id>` to check entity-specific DELETE permissions (`delete:manifestation` or `delete:item`) when accepting deletion-type requests. Rejection and duplicate actions are exempt from DELETE checks, allowing custodians without DELETE permissions to still decline requests.
- **Admin Queue "Accept & Delete" Button**: Changed "Accept" button label to "Accept & Delete" for deletion-type requests in the admin queue. The button is disabled with a permission tooltip when the resolver lacks the required entity-specific DELETE permission.
- **Deletion Request i18n Coverage**: Added new `HelpRequests` namespace translation keys for "Request Deletion", "Accept & Delete", "Reason for deletion", "Deletion request submitted to custodians", and related labels in both `en.json` and `pl.json`.
- **Scanner Policy Pill Layout**: Restored policy selector pill (`Inventory`, `Wishlist`, `Catalog`) inside `TopBar` below format selector icons in `top-bar.tsx`. Eliminates misplacement and `BottomSheet` overlap on mobile and desktop viewports while preserving `localStorage` state persistence. Added viewport E2E and unit layout tests.
- **Top-Level Action Density Control**: Enforced a strict maximum of 4 top-level primary buttons across `item-actions.tsx`, `manifestation-actions.tsx`, and `escalation-queue.tsx`, routing tertiary actions to a unified `<DropdownMenu>` ("More Actions").
- **Admin Tab Navigation**: Refactored tab selection in `frontend/app/admin/content/page.tsx` into a synchronous expression to prevent `react-hooks/set-state-in-effect` cascading renders.
- **Atomic Deletion Safety**: Added atomic row locking (`with_for_update()`) and PostgreSQL FK cascade check (`409 Conflict`) for manifestation deletion requests with existing dependent `Item` records in `app/api/social.py`.

### Test Hardening

- **Backend Escalation API Tests**: Added 14 new tests to `tests/test_api_escalations.py` covering queue status filtering (pending/resolved/single/invalid/mixed), resolve operations (rejected/duplicate status), resolver display name presence/absence, create escalation for all target types (work/expression/item), invalid request type rejection, and oversized resolution note validation.
- **Backend Permissions & Auth Tests**: Added 12 new tests covering custodian permission boundaries including FRBR entity mutations, image uploads, work part addition, FRBR tree access, escalation permission migrations (upgrade/downgrade), and require_permission decorator 401 behavior.
- **Backend Cover & Dashboard Tests**: Added 3 new tests for fallback cover design elements (separator line, footer font, no CTA text), and empty-collection edge cases for velocity and distribution insights endpoints.
- **Frontend Escalation Component Tests**: Added 22 new tests across `escalation-queue`, `escalation-trigger`, and `my-escalations` component test suites covering error states, processed requests toggle/loading/empty/error states, resolver display name, deletion badges, permission gating (delete:manifestation, delete:item), clickable target labels, rejected/duplicate status cards, deletion request flow, alwaysShowDialog prop, multi-escalation accordion, status badges, resolution notes, and target link hrefs.
- **Frontend Escalation Utils Tests**: Created `escalation-utils.test.tsx` with 15 tests covering `getTargetHref()`, `getAdminTargetHref()`, and `getTargetLabel()` for all 4 FRBR target types and deleted-entity fallback cases.
- **Frontend Scanner Component Tests**: Added `bottom-sheet.test.tsx` (tab rendering, tab switching, manual search, camera viewfinder, error display, manual entry fallback), `top-bar.test.tsx` (format selector, policy selector, flash toggle, back-link), and extended `camera-capture.test.tsx` with cover/gallery/vision mode uploads, drag-and-drop, confirmation dialog, and error handling.
- **Frontend Dashboard & Navbar Tests**: Added 7 new tests covering `CollectionInsights` loading/error states, `VelocityChart` empty array rendering, `TypeDistributionChart` empty data arrays, and navbar "My Help Requests" link with pending count badge, zero-pending state, and correct href.
- **i18n Structural Tests**: Created `help-requests-completeness.test.ts` verifying key parity between `en.json` and `pl.json` for the `HelpRequests` namespace and ensuring no translation values are empty strings.
- **Script Test Hardening**: Added `test_validate_yaml.py` with tests for valid/malformed/missing YAML, `test_script_utilities.py` with sync_version bump (patch/minor/major/set) and json_extract dialect (sqlite/postgresql) tests, and `validate_yaml.bats` BATS test for Makefile target validation.
- **E2E Test Expansion**: Extended `seed_e2e.py` with pending escalation seed data, created `escalation_workflow.spec.ts` (custodian resolution flow), `scanner_workflow.spec.ts` (barcode scan, format selection), `policy_scanning.spec.ts` (policy switching), and enabled `toHaveScreenshot()` assertions in `watermark_verification.spec.ts`.

### Fixed

- **User Requests Sidebar Nav & Resolver Info**: Added missing "User Requests" item to `/admin/settings` sidebar under Custodians section, updated "Metadata" nav item to navigate to `/admin/content?tab=metadata`, and fixed backend queue query to eagerly load resolver relationships so `resolver_display_name` renders on processed request tiles.
- **Escalation Permission Assignment**: Added Alembic data migration to assign `escalate:request` permission to `user` role and `escalate:resolve` to `custodian` and `admin` roles, fixing the submit-to-retrieve pipeline end-to-end.
- **Stats Charts Display for Empty Collections**: Hide `CollectionInsights` dashboard charts section (`VelocityChart` and `TypeDistributionChart`) when the authenticated user has zero items in their collection (`stats.total_items === 0`).

## [0.7.11] - 2026-07-22

### Added

- **Outbound HTTP Header Telemetry**: Added `record_outbound_telemetry` and `sanitize_headers` in `app/core/telemetry.py` to capture request headers (`User-Agent`, `Accept`, `Authorization`) on outbound HTTP calls to Allegro (`app/utils/allegro.py`) and direct image downloads (`app/utils/covers.py`). Automatically redacts sensitive credentials (e.g. `Authorization`, `token`, `secret`, `key`) as `***REDACTED***` before attaching attributes to active OpenTelemetry spans and structured logs.
- **Format Normalization**: Read-time format normalizer (`app/core/format_normalizer.py`) that maps non-canonical physical kind values from external APIs (`"video"`, `"audio"`, `"boardgame"`) to canonical `MediaFormat` identifiers using user-defined mappings in `shared/format_mappings.yaml`. Falls back to `unknown_video`, `unknown_audio`, or `unknown_text` placeholder formats when no mapping exists.
- **Unknown Format Placeholders**: Three new valid `MediaFormat` values (`unknown_video`, `unknown_audio`, `unknown_text`) added to the taxonomy and displayed as "Unknown Video Format", "Unknown Audio Format", and "Unknown Text Format" in the UI.
- **Interactive Format Mapping CLI**: `make fix-physical-kinds` runs `scripts/fix_physical_kinds.py`, providing audit, interactive mapping, and apply modes to fix non-canonical/NULL format values in the database. Supports `--dry-run` for previewing SQL changes.
- **Mappings File**: `shared/format_mappings.yaml` as git-tracked, per-instance configuration for format normalization, with commented examples.

### Changed

- **Environment-Aware Allegro User-Agent**: Added `ALLEGRO_APP_NAME` env var (default: `iqoqo`) in `app/config.py` to support per-environment Allegro application identifiers (`iqoqo_cc` for prod, `iqoqo_pre` for preview, `iqoqo_dev` for dev). The Allegro User-Agent header now reads `{ALLEGRO_APP_NAME}/{VERSION} (+https://iqoqo.cc)` instead of the hardcoded `iqoqo/...` prefix. Updated `tests/test_allegro.py` assertions to use `Config.ALLEGRO_APP_NAME`.
- **Facet Aggregation**: `DataManager.get_faceted_stats` now normalizes format counts via `normalize_format_counts()`, merging non-canonical values into their resolved canonical formats.
- **Format Filter**: `?format=` query parameter is expanded via `expand_format_filter()` to include raw values that normalize to the requested canonical format, ensuring correct matching.
- **Frontend**: `isAudioMedia()` and `extended-metadata.tsx` updated to recognize `unknown_audio` and `unknown_video`; sidebar Physical Kind facet shows italic styling for unknown format entries.

### Fixed

- **Telemetry Query & Header Redaction**: Extended telemetry sanitization with `sanitize_url()` in `app/core/telemetry.py` to scrub credentials (`key`, `token`, `secret`, `auth`, `signature`, `credential`) from outbound HTTP URLs before logging and OpenTelemetry span attribution. Updated `sanitize_headers` to use an expanded set of sensitive header keywords (`authorization`, `key`, `token`, `secret`, `cookie`, `session`).
- **CSV Query Parameter Parsing Helper**: Replaced duplicated inline `.split(",")` parameter parsing across `app/api/items.py`, `app/api/manifestations.py`, and `app/api/system.py` with `parse_csv_param()` in `app/api/filters.py` for consistent whitespace stripping and empty-string filtering.
- **Frontend UX Polish**: Cleaned up scrollbars on collection filter chip rows, restyled the floating mobile filter pill with backdrop blur and border effects, and updated the "View Wishlist Item" dropdown button icon to `Eye`.
- **Publisher Facet Filter Fix**: Updated `app/api/manifestations.py`, `app/api/items.py`, `app/api/works.py`, and `app/core/search_service.py` to use a `db.or_` condition across the relational `publisher` column and unstructured JSON metadata fields (`meta['Publisher']`, `meta['publisher']`, and conditionally `meta['label']` for music), ensuring publisher filters return results regardless of where the publisher data is stored. Updated taxonomy extraction and faceted stats counting to use `func.coalesce` over these fields so unstructured publishers appear in the sidebar and reflect accurate item counts.
- **Unauthenticated Protected Route Redirection**: Fixed an issue where unauthenticated access to protected routes (wishlists, personal collections, scan, profile, admin) returned a 404 error or failed silently. Route requests without session authentication are now caught at the Next.js routing proxy (`frontend/proxy.ts`) and redirected to `/login` with full URL and query parameter state preserved via `callbackUrl`. Upon successful login, users are redirected back to their intended destination.
- **API 401 Interceptor**: Updated `apiClient` response interceptor to catch HTTP 401 Unauthorized responses in browser contexts and trigger login redirection with `callbackUrl`.
- **Cross-FRBR Filter Combinations**: Fixed a bug where applying multiple Item-level status filters from different taxonomies (e.g., Progress Status vs. Collection Location) resulted in logical collisions (`db.or_()`) causing filtering bugs. These are now combined correctly via logical AND intersection so a Work must have an Item matching BOTH the intent (e.g., Unread) and location (e.g., On Shelf).
- **Faceted Navigation Multi-Select**: Fixed an issue where selecting a genre or format in the sidebar would restrict the underlying taxonomy options, preventing users from selecting multiple genres/formats. `useTaxonomies` now correctly requests the full taxonomy for the active category, relying on `useFacetStats` to hide zero-count options.
- **Physical Kinds SQL Syntax**: Fixed SQL syntax in `scripts/fix_physical_kinds.py` by using explicit casting (`CAST(meta AS jsonb)`) and explicit string formatting instead of colons (`::text`) to prevent SQLAlchemy binding errors and ambiguous column references during `jsonb_set` operations.
- **Comprehensive Test Coverage**: Added ~110 new tests across all 4 test layers (backend, frontend, E2E, scripts) for entity audit logging, item custody events, cross-FRBR filtering, metadata refetch CLI, format mapping CLI, facet ARIA live region, facet URL sync, active filter strip, mobile facet drawer, wishlist tagging, loan button visibility, and shared collection UI. New test files: `test_entity_audit.py`, `test_item_custody.py`, `test_metadata_refetch.py` (backend), `facet-a11y-live-region.test.tsx`, `facet-url-sync.test.tsx`, `active-filter-strip.test.tsx`, `mobile-facet-drawer.test.tsx` (frontend), `cross_frbr_filtering.spec.ts`, `facet_url_sync.spec.ts`, `mobile_facet_drawer.spec.ts`, `facet_aria_live_region.spec.ts`, `facet_search_within.spec.ts`, `metadata_refetch_verification.spec.ts` (E2E), `fix_physical_kinds.bats`, `refetch_metadata.bats`, `format_mappings_validation.bats`, `makefile_tooling.bats` (scripts).
- **Cross-FRBR Filtering and Facet Counts**: Fixed several issues where filter counts defaulted to Item-level ("My items") even when browsing Works, Expressions, or the Global Library. Key fixes:
  - Facet counts now reflect the correct FRBR level: `COUNT(DISTINCT Manifestation.id)` for global, `COUNT(DISTINCT Work.id)` for works, `COUNT(DISTINCT Expression.id)` for expressions, and `COUNT(DISTINCT Item.id)` for items.
  - Lower-level entity attributes (Item-level: status, tags, collections; Manifestation-level: media category, physical kind) now correctly filter higher-level entities via cross-entity subqueries with `SELECT DISTINCT`.
  - Unauthenticated users no longer see user-specific facets (Collection Status, Progress, Tags, Named Collections) and receive correct global-level counts (no more 0-count for Media Category).
  - The `/stats/facets` endpoint now uses `@optional_auth` to support unauthenticated global catalog browsing.

## [0.7.10] - 2026-07-15

### Added

- **OpenSpec** support in development process
- **GIN Index on `catalog.works.meta->'genres'`**: Added Alembic migration `3177c5e97570` that creates a functional GIN index `idx_work_meta_genres_gin` using `(meta::jsonb->'genres') jsonb_path_ops` to accelerate faceted genre aggregation queries on the FRBR Work entity.
- **`ItemCustodyEvent` model** (`app/db/core.py`, migration `839197bcbabc`): CIDOC CRM-compliant immutable event log for tracking custody changes at the FRBR Item tier. Records acquisition, transfer, and condition events in an append-only `inventory.item_custody_events` table indexed on `item_id` and `recorded_at`, laying the groundwork for ActivityPub federation trust chains.
- **`EntityAuditLog` model** (`app/db/core.py`, migration `839197bcbabc`): Curation and edit history log for Work, Expression, and Manifestation tiers. Stores metadata edits, duplicate resolutions, and record merges in `inventory.entity_audit_logs` with composite index on `(entity_type, entity_id)`. Strictly separated from `ItemCustodyEvent` per FRBR ontology (abstract tiers cannot be "possessed").
- **`@require_physical_item` decorator** (`app/api/decorators.py`): Declarative FRBR boundary interceptor that rejects API requests with `item_id <= 0` before they reach handler logic, returning a structured `{"error": "...", "code": 400}` response. Eliminates brittle inline `if item_id <= 0:` guards scattered across route handlers.
- **Playwright E2E tests** (`frontend/__tests__/e2e/require_physical_item_interceptor.spec.ts`): End-to-end validation of UI behaviour when the interceptor rejects invalid item IDs, including API mock and live-server test variants.

### Changed

- **`DataManager.get_faceted_stats` — SQL aggregation**: Replaced the Python-memory `Counter` genre aggregation with a dialect-aware database-side query using `jsonb_array_elements_text`, `COUNT()`, and `GROUP BY` on PostgreSQL (with automatic SQLite fallback for the test suite). Reduces memory footprint and I/O for faceted navigation at scale.
- **`app/api/items.py` — FRBR boundary refactor**: Removed inline `if item_id <= 0:` guards from `add_item_to_collection`, `remove_item_from_collection`, and `get_item_collections` route handlers. Applied `@require_physical_item` decorator to centralise the boundary check. Refactored `update_item` docstring to document the intentional virtual-item routing.
- **`tests/test_lint_safeguards.py` — anchored regex**: Replaced naive `str.contains()` matching with anchored regular expressions (`^[^#\n]*#\s*pylint:\s*disable=`) so safeguard tests only catch actual directive comments and no longer produce false positives from occurrences in docstrings or string literals.
- **frontend/vitest.setup.ts**: Removed duplicate `/* ── next-intl mock ──...` section header comment at line 165.

### Fixed

- **PR #157 Review Fixes**: Hardened `DataManager.get_faceted_stats` to prevent SQL errors when `genres` is not an array, tightened linter regexes to avoid false positives inside strings, fixed context binding in Alembic migration tests, and corrected E2E API mock routes for physical item interceptors.

## [0.7.9] - 2026-07-10

### Added

- **Aesthetic Cover Watermarking (Phase 2)**: Added utility functions `add_center_watermark` and `apply_corner_watermark` (in `app/utils/covers.py` and `app/utils/llm_covers.py`) for low-transparency center watermarking of placeholders and corner watermarking of GenAI cover layouts. Integrated watermarking logic into background cron routines (`scripts/fetch_covers.py`) and the core cover pipeline (`process_cover_pipeline` in `app/utils/covers.py`). Generated `resources/images/iqoqo-logo.png` from the SVG source. Added `classifyCoverType` utility and `data-cover-type` attribute to `item-card.tsx` to expose cover type to E2E tests. Wrote comprehensive byte-comparison tests (`tests/test_covers.py` / `tests/test_fetch_covers.py`) and a Next.js E2E Playwright test (`frontend/__tests__/e2e/watermark_verification.spec.ts`) with baseline screenshot generation. Updated E2E seed (`tests/e2e/scripts/seed_e2e.py`) to create watermarked placeholder and LLM cover images for test data.
- **Frontend Internationalization (i18n)**: Implemented base `next-intl` internationalization routing layer on Next.js, added localized English (`frontend/messages/en.json`) and Polish (`frontend/messages/pl.json`) translation strings for all user-visible components and pages (Navbar, DashboardPage, Hero, GlobalStats, StatsCards, CurrentContext, FreshArrivals, Footer, LoginPage, RegisterPage, NotFound, and CookieConsent banner), deployed the interactive `LanguageToggle` selector, and updated frontend unit test mocks. Polish translations strictly use sentence casing.
- **Backend OpenAPI Integration**: Deployed OpenAPI/Swagger spec generation endpoint under `/api/docs/openapi.json` using `apispec` and `apispec-webframeworks`.
- **Testing Coverage**: Added unit tests for OpenAPI spec generation (`tests/test_openapi.py`), updated frontend navbar unit tests (`navbar.test.tsx`), and created a Playwright E2E test (`i18n_localization.spec.ts`) for localization switches.
- **Allegro Auth Handshake CLI**: Deployed `make allegro-auth` target wrapping the interactive `scripts/allegro_auth.py` script for local and Docker setups.
- **Allegro Status Checks**: Integrated Allegro API activation checks into `make status` / `scripts/iqoqo-status.sh` to report configured, active (token present), or pending handshake states.
- **Allegro Cover Refetch Fallback**: Integrated Allegro API cover retrieval into the background cover refetch pipeline (`fetch_external_api_cover` in `app/utils/covers.py`), adding support for both ISBN and non-ISBN identifiers.
- **Collection Management UX (Phase 3)**: Added full Create, Update, and Remove collection operations to `ManageCollectionsModal` with inline form, toast notifications, and mutation invalidation. Refactored `ItemCard` to include instant wishlist subtraction via hover-revealed `HeartOff` button, calling `DELETE /items/:id` directly. Implemented dynamic cross-filtering visual treatment in `SidebarFilters` - facets with zero result count are now disabled and visually muted unless currently selected.
- **E2E Coverage (Phase 3)**: Created `manage_collections.spec.ts` Playwright test for full CRUD modal workflow. Added instant wishlist subtraction E2E test to `wishlist_workflow.spec.ts` and dynamic facet cross-filtering E2E test to `faceted_catalog_sync.spec.ts`.
- **Unit Test Expansion**: Added unit tests for wishlist removal button rendering and callback behavior in `item-card.test.tsx`, collection creation via form in `manage-collections-modal.test.tsx`, and cross-filtering disabled/opacity-50 treatment in `sidebar-filters.test.tsx`.

### Fixed

- **Allegro User-Agent Header Correction**: Configured a dynamic `User-Agent` header (`iqoqo/{Config.VERSION} (+https://iqoqo.cc)`) based on the application version to avoid `403 EDGE_REQUEST_REJECTED` and `SERVICE_ERROR` blockages by the Allegro API. Applied the headers to OAuth token request, refresh request, and catalog/listing fetchers.
- **Allegro Tests Hardening**: Extended `tests/test_allegro.py` with mock assertions validating that the formatted `User-Agent` is correctly set in request headers.
- **Authlib Deprecation Warning**: Replaced deprecated `authlib.jose.errors` import with `joserfc.errors` in `app/api/auth.py` to prevent startup and runtime warnings.

### Removed

- **In-App Backup Script**: Removed `scripts/backup.py` and its APScheduler daily job (`scheduler.py`), consolidating all backup responsibilities into `scripts/cloud_backup.sh` (rclone-based, system cron). Removed `BACKUP_CRON_HOUR`, `BACKUP_CRON_MINUTE`, `BACKUP_DIR` config entries. The `make backup-run` / `backup-install` targets are now the sole backup mechanism. Tests `test_backup_crypto.py` and `test_backup_creation` removed.

## [0.7.8] - 2026-07-07

### Removed

- **Legacy Observability Stacks Decommissioned**: Removed Grafana Cloud (`docker-compose.grafana.yml`, `deploy/alloy/config.alloy`) and legacy Prometheus + Jaeger (`docker-compose.prometheus-jaeger.yml`, `deploy/otel-collector-prometheus-config.yaml`, `deploy/prometheus.yml`) configurations and targets.
- **`prometheus-flask-exporter` Dependency**: Cleaned up the unused Prometheus Python exporter package and `/metrics` rate limiter exemption checks, relying fully on the OpenTelemetry/OpenObserve stack.

### Changed

- **DevOps Skill Documentation**: Updated `.agents/skills/devops-observability-expert/SKILL.md` to remove legacy Jaeger reference and align with the consolidated OpenObserve-only architecture.
- **Monitoring Documentation**: Refactored `docs/MONITORING.md` to clean up decommissioned stacks, keeping only the unified OpenTelemetry + OpenObserve architecture.

### Fixed

- **Infrastructure Test Compatibilities**: Cleaned up `tests/test_infra_config.py` and `tests/test_payload_validation.py` to match the simplified `run.sh` configuration flow and metrics removal.
- **IDOR & BOLA Protection**: Restructured virtual and physical item update API endpoints (`_update_virtual_item` and `_update_physical_item` in `app/api/items.py`) to return `404 Not Found` instead of `403 Forbidden` for unauthorized requests to prevent information disclosure.
- **FRBR Ontology Boundary Guards**: Blocked physical state mutations (e.g., barcode, condition, lending status, borrower information) on virtual wishlist-level items.
- **Schema Validation Hardening**: Hardened `ItemCreateSchema` and `ItemUpdateSchema` in `app/api/schemas.py` to reject `id: 0`.
- **Database Ingest Service Fix**: Fixed a runtime `AttributeError` in `app/core/ingest.py` by replacing invalid `db.text` usage with SQLAlchemy `text()` executed via session, guarded by a Postgres dialect check.
- **Frontend Item Component Hardening**: Hidden the "History" tab and borrower/lending actions on virtual wishlist items in `item-sidebar.tsx` and `item-tabs.tsx`.
- **DevOps and Script Cleanup**: Modified `scripts/backup.py` to fail fast if `SECRET_KEY` is missing in non-dev/test environments, fixed base64url padding bugs in `tests/test_backup_crypto.py`, and updated `scripts/sync_permissions.py` to strip block comments.
- **Mypy Relationship Typing**: Typed the `Role.permissions` and `User.roles` relationships in `app/db/auth.py` with `Mapped` and `relationship()` to avoid type ignores.
- **Testing Coverage Expansion**: Added pytest backend suite `tests/test_api_items_078.py`, Vitest component suite `item-card-078.test.tsx`, and E2E Playwright test assertions in `wishlist_workflow.spec.ts`.

## [0.7.7] - 2026-07-07

### Added

- **Offline Diagnostics — `make status`**: Introduced `scripts/iqoqo-status.sh`, a comprehensive 436-line bash health check script that inspects all deployment layers: container states (healthchecks, uptime), Redis connectivity and queue depth, PostgreSQL connections and migration version, Celery worker stability and OTel exporter health, API `/api/health` endpoint and gunicorn workers, Nginx config syntax and 5xx rates, cover file count and disk usage, and Docker system health. New `status` target in the `Makefile` with `--stack preview|prod` support. Exit codes: `0` (healthy), `1` (warnings), `2` (errors).
- **Product Manager Skill**: Added `.agents/skills/product-manager/SKILL.md` — structured agent skill for feature scoping, vertical slicing, UX advocacy, and roadmap planning aligned with FRBR ontology and iqoqo's testing triangle philosophy.
- **DevOps Skill Documentation**: Enhanced `.agents/skills/devops-observability-expert/SKILL.md` with offline diagnostics workflow (`make status` before querying OpenObserve).
- **API Client Timeout**: Added 15-second timeout to the axios-based frontend API client to prevent hung requests.

### Changed

- **Exception Hardening in OAuth Flow**: Narrowed broad `except Exception` clauses in `app/api/auth.py` to specific exception types (`OAuthError` for OAuth init/authorize, `JoseError` for ID token parsing, `SQLAlchemyError` for user persistence, `pyjwt.PyJWTError` for JWT generation), improving error diagnostics and preventing silent catch-all masking.

### Fixed

- **Infrastructure Test Compatibility**: Updated `tests/test_infra_config.py` to align with the new status script environment detection.

## [0.7.6] - 2026-07-06

### Added

- **OpenObserve Browser RUM & Logs Integration**: Integrated `@openobserve/browser-rum` and `@openobserve/browser-logs` client-side SDKs. Created the `BrowserOpenObserveRum` component to load the SDKs dynamically, start session replay recording, and propagate authenticated user context (`useProfile`). Added Playwright E2E tests verifying client-side RUM initialization.
- **RUM Configuration Propagation**: Updated `.env.example`, `.env`, `.env.dev`, `.env.test`, and `frontend/.env.example` with OpenObserve RUM variables. Updated `run.sh` to forward these configuration options as `NEXT_PUBLIC_` variables to Next.js.
- **OpenTelemetry Distributed Tracing & Dynatrace Integration**: Implemented OpenTelemetry auto-instrumentation across Flask API, Celery background worker, and Next.js frontend services. Added `deploy/otel-collector-config.yaml` to export traces and metrics (Redis, PostgreSQL, and Docker stats) to Dynatrace via the OpenTelemetry Collector. Added tracing configuration parameters to `docker-compose.yml`, `run.sh`, and `.env.example`.
- **Frontend Telemetry Registration**: Created `frontend/instrumentation.ts` utilizing `@vercel/otel` for frontend trace propagation.
- **Devcontainer Sandbox Configuration**: Introduced `.devcontainer/Dockerfile` and `.devcontainer/devcontainer.template.json` template setup with Ubuntu 24.04 and workspace bind-mounts to simplify sandbox environment deployment.
- **Database Migration Make Targets**: Added `db-stamp` and `db-upgrade` targets to the `Makefile` (supporting both docker and local run modes) to simplify schema upgrades and migrations version synchronization.
- **Browser Web Vitals Instrumentation (Layer 5)**: Added `frontend/components/browser-telemetry.tsx`, a null-rendering `'use client'` component that dynamically loads the OpenTelemetry Web SDK post-hydration. Instruments DOM document load events (Core Web Vitals) and user interactions (clicks, submits). Traces are shipped via OTLP HTTP to the OTel Collector with CORS whitelisted for `localhost:3000`.
- **Nginx Native OTel Module (Layer 6)**: Added `deploy/Dockerfile.nginx` (Debian-based `nginx:1.25` with `nginx-module-otel`) and `deploy/nginx-main.conf` (loads `ngx_otel_module.so`, configures gRPC OTLP export, injects `trace_id`/`span_id` into the access log). The nginx service in `docker-compose.yml` now builds from `deploy/Dockerfile.nginx` instead of pulling `nginx:1.25-alpine`.
- **OpenAI LLM Telemetry (Layer 7)**: Added `opentelemetry-instrumentation-openai` to `requirements.txt`. Automatically captures token consumption, prompt payloads, model parameters, and generation latency as OTel spans without code changes.
- **PostgreSQL & Redis Native Metrics (Layer 8)**: Added `postgresql` and `redis` native receivers to `deploy/otel-collector-local.yaml`. The OTel Collector now scrapes engine-internal metrics (dead tuples, cache hit ratio, memory fragmentation, eviction rates) directly from the database and cache containers.
- **Legacy Prometheus + Jaeger Stack Preserved**: Moved the old `docker-compose.monitoring.yml` contents to a new `docker-compose.prometheus-jaeger.yml` for operators who prefer PromQL/Jaeger UI. New Makefile targets: `make monitoring-legacy-start` / `make monitoring-legacy-stop`.

### Changed

- **Default Observability Backend**: Replaced Prometheus + Jaeger + cAdvisor as the default local monitoring stack with **OpenObserve** (Rust-based unified backend, Apache Parquet storage, standard SQL queries). New `docker-compose.monitoring.yml` defines OpenObserve + OTel Collector. Makefile targets `monitoring-start`/`monitoring-stop` now target OpenObserve. `run.sh` dev-mode monitoring startup updated to use `iqoqo-openobserve` container naming.
- **OTel Collector Config**: Added new `deploy/otel-collector-local.yaml` targeting OpenObserve. CORS enabled on the OTLP HTTP receiver for browser-side traces. Metrics pipeline now includes `docker_stats`, `postgresql`, and `redis` receivers.
- **`.env.example` Observability Section**: Replaced legacy Prometheus/Jaeger port variables with new `OPENOBSERVE_HOST_PORT`, `OPENOBSERVE_ROOT_USER`, `OPENOBSERVE_ROOT_PASSWORD`, `OTEL_GRPC_HOST_PORT`, `OTEL_HTTP_HOST_PORT`, `OTEL_METRICS_EXPORTER`, `OTEL_LOGS_EXPORTER`, `OTEL_PYTHON_LOGGING_AUTO_INSTRUMENTATION_ENABLED`, and `NEXT_PUBLIC_OTEL_COLLECTOR_URL` variables.
- **Makefile Help Text**: Added monitoring targets section to `make help` output.

### Fixed

- **Release Workflow Cache and Actions Deprecation**: Upgraded `docker/build-push-action` to `v6` and `softprops/action-gh-release` to `v2` to target modern Node.js versions. Configured buildx to use `ignore-error=true` for cache saving to prevent pipeline failures from transient cache reservation issues.
- **Infrastructure Validation Tests**: Added a `--validate-only` flag to `run.sh` and updated `tests/test_infra_config.py` to use it, preventing timeouts and subprocess hangs when verifying configurations.
- **Frontend Build and Lint Pipeline**: Ignored the `.next-e2e` build directory in ESLint configuration to skip generated chunks, removed unused variables in E2E integration specs, and bypassed a React hooks setState-in-effect warning on the Collection page to ensure a clean build.
- **Wishlist Detail View**: Fixed `_get_virtual_item_detail` in `app/api/items.py` to return work-level details for virtual items when they lack a manifestation, resolving `404 Not Found` and `UnboundLocalError` issues in collection detail navigation.
- **Wishlist Invalidation Scope**: Extended frontend query invalidation scope in `useAddItem` React Query hook and `AddToCollectionDropdown` component to invalidate `worksShelf` and `expressionsShelf` on wishlist changes, preventing items from disappearing from shelf views after reload.
- **Add Manifestation to Wishlist**: Configured the `/api/manifestations/<id>/add` endpoint to create a `UserWorkIntent` instead of a physical `Item` when `collection_status == "wish_list"`. Added a corresponding "Add to Wishlist" option to the manifestation detail page's dropdown.

## [0.7.5] - 2026-06-10

### Fixed

- **Missing `sync_db_permissions.py` on preview instance**: Copied the lightweight `scripts/sync_db_permissions.py` from production to the preview codebase and added `./scripts` volume mount in `docker-compose.yml` so pre-built images pick up the local script. The script syncs permissions and roles from `shared/permissions.yaml` into the DB at container startup without clobbering existing assignments.

## [0.7.4] - 2026-06-08

### Fixed

- **Database Permissions Sync on Startup**: Modified the `web` service startup command in `docker-compose.yml` to automatically execute `scripts/sync_db_permissions.py` after database migration upgrades. This ensures that new permissions (such as `write:item`) are automatically populated and assigned to user roles when deploying container updates, resolving 403 Forbidden errors when users attempt to add manifestations to their collections.
- **Production Deployment Exit Status**: Fixed a bash short-circuit bug in `run.sh` that caused the script to exit with code `1` (triggering `make: *** [Makefile:171: start] Error 1` failures) upon successful production deployment. Replaced the `[ "$MODE" != "prod" ] && echo` line with a proper `if` block.
- **Collection Grid Scope Resolution**: Fixed a regression where the Collection view was still passing `true` for the `includePublic` parameter to `useInfiniteItems`, causing other users' public items to appear in the user's private collection with a "Request Loan" button instead of the status dropdowns.

## [0.7.3] - 2026-06-07

### Added

- **Bulk Cover Retry Command**: Added `retry-missing-covers` target in the `Makefile`, allowing bulk processing of missing manifestation covers. Supports target mode parameterization (e.g., `make retry-missing-covers preview` or `make retry-missing-covers prod`) to align with environment-specific configurations.

### Fixed

- **Stuck Cover Tasks Cleanup**: Automatically scans and resets cover tasks stuck in `pending` or `processing` states for more than 30 minutes to `failed` state during app startup.
- **Dynamic Cover Status Timestamps**: Automatically updates `cover_status_updated_at` in manifestation metadata whenever `cover_status` is updated via `update_meta`.

## [0.7.2] - 2026-06-06

### Added

- **Grafana Cloud Monitoring Integration**: Created `deploy/alloy/config.alloy` and `docker-compose.monitoring.yml` to set up Grafana Alloy and cAdvisor monitoring on preview (`pre.iqoqo.cc`) and production hosts, capturing Flask API, Next.js frontend, cAdvisor container, and host metrics/logs (via systemd journald and docker daemon sockets).
- **Observability Documentation**: Added `docs/MONITORING.md` guide outlining architecture, security zero-trust configurations (Nginx public block on `/metrics`), and deployment methods.

### Fixed

- **Database Migrations PG Identity Safeguard**: Wrapped `llm_telemetry` `id` column dropping operations behind `is_pg_identity` check in `52b02a37b16b_add_lending_tables.py` migration script, preventing syntax error crashes when running migrations against cloned PostgreSQL databases.

## [0.7.1] - 2026-06-04

### Added

- **Environment Data Cloning**: Added `scripts/clone.sh` bash script to duplicate databases and sync image assets (covers/gallery) between environments.
- **Dynamic Makefile Targets**: Updated the `Makefile` with dynamic `start` and `stop` targets supporting development, preview, and production modes, along with optional `--prebuilt` flags.

### Fixed

- **Roadmap Database Migrations**: Added missing database migration script to generate `reading_roadmaps` and `roadmap_items` tables, fixing the silent failure when attempting to create a new reading roadmap in the UI.
- **Item History Visibility**: Restricted the visibility of the item history tab in the frontend based on user permissions to prevent "Failed to load item history" errors for unauthorized or unauthenticated users.
- **Collection Grid Scope**: Changed `includePublic` default value to `false` in `useInfiniteItems` to ensure user's private collection grid only contains their own items, resolving incorrect linking to other users' public copies.
- **Idempotent Migration Cleanup**: Guarded `batch_alter_table` calls inside the stale-table cleanup migration block behind `table_exists` checks to ensure the migration executes safely on partially-migrated databases.
- **Taxonomies Cross-Faceted Filtering**: Added backend support for `collection_status` filtering in the `/api/taxonomies` endpoint, enabling cross-faceted narrowing based on the item's collection status.
- **useTaxonomies Hook JSDoc Return Type**: Updated the JSDoc return type of the `useTaxonomies` React hook to correctly return `TaxonomiesResponse` instead of `ApiResponse<TaxonomiesResponse>` to match the query function's actual return value.

## [0.7.0] - 2026-05-20

### Added

- **Infinite Scroll**:
  - Replaced manual Previous/Next pagination in the Collection view with lazy loading via `IntersectionObserver`.
  - Two new React Query hooks: `useInfiniteItems` and `useInfiniteManifestations` using `useInfiniteQuery` with page-based `getNextPageParam`.
  - Vitest unit tests for infinite query hooks (`infinite-hooks.test.tsx`).
  - Playwright E2E test for scroll-triggered data fetching (`infinite_scroll.spec.ts`).
  - Added infinite scroll support for Works and Expressions shelves with `useInfiniteWorksShelf` and `useInfiniteExpressionsShelf` hooks.
  - Implemented backend pagination for `GET /api/works/shelf` and `GET /api/expressions/shelf` with `limit` and `offset` query parameters.

- **Library Sharing & Public Discovery (Phase 1)**:
  - **Public Profiles**: Users can opt-in to public profiles via `u/[public_username]`.
  - **Shared Collections**: Secure token-based sharing for filtered views (e.g., Wishlist, Reading list).
  - **Granular Privacy**: New `is_hidden` toggle for items to exclude specific copies from public views.
  - **"Smart Check" Inventory Tool**: Visitor-facing tool to check if a manifestation/work exists in a user's library.
  - **i18n Foundation**: Integrated `next-intl` for multi-language support (EN, PL).
  - **Social Metadata**: Added `public_username` and `bio` to user profiles.
  - **Web Share Integration**: New `ShareButton` with native Web Share API support and clipboard fallback.

- **Custom Taxonomies & Collections (Step 3)**:
  - **Facet Mini-Search**: Added sticky client-side search input to each facet list (Tags, Genres, Publishers) in `sidebar-filters.tsx` via a new `SearchableFacet` sub-component with real-time `includes()` filtering.
  - **User Collections CRUD**: Full REST API (`app/api/collections.py`) for hierarchical `UserCollection` folders with parent-child validation, cycle detection, and child-deletion protection.
  - **Quick-Create Collection**: `collection-quick-add.tsx` — inline form in "Add to Collection" dropdowns for on-the-fly folder creation.
  - **Manage Collections Modal**: `manage-collections-modal.tsx` — dedicated modal for listing, renaming, and deleting custom collections with React Query mutation lifecycle.
  - **Clickable Taxonomy Pivots**: `DiscoveryPivot` component wraps tags, genres, and publishers as `<Link>` badges that navigate to the discovery grid pre-filtered by that value.
  - **TaxonomyEditor**: Unified component in `item-header.tsx` / `item-tabs.tsx` for editing tags, genres, publisher assignments on items.
- **Crowdfunding & Upstream Sustainability**:
  - Added GitHub Sponsors and Buy Me a Coffee links to the app footer (`frontend/components/dashboard/footer.tsx`).
  - Added "Support & Upstream Sustainability" section to `README.md` with sponsorship links and context on development cost offsets.

- **Backend Architecture**:
  - `SharedCollection` model with automated secure token generation.
  - Cascade deletes for social data when a user account is removed.
  - BOLA protection for all visibility and sharing endpoints.
- **Quality Assurance**:
  - Extended backend test suite for pagination, visibility gates, and social models.
  - Vitest unit tests for core UI components (`ShareButton`, `EmptyState`).
  - Playwright E2E coverage for public profile discovery and privacy management.

### Fixed

- **Faceted Navigation — Scoped Facets & Non-Empty Results**:
  - Genre filter now correctly handles JSON array (`Work.meta["genres"]`) and scalar (`Work.meta["genre"]`) values — uses JSONB `@>` on PostgreSQL, ILIKE fallback on SQLite.
  - Genre facet now shows only genres present in the current user's works (previously returned a hardcoded ~200-genre list).
  - Tags facet now scoped to tags attached to the current user's items (previously global).
  - Publishers facet now scoped to publishers from the current user's items (previously global).
  - Extracted shared `apply_genre_filter` helper into `app/api/filters.py`.
- **Serialization Reliability**: Resolved `AttributeError` in public API when serializing complex FRBR relationships for unauthenticated views.
- **Database Constraints**: Fixed `NOT NULL` constraint violations in SQLite during user deletion by correctly implementing relationship cascades.
- **Taxonomies Query**: Fixed PostgreSQL json type distinct error in `/api/taxonomies` by querying distinct Work IDs prior to metadata extraction.

## [0.6.0] - 2026-05-10

### Added

- **Scanner Strategy Pattern**: Extracted complex barcode lookup logic into a dedicated strategy layer (`app/strategies/lookup.py`).
  - Concrete strategies for **Books** (ISBN), **Audio** (Discogs/MusicBrainz), **Video** (TMDB), **Board Games** (BGG), and **Puzzles**.
  - `LookupStrategyFactory` for intelligent routing based on frontend hints.
- **Dual Intent Scanning**: The scanner success card now offers "Add to Library" vs. "Add to Wishlist" intents, allowing users to track desired items without immediate ownership.
- **Lint Safeguards**: Added a permanent automated test (`tests/test_lint_safeguards.py`) that strictly forbids the use of `# pylint: disable=too-many-return-statements` across the `app/` codebase.
- **DevOps & Deployment**:
  - GitHub Actions workflow (`deploy.yml`) to build and push Docker images to `ghcr.io` on push to `main` and semver tags.
  - `docker-compose.prebuilt.yml` override to run pre-built images from `ghcr.io` (requires Docker Compose v2.24+).
  - `--prebuilt` flag to `run.sh` to skip local build and pull from registry.
- **Cloud Backups**:
  - `scripts/cloud_backup.sh` — rclone-based backup of PostgreSQL + asset volumes.
  - `.agents/skills/cloud-backup-setup/SKILL.md` — agentic skill to guide rclone setup.
  - `docs/BACKUPS.md` — documentation for cloud backup configuration.
- **Instance Maintenance**:
  - `MAINTENANCE_MODE` instance setting toggle in Admin → Internal Settings.
- **UI & Discovery**:
  - GitHub repository link button in landing page Hero component.

### Changed

- **Refactored API**: Completely refactored `app/api/scanner.py` to eliminate cyclomatic complexity and satisfy strict linting rules.
- **Global Code Hygiene**: Removed all instances of `too-many-return-statements` silencers from `admin.py`, `manifestations.py`, `decorators.py`, and `config_service.py` by refactoring logic into smaller, testable helpers.
- **Standardized Image Uploads**: `upload_manifestation_image()` now accepts a dynamic `source` form field (default: `user_upload`), enabling scanner integrations and automated fallbacks to tag their contributions correctly.

### Fixed

- **Mock Integrity**: Updated and hardened the scanner test suite (`tests/test_api_scanner.py`) to reflect the new strategy architecture and prevent `MagicMock` serialization leaks in JSON responses.

## [0.5.0] - 2026-05-01

### Added

- **Manual Cover Upload**: `ManualEntryForm` now accepts a cover image file during manual entry fallback, which is uploaded to the backend after the item is saved.
- **Ontology & Tracking**:
  - **Board Game Statuses**: Added `want_to_play` to the canonical status list to support game wishlisting.
  - **Metadata Provenance**: Integrated automated `data_source` tracking for Discogs, TMDB, BGG, and Google Books/Open Library lookups, providing clear attribution badges in the UI.
- **Smart AI Capabilities**:
  - **Media-Aware AI Art**: Expanded LLM image generation prompts to use media-specific prefixes (e.g., "Cinematic movie poster" for films, "Box art" for games), significantly improving the quality of AI-generated covers for non-book items.
- **Admin UX**:
  - **RBAC Descriptions**: Added descriptive tooltips to the Role-Based Access Control sheet to clarify user permission boundaries.
- **Media Taxonomy SSoT**: Implemented a Single Source of Truth for the iqoqo media taxonomy (categories, formats, and statuses) in `shared/taxonomy.yaml`.
- **Code Generation Engine**: New `scripts/generate_taxonomy.py` automatically produces synchronized Python (`app/core/taxonomy.py`), TypeScript (`frontend/types/taxonomy.ts`), and RDF (`docs/ontology/taxonomy.ttl`) artifacts.
- **Audiobook Category**: Promoted Audiobooks to a top-level media category (splitting from Text) with specialized progress tracking and image labels.
- **Integrity Tests**: Added `tests/test_taxonomy_generation.py` to ensure committed generated files never drift from the YAML source.

### Changed

- **Format Rename**: Renamed the generic `puzzle` format to `jigsaw_puzzle` for clarity and future extension.
- **Dynamic Image Labels**: The `MultiImageUploader` now dynamically adapts its labels based on the item category (e.g., "Disc" for music, "Dust Jacket" for books, "Box Contents" for games).
- **Consolidated Taxonomy**: Refactored `app/db/core.py` and `frontend/types/frbr.ts` to re-export from the generated taxonomy, eliminating attribute drift across the stack.

### Fixed

- **Firefox Camera Memory Leak**: Hardened `CameraCapture` `useEffect` cleanup to prevent dangling `enumerateDevices` promise callbacks from updating state after unmount.
- **Profile Settings**: Resolved a critical bug where the "Display Name" field was read-only and didn't persist changes to the database.
- **Aesthetic Consistency**: Standardized user metadata table colors to use semantic theme tokens instead of hardcoded classes.
- **Image Resolution**: Fixed broken fallback cover image paths on production environments by routing all asset resolution through the centralized `getCoverUrl` utility.
- **Component Stability**: Resolved JSX syntax errors in the Puzzle and Video metadata components.
- **Migration Chain Repair**: Fixed a broken Alembic migration chain where a revision referenced a non-existent ID (`fix_llm_telemetry_sequence`).
- **Scanner Media Detection**: Hardened media type detection in the scanner API to correctly map generic hints (`audio`, `video`) to canonical formats.
- **Security**: Patched PII Leakage/User Enumeration by enforcing exact matches on email wildcard searches.

### Database Migrations

- `9f5598cf6467_add_audiobook_category_and_rename_puzzle`: Moves Audiobook manifestations from `text` to `audiobook` category and renames `puzzle` format to `jigsaw_puzzle` in manifestation metadata.

### Changed (UX)

- **Graceful Lookup Failure**: When API/LLM/Vision extraction fails, the scanner now prominently routes the user to the `ManualEntryForm` with the scanned EAN pre-filled via `initialIdentifier`.
- **Additional Scans Pre-selection**: `MultiImageUploader` now intelligently defaults the scan label based on the current item's media type (e.g., `"front"` for books, `"disc"` for CDs).
- **Cover Editor Mobile Guard**: The heavy Canvas-based Cover Art Editor is now hidden on screens narrower than the `md` Tailwind breakpoint (768px). A clear message directs users to an iPad or desktop browser for cover editing.

## [0.4.1] - 2026-04-20

### Added

- **API Cover Fallback**: All item and manifestation endpoints now fallback to `meta['cover_url']` if the primary `cover_url` column is missing (e.g., from external metadata extraction).
- **Comprehensive Infrastructure Tests**: 10 new tests covering API fallbacks and DB connection pool configuration.

### Fixed

- **Database Stability**: Implemented explicit `db.session.remove()` in `@app.teardown_appcontext` to resolve connection pool exhaustion under load.
- **Celery Worker Deadlocks**: Replaced `--pool=solo` band-aid with a thread-safe `--pool=threads` configuration (configurable via `CELERY_POOL`) and added `worker_process_init` signal to ensure clean database engine disposal after process forks.
- **Sequence Desync**: Fixed PostgreSQL identity sequence desync for the `llm_telemetry` table using a dynamic sequence lookup migration.
- **Retry Script**: Hardened `retry_missing_covers.py` query filters and added type-safe dry-run output.

### Changed

- **Config**: Added `CELERY_POOL`, `CELERY_CONCURRENCY`, and SQLAlchemy pool settings to `.env.example`.

## [0.4.0] - 2026-04-15

### Added

- **Item Interaction & Provenance**:
  - **Status Change Logging**: Automated tracking of item status history in the `ItemStatusLog` table, reachable via `GET /items/<id>/logs`.
  - **Item Provenance Timeline**: New **History** tab in the item UI displaying a chronological log of all lifecycle events.
  - **Multi-Scan Gallery**: Support for storing and viewing additional manifestation scans (discs, booklets, back covers) via the `ImageScan` model and a dedicated **Gallery** tab.
  - **Custom Provenance Headers**: Modified cover image serving to inject `X-Manifestation-ID` and `X-Image-Source` HTTP headers for asset traceability.
  - **Metadata Attribution**: Display of metadata source (e.g., "Sourced from Google Books") in the item details view.
- **Media-Specific UX**:
  - **Polymorphic Action Panel**: Integrated context-aware buttons for Books ("Log Reading Progress"), Audio ("Now Listening"), Video ("Now Watching"), and Games ("Log Play").
- **Search Hardening**: Restored `search_vector` and FTS indexes to the `Work` model to ensure robust metadata searching for video and board game Cast, Directors, and Mechanics.

- **Test Stability**: Resolved a SQLAlchemy `NoReferencedTableError` occurring during testing by correctly synchronizing the `_USE_PG` schema calculation flag in `app/db/core.py` with `app/db/audio.py` for test environment compatibility.
- **Admin API Hardening**: Enforced immutability for the `admin` role's permissions API to prevent accidental lockout, and clamped pagination limits to 100 on the `/admin/users` endpoint to mitigate DoS vectors.

### Database Migrations

- Added `item_status_logs` table for tracking history.
- Added `image_scans` table for manifestation galleries.
- Re-initialized Postgres-specific search vectors for the `Work` model.

## [0.3.0] - 2026-04-11

### Added

- **Ontology Expansion**: Support for Video (Film, Series), Board Games, and Jigsaw Puzzles via FRBRoo `ManifestationContribution` (Studio/Distributor) and `ContainerAggregation` (Box Contents).
- **External API Integrations**: Integrated TMDB (The Movie Database), BGG (BoardGameGeek), Allegro (Retail), and UPCItemDB for robust barcode fallback resolution and rich metadata fetching.
- **Async Task Queue**: Implemented a `ThreadPoolExecutor` (`app/core/tasks.py`) for executing and polling LLM Vision cover metadata extractions asynchronously without blocking the UI.
- **UI Attributions**: Added `TmdbAttribution` and `BggAttribution` components to comply with external API Terms of Service.
- **Background Tasks**: Centralized APScheduler for recurring maintenance (e.g., daily automated backups).
- **Navigation UX**: Added "View in My Collection" button to manifestation details, allowing users to jump directly to their owned items.
- **Telemetry Hardening**: Refactored `LLMTelemetry` to handle high-concurrency event logging with non-blocking database indexes.
- **Scanner Fallbacks**: Added a `ManualEntryForm` UX to handle scenarios where barcode/ISBN lookups timeout or return no results.
- **Desktop Scanner UX**: `CameraCapture` now detects available media devices. If no rear camera is detected (e.g., Desktop), it automatically defaults to a clean Drag & Drop file uploader UI.

### Changed

- **Scheduler Gating**: Background tasks are now gated by `SCHEDULER_AUTOSTART` to prevent side effects in CLI and test environments.
- **Backup Script**: Isolated `sys.path` mutations to prevent environment pollution when the backup module is imported.

### Fixed

- **Manifestation Ownership**: Implemented `@optional_auth` decorator for `/manifestations` endpoints to correctly detect `user_owns` status for authenticated users.
- **Image Rotation**: Applied `PIL.ImageOps.exif_transpose` within the image processing pipeline to automatically fix the 90-degree rotation bug caused by smartphone EXIF metadata tags during cover uploads.

### Documentation

- **Backups**: Documented the Scheduled Backups system and environment configuration in `docs/ARCHITECTURE.md`.

### Database Migrations

- Introduced multi-schema architecture (`catalog`, `inventory`, `auth`).
- Added DB-level `CheckConstraint` to `ContainerAggregation` to ensure data integrity of board game components.

## [0.2.0] - 2026-04-03

### Added

- **Audio Support**: Full support for Vinyls, CDs, and Audiobooks via FRBRoo Event-Based Modeling.
- **Multiple Scans**: Added a secondary image upload system to manifestations (Disc, Inlay, Box, Back Cover).
- **Audio UI**: Item views now dynamically render `Tracklists`, `Matrix Numbers`, `Pressing IDs`, and `Labels` for supported media types.
- **Categorized Statuses**: Reorganized the item status dropdown into functional categories (Availability, Reading, Listening, Acquisition) for better collection management.
- **New Item Statuses**: Added `Damaged`, `Listening`, `Listened`, `Ordered`, and `Lost` to the canonical status list.
- **E2E Acquisition Tests**: New Playwright test suite covering Book, CD, and Vinyl ingestion via ISBN lookup, barcode scanning, and cover art analysis.

### Changed

- **Vision Waterfall**: Hardened exception handling to ensure robust fallback from Gemini to local backends (Ollama, Tesseract) during API or network failures.
- **UI Refinement**: Updated `ItemSidebar` to include the `MultiImageUploader` and categorized status selection.
- **Infrastructure**: Added `GALLERY_DIR` for storing secondary manifestation scans.

## [0.1.0] - 2026-03-28

### Added

- **Vision-based Metadata Extraction**: Added ability to extract `Title` and `Authors` from cover images via Gemini, Ollama (llava), or Tesseract OCR.
- **New Endpoints**: Added `POST /api/vision/extract` for handling cover image uploads (max 10MB) and extraction.
- **Full-Text Search**: Added PostgreSQL `TSVECTOR` columns (`fts_simple`) to `Work` and `Manifestation` for optimized searching.
- **LLM Permissions & Telemetry**: Introduced granular RBAC permissions (`LLM_GENERATE_COVER`, `LLM_GENERATE_METADATA`, `LLM_GENERATE_CLOUD`), a global `ALLOW_LLM` feature flag, and per-user telemetry tracking (duration/cost).
- **Manual Entry Extensions**: Added support for `ISBN` and `PublicationDate` when creating items manually.

### Changed

- **Proxy & CORS**: Updated `ProxyFix` to include `x_port=1` and enabled `supports_credentials=True` for OAuth sessions.
- **Code Formatting**: Updated Prettier configuration to use double quotes (`singleQuote: false`).
- **Dependencies**: Added `tesseract-ocr` system dependency to the Dockerfile.

## [0.0.7] - 2026-03-22

### Added

- **Owner-Scoped Dashboard Stats:** `GET /api/stats` now requires authentication and returns statistics scoped to the authenticated user's collection. FRBR entity counts (works, expressions, manifestations) use `DISTINCT` joins to avoid inflation when multiple items share the same manifestation.
- **`/api/config` Endpoint:** New public endpoint exposing runtime feature flags to the frontend (initially `FEDERATION_ENABLED`). Does not require authentication.
- **`unread` Item Status:** Added `unread` as a canonical item status to `ITEM_STATUSES`, enabling users to mark items as unread. Collection filter bar and sidebar now include an "Unread" filter option.
- **Manual Item Creation:** New `POST /api/items/manual` endpoint allowing users to add items by title/author/ISBN without scanning, backed by the `useAddManualItem` React Query mutation hook.
- **Federation Feature Flag:** Added `FEDERATION_ENABLED` environment variable. Federation-related UI (profile consent, federation tab on item detail) is now hidden behind this flag via `useAppConfig`.
- **`Makefile` `init` target:** Added `make init` for local dev bootstrap (creates venv, installs requirements, installs frontend node modules).

### Changed

- **Performance — Stats Query:** Replaced N+1 `COUNT` queries per status in `DataManager.get_stats()` with a single `GROUP BY Item.status` aggregate query, reducing DB round-trips from 7+ to 1.
- **Correctness — FRBR Subqueries:** Replaced `scalar_subquery()` (single-value context) with `.subquery()` in multi-row `IN(...)` filter chains inside `DataManager.get_stats()` to correctly communicate intent and avoid dialect edge-cases.
- **Collection page — URL sync:** Fixed trailing `?` appended to the URL when all filter/sort params are at their defaults (e.g. `/collection?` → `/collection`).
- **Collection page — Sort options:** Wired all 5 sort options end-to-end: "Recently updated" (default), "Recently added", "Title A-Z", "Title Z-A", and "Author". The `useItems` hook now passes `sort` to the API, and the backend's `GET /items` endpoint correctly handles each value.
- **Frontend JSDoc:** Added thorough JSDoc comments to all major frontend components, hooks, pages, and API utilities.
- **`Navbar` logout:** Added error handling to the logout flow and clears the React Query cache on sign-out.
- **Dockerfile:** Bumped base image to `python:3.14-slim`.
- **GitHub Actions quality workflow:** Updated branch targets, pinned Postgres image version, and adjusted artifact retention.
- **Markdownlint config:** Added `.pytest_cache` and `.agents/rules` to the markdownlint exclusion list (auto-generated/IDE files with non-standard formatting).

### Fixed

- **`Footer` JSDoc:** Corrected copy-paste error — JSDoc described the component as a "Sticky top navigation bar" instead of the site footer.
- **README code blocks:** Fixed four fenced code blocks in the Data Management section tagged as ` ```markdown ` (should be ` ```bash `), improving syntax highlighting.
- **README link:** Fixed broken "Installation Guide" link that pointed to a Google search URL instead of `docs/INSTALL.md#data-importexport`.
- **`get_alerts.sh` stderr redirect:** Fixed `2>&1 > .alerts.json` (stderr went to terminal) to `> .alerts.json 2>&1` (both streams captured in file).

### Database Migrations

No schema migrations are required for this release. The `unread` status is a new allowed value for the existing `Item.status` string column — no column type or constraint changes are needed.

## [0.0.6] - 2026-03-16

### Added

- **Authentication Prep:** Introduced foundational environment variables for the upcoming user profiles and SSO authentication (`JWT_SECRET_KEY`, `AUTH_SECRET`, Google OAuth secrets, and default admin credentials).
- **Cover Image Validation:** Added support for blocking known junk/placeholder covers by filtering them through pHash hex strings via the `IQOQO_KNOWN_JUNK_PHASHES` environment variable.
- **Full-Text Search:** Implemented item search functionality on the `/api/items` endpoint. Users and the frontend can now filter items by title using the `q` query parameter.
- **Testing:** Added robust backend API tests (`test_search_items_by_title`) to ensure full-text search accuracy and proper filtering of non-matching results.

### Changed

- Updated `.env.example` to include the new required system variables (Auth keys, Admin details, and `NEXT_PUBLIC_FRONTEND_URL`).
