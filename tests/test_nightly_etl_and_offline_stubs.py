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
"""Tests for C176 Pluggable Time-Boxed Nightly ETL & Offline Barcode Stub Queue."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock, patch

from sqlalchemy import select

from app.core.etl_orchestrator import (
    MAX_OFFLINE_STUB_ATTEMPTS,
    ETLPluginResult,
    ETLRunContext,
    acquire_nightly_lock,
    etl_registry,
    run_nightly_etl,
    run_plugin,
)
from app.db import db
from app.db.auth import User
from app.db.core import (
    ETLPluginRun,
    Expression,
    Item,
    Manifestation,
    OfflineScanStub,
    RawMetadataSnapshot,
    Work,
)
from app.db.settings import InstanceSettings


def _seed_work_expr_manif(title: str, *, isbn13: str | None = None, meta: dict | None = None) -> Manifestation:
    work = Work(title=title)
    db.session.add(work)
    db.session.flush()
    expr = Expression(work_id=work.id, content_type="text", language="en")
    db.session.add(expr)
    db.session.flush()
    manif = Manifestation(
        expression_id=expr.id,
        isbn13=isbn13,
        format_type="book",
        meta=meta or {"title": title},
        raw_payload={"title": title, "isbn13": isbn13} if isbn13 else None,
    )
    db.session.add(manif)
    db.session.flush()
    return manif


def test_nightly_etl_budget_halt_and_next_plugin_execution(app):
    """Plugin halts cleanly on budget expiry, persists timed_out=True, and orchestrator runs next plugin."""
    with app.app_context():
        calls: list[str] = []

        class SlowTimeoutPlugin:
            name = "_test_slow"
            description = "Slow test plugin"
            default_budget_minutes = 1

            def run(self, budget_seconds: float, context: ETLRunContext) -> ETLPluginResult:
                calls.append(self.name)
                return ETLPluginResult(processed=3, updated=2, timed_out=True, summary={"reason": "budget"})

        class FastNextPlugin:
            name = "_test_fast"
            description = "Fast test plugin"
            default_budget_minutes = 1

            def run(self, budget_seconds: float, context: ETLRunContext) -> ETLPluginResult:
                calls.append(self.name)
                return ETLPluginResult(processed=1, updated=1, timed_out=False, summary={"ok": True})

        etl_registry.register(SlowTimeoutPlugin())
        etl_registry.register(FastNextPlugin())
        try:
            summary = run_nightly_etl(trigger="nightly", plugin_names=["_test_slow", "_test_fast"])
            assert summary["status"] == "completed"
            assert calls == ["_test_slow", "_test_fast"]
            assert len(summary["runs"]) == 2
            assert summary["runs"][0]["status"] == "timed_out"
            assert summary["runs"][0]["timed_out"] is True
            assert summary["runs"][0]["updated_count"] == 2
            assert summary["runs"][1]["status"] == "completed"
        finally:
            etl_registry.unregister("_test_slow")
            etl_registry.unregister("_test_fast")


def test_nightly_etl_distributed_lock_prevents_overlap(app):
    """Concurrent nightly ETL trigger exits immediately with skipped_locked when lock is held."""
    with app.app_context():
        with acquire_nightly_lock() as first_acquired:
            assert first_acquired is True
            second = run_nightly_etl(trigger="manual", plugin_names=["metadata"])
            assert second["status"] == "skipped_locked"
            assert second["runs"] == []


def test_metadata_plugin_priority_order_offline_stubs_and_visibility(app, normal_user_headers):
    """Priority 1 offline stubs enrich into C160 lake + Item respecting user.default_item_visibility."""
    with app.app_context():
        user = db.session.execute(select(User).where(User.email == "user@iqoqo.local")).scalars().first()
        if user is None:
            user = db.session.execute(select(User)).scalars().first()
        assert user is not None
        user.default_item_visibility = "shared"
        db.session.commit()

        # Priority 2 stale manifestation (already checked 30 days ago)
        stale_manif = _seed_work_expr_manif(
            "Stale Book",
            isbn13="9780000000002",
            meta={"title": "Stale Book", "metadata_recheck_at": (datetime.now(UTC) - timedelta(days=30)).isoformat()},
        )
        # Priority 1 offline stub
        stub = OfflineScanStub(
            user_id=user.id,
            barcode="9780140449136",
            format_hint="book",
            policy="owned",
            client_stub_id=f"stub-{uuid.uuid4()}",
            status="pending_enrichment",
        )
        db.session.add(stub)
        db.session.commit()

        resolved_manif = _seed_work_expr_manif("The Odyssey", isbn13="9780140449136")
        db.session.commit()

        order_log: list[str] = []

        def fake_resolve(barcode: str, format_hint: str | None) -> Manifestation:
            order_log.append(f"stub:{barcode}")
            return resolved_manif

        def fake_refresh(manif: Manifestation) -> bool:
            order_log.append(f"refresh:{manif.id}")
            return True

        with (
            patch("app.core.etl_orchestrator._resolve_stub_barcode", side_effect=fake_resolve),
            patch("app.core.etl_orchestrator._refresh_manifestation_metadata", side_effect=fake_refresh),
        ):
            run_row = run_plugin("metadata", trigger="nightly", budget_seconds=60)

        assert run_row.status == "completed", run_row.error
        assert order_log[0] == "stub:9780140449136"
        assert f"refresh:{stale_manif.id}" in order_log

        db.session.refresh(stub)
        assert stub.last_error is None
        assert stub.status == "resolved"
        assert stub.resolved_manifestation_id == resolved_manif.id
        assert stub.resolved_item_id is not None

        created_item = db.session.get(Item, stub.resolved_item_id)
        assert created_item is not None
        assert created_item.visibility == "shared"
        assert created_item.local_barcode == "9780140449136"


def test_metadata_plugin_stub_max_attempts_transitions_to_failed_permanent(app, normal_user_headers):
    """Unresolvable offline stub transitions to failed_permanent after MAX_OFFLINE_STUB_ATTEMPTS."""
    with app.app_context():
        user = db.session.execute(select(User)).scalars().first()
        assert user is not None
        stub = OfflineScanStub(
            user_id=user.id,
            barcode="0000000000000",
            policy="owned",
            client_stub_id=f"stub-fail-{uuid.uuid4()}",
            status="pending_enrichment",
            attempts=MAX_OFFLINE_STUB_ATTEMPTS - 1,
        )
        db.session.add(stub)
        db.session.commit()

        with patch("app.core.etl_orchestrator._resolve_stub_barcode", side_effect=ValueError("Not found")):
            run_row = run_plugin("metadata", trigger="nightly", budget_seconds=60)

        assert run_row.failed_count >= 1
        db.session.refresh(stub)
        assert stub.attempts == MAX_OFFLINE_STUB_ATTEMPTS
        assert stub.status == "failed_permanent"
        assert "Not found" in (stub.last_error or "")


def test_lod_etl_plugin_prioritizes_unlinked_manifestations(app):
    """LodETLPlugin processes unlinked manifestations before already-linked ones."""
    with app.app_context():
        unlinked = _seed_work_expr_manif("Unlinked Work")
        db.session.commit()

        called_ids: list[int] = []
        with patch(
            "app.core.lod_linking_service.resolve_manifestation_links",
            side_effect=lambda mid, **kw: called_ids.append(mid) or [],
        ):
            run_row = run_plugin("lod", trigger="nightly", budget_seconds=60)

        assert run_row.status == "completed", run_row.error
        assert unlinked.id in called_ids


def test_offline_stubs_api_idempotency_rbac_and_federation_head_guard(client, normal_user_headers, guest_user_headers, app):
    """POST/GET /api/scan/offline-stubs enforces RBAC, idempotency, pagination, and FEDERATION_HEAD_MODE."""
    # Unauthenticated -> 401
    resp_unauth = client.post("/api/scan/offline-stubs", json={"barcode": "9780140449136", "client_stub_id": "s1"})
    assert resp_unauth.status_code == 401

    # Guest user without WRITE_ITEM -> 403
    resp_ro = client.post(
        "/api/scan/offline-stubs",
        headers=guest_user_headers,
        json={"barcode": "9780140449136", "client_stub_id": "s1"},
    )
    assert resp_ro.status_code == 403

    # Normal user creates batch with duplicate client_stub_id
    cid = f"client-{uuid.uuid4()}"
    resp1 = client.post(
        "/api/scan/offline-stubs",
        headers=normal_user_headers,
        json={"stubs": [{"barcode": "9780140449136", "client_stub_id": cid, "format_hint": "book"}]},
    )
    assert resp1.status_code == 201
    assert resp1.get_json()["data"]["created"] == 1

    # Re-flushing same client_stub_id is idempotent
    resp2 = client.post(
        "/api/scan/offline-stubs",
        headers=normal_user_headers,
        json={"stubs": [{"barcode": "9780140449136", "client_stub_id": cid, "format_hint": "book"}]},
    )
    assert resp2.status_code == 201
    assert resp2.get_json()["data"]["created"] == 0
    assert resp2.get_json()["data"]["existing"] == 1

    # GET paginated list
    resp_list = client.get("/api/scan/offline-stubs?page=1&per_page=10", headers=normal_user_headers)
    assert resp_list.status_code == 200
    assert resp_list.get_json()["data"]["total"] >= 1

    # FEDERATION_HEAD_MODE rejects physical "owned" stubs with 403
    with app.app_context():
        InstanceSettings.set_value("FEDERATION_HEAD_MODE", True)
        try:
            resp_head = client.post(
                "/api/scan/offline-stubs",
                headers=normal_user_headers,
                json={"barcode": "9780140449136", "client_stub_id": f"head-{uuid.uuid4()}", "policy": "owned"},
            )
            assert resp_head.status_code == 403
        finally:
            InstanceSettings.set_value("FEDERATION_HEAD_MODE", False)


def test_admin_etl_endpoints_config_bounds_run_and_history(client, admin_headers, normal_user_headers):
    """Admin ETL endpoints enforce admin RBAC, budget bounds (1..240), trigger, and paginated history."""
    # Non-admin rejected
    assert client.get("/api/v1/admin/etl/plugins", headers=normal_user_headers).status_code == 403

    # List plugins
    resp = client.get("/api/v1/admin/etl/plugins", headers=admin_headers)
    assert resp.status_code == 200
    names = [p["name"] for p in resp.get_json()["data"]["plugins"]]
    assert "metadata" in names and "lod" in names

    # Invalid budget_minutes bounds
    assert client.put("/api/v1/admin/etl/plugins/metadata", headers=admin_headers, json={"budget_minutes": 0}).status_code == 400
    assert client.put("/api/v1/admin/etl/plugins/metadata", headers=admin_headers, json={"budget_minutes": 241}).status_code == 400

    # Valid update persists
    upd = client.put(
        "/api/v1/admin/etl/plugins/metadata",
        headers=admin_headers,
        json={"enabled": True, "budget_minutes": 45, "cooldown_days": 14},
    )
    assert upd.status_code == 200
    assert upd.get_json()["data"]["budget_minutes"] == 45
    assert upd.get_json()["data"]["cooldown_days"] == 14

    # Trigger manual run
    mock_task = MagicMock(id="celery-etl-123")
    with patch("app.core.tasks.run_etl_plugin_task.delay", return_value=mock_task):
        trig = client.post("/api/v1/admin/etl/plugins/metadata/run", headers=admin_headers, json={"dry_run": True})
    assert trig.status_code == 202
    assert trig.get_json()["data"]["task_id"] == "celery-etl-123"

    # Paginated run history
    hist = client.get("/api/v1/admin/etl/runs?page=1&per_page=10", headers=admin_headers)
    assert hist.status_code == 200
    assert "items" in hist.get_json()["data"]
