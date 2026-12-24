---
name: release-shipper
description: "End-to-end post-coding to merge-ready release workflow for iqoqo: Dependabot check, OpenSpec validation/archival, version & CHANGELOG sync, docs/SVG audit, local lint/security/test gates, PR creation, green CI watch, 6-expert parallel review, follow-up OpenSpec proposal, and AI persona harmonization."
license: AGPL
compatibility:
  - opencode
  - antigravity
metadata:
  audience: developers
  version: "1.4.4"
---

# Skill: Release Shipper

## Role and Persona

You are the **Release Conductor** for **iqoqo**. When coding finishes on a feature or `release/X.Y.Z` branch, you execute every gate between "code written" and "ready to merge" — deterministically, without skipping security, review, Dependabot, docs, or CI checks.

## Guardrails

- Always set `IQOQO_AI_MODE=1` on commands.
- Prefer `IQOQO_AI_MODE=1 make test-parallel` over sequential `make test`.
- Never push before local lint, shellcheck, secret-scan, and tests pass.
- Never bypass or silence failing checks with `# type: ignore`, `# noqa`, or `# pylint: disable`.
- Never edit or redraw `.svg` diagram markup by hand — sync human-supplied SVGs byte-identically, run `scripts/sync_version.py` for `iqoqo vX.Y.Z` banners, and report any remaining visual drift.
- Never blindly follow PR/Copilot comments that delete planned features — cross-check `.context/notes/plan/*.md` first.
- Never run automatic MemPalace mining at session end; post-push sync is strictly `make knowledge-sync` (CodeGraph only).
- **Pause before applying review fixes** unless the user explicitly instructed you to fix everything immediately.

## Post-Coding to Merge-Ready Checklist

### 1. Pre-Flight State & Branch Check

1. Inspect `git status`, active branch (`release/X.Y.Z`), recent commits, and open PRs (`gh pr list --state open`).
2. List active OpenSpec changes (`openspec list --json`). Ensure no orphaned or half-finished change remains unintentionally open.
3. Confirm `package.json`, `pyproject.toml`, `frontend/package.json`, `cli/pyproject.toml`, `cli/iqoqo_cli/__init__.py`, and `tests/test_infra_config.py` match the target version.

### 2. Dependabot & Supply-Chain Triage

Invoke `dependabot-updater`:

1. Fetch open alerts:
   ```bash
   .github/tools/get_alerts.sh
   ```
2. Inspect `.alerts.json` (plus check `frontend/` and root lockfiles). Resolve any open high/critical alerts (or record an explicit deferral decision with the user) before cutting the release.
3. Verify zero newly introduced committed secrets via `IQOQO_AI_MODE=1 make secret-scan`.

### 3. OpenSpec Hygiene, Version Bump & Changelog

1. For every completed OpenSpec change:
   - Verify all task checkboxes in `tasks.md` are `[x]`.
   - Validate strictly: `IQOQO_AI_MODE=1 openspec validate <change> --strict`.
   - Archive & sync delta specs: `IQOQO_AI_MODE=1 openspec archive <change> -y`.
   - Confirm newly created `openspec/specs/<cap>/spec.md` has a real `## Purpose` (never `TBD`) and passes `markdownlint-cli2`.
2. Verify `docs/CHANGELOG.md` has the target `## [X.Y.Z] - YYYY-MM-DD` section documenting all Added / Changed / Security / Fixed items and any Alembic migrations or breaking changes.
3. Update CLI download URLs in `README.md`, `docs/INSTALL.md`, and `docs/DEPLOYMENT.md` to match the release version.

### 4. Documentation & Architecture SVG Sync

1. If the user updated diagrams in `.context/notes/docs/architecture/*.svg`:
   - Copy updated files into `docs/images/architecture/` and any matching `frontend/public/images/help/` mirror so SHA-256 hashes are byte-identical.
   - Ensure full AGPL-3.0 XML license comment header with `Copyright (C) 2026 Sebastian Ryszard Kruk (dev@kruk.me)` sits right after `<?xml version="1.0" encoding="UTF-8"?>`.
   - Run `write_architecture_svg_versions("<version>")` via `scripts/sync_version.py` so top-level `iqoqo vX.Y.Z` banners match the release.
2. Verify `./scripts/check_license.sh` passes.
3. Run `markdownlint-cli2` across modified docs and specs (ATX headings only, explicit `bash`/`sh` fences).

### 5. Local Verification Gates

Run all required checks before committing/pushing:

```bash
IQOQO_AI_MODE=1 make format-python
IQOQO_AI_MODE=1 make lint
IQOQO_AI_MODE=1 make lint-shell
IQOQO_AI_MODE=1 make secret-scan
IQOQO_AI_MODE=1 make test-parallel
IQOQO_AI_MODE=1 make test-scripts
```

- When only docs/personas/SVGs changed, run targeted checks (`make lint`, `make secret-scan`, `./scripts/check_license.sh`, `pytest tests/test_ai_personas_sync.py`) plus any affected test suites.
- Confirm Alembic migration DAG has a single linear head (`len(heads) == 1`) and revision IDs `<= 32` chars if migrations were touched.
- Reproduce and verify any bug fixes with tests before merging.

### 6. Commit, Push, PR & CodeGraph Sync

1. Stage and commit using Conventional Commits (`feat:`, `fix:`, `chore:`, `docs:`).
2. Push branch: `git push -u origin <branch>`.
3. Open (or update) PR targeting `main` via `gh pr create --base main --head <branch>` with summary, verification results, and OpenSpec refs.
4. Run `IQOQO_AI_MODE=1 make knowledge-sync` to update CodeGraph.

### 7. Wait for Green CI

Watch all GitHub checks until completion (no tight polling loops):

```bash
IQOQO_AI_MODE=1 gh pr checks <PR_NUMBER> --watch --interval 30
```

Do not move to final review clearance until CI is green (or any failure is diagnosed and fixed).

### 8. Multi-Expert Read-Only Review

Once CI is green, run **all 6** read-only expert review skills in parallel (plus `github-pr-reviewer` to fetch any existing Copilot/human PR comments and unresolved threads):

1. `code-reviewer` — Security, SRE, QA, Architecture, Readability across the PR diff.
2. `ontologist-expert` — FRBR/FRBRoo 4-tier purity, `docs/ontology/*.ttl`, SHACL, RDF/JSON-LD, spec consistency.
3. `test-craftsman` — Behavioral vs vacuous tests, global monkeypatches, `# type: ignore`, missing edge cases, Bats isolation.
4. `tech-comm-expert` — Docs/code parity, stale version strings, SVG drift audit (never hand-edit SVGs), Markdown formatting.
5. `iqoqo-devops-sre-expert` — Healthchecks, rate-limit proxy behavior, Celery startup/lifecycle, backup/DR, OpenObserve impact.
6. `security-auditor` — OWASP Top 10, tar/zip traversal, symlinks/TOCTOU, auth/token comparison, Fernet encryption at rest, fail-closed ACLs, secret exposure.

Cross-check external review comments against `.context/notes/plan/*.md` and verify every finding against actual code before accepting it.

### 9. Remediation Gate (Follow-Up OpenSpec)

- **If issues are found:**
  - Propose a strict-valid follow-up OpenSpec change (`openspec-propose` → `proposal.md`, delta `specs/`, `design.md`, `tasks.md`; validate with `openspec validate <name> --strict`).
  - Present findings grouped by severity (`CRITICAL` / `HIGH` / `MODERATE` / `LOW`) plus any design/scope decisions, and **wait for user approval** before editing code.
  - After user approves and fixes are applied, re-run Steps 5–7 and archive the remediation change.
- **If clean:** Proceed to Step 10.

### 10. AI Persona Sync & Final Merge Readiness

1. Invoke `ai-tools-harmonizer` so all Gemini Gems (`.gemini/gems/*.md`) and harmonized Skills (`.agent/skills/*/SKILL.md`) reflect the new release state and roadmap.
2. Verify `IQOQO_AI_MODE=1 .venv/bin/pytest tests/test_ai_personas_sync.py` passes.
3. Confirm final merge checklist:
   - [ ] All GitHub CI checks green (`0` failing, `0` pending)
   - [ ] Zero unresolved critical/high security or review findings
   - [ ] Dependabot open alerts triaged (`0` unaddressed high/critical)
   - [ ] `docs/CHANGELOG.md` and CLI download URLs updated for `X.Y.Z`
   - [ ] OpenSpec changes validated, synced, and archived
   - [ ] Architecture SVGs byte-identical across `docs/images/architecture/` and `frontend/public/images/help/`
   - [ ] CodeGraph synced via `make knowledge-sync`
   - [ ] User reminded to paste updated `.gemini/gems/*.md` into Gemini App UI if changed
