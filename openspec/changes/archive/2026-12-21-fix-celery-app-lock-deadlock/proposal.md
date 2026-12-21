## Why

After upgrading to 1.4.1, every Celery task in the worker hangs until the 540 s soft time limit. Cover fetch, "refetch cover" (API returns 202 and nothing happens), new-item cover fetch, FTS reindex, taxonomy refresh and token purge all fail. Items and manifestations are left without covers. OpenObserve traces show the stack: `ContextTask.get_app()` takes `ContextTask._app_lock` (a non-reentrant `threading.Lock`), calls `create_app()`, which calls `init_celery()`, which takes the same lock again, so the worker deadlocks on itself.

Separately, `iqoqo-web-1` and nginx report `unhealthy` because `/api/health` is rate-limited (`1000/hour` per IP) and the container healthchecks consume the quota, so probes get HTTP 429.

The fix must be developed and verified outside the production stack (dev/preview), on branch `release/1.4.2`.

## What Changes

- Make `ContextTask._app_lock` reentrant (`threading.RLock`) so `create_app()` → `init_celery()` can run inside `get_app()` without deadlock.
- Add a regression test that reproduces the deadlock (worker process with no app context calls `get_app()`) and fails on the current code.
- Exempt `api.health_check` from the Flask-Limiter default limits so container probes never receive 429.
- Verify in a non-prod stack (dev or preview clone) that a cover refetch task completes, then roll out to prod and run the "covers" recheck plugin to backfill missing covers.
- Add a `docs/CHANGELOG.md` entry for 1.4.2.

## Capabilities

### New Capabilities

- `celery-worker-app-context`: Celery tasks obtain the Flask application context without deadlocking, including on first task in a fresh worker process.
- `health-endpoint-rate-limit-exemption`: the liveness/health endpoint is never rate-limited, so orchestrator healthchecks stay green.

### Modified Capabilities

<!-- None: no existing requirement text changes; both behaviours are added as new requirements. -->

## Impact

- Code: `app/core/celery_app.py` (lock type), `app/api/` health route / limiter config.
- Tests: new pytest regression tests for both behaviours.
- Ops: worker restart on deploy; one-off covers recheck backfill. No schema migration, no API contract change.
- Risk: low. Verification is done on dev/preview only before prod rollout.
