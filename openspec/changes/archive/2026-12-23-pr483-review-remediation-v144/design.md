## Context

See `proposal.md` for motivation and full 6-reviewer audit summary of PR #483 (`release/1.4.4`, commit `febbc4ac`). All 27 GitHub CI checks are green on PR #483; this follow-up change addresses the real security, correctness, DR reliability, test-validity, and docs/spec-drift gaps found post-CI.

## Goals / Non-Goals

**Goals:**
- Close the `scripts/restore.sh` arbitrary file overwrite / RCE vector on tampered backup archives.
- Make `app/api/system.py` read `current_app.config.get("DEPLOY_TOKEN")` so app config overrides work and tests genuinely exercise `hmac.compare_digest()`.
- Eliminate symlink TOCTOU races and overly permissive `0o755`/`0o1777` fallbacks in `scripts/pre_deploy_mounts.py` and `scripts/install.sh`.
- Reconcile conflicting specs, misleading `restore.sh --force` wording, stale `README.md` CLI URL, and `docs/BACKUPS.md` feedback screenshot path drift.
- Close remaining behavioral test gaps without global `Path.stat` monkeypatches or `# type: ignore` comments.

**Non-Goals:**
- Editing or redrawing `.svg` diagram markup directly (follow `tech-comm-expert` rule: document deltas for the human to regenerate `docs/images/architecture/12-deployment-contract-backup-dr.svg`).
- Changing FRBR/FRBRoo domain models or database schema.

## Decisions

### Decision 1: Strict Path Allowlist + Safe Tar Extraction in `scripts/restore.sh`
- Validate top-level and asset archives rejecting leading `/`, `..`, symlinks (`l*`), hardlinks (`h*`), block/char devices (`b*`, `c*`), and FIFOs (`p*`).
- For nested asset tarballs extracted into `${PROJECT_ROOT}`, allow only members under `app/static/`, `exports/`, or `data/`.
- Pass `--no-same-owner --no-same-permissions` on both top-level and asset extractions, and check parent directories along target paths for symlinks before extraction (or extract via Python `tarfile` with `filter="data"`).
- **Alternative considered:** Relying solely on `umask 077` and `..` checks — rejected because GNU `tar` restores mode bits as root and permits overwriting `scripts/ensure_mount_perms.sh` right before `restore.sh` runs it.

### Decision 2: `current_app.config.get("DEPLOY_TOKEN")` + Shared `_wants_drift_check()`
- Resolve `expected_token = current_app.config.get("DEPLOY_TOKEN") or os.environ.get("DEPLOY_TOKEN")` (and optionally add `DEPLOY_TOKEN` to `Config`).
- Check `isinstance(deploy_token, str) and isinstance(expected_token, str)` and catch `UnicodeEncodeError` around `.encode("utf-8")` so surrogate env bytes fail closed with HTTP `401`.
- Extract `_wants_drift_check()` reused by both `_is_plain_health_probe()` and `health_check()` so parsing cannot drift.

### Decision 3: `O_NOFOLLOW` + `0o751` Traversal + Ref Validation
- In `scripts/pre_deploy_mounts.py`, open `*.pem` files with `os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK`, check `stat.S_ISREG(os.fstat(fd).st_mode)`, then call `os.fchmod(fd, 0o600)` (and `os.fchown` for root). Fall back `app/static/uploads` to execute-only `0o751` (not `0o755`) and emit a warning on non-zero `setfacl` exit too. Refuse silent `0o1777` fallback on `data/keys` and `data/federation_keys` (require `acl` package or root chown — confirm preference with user before applying).
- In `scripts/install.sh`, validate `BRANCH_OR_TAG` against `^[A-Za-z0-9._/-]+$` rejecting `..`, leading `/`, and `//`. Assign `FETCHED_MOUNT_PERMS="${tmp}"` right after `mktemp` so signals during `curl` never leak temp files.

### Decision 4: Decision Point on `feedback_screenshots` Backups
- `app/utils/covers.py:52` stores feedback screenshots in `app/static/feedback_screenshots/`, whereas `scripts/cloud_backup.sh:447` `ASSET_PATHS` omits it (and `docs/BACKUPS.md:241-247` incorrectly says `./app/static/gallery/`). User to decide whether to add `app/static/feedback_screenshots` to `ASSET_PATHS` or update docs to reflect exclusion.

## Risks / Trade-offs

- **[Risk] Rejecting `0o1777` fallback on `data/keys` / `data/federation_keys` breaks non-root Linux hosts without `acl`** → Mitigation: clear actionable error (`sudo apt-get install -y acl` or run as root) rather than making private RSA key directories world-traversable; confirm with user before changing behavior.
- **[Risk] `restore.sh` failing closed on non-root Linux without `setfacl`** → Mitigation: warn loudly and exit non-zero (or require `--allow-partial-perms`) so automated DR checks never report false green.
- **[Risk] Existing backups containing legacy unexpected paths could fail allowlist check** → Mitigation: log the exact offending archive member path clearly.

## Open Questions

1. Should `data/keys` & `data/federation_keys` refuse `0o1777` fallback on Linux hosts without `setfacl` (fail closed requiring `acl` package or root)?
2. Should `scripts/cloud_backup.sh` add `app/static/feedback_screenshots` to `ASSET_PATHS` to match `docs/BACKUPS.md` and `12-deployment-contract-backup-dr.svg`, or update docs to reflect it is excluded?
3. Should the low-severity ontology backlog items (`docs/ontology/taxonomy.ttl` dangling `:MediaCategoryBook` / `:MediaCategoryMagazine` IRIs, `owl:versionInfo` in `iqoqo.ttl`, stale `.agent/skills/*/SKILL.md` persona versions) be bundled here or kept in a separate cleanup PR?
