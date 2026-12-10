## Context

`Principal Code Review: Release 1.3.0` (`.context/notes/review/1.3.0/principal-review-release-1.3.0.md`) audited the full `origin/main...release/1.3.0` diff (`PR #461`) across Security, SRE/DevOps, QA, Architecture, and Readability lenses. While `v1.3.0` had zero critical merge blockers, ten moderate and low findings were logged for near-term `v1.3.1` hardening (`C185`). Addressing them first in `v1.3.1` ensures polymorphic `SemanticLink` cascades, LOD caching/task recovery, and `psycopg` v3 driver hygiene are rock-solid before `C160` (`catalog.raw_metadata_snapshots`) and `C161` (Goodreads/Discogs bulk imports) add high-volume catalog writes.

## Goals / Non-Goals

**Goals:**

- Guarantee zero orphaned `SemanticLink` rows when `Expression` or `Contributor` entities are deleted, and sweep any legacy orphans via `scripts/clean_frbr_meta_drift.py`.
- Enforce uniform `FEDERATION_HEAD_MODE` read-only protection across every legacy and unified `SemanticLink` mutation route, and remove redundant frontend delete-mutation branching.
- Prevent `POST /api/admin/lod/reconcile` from locking `LOD_ACTIVE_TASK_CACHE_KEY` on Celery broker failures or throwing `500`s on malformed numeric inputs.
- Eliminate same-bucket DBpedia homonym cache collisions, no-op `cache.set(..., None)` Valkey writes, per-contributor N+1 `work_titles` queries in batch LOD, and hardcoded `iqoqo/0.8.2` `User-Agent` strings.
- Keep mixed `?mode=library` visual graphs free of disconnected floating LOD nodes, modularize `FrbrRelationGraph` layout math, and reclaim ~11 MB from `iqoqo-backend` by dropping legacy `psycopg2-binary` in favor of `psycopg[binary]` v3.

**Non-Goals:**

- Introducing a new Alembic schema migration (polymorphic `SemanticLink` cannot use a single SQL FK across 4 tables; SQLAlchemy `primaryjoin` + `foreign()` `delete-orphan` cascade matches existing `Work` and `Manifestation` design without DDL changes).
- Changing public RDF predicates or FRBR 4-tier semantics established in `C166` and `C170`.

## Decisions

1. **Polymorphic `SemanticLink` ORM Cascade & Shared Drift Constants (`app/db/core.py`, `app/db/contributions.py`, `app/core/ingest.py`, `scripts/clean_frbr_meta_drift.py`):**
   - Add `semantic_links = db.relationship("SemanticLink", primaryjoin=..., lazy="selectin", cascade="all, delete-orphan", overlaps="semantic_links")` on `Expression` (`entity_type == "expression"`) and `Contributor` (`entity_type == "contributor"`).
   - Export `WORK_DISALLOWED_META_KEYS` and `MANIFESTATION_DISALLOWED_META_KEYS` from `app/core/ingest.py` and import them directly in `scripts/clean_frbr_meta_drift.py`.
   - Extend `clean_frbr_meta_drift()` to inspect and (under `--apply`) delete orphaned `SemanticLink` rows whose `(entity_type, entity_id)` does not exist in `works`, `expressions`, `manifestations`, or `contributors` using `NOT EXISTS` subqueries.
2. **Uniform `FEDERATION_HEAD_MODE` Guard & Single Delete Path (`app/api/manifestations.py`, `frontend/components/manifestation/semantic-links.tsx`):**
   - Add `head_guard = reject_if_federation_head_item_write()` at the top of `trigger_manifestation_semantic_relink`, `update_manifestation_semantic_link`, and `delete_manifestation_semantic_link`.
   - Update `SemanticLinks.handleDelete` to always call `deleteByIdMutation.mutate(link.id, callbacks)` (`useDeleteSemanticLinkById` already invalidates both `queryKeys.semanticLinks(manifestationId)` and `queryKeys.entitySemanticLinks(...)`).
3. **Batch LOD Input Validation & Broker-Failure `503` (`app/api/admin.py`, `app/api/docs.py`):**
   - Parse and validate `throttle_delay` (`0.0 <= float <= 10.0`), `chunk_size` (`1 <= int <= 500`), and optional `manifestation_ids` (`list[int]` with `1 <= id` and `len <= 5000`), returning `400` on invalid input.
   - When `batch_link_catalog_lod_task.delay(...)` raises `Exception`, log the error and return `503 Service Unavailable` (`{"success": False, "error": "Task queue unavailable; batch LOD reconciliation could not be scheduled", "code": 503}`) without calling `record_lod_task_dispatched()`.
4. **DBpedia Context Cache Fingerprint, Sentinel Misses, Batch Title Preload & Dynamic `USER_AGENT` (`app/core/lod_linking_service.py`):**
   - Compute `USER_AGENT` once at import using `importlib.metadata.version("iqoqo")` (fallback `"1.3.1"`).
   - In `DBpediaClient.resolve_person()`, compute `ctx_fp = hashlib.sha256("|".join(sorted({t.strip().lower() for t in (work_titles or []) if t and t.strip()})).encode()).hexdigest()[:10]` (or `"noctx"` when empty) and append `:{ctx_fp}` to `cache_key`.
   - Differentiate transient transport failures (`_LookupTransportError` or `(result, had_error)` tuple) from confirmed empty results: store `{"_miss": True}` with `CACHE_TTL_NEGATIVE = 3600` (`1h`) on clean empty responses, unwrap `cached.get("_miss")` to `None` on hit, and skip `cache.set()` altogether on transient HTTP/timeout errors.
   - In `batch_link_catalog_lod()`, pre-fetch `dict[int, list[str]]` mapping each chunk's `contributor_id`s to up to `12` distinct `Work.title`s via one `SELECT wc.contributor_id, w.title ...` query per chunk and pass `preloaded_contributor_titles` into `resolve_manifestation_links()`.
5. **Library Graph Connected LOD & Layout Extraction (`app/core/graph_service.py`, `frontend/components/graph/graph-layout.ts`):**
   - Guard the unanchored `extra_l_stmt` fallback in `GraphService.build_library_graph()` behind `if active_tiers == ["lod"] and len(lod_rows) < lod_quota:` so mixed views never emit edge-less floating `lod:<id>` nodes.
   - Move pure coordinate/ring/force calculation helpers from `frbr-relation-graph.tsx` into `frontend/components/graph/graph-layout.ts` with direct unit tests.
6. **`psycopg` v3 Driver Consolidation (`app/db/env.py`, `app/__init__.py`, `migrations/env.py`, `scripts/fix_alembic.py`, `pyproject.toml`, `requirements.txt`, `deploy/image-size-budget.txt`, `docs/RELEASE_PROCESS.md`):**
   - Add `normalize_sqlalchemy_database_url(url: str) -> str` in `app/db/env.py` translating `postgres://...` and bare `postgresql://...` to `postgresql+psycopg://...` (leaving `postgresql+...://` and `sqlite://` untouched), and apply it when configuring `SQLALCHEMY_DATABASE_URI` and Alembic `sqlalchemy.url` while keeping `os.environ["DATABASE_URL"]` as standard `libpq` `postgresql://...` for tools calling `psycopg.connect(db_url)`.
   - Replace `import psycopg2` with `import psycopg` (`psycopg.connect(libpq_db_url, autocommit=True)`) in `scripts/fix_alembic.py` (stripping `+psycopg` if present in `DATABASE_URL` before passing to `psycopg.connect`) and update `tests/test_script_utilities.py` + any `PostgresContainer` driver args.
   - Remove `psycopg2-binary` from `requirements.txt` and `pyproject.toml`, re-measure `make docker-build-preview`, and update `MAX_BYTES` and `MEASURED_BYTES` together in `deploy/image-size-budget.txt` and `docs/RELEASE_PROCESS.md`.

## Risks / Trade-offs

- **Risk:** Some external tool or test passes `postgresql+psycopg://...` directly into `psycopg.connect()` in `scripts/fix_alembic.py` (libpq rejects `+psycopg` in scheme). → **Mitigation:** Provide `to_libpq_database_url(url)` alongside `normalize_sqlalchemy_database_url(url)` in `app/db/env.py` so `scripts/fix_alembic.py` accepts both `postgresql://` and `postgresql+psycopg://`.
- **Risk:** Existing unit tests in `tests/test_admin_lod.py` may mock `batch_link_catalog_lod_task.delay` raising an exception expecting the old `202 "mock-batch-lod-task"` fallback. → **Mitigation:** Update tests that intentionally simulate broker failures to assert `503` + unlocked `LOD_ACTIVE_TASK_CACHE_KEY`, while ensuring standard happy-path tests mock `.delay.return_value.id` cleanly.
