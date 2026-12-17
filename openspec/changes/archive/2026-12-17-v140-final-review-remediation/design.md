# Design: v1.4.0 Final Release Review Remediation

## Context

See `proposal.md` and `.context/notes/review/1.4.0/final-release-review.md` for full audit context across all 4 tracks and CI run `50145494459`. Every finding is verified against live source code on `release/1.4.0` (`c51149b3`).

## Goals / Non-Goals

**Goals:**
- Resolve all 6 CRITICAL blockers so CI (`test-e2e` + `test-federation-pair-e2e`) turns green, owner data/privacy are protected, and `docs/CHANGELOG.md` is complete.
- Resolve all 13 MODERATE security, SRE, frontend UX, and release-doc findings.
- Clean up all actionable LOW code/test/config nits without introducing schema churn or unnecessary new migrations.

**Non-Goals:**
- Adding a new Alembic migration unless strictly required (existing migrations stay cleanly at single head `v1_4_0_friends_only_defaults`; minor downgrade/helper edits in unmerged `v1_3_4`/`v1_4_0` migration files keep revision IDs and DAG untouched).
- Replacing mocked C188/C190 Playwright specs with full-stack live specs (backend pytest suites already provide full-stack DB/API coverage; keep mocked specs fast and deterministic).

## Decisions

1. **Seed Legacy Owner Sessions via Shared Helper in `household_service.py`**
   - *Rationale:* Both `upsert_my_reading_status()` and `append_my_reading_session()` create `UserItemReadingState` lazily. Extracting `_init_reading_state_for_user(item, uid)` ensures owner legacy `item.meta["reading_sessions"]` are always migrated on first state creation, eliminating history loss regardless of whether status or session is written first.

2. **Owner-Inclusive Series Shelf Ownership Query (`series_service.py:356`)**
   - *Rationale:* `owned_map` is strictly scoped to `Item.owner_id == uid` (personal ownership badges for the signed-in viewer). Dropping `Item.is_hidden.is_(False)` aligns Series Shelf with `compute_work_reading_rollup()` and respects the `v1.4.0` `friends_only` default.

3. **Zero-Email Exposure Across Friend & Household Serializers**
   - *Rationale:* Replace `other_user.public_username or other_user.email` in `list_friends()`, friend notifications (`friend_service.py:286,503`), and `build_household_scan_matches()` (`household_service.py:750`) with `public_username` (or `display_name` / `"Collector"` fallback), never falling back to `User.email`. Add `User.is_active.is_(True)` across local discovery and friend requests, and filter `_lookup_remote_handle_preview()` outbound activities by `caller_uuid` actor URI.

4. **Batched Household Serialization (`GROUP BY` + `selectinload`) & Atomic Invite Guard**
   - *Rationale:* In `list_user_households()`, precompute `shared_item_count` via one `GROUP BY Item.household_id` query, eager-load `Household.members` -> `HouseholdMember.user` (`lazy="selectin"`), and batch-load active invites for owned households. In `accept_household_invite()`, include `or_(expires_at.is_(None), expires_at > now)` in the atomic `UPDATE` predicate and catch `IntegrityError` on `uq_household_members_household_user` to return `already_member=True` cleanly.

5. **Scope-Gated Wishlist Facets & Strict `household_id` Query Parsing**
   - *Rationale:* Guard `DataManager.get_faceted_stats()` wishlist injection with `if owner_id and view == "items" and scope == "own":`. Parse `household_id` from raw `request.args.get("household_id")` so non-numeric values return `400` instead of silently widening scope to all households. Invalidate facets cache for all members of affected households on household mutations.

6. **Frontend Safety & Confirmation UX**
   - *Rationale:* Validate remote URLs with a small `isSafeHttpUrl()` helper (`^https?://`, `new URL(...)`) before rendering `<a>` in `FriendsHubClient`. Reuse Shadcn `AlertDialog` in `HouseholdHubClient` for Delete Household, Remove/Leave Member, and Unshare All Items. Sort `SeriesShelfSection` edit rows by draft `sequence_order` so repeated Move Up/Down moves entries continuously. Add `/login` to `next.config.ts` `Referrer-Policy: no-referrer` + `Cache-Control: no-store` headers.

7. **Feedback Screenshot Persistence & Nginx/CI Hardening**
   - *Rationale:* Mount `./app/static/feedback_screenshots:/usr/src/app/app/static/feedback_screenshots` on `web` in `docker-compose.yml` and `docker-compose.prebuilt.yml`, pre-create `FEEDBACK_DIR` in `app/utils/covers.py`, set `0750`/`0640` permissions in `scripts/restore.sh`, deny `/static/gallery/feedback-*` and `/api/static/gallery/feedback-*` in Nginx, add `limit_req` on auth proxy locations in `deploy/nginx.conf.example`, and add `permissions: contents: read` at top of `.github/workflows/quality.yml`.

## Risks / Trade-offs

- **Updating `federated_friend_request.spec.ts` to `/friends`** → Ensure selectors match `/friends` tabs (`#direct-invite-input`, `Requests`, `Friends & Collections`) and run Playwright tests cleanly so both `test-e2e` and `test-federation-pair-e2e` pass on CI.
- **Touching `next.config.ts` headers for `/login`** → Confirm existing OAuth/login flows and Vitest/E2E auth specs remain unaffected (`no-referrer` only strips outbound `Referer`, does not break same-origin redirects or cookies).
