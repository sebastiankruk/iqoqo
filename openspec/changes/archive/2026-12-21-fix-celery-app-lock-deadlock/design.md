## Context

`ContextTask` (`app/core/celery_app.py`) lazily builds the Flask app in a worker process via `get_app()`, guarded by `_app_lock = threading.Lock()`. `create_app()` ends by calling `init_celery(app)`, which also does `with ContextTask._app_lock:`. Because `Lock` is not reentrant, the first task in a fresh worker process blocks forever on the lock it already holds, until `SoftTimeLimitExceeded` (540 s). Evidence: OpenObserve trace `iqoqo-celery-worker`, span `run/app.core.tasks.purge_expired_account_tokens`, stack `get_app` → `create_app` → `init_celery` → `soft_timeout_sighandler`.

The healthcheck `GET /api/health` shares the Flask-Limiter default (`1000/hour`, per IP) with real traffic, so container probes (every ~5–10 s from 127.0.0.1) exhaust it and receive 429.

Production must not be used as the test bed.

## Goals / Non-Goals

**Goals:**

- First task in a fresh worker process builds the app and runs.
- Health endpoint always answers 200 when the API is alive.
- Reproduce both defects in tests before fixing; verify on dev/preview before prod.

**Non-Goals:**

- Redesigning Celery app bootstrapping.
- Restoring the OpenObserve `logs` stream ingestion (stopped ~Dec 8; tracked separately).
- Changing task time limits.

## Decisions

- **`threading.RLock` for `_app_lock`** over restructuring `init_celery` to skip the lock. Minimal, keeps double-checked locking, and is safe if `create_app()` is re-entered on the same thread. Alternative (remove lock in `init_celery`) leaves a latent race when a Flask-hosted `create_app` runs concurrently with `get_app`.
- **Regression test** runs `ContextTask.get_app()` with a clean class state (`_flask_app = None`, no app context) in a thread with a join timeout (e.g. 20 s); the test fails if the thread is still alive. It must fail on the current code first.
- **Health exemption** via `@limiter.exempt` on the health view, over raising the limit. Probes are cheap, unauthenticated and must never be throttled. Test asserts >N rapid calls all return 200.
- **Non-prod verification**: run `make` dev/preview stack (`make status STACK=preview`), trigger `POST /api/manifestations/<id>/refetch-cover`, confirm the Celery task succeeds in OpenObserve (no `SoftTimeLimitExceeded`, task duration seconds not 540 s). Only then tag and roll out to prod.

## Risks / Trade-offs

- [RLock hides future accidental recursion] → Regression test guards the boot path.
- [Exempting health from limiter enables unauthenticated probe flood] → Endpoint is a trivial check; nginx edge limits still apply.
- [Prod worker keeps stale hung processes] → Restart worker and beat containers after deploy.
- [Backlog of missing covers] → Run the "covers" recheck plugin (curator/Admin/CLI) after rollout.

## Migration Plan

1. Implement on `release/1.4.2` with failing tests first.
2. Verify on dev/preview stack as above.
3. Deploy to prod; `docker compose restart worker celery-beat web`.
4. Run covers recheck; watch OpenObserve for task spans < 540 s.
5. Rollback: redeploy v1.4.1 image (no data/schema changes).
