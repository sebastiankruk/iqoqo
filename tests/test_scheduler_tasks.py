"""Tests for scheduler and async task components."""

# Copyright (C) 2026 Sebastian Ryszard Kruk (dev@kruk.me)
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU Affero General Public License as published
# by the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.

from app.core.scheduler import scheduler
from app.core.tasks import submit_task


def dummy_task(x, y):
    """Simple task for testing the executor."""
    return x + y


# ThreadPoolExecutor was replaced by Celery. Async execution is tested in test_tasks_celery.py.


def test_scheduler_initialized(app):
    """Verify that APScheduler is running and cover_cleanup_watchdog is registered."""
    # Ensure scheduler is initialized for this test despite being in TESTING mode
    from app.core.scheduler import init_scheduler

    app.config["SCHEDULER_AUTOSTART"] = True
    try:
        init_scheduler(app)

        assert scheduler.running is True
        job = scheduler.get_job("cover_cleanup_watchdog")
        assert job is not None
        assert job.trigger is not None
    finally:
        if scheduler.running:
            scheduler.shutdown(wait=False)


def test_scheduler_watchdogs_respect_distributed_lock(app, monkeypatch):
    """Scheduled watchdogs skip work when cache.try_lock reports the lock is held."""
    from contextlib import contextmanager

    from app.core import cache as cache_mod
    from app.core import scheduler as sched_mod

    @contextmanager
    def busy_lock(*args, **kwargs):
        yield False

    cover_calls = {"n": 0}
    probe_calls = {"n": 0}

    monkeypatch.setattr(sched_mod.scheduler, "app", app, raising=False)
    monkeypatch.setattr(cache_mod.cache, "try_lock", busy_lock)
    monkeypatch.setattr(
        "app.utils.covers.cleanup_stuck_pending_covers", lambda **kw: cover_calls.__setitem__("n", cover_calls["n"] + 1) or 0
    )
    monkeypatch.setattr(
        "app.core.federation_discovery.probe_registered_instances",
        lambda: probe_calls.__setitem__("n", probe_calls["n"] + 1),
    )

    sched_mod.run_scheduled_cover_cleanup()
    sched_mod.run_scheduled_federation_health_probes()

    assert cover_calls["n"] == 0
    assert probe_calls["n"] == 0
