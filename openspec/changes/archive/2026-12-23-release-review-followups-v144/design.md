## Context

During the `v1.4.2` pre-merge audit (`release/1.4.2`, PR #481), all critical gates passed (`0 CRITICAL` across `/code-reviewer`, `/tech-comm-expert`, `/test-craftsman`), leaving focused hardening, test-depth, and documentation polish items intentionally deferred to **`v1.4.4`** to keep `v1.4.2` minimal.

## Goals / Non-Goals

**Goals:**
- Close the latent `?check_drift=1` limiter exemption / non-ASCII `compare_digest` 500 edge case.
- Eliminate the early `ContextTask._flask_app` publication window inside `create_app()`.
- Tighten `scripts/install.sh` offline fallback, temp-file cleanup, and minor shell/Python edge cases.
- Replace grep-only and under-threshold tests with deterministic behavioral coverage.
- Align remaining docs and scratch SVG AGPL headers.

**Non-Goals:**
- Changing the `GET /api/health` JSON contract (`{status, service, version, api_version}`).
- Altering container runtime UID (`10001`) or breaking `v1.4.1`/`v1.4.2` deployment contracts.

## Decisions

### Decision 1: Split or Conditionally Limit `?check_drift=1`
- Prefer checking `request.args.get("check_drift")` (or a dedicated `/api/system/drift` route if compatible with callers) so only plain liveness probes are exempt from Flask-Limiter. Always `.encode("utf-8")` both arguments to `hmac.compare_digest()`.

### Decision 2: Move `init_celery(app)` to End of `create_app()`
- Ensure `limiter.init_app`, `cache.init_app`, and all `register_blueprint(...)` calls finish before `ContextTask._flask_app` is assigned inside `init_celery(app)`.

### Decision 3: `trap`-Guarded Temp File & Mode Parity in `scripts/install.sh`
- Track `FETCHED_MOUNT_PERMS` with a cleanup `trap` (preserving caller's exit status) and align the root offline fallback with `ensure_mount_perms.sh` modes + symlink skips.

### Decision 4: Deterministic Behavioral Tests
- Use `threading.Barrier` + thread error queue in `test_celery_app_lock_deadlock.py`.
- Lower the Flask-Limiter default limit in the test fixture (or send `>1000` requests) so removing `@limiter.exempt` causes a real HTTP 429 failure.
- Replace grep-only assertions in `cloud_backup.bats:1008-1017` with executable temp-dir fixtures covering `umask 077` files, `exports/`, and symlinks.

## Risks / Trade-offs

- **[Risk] Moving `init_celery(app)` later in `create_app()` could affect a blueprint reading `celery` at import/registration time** → Mitigation: audit all `app/__init__.py` calls after line 230 and run full backend/worker suite.
- **[Risk] Changing `?check_drift=1` route path could break external deploy monitors** → Mitigation: keep `?check_drift=1` working at `/api/health` (just non-exempt via conditional limit or decorator) rather than removing the query param.
