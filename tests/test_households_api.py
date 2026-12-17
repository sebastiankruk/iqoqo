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
"""Tests for Family/Home Shared Household Collections & Per-Member Reading Isolation (C190)."""

from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.api.auth import generate_internal_jwt
from app.core.frbr_service import compute_work_reading_rollup
from app.core.household_service import get_user_household_ids
from app.core.permissions import PermissionName, RoleName
from app.db import db
from app.db.auth import Household, HouseholdInvite, HouseholdMember, Permission, Role, User
from app.db.core import EntityAuditLog, Expression, Item, Manifestation, UserItemReadingState, Work


def _make_manifestation(title: str, *, isbn13: str | None = None, location_note: str | None = None) -> tuple[Work, Manifestation]:
    work = Work(title=title, meta={"authors": ["Family Author"]})
    db.session.add(work)
    db.session.flush()
    expr = Expression(work_id=work.id, content_type="book", language="en")
    db.session.add(expr)
    db.session.flush()
    man = Manifestation(
        expression_id=expr.id,
        isbn13=isbn13,
        format="hardcover",
        format_type="hardcover",
        meta={"isbn": isbn13} if isbn13 else {},
    )
    db.session.add(man)
    db.session.flush()
    return work, man


def _attach_user_role(user: User) -> None:
    role = db.session.execute(select(Role).where(Role.name == RoleName.USER.value)).scalar_one_or_none()
    if role is None:
        role = Role(name=RoleName.USER.value)
        db.session.add(role)
        db.session.flush()
    for perm_name in (PermissionName.WRITE_ITEM.value, PermissionName.DELETE_ITEM.value):
        perm = db.session.execute(select(Permission).where(Permission.name == perm_name)).scalar_one_or_none()
        if perm is None:
            perm = Permission(name=perm_name)
            db.session.add(perm)
            db.session.flush()
        if perm not in role.permissions:
            role.permissions.append(perm)
    if role not in user.roles:
        user.roles.append(role)


@pytest.fixture
def household_env(app):
    """Create three local users (Alice, Bob, Outsider) with FRBR works and items."""
    with app.app_context():
        alice = User(
            id=uuid.uuid4(),
            email="alice_home@example.com",
            public_username="alice_home",
            display_name="Alice Home",
            password_hash="fake",
            visibility="private",
            default_item_visibility="private",
        )
        bob = User(
            id=uuid.uuid4(),
            email="bob_home@example.com",
            public_username="bob_home",
            display_name="Bob Home",
            password_hash="fake",
            visibility="private",
            default_item_visibility="private",
        )
        charlie = User(
            id=uuid.uuid4(),
            email="charlie_out@example.com",
            public_username="charlie_out",
            display_name="Charlie Outsider",
            password_hash="fake",
            visibility="private",
            default_item_visibility="private",
        )
        for u in (alice, bob, charlie):
            _attach_user_role(u)
            db.session.add(u)
        db.session.flush()

        work_hobbit, man_hobbit = _make_manifestation("The Hobbit", isbn13="9780547928227")
        work_dune, man_dune = _make_manifestation("Dune", isbn13="9780441172719")
        work_private, man_private = _make_manifestation("Private Diary")

        item_alice_hobbit = Item(
            manifestation_id=man_hobbit.id,
            owner_id=alice.id,
            status="read",
            collection_status="available",
            physical_location="Living Room Shelf 2",
            visibility="private",
            is_hidden=True,
        )
        item_alice_private = Item(
            manifestation_id=man_private.id,
            owner_id=alice.id,
            status="reading",
            collection_status="available",
            physical_location="Desk Drawer",
            visibility="private",
            is_hidden=True,
        )
        db.session.add_all([item_alice_hobbit, item_alice_private])
        db.session.commit()

        return {
            "alice_id": alice.id,
            "bob_id": bob.id,
            "charlie_id": charlie.id,
            "alice_headers": {"Authorization": f"Bearer {generate_internal_jwt(alice)}"},
            "bob_headers": {"Authorization": f"Bearer {generate_internal_jwt(bob)}"},
            "charlie_headers": {"Authorization": f"Bearer {generate_internal_jwt(charlie)}"},
            "work_hobbit_id": work_hobbit.id,
            "man_hobbit_id": man_hobbit.id,
            "work_dune_id": work_dune.id,
            "man_dune_id": man_dune.id,
            "item_alice_hobbit_id": item_alice_hobbit.id,
            "item_alice_private_id": item_alice_private.id,
        }


def test_household_invite_lifecycle_non_mutating_get_and_departure(client, app, household_env):
    """Test household creation, SHA-256 invite security, non-mutating GET, accept, and leave cleanup."""
    alice_h = household_env["alice_headers"]
    bob_h = household_env["bob_headers"]
    charlie_h = household_env["charlie_headers"]

    # Create household for Alice (auto_share=True, without backfilling private diary)
    res = client.post(
        "/api/households",
        headers=alice_h,
        json={"name": "The Home Library", "description": "Our family shelves", "auto_share_items": True},
    )
    assert res.status_code == 201
    household_id = res.get_json()["data"]["id"]
    assert res.get_json()["data"]["my_role"] == "owner"
    assert household_id in get_user_household_ids(household_env["alice_id"])

    # Link only item_alice_hobbit (keep item_alice_private unlinked)
    res_link = client.patch(
        "/api/items/bulk/household",
        headers=alice_h,
        json={"item_ids": [household_env["item_alice_hobbit_id"]], "household_id": household_id},
    )
    assert res_link.status_code == 200
    assert res_link.get_json()["data"]["updated_count"] == 1

    # Bob cannot link Alice's item or create invites before joining
    assert client.post(f"/api/households/{household_id}/invites", headers=bob_h, json={}).status_code == 403
    assert (
        client.patch(
            "/api/items/bulk/household",
            headers=bob_h,
            json={"item_ids": [household_env["item_alice_hobbit_id"]], "household_id": household_id},
        ).status_code
        == 403
    )

    # Alice creates an invite link
    inv_res = client.post(
        f"/api/households/{household_id}/invites",
        headers=alice_h,
        json={"role": "member", "max_uses": 1, "expires_in_hours": 24},
    )
    assert inv_res.status_code == 201
    inv_data = inv_res.get_json()["data"]
    invite_path = inv_data["invite_path"]
    raw_token = invite_path.rsplit("/", 1)[-1]
    assert raw_token
    expected_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()

    with app.app_context():
        invite_row = db.session.get(HouseholdInvite, inv_data["id"])
        assert invite_row is not None
        assert invite_row.token_hash == expected_hash
        assert invite_row.uses_count == 0

    # Mail scanner / browser prefetch GET MUST NOT mutate DB
    for _ in range(3):
        preview = client.get(f"/api/households/invites/{raw_token}")
        assert preview.status_code == 200
        assert preview.get_json()["data"]["household_name"] == "The Home Library"

    with app.app_context():
        invite_row = db.session.get(HouseholdInvite, inv_data["id"])
        assert invite_row is not None
        assert invite_row.uses_count == 0
        members_count = db.session.execute(select(HouseholdMember).where(HouseholdMember.household_id == household_id)).scalars().all()
        assert len(members_count) == 1

    # Bob explicitly POSTs to accept
    acc_res = client.post(
        f"/api/households/invites/{raw_token}/accept",
        headers=bob_h,
        json={"auto_share_items": True, "backfill_existing_items": False},
    )
    assert acc_res.status_code == 200
    assert acc_res.get_json()["data"]["already_member"] is False

    # Token with max_uses=1 is now exhausted (410) for Charlie
    exhausted_res = client.post(f"/api/households/invites/{raw_token}/accept", headers=charlie_h, json={})
    assert exhausted_res.status_code == 410
    assert client.get(f"/api/households/invites/{raw_token}").status_code == 410

    # Bob creates 2 items via /api/items (auto-shared via membership.auto_share_items=True)
    c1 = client.post("/api/items", headers=bob_h, json={"manifestation_id": household_env["man_dune_id"]})
    assert c1.status_code == 201
    bob_item_id = c1.get_json()["data"]["item_id"]
    with app.app_context():
        bob_item = db.session.get(Item, bob_item_id)
        assert bob_item is not None
        assert bob_item.household_id == household_id
        assert bob_item.owner_id == household_env["bob_id"]

    # Bob leaves household -> Item.household_id cleared, Item.owner_id preserved!
    leave_res = client.delete(f"/api/households/{household_id}/members/{household_env['bob_id']}", headers=bob_h)
    assert leave_res.status_code == 200
    assert leave_res.get_json()["data"]["detached_items"] == 1
    with app.app_context():
        bob_item = db.session.get(Item, bob_item_id)
        assert bob_item is not None
        assert bob_item.owner_id == household_env["bob_id"]
        assert bob_item.household_id is None


def test_household_invite_revoked_and_expired_errors(client, app, household_env):
    """Expired and revoked invites MUST fail cleanly with 410 and invalid tokens return 404."""
    alice_h = household_env["alice_headers"]
    bob_h = household_env["bob_headers"]

    res = client.post("/api/households", headers=alice_h, json={"name": "Test Expiry"})
    hh_id = res.get_json()["data"]["id"]

    r1 = client.post(f"/api/households/{hh_id}/invites", headers=alice_h, json={"max_uses": 5})
    tok1 = r1.get_json()["data"]["invite_path"].rsplit("/", 1)[-1]
    inv1_id = r1.get_json()["data"]["id"]

    # Revoke
    assert client.delete(f"/api/households/{hh_id}/invites/{inv1_id}", headers=alice_h).status_code == 200
    assert client.get(f"/api/households/invites/{tok1}").status_code == 410
    assert client.post(f"/api/households/invites/{tok1}/accept", headers=bob_h, json={}).status_code == 410

    # Expired invite
    r2 = client.post(f"/api/households/{hh_id}/invites", headers=alice_h, json={"max_uses": 5})
    tok2 = r2.get_json()["data"]["invite_path"].rsplit("/", 1)[-1]
    inv2_id = r2.get_json()["data"]["id"]
    with app.app_context():
        inv2 = db.session.get(HouseholdInvite, inv2_id)
        assert inv2 is not None
        inv2.expires_at = datetime.now(UTC) - timedelta(minutes=5)
        db.session.commit()

    assert client.get(f"/api/households/invites/{tok2}").status_code == 410
    assert client.post(f"/api/households/invites/{tok2}/accept", headers=bob_h, json={}).status_code == 410
    assert client.get("/api/households/invites/nonexistent_token_value").status_code == 404


def test_household_scope_shared_shelf_permissions_and_scan_guard(client, app, household_env):
    """Test scope=household pagination/facets, shelf location edits, 403 protections, and C175 scan guard."""
    bob_h = household_env["bob_headers"]
    charlie_h = household_env["charlie_headers"]
    hobbit_item_id = household_env["item_alice_hobbit_id"]

    with app.app_context():
        hh = Household(name="Shared Reading Nook", created_by=household_env["alice_id"])
        db.session.add(hh)
        db.session.flush()
        db.session.add_all(
            [
                HouseholdMember(household_id=hh.id, user_id=household_env["alice_id"], role="owner", auto_share_items=True),
                HouseholdMember(household_id=hh.id, user_id=household_env["bob_id"], role="member", auto_share_items=True),
            ]
        )
        shared_item = db.session.get(Item, hobbit_item_id)
        assert shared_item is not None
        shared_item.household_id = hh.id
        db.session.commit()
        hh_id = hh.id

    # Scope=household shows shared item (with owner attribution & physical_location), hides unlinked private diary
    list_res = client.get("/api/items?scope=household&limit=10&page=1", headers=bob_h)
    assert list_res.status_code == 200
    rows = list_res.get_json()["data"]
    assert [r["id"] for r in rows] == [hobbit_item_id]
    assert rows[0]["physical_location"] == "Living Room Shelf 2"
    assert rows[0]["owner_username"] == "alice_home"
    assert rows[0]["owner_display_name"] == "Alice Home"

    # Facets & stats work under scope=household
    facets_res = client.get("/api/stats/facets?scope=household", headers=bob_h)
    assert facets_res.status_code == 200
    assert facets_res.get_json()["data"]["location_counts"].get("Living Room Shelf 2") == 1
    stats_res = client.get("/api/stats?scope=household", headers=bob_h)
    assert stats_res.status_code == 200
    assert stats_res.get_json()["data"]["total_items"] == 1

    # Outsider Charlie cannot inspect explicit household_id or private items
    assert client.get(f"/api/items?scope=household&household_id={hh_id}", headers=charlie_h).status_code == 403
    assert client.get(f"/api/stats/facets?scope=household&household_id={hh_id}", headers=charlie_h).status_code == 403
    assert client.get("/api/items?scope=household", headers=charlie_h).get_json()["data"] == []

    # Bob edits shelf physical_location -> 200 + audit log
    loc_res = client.patch(
        f"/api/items/{hobbit_item_id}",
        headers=bob_h,
        json={"physical_location": "Study Top Shelf"},
    )
    assert loc_res.status_code == 200
    assert loc_res.get_json()["data"]["physical_location"] == "Study Top Shelf"

    with app.app_context():
        audit = db.session.execute(
            select(EntityAuditLog).where(
                EntityAuditLog.entity_type == "item",
                EntityAuditLog.entity_id == hobbit_item_id,
                EntityAuditLog.change_type == "household_location_update",
            )
        ).scalar_one_or_none()
        assert audit is not None
        assert str(audit.actor_id) == str(household_env["bob_id"])
        assert audit.diff == {"physical_location": {"before": "Living Room Shelf 2", "after": "Study Top Shelf"}}

    # Bob MUST be rejected with 403 when attempting delete, visibility toggle, or status/ownership mutations
    assert client.delete(f"/api/items/{hobbit_item_id}", headers=bob_h).status_code == 403
    assert client.patch(f"/api/items/{hobbit_item_id}/visibility", headers=bob_h, json={"is_hidden": False}).status_code == 403
    assert client.patch(f"/api/items/{hobbit_item_id}", headers=bob_h, json={"visibility": "public"}).status_code == 403
    assert client.patch(f"/api/items/{hobbit_item_id}", headers=bob_h, json={"status": "dnf"}).status_code == 403

    # C175 household duplicate warning on /api/scan
    scan_res = client.post(
        "/api/scan",
        headers=bob_h,
        json={"barcode": "9780547928227", "confirm_duplicate": False},
    )
    assert scan_res.status_code == 409
    scan_data = scan_res.get_json()["data"]
    assert scan_data["status"] == "household_duplicate_confirmation_required"
    assert len(scan_data["household_matches"]) == 1
    assert scan_data["household_matches"][0]["item_id"] == hobbit_item_id
    assert scan_data["household_matches"][0]["owner_display_name"] == "Alice Home"
    assert scan_data["household_matches"][0]["physical_location"] == "Study Top Shelf"

    # Explicit confirm_duplicate=true adds Bob's own copy cleanly
    scan_confirm = client.post(
        "/api/scan",
        headers=bob_h,
        json={"barcode": "9780547928227", "confirm_duplicate": True},
    )
    assert scan_confirm.status_code == 201


def test_per_member_personal_reading_state_isolation_and_rollup(client, app, household_env):
    """Bob's personal reading status & sessions on Alice's copy isolate from Alice and update Bob's rollup."""
    bob_h = household_env["bob_headers"]
    charlie_h = household_env["charlie_headers"]
    hobbit_item_id = household_env["item_alice_hobbit_id"]

    with app.app_context():
        hh = Household(name="Reading Isolation Home", created_by=household_env["alice_id"])
        db.session.add(hh)
        db.session.flush()
        db.session.add_all(
            [
                HouseholdMember(household_id=hh.id, user_id=household_env["alice_id"], role="owner"),
                HouseholdMember(household_id=hh.id, user_id=household_env["bob_id"], role="member"),
            ]
        )
        shared_item = db.session.get(Item, hobbit_item_id)
        assert shared_item is not None
        shared_item.household_id = hh.id
        db.session.commit()

    # Outsider Charlie cannot access item reading state
    assert client.get(f"/api/items/{hobbit_item_id}/my-reading", headers=charlie_h).status_code == 404
    assert client.put(f"/api/items/{hobbit_item_id}/my-reading", headers=charlie_h, json={"status": "reading"}).status_code == 404

    # Bob sets personal status='reading' and logs 45 mins
    put_res = client.put(f"/api/items/{hobbit_item_id}/my-reading", headers=bob_h, json={"status": "reading"})
    assert put_res.status_code == 200
    assert put_res.get_json()["data"]["status"] == "reading"

    sess_res = client.post(
        f"/api/items/{hobbit_item_id}/my-reading/sessions",
        headers=bob_h,
        json={"duration_minutes": 45, "pages_read": 32, "note": "Chapter 3"},
    )
    assert sess_res.status_code == 201
    assert sess_res.get_json()["data"]["reading_duration_summary"]["total_minutes"] == 45
    assert sess_res.get_json()["data"]["reading_duration_summary"]["sessions_count"] == 1

    # Verify item detail reflects Bob's my_reading_summary while Alice's Item stays 'read' and untouched
    detail_bob = client.get(f"/api/items/{hobbit_item_id}", headers=bob_h)
    assert detail_bob.status_code == 200
    detail_data = detail_bob.get_json()["data"]
    assert detail_data["status"] == "read"
    assert detail_data["household_name"] == "Reading Isolation Home"
    assert detail_data["my_reading_summary"]["status"] == "reading"
    assert detail_data["my_reading_summary"]["total_minutes"] == 45

    with app.app_context():
        alice_item = db.session.get(Item, hobbit_item_id)
        assert alice_item is not None
        assert alice_item.status == "read"
        assert not (alice_item.meta or {}).get("reading_sessions")

        alice_rollup = compute_work_reading_rollup(household_env["alice_id"], [household_env["work_hobbit_id"]])
        bob_rollup = compute_work_reading_rollup(household_env["bob_id"], [household_env["work_hobbit_id"]])
        assert alice_rollup[household_env["work_hobbit_id"]]["work_reading_status"] == "read"
        assert bob_rollup[household_env["work_hobbit_id"]]["work_reading_status"] == "reading"

        bob_state = db.session.execute(
            select(UserItemReadingState).where(
                UserItemReadingState.user_id == household_env["bob_id"],
                UserItemReadingState.item_id == hobbit_item_id,
            )
        ).scalar_one_or_none()
        assert bob_state is not None
        assert bob_state.total_reading_minutes == 45


def test_household_federation_head_mode_read_only(client, app, household_env):
    """FEDERATION_HEAD_MODE MUST block household creation/mutation endpoints with 403."""
    alice_h = household_env["alice_headers"]
    app.config["FEDERATION_HEAD_MODE"] = True
    try:
        res = client.post("/api/households", headers=alice_h, json={"name": "Blocked Hub Home"})
        assert res.status_code == 403
        bulk_res = client.patch(
            "/api/items/bulk/household",
            headers=alice_h,
            json={"item_ids": [household_env["item_alice_hobbit_id"]], "household_id": None},
        )
        assert bulk_res.status_code == 403
    finally:
        app.config["FEDERATION_HEAD_MODE"] = False


def test_single_item_update_household_assignment_and_guards(client, app, household_env):
    """PUT/PATCH /api/items/<id> lets the owner assign, move, and unshare household_id while guarding non-members/co-members."""
    alice_h = household_env["alice_headers"]
    bob_h = household_env["bob_headers"]
    charlie_h = household_env["charlie_headers"]
    item_id = household_env["item_alice_hobbit_id"]

    # Create two households for Alice (and join Bob to hh1, Charlie to hh2)
    hh1_res = client.post("/api/households", headers=alice_h, json={"name": "Primary Home"})
    assert hh1_res.status_code == 201
    hh1_id = hh1_res.get_json()["data"]["id"]

    inv1 = client.post(f"/api/households/{hh1_id}/invites", headers=alice_h, json={}).get_json()["data"]
    inv1_tok = inv1["invite_path"].rsplit("/", 1)[-1]
    assert client.post(f"/api/households/invites/{inv1_tok}/accept", headers=bob_h, json={}).status_code == 200

    hh2_res = client.post("/api/households", headers=alice_h, json={"name": "Cabin Home"})
    assert hh2_res.status_code == 201
    hh2_id = hh2_res.get_json()["data"]["id"]

    hh3_res = client.post("/api/households", headers=charlie_h, json={"name": "Outsider Home"})
    assert hh3_res.status_code == 201
    hh3_id = hh3_res.get_json()["data"]["id"]

    # 1. Owner assigns item to hh1
    assign_res = client.patch(f"/api/items/{item_id}", headers=alice_h, json={"household_id": hh1_id})
    assert assign_res.status_code == 200
    assert assign_res.get_json()["data"]["household_id"] == hh1_id

    # 2. Household co-member Bob cannot reassign Alice's item to another household or clear it
    co_member_err = client.patch(f"/api/items/{item_id}", headers=bob_h, json={"household_id": None})
    assert co_member_err.status_code == 403

    # 3. Owner cannot assign item to a household she does not belong to
    non_member_err = client.patch(f"/api/items/{item_id}", headers=alice_h, json={"household_id": hh3_id})
    assert non_member_err.status_code == 403

    # 4. Owner moves item to hh2 via PUT
    move_res = client.put(f"/api/items/{item_id}", headers=alice_h, json={"household_id": hh2_id})
    assert move_res.status_code == 200
    assert move_res.get_json()["data"]["household_id"] == hh2_id

    # 5. Owner clears household_id back to None
    clear_res = client.patch(f"/api/items/{item_id}", headers=alice_h, json={"household_id": None})
    assert clear_res.status_code == 200
    assert clear_res.get_json()["data"]["household_id"] is None

    with app.app_context():
        item = db.session.get(Item, item_id)
        assert item is not None
        assert item.household_id is None


def test_owner_reading_status_update_preserves_legacy_sessions(client, app, household_env):
    """Updating status on an owner's item MUST preserve legacy item.meta reading_sessions."""
    alice_h = household_env["alice_headers"]
    item_id = household_env["item_alice_hobbit_id"]

    with app.app_context():
        alice_item = db.session.get(Item, item_id)
        assert alice_item is not None
        alice_item.meta = {
            "reading_sessions": [{"duration_minutes": 40, "pages_read": 25, "note": "Legacy session"}],
            "total_reading_minutes": 40,
            "reading_sessions_count": 1,
        }
        db.session.commit()

    put_res = client.put(f"/api/items/{item_id}/my-reading", headers=alice_h, json={"status": "reading"})
    assert put_res.status_code == 200
    put_data = put_res.get_json()["data"]
    assert put_data["total_minutes"] == 40
    assert put_data["sessions_count"] == 1

    sess_res = client.post(
        f"/api/items/{item_id}/my-reading/sessions",
        headers=alice_h,
        json={"duration_minutes": 20, "pages_read": 15, "note": "Follow-up"},
    )
    assert sess_res.status_code == 201
    sess_data = sess_res.get_json()["data"]["my_reading"]
    assert sess_data["total_minutes"] == 60
    assert sess_data["sessions_count"] == 2


def test_household_facets_exclude_personal_wishlist_and_reject_invalid_id(client, app, household_env):
    """Household/friends facets MUST NOT inject personal UserWorkIntent wishlist rows, and invalid household_id returns 400."""
    from app.db.core import UserWorkIntent

    alice_h = household_env["alice_headers"]
    hh_res = client.post(
        "/api/households",
        headers=alice_h,
        json={"name": "Facet Home", "backfill_existing_items": False},
    )
    assert hh_res.status_code == 201

    with app.app_context():
        db.session.add(
            UserWorkIntent(
                user_id=household_env["alice_id"],
                work_id=household_env["work_dune_id"],
                status="want_to_read",
            )
        )
        db.session.commit()

    hh_facets = client.get("/api/stats/facets?scope=household&view=items", headers=alice_h)
    assert hh_facets.status_code == 200
    assert hh_facets.get_json()["data"]["status_counts"].get("want_to_read", 0) == 0
    assert all(v == 0 for v in hh_facets.get_json()["data"]["status_counts"].values())

    fr_facets = client.get("/api/stats/facets?scope=friends&view=items", headers=alice_h)
    assert fr_facets.status_code == 200
    assert fr_facets.get_json()["data"]["status_counts"].get("want_to_read", 0) == 0
    assert all(v == 0 for v in fr_facets.get_json()["data"]["status_counts"].values())

    assert client.get("/api/items?scope=household&household_id=abc", headers=alice_h).status_code == 400
    assert client.get("/api/stats/facets?scope=household&household_id=abc", headers=alice_h).status_code == 400
