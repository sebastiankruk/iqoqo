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
"""Tests for scripts/clean_frbr_meta_drift.py and C170 ingestion tier purity."""

from __future__ import annotations

from unittest.mock import patch

import pytest

from app.core.frbr_service import get_or_create_book_manifestation
from app.core.ingest import IngestService
from app.db.core import Expression, Manifestation, Work, db
from scripts.clean_frbr_meta_drift import clean_frbr_meta_drift, main


def test_clean_frbr_meta_drift_dry_run_apply_and_idempotent(app) -> None:
    """Dry-run preserves drifted rows, --apply removes only cross-tier keys, and re-run is idempotent."""
    with app.app_context():
        work = Work(
            title="Drift Work",
            meta={"authors": ["Stanislaw Lem"], "publisher": "Leaked Publisher", "genres": ["Sci-Fi"]},
        )
        db.session.add(work)
        db.session.flush()

        expr = Expression(work_id=work.id, content_type="text", language="pl")
        db.session.add(expr)
        db.session.flush()

        manif = Manifestation(
            expression_id=expr.id,
            format="magazine",
            format_type="magazine",
            publisher="Valid Publisher",
            meta={
                "publisher": "Valid Publisher",
                "Authors": ["Leaked Author"],
                "mechanics": ["Dice"],
                "Mechanics": ["Hand Management"],
                "work_kind": "serial",
                "issn": "1234-5678",
                "issue_number": "7",
            },
        )
        db.session.add(manif)
        db.session.commit()

        work_id = work.id
        manif_id = manif.id

        dry_summary = clean_frbr_meta_drift(db.session, dry_run=True, batch_size=1)
        assert dry_summary["works_cleaned"] >= 1
        assert dry_summary["manifestations_cleaned"] >= 1

        refreshed_work = db.session.get(Work, work_id)
        refreshed_manif = db.session.get(Manifestation, manif_id)
        assert refreshed_work is not None and "publisher" in refreshed_work.meta
        assert refreshed_manif is not None and "Authors" in refreshed_manif.meta

        apply_summary = clean_frbr_meta_drift(db.session, dry_run=False, batch_size=1)
        assert apply_summary["works_cleaned"] >= 1
        assert apply_summary["manifestations_cleaned"] >= 1

        db.session.expire_all()
        clean_work = db.session.get(Work, work_id)
        clean_manif = db.session.get(Manifestation, manif_id)
        assert clean_work is not None
        assert "publisher" not in clean_work.meta
        assert clean_work.meta["authors"] == ["Stanislaw Lem"]
        assert clean_work.meta["genres"] == ["Sci-Fi"]

        assert clean_manif is not None
        for forbidden in ("Authors", "mechanics", "Mechanics", "work_kind", "issn"):
            assert forbidden not in clean_manif.meta
        assert clean_manif.meta["publisher"] == "Valid Publisher"
        assert clean_manif.meta["issue_number"] == "7"

        second_summary = clean_frbr_meta_drift(db.session, dry_run=False, batch_size=1)
        assert second_summary["works_cleaned"] == 0
        assert second_summary["manifestations_cleaned"] == 0


def test_clean_frbr_meta_drift_production_confirmation_guard(monkeypatch: pytest.MonkeyPatch) -> None:
    """Running --apply in production requires typing the target database name."""
    monkeypatch.setenv("FLASK_ENV", "production")
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:pw@localhost:5432/iqoqo_prod")
    monkeypatch.setattr("builtins.input", lambda _prompt: "wrong_db")

    with pytest.raises(RuntimeError, match="Confirmation mismatch"):
        main(["--apply"])


def test_ingest_and_book_helper_do_not_leak_cross_tier_meta_keys(app) -> None:
    """Serial/game/ISBN ingestion and book helper never leak publisher onto Work.meta or Authors/mechanics/work_kind/issn onto Manifestation.meta."""
    with app.app_context():
        serial_m = IngestService.ingest_serial_from_meta(
            {
                "title": "Clean Periodical",
                "Authors": ["Ignore Unknown"],
                "issn": "1507-5966",
                "publisher": "Serial House",
                "issue_number": "1",
                "publication_year": 2026,
            }
        )
        assert "publisher" not in (serial_m.expression.work.meta or {})
        for forbidden in ("Authors", "mechanics", "Mechanics", "work_kind", "issn"):
            assert forbidden not in (serial_m.meta or {})
        assert serial_m.expression.work.issn == "1507-5966"
        assert serial_m.publisher == "Serial House"

        with (
            patch("app.core.ingest.resolve_physical_media", return_value=None),
            patch(
                "app.core.ingest.fetch_bgg_metadata",
                return_value={
                    "title": "Clean Game",
                    "author": "Game Designer",
                    "Mechanics": ["Worker Placement"],
                    "mechanics": ["Worker Placement"],
                    "Authors": ["Game Designer"],
                    "format": "board_game",
                },
            ),
        ):
            game_m = IngestService.ingest_game_from_barcode("9990001112223")
            assert game_m.expression.work.meta["mechanics"] == ["Worker Placement"]
            for forbidden in ("Authors", "mechanics", "Mechanics", "work_kind", "issn"):
                assert forbidden not in (game_m.meta or {})

        book_m = get_or_create_book_manifestation(
            "9780553293357",
            "Foundation",
            authors=["Isaac Asimov"],
            publisher="Gnome Press",
        )
        assert book_m is not None
        assert "Authors" not in (book_m.meta or {})
        assert "Isaac Asimov" in (book_m.expression.work.meta or {}).get("authors", [])


def test_clean_frbr_meta_drift_multi_batch_keyset_pagination(app) -> None:
    """Keyset pagination cleans all drifted rows across multiple batches when row count > batch_size."""
    with app.app_context():
        work_ids = []
        manif_ids = []
        for idx in range(5):
            work = Work(
                title=f"MultiBatch Work {idx}",
                meta={"authors": [f"Author {idx}"], "publisher": f"Leaked Pub {idx}"},
            )
            db.session.add(work)
            db.session.flush()
            work_ids.append(work.id)

            expr = Expression(work_id=work.id, content_type="text", language="en")
            db.session.add(expr)
            db.session.flush()

            manif = Manifestation(
                expression_id=expr.id,
                format="hardcover",
                meta={"Authors": [f"Leaked Author {idx}"], "title": f"Manif {idx}"},
            )
            db.session.add(manif)
            db.session.flush()
            manif_ids.append(manif.id)
        db.session.commit()

        stats = clean_frbr_meta_drift(db.session, dry_run=False, batch_size=2)
        assert stats["works_inspected"] >= 5
        assert stats["works_cleaned"] >= 5
        assert stats["manifestations_inspected"] >= 5
        assert stats["manifestations_cleaned"] >= 5

        db.session.expire_all()
        for wid in work_ids:
            w = db.session.get(Work, wid)
            assert w is not None
            assert "publisher" not in (w.meta or {})
            assert "authors" in (w.meta or {})
        for mid in manif_ids:
            m = db.session.get(Manifestation, mid)
            assert m is not None
            assert "Authors" not in (m.meta or {})
            assert "title" in (m.meta or {})


def test_clean_frbr_meta_drift_cleans_orphaned_semantic_links(app) -> None:
    """Orphaned SemanticLink rows for deleted entities are counted in dry-run and deleted in --apply."""
    from app.db.contributions import Contributor
    from app.db.core import SemanticLink

    with app.app_context():
        work = Work(title="Live Work", meta={})
        db.session.add(work)
        db.session.flush()
        contrib = Contributor(name="Live Contributor", type="person")
        db.session.add(contrib)
        db.session.flush()

        live_link = SemanticLink(
            entity_type="work",
            entity_id=work.id,
            authority="wikidata",
            external_uri="https://www.wikidata.org/entity/Q1",
            status="accepted",
        )
        orphan_expr_link = SemanticLink(
            entity_type="expression",
            entity_id=999999,
            authority="wikidata",
            external_uri="https://www.wikidata.org/entity/Q2",
            status="accepted",
        )
        orphan_contrib_link = SemanticLink(
            entity_type="contributor",
            entity_id=888888,
            authority="dbpedia",
            external_uri="http://dbpedia.org/resource/Orphan",
            status="accepted",
        )
        db.session.add_all([live_link, orphan_expr_link, orphan_contrib_link])
        db.session.commit()

        live_id = live_link.id
        orphan_ids = [orphan_expr_link.id, orphan_contrib_link.id]

        dry_stats = clean_frbr_meta_drift(db.session, dry_run=True, batch_size=1)
        assert dry_stats["orphaned_semantic_links_cleaned"] >= 2
        for oid in orphan_ids:
            assert db.session.get(SemanticLink, oid) is not None

        apply_stats = clean_frbr_meta_drift(db.session, dry_run=False, batch_size=1)
        assert apply_stats["orphaned_semantic_links_cleaned"] >= 2
        db.session.expire_all()
        assert db.session.get(SemanticLink, live_id) is not None
        for oid in orphan_ids:
            assert db.session.get(SemanticLink, oid) is None
