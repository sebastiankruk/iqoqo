## Context

See `proposal.md` for motivation. Existing cover utilities in `app/utils/covers.py` (`process_cover_pipeline`, `fetch_external_api_cover`, `fetch_upc_cover`, `is_local_cover_url`) and `frontend/lib/utils.ts` (`classifyCoverType`) classify cover sources (`cover_source` and filename suffixes `_gemini`, `_openai`, `_localsd`, `_dalle`, `_local`). Collocating this change in `v1.3.2` alongside `C176` ensures `"covers"` registers cleanly into `ETLPluginRegistry` with shared time-boxing and run history.

## Goals / Non-Goals

**Goals:**

- Build `app/core/cover_recheck_service.py` as both a standalone service (`run_cover_recheck()`) and the `"covers"` `ETLPlugin` inside `C176`'s `ETLPluginRegistry`.
- Upgrade missing, placeholder, and AI-generated covers strictly in priority order (`missing / fallback_pil` -> `local / Ollama LLM` -> `cloud LLM`) without ever degrading `user_photo`, `api_*`, or existing AI assets when providers miss.

**Non-Goals:**

- Generating new AI covers during recheck (`allow_generate_cover` is strictly `False`).
- Altering `C176`'s core Celery Beat loop or lock mechanism.

## Decisions

1. **Tiered SQL-Paginated Classifier & Priority Order (`app/core/cover_recheck_service.py`):**
   - Classify `Manifestation` into:
     - **Tier 1 (`missing_or_placeholder`):** `cover_url IS NULL`, empty string, or `cover_source == "fallback_pil"` (or `_placeholder`/`_simple` filename).
     - **Tier 2 (`local_llm`):** `cover_source in ("llm_local_stable_diffusion", "llm_ollama")` or `_local`/`_localsd` filename suffix.
     - **Tier 3 (`cloud_llm`):** `cover_source in ("llm_gemini", "llm_openai")` or `_gemini`/`_openai`/`_dalle` filename suffix.
     - **Excluded:** `user_photo`, any `api_*` source, or non-matching local URLs.
   - Page each tier with keyset SQL queries (`id > last_id`), never loading `.all()` into memory, ordered by `(cover_recheck_at IS NULL DESC, cover_recheck_at ASC, id ASC)` so unchecked items run first and remaining items rotate fairly across nights.
2. **Non-Destructive Authoritative-Only Fetch & Cooldown:**
   - Query `fetch_external_api_cover()` / `fetch_upc_cover()` with `allow_generate_cover=False` (no PIL/LLM generation).
   - Validate downloaded image via `is_valid_cover()` and `IQOQO_KNOWN_JUNK_PHASHES`; replace and write `EntityAuditLog` only on valid new cover, removing superseded local generated file cleanly after commit.
   - On provider miss, preserve existing `cover_url`/`cover_source` intact and stamp `meta["cover_recheck_at"]` (14-day default cooldown, bypassed when `force=True`).
3. **`C176` Plugin Registration & On-Demand Triggers:**
   - Register `CoverRecheckETLPlugin(name="covers", default_budget_minutes=30)` in `app/core/etl_orchestrator.py`.
   - Expose single-manifestation `POST /api/manifestations/<id>/cover/refetch` (`PermissionName.EDIT_COVER`, `FEDERATION_HEAD_MODE` guard) + `"Refetch real cover"` button on `/manifestation/[id]` & `/item/[id]` when `!cover_url || classifyCoverType(meta) !== undefined`.
   - Expose Admin batch async task `POST /api/admin/covers/refetch-ai` (+ status/cancel) in Admin Cover Art tab and CLI `scripts/refetch_ai_covers.py` + `Makefile` `refetch-ai-covers`.

## Risks / Trade-offs

- **Risk:** External cover API rate limits during nightly batch runs. → **Mitigation:** Respect provider rate delays, `budget_seconds`, and `COVER_RECHECK_COOLDOWN_DAYS` rotation.
- **Risk:** Legacy AI cover files on disk lack `meta["cover_source"]`. → **Mitigation:** Match both `meta["cover_source"]` and `AI_COVER_PATTERN` filename suffixes (`_gemini`, `_openai`, `_localsd`, `_dalle`, `_local`).
