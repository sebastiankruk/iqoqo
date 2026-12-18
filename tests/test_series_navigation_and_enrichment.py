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
"""Tests for multi-series decimal ordering, navigation, scoped RDF, and external retrieval (C189)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from unittest.mock import MagicMock, patch

from rdflib import Graph, Literal, Namespace, URIRef
from rdflib.namespace import RDF, XSD

from app.api.auth import generate_internal_jwt
from app.core.etl_orchestrator import ETLRunContext, etl_registry
from app.core.frbr_service import serialize_collection_to_rdf
from app.core.ingest import IngestService
from app.core.permissions import PermissionName, RoleName
from app.core.series_enrichment_service import apply_series_hints_for_work, enrich_work_series_from_providers, run_series_enrichment
from app.core.series_service import format_sequence_display, parse_sequence_order
from app.db import db
from app.db.auth import Permission, Role, User
from app.db.contributions import WorkSeriesMembership
from app.db.core import (
    EntityAuditLog,
    Expression,
    Item,
    Manifestation,
    RawMetadataSnapshot,
    SemanticLink,
    UserWorkIntent,
    Work,
    WorkRelation,
)
from app.utils.http_client import SSRFError
from app.utils.isbn import _lookup_biblioteka_narodowa_outcome, _lookup_open_library_outcome
from app.utils.tmdb import fetch_tmdb_collection_series

SCHEMA = Namespace("https://schema.org/")


def _auth_header(user: User) -> dict[str, str]:
    token = generate_internal_jwt(user)
    return {"Authorization": f"Bearer {token}"}


def _grant_role(user: User, role_name: RoleName, perm_names: tuple[str, ...]) -> None:
    role = Role.query.filter_by(name=role_name.value).first()
    if role is None:
        role = Role(name=role_name.value)
        db.session.add(role)
        db.session.flush()
    for p_name in perm_names:
        perm = Permission.query.filter_by(name=p_name).first()
        if perm is None:
            perm = Permission(name=p_name)
            db.session.add(perm)
            db.session.flush()
        if perm not in role.permissions:
            role.permissions.append(perm)
    if role not in user.roles:
        user.roles.append(role)


def test_multi_series_decimal_order_and_independent_neighbors(app, client) -> None:
    """Verify independent Prev/Next neighbors across two series and sequel_to fallback."""
    assert parse_sequence_order("1.500") == (Decimal("1.500"), 1)
    assert format_sequence_display(Decimal("1.500")) == "1.5"
    assert format_sequence_display(Decimal("2.000"), "Vol 2") == "Vol 2"

    with app.app_context():
        series_a = Work(title="Series A", work_kind="series")
        series_b = Work(title="Series B", work_kind="series")
        w_a1 = Work(title="A1")
        w_target = Work(title="Bridge Novel")
        w_a3 = Work(title="A3")
        w_b1 = Work(title="B1")
        w_b2 = Work(title="B2")
        standalone_1 = Work(title="Origin")
        standalone_2 = Work(title="Sequel")
        db.session.add_all([series_a, series_b, w_a1, w_target, w_a3, w_b1, w_b2, standalone_1, standalone_2])
        db.session.flush()

        db.session.add_all(
            [
                WorkSeriesMembership(work_id=w_a1.id, series_work_id=series_a.id, sequence_order=Decimal("1.0")),
                WorkSeriesMembership(work_id=w_target.id, series_work_id=series_a.id, sequence_order=Decimal("2.0"), volume_label="Book 2"),
                WorkSeriesMembership(work_id=w_a3.id, series_work_id=series_a.id, sequence_order=Decimal("3.0")),
                WorkSeriesMembership(work_id=w_b1.id, series_work_id=series_b.id, sequence_order=Decimal("1.0")),
                WorkSeriesMembership(
                    work_id=w_target.id, series_work_id=series_b.id, sequence_order=Decimal("1.5"), volume_label="Interlude 1.5"
                ),
                WorkSeriesMembership(work_id=w_b2.id, series_work_id=series_b.id, sequence_order=Decimal("2.0")),
                WorkRelation(source_work_id=standalone_2.id, target_work_id=standalone_1.id, relation_type="sequel_to"),
            ]
        )
        db.session.commit()
        ids = {
            "sa": series_a.id,
            "sb": series_b.id,
            "a1": w_a1.id,
            "w": w_target.id,
            "a3": w_a3.id,
            "b1": w_b1.id,
            "b2": w_b2.id,
            "s1": standalone_1.id,
            "s2": standalone_2.id,
        }

    # Check GET /api/works/<W>
    res = client.get(f"/api/works/{ids['w']}")
    assert res.status_code == 200
    payload = res.get_json()["data"]
    memberships = {m["series_work_id"]: m for m in payload["series_memberships"]}
    assert set(memberships.keys()) == {ids["sa"], ids["sb"]}

    assert memberships[ids["sa"]]["previous_work"]["id"] == ids["a1"]
    assert memberships[ids["sa"]]["next_work"]["id"] == ids["a3"]
    assert memberships[ids["sa"]]["sequence_order"] == 2.0
    assert memberships[ids["sa"]]["volume_label"] == "Book 2"

    assert memberships[ids["sb"]]["previous_work"]["id"] == ids["b1"]
    assert memberships[ids["sb"]]["next_work"]["id"] == ids["b2"]
    assert memberships[ids["sb"]]["sequence_order"] == 1.5
    assert memberships[ids["sb"]]["volume_label"] == "Interlude 1.5"

    # Check GET /api/works/<W>/series matches
    res_series = client.get(f"/api/works/{ids['w']}/series")
    assert res_series.status_code == 200
    assert len(res_series.get_json()["data"]) == 2

    # Check sequel_to fallback for uncontained standalone works
    res_s2 = client.get(f"/api/works/{ids['s2']}")
    assert res_s2.status_code == 200
    rel_s2 = res_s2.get_json()["data"]["related_sequence_links"]
    assert [p["id"] for p in rel_s2["predecessors"]] == [ids["s1"]]
    assert rel_s2["successors"] == []

    res_s1 = client.get(f"/api/works/{ids['s1']}")
    assert res_s1.status_code == 200
    rel_s1 = res_s1.get_json()["data"]["related_sequence_links"]
    assert [s["id"] for s in rel_s1["successors"]] == [ids["s2"]]


def test_series_shelf_pagination_badges_and_curator_reorder(app, client) -> None:
    """Verify paginated Series Shelf progress badges, RBAC reorder, FEDERATION_HEAD_MODE, and audit logs."""
    with app.app_context():
        basic_user = User(email="basic_series@iqoqo.local", public_username="basic_series")
        curator = User(email="curator_series@iqoqo.local", public_username="curator_series")
        db.session.add_all([basic_user, curator])
        db.session.flush()
        _grant_role(basic_user, RoleName.USER, (PermissionName.WRITE_ITEM.value,))
        _grant_role(curator, RoleName.CONTRIBUTOR, (PermissionName.WRITE_METADATA.value, PermissionName.WRITE_ITEM.value))

        series = Work(title="Mistborn Era 1", work_kind="series")
        w1 = Work(title="The Eleventh Metal")
        w2 = Work(title="The Final Empire")
        w3 = Work(title="The Well of Ascension")
        db.session.add_all([series, w1, w2, w3])
        db.session.flush()

        e1 = Expression(work_id=w1.id, content_type="text", language="en")
        e2 = Expression(work_id=w2.id, content_type="text", language="en")
        db.session.add_all([e1, e2])
        db.session.flush()

        m1 = Manifestation(expression_id=e1.id, format="ebook", cover_url="https://covers.example/1.jpg")
        m2 = Manifestation(expression_id=e2.id, format="hardcover", cover_url="https://covers.example/2.jpg")
        db.session.add_all([m1, m2])
        db.session.flush()

        # Curator owns and read w2, and has w3 on wishlist
        db.session.add(Item(manifestation_id=m2.id, owner_id=curator.id, status="read", is_hidden=False))
        db.session.add(UserWorkIntent(user_id=curator.id, work_id=w3.id, status="want_to_read"))

        db.session.add_all(
            [
                WorkSeriesMembership(work_id=w2.id, series_work_id=series.id, sequence_order=Decimal("1.0"), source="wikidata"),
                WorkSeriesMembership(
                    work_id=w1.id, series_work_id=series.id, sequence_order=Decimal("0.5"), volume_label="Prequel", source="manual"
                ),
                WorkSeriesMembership(work_id=w3.id, series_work_id=series.id, sequence_order=Decimal("2.0"), source="wikidata"),
            ]
        )
        db.session.commit()
        sid, w1_id, w2_id, w3_id = series.id, w1.id, w2.id, w3.id
        basic_hdr = _auth_header(basic_user)
        curator_hdr = _auth_header(curator)

    # Paginated GET series-entries ordered cleanly 0.5 -> 1.0 -> 2.0
    res = client.get(f"/api/works/{sid}/series-entries?limit=2&offset=0", headers=curator_hdr)
    assert res.status_code == 200
    shelf_data = res.get_json()["data"]
    assert shelf_data["summary"] == {"total_entries": 3, "owned_count": 1, "read_count": 1, "wishlist_count": 1}
    assert shelf_data["pagination"] == {"total": 3, "limit": 2, "offset": 0, "has_more": True}
    assert [e["work_id"] for e in shelf_data["entries"]] == [w1_id, w2_id]
    assert shelf_data["entries"][0]["volume_label"] == "Prequel"
    assert shelf_data["entries"][1]["user_owns"] is True
    assert shelf_data["entries"][1]["work_reading_status"] == "read"

    res_page2 = client.get(f"/api/works/{sid}/series-entries?limit=2&offset=2", headers=curator_hdr)
    assert res_page2.status_code == 200
    p2_data = res_page2.get_json()["data"]
    assert len(p2_data["entries"]) == 1
    assert p2_data["entries"][0]["work_id"] == w3_id
    assert p2_data["entries"][0]["in_wishlist"] is True

    # RBAC: basic user without WRITE_METADATA gets 403 on reorder & fetch
    assert (
        client.patch(
            f"/api/works/{sid}/series-entries/reorder",
            json={"entries": [{"work_id": w1_id, "sequence_order": 0.1}]},
            headers=basic_hdr,
        ).status_code
        == 403
    )
    assert client.post(f"/api/works/{w1_id}/series/fetch", headers=basic_hdr).status_code == 403

    # FEDERATION_HEAD_MODE rejects reorder
    app.config["FEDERATION_HEAD_MODE"] = True
    try:
        assert (
            client.patch(
                f"/api/works/{sid}/series-entries/reorder",
                json={"entries": [{"work_id": w1_id, "sequence_order": 0.1}]},
                headers=curator_hdr,
            ).status_code
            == 403
        )
    finally:
        app.config["FEDERATION_HEAD_MODE"] = False

    # Valid curator reorder flips order cleanly and records EntityAuditLog
    reorder_res = client.patch(
        f"/api/works/{sid}/series-entries/reorder",
        json={
            "entries": [
                {"work_id": w2_id, "sequence_order": 1.0, "volume_label": "Book I"},
                {"work_id": w1_id, "sequence_order": 1.5, "volume_label": "Short Story 1.5"},
            ]
        },
        headers=curator_hdr,
    )
    assert reorder_res.status_code == 200
    updated_entries = reorder_res.get_json()["data"]
    assert [e["work_id"] for e in updated_entries] == [w2_id, w1_id, w3_id]
    assert updated_entries[0]["source"] == "manual"
    assert updated_entries[1]["sequence_order"] == 1.5
    assert updated_entries[1]["volume_label"] == "Short Story 1.5"

    with app.app_context():
        audit = EntityAuditLog.query.filter_by(entity_type="work", entity_id=sid, change_type="series_entries_reordered").first()
        assert audit is not None

    # POST auto-creates new series container by series_title
    attach_res = client.post(
        f"/api/works/{w2_id}/series",
        json={"series_title": "The Cosmere", "sequence_order": 2.5, "volume_label": "Cosmere 2.5"},
        headers=curator_hdr,
    )
    assert attach_res.status_code == 200
    attached = attach_res.get_json()["data"]
    assert attached["title"] == "The Cosmere"
    assert attached["sequence_order"] == 2.5
    assert attached["volume_label"] == "Cosmere 2.5"


def test_scoped_rdf_list_item_prevents_multi_series_collision(app) -> None:
    """Emit CreativeWorkSeries and scoped ListItem nodes so two series never collide."""
    with app.app_context():
        sa = Work(title="Series Alpha", work_kind="series")
        sb = Work(title="Series Beta", work_kind="series")
        w1 = Work(title="Alpha One")
        w_shared = Work(title="Shared Core")
        w3 = Work(title="Alpha Three")
        db.session.add_all([sa, sb, w1, w_shared, w3])
        db.session.flush()
        db.session.add_all(
            [
                WorkSeriesMembership(work_id=w1.id, series_work_id=sa.id, sequence_order=Decimal("1.0")),
                WorkSeriesMembership(work_id=w_shared.id, series_work_id=sa.id, sequence_order=Decimal("2.0")),
                WorkSeriesMembership(work_id=w3.id, series_work_id=sa.id, sequence_order=Decimal("3.0")),
                WorkSeriesMembership(work_id=w_shared.id, series_work_id=sb.id, sequence_order=Decimal("1.5")),
            ]
        )
        db.session.commit()

        ttl = serialize_collection_to_rdf([w_shared], "http://testserver", output_format="turtle")
        g = Graph()
        g.parse(data=ttl, format="turtle")

        sa_uri = URIRef(f"http://testserver/works/{sa.id}")
        sb_uri = URIRef(f"http://testserver/works/{sb.id}")
        shared_uri = URIRef(f"http://testserver/works/{w_shared.id}")
        li_a = URIRef(f"http://testserver/works/{sa.id}#entry-{w_shared.id}")
        li_b = URIRef(f"http://testserver/works/{sb.id}#entry-{w_shared.id}")

        assert (sa_uri, RDF.type, SCHEMA.CreativeWorkSeries) in g
        assert (sb_uri, RDF.type, SCHEMA.CreativeWorkSeries) in g
        assert (shared_uri, SCHEMA.partOfSeries, sa_uri) in g
        assert (shared_uri, SCHEMA.partOfSeries, sb_uri) in g

        assert (li_a, RDF.type, SCHEMA.ListItem) in g
        assert (li_a, SCHEMA.item, shared_uri) in g
        assert (li_a, SCHEMA.isPartOf, sa_uri) in g
        assert (li_a, SCHEMA.previousItem, URIRef(f"http://testserver/works/{sa.id}#entry-{w1.id}")) in g
        assert (li_a, SCHEMA.nextItem, URIRef(f"http://testserver/works/{sa.id}#entry-{w3.id}")) in g

        assert (li_b, RDF.type, SCHEMA.ListItem) in g
        assert (li_b, SCHEMA.position, Literal("1.5", datatype=XSD.decimal)) in g
        assert (li_b, SCHEMA.previousItem, None) not in g


def test_wikidata_enrichment_preserves_manual_links_and_stages_lake(app, client) -> None:
    """Wikidata P179/P1545 retrieval stages Metadata Lake snapshots and leaves manual links untouched."""
    with app.app_context():
        curator = User(email="wd_curator@iqoqo.local", public_username="wd_curator")
        manual_series = Work(title="Manual Custom Shelf", work_kind="series")
        book = Work(title="Children of Dune", meta={"content_type": "text"})
        db.session.add_all([curator, manual_series, book])
        db.session.flush()
        _grant_role(curator, RoleName.CONTRIBUTOR, (PermissionName.WRITE_METADATA.value,))

        db.session.add(
            WorkSeriesMembership(
                work_id=book.id,
                series_work_id=manual_series.id,
                sequence_order=Decimal("9.0"),
                volume_label="Manual Vol 9",
                source="manual",
            )
        )
        db.session.add(
            SemanticLink(
                entity_type="work",
                entity_id=book.id,
                authority="wikidata",
                external_uri="http://www.wikidata.org/entity/Q603227",
                status="accepted",
            )
        )
        db.session.commit()
        wid = book.id
        manual_sid = manual_series.id
        hdr = _auth_header(curator)

    wd_entity_resp = MagicMock()
    wd_entity_resp.json.return_value = {
        "entities": {
            "Q603227": {
                "claims": {
                    "P179": [
                        {
                            "mainsnak": {"datavalue": {"value": {"id": "Q1342632"}}},
                            "qualifiers": {"P1545": [{"datavalue": {"value": "3"}}]},
                        }
                    ],
                    "P155": [{"mainsnak": {"datavalue": {"value": {"id": "Q514122"}}}}],
                }
            }
        }
    }
    wd_label_resp = MagicMock()
    wd_label_resp.json.return_value = {
        "entities": {
            "Q1342632": {"labels": {"en": {"value": "Dune Chronicles"}}},
        }
    }

    with patch("app.core.series_enrichment_service.safe_get", side_effect=[wd_entity_resp, wd_label_resp]):
        res = client.post(f"/api/works/{wid}/series/fetch", headers=hdr)

    assert res.status_code == 200
    body = res.get_json()["data"]
    assert len(body["attached"]) == 1
    assert body["attached"][0]["title"] == "Dune Chronicles"
    assert body["attached"][0]["sequence_order"] == 3.0
    assert body["attached"][0]["source"] == "wikidata"
    assert body["attached"][0]["external_series_id"] == "wikidata:Q1342632"

    with app.app_context():
        manual_row = WorkSeriesMembership.query.filter_by(work_id=wid, series_work_id=manual_sid).first()
        assert manual_row is not None
        assert manual_row.source == "manual"
        assert float(manual_row.sequence_order) == 9.0
        assert manual_row.volume_label == "Manual Vol 9"
        snap = RawMetadataSnapshot.query.filter_by(source="wikidata", work_id=wid).first()
        assert snap is not None


def test_tmdb_collection_and_isbn_marc_extractors_and_ingest_hints(app) -> None:
    """Verify TMDB belongs_to_collection ordering, OpenLibrary/BN MARC 490/830, and silent miss."""
    # 1. TMDB collection parts chronological sort
    movie_resp = MagicMock()
    movie_resp.json.return_value = {
        "id": 438631,
        "belongs_to_collection": {"id": 726871, "name": "Dune Collection"},
    }
    col_resp = MagicMock()
    col_resp.json.return_value = {
        "id": 726871,
        "name": "Dune Collection",
        "parts": [
            {"id": 693134, "release_date": "2024-02-27"},
            {"id": 438631, "release_date": "2021-09-15"},
        ],
    }
    with app.app_context():
        app.config["TMDB_API_KEY"] = "test-tmdb-key"
        with patch("app.utils.tmdb.safe_get", side_effect=[movie_resp, col_resp]):
            col_hint = fetch_tmdb_collection_series(438631, media_type="movie")
    assert col_hint is not None
    assert col_hint["series_title"] == "Dune Collection"
    assert col_hint["sequence_order"] == 1.0
    assert col_hint["external_series_id"] == "tmdb:collection:726871"

    # 2. OpenLibrary series parser
    ol_resp = MagicMock()
    ol_resp.json.return_value = {
        "ISBN:9780765311788": {
            "title": "Mistborn",
            "authors": [{"name": "Brandon Sanderson"}],
            "series": ["Mistborn, Book 1.5"],
        }
    }
    with patch("app.utils.isbn._make_session") as mock_sess:
        mock_sess.return_value.get.return_value = ol_resp
        ol_out = _lookup_open_library_outcome("9780765311788")
    assert ol_out.metadata is not None
    assert ol_out.metadata["series_hints"][0]["series_title"] == "Mistborn"
    assert ol_out.metadata["series_hints"][0]["sequence_order"] == 1.5
    assert ol_out.metadata["series_hints"][0]["source"] == "openlibrary"

    # 3. Biblioteka Narodowa MARC 490/830 parser + DataIngestor hook
    bn_resp = MagicMock()
    bn_resp.json.return_value = {
        "bibs": [
            {
                "title": "Czas pogardy /",
                "author": "Sapkowski, Andrzej",
                "publisher": "SuperNOWA",
                "marc": {
                    "fields": [
                        {"490": {"subfields": [{"a": "Wiedźmin ;"}, {"v": "t. 4"}]}},
                    ]
                },
            }
        ]
    }
    with patch("app.utils.isbn._make_session") as mock_sess_bn:
        mock_sess_bn.return_value.get.return_value = bn_resp
        bn_out = _lookup_biblioteka_narodowa_outcome("9788375780666")
    assert bn_out.metadata is not None
    assert bn_out.metadata["series_hints"][0]["series_title"] == "Wiedźmin"
    assert bn_out.metadata["series_hints"][0]["sequence_order"] == 4.0
    assert bn_out.metadata["series_hints"][0]["volume_label"] == "t. 4"
    assert bn_out.metadata["series_hints"][0]["source"] == "bn_marc"

    with app.app_context():
        with (
            patch("app.core.ingest.fetch_isbn_metadata", return_value=bn_out.metadata),
            patch("app.core.ingest.start_cover_processing"),
        ):
            man = IngestService.ingest_from_isbn("9788375780666")
            work_id = man.expression.work_id
            mship = WorkSeriesMembership.query.filter_by(work_id=work_id).first()
            assert mship is not None
            assert mship.series.title == "Wiedźmin"
            assert float(mship.sequence_order) == 4.0

        # Silent no-hallucination when external providers return empty
        lonely = Work(title="Unmatched Work")
        db.session.add(lonely)
        db.session.commit()
        count_before = Work.query.count()
        out_none = enrich_work_series_from_providers(lonely.id)
        assert out_none["attached"] == []
        assert Work.query.count() == count_before


def test_c176_series_etl_plugin_cooldown_and_budget_halt(app) -> None:
    """Verify 'series' plugin registration, cooldown skipping, and budget enforcement."""
    with app.app_context():
        assert etl_registry.get("series") is not None

        recent_work = Work(
            title="Recently Checked",
            meta={"series_checked_at": datetime.now(UTC).isoformat()},
        )
        stale_work = Work(
            title="Stale Series Check",
            meta={"series_checked_at": (datetime.now(UTC) - timedelta(days=45)).isoformat()},
        )
        db.session.add_all([recent_work, stale_work])
        db.session.commit()
        recent_id, stale_id = recent_work.id, stale_work.id

        ctx = ETLRunContext(trigger="test", budget_seconds=5.0, cooldown_days=30, dry_run=False, force=False)
        called_ids: list[int] = []

        def _fake_enrich(wid: int, **kwargs):
            called_ids.append(wid)
            return {"work_id": wid, "attached": [], "skipped_manual": 0, "providers_checked": ["wikidata"]}

        with patch("app.core.series_enrichment_service.enrich_work_series_from_providers", side_effect=_fake_enrich):
            res = run_series_enrichment(5.0, ctx, cooldown_days=30, force=False)

        assert recent_id not in called_ids
        assert stale_id in called_ids
        assert res.timed_out is False

        # Budget already expired -> halts immediately
        expired_ctx = ETLRunContext(trigger="test", budget_seconds=0.0, cooldown_days=30)
        res_exp = run_series_enrichment(0.0, expired_ctx)
        assert res_exp.timed_out is True


def test_series_media_bucket_isolation_and_error_guards(app, client) -> None:
    """Verify homonymous series stay isolated by media bucket and error endpoints fail cleanly."""
    with app.app_context():
        book_w = Work(title="Foundation (Novel)")
        movie_w = Work(title="Foundation (Film)")
        db.session.add_all([book_w, movie_w])
        db.session.flush()
        db.session.add_all(
            [
                Expression(work_id=book_w.id, content_type="text", language="en"),
                Expression(work_id=movie_w.id, content_type="movie", language="en"),
            ]
        )
        db.session.commit()

        apply_series_hints_for_work(
            book_w,
            [{"series_title": "Foundation", "sequence_order": 1.0, "source": "openlibrary"}],
        )
        apply_series_hints_for_work(
            movie_w,
            [{"series_title": "Foundation", "sequence_order": 1.0, "source": "tmdb"}],
        )
        db.session.commit()

        containers = Work.query.filter_by(title="Foundation", work_kind="series").order_by(Work.id.asc()).all()
        assert len(containers) == 2
        buckets = {c.meta.get("content_bucket") for c in containers}
        assert buckets == {"book", "video"}

        # Graceful SSRF rejection handling on Wikidata lookup
        book_w.meta = {"wikidata_qid": "Q123456"}
        db.session.commit()
        with patch("app.core.series_enrichment_service.safe_get", side_effect=SSRFError("Blocked host")):
            out = enrich_work_series_from_providers(book_w.id)
        assert out["attached"] == []

    # Endpoint error guards
    assert client.get("/api/works/1/series-entries?limit=abc").status_code == 400
    assert client.get("/api/works/99999999/series-entries").status_code == 404


def test_series_shelf_includes_friends_only_and_private_owned_items(app, client) -> None:
    """Series Shelf MUST show user_owns=True and accurate owned_count for owner's friends_only and private copies."""
    import uuid

    from app.api.auth import generate_internal_jwt
    from app.core.permissions import PermissionName, RoleName
    from app.db.auth import Permission, Role, User
    from app.db.core import Item, Manifestation

    with app.app_context():
        user = User(
            id=uuid.uuid4(),
            email="series_owner@example.com",
            public_username="series_owner",
            password_hash="fake",
            visibility="friends_only",
            default_item_visibility="friends_only",
        )
        role = Role.query.filter_by(name=RoleName.USER.value).first() or Role(name=RoleName.USER.value)
        perm = Permission.query.filter_by(name=PermissionName.WRITE_METADATA.value).first() or Permission(
            name=PermissionName.WRITE_METADATA.value
        )
        db.session.add_all([role, perm])
        db.session.flush()
        if perm not in role.permissions:
            role.permissions.append(perm)
        user.roles.append(role)
        db.session.add(user)

        series_w = Work(title="Private Series", work_kind="series", meta={"content_bucket": "book"})
        w1 = Work(title="Hidden Book 1")
        w2 = Work(title="Hidden Book 2")
        db.session.add_all([series_w, w1, w2])
        db.session.flush()

        e1 = Expression(work_id=w1.id, content_type="text", language="en")
        e2 = Expression(work_id=w2.id, content_type="text", language="en")
        db.session.add_all([e1, e2])
        db.session.flush()

        m1 = Manifestation(expression_id=e1.id, format="paperback", format_type="paperback")
        m2 = Manifestation(expression_id=e2.id, format="paperback", format_type="paperback")
        db.session.add_all([m1, m2])
        db.session.flush()

        it1 = Item(manifestation_id=m1.id, owner_id=user.id, visibility="friends_only")
        it2 = Item(manifestation_id=m2.id, owner_id=user.id, visibility="private")
        db.session.add_all([it1, it2])
        db.session.flush()

        db.session.add_all(
            [
                WorkSeriesMembership(work_id=w1.id, series_work_id=series_w.id, sequence=1, sequence_order=Decimal("1.0"), source="manual"),
                WorkSeriesMembership(work_id=w2.id, series_work_id=series_w.id, sequence=2, sequence_order=Decimal("2.0"), source="manual"),
            ]
        )
        db.session.commit()

        token = generate_internal_jwt(user)
        headers = {"Authorization": f"Bearer {token}"}
        series_id = series_w.id
        it1_id, it2_id = it1.id, it2.id

    res = client.get(f"/api/works/{series_id}/series-entries", headers=headers)
    assert res.status_code == 200
    payload = res.get_json()["data"]
    assert payload["summary"]["owned_count"] == 2
    assert {e["owned_item_id"] for e in payload["entries"]} == {it1_id, it2_id}
    assert all(e["user_owns"] is True for e in payload["entries"])

    oversized = [{"work_id": i, "sequence_order": str(i)} for i in range(1, 205)]
    cap_res = client.patch(
        f"/api/works/{series_id}/series-entries/reorder",
        json={"entries": oversized},
        headers=headers,
    )
    assert cap_res.status_code == 400
