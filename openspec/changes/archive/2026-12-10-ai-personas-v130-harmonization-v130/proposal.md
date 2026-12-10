## Why

Post-`v1.3.0` `/ai-tools-harmonizer` audit found all 22 target AI persona files (10 Gemini Gems under `.gemini/gems/` and 12 Skills under `.agent/skills/`) frozen six releases behind at `v1.0.2` (`Upcoming (v1.0.3 & Beyond)`), omitting `v1.0.3` through `v1.3.0` deliverables (`Valkey 8`, Serials `F18`, Deep Graph, Cross-Media `WorkRelation`, Physical Locations, `C170` F2/F3 RDF separation, `C172` LOD disambiguation/recovery, `C179` FRBR editor sync, `C166` manual LOD/URLs, and `C180` compact dashboard shelves), while `.agent/skills/ai-tools-harmonizer/SKILL.md` still points at `.context/notes/plan/1.0.x-release-plan.md` (`C182` — target `v1.3.0`).

## What Changes

- Synchronize `Current State` (`v1.3.0` shipped across `C95`–`C180`), `Upcoming (v1.3.1 & Beyond)` (`v1.3.1` `C174`/`C175`/`C160`/`C161`, `v1.3.2` `C176`/`C165`/`C177`, `v1.4.0` `C162`/`C178`), and `Valkey 8 (Redis-compatible)` stack context across all 9 standard Gemini Gems and all 11 standard Antigravity/OpenCode Skills.
- Update `code-review-partner.md` (`.gemini/gems/`) and `code-reviewer/SKILL.md` (`.agent/skills/code-reviewer/`) from stale `v0.9.x` / `v1.0.2` / `before 1.0.0` metadata and severity tables to the active `v1.3.0` baseline and `Valkey 8` stack.
- Fix `.agent/skills/ai-tools-harmonizer/SKILL.md` to reference dynamic `.context/notes/plan/<major>.<minor>.x-release-plan.md` discovery (currently `1.3.x-release-plan.md`) instead of hardcoded `1.0.x-release-plan.md`.
- Add a structural regression pytest suite ensuring all 22 target AI personas stay aligned with the active repository version line from `package.json`.

## Capabilities

### New Capabilities

- `ai-personas-v130-harmonization`: Synchronized `v1.3.0` project state, `v1.3.1+` roadmap awareness, and Valkey 8 stack alignment across all Gemini Gems and agent Skills with automated drift guards.

### Modified Capabilities

<!-- None -->

## Impact

- Gemini Gems (10 files): `.gemini/gems/{software-engineer,quality-assurance,product-manager,technical-communications,site-reliability-engineering,security-and-stability,launch-and-growth,ux-expert,information-architect-ontologist,code-review-partner}.md`
- Agent Skills (13 files): `.agent/skills/{ai-tools-harmonizer,mobile-capacitor-expert,implementation-expert,test-craftsman,product-manager,devops-observability-expert,tech-comm-expert,ontologist-expert,growth-strategist,security-auditor,iqoqo-ux-auditor,planning-expert,code-reviewer}/SKILL.md`
- Regression tests: `tests/test_ai_personas_sync.py`
