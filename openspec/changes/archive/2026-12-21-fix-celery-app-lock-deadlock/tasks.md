## 1. Reproduce (tests first, non-prod only)

- [x] 1.1 Add pytest regression test: `ContextTask.get_app()` on clean state completes within timeout (fails on current code)
- [x] 1.2 Add pytest test: concurrent `get_app()` calls create exactly one app
- [x] 1.3 Add pytest test: >1000 rapid `GET /api/health` all return 200 (fails on current code); other endpoint still 429s

## 2. Fix

- [x] 2.1 Change `ContextTask._app_lock` to `threading.RLock()` in `app/core/celery_app.py` (preserve docstrings/comments)
- [x] 2.2 Exempt `api.health_check` from the limiter
- [x] 2.3 Run `make format-python` and `IQOQO_AI_MODE=1 make lint`

## 3. Verify outside prod

- [x] 3.1 Run `IQOQO_AI_MODE=1 make test-parallel` (only 2 unrelated mount-ACL bats failures remain, tracked in mount-acl-followup-hardening-v142)
- [x] 3.2 On dev/preview stack: trigger `refetch-cover`, confirm task succeeds quickly and containers become healthy (`make status STACK=preview`) (preview: worker ready, get_app ~8s no hang, 1200x /api/health all 200, task round-trip OK)
- [x] 3.3 Check OpenObserve: no `SoftTimeLimitExceeded` spans from the worker (preview OpenObserve: 2920 worker spans, none >60s, no SoftTimeLimit; only benign Redis EVALSHA NOSCRIPT errors)

## 4. Release and rollout

- [x] 4.1 Add `docs/CHANGELOG.md` entry for 1.4.2
- [x] 4.2 `make secret-scan`, commit (Conventional Commits), push `release/1.4.2` (secret-scan clean; pushed)
- [ ] 4.3 Deploy to prod, restart worker/beat/web, run covers recheck backfill, confirm in OpenObserve (DEFERRED: operator-run on prod after the 1.4.2 release; verify with make status + OpenObserve)
