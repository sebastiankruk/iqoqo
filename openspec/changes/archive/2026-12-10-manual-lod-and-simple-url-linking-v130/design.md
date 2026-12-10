## Context

See `proposal.md` for motivation. `catalog.semantic_links` (`SemanticLink` in `app/db/core.py`) already models polymorphic `entity_type` (`work`, `expression`, `manifestation`, `contributor`), `authority`, `external_uri`, `pref_label`, `confidence`, `match_strategy`, `verified`, and `status`.

## Goals / Non-Goals

**Goals:**

- Support manual curator link creation and deletion across all 4 catalog/contributor tiers (`work`, `expression`, `manifestation`, `contributor`) without adding redundant database tables.
- Preserve OWL identity semantics by emitting `rdfs:seeAlso` (not `owl:sameAs`) for `custom_url` references.

**Non-Goals:**

- Allowing non-curator end users to attach arbitrary public links onto shared catalog records (`Work`, `Expression`, `Manifestation`, `Contributor`).
- Automated crawling or scraping of user-supplied `custom_url` destinations.

## Decisions

1. **Unified `SemanticLink` Table with Expanded `authority` Allowlist:**
   - Reuse `catalog.semantic_links` rather than creating a separate `external_urls` table, avoiding schema fragmentation and reusing `frbr_merge.repoint_semantic_links()`, `GraphService`, and `EntityAuditLog` support automatically.
   - Define `ALLOWED_SEMANTIC_LINK_AUTHORITIES` covering formal LOD authorities (`dbpedia`, `wikidata`, `viaf`, `musicbrainz`, `discogs`, `geonames`, `wordnet`, `opencollections`) plus `custom_url`.
   - Validate `external_uri` using `urllib.parse.urlsplit` (`http`/`https` only, max 2048 chars, normalized whitespace) + `is_safe_url()` SSRF guard, and enforce unique `(entity_type, entity_id, external_uri)` check returning HTTP `409` on duplicate.
2. **REST Endpoints & OpenAPI 3.1 Contract:**
   - Add `POST /api/semantic-links` (accepting `entity_type`, `entity_id`, `authority`, `external_uri`, optional `pref_label`) and `DELETE /api/semantic-links/<int:link_id>` (plus optional convenience alias on `/api/manifestations/<id>/semantic-links` if desired) protected by `@require_auth`, `@require_permission(PermissionName.WRITE_METADATA)`, and `FEDERATION_HEAD_MODE` write guard.
   - Also allow entity-page queries on `/work/[id]` and `/expression/[id]` (or resolve via manifestation/entity endpoint) so curators can attach links directly at the ontologically appropriate FRBR tier (`Work` for literary/conceptual links, `Expression` for translation links, `Manifestation` for edition/ISBN links, `Contributor` for author/artist links).
3. **Semantic Web Separation (`owl:sameAs` vs `rdfs:seeAlso`):**
   - In `app/core/frbr_service.py` (around `L2992-2995`), branch on `sl.authority == "custom_url"`: emit `RDFS.seeAlso` + `SCHEMA.sameAs` for `custom_url`, keeping `OWL.sameAs` + `SCHEMA.sameAs` exclusively for formal LOD authorities. Update `docs/ontology/iqoqo.ttl` / `iqoqo-shapes.ttl` (`SemanticLinkShape` `sh:in` list) to recognize `wikidata`, `viaf`, `musicbrainz`, `discogs`, `opencollections`, and `custom_url`.

## Risks / Trade-offs

- **Risk:** Adding `custom_url` links into `SemanticLink` could inflate LOD graph edges or break SHACL `SemanticLinkShape` `sh:in` checks. → **Mitigation:** Update `iqoqo-shapes.ttl` `sh:in` enumeration synchronously and surface `relation: "see_also"` vs `"same_as"` cleanly in `GraphService._add_semantic_links()`.
- **Risk:** Curators paste malicious `javascript:` or internal SSRF URLs. → **Mitigation:** Enforce server-side `is_safe_url()` + strict `http://`/`https://` guard on both write and UI/RDF rendering (`_safe_iri()`, `isSafeExternalUrl()`).
