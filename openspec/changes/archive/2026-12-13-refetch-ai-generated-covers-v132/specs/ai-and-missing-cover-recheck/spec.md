# ai-and-missing-cover-recheck Specification

## Purpose

Provide a priority-ordered, non-destructive, time-boxed cover recheck engine (`C176` `"covers"` ETL plugin) plus single-item UI/API, Admin async batch, and CLI triggers to upgrade missing, placeholder, and AI-generated manifestation covers to real provider artwork without risking user or AI assets.

## ADDED Requirements

### Requirement: Priority-Ordered Non-Destructive Cover Recheck Engine

Cover rechecking MUST evaluate eligible manifestations in SQL-paginated priority order (`missing / fallback_pil` before `local / Ollama LLM` before `cloud LLM`), honor time-box budgets and cooldown timestamps as a registered `C176` `"covers"` ETL plugin, and never overwrite user-uploaded or authoritative provider covers.

#### Scenario: Strict eligibility, priority ordering, and non-regression on miss

- **GIVEN** manifestations with `user_photo`, `api_openlibrary`, `llm_gemini`, `llm_local_stable_diffusion`, `fallback_pil`, and `cover_url IS NULL`
- **WHEN** `run_cover_recheck()` or the `C176` `"covers"` ETL plugin executes within `budget_seconds`
- **THEN** `user_photo` and `api_*` manifestations MUST be excluded, and `cover_url IS NULL` / `fallback_pil` candidates MUST run before local/Ollama LLM covers, which MUST run before cloud LLM covers
- **AND** when external providers return no image or only a junk pHash image (`allow_generate_cover=False`), existing AI/placeholder covers MUST remain unchanged with `meta["cover_recheck_at"]` stamped

#### Scenario: Time-box budget halts cleanly and reports ETL metrics

- **GIVEN** a backlog of eligible manifestations and a finite `budget_seconds` ceiling
- **WHEN** elapsed wall-clock time reaches `budget_seconds`
- **THEN** processing MUST stop cleanly without dropping prior replacements and return structured counters (`checked`, `replaced`, `kept_existing`, `skipped`, `errors`, `timed_out`)

### Requirement: Single-Item Curator, Admin Batch, and CLI Triggers

Curators and administrators MUST be able to trigger cover rechecking from `/manifestation/[id]` or `/item/[id]`, an Admin batch control, and a CLI/`Makefile` command.

#### Scenario: Single-item refetch button visibility and RBAC enforcement

- **GIVEN** a manifestation with an AI-generated, placeholder, or missing cover vs one with a `user_photo` or `api_*` cover
- **WHEN** an authorized curator (`PermissionName.EDIT_COVER`) views the detail page or calls `POST /api/manifestations/<id>/cover/refetch`
- **THEN** `"Refetch real cover"` MUST be visible only for missing, `fallback_pil`, or `llm_*` covers, and callers lacking `PermissionName.EDIT_COVER` or hitting a `FEDERATION_HEAD_MODE` hub MUST receive HTTP `403`

#### Scenario: Admin batch trigger and CLI dry-run execution

- **GIVEN** an administrator invoking `POST /api/admin/covers/refetch-ai` or running `scripts/refetch_ai_covers.py --dry-run`
- **WHEN** the command executes
- **THEN** CLI `--dry-run` MUST report candidate counts per priority tier with zero mutations, and the Admin endpoint MUST enqueue a tracked async job
