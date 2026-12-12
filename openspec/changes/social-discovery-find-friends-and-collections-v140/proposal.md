## Why

Currently, managing friends in iqoqo is buried inside `/profile` (`FriendsCard`), requiring users to type exact handles or email addresses blind without live discovery; accepted friend cards do not navigate to the friend's collection, `/u/<username>` profiles lack an inline `"Add Friend"` action, and `/collection?scope=friends` merges all friends' holdings into a flat stream without letting users pick a specific collector (`C188` — target `v1.4.0`).

## What Changes

- **Backend Discovery & Friend-Scoped Browsing (`app/core/friend_service.py`, `app/api/profile.py`, `app/api/public_profile.py`, `app/api/items.py`, `app/api/docs.py`):**
  - Add `GET /api/profile/friends/search?q=<query>&limit=<n>&offset=<n>` (`@require_auth`, rate-limited, SQL `LIMIT`/`OFFSET`) searching local `public` and `friends_only` users by `public_username` or `display_name` (strictly excluding `private` users, self, and email addresses) with single-`GROUP BY` visible item counts and `relationship_status`, plus SSRF-safe WebFinger discovery for `@user@domain` handles (rejecting `BLOCKED` peers).
  - Add `GET /api/public/directory/collectors?q=<query>&limit=<n>&offset=<n>` returning a SQL-paginated directory of `public` collectors (plus accepted `friends_only` friends when authenticated) with `GROUP BY` item counts.
  - Enrich `GET /api/profile/friends` with `visible_item_count` and `collection_url` (`/u/<username>` or `/friends?remote=<actor_id>`), enrich `GET /api/public/u/<username>` with `relationship_status` and `friendship_id`, extend `GET /api/items?scope=friends` with optional `owner_username=<username>`, and add `GET /api/profile/friends/remote/<int:actor_id>/items` for browsing accepted federated friends' outbox holdings.
- **Frontend People & Collections Hub (`frontend/app/friends/page.tsx`, `frontend/components/friends/`, `frontend/components/public/public-profile-client.tsx`, `frontend/components/profile/friends-card.tsx`, `frontend/app/collection/page.tsx`, `frontend/lib/collection-url.ts`, `frontend/components/dashboard/navbar.tsx`):**
  - Launch a dedicated top-level `/friends` (**People & Collections Hub**) reachable from Navbar dropdown and mobile navigation (without cluttering the top-bar search layout from `C187`), featuring live **Find Friends** search (local + `@user@domain`), clickable **Friends & Collections** cards, pending **Requests**, and **Community Collections** directory.
  - Add contextual `"Add Friend"` / `"Request Sent"` / `"Accept Request"` / `"Friends"` buttons and `"Filter in Collection View"` CTA to `/u/<username>`, make `FriendsCard` entries link to `/u/<username>`, and add a specific-friend filter selector to `/collection?scope=friends`.

## Capabilities

### New Capabilities

- `social-discovery-find-friends-and-collections`: Top-level People & Collections Hub (`/friends`), privacy-safe local and federated Find Friends search, inline `/u/<username>` friendship actions, and per-friend collection browsing.

### Modified Capabilities

<!-- None -->

## Impact

- Backend: `app/core/friend_service.py`, `app/api/profile.py`, `app/api/public_profile.py`, `app/api/items.py`, `app/api/docs.py`
- Frontend: `frontend/app/friends/page.tsx`, `frontend/components/friends/*`, `frontend/components/public/public-profile-client.tsx`, `frontend/components/profile/friends-card.tsx`, `frontend/app/collection/page.tsx`, `frontend/lib/collection-url.ts`, `frontend/components/dashboard/navbar.tsx`, `frontend/messages/en.json`, `frontend/messages/pl.json`, `frontend/lib/help-articles.ts`
- Tests: Pytest (`tests/test_friend_discovery_api.py`), Vitest (`friends-hub.test.tsx`, `public-profile-client.test.tsx`, `collection-url.test.ts`), Playwright E2E discovery & collection browsing suite
