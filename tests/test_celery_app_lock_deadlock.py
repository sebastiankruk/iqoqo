# Copyright (C) 2026 Sebastian Ryszard Kruk (dev@kruk.me)
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU Affero General Public License as published
# by the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU Affero General Public License for more details.
#
# You should have received a copy of the GNU Affero General Public License
# along with this program.  If not, see <https://www.gnu.org/licenses/>
#
"""Regression tests for the Celery app-lock deadlock and health rate-limit exemption."""

import threading

import pytest

from app import create_app
from app.core.celery_app import ContextTask

JOIN_TIMEOUT_SECONDS = 20


@pytest.fixture
def clean_context_task():
    """Reset ContextTask class state so get_app() runs the cold-start path."""
    original = ContextTask._flask_app
    ContextTask._flask_app = None
    try:
        yield
    finally:
        ContextTask._flask_app = original


def _run_get_app(results: list, index: int) -> None:
    results[index] = ContextTask.get_app()


def test_get_app_cold_start_does_not_deadlock(clean_context_task):
    """First get_app() in a fresh worker (no app context) must finish, not hang."""
    results: list = [None]
    thread = threading.Thread(target=_run_get_app, args=(results, 0), daemon=True)
    thread.start()
    thread.join(JOIN_TIMEOUT_SECONDS)
    assert not thread.is_alive(), "get_app() deadlocked on ContextTask._app_lock"
    assert results[0] is not None


def test_concurrent_get_app_creates_single_app(clean_context_task):
    """Concurrent cold-start calls must all observe the same app instance."""
    count = 4
    results: list = [None] * count
    threads = [threading.Thread(target=_run_get_app, args=(results, i), daemon=True) for i in range(count)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(JOIN_TIMEOUT_SECONDS)
    assert not any(t.is_alive() for t in threads), "get_app() deadlocked"
    assert all(r is not None for r in results)
    assert len({id(r) for r in results}) == 1


def test_health_endpoint_is_exempt_from_rate_limit():
    """Probes must never get 429, while other endpoints remain rate-limited."""
    app = create_app(
        config_override={
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
            "SQLALCHEMY_ENGINE_OPTIONS": {},
            "RATELIMIT_ENABLED": True,
            "RATELIMIT_STORAGE_URI": "memory://",
            "REDIS_URL": None,
        }
    )
    from app.core.limiter import limiter

    @app.route("/__limited_probe")
    @limiter.limit("2 per hour")
    def _limited_probe():
        return "ok"

    client = app.test_client()

    # Behavioral: health stays 200 far beyond a tight limit.
    health = [client.get("/api/health").status_code for _ in range(30)]
    assert health == [200] * 30

    # Other endpoints still rate-limit (spec scenario).
    limited = [client.get("/__limited_probe").status_code for _ in range(5)]
    assert limited[:2] == [200, 200]
    assert 429 in limited

    # Structural: the view is explicitly exempt from limiter checks.
    assert any(name.endswith(".health_check") for name in limiter._route_exemptions)
