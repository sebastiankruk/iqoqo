# Proposal: v1.4.0 Final Release Review Remediation

## Why

The final pre-merge release review of `release/1.4.0` (`c51149b3`, `.context/notes/review/1.4.0/final-release-review.md`) identified 6 CRITICAL release blockers (2 failing CI E2E jobs, owner reading history loss on status updates, Series Shelf hiding `friends_only`/`private` owned items, a private email leak via `user_id` friend requests, and stale release notes in `docs/CHANGELOG.md`), 13 MODERATE defects spanning security, SRE, frontend UX, and release docs, and 28 LOW hygiene/hardening items. Remediating all identified issues in one tracked OpenSpec change guarantees a clean, secure, green-CI `v1.4.0` release.

## What Changes

- **CI E2E Unblock & E2E Stability**:
  - Migrate `frontend/__tests__/e2e/federated_friend_request.spec.ts` from removed `/profile` `FriendsCard` to `/friends`, and narrow `frontend/__tests__/e2e/federation_matrix_workflows.spec.ts:167` tab regex to avoid strict-mode collision with `"Find Friends"`.
  - Replace `waitForLoadState("networkidle")` in `multi_series_navigation.spec.ts` and strengthen assertion 6.6 in `require_physical_item_interceptor.spec.ts`.
- **Backend Core Data Integrity, Privacy & Performance**:
  - Preserve legacy owner `item.meta["reading_sessions"]` when `upsert_my_reading_status()` initializes `UserItemReadingState` (`app/core/household_service.py`).
  - Include owner `friends_only` and `private` copies on the Series Shelf (`app/core/series_service.py:356`), matching `compute_work_reading_rollup()`.
  - Remove private `email` fallback from `list_friends()` and friend notifications (`app/core/friend_service.py:286,503`), filter `User.is_active.is_(True)` in local discovery and friend requests, scope `_lookup_remote_handle_preview()` outbound activity check to `caller_uuid`, escape ILIKE patterns, and eager-load friendships (`selectinload`).
  - Enforce `is_friend_of()` on `"shared"` items in inbound ActivityPub loan `Offer` (`app/core/federation_handlers.py:535`).
  - Eliminate N+1 queries in `list_user_households()` / `serialize_household()` (`app/core/household_service.py`, `app/db/auth.py` `lazy="selectin"`), harden invite acceptance against `expires_at` / concurrent `IntegrityError`, validate invite bounds in service layer, and remove `owner.email` scan fallback.
  - Scope personal wishlist intents in `DataManager.get_faceted_stats()` to `scope == "own"`, invalidate affected household members' facet caches on household mutations, return `400` on non-integer `household_id` query params, cap series reorder payload size, and clean up minor core/migration nits (`item_access.py`, `series_enrichment_service.py`, `frbr_service.py`, migration downgrades/helpers).
- **Frontend Security, Destructive Guards & Polish**:
  - Validate remote outbox `item.url` strictly to `^https?://` in `FriendsHubClient` and clear optimistic `statusOverrides` on cancel/remove.
  - Gate destructive Household delete, member remove/leave, and unshare-all actions behind confirmation `AlertDialog` in `HouseholdHubClient`, and clear clipboard timeout on unmount.
  - Fix multi-step Move Up/Down sorting in `SeriesShelfSection`, avoid fetching `/series-entries` on non-series works, and clean up redundant ternary expressions.
  - Add `Referrer-Policy: no-referrer` and `Cache-Control: no-store` on `/login`, gate `BulkItemVisibilityToolbar` `getHouseholds()` on `selectedItemIds.length > 0` (`pointerdown` outside-click), invalidate `["households"]` in `useUpdateItem`, and include `selectedHouseholdId` in `selectionContextKey`.
- **Ops, Docker, CI & Release Documentation**:
  - Bind-mount `app/static/feedback_screenshots` in `docker-compose.yml` and `docker-compose.prebuilt.yml`, pre-create `FEEDBACK_DIR` in `app/utils/covers.py`, enforce `0750`/`0640` permissions in `scripts/restore.sh`, block legacy `feedback-*` gallery paths and add `limit_req` on auth proxy exceptions in Nginx configs, and add top-level `permissions: contents: read` in `.github/workflows/quality.yml`.
  - Update `docs/CHANGELOG.md` with all 8 post-`09f5eaf3` commits, update stale `1.3.1` CLI wheel URLs in `README.md`, `docs/INSTALL.md`, and `docs/DEPLOYMENT.md` to `1.4.0`, and document `PUT/PATCH /api/items/<id>` `household_id` and `POST /api/profile/friends/request` `user_id` in `docs/API.md`.

## Capabilities

### New Capabilities

- `v140-final-review-remediation`: Final pre-release quality, security, data-integrity, UX, ops, and documentation remediation contract closing all findings from the `v1.4.0` release review.

### Modified Capabilities

<!-- Consolidated into v140-final-review-remediation capability spec following v132/v133 remediation convention -->

## Impact

- Backend: `app/core/household_service.py`, `app/core/series_service.py`, `app/core/friend_service.py`, `app/core/federation_handlers.py`, `app/core/data_manager.py`, `app/core/item_access.py`, `app/core/series_enrichment_service.py`, `app/core/frbr_service.py`, `app/db/auth.py`, `app/api/items.py`, `app/api/system.py`, `app/api/households.py`, `app/api/works.py`, `app/utils/covers.py`, `migrations/versions/`.
- Frontend: `frontend/components/friends/friends-hub-client.tsx`, `frontend/components/household/household-hub-client.tsx`, `frontend/components/work/series-shelf-section.tsx`, `frontend/components/work/series-navigation-bar.tsx`, `frontend/components/work/work-detail-client.tsx`, `frontend/components/collection/bulk-item-visibility-toolbar.tsx`, `frontend/app/collection/page.tsx`, `frontend/lib/api/hooks/catalog.ts`, `frontend/next.config.ts`, `frontend/__tests__/e2e/`.
- Ops / CI / Docs: `docker-compose.yml`, `docker-compose.prebuilt.yml`, `deploy/nginx.conf`, `deploy/nginx.conf.example`, `scripts/restore.sh`, `.github/workflows/quality.yml`, `docs/CHANGELOG.md`, `docs/API.md`, `docs/INSTALL.md`, `docs/DEPLOYMENT.md`, `README.md`.
