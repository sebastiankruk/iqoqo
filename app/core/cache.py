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
"""Cache configuration."""

import logging
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any, TypeVar

from flask_caching import Cache
from redis.exceptions import RedisError

_logger = logging.getLogger(__name__)
_T = TypeVar("_T")

_local_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()


def _get_local_lock(name: str) -> threading.Lock:
    with _locks_guard:
        if name not in _local_locks:
            _local_locks[name] = threading.Lock()
        return _local_locks[name]


class AppCache(Cache):
    """Custom Cache class with graceful Redis outage fallback and distributed/local locks."""

    def _with_fallback(self, operation: str, default: _T, fn: Callable[[], _T]) -> _T:
        """Execute a cache operation and degrade to `default` if Redis errors post-boot."""
        try:
            return fn()
        except (RedisError, OSError) as exc:
            _logger.warning("Cache %s failed (%s); degrading cleanly", operation, exc)
            return default

    def get(self, *args: Any, **kwargs: Any) -> Any:
        """Fetch a value from cache, returning None on transient backend errors."""
        return self._with_fallback("get", None, lambda: super(AppCache, self).get(*args, **kwargs))

    def set(self, *args: Any, **kwargs: Any) -> bool | None:
        """Store a value in cache, returning False on transient backend errors."""
        return self._with_fallback("set", False, lambda: super(AppCache, self).set(*args, **kwargs))

    def add(self, *args: Any, **kwargs: Any) -> bool:
        """Add a value to cache if absent, returning False on transient backend errors."""
        return self._with_fallback("add", False, lambda: super(AppCache, self).add(*args, **kwargs))

    def delete(self, *args: Any, **kwargs: Any) -> bool:
        """Delete a key from cache, returning False on transient backend errors."""
        return self._with_fallback("delete", False, lambda: super(AppCache, self).delete(*args, **kwargs))

    def delete_many(self, *args: Any, **kwargs: Any) -> list[str]:
        """Delete multiple keys from cache, returning [] on transient backend errors."""
        return self._with_fallback("delete_many", [], lambda: super(AppCache, self).delete_many(*args, **kwargs))

    def get_many(self, *args: Any, **kwargs: Any) -> list[Any]:
        """Fetch multiple keys from cache, returning misses on transient backend errors."""
        return self._with_fallback("get_many", [None] * len(args), lambda: super(AppCache, self).get_many(*args, **kwargs))

    def set_many(self, *args: Any, **kwargs: Any) -> list[Any]:
        """Store multiple values in cache, returning [] on transient backend errors."""
        return self._with_fallback("set_many", [], lambda: super(AppCache, self).set_many(*args, **kwargs))

    def has(self, *args: Any, **kwargs: Any) -> bool:
        """Check whether a cache key exists, returning False on transient backend errors."""
        return self._with_fallback("has", False, lambda: super(AppCache, self).has(*args, **kwargs))

    def clear(self) -> bool:
        """Clear cache entries, returning False on transient backend errors."""
        return self._with_fallback("clear", False, lambda: super(AppCache, self).clear())

    def _get_redis_client(self) -> Any:
        try:
            backend = getattr(self, "cache", None)
            return getattr(backend, "_write_client", None) or getattr(backend, "_client", None)
        except (AttributeError, RuntimeError):
            return None

    @staticmethod
    def _release_redis_lock(redis_lock: Any, name: str) -> None:
        try:
            redis_lock.release()
        except (RedisError, OSError) as exc:
            _logger.warning("Redis lock release failed for %s (%s)", name, exc)

    @contextmanager
    def lock(self, name: str, timeout: int = 30) -> Iterator[None]:
        """Acquire a distributed lock via Redis if available, else fallback to a local lock."""
        client = self._get_redis_client()
        redis_lock = None
        if client and hasattr(client, "lock"):
            try:
                candidate = client.lock(name, timeout=timeout)
                if candidate.acquire(blocking=True):
                    redis_lock = candidate
            except (RedisError, OSError) as exc:
                _logger.warning("Redis lock acquire failed for %s (%s); falling back to local lock", name, exc)
                redis_lock = None

        if redis_lock is not None:
            try:
                yield
            finally:
                self._release_redis_lock(redis_lock, name)
            return

        with _get_local_lock(name):
            yield

    @contextmanager
    def try_lock(self, name: str, timeout: int = 30) -> Iterator[bool]:
        """Try to acquire a distributed or local lock without blocking; yield acquired status."""
        client = self._get_redis_client()
        redis_lock = None
        if client and hasattr(client, "lock"):
            try:
                candidate = client.lock(name, timeout=timeout)
                if not candidate.acquire(blocking=False):
                    yield False
                    return
                redis_lock = candidate
            except (RedisError, OSError) as exc:
                _logger.warning("Redis non-blocking lock failed for %s (%s); falling back to local lock", name, exc)
                redis_lock = None

        if redis_lock is not None:
            try:
                yield True
            finally:
                self._release_redis_lock(redis_lock, name)
            return

        local = _get_local_lock(name)
        if not local.acquire(blocking=False):
            yield False
            return
        try:
            yield True
        finally:
            local.release()


cache = AppCache(config={"CACHE_TYPE": "SimpleCache"})  # Default to memory, but app init will override with Redis
