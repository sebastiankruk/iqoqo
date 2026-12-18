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
# along with this program.  If not, see <https://www.gnu.org/licenses/>.
#
"""Server-Sent Events (SSE) transition event stream.

Provides real-time updates for entity transitions and background
FTS reindexing so frontend caches can be invalidated reactively without polling.
"""

from __future__ import annotations

import json
import logging
import math
import threading
from collections.abc import Generator

from flask import Blueprint, Response, current_app, g, jsonify, request, stream_with_context

from app.api.decorators import require_auth
from app.core.events import subscribe_events
from app.core.limiter import limiter

logger = logging.getLogger(__name__)

events_bp = Blueprint("events", __name__, url_prefix="/api/v1/events")

_DEFAULT_MAX_SSE_PER_USER = 5
_DEFAULT_MAX_SSE_TOTAL = 100
_sse_lock = threading.Lock()
_active_sse_total = 0
_active_sse_by_user: dict[str, int] = {}


def _try_acquire_sse_slot(user_key: str, max_per_user: int, max_total: int) -> bool:
    """Reserve a bounded SSE stream slot per user and globally."""
    global _active_sse_total
    with _sse_lock:
        if _active_sse_total >= max_total:
            return False
        if _active_sse_by_user.get(user_key, 0) >= max_per_user:
            return False
        _active_sse_total += 1
        _active_sse_by_user[user_key] = _active_sse_by_user.get(user_key, 0) + 1
        return True


def _release_sse_slot(user_key: str) -> None:
    """Release a reserved SSE stream slot safely."""
    global _active_sse_total
    with _sse_lock:
        if _active_sse_total > 0:
            _active_sse_total -= 1
        current = _active_sse_by_user.get(user_key, 0)
        if current <= 1:
            _active_sse_by_user.pop(user_key, None)
        else:
            _active_sse_by_user[user_key] = current - 1


@events_bp.route("/stream", methods=["GET"])
@require_auth
@limiter.limit("30 per minute")
def stream_events() -> Response | tuple[Response, int]:
    """Stream real-time transition and background FTS events via Server-Sent Events (SSE).

    Clients receive real-time JSON payloads upon entity transitions (status, custody,
    FTS reindexing completion) to invalidate local client caches without polling.
    """
    try:
        raw_timeout = float(request.args.get("timeout", 20.0))
        if not math.isfinite(raw_timeout):
            timeout = 20.0
        else:
            min_bound = 0.1 if current_app and current_app.testing else 1.0
            timeout = max(min_bound, min(raw_timeout, 20.0))
    except (ValueError, TypeError):
        timeout = 20.0

    user_id = str(g.user_id) if getattr(g, "user_id", None) else None
    user_key = user_id or "anonymous"
    max_per_user = max(1, int(current_app.config.get("SSE_MAX_STREAMS_PER_USER", _DEFAULT_MAX_SSE_PER_USER)))
    max_total = max(1, int(current_app.config.get("SSE_MAX_STREAMS_TOTAL", _DEFAULT_MAX_SSE_TOTAL)))
    if not _try_acquire_sse_slot(user_key, max_per_user, max_total):
        return jsonify({"success": False, "data": None, "error": "Too many active event streams"}), 429

    released = threading.Event()

    def release_once() -> None:
        if not released.is_set():
            released.set()
            _release_sse_slot(user_key)

    def generate() -> Generator[str, None, None]:
        try:
            yield f"data: {json.dumps({'event': 'connected', 'status': 'connected'})}\n\n"
            yield from subscribe_events(timeout_seconds=timeout, user_id=user_id)
        finally:
            release_once()

    response = Response(
        stream_with_context(generate()),
        mimetype="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )
    response.call_on_close(release_once)
    return response
