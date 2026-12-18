## Context

See `proposal.md` for motivation. Currently in iqoqo:

- Every `F5 Item` (`app/db/core.py`) has a single `owner_id`, reading progress lives on `Item.status` and `Item.meta["reading_sessions"]`, and `verify_item_ownership()` (`app/core/item_access.py`) restricts edits to owner/admin.
- Borrowing from another user requires formal `Loan` / `E10_Transfer_of_Custody` flows designed for external friends (`v0.9.2`).
- `C175` (`v1.3.1`) checks duplicates solely against the scanning user's own `Item`s.
- All user-facing pages MUST be rendered by Next.js (never HTML in Flask) and URLs carrying single-use tokens MUST enforce `Referrer-Policy: no-referrer` and non-mutating `GET` handling.

## Goals / Non-Goals

**Goals:**

- Model first-class `Household` groups (`auth.households`, `auth.household_members`, `auth.household_invites`) supporting multi-member home libraries cleanly.
- Preserve FRBR `F5 Item` individual `owner_id` provenance at all times via nullable `Item.household_id` (`ON DELETE SET NULL`).
- Isolate per-member reading tracking on shared copies (`inventory.user_item_reading_states`) while keeping owner writes synchronized with `Item.status` / `item.meta["reading_sessions"]` for 100% backward compatibility.
- Enforce `FEDERATION_HEAD_MODE`, strict non-member BOLA checks (`403`/`404`), and Next.js-only `/household/join/[token]` UI.

**Non-Goals:**

- Allowing anonymous or remote ActivityPub federated actors to join or browse a local `Household` (`scope=household` is strictly authenticated local home members).
- Replacing `Item.owner_id` with group ownership or bypassing `UserFriendship` / ActivityPub Loans for non-household external friends.

## Decisions

1. **Individual `owner_id` + Opt-In `Item.household_id` vs Null-Owner Joint Group Ownership:**
   - **Choice:** Keep `Item.owner_id` `NOT NULL` and add nullable `Item.household_id` (`ForeignKey("auth.households.id", ondelete="SET NULL")`), driven by `HouseholdMember.auto_share_items` on item creation and bulk toggle (`PATCH /api/items/bulk/household`).
   - **Rationale:** Guarantees zero orphaned items if a household dissolves or a member leaves, keeps RDF/ActivityPub provenance unambiguous, and lets collectors keep private personal items separate even inside a household.
2. **Dedicated `inventory.user_item_reading_states` Table vs `Item.meta` Map:**
   - **Choice:** Create `inventory.user_item_reading_states` (`(user_id, item_id)` unique) storing `status`, `reading_sessions`, `total_reading_minutes`, `started_at`, and `completed_at`. When the item's `owner_id` calls `PUT /my-reading` or logs on `/items/<id>`, synchronize both `UserItemReadingState` and `Item.status` / `Item.meta["reading_sessions"]`.
   - **Rationale:** Prevents concurrent overwrite races between family members, avoids bloating `Item.meta` JSONB with multi-user PII/notes, and allows `compute_work_reading_rollup(user_id, work_ids)` to query `UserItemReadingState` cleanly in one SQL pass.
3. **Token Hashing & Next.js Invite Landing Route (`frontend/next.config.ts`, `frontend/app/household/join/[token]/page.tsx`):**
   - **Choice:** Store `SHA-256(token)` in `auth.household_invites.token_hash`, return raw `/household/join/<token>` once on `POST` creation, configure `Referrer-Policy: no-referrer` on `/household/join/:path*` in `frontend/next.config.ts`, and execute membership acceptance solely on explicit user click (`POST /api/households/invites/<token>/accept`).
   - **Rationale:** Satisfies project security rules (`API-only Flask`, `Tokens In URLs`, mail-scanner safety on `GET`).
4. **Linear Alembic Migration (`v1_4_0_households_and_reading`):**
   - **Choice:** Place schema DDL in single linear migration `v1_4_0_households_and_reading` (29 chars `<= 32`), chaining cleanly after `v1_4_0_series_decimal_order` (or current head at apply time).

## Risks / Trade-offs

- **Risk:** Owner and non-owner household member both reading the same copy could create ambiguity in `ManifestationStatsCard` read counts (`C158`). → **Mitigation:** Keep `UserItemReadingState` scoped clearly per `(user_id, item_id)` so personal rollups stay accurate while owner `Item` status remains the canonical copy state.
- **Risk:** Deleting or leaving a household leaves stale `household_id` references on `Item`s. → **Mitigation:** `ON DELETE SET NULL` handles household deletion at DB level, and `remove_household_member()` runs a single bulk `UPDATE inventory.items SET household_id = NULL WHERE owner_id = :u AND household_id = :h` in the membership transaction.
