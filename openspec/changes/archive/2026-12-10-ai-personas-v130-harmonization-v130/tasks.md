## 1. Synchronize Gemini Gems (`.gemini/gems/`)

- [x] 1.1 Update `## Current State`, `## Upcoming (v1.3.1 & Beyond)`, and `Valkey 8` stack notes across all 9 standard `.gemini/gems/*.md` files without altering unique Role/Directive sections; verify headings and Markdown formatting with `npx markdownlint-cli2 ".gemini/gems/*.md"`
- [x] 1.2 Update `.gemini/gems/code-review-partner.md` metadata, `Project Context` (`Valkey 8`, `v1.3.0`), and severity table (`v1.3.x` instead of `v0.9.x` / `1.0.0`); verify five-lens structure remains intact

## 2. Synchronize Agent Skills & Meta-Skill (`.agent/skills/`)

- [x] 2.1 Update `## Current State`, `## Upcoming (v1.3.1 & Beyond)`, and `Valkey 8` stack notes across all 11 standard `.agent/skills/*/SKILL.md` files listed in `ai-tools-harmonizer/SKILL.md` while preserving all persona checklists; verify with `npx markdownlint-cli2 ".agent/skills/*/SKILL.md"`
- [x] 2.2 Update `.agent/skills/code-reviewer/SKILL.md` frontmatter, `Project Context` (`Valkey 8`, `v1.3.0`), and severity table, and update `.agent/skills/ai-tools-harmonizer/SKILL.md` to use dynamic `<major>.<minor>.x-release-plan.md` plan discovery instead of hardcoded `1.0.x-release-plan.md`

## 3. Drift Guard Test & Full Verification

- [x] 3.1 Add `tests/test_ai_personas_sync.py` asserting active minor version alignment and absence of stale `v1.0.3` / `v0.9.x` markers across all 22 Gems/Skills + `ai-tools-harmonizer`; verify with `IQOQO_AI_MODE=1 .venv/bin/pytest tests/test_ai_personas_sync.py`
- [x] 3.2 Update `docs/CHANGELOG.md` and run `IQOQO_AI_MODE=1 make secret-scan`, `IQOQO_AI_MODE=1 make lint`, and `IQOQO_AI_MODE=1 make test-parallel` to confirm zero errors
