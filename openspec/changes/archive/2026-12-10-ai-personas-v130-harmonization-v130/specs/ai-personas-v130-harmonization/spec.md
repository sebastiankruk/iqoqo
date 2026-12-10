# ai-personas-v130-harmonization Specification

## Purpose

Keep all developer-facing AI persona prompts (Gemini Gems and Antigravity/OpenCode Skills) synchronized with shipped `v1.3.0` capabilities, the active `v1.3.x` roadmap, and current infrastructure components (`Valkey 8`), with automated regression checks preventing future drift.

## ADDED Requirements

### Requirement: Synchronized Current State and Upcoming Roadmap Across Developer Personas

All 22 target AI persona definitions (10 Gemini Gems in `.gemini/gems/` and 12 Skills in `.agent/skills/`) MUST describe shipped functionality through `v1.3.0`, active upcoming milestones (`v1.3.1`, `v1.3.2`, `v1.4.0`), and the `Valkey 8` stack without altering persona-specific role instructions or checklists.

#### Scenario: Standard Gem or Skill reflects v1.3.0 shipped capabilities

- **GIVEN** any of the 20 standard Gems and Skills containing `## Current State` and `## Upcoming` sections
- **WHEN** an AI agent loads that Gem or Skill on `release/1.3.0`
- **THEN** `## Current State` MUST reflect `v1.3.0` (`C166`, `C170`, `C172`, `C173`, `C179`, `C180`) alongside earlier `v1.0.x`–`v1.2.0` baselines (`Valkey 8`, Serials `F18`, `WorkRelation`) and `## Upcoming` MUST list `v1.3.1+` milestones rather than `v1.0.3`

#### Scenario: Code review personas reflect active v1.3.0 context

- **GIVEN** `.gemini/gems/code-review-partner.md` and `.agent/skills/code-reviewer/SKILL.md`
- **WHEN** inspected for active version and severity framing
- **THEN** both MUST report `v1.3.0` and `Valkey 8` context and MUST NOT instruct reviewers to schedule fixes for `v0.9.x` or `before 1.0.0`

### Requirement: Dynamic Plan Resolution and Sync Drift Guard

`.agent/skills/ai-tools-harmonizer/SKILL.md` MUST reference dynamic active release plan discovery matching `package.json`, and automated tests MUST fail if persona files fall behind the active release line.

#### Scenario: Meta-skill does not hardcode legacy 1.0.x plan path

- **GIVEN** `.agent/skills/ai-tools-harmonizer/SKILL.md`
- **WHEN** inspecting its roadmap extraction rule
- **THEN** it MUST point to active `.context/notes/plan/<major>.<minor>.x-release-plan.md` discovery (e.g., `1.3.x-release-plan.md`) rather than hardcoded `1.0.x-release-plan.md`

#### Scenario: Automated test catches persona version drift

- **GIVEN** the automated suite in `tests/test_ai_personas_sync.py`
- **WHEN** `pytest tests/test_ai_personas_sync.py` executes
- **THEN** it MUST verify all 22 target Gems and Skills match the current version series in `package.json` and fail if stale `v1.0.3` upcoming markers return
