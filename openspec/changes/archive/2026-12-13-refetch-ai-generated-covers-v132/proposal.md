## Why

Manifestations cataloged during provider outages, via manual entry, or with older lookup adapters often retain missing covers, `fallback_pil` placeholders, or AI-generated covers (especially local Ollama/SD covers). Collocating a reusable, priority-ordered, time-boxed cover recheck engine directly with `C176`'s pluggable nightly ETL (`"covers"` plugin) alongside single-item curator, Admin batch, and CLI triggers lets collectors continuously upgrade temporary covers to authoritative provider art without ever risking `user_photo` or existing AI covers (`C165` — target `v1.3.2`).

## What Changes

- Add `app/core/cover_recheck_service.py` implementing SQL-paginated, time-boxed `run_cover_recheck()` in strict priority order (`missing / fallback_pil` -> `local / Ollama LLM` -> `cloud LLM`) and register `CoverRecheckETLPlugin` as the `"covers"` plugin inside `C176`'s `ETLPluginRegistry`.
- Enforce non-regression invariants: strictly exclude `user_photo` and `api_*` covers, query authoritative providers only (`allow_generate_cover=False`, skipping PIL/LLM fallback + enforcing `is_valid_cover()` and `IQOQO_KNOWN_JUNK_PHASHES`), preserve existing AI/placeholder covers untouched on miss while stamping `meta["cover_recheck_at"]` cooldown, and log replacements in `EntityAuditLog`.
- Expose three on-demand triggers in addition to nightly ETL:
  1. Single-manifestation curator endpoint (`POST /api/manifestations/<id>/cover/refetch`) and `"Refetch real cover"` button on `/manifestation/[id]` and `/item/[id]` visible only when cover is missing or `classifyCoverType(meta)` is `"placeholder"`/`"llm_gen"`.
  2. Admin Tools async batch task endpoints (`POST /api/admin/covers/refetch-ai` + status/cancel) surfaced in `/admin/content?tab=cover-art`.
  3. CLI `scripts/refetch_ai_covers.py` and `make refetch-ai-covers` target (`--dry-run`, `--limit`, `--budget-seconds`, `--media-type`, `--force`, `preview|prod` Docker support).

## Capabilities

### New Capabilities

- `ai-and-missing-cover-recheck`: Priority-ordered, non-destructive, time-boxed cover rechecking across missing, placeholder, and AI-generated manifestations integrated as `C176` `"covers"` ETL plugin plus single-item UI/API, Admin batch, and CLI.

### Modified Capabilities

<!-- None -->

## Impact

- Backend: `app/core/cover_recheck_service.py`, `app/core/etl_orchestrator.py` (`"covers"` plugin registration), `app/utils/covers.py`, `app/core/tasks.py`, `app/api/manifestations.py`, `app/api/admin.py`, `app/api/docs.py`, `scripts/refetch_ai_covers.py`, `Makefile`
- Frontend: `frontend/components/manifestation/manifestation-detail-client.tsx`, `frontend/components/item/item-sidebar.tsx` (or item actions), `frontend/components/admin/cover-editor/`, `frontend/lib/api/`, `frontend/messages/en.json`, `frontend/messages/pl.json`
- Tests: Pytest `tests/test_cover_recheck.py` (including `C176` `"covers"` ETL plugin contract), Vitest component visibility tests, BATS/CLI `--dry-run` checks
