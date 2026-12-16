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
# pylint: disable=inconsistent-return-statements
"""Administrative endpoints: users, roles, FRBR maintenance, settings.

All routes require the admin permission. Destructive FRBR operations (merge,
split, reassign) live here rather than in the public blueprint because each one
rewrites references across entity types."""

import logging
import os
import uuid
from datetime import date
from functools import wraps
from typing import Any

from flask import Blueprint, Response, current_app, g, jsonify, request
from kombu.exceptions import KombuError
from pydantic import ValidationError
from redis.exceptions import RedisError
from sqlalchemy import func, or_, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import selectinload

from app.api.core import api_bp
from app.api.decorators import admin_or_custodian_required, admin_required, require_auth, require_permission
from app.api.federation_guard import FEDERATION_HEAD_READONLY_MESSAGE, reject_if_federation_head_item_write
from app.api.filters import escape_ilike_term
from app.api.schemas import (
    FrbrMergeSchema,
    FrbrReassignSchema,
    FrbrSplitSchema,
    WorkLinkAcceptRequest,
    WorkLinkCreateRequest,
    WorkLinkScanRequest,
)
from app.core import duplicate_service, frbr_service, work_linking_service
from app.core.celery_app import celery
from app.core.config_service import is_federation_head_mode
from app.core.item_access import public_item_filter
from app.core.limiter import limiter
from app.core.permissions import PROTECTED_ROLE_NAMES, PermissionName
from app.core.search_service import build_ilike_search_clause
from app.core.tasks import batch_link_catalog_lod_task
from app.db.auth import User as AuthUser
from app.db.contributions import ExpressionContribution, ManifestationContribution, WorkContribution
from app.db.core import (
    DuplicateCandidate,
    EntityAuditLog,
    Expression,
    Item,
    Manifestation,
    SemanticLink,
    Work,
)
from app.db.models import InstanceSettings, Permission, Role, User, db, user_roles
from app.services.item_reassignment import (
    ReassignmentConflictError,
    ReassignmentValidationError,
    execute_reassignment,
    preview_reassignment,
)
from app.utils.json_utils import parse_meta, sanitize_meta

logger = logging.getLogger(__name__)

admin_bp = Blueprint("admin", __name__, url_prefix="/v1/admin")


def _get_current_user() -> User | None:
    """Get the current user from request context."""
    return db.session.get(User, getattr(g, "user_id", None))


def _has_permission(user: User | None, permission: PermissionName | str) -> bool:
    """Check if user has a specific permission through their roles."""
    if not user:
        return False
    perm_val = permission.value if hasattr(permission, "value") else permission
    for role in getattr(user, "roles", []):
        for perm in getattr(role, "permissions", []):
            if perm.name == perm_val:
                return True
    return False


def _format_user(u: User) -> dict:
    """Helper to serialize user for admin views."""
    return {
        "id": str(u.id),
        "email": u.email,
        "display_name": u.display_name,
        "is_active": u.is_active,
        "roles": [r.name for r in u.roles],  # type: ignore[attr-defined]
    }


@admin_bp.route("/users", methods=["GET"])
@require_auth
@admin_required
def get_users():
    """Get all users with optional filtering and pagination."""
    user = _get_current_user()

    if not _has_permission(user, PermissionName.READ_USERS):
        return jsonify({"success": False, "error": "Permission denied: read:users required"}), 403

    search = request.args.get("search", "").strip()
    status = request.args.get("status", "").strip()
    page = request.args.get("page", 1, type=int)
    # QA FIX: Clamp limit to prevent DB/Memory DoS attacks
    limit = min(request.args.get("limit", 50, type=int), 100)

    stmt = db.select(User).options(selectinload(User.roles))

    if search:
        stmt = stmt.filter(db.or_(User.email.ilike(f"%{search}%"), User.display_name.ilike(f"%{search}%")))

    if status == "active":
        stmt = stmt.filter(User.is_active.is_(True))
    elif status == "inactive":
        stmt = stmt.filter(User.is_active.is_(False))

    stmt = stmt.order_by(User.created_at.desc())

    paginated = db.paginate(stmt, page=page, per_page=limit, error_out=False)

    return jsonify(
        {
            "success": True,
            "data": [_format_user(u) for u in paginated.items],
            "meta": {"total": paginated.total, "page": paginated.page, "pages": paginated.pages, "limit": limit},
        }
    )


@admin_bp.route("/users/<uuid:user_id>", methods=["PUT"])
@require_auth
@admin_required
def update_user(user_id):
    """Update user's active status and RBAC roles."""
    user = _get_current_user()

    if not _has_permission(user, PermissionName.WRITE_USERS):
        return jsonify({"success": False, "error": "Permission denied: write:users required"}), 403

    user_obj = db.get_or_404(User, user_id)
    data = request.json or {}

    if "is_active" in data:
        user_obj.is_active = bool(data["is_active"])

    if "roles" in data and isinstance(data["roles"], list):
        new_roles = db.session.execute(db.select(Role).filter(Role.name.in_(data["roles"]))).scalars().all()
        user_obj.roles = list(new_roles)

    db.session.commit()
    return jsonify({"success": True, "data": _format_user(user_obj)})


@admin_bp.route("/roles", methods=["GET", "POST"])
@require_auth
@admin_required
def get_roles():
    """Get all available roles for RBAC assignment, or create a new role."""
    user = _get_current_user()

    if request.method == "POST":
        if not _has_permission(user, PermissionName.WRITE_ROLES):
            return jsonify({"success": False, "error": f"Permission denied: {PermissionName.WRITE_ROLES} required"}), 403

        data = request.json or {}
        name = data.get("name", "").strip()
        err = None
        if not name:
            err = "Role name is required"
        elif len(name) > 50:
            err = "Role name too long"
        elif db.session.execute(db.select(Role).filter_by(name=name)).scalar_one_or_none():
            err = "Role already exists"

        if err:
            return jsonify({"success": False, "error": err}), 400

        role = Role(name=name)
        db.session.add(role)
        db.session.commit()
        return jsonify({"success": True, "data": {"id": role.id, "name": role.name, "is_protected": False}})

    if not _has_permission(user, PermissionName.READ_ROLES):
        return jsonify({"success": False, "error": f"Permission denied: {PermissionName.READ_ROLES} required"}), 403

    roles = db.session.execute(db.select(Role).options(selectinload(Role.permissions))).scalars().all()
    return jsonify(
        {
            "success": True,
            "data": [
                {
                    "id": r.id,
                    "name": r.name,
                    "is_protected": r.name.lower() in PROTECTED_ROLE_NAMES,
                    "member_count": db.session.execute(db.select(db.func.count()).select_from(user_roles).filter_by(role_id=r.id)).scalar()
                    or 0,  # pylint: disable=not-callable
                    "permission_count": len(r.permissions),
                }
                for r in roles
            ],
        }
    )


@admin_bp.route("/roles/<int:role_id>", methods=["DELETE"])
@require_auth
@admin_required
def delete_role(role_id):
    """Delete a role (only non-protected roles can be deleted)."""
    user = _get_current_user()

    if not _has_permission(user, PermissionName.WRITE_ROLES):
        return jsonify({"success": False, "error": "Permission denied: write:roles required"}), 403

    role = db.get_or_404(Role, role_id)
    if role.name.lower() in PROTECTED_ROLE_NAMES:
        return jsonify({"success": False, "error": "Cannot delete protected role"}), 400
    db.session.delete(role)
    db.session.commit()
    return jsonify({"success": True, "data": None})


@admin_bp.route("/permissions", methods=["GET"])
@require_auth
@admin_required
def get_permissions():
    """Get all available permissions that can be assigned to roles."""
    user = _get_current_user()

    if not _has_permission(user, PermissionName.READ_ROLES):
        return jsonify({"success": False, "error": f"Permission denied: {PermissionName.READ_ROLES} required"}), 403

    permissions = db.session.execute(db.select(Permission)).scalars().all()
    return jsonify(
        {
            "success": True,
            "data": [{"id": p.id, "name": p.name, "description": p.description} for p in permissions],
        }
    )


@admin_bp.route("/roles/<int:role_id>/permissions", methods=["GET", "PUT"])
@require_auth
@admin_required
def manage_role_permissions(role_id):
    """Get or update permissions for a specific role."""
    user = _get_current_user()
    if request.method == "GET":
        if not _has_permission(user, PermissionName.READ_ROLES):
            return jsonify({"success": False, "error": f"Permission denied: {PermissionName.READ_ROLES} required"}), 403
    elif request.method == "PUT":
        if not _has_permission(user, PermissionName.WRITE_ROLES):
            return jsonify({"success": False, "error": f"Permission denied: {PermissionName.WRITE_ROLES} required"}), 403

    role = db.get_or_404(Role, role_id)

    if request.method == "GET":
        role_permission_ids = {p.id for p in role.permissions}
        return jsonify(
            {
                "success": True,
                "data": {
                    "role_id": role.id,
                    "role_name": role.name,
                    "permission_ids": list(role_permission_ids),
                },
            }
        )

    # QA FIX: Prevent malicious or accidental stripping of admin role permissions
    if role.name.lower() == "admin":
        return jsonify({"success": False, "error": "Cannot modify permissions of the admin role"}), 400

    data = request.json or {}
    permission_ids = data.get("permission_ids", [])
    permissions = (
        db.session.execute(db.select(Permission).filter(Permission.id.in_(permission_ids))).scalars().all() if permission_ids else []
    )
    role.permissions = permissions
    db.session.commit()

    return jsonify(
        {
            "success": True,
            "data": {
                "role_id": role.id,
                "role_name": role.name,
                "permission_ids": [p.id for p in role.permissions],
            },
        }
    )


API_KEYS = {
    "GOOGLE_BOOKS_API_KEY",
    "DISCOGS_USER_TOKEN",
    "DISCOGS_CONSUMER_KEY",
    "DISCOGS_CONSUMER_SECRET",
    "TMDB_API_KEY",
    "TMDB_API_READ_ACCESS_TOKEN",
    "BGG_API_TOKEN",
    "IGDB_CLIENT_ID",
    "IGDB_CLIENT_SECRET",
    "TWITCH_CLIENT_ID",
    "TWITCH_CLIENT_SECRET",
    "LOCAL_SD_URL",
    "OPENAI_API_KEY",
    "GEMINI_API_KEY",
    "UPC_ITEM_DB_KEY",
    "UPC_DATABASE_ORG_KEY",
    "ALLEGRO_CLIENT_ID",
    "ALLEGRO_CLIENT_SECRET",
    "ALLEGRO_TOKEN_DATA",
    "GOOGLE_CLIENT_ID",
    "GOOGLE_CLIENT_SECRET",
    "GEONAMES_USERNAME",
    "REBRICKABLE_API_KEY",
    "ALLOW_LLM",
    "OLLAMA_URL",
    "OLLAMA_VISION_MODEL",
    "OLLAMA_DEDUPE_MODEL",
}

_UNMASKED_API_KEYS = {
    "LOCAL_SD_URL",
    "GEONAMES_USERNAME",
    "ALLOW_LLM",
    "OLLAMA_URL",
    "OLLAMA_VISION_MODEL",
    "OLLAMA_DEDUPE_MODEL",
}

FEDERATION_KEYS = {
    "FEDERATION_ENABLED",
    "FEDERATION_BASE_URL",
    "FEDERATION_AUTO_ACCEPT_FOLLOWS",
    "FEDERATION_DEFAULT_TRUST",
    "FEDERATION_HEAD_MODE",
}

AFFILIATE_KEYS = {"AFFILIATE_AMAZON", "AFFILIATE_ALLEGRO", "AFFILIATE_EMPIK", "amazon_affiliate_id"}

INTERNAL_KEYS = {"instance_name", "IQOQO_KNOWN_JUNK_PHASHES", "MAINTENANCE_MODE"}


def _mask_api_key(value: str) -> str:
    """Mask API key showing only last 4 characters."""
    if not value:
        return ""
    if len(value) >= 8:
        return f"***{value[-4:]}"
    return "***"


def _get_settings(user: User, category: str) -> tuple[Response, int] | dict:
    """Helper for GET /settings."""
    can_external = _has_permission(user, PermissionName.CONFIG_EXTERNAL_APIS)
    can_federation = _has_permission(user, PermissionName.CONFIG_FEDERATION)
    can_affiliate = _has_permission(user, PermissionName.CONFIG_AFFILIATE)
    can_internal = _has_permission(user, PermissionName.CONFIG_INTERNAL)

    if category == "federation" and not can_federation:
        return jsonify({"success": False, "error": "Permission denied"}), 403
    if category == "affiliate" and not can_affiliate:
        return jsonify({"success": False, "error": "Permission denied"}), 403
    if category in {"external_apis", "apikeys"} and not can_external:
        return jsonify({"success": False, "error": "Permission denied"}), 403
    if category == "internal" and not can_internal:
        return jsonify({"success": False, "error": "Permission denied"}), 403

    db_settings = {s.key: InstanceSettings.get_value(s.key) for s in db.session.execute(db.select(InstanceSettings)).scalars().all()}
    flask_config = current_app.config if current_app else {}
    result = {}

    def normalize_val(v):
        s_v = str(v or "").lower()
        return s_v if s_v in ("true", "false") else str(v or "")

    if can_external:
        for key in API_KEYS:
            source = "db" if key in db_settings else "env" if key in flask_config or os.environ.get(key) else "missing"
            value = db_settings.get(key) if key in db_settings else (flask_config.get(key) or os.environ.get(key))
            # Mask API keys but keep other external settings unmasked
            if key == "ALLOW_LLM":
                display_value = normalize_val(value if value is not None else "false")
            elif key in _UNMASKED_API_KEYS:
                display_value = str(value or "")
            else:
                display_value = _mask_api_key(str(value)) if value else ""
            result[key] = {"value": display_value, "source": source}

    if can_federation:
        for key in FEDERATION_KEYS:
            source = "db" if key in db_settings else "env" if key in flask_config or os.environ.get(key) is not None else "missing"
            if key in db_settings:
                value = db_settings[key]
            elif key in flask_config:
                value = flask_config[key]
            elif os.environ.get(key) is not None:
                value = os.environ.get(key)
            elif key == "FEDERATION_AUTO_ACCEPT_FOLLOWS":
                value = "false"
            elif key == "FEDERATION_DEFAULT_TRUST":
                value = "untrusted"
            else:
                value = ""
            result[key] = {"value": normalize_val(value), "source": source}

    if can_affiliate:
        for key in AFFILIATE_KEYS:
            source = "db" if key in db_settings else "env" if key in flask_config or os.environ.get(key) else "missing"
            value = db_settings.get(key) or flask_config.get(key) or os.environ.get(key)
            result[key] = {"value": normalize_val(value), "source": source}

    if can_internal:
        for key in INTERNAL_KEYS:
            source = "db" if key in db_settings else "env" if key in flask_config or os.environ.get(key) else "missing"
            value = db_settings.get(key) or flask_config.get(key) or os.environ.get(key)
            result[key] = {"value": normalize_val(value), "source": source}

    return {"success": True, "data": result}


def _put_settings(user: User, data: dict) -> tuple[Response, int] | dict:
    """Helper for PUT /settings."""
    can_external = _has_permission(user, PermissionName.CONFIG_EXTERNAL_APIS)
    can_federation = _has_permission(user, PermissionName.CONFIG_FEDERATION)
    can_affiliate = _has_permission(user, PermissionName.CONFIG_AFFILIATE)
    can_internal = _has_permission(user, PermissionName.CONFIG_INTERNAL)

    key_permissions = {
        **dict.fromkeys(API_KEYS, can_external),
        **dict.fromkeys(FEDERATION_KEYS, can_federation),
        **dict.fromkeys(AFFILIATE_KEYS, can_affiliate),
        **dict.fromkeys(INTERNAL_KEYS, can_internal),
    }

    to_save = {}
    for key, value in data.items():
        if key not in key_permissions:
            return jsonify({"success": False, "error": f"Unknown setting key: {key}", "code": 400}), 400

        if not key_permissions[key]:
            return jsonify({"success": False, "error": f"Permission denied for setting: {key}", "code": 403}), 403

        if isinstance(value, str) and value.startswith("***"):
            continue

        if key == "FEDERATION_DEFAULT_TRUST":
            norm_trust = str(value or "").lower()
            if norm_trust == "pending":
                norm_trust = "untrusted"
            if norm_trust != "untrusted":
                return jsonify({"success": False, "error": "FEDERATION_DEFAULT_TRUST must be 'untrusted'", "code": 400}), 400
            value = norm_trust

        if key == "FEDERATION_AUTO_ACCEPT_FOLLOWS" or key == "ALLOW_LLM":
            if isinstance(value, bool):
                value = "true" if value else "false"
            elif str(value).lower() in {"true", "1", "yes"}:
                value = "true"
            elif str(value).lower() in {"false", "0", "no"}:
                value = "false"
            else:
                return jsonify({"success": False, "error": f"{key} must be a boolean", "code": 400}), 400

        if key == "OLLAMA_URL" and str(value or "").strip():
            from app.utils.vision import validate_ollama_url

            try:
                value = validate_ollama_url(str(value))
            except ValueError as exc:
                return jsonify({"success": False, "error": str(exc), "code": 400}), 400

        to_save[key] = value

    saved = {}
    changes = {}
    try:
        for key, value in to_save.items():
            old_val = InstanceSettings.get_value(key)
            InstanceSettings.set_value(key, value, commit=False)
            saved[key] = value
            if key in FEDERATION_KEYS:
                changes[key] = {"old": old_val, "new": value}

        if changes:
            audit = EntityAuditLog(
                entity_type="instance_settings",
                entity_id=0,
                change_type="federation_settings_updated",
                actor_id=user.id,
                diff=changes,
            )
            db.session.add(audit)

        db.session.commit()
    except Exception as exc:
        db.session.rollback()
        current_app.logger.warning("Failed saving instance settings atomically: %s", exc)
        return jsonify({"success": False, "error": "Failed to save settings", "code": 500}), 500

    return {"success": True, "data": saved}


@admin_bp.route("/settings", methods=["GET", "PUT"])
@require_auth
@admin_required
def manage_settings():
    """Manage global instance settings with category-based RBAC."""
    user = _get_current_user()
    if not user:
        return jsonify({"success": False, "error": "Unauthorized"}), 401

    if request.method == "GET":
        res = _get_settings(user, request.args.get("category", "all"))
        return jsonify(res) if isinstance(res, dict) else res

    res = _put_settings(user, request.json or {})
    return jsonify(res) if isinstance(res, dict) else res


@admin_bp.route("/settings/reveal", methods=["POST"])
@require_auth
@admin_required
@limiter.limit("5 per minute")
def reveal_setting():
    """Reveal a specific masked setting value."""
    user = _get_current_user()
    if not user:
        return jsonify({"success": False, "error": "Unauthorized"}), 401

    data = request.get_json(silent=True) or {}
    key = data.get("key") or request.args.get("key")
    if not key or key not in API_KEYS:
        return jsonify({"success": False, "error": "Invalid or missing key"}), 400

    if not _has_permission(user, PermissionName.CONFIG_EXTERNAL_APIS):
        return jsonify({"success": False, "error": "Permission denied"}), 403

    db_setting = db.session.execute(db.select(InstanceSettings).filter_by(key=key)).scalar_one_or_none()
    value = InstanceSettings.get_value(key) if db_setting else (os.environ.get(key) or "")

    # Audit log entry for revealing a sensitive setting
    try:
        audit_entry = EntityAuditLog(
            entity_type="instance_setting",
            entity_id=db_setting.id if db_setting else 0,
            actor_id=user.id,
            change_type="reveal_secret",
            diff={"key": key},
        )
        db.session.add(audit_entry)
        db.session.commit()
    except SQLAlchemyError as exc:
        db.session.rollback()
        current_app.logger.warning("Failed to record EntityAuditLog on reveal_setting: %s", exc)

    return jsonify({"success": True, "data": {"value": value}})


# --- FRBR ENTITY MANAGEMENT ROUTES ---


@admin_bp.route("/frbr/tree/manifestation/<int:manif_id>", methods=["GET"])
@require_auth
def get_frbr_tree(manif_id):
    """Fetches the full FRBR lineage upward from a Manifestation."""
    user = _get_current_user()

    if not _has_permission(user, PermissionName.WRITE_METADATA):
        return jsonify({"success": False, "error": f"Permission denied: {PermissionName.WRITE_METADATA} required"}), 403

    manif = db.session.get(Manifestation, manif_id)
    if manif is None:
        return jsonify({"success": False, "error": "Manifestation not found"}), 404

    expr = db.session.get(Expression, manif.expression_id) if manif.expression_id else None
    work = db.session.get(Work, expr.work_id) if expr and expr.work_id else None

    is_admin = bool(user and any(role.name == "admin" for role in getattr(user, "roles", [])))
    items_stmt = db.select(Item).filter_by(manifestation_id=manif.id)
    if not is_admin and user is not None:
        items_stmt = items_stmt.filter(or_(Item.owner_id == user.id, public_item_filter()))
    items = db.session.execute(items_stmt.order_by(Item.id)).scalars().all()

    items_data = []
    for i in items:
        owner = db.session.get(AuthUser, i.owner_id) if i.owner_id else None
        owner_name = (owner.display_name or getattr(owner, "public_username", None) or "Collector") if owner else None
        items_data.append(
            {
                "id": i.id,
                "status": i.status,
                "condition": i.condition,
                "meta": sanitize_meta(i.meta),
                "owner_id": i.owner_id,
                "owner_name": owner_name,
            }
        )

    # Serialize structured contributions with legacy-meta fallback.
    contrib_data = frbr_service.serialize_contributions(work=work, expression=expr, manifestation=manif)
    work_contributions = contrib_data.get("creators", [])
    if work and not work_contributions:
        work_meta = work.meta or {}
        legacy_authors = work_meta.get("authors") or work_meta.get("author")
        if legacy_authors:
            work_contributions = frbr_service.parse_agent_input(legacy_authors, default_role="author")

    expr_contributions = contrib_data.get("performers", [])
    # No common legacy fallback for expression performers.

    manif_contributions = contrib_data.get("publishers", [])
    if not manif_contributions and manif.publisher:
        manif_contributions = frbr_service.parse_agent_input([manif.publisher], default_role="publisher")

    return jsonify(
        {
            "success": True,
            "data": {
                "work": (
                    {
                        "id": work.id,
                        "title": work.title,
                        "meta": sanitize_meta(work.meta),
                        "contributions": work_contributions,
                        "series_memberships": [
                            {
                                "id": sm.id,
                                "series_work_id": sm.series_work_id,
                                "title": sm.series.title if sm.series else "",
                                "sequence": sm.sequence,
                            }
                            for sm in getattr(work, "series_memberships", [])
                        ],
                    }
                    if work
                    else None
                ),
                "expression": (
                    {
                        "id": expr.id,
                        "content_type": expr.content_type,
                        "language": expr.language,
                        "kind": expr.kind,
                        "meta": sanitize_meta(expr.meta),
                        "work_id": expr.work_id,
                        "contributions": expr_contributions,
                    }
                    if expr
                    else None
                ),
                "manifestation": {
                    "id": manif.id,
                    "expression_id": manif.expression_id,
                    "isbn13": manif.isbn13,
                    "upc": manif.upc,
                    "ean": manif.ean,
                    "publisher": manif.publisher,
                    "publication_date": str(manif.publication_date) if manif.publication_date else None,
                    "format": manif.format,
                    "format_type": manif.format_type,
                    "meta": sanitize_meta(manif.meta),
                    "contributions": manif_contributions,
                },
                "items": items_data,
            },
        }
    )


@admin_bp.route("/works/search", methods=["GET"])
@require_auth
@require_permission(PermissionName.READ_METADATA)
def search_works():
    """Search works for series selection (autocomplete)."""
    q = (request.args.get("q") or "").strip()
    try:
        limit = min(max(int(request.args.get("limit", 20)), 1), 50)
    except (ValueError, TypeError):
        limit = 20

    if not q:
        return jsonify({"success": True, "data": []})

    # Search by title (diacritic-insensitive) or ID
    from app.core.search_service import normalize_diacritics

    norm_q = normalize_diacritics(q)
    conditions = [
        Work.title.ilike(f"%{q}%"),
        db.func.immutable_unaccent(Work.title).ilike(f"%{norm_q}%"),
    ]
    if q.isdigit():
        conditions.append(Work.id == int(q))

    stmt = select(Work).where(or_(*conditions)).limit(limit)
    works = db.session.execute(stmt).scalars().all()

    return jsonify({"success": True, "data": [{"id": w.id, "title": w.title} for w in works]})


@admin_bp.route("/frbr/work/<int:work_id>", methods=["PUT"])
@require_auth
@require_permission(PermissionName.WRITE_METADATA)
def update_work(work_id):
    """Update a Work entity."""
    head_guard = reject_if_federation_head_item_write()
    if head_guard is not None:
        return head_guard

    data = request.json or {}
    try:
        raw_contributions = data.get("contributions")
        contributions = frbr_service.parse_agent_input(raw_contributions, default_role="author") if raw_contributions is not None else None
        raw_series = data.get("series_memberships")
        work = frbr_service.update_work(
            work_id,
            title=data.get("title"),
            meta=parse_meta(data.get("meta")),
            contributions=contributions,
            series_memberships=raw_series if raw_series is not None else None,
        )
        return jsonify({"success": True, "data": {"id": work.id}})
    except ValueError as e:
        status = 404 if f"Work with id {work_id} not found" in str(e) else 400
        return jsonify({"success": False, "error": str(e)}), status


@admin_bp.route("/frbr/expression/<int:expr_id>", methods=["PUT"])
@require_auth
@require_permission(PermissionName.WRITE_METADATA)
def update_expression(expr_id):
    """Update an Expression entity."""
    head_guard = reject_if_federation_head_item_write()
    if head_guard is not None:
        return head_guard

    data = request.json or {}
    # NOTE: ExpressionUpdateSchema available in app.api.schemas for stricter validation.
    # Current endpoint is admin-gated via @require_permission(WRITE_METADATA).
    try:
        kind = data.get("kind") or None  # map "" (and explicit null) to None = studio/default
        raw_contributions = data.get("contributions")
        contributions = (
            frbr_service.parse_agent_input(raw_contributions, default_role="performer") if raw_contributions is not None else None
        )
        expr = frbr_service.update_expression(
            expr_id,
            work_id=data.get("work_id"),
            content_type=data.get("content_type"),
            language=data.get("language"),
            meta=parse_meta(data.get("meta")),
            kind=kind,
            contributions=contributions,
        )
        if "kind" in data and kind is None:
            expr = frbr_service.clear_expression_kind(expr_id)
        return jsonify({"success": True, "data": {"id": expr.id}})
    except ValueError as e:
        return jsonify({"success": False, "error": str(e)}), 404


@admin_bp.route("/frbr/manifestation/<int:manif_id>", methods=["PUT"])
@require_auth
@require_permission(PermissionName.WRITE_METADATA)
def update_manifestation(manif_id):
    """Update a Manifestation entity."""
    head_guard = reject_if_federation_head_item_write()
    if head_guard is not None:
        return head_guard

    data = request.json or {}
    # NOTE: ManifestationFrbrUpdateSchema available in app.api.schemas for stricter validation.
    # Current endpoint is admin-gated via @require_permission(WRITE_METADATA).
    pub_date_str = data.get("publication_date")
    try:
        pub_date = date.fromisoformat(pub_date_str) if pub_date_str else None
    except ValueError:
        return jsonify({"success": False, "error": "Invalid date format. Use ISO format (YYYY-MM-DD)"}), 400

    try:
        raw_contributions = data.get("contributions")
        contributions = (
            frbr_service.parse_agent_input(raw_contributions, default_role="publisher") if raw_contributions is not None else None
        )
        manif = frbr_service.update_manifestation(
            manif_id,
            expression_id=data.get("expression_id"),
            isbn13=data.get("isbn13"),
            upc=data.get("upc"),
            ean=data.get("ean"),
            publisher=data.get("publisher"),
            publication_date=pub_date,
            meta=parse_meta(data.get("meta")),
            format=data.get("format"),
            format_type=data.get("format_type"),
            contributions=contributions,
        )
        return jsonify({"success": True, "data": {"id": manif.id}})
    except ValueError as e:
        return jsonify({"success": False, "error": str(e)}), 404


@admin_bp.route("/frbr/manifestation/<int:manif_id>/provider-merge", methods=["POST"])
@require_auth
@require_permission(PermissionName.WRITE_METADATA)
def custodian_provider_merge(manif_id: int):
    """Atomically merge custodian-selected provider fragments across FRBR tiers."""
    head_guard = reject_if_federation_head_item_write()
    if head_guard is not None:
        return head_guard

    user = _get_current_user()
    payload = request.get_json(silent=True) or {}
    selections = payload.get("selections") if "selections" in payload else payload

    if not isinstance(selections, dict):
        return jsonify({"success": False, "error": "Invalid payload format; object expected"}), 400

    try:
        result = frbr_service.apply_custodian_provider_merge(
            manifestation_id=manif_id,
            selections=selections,
            user_id=user.id if user else None,
        )
        return jsonify({"success": True, "data": result})
    except ValueError as e:
        db.session.rollback()
        return jsonify({"success": False, "error": str(e)}), 404
    except Exception as exc:
        db.session.rollback()
        current_app.logger.exception("Provider merge failed: %s", exc)
        return jsonify({"success": False, "error": "Provider merge failed"}), 500


@admin_bp.route("/frbr/item/<int:item_id>", methods=["PUT"])
@require_auth
@require_permission(PermissionName.WRITE_METADATA)
def update_item(item_id):
    """Update an Item entity."""
    head_guard = reject_if_federation_head_item_write()
    if head_guard is not None:
        return head_guard

    data = request.json or {}
    try:
        item = frbr_service.update_item(
            item_id,
            manifestation_id=data.get("manifestation_id"),
            status=data.get("status"),
            condition=data.get("condition"),
            meta=parse_meta(data.get("meta")),
        )
        return jsonify({"success": True, "data": {"id": item.id}})
    except ValueError as e:
        return jsonify({"success": False, "error": str(e)}), 404


@admin_bp.route("/frbr/<string:entity_type>/<int:entity_id>", methods=["DELETE"])
@require_auth
@require_permission(PermissionName.WRITE_METADATA)
def delete_frbr_entity(entity_type: str, entity_id: int) -> tuple[Response, int]:
    """Delete a FRBR entity (work, expression, manifestation, item)."""
    head_guard = reject_if_federation_head_item_write()
    if head_guard is not None:
        return head_guard

    entity_type = entity_type.lower()
    model_map = {
        "work": Work,
        "expression": Expression,
        "manifestation": Manifestation,
        "item": Item,
    }
    model = model_map.get(entity_type)
    if not model:
        return jsonify({"success": False, "error": f"Invalid entity type: {entity_type}", "code": 400}), 400

    entity = db.session.get(model, entity_id)
    if not entity:
        return jsonify({"success": False, "error": f"{entity_type.capitalize()} not found", "code": 404}), 404

    from app.db.roadmap import RoadmapItem

    fk_col = getattr(RoadmapItem, f"{entity_type}_id")
    referenced = db.session.execute(select(RoadmapItem.id).where(fk_col == entity_id).limit(1)).scalar_one_or_none()
    if referenced is not None:
        return (
            jsonify(
                {
                    "success": False,
                    "data": None,
                    "error": f"{entity_type.capitalize()} cannot be deleted because it is referenced by a reading roadmap. Remove the roadmap entry first.",
                    "code": 409,
                }
            ),
            409,
        )

    try:
        db.session.delete(entity)
        db.session.commit()
        return jsonify({"success": True, "data": {"type": entity_type, "id": entity_id}}), 200
    except (db.exc.SQLAlchemyError, db.exc.DBAPIError) as e:
        db.session.rollback()
        err_msg = str(e).lower()
        if "roadmap_items" in err_msg or "fk_roadmap_items" in err_msg or "foreign key" in err_msg:
            return (
                jsonify(
                    {
                        "success": False,
                        "data": None,
                        "error": f"{entity_type.capitalize()} cannot be deleted because it is referenced by a reading roadmap. Remove the roadmap entry first.",
                        "code": 409,
                    }
                ),
                409,
            )
        current_app.logger.exception("Failed deleting FRBR %s %s: %s", entity_type, entity_id, e)
        return jsonify({"success": False, "error": "An internal database error occurred while deleting the entity.", "code": 500}), 500


@admin_bp.route("/frbr/search", methods=["GET"])
@require_auth
@require_permission(PermissionName.WRITE_METADATA)
def search_frbr_entities():
    """Search for FRBR entities (Works, Expressions, Manifestations) by title or identifier."""
    query = request.args.get("q", "").strip()
    entity_type = request.args.get("type", "manifestation")  # work, expression, manifestation
    limit = max(1, min(request.args.get("limit", 20, type=int) or 20, 100))

    if not query:
        return jsonify({"success": True, "data": [], "meta": {"total": 0}})

    results = []

    from app.core.search_service import normalize_diacritics

    norm_query = normalize_diacritics(query)
    title_match = db.or_(Work.title.ilike(f"%{query}%"), db.func.immutable_unaccent(Work.title).ilike(f"%{norm_query}%"))

    if entity_type == "work":
        works = db.session.execute(db.select(Work).filter(title_match).limit(limit)).scalars().all()
        results = [{"id": w.id, "title": w.title, "type": "work"} for w in works]
    elif entity_type == "expression":
        # Join with Work to filter by title
        expressions = (
            db.session.execute(
                db.select(Expression)
                .join(Work, Expression.work_id == Work.id)
                .filter(db.or_(title_match, Expression.content_type.ilike(f"%{query}%")))
                .limit(limit)
            )
            .scalars()
            .all()
        )

        results = [
            {
                "id": e.id,
                "title": db.session.get(Work, e.work_id).title if e.work_id else f"Expression {e.id}",
                "content_type": e.content_type,
                "type": "expression",
            }
            for e in expressions
        ]
    else:  # manifestation
        # Search by ISBN/UPC/EAN OR by work title/author in meta
        work_filter = db.or_(
            title_match,
            db.or_(
                Work.meta["authors"].cast(db.String).ilike(f"%{query}%"),
                Work.meta["author"].cast(db.String).ilike(f"%{query}%"),
            ),
        )
        identifier_filter = db.or_(
            Manifestation.isbn13.ilike(f"%{query}%"),
            Manifestation.upc.ilike(f"%{query}%"),
            Manifestation.ean.ilike(f"%{query}%"),
        )

        # Get manifestations matching either criteria
        work_stmt = db.select(Work.id).filter(work_filter)
        expr_stmt = db.select(Expression.id).filter(Expression.work_id.in_(work_stmt))
        stmt = (
            db.select(Manifestation)
            .filter(
                db.or_(
                    identifier_filter,
                    Manifestation.expression_id.in_(expr_stmt),
                )
            )
            .limit(limit)
        )
        mans = db.session.execute(stmt).scalars().all()
        results = []
        for m in mans:
            expr = db.session.get(Expression, m.expression_id) if m.expression_id else None
            work = db.session.get(Work, expr.work_id) if expr and expr.work_id else None
            title = work.title if work else f"Manifestation {m.id}"
            results.append({"id": m.id, "title": title, "isbn13": m.isbn13, "upc": m.upc, "ean": m.ean, "type": "manifestation"})

    return jsonify({"success": True, "data": results, "meta": {"total": len(results), "query": query, "type": entity_type}})


# ---------------------------------------------------------------------------
# FRBR Relation Management Endpoints
# ---------------------------------------------------------------------------


@admin_bp.route("/frbr/relations/reassign", methods=["POST"])
@require_auth
@require_permission(PermissionName.WRITE_METADATA)
def reassign_frbr_parent_endpoint():
    """Reassign an entity's parent to a new parent at the adjacent FRBR level."""
    head_guard = reject_if_federation_head_item_write()
    if head_guard is not None:
        return head_guard

    user = _get_current_user()
    data = request.json or {}
    try:
        payload = FrbrReassignSchema(**data)
    except (ValidationError, TypeError) as e:
        return jsonify({"success": False, "error": f"Validation error: {e}"}), 400

    try:
        entity = frbr_service.reassign_frbr_parent(
            entity_type=payload.entity_type,
            entity_id=payload.entity_id,
            new_parent_id=payload.new_parent_id,
            user_id=user.id if user else None,
        )
        return jsonify({"success": True, "data": {"id": entity.id}})
    except ValueError as e:
        return jsonify({"success": False, "error": str(e)}), 400


@admin_bp.route("/frbr/relations/merge", methods=["POST"])
@require_auth
@require_permission(PermissionName.WRITE_METADATA)
@limiter.limit("10 per minute")
def merge_frbr_entities_endpoint():
    """Merge two entities at the same FRBR level, reparenting children and contributions."""
    head_guard = reject_if_federation_head_item_write()
    if head_guard is not None:
        return head_guard

    user = _get_current_user()
    data = request.json or {}
    try:
        payload = FrbrMergeSchema(**data)
    except (ValidationError, TypeError) as e:
        return jsonify({"success": False, "error": f"Validation error: {e}"}), 400

    try:
        target = frbr_service.merge_frbr_entities(
            entity_type=payload.entity_type,
            source_id=payload.source_id,
            target_id=payload.target_id,
            user_id=user.id if user else None,
        )
        return jsonify({"success": True, "data": {"id": target.id}})
    except ValueError as e:
        return jsonify({"success": False, "error": str(e)}), 400


@admin_bp.route("/frbr/relations/split", methods=["POST"])
@require_auth
@require_permission(PermissionName.WRITE_METADATA)
def split_frbr_entity_endpoint():
    """Split selected children from an entity into a newly created sibling entity."""
    head_guard = reject_if_federation_head_item_write()
    if head_guard is not None:
        return head_guard

    user = _get_current_user()
    data = request.json or {}
    try:
        payload = FrbrSplitSchema(**data)
    except (ValidationError, TypeError) as e:
        return jsonify({"success": False, "error": f"Validation error: {e}"}), 400

    try:
        new_entity = frbr_service.split_frbr_entity(
            entity_type=payload.entity_type,
            source_id=payload.source_id,
            child_ids_to_split=payload.child_ids,
            new_entity_attrs=payload.new_entity_attrs,
            user_id=user.id if user else None,
        )
        return jsonify({"success": True, "data": {"id": new_entity.id}})
    except ValueError as e:
        return jsonify({"success": False, "error": str(e)}), 400


def _discard_saved_cover(filepath: str | None) -> None:
    """Delete a cover file written for a request that will not be committed.

    The image is written to disk before the database is touched, so every exit
    that is not a successful commit has to delete it -- including the early
    return for a missing entity, which does not raise an exception and so never
    reaches the surrounding handler.

    @param filepath: The absolute path written by `save_upload_image`, or None.
    @returns: Nothing; a failure to unlink is swallowed, since the request has
        already failed and there is nothing useful to report to the caller.
    """
    if not filepath:
        return
    try:
        os.remove(filepath)
    except OSError:
        pass


@admin_bp.route("/media/upload-cover", methods=["POST"])
@require_auth
@require_permission(PermissionName.UPLOAD_COVER)
def upload_cover():
    """Accepts a client-side processed image blob, saves it, and binds it to an entity."""
    head_guard = reject_if_federation_head_item_write()
    if head_guard is not None:
        return head_guard

    file = request.files.get("file")
    entity_type = request.form.get("entity_type")
    entity_id = request.form.get("entity_id")

    if not file or not file.filename or entity_type not in ["manifestation", "item"] or not str(entity_id).isdigit():
        return jsonify({"success": False, "error": "Invalid request parameters"}), 400

    # The extension must describe the bytes that will actually be written, not
    # the ones the client claims to be sending. `optimize_and_save_image()`
    # unconditionally re-encodes to JPEG (`out.save(filepath, "JPEG")`), so
    # deriving the name from `file.filename` produced JPEG bytes served under a
    # `.png` Content-Type -- which nginx's `X-Content-Type-Options: nosniff`
    # (deploy/nginx.conf.example) makes unrenderable in the browser.
    filename = f"{entity_type}_{entity_id}_cover.jpg"

    try:
        from app.utils.images import save_upload_image

        public_url = save_upload_image(file, subfolder="covers", filename=filename)
    except (OSError, ValueError, AttributeError, RuntimeError) as e:
        current_app.logger.warning("Image processing failed for cover upload: %s", e)
        return jsonify({"success": False, "error": "Image processing failed"}), 500

    saved_filepath = None
    try:
        from app.utils.covers import COVERS_DIR

        saved_filepath = os.path.join(COVERS_DIR, filename)
        entity = db.session.get(Manifestation, int(entity_id)) if entity_type == "manifestation" else db.session.get(Item, int(entity_id))

        if not entity:
            # The image is already on disk by this point, and a missing entity
            # returns rather than raising, so the handler below never runs.
            # Returning 404 without deleting leaves the file behind permanently:
            # publicly served from /static/covers/, unreachable from any row, and
            # never garbage-collected.
            _discard_saved_cover(saved_filepath)
            return jsonify({"success": False, "error": "Entity not found"}), 404

        if hasattr(entity, "cover_url"):
            entity.cover_url = public_url

        new_meta = dict(entity.meta or {})
        new_meta["cover_url"] = public_url
        entity.meta = new_meta

        db.session.commit()
        return jsonify({"success": True, "data": {"cover_url": public_url}})
    except (SQLAlchemyError, OSError, ValueError, KeyError, AttributeError, RuntimeError) as e:
        db.session.rollback()
        _discard_saved_cover(saved_filepath)
        current_app.logger.exception("Cover database binding failed: %s", e)
        return jsonify({"success": False, "error": "Database binding failed"}), 500


def curator_or_admin_required(f):
    """Require user to have admin or curator role, or metadata curation permissions."""

    @wraps(f)
    def decorated(*args, **kwargs):
        user_id = getattr(g, "user_id", None)
        if not user_id:
            return jsonify({"success": False, "error": "Authentication required", "code": 401}), 401
        user = db.session.get(User, user_id)
        if not user:
            return jsonify({"success": False, "error": "User not found", "code": 401}), 401

        user_roles_list = [r.name for r in getattr(user, "roles", [])]
        is_curator_or_admin = (
            "admin" in user_roles_list
            or "contributor" in user_roles_list
            or "custodian" in user_roles_list
            or user.has_permission(PermissionName.REFETCH_METADATA)
            or user.has_permission(PermissionName.WRITE_METADATA)
        )
        if not is_curator_or_admin:
            return jsonify({"success": False, "error": "Admin or curator privileges required", "code": 403}), 403
        return f(*args, **kwargs)

    return decorated


@admin_bp.route("/lod/reconcile", methods=["POST"])
@api_bp.route("/admin/lod/reconcile", methods=["POST"])
@require_auth
@curator_or_admin_required
def trigger_lod_reconciliation():
    """Trigger background batch reconciliation of Linked Open Data links across the catalog."""
    head_guard = reject_if_federation_head_item_write()
    if head_guard is not None:
        return head_guard

    from celery.result import AsyncResult

    from app.core.cache import cache
    from app.core.tasks import (
        LOD_ACTIVE_TASK_CACHE_KEY,
        clear_lod_active_task,
        detect_and_expire_stale_lod_task,
        record_lod_task_dispatched,
    )

    active_task_id = cache.get(LOD_ACTIVE_TASK_CACHE_KEY) or InstanceSettings.get_value("ACTIVE_LOD_TASK_ID")
    if active_task_id:
        active_task = AsyncResult(active_task_id, app=celery)
        try:
            active_state = active_task.state
        except Exception:  # pylint: disable=broad-except
            active_state = "UNKNOWN"

        if active_state in ("PENDING", "STARTED", "PROGRESS"):
            task_info: dict[str, Any] | None = None
            if active_state in ("STARTED", "PROGRESS"):
                try:
                    task_info = active_task.info if isinstance(active_task.info, dict) else None
                except Exception:  # pylint: disable=broad-except
                    task_info = None
            stale_summary = detect_and_expire_stale_lod_task(
                active_task_id,
                active_state,
                task_info,
                is_active_pointer=True,
            )
            if stale_summary is None:
                return (
                    jsonify(
                        {
                            "success": False,
                            "error": "A reconciliation scan is already running",
                            "data": {
                                "active_task_id": active_task_id,
                                "status": "processing",
                            },
                        }
                    ),
                    409,
                )
        else:
            clear_lod_active_task(active_task_id)

    import math

    body = request.get_json(silent=True)
    if body is None:
        body = {}
    elif not isinstance(body, dict):
        return jsonify({"success": False, "error": "Request body must be a JSON object", "data": None}), 400

    raw_manifestation_ids = body.get("manifestation_ids")
    manifestation_ids: list[int] | None = None
    if raw_manifestation_ids is not None:
        if not isinstance(raw_manifestation_ids, list) or len(raw_manifestation_ids) > 5000:
            return (
                jsonify(
                    {
                        "success": False,
                        "error": "manifestation_ids must be a list of at most 5000 positive integers",
                        "data": None,
                    }
                ),
                400,
            )
        parsed_ids: list[int] = []
        for mid in raw_manifestation_ids:
            if isinstance(mid, bool) or not isinstance(mid, int) or mid < 1:
                return (
                    jsonify(
                        {
                            "success": False,
                            "error": "manifestation_ids must contain only positive integers",
                            "data": None,
                        }
                    ),
                    400,
                )
            parsed_ids.append(mid)
        manifestation_ids = parsed_ids

    unlinked_only = bool(body.get("unlinked_only", True))

    raw_throttle = body.get("throttle_delay", 0.5)
    if isinstance(raw_throttle, bool):
        return jsonify({"success": False, "error": "throttle_delay must be a number between 0.0 and 10.0", "data": None}), 400
    try:
        throttle_delay = float(raw_throttle)
    except (TypeError, ValueError):
        return jsonify({"success": False, "error": "throttle_delay must be a number between 0.0 and 10.0", "data": None}), 400
    if not math.isfinite(throttle_delay) or throttle_delay < 0.0 or throttle_delay > 10.0:
        return jsonify({"success": False, "error": "throttle_delay must be between 0.0 and 10.0", "data": None}), 400

    raw_chunk = body.get("chunk_size", 10)
    if isinstance(raw_chunk, bool) or isinstance(raw_chunk, float):
        return jsonify({"success": False, "error": "chunk_size must be an integer between 1 and 500", "data": None}), 400
    try:
        chunk_size = int(raw_chunk)
    except (TypeError, ValueError):
        return jsonify({"success": False, "error": "chunk_size must be an integer between 1 and 500", "data": None}), 400
    if chunk_size < 1 or chunk_size > 500:
        return jsonify({"success": False, "error": "chunk_size must be between 1 and 500", "data": None}), 400

    try:
        task = batch_link_catalog_lod_task.delay(
            manifestation_ids=manifestation_ids,
            unlinked_only=unlinked_only,
            chunk_size=chunk_size,
            throttle_delay=throttle_delay,
        )
        task_id = str(task.id)
        record_lod_task_dispatched(task_id)
    except (KombuError, RedisError, OSError, RuntimeError, ValueError, ConnectionError) as exc:
        current_app.logger.warning("Failed to dispatch batch LOD task: %s", exc)
        return (
            jsonify(
                {
                    "success": False,
                    "error": "Task queue unavailable; batch LOD reconciliation could not be scheduled",
                    "code": 503,
                    "data": None,
                }
            ),
            503,
        )

    return (
        jsonify(
            {
                "success": True,
                "data": {
                    "task_id": task_id,
                    "status": "pending",
                    "message": "Batch LOD reconciliation scheduled",
                },
                "error": None,
            }
        ),
        202,
    )


@admin_bp.route("/lod/tasks/active", methods=["GET"])
@api_bp.route("/admin/lod/tasks/active", methods=["GET"])
@require_auth
@curator_or_admin_required
def get_active_lod_task():
    """Retrieve the currently executing batch LOD reconciliation task, stale diagnostic summary, or null."""
    from celery.result import AsyncResult

    from app.core.cache import cache
    from app.core.tasks import (
        LOD_ACTIVE_TASK_CACHE_KEY,
        LOD_LAST_STALE_SUMMARY_KEY,
        clear_lod_active_task,
        detect_and_expire_stale_lod_task,
        get_lod_task_meta,
    )

    active_task_id = cache.get(LOD_ACTIVE_TASK_CACHE_KEY) or InstanceSettings.get_value("ACTIVE_LOD_TASK_ID")
    if not active_task_id:
        stale_summary = cache.get(LOD_LAST_STALE_SUMMARY_KEY)
        return jsonify({"success": True, "data": {"active_task_id": None, "task": stale_summary}}), 200

    task = AsyncResult(active_task_id, app=celery)
    try:
        state = task.state
    except Exception as exc:  # pylint: disable=broad-except
        current_app.logger.warning("Failed to retrieve state for active LOD task %s: %s", active_task_id, exc)
        state = "UNKNOWN"

    if state in ("STARTED", "PROGRESS"):
        try:
            meta = task.info if isinstance(task.info, dict) else {}
        except Exception:  # pylint: disable=broad-except
            meta = {}
        stale_summary = detect_and_expire_stale_lod_task(active_task_id, state, meta, is_active_pointer=True)
        if stale_summary is not None:
            return jsonify({"success": True, "data": {"active_task_id": None, "task": stale_summary}}), 200
        stored_meta = get_lod_task_meta(active_task_id) or {}
        return (
            jsonify(
                {
                    "success": True,
                    "data": {
                        "active_task_id": active_task_id,
                        "task": {
                            "task_id": active_task_id,
                            "status": "processing",
                            "state": state,
                            "percentage": meta.get("percentage", 0.0),
                            "total": meta.get("total", 0),
                            "processed": meta.get("processed", 0),
                            "total_resolved": meta.get("total_resolved", 0),
                            "counts": meta.get("counts", {}),
                            "recent_logs": meta.get("recent_logs", []),
                            "dispatched_at": stored_meta.get("dispatched_at"),
                            "last_heartbeat": stored_meta.get("last_heartbeat"),
                        },
                    },
                }
            ),
            200,
        )
    if state == "PENDING":
        stale_summary = detect_and_expire_stale_lod_task(active_task_id, state, None, is_active_pointer=True)
        if stale_summary is not None:
            return jsonify({"success": True, "data": {"active_task_id": None, "task": stale_summary}}), 200
        stored_meta = get_lod_task_meta(active_task_id) or {}
        return (
            jsonify(
                {
                    "success": True,
                    "data": {
                        "active_task_id": active_task_id,
                        "task": {
                            "task_id": active_task_id,
                            "status": "pending",
                            "state": state,
                            "percentage": 0.0,
                            "total": 0,
                            "processed": 0,
                            "total_resolved": 0,
                            "counts": {"dbpedia": 0, "geonames": 0, "wordnet": 0},
                            "recent_logs": [],
                            "dispatched_at": stored_meta.get("dispatched_at"),
                            "last_heartbeat": stored_meta.get("last_heartbeat"),
                        },
                    },
                }
            ),
            200,
        )

    # State is SUCCESS, FAILURE, REVOKED, or UNKNOWN; clear stale cache & DB key
    clear_lod_active_task(active_task_id)
    return jsonify({"success": True, "data": {"active_task_id": None, "task": None}}), 200


@admin_bp.route("/lod/tasks/<string:task_id>/cancel", methods=["POST"])
@api_bp.route("/admin/lod/tasks/<string:task_id>/cancel", methods=["POST"])
@admin_bp.route("/lod/cancel", methods=["POST"])
@api_bp.route("/admin/lod/cancel", methods=["POST"])
@require_auth
@curator_or_admin_required
def cancel_lod_reconciliation_task(task_id: str | None = None):
    """Cancel or reset the active/stale batch LOD reconciliation task."""
    head_guard = reject_if_federation_head_item_write()
    if head_guard is not None:
        return head_guard

    from app.core.cache import cache
    from app.core.tasks import LOD_ACTIVE_TASK_CACHE_KEY, clear_lod_active_task

    target_task_id = task_id or cache.get(LOD_ACTIVE_TASK_CACHE_KEY) or InstanceSettings.get_value("ACTIVE_LOD_TASK_ID")

    if target_task_id:
        cache.set(f"lod:cancel_task:{target_task_id}", True, timeout=86400)
        try:
            celery.control.revoke(target_task_id, terminate=True)
        except Exception:  # pylint: disable=broad-except
            pass

    clear_lod_active_task(target_task_id, clear_stale_summary=True)

    return jsonify({"success": True, "data": {"task_id": target_task_id}, "message": "LOD reconciliation task cancelled"}), 200


@admin_bp.route("/maintenance/repair-authors", methods=["POST"])
@api_bp.route("/admin/maintenance/repair-authors", methods=["POST"])
@require_auth
@curator_or_admin_required
def trigger_repair_authors():
    """Trigger one-click FRBR author repair across the catalog."""
    head_guard = reject_if_federation_head_item_write()
    if head_guard is not None:
        return head_guard

    from scripts.repair_frbr_authors import repair_work_authors

    payload = request.get_json(silent=True) or {}
    dry_run = bool(payload.get("dry_run", False))
    apply_changes = not dry_run

    inspected, repaired = repair_work_authors(apply_changes=apply_changes)

    try:
        from app.db.core import EntityAuditLog

        audit = EntityAuditLog(
            entity_type="work",
            entity_id=0,
            actor_id=getattr(g, "user_id", None),
            change_type="maintenance_repair_authors",
            diff={
                "inspected": inspected,
                "repaired": repaired,
                "dry_run": dry_run,
            },
        )
        db.session.add(audit)
        db.session.commit()
    except SQLAlchemyError as exc:
        db.session.rollback()
        logger.warning("Could not record EntityAuditLog for repair-authors: %s", exc)

    return (
        jsonify(
            {
                "success": True,
                "data": {
                    "inspected": inspected,
                    "repaired": repaired,
                    "dry_run": dry_run,
                },
                "message": f"Successfully inspected {inspected} works and repaired {repaired} authors ({'dry run' if dry_run else 'applied'}).",
            }
        ),
        200,
    )


@admin_bp.route("/lod/tasks/<string:task_id>", methods=["GET"])
@api_bp.route("/admin/lod/tasks/<string:task_id>", methods=["GET"])
@require_auth
@curator_or_admin_required
def get_lod_reconciliation_task(task_id: str):
    """Retrieve the progress and status of a batch LOD reconciliation Celery task."""
    from celery.result import AsyncResult

    from app.core.cache import cache
    from app.core.tasks import LOD_ACTIVE_TASK_CACHE_KEY, detect_and_expire_stale_lod_task, get_lod_task_meta

    task = AsyncResult(task_id, app=celery)

    try:
        state = task.state
    except Exception as exc:  # pylint: disable=broad-except
        current_app.logger.warning("Failed to retrieve state for LOD task %s: %s", task_id, exc)
        state = "UNKNOWN"

    active_id = cache.get(LOD_ACTIVE_TASK_CACHE_KEY) or InstanceSettings.get_value("ACTIVE_LOD_TASK_ID")
    is_active_pointer = bool(active_id and str(active_id) == str(task_id))

    if state == "SUCCESS":
        try:
            result = task.result if isinstance(task.result, dict) else {}
        except Exception:  # pylint: disable=broad-except
            result = {}
        task_status = result.get("status", "completed")
        default_pct = 100.0 if task_status == "completed" else 0.0
        return (
            jsonify(
                {
                    "success": True,
                    "data": {
                        "task_id": task_id,
                        "status": task_status,
                        "state": state,
                        "percentage": result.get("percentage", default_pct),
                        "total": result.get("total", 0),
                        "processed": result.get("processed", 0),
                        "total_resolved": result.get("total_resolved", 0),
                        "counts": result.get("counts", {}),
                        "recent_logs": result.get("recent_logs", []),
                    },
                    "error": None,
                }
            ),
            200,
        )

    if state in ("STARTED", "PROGRESS"):
        try:
            meta = task.info if isinstance(task.info, dict) else {}
        except Exception:  # pylint: disable=broad-except
            meta = {}
        stale_summary = detect_and_expire_stale_lod_task(task_id, state, meta, is_active_pointer=is_active_pointer)
        if stale_summary is not None:
            return jsonify({"success": True, "data": stale_summary, "error": None}), 200
        stored_meta = get_lod_task_meta(task_id) or {}
        return (
            jsonify(
                {
                    "success": True,
                    "data": {
                        "task_id": task_id,
                        "status": "processing",
                        "state": state,
                        "percentage": meta.get("percentage", 0.0),
                        "total": meta.get("total", 0),
                        "processed": meta.get("processed", 0),
                        "total_resolved": meta.get("total_resolved", 0),
                        "counts": meta.get("counts", {}),
                        "recent_logs": meta.get("recent_logs", []),
                        "dispatched_at": stored_meta.get("dispatched_at"),
                        "last_heartbeat": stored_meta.get("last_heartbeat"),
                    },
                    "error": None,
                }
            ),
            200,
        )

    if state == "FAILURE":
        try:
            current_app.logger.warning("LOD task %s failed: %s", task_id, task.result)
        except Exception:  # pylint: disable=broad-except
            pass
        err_msg = "Task failed"
        return (
            jsonify(
                {
                    "success": True,
                    "data": {
                        "task_id": task_id,
                        "status": "failed",
                        "state": state,
                        "percentage": 0.0,
                        "total": 0,
                        "processed": 0,
                        "total_resolved": 0,
                        "counts": {
                            "dbpedia": 0,
                            "geonames": 0,
                            "wordnet": 0,
                        },
                        "recent_logs": [],
                        "error": err_msg,
                    },
                    "error": err_msg,
                }
            ),
            200,
        )

    if state == "REVOKED":
        meta = {}
        try:
            if isinstance(task.info, dict):
                meta = task.info
        except Exception:  # pylint: disable=broad-except
            pass
        return (
            jsonify(
                {
                    "success": True,
                    "data": {
                        "task_id": task_id,
                        "status": "cancelled",
                        "state": state,
                        "percentage": meta.get("percentage", 0.0),
                        "total": meta.get("total", 0),
                        "processed": meta.get("processed", 0),
                        "total_resolved": meta.get("total_resolved", 0),
                        "counts": meta.get("counts", {}),
                        "recent_logs": meta.get("recent_logs", []),
                    },
                    "error": None,
                }
            ),
            200,
        )

    if state == "PENDING":
        stale_summary = detect_and_expire_stale_lod_task(task_id, state, None, is_active_pointer=is_active_pointer)
        if stale_summary is not None:
            return jsonify({"success": True, "data": stale_summary, "error": None}), 200

    # Active PENDING within grace window or UNKNOWN fallback
    stored_meta = get_lod_task_meta(task_id) or {}
    return (
        jsonify(
            {
                "success": True,
                "data": {
                    "task_id": task_id,
                    "status": "pending",
                    "state": state,
                    "percentage": 0.0,
                    "total": 0,
                    "processed": 0,
                    "total_resolved": 0,
                    "counts": {"dbpedia": 0, "geonames": 0, "wordnet": 0},
                    "recent_logs": [],
                    "dispatched_at": stored_meta.get("dispatched_at"),
                    "last_heartbeat": stored_meta.get("last_heartbeat"),
                },
                "error": None,
            }
        ),
        200,
    )


@admin_bp.route("/lod/stats", methods=["GET"])
@api_bp.route("/admin/lod/stats", methods=["GET"])
@require_auth
@curator_or_admin_required
def get_lod_stats():
    """Query lifetime database statistics of Linked Open Data links across the catalog."""
    total_manifestations = db.session.scalar(select(func.count(Manifestation.id))) or 0  # pylint: disable=not-callable

    # Count distinct manifestations with direct, Expression/Work, or Contributor accepted semantic links
    manif_with_direct_links = select(SemanticLink.entity_id).where(
        SemanticLink.entity_type == "manifestation",
        SemanticLink.status == "accepted",
    )
    works_with_links = select(SemanticLink.entity_id).where(
        SemanticLink.entity_type == "work",
        SemanticLink.status == "accepted",
    )
    exprs_with_links = select(SemanticLink.entity_id).where(
        SemanticLink.entity_type == "expression",
        SemanticLink.status == "accepted",
    )
    contributors_with_links = select(SemanticLink.entity_id).where(
        SemanticLink.entity_type == "contributor",
        SemanticLink.status == "accepted",
    )
    works_with_contrib_links = select(WorkContribution.work_id).where(WorkContribution.contributor_id.in_(contributors_with_links))
    exprs_with_contrib_links = select(ExpressionContribution.expression_id).where(
        ExpressionContribution.contributor_id.in_(contributors_with_links)
    )
    manifs_with_contrib_links = select(ManifestationContribution.manifestation_id).where(
        ManifestationContribution.contributor_id.in_(contributors_with_links)
    )
    manifs_with_linked_works = (
        select(Manifestation.id)
        .join(Expression, Manifestation.expression_id == Expression.id)
        .where(
            db.or_(
                Expression.id.in_(exprs_with_links),
                Expression.id.in_(exprs_with_contrib_links),
                Expression.work_id.in_(works_with_links),
                Expression.work_id.in_(works_with_contrib_links),
            )
        )
    )
    linked_manifestations = (
        db.session.scalar(
            select(func.count(Manifestation.id)).where(  # pylint: disable=not-callable
                db.or_(
                    Manifestation.id.in_(manif_with_direct_links),
                    Manifestation.id.in_(manifs_with_contrib_links),
                    Manifestation.id.in_(manifs_with_linked_works),
                )
            )
        )
        or 0
    )

    authority_rows = db.session.execute(
        select(SemanticLink.authority, func.count(SemanticLink.id))  # pylint: disable=not-callable
        .where(SemanticLink.status == "accepted")
        .group_by(SemanticLink.authority)
    ).all()
    by_authority = {str(row[0]).lower(): int(row[1]) for row in authority_rows if row[0]}
    total_links = sum(by_authority.values())

    suggested_links = (
        db.session.scalar(select(func.count(SemanticLink.id)).where(SemanticLink.status == "suggested"))  # pylint: disable=not-callable
        or 0
    )

    return (
        jsonify(
            {
                "success": True,
                "data": {
                    "total_manifestations": total_manifestations,
                    "linked_manifestations": linked_manifestations,
                    "unlinked_manifestations": max(0, total_manifestations - linked_manifestations),
                    "total_links": total_links,
                    "suggested_links": suggested_links,
                    "by_authority": {
                        "dbpedia": by_authority.get("dbpedia", 0),
                        "geonames": by_authority.get("geonames", 0),
                        "wordnet": by_authority.get("wordnet", 0),
                    },
                },
                "error": None,
            }
        ),
        200,
    )


@admin_bp.route("/lod/cleanup", methods=["POST"])
@api_bp.route("/admin/lod/cleanup", methods=["POST"])
@require_auth
@curator_or_admin_required
def trigger_lod_cleanup():
    """Trigger dry-run or applied cleanup of low-confidence or disambiguation LOD links."""
    head_guard = reject_if_federation_head_item_write()
    if head_guard is not None:
        return head_guard

    from app.core.tasks import cleanup_lod_links_task

    raw_body = request.get_json(silent=True)
    if raw_body is not None and not isinstance(raw_body, dict):
        return jsonify({"success": False, "error": "Request body must be a JSON object", "data": None}), 400
    body = raw_body or {}
    dry_run = bool(body.get("dry_run", True))
    raw_batch = body.get("batch_size", 100)
    if isinstance(raw_batch, bool):
        return jsonify({"success": False, "error": "batch_size must be an integer between 1 and 500", "data": None}), 400
    try:
        batch_size = int(raw_batch)
    except (TypeError, ValueError):
        return jsonify({"success": False, "error": "batch_size must be an integer between 1 and 500", "data": None}), 400
    if batch_size < 1 or batch_size > 500:
        return jsonify({"success": False, "error": "batch_size must be between 1 and 500", "data": None}), 400

    actor_id = getattr(g, "user_id", None)
    result = cleanup_lod_links_task(dry_run=dry_run, batch_size=batch_size, actor_id=actor_id)
    return jsonify({"success": True, "data": result, "error": None}), 200


# --- DUPLICATE DETECTION ROUTES ---

#: Duplicate review is a custodian (contributor) surface, not an admin-only one:
#: the ``contributor`` role holds every ``*:metadata`` permission, so gating on
#: :data:`PermissionName.WRITE_METADATA` admits custodians and admins while
#: excluding standard users -- who also hold ``read:metadata`` and would
#: otherwise see the queue in their sidebar.
#:
#: Reading the queue is separated from mutating it so the read-only listing stays
#: as permissive as the other custodian metadata surfaces (``frbr/search`` and the
#: SPARQL endpoints use ``read:metadata``), while every state change -- and only
#: a human decision may change state -- demands ``write:metadata``.
_DUPLICATE_READ_PERMISSION = PermissionName.WRITE_METADATA
_DUPLICATE_WRITE_PERMISSION = PermissionName.WRITE_METADATA


def _duplicate_candidate_or_404(candidate_id: int) -> tuple[DuplicateCandidate | None, tuple[Any, int] | None]:
    """Resolve a candidate id, or build the canonical 404 response.

    Args:
        candidate_id: Primary key of the requested candidate.

    Returns:
        Either ``(candidate, None)`` on success, or ``(None, response_tuple)``.
    """
    candidate = duplicate_service.get_candidate(candidate_id)
    if candidate is None:
        return None, (jsonify({"success": False, "error": "Duplicate candidate not found"}), 404)
    return candidate, None


@admin_bp.route("/duplicates", methods=["GET"])
@require_auth
@require_permission(_DUPLICATE_READ_PERMISSION)
def list_duplicate_candidates_endpoint():
    """List duplicate candidates for administrative review.

    Filtering and pagination happen in SQL; the result set is never sliced in
    Python.  Passing ``status=all`` returns every status, which powers the
    history view in the review UI.
    """
    status_arg = request.args.get("status", "pending").strip()
    status = None if status_arg.lower() == "all" else (status_arg or None)
    page = request.args.get("page", 1, type=int)

    try:
        candidates, total = duplicate_service.candidate_query(
            status=status,
            entity_tier=request.args.get("entity_tier") or None,
            min_confidence=request.args.get("min_confidence", type=float),
            page=page,
            limit=request.args.get("limit", 25, type=int),
        )
    except duplicate_service.DuplicateServiceError as e:
        return jsonify({"success": False, "error": str(e)}), 400

    return jsonify(
        {
            "success": True,
            "data": [duplicate_service.serialize_candidate(candidate) for candidate in candidates],
            "meta": {"total": total, "page": page, "limit": len(candidates)},
        }
    )


@admin_bp.route("/duplicates/<int:candidate_id>/dismiss", methods=["POST"])
@require_auth
@require_permission(_DUPLICATE_WRITE_PERMISSION)
def dismiss_duplicate_candidate_endpoint(candidate_id: int):
    """Dismiss a candidate as a false positive so it is never re-queued."""
    head_guard = reject_if_federation_head_item_write()
    if head_guard is not None:
        return head_guard

    user = _get_current_user()
    candidate, error = _duplicate_candidate_or_404(candidate_id)
    if error is not None:
        return error

    try:
        duplicate_service.dismiss_candidate(candidate, user.id if user else None)
    except duplicate_service.DuplicateServiceError as e:
        db.session.rollback()
        return jsonify({"success": False, "error": str(e)}), 409

    return jsonify({"success": True, "data": duplicate_service.serialize_candidate(candidate)})


@admin_bp.route("/duplicates/scan", methods=["POST"])
@require_auth
@require_permission(_DUPLICATE_WRITE_PERMISSION)
@limiter.limit("5 per minute")
def run_duplicate_scan_endpoint():
    """Trigger a detection run and queue new candidates for review.

    The default ``heuristic`` engine resolves candidates deterministically and
    needs no inference service, so the Ollama health probe only runs when the
    caller explicitly asks for the ``llama`` engine.
    """
    head_guard = reject_if_federation_head_item_write()
    if head_guard is not None:
        return head_guard

    data = request.get_json(silent=True) or {}

    engine = data.get("engine") or duplicate_service.DEFAULT_ENGINE
    if engine not in duplicate_service.DETECTION_ENGINES:
        return (
            jsonify(
                {
                    "success": False,
                    "error": f"Unknown engine: {engine!r}. Expected one of {sorted(duplicate_service.DETECTION_ENGINES)}",
                }
            ),
            400,
        )

    if engine == duplicate_service.ENGINE_LLAMA:
        healthy, message = duplicate_service.check_ollama_health()
        if not healthy:
            return (
                jsonify(
                    {
                        "success": False,
                        "error": f"{message.rstrip('.')}. Run 'ollama pull {duplicate_service.ollama_model()}' "
                        "or set OLLAMA_DEDUPE_MODEL to an installed model",
                    }
                ),
                409,
            )

    try:
        report = duplicate_service.run_detection(
            engine=engine,
            tier=data.get("tier") or duplicate_service.TIER_ALL,
            threshold=float(data.get("threshold", duplicate_service.DEFAULT_THRESHOLD)),
            limit=data.get("limit"),
            dry_run=bool(data.get("dry_run", False)),
        )
    except duplicate_service.DuplicateServiceError as e:
        db.session.rollback()
        return jsonify({"success": False, "error": str(e)}), 400
    except (ValueError, TypeError) as e:
        db.session.rollback()
        return jsonify({"success": False, "error": f"Validation error: {e}"}), 400

    return jsonify({"success": True, "data": report.to_dict()})


@admin_bp.route("/duplicates/<int:candidate_id>/merge", methods=["POST"])
@require_auth
@require_permission(_DUPLICATE_WRITE_PERMISSION)
def merge_duplicate_candidate_endpoint(candidate_id: int):
    """Execute the FRBR merge for a candidate, keeping the selected primary entity.

    The merge is transactional: any failure rolls the whole consolidation back,
    so a half-merged pair can never be left behind.
    """
    head_guard = reject_if_federation_head_item_write()
    if head_guard is not None:
        return head_guard

    user = _get_current_user()
    candidate, error = _duplicate_candidate_or_404(candidate_id)
    if error is not None:
        return error

    primary_id = (request.get_json(silent=True) or {}).get("primary_id")
    if not isinstance(primary_id, int) or isinstance(primary_id, bool):
        return jsonify({"success": False, "error": "primary_id must be an integer entity id"}), 400

    try:
        result = duplicate_service.resolve_candidate_merge(candidate, primary_id, user.id if user else None)
    except duplicate_service.DuplicateServiceError as e:
        db.session.rollback()
        return jsonify({"success": False, "error": str(e)}), 400
    except SQLAlchemyError as e:
        db.session.rollback()
        current_app.logger.warning("Duplicate merge %s failed and was rolled back: %s", candidate_id, e)
        return jsonify({"success": False, "error": "Merge failed and was rolled back"}), 500
    except Exception:
        # The merge spans every referencing table, so a failure of any kind --
        # not just a database error -- must roll the whole consolidation back
        # rather than leave a half-merged pair behind.  ``logger.exception``
        # records the type and traceback server-side, but nothing about it is
        # returned, to avoid leaking connection strings or catalog content.
        db.session.rollback()
        current_app.logger.exception("Duplicate merge %s failed and was rolled back", candidate_id)
        return jsonify({"success": False, "error": "Merge failed and was rolled back"}), 500

    return jsonify({"success": True, "data": result})


@admin_bp.route("/duplicates/bulk-dismiss", methods=["POST"])
@require_auth
@require_permission(_DUPLICATE_WRITE_PERMISSION)
def bulk_dismiss_duplicate_candidates_endpoint():
    """Bulk-dismiss up to 50 pending duplicate candidates with per-item rollback isolation (C177)."""
    head_guard = reject_if_federation_head_item_write()
    if head_guard is not None:
        return head_guard

    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return jsonify({"success": False, "error": "Request body must be a JSON object"}), 400

    candidate_ids = body.get("candidate_ids")
    if not isinstance(candidate_ids, list) or not candidate_ids or len(candidate_ids) > 50:
        return jsonify({"success": False, "error": "candidate_ids must be a non-empty list of at most 50 IDs"}), 400

    for cid in candidate_ids:
        if isinstance(cid, bool) or not isinstance(cid, int) or cid < 1:
            return jsonify({"success": False, "error": "candidate_ids must contain only positive integers"}), 400

    user = _get_current_user()
    actor_id = user.id if user else None
    dismissed = 0
    failed = 0
    errors: list[dict[str, Any]] = []

    for cid in candidate_ids:
        candidate = db.session.get(DuplicateCandidate, cid)
        if candidate is None:
            failed += 1
            errors.append({"candidate_id": cid, "error": "Candidate not found"})
            continue
        try:
            duplicate_service.dismiss_candidate(candidate, actor_id)
            dismissed += 1
        except (duplicate_service.DuplicateServiceError, ValueError) as exc:
            db.session.rollback()
            failed += 1
            errors.append({"candidate_id": cid, "error": str(exc)})
        except SQLAlchemyError as exc:
            db.session.rollback()
            current_app.logger.warning("Bulk dismiss failed for candidate %s: %s", cid, exc)
            failed += 1
            errors.append({"candidate_id": cid, "error": "Operation failed and was rolled back"})

    return jsonify(
        {
            "success": True,
            "data": {
                "dismissed": dismissed,
                "succeeded_count": dismissed,
                "failed": failed,
                "failed_count": failed,
                "errors": errors,
            },
        }
    )


@admin_bp.route("/duplicates/bulk-merge", methods=["POST"])
@require_auth
@require_permission(_DUPLICATE_WRITE_PERMISSION)
def bulk_merge_duplicate_candidates_endpoint():
    """Bulk-merge up to 50 pending duplicate candidates with per-item rollback isolation (C177)."""
    head_guard = reject_if_federation_head_item_write()
    if head_guard is not None:
        return head_guard

    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return jsonify({"success": False, "error": "Request body must be a JSON object"}), 400

    items = body.get("items")
    if not isinstance(items, list) or not items or len(items) > 50:
        return jsonify({"success": False, "error": "items must be a non-empty list of at most 50 entries"}), 400

    parsed: list[tuple[int, int]] = []
    for entry in items:
        if not isinstance(entry, dict):
            return jsonify({"success": False, "error": "Each item must be a JSON object"}), 400
        cid = entry.get("candidate_id")
        pid = entry.get("primary_id")
        if isinstance(cid, bool) or not isinstance(cid, int) or cid < 1 or isinstance(pid, bool) or not isinstance(pid, int) or pid < 1:
            return jsonify({"success": False, "error": "Each item requires positive integer candidate_id and primary_id"}), 400
        parsed.append((cid, pid))

    user = _get_current_user()
    actor_id = user.id if user else None
    merged = 0
    failed = 0
    errors: list[dict[str, Any]] = []

    for cid, pid in parsed:
        candidate = db.session.get(DuplicateCandidate, cid)
        if candidate is None:
            failed += 1
            errors.append({"candidate_id": cid, "error": "Candidate not found"})
            continue
        try:
            duplicate_service.resolve_candidate_merge(candidate, pid, actor_id)
            merged += 1
        except (duplicate_service.DuplicateServiceError, ValueError) as exc:
            db.session.rollback()
            failed += 1
            errors.append({"candidate_id": cid, "error": str(exc)})
        except (SQLAlchemyError, RuntimeError, LookupError) as exc:
            db.session.rollback()
            current_app.logger.warning("Bulk merge failed for candidate %s: %s", cid, exc)
            failed += 1
            errors.append({"candidate_id": cid, "error": "Merge failed and was rolled back"})

    return jsonify(
        {
            "success": True,
            "data": {
                "merged": merged,
                "succeeded_count": merged,
                "failed": failed,
                "failed_count": failed,
                "errors": errors,
            },
        }
    )


@admin_bp.route("/ownership/accounts", methods=["GET"])
@require_auth
@admin_or_custodian_required
def get_ownership_accounts():
    """Discover accounts for ownership transfer source and target selection."""
    user = _get_current_user()
    if not _has_permission(user, PermissionName.TRANSFER_ITEM):
        return jsonify({"success": False, "error": "Permission denied: transfer:item required"}), 403

    try:
        limit = min(max(int(request.args.get("limit", 20)), 1), 50)
    except (ValueError, TypeError):
        limit = 20

    try:
        offset = max(int(request.args.get("offset", 0)), 0)
    except (ValueError, TypeError):
        offset = 0

    q = (request.args.get("q") or "").strip()

    stmt = select(User).where(User.is_active.is_(True))
    if q:
        search_filter = or_(
            User.email.ilike(f"%{q}%"),
            User.display_name.ilike(f"%{q}%"),
        )
        if hasattr(User, "username"):
            search_filter = or_(search_filter, User.username.ilike(f"%{q}%"))
        stmt = stmt.where(search_filter)

    stmt = stmt.order_by(User.email.asc()).limit(limit).offset(offset)
    users = db.session.execute(stmt).scalars().all()
    return jsonify(
        {
            "success": True,
            "data": [
                {
                    "id": str(u.id),
                    "email": u.email,
                    "username": getattr(u, "username", None) or u.email,
                    "display_name": u.display_name or u.email,
                    "is_active": u.is_active,
                }
                for u in users
            ],
            "pagination": {
                "limit": limit,
                "offset": offset,
            },
        }
    )


@admin_bp.route("/ownership/items", methods=["GET"])
@require_auth
@admin_or_custodian_required
def get_ownership_source_items():
    """Get paginated physical items belonging to a specified source account."""
    user = _get_current_user()
    if not _has_permission(user, PermissionName.TRANSFER_ITEM):
        return jsonify({"success": False, "error": "Permission denied: transfer:item required"}), 403

    source_id_raw = request.args.get("source_user_id")
    if not source_id_raw:
        return jsonify({"success": False, "error": "source_user_id query parameter is required"}), 400

    try:
        source_uuid = uuid.UUID(str(source_id_raw))
    except (ValueError, TypeError):
        return jsonify({"success": False, "error": "Invalid source_user_id format"}), 400

    source_user = db.session.get(User, source_uuid)
    if not source_user:
        return jsonify({"success": False, "error": "Source user account not found"}), 404

    page = max(1, request.args.get("page", 1, type=int))
    limit = min(100, max(1, request.args.get("limit", 20, type=int)))
    offset = (page - 1) * limit

    q = (request.args.get("q") or "").strip()
    collection_status = (request.args.get("collection_status") or "").strip()
    format_filter = (request.args.get("format") or "").strip()
    item_id_raw = request.args.get("item_id")

    base_query = (
        select(Item)
        .outerjoin(Manifestation, Item.manifestation_id == Manifestation.id)
        .outerjoin(Expression, Manifestation.expression_id == Expression.id)
        .outerjoin(Work, Expression.work_id == Work.id)
        .where(Item.owner_id == source_uuid)
    )

    if item_id_raw:
        try:
            target_item_id = int(item_id_raw)
            base_query = base_query.where(Item.id == target_item_id)
        except (ValueError, TypeError):
            pass

    if collection_status:
        base_query = base_query.where(Item.collection_status == collection_status)

    if format_filter:
        base_query = base_query.where(
            or_(
                Manifestation.format == format_filter,
                Manifestation.format_type == format_filter,
            )
        )

    if q:
        escaped_q = escape_ilike_term(q)
        search_pattern = f"%{escaped_q}%"
        catalog_search_clause = build_ilike_search_clause(q)
        base_query = base_query.where(
            or_(
                catalog_search_clause,
                Item.local_barcode.ilike(search_pattern, escape="\\"),
            )
        )

    count_subquery = base_query.subquery()
    count_query = select(func.count(count_subquery.c.id))
    total = db.session.execute(count_query).scalar() or 0  # pylint: disable=not-callable

    items = db.session.execute(base_query.order_by(Item.id.asc()).offset(offset).limit(limit)).scalars().all()

    items_data = []
    for it in items:
        manif = it.manifestation
        expr = manif.expression if manif else None
        work = expr.work if expr else None
        title = (work.title if work else None) or (manif.meta or {}).get("Title") if manif else None
        items_data.append(
            {
                "id": it.id,
                "title": title or "Untitled",
                "format": manif.format if manif else None,
                "is_hidden": bool(it.is_hidden),
                "collection_status": it.collection_status,
                "cover_url": manif.cover_url if manif else None,
            }
        )

    return jsonify(
        {
            "success": True,
            "data": items_data,
            "pagination": {
                "total": total,
                "page": page,
                "limit": limit,
                "pages": (total + limit - 1) // limit if limit else 1,
            },
        }
    )


@admin_bp.route("/ownership/preview", methods=["POST"])
@require_auth
@admin_or_custodian_required
def preview_item_reassignment():
    """Preview an item ownership reassignment operation and return a deterministic scope digest."""
    user = _get_current_user()
    if not _has_permission(user, PermissionName.TRANSFER_ITEM):
        return jsonify({"success": False, "error": "Permission denied: transfer:item required"}), 403

    payload = request.get_json(silent=True) or {}
    source_user_id = payload.get("source_user_id")
    target_user_id = payload.get("target_user_id")
    mode = payload.get("mode")
    item_ids = payload.get("item_ids")

    try:
        preview_data = preview_reassignment(
            source_user_id=source_user_id,
            target_user_id=target_user_id,
            mode=mode,
            item_ids=item_ids,
        )
        return jsonify({"success": True, "data": preview_data})
    except ReassignmentValidationError as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    except Exception as exc:
        current_app.logger.exception("Ownership preview error: %s", exc)
        return jsonify({"success": False, "error": "Failed to generate preview"}), 500


@admin_bp.route("/ownership/reassign", methods=["POST"])
@require_auth
@admin_or_custodian_required
def execute_item_reassignment():
    """Confirm and execute an item ownership reassignment operation with atomic rollback."""
    head_guard = reject_if_federation_head_item_write()
    if head_guard is not None:
        return head_guard

    user = _get_current_user()
    if not _has_permission(user, PermissionName.TRANSFER_ITEM):
        return jsonify({"success": False, "error": "Permission denied: transfer:item required"}), 403

    payload = request.get_json(silent=True) or {}
    source_user_id = payload.get("source_user_id")
    target_user_id = payload.get("target_user_id")
    mode = payload.get("mode")
    expected_fingerprint = payload.get("expected_fingerprint")
    expected_count = payload.get("expected_count")
    item_ids = payload.get("item_ids")

    if not expected_fingerprint or expected_count is None:
        return jsonify({"success": False, "error": "expected_fingerprint and expected_count are required"}), 400

    try:
        result = execute_reassignment(
            source_user_id=source_user_id,
            target_user_id=target_user_id,
            mode=mode,
            expected_fingerprint=str(expected_fingerprint),
            expected_count=int(expected_count),
            item_ids=item_ids,
            actor_id=user.id if user else None,
        )
        return jsonify({"success": True, "data": result})
    except ReassignmentConflictError as exc:
        db.session.rollback()
        return jsonify({"success": False, "error": str(exc)}), 409
    except ReassignmentValidationError as exc:
        db.session.rollback()
        return jsonify({"success": False, "error": str(exc)}), 400
    except Exception as exc:
        db.session.rollback()
        current_app.logger.exception("Ownership reassignment failed and was rolled back: %s", exc)
        return jsonify({"success": False, "error": "Reassignment failed and all changes were rolled back"}), 500


# ---------------------------------------------------------------------------
# Federation Administration
# ---------------------------------------------------------------------------


@admin_bp.route("/federation/instances", methods=["GET"])
@require_auth
@require_permission(PermissionName.CONFIG_FEDERATION)
def get_federation_instances() -> tuple[Response, int] | Response:
    """List all registered federation instances with pinned key fingerprints."""
    from app.core import federation_keys
    from app.db.federation import FederationActor, FederationInstance

    stmt = select(FederationInstance).order_by(FederationInstance.domain.asc())
    instances = db.session.execute(stmt).scalars().all()
    if not instances:
        return jsonify({"success": True, "data": []})

    instance_ids = [inst.id for inst in instances]
    actors_stmt = select(FederationActor).where(
        FederationActor.instance_id.in_(instance_ids),
        FederationActor.public_key_pem.isnot(None),
    )
    actors = db.session.execute(actors_stmt).scalars().all()

    fingerprint_map: dict[int, str] = {}
    for actor in actors:
        if not actor.public_key_pem:
            continue
        # Filter strictly to canonical instance Application actor URI
        if not actor.actor_uri.rstrip("/").endswith("/api/federation/actor"):
            continue
        fp = federation_keys.compute_pem_fingerprint(actor.public_key_pem)
        if fp and fp != "Not configured":
            fingerprint_map[actor.instance_id] = fp

    from urllib.parse import urlparse

    from app.core.federation_discovery import compute_effective_capabilities, compute_peering_direction
    from app.db.federation import FederationActivity, FederationFollower, FollowStatus

    inbound_stmt = select(func.distinct(FederationActivity.actor_uri)).where(FederationActivity.direction == "inbound")
    inbound_actor_uris = db.session.execute(inbound_stmt).scalars().all()
    inbound_hosts = set()
    for uri in inbound_actor_uris:
        if uri:
            try:
                h = urlparse(uri).hostname
                if h:
                    inbound_hosts.add(h.lower())
            except Exception:
                continue

    followers_stmt = select(FederationFollower.remote_actor_id).where(FederationFollower.status == FollowStatus.ACCEPTED)
    accepted_remote_actor_ids = set(db.session.execute(followers_stmt).scalars().all())

    data = []
    for inst in instances:
        item = inst.to_dict()
        item["key_fingerprint"] = fingerprint_map.get(inst.id)

        domain_lower = inst.domain.lower()
        has_inbound_activity = domain_lower in inbound_hosts
        has_accepted_follower = any(a.id in accepted_remote_actor_ids for a in actors if a.instance_id == inst.id)
        has_inbound = has_inbound_activity or has_accepted_follower

        direction = compute_peering_direction(inst.trust_level, inst.shared_inbox_url, has_inbound)
        item["peering_direction"] = direction
        item["effective_capabilities"] = compute_effective_capabilities(inst.trust_level, direction)
        data.append(item)

    return jsonify({"success": True, "data": data})


@admin_bp.route("/federation/instances", methods=["POST"])
@require_auth
@require_permission(PermissionName.CONFIG_FEDERATION)
def add_federation_instance() -> tuple[Response, int] | Response:
    """Manually discover and register a remote federation instance by domain."""
    from app.core import federation_discovery

    payload = request.get_json(silent=True) or {}
    domain = payload.get("domain", "").strip()
    if not domain:
        return jsonify({"success": False, "error": "Domain is required"}), 400

    instance = federation_discovery.discover_instance(domain)
    if not instance:
        return jsonify({"success": False, "error": f"Failed to discover or validate instance {domain}"}), 400

    current_user_id = g.user.id if hasattr(g, "user") and g.user else getattr(g, "user_id", None)
    audit = EntityAuditLog(
        entity_type="federation_instance",
        entity_id=instance.id,
        actor_id=current_user_id,
        change_type="instance_added",
        diff={
            "domain": instance.domain,
            "trust_level": instance.trust_level,
        },
    )
    db.session.add(audit)
    db.session.commit()
    data = instance.to_dict()
    probe_succeeded = bool(getattr(instance, "probe_succeeded", False))
    data["probe_succeeded"] = probe_succeeded
    if probe_succeeded:
        from app.core import federation_keys
        from app.db.federation import FederationActor

        actor = (
            db.session.execute(
                select(FederationActor).where(
                    FederationActor.instance_id == instance.id,
                    FederationActor.public_key_pem.isnot(None),
                    FederationActor.actor_uri.like("%/api/federation/actor"),
                )
            )
            .scalars()
            .first()
        )
        if actor and actor.public_key_pem:
            fp = federation_keys.compute_pem_fingerprint(actor.public_key_pem)
            if fp and fp != "Not configured":
                data["key_fingerprint"] = fp

    direction = federation_discovery.compute_peering_direction(instance.trust_level, instance.shared_inbox_url, has_inbound=False)
    data["peering_direction"] = direction
    data["effective_capabilities"] = federation_discovery.compute_effective_capabilities(instance.trust_level, direction)

    return jsonify({"success": True, "data": data, "probe_succeeded": probe_succeeded}), 201


@admin_bp.route("/federation/instances/<int:instance_id>/trust", methods=["PUT"])
@require_auth
@require_permission(PermissionName.CONFIG_FEDERATION)
def update_instance_trust(instance_id: int) -> tuple[Response, int] | Response:
    """Update trust level for a federation instance."""
    from app.db.federation import FederationInstance, TrustLevel

    instance = db.session.get(FederationInstance, instance_id)
    if not instance:
        return jsonify({"success": False, "error": "Instance not found"}), 404

    payload = request.get_json(silent=True) or {}
    trust_level = str(payload.get("trust_level", "")).lower().strip()
    if trust_level == "pending":
        trust_level = TrustLevel.UNTRUSTED
    if trust_level not in TrustLevel.ALL:
        return (
            jsonify({"success": False, "error": f"Invalid trust_level. Must be one of {TrustLevel.ALL}"}),
            400,
        )

    old_trust = instance.trust_level
    instance.trust_level = trust_level

    current_user_id = g.user.id if hasattr(g, "user") and g.user else getattr(g, "user_id", None)
    audit = EntityAuditLog(
        entity_type="federation_instance",
        entity_id=instance.id,
        actor_id=current_user_id,
        change_type="trust_level_updated",
        diff={
            "domain": instance.domain,
            "old_trust_level": old_trust,
            "new_trust_level": trust_level,
        },
    )
    db.session.add(audit)
    db.session.commit()

    from app.core import federation_discovery
    from app.db.federation import FederationActivity, FederationActor, FederationFollower, FollowStatus

    domain_lower = instance.domain.lower()
    inbound_stmt = select(FederationActivity.id).where(
        FederationActivity.direction == "inbound",
        or_(
            FederationActivity.actor_uri.like(f"https://{domain_lower}/%"),
            FederationActivity.actor_uri.like(f"http://{domain_lower}/%"),
            FederationActivity.actor_uri == f"https://{domain_lower}",
            FederationActivity.actor_uri == f"http://{domain_lower}",
        ),
    )
    has_inbound_activity = db.session.execute(inbound_stmt).first() is not None

    accepted_follower_stmt = (
        select(FederationFollower.id)
        .join(FederationActor, FederationFollower.remote_actor_id == FederationActor.id)
        .where(
            FederationActor.instance_id == instance.id,
            FederationFollower.status == FollowStatus.ACCEPTED,
        )
    )
    has_accepted_follower = db.session.execute(accepted_follower_stmt).first() is not None
    has_inbound = has_inbound_activity or has_accepted_follower

    direction = federation_discovery.compute_peering_direction(instance.trust_level, instance.shared_inbox_url, has_inbound)
    data = instance.to_dict()
    data["peering_direction"] = direction
    data["effective_capabilities"] = federation_discovery.compute_effective_capabilities(instance.trust_level, direction)

    return jsonify({"success": True, "data": data})


@admin_bp.route("/federation/instances/<int:instance_id>", methods=["DELETE"])
@require_auth
@require_permission(PermissionName.CONFIG_FEDERATION)
def delete_federation_instance(instance_id: int) -> tuple[Response, int] | Response:
    """Remove a federation instance from the registry."""
    from app.db.federation import FederationActor, FederationFollower, FederationInstance

    instance = db.session.get(FederationInstance, instance_id)
    if not instance:
        return jsonify({"success": False, "error": "Instance not found"}), 404

    current_user_id = g.user.id if hasattr(g, "user") and g.user else getattr(g, "user_id", None)
    audit = EntityAuditLog(
        entity_type="federation_instance",
        entity_id=instance.id,
        actor_id=current_user_id,
        change_type="instance_deleted",
        diff={
            "domain": instance.domain,
            "trust_level": instance.trust_level,
        },
    )
    db.session.add(audit)

    # Delete linked followers and actors explicitly to avoid FK integrity failures
    actors = db.session.execute(select(FederationActor).where(FederationActor.instance_id == instance.id)).scalars().all()
    for actor in actors:
        followers = db.session.execute(select(FederationFollower).where(FederationFollower.remote_actor_id == actor.id)).scalars().all()
        for follower in followers:
            db.session.delete(follower)
        db.session.delete(actor)

    db.session.delete(instance)
    db.session.commit()
    return jsonify({"success": True, "data": {"deleted": True}})


@admin_bp.route("/federation/activities", methods=["GET"])
@require_auth
@require_permission(PermissionName.CONFIG_FEDERATION)
def get_federation_activities() -> tuple[Response, int] | Response:
    """Get paginated activity log with optional filters."""
    from app.db.federation import FederationActivity

    try:
        page = max(1, int(request.args.get("page", 1)))
        per_page = min(100, max(1, int(request.args.get("per_page", 20))))
    except ValueError:
        return jsonify({"success": False, "error": "Invalid pagination parameters"}), 400

    direction = request.args.get("direction")
    activity_type = request.args.get("type")
    status = request.args.get("status")

    stmt = select(FederationActivity)
    count_stmt = select(func.count(FederationActivity.id))  # pylint: disable=not-callable

    if direction:
        stmt = stmt.where(FederationActivity.direction == direction)
        count_stmt = count_stmt.where(FederationActivity.direction == direction)
    if activity_type:
        stmt = stmt.where(FederationActivity.activity_type == activity_type)
        count_stmt = count_stmt.where(FederationActivity.activity_type == activity_type)
    if status:
        stmt = stmt.where(FederationActivity.status == status)
        count_stmt = count_stmt.where(FederationActivity.status == status)

    total = db.session.execute(count_stmt).scalar() or 0
    pages = (total + per_page - 1) // per_page if total > 0 else 1

    activities_stmt = stmt.order_by(FederationActivity.created_at.desc()).limit(per_page).offset((page - 1) * per_page)
    activities = db.session.execute(activities_stmt).scalars().all()

    return jsonify(
        {
            "success": True,
            "data": [act.to_dict() for act in activities],
            "pagination": {
                "page": page,
                "per_page": per_page,
                "total": total,
                "pages": pages,
            },
        }
    )


@admin_bp.route("/federation/key-fingerprint", methods=["GET"])
@require_auth
@require_permission(PermissionName.CONFIG_FEDERATION)
def get_federation_key_fingerprint() -> tuple[Response, int] | Response:
    """Get SHA-256 fingerprint of the server actor public key."""
    from app.core import federation_keys

    fingerprint = federation_keys.get_key_fingerprint()
    return jsonify({"success": True, "data": {"fingerprint": fingerprint}})


@admin_bp.route("/federation/key-fingerprint/provision", methods=["POST"])
@require_auth
@require_permission(PermissionName.CONFIG_FEDERATION)
def provision_federation_instance_key() -> tuple[Response, int] | Response:
    """Explicitly provision or rotate the local instance actor keypair (server.pem)."""
    from app.core import federation_keys

    payload = request.get_json(silent=True) or {}
    rotate = bool(payload.get("rotate", False))

    fingerprint = federation_keys.ensure_instance_actor_key(rotate=rotate)

    current_user_id = g.user.id if hasattr(g, "user") and g.user else getattr(g, "user_id", None)
    audit = EntityAuditLog(
        entity_type="instance_actor_key",
        entity_id=0,
        actor_id=current_user_id,
        change_type="instance_key_provisioned" if not rotate else "instance_key_rotated",
        diff={"fingerprint": fingerprint, "rotate": rotate},
    )
    db.session.add(audit)
    db.session.commit()

    return jsonify({"success": True, "data": {"fingerprint": fingerprint, "provisioned": True}}), 200


# --- CROSS-MEDIA WORK LINKING ROUTES ---


def _reject_if_federation_head_work_link() -> tuple[Response, int] | None:
    """Block cross-media Work link mutations when running as a read-only Federation Hub."""
    if is_federation_head_mode():
        return jsonify({"success": False, "error": FEDERATION_HEAD_READONLY_MESSAGE, "code": 403}), 403
    return None


@admin_bp.route("/work-links/candidates", methods=["GET"])
@require_auth
@require_permission(_DUPLICATE_READ_PERMISSION)
def list_work_link_candidates_endpoint() -> tuple[Response, int] | Response:
    """List cross-media Work link candidates with SQL pagination."""
    status_arg = (request.args.get("status", "pending") or "").strip().lower()
    status = None if status_arg == "all" else (status_arg or None)
    limit = max(1, min(request.args.get("limit", 50, type=int) or 50, 200))
    offset = max(0, request.args.get("offset", 0, type=int) or 0)

    candidates, total = work_linking_service.list_work_link_candidates(status=status, limit=limit, offset=offset)
    return jsonify(
        {
            "success": True,
            "data": [work_linking_service.serialize_candidate(c) for c in candidates],
            "meta": {"total": total, "limit": limit, "offset": offset},
        }
    )


@admin_bp.route("/work-links", methods=["GET"])
@require_auth
@require_permission(_DUPLICATE_READ_PERMISSION)
def list_work_links_endpoint() -> tuple[Response, int] | Response:
    """List confirmed cross-media WorkRelation links with SQL pagination."""
    work_id = request.args.get("work_id", type=int)
    relation_type = (request.args.get("relation_type") or "").strip() or None
    limit = max(1, min(request.args.get("limit", 50, type=int) or 50, 200))
    offset = max(0, request.args.get("offset", 0, type=int) or 0)

    relations, total = work_linking_service.list_work_relations(
        work_id=work_id,
        relation_type=relation_type,
        limit=limit,
        offset=offset,
    )
    return jsonify(
        {
            "success": True,
            "data": [work_linking_service.serialize_relation(r) for r in relations],
            "meta": {"total": total, "limit": limit, "offset": offset},
        }
    )


@admin_bp.route("/work-links/scan", methods=["POST"])
@require_auth
@require_permission(_DUPLICATE_WRITE_PERMISSION)
@limiter.limit("5 per minute")
def scan_work_links_endpoint() -> tuple[Response, int] | Response:
    """Trigger a cross-media Work link reconciliation scan."""
    guard = _reject_if_federation_head_work_link()
    if guard is not None:
        return guard

    try:
        payload = WorkLinkScanRequest.model_validate(request.get_json(silent=True) or {})
    except ValidationError as exc:
        return jsonify({"success": False, "error": str(exc), "code": 400}), 400

    try:
        report = work_linking_service.scan_cross_media_links(
            engine=payload.engine,
            threshold=payload.threshold,
            limit=payload.limit,
            dry_run=payload.dry_run,
            max_llm_calls=5,
            max_llm_seconds=12.0,
        )
    except work_linking_service.WorkLinkPrerequisiteError as exc:
        return jsonify({"success": False, "error": str(exc), "code": 409}), 409
    except work_linking_service.WorkLinkingError as exc:
        return jsonify({"success": False, "error": str(exc), "code": 400}), 400

    return jsonify(
        {
            "success": True,
            "data": {
                "works_scanned": report.works_scanned,
                "candidate_pairs": report.candidate_pairs,
                "llm_evaluations": report.llm_evaluations,
                "llm_failures": report.llm_failures,
                "below_threshold": report.below_threshold,
                "already_known": report.already_known,
                "created": report.created,
                "would_create": report.would_create,
                "dry_run": report.dry_run,
                "engine": report.engine,
            },
        }
    )


@admin_bp.route("/work-links/candidates/<int:candidate_id>/accept", methods=["POST"])
@require_auth
@require_permission(_DUPLICATE_WRITE_PERMISSION)
def accept_work_link_candidate_endpoint(candidate_id: int) -> tuple[Response, int] | Response:
    """Confirm a pending cross-media candidate into a WorkRelation (never merges)."""
    guard = _reject_if_federation_head_work_link()
    if guard is not None:
        return guard

    try:
        payload = WorkLinkAcceptRequest.model_validate(request.get_json(silent=True) or {})
    except ValidationError as exc:
        return jsonify({"success": False, "error": str(exc), "code": 400}), 400

    user = _get_current_user()
    try:
        candidate, relation = work_linking_service.accept_candidate(
            candidate_id,
            resolved_by_id=user.id if user else None,
            relation_type=payload.relation_type,
            source_work_id=payload.source_work_id,
            target_work_id=payload.target_work_id,
            notes=payload.notes,
        )
    except work_linking_service.WorkLinkNotFoundError as exc:
        return jsonify({"success": False, "error": str(exc), "code": 404}), 404
    except (work_linking_service.WorkLinkConflictError, work_linking_service.WorkLinkCycleError) as exc:
        db.session.rollback()
        return jsonify({"success": False, "error": str(exc), "code": 409}), 409
    except work_linking_service.WorkLinkingError as exc:
        db.session.rollback()
        return jsonify({"success": False, "error": str(exc), "code": 400}), 400

    return jsonify(
        {
            "success": True,
            "data": {
                "candidate": work_linking_service.serialize_candidate(candidate),
                "relation": work_linking_service.serialize_relation(relation),
            },
        }
    )


@admin_bp.route("/work-links/candidates/<int:candidate_id>/dismiss", methods=["POST"])
@require_auth
@require_permission(_DUPLICATE_WRITE_PERMISSION)
def dismiss_work_link_candidate_endpoint(candidate_id: int) -> tuple[Response, int] | Response:
    """Dismiss a cross-media Work link candidate so subsequent scans skip it."""
    guard = _reject_if_federation_head_work_link()
    if guard is not None:
        return guard

    user = _get_current_user()
    try:
        candidate = work_linking_service.dismiss_candidate(candidate_id, resolved_by_id=user.id if user else None)
    except work_linking_service.WorkLinkNotFoundError as exc:
        return jsonify({"success": False, "error": str(exc), "code": 404}), 404

    return jsonify({"success": True, "data": work_linking_service.serialize_candidate(candidate)})


@admin_bp.route("/work-links", methods=["POST"])
@require_auth
@require_permission(_DUPLICATE_WRITE_PERMISSION)
def create_work_link_endpoint() -> tuple[Response, int] | Response:
    """Manually link two Works with a controlled cross-media WorkRelation."""
    guard = _reject_if_federation_head_work_link()
    if guard is not None:
        return guard

    try:
        payload = WorkLinkCreateRequest.model_validate(request.get_json(silent=True) or {})
    except ValidationError as exc:
        return jsonify({"success": False, "error": str(exc), "code": 400}), 400

    user = _get_current_user()
    try:
        relation = work_linking_service.create_work_relation(
            source_work_id=payload.source_work_id,
            target_work_id=payload.target_work_id,
            relation_type=payload.relation_type,
            created_by_id=user.id if user else None,
            notes=payload.notes,
        )
    except work_linking_service.WorkLinkNotFoundError as exc:
        return jsonify({"success": False, "error": str(exc), "code": 404}), 404
    except (work_linking_service.WorkLinkConflictError, work_linking_service.WorkLinkCycleError) as exc:
        db.session.rollback()
        return jsonify({"success": False, "error": str(exc), "code": 409}), 409
    except work_linking_service.WorkLinkingError as exc:
        db.session.rollback()
        return jsonify({"success": False, "error": str(exc), "code": 400}), 400

    return jsonify({"success": True, "data": work_linking_service.serialize_relation(relation)}), 201


@admin_bp.route("/work-links/<int:relation_id>", methods=["DELETE"])
@require_auth
@require_permission(_DUPLICATE_WRITE_PERMISSION)
def delete_work_link_endpoint(relation_id: int) -> tuple[Response, int] | Response:
    """Delete a confirmed cross-media WorkRelation."""
    guard = _reject_if_federation_head_work_link()
    if guard is not None:
        return guard

    try:
        work_linking_service.delete_work_relation(relation_id)
    except work_linking_service.WorkLinkNotFoundError as exc:
        return jsonify({"success": False, "error": str(exc), "code": 404}), 404

    return jsonify({"success": True})


@admin_bp.route("/metadata-lake", methods=["GET"])
@api_bp.route("/admin/metadata-lake", methods=["GET"])
@require_auth
@require_permission(PermissionName.WRITE_METADATA)
def list_metadata_lake_snapshots() -> tuple[Response, int]:
    """List staged Metadata Lake snapshots using SQL-level LIMIT/OFFSET pagination (C160)."""
    from sqlalchemy import func, select

    from app.core.metadata_lake_service import normalize_identifier
    from app.db.core import RawMetadataSnapshot

    source = (request.args.get("source") or "").strip().lower()
    identifier = normalize_identifier(request.args.get("identifier"))
    include_payload = (request.args.get("include_payload") or "false").strip().lower() in {"1", "true", "yes"}

    try:
        limit = max(1, min(int(request.args.get("limit", 20)), 100))
    except (TypeError, ValueError):
        limit = 20
    try:
        offset = max(0, int(request.args.get("offset", 0)))
    except (TypeError, ValueError):
        offset = 0

    filters = []
    if source:
        filters.append(RawMetadataSnapshot.source == source)
    else:
        filters.append(RawMetadataSnapshot.source != "import_preview")
    if identifier:
        filters.append(RawMetadataSnapshot.identifier_norm == identifier)

    count_stmt = select(func.count(RawMetadataSnapshot.id))  # pylint: disable=not-callable
    list_stmt = select(RawMetadataSnapshot)
    if filters:
        count_stmt = count_stmt.where(*filters)
        list_stmt = list_stmt.where(*filters)

    total = int(db.session.execute(count_stmt).scalar() or 0)
    rows = db.session.execute(list_stmt.order_by(RawMetadataSnapshot.id.desc()).limit(limit).offset(offset)).scalars().all()

    return (
        jsonify(
            {
                "success": True,
                "data": {
                    "snapshots": [row.to_dict(include_payload=include_payload) for row in rows],
                    "total": total,
                    "limit": limit,
                    "offset": offset,
                },
                "error": None,
            }
        ),
        200,
    )


@admin_bp.route("/metadata-lake/<int:snapshot_id>/replay", methods=["POST"])
@api_bp.route("/admin/metadata-lake/<int:snapshot_id>/replay", methods=["POST"])
@require_auth
@require_permission(PermissionName.WRITE_METADATA)
def replay_metadata_lake_snapshot(snapshot_id: int) -> tuple[Response, int]:
    """Re-normalize a staged Metadata Lake snapshot offline without outbound HTTP requests (C160)."""
    head_guard = reject_if_federation_head_item_write()
    if head_guard is not None:
        return head_guard

    from app.core.metadata_lake_service import MetadataLakeService

    body = request.get_json(silent=True) or {}
    dry_run = bool(body.get("dry_run", False))

    try:
        summary = MetadataLakeService.replay_snapshot(snapshot_id, dry_run=dry_run)
    except LookupError as exc:
        return jsonify({"success": False, "data": None, "error": str(exc), "code": 404}), 404

    return jsonify({"success": True, "data": summary, "error": None}), 200


@admin_bp.route("/etl/plugins", methods=["GET"])
@api_bp.route("/admin/etl/plugins", methods=["GET"])
@require_auth
@admin_required
def list_etl_plugins() -> tuple[Response, int]:
    """List registered nightly ETL plugins, their config budgets, and latest run (C176)."""
    from sqlalchemy import func

    from app.core.etl_orchestrator import etl_registry, get_plugin_config
    from app.db.core import ETLPluginRun

    plugins = etl_registry.list_plugins()
    plugin_names = [plugin.name for plugin in plugins]
    latest_by_plugin: dict[str, ETLPluginRun] = {}
    if plugin_names:
        latest_ids_subq = (
            select(func.max(ETLPluginRun.id).label("max_id"))
            .where(ETLPluginRun.plugin_name.in_(plugin_names))
            .group_by(ETLPluginRun.plugin_name)
        )
        latest_rows = db.session.execute(select(ETLPluginRun).where(ETLPluginRun.id.in_(latest_ids_subq))).scalars().all()
        latest_by_plugin = {row.plugin_name: row for row in latest_rows}

    plugins_out: list[dict[str, Any]] = []
    for plugin in plugins:
        cfg = get_plugin_config(plugin.name)
        latest_run = latest_by_plugin.get(plugin.name)
        cfg["latest_run"] = latest_run.to_dict() if latest_run else None
        plugins_out.append(cfg)

    return jsonify({"success": True, "data": {"plugins": plugins_out}, "error": None}), 200


@admin_bp.route("/etl/plugins/<plugin_name>", methods=["PUT", "PATCH"])
@api_bp.route("/admin/etl/plugins/<plugin_name>", methods=["PUT", "PATCH"])
@require_auth
@admin_required
def update_etl_plugin(plugin_name: str) -> tuple[Response, int]:
    """Update per-plugin enabled flag, daily budget_minutes (1..240), or cooldown_days (C176)."""
    head_guard = reject_if_federation_head_item_write()
    if head_guard is not None:
        return head_guard

    from app.core.etl_orchestrator import update_plugin_config

    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return jsonify({"success": False, "data": None, "error": "Request body must be a JSON object"}), 400

    try:
        updated = update_plugin_config(
            plugin_name,
            enabled=body.get("enabled"),
            budget_minutes=body.get("budget_minutes"),
            cooldown_days=body.get("cooldown_days"),
        )
    except KeyError as exc:
        return jsonify({"success": False, "data": None, "error": str(exc)}), 404
    except ValueError as exc:
        return jsonify({"success": False, "data": None, "error": str(exc)}), 400

    return jsonify({"success": True, "data": updated, "error": None}), 200


@admin_bp.route("/etl/plugins/<plugin_name>/run", methods=["POST"])
@api_bp.route("/admin/etl/plugins/<plugin_name>/run", methods=["POST"])
@require_auth
@admin_required
def trigger_etl_plugin(plugin_name: str) -> tuple[Response, int]:
    """Trigger an individual ETL plugin run asynchronously via Celery (C176)."""
    head_guard = reject_if_federation_head_item_write()
    if head_guard is not None:
        return head_guard

    from app.core.etl_orchestrator import etl_registry
    from app.core.tasks import run_etl_plugin_task

    if etl_registry.get(plugin_name) is None:
        return jsonify({"success": False, "data": None, "error": f"Unknown ETL plugin: {plugin_name}"}), 404

    body = request.get_json(silent=True) or {}
    if not isinstance(body, dict):
        return jsonify({"success": False, "data": None, "error": "Request body must be a JSON object"}), 400

    dry_run = bool(body.get("dry_run", False))
    force = bool(body.get("force", False))
    raw_budget = body.get("budget_minutes")
    budget_seconds: float | None = None
    if raw_budget is not None:
        if isinstance(raw_budget, bool) or not isinstance(raw_budget, int) or raw_budget < 1 or raw_budget > 240:
            return jsonify({"success": False, "data": None, "error": "budget_minutes must be between 1 and 240"}), 400
        budget_seconds = float(raw_budget * 60)

    try:
        task = run_etl_plugin_task.delay(
            plugin_name,
            budget_seconds=budget_seconds,
            dry_run=dry_run,
            force=force,
        )
        return (
            jsonify(
                {
                    "success": True,
                    "data": {"task_id": task.id, "plugin_name": plugin_name, "status": "queued"},
                    "error": None,
                }
            ),
            202,
        )
    except (KombuError, RedisError, OSError, RuntimeError, ValueError, ConnectionError) as exc:
        current_app.logger.warning("Failed to enqueue ETL plugin %s: %s", plugin_name, exc)
        return jsonify({"success": False, "data": None, "error": "Failed to enqueue ETL plugin"}), 503


@admin_bp.route("/etl/runs", methods=["GET"])
@api_bp.route("/admin/etl/runs", methods=["GET"])
@require_auth
@admin_required
def list_etl_runs() -> tuple[Response, int]:
    """List SQL-paginated ETLPluginRun execution history (C176)."""
    from app.core.etl_orchestrator import list_etl_runs_paginated

    plugin_name = request.args.get("plugin_name", type=str)
    page = request.args.get("page", 1, type=int) or 1
    per_page = request.args.get("per_page", 20, type=int) or 20
    data = list_etl_runs_paginated(plugin_name=plugin_name, page=page, per_page=per_page)
    return jsonify({"success": True, "data": data, "error": None}), 200


@admin_bp.route("/covers/refetch-ai", methods=["POST"])
@api_bp.route("/admin/covers/refetch-ai", methods=["POST"])
@require_auth
@admin_required
def trigger_batch_cover_recheck() -> tuple[Response, int]:
    """Enqueue an async batch cover recheck job across missing/placeholder/AI covers (C165)."""
    import math

    from app.api.federation_guard import reject_if_federation_head_item_write
    from app.core.cache import cache
    from app.core.tasks import refetch_ai_covers_task

    head_guard = reject_if_federation_head_item_write()
    if head_guard is not None:
        return head_guard

    body = request.get_json(silent=True) or {}
    if not isinstance(body, dict):
        return jsonify({"success": False, "data": None, "error": "Request body must be a JSON object"}), 400

    raw_limit = body.get("limit")
    limit: int | None = None
    if raw_limit is not None:
        if isinstance(raw_limit, bool) or not isinstance(raw_limit, int) or raw_limit < 1 or raw_limit > 10000:
            return jsonify({"success": False, "data": None, "error": "limit must be between 1 and 10000"}), 400
        limit = raw_limit

    raw_budget = body.get("budget_seconds", 1800)
    if (
        isinstance(raw_budget, bool)
        or not isinstance(raw_budget, (int, float))
        or not math.isfinite(float(raw_budget))
        or raw_budget < 1
        or raw_budget > 14400
    ):
        return jsonify({"success": False, "data": None, "error": "budget_seconds must be between 1 and 14400"}), 400

    media_type = body.get("media_type")
    if media_type is not None and not isinstance(media_type, str):
        return jsonify({"success": False, "data": None, "error": "media_type must be a string"}), 400

    dry_run = bool(body.get("dry_run", False))
    force = bool(body.get("force", False))

    try:
        task = refetch_ai_covers_task.delay(
            limit=limit,
            budget_seconds=float(raw_budget),
            media_type=media_type,
            dry_run=dry_run,
            force=force,
        )
        cache.set(f"cover_recheck:task:{task.id}", True, timeout=86400)
        return jsonify({"success": True, "data": {"task_id": task.id, "status": "queued"}, "error": None}), 202
    except (KombuError, RedisError, OSError, RuntimeError, ValueError, ConnectionError) as exc:
        current_app.logger.warning("Failed to enqueue cover recheck: %s", exc)
        return jsonify({"success": False, "data": None, "error": "Failed to enqueue cover recheck"}), 503


@admin_bp.route("/covers/refetch-ai/<task_id>", methods=["GET"])
@api_bp.route("/admin/covers/refetch-ai/<task_id>", methods=["GET"])
@require_auth
@admin_required
def get_batch_cover_recheck_status(task_id: str) -> tuple[Response, int]:
    """Poll status of an async batch cover recheck Celery task (C165)."""
    from celery.result import AsyncResult

    from app.core.cache import cache

    if not cache.get(f"cover_recheck:task:{task_id}"):
        return jsonify({"success": False, "data": None, "error": "Cover recheck task not found"}), 404

    res = AsyncResult(task_id, app=celery)
    try:
        state = res.state
        result_val = res.result
    except (KombuError, RedisError, OSError, RuntimeError):
        return jsonify({"success": False, "data": None, "error": "Task queue unavailable"}), 503

    payload: dict[str, Any] = {"task_id": task_id, "status": state}
    if state == "SUCCESS" and isinstance(result_val, dict):
        payload["result"] = result_val
    elif state == "FAILURE":
        payload["error"] = "Cover recheck job failed"
    return jsonify({"success": True, "data": payload, "error": None}), 200


@admin_bp.route("/covers/refetch-ai/<task_id>/cancel", methods=["POST"])
@api_bp.route("/admin/covers/refetch-ai/<task_id>/cancel", methods=["POST"])
@require_auth
@admin_required
def cancel_batch_cover_recheck(task_id: str) -> tuple[Response, int]:
    """Revoke a running or queued batch cover recheck Celery task (C165)."""
    from app.core.cache import cache

    if not cache.get(f"cover_recheck:task:{task_id}"):
        return jsonify({"success": False, "data": None, "error": "Cover recheck task not found"}), 404

    try:
        celery.control.revoke(task_id, terminate=False)
    except (KombuError, RedisError, OSError, RuntimeError):
        return jsonify({"success": False, "data": None, "error": "Task queue unavailable"}), 503
    return jsonify({"success": True, "data": {"task_id": task_id, "status": "revoked"}, "error": None}), 200
