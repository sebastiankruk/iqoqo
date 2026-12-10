## 1. Backend Discovery, Profile State & Friend-Scoped Filtering

- [ ] 1.1 Implement SQL-paginated `search_discoverable_users()` (`public` + `friends_only`, strictly excluding `private`, self, and `email` fields, with `GROUP BY` visible item counts and SSRF-safe `@user@domain` WebFinger preview rejecting `BLOCKED` instances) and `list_public_collectors()` in `app/core/friend_service.py`, plus `GET /api/profile/friends/search` and `GET /api/public/directory/collectors` (`app/api/profile.py`, `app/api/public_profile.py`), verified via Pytest anti-enumeration & N+1 query tests
- [ ] 1.2 Enrich `list_friends()` / `GET /api/profile/friends` with `visible_item_count` and `collection_url`, add `relationship_status` + `friendship_id` to `GET /api/public/u/<username>`, extend `GET /api/items?scope=friends` with accepted-friend-validated `owner_username`, add `GET /api/profile/friends/remote/<int:actor_id>/items`, and document all schemas in OpenAPI 3.1 (`app/api/docs.py`), verified via `tests/test_friend_discovery_api.py` and OpenAPI tests

## 2. Frontend People & Collections Hub, Profile Actions & Collection Filter

- [ ] 2.1 Build `/friends` (`frontend/app/friends/page.tsx` & `frontend/components/friends/`) with live **Find Friends** lookup (local + `@user@domain`), clickable **Friends & Collections** cards, pending **Requests** tab, remote outbox preview, and **Community Collections** directory, linked cleanly from `Navbar` dropdown and mobile navigation without adding top-bar pills (`C187` compliant)
- [ ] 2.2 Add inline `"Add Friend"` / `"Request Sent"` / `"Accept Request"` / `"Friends"` + `"Filter in Collection View"` controls on `PublicProfileClient` (`/u/<username>`), link accepted friends in `FriendsCard` (`/profile`) to `/u/<username>`, add per-friend selector in `/collection?scope=friends` (`frontend/app/collection/page.tsx`, `frontend/lib/collection-url.ts`), and add EN/PL i18n keys (`frontend/messages/en.json`, `pl.json`) + `frontend/lib/help-articles.ts`

## 3. Tests & Full Verification

- [ ] 3.1 Write Vitest tests (`friends-hub.test.tsx`, `public-profile-client.test.tsx`, `collection-url.test.ts`) and Playwright E2E tests covering local discovery, friend request/accept, `/u/<username>` inline request, and `/collection?scope=friends&owner_username=` filtering
- [ ] 3.2 Run `IQOQO_AI_MODE=1 make lint`, `IQOQO_AI_MODE=1 make test-parallel`, and `IQOQO_AI_MODE=1 make secret-scan` and confirm zero errors
