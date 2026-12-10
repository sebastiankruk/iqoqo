## Context

See `proposal.md` for why all 22 Gems and Skills tracked by `.agent/skills/ai-tools-harmonizer/SKILL.md` currently reflect `v1.0.2` (and `v0.9.x` in the code review personas).

## Goals / Non-Goals

**Goals:**

- Align `Current State`, `Upcoming (v1.3.1 & Beyond)`, and runtime infrastructure context (`Valkey 8`, `PostgreSQL 18`, `Next.js 16.4+`, `Python 3.14+`, `Capacitor 7`) identically across all 22 target personas without altering each persona's role definitions, directives, or checklists.
- Eliminate stale `1.0.x-release-plan.md` reference in `.agent/skills/ai-tools-harmonizer/SKILL.md`.
- Prevent future silent multi-release drift via an automated unit test against `package.json`.

**Non-Goals:**

- Rewriting end-user Gemini Gem templates under `docs/gems/` (`hifi-music-advisor-skill.md`, `reading-curator-skill.md`, `boardgame-sommelier-skill.md`, `cinema-archivist-skill.md`, `iqoqo-librarian-gem.md`), which are domain user guides evaluated separately from developer personas.
- Altering non-developer utility skills (`openspec-*`, `github-pr-reviewer`, `iqoqo-codegraph`, etc.) that intentionally omit release-state sections.

## Decisions

1. **Uniform Summarized State vs Per-Patch Bloat:**
   - Summarize `v1.0.0`–`v1.2.0` concisely in one tight `## Current State` paragraph highlighting key architectural milestones (`Capacitor 7`, `LEGO`/`Maps`, `Serials F18`, `Valkey 8`, `WorkRelation`, `Visual Graph`, `Physical Locations`, `Contributed Covers/Stats`, `Multi-Server Mobile`), followed by `v1.3.0` (`C170`, `C172`, `C179`, `C166`, `C173`, `C180`).
   - Keep `## Upcoming (v1.3.1 & Beyond)` aligned directly to `.context/notes/plan/1.3.x-release-plan.md` (`v1.3.1`: `C174`, `C175`, `C160`, `C161`; `v1.3.2`: `C176`, `C165`, `C177`; `v1.4.0`: `C162`, `C178`).
2. **Code-Reviewer Pair Parity (`.agent/skills/code-reviewer/SKILL.md` & `.gemini/gems/code-review-partner.md`):**
   - Preserve their unique five-lens review tables and chunk/output templates while updating `description`, `Project Context`, `Current Version`, `Valkey 8`, and severity wording (`next 1.3.x release` / `Immediate` rather than `next 0.9.x` / `before 1.0.0`).
3. **Dynamic Plan Path in `ai-tools-harmonizer/SKILL.md`:**
   - Instruct the Meta-Architect skill to discover the active `.context/notes/plan/<major>.<minor>.x-release-plan.md` file matching `package.json` rather than hardcoding `1.0.x-release-plan.md`.
4. **Automated Drift Guard (`tests/test_ai_personas_sync.py`):**
   - Assert every persona file in the 22-file target roster references the active `<major>.<minor>` release stream (`1.3`) and does not contain stale `## Upcoming (v1.0.3` or `Active: v1.0.3` / `next 0.9.x` markers.

## Risks / Trade-offs

- **Risk:** Replacing `## Current State` / `## Upcoming` accidentally drops persona-specific context lines or breaks Markdown lint rules. → **Mitigation:** Surgical `edit_file` edits preserving surrounding headings/checklists verbatim, validated with `npx markdownlint-cli2` and `pytest tests/test_ai_personas_sync.py`.
