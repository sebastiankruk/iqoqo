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
"""Priority-ordered, non-destructive cover recheck service & C176 'covers' plugin (C165)."""

from __future__ import annotations

import logging
import os
import re
import time
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from app.db import db
from app.db.core import EntityAuditLog, Expression, Manifestation
from app.utils.covers import (
    COVERS_DIR,
    fetch_external_api_cover,
    fetch_upc_cover,
    is_local_cover_url,
)

logger = logging.getLogger(__name__)

DEFAULT_COVER_RECHECK_COOLDOWN_DAYS = 14
_BATCH_SIZE = 50

TIER_MISSING_OR_PLACEHOLDER = "missing_or_placeholder"
TIER_LOCAL_LLM = "local_llm"
TIER_CLOUD_LLM = "cloud_llm"

_PRIORITY_ORDER: tuple[str, ...] = (
    TIER_MISSING_OR_PLACEHOLDER,
    TIER_LOCAL_LLM,
    TIER_CLOUD_LLM,
)

_LOCAL_LLM_SOURCES = frozenset({"llm_local_stable_diffusion", "llm_ollama"})
_CLOUD_LLM_SOURCES = frozenset({"llm_gemini", "llm_openai"})
_LOCAL_LLM_FILENAME_RE = re.compile(r"_(localsd|local)\.[a-z0-9]+$", re.IGNORECASE)
_CLOUD_LLM_FILENAME_RE = re.compile(r"_(gemini|openai|dalle)\.[a-z0-9]+$", re.IGNORECASE)
_PLACEHOLDER_FILENAME_RE = re.compile(r"_(placeholder|simple)\.[a-z0-9]+$", re.IGNORECASE)

_RECHECK_ERRORS = (SQLAlchemyError, ValueError, RuntimeError, OSError, LookupError, ConnectionError, TypeError)


def classify_cover_recheck_tier(manif: Manifestation) -> str | None:
    """Classify a manifestation into its cover recheck priority tier, or None if excluded.

    Strictly excludes ``user_photo`` and ``api_*`` authoritative provider covers.
    """
    meta = manif.meta or {}
    cover_source = str(meta.get("cover_source") or "").strip().lower()
    cover_url = (manif.cover_url or "").strip()

    if cover_source == "user_photo" or cover_source.startswith("api_"):
        return None

    if not cover_url or cover_source == "fallback_pil" or _PLACEHOLDER_FILENAME_RE.search(cover_url):
        return TIER_MISSING_OR_PLACEHOLDER

    if cover_source in _LOCAL_LLM_SOURCES or _LOCAL_LLM_FILENAME_RE.search(cover_url):
        return TIER_LOCAL_LLM

    if cover_source in _CLOUD_LLM_SOURCES or cover_source.startswith("llm_") or _CLOUD_LLM_FILENAME_RE.search(cover_url):
        return TIER_CLOUD_LLM

    return None


def _parse_recheck_at(meta: dict[str, Any]) -> datetime | None:
    raw = meta.get("cover_recheck_at")
    if not raw or not isinstance(raw, str):
        return None
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
        return parsed.astimezone(UTC)
    except ValueError:
        return None


def _is_in_cooldown(meta: dict[str, Any], cooldown_days: int, *, force: bool) -> bool:
    if force or cooldown_days <= 0:
        return False
    last_checked = _parse_recheck_at(meta)
    if last_checked is None:
        return False
    return last_checked > (datetime.now(UTC) - timedelta(days=cooldown_days))


def _remove_superseded_generated_file(old_url: str | None, new_url: str) -> None:
    """Remove superseded local placeholder/AI cover file after DB commit."""
    if not old_url or old_url == new_url or not is_local_cover_url(old_url):
        return
    clean_url = old_url.split("?", 1)[0].split("#", 1)[0]
    if not (
        _LOCAL_LLM_FILENAME_RE.search(clean_url) or _CLOUD_LLM_FILENAME_RE.search(clean_url) or _PLACEHOLDER_FILENAME_RE.search(clean_url)
    ):
        return
    filename = os.path.basename(clean_url)
    covers_root = os.path.realpath(COVERS_DIR)
    candidate_path = os.path.realpath(os.path.join(covers_root, filename))
    if not candidate_path.startswith(covers_root + os.sep):
        logger.warning("Refused to delete path outside COVERS_DIR: %s", candidate_path)
        return
    try:
        if os.path.isfile(candidate_path):
            os.remove(candidate_path)
    except OSError as exc:
        logger.debug("Could not remove superseded cover file %s: %s", candidate_path, exc)


def refetch_manifestation_real_cover(
    manif: Manifestation,
    *,
    dry_run: bool = False,
    actor_id: uuid.UUID | None = None,
) -> str:
    """Attempt authoritative-only cover fetch for a single eligible manifestation.

    Returns one of ``"replaced"``, ``"kept_existing"``, or ``"skipped"``.
    """
    tier = classify_cover_recheck_tier(manif)
    if tier is None:
        return "skipped"
    if dry_run:
        return "skipped"

    identifier = (manif.isbn13 or manif.ean or manif.upc or manif.barcode or f"manif_{manif.id}").strip()
    content_type = manif.expression.content_type if manif.expression else None
    isbn_hint = manif.isbn13 or (identifier if len(identifier) in (10, 13) and identifier.isdigit() else None)

    result = fetch_external_api_cover(identifier, isbn=isbn_hint)
    if not result:
        result = fetch_upc_cover(identifier, content_type=content_type)

    now_iso = datetime.now(UTC).isoformat()
    if result:
        new_url, new_source = result
        old_url = manif.cover_url
        old_source = (manif.meta or {}).get("cover_source")
        manif.cover_url = new_url
        manif.update_meta(cover_source=new_source, cover_status="ready", cover_recheck_at=now_iso)
        db.session.add(
            EntityAuditLog(
                entity_type="manifestation",
                entity_id=manif.id,
                actor_id=actor_id,
                change_type="cover_recheck_replaced",
                diff={
                    "cover_url": {"before": old_url, "after": new_url},
                    "cover_source": {"before": old_source, "after": new_source},
                },
            )
        )
        db.session.commit()
        _remove_superseded_generated_file(old_url, new_url)
        return "replaced"

    # Non-destructive miss: preserve existing cover_url/cover_source, stamp cooldown
    manif.update_meta(cover_recheck_at=now_iso)
    db.session.commit()
    return "kept_existing"


def run_cover_recheck(
    *,
    limit: int | None = None,
    budget_seconds: float = 1800.0,
    media_type: str | None = None,
    dry_run: bool = False,
    force: bool = False,
    cooldown_days: int = DEFAULT_COVER_RECHECK_COOLDOWN_DAYS,
    deadline_monotonic: float | None = None,
) -> dict[str, Any]:
    """Run SQL-paginated, priority-ordered, time-boxed cover recheck across eligible manifestations."""
    deadline = deadline_monotonic if deadline_monotonic is not None else (time.monotonic() + max(0.0, budget_seconds))
    tiers: dict[str, list[tuple[datetime, int]]] = {t: [] for t in _PRIORITY_ORDER}

    last_id = 0
    timed_out = False
    while True:
        if time.monotonic() >= deadline:
            timed_out = True
            break
        stmt = select(Manifestation).where(Manifestation.id > last_id).order_by(Manifestation.id.asc()).limit(_BATCH_SIZE)
        if media_type:
            stmt = (
                select(Manifestation)
                .join(Expression, Manifestation.expression_id == Expression.id)
                .where(Manifestation.id > last_id, Expression.content_type == media_type)
                .order_by(Manifestation.id.asc())
                .limit(_BATCH_SIZE)
            )
        rows = db.session.execute(stmt).scalars().all()
        if not rows:
            break
        for manif in rows:
            last_id = manif.id
            tier = classify_cover_recheck_tier(manif)
            if tier is None:
                continue
            meta = manif.meta or {}
            if _is_in_cooldown(meta, cooldown_days, force=force):
                continue
            recheck_dt = _parse_recheck_at(meta) or datetime.min.replace(tzinfo=UTC)
            tiers[tier].append((recheck_dt, manif.id))

    for tier in _PRIORITY_ORDER:
        tiers[tier].sort(key=lambda pair: (pair[0], pair[1]))

    ordered_candidates: list[tuple[str, int]] = [(tier, mid) for tier in _PRIORITY_ORDER for _, mid in tiers[tier]]
    if limit is not None and limit >= 0:
        ordered_candidates = ordered_candidates[:limit]

    checked = 0
    replaced = 0
    kept_existing = 0
    skipped = 0
    errors = 0

    for _, mid in ordered_candidates:
        if time.monotonic() >= deadline:
            timed_out = True
            break
        manif = db.session.get(Manifestation, mid)
        if manif is None:
            continue
        checked += 1
        try:
            outcome = refetch_manifestation_real_cover(manif, dry_run=dry_run)
            if outcome == "replaced":
                replaced += 1
            elif outcome == "kept_existing":
                kept_existing += 1
            else:
                skipped += 1
        except _RECHECK_ERRORS as exc:
            db.session.rollback()
            logger.warning("Cover recheck error for manifestation %s: %s", mid, exc)
            errors += 1

    return {
        "checked": checked,
        "replaced": replaced,
        "kept_existing": kept_existing,
        "skipped": skipped,
        "errors": errors,
        "timed_out": timed_out,
        "dry_run": dry_run,
        "candidates_by_tier": {tier: len(tiers[tier]) for tier in _PRIORITY_ORDER},
    }


class CoverRecheckETLPlugin:
    """C176 'covers' ETL plugin executing priority-ordered non-destructive cover rechecks."""

    name = "covers"
    description = "Upgrade missing, placeholder, and AI-generated covers using authoritative providers."
    default_budget_minutes = 30

    def run(self, budget_seconds: float, context: Any) -> Any:
        """Execute time-boxed cover rechecking within ``context.deadline_monotonic``."""
        from app.core.etl_orchestrator import ETLPluginResult

        summary = run_cover_recheck(
            budget_seconds=budget_seconds,
            dry_run=context.dry_run,
            force=context.force,
            cooldown_days=context.cooldown_days,
            deadline_monotonic=context.deadline_monotonic,
        )
        return ETLPluginResult(
            processed=int(summary["checked"]),
            updated=int(summary["replaced"]),
            failed=int(summary["errors"]),
            skipped=int(summary["kept_existing"]) + int(summary["skipped"]),
            timed_out=bool(summary["timed_out"]),
            summary=summary,
        )
