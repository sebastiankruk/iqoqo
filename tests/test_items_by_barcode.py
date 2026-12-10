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
"""Tests for GET /api/items/by-barcode/<barcode> (C174)."""

from __future__ import annotations

from unittest.mock import patch

from app.db import db
from app.db.core import Expression, Item, Manifestation, Work
from app.db.models import User


def _make_user(email: str) -> User:
    user = User(email=email, google_id=f"google:{email}", is_active=True)
    db.session.add(user)
    db.session.flush()
    return user


def _auth_headers(user: User, jti: str) -> dict[str, str]:
    return {"Authorization": f"Bearer mock-{jti}"}


def test_by_barcode_owned_single_multi_and_privacy_isolation(app, client) -> None:
    """Resolves caller-owned single/multi copies, falls back to catalog Manifestation, and never leaks other users' Items."""
    with app.app_context():
        owner = _make_user("owner_c174@iqoqo.org")
        other = _make_user("other_c174@iqoqo.org")

        work = Work(title="C174 Dune", meta={})
        db.session.add(work)
        db.session.flush()
        expr = Expression(work_id=work.id, content_type="text", language="en")
        db.session.add(expr)
        db.session.flush()

        manif_single = Manifestation(expression_id=expr.id, isbn13="9780441172719", format="paperback", meta={})
        manif_multi = Manifestation(expression_id=expr.id, ean="5099968421024", format="vinyl", meta={})
        manif_other_only = Manifestation(expression_id=expr.id, upc="075678642128", format="cd", meta={})
        db.session.add_all([manif_single, manif_multi, manif_other_only])
        db.session.flush()

        owner_single = Item(manifestation_id=manif_single.id, owner_id=owner.id, local_barcode="LOC-174-A", status="reading")
        owner_multi_1 = Item(manifestation_id=manif_multi.id, owner_id=owner.id, physical_location="Living Room", status="read")
        owner_multi_2 = Item(manifestation_id=manif_multi.id, owner_id=owner.id, physical_location="Studio", status="unread")
        other_private = Item(
            manifestation_id=manif_other_only.id,
            owner_id=other.id,
            local_barcode="PRIVATE-OTHER-999",
            visibility="private",
            status="reading",
        )
        db.session.add_all([owner_single, owner_multi_1, owner_multi_2, other_private])
        db.session.commit()

        owner_id = str(owner.id)
        single_id = owner_single.id
        multi_manif_id = manif_multi.id
        other_manif_id = manif_other_only.id

    with (
        patch("jwt.decode", return_value={"sub": owner_id, "jti": "c174-1", "exp": 9999999999}),
        patch("app.api.decorators._is_token_revoked", return_value=False),
    ):
        # 1. Single owned copy via hyphenated ISBN-13
        r_single = client.get("/api/items/by-barcode/978-0-441-17271-9", headers=_auth_headers(owner, "1"))
        assert r_single.status_code == 200
        d_single = r_single.get_json()["data"]
        assert d_single["found"] is True
        assert d_single["item_id"] == single_id
        assert d_single["route"] == f"/item/{single_id}"
        assert d_single["owned_count"] == 1

        # 2. Single owned copy via local_barcode
        r_local = client.get("/api/items/by-barcode/LOC-174-A", headers=_auth_headers(owner, "1"))
        assert r_local.status_code == 200
        assert r_local.get_json()["data"]["item_id"] == single_id

        # 3. Multiple owned copies -> returns items[] and collection route
        r_multi = client.get("/api/items/by-barcode/5099968421024", headers=_auth_headers(owner, "1"))
        assert r_multi.status_code == 200
        d_multi = r_multi.get_json()["data"]
        assert d_multi["found"] is True
        assert d_multi["owned_count"] == 2
        assert len(d_multi["items"]) == 2
        assert d_multi["manifestation_id"] == multi_manif_id
        assert d_multi["route"] == "/collection?q=5099968421024"

        # 4. Other user's private local_barcode is never leaked
        r_priv = client.get("/api/items/by-barcode/PRIVATE-OTHER-999", headers=_auth_headers(owner, "1"))
        assert r_priv.status_code == 200
        assert r_priv.get_json()["data"]["found"] is False

        # 5. Catalog-only manifestation owned only by other user -> returns manifestation_id, item_id=None
        r_cat = client.get("/api/items/by-barcode/075678642128", headers=_auth_headers(owner, "1"))
        assert r_cat.status_code == 200
        d_cat = r_cat.get_json()["data"]
        assert d_cat["found"] is True
        assert d_cat["item_id"] is None
        assert d_cat["manifestation_id"] == other_manif_id
        assert d_cat["route"] == f"/manifestation/{other_manif_id}"
        assert d_cat["owned_count"] == 0

    # 6. Anonymous caller also gets catalog-only manifestation without any private items
    r_anon = client.get("/api/items/by-barcode/075678642128")
    assert r_anon.status_code == 200
    assert r_anon.get_json()["data"]["item_id"] is None
    assert r_anon.get_json()["data"]["manifestation_id"] == other_manif_id
