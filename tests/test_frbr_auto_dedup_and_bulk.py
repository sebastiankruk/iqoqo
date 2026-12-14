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
"""Tests for C177 Heuristic Auto-Dedup ETL Plugin & Bulk Duplicate Admin APIs."""

from __future__ import annotations

from unittest.mock import patch

from sqlalchemy import select

from app.core.duplicate_service import (
    DUPLICATE_RESOLUTION_HEURISTIC,
    DUPLICATE_RESOLUTION_LLAMA,
    DUPLICATE_STATUS_DISMISSED,
    DUPLICATE_STATUS_MERGED,
    DUPLICATE_STATUS_PENDING,
    DuplicateServiceError,
    run_heuristic_auto_merge,
)
from app.core.etl_orchestrator import etl_registry, run_plugin
from app.db import db
from app.db.core import (
    DuplicateCandidate,
    EntityAuditLog,
    Expression,
    Item,
    Manifestation,
    Work,
)


def _seed_manif_pair(title: str, *, isbn: str, items_on_second: int = 0) -> tuple[Manifestation, Manifestation]:
    w = Work(title=title)
    db.session.add(w)
    db.session.flush()
    e = Expression(work_id=w.id, content_type="text", language="en")
    db.session.add(e)
    db.session.flush()
    m1 = Manifestation(expression_id=e.id, ean=isbn, format_type="book", meta={"title": title})
    m2 = Manifestation(expression_id=e.id, ean=isbn, format_type="book", meta={"title": title})
    db.session.add_all([m1, m2])
    db.session.flush()
    if items_on_second > 0:
        from app.db.auth import User

        user = db.session.execute(select(User)).scalars().first()
        assert user is not None
        for _ in range(items_on_second):
            db.session.add(Item(manifestation_id=m2.id, owner_id=user.id, collection_status="available"))
        db.session.flush()
    return m1, m2


def test_heuristic_auto_merge_merges_heuristic_and_leaves_llama_pending(app, normal_user_headers):
    """'duplicates' ETL plugin auto-merges heuristic pairs into deterministic survivor and leaves llama pending."""
    with app.app_context():
        assert etl_registry.get("duplicates") is not None

        m1, m2 = _seed_manif_pair("Exact Dup Book", isbn="9780140449136", items_on_second=2)
        m3, m4 = _seed_manif_pair("Fuzzy Llama Book", isbn="9780140449137")

        c_heur = DuplicateCandidate(
            entity_tier="manifestation",
            source_id=m1.id,
            target_id=m2.id,
            resolution_source=DUPLICATE_RESOLUTION_HEURISTIC,
            status=DUPLICATE_STATUS_PENDING,
        )
        c_llama = DuplicateCandidate(
            entity_tier="manifestation",
            source_id=m3.id,
            target_id=m4.id,
            resolution_source=DUPLICATE_RESOLUTION_LLAMA,
            confidence=0.82,
            status=DUPLICATE_STATUS_PENDING,
        )
        db.session.add_all([c_heur, c_llama])
        db.session.commit()

        run_row = run_plugin("duplicates", trigger="nightly", budget_seconds=60)
        assert run_row.status == "completed"
        assert run_row.updated_count >= 1

        db.session.refresh(c_heur)
        db.session.refresh(c_llama)
        assert c_heur.status == DUPLICATE_STATUS_MERGED
        assert c_llama.status == DUPLICATE_STATUS_PENDING

        # m2 had 2 items so m2 must be the survivor
        assert db.session.get(Manifestation, m2.id) is not None
        assert db.session.get(Manifestation, m1.id) is None

        audit = (
            db.session.execute(
                select(EntityAuditLog).where(
                    EntityAuditLog.change_type == "auto_duplicate_merge",
                    EntityAuditLog.entity_id == m2.id,
                )
            )
            .scalars()
            .first()
        )
        assert audit is not None


def test_heuristic_auto_merge_rollback_isolation_and_budget_stop(app):
    """Per-pair failure rolls back cleanly without aborting other pairs, and budget_seconds stops work."""
    with app.app_context():
        m1, m2 = _seed_manif_pair("Conflict Pair", isbn="9780140449141")
        m3, m4 = _seed_manif_pair("Good Pair", isbn="9780140449142")

        c1 = DuplicateCandidate(
            entity_tier="manifestation",
            source_id=m1.id,
            target_id=m2.id,
            resolution_source=DUPLICATE_RESOLUTION_HEURISTIC,
            status=DUPLICATE_STATUS_PENDING,
        )
        c2 = DuplicateCandidate(
            entity_tier="manifestation",
            source_id=m3.id,
            target_id=m4.id,
            resolution_source=DUPLICATE_RESOLUTION_HEURISTIC,
            status=DUPLICATE_STATUS_PENDING,
        )
        db.session.add_all([c1, c2])
        db.session.commit()

        from app.core.duplicate_service import resolve_candidate_merge as real_merge

        def flaky_merge(cand, primary_id, user_id, **kwargs):
            if cand.id == c1.id:
                raise DuplicateServiceError("Simulated conflict")
            return real_merge(cand, primary_id, user_id, **kwargs)

        with (
            patch("app.core.duplicate_service.run_detection"),
            patch("app.core.duplicate_service.resolve_candidate_merge", side_effect=flaky_merge),
        ):
            summary = run_heuristic_auto_merge(budget_seconds=60)

        assert summary["failed"] == 1
        assert summary["merged"] == 1
        db.session.refresh(c1)
        db.session.refresh(c2)
        assert c1.status == DUPLICATE_STATUS_PENDING
        assert c2.status == DUPLICATE_STATUS_MERGED

        # Budget expired immediately -> timed_out=True
        with patch("app.core.duplicate_service.run_detection"):
            timed = run_heuristic_auto_merge(budget_seconds=0.0)
        assert timed["timed_out"] is True


def test_bulk_duplicate_endpoints_rbac_cap_and_isolation(client, admin_headers, normal_user_headers, app):
    """POST /api/admin/duplicates/bulk-dismiss and bulk-merge enforce RBAC, <=50 cap, and per-item isolation."""
    # Missing WRITE_METADATA -> 403
    assert client.post("/api/v1/admin/duplicates/bulk-dismiss", headers=normal_user_headers, json={"candidate_ids": [1]}).status_code == 403
    assert (
        client.post(
            "/api/v1/admin/duplicates/bulk-merge",
            headers=normal_user_headers,
            json={"items": [{"candidate_id": 1, "primary_id": 1}]},
        ).status_code
        == 403
    )

    # > 50 cap -> 400
    assert (
        client.post(
            "/api/v1/admin/duplicates/bulk-dismiss",
            headers=admin_headers,
            json={"candidate_ids": list(range(1, 52))},
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/api/v1/admin/duplicates/bulk-merge",
            headers=admin_headers,
            json={"items": [{"candidate_id": i, "primary_id": i} for i in range(1, 52)]},
        ).status_code
        == 400
    )

    with app.app_context():
        m1, m2 = _seed_manif_pair("Bulk Merge 1", isbn="9780140449151")
        m3, m4 = _seed_manif_pair("Bulk Dismiss 1", isbn="9780140449152")
        c_merge = DuplicateCandidate(
            entity_tier="manifestation",
            source_id=m1.id,
            target_id=m2.id,
            resolution_source=DUPLICATE_RESOLUTION_LLAMA,
            status=DUPLICATE_STATUS_PENDING,
        )
        c_dismiss = DuplicateCandidate(
            entity_tier="manifestation",
            source_id=m3.id,
            target_id=m4.id,
            resolution_source=DUPLICATE_RESOLUTION_LLAMA,
            status=DUPLICATE_STATUS_PENDING,
        )
        db.session.add_all([c_merge, c_dismiss])
        db.session.commit()
        merge_id, primary_id, dismiss_id = c_merge.id, m1.id, c_dismiss.id

    # Bulk dismiss with one valid + one missing candidate -> partial success isolation
    resp_d = client.post(
        "/api/v1/admin/duplicates/bulk-dismiss",
        headers=admin_headers,
        json={"candidate_ids": [dismiss_id, 999999]},
    )
    assert resp_d.status_code == 200
    data_d = resp_d.get_json()["data"]
    assert data_d["dismissed"] == 1
    assert data_d["failed"] == 1

    # Bulk merge with one valid + one invalid primary -> partial success isolation
    resp_m = client.post(
        "/api/v1/admin/duplicates/bulk-merge",
        headers=admin_headers,
        json={
            "items": [
                {"candidate_id": merge_id, "primary_id": primary_id},
                {"candidate_id": 999999, "primary_id": 1},
            ]
        },
    )
    assert resp_m.status_code == 200
    data_m = resp_m.get_json()["data"]
    assert data_m["merged"] == 1
    assert data_m["failed"] == 1

    with app.app_context():
        assert db.session.get(DuplicateCandidate, dismiss_id).status == DUPLICATE_STATUS_DISMISSED
        assert db.session.get(DuplicateCandidate, merge_id).status == DUPLICATE_STATUS_MERGED


def test_cluster_auto_merge_dismisses_orphaned_pairwise_candidates(app):
    """Merging a 3-entity cluster auto-dismisses orphaned pairwise candidates (no failed=N ghosts)."""
    with app.app_context():
        m1, m2 = _seed_manif_pair("Cluster Book", isbn="9780140449160")
        m3 = Manifestation(
            expression_id=m1.expression_id,
            format_type="book",
            isbn13="9780140449160",
        )
        db.session.add(m3)
        db.session.flush()
        c12 = DuplicateCandidate(
            entity_tier="manifestation",
            source_id=m1.id,
            target_id=m2.id,
            resolution_source=DUPLICATE_RESOLUTION_HEURISTIC,
            status=DUPLICATE_STATUS_PENDING,
        )
        c13 = DuplicateCandidate(
            entity_tier="manifestation",
            source_id=m1.id,
            target_id=m3.id,
            resolution_source=DUPLICATE_RESOLUTION_HEURISTIC,
            status=DUPLICATE_STATUS_PENDING,
        )
        c23 = DuplicateCandidate(
            entity_tier="manifestation",
            source_id=m2.id,
            target_id=m3.id,
            resolution_source=DUPLICATE_RESOLUTION_HEURISTIC,
            status=DUPLICATE_STATUS_PENDING,
        )
        db.session.add_all([c12, c13, c23])
        db.session.commit()
        c12_id, c13_id, c23_id = c12.id, c13.id, c23.id

        summary = run_heuristic_auto_merge()
        assert summary["failed"] == 0
        assert summary["merged"] == 2
        assert db.session.get(DuplicateCandidate, c12_id).status == DUPLICATE_STATUS_MERGED
        assert db.session.get(DuplicateCandidate, c13_id).status == DUPLICATE_STATUS_MERGED
        assert db.session.get(DuplicateCandidate, c23_id).status == DUPLICATE_STATUS_DISMISSED


def test_auto_merge_dismisses_preexisting_missing_entity_candidate(app):
    """Pre-existing pending candidates with deleted entities are auto-dismissed instead of failing."""
    with app.app_context():
        stale = DuplicateCandidate(
            entity_tier="manifestation",
            source_id=888881,
            target_id=888882,
            resolution_source=DUPLICATE_RESOLUTION_HEURISTIC,
            status=DUPLICATE_STATUS_PENDING,
        )
        db.session.add(stale)
        db.session.commit()
        stale_id = stale.id

        summary = run_heuristic_auto_merge()
        assert summary["failed"] == 0
        assert summary["skipped"] >= 1
        assert db.session.get(DuplicateCandidate, stale_id).status == DUPLICATE_STATUS_DISMISSED
