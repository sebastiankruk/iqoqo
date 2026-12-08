## 1. Cover Recheck Service & `C176` `"covers"` ETL Plugin (`app/core/`)

- [ ] 1.1 Implement SQL-paginated `run_cover_recheck()` in `app/core/cover_recheck_service.py` and register `CoverRecheckETLPlugin` (`"covers"`) in `C176` `ETLPluginRegistry` (`app/core/etl_orchestrator.py`), enforcing priority order (`missing / fallback_pil` -> `local / Ollama LLM` -> `cloud LLM`), `user_photo`/`api_*` exclusion, `allow_generate_cover=False` + junk pHash guard, non-destructive miss preservation, `meta["cover_recheck_at"]` cooldown, `EntityAuditLog`, and `budget_seconds`; verify with `tests/test_cover_recheck.py`

## 2. Curator Single-Item, Admin Batch & CLI Triggers (`app/`, `frontend/`, `scripts/`, `Makefile`)

- [ ] 2.1 Add `POST /api/manifestations/<id>/cover/refetch` (`PermissionName.EDIT_COVER` + `FEDERATION_HEAD_MODE` guard) and Admin async Celery endpoints (`POST /api/admin/covers/refetch-ai` + status/cancel in `app/api/admin.py` and `app/core/tasks.py`) with OpenAPI 3.1 schemas in `app/api/docs.py`; verify via Pytest RBAC, non-regression, and Celery task tests
- [ ] 2.2 Add `"Refetch real cover"` button on `/manifestation/[id]` and `/item/[id]` (visible only for missing, `fallback_pil`, or `llm_*` covers) and batch trigger/summary UI in Admin Cover Art tab (`frontend/messages/{en,pl}.json` sentence-case Polish); verify with Vitest component visibility tests
- [ ] 2.3 Add `scripts/refetch_ai_covers.py` and `Makefile` target `refetch-ai-covers` (`--dry-run`, `--limit`, `--budget-seconds`, `--media-type`, `--force`, `preview|prod` Docker parity); verify with CLI `--dry-run` Pytest and BATS tests

## 3. Full Verification

- [ ] 3.1 Run `IQOQO_AI_MODE=1 make lint`, `IQOQO_AI_MODE=1 make test-parallel`, and `IQOQO_AI_MODE=1 make secret-scan` and confirm zero errors
