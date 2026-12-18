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
#
"""Tests for FEDERATION_HEAD_MODE read-only showcase instance behavior (C112)."""

from __future__ import annotations

import json
from unittest.mock import patch

import pytest

from app.api.federation_guard import FEDERATION_HEAD_READONLY_MESSAGE
from app.db.models import Expression, InstanceSettings, Item, Manifestation, User, UserWorkIntent, Work, db


@pytest.fixture
def enable_federation_head(app):
    """Enable FEDERATION_HEAD_MODE and FEDERATION_ENABLED for the test duration."""
    with app.app_context():
        InstanceSettings.set_value("FEDERATION_ENABLED", True)
        InstanceSettings.set_value("FEDERATION_HEAD_MODE", True)
        db.session.commit()
    yield
    with app.app_context():
        InstanceSettings.set_value("FEDERATION_HEAD_MODE", False)
        db.session.commit()


@pytest.fixture
def sample_manifestation(app):
    """Seed an isolated FRBR hierarchy with Manifestation and ISBN."""
    with app.app_context():
        work = Work(title="The Art of Unix Programming", meta={"authors": ["Eric S. Raymond"]})
        db.session.add(work)
        db.session.flush()

        expr = Expression(work_id=work.id, content_type="text", language="en")
        db.session.add(expr)
        db.session.flush()

        manif = Manifestation(
            expression_id=expr.id,
            isbn13="9780131429017",
            meta={"title": "The Art of Unix Programming"},
            publisher="Addison-Wesley",
        )
        db.session.add(manif)
        db.session.commit()
        return manif.id


def test_public_config_advertises_federation_head_mode(client, enable_federation_head):
    """GET /api/config returns federation_head_mode: true."""
    resp = client.get("/api/config")
    assert resp.status_code == 200
    data = resp.get_json()["data"]
    assert data["federation_head_mode"] is True
    assert "version" in data


def test_nodeinfo_metadata_advertises_federation_head(client, enable_federation_head):
    """GET /api/federation/nodeinfo/2.1 includes metadata.federationHead = true."""
    resp = client.get("/api/federation/nodeinfo/2.1")
    assert resp.status_code == 200
    payload = resp.get_json()
    assert payload["metadata"]["federationHead"] is True


def test_physical_item_creation_rejected_on_federation_head(client, enable_federation_head, normal_user_headers, sample_manifestation):
    """POST /api/items returns 403 Forbidden on federation head mode."""
    resp = client.post(
        "/api/items",
        json={"manifestation_id": sample_manifestation, "collection_status": "available"},
        headers=normal_user_headers,
    )
    assert resp.status_code == 403
    payload = resp.get_json()
    assert payload["code"] == 403
    assert FEDERATION_HEAD_READONLY_MESSAGE in payload["error"]


def test_manual_item_creation_rejected_on_federation_head(client, enable_federation_head, normal_user_headers):
    """POST /api/items/manual returns 403 Forbidden on federation head mode."""
    resp = client.post(
        "/api/items/manual",
        json={"Title": "Sample Book", "Authors": ["Alice Doe"], "Format": "book"},
        headers=normal_user_headers,
    )
    assert resp.status_code == 403
    payload = resp.get_json()
    assert payload["code"] == 403
    assert FEDERATION_HEAD_READONLY_MESSAGE in payload["error"]


def test_bulk_item_creation_rejected_on_federation_head(client, enable_federation_head, normal_user_headers, sample_manifestation):
    """POST /api/items/bulk returns 403 Forbidden on federation head mode."""
    resp = client.post(
        "/api/items/bulk",
        json={"manifestation_ids": [sample_manifestation], "collection_status": "available"},
        headers=normal_user_headers,
    )
    assert resp.status_code == 403
    payload = resp.get_json()
    assert payload["code"] == 403
    assert FEDERATION_HEAD_READONLY_MESSAGE in payload["error"]


def test_scan_barcode_physical_item_rejected_on_federation_head(client, enable_federation_head, normal_user_headers, sample_manifestation):
    """POST /api/scan with policy='inventory' returns 403 Forbidden."""
    resp = client.post(
        "/api/scan",
        json={"manifestation_id": sample_manifestation, "policy": "inventory", "collection_status": "available"},
        headers=normal_user_headers,
    )
    assert resp.status_code == 403
    payload = resp.get_json()
    assert payload["code"] == 403
    assert FEDERATION_HEAD_READONLY_MESSAGE in payload["error"]


def test_wishlist_additions_allowed_on_federation_head(client, app, enable_federation_head, normal_user_headers, sample_manifestation):
    """POST /api/wishlist and POST /api/scan with policy='wishlist' remain allowed on federation head."""
    # 1. Direct wishlist POST
    with app.app_context():
        manif = db.session.get(Manifestation, sample_manifestation)
        work_id = manif.expression.work_id
        expr_id = manif.expression.id

    resp = client.post(
        "/api/wishlist",
        json={"work_id": work_id, "expression_id": expr_id, "status": "want_to_read"},
        headers=normal_user_headers,
    )
    assert resp.status_code in (200, 201)

    # 2. Scanner wishlist policy POST
    resp_scan = client.post(
        "/api/scan",
        json={"manifestation_id": sample_manifestation, "policy": "wishlist", "collection_status": "wish_list"},
        headers=normal_user_headers,
    )
    assert resp_scan.status_code in (200, 201)

    # 3. POST /api/manifestations/<id>/add with collection_status="wish_list"
    resp_manif_wish = client.post(
        f"/api/manifestations/{sample_manifestation}/add",
        json={"collection_status": "wish_list"},
        headers=normal_user_headers,
    )
    assert resp_manif_wish.status_code == 200
    assert resp_manif_wish.get_json()["data"]["intent_id"] is not None

    # 4. POST /api/items with collection_status="wish_list"
    resp_items_wish = client.post(
        "/api/items",
        json={"manifestation_id": sample_manifestation, "collection_status": "wish_list"},
        headers=normal_user_headers,
    )
    assert resp_items_wish.status_code == 200
    assert resp_items_wish.get_json()["data"]["intent_id"] is not None

    # 5. POST /api/items/bulk with collection_status="wish_list"
    resp_bulk_wish = client.post(
        "/api/items/bulk",
        json={"manifestation_ids": [sample_manifestation], "collection_status": "wish_list"},
        headers=normal_user_headers,
    )
    assert resp_bulk_wish.status_code == 200
    assert len(resp_bulk_wish.get_json()["data"]["intent_ids"]) == 1

    # 6. POST /api/item/<isbn> with collection_status="wish_list"
    resp_isbn_wish = client.post(
        "/api/item/9780131429017",
        json={"collection_status": "wish_list"},
        headers=normal_user_headers,
    )
    assert resp_isbn_wish.status_code == 200
    assert resp_isbn_wish.get_json()["data"]["intent_id"] is not None


def test_add_item_by_manifestation_rejected_on_federation_head(client, enable_federation_head, normal_user_headers, sample_manifestation):
    """POST /api/manifestations/<id>/add returns 403 Forbidden on federation head mode for physical items."""
    resp = client.post(
        f"/api/manifestations/{sample_manifestation}/add",
        json={"collection_status": "available"},
        headers=normal_user_headers,
    )
    assert resp.status_code == 403
    payload = resp.get_json()
    assert payload["code"] == 403
    assert FEDERATION_HEAD_READONLY_MESSAGE in payload["error"]


def test_add_item_by_isbn_rejected_on_federation_head(client, enable_federation_head, normal_user_headers, sample_manifestation):
    """POST /api/item/<isbn> returns 403 Forbidden on federation head mode for physical items."""
    resp = client.post(
        "/api/item/9780131429017",
        json={"collection_status": "available"},
        headers=normal_user_headers,
    )
    assert resp.status_code == 403
    payload = resp.get_json()
    assert payload["code"] == 403
    assert FEDERATION_HEAD_READONLY_MESSAGE in payload["error"]


def test_admin_frbr_work_and_manifestation_mutations_blocked_while_users_allowed_on_federation_head(
    client, enable_federation_head, admin_headers, sample_manifestation
):
    """Catalog/FRBR writes return 403 on federation head while admin users/roles stay accessible."""
    r_update_manif = client.put(
        f"/api/v1/admin/frbr/manifestation/{sample_manifestation}",
        json={"publisher": "Blocked Pub"},
        headers=admin_headers,
    )
    assert r_update_manif.status_code == 403
    assert FEDERATION_HEAD_READONLY_MESSAGE in r_update_manif.get_json()["error"]

    r_refetch = client.post(
        f"/api/manifestations/{sample_manifestation}/refetch-metadata",
        headers=admin_headers,
    )
    assert r_refetch.status_code == 403

    r_work_part = client.post(
        "/api/works/1/parts",
        json={"part_work_id": 2},
        headers=admin_headers,
    )
    assert r_work_part.status_code == 403

    # Non-catalog admin controls remain functional on a federation head
    r_users = client.get("/api/v1/admin/users", headers=admin_headers)
    assert r_users.status_code == 200

    r_roles = client.post("/api/v1/admin/roles", json={"name": "fed_head_observer"}, headers=admin_headers)
    assert r_roles.status_code == 200


def test_schema_bounds_reject_oversized_and_invalid_inputs():
    """Pydantic schemas reject oversized bulk lists, non-positive IDs, and invalid scan engines."""
    from pydantic import ValidationError

    from app.api.schemas import FrbrSplitSchema, ItemBulkCreateSchema, WorkLinkScanRequest

    with pytest.raises(ValidationError):
        ItemBulkCreateSchema(manifestation_ids=list(range(1, 202)))

    with pytest.raises(ValidationError):
        ItemBulkCreateSchema(manifestation_ids=[0, -1])

    with pytest.raises(ValidationError):
        FrbrSplitSchema(entity_type="work", source_id=1, child_ids=list(range(1, 502)), new_entity_attrs={})

    with pytest.raises(ValidationError):
        WorkLinkScanRequest(engine="untrusted_engine")


def test_global_json_error_handlers_and_semantic_link_actor_attribution(client, admin_headers, sample_manifestation):
    """Global 404/500 handlers return safe JSON and semantic link mutations attribute actor_id from g.user_id."""
    from app import create_app
    from app.db.models import EntityAuditLog

    r_404 = client.get("/api/nonexistent-endpoint-43")
    assert r_404.status_code == 404
    assert r_404.is_json
    assert r_404.get_json()["code"] == 404

    with client.application.app_context():
        admin_user = User.query.filter_by(email="test_admin@iqoqo.local").one()
        create_resp = client.post(
            "/api/semantic-links",
            json={
                "entity_type": "manifestation",
                "entity_id": sample_manifestation,
                "authority": "wikidata",
                "external_uri": "https://www.wikidata.org/entity/Q12345",
                "pref_label": "Unix Programming",
            },
            headers=admin_headers,
        )
        assert create_resp.status_code == 201
        link_id = create_resp.get_json()["data"]["id"]

        patch_resp = client.patch(
            f"/api/manifestations/{sample_manifestation}/semantic-links/{link_id}",
            json={"status": "accepted"},
            headers=admin_headers,
        )
        assert patch_resp.status_code == 200
        audit_row = (
            db.session.query(EntityAuditLog)
            .filter_by(entity_type="manifestation", entity_id=sample_manifestation, change_type="semantic_link_accepted")
            .first()
        )
        assert audit_row is not None
        assert audit_row.actor_id == admin_user.id

    # Non-testing 500 handler returns JSON without leaking raw exception message
    prod_app = create_app(
        config_override={
            "TESTING": False,
            "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
            "SKIP_STARTUP_COVER_CLEANUP": True,
            "REDIS_URL": None,
        }
    )
    prod_app.config["PROPAGATE_EXCEPTIONS"] = False

    @prod_app.route("/api/boom-test")
    def _boom():
        raise RuntimeError("secret-db-password-leak")

    res_500 = prod_app.test_client().get("/api/boom-test")
    assert res_500.status_code == 500
    assert res_500.is_json
    assert res_500.get_json()["code"] == 500
    assert "secret-db-password-leak" not in res_500.get_data(as_text=True)
