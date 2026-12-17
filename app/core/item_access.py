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
"""
Shared ownership enforcement for physical `/api/items/<id>` endpoints.

`verify_item_ownership()` / `require_item_access()` centralize the strict
"is this user the owner (or an admin)?" check used by mutation-adjacent
endpoints (delete, QR code generation) for physical Item records.

Wishlist entries (UserWorkIntent) are managed through the dedicated
``/api/wishlist`` blueprint and have their own authorization logic.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterable
from functools import wraps
from typing import Any

from flask import g, jsonify
from sqlalchemy import and_, or_

from app.core.permissions import PermissionName
from app.db.models import Item, User, db


def _is_admin(user: User | None) -> bool:
    return bool(user) and any(role.name == "admin" for role in getattr(user, "roles", []))


def _coerce_uuid(value: Any) -> uuid.UUID | None:
    if value is None:
        return None
    if isinstance(value, uuid.UUID):
        return value
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError):
        return None


def _resolve_viewer(viewer: User | uuid.UUID | str | None) -> tuple[User | None, uuid.UUID | None]:
    if viewer is None:
        return None, None
    if isinstance(viewer, User):
        return viewer, _coerce_uuid(getattr(viewer, "id", None))
    viewer_uuid = _coerce_uuid(viewer)
    if viewer_uuid is None:
        return None, None
    return db.session.get(User, viewer_uuid), viewer_uuid


def public_item_filter() -> Any:
    """SQLAlchemy filter matching strictly public, non-hidden physical items."""
    return and_(Item.is_hidden.is_(False), Item.visibility == "public")


def friend_item_filter() -> Any:
    """SQLAlchemy filter matching items visible to direct accepted friends.

    Note: ``friends_only`` and ``shared`` items keep ``is_hidden=True`` by design,
    while ``public`` items must not have ``is_hidden=True``.
    """
    return or_(
        and_(Item.visibility == "public", Item.is_hidden.is_(False)),
        Item.visibility.in_(["friends_only", "shared"]),
    )


def prefetch_owner_visibility_context(owner_ids: Iterable[Any]) -> dict[uuid.UUID, tuple[User | None, bool]]:
    """Batch-load User records and FederationConsent flags to avoid N+1 queries.

    Returns a mapping ``owner_uuid -> (user_or_none, federated_collection_allowed)``.
    """
    uuids = list({u for oid in owner_ids if (u := _coerce_uuid(oid)) is not None})
    if not uuids:
        return {}

    from app.db.federation import FederationConsent

    users = {u.id: u for u in db.session.execute(db.select(User).where(User.id.in_(uuids))).scalars().all()}
    consents = {
        c.user_id: bool(c.federated_collection)
        for c in db.session.execute(db.select(FederationConsent).where(FederationConsent.user_id.in_(uuids))).scalars().all()
    }
    return {uid: (users.get(uid), consents.get(uid, True)) for uid in uuids}


def verify_item_ownership(item_id: int, user_id: uuid.UUID) -> bool:
    """
    Strict owner-or-admin gate for a physical ``item_id``.

    Only positive IDs resolve to ``Item`` (physical holdings). Returns False
    -- never raises -- when the referenced row does not exist, so callers can
    uniformly respond with 404 without a separate existence check.
    """
    user = db.session.get(User, user_id)
    is_admin = _is_admin(user)

    item = db.session.get(Item, item_id)
    if not item:
        return False
    return is_admin or str(item.owner_id) == str(user_id)


def _extract_item_fields(item: Item | dict[str, Any]) -> tuple[Any, Any, bool, str, bool | None]:
    if isinstance(item, dict):
        is_hidden = item.get("is_hidden") is True
        raw_vis = item.get("visibility")
        visibility = str(raw_vis) if raw_vis else ("private" if is_hidden else "public")
        is_public = item.get("is_public") if "is_public" in item else None
        return item.get("owner_id"), item.get("lent_to_user_id"), is_hidden, visibility, is_public

    is_hidden = getattr(item, "is_hidden", False) is True
    raw_vis = getattr(item, "visibility", None)
    visibility = str(raw_vis) if raw_vis else ("private" if is_hidden else "public")
    is_public = item.is_public if hasattr(item, "is_public") else None
    return getattr(item, "owner_id", None), getattr(item, "lent_to_user_id", None), is_hidden, visibility, is_public


def is_item_publicly_visible(
    item: Item | dict[str, Any],
    *,
    owner_cache: dict[uuid.UUID, tuple[User | None, bool]] | None = None,
) -> bool:
    """Determine whether an item is visible to public, unauthenticated callers.

    Checks:
    1. Item's explicit `is_hidden` property (must be False).
    2. Item's explicit `visibility` property (must be `"public"`).
    3. Item's explicit `is_public` property if present (must be True).
    4. Item's `default_item_visibility` from the owner user account:
       If the owner has default_item_visibility == 'private', require explicit
       ``visibility == 'public'`` and ``is_hidden is False``.
    5. FederationConsent: If federated_collection is explicitly False, items are omitted
       from public federation snapshots.

    Args:
        item: Item model or dictionary representation.
        owner_cache: Optional preloaded context from :func:`prefetch_owner_visibility_context`.

    Returns:
        bool: True if item is publicly visible, False otherwise.
    """
    owner_id, _, is_hidden, visibility, is_public = _extract_item_fields(item)
    if is_hidden or visibility != "public" or is_public is False:
        return False

    user_uuid = _coerce_uuid(owner_id)
    if user_uuid is not None:
        if owner_cache is not None and user_uuid in owner_cache:
            user, consent_allowed = owner_cache[user_uuid]
        else:
            user = db.session.get(User, user_uuid)
            consent_allowed = True
            if user is not None:
                from app.db.federation import FederationConsent

                consent = db.session.execute(db.select(FederationConsent).where(FederationConsent.user_id == user.id)).scalars().first()
                if consent and not consent.federated_collection:
                    consent_allowed = False

        if user is not None:
            if getattr(user, "default_item_visibility", "public") == "private" and visibility != "public":
                return False
            if not consent_allowed:
                return False

    return True


def can_read_item(
    viewer: User | uuid.UUID | str | None,
    item: Item | dict[str, Any],
    *,
    direct_friend_ids: set[uuid.UUID] | set[str] | None = None,
    household_ids: set[int] | list[int] | None = None,
    check_consent: bool = False,
    owner_cache: dict[uuid.UUID, tuple[User | None, bool]] | None = None,
) -> bool:
    """Determine whether *viewer* may read *item* under four-tier visibility & direct friendship."""
    owner_id, lent_to_user_id, is_hidden, visibility, is_public = _extract_item_fields(item)
    viewer_user, viewer_uuid = _resolve_viewer(viewer)

    if _is_admin(viewer_user):
        return True
    if viewer_uuid is not None and owner_id is not None and str(owner_id) == str(viewer_uuid):
        return True
    if viewer_uuid is not None and lent_to_user_id is not None and str(lent_to_user_id) == str(viewer_uuid):
        return True
    if viewer_user is not None and viewer_user.has_permission(PermissionName.READ_OWNERS):
        return True

    raw_household_id = item.get("household_id") if isinstance(item, dict) else getattr(item, "household_id", None)
    if viewer_uuid is not None and raw_household_id is not None:
        try:
            hid_int = int(raw_household_id)
        except (TypeError, ValueError):
            hid_int = None
        if hid_int is not None:
            if household_ids is not None:
                if hid_int in household_ids:
                    return True
            else:
                from app.core.household_service import is_household_member

                if is_household_member(hid_int, viewer_uuid):
                    return True

    owner_uuid = _coerce_uuid(owner_id)
    if viewer_uuid is not None and owner_uuid is not None:
        is_direct_friend = False
        if direct_friend_ids is not None:
            is_direct_friend = owner_uuid in direct_friend_ids or str(owner_uuid) in direct_friend_ids
        else:
            from app.core.friend_service import is_friend_of

            is_direct_friend = is_friend_of(viewer_uuid, owner_uuid)

        if is_direct_friend:
            return (visibility == "public" and not is_hidden) or visibility in ("friends_only", "shared")

    if is_hidden or visibility != "public" or is_public is False:
        return False
    if check_consent:
        return is_item_publicly_visible(item, owner_cache=owner_cache)
    return True


def can_mutate_item(
    viewer: User | uuid.UUID | str | None,
    item: Item | None,
    *,
    allow_borrower_status_only: bool = False,
) -> tuple[bool, bool]:
    """Check whether *viewer* can mutate *item*, returning ``(allowed, is_borrower_only)``.

    Standard ``update:item`` on ``RoleName.USER`` governs own-inventory capability
    and MUST NEVER grant mutation access over another user's physical ``Item``.
    """
    if item is None:
        return False, False
    viewer_user, viewer_uuid = _resolve_viewer(viewer)
    if viewer_uuid is None:
        return False, False

    if _is_admin(viewer_user) or (item.owner_id is not None and str(item.owner_id) == str(viewer_uuid)):
        return True, False

    if allow_borrower_status_only and item.lent_to_user_id is not None and str(item.lent_to_user_id) == str(viewer_uuid):
        return True, True

    return False, False


def can_edit_household_location(viewer: User | uuid.UUID | str | None, item: Item | None) -> bool:
    """Return True if *viewer* is an active household member allowed to update *item.physical_location*."""
    if item is None or getattr(item, "household_id", None) is None:
        return False
    _, viewer_uuid = _resolve_viewer(viewer)
    if viewer_uuid is None:
        return False
    from app.core.household_service import is_household_member

    return is_household_member(int(item.household_id), viewer_uuid)


def require_item_access(bola: bool = False) -> Callable:
    """
    Decorator enforcing `verify_item_ownership()` for view functions that
    accept an `item_id` (or `id`) path parameter.

    Must be stacked *below* `@require_auth` (it relies on `g.user_id` already
    being populated; it does not perform authentication itself).

    `bola=True` responds 404 "Item not found" for an existing-but-forbidden
    item as well as a missing one, hiding whether the id exists at all
    (Broken Object Level Authorization protection) -- appropriate for
    read-like endpoints such as QR code generation. `bola=False` (default)
    responds 403 "Forbidden" for an existing-but-forbidden item, matching the
    existing mutation (update/delete) convention.
    """

    def decorator(f: Callable) -> Callable:
        @wraps(f)
        def decorated(*args, **kwargs):
            user_id = getattr(g, "user_id", None)
            if not user_id:
                return jsonify({"success": False, "data": None, "error": "Authentication required"}), 401

            raw_id = kwargs.get("item_id", kwargs.get("id"))
            if raw_id is None:
                raise TypeError("require_item_access() requires an 'item_id' or 'id' path parameter")
            item_id = int(raw_id)

            record = db.session.get(Item, item_id)
            if record is None:
                return jsonify({"success": False, "data": None, "error": "Item not found"}), 404

            if not verify_item_ownership(item_id, user_id):
                if bola:
                    return jsonify({"success": False, "data": None, "error": "Item not found"}), 404
                return jsonify({"success": False, "data": None, "error": "Forbidden"}), 403

            return f(*args, **kwargs)

        return decorated

    return decorator
