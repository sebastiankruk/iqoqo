## 1. Backend API, Validation & RDF Semantics (`app/`)

- [x] 1.1 Add allowed authority validation (`dbpedia`, `wikidata`, `viaf`, `musicbrainz`, `discogs`, `geonames`, `wordnet`, `opencollections`, `custom_url`) plus strict `http`/`https` + `is_safe_url()` SSRF checks, target entity existence (`404`), and duplicate `(entity_type, entity_id, external_uri)` conflict guards (`409`) in `app/core/lod_linking_service.py` and `app/api/manifestations.py` (`POST /api/semantic-links`, `DELETE /api/semantic-links/<id>`) gated by `PermissionName.WRITE_METADATA` and `FEDERATION_HEAD_MODE`; record `EntityAuditLog` and document schemas in `app/api/docs.py`; verify with Pytest RBAC, SSRF, and validation tests
- [x] 1.2 Update `app/core/frbr_service.py` to emit `rdfs:seeAlso` + `schema:sameAs` (strictly omitting `owl:sameAs`) when `authority == "custom_url"` while keeping `owl:sameAs` + `schema:sameAs` for formal LOD authorities, and synchronize `docs/ontology/iqoqo.ttl` + `docs/ontology/iqoqo-shapes.ttl` (`SemanticLinkShape`) + `app/core/graph_service.py`; verify with SHACL & RDF serialization tests in `tests/test_data_export.py` and `tests/test_rdf_serialization.py`

## 2. Frontend Curator UI & Localization (`frontend/`)

- [x] 2.1 Extend `frontend/types/frbr.ts`, `frontend/lib/api/admin.ts`, `frontend/lib/api/hooks/catalog.ts`, `frontend/components/manifestation/semantic-links.tsx`, and entity pages (`/work/[id]`, `/expression/[id]`, `/manifestation/[id]`, `/item/[id]`) with a curator `"Add Link"` form supporting authority vs `custom_url` selection, distinct Simple URL badge rendering, and sentence-case Polish + English strings in `frontend/messages/{en,pl}.json`; verify with Vitest tests in `frontend/__tests__/components/manifestation/semantic-links.test.tsx`
- [x] 2.2 Add Playwright E2E coverage verifying an authorized curator can add and remove both a formal LOD link and a `custom_url` link while standard users remain read-only

## 3. Full Verification

- [x] 3.1 Run `IQOQO_AI_MODE=1 make lint`, `IQOQO_AI_MODE=1 make test-parallel`, and `IQOQO_AI_MODE=1 make secret-scan` and confirm zero errors
