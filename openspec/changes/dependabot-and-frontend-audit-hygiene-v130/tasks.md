## 1. Frontend Dependency & Vitest Alignment (`frontend/`)

- [x] 1.1 Update `@capacitor/cli` to `^7.6.11` (adding targeted `glob` / `rimraf` overrides only if needed after inspecting `npm ls glob rimraf`), align `vitest`, `@vitest/coverage-v8`, and `@vitest/browser` to identical `4.1.x` versions, and regenerate `frontend/package-lock.json`; verify `cd frontend && npm audit` reports `0` vulnerabilities and `npx vitest run --coverage` emits no mixed-version warning
- [x] 1.2 Verify Capacitor CLI and frontend build compatibility (`cd frontend && npx cap --version`, `npm run lint`, `npm run type-check`)

## 2. Alert Script Hardening & Tests (`.github/tools/`, `tests/bash/`)

- [x] 2.1 Update `.github/tools/get_alerts.sh` to query `/repos/sebastiankruk/iqoqo/dependabot/alerts?state=open&per_page=100` with `--paginate` by default (plus `--all` opt-in for closed alerts) and keep `.alerts.json` gitignored
- [x] 2.2 Add BATS unit tests in `tests/bash/` mocking `gh` to verify default open-state query params, `--paginate`, `--all` handling, and JSON formatting; verify with `IQOQO_AI_MODE=1 make test-stream-tooling`

## 3. Release Notes & Full Verification

- [x] 3.1 Update `docs/CHANGELOG.md` and run `IQOQO_AI_MODE=1 make secret-scan`, `IQOQO_AI_MODE=1 make lint`, and `IQOQO_AI_MODE=1 make test-parallel` to confirm zero errors
