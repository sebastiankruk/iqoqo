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
"""Tests for C161 Goodreads & Discogs external collection import service and APIs."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from sqlalchemy import select

from app.core.import_service import execute_import_rows, parse_discogs_csv, parse_goodreads_csv, sanitize_csv_cell
from app.core.permissions import PermissionName
from app.core.tasks import import_external_collection_task
from app.db import db
from app.db.models import (
    Item,
    ItemStatusLog,
    Manifestation,
    Permission,
    RawMetadataSnapshot,
    Role,
    SocialFeedback,
    User,
    UserWorkIntent,
    Work,
)


def _make_user(email: str, with_write_item: bool = True) -> User:
    user = User(email=email, google_id=f"google:{email}", is_active=True)
    if with_write_item:
        role = Role(name=f"role_{email}")
        db.session.add(role)
        db.session.flush()
        perm = Permission.query.filter_by(name=PermissionName.WRITE_ITEM.value).first()
        if not perm:
            perm = Permission(name=PermissionName.WRITE_ITEM.value)
            db.session.add(perm)
            db.session.flush()
        role.permissions.append(perm)
        user.roles.append(role)
    db.session.add(user)
    db.session.commit()
    return user


GOODREADS_SAMPLE = (
    "Book Id,Title,Author,ISBN,ISBN13,My Rating,Publisher,Binding,Year Published,Date Read,Bookshelves,Exclusive Shelf\n"
    '101,=CMD("calc")Dune,Frank Herbert,="0441172717",="9780441172719",5,Chilton,Hardcover,1965,2026/01/15,"sci-fi, classic",read\n'
    '102,Hyperion,Dan Simmons,="0553283685",="9780553283686",0,Bantam,Paperback,1989,,to-read,to-read\n'
)

DISCOGS_SAMPLE = (
    "Catalog#,Artist,Title,Label,Format,Rating,Released,release_id,CollectionFolder\n"
    'CL 1355,Miles Davis,Kind of Blue,Columbia,"Vinyl, LP",5,1959,9001,Jazz Shelf\n'
)


def test_parse_goodreads_and_discogs_neutralizes_formulas() -> None:
    """Formula prefixes (=, +, -, @) are stripped on parsed CSV cells."""
    assert sanitize_csv_cell("=SUM(A1)") == "SUM(A1)"
    assert sanitize_csv_cell("+1+1") == "1+1"
    gr_rows = parse_goodreads_csv(GOODREADS_SAMPLE)
    assert len(gr_rows) == 2
    assert not gr_rows[0]["title"].startswith("=")
    assert gr_rows[0]["isbn13"] == "9780441172719"
    assert gr_rows[0]["format"] == "book"
    assert gr_rows[0]["status"] == "read"
    assert gr_rows[0]["my_rating"] == 5

    dc_rows = parse_discogs_csv(DISCOGS_SAMPLE)
    assert len(dc_rows) == 1
    assert dc_rows[0]["format"] == "vinyl"
    assert dc_rows[0]["physical_location"] == "Jazz Shelf"
    assert dc_rows[0]["catalog_number"] == "CL 1355"


def test_import_preview_commit_and_idempotency(app, client) -> None:
    """Preview classifies rows, commit stages RawMetadataSnapshot and creates FRBR records with skip_owned."""
    with app.app_context():
        user = _make_user("imp_c161@iqoqo.org", with_write_item=True)
        plain = _make_user("plain_c161@iqoqo.org", with_write_item=False)
        uid = str(user.id)
        plain_uid = str(plain.id)

    # RBAC check
    with (
        patch("jwt.decode", return_value={"sub": plain_uid, "jti": "c161-p", "exp": 9999999999}),
        patch("app.api.decorators._is_token_revoked", return_value=False),
    ):
        r_forbid = client.post(
            "/api/imports/preview",
            json={"source": "goodreads_csv", "csv_content": GOODREADS_SAMPLE},
            headers={"Authorization": "Bearer mock-p"},
        )
        assert r_forbid.status_code == 403

    with (
        patch("jwt.decode", return_value={"sub": uid, "jti": "c161-u", "exp": 9999999999}),
        patch("app.api.decorators._is_token_revoked", return_value=False),
    ):
        r_prev = client.post(
            "/api/imports/preview",
            json={"source": "goodreads_csv", "csv_content": GOODREADS_SAMPLE},
            headers={"Authorization": "Bearer mock-u"},
        )
        assert r_prev.status_code == 200
        prev_data = r_prev.get_json()["data"]
        assert prev_data["counts"]["total"] == 2
        assert prev_data["counts"]["will_create_new"] == 2
        preview_id = prev_data["preview_id"]

        # Federation Head Mode rejects commit
        with patch("app.api.federation_guard.is_federation_head_mode", return_value=True):
            r_head = client.post(
                "/api/imports/commit",
                json={"preview_id": preview_id},
                headers={"Authorization": "Bearer mock-u"},
            )
            assert r_head.status_code == 403

        # Standard commit dispatches async Celery task
        mock_task = MagicMock()
        mock_task.id = "import-task-161"
        with patch("app.api.imports.import_external_collection_task.delay", return_value=mock_task) as mock_delay:
            r_commit = client.post(
                "/api/imports/commit",
                json={"preview_id": preview_id, "visibility": "friends_only"},
                headers={"Authorization": "Bearer mock-u"},
            )
            assert r_commit.status_code == 202
            assert r_commit.get_json()["data"]["task_id"] == "import-task-161"
            mock_delay.assert_called_once()

    # Execute the task synchronously in app context
    with app.app_context():
        result = import_external_collection_task.run(
            user_id=uid,
            preview_id=preview_id,
            visibility="friends_only",
            skip_owned=True,
            import_to_read_as_wishlist=True,
        )
        assert result["status"] == "completed"
        assert result["created_items"] == 1
        assert result["created_wishlist"] == 1

        # Verify FRBR mapping + Metadata Lake snapshot + StatusLog + SocialFeedback + UserWorkIntent
        snaps = db.session.execute(select(RawMetadataSnapshot).where(RawMetadataSnapshot.source == "goodreads_csv")).scalars().all()
        assert len(snaps) == 2

        items = db.session.execute(select(Item)).scalars().all()
        assert len(items) == 1
        assert items[0].status == "read"
        assert items[0].visibility == "friends_only"
        assert db.session.execute(select(ItemStatusLog).where(ItemStatusLog.item_id == items[0].id)).scalar_one_or_none() is not None
        assert db.session.execute(select(SocialFeedback).where(SocialFeedback.rating == 5)).scalar_one_or_none() is not None
        assert db.session.execute(select(UserWorkIntent).where(UserWorkIntent.status == "want_to_read")).scalar_one_or_none() is not None

        # Re-running with skip_owned=True skips the owned item
        gr_rows = parse_goodreads_csv(GOODREADS_SAMPLE)
        second = execute_import_rows(user.id, "goodreads_csv", gr_rows, skip_owned=True, import_to_read_as_wishlist=True)
        assert second["created_items"] == 0
        assert second["skipped_owned"] == 1

        # Discogs import stores physical_location and vinyl format
        dc_rows = parse_discogs_csv(DISCOGS_SAMPLE)
        dc_res = execute_import_rows(user.id, "discogs_csv", dc_rows, skip_owned=True)
        assert dc_res["created_items"] == 1
        vinyl_manif = db.session.execute(select(Manifestation).where(Manifestation.catalog_number == "CL 1355")).scalar_one_or_none()
        assert vinyl_manif is not None and vinyl_manif.format == "vinyl"
        assert db.session.execute(select(Work).where(Work.title == "Kind of Blue")).scalar_one_or_none() is not None


def test_import_preview_survives_volatile_cache_miss_via_metadata_lake(app) -> None:
    """Import previews remain retrievable across separate workers even if in-memory cache misses."""
    from app.core.cache import cache
    from app.core.import_service import get_cached_preview, preview_import_rows

    with app.app_context():
        user = _make_user("lake-preview@test.local")
        rows = parse_goodreads_csv(GOODREADS_SAMPLE)
        preview = preview_import_rows(user.id, "goodreads_csv", rows)
        preview_id = preview["preview_id"]

        # Simulate separate Gunicorn/Celery worker process with empty SimpleCache
        cache.clear()
        restored = get_cached_preview(user.id, preview_id)
        assert restored is not None
        assert restored["source"] == "goodreads_csv"
        assert len(restored["rows"]) == 2


def test_import_task_status_isolated_per_user(app, client) -> None:
    """Another user cannot inspect a foreign import task status via GET /api/imports/tasks/<id>."""
    with app.app_context():
        user_a = _make_user("owner_a@iqoqo.org", with_write_item=True)
        user_b = _make_user("other_b@iqoqo.org", with_write_item=True)
        uid_a = str(user_a.id)
        uid_b = str(user_b.id)

    with (
        patch("jwt.decode", return_value={"sub": uid_a, "jti": "c192-a", "exp": 9999999999}),
        patch("app.api.decorators._is_token_revoked", return_value=False),
    ):
        r_prev = client.post(
            "/api/imports/preview",
            json={"source": "goodreads_csv", "csv_content": GOODREADS_SAMPLE},
            headers={"Authorization": "Bearer mock-a"},
        )
        preview_id = r_prev.get_json()["data"]["preview_id"]
        mock_task = MagicMock()
        mock_task.id = "import-task-iso-192"
        with patch("app.api.imports.import_external_collection_task.delay", return_value=mock_task):
            r_commit = client.post(
                "/api/imports/commit",
                json={"preview_id": preview_id},
                headers={"Authorization": "Bearer mock-a"},
            )
            assert r_commit.status_code == 202

    fake_res = MagicMock(state="SUCCESS", info={}, result={"status": "completed", "owner_id": uid_a, "created_items": 1})
    with (
        patch("celery.result.AsyncResult", return_value=fake_res),
        patch("jwt.decode", return_value={"sub": uid_b, "jti": "c192-b", "exp": 9999999999}),
        patch("app.api.decorators._is_token_revoked", return_value=False),
    ):
        r_other = client.get("/api/imports/tasks/import-task-iso-192", headers={"Authorization": "Bearer mock-b"})
        assert r_other.status_code == 404

    with (
        patch("celery.result.AsyncResult", return_value=fake_res),
        patch("jwt.decode", return_value={"sub": uid_a, "jti": "c192-a2", "exp": 9999999999}),
        patch("app.api.decorators._is_token_revoked", return_value=False),
    ):
        r_owner = client.get("/api/imports/tasks/import-task-iso-192", headers={"Authorization": "Bearer mock-a"})
        assert r_owner.status_code == 200
        assert "owner_id" not in r_owner.get_json()["data"]


def test_discogs_api_pagination_and_upstream_error_mapping(app, client) -> None:
    """Discogs API paginates past page 1 and maps Timeout/RequestException to 503/502."""
    import requests as req_lib

    from app.core.import_service import fetch_discogs_user_collection

    page1 = MagicMock(status_code=200)
    page1.json.return_value = {
        "pagination": {"pages": 2},
        "releases": [
            {"id": i, "basic_information": {"title": f"Album {i}", "labels": [{"catno": "none", "name": "Lbl"}]}} for i in range(1, 101)
        ],
    }
    page2 = MagicMock(status_code=200)
    page2.json.return_value = {
        "pagination": {"pages": 2},
        "releases": [{"id": 101, "basic_information": {"title": "Album 101", "labels": [{"catno": "CAT-101", "name": "Lbl"}]}}],
    }

    with patch("app.core.import_service.requests.get", side_effect=[page1, page2]) as mock_get:
        rows = fetch_discogs_user_collection("collector", max_rows=150)
        assert len(rows) == 101
        assert mock_get.call_count == 2
        assert rows[0]["catalog_number"] is None  # "none" placeholder ignored
        assert rows[100]["catalog_number"] == "CAT-101"

    with app.app_context():
        user = _make_user("discogs_err@iqoqo.org", with_write_item=True)
        uid = str(user.id)

    with (
        patch("jwt.decode", return_value={"sub": uid, "jti": "c192-d", "exp": 9999999999}),
        patch("app.api.decorators._is_token_revoked", return_value=False),
        patch("app.core.import_service.requests.get", side_effect=req_lib.Timeout("timed out")),
    ):
        r_timeout = client.post(
            "/api/imports/preview",
            json={"source": "discogs_api", "username": "collector"},
            headers={"Authorization": "Bearer mock-d"},
        )
        assert r_timeout.status_code == 503

    with (
        patch("jwt.decode", return_value={"sub": uid, "jti": "c192-d2", "exp": 9999999999}),
        patch("app.api.decorators._is_token_revoked", return_value=False),
        patch("app.core.import_service.requests.get", side_effect=req_lib.ConnectionError("dns fail")),
    ):
        r_conn = client.post(
            "/api/imports/preview",
            json={"source": "discogs_api", "username": "collector"},
            headers={"Authorization": "Bearer mock-d"},
        )
        assert r_conn.status_code == 502


def test_preview_batch_prefetch_none_catno_and_lake_cleanup(app, client) -> None:
    """Preview uses bounded SQL queries, ignores 'none' catalog#, skips meta.publisher, and cleans up staging."""
    from sqlalchemy import event

    from app.core.import_service import preview_import_rows

    with app.app_context():
        user = _make_user("batch_perf@iqoqo.org", with_write_item=True)
        uid = str(user.id)
        dc_none_csv = "Catalog#,Artist,Title,Label,Format,Rating,Released,release_id,CollectionFolder\n" + "\n".join(
            f"none,Artist {i},Unique Record {i},Indie,Vinyl,4,2020,{5000 + i},Main" for i in range(30)
        )
        rows = parse_discogs_csv(dc_none_csv)
        assert all(r["catalog_number"] is None for r in rows)

        select_count = 0

        def _count_selects(_conn, _cursor, statement, _params, _ctx, _many):
            nonlocal select_count
            if statement.lstrip().upper().startswith("SELECT"):
                select_count += 1

        event.listen(db.engine, "before_cursor_execute", _count_selects)
        try:
            prev = preview_import_rows(user.id, "discogs_csv", rows)
        finally:
            event.remove(db.engine, "before_cursor_execute", _count_selects)

        assert prev["counts"]["will_create_new"] == 30
        assert select_count <= 6
        preview_id = prev["preview_id"]

        # Admin Metadata Lake listing hides transient import_preview blobs by default
        assert (
            db.session.execute(
                select(RawMetadataSnapshot).where(
                    RawMetadataSnapshot.source == "import_preview",
                    RawMetadataSnapshot.external_id == f"{user.id}:{preview_id}",
                )
            ).scalar_one_or_none()
            is not None
        )

        # Commit task purges import_preview snapshot and avoids Manifestation.meta["publisher"]
        res = import_external_collection_task.run(user_id=uid, preview_id=preview_id)
        assert res["status"] == "completed"
        assert res["created_items"] == 30
        assert (
            db.session.execute(
                select(RawMetadataSnapshot).where(
                    RawMetadataSnapshot.source == "import_preview",
                    RawMetadataSnapshot.external_id == f"{user.id}:{preview_id}",
                )
            ).scalar_one_or_none()
            is None
        )
        sample_manif = db.session.execute(select(Manifestation).where(Manifestation.publisher == "Indie")).scalars().first()
        assert sample_manif is not None
        assert "publisher" not in (sample_manif.meta or {})


def test_discogs_music_status_performer_role_and_partial_dates(app) -> None:
    """Discogs music defaults to want_to_listen/performer ExpressionContribution; Goodreads normalizes ISBN-10 and partial dates."""
    from app.core.import_service import _parse_date
    from app.db.models import ExpressionContribution, WorkContribution

    assert _parse_date("2024-05") is not None
    assert _parse_date("2024") is not None
    assert _parse_date("2024-05-01T12:00:00Z") is not None
    assert _parse_date("Jan 15, 2024") is not None

    gr_isbn10_csv = (
        "Book Id,Title,Author,ISBN,ISBN13,My Rating,Publisher,Binding,Year Published,Date Read,Bookshelves,Exclusive Shelf\n"
        '77,ISBN10 Only Book,Test Author,="0306406152",,4,Press Co,Hardcover,2020,2024-05,,read\n'
    )
    gr_rows = parse_goodreads_csv(gr_isbn10_csv)
    assert gr_rows[0]["isbn13"] == "9780306406157"

    dc_rows = parse_discogs_csv(DISCOGS_SAMPLE)
    assert dc_rows[0]["status"] == "want_to_listen"

    with app.app_context():
        user = _make_user("discogs_role@iqoqo.org", with_write_item=True)
        res = execute_import_rows(user.id, "discogs_csv", dc_rows)
        assert res["created_items"] == 1

        item = db.session.execute(select(Item).where(Item.owner_id == user.id)).scalar_one()
        assert item.status == "want_to_listen"
        expr_contribs = (
            db.session.execute(
                select(ExpressionContribution).where(ExpressionContribution.expression_id == item.manifestation.expression_id)
            )
            .scalars()
            .all()
        )
        assert len(expr_contribs) == 1
        assert expr_contribs[0].role == "performer"
        assert (
            db.session.execute(select(WorkContribution).where(WorkContribution.work_id == item.manifestation.expression.work_id))
            .scalars()
            .all()
            == []
        )
