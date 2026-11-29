## Why

Post-`v1.3.0` `/dependabot-updater` audit verified `0` open GitHub Dependabot alerts, `0` root `npm audit` findings, and `0` known vulnerabilities in `requirements.txt`, yet uncovered three concrete dependency and security-tooling defects on `release/1.3.0`: two moderate `npm audit` vulnerabilities in `frontend` (`glob` and `rimraf` under `@capacitor/cli`), version skew between `vitest` and `@vitest/coverage-v8`, and a pagination/state-filter bug in `.github/tools/get_alerts.sh` (`C181` — target `v1.3.0`).

## What Changes

- Upgrade `@capacitor/cli` from `^7.6.10` to `^7.6.11` (and update `overrides` / `frontend/package-lock.json` for `glob >= 14.0.2` and `rimraf >= 6.1.4` where needed) so `cd frontend && npm audit` reports `0` vulnerabilities without breaking Capacitor 7 mobile builds.
- Pin `vitest` and `@vitest/coverage-v8` (and `@vitest/browser`) in `frontend/package.json` and `frontend/package-lock.json` to matching `4.1.x` versions so `vitest run --coverage` runs cleanly without mixed-version warnings.
- Fix `.github/tools/get_alerts.sh` to filter `?state=open&per_page=100` with `--paginate` by default (adding an explicit `--all` flag for historical alerts) and cover it with a mocked BATS unit test in `tests/bash/`.

## Capabilities

### New Capabilities

- `dependabot-and-frontend-audit-hygiene`: Zero-vulnerability frontend dependency lockfile hygiene, aligned Vitest coverage tooling versions, and paginated open-state GitHub Dependabot alert fetching.

### Modified Capabilities

<!-- None -->

## Impact

- Frontend manifests: `frontend/package.json`, `frontend/package-lock.json`
- Tooling & tests: `.github/tools/get_alerts.sh`, `tests/bash/get_alerts.bats` (or equivalent BATS suite)
- Release documentation: `docs/CHANGELOG.md`
