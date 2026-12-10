## 1. Polymorphic SemanticLink Cascades, Drift Constants & Federation Head Parity

- [ ] 1.1 Add `semantic_links` `cascade="all, delete-orphan"` relationships to `Expression` (`app/db/core.py`) and `Contributor` (`app/db/contributions.py`), single-source `WORK_DISALLOWED_META_KEYS` / `MANIFESTATION_DISALLOWED_META_KEYS` from `app/core/ingest.py` into `scripts/clean_frbr_meta_drift.py`, and add batched orphaned `SemanticLink` detection/cleanup + Pytest coverage (`tests/test_lod_linking_api.py`, `tests/test_clean_frbr_meta_drift.py`)
- [ ] 1.2 Enforce `reject_if_federation_head_item_write()` on `POST /api/manifestations/<id>/semantic-links/relink`, `PATCH /api/manifestations/<id>/semantic-links/<link_id>`, and `DELETE /api/manifestations/<id>/semantic-links/<link_id>` (`app/api/manifestations.py`), and unify `<SemanticLinks />` (`frontend/components/manifestation/semantic-links.tsx`) onto `useDeleteSemanticLinkById` with Pytest + Vitest tests

## 2. Batch LOD Dispatch Hardening & DBpedia Caching Precision

- [ ] 2.1 Validate `throttle_delay` (`0.0..10.0`), `chunk_size` (`1..500`), and `manifestation_ids` on `POST /api/admin/lod/reconcile` (`app/api/admin.py`, OpenAPI `app/api/docs.py`), and return HTTP `503` without poisoning `LOD_ACTIVE_TASK_CACHE_KEY` when Celery `.delay()` fails; update `tests/test_admin_lod.py`
- [ ] 2.2 Update `app/core/lod_linking_service.py` to derive dynamic `USER_AGENT` via `importlib.metadata`, add a `work_titles` context fingerprint to `DBpediaClient.resolve_person()` cache keys, implement `{"_miss": True}` (`1h` TTL) sentinel negative caching (skipping cache writes on transient `RequestException`), and preload contributor `work_titles` per batch chunk; verify in `tests/test_lod_linking_precision.py`

## 3. Graph Connected-Only LOD, Layout Modularization & psycopg v3 Consolidation

- [ ] 3.1 Restrict unanchored fallback `SemanticLink` queries in `GraphService.build_library_graph()` (`app/core/graph_service.py`) to `"lod"`-only filter requests, and extract pure layout math from `frontend/components/graph/frbr-relation-graph.tsx` into `frontend/components/graph/graph-layout.ts` with unit tests (`tests/test_graph_and_wishlist_services.py`, `frontend/__tests__/components/graph/`)
- [ ] 3.2 Add `normalize_sqlalchemy_database_url()` / `to_libpq_database_url()` in `app/db/env.py`, wire SQLAlchemy (`app/__init__.py`) and Alembic (`migrations/env.py`) to `postgresql+psycopg://`, migrate `scripts/fix_alembic.py` from `psycopg2` to `psycopg` v3, remove `psycopg2-binary` from `pyproject.toml` and `requirements.txt`, rebuild preview Docker image to update `deploy/image-size-budget.txt` + `docs/RELEASE_PROCESS.md`, and verify in `tests/test_env_defaults.py` & `tests/test_script_utilities.py`

## 4. Full Verification

- [ ] 4.1 Run `IQOQO_AI_MODE=1 make lint`, `IQOQO_AI_MODE=1 make test-parallel`, and `IQOQO_AI_MODE=1 make secret-scan` and confirm zero errors
