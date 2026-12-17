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
"""Multi-provider external series retrieval & Nightly ETL enrichment service (C189)."""

from __future__ import annotations

import logging
import re
import time
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

import requests
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import selectinload
from sqlalchemy.orm.attributes import flag_modified

from app.core.frbr_service import derive_sort_title
from app.core.metadata_lake_service import MetadataLakeService
from app.core.series_service import parse_sequence_order
from app.db import db
from app.db.contributions import WorkPart, WorkSeriesMembership
from app.db.core import EntityAuditLog, Expression, SemanticLink, Work
from app.utils.http_client import SSRFError, safe_get
from app.utils.isbn import (
    extract_bn_marc_series_hints,
    extract_openlibrary_series_hints,
    fetch_isbn_metadata,
)
from app.utils.tmdb import fetch_tmdb_collection_series, fetch_video_metadata

logger = logging.getLogger(__name__)

DEFAULT_SERIES_COOLDOWN_DAYS = 30
_WIKIDATA_API_URL = "https://www.wikidata.org/w/api.php"
_WIKIDATA_USER_AGENT = "iqoqo-library/1.4 (+https://iqoqo.org)"
_QID_RE = re.compile(r"\b(Q\d+)\b")
_TMDB_MOVIE_URL_RE = re.compile(r"themoviedb\.org/movie/(\d+)")
_DEFAULT_HTTP_TIMEOUT = (3, 7)

_CONTENT_TYPE_BUCKETS: dict[str, str] = {
    "text": "book",
    "book": "book",
    "comic": "book",
    "magazine": "book",
    "serial": "book",
    "movie": "video",
    "tv": "video",
    "video": "video",
    "music": "audio",
    "audio": "audio",
    "boardgame": "game",
    "game": "game",
    "videogame": "game",
}


def _work_content_bucket(work: Work) -> str:
    """Resolve a coarse media bucket so homonymous series across books vs movies do not collide."""
    for expr in getattr(work, "expressions", []) or []:
        ct = (expr.content_type or "").strip().lower()
        if ct in _CONTENT_TYPE_BUCKETS:
            return _CONTENT_TYPE_BUCKETS[ct]
        if ct:
            return ct
    if isinstance(work.meta, dict):
        ct_meta = str(work.meta.get("content_type") or "").strip().lower()
        if ct_meta:
            return _CONTENT_TYPE_BUCKETS.get(ct_meta, ct_meta)
    return "book"


def _stage_lake_snapshot(
    *,
    source: str,
    external_id: str,
    payload: Any,
    work_id: int | None,
    manifestation_id: int | None = None,
    media_category: str | None = None,
) -> None:
    """Non-blocking C160 Metadata Lake staging helper."""
    if not isinstance(payload, dict):
        return
    MetadataLakeService.record_snapshot(
        source=source,
        external_id=external_id,
        payload=payload,
        media_category=media_category,
        manifestation_id=manifestation_id,
        work_id=work_id,
        commit=False,
    )


def _extract_wikidata_qid_for_work(work: Work) -> str | None:
    """Inspect SemanticLinks and Work.meta for a Wikidata QID without external guessing."""
    meta = work.meta if isinstance(work.meta, dict) else {}
    for key in ("wikidata_qid", "wikidata_id"):
        val = meta.get(key)
        if isinstance(val, str):
            m = _QID_RE.search(val.upper())
            if m:
                return m.group(1)

    links = (
        db.session.execute(
            select(SemanticLink).where(
                SemanticLink.entity_type == "work",
                SemanticLink.entity_id == work.id,
                SemanticLink.status == "accepted",
            )
        )
        .scalars()
        .all()
    )
    for link in links:
        uri = str(link.external_uri or "")
        if link.authority == "wikidata" or "wikidata.org/" in uri:
            m = _QID_RE.search(uri.upper())
            if m:
                return m.group(1)
    return None


def _parse_wikidata_ordinal(raw_val: str | None) -> tuple[float, str | None]:
    if not raw_val:
        return 0.0, None
    cleaned = str(raw_val).strip()
    m = re.search(r"(-?\d+(?:[.,]\d+)?)", cleaned)
    if not m:
        return 0.0, cleaned[:64]
    try:
        dec = Decimal(m.group(1).replace(",", "."))
        return float(dec), cleaned[:64] if not re.fullmatch(r"\d+(?:\.\d+)?", cleaned) else f"#{cleaned}"[:64]
    except (InvalidOperation, ValueError):
        return 0.0, cleaned[:64]


def _extract_claim_qids(claims: dict[str, Any], prop: str) -> list[str]:
    out: list[str] = []
    for stmt in claims.get(prop) or []:
        if not isinstance(stmt, dict):
            continue
        snak = stmt.get("mainsnak") or {}
        datavalue = snak.get("datavalue") or {}
        value = datavalue.get("value")
        if isinstance(value, dict) and isinstance(value.get("id"), str):
            out.append(value["id"])
    return out


def fetch_wikidata_series_hints(work: Work, *, stage_lake: bool = True) -> list[dict[str, Any]]:
    """Query Wikidata ``wbgetentities`` for ``P179``/``P1545``/``P155``/``P156`` series statements."""
    qid = _extract_wikidata_qid_for_work(work)
    if not qid:
        return []

    headers = {"Accept": "application/json", "User-Agent": _WIKIDATA_USER_AGENT}
    try:
        resp = safe_get(
            _WIKIDATA_API_URL,
            params={
                "action": "wbgetentities",
                "ids": qid,
                "props": "claims|labels",
                "languages": "en|pl",
                "format": "json",
            },
            headers=headers,
            timeout=_DEFAULT_HTTP_TIMEOUT,
        )
        resp.raise_for_status()
        payload = resp.json()
    except (SSRFError, requests.RequestException, ValueError) as exc:
        logger.warning("Wikidata series lookup failed for work %s (%s): %s", work.id, qid, exc)
        return []

    if stage_lake:
        _stage_lake_snapshot(
            source="wikidata",
            external_id=qid,
            payload=payload,
            work_id=work.id,
            media_category=_work_content_bucket(work),
        )

    entities = payload.get("entities") if isinstance(payload, dict) else None
    entity = entities.get(qid) if isinstance(entities, dict) else None
    claims = entity.get("claims") if isinstance(entity, dict) else None
    if not isinstance(claims, dict):
        return []

    p179_claims = claims.get("P179") or []
    if not isinstance(p179_claims, list) or not p179_claims:
        return []

    follows_qids = _extract_claim_qids(claims, "P155")
    followed_by_qids = _extract_claim_qids(claims, "P156")

    parsed_entries: list[tuple[str, float, str | None]] = []
    series_qids_to_resolve: list[str] = []
    for stmt in p179_claims:
        if not isinstance(stmt, dict):
            continue
        snak = stmt.get("mainsnak") or {}
        val = (snak.get("datavalue") or {}).get("value")
        series_qid = val.get("id") if isinstance(val, dict) else None
        if not isinstance(series_qid, str) or not _QID_RE.fullmatch(series_qid):
            continue

        ordinal_str: str | None = None
        qualifiers = stmt.get("qualifiers") or {}
        for qual in qualifiers.get("P1545") or []:
            if isinstance(qual, dict):
                qval = (qual.get("datavalue") or {}).get("value")
                if isinstance(qval, str) and qval.strip():
                    ordinal_str = qval.strip()
                    break

        seq_float, vol_lbl = _parse_wikidata_ordinal(ordinal_str)
        parsed_entries.append((series_qid, seq_float, vol_lbl))
        series_qids_to_resolve.append(series_qid)

    if not series_qids_to_resolve:
        return []

    labels_by_qid: dict[str, str] = {}
    unique_sqids = list(dict.fromkeys(series_qids_to_resolve))
    # Also resolve inline labels if present already
    if isinstance(entities, dict):
        for sqid in unique_sqids:
            lbls = (entities.get(sqid) or {}).get("labels") or {}
            chosen = (lbls.get("en") or lbls.get("pl") or {}).get("value")
            if isinstance(chosen, str) and chosen.strip():
                labels_by_qid[sqid] = chosen.strip()

    missing_sqids = [s for s in unique_sqids if s not in labels_by_qid]
    if missing_sqids:
        try:
            label_resp = safe_get(
                _WIKIDATA_API_URL,
                params={
                    "action": "wbgetentities",
                    "ids": "|".join(missing_sqids[:50]),
                    "props": "labels",
                    "languages": "en|pl",
                    "format": "json",
                },
                headers=headers,
                timeout=_DEFAULT_HTTP_TIMEOUT,
            )
            label_resp.raise_for_status()
            label_payload = label_resp.json()
            lbl_entities = label_payload.get("entities") if isinstance(label_payload, dict) else {}
            if isinstance(lbl_entities, dict):
                for sqid in missing_sqids:
                    lbls = (lbl_entities.get(sqid) or {}).get("labels") or {}
                    chosen = (lbls.get("en") or lbls.get("pl") or {}).get("value")
                    if isinstance(chosen, str) and chosen.strip():
                        labels_by_qid[sqid] = chosen.strip()
        except (SSRFError, requests.RequestException, ValueError) as exc:
            logger.warning("Wikidata label lookup failed for %s: %s", missing_sqids, exc)

    hints: list[dict[str, Any]] = []
    for series_qid, seq_float, vol_lbl in parsed_entries:
        series_title = labels_by_qid.get(series_qid)
        if not series_title:
            continue
        hints.append(
            {
                "series_title": series_title,
                "sequence_order": seq_float,
                "volume_label": vol_lbl,
                "source": "wikidata",
                "external_series_id": f"wikidata:{series_qid}",
                "follows_qids": follows_qids,
                "followed_by_qids": followed_by_qids,
            }
        )
    return hints


def _extract_tmdb_movie_id(work: Work) -> int | None:
    meta = work.meta if isinstance(work.meta, dict) else {}
    if meta.get("tmdb_id") and str(meta["tmdb_id"]).isdigit():
        return int(meta["tmdb_id"])

    for expr in getattr(work, "expressions", []) or []:
        for man in getattr(expr, "manifestations", []) or []:
            m_meta = man.meta if isinstance(man.meta, dict) else {}
            if m_meta.get("tmdb_id") and str(m_meta["tmdb_id"]).isdigit():
                media_t = str(m_meta.get("tmdb_media_type") or expr.content_type or "movie").lower()
                if media_t in ("movie", "video"):
                    return int(m_meta["tmdb_id"])

    links = (
        db.session.execute(
            select(SemanticLink).where(
                SemanticLink.entity_type == "work",
                SemanticLink.entity_id == work.id,
                SemanticLink.status == "accepted",
            )
        )
        .scalars()
        .all()
    )
    for link in links:
        m = _TMDB_MOVIE_URL_RE.search(str(link.external_uri or ""))
        if m:
            return int(m.group(1))
    return None


def fetch_tmdb_series_hints(work: Work, *, stage_lake: bool = True) -> list[dict[str, Any]]:
    """Query TMDB ``belongs_to_collection`` for video/movie works."""
    bucket = _work_content_bucket(work)
    if bucket != "video":
        return []

    tmdb_id = _extract_tmdb_movie_id(work)
    if tmdb_id is None:
        search_hit = fetch_video_metadata(work.title)
        if search_hit and search_hit.get("tmdb_media_type") == "movie" and search_hit.get("tmdb_id"):
            tmdb_id = int(search_hit["tmdb_id"])
    if tmdb_id is None:
        return []

    col_hint = fetch_tmdb_collection_series(tmdb_id, media_type="movie")
    if not col_hint:
        return []

    if stage_lake and isinstance(col_hint.get("raw_collection_payload"), dict):
        _stage_lake_snapshot(
            source="tmdb",
            external_id=str(col_hint["external_series_id"]),
            payload=col_hint["raw_collection_payload"],
            work_id=work.id,
            media_category="video",
        )

    return [
        {
            "series_title": col_hint["series_title"],
            "sequence_order": col_hint["sequence_order"],
            "volume_label": col_hint.get("volume_label"),
            "source": "tmdb",
            "external_series_id": col_hint["external_series_id"],
        }
    ]


def fetch_isbn_marc_series_hints(work: Work, *, stage_lake: bool = True) -> list[dict[str, Any]]:
    """Extract series hints from staged OpenLibrary/BN payloads or live ISBN metadata lookup."""
    hints: list[dict[str, Any]] = []
    seen: set[str] = set()

    def _add_hint(h: dict[str, Any]) -> None:
        key = str(h.get("series_title") or "").strip().lower()
        if key and key not in seen:
            seen.add(key)
            hints.append(h)

    isbns: list[tuple[int, str]] = []
    for expr in getattr(work, "expressions", []) or []:
        for man in getattr(expr, "manifestations", []) or []:
            m_meta = man.meta if isinstance(man.meta, dict) else {}
            if isinstance(m_meta.get("series_hints"), list):
                for h in m_meta["series_hints"]:
                    if isinstance(h, dict):
                        _add_hint(h)
            if isinstance(man.raw_payload, dict):
                for h in extract_openlibrary_series_hints(man.raw_payload) + extract_bn_marc_series_hints(man.raw_payload):
                    _add_hint(h)
            if man.isbn13:
                isbns.append((man.id, man.isbn13))

    if hints:
        return hints

    # Query ISBN providers for up to 2 primary ISBNs if no hints cached locally
    for man_id, isbn in isbns[:2]:
        meta = fetch_isbn_metadata(isbn)
        if not meta:
            continue
        if stage_lake:
            _stage_lake_snapshot(
                source=str(meta.get("data_source") or meta.get("Source") or "isbn"),
                external_id=isbn,
                payload=meta.get("raw_payload") or meta,
                work_id=work.id,
                manifestation_id=man_id,
                media_category="book",
            )
        for h in meta.get("series_hints") or []:
            if isinstance(h, dict):
                _add_hint(h)
        if hints:
            break

    return hints


def _resolve_or_create_series_container(
    series_title: str,
    *,
    external_series_id: str | None,
    content_bucket: str,
    actor_id: Any = None,
) -> Work:
    """Resolve Series Work by ``external_series_id`` first, then media-bucket-compatible title."""
    if external_series_id:
        existing_by_ext = (
            db.session.execute(
                select(Work)
                .join(WorkSeriesMembership, Work.id == WorkSeriesMembership.series_work_id)
                .where(WorkSeriesMembership.external_series_id == external_series_id)
                .order_by(Work.id.asc())
                .limit(1)
            )
            .scalars()
            .first()
        )
        if existing_by_ext:
            if existing_by_ext.work_kind is None:
                existing_by_ext.work_kind = "series"
            return existing_by_ext

    cleaned_title = series_title.strip()
    candidates = (
        db.session.execute(
            select(Work).where(func.lower(Work.title) == cleaned_title.lower(), Work.work_kind == "series").order_by(Work.id.asc())
        )
        .scalars()
        .all()
    )
    for cand in candidates:
        cand_meta = cand.meta if isinstance(cand.meta, dict) else {}
        cand_ext = cand_meta.get("external_series_id")
        if external_series_id and cand_ext and cand_ext != external_series_id:
            continue
        cand_bucket = str(cand_meta.get("content_bucket") or "").strip().lower()
        if not cand_bucket or cand_bucket == content_bucket:
            if external_series_id and not cand_ext:
                cand.meta = {**cand_meta, "external_series_id": external_series_id, "content_bucket": content_bucket}
                flag_modified(cand, "meta")
            return cand

    series_work = Work(
        title=cleaned_title,
        sort_title=derive_sort_title(cleaned_title),
        work_kind="series",
        meta={
            "is_series_container": True,
            "content_bucket": content_bucket,
            **({"external_series_id": external_series_id} if external_series_id else {}),
        },
    )
    db.session.add(series_work)
    db.session.flush()
    db.session.add(
        EntityAuditLog(
            entity_type="work",
            entity_id=series_work.id,
            actor_id=actor_id,
            change_type="series_container_created",
            diff={
                "title": cleaned_title,
                "work_kind": "series",
                "external_series_id": external_series_id,
                "content_bucket": content_bucket,
            },
        )
    )
    return series_work


def apply_series_hints_for_work(
    work: Work,
    hints: list[dict[str, Any]],
    *,
    actor_id: Any = None,
) -> tuple[list[dict[str, Any]], int]:
    """Persist discovered series hints onto ``work`` while strictly preserving ``source='manual'`` rows.

    Returns ``(attached_or_updated, skipped_manual_count)``.
    """
    if not hints or work.work_kind == "series":
        return [], 0

    content_bucket = _work_content_bucket(work)
    existing_rows = db.session.execute(select(WorkSeriesMembership).where(WorkSeriesMembership.work_id == work.id)).scalars().all()
    existing_by_series = {row.series_work_id: row for row in existing_rows}

    legacy_rows = db.session.execute(select(WorkPart).where(WorkPart.part_work_id == work.id)).scalars().all()
    wp_by_container = {wp.container_work_id: wp for wp in legacy_rows}

    attached: list[dict[str, Any]] = []
    skipped_manual = 0
    seen_series_ids: set[int] = set()

    for hint in hints:
        title = str(hint.get("series_title") or "").strip()
        if not title:
            continue
        source = str(hint.get("source") or "wikidata").strip().lower()
        if source == "manual":
            source = "wikidata"
        ext_id = str(hint.get("external_series_id") or "").strip()[:255] or None
        raw_lbl = hint.get("volume_label")
        vol_lbl = str(raw_lbl).strip()[:64] if isinstance(raw_lbl, str) and raw_lbl.strip() else None

        try:
            dec_order, int_seq = parse_sequence_order(hint.get("sequence_order"))
        except ValueError:
            dec_order, int_seq = Decimal("0.000"), 0

        series_work = _resolve_or_create_series_container(
            title,
            external_series_id=ext_id,
            content_bucket=content_bucket,
            actor_id=actor_id,
        )
        if series_work.id == work.id or series_work.id in seen_series_ids:
            continue
        seen_series_ids.add(series_work.id)

        existing = existing_by_series.get(series_work.id)
        if existing is not None:
            if (existing.source or "manual").lower() == "manual":
                skipped_manual += 1
                continue
            existing.sequence = int_seq
            existing.sequence_order = dec_order
            if vol_lbl is not None:
                existing.volume_label = vol_lbl
            existing.source = source
            if ext_id is not None:
                existing.external_series_id = ext_id
            membership = existing
        else:
            membership = WorkSeriesMembership(
                work_id=work.id,
                series_work_id=series_work.id,
                sequence=int_seq,
                sequence_order=dec_order,
                volume_label=vol_lbl,
                source=source,
                external_series_id=ext_id,
            )
            db.session.add(membership)
            db.session.flush()
            existing_by_series[series_work.id] = membership

        if series_work.id in wp_by_container:
            wp_by_container[series_work.id].sequence = int_seq
        else:
            db.session.add(WorkPart(container_work_id=series_work.id, part_work_id=work.id, sequence=int_seq))

        db.session.add(
            EntityAuditLog(
                entity_type="work",
                entity_id=work.id,
                actor_id=actor_id,
                change_type="series_enrichment_attached",
                diff={
                    "series_work_id": series_work.id,
                    "series_title": series_work.title,
                    "sequence_order": float(dec_order),
                    "volume_label": membership.volume_label,
                    "source": source,
                    "external_series_id": ext_id,
                },
            )
        )
        attached.append(
            {
                "id": membership.id,
                "series_work_id": series_work.id,
                "title": series_work.title,
                "sequence": membership.sequence,
                "sequence_order": float(membership.sequence_order),
                "volume_label": membership.volume_label,
                "source": membership.source,
                "external_series_id": membership.external_series_id,
            }
        )

    return attached, skipped_manual


def enrich_work_series_from_providers(
    work_id: int,
    *,
    actor_id: Any = None,
    stage_lake: bool = True,
    commit: bool = True,
) -> dict[str, Any]:
    """Discover and attach external series links for ``work_id`` across Wikidata, TMDB, OpenLibrary/BN."""
    work = (
        db.session.execute(
            select(Work)
            .options(selectinload(Work.expressions).selectinload(Expression.manifestations))  # type: ignore[arg-type]
            .where(Work.id == work_id)
        )
        .scalars()
        .first()
    )
    if work is None:
        raise LookupError("Work not found")

    all_hints: list[dict[str, Any]] = []
    providers_checked: list[str] = []

    wd_hints = fetch_wikidata_series_hints(work, stage_lake=stage_lake)
    providers_checked.append("wikidata")
    all_hints.extend(wd_hints)

    if _work_content_bucket(work) == "video":
        tmdb_hints = fetch_tmdb_series_hints(work, stage_lake=stage_lake)
        providers_checked.append("tmdb")
        all_hints.extend(tmdb_hints)

    if not all_hints and _work_content_bucket(work) == "book":
        isbn_hints = fetch_isbn_marc_series_hints(work, stage_lake=stage_lake)
        providers_checked.append("isbn_marc")
        all_hints.extend(isbn_hints)

    attached, skipped_manual = apply_series_hints_for_work(work, all_hints, actor_id=actor_id)

    work_meta = dict(work.meta or {})
    work_meta["series_checked_at"] = datetime.now(UTC).isoformat()
    work.meta = work_meta
    flag_modified(work, "meta")

    if commit:
        db.session.commit()

    return {
        "work_id": work.id,
        "attached": attached,
        "skipped_manual": skipped_manual,
        "providers_checked": providers_checked,
    }


def _is_within_cooldown(work: Work, cutoff_dt: datetime) -> bool:
    meta = work.meta if isinstance(work.meta, dict) else {}
    raw_ts = meta.get("series_checked_at")
    if not isinstance(raw_ts, str) or not raw_ts.strip():
        return False
    try:
        parsed = datetime.fromisoformat(raw_ts.strip().replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
        return parsed >= cutoff_dt
    except ValueError:
        return False


def run_series_enrichment(
    budget_seconds: float,
    context: Any | None = None,
    *,
    cooldown_days: int = DEFAULT_SERIES_COOLDOWN_DAYS,
    force: bool = False,
) -> Any:
    """Time-boxed C176 Nightly ETL runner enriching Works with external series memberships."""
    from app.core.etl_orchestrator import _BATCH_SIZE, _ITEM_ETL_ERRORS, ETLPluginResult

    result = ETLPluginResult()
    deadline = getattr(context, "deadline_monotonic", None)
    if deadline is None:
        deadline = time.monotonic() + max(0.05, float(budget_seconds))
    dry_run = bool(getattr(context, "dry_run", False))
    eff_force = force or bool(getattr(context, "force", False))
    cutoff_dt = datetime.now(UTC) - timedelta(days=max(0, cooldown_days))

    last_id = 0
    while True:
        if time.monotonic() >= deadline:
            result.timed_out = True
            break

        batch = (
            db.session.execute(
                select(Work)
                .where(Work.id > last_id, (Work.work_kind.is_(None)) | (Work.work_kind != "series"))
                .order_by(Work.id.asc())
                .limit(_BATCH_SIZE)
            )
            .scalars()
            .all()
        )
        if not batch:
            break

        last_id = batch[-1].id
        for work in batch:
            if time.monotonic() >= deadline:
                result.timed_out = True
                break
            if not eff_force and _is_within_cooldown(work, cutoff_dt):
                result.skipped += 1
                continue
            result.processed += 1
            if dry_run:
                result.skipped += 1
                continue
            try:
                outcome = enrich_work_series_from_providers(work.id, commit=True)
                if outcome["attached"]:
                    result.updated += 1
                else:
                    result.skipped += 1
            except (*_ITEM_ETL_ERRORS, SQLAlchemyError) as exc:
                db.session.rollback()
                logger.warning("Series enrichment ETL skipped work %s: %s", work.id, exc)
                result.failed += 1

    result.summary = {
        "processed": result.processed,
        "updated": result.updated,
        "failed": result.failed,
        "skipped": result.skipped,
        "timed_out": result.timed_out,
    }
    return result


class SeriesEnrichmentETLPlugin:
    """C176 Nightly ETL plugin retrieving external series links within a bounded budget."""

    name = "series"
    description = "Discover and attach multi-provider series memberships (Wikidata, TMDB, OpenLibrary, BN MARC)."
    default_budget_minutes = 30

    def run(self, budget_seconds: float, context: Any) -> Any:
        """Execute time-boxed series enrichment under the Nightly ETL orchestrator."""
        from app.core.etl_orchestrator import get_plugin_config

        cfg = get_plugin_config(self.name)
        cooldown_days = int(cfg.get("cooldown_days") or DEFAULT_SERIES_COOLDOWN_DAYS)
        return run_series_enrichment(
            budget_seconds,
            context,
            cooldown_days=cooldown_days,
            force=bool(getattr(context, "force", False)),
        )
