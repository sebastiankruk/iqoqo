## Context

Post-implementation audits after shipping `C188`, `C190`, and `C189` onto `release/1.4.0` found:
1. Open Dependabot Alert `#380` (`vite >= 8.3.0 < 8.3.7`, critical) + `npm audit` `semver` (`GHSA-rfgr-cjwv-66j6`, moderate) in `frontend/package-lock.json`.
2. Python `pip list --outdated` shows only major upstream bumps (`SQLAlchemy 2.1`, `redis 8.x`, `starlette 1.x`, `websockets 17.x`, `python-dateutil 4.x`) and routine non-security minor updates; `celery[redis]==5.6.*` requires `redis<7`, so major Python upgrades are intentionally deferred and reported.
3. QA gaps: `SeriesNavigationBar` integration inside `ManifestationDetailClient` (`/manifestation/[id]`) and `ItemPageClient` (`/item/[id]`), plus series media-bucket separation tests (`Foundation` book vs `Foundation` video) and error-path assertions.
4. Docs (`CHANGELOG.md`, `ARCHITECTURE.md`, `API.md`, `SEMANTIC_WEB.md`, `SECURITY.md`, `.context/notes/docs/docs-iqoqo-architecture-blueprints.md`) still end at `v1.3.x` / lack `C188`–`C190` + `v133` hardening details, and 8 SVG blueprints (`01`, `02`, `03`, `04`, `06`, `07`, `10`, `12`) have documented deltas for human regeneration.

## Decisions

1. **Targeted Scoped NPM Overrides + Lockfile Update:** Pin `"vite": ">=8.3.7"` in `frontend/package.json` `overrides` and check whether `"eslint-plugin-import>semver"` / `"@babel/helper-compilation-targets>semver"` can upgrade cleanly or accept scoped v6/v7 resolution cleanly via `npm update`. Never force-break `eslint-plugin-import` (`^6.3.0` semver v6 API vs v7 if incompatible — verify `npm run lint` + `vitest`!).
2. **Zero Direct SVG Edits (`tech-comm-expert`):** Update Markdown prose and blueprint tables only; catalog exact per-diagram deltas in `.context/notes/docs/docs-iqoqo-architecture-blueprints.md` and report them in the final response.
