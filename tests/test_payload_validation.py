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
"""Tests for API security and payload validation."""

import uuid
from unittest.mock import patch

import pytest

from app.api.auth import generate_internal_jwt
from app.db.models import Expression, Item, Manifestation, Role, User, Work, db


@pytest.fixture
def user_with_item(app):
    with app.app_context():
        user = User(email="test@example.com", display_name="Test User")
        user.set_password("test-password")
        db.session.add(user)
        db.session.flush()

        work = Work(title="Test Work")
        db.session.add(work)
        db.session.flush()

        expr = Expression(work_id=work.id, content_type="text")
        db.session.add(expr)
        db.session.flush()

        m = Manifestation(expression_id=expr.id, isbn13="1234567890123")
        db.session.add(m)
        db.session.flush()

        item = Item(owner_id=user.id, manifestation_id=m.id, status="available", collection_status="available")
        db.session.add(item)
        db.session.commit()

        token = generate_internal_jwt(user)
        return user.id, item.id, {"Authorization": f"Bearer {token}"}


def test_update_item_bola_prevention(client, user_with_item):
    _, item_id, headers = user_with_item

    # Try to inject owner_id
    payload = {"status": "reading", "owner_id": str(uuid.uuid4())}
    response = client.put(f"/api/items/{item_id}", json=payload, headers=headers)
    assert response.status_code == 400
    assert "Invalid payload" in response.json["error"]


def test_update_item_valid(client, user_with_item):
    _, item_id, headers = user_with_item

    payload = {"status": "reading"}
    response = client.put(f"/api/items/{item_id}", json=payload, headers=headers)
    assert response.status_code == 200

    with client.application.app_context():
        updated_item = db.session.get(Item, item_id)
        assert updated_item.status == "reading"


def test_add_item_manual_extra_fields(client, normal_user_headers):
    payload = {
        "Title": "Test Book",
        "Authors": ["Author A"],
        "Format": "text",
        "Year": "2024",  # Extra field
        "CustomField": "CustomValue",  # Extra field
    }
    # Add manual item via POST
    # Actually add_item_manual is POST
    response = client.post("/api/items/manual", json=payload, headers=normal_user_headers)
    assert response.status_code == 200

    m_id = response.json["data"]["manifestation_id"]
    with client.application.app_context():
        m = db.session.get(Manifestation, m_id)
        assert m.meta["Year"] == "2024"
        assert m.meta["CustomField"] == "CustomValue"


def test_scan_barcode_invalid_payload(client, normal_user_headers):
    payload = {"barcode": "123456", "unknown": "value"}
    response = client.post("/api/scan", json=payload, headers=normal_user_headers)
    assert response.status_code == 400
    assert "Invalid payload" in response.json["error"]


@pytest.fixture
def app_with_limiter(app):
    from app.core.limiter import limiter

    app.config["RATELIMIT_ENABLED"] = True
    app.config["RATELIMIT_STORAGE_URI"] = "memory://"
    limiter.enabled = True
    limiter._enabled = True
    limiter.init_app(app)
    if hasattr(limiter, "_storage") and limiter._storage:
        limiter._storage.reset()

    yield app

    # Restore state
    if hasattr(limiter, "_storage") and limiter._storage:
        limiter._storage.reset()
    limiter.enabled = False
    limiter._enabled = False
    app.config["RATELIMIT_ENABLED"] = False


def test_admin_required_refactored(client, app):
    # Create normal user
    with app.app_context():
        user = User(email="normal@example.com")
        user.set_password("test-password")
        db.session.add(user)
        db.session.commit()
        token = generate_internal_jwt(user)

    headers = {"Authorization": f"Bearer {token}"}
    # Correct path is /api/v1/admin/users
    response = client.get("/api/v1/admin/users", headers=headers)
    assert response.status_code == 403
    assert "Admin privileges required" in response.json["error"]


def test_lookup_rate_limit(app_with_limiter, normal_user_headers, monkeypatch):
    from app.core.limiter import limiter

    # The `/api/lookup` endpoint performs real external metadata lookups
    # (Discogs, MusicBrainz, UPC, TMDB, BGG) that can hang for 10+ seconds per
    # request in CI. If the 30 allowed requests span a fixed-window minute
    # boundary, the 31st request never breaches the limit and the test fails
    # flakily. Mock the lookup strategy so every request completes instantly
    # and the rate limiting behavior is tested deterministically.
    class _InstantLookupStrategy:
        def lookup(self, barcode: str, query: str | None = None):
            return None, None

    monkeypatch.setattr(
        "app.api.scanner.LookupStrategyFactory.get_strategy",
        lambda category_hint: _InstantLookupStrategy(),
    )

    limiter.reset()
    client = app_with_limiter.test_client()
    # Hit it 30 times (limit is 30 per minute)
    for _ in range(30):
        response = client.get("/api/lookup/123", headers=normal_user_headers)
        # We accept 200 or 404 (not found) as long as it is not 429 (rate limited)
        assert response.status_code in (200, 404)

    # 31st should fail
    response = client.get("/api/lookup/123", headers=normal_user_headers)
    assert response.status_code == 429


def test_update_manifestation_security(client, normal_user_headers, admin_headers, app):
    # Setup: Create a manifestation
    isbn = "9780141036144"
    with app.app_context():
        work = Work(title="Old Title")
        db.session.add(work)
        db.session.flush()
        expr = Expression(work_id=work.id, content_type="text")
        db.session.add(expr)
        db.session.flush()
        m = Manifestation(expression_id=expr.id, isbn13=isbn)
        db.session.add(m)
        db.session.commit()

    # Anonymous update should fail
    response = client.post(f"/api/isbn/{isbn}", json={"Title": "Hacker Title"})
    assert response.status_code == 401

    # Normal user without permission should fail
    response = client.post(f"/api/isbn/{isbn}", json={"Title": "Sneaky Title"}, headers=normal_user_headers)
    assert response.status_code == 403

    # Admin user (with permission) should succeed
    response = client.post(f"/api/isbn/{isbn}", json={"Title": "Hardened Title"}, headers=admin_headers)
    assert response.status_code == 200


def test_update_manifestation_validation(client, admin_headers, app):
    isbn = "9780141036145"
    with app.app_context():
        work = Work(title="Validate Me")
        db.session.add(work)
        db.session.flush()
        expr = Expression(work_id=work.id, content_type="text")
        db.session.add(expr)
        db.session.flush()
        m = Manifestation(expression_id=expr.id, isbn13=isbn)
        db.session.add(m)
        db.session.commit()

    # Invalid Authors (string instead of list)
    response = client.post(f"/api/isbn/{isbn}", json={"Authors": "Not a list"}, headers=admin_headers)
    assert response.status_code == 400
    assert "Invalid payload" in response.json["error"]


def test_scan_barcode_dynamic_status(client, normal_user_headers, app):
    """`collection_status` must be validated against the allowed set, dynamically.

    The previous assertion was `status_code != 400 or "Invalid payload" not in
    error`, which cannot fail: the 400 path returns an unrelated message, so the
    second disjunct was always true. It passed identically whether the field was
    validated or ignored, which is the only thing the test existed to check.

    Both branches return 400 for a different reason, so the status code on its
    own distinguishes nothing. What distinguishes them is the shape of the body:
    a rejected payload carries pydantic's `details`, a payload that got past
    validation does not.

    @param client: The Flask test client.
    @param normal_user_headers: Auth headers for a normal user.
    @param app: The Flask application.
    @returns: Nothing; a missing validation error fails the test.
    """
    barcode = "9780141036146"

    with (
        patch("app.core.ingest.fetch_isbn_metadata", return_value=None),
        patch("app.core.ingest.fetch_discogs_metadata", return_value=None),
        patch("app.core.ingest.fetch_audio_metadata", return_value=None),
    ):
        accepted = client.post("/api/scan", json={"barcode": barcode, "collection_status": "wish_list"}, headers=normal_user_headers)
    assert accepted.status_code in (
        200,
        201,
        400,
    ), f"unexpected: valid collection_status should not fail with unexpected status {accepted.status_code}"
    if accepted.status_code == 400:
        assert "details" not in accepted.get_json(), f"a valid collection_status was rejected by validation: {accepted.get_json()}"

    rejected = client.post("/api/scan", json={"barcode": barcode, "collection_status": "not_a_real_status"}, headers=normal_user_headers)
    assert rejected.status_code == 400
    details = rejected.get_json()["details"]
    assert "collection_status" in details, f"the error did not name the offending field: {details}"
    assert "not_a_real_status" in details, f"the error did not quote the rejected value: {details}"


class TestItemLendSchemaFrbrBoundary:
    """Schema-level unit tests for ItemLendSchema enforcing the FRBR physical item boundary."""

    def test_lend_schema_rejects_zero_id(self):
        """Assert ItemLendSchema raises ValidationError when item_id is 0.

        item_id == 0 is not a valid entity in the FRBR hierarchy and must never
        reach the physical loan workflow.
        """
        from pydantic import ValidationError as PydanticValidationError

        from app.api.schemas import ItemLendSchema

        with pytest.raises(PydanticValidationError) as exc:
            ItemLendSchema(item_id=0)
        assert "greater than or equal to 1" in str(exc.value).lower()

    def test_lend_schema_rejects_negative_id(self):
        """Assert ItemLendSchema raises ValidationError when item_id is negative.

        Negative IDs are virtual UserWorkIntent adapters (wishlist placeholders).
        They must not be accepted by any physical loan schema.
        """
        from pydantic import ValidationError as PydanticValidationError

        from app.api.schemas import ItemLendSchema

        with pytest.raises(PydanticValidationError) as exc:
            ItemLendSchema(item_id=-10)
        assert "greater than or equal to 1" in str(exc.value).lower()

    def test_lend_schema_accepts_positive_id_with_optional_fields(self):
        """Assert ItemLendSchema accepts a valid physical item ID with optional fields."""
        from app.api.schemas import ItemLendSchema

        schema = ItemLendSchema(item_id=42, borrower_name="Alice")
        assert schema.item_id == 42
        assert schema.borrower_name == "Alice"
        assert schema.borrower_id is None

    def test_lend_schema_rejects_extra_fields(self):
        """Assert ItemLendSchema rejects extra fields (forbid extra mode)."""
        from pydantic import ValidationError as PydanticValidationError

        from app.api.schemas import ItemLendSchema

        with pytest.raises(PydanticValidationError) as exc:
            ItemLendSchema(item_id=1, injected_role="admin")
        assert "Extra inputs are not permitted" in str(exc.value)
