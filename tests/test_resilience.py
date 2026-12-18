"""Tests for application startup resilience and Redis fallback behavior."""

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

from unittest.mock import MagicMock, patch

import redis.exceptions

from app import create_app
from app.config import Config


class TestConfig(Config):
    """Test configuration using in-memory SQLite and isolated settings."""

    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    TESTING = True
    WTF_CSRF_ENABLED = False


def test_redis_connection_failure_falls_back_to_memory():
    """Verify Flask gracefully falls back to memory:// and SimpleCache when Redis ping fails."""
    with patch("redis.Redis.from_url") as mock_from_url:
        mock_client = MagicMock()
        mock_client.ping.side_effect = redis.exceptions.ConnectionError("Connection refused")
        mock_from_url.return_value = mock_client

        app = create_app(
            config_class=TestConfig,
            config_override={
                "REDIS_URL": "redis://unreachable-redis:6379/0",
                "RATELIMIT_ENABLED": True,
            },
        )

        assert app.config["RATELIMIT_STORAGE_URI"] == "memory://"
        assert app.config["CACHE_TYPE"] == "SimpleCache"

        client = app.test_client()
        response = client.get("/api/health")
        assert response.status_code == 200


def test_redis_timeout_falls_back_to_memory():
    """Verify Flask falls back to in-memory caching and limiter on Redis timeout."""
    with patch("redis.Redis.from_url") as mock_from_url:
        mock_client = MagicMock()
        mock_client.ping.side_effect = redis.exceptions.TimeoutError("Connection timed out")
        mock_from_url.return_value = mock_client

        app = create_app(
            config_class=TestConfig,
            config_override={
                "REDIS_URL": "redis://slow-redis:6379/0",
                "RATELIMIT_ENABLED": True,
            },
        )

        assert app.config["RATELIMIT_STORAGE_URI"] == "memory://"
        assert app.config["CACHE_TYPE"] == "SimpleCache"


def test_redis_success_configures_redis_cache():
    """Verify Redis caching and limiter storage are configured when Redis ping succeeds."""
    test_redis_url = "redis://mocked-redis:6379/0"
    with patch("redis.Redis.from_url") as mock_from_url:
        mock_client = MagicMock()
        mock_client.ping.return_value = True
        mock_from_url.return_value = mock_client

        app = create_app(
            config_class=TestConfig,
            config_override={
                "REDIS_URL": test_redis_url,
            },
        )

        assert app.config["RATELIMIT_STORAGE_URI"] == test_redis_url
        assert app.config["CACHE_TYPE"] == "RedisCache"
        assert app.config["CACHE_REDIS_URL"] == test_redis_url
        from app.core.cache import cache

        with app.app_context():
            assert type(cache.cache).__name__ == "RedisCache"


def test_redis_missing_configures_memory_defaults():
    """Verify in-memory defaults are used when REDIS_URL is not set."""
    app = create_app(
        config_class=TestConfig,
        config_override={
            "REDIS_URL": None,
        },
    )

    assert app.config["RATELIMIT_STORAGE_URI"] == "memory://"
    assert app.config["CACHE_TYPE"] == "SimpleCache"


def test_read_only_maintenance_app_can_skip_startup_cover_cleanup():
    """CLI dry-runs can initialize Flask without mutating stuck-cover state."""
    with patch("app.utils.covers.cleanup_stuck_pending_covers") as cleanup:
        app = create_app(
            config_class=TestConfig,
            config_override={"SKIP_STARTUP_COVER_CLEANUP": True},
        )

    cleanup.assert_not_called()
    assert app.config["SKIP_STARTUP_COVER_CLEANUP"] is True


def test_redis_post_boot_outage_degrades_cache_and_locks():
    """Post-boot Redis errors in AppCache ops and locks degrade safely without crashing."""
    import threading

    from app.core.cache import AppCache

    local_cache = AppCache(config={"CACHE_TYPE": "SimpleCache"})
    broken_backend = MagicMock()
    broken_backend.get.side_effect = redis.exceptions.TimeoutError("Timed out")
    broken_backend.set.side_effect = redis.exceptions.ConnectionError("Connection lost")
    broken_backend.add.side_effect = redis.exceptions.ConnectionError("Connection lost")
    broken_backend.delete.side_effect = redis.exceptions.ConnectionError("Connection lost")
    broken_backend.delete_many.side_effect = redis.exceptions.ConnectionError("Connection lost")
    broken_backend.get_many.side_effect = redis.exceptions.ConnectionError("Connection lost")
    broken_backend.set_many.side_effect = redis.exceptions.ConnectionError("Connection lost")
    broken_backend.has.side_effect = redis.exceptions.ConnectionError("Connection lost")
    broken_backend.clear.side_effect = redis.exceptions.ConnectionError("Connection lost")

    mock_redis_client = MagicMock()
    mock_redis_lock = MagicMock()
    mock_redis_lock.acquire.side_effect = redis.exceptions.ConnectionError("Lock unreachable")
    mock_redis_client.lock.return_value = mock_redis_lock
    broken_backend._write_client = mock_redis_client

    app = create_app(config_class=TestConfig, config_override={"REDIS_URL": None})
    with app.app_context():
        local_cache.init_app(app, config={"CACHE_TYPE": "SimpleCache"})
        app.extensions["cache"][local_cache] = broken_backend

        assert local_cache.get("k") is None
        assert local_cache.set("k", "v") is False
        assert local_cache.add("k", "v") is False
        assert local_cache.delete("k") is False
        assert local_cache.delete_many("k1", "k2") == []
        assert local_cache.get_many("k1", "k2") == [None, None]
        assert local_cache.set_many({"k1": 1}) == []
        assert local_cache.has("k") is False
        assert local_cache.clear() is False

        # Fallback to local lock succeeds cleanly when Redis lock acquisition errors
        entered = False
        with local_cache.lock("resilience-lock-fallback", timeout=5):
            entered = True
        assert entered is True

        # try_lock skips gracefully when lock is already held locally
        with local_cache.try_lock("resilience-try-lock", timeout=5) as first_acquired:
            assert first_acquired is True
            # Acquire check from another thread sees contention without blocking
            results: list[bool] = []

            def _probe() -> None:
                with local_cache.try_lock("resilience-try-lock", timeout=5) as second_acquired:
                    results.append(second_acquired)

            worker = threading.Thread(target=_probe)
            worker.start()
            worker.join(timeout=2)
            assert results == [False]

        # Caller exceptions inside with lock() are never swallowed even if release fails
        working_lock = MagicMock()
        working_lock.acquire.return_value = True
        working_lock.release.side_effect = redis.exceptions.ConnectionError("Release failed")
        mock_redis_client.lock.return_value = working_lock
        try:
            with local_cache.lock("resilience-caller-error", timeout=5):
                raise RuntimeError("caller failure")
        except RuntimeError as exc:
            assert str(exc) == "caller failure"
        else:
            raise AssertionError("Expected caller RuntimeError to propagate")


def test_redis_fail_open_limiter_and_2s_timeouts():
    """Startup probe, EventSource pool, Cache, and Limiter use 2s timeouts and fail-open options."""
    from app.core.events import get_redis_pool

    test_redis_url = "redis://mocked-resilience:6379/0"
    with patch("redis.Redis.from_url") as mock_from_url:
        mock_client = MagicMock()
        mock_client.ping.return_value = True
        mock_from_url.return_value = mock_client

        app = create_app(
            config_class=TestConfig,
            config_override={"REDIS_URL": test_redis_url, "RATELIMIT_ENABLED": True},
        )

        # Startup probe, Limiter RedisStorage, and Flask-Caching RedisCache all receive 2s timeouts
        assert len(mock_from_url.call_args_list) == 3
        for call_obj in mock_from_url.call_args_list:
            assert call_obj.kwargs["socket_connect_timeout"] == 2
            assert call_obj.kwargs["socket_timeout"] == 2
        assert app.config["RATELIMIT_SWALLOW_ERRORS"] is True
        assert app.config["RATELIMIT_IN_MEMORY_FALLBACK_ENABLED"] is True
        assert app.config["RATELIMIT_STORAGE_OPTIONS"] == {"socket_connect_timeout": 2, "socket_timeout": 2}

        # Simulated post-boot limiter Redis outage fails open / falls back without 500
        mock_client.register_script.side_effect = redis.exceptions.ConnectionError("Valkey down")
        resp = app.test_client().get("/api/health")
        assert resp.status_code == 200

    with patch("redis.ConnectionPool.from_url") as mock_pool_from_url:
        mock_pool_from_url.return_value = MagicMock()
        get_redis_pool("redis://mocked-events:6379/0")
        mock_pool_from_url.assert_called_once_with(
            "redis://mocked-events:6379/0", max_connections=20, socket_connect_timeout=2, socket_timeout=2
        )
