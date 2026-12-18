# social-discovery-find-friends-and-collections Specification

## Purpose

Provide an accessible top-level People & Collections Hub (`/friends`), privacy-preserving local and federated Find Friends search, inline `/u/<username>` friendship triggers, and per-friend filtering in `/collection` so users can easily connect with friends and browse others' collections outside `/profile` (`C188`).

## ADDED Requirements

### Requirement: Privacy-Safe Local and Federated Find Friends Search

The system MUST provide an authenticated search endpoint (`GET /api/profile/friends/search`) returning SQL-paginated (`LIMIT`/`OFFSET`, `limit <= 25`) local user candidates and optional remote WebFinger previews without ever querying, returning, or enumerating private users or user email addresses.

#### Scenario: Searching local collectors excludes private profiles and email addresses

- **GIVEN** an authenticated caller searching `q="alice"` (length `>= 2`)
- **WHEN** `alice_public` (`visibility="public"`), `alice_friends` (`visibility="friends_only"`), `alice_secret` (`visibility="private"`), and `user_hidden` (whose `email` starts with `"alice"`) exist
- **THEN** `GET /api/profile/friends/search?q=alice` MUST return `alice_public` and `alice_friends` with `relationship_status`, `friendship_id`, and `visible_item_count` (computed via SQL `GROUP BY`)
- **AND** MUST exclude `alice_secret`, the caller themselves, and `user_hidden`, and MUST NOT include any `email` field in the response

#### Scenario: Searching a federated `@user@domain` handle checks peer trust and SSRF safety

- **GIVEN** an authenticated caller searching `q="@bob@partner.example"`
- **WHEN** `partner.example` resolves cleanly via SSRF-safe WebFinger and is not `BLOCKED`
- **THEN** the endpoint MUST return a federated actor preview (`is_federated: true`, `actor_uri`, `domain`, `relationship_status`) ready for a one-click friend request
- **AND WHEN** `partner.example` is on the instance's `BLOCKED` peer list or fails SSRF checks
- **THEN** the system MUST reject or withhold the blocked peer cleanly without making unsafe internal network requests

### Requirement: Public Collector Directory and Contextual Public Profile Friend Actions

The system MUST expose a SQL-paginated collector directory (`GET /api/public/directory/collectors`) and annotate `GET /api/public/u/<username>` with caller-specific friendship state so `/u/<username>` and `/friends` enable direct friend requests and collection navigation.

#### Scenario: Viewing another user's profile surfaces contextual friendship actions

- **GIVEN** an authenticated viewer visiting `/u/bob` (`GET /api/public/u/bob`)
- **WHEN** `bob` is `public` and not yet a friend (or has an incoming/outgoing pending request)
- **THEN** `GET /api/public/u/bob` MUST include `relationship_status` (`none`, `incoming_pending`, `outgoing_pending`, `accepted`, or `self`) and `friendship_id`
- **AND** the `/u/bob` UI MUST display the corresponding action (`"Add Friend"`, `"Accept Request"`, `"Request Sent"`, or `"Friends"` + `"Filter in Collection View"`)
- **AND WHEN** `bob` has `visibility="private"` or `visibility="friends_only"` while the viewer is not an accepted friend
- **THEN** the endpoint MUST still return HTTP `404` identically to a nonexistent user

### Requirement: Per-Friend Collection Filtering and Remote Friend Outbox Browsing

Users MUST be able to browse an accepted friend's collection either via `/u/<username>`, inside `/collection?scope=friends&owner_username=<username>`, or via `/api/profile/friends/remote/<actor_id>/items` for accepted federated friends.

#### Scenario: Filtering `/collection?scope=friends` to a single accepted friend

- **GIVEN** User A has accepted friendships with both User B (`public` and `friends_only` items) and User C
- **WHEN** User A requests `GET /api/items?scope=friends&owner_username=user_b`
- **THEN** the system MUST return only User B's `public`, `friends_only`, and `shared` items matching active facets
- **AND WHEN** User A requests `owner_username=stranger` (not an accepted friend)
- **THEN** the system MUST refuse or return empty holdings without leaking User `stranger`'s `friends_only` items
