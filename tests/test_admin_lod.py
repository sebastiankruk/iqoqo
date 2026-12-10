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
"""Tests for LOD administrative reconciliation REST endpoints and access control."""

from unittest.mock import MagicMock, patch

from app.db import db
from app.db.core import Expression, Manifestation, SemanticLink, Work
from app.db.models import Role, User


def _create_user_with_role(email: str, role_name: str | None = None) -> User:
    """Helper to create and persist a test user with a specific role."""
    user = User(email=email, google_id=f"google:{email}", is_active=True)
    if role_name:
        role = Role.query.filter_by(name=role_name).first()
        if not role:
            role = Role(name=role_name)
            db.session.add(role)
            db.session.flush()
        user.roles.append(role)
    db.session.add(user)
    db.session.commit()
    return user


def test_lod_reconcile_access_control(app, client):
    """Test POST /api/v1/admin/lod/reconcile role-based access control (Admin & Custodian allowed, Collector rejected)."""
    with app.app_context():
        admin_user = _create_user_with_role("admin_test@iqoqo.org", "admin")
        custodian_user = _create_user_with_role("custodian_test@iqoqo.org", "custodian")
        collector_user = _create_user_with_role("collector_test@iqoqo.org", None)

        with patch("app.core.tasks.batch_link_catalog_lod_task.delay") as mock_delay:
            mock_task = MagicMock()
            mock_task.id = "mock-task-uuid-123"
            mock_delay.return_value = mock_task

            # 1. Unauthenticated -> 401
            resp_unauth = client.post("/api/v1/admin/lod/reconcile", json={"unlinked_only": True})
            assert resp_unauth.status_code == 401

            # 2. Standard collector -> 403 Forbidden
            with (
                patch("jwt.decode", return_value={"sub": str(collector_user.id), "jti": "jti1", "exp": 9999999999}),
                patch("app.api.decorators._is_token_revoked", return_value=False),
            ):
                resp_collector = client.post(
                    "/api/v1/admin/lod/reconcile",
                    json={"unlinked_only": True},
                    headers={"Authorization": "Bearer mock-token"},
                )
                assert resp_collector.status_code == 403

            # 3. Admin user -> 202 Accepted
            with (
                patch("jwt.decode", return_value={"sub": str(admin_user.id), "jti": "jti2", "exp": 9999999999}),
                patch("app.api.decorators._is_token_revoked", return_value=False),
            ):
                resp_admin = client.post(
                    "/api/v1/admin/lod/reconcile",
                    json={"unlinked_only": True, "throttle_delay": 0.1},
                    headers={"Authorization": "Bearer mock-token"},
                )
                assert resp_admin.status_code == 202
                data = resp_admin.get_json()
                assert data["success"] is True
                assert data["data"]["task_id"] == "mock-task-uuid-123"

            # 4. Duplicate scan while active -> 409 Conflict
            with (
                patch("jwt.decode", return_value={"sub": str(custodian_user.id), "jti": "jti3", "exp": 9999999999}),
                patch("app.api.decorators._is_token_revoked", return_value=False),
                patch("celery.result.AsyncResult") as mock_async,
            ):
                mock_running = MagicMock()
                mock_running.state = "PROGRESS"
                mock_async.return_value = mock_running
                resp_dup = client.post(
                    "/api/v1/admin/lod/reconcile",
                    json={"unlinked_only": True},
                    headers={"Authorization": "Bearer mock-token"},
                )
                assert resp_dup.status_code == 409
                assert resp_dup.get_json()["data"]["active_task_id"] == "mock-task-uuid-123"

            # 5. Custodian user after task finishes -> 202 Accepted
            from app.core.cache import cache
            from app.db.models import InstanceSettings

            cache.delete("lod:active_task_id")
            InstanceSettings.set_value("ACTIVE_LOD_TASK_ID", None)
            with (
                patch("jwt.decode", return_value={"sub": str(custodian_user.id), "jti": "jti4", "exp": 9999999999}),
                patch("app.api.decorators._is_token_revoked", return_value=False),
            ):
                resp_custodian = client.post(
                    "/api/v1/admin/lod/reconcile",
                    json={"unlinked_only": False},
                    headers={"Authorization": "Bearer mock-token"},
                )
                assert resp_custodian.status_code == 202
                data = resp_custodian.get_json()
                assert data["success"] is True


def test_lod_active_task_query(app, client):
    """Test GET /api/v1/admin/lod/tasks/active returns in-flight task or null."""
    with app.app_context():
        custodian_user = _create_user_with_role("custodian_active@iqoqo.org", "custodian")
        from app.core.cache import cache
        from app.db.models import InstanceSettings

        # When no task is active -> active_task_id is None
        cache.delete("lod:active_task_id")
        InstanceSettings.set_value("ACTIVE_LOD_TASK_ID", None)
        with (
            patch("jwt.decode", return_value={"sub": str(custodian_user.id), "jti": "jti_act1", "exp": 9999999999}),
            patch("app.api.decorators._is_token_revoked", return_value=False),
        ):
            resp = client.get("/api/v1/admin/lod/tasks/active", headers={"Authorization": "Bearer mock-token"})
            assert resp.status_code == 200
            data = resp.get_json()["data"]
            assert data["active_task_id"] is None
            assert data["task"] is None

        # When active task exists in Redis -> returns task payload
        cache.set("lod:active_task_id", "running-task-xyz", timeout=3600)
        with (
            patch("jwt.decode", return_value={"sub": str(custodian_user.id), "jti": "jti_act2", "exp": 9999999999}),
            patch("app.api.decorators._is_token_revoked", return_value=False),
            patch("celery.result.AsyncResult") as mock_async,
        ):
            mock_task = MagicMock()
            mock_task.state = "PROGRESS"
            mock_task.info = {
                "total": 50,
                "processed": 25,
                "percentage": 50.0,
                "total_resolved": 10,
                "counts": {"dbpedia": 8, "geonames": 2, "wordnet": 0},
                "recent_logs": [],
            }
            mock_async.return_value = mock_task
            resp = client.get("/api/v1/admin/lod/tasks/active", headers={"Authorization": "Bearer mock-token"})
            assert resp.status_code == 200
            data = resp.get_json()["data"]
            assert data["active_task_id"] == "running-task-xyz"
            assert data["task"]["percentage"] == 50.0

        cache.delete("lod:active_task_id")
        InstanceSettings.set_value("ACTIVE_LOD_TASK_ID", None)


def test_lod_task_status_polling(app, client):
    """Test GET /api/v1/admin/lod/tasks/<task_id> returns progress metadata."""
    with app.app_context():
        custodian_user = _create_user_with_role("custodian_poll@iqoqo.org", "custodian")

        with patch("celery.result.AsyncResult") as mock_async_result:
            # Active task state: PROGRESS
            mock_task = MagicMock()
            mock_task.state = "PROGRESS"
            mock_task.info = {
                "total": 100,
                "processed": 45,
                "percentage": 45.0,
                "total_resolved": 88,
                "counts": {"dbpedia": 40, "geonames": 30, "wordnet": 18},
                "recent_logs": [
                    {
                        "timestamp": "2026-09-27T10:00:00Z",
                        "manifestation_id": 1,
                        "title": "Dune",
                        "status": "success",
                        "links_added": 2,
                    }
                ],
            }
            mock_async_result.return_value = mock_task

            with (
                patch("jwt.decode", return_value={"sub": str(custodian_user.id), "jti": "jti4", "exp": 9999999999}),
                patch("app.api.decorators._is_token_revoked", return_value=False),
            ):
                resp = client.get(
                    "/api/v1/admin/lod/tasks/test-task-progress",
                    headers={"Authorization": "Bearer mock-token"},
                )
                assert resp.status_code == 200
                data = resp.get_json()
                assert data["success"] is True
                assert data["data"]["status"] == "processing"
                assert data["data"]["percentage"] == 45.0
                assert data["data"]["counts"]["dbpedia"] == 40
                assert len(data["data"]["recent_logs"]) == 1


def test_lod_stats_aggregation_with_work_links(app, client):
    """Test GET /api/v1/admin/lod/stats aggregates database semantic links, including parent Work links."""
    with app.app_context():
        admin_user = _create_user_with_role("admin_stats@iqoqo.org", "admin")

        work = Work(title="Solaris")
        db.session.add(work)
        db.session.flush()

        expr = Expression(work_id=work.id, content_type="text", language="pl")
        db.session.add(expr)
        db.session.flush()

        m1 = Manifestation(expression_id=expr.id, isbn13="9788308000001")
        m2 = Manifestation(expression_id=expr.id, isbn13="9788308000002")
        db.session.add_all([m1, m2])
        db.session.flush()

        # Add semantic link to parent Work (e.g. Stanislaw Lem / Solaris DBpedia)
        sl_work = SemanticLink(
            entity_type="work",
            entity_id=work.id,
            authority="dbpedia",
            external_uri="http://dbpedia.org/resource/Solaris_(novel)",
        )
        # Add semantic link directly to m1 (GeoNames)
        sl_geo = SemanticLink(
            entity_type="manifestation",
            entity_id=m1.id,
            authority="geonames",
            external_uri="https://sws.geonames.org/756135/",
        )
        db.session.add_all([sl_work, sl_geo])
        db.session.commit()

        with (
            patch("jwt.decode", return_value={"sub": str(admin_user.id), "jti": "jti5", "exp": 9999999999}),
            patch("app.api.decorators._is_token_revoked", return_value=False),
        ):
            resp = client.get(
                "/api/v1/admin/lod/stats",
                headers={"Authorization": "Bearer mock-token"},
            )
            assert resp.status_code == 200
            data = resp.get_json()
            assert data["success"] is True
            stats = data["data"]
            assert stats["total_manifestations"] >= 2
            # Both m1 and m2 belong to the linked Work, so linked_manifestations must be >= 2!
            assert stats["linked_manifestations"] >= 2
            assert stats["by_authority"]["dbpedia"] >= 1
            assert stats["by_authority"]["geonames"] >= 1
            assert stats["total_links"] >= 2


def test_manifestation_lod_filtering(app, client):
    """Test filtering GET /api/manifestations by lod_authority and lod_status."""
    with app.app_context():
        work = Work(title="Cyberiad")
        db.session.add(work)
        db.session.flush()

        expr = Expression(work_id=work.id, content_type="text", language="en")
        db.session.add(expr)
        db.session.flush()

        m_linked = Manifestation(expression_id=expr.id, isbn13="9780000000001")
        m_unlinked = Manifestation(expression_id=expr.id, isbn13="9780000000002")
        db.session.add_all([m_linked, m_unlinked])
        db.session.flush()

        sl = SemanticLink(
            entity_type="manifestation",
            entity_id=m_linked.id,
            authority="wordnet",
            external_uri="http://wordnet-rdf.princeton.edu/id/123",
        )
        db.session.add(sl)
        db.session.commit()

        # Query lod_authority=wordnet
        resp_wordnet = client.get("/api/manifestations?lod_authority=wordnet")
        assert resp_wordnet.status_code == 200
        ids_wordnet = [item["id"] for item in resp_wordnet.get_json()["data"]]
        assert m_linked.id in ids_wordnet
        assert m_unlinked.id not in ids_wordnet

        # Query lod_status=unlinked
        resp_unlinked = client.get("/api/manifestations?lod_status=unlinked")
        assert resp_unlinked.status_code == 200
        ids_unlinked = [item["id"] for item in resp_unlinked.get_json()["data"]]
        assert m_unlinked.id in ids_unlinked
        assert m_linked.id not in ids_unlinked


def test_lod_cancel_task(app, client):
    """Test POST /api/v1/admin/lod/cancel and POST /api/v1/admin/lod/tasks/<task_id>/cancel."""
    with app.app_context():
        admin_user = _create_user_with_role("admin_cancel@iqoqo.org", "admin")
        from app.core.cache import cache
        from app.db.models import InstanceSettings

        cache.set("lod:active_task_id", "task-to-cancel-789", timeout=86400)
        InstanceSettings.set_value("ACTIVE_LOD_TASK_ID", "task-to-cancel-789")

        with (
            patch("jwt.decode", return_value={"sub": str(admin_user.id), "jti": "jti5", "exp": 9999999999}),
            patch("app.api.decorators._is_token_revoked", return_value=False),
            patch("app.api.admin.celery.control.revoke") as mock_revoke,
        ):
            resp = client.post(
                "/api/v1/admin/lod/cancel",
                headers={"Authorization": "Bearer mock-token"},
            )
            assert resp.status_code == 200
            assert resp.get_json()["success"] is True
            assert resp.get_json()["data"]["task_id"] == "task-to-cancel-789"
            mock_revoke.assert_called_once_with("task-to-cancel-789", terminate=True)
            assert cache.get("lod:active_task_id") is None
            assert InstanceSettings.get_value("ACTIVE_LOD_TASK_ID") is None
            assert cache.get("lod:cancel_task:task-to-cancel-789") is True


def test_get_lod_task_handles_celery_deserialization_error(app, client):
    """Ensure get_lod_reconciliation_task and get_active_lod_task handle Celery deserialization errors without 500."""
    with app.app_context():
        admin_user = _create_user_with_role("admin_resilient@iqoqo.org", "admin")
        from app.core.cache import cache
        from app.db.models import InstanceSettings

        cache.set("lod:active_task_id", "task-broken-celery", timeout=86400)
        InstanceSettings.set_value("ACTIVE_LOD_TASK_ID", "task-broken-celery")

        mock_task = MagicMock()
        type(mock_task).state = property(
            lambda self: (_ for _ in ()).throw(ValueError("Exception information must include the exception type"))
        )

        with (
            patch("jwt.decode", return_value={"sub": str(admin_user.id), "jti": "jti6", "exp": 9999999999}),
            patch("app.api.decorators._is_token_revoked", return_value=False),
            patch("celery.result.AsyncResult", return_value=mock_task),
        ):
            # 1. get_active_lod_task returns 200 gracefully, clears broken task
            resp_active = client.get("/api/v1/admin/lod/tasks/active", headers={"Authorization": "Bearer mock-token"})
            assert resp_active.status_code == 200
            assert resp_active.get_json()["data"]["active_task_id"] is None

            # 2. get_lod_reconciliation_task returns 200 gracefully
            resp_task = client.get("/api/v1/admin/lod/tasks/task-broken-celery", headers={"Authorization": "Bearer mock-token"})
            assert resp_task.status_code == 200
            assert resp_task.get_json()["data"]["status"] == "pending"


def test_get_lod_task_cancelled_result_on_success(app, client):
    """Ensure get_lod_reconciliation_task returns status='cancelled' when task returned cancelled dict."""
    with app.app_context():
        admin_user = _create_user_with_role("admin_cancelled_res@iqoqo.org", "admin")

        mock_task = MagicMock()
        mock_task.state = "SUCCESS"
        mock_task.result = {
            "status": "cancelled",
            "total": 100,
            "processed": 25,
            "percentage": 25.0,
            "total_resolved": 3,
            "counts": {"dbpedia": 3},
            "recent_logs": [],
        }

        with (
            patch("jwt.decode", return_value={"sub": str(admin_user.id), "jti": "jti7", "exp": 9999999999}),
            patch("app.api.decorators._is_token_revoked", return_value=False),
            patch("celery.result.AsyncResult", return_value=mock_task),
        ):
            resp = client.get("/api/v1/admin/lod/tasks/task-cancelled-123", headers={"Authorization": "Bearer mock-token"})
            assert resp.status_code == 200
            data = resp.get_json()["data"]
            assert data["status"] == "cancelled"
            assert data["processed"] == 25
            assert data["percentage"] == 25.0


def test_lod_stale_pending_task_auto_expires_and_unblocks_reconcile(app, client):
    """Expired PENDING tasks past grace window auto-expire to stale_expired and unblock POST /reconcile."""
    from datetime import UTC, datetime, timedelta

    from app.core.cache import cache
    from app.core.tasks import LOD_ACTIVE_TASK_CACHE_KEY, LOD_LAST_STALE_SUMMARY_KEY, clear_lod_active_task
    from app.db.models import InstanceSettings

    with app.app_context():
        admin_user = _create_user_with_role("admin_stale_pending@iqoqo.org", "admin")
        stale_id = "stale-pending-task-001"
        old_dispatched = (datetime.now(UTC) - timedelta(minutes=10)).isoformat()
        stale_meta = {
            "task_id": stale_id,
            "dispatched_at": old_dispatched,
            "last_heartbeat": None,
            "last_processed": 0,
            "total": 0,
            "total_resolved": 0,
            "counts": {"dbpedia": 0, "geonames": 0, "wordnet": 0},
            "recent_logs": [],
        }
        cache.set(LOD_ACTIVE_TASK_CACHE_KEY, stale_id, timeout=3600)
        cache.set(f"lod:active_task_meta:{stale_id}", stale_meta, timeout=3600)
        cache.delete(LOD_LAST_STALE_SUMMARY_KEY)
        InstanceSettings.set_value("ACTIVE_LOD_TASK_ID", stale_id)

        mock_pending = MagicMock()
        mock_pending.state = "PENDING"

        try:
            with (
                patch("jwt.decode", return_value={"sub": str(admin_user.id), "jti": "jti_stale1", "exp": 9999999999}),
                patch("app.api.decorators._is_token_revoked", return_value=False),
                patch("celery.result.AsyncResult", return_value=mock_pending),
            ):
                resp_active = client.get("/api/v1/admin/lod/tasks/active", headers={"Authorization": "Bearer mock-token"})
                assert resp_active.status_code == 200
                data = resp_active.get_json()["data"]
                assert data["active_task_id"] is None
                assert data["task"] is not None
                assert data["task"]["status"] == "stale_expired"
                assert data["task"]["stale_reason"] == "pending_timeout"
                assert cache.get(LOD_ACTIVE_TASK_CACHE_KEY) is None

                # Seed another expired PENDING task and verify POST /reconcile clears it and returns 202 (not 409)
                stale_id_2 = "stale-pending-task-002"
                cache.set(LOD_ACTIVE_TASK_CACHE_KEY, stale_id_2, timeout=3600)
                cache.set(
                    f"lod:active_task_meta:{stale_id_2}",
                    {**stale_meta, "task_id": stale_id_2},
                    timeout=3600,
                )
                cache.delete(LOD_LAST_STALE_SUMMARY_KEY)
                InstanceSettings.set_value("ACTIVE_LOD_TASK_ID", stale_id_2)

                with patch("app.core.tasks.batch_link_catalog_lod_task.delay") as mock_delay:
                    fresh_task = MagicMock()
                    fresh_task.id = "fresh-task-999"
                    mock_delay.return_value = fresh_task

                    resp_reconcile = client.post(
                        "/api/v1/admin/lod/reconcile",
                        json={"unlinked_only": True},
                        headers={"Authorization": "Bearer mock-token"},
                    )
                    assert resp_reconcile.status_code == 202
                    assert resp_reconcile.get_json()["data"]["task_id"] == "fresh-task-999"
        finally:
            clear_lod_active_task(clear_stale_summary=True)


def test_lod_stalled_progress_task_auto_expires_on_heartbeat_timeout(app, client):
    """Stalled PROGRESS tasks whose heartbeat stopped past timeout expire with last processed counts."""
    from datetime import UTC, datetime, timedelta

    from app.core.cache import cache
    from app.core.tasks import LOD_ACTIVE_TASK_CACHE_KEY, LOD_LAST_STALE_SUMMARY_KEY, clear_lod_active_task
    from app.db.models import InstanceSettings

    with app.app_context():
        admin_user = _create_user_with_role("admin_stale_hb@iqoqo.org", "admin")
        stalled_id = "stalled-progress-task-003"
        old_ts = (datetime.now(UTC) - timedelta(minutes=10)).isoformat()
        cache.set(LOD_ACTIVE_TASK_CACHE_KEY, stalled_id, timeout=3600)
        cache.set(
            f"lod:active_task_meta:{stalled_id}",
            {
                "task_id": stalled_id,
                "dispatched_at": old_ts,
                "last_heartbeat": old_ts,
                "last_processed": 12,
                "total": 40,
                "total_resolved": 5,
                "counts": {"dbpedia": 4, "geonames": 1, "wordnet": 0},
                "recent_logs": [],
            },
            timeout=3600,
        )
        cache.delete(LOD_LAST_STALE_SUMMARY_KEY)
        InstanceSettings.set_value("ACTIVE_LOD_TASK_ID", stalled_id)

        mock_stalled = MagicMock()
        mock_stalled.state = "PROGRESS"
        mock_stalled.info = {"total": 40, "processed": 10, "percentage": 25.0}

        try:
            with (
                patch("jwt.decode", return_value={"sub": str(admin_user.id), "jti": "jti_stale_hb", "exp": 9999999999}),
                patch("app.api.decorators._is_token_revoked", return_value=False),
                patch("celery.result.AsyncResult", return_value=mock_stalled),
            ):
                resp = client.get("/api/v1/admin/lod/tasks/active", headers={"Authorization": "Bearer mock-token"})
                assert resp.status_code == 200
                data = resp.get_json()["data"]
                assert data["active_task_id"] is None
                assert data["task"]["status"] == "stale_expired"
                assert data["task"]["stale_reason"] == "heartbeat_timeout"
                assert data["task"]["processed"] == 12
                assert data["task"]["total"] == 40
        finally:
            clear_lod_active_task(clear_stale_summary=True)


def test_lod_task_status_polling_dead_id_and_cancel_clear(app, client):
    """Polling a dead localStorage task ID returns stale_expired, and POST /cancel clears stale diagnostics."""
    from app.core.cache import cache
    from app.core.tasks import LOD_LAST_STALE_SUMMARY_KEY, clear_lod_active_task

    with app.app_context():
        admin_user = _create_user_with_role("admin_dead_poll@iqoqo.org", "admin")
        clear_lod_active_task(clear_stale_summary=True)

        mock_dead = MagicMock()
        mock_dead.state = "PENDING"

        try:
            with (
                patch("jwt.decode", return_value={"sub": str(admin_user.id), "jti": "jti_dead", "exp": 9999999999}),
                patch("app.api.decorators._is_token_revoked", return_value=False),
                patch("celery.result.AsyncResult", return_value=mock_dead),
            ):
                resp_poll = client.get(
                    "/api/v1/admin/lod/tasks/dead-local-999",
                    headers={"Authorization": "Bearer mock-token"},
                )
                assert resp_poll.status_code == 200
                task_data = resp_poll.get_json()["data"]
                assert task_data["status"] == "stale_expired"
                assert task_data["stale_reason"] == "task_not_found_expired"
                assert cache.get(LOD_LAST_STALE_SUMMARY_KEY) is not None

                resp_cancel = client.post(
                    "/api/v1/admin/lod/cancel",
                    headers={"Authorization": "Bearer mock-token"},
                )
                assert resp_cancel.status_code == 200
                assert cache.get(LOD_LAST_STALE_SUMMARY_KEY) is None

                resp_active_after = client.get(
                    "/api/v1/admin/lod/tasks/active",
                    headers={"Authorization": "Bearer mock-token"},
                )
                assert resp_active_after.status_code == 200
                assert resp_active_after.get_json()["data"] == {"active_task_id": None, "task": None}
        finally:
            clear_lod_active_task(clear_stale_summary=True)


def test_lod_stale_detection_handles_malformed_heartbeat_timestamps(app, client):
    """Malformed/non-ISO timestamps in lod:active_task_meta do not raise ValueError during stale checks."""
    from app.core.cache import cache
    from app.core.tasks import LOD_ACTIVE_TASK_CACHE_KEY, LOD_LAST_STALE_SUMMARY_KEY, clear_lod_active_task
    from app.db.models import InstanceSettings

    with app.app_context():
        admin_user = _create_user_with_role("admin_bad_ts@iqoqo.org", "admin")
        bad_id = "bad-ts-task-001"
        cache.set(LOD_ACTIVE_TASK_CACHE_KEY, bad_id, timeout=3600)
        cache.set(
            f"lod:active_task_meta:{bad_id}",
            {
                "task_id": bad_id,
                "dispatched_at": "not-an-iso-timestamp",
                "last_heartbeat": "12/31/2026-invalid",
                "last_processed": 3,
                "total": 10,
                "total_resolved": 1,
                "counts": {"dbpedia": 1, "geonames": 0, "wordnet": 0},
                "recent_logs": [],
            },
            timeout=3600,
        )
        cache.delete(LOD_LAST_STALE_SUMMARY_KEY)
        InstanceSettings.set_value("ACTIVE_LOD_TASK_ID", bad_id)

        mock_progress = MagicMock()
        mock_progress.state = "PROGRESS"
        mock_progress.info = {"total": 10, "processed": 3, "percentage": 30.0}

        try:
            with (
                patch("jwt.decode", return_value={"sub": str(admin_user.id), "jti": "jti_bad_ts", "exp": 9999999999}),
                patch("app.api.decorators._is_token_revoked", return_value=False),
                patch("celery.result.AsyncResult", return_value=mock_progress),
            ):
                resp = client.get("/api/v1/admin/lod/tasks/active", headers={"Authorization": "Bearer mock-token"})
                assert resp.status_code == 200
                data = resp.get_json()["data"]
                assert data["active_task_id"] == bad_id
                assert data["task"]["status"] == "processing"
        finally:
            clear_lod_active_task(clear_stale_summary=True)


def test_lod_reconcile_validates_payload_bounds(app, client):
    """POST /api/v1/admin/lod/reconcile returns 400 on invalid throttle_delay, chunk_size, or manifestation_ids."""
    from app.core.tasks import clear_lod_active_task

    with app.app_context():
        admin_user = _create_user_with_role("admin_bounds@iqoqo.org", "admin")
        clear_lod_active_task(clear_stale_summary=True)
        bad_payloads = [
            {"throttle_delay": -0.5},
            {"throttle_delay": 10.5},
            {"throttle_delay": "not-a-number"},
            {"throttle_delay": True},
            {"chunk_size": 0},
            {"chunk_size": 501},
            {"chunk_size": 2.5},
            {"chunk_size": False},
            {"manifestation_ids": "1,2,3"},
            {"manifestation_ids": [0, 1]},
            {"manifestation_ids": [True]},
        ]
        with (
            patch("jwt.decode", return_value={"sub": str(admin_user.id), "jti": "jti_bounds", "exp": 9999999999}),
            patch("app.api.decorators._is_token_revoked", return_value=False),
            patch("app.core.tasks.batch_link_catalog_lod_task.delay") as mock_delay,
        ):
            for payload in bad_payloads:
                resp = client.post(
                    "/api/v1/admin/lod/reconcile",
                    json=payload,
                    headers={"Authorization": "Bearer mock-token"},
                )
                assert resp.status_code == 400, f"Expected 400 for {payload}, got {resp.status_code}"
                assert resp.get_json()["success"] is False
            mock_delay.assert_not_called()


def test_lod_reconcile_broker_failure_returns_503_without_locking(app, client):
    """Broker failure during .delay() returns 503 and does not poison LOD_ACTIVE_TASK_CACHE_KEY."""
    from app.core.cache import cache
    from app.core.tasks import LOD_ACTIVE_TASK_CACHE_KEY, clear_lod_active_task
    from app.db.models import InstanceSettings

    with app.app_context():
        admin_user = _create_user_with_role("admin_broker_down@iqoqo.org", "admin")
        clear_lod_active_task(clear_stale_summary=True)
        try:
            with (
                patch("jwt.decode", return_value={"sub": str(admin_user.id), "jti": "jti_503", "exp": 9999999999}),
                patch("app.api.decorators._is_token_revoked", return_value=False),
                patch("app.core.tasks.batch_link_catalog_lod_task.delay", side_effect=RuntimeError("Valkey down")),
            ):
                resp = client.post(
                    "/api/v1/admin/lod/reconcile",
                    json={"unlinked_only": True},
                    headers={"Authorization": "Bearer mock-token"},
                )
                assert resp.status_code == 503
                body = resp.get_json()
                assert body["success"] is False
                assert cache.get(LOD_ACTIVE_TASK_CACHE_KEY) is None
                assert InstanceSettings.get_value("ACTIVE_LOD_TASK_ID") is None
        finally:
            clear_lod_active_task(clear_stale_summary=True)
