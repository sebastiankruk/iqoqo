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
"""Household / Family shared collection API routes (C190)."""

from __future__ import annotations

from flask import Response, g, jsonify, request
from pydantic import ValidationError

from app.api.core import api_bp, invalid_json_payload_response
from app.api.decorators import optional_auth, require_auth
from app.api.federation_guard import reject_if_federation_head_item_write
from app.api.schemas import (
    HouseholdCreateSchema,
    HouseholdInviteAcceptSchema,
    HouseholdInviteCreateSchema,
    HouseholdMembershipUpdateSchema,
    HouseholdUpdateSchema,
)
from app.core.data_manager import invalidate_facets_cache
from app.core.household_service import (
    accept_household_invite,
    create_household,
    create_household_invite,
    delete_household,
    get_household_member_ids,
    invalidate_household_facets_cache,
    is_household_member,
    list_user_households,
    preview_household_invite,
    remove_household_member,
    revoke_household_invite,
    serialize_household,
    update_household,
    update_membership_preferences,
)
from app.core.limiter import limiter
from app.db import db
from app.db.auth import Household


@api_bp.route("/households", methods=["GET"])
@limiter.limit("60 per minute", override_defaults=True)
@require_auth
def list_households() -> tuple[Response, int]:
    """List households to which the authenticated caller belongs."""
    user_id = getattr(g, "user_id", None)
    if not user_id:
        return jsonify({"error": "Unauthorized", "code": 401}), 401
    households = list_user_households(user_id)
    return jsonify({"success": True, "data": households, "error": None}), 200


@api_bp.route("/households", methods=["POST"])
@limiter.limit("20 per minute", override_defaults=True)
@require_auth
def create_household_route() -> tuple[Response, int]:
    """Create a new Household and enroll the caller as its owner."""
    guard_err = reject_if_federation_head_item_write()
    if guard_err:
        return guard_err

    user_id = getattr(g, "user_id", None)
    if not user_id:
        return jsonify({"error": "Unauthorized", "code": 401}), 401

    raw = request.get_json(silent=True)
    if not isinstance(raw, dict):
        return invalid_json_payload_response()
    try:
        payload = HouseholdCreateSchema(**raw)
    except ValidationError as exc:
        return jsonify({"error": f"Invalid payload: {exc}", "code": 400}), 400

    household_data = create_household(
        user_id,
        payload.name,
        description=payload.description,
        auto_share_items=payload.auto_share_items,
        backfill_existing_items=payload.backfill_existing_items,
    )
    invalidate_facets_cache(user_id)
    return jsonify({"success": True, "data": household_data, "error": None}), 201


@api_bp.route("/households/<int:household_id>", methods=["GET"])
@limiter.limit("60 per minute", override_defaults=True)
@require_auth
def get_household_detail(household_id: int) -> tuple[Response, int]:
    """Fetch a single Household's roster and settings (members only)."""
    user_id = getattr(g, "user_id", None)
    if not user_id:
        return jsonify({"error": "Unauthorized", "code": 401}), 401

    household = db.session.get(Household, household_id)
    if not household:
        return jsonify({"error": "Household not found", "code": 404}), 404
    if not is_household_member(household_id, user_id):
        return jsonify({"error": "Forbidden: you are not a member of this household", "code": 403}), 403

    return jsonify({"success": True, "data": serialize_household(household, viewer_id=user_id), "error": None}), 200


@api_bp.route("/households/<int:household_id>", methods=["PATCH"])
@limiter.limit("30 per minute", override_defaults=True)
@require_auth
def update_household_route(household_id: int) -> tuple[Response, int]:
    """Update Household metadata (household owners only)."""
    guard_err = reject_if_federation_head_item_write()
    if guard_err:
        return guard_err

    user_id = getattr(g, "user_id", None)
    if not user_id:
        return jsonify({"error": "Unauthorized", "code": 401}), 401

    raw = request.get_json(silent=True)
    if not isinstance(raw, dict):
        return invalid_json_payload_response()
    try:
        payload = HouseholdUpdateSchema(**raw)
    except ValidationError as exc:
        return jsonify({"error": f"Invalid payload: {exc}", "code": 400}), 400

    data, err, status = update_household(
        household_id,
        user_id,
        name=payload.name,
        description=payload.description,
        description_set="description" in payload.model_fields_set,
    )
    if err:
        return jsonify({"error": err, "code": status}), status
    return jsonify({"success": True, "data": data, "error": None}), status


@api_bp.route("/households/<int:household_id>", methods=["DELETE"])
@limiter.limit("10 per minute", override_defaults=True)
@require_auth
def delete_household_route(household_id: int) -> tuple[Response, int]:
    """Dissolve a Household and unlink items while keeping Item ownership intact."""
    guard_err = reject_if_federation_head_item_write()
    if guard_err:
        return guard_err

    user_id = getattr(g, "user_id", None)
    if not user_id:
        return jsonify({"error": "Unauthorized", "code": 401}), 401

    pre_member_ids = get_household_member_ids(household_id)
    ok, err, status = delete_household(household_id, user_id)
    if not ok:
        return jsonify({"error": err, "code": status}), status
    invalidate_household_facets_cache(None, extra_user_ids=[user_id, *pre_member_ids])
    return jsonify({"success": True, "data": {"deleted": True, "household_id": household_id}, "error": None}), 200


@api_bp.route("/households/<int:household_id>/membership", methods=["PATCH"])
@limiter.limit("30 per minute", override_defaults=True)
@require_auth
def update_household_membership_route(household_id: int) -> tuple[Response, int]:
    """Toggle caller's ``auto_share_items`` and run optional bulk link/unlink backfill."""
    guard_err = reject_if_federation_head_item_write()
    if guard_err:
        return guard_err

    user_id = getattr(g, "user_id", None)
    if not user_id:
        return jsonify({"error": "Unauthorized", "code": 401}), 401

    raw = request.get_json(silent=True)
    if not isinstance(raw, dict):
        return invalid_json_payload_response()
    try:
        payload = HouseholdMembershipUpdateSchema(**raw)
    except ValidationError as exc:
        return jsonify({"error": f"Invalid payload: {exc}", "code": 400}), 400

    data, err, status = update_membership_preferences(
        household_id,
        user_id,
        auto_share_items=payload.auto_share_items,
        backfill_existing_items=payload.backfill_existing_items,
        unshare_existing_items=payload.unshare_existing_items,
    )
    if err:
        return jsonify({"error": err, "code": status}), status
    invalidate_household_facets_cache(household_id, extra_user_ids=[user_id])
    return jsonify({"success": True, "data": data, "error": None}), status


@api_bp.route("/households/<int:household_id>/members/<string:member_user_id>", methods=["DELETE"])
@limiter.limit("20 per minute", override_defaults=True)
@require_auth
def remove_household_member_route(household_id: int, member_user_id: str) -> tuple[Response, int]:
    """Remove a household member (self-leave or owner removal) and unlink their items."""
    guard_err = reject_if_federation_head_item_write()
    if guard_err:
        return guard_err

    user_id = getattr(g, "user_id", None)
    if not user_id:
        return jsonify({"error": "Unauthorized", "code": 401}), 401

    pre_member_ids = get_household_member_ids(household_id)
    data, err, status = remove_household_member(household_id, member_user_id, user_id)
    if err:
        return jsonify({"error": err, "code": status}), status
    invalidate_household_facets_cache(household_id, extra_user_ids=[user_id, member_user_id, *pre_member_ids])
    return jsonify({"success": True, "data": data, "error": None}), status


@api_bp.route("/households/<int:household_id>/invites", methods=["POST"])
@limiter.limit("20 per minute", override_defaults=True)
@require_auth
def create_household_invite_route(household_id: int) -> tuple[Response, int]:
    """Create a hashed HouseholdInvite link (raw URL returned once on creation)."""
    guard_err = reject_if_federation_head_item_write()
    if guard_err:
        return guard_err

    user_id = getattr(g, "user_id", None)
    if not user_id:
        return jsonify({"error": "Unauthorized", "code": 401}), 401

    raw = request.get_json(silent=True) or {}
    if not isinstance(raw, dict):
        return invalid_json_payload_response()
    try:
        payload = HouseholdInviteCreateSchema(**raw)
    except ValidationError as exc:
        return jsonify({"error": f"Invalid payload: {exc}", "code": 400}), 400

    data, err, status = create_household_invite(
        household_id,
        user_id,
        role=payload.role,
        max_uses=payload.max_uses,
        expires_in_hours=payload.expires_in_hours,
    )
    if err:
        return jsonify({"error": err, "code": status}), status
    return jsonify({"success": True, "data": data, "error": None}), status


@api_bp.route("/households/<int:household_id>/invites/<int:invite_id>", methods=["DELETE"])
@limiter.limit("30 per minute", override_defaults=True)
@require_auth
def revoke_household_invite_route(household_id: int, invite_id: int) -> tuple[Response, int]:
    """Revoke an active invite link."""
    guard_err = reject_if_federation_head_item_write()
    if guard_err:
        return guard_err

    user_id = getattr(g, "user_id", None)
    if not user_id:
        return jsonify({"error": "Unauthorized", "code": 401}), 401

    data, err, status = revoke_household_invite(household_id, invite_id, user_id)
    if err:
        return jsonify({"error": err, "code": status}), status
    return jsonify({"success": True, "data": data, "error": None}), status


@api_bp.route("/households/invites/<string:token>", methods=["GET"])
@limiter.limit("60 per minute", override_defaults=True)
@optional_auth
def preview_household_invite_route(token: str) -> tuple[Response, int]:
    """Strictly non-mutating preview for `/household/join/[token]` (mail-scanner safe)."""
    user_id = getattr(g, "user_id", None)
    data, err, status = preview_household_invite(token, viewer_id=user_id)
    if err:
        return jsonify({"error": err, "code": status}), status
    return jsonify({"success": True, "data": data, "error": None}), status


@api_bp.route("/households/invites/<string:token>/accept", methods=["POST"])
@limiter.limit("20 per minute", override_defaults=True)
@require_auth
def accept_household_invite_route(token: str) -> tuple[Response, int]:
    """Explicitly accept a household invite token (POST only)."""
    guard_err = reject_if_federation_head_item_write()
    if guard_err:
        return guard_err

    user_id = getattr(g, "user_id", None)
    if not user_id:
        return jsonify({"error": "Unauthorized", "code": 401}), 401

    raw = request.get_json(silent=True) or {}
    if not isinstance(raw, dict):
        return invalid_json_payload_response()
    try:
        payload = HouseholdInviteAcceptSchema(**raw)
    except ValidationError as exc:
        return jsonify({"error": f"Invalid payload: {exc}", "code": 400}), 400

    data, err, status = accept_household_invite(
        token,
        user_id,
        auto_share_items=payload.auto_share_items,
        backfill_existing_items=payload.backfill_existing_items,
    )
    if err:
        return jsonify({"error": err, "code": status}), status
    accepted_hid = (data or {}).get("household", {}).get("id") if isinstance(data, dict) else None
    invalidate_household_facets_cache(accepted_hid, extra_user_ids=[user_id])
    return jsonify({"success": True, "data": data, "error": None}), status
