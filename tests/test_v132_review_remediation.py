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
"""Regression tests for v1.3.2 Principal Code Review remediation."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import yaml
from sqlalchemy.exc import SQLAlchemyError

from app.core.barcode_resolver import find_manifestation_locally, get_manifestation_filters
from app.core.cover_recheck_service import _remove_superseded_generated_file
from app.core.etl_orchestrator import finalize_stale_running_etl_runs
from app.core.tasks import refetch_ai_covers_task, run_etl_plugin_task, run_nightly_etl_task
from app.db import db
from app.db.core import DuplicateCandidate, ETLPluginRun, Expression, Manifestation, Work
from app.db.settings import InstanceSettings


def test_prebuilt_compose_includes_celery_beat_override():
    """docker-compose.prebuilt.yml must override celery-beat to avoid local Docker builds."""

    class _ComposeLoader(yaml.SafeLoader):
        pass

    _ComposeLoader.add_constructor("!reset", lambda loader, node: None)
    _ComposeLoader.add_constructor("!override", lambda loader, node: loader.construct_sequence(node))
    prebuilt = yaml.load(Path("docker-compose.prebuilt.yml").read_text(encoding="utf-8"), Loader=_ComposeLoader)  # nosec B506
    services = prebuilt.get("services", {})
    assert "celery-beat" in services
    assert "iqoqo-backend" in services["celery-beat"]["image"]


def test_long_running_etl_tasks_override_celery_time_limits():
    """ETL and cover recheck Celery tasks must override the global 600s time limit."""
    for task in (run_nightly_etl_task, run_etl_plugin_task, refetch_ai_covers_task):
        assert task.time_limit is not None and task.time_limit >= 14400
        assert task.soft_time_limit is not None and task.soft_time_limit >= 14400


def test_finalize_stale_running_etl_runs(app):
    """SoftTimeLimitExceeded cleanup finalizes stranded 'running' ETLPluginRun rows."""
    with app.app_context():
        run = ETLPluginRun(plugin_name="metadata", trigger="nightly", status="running", budget_seconds=1800)
        db.session.add(run)
        db.session.commit()

        count = finalize_stale_running_etl_runs(plugin_name="metadata", reason="Celery SoftTimeLimitExceeded")
        assert count >= 1
        db.session.refresh(run)
        assert run.status == "timed_out"
        assert run.timed_out is True
        assert run.finished_at is not None


def test_remove_superseded_generated_file_realpath_containment(tmp_path):
    """_remove_superseded_generated_file strips query strings and blocks traversal outside COVERS_DIR."""
    outside = tmp_path / "secret_gemini.jpg"
    outside.write_text("do-not-delete")

    with patch("app.core.cover_recheck_service.COVERS_DIR", str(tmp_path / "covers")):
        _remove_superseded_generated_file("/static/covers/../secret_gemini.jpg?v=1", "/static/covers/new.jpg")

    assert outside.exists()


def test_admin_cover_recheck_task_tracking_federation_head_and_error_sanitization(client, admin_headers, app):
    """Batch cover recheck enforces FEDERATION_HEAD_MODE, unknown task 404, and sanitized bulk SQL errors."""
    # Unknown task_id -> 404
    assert client.get("/api/v1/admin/covers/refetch-ai/unknown-task-id", headers=admin_headers).status_code == 404
    assert client.post("/api/v1/admin/covers/refetch-ai/unknown-task-id/cancel", headers=admin_headers).status_code == 404

    with app.app_context():
        InstanceSettings.set_value("FEDERATION_HEAD_MODE", True)
        try:
            assert client.post("/api/v1/admin/covers/refetch-ai", headers=admin_headers, json={}).status_code == 403
        finally:
            InstanceSettings.set_value("FEDERATION_HEAD_MODE", False)

        w = Work(title="Sanitize Test")
        db.session.add(w)
        db.session.flush()
        e = Expression(work_id=w.id, content_type="text", language="en")
        db.session.add(e)
        db.session.flush()
        m1 = Manifestation(expression_id=e.id, ean="9780140449199", format_type="book", meta={"title": "A"})
        m2 = Manifestation(expression_id=e.id, ean="9780140449199", format_type="book", meta={"title": "A"})
        db.session.add_all([m1, m2])
        db.session.flush()
        cand = DuplicateCandidate(
            entity_tier="manifestation",
            source_id=m1.id,
            target_id=m2.id,
            resolution_source="llama",
            status="pending",
        )
        db.session.add(cand)
        db.session.commit()
        cid, pid = cand.id, m1.id

    with patch(
        "app.core.duplicate_service.resolve_candidate_merge",
        side_effect=SQLAlchemyError("psycopg2 internal connection string leak"),
    ):
        resp = client.post(
            "/api/v1/admin/duplicates/bulk-merge",
            headers=admin_headers,
            json={"items": [{"candidate_id": cid, "primary_id": pid}]},
        )
    assert resp.status_code == 200
    errors = resp.get_json()["data"]["errors"]
    assert len(errors) == 1
    assert "psycopg2" not in errors[0]["error"]
    assert errors[0]["error"] == "Merge failed and was rolled back"


def test_barcode_resolver_find_manifestation_locally(app):
    """app.core.barcode_resolver resolves manifestations decoupled from Flask API layer."""
    with app.app_context():
        assert len(get_manifestation_filters("9780140449136")) >= 1
        assert find_manifestation_locally("0000000000000") is None
