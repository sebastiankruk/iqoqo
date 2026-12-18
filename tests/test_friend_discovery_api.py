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
"""Tests for Social Discovery (C188): Find Friends, Collectors Directory, /u/<username> state & friend filter."""

from __future__ import annotations

import uuid
from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy import event

from app.api.auth import generate_internal_jwt
from app.db import db
from app.db.auth import User, UserFriendship
from app.db.core import Expression, Item, Manifestation, Work
from app.db.federation import FederationActor, FederationFollower, FederationInstance, FollowStatus, TrustLevel
from app.utils.http_client import SSRFError


def _create_catalog_manifestation(title: str) -> Manifestation:
    work = Work(title=title, meta={"authors": ["Tester"]})
    db.session.add(work)
    db.session.flush()
    expr = Expression(work_id=work.id, content_type="book", language="en")
    db.session.add(expr)
    db.session.flush()
    man = Manifestation(expression_id=expr.id, format="paperback", format_type="paperback")
    db.session.add(man)
    db.session.flush()
    return man


@pytest.fixture
def discovery_env(app):
    """Create diverse local users, friendships, items, and federated peers for C188 discovery tests."""
    with app.app_context():
        caller = User(
            id=uuid.uuid4(),
            email="caller_alice@example.com",
            public_username="alice_caller",
            display_name="Alice Caller",
            password_hash="fake",
            visibility="public",
        )
        alice_public = User(
            id=uuid.uuid4(),
            email="bob_pub@example.com",
            public_username="alice_public",
            display_name="Alice Public",
            password_hash="fake",
            visibility="public",
        )
        alice_friends = User(
            id=uuid.uuid4(),
            email="carol_fr@example.com",
            public_username="alice_friends",
            display_name="Alice FriendsOnly",
            password_hash="fake",
            visibility="friends_only",
        )
        alice_secret = User(
            id=uuid.uuid4(),
            email="secret@example.com",
            public_username="alice_secret",
            display_name="Alice Secret",
            password_hash="fake",
            visibility="private",
        )
        email_only_match = User(
            id=uuid.uuid4(),
            email="alice_email_trap@example.com",
            public_username="unrelated_handle",
            display_name="Unrelated Collector",
            password_hash="fake",
            visibility="public",
        )
        friend_bob = User(
            id=uuid.uuid4(),
            email="bob@example.com",
            public_username="bob_accepted",
            display_name="Bob Accepted",
            password_hash="fake",
            visibility="friends_only",
        )
        stranger_zoe = User(
            id=uuid.uuid4(),
            email="zoe@example.com",
            public_username="zoe_stranger",
            display_name="Zoe Stranger",
            password_hash="fake",
            visibility="public",
        )
        db.session.add_all([caller, alice_public, alice_friends, alice_secret, email_only_match, friend_bob, stranger_zoe])
        db.session.flush()

        # Friendships relative to caller:
        # - alice_public: incoming_pending
        # - friend_bob: accepted
        f_incoming = UserFriendship(requester_id=alice_public.id, addressee_id=caller.id, status="pending")
        f_accepted = UserFriendship(requester_id=caller.id, addressee_id=friend_bob.id, status="accepted")
        f_outgoing = UserFriendship(requester_id=caller.id, addressee_id=stranger_zoe.id, status="pending")
        db.session.add_all([f_incoming, f_accepted, f_outgoing])

        m1 = _create_catalog_manifestation("Dune Chronicles")
        m2 = _create_catalog_manifestation("Foundation Saga")
        m3 = _create_catalog_manifestation("Hidden Tome")
        db.session.add_all(
            [
                Item(manifestation_id=m1.id, owner_id=alice_public.id, visibility="public", is_hidden=False),
                Item(manifestation_id=m2.id, owner_id=alice_public.id, visibility="friends_only", is_hidden=True),
                Item(manifestation_id=m1.id, owner_id=friend_bob.id, visibility="public", is_hidden=False),
                Item(manifestation_id=m2.id, owner_id=friend_bob.id, visibility="friends_only", is_hidden=True),
                Item(manifestation_id=m3.id, owner_id=friend_bob.id, visibility="private", is_hidden=True),
                Item(manifestation_id=m2.id, owner_id=stranger_zoe.id, visibility="friends_only", is_hidden=True),
            ]
        )
        db.session.commit()

        token = generate_internal_jwt(caller)
        return {
            "caller_id": caller.id,
            "token": token,
            "headers": {"Authorization": f"Bearer {token}"},
            "alice_public_id": alice_public.id,
            "friend_bob_id": friend_bob.id,
            "f_incoming_id": f_incoming.id,
            "f_accepted_id": f_accepted.id,
            "f_outgoing_id": f_outgoing.id,
        }


def test_friends_search_excludes_private_self_and_email_and_computes_counts(client, app, discovery_env):
    """Anti-enumeration: local search excludes private/self/email matches and returns grouped visible counts."""
    unauth = client.get("/api/profile/friends/search?q=alice")
    assert unauth.status_code == 401

    short = client.get("/api/profile/friends/search?q=a", headers=discovery_env["headers"])
    assert short.status_code == 400

    res = client.get("/api/profile/friends/search?q=alice&limit=20&offset=0", headers=discovery_env["headers"])
    assert res.status_code == 200
    payload = res.get_json()["data"]

    usernames = {row["username"] for row in payload["local"]}
    assert usernames == {"alice_public", "alice_friends"}
    assert "alice_caller" not in usernames
    assert "alice_secret" not in usernames
    assert "unrelated_handle" not in usernames

    for row in payload["local"]:
        assert "email" not in row
        if row["username"] == "alice_public":
            # Not accepted friend yet -> only 1 public item counted, not the friends_only item
            assert row["visible_item_count"] == 1
            assert row["relationship_status"] == "incoming_pending"
            assert row["friendship_id"] == discovery_env["f_incoming_id"]
            assert row["collection_url"] == "/u/alice_public"
        if row["username"] == "alice_friends":
            assert row["relationship_status"] == "none"
            assert row["friendship_id"] is None


def test_friends_search_constant_query_count_no_n_plus_1(client, app, discovery_env):
    """Verify visible item counts and friendship states use batch GROUP BY queries without N+1 scaling."""
    with app.app_context():
        for idx in range(6):
            u = User(
                id=uuid.uuid4(),
                email=f"batch_{idx}@example.com",
                public_username=f"batchuser_{idx:02d}",
                display_name=f"Batch User {idx}",
                password_hash="fake",
                visibility="public",
            )
            db.session.add(u)
        db.session.commit()

    def _count_queries(url: str) -> int:
        count = 0

        def _before_exec(*_args):
            nonlocal count
            count += 1

        event.listen(db.engine, "before_cursor_execute", _before_exec)
        try:
            resp = client.get(url, headers=discovery_env["headers"])
            assert resp.status_code == 200
        finally:
            event.remove(db.engine, "before_cursor_execute", _before_exec)
        return count

    # Warm up first-request auth/session metadata queries, then verify constant O(1) query count
    assert client.get("/api/profile/friends/search?q=batchuser&limit=1", headers=discovery_env["headers"]).status_code == 200
    small_queries = _count_queries("/api/profile/friends/search?q=batchuser&limit=2")
    large_queries = _count_queries("/api/profile/friends/search?q=batchuser&limit=6")
    assert small_queries == large_queries


def test_friends_search_remote_webfinger_and_blocked_instance(client, app, discovery_env):
    """Remote @user@domain search checks blocked instances without HTTP calls and uses safe_get WebFinger."""
    with app.app_context():
        blocked = FederationInstance(domain="blocked.example", trust_level=TrustLevel.BLOCKED)
        db.session.add(blocked)
        db.session.commit()

    with patch("app.utils.http_client.safe_get") as mock_get:
        res_blocked = client.get(
            "/api/profile/friends/search?q=@evil@blocked.example",
            headers=discovery_env["headers"],
        )
        assert res_blocked.status_code == 403
        mock_get.assert_not_called()

    wf_resp = MagicMock(status_code=200)
    wf_resp.json.return_value = {
        "links": [{"rel": "self", "type": "application/activity+json", "href": "https://partner.example/users/bob"}]
    }
    actor_doc = {
        "id": "https://partner.example/users/bob",
        "preferredUsername": "bob",
        "name": "Bob Federated",
        "summary": "Collecting sci-fi",
    }
    with (
        patch("app.utils.http_client.safe_get", return_value=wf_resp) as mock_wf,
        patch("app.core.federation_client.FederationClient.fetch_actor", return_value=actor_doc),
    ):
        res_ok = client.get(
            "/api/profile/friends/search?q=@bob@partner.example",
            headers=discovery_env["headers"],
        )
        assert res_ok.status_code == 200
        mock_wf.assert_called_once()
        remote = res_ok.get_json()["data"]["remote"]
        assert len(remote) == 1
        assert remote[0]["is_federated"] is True
        assert remote[0]["handle"] == "@bob@partner.example"
        assert remote[0]["actor_uri"] == "https://partner.example/users/bob"
        assert remote[0]["relationship_status"] == "none"

    with patch("app.utils.http_client.safe_get", side_effect=SSRFError("Blocked private IP")):
        res_ssrf = client.get(
            "/api/profile/friends/search?q=@bob@internal.example",
            headers=discovery_env["headers"],
        )
        assert res_ssrf.status_code == 200
        assert res_ssrf.get_json()["data"]["remote"] == []


def test_public_directory_collectors_and_public_profile_state(client, discovery_env):
    """Directory hides private/unfriended friends_only profiles; /u/<username> includes relationship_status."""
    anon_dir = client.get("/api/public/directory/collectors")
    assert anon_dir.status_code == 200
    anon_usernames = {u["username"] for u in anon_dir.get_json()["data"]["items"]}
    assert "alice_public" in anon_usernames
    assert "alice_secret" not in anon_usernames
    assert "alice_friends" not in anon_usernames
    assert "bob_accepted" not in anon_usernames
    for row in anon_dir.get_json()["data"]["items"]:
        assert "email" not in row

    auth_dir = client.get("/api/public/directory/collectors", headers=discovery_env["headers"])
    assert auth_dir.status_code == 200
    auth_by_name = {u["username"]: u for u in auth_dir.get_json()["data"]["items"]}
    assert "bob_accepted" in auth_by_name
    assert auth_by_name["bob_accepted"]["visible_item_count"] == 2  # public + friends_only
    assert auth_by_name["bob_accepted"]["relationship_status"] == "accepted"

    # /u/<username> relationship state and 404 consistency
    self_prof = client.get("/api/public/u/alice_caller", headers=discovery_env["headers"])
    assert self_prof.status_code == 200
    assert self_prof.get_json()["data"]["relationship_status"] == "self"

    friend_prof = client.get("/api/public/u/bob_accepted", headers=discovery_env["headers"])
    assert friend_prof.status_code == 200
    assert friend_prof.get_json()["data"]["relationship_status"] == "accepted"
    assert friend_prof.get_json()["data"]["friendship_id"] == discovery_env["f_accepted_id"]

    incoming_prof = client.get("/api/public/u/alice_public", headers=discovery_env["headers"])
    assert incoming_prof.status_code == 200
    assert incoming_prof.get_json()["data"]["relationship_status"] == "incoming_pending"
    assert incoming_prof.get_json()["data"]["friendship_id"] == discovery_env["f_incoming_id"]

    hidden_friends = client.get("/api/public/u/alice_friends", headers=discovery_env["headers"])
    assert hidden_friends.status_code == 404

    hidden_private = client.get("/api/public/u/alice_secret", headers=discovery_env["headers"])
    assert hidden_private.status_code == 404


def test_list_friends_enrichment_and_remote_friend_items(client, app, discovery_env):
    """GET /api/profile/friends includes visible_item_count & collection_url; remote items require ACCEPTED."""
    with app.app_context():
        inst = FederationInstance(domain="fed.example", trust_level=TrustLevel.TRUSTED)
        db.session.add(inst)
        db.session.flush()
        actor = FederationActor(
            actor_uri="https://fed.example/users/carol",
            inbox_url="https://fed.example/users/carol/inbox",
            username="carol",
            display_name="Carol Fed",
            instance_id=inst.id,
        )
        db.session.add(actor)
        db.session.flush()
        fol = FederationFollower(
            local_user_id=discovery_env["caller_id"],
            remote_actor_id=actor.id,
            status=FollowStatus.PENDING,
        )
        db.session.add(fol)
        db.session.commit()
        actor_id = actor.id
        fol_id = fol.id

    friends_res = client.get("/api/profile/friends", headers=discovery_env["headers"])
    assert friends_res.status_code == 200
    accepted = friends_res.get_json()["data"]["accepted"]
    assert len(accepted) == 1
    assert accepted[0]["username"] == "bob_accepted"
    assert accepted[0]["visible_item_count"] == 2
    assert accepted[0]["collection_url"] == "/u/bob_accepted"

    # Unaccepted remote actor rejected
    denied = client.get(f"/api/profile/friends/remote/{actor_id}/items", headers=discovery_env["headers"])
    assert denied.status_code == 404

    # Promote to accepted and return bounded remote collection slice
    with app.app_context():
        fol_row = db.session.get(FederationFollower, fol_id)
        fol_row.status = FollowStatus.ACCEPTED
        db.session.commit()

    outbox_payload = {"orderedItems": [{"id": f"i{i}", "name": f"Book {i}"} for i in range(5)]}
    with patch("app.core.federation_client.FederationClient.fetch_actor_collections", return_value=outbox_payload):
        remote_res = client.get(
            f"/api/profile/friends/remote/{actor_id}/items?limit=2&offset=1",
            headers=discovery_env["headers"],
        )
        assert remote_res.status_code == 200
        rdata = remote_res.get_json()["data"]
        assert rdata["total"] == 5
        assert len(rdata["items"]) == 2
        assert rdata["items"][0]["name"] == "Book 1"
        assert rdata["actor"]["handle"] == "@carol@fed.example"


def test_items_scope_friends_owner_username_filtering_and_guard(client, app, discovery_env):
    """GET /api/items?scope=friends&owner_username= narrows to accepted friend and rejects strangers."""
    with app.app_context():
        friend_two = User(
            id=uuid.uuid4(),
            email="dave@example.com",
            public_username="dave_friend",
            display_name="Dave Friend",
            password_hash="fake",
            visibility="public",
        )
        db.session.add(friend_two)
        db.session.flush()
        db.session.add(UserFriendship(requester_id=discovery_env["caller_id"], addressee_id=friend_two.id, status="accepted"))
        m_dave = _create_catalog_manifestation("Hyperion Cantos")
        db.session.add(Item(manifestation_id=m_dave.id, owner_id=friend_two.id, visibility="public", is_hidden=False))
        db.session.commit()

    all_friends = client.get("/api/items?scope=friends", headers=discovery_env["headers"])
    assert all_friends.status_code == 200
    all_titles = {it["title"] for it in all_friends.get_json()["data"]}
    assert all_titles == {"Dune Chronicles", "Foundation Saga", "Hyperion Cantos"}

    only_dave = client.get("/api/items?scope=friends&owner_username=dave_friend", headers=discovery_env["headers"])
    assert only_dave.status_code == 200
    dave_items = only_dave.get_json()["data"]
    assert [it["title"] for it in dave_items] == ["Hyperion Cantos"]
    assert dave_items[0]["owner_username"] == "dave_friend"

    only_bob_q = client.get("/api/items?scope=friends&owner_username=bob_accepted&q=Foundation", headers=discovery_env["headers"])
    assert only_bob_q.status_code == 200
    assert [it["title"] for it in only_bob_q.get_json()["data"]] == ["Foundation Saga"]

    facets_bob = client.get("/api/stats/facets?scope=friends&owner_username=bob_accepted", headers=discovery_env["headers"])
    assert facets_bob.status_code == 200
    assert facets_bob.get_json()["data"]["category_counts"].get("book") == 2

    forbidden = client.get("/api/items?scope=friends&owner_username=zoe_stranger", headers=discovery_env["headers"])
    assert forbidden.status_code == 403

    forbidden_facets = client.get(
        "/api/stats/facets?scope=friends&owner_username=zoe_stranger",
        headers=discovery_env["headers"],
    )
    assert forbidden_facets.status_code == 403


def test_send_friend_request_accepts_user_id_when_public_username_is_unset(client, app, discovery_env):
    """Discoverable users without public_username can still receive friend requests via user_id."""
    with app.app_context():
        no_handle_user = User(
            id=uuid.uuid4(),
            email="ewelina@example.com",
            public_username=None,
            display_name="Ewelina Kruk",
            password_hash="fake",
            visibility="friends_only",
        )
        db.session.add(no_handle_user)
        db.session.commit()
        target_id = str(no_handle_user.id)

    search_res = client.get("/api/profile/friends/search?q=kruk", headers=discovery_env["headers"])
    assert search_res.status_code == 200
    local_rows = search_res.get_json()["data"]["local"]
    assert len(local_rows) == 1
    assert local_rows[0]["user_id"] == target_id
    assert local_rows[0]["username"] is None

    req_res = client.post(
        "/api/profile/friends/request",
        json={"identifier": target_id},
        headers=discovery_env["headers"],
    )
    assert req_res.status_code == 201

    missing_res = client.post(
        "/api/profile/friends/request",
        json={"identifier": str(uuid.uuid4())},
        headers=discovery_env["headers"],
    )
    assert missing_res.status_code == 404


def test_friend_discovery_never_leaks_email_or_inactive_accounts(client, app, discovery_env):
    """Pending list_friends MUST never expose private emails, and inactive/shadow users are hidden."""
    with app.app_context():
        no_handle = User(
            id=uuid.uuid4(),
            email="secret_private@example.com",
            public_username=None,
            display_name="Hidden Email User",
            password_hash="fake",
            visibility="friends_only",
            is_active=True,
        )
        inactive = User(
            id=uuid.uuid4(),
            email="shadow_fed@federated.local",
            public_username="fed_shadow_person",
            display_name="Shadow Person",
            password_hash="fake",
            visibility="public",
            is_active=False,
        )
        db.session.add_all([no_handle, inactive])
        db.session.commit()
        no_handle_id = str(no_handle.id)
        inactive_id = str(inactive.id)

    # Inactive/shadow user must not appear in search or directory, nor accept friend requests
    assert client.get("/api/profile/friends/search?q=Shadow", headers=discovery_env["headers"]).get_json()["data"]["local"] == []
    dir_rows = client.get("/api/public/directory/collectors?q=Shadow", headers=discovery_env["headers"]).get_json()["data"]["items"]
    assert dir_rows == []
    inactive_req = client.post(
        "/api/profile/friends/request",
        json={"identifier": inactive_id},
        headers=discovery_env["headers"],
    )
    assert inactive_req.status_code == 404

    # Requesting active user without public_username must never leak their email via list_friends()
    req_res = client.post(
        "/api/profile/friends/request",
        json={"identifier": no_handle_id},
        headers=discovery_env["headers"],
    )
    assert req_res.status_code == 201

    friends_res = client.get("/api/profile/friends", headers=discovery_env["headers"])
    assert friends_res.status_code == 200
    raw_text = friends_res.get_data(as_text=True)
    assert "secret_private@example.com" not in raw_text
