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
"""Tests for scripts/verify_ai_cover_bindings.py."""

from __future__ import annotations

from uuid import uuid4

from app.db import db
from app.db.core import EntityAuditLog
from app.db.models import Expression, Item, Manifestation, User, Work
from scripts.verify_ai_cover_bindings import inspect_manifestation_cover, verify_and_repair_ai_covers


def _seed_manif(
    title: str, isbn13: str | None = None, cover_url: str | None = None, meta: dict | None = None
) -> tuple[Manifestation, Item]:
    user = User(email=f"cover_{uuid4().hex[:8]}@iqoqo.local", public_username=f"cov_{uuid4().hex[:8]}", visibility="public")
    db.session.add(user)
    db.session.flush()

    work = Work(title=title, meta={})
    db.session.add(work)
    db.session.flush()
    expr = Expression(work_id=work.id, content_type="text", language="en")
    db.session.add(expr)
    db.session.flush()
    manif = Manifestation(
        expression_id=expr.id,
        format="hardcover",
        isbn13=isbn13,
        cover_url=cover_url,
        meta=meta or {},
    )
    db.session.add(manif)
    db.session.flush()
    item = Item(manifestation_id=manif.id, owner_id=user.id, visibility="public", is_hidden=False)
    db.session.add(item)
    db.session.commit()
    return manif, item


def test_inspect_manifestation_cover_detects_all_mismatch_modes(app) -> None:
    """inspect_manifestation_cover detects item, manifestation, ISBN, and pure-int mismatches."""
    with app.app_context():
        m_target, item_target = _seed_manif("Target Book", isbn13="9780441172719")
        m_other, item_other = _seed_manif("Other Book", isbn13="9780553293357")

        # 1. Item-prefixed mismatch
        m_other.cover_url = f"/static/covers/item_{item_target.id}_gemini.png"
        mismatch, reason = inspect_manifestation_cover(m_other)
        assert mismatch is True
        assert reason is not None and f"Item #{item_target.id}" in reason

        # 2. Manifestation-prefixed mismatch
        m_other.cover_url = f"/static/covers/manifestation_{m_target.id}_openai.jpg"
        mismatch, reason = inspect_manifestation_cover(m_other)
        assert mismatch is True
        assert reason is not None and f"Manifestation #{m_target.id}" in reason

        # 3. ISBN mismatch
        m_other.cover_url = "/static/covers/9780441172719_dalle.webp"
        mismatch, reason = inspect_manifestation_cover(m_other)
        assert mismatch is True
        assert reason is not None and "9780441172719" in reason

        # 4. Pure integer mismatch (manif ID or item ID)
        m_other.cover_url = f"/static/covers/{m_target.id}_localsd.png"
        mismatch, reason = inspect_manifestation_cover(m_other)
        assert mismatch is True
        assert reason is not None and f"#{m_target.id}" in reason

        # 5. Matching manifestation cover passes cleanly
        m_target.cover_url = f"/static/covers/manifestation_{m_target.id}_gemini.png"
        mismatch, reason = inspect_manifestation_cover(m_target)
        assert mismatch is False
        assert reason is None
        assert item_other.id > 0


def test_verify_and_repair_ai_covers_dry_run_apply_and_requeue(app) -> None:
    """Dry-run leaves DB untouched; --apply + --requeue unbinds cover, logs EntityAuditLog, and resets items."""
    with app.app_context():
        m_owner, _ = _seed_manif("Owner Edition", isbn13="9780140449136")
        m_broken, item_broken = _seed_manif(
            "Broken Edition",
            isbn13="9780140449266",
            cover_url=f"/static/covers/manifestation_{m_owner.id}_gemini.png",
            meta={"cover_source": "llm_gemini", "title": "Broken Edition"},
        )

        # Dry-run detects mismatch without mutating
        inspected, mismatches = verify_and_repair_ai_covers(apply_changes=False, batch_size=1)
        assert inspected >= 2
        assert mismatches >= 1
        db.session.refresh(m_broken)
        assert m_broken.cover_url is not None

        # Apply + requeue unbinds, clears cover_source, records audit log, and resets item cover_status
        inspected, mismatches = verify_and_repair_ai_covers(apply_changes=True, batch_size=1, requeue=True)
        assert inspected >= 2
        assert mismatches >= 1

        db.session.expire_all()
        repaired = db.session.get(Manifestation, m_broken.id)
        assert repaired is not None
        assert repaired.cover_url is None
        assert "cover_source" not in (repaired.meta or {})

        repaired_item = db.session.get(Item, item_broken.id)
        assert repaired_item is not None
        assert getattr(repaired_item, "cover_status", None) == "pending"
        assert getattr(repaired_item, "cover_url", None) is None

        audit = EntityAuditLog.query.filter_by(
            entity_type="manifestation",
            entity_id=m_broken.id,
            change_type="ai_cover_unbind",
        ).first()
        assert audit is not None
