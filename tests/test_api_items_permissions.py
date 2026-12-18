"""
Security audit tests for the Items API based on RBAC rules.
Validates the @require_permission decorators for new intents.
"""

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
# along with this program.  If not, see <https://www.gnu.org/licenses/>.

import json

import pytest


def test_add_to_library_requires_write_permission(client, guest_user_headers):
    """Ensure GUEST roles receive 403 Forbidden when trying to add physical items."""
    payload = {"Title": "Dune", "Format": "BOOK"}

    response = client.post("/api/items/manual", data=json.dumps(payload), headers=guest_user_headers, content_type="application/json")

    assert response.status_code == 403
    data = response.get_json()
    assert "Forbidden" in data.get("error", "")
    assert data.get("missing_permission") == "write:item"


def test_add_item_requires_write_permission_scan(client, guest_user_headers):
    """Ensure GUEST roles receive 403 Forbidden when trying to scan and add items."""
    payload = {"barcode": "9780441172719", "collection_status": "available"}

    response = client.post("/api/scan", data=json.dumps(payload), headers=guest_user_headers, content_type="application/json")

    assert response.status_code == 403
    data = response.get_json()
    assert data.get("missing_permission") == "write:item"


def test_standard_user_with_update_item_cannot_mutate_or_read_logs_of_other_users_item(app, client):
    """Ensure RoleName.USER with update:item & read:metadata cannot mutate, hide, or read logs of another user's private item."""
    from app.api.auth import generate_internal_jwt
    from app.core.permissions import PermissionName
    from app.db.models import Expression, Item, Manifestation, Permission, Role, User, Work, db

    with app.app_context():
        role = Role(name="standard_user_bola_test")
        for pname in (PermissionName.WRITE_ITEM, PermissionName.UPDATE_ITEM, PermissionName.READ_METADATA):
            perm = Permission.query.filter_by(name=pname).first()
            if not perm:
                perm = Permission(name=pname)
                db.session.add(perm)
            role.permissions.append(perm)
        db.session.add(role)

        owner = User(email="owner_bola@iqoqo.local", display_name="Owner BOLA")
        attacker = User(email="attacker_bola@iqoqo.local", display_name="Attacker BOLA")
        owner.roles.append(role)
        attacker.roles.append(role)
        db.session.add_all([owner, attacker])
        db.session.flush()

        work = Work(title="Original Shared Title", meta={"authors": ["Original Author"]})
        db.session.add(work)
        db.session.flush()
        expr = Expression(work_id=work.id, content_type="text", language="en")
        db.session.add(expr)
        db.session.flush()
        manif = Manifestation(expression_id=expr.id, isbn13="9781234509876", meta={"Title": "Original Shared Title"})
        db.session.add(manif)
        db.session.flush()

        private_item = Item(
            manifestation_id=manif.id,
            owner_id=owner.id,
            status="want_to_read",
            collection_status="available",
            visibility="private",
            is_hidden=True,
        )
        db.session.add(private_item)
        db.session.commit()

        item_id = private_item.id
        work_id = work.id
        manif_id = manif.id
        attacker_headers = {"Authorization": f"Bearer {generate_internal_jwt(attacker)}"}
        owner_headers = {"Authorization": f"Bearer {generate_internal_jwt(owner)}"}

    # Attacker cannot read private item detail, mutate it, toggle visibility, or read its logs
    assert client.get(f"/api/items/{item_id}", headers=attacker_headers).status_code == 404
    assert client.put(f"/api/items/{item_id}", json={"status": "read"}, headers=attacker_headers).status_code == 404
    assert client.patch(f"/api/items/{item_id}/visibility", json={"is_hidden": False}, headers=attacker_headers).status_code == 404
    assert client.get(f"/api/items/{item_id}/logs", headers=attacker_headers).status_code == 403

    # Attacker shelving own copy via POST /api/item/<isbn> must NOT overwrite shared Work/Manifestation metadata
    resp_add = client.post(
        "/api/item/9781234509876",
        json={"Title": "Hijacked Title", "Authors": ["Hijacker"]},
        headers=attacker_headers,
    )
    assert resp_add.status_code == 200
    with app.app_context():
        assert db.session.get(Work, work_id).title == "Original Shared Title"
        assert db.session.get(Manifestation, manif_id).meta.get("Title") == "Original Shared Title"

    # Owner toggling visibility keeps visibility and is_hidden synchronized
    resp_vis = client.patch(f"/api/items/{item_id}/visibility", json={"is_hidden": False}, headers=owner_headers)
    assert resp_vis.status_code == 200
    with app.app_context():
        refreshed = db.session.get(Item, item_id)
        assert refreshed.is_hidden is False
        assert refreshed.visibility == "public"


def test_item_access_helpers_dict_and_batch(app):
    """Verify is_item_publicly_visible enforces dict visibility and prefetch_owner_visibility_context."""
    from app.core.item_access import is_item_publicly_visible, prefetch_owner_visibility_context
    from app.db.models import User, db

    with app.app_context():
        owner = User(email="vis_dict@iqoqo.local", default_item_visibility="public")
        db.session.add(owner)
        db.session.commit()
        cache = prefetch_owner_visibility_context([owner.id])
        assert not is_item_publicly_visible({"owner_id": owner.id, "is_hidden": False, "visibility": "friends_only"}, owner_cache=cache)
        assert not is_item_publicly_visible({"owner_id": owner.id, "is_hidden": False, "visibility": "private"}, owner_cache=cache)
        assert is_item_publicly_visible({"owner_id": owner.id, "is_hidden": False, "visibility": "public"}, owner_cache=cache)
