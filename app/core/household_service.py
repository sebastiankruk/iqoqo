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
"""Household / Family shared collection service logic (C190)."""

from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload

from app.db import db
from app.db.auth import Household, HouseholdInvite, HouseholdMember, User, generate_household_invite_token
from app.db.core import Item, ItemStatusLog, UserItemReadingState


def _coerce_uuid(value: Any) -> uuid.UUID | None:
    if value is None:
        return None
    if isinstance(value, uuid.UUID):
        return value
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError):
        return None


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def get_user_household_ids(user_id: uuid.UUID | str | None) -> list[int]:
    """Return ordered list of Household IDs that *user_id* actively belongs to."""
    uid = _coerce_uuid(user_id)
    if uid is None:
        return []
    rows = (
        db.session.execute(
            select(HouseholdMember.household_id)
            .where(HouseholdMember.user_id == uid)
            .order_by(HouseholdMember.joined_at.asc(), HouseholdMember.id.asc())
        )
        .scalars()
        .all()
    )
    return [int(hid) for hid in rows]


def get_membership(household_id: int, user_id: uuid.UUID | str | None) -> HouseholdMember | None:
    """Return the active HouseholdMember record for *(household_id, user_id)* if present."""
    uid = _coerce_uuid(user_id)
    if uid is None:
        return None
    return db.session.execute(
        select(HouseholdMember).where(
            HouseholdMember.household_id == household_id,
            HouseholdMember.user_id == uid,
        )
    ).scalar_one_or_none()


def is_household_member(household_id: int | None, user_id: uuid.UUID | str | None) -> bool:
    """Return True iff *user_id* is an active member of *household_id*."""
    if not household_id:
        return False
    return get_membership(int(household_id), user_id) is not None


def resolve_default_household_id_for_user(user_id: uuid.UUID | str | None) -> int | None:
    """Return the first active household_id with ``auto_share_items=True`` for *user_id*."""
    uid = _coerce_uuid(user_id)
    if uid is None:
        return None
    hid = db.session.execute(
        select(HouseholdMember.household_id)
        .where(
            HouseholdMember.user_id == uid,
            HouseholdMember.auto_share_items.is_(True),
        )
        .order_by(HouseholdMember.joined_at.asc(), HouseholdMember.id.asc())
        .limit(1)
    ).scalar_one_or_none()
    return int(hid) if hid is not None else None


def resolve_scoped_household_ids(
    viewer_id: uuid.UUID | str | None,
    household_id: int | None = None,
) -> tuple[list[int], str | None, int]:
    """Resolve accessible household IDs for ``scope=household``.

    When ``household_id`` is explicitly requested and the caller is not a member,
    refuses with HTTP ``403``. Otherwise returns the caller's household memberships.
    """
    uid = _coerce_uuid(viewer_id)
    if uid is None:
        return [], "Unauthorized", 401

    user_hids = get_user_household_ids(uid)
    if household_id is not None:
        if household_id not in user_hids:
            return [], "Forbidden: you are not a member of this household", 403
        return [household_id], None, 200
    return user_hids, None, 200


def backfill_user_household_items(user_id: uuid.UUID, household_id: int) -> int:
    """Link *user_id*'s unshared items (``household_id IS NULL``) to *household_id*."""
    res = db.session.execute(
        update(Item)
        .where(
            Item.owner_id == user_id,
            Item.household_id.is_(None),
        )
        .values(household_id=household_id)
    )
    return int(getattr(res, "rowcount", 0) or 0)


def detach_user_items_from_household(user_id: uuid.UUID, household_id: int) -> int:
    """Detach all items owned by *user_id* from *household_id* while keeping ``Item.owner_id`` intact."""
    res = db.session.execute(
        update(Item)
        .where(
            Item.owner_id == user_id,
            Item.household_id == household_id,
        )
        .values(household_id=None)
    )
    return int(getattr(res, "rowcount", 0) or 0)


def get_household_member_ids(household_id: int) -> list[uuid.UUID]:
    """Return user UUIDs of all members in *household_id*."""
    return list(db.session.execute(select(HouseholdMember.user_id).where(HouseholdMember.household_id == household_id)).scalars().all())


def invalidate_household_facets_cache(
    household_id: int | None,
    *,
    extra_user_ids: list[uuid.UUID | str | None] | None = None,
) -> None:
    """Invalidate facets cache for every member of *household_id* plus optional *extra_user_ids*."""
    from app.core.data_manager import invalidate_facets_cache

    seen: set[str] = set()
    targets: list[uuid.UUID | str] = []
    if household_id:
        for uid in get_household_member_ids(int(household_id)):
            key = str(uid)
            if key not in seen:
                seen.add(key)
                targets.append(uid)
    for extra in extra_user_ids or []:
        if extra is not None and str(extra) not in seen:
            seen.add(str(extra))
            targets.append(extra)
    if not targets:
        invalidate_facets_cache(None)
        return
    for target in targets:
        invalidate_facets_cache(target)


def serialize_household(
    household: Household,
    *,
    viewer_id: uuid.UUID | str | None = None,
    shared_item_count: int | None = None,
    invites_list: list[HouseholdInvite] | None = None,
) -> dict[str, Any]:
    """Serialize household including roster and (for owners) active/recent invites."""
    uid = _coerce_uuid(viewer_id)
    data = household.to_dict()
    members = sorted(
        household.members or [],
        key=lambda m: (0 if m.role == "owner" else 1, m.joined_at or datetime.now(UTC), m.id or 0),
    )
    my_membership = next((m for m in members if uid is not None and m.user_id == uid), None)
    data["members"] = [m.to_dict() for m in members]
    data["my_role"] = my_membership.role if my_membership else None
    data["auto_share_items"] = bool(my_membership.auto_share_items) if my_membership else False

    if shared_item_count is None:
        shared_count = (
            db.session.execute(
                select(func.count(Item.id)).where(Item.household_id == household.id)
            ).scalar()  # pylint: disable=not-callable
            or 0
        )
        data["shared_item_count"] = int(shared_count)
    else:
        data["shared_item_count"] = int(shared_item_count)

    if my_membership and my_membership.role == "owner":
        if invites_list is None:
            invites = (
                db.session.execute(
                    select(HouseholdInvite)
                    .where(HouseholdInvite.household_id == household.id)
                    .order_by(HouseholdInvite.created_at.desc(), HouseholdInvite.id.desc())
                    .limit(20)
                )
                .scalars()
                .all()
            )
        else:
            invites = invites_list[:20]
        data["invites"] = [inv.to_dict() for inv in invites]
    else:
        data["invites"] = []
    return data


def list_user_households(user_id: uuid.UUID | str) -> list[dict[str, Any]]:
    """Return all households *user_id* belongs to, batched without N+1 queries."""
    uid = _coerce_uuid(user_id)
    if uid is None:
        return []
    hids = get_user_household_ids(uid)
    if not hids:
        return []
    households = (
        db.session.execute(
            select(Household)
            .options(selectinload(Household.members).selectinload(HouseholdMember.user))
            .where(Household.id.in_(hids))
            .order_by(Household.created_at.asc(), Household.id.asc())
        )
        .scalars()
        .all()
    )
    if not households:
        return []

    counts_by_hid: dict[int, int] = dict(
        db.session.execute(
            select(Item.household_id, func.count(Item.id))  # pylint: disable=not-callable
            .where(Item.household_id.in_(hids))
            .group_by(Item.household_id)
        ).all()
    )

    owned_hids = [h.id for h in households if any(m.user_id == uid and m.role == "owner" for m in (h.members or []))]
    invites_by_hid: dict[int, list[HouseholdInvite]] = {}
    if owned_hids:
        all_invites = (
            db.session.execute(
                select(HouseholdInvite)
                .where(HouseholdInvite.household_id.in_(owned_hids))
                .order_by(HouseholdInvite.created_at.desc(), HouseholdInvite.id.desc())
            )
            .scalars()
            .all()
        )
        for inv in all_invites:
            bucket = invites_by_hid.setdefault(inv.household_id, [])
            if len(bucket) < 20:
                bucket.append(inv)

    return [
        serialize_household(
            h,
            viewer_id=uid,
            shared_item_count=counts_by_hid.get(h.id, 0),
            invites_list=invites_by_hid.get(h.id, []),
        )
        for h in households
    ]


def create_household(
    owner_id: uuid.UUID | str,
    name: str,
    *,
    description: str | None = None,
    auto_share_items: bool = True,
    backfill_existing_items: bool = False,
) -> dict[str, Any]:
    """Create a Household, enroll creator as ``owner``, and optionally link existing items."""
    uid = _coerce_uuid(owner_id)
    if uid is None:
        raise ValueError("Invalid owner_id")

    household = Household(name=name.strip(), description=description.strip() if description else None, created_by=uid)
    db.session.add(household)
    db.session.flush()

    membership = HouseholdMember(
        household_id=household.id,
        user_id=uid,
        role="owner",
        auto_share_items=bool(auto_share_items),
    )
    db.session.add(membership)
    db.session.flush()

    if backfill_existing_items:
        backfill_user_household_items(uid, household.id)

    db.session.commit()
    db.session.refresh(household)
    return serialize_household(household, viewer_id=uid)


def update_household(
    household_id: int,
    actor_id: uuid.UUID | str,
    *,
    name: str | None = None,
    description: str | None = None,
    description_set: bool = False,
) -> tuple[dict[str, Any] | None, str | None, int]:
    """Update Household metadata if *actor_id* is a household owner."""
    household = db.session.get(Household, household_id)
    if not household:
        return None, "Household not found", 404
    member = get_membership(household_id, actor_id)
    if not member or member.role != "owner":
        return None, "Forbidden: only household owners may update household settings", 403

    if name is not None:
        household.name = name.strip()
    if description_set:
        household.description = description.strip() if description else None
    db.session.commit()
    db.session.refresh(household)
    return serialize_household(household, viewer_id=actor_id), None, 200


def delete_household(household_id: int, actor_id: uuid.UUID | str) -> tuple[bool, str | None, int]:
    """Dissolve a household cleanly, detaching all items while preserving ``owner_id``."""
    household = db.session.get(Household, household_id)
    if not household:
        return False, "Household not found", 404
    member = get_membership(household_id, actor_id)
    if not member or member.role != "owner":
        return False, "Forbidden: only household owners may delete the household", 403

    db.session.execute(update(Item).where(Item.household_id == household_id).values(household_id=None))
    db.session.delete(household)
    db.session.commit()
    return True, None, 200


def update_membership_preferences(
    household_id: int,
    user_id: uuid.UUID | str,
    *,
    auto_share_items: bool | None = None,
    backfill_existing_items: bool = False,
    unshare_existing_items: bool = False,
) -> tuple[dict[str, Any] | None, str | None, int]:
    """Update caller's membership ``auto_share_items`` and run optional bulk item link/unlink."""
    uid = _coerce_uuid(user_id)
    if uid is None:
        return None, "Unauthorized", 401
    household = db.session.get(Household, household_id)
    if not household:
        return None, "Household not found", 404
    member = get_membership(household_id, uid)
    if not member:
        return None, "Forbidden: you are not a member of this household", 403

    if auto_share_items is not None:
        member.auto_share_items = bool(auto_share_items)

    affected_items = 0
    if unshare_existing_items:
        affected_items = detach_user_items_from_household(uid, household_id)
    elif backfill_existing_items:
        affected_items = backfill_user_household_items(uid, household_id)

    db.session.commit()
    payload = member.to_dict()
    payload["affected_items"] = affected_items
    return payload, None, 200


def remove_household_member(
    household_id: int,
    target_user_id: uuid.UUID | str,
    actor_user_id: uuid.UUID | str,
) -> tuple[dict[str, Any] | None, str | None, int]:
    """Remove *target_user_id* from *household_id* and clear ``Item.household_id`` on their copies."""
    target_uid = _coerce_uuid(target_user_id)
    actor_uid = _coerce_uuid(actor_user_id)
    if target_uid is None or actor_uid is None:
        return None, "Invalid user ID", 400

    household = db.session.get(Household, household_id)
    if not household:
        return None, "Household not found", 404

    actor_member = get_membership(household_id, actor_uid)
    if not actor_member:
        return None, "Forbidden: you are not a member of this household", 403

    is_self = target_uid == actor_uid
    if not is_self and actor_member.role != "owner":
        return None, "Forbidden: only household owners may remove other members", 403

    target_member = get_membership(household_id, target_uid)
    if not target_member:
        return None, "Household member not found", 404

    all_members = db.session.execute(select(HouseholdMember).where(HouseholdMember.household_id == household_id)).scalars().all()
    remaining_owners = [m for m in all_members if m.user_id != target_uid and m.role == "owner"]
    remaining_others = [m for m in all_members if m.user_id != target_uid]
    if target_member.role == "owner" and not remaining_owners and remaining_others:
        # Promote longest-tenured remaining member cleanly if the sole owner departs,
        # preventing an ownerless household.
        promoted = sorted(remaining_others, key=lambda m: (m.joined_at or datetime.now(UTC), m.id or 0))[0]
        promoted.role = "owner"

    detached_count = detach_user_items_from_household(target_uid, household_id)
    db.session.delete(target_member)
    if not remaining_others:
        db.session.delete(household)
    db.session.commit()

    return {"removed_user_id": str(target_uid), "detached_items": detached_count}, None, 200


def create_household_invite(
    household_id: int,
    actor_user_id: uuid.UUID | str,
    *,
    role: str = "member",
    max_uses: int = 5,
    expires_in_hours: int | None = 168,
) -> tuple[dict[str, Any] | None, str | None, int]:
    """Create a hashed invite token returning raw ``invite_path``/``invite_url`` once."""
    uid = _coerce_uuid(actor_user_id)
    if uid is None:
        return None, "Unauthorized", 401
    household = db.session.get(Household, household_id)
    if not household:
        return None, "Household not found", 404
    member = get_membership(household_id, uid)
    if not member or member.role != "owner":
        return None, "Forbidden: only household owners may create invite links", 403

    if role not in ("owner", "member"):
        return None, "Invalid role: must be 'owner' or 'member'", 400
    if int(max_uses) < 1 or int(max_uses) > 100:
        return None, "max_uses must be between 1 and 100", 400
    if expires_in_hours is not None and (int(expires_in_hours) < 1 or int(expires_in_hours) > 8760):
        return None, "expires_in_hours must be between 1 and 8760", 400

    raw_token, token_hash = generate_household_invite_token()
    expires_at = datetime.now(UTC) + timedelta(hours=expires_in_hours) if expires_in_hours else None
    invite = HouseholdInvite(
        household_id=household_id,
        created_by=uid,
        token_hash=token_hash,
        role=role,
        max_uses=max_uses,
        uses_count=0,
        expires_at=expires_at,
    )
    db.session.add(invite)
    db.session.commit()

    from app.db.env import resolve_frontend_url

    invite_path = f"/household/join/{raw_token}"
    frontend_url = resolve_frontend_url().rstrip("/")
    payload = invite.to_dict()
    payload["invite_path"] = invite_path
    payload["invite_url"] = f"{frontend_url}{invite_path}"
    return payload, None, 201


def revoke_household_invite(
    household_id: int,
    invite_id: int,
    actor_user_id: uuid.UUID | str,
) -> tuple[dict[str, Any] | None, str | None, int]:
    """Revoke an existing invite link for *household_id*."""
    member = get_membership(household_id, actor_user_id)
    if not member or member.role != "owner":
        return None, "Forbidden: only household owners may revoke invites", 403
    invite = db.session.execute(
        select(HouseholdInvite).where(
            HouseholdInvite.id == invite_id,
            HouseholdInvite.household_id == household_id,
        )
    ).scalar_one_or_none()
    if not invite:
        return None, "Invite not found", 404
    if invite.revoked_at is None:
        invite.revoked_at = datetime.now(UTC)
        db.session.commit()
    return invite.to_dict(), None, 200


def _validate_invite_token(raw_token: str) -> tuple[HouseholdInvite | None, str | None, int]:
    clean = (raw_token or "").strip()
    if not clean:
        return None, "Invite not found", 404
    token_hash = hashlib.sha256(clean.encode("utf-8")).hexdigest()
    invite = db.session.execute(select(HouseholdInvite).where(HouseholdInvite.token_hash == token_hash)).scalar_one_or_none()
    if invite is None:
        return None, "Invite not found", 404
    if invite.revoked_at is not None:
        return None, "Invite has been revoked", 410
    exp = _as_utc(invite.expires_at)
    if exp is not None and exp <= datetime.now(UTC):
        return None, "Invite has expired", 410
    if int(invite.uses_count or 0) >= int(invite.max_uses or 1):
        return None, "Invite has reached maximum uses", 410
    return invite, None, 200


def preview_household_invite(
    raw_token: str,
    viewer_id: uuid.UUID | str | None = None,
) -> tuple[dict[str, Any] | None, str | None, int]:
    """Strictly read-only preview of an invite link (safe for GET mail scanners / prefetches)."""
    invite, err, status = _validate_invite_token(raw_token)
    if err or invite is None:
        return None, err, status

    household = db.session.get(Household, invite.household_id)
    if not household:
        return None, "Household not found", 404

    viewer_uid = _coerce_uuid(viewer_id)
    already_member = viewer_uid is not None and is_household_member(household.id, viewer_uid)
    return (
        {
            "household_id": household.id,
            "household_name": household.name,
            "household_description": household.description,
            "member_count": len(household.members or []),
            "role": invite.role,
            "expires_at": invite.expires_at.isoformat() if invite.expires_at else None,
            "already_member": already_member,
        },
        None,
        200,
    )


def accept_household_invite(
    raw_token: str,
    user_id: uuid.UUID | str,
    *,
    auto_share_items: bool = True,
    backfill_existing_items: bool = False,
) -> tuple[dict[str, Any] | None, str | None, int]:
    """Explicitly consume one invite slot atomically and enroll *user_id* into the Household."""
    uid = _coerce_uuid(user_id)
    if uid is None:
        return None, "Unauthorized", 401

    invite, err, status = _validate_invite_token(raw_token)
    if err or invite is None:
        return None, err, status

    household = db.session.get(Household, invite.household_id)
    if not household:
        return None, "Household not found", 404

    existing = get_membership(household.id, uid)
    if existing is not None:
        return (
            {
                "household": serialize_household(household, viewer_id=uid),
                "membership": existing.to_dict(),
                "already_member": True,
            },
            None,
            200,
        )

    # Atomic conditional increment guarantees concurrent requests cannot exceed max_uses or expiry.
    bind = db.session.get_bind()
    is_sqlite = bind is not None and bind.dialect.name == "sqlite"
    now = datetime.now(UTC).replace(tzinfo=None) if is_sqlite else datetime.now(UTC)
    res = db.session.execute(
        update(HouseholdInvite)
        .where(
            HouseholdInvite.id == invite.id,
            HouseholdInvite.revoked_at.is_(None),
            HouseholdInvite.uses_count < HouseholdInvite.max_uses,
            or_(HouseholdInvite.expires_at.is_(None), HouseholdInvite.expires_at > now),
        )
        .values(uses_count=HouseholdInvite.uses_count + 1)
        .execution_options(synchronize_session=False)
    )
    if int(getattr(res, "rowcount", 0) or 0) != 1:
        db.session.rollback()
        return None, "Invite is no longer active", 410

    membership = HouseholdMember(
        household_id=household.id,
        user_id=uid,
        role=invite.role if invite.role in ("owner", "member") else "member",
        auto_share_items=bool(auto_share_items),
    )
    db.session.add(membership)
    try:
        db.session.flush()
    except IntegrityError:
        db.session.rollback()
        concurrent_existing = get_membership(household.id, uid)
        if concurrent_existing is not None:
            return (
                {
                    "household": serialize_household(household, viewer_id=uid),
                    "membership": concurrent_existing.to_dict(),
                    "already_member": True,
                },
                None,
                200,
            )
        return None, "Could not accept invite", 409

    if backfill_existing_items:
        backfill_user_household_items(uid, household.id)

    db.session.commit()
    db.session.refresh(household)
    return (
        {
            "household": serialize_household(household, viewer_id=uid),
            "membership": membership.to_dict(),
            "already_member": False,
        },
        None,
        200,
    )


def get_or_build_my_reading_summary(
    item: Item,
    user_id: uuid.UUID | str,
    *,
    owner_summary_fallback: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Return *user_id*'s personal reading state for *item*.

    If the caller is the item's owner and no ``UserItemReadingState`` row exists yet,
    seeds the projection cleanly from ``Item.status`` and ``Item.meta`` without forcing
    a separate migration backfill.
    """
    uid = _coerce_uuid(user_id)
    if uid is None:
        return {
            "status": None,
            "total_minutes": 0,
            "sessions_count": 0,
            "reading_sessions": [],
            "started_at": None,
            "finished_at": None,
            "elapsed_days": None,
        }

    state = db.session.execute(
        select(UserItemReadingState).where(
            UserItemReadingState.user_id == uid,
            UserItemReadingState.item_id == item.id,
        )
    ).scalar_one_or_none()
    if state is not None:
        return state.to_summary_dict()

    if str(item.owner_id) == str(uid) and owner_summary_fallback is not None:
        meta = item.meta if isinstance(item.meta, dict) else {}
        raw_sessions = meta.get("reading_sessions")
        sessions = list(raw_sessions) if isinstance(raw_sessions, list) else []
        return {
            "user_id": str(uid),
            "item_id": item.id,
            "status": item.status,
            "total_minutes": owner_summary_fallback.get("total_minutes", 0),
            "sessions_count": owner_summary_fallback.get("sessions_count", 0),
            "reading_sessions": sessions,
            "started_at": owner_summary_fallback.get("started_at"),
            "completed_at": owner_summary_fallback.get("finished_at"),
            "finished_at": owner_summary_fallback.get("finished_at"),
            "elapsed_days": owner_summary_fallback.get("elapsed_days"),
            "updated_at": item.updated_at.isoformat() if item.updated_at else None,
        }

    return {
        "user_id": str(uid),
        "item_id": item.id,
        "status": "want_to_read",
        "total_minutes": 0,
        "sessions_count": 0,
        "reading_sessions": [],
        "started_at": None,
        "completed_at": None,
        "finished_at": None,
        "elapsed_days": None,
        "updated_at": None,
    }


def _init_reading_state_for_user(
    item: Item,
    user_id: uuid.UUID,
    *,
    initial_status: str,
    started_at: datetime | None,
) -> UserItemReadingState:
    """Create a fresh ``UserItemReadingState``, seeding owner legacy sessions when present."""
    is_owner = str(item.owner_id) == str(user_id)
    meta = item.meta if is_owner and isinstance(item.meta, dict) else {}
    raw_sessions = meta.get("reading_sessions")
    base_sessions = list(raw_sessions) if isinstance(raw_sessions, list) else []
    state = UserItemReadingState(
        user_id=user_id,
        item_id=item.id,
        status=initial_status,
        reading_sessions=base_sessions,
        total_reading_minutes=int(meta.get("total_reading_minutes") or 0),
        reading_sessions_count=int(meta.get("reading_sessions_count") or len(base_sessions)),
        started_at=started_at,
    )
    db.session.add(state)
    return state


def upsert_my_reading_status(item: Item, user_id: uuid.UUID, new_status: str) -> dict[str, Any]:
    """Update *user_id*'s independent ``UserItemReadingState``; sync ``Item.status`` if caller owns *item*."""
    now = datetime.now(UTC)
    state = db.session.execute(
        select(UserItemReadingState).where(
            UserItemReadingState.user_id == user_id,
            UserItemReadingState.item_id == item.id,
        )
    ).scalar_one_or_none()
    if state is None:
        state = _init_reading_state_for_user(item, user_id, initial_status=new_status, started_at=None)

    state.status = new_status
    if new_status in ("reading", "currently_reading", "playing", "in_progress") and state.started_at is None:
        state.started_at = now
    elif new_status in ("read", "completed"):
        if state.started_at is None:
            state.started_at = now
        state.completed_at = now

    if str(item.owner_id) == str(user_id) and item.status != new_status:
        old_status = item.status
        item.status = new_status
        db.session.add(ItemStatusLog(item_id=item.id, user_id=user_id, old_status=old_status, new_status=new_status))

    db.session.commit()
    return state.to_summary_dict()


def append_my_reading_session(
    item: Item,
    user_id: uuid.UUID,
    *,
    duration_minutes: int,
    pages_read: int | None = None,
    note: str | None = None,
    max_sessions: int = 200,
) -> dict[str, Any]:
    """Log an isolated reading session for *user_id* and sync owner ``Item.meta`` when caller owns *item*."""
    now = datetime.now(UTC)
    state = db.session.execute(
        select(UserItemReadingState).where(
            UserItemReadingState.user_id == user_id,
            UserItemReadingState.item_id == item.id,
        )
    ).scalar_one_or_none()

    if state is None:
        initial_status = item.status if str(item.owner_id) == str(user_id) and item.status else "reading"
        state = _init_reading_state_for_user(item, user_id, initial_status=initial_status, started_at=now)

    entry = {
        "duration_minutes": duration_minutes,
        "pages_read": pages_read,
        "note": note,
        "logged_at": now.isoformat(),
    }
    sessions = list(state.reading_sessions or [])
    sessions.append(entry)
    if len(sessions) > max_sessions:
        sessions = sessions[-max_sessions:]
    state.reading_sessions = sessions
    state.total_reading_minutes = int(state.total_reading_minutes or 0) + duration_minutes
    state.reading_sessions_count = int(state.reading_sessions_count or 0) + 1
    if state.started_at is None:
        state.started_at = now

    if str(item.owner_id) == str(user_id):
        from sqlalchemy.orm.attributes import flag_modified

        meta = dict(item.meta) if isinstance(item.meta, dict) else {}
        meta["reading_sessions"] = list(sessions)
        meta["total_reading_minutes"] = int(state.total_reading_minutes)
        meta["reading_sessions_count"] = int(state.reading_sessions_count)
        item.meta = meta
        flag_modified(item, "meta")

    db.session.commit()
    return state.to_summary_dict()


def build_household_scan_matches(
    viewer_id: uuid.UUID | str | None,
    manifestation_id: int,
    work_id: int | None = None,
) -> list[dict[str, Any]]:
    """Return active household copies owned by *other* household members for C175 scan guard."""
    uid = _coerce_uuid(viewer_id)
    if uid is None:
        return []
    user_hids = get_user_household_ids(uid)
    if not user_hids:
        return []

    from app.db.core import Expression, Manifestation

    stmt = (
        select(Item, User)
        .join(User, Item.owner_id == User.id)
        .join(Manifestation, Item.manifestation_id == Manifestation.id)
        .join(Expression, Manifestation.expression_id == Expression.id)
        .where(
            Item.household_id.in_(user_hids),
            Item.owner_id != uid,
            Item.collection_status != "wish_list",
        )
    )
    if work_id is not None:
        stmt = stmt.where((Item.manifestation_id == manifestation_id) | (Expression.work_id == work_id))
    else:
        stmt = stmt.where(Item.manifestation_id == manifestation_id)

    rows = db.session.execute(stmt.order_by(Item.id.asc()).limit(10)).all()
    matches: list[dict[str, Any]] = []
    for item, owner in rows:
        matches.append(
            {
                "item_id": item.id,
                "manifestation_id": item.manifestation_id,
                "household_id": item.household_id,
                "owner_id": str(item.owner_id),
                "owner_display_name": owner.display_name or owner.public_username or "Household Member",
                "owner_username": owner.public_username,
                "physical_location": item.physical_location,
                "status": item.status,
                "collection_status": item.collection_status,
                "exact_manifestation": int(item.manifestation_id) == int(manifestation_id),
            }
        )
    return matches
