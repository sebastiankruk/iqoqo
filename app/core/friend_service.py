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
"""Friendship and mutual contact management service.

Handles local user friendships and federated contact relationships,
authorizing access to 'friends_only' visibility tiers across the catalog.
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import selectinload

from app.api.filters import escape_ilike_term
from app.core.iri import canonical_actor_iri, get_federation_base_url
from app.core.item_access import friend_item_filter, public_item_filter
from app.core.notifications import create_notification
from app.db import db
from app.db.auth import User, UserFriendship
from app.db.core import Item
from app.db.federation import (
    FederationActivity,
    FederationActor,
    FederationConsent,
    FederationFollower,
    FederationInstance,
    FollowStatus,
    TrustLevel,
)

logger = logging.getLogger(__name__)


class BlockedInstanceError(Exception):
    """Raised when a remote discovery handle targets a BLOCKED peer instance."""

    def __init__(self, domain: str) -> None:
        super().__init__(f"Cannot connect with user from blocked instance {domain}")
        self.domain = domain


def _coerce_uuid(value: uuid.UUID | str | None) -> uuid.UUID | None:
    if value is None:
        return None
    if isinstance(value, uuid.UUID):
        return value
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError):
        return None


def _compute_visible_item_counts(
    owner_uuids: list[uuid.UUID],
    accepted_friend_uuids: set[uuid.UUID],
) -> dict[uuid.UUID, int]:
    """Return viewer-eligible item counts keyed by owner UUID in one GROUP BY SQL query."""
    if not owner_uuids:
        return {}
    friend_owners = [oid for oid in owner_uuids if oid in accepted_friend_uuids]
    public_owners = [oid for oid in owner_uuids if oid not in accepted_friend_uuids]
    clauses = []
    if friend_owners:
        clauses.append(and_(Item.owner_id.in_(friend_owners), friend_item_filter()))
    if public_owners:
        clauses.append(and_(Item.owner_id.in_(public_owners), public_item_filter()))
    if not clauses:
        return {}

    stmt = select(Item.owner_id, func.count(Item.id)).where(or_(*clauses)).group_by(Item.owner_id)  # pylint: disable=not-callable
    rows = db.session.execute(stmt).all()
    return {owner_id: int(cnt or 0) for owner_id, cnt in rows}


def _load_friendship_map(
    caller_uuid: uuid.UUID | None,
    target_uuids: list[uuid.UUID],
) -> dict[uuid.UUID, tuple[str, int | None]]:
    """Batch-load friendship state (relationship_status, friendship_id) for target users."""
    if caller_uuid is None or not target_uuids:
        return {}

    stmt = select(UserFriendship).where(
        or_(
            and_(UserFriendship.requester_id == caller_uuid, UserFriendship.addressee_id.in_(target_uuids)),
            and_(UserFriendship.addressee_id == caller_uuid, UserFriendship.requester_id.in_(target_uuids)),
        )
    )
    mapping: dict[uuid.UUID, tuple[str, int | None]] = {}
    for row in db.session.execute(stmt).scalars().all():
        other_id = row.addressee_id if row.requester_id == caller_uuid else row.requester_id
        if row.status == "accepted":
            mapping[other_id] = ("accepted", row.id)
        elif row.status == "pending":
            rel = "outgoing_pending" if row.requester_id == caller_uuid else "incoming_pending"
            mapping[other_id] = (rel, row.id)
    return mapping


def get_relationship_state(
    viewer_id: uuid.UUID | str | None,
    target_user_id: uuid.UUID | str,
) -> tuple[str, int | None]:
    """Return (relationship_status, friendship_id) between viewer and target user."""
    target_uuid = _coerce_uuid(target_user_id)
    if target_uuid is None:
        return "none", None
    viewer_uuid = _coerce_uuid(viewer_id)
    if viewer_uuid is None:
        return "none", None
    if viewer_uuid == target_uuid:
        return "self", None
    return _load_friendship_map(viewer_uuid, [target_uuid]).get(target_uuid, ("none", None))


def resolve_scoped_friend_ids(
    viewer_id: uuid.UUID | str | None,
    owner_username: str | None,
) -> tuple[list[uuid.UUID], str | None, int]:
    """Resolve accepted local friend UUIDs for ``scope=friends``, optionally narrowed to ``owner_username``.

    Returns ``(friend_ids, error_message, status_code)``. Refuses with 403 if a specific
    ``owner_username`` is requested that does not belong to an accepted local friend.
    """
    if not viewer_id:
        return [], None, 200
    accepted_ids = get_friend_user_ids(viewer_id)
    clean_username = (owner_username or "").strip()
    if not clean_username:
        return list(accepted_ids), None, 200

    target_user = db.session.execute(select(User).where(func.lower(User.public_username) == clean_username.lower())).scalar_one_or_none()
    if target_user is None or target_user.id not in accepted_ids:
        return [], "Specified user is not an accepted friend", 403
    return [target_user.id], None, 200


def is_friend_of(
    viewer_user_id: uuid.UUID | str | None,
    owner_user_id: uuid.UUID | str,
    remote_actor_id: int | str | None = None,
) -> bool:
    """Determine whether a viewer is an accepted friend of an entity owner.

    Args:
        viewer_user_id: UUID or string ID of the viewing local user, or None if anonymous/remote.
        owner_user_id: UUID or string ID of the resource owner.
        remote_actor_id: Optional ID of remote ActivityPub actor.

    Returns:
        True if the viewer is identical to owner or has an accepted friendship.
    """
    if not owner_user_id:
        return False

    # Owner always sees own items
    if viewer_user_id and str(viewer_user_id) == str(owner_user_id):
        return True

    try:
        owner_uuid = uuid.UUID(str(owner_user_id)) if not isinstance(owner_user_id, uuid.UUID) else owner_user_id
    except ValueError:
        return False

    # Check local friendship
    if viewer_user_id:
        try:
            viewer_uuid = uuid.UUID(str(viewer_user_id)) if not isinstance(viewer_user_id, uuid.UUID) else viewer_user_id
            stmt = select(UserFriendship.id).where(
                UserFriendship.status == "accepted",
                or_(
                    and_(UserFriendship.requester_id == viewer_uuid, UserFriendship.addressee_id == owner_uuid),
                    and_(UserFriendship.requester_id == owner_uuid, UserFriendship.addressee_id == viewer_uuid),
                ),
            )
            if db.session.execute(stmt).scalar() is not None:
                return True
        except ValueError:
            pass

    # Check federated follow / friend relationship
    if remote_actor_id is not None:
        try:
            actor_id_int = int(remote_actor_id)
            stmt = select(FederationFollower.id).where(
                FederationFollower.local_user_id == owner_uuid,
                FederationFollower.remote_actor_id == actor_id_int,
                FederationFollower.status == FollowStatus.ACCEPTED,
            )
            if db.session.execute(stmt).scalar() is not None:
                return True
        except (ValueError, TypeError):
            pass

    return False


def get_friend_user_ids(user_id: uuid.UUID | str) -> set[uuid.UUID]:
    """Retrieve all local user UUIDs who share an accepted friendship with user_id.

    Args:
        user_id: Target user UUID.

    Returns:
        Set of friend UUIDs.
    """
    try:
        u_uuid = uuid.UUID(str(user_id)) if not isinstance(user_id, uuid.UUID) else user_id
    except ValueError:
        return set()

    stmt = select(UserFriendship).where(
        UserFriendship.status == "accepted",
        or_(UserFriendship.requester_id == u_uuid, UserFriendship.addressee_id == u_uuid),
    )
    rows = db.session.execute(stmt).scalars().all()
    friends: set[uuid.UUID] = set()
    for row in rows:
        if row.requester_id == u_uuid:
            friends.add(row.addressee_id)
        else:
            friends.add(row.requester_id)
    return friends


def list_friends(user_id: uuid.UUID | str) -> dict[str, list[dict[str, Any]]]:
    """Return lists of accepted friends, incoming requests, and outgoing requests.

    Args:
        user_id: Target user UUID.

    Returns:
        Dictionary with 'accepted', 'incoming', and 'outgoing' lists.
    """
    try:
        u_uuid = uuid.UUID(str(user_id)) if not isinstance(user_id, uuid.UUID) else user_id
    except ValueError:
        return {"accepted": [], "incoming": [], "outgoing": []}

    stmt = (
        select(UserFriendship)
        .options(selectinload(UserFriendship.requester), selectinload(UserFriendship.addressee))
        .where(or_(UserFriendship.requester_id == u_uuid, UserFriendship.addressee_id == u_uuid))
    )
    friendships = db.session.execute(stmt).scalars().all()

    local_owner_uuids: list[uuid.UUID] = []
    accepted_local_uuids: set[uuid.UUID] = set()
    for f in friendships:
        is_requester = f.requester_id == u_uuid
        other_user = f.addressee if is_requester else f.requester
        if other_user:
            local_owner_uuids.append(other_user.id)
            if f.status == "accepted":
                accepted_local_uuids.add(other_user.id)

    visible_counts = _compute_visible_item_counts(local_owner_uuids, accepted_local_uuids)

    accepted = []
    incoming = []
    outgoing = []

    for f in friendships:
        is_requester = f.requester_id == u_uuid
        other_user = f.addressee if is_requester else f.requester
        if not other_user:
            continue

        collection_url = f"/u/{other_user.public_username}" if other_user.public_username else None
        item_data = {
            "friendship_id": f.id,
            "user_id": str(other_user.id),
            "username": other_user.public_username,
            "display_name": other_user.display_name or other_user.public_username or "Collector",
            "avatar_url": other_user.avatar_url,
            "status": f.status,
            "created_at": f.created_at.isoformat() if f.created_at else None,
            "is_federated": False,
            "visible_item_count": visible_counts.get(other_user.id, 0),
            "collection_url": collection_url,
        }

        if f.status == "accepted":
            accepted.append(item_data)
        elif f.status == "pending":
            if is_requester:
                outgoing.append(item_data)
            else:
                incoming.append(item_data)

    # Also include accepted and pending federated followers/actors
    fed_stmt = (
        select(FederationFollower, FederationActor)
        .join(FederationActor, FederationFollower.remote_actor_id == FederationActor.id)
        .where(FederationFollower.local_user_id == u_uuid)
    )
    fed_results = db.session.execute(fed_stmt).all()

    # Pre-fetch outbound and inbound Follow activities for accurate directional segregation
    outbound_acts = (
        db.session.execute(
            select(FederationActivity).where(
                FederationActivity.direction == "outbound",
                FederationActivity.activity_type == "Follow",
                or_(
                    FederationActivity.actor_uri.ilike(f"%{u_uuid}%"),
                    FederationActivity.actor_uri == canonical_actor_iri(u_uuid),
                ),
            )
        )
        .scalars()
        .all()
    )

    outbound_by_target: dict[str, datetime] = {}
    for o_act in outbound_acts:
        if not o_act.created_at:
            continue
        if o_act.target_uri:
            prev = outbound_by_target.get(o_act.target_uri)
            if not prev or o_act.created_at > prev:
                outbound_by_target[o_act.target_uri] = o_act.created_at
        if isinstance(o_act.object_json, dict):
            obj = o_act.object_json.get("object")
            if isinstance(obj, str):
                prev = outbound_by_target.get(obj)
                if not prev or o_act.created_at > prev:
                    outbound_by_target[obj] = o_act.created_at

    pending_actor_uris = [act.actor_uri for fol, act in fed_results if fol.status == FollowStatus.PENDING and act.actor_uri]
    inbound_by_actor: dict[str, datetime] = {}
    if pending_actor_uris:
        local_actor_iri = canonical_actor_iri(u_uuid)
        inbound_acts = (
            db.session.execute(
                select(FederationActivity).where(
                    FederationActivity.direction == "inbound",
                    FederationActivity.activity_type == "Follow",
                    FederationActivity.actor_uri.in_(pending_actor_uris),
                )
            )
            .scalars()
            .all()
        )
        for i_act in inbound_acts:
            if not i_act.actor_uri or not i_act.created_at:
                continue
            target_match = False
            if i_act.target_uri and (i_act.target_uri == local_actor_iri or str(u_uuid) in i_act.target_uri):
                target_match = True
            elif isinstance(i_act.object_json, dict):
                obj = i_act.object_json.get("object")
                if isinstance(obj, str) and (obj == local_actor_iri or str(u_uuid) in obj):
                    target_match = True
            if target_match:
                prev = inbound_by_actor.get(i_act.actor_uri)
                if not prev or i_act.created_at > prev:
                    inbound_by_actor[i_act.actor_uri] = i_act.created_at

    for fol, act in fed_results:
        domain = act.instance.domain if act.instance else None
        handle = f"@{act.username}@{domain}" if (act.username and domain) else (act.username or act.actor_uri)
        fed_data = {
            "friendship_id": f"fed:{fol.id}",
            "user_id": str(fol.remote_actor_id),
            "username": act.username or act.actor_uri,
            "handle": handle,
            "domain": domain,
            "display_name": act.display_name or act.username,
            "avatar_url": None,
            "status": fol.status,
            "created_at": fol.created_at.isoformat() if fol.created_at else None,
            "is_federated": True,
            "actor_uri": act.actor_uri,
            "visible_item_count": None,
            "collection_url": f"/friends?remote={fol.remote_actor_id}",
        }
        if fol.status == FollowStatus.ACCEPTED:
            accepted.append(fed_data)
        elif fol.status == FollowStatus.PENDING:
            latest_out = None
            if act.actor_uri and act.actor_uri in outbound_by_target:
                latest_out = outbound_by_target[act.actor_uri]
            if act.inbox_url and act.inbox_url in outbound_by_target:
                inbox_time = outbound_by_target[act.inbox_url]
                if not latest_out or inbox_time > latest_out:
                    latest_out = inbox_time

            latest_in = inbound_by_actor.get(act.actor_uri) if act.actor_uri else None

            if latest_out and (not latest_in or latest_out > latest_in):
                outgoing.append(fed_data)
            else:
                incoming.append(fed_data)

    return {"accepted": accepted, "incoming": incoming, "outgoing": outgoing}


def send_friend_request(
    requester_id: uuid.UUID | str,
    target_identifier: str,
) -> tuple[dict[str, Any] | None, str | None, int]:
    """Initiate a friend request to a local user or federated actor.

    Args:
        requester_id: UUID of requester.
        target_identifier: Username, email, or @user@domain handle.

    Returns:
        (result_data, error_message, http_code)
    """
    clean_id = (target_identifier or "").strip()
    if not clean_id:
        return None, "Target user identifier is required", 400

    try:
        req_uuid = uuid.UUID(str(requester_id)) if not isinstance(requester_id, uuid.UUID) else requester_id
    except ValueError:
        return None, "Invalid requester ID", 400

    requester = db.session.get(User, req_uuid)
    if not requester:
        return None, "Requester not found", 404

    # Check if target is a local user by public_username, email, or UUID (when username is unset)
    parsed_target_uuid = _coerce_uuid(clean_id)
    local_match_clauses = [
        User.public_username == clean_id,
        User.email == clean_id,
    ]
    if parsed_target_uuid is not None:
        local_match_clauses.append(User.id == parsed_target_uuid)

    target_user = db.session.execute(select(User).where(User.is_active.is_(True), or_(*local_match_clauses))).scalars().first()

    if target_user:
        if target_user.id == req_uuid:
            return None, "Cannot friend yourself", 400

        requester_label = requester.public_username or requester.display_name or "A collector"

        # Check existing friendship
        existing = (
            db.session.execute(
                select(UserFriendship).where(
                    or_(
                        and_(UserFriendship.requester_id == req_uuid, UserFriendship.addressee_id == target_user.id),
                        and_(UserFriendship.requester_id == target_user.id, UserFriendship.addressee_id == req_uuid),
                    )
                )
            )
            .scalars()
            .first()
        )
        if existing:
            if existing.status == "accepted":
                return None, "Already friends with this user", 409
            if existing.status == "pending":
                if existing.requester_id == req_uuid:
                    return None, "Friend request already sent", 409
                # If target already sent a request, auto-accept it!
                existing.status = "accepted"
                db.session.flush()
                create_notification(
                    user_id=target_user.id,
                    notification_type="friend_accepted",
                    payload={
                        "friend_id": str(requester.id),
                        "username": requester.public_username,
                        "message": f"{requester_label} accepted your friend request",
                        "target_iri": "/friends?tab=friends",
                    },
                    target_iri="/friends?tab=friends",
                )
                db.session.commit()
                return existing.to_dict(), None, 200

        new_friendship = UserFriendship(
            requester_id=req_uuid,
            addressee_id=target_user.id,
            status="pending",
        )
        db.session.add(new_friendship)
        db.session.flush()

        create_notification(
            user_id=target_user.id,
            notification_type="friend_request",
            payload={
                "friendship_id": str(new_friendship.id),
                "requester_id": str(requester.id),
                "username": requester.public_username,
                "message": f"New friend request from {requester_label}",
                "target_iri": "/friends?tab=requests",
            },
            target_iri="/friends?tab=requests",
        )
        db.session.commit()
        return new_friendship.to_dict(), None, 201

    # Check if handle represents a federated actor (@user@domain)
    if "@" in clean_id:
        handle_parts = clean_id.lstrip("@").rsplit("@", 1)
        if len(handle_parts) == 2:
            target_username, target_domain = handle_parts[0], handle_parts[1]
        else:
            target_username, target_domain = handle_parts[0], None

        if target_domain:
            from app.core.federation_discovery import clean_instance_domain

            target_domain = clean_instance_domain(target_domain)
            inst = db.session.execute(select(FederationInstance).where(FederationInstance.domain == target_domain)).scalars().first()
            if inst and inst.trust_level == TrustLevel.BLOCKED:
                return None, f"Cannot connect with user from blocked instance {target_domain}", 403

        actor = None
        if target_domain:
            esc_username = escape_ilike_term(target_username)
            esc_domain = escape_ilike_term(target_domain)
            actor = (
                db.session.execute(
                    select(FederationActor).where(
                        or_(
                            FederationActor.username == target_username,
                            FederationActor.actor_uri.ilike(f"%/{esc_username}", escape="\\"),
                        ),
                        FederationActor.actor_uri.ilike(f"%{esc_domain}%", escape="\\"),
                    )
                )
                .scalars()
                .first()
            )

        if not actor:
            actor = (
                db.session.execute(
                    select(FederationActor).where(
                        or_(
                            FederationActor.actor_uri == clean_id,
                            FederationActor.username == target_username,
                        )
                    )
                )
                .scalars()
                .first()
            )

        # If not cached locally, try webfinger / remote actor lookup
        if not actor and target_domain:
            try:
                from app.core.federation_discovery import resolve_federation_scheme
                from app.core.federation_handlers import _get_or_create_actor
                from app.utils.http_client import safe_get

                scheme = resolve_federation_scheme(target_domain)
                wf_url = f"{scheme}://{target_domain}/.well-known/webfinger?resource=acct:{target_username}@{target_domain}"
                wf_resp = safe_get(wf_url, headers={"Accept": "application/jrd+json, application/json"}, timeout=5.0)
                if wf_resp.status_code == 200:
                    for link in wf_resp.json().get("links", []):
                        if link.get("rel") == "self":
                            remote_actor_uri = link.get("href")
                            if remote_actor_uri:
                                actor = _get_or_create_actor(remote_actor_uri)
                                break
            except Exception as exc:
                logger.warning("Failed WebFinger lookup for %s: %s", clean_id, exc)

        # Fallback for email-like handles across registered non-blocked peer instances
        if not actor:
            from app.core.federation_handlers import _get_or_create_actor
            from app.utils.http_client import safe_get

            registered_instances = (
                db.session.execute(
                    select(FederationInstance)
                    .where(FederationInstance.trust_level != TrustLevel.BLOCKED)
                    .order_by(FederationInstance.last_seen_at.desc().nullslast())
                    .limit(5)
                )
                .scalars()
                .all()
            )
            for reg_inst in registered_instances:
                if reg_inst.domain == target_domain:
                    continue
                try:
                    from app.core.federation_discovery import resolve_federation_scheme

                    scheme = resolve_federation_scheme(reg_inst.domain)
                    handle_user = clean_id.lstrip("@")
                    if "@" in handle_user:
                        handle_user = handle_user.split("@", 1)[0]
                    wf_url = f"{scheme}://{reg_inst.domain}/.well-known/webfinger?resource=acct:{handle_user}@{reg_inst.domain}"
                    wf_resp = safe_get(wf_url, headers={"Accept": "application/jrd+json, application/json"}, timeout=5.0)
                    if wf_resp.status_code == 200:
                        for link in wf_resp.json().get("links", []):
                            if link.get("rel") == "self":
                                remote_actor_uri = link.get("href")
                                if remote_actor_uri:
                                    actor = _get_or_create_actor(remote_actor_uri)
                                    break
                    if actor:
                        break
                except Exception:
                    pass

        if actor:
            if actor.instance and actor.instance.trust_level == TrustLevel.BLOCKED:
                return None, f"Cannot connect with user from blocked instance {actor.instance.domain}", 403
            existing_fol = (
                db.session.execute(
                    select(FederationFollower).where(
                        FederationFollower.local_user_id == req_uuid,
                        FederationFollower.remote_actor_id == actor.id,
                    )
                )
                .scalars()
                .first()
            )
            if existing_fol:
                if existing_fol.status == FollowStatus.ACCEPTED:
                    return None, "Already friends with this federated user", 409
                if existing_fol.status == FollowStatus.PENDING:
                    return None, "Friend request already sent", 409
                existing_fol.status = FollowStatus.PENDING
                db.session.commit()
                try:
                    from app.core.federation_dispatch import dispatch_follow

                    dispatch_follow(requester, actor)
                except Exception as exc:
                    logger.warning("Failed dispatching follow activity for existing follower: %s", exc)
                res_dict = existing_fol.to_dict()
                res_dict["id"] = f"fed:{existing_fol.id}"
                return res_dict, None, 200

            # Ensure requester has opted-in federated profile so remote instance can verify HTTP signature
            req_consent = db.session.execute(select(FederationConsent).where(FederationConsent.user_id == req_uuid)).scalars().first()
            if not req_consent:
                req_consent = FederationConsent(
                    user_id=req_uuid,
                    federated_profile=True,
                    federated_collection=False,
                )
                db.session.add(req_consent)
            elif not req_consent.federated_profile:
                req_consent.federated_profile = True
                req_consent.updated_at = datetime.now(UTC)

            if not requester.federation_public_key:
                from app.core import federation_keys

                try:
                    base_url = get_federation_base_url()
                    existing_pub = federation_keys.get_actor_public_key(str(requester.id))
                    if existing_pub:
                        public_key_pem = existing_pub
                    else:
                        _, public_key_pem = federation_keys.generate_actor_keypair(str(requester.id))
                    canonical_uri = canonical_actor_iri(requester.id, base_url)
                    requester.federation_public_key = public_key_pem
                    requester.federation_key_id = f"{canonical_uri}#main-key"
                except Exception as exc:
                    logger.warning("Failed auto-generating actor keypair for outbound friend request: %s", exc)

            fol = FederationFollower(
                local_user_id=req_uuid,
                remote_actor_id=actor.id,
                status=FollowStatus.PENDING,
            )
            db.session.add(fol)
            db.session.commit()

            # Dispatch outbound Follow activity via Celery / federation dispatcher
            try:
                from app.core.federation_dispatch import dispatch_follow

                dispatch_follow(requester, actor)
            except Exception as exc:
                logger.warning("Failed dispatching outbound Follow for %s: %s", actor.actor_uri, exc)

            res_dict = fol.to_dict()
            res_dict["id"] = f"fed:{fol.id}"
            return res_dict, None, 201

    return None, f"User '{clean_id}' not found", 404


def respond_friend_request(
    user_id: uuid.UUID | str,
    friendship_id: int | str,
    action: str,
) -> tuple[dict[str, Any] | None, str | None, int]:
    """Accept or reject an incoming friend request.

    Args:
        user_id: UUID of recipient (must match addressee_id).
        friendship_id: Primary key of UserFriendship or prefixed federated ID (e.g. 'fed:123').
        action: 'accept' or 'reject'.

    Returns:
        (result_data, error_message, http_code)
    """
    try:
        u_uuid = uuid.UUID(str(user_id)) if not isinstance(user_id, uuid.UUID) else user_id
    except ValueError:
        return None, "Invalid user ID", 400

    str_fid = str(friendship_id)
    if str_fid.startswith("fed:"):
        try:
            fed_fol_id = int(str_fid.split(":", 1)[1])
        except ValueError:
            return None, "Invalid federated friendship ID", 400

        fol = db.session.get(FederationFollower, fed_fol_id)
        if not fol or fol.local_user_id != u_uuid:
            return None, "Federated friend request not found", 404

        remote_act = db.session.get(FederationActor, fol.remote_actor_id)

        # Disallow caller responding (accept/reject) to an outbound follow request they initiated,
        # unless remote actor subsequently sent an inbound follow to the caller.
        if remote_act:
            outbound_acts = (
                db.session.execute(
                    select(FederationActivity).where(
                        FederationActivity.direction == "outbound",
                        FederationActivity.activity_type == "Follow",
                        or_(
                            FederationActivity.actor_uri.ilike(f"%{u_uuid}%"),
                            FederationActivity.actor_uri == canonical_actor_iri(u_uuid),
                        ),
                    )
                )
                .scalars()
                .all()
            )
            matching_outbound = []
            for o_act in outbound_acts:
                is_outbound_match = False
                if o_act.target_uri and (o_act.target_uri == remote_act.inbox_url or o_act.target_uri == remote_act.actor_uri):
                    is_outbound_match = True
                elif isinstance(o_act.object_json, dict) and o_act.object_json.get("object") == remote_act.actor_uri:
                    is_outbound_match = True
                if is_outbound_match:
                    matching_outbound.append(o_act)

            if matching_outbound:
                latest_outbound_time = max((o.created_at for o in matching_outbound if o.created_at), default=None)
                base_url = get_federation_base_url()
                local_actor_iri = canonical_actor_iri(u_uuid, base_url)
                inbound_candidates = (
                    db.session.execute(
                        select(FederationActivity)
                        .where(
                            FederationActivity.direction == "inbound",
                            FederationActivity.activity_type == "Follow",
                            FederationActivity.actor_uri == remote_act.actor_uri,
                        )
                        .order_by(FederationActivity.created_at.desc())
                    )
                    .scalars()
                    .all()
                )
                latest_inbound = None
                for candidate in inbound_candidates:
                    if candidate.target_uri and (candidate.target_uri == local_actor_iri or str(u_uuid) in candidate.target_uri):
                        latest_inbound = candidate
                        break
                    if isinstance(candidate.object_json, dict):
                        obj = candidate.object_json.get("object")
                        if isinstance(obj, str) and (obj == local_actor_iri or str(u_uuid) in obj):
                            latest_inbound = candidate
                            break

                latest_inbound_time = latest_inbound.created_at if latest_inbound else None
                if latest_outbound_time and (not latest_inbound_time or latest_outbound_time > latest_inbound_time):
                    return None, "Cannot respond to an outgoing request you initiated; use cancel instead", 400

        if action == "accept":
            fol.status = FollowStatus.ACCEPTED
            db.session.commit()

            # Send ActivityPub Accept
            try:
                from app.core.federation_dispatch import dispatch_accept_follow

                user = db.session.get(User, u_uuid)
                if user and remote_act:
                    base_url = get_federation_base_url()
                    local_actor_iri = canonical_actor_iri(user.id, base_url)
                    dummy_follow = {
                        "type": "Follow",
                        "actor": remote_act.actor_uri,
                        "object": local_actor_iri,
                    }
                    dispatch_accept_follow(user, remote_act, dummy_follow)
            except Exception as exc:
                logger.warning("Failed dispatching Accept for federated follow: %s", exc)

            res = fol.to_dict()
            res["id"] = f"fed:{fol.id}"
            return res, None, 200
        elif action == "reject":
            # Send ActivityPub Reject
            try:
                from app.core.federation_dispatch import dispatch_reject_follow

                user = db.session.get(User, u_uuid)
                if user and remote_act:
                    base_url = get_federation_base_url()
                    local_actor_iri = canonical_actor_iri(user.id, base_url)
                    dummy_follow = {
                        "type": "Follow",
                        "actor": remote_act.actor_uri,
                        "object": local_actor_iri,
                    }
                    dispatch_reject_follow(user, remote_act, dummy_follow)
            except Exception as exc:
                logger.warning("Failed dispatching Reject for federated follow: %s", exc)

            db.session.delete(fol)
            db.session.commit()
            return {"id": str_fid, "status": "rejected"}, None, 200
        else:
            return None, "Invalid action. Must be 'accept' or 'reject'", 400

    try:
        numeric_fid = int(str_fid)
    except ValueError:
        return None, "Invalid friendship ID", 400

    friendship = db.session.get(UserFriendship, numeric_fid)
    if not friendship:
        return None, "Friend request not found", 404

    if friendship.addressee_id != u_uuid:
        return None, "Forbidden: you can only respond to incoming requests addressed to you", 403

    if action == "accept":
        friendship.status = "accepted"
        db.session.flush()
        user = db.session.get(User, u_uuid)
        create_notification(
            user_id=friendship.requester_id,
            notification_type="friend_accepted",
            payload={
                "friend_id": str(u_uuid),
                "username": user.public_username if user else "Friend",
                "message": f"{user.public_username if user else 'A user'} accepted your friend request",
                "target_iri": "/friends?tab=friends",
            },
            target_iri="/friends?tab=friends",
        )
        db.session.commit()
        return friendship.to_dict(), None, 200
    elif action == "reject":
        friendship.status = "rejected"
        db.session.delete(friendship)
        db.session.commit()
        return {"id": numeric_fid, "status": "rejected"}, None, 200
    else:
        return None, "Invalid action. Must be 'accept' or 'reject'", 400


def remove_friend(
    user_id: uuid.UUID | str,
    friendship_id: int | str,
) -> tuple[bool, str | None, int]:
    """Remove an existing friendship or cancel a request.

    Args:
        user_id: UUID of caller.
        friendship_id: Primary key of UserFriendship or prefixed federated ID (e.g. 'fed:123').

    Returns:
        (success, error_message, http_code)
    """
    try:
        u_uuid = uuid.UUID(str(user_id)) if not isinstance(user_id, uuid.UUID) else user_id
    except ValueError:
        return False, "Invalid user ID", 400

    str_fid = str(friendship_id)
    if str_fid.startswith("fed:"):
        try:
            fed_fol_id = int(str_fid.split(":", 1)[1])
        except ValueError:
            return False, "Invalid federated friendship ID", 400

        fol = db.session.get(FederationFollower, fed_fol_id)
        if not fol or fol.local_user_id != u_uuid:
            return False, "Federated friendship not found", 404

        remote_act = db.session.get(FederationActor, fol.remote_actor_id)
        user = db.session.get(User, u_uuid)
        db.session.delete(fol)
        db.session.commit()

        if user and remote_act and remote_act.inbox_url:
            try:
                from app.core.federation_dispatch import dispatch_undo_follow

                dispatch_undo_follow(user, remote_act)
            except Exception as exc:
                logger.warning("Failed dispatching Undo for federated follow removal: %s", exc)

        return True, None, 200

    try:
        numeric_fid = int(str_fid)
    except ValueError:
        return False, "Invalid friendship ID", 400

    friendship = db.session.get(UserFriendship, numeric_fid)
    if not friendship:
        return False, "Friendship not found", 404

    if friendship.requester_id != u_uuid and friendship.addressee_id != u_uuid:
        return False, "Forbidden", 403

    db.session.delete(friendship)
    db.session.commit()
    return True, None, 200


def _serialize_discoverable_user(
    user: User,
    *,
    visible_item_count: int,
    relationship_status: str,
    friendship_id: int | None,
) -> dict[str, Any]:
    """Serialize a discoverable collector without ever exposing User.email."""
    username = user.public_username
    return {
        "user_id": str(user.id),
        "username": username,
        "display_name": user.display_name or username,
        "avatar_url": user.avatar_url,
        "bio": user.bio,
        "visibility": user.visibility,
        "visible_item_count": int(visible_item_count),
        "relationship_status": relationship_status,
        "friendship_id": friendship_id,
        "collection_url": f"/u/{username}" if username else None,
        "is_federated": False,
    }


def _lookup_remote_handle_preview(
    caller_uuid: uuid.UUID,
    target_username: str,
    target_domain: str,
) -> dict[str, Any] | None:
    """Resolve a federated @user@domain handle via cache or SSRF-safe WebFinger."""
    from app.core.federation_client import FederationClient
    from app.core.federation_discovery import clean_instance_domain, resolve_federation_scheme
    from app.utils.http_client import SSRFError, safe_get

    normalized_domain = clean_instance_domain(target_domain)
    if not normalized_domain or not target_username:
        return None

    inst = db.session.execute(select(FederationInstance).where(FederationInstance.domain == normalized_domain)).scalars().first()
    if inst and inst.trust_level == TrustLevel.BLOCKED:
        raise BlockedInstanceError(normalized_domain)

    esc_username = escape_ilike_term(target_username)
    esc_domain = escape_ilike_term(normalized_domain)
    actor = (
        db.session.execute(
            select(FederationActor).where(
                or_(
                    FederationActor.username == target_username,
                    FederationActor.actor_uri.ilike(f"%/{esc_username}", escape="\\"),
                ),
                FederationActor.actor_uri.ilike(f"%{esc_domain}%", escape="\\"),
            )
        )
        .scalars()
        .first()
    )
    if actor and actor.instance and actor.instance.trust_level == TrustLevel.BLOCKED:
        raise BlockedInstanceError(normalized_domain)

    actor_doc: dict[str, Any] | None = None
    actor_uri: str | None = actor.actor_uri if actor else None

    if not actor:
        scheme = resolve_federation_scheme(normalized_domain)
        wf_url = f"{scheme}://{normalized_domain}/.well-known/webfinger?resource=acct:{target_username}@{normalized_domain}"
        try:
            wf_resp = safe_get(wf_url, headers={"Accept": "application/jrd+json, application/json"}, timeout=5.0)
            if wf_resp.status_code != 200:
                return None
            wf_data = wf_resp.json()
            for link in wf_data.get("links", []):
                if link.get("rel") == "self" and "activity" in str(link.get("type", "")):
                    actor_uri = link.get("href")
                    break
            if not actor_uri:
                for link in wf_data.get("links", []):
                    if link.get("rel") == "self":
                        actor_uri = link.get("href")
                        break
            if not actor_uri:
                return None

            actor_doc = FederationClient().fetch_actor(actor_uri)
            if not actor_doc:
                return None
            actor = db.session.execute(select(FederationActor).where(FederationActor.actor_uri == actor_uri)).scalars().first()
        except SSRFError as exc:
            logger.warning("SSRF blocked during remote friend preview lookup for %s@%s: %s", target_username, normalized_domain, exc)
            return None
        except Exception as exc:
            logger.warning("Remote WebFinger lookup failed for %s@%s: %s", target_username, normalized_domain, exc)
            return None

    rel_status = "none"
    friendship_id: str | None = None
    if actor:
        fol = (
            db.session.execute(
                select(FederationFollower).where(
                    FederationFollower.local_user_id == caller_uuid,
                    FederationFollower.remote_actor_id == actor.id,
                )
            )
            .scalars()
            .first()
        )
        if fol:
            friendship_id = f"fed:{fol.id}"
            if fol.status == FollowStatus.ACCEPTED:
                rel_status = "accepted"
            elif fol.status == FollowStatus.PENDING:
                caller_actor_iri = canonical_actor_iri(caller_uuid, get_federation_base_url())
                outbound_match = (
                    db.session.execute(
                        select(FederationActivity.id).where(
                            FederationActivity.direction == "outbound",
                            FederationActivity.activity_type == "Follow",
                            FederationActivity.actor_uri == caller_actor_iri,
                            or_(
                                FederationActivity.target_uri == actor.actor_uri,
                                FederationActivity.target_uri == actor.inbox_url,
                            ),
                        )
                    ).scalar()
                    is not None
                )
                rel_status = "outgoing_pending" if outbound_match else "incoming_pending"

    display_name = (
        (actor.display_name if actor else None)
        or (actor_doc.get("name") if isinstance(actor_doc, dict) else None)
        or (actor_doc.get("preferredUsername") if isinstance(actor_doc, dict) else None)
        or target_username
    )
    bio = (actor.summary if actor else None) or (actor_doc.get("summary") if isinstance(actor_doc, dict) else None)
    icon = actor_doc.get("icon") if isinstance(actor_doc, dict) else None
    avatar_url = icon.get("url") if isinstance(icon, dict) else (icon if isinstance(icon, str) else None)

    return {
        "user_id": str(actor.id) if actor else actor_uri,
        "username": (actor.username if actor and actor.username else target_username),
        "handle": f"@{target_username}@{normalized_domain}",
        "domain": normalized_domain,
        "display_name": display_name,
        "avatar_url": avatar_url,
        "bio": bio,
        "actor_uri": actor_uri,
        "is_federated": True,
        "relationship_status": rel_status,
        "friendship_id": friendship_id,
        "visible_item_count": None,
        "collection_url": f"/friends?remote={actor.id}" if actor else None,
    }


def search_discoverable_users(
    viewer_id: uuid.UUID | str,
    q: str,
    limit: int = 20,
    offset: int = 0,
) -> dict[str, Any]:
    """Search discoverable local collectors and optional federated @user@domain handles.

    Excludes ``private`` users, the caller themselves, and never queries or exposes email addresses.
    Uses SQL ``LIMIT``/``OFFSET`` and a single ``GROUP BY`` query for visible item counts.
    """
    viewer_uuid = _coerce_uuid(viewer_id)
    if viewer_uuid is None:
        return {"items": [], "local": [], "remote": [], "total": 0, "limit": limit, "offset": offset}

    clean_q = (q or "").strip()
    if len(clean_q) < 2:
        return {"items": [], "local": [], "remote": [], "total": 0, "limit": limit, "offset": offset}

    capped_limit = min(max(int(limit), 1), 25)
    safe_offset = max(int(offset), 0)

    remote_results: list[dict[str, Any]] = []
    local_term = clean_q
    if "@" in clean_q:
        stripped = clean_q.lstrip("@")
        if "@" in stripped:
            target_user, target_domain = stripped.rsplit("@", 1)
            preview = _lookup_remote_handle_preview(viewer_uuid, target_user.strip(), target_domain.strip())
            if preview:
                remote_results.append(preview)
            return {
                "items": remote_results,
                "local": [],
                "remote": remote_results,
                "total": len(remote_results),
                "limit": capped_limit,
                "offset": safe_offset,
            }
        local_term = stripped

    if len(local_term) < 2:
        return {"items": [], "local": [], "remote": [], "total": 0, "limit": capped_limit, "offset": safe_offset}

    escaped = escape_ilike_term(local_term)
    pattern = f"%{escaped}%"

    base_stmt = select(User).where(
        User.id != viewer_uuid,
        User.is_active.is_(True),
        User.visibility.in_(["public", "friends_only"]),
        or_(
            User.public_username.ilike(pattern, escape="\\"),
            User.display_name.ilike(pattern, escape="\\"),
        ),
    )
    total = int(db.session.execute(select(func.count()).select_from(base_stmt.subquery())).scalar() or 0)  # pylint: disable=not-callable
    users = (
        db.session.execute(
            base_stmt.order_by(func.lower(func.coalesce(User.public_username, User.display_name)).asc())
            .limit(capped_limit)
            .offset(safe_offset)
        )
        .scalars()
        .all()
    )

    owner_uuids = [u.id for u in users]
    rel_map = _load_friendship_map(viewer_uuid, owner_uuids)
    accepted_friend_uuids = {uid for uid, (rel, _) in rel_map.items() if rel == "accepted"}
    visible_counts = _compute_visible_item_counts(owner_uuids, accepted_friend_uuids)

    local_results = []
    for u in users:
        rel_status, fid = rel_map.get(u.id, ("none", None))
        local_results.append(
            _serialize_discoverable_user(
                u,
                visible_item_count=visible_counts.get(u.id, 0),
                relationship_status=rel_status,
                friendship_id=fid,
            )
        )

    return {
        "items": local_results,
        "local": local_results,
        "remote": remote_results,
        "total": total,
        "limit": capped_limit,
        "offset": safe_offset,
    }


def list_public_collectors(
    viewer_id: uuid.UUID | str | None = None,
    q: str | None = None,
    limit: int = 20,
    offset: int = 0,
) -> dict[str, Any]:
    """List SQL-paginated discoverable collectors (public, plus accepted friends_only if signed in)."""
    capped_limit = min(max(int(limit), 1), 50)
    safe_offset = max(int(offset), 0)
    viewer_uuid = _coerce_uuid(viewer_id)
    accepted_friend_uuids = get_friend_user_ids(viewer_uuid) if viewer_uuid else set()

    if accepted_friend_uuids:
        vis_clause = or_(
            User.visibility == "public",
            and_(User.visibility == "friends_only", User.id.in_(list(accepted_friend_uuids))),
        )
    else:
        vis_clause = User.visibility == "public"

    clauses = [
        User.is_active.is_(True),
        User.public_username.isnot(None),
        User.public_username != "",
        vis_clause,
    ]
    clean_q = (q or "").strip()
    if clean_q:
        escaped = escape_ilike_term(clean_q)
        pattern = f"%{escaped}%"
        clauses.append(
            or_(
                User.public_username.ilike(pattern, escape="\\"),
                User.display_name.ilike(pattern, escape="\\"),
            )
        )

    base_stmt = select(User).where(*clauses)
    total = int(db.session.execute(select(func.count()).select_from(base_stmt.subquery())).scalar() or 0)  # pylint: disable=not-callable
    users = (
        db.session.execute(base_stmt.order_by(func.lower(User.public_username).asc()).limit(capped_limit).offset(safe_offset))
        .scalars()
        .all()
    )

    owner_uuids = [u.id for u in users]
    rel_map = _load_friendship_map(viewer_uuid, owner_uuids)
    visible_counts = _compute_visible_item_counts(owner_uuids, accepted_friend_uuids)

    items = []
    for u in users:
        if viewer_uuid and u.id == viewer_uuid:
            rel_status, fid = ("self", None)
        else:
            rel_status, fid = rel_map.get(u.id, ("none", None))
        items.append(
            _serialize_discoverable_user(
                u,
                visible_item_count=visible_counts.get(u.id, 0),
                relationship_status=rel_status,
                friendship_id=fid,
            )
        )

    return {"items": items, "total": total, "limit": capped_limit, "offset": safe_offset}


def get_remote_friend_items(
    viewer_id: uuid.UUID | str,
    actor_id: int,
    *,
    limit: int = 20,
    offset: int = 0,
    force_refresh: bool = False,
) -> tuple[dict[str, Any] | None, str | None, int]:
    """Fetch bounded public outbox items for an accepted federated friend."""
    from app.core.federation_client import FederationClient
    from app.utils.http_client import SSRFError

    viewer_uuid = _coerce_uuid(viewer_id)
    if viewer_uuid is None:
        return None, "Unauthorized", 401

    stmt = (
        select(FederationFollower, FederationActor)
        .join(FederationActor, FederationFollower.remote_actor_id == FederationActor.id)
        .where(
            FederationFollower.local_user_id == viewer_uuid,
            FederationFollower.remote_actor_id == actor_id,
            FederationFollower.status == FollowStatus.ACCEPTED,
        )
    )
    row = db.session.execute(stmt).first()
    if not row:
        return None, "Accepted federated friend not found", 404

    _, actor = row
    if actor.instance and actor.instance.trust_level == TrustLevel.BLOCKED:
        return None, f"Peer instance {actor.instance.domain} is blocked", 403

    capped_limit = min(max(int(limit), 1), 50)
    safe_offset = max(int(offset), 0)

    try:
        collections = FederationClient().fetch_actor_collections(actor.actor_uri, force_refresh=force_refresh)
    except SSRFError:
        return None, "Blocked by SSRF policy", 403
    except Exception as exc:
        logger.warning("Failed fetching remote friend collections for %s: %s", actor.actor_uri, exc)
        return None, "Failed to fetch remote friend collections", 502

    raw_items = []
    if isinstance(collections, dict):
        candidate = collections.get("orderedItems") or collections.get("items") or []
        if isinstance(candidate, list):
            raw_items = [it for it in candidate if isinstance(it, dict)]

    total = len(raw_items)
    sliced = raw_items[safe_offset : safe_offset + capped_limit]
    domain = actor.instance.domain if actor.instance else None
    handle = f"@{actor.username}@{domain}" if (actor.username and domain) else (actor.username or actor.actor_uri)

    return (
        {
            "actor": {
                "actor_id": actor.id,
                "actor_uri": actor.actor_uri,
                "username": actor.username,
                "display_name": actor.display_name or actor.username,
                "domain": domain,
                "handle": handle,
            },
            "items": sliced,
            "total": total,
            "limit": capped_limit,
            "offset": safe_offset,
        },
        None,
        200,
    )
