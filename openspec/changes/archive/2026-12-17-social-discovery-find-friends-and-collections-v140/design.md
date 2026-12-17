## Context

See `proposal.md` for motivation. Existing primitives in `app/core/friend_service.py`, `app/api/profile.py`, `app/api/public_profile.py`, and `frontend/components/profile/friends-card.tsx` already support local `UserFriendship` and federated `FederationFollower` lifecycles plus `scope=friends` queries in `app/api/items.py`. However, discovery requires exact blind handle/email entry inside `/profile`, accepted friend entries do not link to collections, `/u/<username>` exposes `is_friend` boolean only without request state or an `"Add Friend"` button, and `/collection?scope=friends` lacks a friend selector.

## Goals / Non-Goals

**Goals:**

- Surface a dedicated top-level `/friends` hub reachable cleanly from Navbar dropdown and mobile navigation without adding extra desktop top-bar pills that would squeeze the widened search bar (`C187`).
- Provide fast, rate-limited, anti-enumeration local user lookup (`public` and `friends_only` by `public_username` / `display_name`) plus SSRF-safe `@user@domain` WebFinger preview.
- Keep `GET /api/profile/friends/search` and `GET /api/public/directory/collectors` free of N+1 `COUNT` loops via single `GROUP BY` SQL aggregates and strict `LIMIT`/`OFFSET` pagination.
- Let users browse either `/u/<username>`, `/friends?remote=<actor_id>`, or `/collection?scope=friends&owner_username=<username>` seamlessly.

**Non-Goals:**

- Allowing unauthenticated visitors to search non-public users or browse `friends_only` items.
- Adding public email search — exact email matching remains restricted to direct `POST /api/profile/friends/request` if needed; live search never queries or exposes email addresses.

## Decisions

1. **Discoverability Scope (`public` + `friends_only` Local Search vs `public`-Only):**
   - **Choice:** `GET /api/profile/friends/search` (authenticated) returns `User.visibility IN ('public', 'friends_only')`, strictly excluding `private`, self, and email columns. `GET /api/public/directory/collectors` (public/unauthenticated directory) lists only `User.visibility == 'public'` collectors (plus accepted `friends_only` friends when authenticated).
   - **Rationale:** Collectors who set their profile to `friends_only` typically want friends on the same home/community server to find them by username/display name and send a friend request before seeing their shelves, while `private` users remain invisible to all searches.
2. **Visible Item Count Aggregation (`GROUP BY`):**
   - **Choice:** Compute `visible_item_count` across the page of matched `user_id`s with one grouped `SELECT Item.owner_id, func.count(Item.id)` (`# pylint: disable=not-callable`) filtered per viewer eligibility (`is_accepted_friend` allows `public`/`friends_only`/`shared` where `is_hidden=False` or explicit shared visibility; non-friends count `is_hidden=False` & `visibility IN ('public', 'shared')`).
   - **Rationale:** Prevents N+1 per-user queries while accurately matching `/u/<username>` counts.
3. **Navigation Placement Compatible with `C187`:**
   - **Choice:** Add `"Friends & Collections"` (`/friends`) link in the `Navbar` Avatar `DropdownMenu` and as a card/shortcut from `/profile` (`FriendsCard`) and Dashboard, keeping the top bar clean for `C187`.
4. **Remote Friend Outbox Endpoint:**
   - **Choice:** Expose `GET /api/profile/friends/remote/<int:actor_id>/items` (verifying `FederationFollower(local_user_id=caller, remote_actor_id=actor_id, status=ACCEPTED)`), using `FederationClient.fetch_actor_collections` with short Valkey caching and SQL/slice bounds (`limit <= 50`).
   - **Rationale:** Gives accepted federated friends an integrated reading/browsing view inside `/friends` rather than dead-ending on external actor URIs.

## Risks / Trade-offs

- **Risk:** Live search endpoint (`GET /api/profile/friends/search`) could be abused to scrape usernames or trigger outbound SSRF WebFinger probes. → **Mitigation:** Require `@require_auth`, enforce `@limiter.limit("30 per minute")`, require `len(q.strip()) >= 2`, cap `limit <= 25`, only trigger WebFinger when `@` is present and domain passes `TrustLevel != BLOCKED` + `safe_get()` SSRF checks.
- **Risk:** `owner_username` filter on `/collection?scope=friends` could leak items if username resolution isn't intersected with `get_friend_user_ids(caller_id)`. → **Mitigation:** Resolve `owner_username` case-insensitively and assert `target_user.id in friend_ids`; otherwise return `403` or empty result set cleanly.
