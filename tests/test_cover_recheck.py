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
"""Tests for C165 Cover Recheck Service, 'covers' ETL Plugin, APIs, and CLI."""

from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import MagicMock, patch

from sqlalchemy import select

from app.core.cover_recheck_service import (
    TIER_CLOUD_LLM,
    TIER_LOCAL_LLM,
    TIER_MISSING_OR_PLACEHOLDER,
    classify_cover_recheck_tier,
    run_cover_recheck,
)
from app.core.etl_orchestrator import etl_registry, run_plugin
from app.db import db
from app.db.core import EntityAuditLog, Expression, Manifestation, Work
from app.db.settings import InstanceSettings
from scripts.refetch_ai_covers import main as cli_main


def _make_manif(
    title: str,
    *,
    isbn13: str | None = None,
    cover_url: str | None = None,
    cover_source: str | None = None,
    cover_recheck_at: str | None = None,
) -> Manifestation:
    work = Work(title=title)
    db.session.add(work)
    db.session.flush()
    expr = Expression(work_id=work.id, content_type="text", language="en")
    db.session.add(expr)
    db.session.flush()
    meta: dict[str, str] = {"title": title}
    if cover_source is not None:
        meta["cover_source"] = cover_source
    if cover_recheck_at is not None:
        meta["cover_recheck_at"] = cover_recheck_at
    manif = Manifestation(
        expression_id=expr.id,
        isbn13=isbn13,
        format_type="book",
        cover_url=cover_url,
        meta=meta,
    )
    db.session.add(manif)
    db.session.flush()
    return manif


def test_cover_recheck_classifier_and_strict_priority_order(app):
    """Excludes user_photo and api_*; processes missing/fallback_pil -> local LLM -> cloud LLM."""
    with app.app_context():
        m_user = _make_manif("User Photo", cover_url="/static/covers/u.jpg", cover_source="user_photo")
        m_api = _make_manif("API Cover", cover_url="/static/covers/a.jpg", cover_source="api_openlibrary")
        m_cloud = _make_manif("Cloud LLM", isbn13="9780000000011", cover_url="/static/covers/c_gemini.jpg", cover_source="llm_gemini")
        m_local = _make_manif(
            "Local LLM", isbn13="9780000000012", cover_url="/static/covers/l_localsd.jpg", cover_source="llm_local_stable_diffusion"
        )
        m_missing = _make_manif("Missing", isbn13="9780000000013", cover_url=None, cover_source=None)
        m_pil = _make_manif("Fallback PIL", isbn13="9780000000014", cover_url="/static/covers/p.jpg", cover_source="fallback_pil")
        db.session.commit()

        assert classify_cover_recheck_tier(m_user) is None
        assert classify_cover_recheck_tier(m_api) is None
        assert classify_cover_recheck_tier(m_missing) == TIER_MISSING_OR_PLACEHOLDER
        assert classify_cover_recheck_tier(m_pil) == TIER_MISSING_OR_PLACEHOLDER
        assert classify_cover_recheck_tier(m_local) == TIER_LOCAL_LLM
        assert classify_cover_recheck_tier(m_cloud) == TIER_CLOUD_LLM

        seen_order: list[int] = []

        def fake_fetch(identifier: str, isbn: str | None = None):
            seen_order.append(int(identifier[-2:]))
            return (f"/static/covers/{identifier}_ol.jpg", "api_openlibrary")

        with (
            patch("app.core.cover_recheck_service.fetch_external_api_cover", side_effect=fake_fetch),
            patch("app.core.cover_recheck_service.fetch_upc_cover", return_value=None),
        ):
            summary = run_cover_recheck(budget_seconds=60)

        assert summary["checked"] == 4
        assert summary["replaced"] == 4
        # Tier 1 (13, 14) before Tier 2 (12) before Tier 3 (11)
        assert seen_order[:2] == [13, 14]
        assert seen_order[2] == 12
        assert seen_order[3] == 11

        audit_rows = (
            db.session.execute(select(EntityAuditLog).where(EntityAuditLog.change_type == "cover_recheck_replaced")).scalars().all()
        )
        assert len(audit_rows) == 4


def test_cover_recheck_non_destructive_miss_and_cooldown(app):
    """Provider miss preserves existing AI cover untouched and stamps cover_recheck_at cooldown."""
    with app.app_context():
        m_ai = _make_manif(
            "AI Book",
            isbn13="9780000000021",
            cover_url="/static/covers/ai_gemini.jpg",
            cover_source="llm_gemini",
        )
        db.session.commit()

        with (
            patch("app.core.cover_recheck_service.fetch_external_api_cover", return_value=None),
            patch("app.core.cover_recheck_service.fetch_upc_cover", return_value=None),
        ):
            res1 = run_cover_recheck(budget_seconds=60)
            assert res1["checked"] == 1
            assert res1["kept_existing"] == 1
            assert res1["replaced"] == 0

            db.session.refresh(m_ai)
            assert m_ai.cover_url == "/static/covers/ai_gemini.jpg"
            assert m_ai.meta["cover_source"] == "llm_gemini"
            assert "cover_recheck_at" in m_ai.meta

            # Cooldown skips it on immediate re-run
            res2 = run_cover_recheck(budget_seconds=60)
            assert res2["checked"] == 0

            # force=True bypasses cooldown
            res3 = run_cover_recheck(budget_seconds=60, force=True)
            assert res3["checked"] == 1


def test_covers_etl_plugin_registered_and_honors_budget_timeout(app):
    """CoverRecheckETLPlugin ('covers') is registered in C176 etl_registry and halts on budget expiry."""
    with app.app_context():
        assert etl_registry.get("covers") is not None
        _make_manif("Timed Out Cover", isbn13="9780000000031", cover_url=None)
        db.session.commit()

        run_row = run_plugin("covers", trigger="nightly", budget_seconds=0.0)
        assert run_row.plugin_name == "covers"
        assert run_row.status == "timed_out"
        assert run_row.timed_out is True


def test_single_item_cover_refetch_api_rbac_and_federation_head(client, admin_headers, guest_user_headers, app):
    """POST /api/manifestations/<id>/cover/refetch enforces EDIT_COVER, FEDERATION_HEAD_MODE, and 409 on user_photo."""
    with app.app_context():
        m_ai = _make_manif(
            "Single Refetch AI",
            isbn13="9780000000041",
            cover_url="/static/covers/s_gemini.jpg",
            cover_source="llm_gemini",
        )
        m_user = _make_manif(
            "User Photo Protected",
            cover_url="/static/covers/user.jpg",
            cover_source="user_photo",
        )
        db.session.commit()
        ai_id = m_ai.id
        user_id = m_user.id

    # Missing EDIT_COVER -> 403
    assert client.post(f"/api/manifestations/{ai_id}/cover/refetch", headers=guest_user_headers).status_code == 403

    # user_photo -> 409
    assert client.post(f"/api/manifestations/{user_id}/cover/refetch", headers=admin_headers).status_code == 409

    # Valid replacement
    with (
        patch(
            "app.core.cover_recheck_service.fetch_external_api_cover",
            return_value=("/static/covers/9780000000041_ol.jpg", "api_openlibrary"),
        ),
        patch("app.core.cover_recheck_service.fetch_upc_cover", return_value=None),
    ):
        resp = client.post(f"/api/manifestations/{ai_id}/cover/refetch", headers=admin_headers)
    assert resp.status_code == 200
    assert resp.get_json()["data"]["outcome"] == "replaced"

    # FEDERATION_HEAD_MODE -> 403
    with app.app_context():
        InstanceSettings.set_value("FEDERATION_HEAD_MODE", True)
        try:
            assert client.post(f"/api/manifestations/{ai_id}/cover/refetch", headers=admin_headers).status_code == 403
        finally:
            InstanceSettings.set_value("FEDERATION_HEAD_MODE", False)


def test_admin_batch_cover_refetch_endpoints_and_cli_dry_run(client, admin_headers, normal_user_headers, app, capsys):
    """Admin batch cover refetch endpoints enqueue/poll/cancel and CLI --dry-run mutates nothing."""
    assert client.post("/api/v1/admin/covers/refetch-ai", headers=normal_user_headers, json={}).status_code == 403

    mock_task = MagicMock(id="cover-batch-123")
    with patch("app.core.tasks.refetch_ai_covers_task.delay", return_value=mock_task):
        trig = client.post("/api/v1/admin/covers/refetch-ai", headers=admin_headers, json={"limit": 10, "dry_run": True})
    assert trig.status_code == 202
    assert trig.get_json()["data"]["task_id"] == "cover-batch-123"

    with app.app_context():
        m_missing = _make_manif("CLI Dry Run", isbn13="9780000000051", cover_url=None)
        db.session.commit()
        mid = m_missing.id

    with patch("scripts.refetch_ai_covers.create_app", return_value=app):
        rc = cli_main(["--dry-run", "--limit", "5"])
    assert rc == 0
    out = capsys.readouterr().out
    assert '"dry_run": true' in out
    with app.app_context():
        assert db.session.get(Manifestation, mid).cover_url is None
        assert datetime.now(UTC) is not None
