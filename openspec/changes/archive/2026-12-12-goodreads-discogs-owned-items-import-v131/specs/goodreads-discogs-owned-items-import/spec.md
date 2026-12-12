# goodreads-discogs-owned-items-import Specification

## Purpose

Enable collectors to preview and asynchronously import owned Goodreads book libraries and Discogs vinyl/CD collections into iqoqo's FRBR hierarchy via `RawMetadataSnapshot` with dry-run counts, duplicate protection, and CSV security hygiene.

## ADDED Requirements

### Requirement: Two-Phase Safe Collection Import Preview and Commit

Importers MUST provide a non-mutating preview phase with strict input validation followed by an asynchronous commit task guarded by permissions and `FEDERATION_HEAD_MODE`.

#### Scenario: Preview validates CSV size, neutralizes formulas, and classifies rows

- **GIVEN** an authenticated user uploading a Goodreads or Discogs CSV export (`<= 10 MB`, `<= 5,000` rows) to `POST /api/imports/preview`
- **WHEN** the file contains spreadsheet formula prefixes (`=`, `+`, `-`, `@`) alongside owned and uncataloged items
- **THEN** preview MUST neutralize unsafe prefixes, classify each row (`matched_existing`, `will_create_new`, `duplicate_already_owned`, `unresolvable`), and return bounded counts without writing catalog or inventory rows
- **AND** oversized uploads MUST be rejected with HTTP `400` or `413`

#### Scenario: Commit executes asynchronously and enforces Federation Hub guard

- **GIVEN** a valid import preview submitted to `POST /api/imports/commit`
- **WHEN** called by a user with `PermissionName.WRITE_ITEM` on a standard instance vs a `FEDERATION_HEAD_MODE` hub instance
- **THEN** standard instances MUST enqueue a tracked async task (`202`), stage raw payloads in `RawMetadataSnapshot`, and create owned `Item`s (or `UserWorkIntent` for `to-read` when selected) honoring `skip_owned` deduplication
- **AND** `FEDERATION_HEAD_MODE` instances MUST reject physical `Item` creation with HTTP `403`

### Requirement: FRBR-Accurate Goodreads and Discogs Field Mapping

Imported attributes MUST map strictly to their canonical FRBR tier (`Work` genres/ratings, `Manifestation` ISBN/catalog number/format, `Item` reading status, read date, physical location, and visibility).

#### Scenario: Goodreads shelves and Discogs folders respect FRBR boundaries

- **GIVEN** a Goodreads row with `Exclusive Shelf="read"`, `Date Read`, `Bookshelves`, and `My Rating` or a Discogs row with `release_id`, `Format`, and `CollectionFolder`
- **WHEN** `import_external_collection_task` persists the entry
- **THEN** edition identifiers and canonical `MediaFormat` MUST stay on `Manifestation`, reading status/read date/visibility/`physical_location` MUST attach to the user's `Item`, and ratings MUST map to `SocialFeedback` on `Work`
