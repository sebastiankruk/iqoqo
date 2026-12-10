## Why

Automated LOD linking (DBpedia, GeoNames, WordNet) occasionally misses niche works, contributors, or translations, and curators currently have no UI or API to attach verified external authority URIs (such as Wikidata, VIAF, MusicBrainz, or Discogs) or simple web reference URLs (such as Wikipedia articles, publisher pages, or official homepages) onto FRBR entities (`C166` — target `v1.3.0`).

## What Changes

- Reuse the unified `catalog.semantic_links` table (`SemanticLink`) to support curator-created manual LOD authorities (`dbpedia`, `wikidata`, `viaf`, `musicbrainz`, `discogs`, `geonames`, `wordnet`, `opencollections`) alongside `custom_url` simple external web references across `work`, `expression`, `manifestation`, and `contributor`.
- Add curator API endpoints (`POST /api/semantic-links`, `DELETE /api/semantic-links/<id>`) gated by `@require_auth`, `PermissionName.WRITE_METADATA`, and `FEDERATION_HEAD_MODE` guards, enforcing `http://`/`https://` scheme validation, SSRF safety (`is_safe_url`), duplicate guards, `match_strategy="manual"` (`verified=True`, `status="accepted"`), and `EntityAuditLog` recording.
- Update RDF serialization (`app/core/frbr_service.py`) so formal LOD authorities emit `owl:sameAs` + `schema:sameAs`, while `custom_url` links emit `rdfs:seeAlso` + `schema:sameAs` strictly without `owl:sameAs` to preserve OWL identity semantics.
- Extend `SemanticLinks` UI (`frontend/components/manifestation/semantic-links.tsx`) and entity detail pages (`/work/[id]`, `/expression/[id]`, `/manifestation/[id]`, `/item/[id]`) with an `"Add Link"` form for authorized curators and distinct badges differentiating formal LOD authorities from simple URLs.

## Capabilities

### New Capabilities

- `manual-lod-and-simple-url-linking`: Curator creation and deletion of verified manual LOD authority links (`owl:sameAs`) and `custom_url` reference links (`rdfs:seeAlso`) across `Work`, `Expression`, `Manifestation`, and `Contributor` in unified `SemanticLink`.

### Modified Capabilities

<!-- None -->

## Impact

- Backend: `app/db/core.py`, `app/core/lod_linking_service.py`, `app/core/frbr_service.py`, `app/core/graph_service.py`, `app/api/manifestations.py`, `app/api/docs.py`, `docs/ontology/iqoqo.ttl`, `docs/ontology/iqoqo-shapes.ttl`
- Frontend: `frontend/components/manifestation/semantic-links.tsx`, `frontend/lib/api/admin.ts`, `frontend/lib/api/hooks/catalog.ts`, `frontend/types/frbr.ts`, `frontend/messages/en.json`, `frontend/messages/pl.json`
- Tests: Pytest API/SSRF/RDF/RBAC tests, Vitest `semantic-links.test.tsx`, Playwright E2E curator add/delete flow
