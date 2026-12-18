# v140-final-review-remediation Specification

## Purpose
Close every CRITICAL, MODERATE, and actionable LOW defect identified in the `v1.4.0` final release review across backend data integrity, privacy/security, performance, frontend UX, Docker/Nginx/CI hardening, E2E test stability, and release documentation.

## Requirements

### Requirement: Owner Reading History Preservation and Series Shelf Visibility Fidelity

The system MUST preserve an owner's legacy reading sessions when initializing `UserItemReadingState` via status updates, and MUST include the owner's `friends_only` and `private` copies on their Series Shelf without leaking other users' hidden copies.

#### Scenario: Owner updates status on an item with legacy reading sessions

- **WHEN** an item owner whose `Item.meta["reading_sessions"]` contains prior sessions updates personal reading status via `PUT /api/items/<id>/my-reading`
- **THEN** the newly created `UserItemReadingState` MUST seed `reading_sessions`, `total_reading_minutes`, and `reading_sessions_count` from `Item.meta["reading_sessions"]`
- **AND** subsequent `POST /api/items/<id>/my-reading/sessions` calls MUST append to rather than overwrite the owner's historical sessions

#### Scenario: Owner views Series Shelf containing `friends_only` or `private` items

- **WHEN** an authenticated user requests `GET /api/works/<series_id>/series-entries` for a series containing works where the user owns `friends_only` or `private` physical items
- **THEN** the response MUST report `user_owns: true`, the matching `owned_item_id`, and accurate `summary.owned_count` for the owner's own copies regardless of visibility tier

### Requirement: Privacy-Safe Friend Discovery, ActivityPub Access Control, and Household Facet Isolation

The system MUST never expose private user email addresses in friend listings, notifications, or household scan matches, MUST exclude inactive/shadow accounts from local discovery, MUST enforce friend authorization on `"shared"` items in inbound ActivityPub loan offers, and MUST isolate personal wishlist counts from `scope=household` and `scope=friends` facets.

#### Scenario: Pending outgoing friend request to a user without `public_username`

- **WHEN** a signed-in user discovers a collector by `display_name`, sends a friend request by `user_id`, and queries `GET /api/profile/friends`
- **THEN** the pending request payload MUST NOT expose the target user's private email address (returning `public_username`, `display_name`, or a safe non-email fallback instead)

#### Scenario: Inactive and federated shadow accounts excluded from local discovery

- **WHEN** a user queries `/api/profile/friends/search`, `/api/public/directory/collectors`, or submits a local friend request
- **THEN** accounts with `User.is_active == False` (including deactivated users and ActivityPub shadow accounts) MUST be excluded from discovery results and rejected for local friend requests

#### Scenario: Non-friend remote actor sends ActivityPub loan `Offer` on a `"shared"` item

- **WHEN** an unaccepted remote actor sends an ActivityPub `Offer` targeting an item with `visibility == "shared"`
- **THEN** the inbox handler MUST verify `is_friend_of()` and reject non-friend offers identically to `"friends_only"` items

#### Scenario: Household and friends facets exclude caller personal wishlist intents

- **WHEN** an authenticated user with personal `UserWorkIntent` wishlist entries queries `GET /api/stats/facets?scope=household` or `scope=friends`
- **THEN** facet totals MUST reflect only scoped physical items and MUST NOT add the caller's personal wishlist counts

### Requirement: Household Scalability, Concurrency Safety, and Input Validation

The system MUST load household rosters, item counts, and invites without N+1 per-household queries, enforce expiry and duplicate-membership concurrency safety on invite acceptance, invalidate affected household members' facet caches, and reject malformed `household_id` query parameters.

#### Scenario: Listing multiple households avoids N+1 queries

- **WHEN** a user belonging to multiple households requests `GET /api/households`
- **THEN** member users, shared item counts (`GROUP BY`), and owner invites MUST be loaded in batched queries rather than executing per-household or per-member queries

#### Scenario: Expired or concurrently accepted household invite

- **WHEN** an invite expires between preview and `POST /api/households/invites/<token>/accept`, or the same user submits concurrent accept requests
- **THEN** expired invites MUST be rejected atomically with HTTP `410` and concurrent duplicate accepts MUST resolve cleanly without HTTP `500` or double-consuming invite uses

#### Scenario: Malformed `household_id` query parameter

- **WHEN** a client sends a non-integer `household_id` (such as `?scope=household&household_id=abc`) to `GET /api/items` or `GET /api/stats/facets`
- **THEN** the API MUST reject the request with HTTP `400` instead of silently falling back to all households

### Requirement: Frontend Security, Destructive Action Confirmations, and Series/Collection UX Fidelity

The frontend MUST sanitize remote outbox link URLs to `http(s):`, confirm destructive household operations before mutation, sort series shelf rows accurately during multi-step reordering, protect `/login` redirect tokens with `Referrer-Policy: no-referrer`, and maintain clean selection/cache state across `/collection` and `/item/[id]`.

#### Scenario: Remote federated outbox item contains unsafe URL scheme

- **WHEN** a federated peer returns an outbox item with a `javascript:` or `data:` URL
- **THEN** `FriendsHubClient` MUST omit the clickable anchor link and render only safe `http://` or `https://` links

#### Scenario: User clicks destructive action in Household Hub

- **WHEN** a user clicks Delete Household, Leave/Remove Member, or Unshare All Items on `/household`
- **THEN** the UI MUST present a confirmation dialog before invoking the destructive API mutation

#### Scenario: Curator reorders entries on Series Shelf

- **WHEN** a curator clicks Move Up or Move Down multiple times on a series entry in `SeriesShelfSection`
- **THEN** the displayed row order MUST reflect updated draft `sequence_order` values immediately so multi-step moves succeed cleanly

### Requirement: Ops Persistence, Security Headers, Green CI E2E, and Accurate Release Documentation

Docker Compose and restore scripts MUST persist and protect `app/static/feedback_screenshots`, Nginx configs MUST block legacy gallery feedback screenshots and rate-limit auth proxy routes, GitHub Actions `quality.yml` MUST declare least-privilege permissions, all Playwright E2E suites MUST pass on CI, and release documentation (`docs/CHANGELOG.md`, `docs/API.md`, `README.md`, `docs/INSTALL.md`, `docs/DEPLOYMENT.md`) MUST accurately reflect `v1.4.0`.

#### Scenario: Feedback screenshots persist across container recreation

- **WHEN** a user uploads a feedback screenshot to `FEEDBACK_DIR` and the `web` container is recreated
- **THEN** `app/static/feedback_screenshots` MUST be preserved via a bind mount in `docker-compose.yml` and `docker-compose.prebuilt.yml` and assigned `0750`/`0640` permissions in `scripts/restore.sh`

#### Scenario: CI E2E suites validate `/friends` workflows without regressions

- **WHEN** `test-e2e` and `test-federation-pair-e2e` execute in GitHub Actions `Code Quality`
- **THEN** `federated_friend_request.spec.ts` MUST target `/friends` and `federation_matrix_workflows.spec.ts` MUST use an unambiguous tab locator so both CI jobs pass cleanly

#### Scenario: `v1.4.0` release notes and CLI install URLs match published artifacts

- **WHEN** `docs/CHANGELOG.md`, `docs/API.md`, `README.md`, `docs/INSTALL.md`, and `docs/DEPLOYMENT.md` are published with `v1.4.0`
- **THEN** `docs/CHANGELOG.md` MUST document all post-`09f5eaf3` v1.4.0 changes and all `/releases/latest/download/` CLI wheel links MUST reference `iqoqo_cli-1.4.0-py3-none-any.whl`
