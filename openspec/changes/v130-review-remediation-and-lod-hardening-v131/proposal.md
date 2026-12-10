## Why

The final Principal Code Review of `release/1.3.0` (`.context/notes/review/1.3.0/principal-review-release-1.3.0.md`) found zero critical blockers (`0 CRITICAL`) alongside four moderate (`4 MODERATE`) and six actionable low (`6 LOW`) findings across polymorphic `SemanticLink` delete cascades, `FEDERATION_HEAD_MODE` mutation parity, Celery batch LOD failure handling, DBpedia same-bucket homonym caching, FRBR metadata drift constants, graph LOD fallback filtering/layout structure, and legacy `psycopg2-binary` driver duplication. Consolidating all ten fixes into `C185` at the start of `v1.3.1` hardens the LOD, graph, and database foundation before landing `C160` Metadata Lake and `C161` external imports.

## What Changes

- **Polymorphic `SemanticLink` Cascade & Orphan Sweep (`🟡 MODERATE`):** Add `semantic_links` ORM `cascade="all, delete-orphan"` relationships on `Expression` (`app/db/core.py`) and `Contributor` (`app/db/contributions.py`) matching `Work` and `Manifestation`, simplify `get_entity_semantic_links_dict()`, and add an idempotent orphan cleanup routine in `scripts/clean_frbr_meta_drift.py`.
- **`FEDERATION_HEAD_MODE` SemanticLink Parity & Unified Delete (`🟡 MODERATE` + `🟢 LOW`):** Enforce `reject_if_federation_head_item_write()` on legacy `/api/manifestations/<int:manifestation_id>/semantic-links/relink`, `PATCH /api/manifestations/<int:manifestation_id>/semantic-links/<int:link_id>`, and `DELETE /api/manifestations/<int:manifestation_id>/semantic-links/<int:link_id>` (`app/api/manifestations.py`), and unify `<SemanticLinks />` (`frontend/components/manifestation/semantic-links.tsx`) deletion onto `useDeleteSemanticLinkById` (`DELETE /api/semantic-links/<link_id>`).
- **Admin Batch LOD Broker-Failure Guard & Input Bounds (`🟡 MODERATE`):** Validate `manifestation_ids`, `throttle_delay` (`0.0..10.0`), and `chunk_size` (`1..500`) with HTTP `400` errors on `POST /api/admin/lod/reconcile` (`app/api/admin.py`, `app/api/docs.py`), and stop writing `"mock-batch-lod-task"` into `LOD_ACTIVE_TASK_CACHE_KEY` when Celery `.delay()` fails (returning `503 Service Unavailable` instead of poisoning active task locks for `120s`).
- **DBpedia Same-Bucket Homonym Cache Key, Sentinel Negative Cache, Batch Title Preload & Dynamic `USER_AGENT` (`🟡 MODERATE` + `🟢 LOW`):** Key `DBpediaClient.resolve_person()` cache entries with a compact `work_titles` context digest so same-bucket homonyms never collide; replace no-op `cache.set(..., None)` calls with sentinel negative caching (`{"_miss": True}`, `1h` TTL) while skipping cache writes on transient `RequestException` failures; preload contributor `work_titles` per batch chunk to remove per-contributor N+1 SQL queries; and resolve `USER_AGENT` version dynamically via `importlib.metadata` (`app/core/lod_linking_service.py`).
- **Single-Source FRBR Disallowed Meta Keys (`🟢 LOW`):** Share canonical `WORK_DISALLOWED_META_KEYS` and `MANIFESTATION_DISALLOWED_META_KEYS` from `app/core/ingest.py` (or `app/core/frbr_service.py`) into `scripts/clean_frbr_meta_drift.py`.
- **Connected-Only Library Graph LOD Quota & Graph Layout Helper Extraction (`🟢 LOW`):** Restrict `GraphService.build_library_graph()` (`app/core/graph_service.py`) unanchored fallback LOD queries to `"lod"`-only filter views so mixed views never render floating disconnected `lod:<id>` nodes, and extract pure radial/force layout math from `frontend/components/graph/frbr-relation-graph.tsx` into `frontend/components/graph/graph-layout.ts`.
- **PostgreSQL `psycopg` v3 Consolidation & Image Budget Reduction (`🟢 LOW`):** Normalize bare `postgresql://` / `postgres://` SQLAlchemy URLs to `postgresql+psycopg://`, migrate `scripts/fix_alembic.py` from `psycopg2` to `psycopg` v3, remove `psycopg2-binary` from `requirements.txt` and `pyproject.toml`, and lower `MAX_BYTES` + `MEASURED_BYTES` together in `deploy/image-size-budget.txt` and `docs/RELEASE_PROCESS.md` (~11 MB reclaimed).

## Capabilities

### New Capabilities

- `v130-review-remediation-and-lod-hardening`: Post-`v1.3.0` Principal review remediation across polymorphic `SemanticLink` delete cascades, `FEDERATION_HEAD_MODE` LOD parity, batch LOD dispatch validation, DBpedia homonym/negative caching, graph layout modularization, and `psycopg` v3 container diet (`C185` — target `v1.3.1`).

### Modified Capabilities

<!-- None -->

## Impact

- Backend: `app/db/core.py`, `app/db/contributions.py`, `app/db/env.py`, `app/__init__.py`, `app/api/manifestations.py`, `app/api/admin.py`, `app/api/docs.py`, `app/core/lod_linking_service.py`, `app/core/ingest.py`, `app/core/graph_service.py`, `migrations/env.py`, `scripts/clean_frbr_meta_drift.py`, `scripts/fix_alembic.py`
- Frontend: `frontend/components/manifestation/semantic-links.tsx`, `frontend/components/graph/frbr-relation-graph.tsx`, `frontend/components/graph/graph-layout.ts`
- Packaging & Docs: `pyproject.toml`, `requirements.txt`, `deploy/image-size-budget.txt`, `docs/RELEASE_PROCESS.md`
- Tests: Pytest (`test_lod_linking_api.py`, `test_lod_linking_precision.py`, `test_admin_lod.py`, `test_clean_frbr_meta_drift.py`, `test_graph_and_wishlist_services.py`, `test_script_utilities.py`, `test_env_defaults.py`), Vitest (`semantic-links.test.tsx`, `frbr-relation-graph.test.tsx`, `graph-layout.test.ts`)
