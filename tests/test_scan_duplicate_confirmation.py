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
"""Tests for POST /api/scan owned-item duplicate confirmation (C175)."""

from __future__ import annotations

from unittest.mock import patch

from app.core.permissions import PermissionName
from app.db import db
from app.db.core import Expression, Item, Manifestation, Work
from app.db.models import Permission, Role, User


def _make_user(email: str) -> User:
    user = User(email=email, google_id=f"google:{email}", is_active=True)
    role = Role.query.filter_by(name="collector_c175").first()
    if not role:
        role = Role(name="collector_c175")
        db.session.add(role)
        db.session.flush()
    for perm_name in (PermissionName.WRITE_ITEM.value,):
        perm = Permission.query.filter_by(name=perm_name).first()
        if not perm:
            perm = Permission(name=perm_name)
            db.session.add(perm)
            db.session.flush()
        if perm not in role.permissions:
            role.permissions.append(perm)
    user.roles.append(role)
    db.session.add(user)
    db.session.flush()
    return user


def test_scan_duplicate_confirmation_manifestation_work_and_isolation(app, client) -> None:
    """POST /api/scan returns 409 for caller-owned manifestation/work duplicates unless confirm_duplicate=True."""
    with app.app_context():
        owner = _make_user("owner_c175@iqoqo.org")
        other = _make_user("other_c175@iqoqo.org")

        work = Work(title="C175 Solaris", meta={})
        db.session.add(work)
        db.session.flush()
        expr = Expression(work_id=work.id, content_type="text", language="pl")
        db.session.add(expr)
        db.session.flush()

        manif_owned = Manifestation(expression_id=expr.id, isbn13="9788308001751", format="hardcover", meta={"title": "Solaris HC"})
        manif_sibling = Manifestation(expression_id=expr.id, isbn13="9788308001752", format="paperback", meta={"title": "Solaris PB"})
        db.session.add_all([manif_owned, manif_sibling])
        db.session.flush()

        owned_item = Item(manifestation_id=manif_owned.id, owner_id=owner.id, physical_location="Shelf A", status="read")
        db.session.add(owned_item)
        db.session.commit()

        owner_id = str(owner.id)
        other_id = str(other.id)
        manif_owned_id = manif_owned.id
        manif_sibling_id = manif_sibling.id
        owned_item_id = owned_item.id

    # 1. Exact manifestation duplicate -> 409
    with (
        patch("jwt.decode", return_value={"sub": owner_id, "jti": "c175-1", "exp": 9999999999}),
        patch("app.api.decorators._is_token_revoked", return_value=False),
    ):
        resp = client.post(
            "/api/scan",
            json={"manifestation_id": manif_owned_id, "policy": "inventory"},
            headers={"Authorization": "Bearer mock-1"},
        )
        assert resp.status_code == 409
        body = resp.get_json()
        assert body["success"] is False
        assert body["data"]["status"] == "duplicate_item_confirmation_required"
        assert body["data"]["match_level"] == "manifestation"
        assert body["data"]["existing_items"][0]["id"] == owned_item_id

        # 2. Sibling edition under same Work -> 409 with match_level="work"
        resp_work = client.post(
            "/api/scan",
            json={"manifestation_id": manif_sibling_id, "policy": "inventory"},
            headers={"Authorization": "Bearer mock-1"},
        )
        assert resp_work.status_code == 409
        assert resp_work.get_json()["data"]["match_level"] == "work"

        # 3. Confirmed duplicate -> 201 creates second copy
        resp_confirm = client.post(
            "/api/scan",
            json={"manifestation_id": manif_owned_id, "policy": "inventory", "confirm_duplicate": True},
            headers={"Authorization": "Bearer mock-1"},
        )
        assert resp_confirm.status_code == 201
        assert resp_confirm.get_json()["data"]["item_id"] != owned_item_id

        # 4. Wishlist policy is unaffected
        resp_wish = client.post(
            "/api/scan",
            json={"manifestation_id": manif_owned_id, "policy": "wishlist"},
            headers={"Authorization": "Bearer mock-1"},
        )
        assert resp_wish.status_code in (200, 201)

    # 5. Another user scanning the same manifestation is NOT blocked
    with (
        patch("jwt.decode", return_value={"sub": other_id, "jti": "c175-2", "exp": 9999999999}),
        patch("app.api.decorators._is_token_revoked", return_value=False),
    ):
        resp_other = client.post(
            "/api/scan",
            json={"manifestation_id": manif_owned_id, "policy": "inventory"},
            headers={"Authorization": "Bearer mock-2"},
        )
        assert resp_other.status_code == 201
