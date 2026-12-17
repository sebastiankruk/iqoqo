## Why

Families and co-located households sharing physical shelves currently maintain isolated iqoqo accounts with no unified Home Library view, no shared shelf location maintenance, no household-aware duplicate purchase warnings during `/scan`, and no way to log independent personal reading progress on a family member's copy without initiating formal ActivityPub/friend Loan requests (`C190` — target `v1.4.0`).

## What Changes

- **FRBR-Pure Household & Personal Reading Data Model (`app/db/auth.py`, `app/db/core.py`, Alembic `v1_4_0_households_and_reading`):**
  - Add `auth.households`, `auth.household_members` (`owner`/`member` role, `auto_share_items` toggle), and `auth.household_invites` (SHA-256 `token_hash`, TTL, `max_uses`, revocation).
  - Add nullable `household_id` on `inventory.items` (`ON DELETE SET NULL`) while strictly preserving individual `Item.owner_id` provenance so leaving a household cleanly unlinks `household_id` without losing items.
  - Add `inventory.user_item_reading_states` (`(user_id, item_id)` unique) so each household member tracks independent reading status and reading sessions on shared household copies.
- **Household APIs, Shared Location Editing, Scan Guard & Reading Isolation (`app/core/household_service.py`, `app/api/households.py`, `app/api/items.py`, `app/core/search_service.py`, `app/core/frbr_service.py`, `app/api/docs.py`):**
  - Expose Household CRUD, membership/backfill sharing, invite creation (returning raw URL once), strictly non-mutating `GET /api/households/invites/<token>` preview, `POST .../accept`, and member departure/removal cleanup (with `FEDERATION_HEAD_MODE` guards).
  - Support `scope=household` in `GET /api/items`, `GET /api/facets`, `GET /api/stats`, and `compute_work_reading_rollup()`, permit household members to edit `Item.physical_location` (while keeping delete/ownership transfer owner-only), extend `C175` scan duplicate checks with `household_matches`, and expose `GET`/`PUT /api/items/<id>/my-reading` + `POST .../my-reading/sessions`.
- **Frontend Household Hub, Invite Route & Home Scope (`frontend/app/household/page.tsx`, `frontend/app/household/join/[token]/page.tsx`, `frontend/next.config.ts`, `frontend/app/collection/page.tsx`, `frontend/components/item/`, `frontend/components/scanner/`, `frontend/components/dashboard/`):**
  - Add `/household` settings/roster/invite management page, Next.js `/household/join/[token]` invite landing page (`Referrer-Policy: no-referrer`, explicit `"Join Household"` POST action — zero Flask HTML), **`Home / Family`** (`scope=household`) tab in `/collection` & Dashboard, shared shelf location & `"My Reading Status"` controls on `/item/[id]`, and household `/scan` duplicate confirmation card.

## Capabilities

### New Capabilities

- `family-home-shared-household-collection`: First-class `Household` groups preserving individual `F5 Item` ownership while enabling unified `Home / Family` browsing, shared physical location editing, household scan duplicate warnings, and per-member personal reading progress.

### Modified Capabilities

<!-- None -->

## Impact

- Backend & DB: `app/db/auth.py`, `app/db/core.py`, `migrations/versions/v1_4_0_households_and_reading.py`, `app/core/household_service.py`, `app/api/households.py`, `app/api/items.py`, `app/core/search_service.py`, `app/core/frbr_service.py`, `app/api/docs.py`
- Frontend: `frontend/next.config.ts`, `frontend/app/household/page.tsx`, `frontend/app/household/join/[token]/page.tsx`, `frontend/app/collection/page.tsx`, `frontend/components/item/*`, `frontend/components/scanner/*`, `frontend/components/dashboard/*`, `frontend/messages/en.json`, `frontend/messages/pl.json`, `frontend/lib/help-articles.ts`
- Tests: Pytest (`tests/test_households_api.py`), Vitest (`household-page.test.tsx`, `household-join.test.tsx`, `item-household-reading.test.tsx`), Playwright E2E household lifecycle, shared shelves & reading isolation suite
