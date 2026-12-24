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
from concurrent.futures import ThreadPoolExecutor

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


def _run_get_app(barrier: threading.Barrier | None = None):
    if barrier is not None:
        barrier.wait(timeout=JOIN_TIMEOUT_SECONDS)
    return ContextTask.get_app()


def test_get_app_cold_start_does_not_deadlock(clean_context_task):
    """First get_app() in a fresh worker (no app context) must finish, not hang."""
    pool = ThreadPoolExecutor(max_workers=1)
    try:
        future = pool.submit(_run_get_app)
        app_instance = future.result(timeout=JOIN_TIMEOUT_SECONDS)
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    assert app_instance is not None
    assert "api" in app_instance.blueprints
    assert "limiter" in app_instance.extensions
    assert "cache" in app_instance.extensions


def test_concurrent_get_app_creates_single_app(clean_context_task):
    """Concurrent cold-start calls synchronized by a barrier must all observe one fully initialized app."""
    count = 4
    barrier = threading.Barrier(count)
    pool = ThreadPoolExecutor(max_workers=count)
    try:
        futures = [pool.submit(_run_get_app, barrier) for _ in range(count)]
        results = [future.result(timeout=JOIN_TIMEOUT_SECONDS) for future in futures]
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    assert all(r is not None for r in results)
    assert len({id(r) for r in results}) == 1
    assert "api" in results[0].blueprints
    assert "limiter" in results[0].extensions
    assert "cache" in results[0].extensions


def test_context_task_call_without_app_context(clean_context_task):
    """ContextTask.__call__ outside an app context bootstraps and runs inside a fully wired app."""
    from flask import current_app

    observed: dict = {}

    class _SampleTask(ContextTask):
        name = "tests.sample_context_task"

        def run(self):
            observed["has_limiter"] = "limiter" in current_app.extensions
            observed["has_cache"] = "cache" in current_app.extensions
            observed["has_api_bp"] = "api" in current_app.blueprints
            return "ok"

    pool = ThreadPoolExecutor(max_workers=1)
    try:
        result = pool.submit(lambda: _SampleTask()()).result(timeout=JOIN_TIMEOUT_SECONDS)
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    assert result == "ok"
    assert observed == {"has_limiter": True, "has_cache": True, "has_api_bp": True}


def test_soft_limit_exceeded_records_error_span_with_traceback():
    """Celery instrumentation records ERROR status and exception stacktrace on SoftTimeLimitExceeded."""
    from celery.exceptions import SoftTimeLimitExceeded
    from opentelemetry.instrumentation.celery import CeleryInstrumentor
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
    from opentelemetry.trace import StatusCode

    from app.core.celery_app import celery

    task_name = "tests.soft_limit_probe"
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    instrumentor = CeleryInstrumentor()
    instrumentor.instrument(tracer_provider=provider)

    @celery.task(name=task_name)
    def _soft_limit_probe():
        raise SoftTimeLimitExceeded("simulated soft limit")

    try:
        eager_result = _soft_limit_probe.apply(throw=False)
        assert eager_result.failed()
    finally:
        celery.tasks.pop(task_name, None)
        instrumentor.uninstrument()

    spans = [s for s in exporter.get_finished_spans() if task_name in s.name]
    assert spans, f"Expected span for {task_name}, got {[s.name for s in exporter.get_finished_spans()]}"
    task_span = spans[-1]
    assert task_span.status.status_code == StatusCode.ERROR
    exc_events = [e for e in task_span.events if e.name == "exception"]
    assert exc_events, f"Expected exception event on span, got events: {task_span.events!r}"
    stacktrace = str(exc_events[0].attributes.get("exception.stacktrace", ""))
    assert "SoftTimeLimitExceeded" in stacktrace


def test_health_endpoint_is_exempt_from_rate_limit(monkeypatch: pytest.MonkeyPatch):
    """Plain liveness probes stay 200 beyond 1000/hour while ?check_drift=1 and other routes stay limited."""
    from app.core.data_manager import DataManager
    from app.core.limiter import limiter

    monkeypatch.setattr(DataManager, "verify_column_meta_drift", lambda: {"total_drift": 0})
    app = create_app(
        config_override={
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
            "SQLALCHEMY_ENGINE_OPTIONS": {},
            "RATELIMIT_ENABLED": True,
            "RATELIMIT_STORAGE_URI": "memory://",
            "REDIS_URL": None,
            "DEPLOY_TOKEN": "ascii-secret-token",
        }
    )

    @app.route("/__limited_probe")
    @limiter.limit("2 per hour")
    def _limited_probe():
        return "ok"

    client = app.test_client()

    # Exact keyset on plain liveness response and falsy check_drift variants
    for query in ("", "?check_drift=0", "?check_drift=false"):
        resp = client.get(f"/api/health{query}")
        assert resp.status_code == 200
        assert set(resp.get_json().keys()) == {"status", "service", "version", "api_version"}

    # Behavioral: plain health stays 200 past the 1000/hour default limit
    health = [client.get("/api/health").status_code for _ in range(1005)]
    assert health == [200] * 1005

    # Valid ASCII DEPLOY_TOKEN from current_app.config reaches drift check and returns 200
    valid_resp = client.get("/api/health?check_drift=1", headers={"X-Deploy-Token": "ascii-secret-token"})
    assert valid_resp.status_code == 200
    assert valid_resp.get_json()["drift"] == {"total_drift": 0}

    # Non-ASCII X-Deploy-Token and truthy check_drift aliases return 401 (no 500 TypeError)
    for query in ("?check_drift=1", "?check_drift=true", "?check_drift=TRUE", "?check_drift=yes"):
        non_ascii_resp = client.get(f"/api/health{query}", headers={"X-Deploy-Token": "żółć-token"})
        assert non_ascii_resp.status_code == 401

    # 5 drift requests already used above -> 25 more return 401, then 5 return 429 (exact 30/min limit)
    drift_codes = [client.get("/api/health?check_drift=1").status_code for _ in range(30)]
    assert drift_codes[:25] == [401] * 25
    assert drift_codes[25:] == [429] * 5

    # Plain liveness probe remains unaffected even after drift check hit 429
    assert client.get("/api/health").status_code == 200

    # Other endpoints still rate-limit (spec scenario)
    limited = [client.get("/__limited_probe").status_code for _ in range(5)]
    assert limited[:2] == [200, 200]
    assert 429 in limited


def test_health_drift_handles_missing_non_str_and_surrogate_deploy_token(monkeypatch: pytest.MonkeyPatch):
    """Missing, non-string, and surrogate-escaped DEPLOY_TOKEN values fail closed with HTTP 401."""
    monkeypatch.delenv("DEPLOY_TOKEN", raising=False)
    for override_val in (None, 12345, "\udcff-bad-env"):
        app = create_app(
            config_override={
                "TESTING": True,
                "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
                "SQLALCHEMY_ENGINE_OPTIONS": {},
                "RATELIMIT_ENABLED": False,
                "REDIS_URL": None,
                "DEPLOY_TOKEN": override_val,
            }
        )
        client = app.test_client()
        resp = client.get("/api/health?check_drift=1", headers={"X-Deploy-Token": "any-token"})
        assert resp.status_code == 401
