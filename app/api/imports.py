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
"""External collection import endpoints (Goodreads CSV & Discogs CSV/API, C161)."""

from __future__ import annotations

from flask import Response, g, jsonify, request
from kombu.exceptions import KombuError
from redis.exceptions import RedisError

from app.api.core import api_bp
from app.api.decorators import require_auth, require_permission
from app.api.federation_guard import reject_if_federation_head_item_write
from app.core.cache import cache
from app.core.celery_app import celery
from app.core.import_service import (
    MAX_IMPORT_BYTES,
    ExternalImportUpstreamError,
    fetch_discogs_user_collection,
    get_cached_preview,
    parse_discogs_csv,
    parse_goodreads_csv,
    preview_import_rows,
)
from app.core.permissions import PermissionName
from app.core.tasks import import_external_collection_task


@api_bp.route("/imports/preview", methods=["POST"])
@require_auth
@require_permission(PermissionName.WRITE_ITEM)
def preview_external_import() -> tuple[Response, int]:
    """Parse and classify a Goodreads CSV or Discogs CSV/API import without writing DB rows."""
    source = ""
    skip_owned = True
    import_to_read_as_wishlist = True
    csv_text: str | None = None
    discogs_username: str | None = None
    discogs_token: str | None = None

    if request.files and "file" in request.files:
        upload = request.files["file"]
        raw_bytes = upload.read(MAX_IMPORT_BYTES + 1)
        if len(raw_bytes) > MAX_IMPORT_BYTES:
            return jsonify({"success": False, "data": None, "error": "CSV upload exceeds 10 MB limit", "code": 413}), 413
        csv_text = raw_bytes.decode("utf-8", errors="replace")
        source = (request.form.get("source") or "goodreads_csv").strip().lower()
        skip_owned = (request.form.get("skip_owned") or "true").strip().lower() in {"1", "true", "yes"}
        import_to_read_as_wishlist = (request.form.get("import_to_read_as_wishlist") or "true").strip().lower() in {
            "1",
            "true",
            "yes",
        }
    else:
        body = request.get_json(silent=True) or {}
        source = str(body.get("source") or "goodreads_csv").strip().lower()
        skip_owned = bool(body.get("skip_owned", True))
        import_to_read_as_wishlist = bool(body.get("import_to_read_as_wishlist", True))
        csv_text = body.get("csv_content")
        discogs_username = body.get("username")
        discogs_token = body.get("token")

    try:
        if source == "goodreads_csv":
            if not csv_text:
                return jsonify({"success": False, "data": None, "error": "CSV file or csv_content is required", "code": 400}), 400
            rows = parse_goodreads_csv(csv_text)
        elif source == "discogs_csv":
            if not csv_text:
                return jsonify({"success": False, "data": None, "error": "CSV file or csv_content is required", "code": 400}), 400
            rows = parse_discogs_csv(csv_text)
        elif source == "discogs_api":
            if not discogs_username:
                return jsonify({"success": False, "data": None, "error": "Discogs username is required", "code": 400}), 400
            rows = fetch_discogs_user_collection(discogs_username, token=discogs_token)
        else:
            return jsonify({"success": False, "data": None, "error": f"Unsupported import source: {source}", "code": 400}), 400
    except ExternalImportUpstreamError as exc:
        return jsonify({"success": False, "data": None, "error": str(exc), "code": exc.status_code}), exc.status_code
    except ValueError as exc:
        status_code = 413 if "10 MB" in str(exc) else 400
        return jsonify({"success": False, "data": None, "error": str(exc), "code": status_code}), status_code

    preview_data = preview_import_rows(
        g.user_id,
        source,
        rows,
        skip_owned=skip_owned,
        import_to_read_as_wishlist=import_to_read_as_wishlist,
    )
    return jsonify({"success": True, "data": preview_data, "error": None}), 200


@api_bp.route("/imports/commit", methods=["POST"])
@require_auth
@require_permission(PermissionName.WRITE_ITEM)
def commit_external_import() -> tuple[Response, int]:
    """Enqueue async Celery task to commit a previously previewed collection import."""
    body = request.get_json(silent=True) or {}
    preview_id = str(body.get("preview_id") or "").strip()
    if not preview_id:
        return jsonify({"success": False, "data": None, "error": "preview_id is required", "code": 400}), 400

    cached = get_cached_preview(g.user_id, preview_id)
    if not cached:
        return jsonify({"success": False, "data": None, "error": "Import preview expired or not found", "code": 404}), 404

    head_guard = reject_if_federation_head_item_write()
    if head_guard is not None:
        return head_guard

    visibility = str(body.get("visibility") or "private").strip().lower()
    skip_owned = bool(body.get("skip_owned", cached.get("skip_owned", True)))
    import_to_read_as_wishlist = bool(body.get("import_to_read_as_wishlist", cached.get("import_to_read_as_wishlist", True)))

    try:
        task = import_external_collection_task.delay(
            user_id=str(g.user_id),
            preview_id=preview_id,
            visibility=visibility,
            skip_owned=skip_owned,
            import_to_read_as_wishlist=import_to_read_as_wishlist,
        )
        task_id = str(task.id)
        cache.set(f"import:task_owner:{task_id}", str(g.user_id), timeout=86400)
    except (KombuError, RedisError, OSError, RuntimeError, ConnectionError):
        return (
            jsonify(
                {
                    "success": False,
                    "data": None,
                    "error": "Task queue unavailable; collection import could not be scheduled",
                    "code": 503,
                }
            ),
            503,
        )

    return (
        jsonify(
            {
                "success": True,
                "data": {"task_id": task_id, "preview_id": preview_id, "status": "pending"},
                "error": None,
            }
        ),
        202,
    )


@api_bp.route("/imports/tasks/<string:task_id>", methods=["GET"])
@require_auth
@require_permission(PermissionName.WRITE_ITEM)
def get_import_task_status(task_id: str) -> tuple[Response, int]:
    """Poll status and progress of an async collection import task."""
    from celery.result import AsyncResult

    async_res = AsyncResult(task_id, app=celery)
    try:
        state = async_res.state
        info = async_res.info if isinstance(async_res.info, dict) else {}
        result_dict = async_res.result if isinstance(async_res.result, dict) else {}
    except (KombuError, RedisError, OSError, RuntimeError):
        return (
            jsonify(
                {
                    "success": False,
                    "data": None,
                    "error": "Task queue unavailable; import task status cannot be checked",
                    "code": 503,
                }
            ),
            503,
        )

    expected_owner = cache.get(f"import:task_owner:{task_id}")
    meta_owner = info.get("owner_id") or result_dict.get("owner_id")
    owner_str = str(expected_owner or meta_owner or "").strip()
    if not owner_str or owner_str != str(g.user_id):
        return jsonify({"success": False, "data": None, "error": "Import task not found", "code": 404}), 404

    if state == "SUCCESS" and result_dict:
        clean_result = {k: v for k, v in result_dict.items() if k != "owner_id"}
        result_error = clean_result.get("error")
        if clean_result.get("status") == "expired" or result_error:
            return (
                jsonify(
                    {
                        "success": False,
                        "data": {"task_id": task_id, "state": state, **clean_result},
                        "error": result_error or "Import task failed",
                    }
                ),
                200,
            )
        return jsonify({"success": True, "data": {"task_id": task_id, "state": state, **clean_result}, "error": None}), 200
    if state == "FAILURE":
        return jsonify({"success": False, "data": {"task_id": task_id, "state": state}, "error": "Import task failed"}), 200

    return (
        jsonify(
            {
                "success": True,
                "data": {
                    "task_id": task_id,
                    "state": state,
                    "status": "processing" if state in ("STARTED", "PROGRESS") else "pending",
                    "processed": info.get("processed", 0),
                    "total": info.get("total", 0),
                    "percentage": info.get("percentage", 0.0),
                },
                "error": None,
            }
        ),
        200,
    )
