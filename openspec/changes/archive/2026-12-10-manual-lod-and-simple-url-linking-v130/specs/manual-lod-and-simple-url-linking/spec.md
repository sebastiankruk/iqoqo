# manual-lod-and-simple-url-linking Specification

## Purpose

Enable authorized curators to attach and remove verified manual Linked Open Data authority URIs (`owl:sameAs`) and simple external web reference URLs (`custom_url` -> `rdfs:seeAlso`) across `Work`, `Expression`, `Manifestation`, and `Contributor` entities inside the unified `SemanticLink` model.

## ADDED Requirements

### Requirement: Curator Manual LOD and Custom URL Attachment

Authorized curators MUST be able to attach and remove manual external links on `work`, `expression`, `manifestation`, and `contributor` entities using unified `SemanticLink` storage with strict URL and SSRF validation.

#### Scenario: Curator attaches a formal LOD URI or custom reference URL

- **GIVEN** an authenticated curator holding `PermissionName.WRITE_METADATA` and an existing `Work`, `Expression`, `Manifestation`, or `Contributor`
- **WHEN** they submit `POST /api/semantic-links` with `entity_type`, `entity_id`, allowed `authority` (`dbpedia`, `wikidata`, `viaf`, `musicbrainz`, `discogs`, `geonames`, `wordnet`, `opencollections`, or `custom_url`), `external_uri`, and optional `pref_label`
- **THEN** the backend MUST validate `http`/`https` scheme, length `<= 2048`, SSRF safety (`is_safe_url`), target entity existence, and duplicate `(entity_type, entity_id, external_uri)` uniqueness
- **AND** it MUST persist the row with `match_strategy="manual"`, `confidence=1.0`, `verified=True`, `status="accepted"`, and write an `EntityAuditLog` entry

#### Scenario: Unauthorized user or unsafe URL is rejected

- **GIVEN** an unauthenticated caller, a user lacking `PermissionName.WRITE_METADATA`, an instance in `FEDERATION_HEAD_MODE`, or an unsafe URL (`javascript:`, `file://`, loopback/private IP)
- **WHEN** `POST /api/semantic-links` or `DELETE /api/semantic-links/<id>` is called
- **THEN** the endpoint MUST reject the request with `401`, `403`, or `400` without modifying database state

### Requirement: Distinct RDF Semantics for Formal LOD vs Custom URLs

RDF and JSON-LD serialization MUST preserve OWL identity precision by distinguishing formal Linked Open Data authorities from general web reference URLs.

#### Scenario: Serializing formal LOD vs custom_url links in RDF

- **GIVEN** an entity carrying one accepted `wikidata` (or `dbpedia`) `SemanticLink` and one accepted `custom_url` `SemanticLink`
- **WHEN** RDF serialization generates triples for the entity
- **THEN** the formal LOD URI MUST emit `owl:sameAs` and `schema:sameAs`
- **AND** the `custom_url` URI MUST emit `rdfs:seeAlso` and `schema:sameAs` and MUST NOT emit `owl:sameAs`

### Requirement: SemanticLinks UI Support for Adding and Distinguishing Links

The `SemanticLinks` UI MUST allow curators to add manual LOD or simple web links and clearly distinguish formal LOD authorities from `custom_url` reference links across entity views.

#### Scenario: Curator adds a simple URL via SemanticLinks panel

- **GIVEN** a curator viewing a manifestation or FRBR entity detail page (`canEdit=true`)
- **WHEN** they open the `"Add Link"` form, select `custom_url` or an authority (e.g., `wikidata`), enter a valid `https://` URL and optional label, and submit
- **THEN** the UI MUST persist the link via the API, refresh the grouped links list, and display a distinct Simple URL badge separate from formal LOD authority badges
