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
"""Centralized task management using Celery.

Preserves the public API (submit_task, get_task_result) while using
Redis as a distributed broker to support multi-process Gunicorn scaling.
"""

import json
import logging
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import requests
from celery.result import AsyncResult
from redis.exceptions import RedisError
from sqlalchemy import select
from sqlalchemy.exc import DBAPIError, SQLAlchemyError

from app.core.celery_app import celery
from app.core.mail_service import MailDeliveryError

logger = logging.getLogger(__name__)


# Legacy mapping for task status consistency
# Celery -> iqoqo
STATUS_MAP = {
    "PENDING": "pending",
    "STARTED": "processing",
    "RETRY": "processing",
    "SUCCESS": "completed",
    "FAILURE": "failed",
}


@celery.task(bind=True)
def _task_wrapper(self, func_path: str, *args, user_id=None, **kwargs):
    """Wraps target functions for Celery execution.

    Args:
        func_path: Full dotted path to the function to execute (e.g. 'app.utils.vision.extract_metadata')
    """
    # Import function dynamically to avoid circular dependencies in worker
    import importlib

    module_path, func_name = func_path.rsplit(".", 1)
    module = importlib.import_module(module_path)
    func = getattr(module, func_name)

    # Store user_id in task metadata for ownership verification
    self.update_state(state="STARTED", meta={"user_id": user_id})

    try:
        result = func(*args, **kwargs)
        return {"result": result, "user_id": user_id}
    except Exception as e:
        logger.exception(f"Task {self.request.id} failed")
        raise e


def submit_task(func: Callable, *args, user_id: str | None = None, queue: str | None = None, **kwargs) -> str | None:
    """
    Submit a background task to the Celery queue.

    Args:
        func: The callable to execute in the background.
        *args, **kwargs: Arguments to pass to the callable.
        user_id: Optional user ID for ownership tracking.
        queue: Optional target Celery queue (e.g. 'federation').

    Returns:
        str | None: A unique task_id to poll for the result, or None if the queue
            is unavailable (e.g. Redis is down). Callers must handle None gracefully.
    """
    # Convert function to dotted path for Celery serialization
    func_path = f"{func.__module__}.{func.__name__}"
    target_queue = queue or ("federation" if func_path.startswith("app.core.federation_tasks") else None)
    try:
        # retry=False prevents blocking the gunicorn worker for ~20 s when Redis is
        # unreachable (Celery default: 20 retries × 1 s each before raising).
        apply_kwargs: dict[str, Any] = {
            "args": (func_path,) + tuple(args),
            "kwargs": {"user_id": user_id, **kwargs},
            "retry": False,
        }
        if target_queue:
            apply_kwargs["queue"] = target_queue
        result = _task_wrapper.apply_async(**apply_kwargs)
        if user_id is not None:
            try:
                from app.core.cache import cache

                cache.set(f"task_owner:{result.id}", str(user_id), timeout=3600)
            except Exception:
                pass
        return str(result.id)
    except Exception as exc:
        logger.warning("Background task queue unavailable for %s: %s", func.__name__, exc)
        return None


def get_task_result(task_id: str, user_id: str | None = None) -> dict | None:
    """
    Retrieve the current status or result of a background task from Redis.

    Args:
        task_id: The task ID to retrieve.
        user_id: Optional user ID to verify ownership.

    Returns:
        dict | None: Task result if found and owned by user, None otherwise.
    """
    res = AsyncResult(task_id, app=celery)

    # Basic state mapping
    status = STATUS_MAP.get(res.state, "pending")

    # In Celery, result can contain either the return value (on success)
    # or the exception (on failure), or custom meta (if STARTED).
    result_val = res.result

    # Ownership check
    task_user_id = None
    actual_result = None
    error_msg = None

    if res.state == "STARTED":
        task_user_id = result_val.get("user_id") if isinstance(result_val, dict) else None
    elif res.state == "SUCCESS":
        task_user_id = result_val.get("user_id") if isinstance(result_val, dict) else None
        actual_result = result_val.get("result") if isinstance(result_val, dict) else result_val
    elif res.state == "FAILURE":
        # Failure result is usually the Exception object
        error_msg = str(result_val)
        # We might not have ownership info here if it failed early,
        # but the worker tries to store it in update_state before failure
        if hasattr(res, "info") and isinstance(res.info, dict):
            task_user_id = res.info.get("user_id")

    # Verify ownership if user_id is provided (fail closed on missing or mismatched owner)
    if user_id is not None:
        if task_user_id is None:
            try:
                from app.core.cache import cache

                cached_owner = cache.get(f"task_owner:{task_id}")
                if cached_owner is not None:
                    task_user_id = str(cached_owner)
            except Exception:
                pass
        if task_user_id is None:
            if res.state in ("STARTED", "SUCCESS", "FAILURE"):
                return None
        elif str(task_user_id) != str(user_id):
            return None

    # Construct response matching legacy iqoqo format
    output = {"status": status, "user_id": task_user_id}
    if res.state == "SUCCESS":
        output["result"] = actual_result
    elif actual_result is not None:
        output["result"] = actual_result

    if error_msg:
        output["error"] = error_msg

    return output


def shutdown_executor() -> None:
    """No-op for Celery migration."""
    pass


@celery.task(name="app.core.tasks.refresh_taxonomies_cache")
def refresh_taxonomies_cache() -> dict[str, Any]:
    """Precomputes and materializes global library taxonomy facet trees into Redis cache."""
    from app.api.taxonomies import extract_taxonomies_data
    from app.core.cache import cache

    data = extract_taxonomies_data(scope="global")
    payload = {"success": True, "data": data}
    cache_key = "taxonomies:global:/api/taxonomies?"
    cache.set(cache_key, payload, timeout=3600)
    cache.set("taxonomies:global:anon:/api/taxonomies?", payload, timeout=3600)
    return {"status": "refreshed", "data": data}


@celery.task(
    bind=True,
    name="app.core.tasks.send_account_email_task",
    autoretry_for=(MailDeliveryError,),
    retry_backoff=True,
    retry_backoff_max=600,
    retry_jitter=True,
    max_retries=5,
    soft_time_limit=60,
    time_limit=90,
)
def send_account_email_task(self, recipient: str, subject: str, body_text: str) -> dict[str, Any]:
    """Deliver a pre-rendered account-lifecycle email off the request path.

    Used for notices whose send must not be able to affect the outcome of the
    operation that produced them -- above all the post-deletion notice, which is
    sent after the account is already gone.  There, a relay outage has to
    degrade into "the notice arrives late", never into "the deletion is
    reported as failed", so the send is queued and retried rather than awaited.

    Retries cover :class:`~app.core.mail_service.MailDeliveryError` only.  A
    :class:`~app.core.mail_service.MailConfigurationError` is not retried:
    nothing about waiting will make ``MAIL_HOST`` appear, and retrying it would
    burn five attempts and delay the useful log line that names the missing key.

    The body is passed as already-rendered text rather than as a template name,
    so a retry sends exactly what the first attempt would have.  It carries no
    token for the same reason the completion notice does: a queued message
    sitting in Redis is data at rest, and a single-use credential should not
    outlive the request that minted it.

    Args:
        recipient: Destination address.
        subject: Rendered subject line.
        body_text: Rendered ``text/plain`` body.

    Returns:
        A summary dict, safe to inspect in the task result backend.
    """
    from app.core.mail_service import get_mail_service

    get_mail_service().send(recipient=recipient, subject=subject, body_text=body_text)
    return {"status": "sent", "subject": subject}


@celery.task(name="app.core.tasks.purge_expired_account_tokens")
def purge_expired_account_tokens() -> dict[str, Any]:
    """Remove expired account-lifecycle tokens on a schedule.

    Issuance already purges, so this is belt-and-braces for an instance where
    nobody ever requests a second token.  Kept as a task rather than an
    APScheduler job so it runs on the worker that already has the database
    connections, instead of on a scheduler thread that has to open its own.
    """
    from app.core.account_lifecycle import purge_expired_tokens

    removed = purge_expired_tokens()
    if removed:
        logger.info("Purged %d expired account-lifecycle token(s)", removed)
    return {"status": "purged", "removed": removed}


@celery.task(
    bind=True,
    name="app.core.tasks.link_manifestation_lod_task",
    autoretry_for=(requests.RequestException,),
    retry_backoff=True,
    retry_backoff_max=300,
    max_retries=3,
    soft_time_limit=60,
    time_limit=90,
)
def link_manifestation_lod_task(self, manifestation_id: int) -> dict[str, Any]:
    """Resolve and persist Linked Open Data links for a single manifestation asynchronously."""
    from flask import has_app_context

    if not has_app_context():
        from app.core.celery_app import ContextTask

        with ContextTask.get_app().app_context():
            return self.run(manifestation_id=manifestation_id)

    from app.core.lod_linking_service import get_manifestation_semantic_links_dict, resolve_manifestation_links

    try:
        self.update_state(state="STARTED", meta={"manifestation_id": manifestation_id})
    except (ValueError, AttributeError):
        pass
    links = resolve_manifestation_links(manifestation_id)
    summary = get_manifestation_semantic_links_dict(manifestation_id)
    return {
        "status": "completed",
        "manifestation_id": manifestation_id,
        "resolved_count": len(links),
        "summary": summary,
    }


LOD_ACTIVE_TASK_CACHE_KEY = "lod:active_task_id"
LOD_ACTIVE_TASK_META_PREFIX = "lod:active_task_meta:"
LOD_LAST_STALE_SUMMARY_KEY = "lod:last_stale_summary"
DEFAULT_LOD_PENDING_GRACE_SECONDS = 120
DEFAULT_LOD_HEARTBEAT_TIMEOUT_SECONDS = 180

_STALE_REASON_MESSAGES: dict[str, str] = {
    "result_expired": "Previous LOD reconciliation task expired in the queue backend before completion.",
    "pending_timeout": "LOD reconciliation task stayed queued past the startup grace window without a worker heartbeat.",
    "heartbeat_timeout": "LOD reconciliation worker stopped reporting heartbeats (task timed out or worker restarted).",
    "missing_metadata_expired": "Cleared orphaned LOD reconciliation lock missing active heartbeat metadata.",
    "task_not_found_expired": "Referenced LOD reconciliation task is no longer active or its status expired.",
}


def _parse_utc_iso(raw_ts: Any) -> datetime | None:
    """Parse an ISO-8601 timestamp string into a timezone-aware UTC datetime."""
    if not raw_ts or not isinstance(raw_ts, str):
        return None
    try:
        parsed = datetime.fromisoformat(raw_ts.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
        return parsed.astimezone(UTC)
    except ValueError:
        return None


def _default_lod_counts() -> dict[str, int]:
    """Return baseline per-authority counter map."""
    return {"dbpedia": 0, "geonames": 0, "wordnet": 0}


_CACHE_ERRORS = (RedisError, OSError, RuntimeError, ValueError, TypeError, AttributeError)
_DB_ERRORS = (SQLAlchemyError, DBAPIError, RuntimeError, json.JSONDecodeError, TypeError, ValueError, AttributeError)


def record_lod_task_dispatched(task_id: str) -> dict[str, Any]:
    """Persist dispatch timestamp and active lock pointers for a newly queued batch LOD task."""
    from app.core.cache import cache
    from app.db.models import InstanceSettings

    now_iso = datetime.now(UTC).isoformat()
    meta: dict[str, Any] = {
        "task_id": task_id,
        "dispatched_at": now_iso,
        "last_heartbeat": None,
        "last_processed": 0,
        "total": 0,
        "total_resolved": 0,
        "counts": _default_lod_counts(),
        "recent_logs": [],
    }
    try:
        cache.set(LOD_ACTIVE_TASK_CACHE_KEY, task_id, timeout=86400)
        cache.set(f"{LOD_ACTIVE_TASK_META_PREFIX}{task_id}", meta, timeout=86400)
        cache.delete(LOD_LAST_STALE_SUMMARY_KEY)
    except _CACHE_ERRORS as exc:
        logger.debug("Unable to persist LOD task dispatch state to cache for %s: %s", task_id, exc)
    try:
        InstanceSettings.set_value("ACTIVE_LOD_TASK_ID", task_id)
        InstanceSettings.set_value("ACTIVE_LOD_TASK_META", json.dumps(meta))
    except _DB_ERRORS as exc:
        logger.debug("Unable to persist LOD task dispatch state to InstanceSettings for %s: %s", task_id, exc)
    return meta


def get_lod_task_meta(task_id: str) -> dict[str, Any] | None:
    """Load persisted dispatch/heartbeat metadata for a batch LOD task."""
    from app.core.cache import cache
    from app.db.models import InstanceSettings

    try:
        cached = cache.get(f"{LOD_ACTIVE_TASK_META_PREFIX}{task_id}")
        if isinstance(cached, dict):
            return dict(cached)
    except _CACHE_ERRORS as exc:
        logger.debug("Unable to load LOD task metadata from cache for %s: %s", task_id, exc)

    try:
        raw_db = InstanceSettings.get_value("ACTIVE_LOD_TASK_META")
        if raw_db:
            parsed = json.loads(raw_db) if isinstance(raw_db, str) else raw_db
            if isinstance(parsed, dict) and str(parsed.get("task_id", "")) == str(task_id):
                return dict(parsed)
    except _DB_ERRORS as exc:
        logger.debug("Unable to load LOD task metadata from InstanceSettings for %s: %s", task_id, exc)

    return None


def update_lod_task_heartbeat(
    task_id: str,
    *,
    processed: int,
    total: int,
    total_resolved: int,
    counts: dict[str, int],
    recent_logs: list[dict[str, Any]],
) -> dict[str, Any]:
    """Update rolling worker heartbeat and progress snapshot for an executing batch LOD task."""
    from app.core.cache import cache

    existing = get_lod_task_meta(task_id) or {}
    now_iso = datetime.now(UTC).isoformat()
    meta: dict[str, Any] = {
        "task_id": task_id,
        "dispatched_at": existing.get("dispatched_at") or now_iso,
        "last_heartbeat": now_iso,
        "last_processed": processed,
        "total": total,
        "total_resolved": total_resolved,
        "counts": dict(counts),
        "recent_logs": list(recent_logs),
    }
    try:
        cache.set(f"{LOD_ACTIVE_TASK_META_PREFIX}{task_id}", meta, timeout=86400)
    except _CACHE_ERRORS as exc:
        logger.debug("Unable to update LOD task heartbeat for %s: %s", task_id, exc)
    return meta


def clear_lod_active_task(task_id: str | None = None, *, clear_stale_summary: bool = False) -> None:
    """Clear active batch LOD task cache/DB locks and optional diagnostic stale summary."""
    from app.core.cache import cache
    from app.db.models import InstanceSettings

    target_id = task_id
    if target_id is None:
        try:
            target_id = cache.get(LOD_ACTIVE_TASK_CACHE_KEY) or InstanceSettings.get_value("ACTIVE_LOD_TASK_ID")
        except (*_CACHE_ERRORS, *_DB_ERRORS):
            target_id = None

    try:
        if task_id is None or cache.get(LOD_ACTIVE_TASK_CACHE_KEY) == task_id:
            cache.delete(LOD_ACTIVE_TASK_CACHE_KEY)
        if target_id:
            cache.delete(f"{LOD_ACTIVE_TASK_META_PREFIX}{target_id}")
        if clear_stale_summary:
            cache.delete(LOD_LAST_STALE_SUMMARY_KEY)
    except _CACHE_ERRORS as exc:
        logger.debug("Unable to clear active LOD task from cache for %s: %s", target_id, exc)

    try:
        active_db = InstanceSettings.get_value("ACTIVE_LOD_TASK_ID")
        if task_id is None or active_db == task_id:
            InstanceSettings.set_value("ACTIVE_LOD_TASK_ID", None)
            InstanceSettings.set_value("ACTIVE_LOD_TASK_META", None)
    except _DB_ERRORS as exc:
        logger.debug("Unable to clear active LOD task from InstanceSettings for %s: %s", target_id, exc)


def detect_and_expire_stale_lod_task(
    task_id: str,
    state: str,
    task_info: dict[str, Any] | None = None,
    *,
    is_active_pointer: bool = False,
) -> dict[str, Any] | None:
    """Detect expired PENDING or stalled STARTED/PROGRESS LOD tasks and expire them cleanly."""
    if state not in ("PENDING", "STARTED", "PROGRESS"):
        return None

    from app.core.cache import cache
    from app.core.config_service import ConfigService

    try:
        existing_stale = cache.get(LOD_LAST_STALE_SUMMARY_KEY)
        if isinstance(existing_stale, dict) and str(existing_stale.get("task_id", "")) == str(task_id):
            clear_lod_active_task(task_id)
            return dict(existing_stale)
    except _CACHE_ERRORS as exc:
        logger.debug("Unable to read stale LOD summary from cache for %s: %s", task_id, exc)

    pending_grace = max(0, ConfigService.get_int("LOD_PENDING_GRACE_SECONDS", DEFAULT_LOD_PENDING_GRACE_SECONDS))
    heartbeat_timeout = max(0, ConfigService.get_int("LOD_HEARTBEAT_TIMEOUT_SECONDS", DEFAULT_LOD_HEARTBEAT_TIMEOUT_SECONDS))
    meta = get_lod_task_meta(task_id)
    now = datetime.now(UTC)

    stale_reason: str | None = None
    if state == "PENDING":
        if meta is not None:
            if meta.get("last_heartbeat"):
                stale_reason = "result_expired"
            else:
                dispatched_dt = _parse_utc_iso(meta.get("dispatched_at"))
                if dispatched_dt is None or (now - dispatched_dt).total_seconds() > pending_grace:
                    stale_reason = "pending_timeout"
        else:
            stale_reason = "missing_metadata_expired" if is_active_pointer else "task_not_found_expired"
    elif meta is not None:
        ref_dt = _parse_utc_iso(meta.get("last_heartbeat") or meta.get("dispatched_at"))
        if ref_dt is not None and (now - ref_dt).total_seconds() > heartbeat_timeout:
            stale_reason = "heartbeat_timeout"

    if stale_reason is None:
        return None

    info = task_info if isinstance(task_info, dict) else {}
    meta_dict = meta or {}
    total = int(info.get("total") or meta_dict.get("total") or 0)
    processed = max(int(info.get("processed") or 0), int(meta_dict.get("last_processed") or 0))
    total_resolved = max(int(info.get("total_resolved") or 0), int(meta_dict.get("total_resolved") or 0))
    percentage = round((processed / total) * 100, 1) if total > 0 else float(info.get("percentage") or 0.0)
    counts = info.get("counts") or meta_dict.get("counts") or _default_lod_counts()
    recent_logs = info.get("recent_logs") or meta_dict.get("recent_logs") or []

    summary: dict[str, Any] = {
        "task_id": task_id,
        "status": "stale_expired",
        "state": state,
        "stale_reason": stale_reason,
        "dispatched_at": meta_dict.get("dispatched_at"),
        "last_heartbeat": meta_dict.get("last_heartbeat"),
        "expired_at": now.isoformat(),
        "percentage": percentage,
        "total": total,
        "processed": processed,
        "total_resolved": total_resolved,
        "counts": dict(counts) if isinstance(counts, dict) else _default_lod_counts(),
        "recent_logs": list(recent_logs) if isinstance(recent_logs, list) else [],
        "error": _STALE_REASON_MESSAGES.get(stale_reason, "LOD reconciliation task expired."),
    }

    clear_lod_active_task(task_id)
    try:
        cache.set(LOD_LAST_STALE_SUMMARY_KEY, summary, timeout=3600)
    except _CACHE_ERRORS as exc:
        logger.debug("Unable to persist stale LOD summary for %s: %s", task_id, exc)
    return summary


@celery.task(
    bind=True,
    name="app.core.tasks.batch_link_catalog_lod_task",
    soft_time_limit=300,
    time_limit=360,
)
def batch_link_catalog_lod_task(
    self,
    manifestation_ids: list[int] | None = None,
    unlinked_only: bool = False,
    chunk_size: int = 10,
    throttle_delay: float = 0.5,
) -> dict[str, Any]:
    """Batch reconcile Linked Open Data links for multiple catalog manifestations with chunking and throttling."""
    from flask import has_app_context

    if not has_app_context():
        from app.core.celery_app import ContextTask

        with ContextTask.get_app().app_context():
            return self.run(
                manifestation_ids=manifestation_ids,
                unlinked_only=unlinked_only,
                chunk_size=chunk_size,
                throttle_delay=throttle_delay,
            )

    from app.core.cache import cache
    from app.core.lod_linking_service import preload_contributor_work_titles, resolve_manifestation_links
    from app.db import db
    from app.db.core import Expression, Manifestation, SemanticLink
    from app.db.models import InstanceSettings

    task_id = getattr(self.request, "id", None) if hasattr(self, "request") else None
    if task_id:
        if get_lod_task_meta(task_id) is None:
            record_lod_task_dispatched(task_id)
        else:
            try:
                cache.set(LOD_ACTIVE_TASK_CACHE_KEY, task_id, timeout=86400)
                InstanceSettings.set_value("ACTIVE_LOD_TASK_ID", task_id)
            except Exception:  # pylint: disable=broad-except
                pass

    try:
        if manifestation_ids is None:
            query = select(Manifestation.id)
            if unlinked_only:
                manif_subq = select(1).where(
                    SemanticLink.entity_type == "manifestation",
                    SemanticLink.entity_id == Manifestation.id,
                    SemanticLink.status == "accepted",
                )
                work_subq = (
                    select(1)
                    .select_from(Expression)
                    .where(
                        Expression.id == Manifestation.expression_id,
                        SemanticLink.entity_type == "work",
                        SemanticLink.entity_id == Expression.work_id,
                        SemanticLink.status == "accepted",
                    )
                )
                query = query.where(~manif_subq.exists()).where(~work_subq.exists())
            manifestation_ids = list(db.session.execute(query).scalars().all())
        elif unlinked_only and manifestation_ids:
            manif_linked = set(
                db.session.execute(
                    select(SemanticLink.entity_id).where(
                        SemanticLink.entity_type == "manifestation",
                        SemanticLink.entity_id.in_(manifestation_ids),
                        SemanticLink.status == "accepted",
                    )
                )
                .scalars()
                .all()
            )
            # Also find works linked to these manifestations via expression
            manif_work_map = dict(
                db.session.execute(
                    select(Manifestation.id, Expression.work_id)
                    .join(Expression, Manifestation.expression_id == Expression.id)
                    .where(
                        Manifestation.id.in_(manifestation_ids),
                        Expression.work_id.isnot(None),
                    )
                ).all()
            )
            work_ids = list({w for w in manif_work_map.values() if w})
            linked_work_ids = (
                set(
                    db.session.execute(
                        select(SemanticLink.entity_id).where(
                            SemanticLink.entity_type == "work",
                            SemanticLink.entity_id.in_(work_ids),
                            SemanticLink.status == "accepted",
                        )
                    )
                    .scalars()
                    .all()
                )
                if work_ids
                else set()
            )
            manifestation_ids = [
                mid for mid in manifestation_ids if mid not in manif_linked and manif_work_map.get(mid) not in linked_work_ids
            ]

        total = len(manifestation_ids)
        counts: dict[str, int] = {"dbpedia": 0, "geonames": 0, "wordnet": 0}
        recent_logs: list[dict[str, Any]] = []

        if total == 0:
            return {
                "status": "completed",
                "total": 0,
                "processed": 0,
                "percentage": 100.0,
                "total_resolved": 0,
                "counts": counts,
                "recent_logs": [],
            }

        try:
            self.update_state(
                state="STARTED",
                meta={
                    "total": total,
                    "processed": 0,
                    "percentage": 0.0,
                    "total_resolved": 0,
                    "counts": counts,
                    "recent_logs": [],
                },
            )
        except (ValueError, AttributeError):
            pass

        if task_id:
            update_lod_task_heartbeat(
                task_id,
                processed=0,
                total=total,
                total_resolved=0,
                counts=counts,
                recent_logs=[],
            )

        processed = 0
        total_resolved = 0

        for i in range(0, total, chunk_size):
            chunk = manifestation_ids[i : i + chunk_size]
            preloaded_titles = preload_contributor_work_titles(chunk)
            for mid in chunk:
                # Check for cancellation: only cancel if explicitly requested for this task
                # or if another task has been explicitly activated in cache or DB.
                is_cancelled = False
                if task_id:
                    if cache.get(f"lod:cancel_task:{task_id}"):
                        is_cancelled = True
                    else:
                        active_cache = cache.get(LOD_ACTIVE_TASK_CACHE_KEY)
                        active_db = InstanceSettings.get_value("ACTIVE_LOD_TASK_ID")
                        if (active_cache and str(active_cache) != str(task_id)) or (active_db and str(active_db) != str(task_id)):
                            is_cancelled = True

                if is_cancelled:
                    logger.info("Batch LOD reconciliation task %s cancelled by user request", task_id)
                    percentage = round((processed / total) * 100, 1) if total > 0 else 0.0
                    return {
                        "status": "cancelled",
                        "total": total,
                        "processed": processed,
                        "percentage": percentage,
                        "total_resolved": total_resolved,
                        "counts": counts,
                        "recent_logs": list(recent_logs),
                    }

                item_title = f"Manifestation #{mid}"
                try:
                    manif = db.session.get(Manifestation, mid)
                    if manif and manif.title:
                        item_title = manif.title
                except Exception:  # pylint: disable=broad-except
                    pass

                try:
                    is_fast = throttle_delay <= 0.2
                    if preloaded_titles:
                        links = resolve_manifestation_links(
                            mid,
                            fast_mode=is_fast,
                            preloaded_contributor_titles=preloaded_titles,
                        )
                    else:
                        links = resolve_manifestation_links(mid, fast_mode=is_fast)
                    total_resolved += len(links)
                    for link in links:
                        auth = (link.authority or "").lower()
                        counts[auth] = counts.get(auth, 0) + 1

                    log_entry = {
                        "timestamp": datetime.now(UTC).isoformat(),
                        "manifestation_id": mid,
                        "title": item_title,
                        "status": "success" if links else "skipped",
                        "links_added": len(links),
                        "authorities": list({link.authority for link in links}),
                        "error": None,
                    }
                except Exception as exc:  # pylint: disable=broad-except
                    logger.warning("Batch LOD resolution failed for manifestation %d: %s", mid, exc)
                    log_entry = {
                        "timestamp": datetime.now(UTC).isoformat(),
                        "manifestation_id": mid,
                        "title": item_title,
                        "status": "error",
                        "links_added": 0,
                        "authorities": [],
                        "error": str(exc),
                    }

                processed += 1
                recent_logs.append(log_entry)
                if len(recent_logs) > 50:
                    recent_logs.pop(0)

                percentage = round((processed / total) * 100, 1)
                try:
                    self.update_state(
                        state="PROGRESS",
                        meta={
                            "total": total,
                            "processed": processed,
                            "percentage": percentage,
                            "total_resolved": total_resolved,
                            "counts": counts,
                            "recent_logs": list(recent_logs),
                        },
                    )
                except (ValueError, AttributeError):
                    pass

                if task_id:
                    update_lod_task_heartbeat(
                        task_id,
                        processed=processed,
                        total=total,
                        total_resolved=total_resolved,
                        counts=counts,
                        recent_logs=list(recent_logs),
                    )

            if i + chunk_size < total and throttle_delay > 0:
                time.sleep(throttle_delay)

        return {
            "status": "completed",
            "total": total,
            "processed": processed,
            "percentage": 100.0,
            "total_resolved": total_resolved,
            "counts": counts,
            "recent_logs": list(recent_logs),
        }
    finally:
        if task_id:
            clear_lod_active_task(task_id)


@celery.task(
    name="app.core.tasks.cleanup_lod_links_task",
    soft_time_limit=300,
    time_limit=360,
)
def cleanup_lod_links_task(dry_run: bool = True, batch_size: int = 100, actor_id: int | None = None) -> dict[str, Any]:
    """Re-score existing accepted SemanticLinks and demote sub-threshold links to suggested.

    In dry-run mode, calculates potential demotions without mutating database rows.
    In apply mode (dry_run=False), updates link.status to 'suggested' and writes to EntityAuditLog.
    """
    from flask import has_app_context

    if not has_app_context():
        from app.core.celery_app import ContextTask

        with ContextTask.get_app().app_context():
            return cleanup_lod_links_task(dry_run=dry_run, batch_size=batch_size, actor_id=actor_id)

    from app.core.config_service import ConfigService
    from app.core.lod_linking_service import compute_composite_score, is_disambiguation
    from app.db import db
    from app.db.contributions import Contributor
    from app.db.core import EntityAuditLog, Manifestation, SemanticLink, Work

    auto_threshold = ConfigService.get_float("LOD_AUTO_APPLY_THRESHOLD", 0.82)
    suggestion_threshold = ConfigService.get_float("LOD_SUGGESTION_THRESHOLD", 0.55)
    bounded_batch = max(1, min(int(batch_size), 500))

    links = (
        db.session.execute(
            select(SemanticLink).where(SemanticLink.status == "accepted").order_by(SemanticLink.id.asc()).limit(bounded_batch)
        )
        .scalars()
        .all()
    )

    total_evaluated = len(links)
    demoted_count = 0
    rejected_count = 0
    unchanged_count = 0
    demotions: list[dict[str, Any]] = []

    for link in links:
        target_title = ""
        author: str | None = None
        year: int | None = None

        if link.entity_type == "work":
            work = db.session.get(Work, link.entity_id)
            if work:
                target_title = work.title or ""
                if work.meta and isinstance(work.meta.get("authors"), list):
                    authors = [a for a in work.meta["authors"] if isinstance(a, str)]
                    if authors:
                        author = authors[0]
        elif link.entity_type == "manifestation":
            manif = db.session.get(Manifestation, link.entity_id)
            if manif:
                target_title = manif.title or ""
                author = manif.author
                if manif.publication_date:
                    year = manif.publication_date.year
        elif link.entity_type == "contributor":
            contributor = db.session.get(Contributor, link.entity_id)
            if contributor:
                target_title = contributor.name or ""
                author = contributor.name

        cand_comment = (link.attributes or {}).get("comment", "")
        cand_label = link.pref_label or ""

        new_score = compute_composite_score(
            candidate_label=cand_label,
            target_title=target_title or cand_label,
            author=author,
            candidate_comment=cand_comment,
            year=year,
            rank_margin=0.5,
            has_class_match=True,
        )

        effective_score = max(new_score, link.confidence if link.confidence is not None else 0.0)

        if effective_score < suggestion_threshold or is_disambiguation(link.external_uri, cand_label, cand_comment):
            rejected_count += 1
            demoted_count += 1
            demotions.append(
                {
                    "link_id": link.id,
                    "authority": link.authority,
                    "external_uri": link.external_uri,
                    "old_score": link.confidence,
                    "new_score": effective_score,
                    "new_status": "suggested",
                }
            )
            if not dry_run:
                link.status = "suggested"
                audit = EntityAuditLog(
                    entity_type=link.entity_type,
                    entity_id=link.entity_id,
                    actor_id=actor_id,
                    change_type="semantic_link_demoted",
                    diff={
                        "link_id": link.id,
                        "authority": link.authority,
                        "external_uri": link.external_uri,
                        "old_status": "accepted",
                        "new_status": "suggested",
                        "score": effective_score,
                    },
                )
                db.session.add(audit)
        elif effective_score < auto_threshold:
            demoted_count += 1
            demotions.append(
                {
                    "link_id": link.id,
                    "authority": link.authority,
                    "external_uri": link.external_uri,
                    "old_score": link.confidence,
                    "new_score": effective_score,
                    "new_status": "suggested",
                }
            )
            if not dry_run:
                link.status = "suggested"
                audit = EntityAuditLog(
                    entity_type=link.entity_type,
                    entity_id=link.entity_id,
                    actor_id=actor_id,
                    change_type="semantic_link_demoted",
                    diff={
                        "link_id": link.id,
                        "authority": link.authority,
                        "external_uri": link.external_uri,
                        "old_status": "accepted",
                        "new_status": "suggested",
                        "score": effective_score,
                    },
                )
                db.session.add(audit)
        else:
            unchanged_count += 1

    if not dry_run and demoted_count > 0:
        db.session.commit()

    return {
        "dry_run": dry_run,
        "total_evaluated": total_evaluated,
        "demoted": demoted_count,
        "rejected": rejected_count,
        "unchanged": unchanged_count,
        "sample_demotions": demotions[:20],
    }


REDIS_FTS_QUEUE_KEY = "iqoqo:fts_reindex_queue"
REDIS_FTS_SCHEDULED_KEY = "iqoqo:fts_reindex_scheduled"
_in_memory_fts_queue: set[str] = set()
_in_memory_fts_lock = threading.Lock()
_in_memory_debounce_time: float = 0.0


def enqueue_fts_reindex(entity_type: str, entity_id: int | str, countdown: int = 5) -> None:
    """Enqueue an entity for debounced background full-text search reindexing.

    Coalesces multiple rapid updates to the same entity within a 5-second
    window before Celery background batch reindexing runs.

    Args:
        entity_type: Type of entity ('item', 'manifestation', 'work').
        entity_id: Primary key of the entity.
        countdown: Delay in seconds before Celery task executes (debounce).
    """
    from app.core.events import get_redis_client

    key = f"{entity_type}:{entity_id}"
    client = get_redis_client()

    if client:
        try:
            client.sadd(REDIS_FTS_QUEUE_KEY, key)
            # Debounce lock: only schedule batch_fts_reindex if not already scheduled in next 10s
            if client.set(REDIS_FTS_SCHEDULED_KEY, "1", nx=True, ex=10):
                batch_fts_reindex.apply_async(countdown=countdown, retry=False)
        except Exception as exc:
            logger.warning("Failed to enqueue FTS reindex to Redis: %s", exc)
            with _in_memory_fts_lock:
                _in_memory_fts_queue.add(key)
        finally:
            try:
                client.close()
            except Exception:
                pass
    else:
        with _in_memory_fts_lock:
            _in_memory_fts_queue.add(key)
        if not celery.conf.task_always_eager:
            # Broker/result backend unreachable: dispatching would block the HTTP
            # worker for ~20 s on Celery's result-store reconnect loop.
            logger.debug("Redis unavailable; FTS reindex for %s kept in local queue", key)
            return

        global _in_memory_debounce_time
        now = time.time()
        should_dispatch = False
        with _in_memory_fts_lock:
            if (now - _in_memory_debounce_time) >= 10.0 or _in_memory_debounce_time == 0.0:
                _in_memory_debounce_time = now
                should_dispatch = True

        if should_dispatch:
            try:
                batch_fts_reindex.apply_async(countdown=countdown, retry=False)
            except Exception as exc:
                logger.debug("Celery task dispatch skipped or delayed: %s", exc)


@celery.task(bind=True, name="app.core.tasks.batch_fts_reindex")
def batch_fts_reindex(self=None) -> dict[str, Any]:
    """Batch recompute full-text search vectors for queued entities.

    Pops coalesced entity identifiers from Redis and in-memory fallback,
    resolves affected Works, updates full-text search vectors without blocking HTTP threads,
    and publishes the 'fts_reindexed' transition event.
    """
    from app.core.events import get_redis_client, publish_transition_event
    from app.db import db
    from app.db.core import Expression, Item, Manifestation, Work

    queued_entities: set[str] = set()

    client = get_redis_client()
    if client:
        try:
            while True:
                popped = client.spop(REDIS_FTS_QUEUE_KEY, count=50)
                if not popped:
                    break
                for p in popped:
                    queued_entities.add(p.decode("utf-8") if isinstance(p, bytes) else str(p))
        except Exception as exc:
            logger.warning("Error draining FTS queue from Redis: %s", exc)
        finally:
            try:
                client.close()
            except Exception:
                pass

    with _in_memory_fts_lock:
        if _in_memory_fts_queue:
            queued_entities.update(_in_memory_fts_queue)
            _in_memory_fts_queue.clear()

    if not queued_entities:
        return {"status": "ok", "reindexed_count": 0, "entities": []}

    reindexed_entities: list[str] = list(queued_entities)
    item_ids: set[int] = set()
    manifestation_ids: set[int] = set()
    work_ids: set[int] = set()

    for entity_key in queued_entities:
        parts = entity_key.split(":", 1)
        if len(parts) != 2:
            continue
        entity_type, raw_id = parts[0], parts[1]
        try:
            eid = int(raw_id)
        except ValueError:
            continue

        if entity_type == "item":
            item_ids.add(eid)
        elif entity_type == "manifestation":
            manifestation_ids.add(eid)
        elif entity_type == "work":
            work_ids.add(eid)

    affected_owner_ids: set[str] = set()
    has_public_updates = bool(work_ids or manifestation_ids)

    # 1. Resolve item_ids to work_ids and record affected owners
    if item_ids:
        item_rows = db.session.execute(
            select(Item.id, Item.owner_id, Item.visibility, Expression.work_id)
            .outerjoin(Manifestation, Item.manifestation_id == Manifestation.id)
            .outerjoin(Expression, Manifestation.expression_id == Expression.id)
            .where(Item.id.in_(item_ids))
        ).all()

        for _item_id, owner_id, visibility, wid in item_rows:
            if wid:
                work_ids.add(wid)
            if visibility in ("private", "friends_only"):
                if owner_id:
                    affected_owner_ids.add(str(owner_id))
            else:
                has_public_updates = True

    # 2. Resolve manifestation_ids to work_ids
    if manifestation_ids:
        mani_rows = db.session.execute(
            select(Manifestation.id, Expression.work_id)
            .outerjoin(Expression, Manifestation.expression_id == Expression.id)
            .where(Manifestation.id.in_(manifestation_ids))
        ).all()

        for _mid, wid in mani_rows:
            if wid:
                work_ids.add(wid)

    # 3. Update search_vector on all affected Works
    if work_ids:
        bind = db.session.get_bind()
        is_postgres = getattr(bind.dialect, "name", "") == "postgresql"

        if is_postgres:
            from sqlalchemy import bindparam, text

            stmt = text(
                "UPDATE catalog.works SET search_vector = to_tsvector('simple'::regconfig, "
                "public.immutable_unaccent(COALESCE(title, '') || ' ' || COALESCE((meta->>'authors'), ''))) "
                "WHERE id IN :wids"
            ).bindparams(bindparam("wids", expanding=True))
            sorted_wids = sorted(work_ids)
            for idx in range(0, len(sorted_wids), 500):
                db.session.execute(stmt, {"wids": sorted_wids[idx : idx + 500]})
        else:
            # SQLite / dialect-safe fallback
            works = db.session.execute(select(Work).where(Work.id.in_(work_ids))).scalars().all()
            for w in works:
                authors = ""
                if w.meta and isinstance(w.meta, dict):
                    raw_a = w.meta.get("authors", "")
                    authors = " ".join(raw_a) if isinstance(raw_a, list) else str(raw_a)
                w.search_vector = f"{w.title or ''} {authors}".strip()

    try:
        db.session.commit()
    except Exception as db_err:
        db.session.rollback()
        logger.error("Database commit error during batch FTS reindex: %s", db_err)

    # 4. Scope fts_reindexed events appropriately
    if affected_owner_ids and not has_public_updates:
        for owner_id in affected_owner_ids:
            publish_transition_event(
                "fts_reindexed",
                {
                    "entities": reindexed_entities,
                    "count": len(reindexed_entities),
                    "user_id": owner_id,
                    "owner_id": owner_id,
                },
            )
    else:
        publish_transition_event(
            "fts_reindexed",
            {"entities": reindexed_entities, "count": len(reindexed_entities)},
        )

    return {
        "status": "success",
        "reindexed_count": len(reindexed_entities),
        "entities": reindexed_entities,
    }


@celery.task(name="app.core.tasks.import_external_collection_task", bind=True, max_retries=1)
def import_external_collection_task(
    self,
    user_id: str,
    preview_id: str,
    visibility: str = "private",
    skip_owned: bool = True,
    import_to_read_as_wishlist: bool = True,
) -> dict[str, Any]:
    """Asynchronously commit a previewed Goodreads/Discogs import into FRBR tiers (C161)."""
    from flask import has_app_context

    if not has_app_context():
        from app.core.celery_app import ContextTask

        with ContextTask.get_app().app_context():
            return self.run(
                user_id=user_id,
                preview_id=preview_id,
                visibility=visibility,
                skip_owned=skip_owned,
                import_to_read_as_wishlist=import_to_read_as_wishlist,
            )

    import uuid as _uuid

    from app.core.import_service import cleanup_import_preview, execute_import_rows, get_cached_preview

    parsed_uid = _uuid.UUID(user_id)
    cached = get_cached_preview(parsed_uid, preview_id)
    if not cached:
        return {"status": "expired", "owner_id": str(user_id), "error": "Import preview expired; please re-run preview"}

    rows = cached.get("rows") or []
    source = cached.get("source") or "goodreads_csv"

    def _on_progress(processed: int, total: int) -> None:
        try:
            self.update_state(
                state="PROGRESS",
                meta={
                    "owner_id": str(user_id),
                    "processed": processed,
                    "total": total,
                    "percentage": round((processed / total) * 100, 1) if total > 0 else 100.0,
                },
            )
        except (ValueError, AttributeError):
            pass

    try:
        summary = execute_import_rows(
            parsed_uid,
            source,
            rows,
            skip_owned=skip_owned,
            import_to_read_as_wishlist=import_to_read_as_wishlist,
            visibility=visibility,
            progress_cb=_on_progress,
        )
    finally:
        cleanup_import_preview(parsed_uid, preview_id)
    return {"status": "completed", "owner_id": str(user_id), **summary}


@celery.task(bind=True, time_limit=15000, soft_time_limit=14700)
def run_nightly_etl_task(self, plugin_names: list[str] | None = None) -> dict[str, Any]:
    """Celery Beat entrypoint running all enabled time-boxed ETL plugins."""
    from celery.exceptions import SoftTimeLimitExceeded
    from flask import has_app_context

    if not has_app_context():
        from app.core.celery_app import ContextTask

        with ContextTask.get_app().app_context():
            return self.run(plugin_names=plugin_names)

    from app.core.etl_orchestrator import finalize_stale_running_etl_runs, run_nightly_etl

    try:
        return run_nightly_etl(trigger="nightly", plugin_names=plugin_names)
    except SoftTimeLimitExceeded:
        finalize_stale_running_etl_runs(reason="Celery SoftTimeLimitExceeded")
        return {"status": "timed_out", "runs": []}


@celery.task(bind=True, time_limit=15000, soft_time_limit=14700)
def run_etl_plugin_task(
    self,
    plugin_name: str,
    *,
    budget_seconds: float | None = None,
    dry_run: bool = False,
    force: bool = False,
) -> dict[str, Any]:
    """Run a single registered ETL plugin asynchronously from Admin UI."""
    from celery.exceptions import SoftTimeLimitExceeded
    from flask import has_app_context

    if not has_app_context():
        from app.core.celery_app import ContextTask

        with ContextTask.get_app().app_context():
            return self.run(
                plugin_name,
                budget_seconds=budget_seconds,
                dry_run=dry_run,
                force=force,
            )

    from app.core.etl_orchestrator import finalize_stale_running_etl_runs, run_plugin

    try:
        run_row = run_plugin(
            plugin_name,
            trigger="manual",
            budget_seconds=budget_seconds,
            dry_run=dry_run,
            force=force,
        )
        return run_row.to_dict()
    except SoftTimeLimitExceeded:
        finalize_stale_running_etl_runs(plugin_name=plugin_name, reason="Celery SoftTimeLimitExceeded")
        return {"plugin_name": plugin_name, "status": "timed_out", "timed_out": True}


@celery.task(bind=True, time_limit=15000, soft_time_limit=14700)
def refetch_ai_covers_task(
    self,
    *,
    limit: int | None = None,
    budget_seconds: float = 1800.0,
    media_type: str | None = None,
    dry_run: bool = False,
    force: bool = False,
) -> dict[str, Any]:
    """Run batch cover recheck asynchronously across missing, placeholder, and AI covers (C165)."""
    from flask import has_app_context

    if not has_app_context():
        from app.core.celery_app import ContextTask

        with ContextTask.get_app().app_context():
            return self.run(
                limit=limit,
                budget_seconds=budget_seconds,
                media_type=media_type,
                dry_run=dry_run,
                force=force,
            )

    from app.core.cover_recheck_service import run_cover_recheck

    return run_cover_recheck(
        limit=limit,
        budget_seconds=budget_seconds,
        media_type=media_type,
        dry_run=dry_run,
        force=force,
    )
