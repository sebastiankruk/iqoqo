## Why

Post-CI multi-expert review of PR #483 (`release/1.4.4`, commit `febbc4ac`, 27/27 CI green) across `/code-reviewer`, `/ontologist-expert`, `/test-craftsman`, `/tech-comm-expert`, `/iqoqo-devops-sre-expert`, and `/security-auditor` surfaced **1 CRITICAL**, **3 HIGH**, and multiple **MODERATE/LOW** findings. Most notably, `scripts/restore.sh` extracts unallowlisted tar paths immediately before executing `scripts/ensure_mount_perms.sh` (arbitrary file overwrite / RCE on tampered archives), and `app/api/system.py` reads `Config.DEPLOY_TOKEN` / `os.environ` instead of `current_app.config["DEPLOY_TOKEN"]`, causing the new non-ASCII token regression test in `tests/test_celery_app_lock_deadlock.py` to pass vacuously.

## What Changes

- **Restore Archive Safety & DR Reliability (`scripts/restore.sh`)**:
  - Enforce strict relative path prefix allowlists on extracted asset archives (`app/static/`, `exports/`, `data/`), reject device nodes/FIFOs (`b*`, `c*`, `p*`), pass `--no-same-owner --no-same-permissions` (or extract via Python `tarfile` with `filter="data"`), and check parent target directories for symlinks before extraction.
  - Normalize `data/` recursively (skipping `keys`/`federation_keys`) in fallback mode, guard `data/keys` / `data/federation_keys` log lines with `! -L`, exit properly on `SIGINT`/`SIGTERM` traps (`130`/`143`), stop printing misleading `0700`/`0600` or `completed successfully` messages when permissions fall back to sticky `1777` or remain host-owned on non-root Linux without `setfacl`, fix broken `make ensure-mount-perms` hint when `ensure_mount_perms.sh` is missing, and make `FLASK_ENV` production guard case-insensitive.
- **Deploy Token Config & Drift Check Hardening (`app/api/system.py`, `app/core/telemetry.py`)**:
  - Read `current_app.config.get("DEPLOY_TOKEN") or os.environ.get("DEPLOY_TOKEN")` (or add `DEPLOY_TOKEN` to `Config`), extract shared `_wants_drift_check()` helper so `_is_plain_health_probe()` and `health_check()` cannot diverge, guard `isinstance(..., str)` and `UnicodeEncodeError` around UTF-8 encoding for `hmac.compare_digest()`, and consider redacting `HTTP_X_DEPLOY_TOKEN` in `app/core/telemetry.py`.
  - Document private-only Flask port / `ProxyFix` depth caveat for `?check_drift=1` rate limiting behind `Cloudflare -> nginx -> Flask`.
- **Installer & Mount Permission Hardening (`scripts/install.sh`, `scripts/pre_deploy_mounts.py`, `scripts/ensure_mount_perms.sh`)**:
  - Validate `BRANCH_OR_TAG` against `^[A-Za-z0-9._/-]+$` (rejecting `..`, leading `/`, `//`), verify SHA-256 checksum / pin for fetched helper scripts, assign `FETCHED_MOUNT_PERMS="${tmp}"` immediately after `mktemp` (closing signal-cleanup race), add `$# -ge 2` guards for `-d`/`-b`, drop redundant `*.pem` loop in root fallback, use explicit `chown -RP`, protect `*.pem` inside `data/` subdirs, and fix `docker compose` next-step hint to include `ENV_FILE=.env.prod --env-file .env.prod`.
  - Switch `scripts/pre_deploy_mounts.py` `app/static/uploads` fallback from `0o755` to execute-only `0o751` (and emit warning on non-zero `setfacl` exit), avoid silent `0o1777` fallback on `data/keys` & `data/federation_keys`, use `O_NOFOLLOW` + `fstat` + `fchmod`/`fchown` on `*.pem` files (closing symlink TOCTOU), guard `.env` and `.allegro_token.json` against symlinks, and log/skip non-regular files.
  - Add `--` end-of-options handling, `cd --`, explicit `chown -RP`, `--no-skip` usage documentation, and ACL mask preservation check (don't raise `mask` over pre-existing `group::r--` on key files) in `scripts/ensure_mount_perms.sh`.
- **Behavioral Test Depth (`tests/`)**:
  - Fix vacuous non-ASCII `X-Deploy-Token` test in `tests/test_celery_app_lock_deadlock.py` (assert valid token returns `200`, non-ASCII & non-matching return `401`, exact `29x401 + 6x429` boundary, `?check_drift=true|TRUE|yes|0|false` variants, missing/non-ASCII server `DEPLOY_TOKEN`, filter span by task name, check `"cache"` in cold-start tests).
  - Remove remaining global `Path.stat` monkeypatches and `# type: ignore[arg-type]` in `tests/test_pre_deploy_mounts.py`; test root `app/static/uploads` traversal, `u:10001:rx,m::rx` ACL spec, `oserror` stderr warning, `*.pem` dir with `setfacl`, and literal `'` quoting.
  - Expand `tests/bash/install_sh.bats` (`SIGINT`/`SIGTERM` trap tests, symlink guards in `data/` & `*.pem`, non-empty `chown_log` check, remove dead `empty_helper`), `tests/bash/cloud_backup.bats` (root vs non-root vs non-Linux fallbacks, non-`0700` separate symlink targets, strict `getfacl -nc` check, path-allowlist rejection tests), `tests/bash/ensure_mount_perms.bats` (literal `'` path, `--`, `-f`, `--force=1`), `tests/bash/iqoqo_status.bats` (stub `uname`/`id` instead of skipping), and `tests/bash/scripts_syntax.bats` (add remaining 6 scripts).
- **Spec, Documentation & Ontology Alignment**:
  - Reconcile `openspec/specs/health-endpoint-rate-limit-exemption/spec.md` with `openspec/specs/release-review-followups/spec.md` (`?check_drift=1` rate-limited, plain probes exempt).
  - Fix misleading `restore.sh --force` wording in `docs/CHANGELOG.md` and `openspec/specs/release-review-followups/spec.md` (flag belongs to `scripts/ensure_mount_perms.sh`).
  - Update `README.md:102` stale `1.4.3` CLI wheel URL to `1.4.4`, fix `docs/BACKUPS.md:241-247` feedback screenshot path drift (`app/static/feedback_screenshots/` vs `cloud_backup.sh` `ASSET_PATHS`), and note `12-deployment-contract-backup-dr.svg` regeneration deltas for the human (never hand-edit SVG markup).
  - Backlog / separate cleanup: fix dangling `:MediaCategoryBook` / `:MediaCategoryMagazine` IRIs in `docs/ontology/taxonomy.ttl:407-416`, add `owl:versionInfo` to `docs/ontology/iqoqo.ttl`, align untracked `.context/notes/docs/architecture/{05,08,09,11}.svg` headers, and refresh stale persona versions in `.agent/skills/*/SKILL.md`.

## Capabilities

### New Capabilities

- `restore-archive-allowlist`: Strict tar extraction allowlist, special-file rejection, `--no-same-owner --no-same-permissions`, symlink parent checks, and honest DR permission reporting for `scripts/restore.sh`.

### Modified Capabilities

- `health-endpoint-rate-limit-exemption`: Narrow unconditional exemption to plain liveness probes so `?check_drift=1` stays rate-limited, and read `DEPLOY_TOKEN` from `current_app.config` / env safely.
- `release-review-followups`: Clarify `ensure_mount_perms.sh --force` wording (vs `restore.sh`), tighten `install.sh` ref validation & trap race, and close test-depth gaps discovered during PR #483 review.

## Impact

- Security & DR: `scripts/restore.sh`, `scripts/install.sh`, `scripts/pre_deploy_mounts.py`, `scripts/ensure_mount_perms.sh`, `scripts/cloud_backup.sh` (decide whether `feedback_screenshots` belongs in `ASSET_PATHS`), `app/api/system.py`, `app/core/telemetry.py`.
- Tests: `tests/test_celery_app_lock_deadlock.py`, `tests/test_pre_deploy_mounts.py`, `tests/bash/{cloud_backup,install_sh,ensure_mount_perms,iqoqo_status,scripts_syntax,clone}.bats`.
- Docs & Specs: `README.md`, `docs/BACKUPS.md`, `docs/DEPLOYMENT.md`, `docs/INSTALL.md`, `docs/CHANGELOG.md`, `openspec/specs/{health-endpoint-rate-limit-exemption,release-review-followups}/spec.md`, human SVG regeneration note for `docs/images/architecture/12-deployment-contract-backup-dr.svg`.
- Ontology backlog (optional): `docs/ontology/taxonomy.ttl`, `docs/ontology/iqoqo.ttl`.
