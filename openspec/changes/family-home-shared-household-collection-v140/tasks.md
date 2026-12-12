## 1. Household & Per-Member Reading Data Model

- [ ] 1.1 Add `Household`, `HouseholdMember`, `HouseholdInvite` (`auth.*`), nullable `Item.household_id` (`ON DELETE SET NULL`, preserving `Item.owner_id`), and `UserItemReadingState` (`inventory.user_item_reading_states`, unique `(user_id, item_id)`) in `app/db/auth.py` and `app/db/core.py` with linear Alembic migration `v1_4_0_households_and_reading` (`len(revision) <= 32`), verified via `flask db upgrade` & single-head check

## 2. Backend Household API, Shared Shelves, Scan Guard & Reading Isolation

- [ ] 2.1 Implement `app/core/household_service.py` and `app/api/households.py` (`GET`/`POST`/`PATCH`/`DELETE /api/households*`, `PATCH .../membership` + bulk-share backfill, `POST .../invites` returning raw URL once + hashed `token_hash`, strictly non-mutating `GET .../invites/<token>` preview, `POST .../invites/<token>/accept`, `DELETE .../members/<user_id>` detaching `Item.household_id` while preserving `Item.owner_id`, all guarded by `@require_auth` and `FEDERATION_HEAD_MODE`)
- [ ] 2.2 Extend `GET /api/items`, `GET /api/facets`, `GET /api/stats`, `SearchService`, and `compute_work_reading_rollup()` for SQL-paginated `scope=household`; allow active household members to update `Item.physical_location` while blocking delete/ownership/visibility mutations (`403`); extend `C175` duplicate check with `household_matches`; add `GET`/`PUT /api/items/<id>/my-reading` and `POST .../my-reading/sessions`; document all endpoints in `app/api/docs.py`, verified via `tests/test_households_api.py`

## 3. Frontend Household Hub, Invite Route, Home Scope & Verification

- [ ] 3.1 Configure `Referrer-Policy: no-referrer` on `/household/join/:path*` in `frontend/next.config.ts`, build `/household` management page and Next.js `/household/join/[token]` invite confirmation page (`Navbar`, `Footer`, Shadcn UI, zero Flask HTML), and add `Home / Family` (`scope=household`) tab to `/collection` and Dashboard `StatsCards`
- [ ] 3.2 Add `"Home Library · Owned by <Name>"` attribution, inline `physical_location` editor, and `"My Reading Status / Log Session"` UI on `/item/[id]`, add household duplicate confirmation card to `/scan` (`C175` extension), and add EN/PL i18n keys + `help-articles.ts` updates
- [ ] 3.3 Write Vitest tests (`household-page.test.tsx`, `household-join.test.tsx`, `item-household-reading.test.tsx`) and Playwright E2E lifecycle tests, then run `IQOQO_AI_MODE=1 make lint`, `IQOQO_AI_MODE=1 make test-parallel`, and `IQOQO_AI_MODE=1 make secret-scan`
