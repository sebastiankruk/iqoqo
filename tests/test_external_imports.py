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
