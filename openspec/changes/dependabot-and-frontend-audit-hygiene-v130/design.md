## Context

See `proposal.md` for why three actionable hygiene items were surfaced by `/dependabot-updater` despite zero currently open GitHub Dependabot alerts.

## Goals / Non-Goals

**Goals:**

- Bring `cd frontend && npm audit` down to `0` vulnerabilities across all severities while staying on the Capacitor 7 native mobile toolchain.
- Eliminate the Vitest runtime mixed-version warning (`vitest@4.1.12` vs `@vitest/coverage-v8@4.1.11`) during coverage runs.
- Ensure `.github/tools/get_alerts.sh` never silently misses open Dependabot alerts beyond the first page of 30 mostly historical closed alerts.

**Non-Goals:**

- Upgrading `@capacitor/cli` to major version `8.x` or `9.x` (breaking Capacitor migration out of scope for `v1.3.0`).
- Modifying `.gitignore` behavior for `.alerts.json` (already excluded on line 40) or committing generated `.alerts.json` snapshots.

## Decisions

1. **Capacitor 7 Patch Bump + Targeted Overrides (`frontend/package.json`):**
   - Inspect `npm ls glob rimraf` after updating `@capacitor/cli` to `^7.6.11` (`7.6.x` latest Patch on Capacitor 7).
   - Add explicit `"glob": ">=14.0.2"` and `"rimraf": ">=6.1.4"` entries under `overrides` only if nested Capacitor or dev dependencies still pin vulnerable `glob@13.0.6` / `rimraf@6.1.3` ranges after lockfile regeneration, matching the existing override pattern (`hono`, `@hono/node-server`, `systeminformation`, `follow-redirects`, `minimatch`).
   - Rationale: preserves Capacitor 7 ABI stability for Android/iOS sideload CI while eliminating both moderate advisories cleanly.
2. **Exact Minor/Patch Alignment for Vitest Packages (`frontend/package.json`, `frontend/package-lock.json`):**
   - Align `vitest`, `@vitest/coverage-v8`, and `@vitest/browser` to the exact same resolved `4.1.x` version (either pinning exact patch or regenerating lockfile constraints consistently across all three packages) so `vitest` and `@vitest/coverage-v8` never drift across minor installs.
3. **Open-State Paginated Alert Script (`.github/tools/get_alerts.sh`):**
   - Default invocation fetches `/repos/sebastiankruk/iqoqo/dependabot/alerts?state=open&per_page=100` with `gh api --paginate` so historical `fixed`/`auto_dismissed` alerts cannot crowd out older open alerts on page 2+.
   - Provide an optional `--all` CLI flag to fetch all alert states (`per_page=100 --paginate`) when historical forensics are intentionally requested.
   - Alternative considered: keeping unfiltered output and asking callers to `jq` `.alerts.json` locally; rejected because default `gh api` stops at 30 items unless `--paginate` is set, meaning open alerts at position `31+` would be invisibly dropped.

## Risks / Trade-offs

- **Risk:** `overrides` forcing `rimraf >= 6.1.4` or `glob >= 14.0.2` changes CLI flags expected by `@capacitor/cli@7.6.11`. → **Mitigation:** Verify `cd frontend && npx cap --version`, `npm run lint`, `npm run type-check`, `npm run cap:build` (or mobile asset build check), and `npm run test:coverage` before committing.
- **Risk:** `gh api --paginate` emits concatenated JSON objects when piped directly into `--jq` across pages. → **Mitigation:** Verify `--jq` streaming behavior with `--paginate` (or normalize array output cleanly) and assert structure in `tests/bash/` with stubbed multi-page `gh` fixtures.
