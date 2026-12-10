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
"""Metadata Lake service for raw external payload staging and zero-egress replay (C160)."""

from __future__ import annotations

import hashlib
import json
import logging
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm.attributes import flag_modified

from app.db import db
from app.db.core import Manifestation, RawMetadataSnapshot, Work

logger = logging.getLogger(__name__)

_SECRET_KEY_SUBSTRINGS: tuple[str, ...] = (
    "api_key",
    "apikey",
    "token",
    "secret",
    "password",
    "authorization",
    "cookie",
    "x-api-key",
    "bearer",
)


def _is_sensitive_key(key: str) -> bool:
    lowered = key.strip().lower()
    return any(pattern in lowered for pattern in _SECRET_KEY_SUBSTRINGS)


def sanitize_metadata_payload(value: Any) -> Any:
    """Recursively strip credential/auth keys from raw provider payloads before staging."""
    if isinstance(value, dict):
        cleaned: dict[str, Any] = {}
        for k, v in value.items():
            key_str = str(k)
            if _is_sensitive_key(key_str):
                continue
            cleaned[key_str] = sanitize_metadata_payload(v)
        return cleaned
    if isinstance(value, list):
        return [sanitize_metadata_payload(item) for item in value]
    if isinstance(value, tuple):
        return [sanitize_metadata_payload(item) for item in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def canonical_payload_sha256(sanitized_payload: Any) -> str:
    """Compute deterministic SHA-256 digest over canonicalized JSON payload."""
    canonical = json.dumps(sanitized_payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def normalize_identifier(raw: str | None) -> str | None:
    """Normalize ISBN/EAN/UPC strings for lake indexing."""
    if not raw:
        return None
    clean = str(raw).strip().replace("-", "").replace(" ", "").upper()
    return clean[:64] if clean else None


def _extract_replay_fields(payload: dict[str, Any]) -> dict[str, Any]:
    """Extract normalized Work/Manifestation fields strictly from a stored payload (zero network egress)."""
    title = payload.get("title") or payload.get("Title")
    publisher = payload.get("publisher") or payload.get("Publisher")
    raw_authors = payload.get("authors") or payload.get("Authors") or payload.get("author") or payload.get("artist")
    authors: list[str] = []
    if isinstance(raw_authors, list):
        for a in raw_authors:
            if isinstance(a, dict) and a.get("name"):
                authors.append(str(a["name"]).strip())
            elif isinstance(a, str) and a.strip():
                authors.append(a.strip())
    elif isinstance(raw_authors, str) and raw_authors.strip():
        authors.append(raw_authors.strip())

    raw_genres = payload.get("genres") or payload.get("subjects") or payload.get("Categories")
    genres: list[str] = []
    if isinstance(raw_genres, list):
        genres = [str(g).strip() for g in raw_genres if isinstance(g, str) and g.strip()]
    elif isinstance(raw_genres, str) and raw_genres.strip():
        genres = [raw_genres.strip()]

    pub_year = payload.get("publication_year") or payload.get("publish_year") or payload.get("year")
    parsed_year: int | None = None
    if pub_year is not None:
        try:
            parsed_year = int(str(pub_year)[:4])
        except (TypeError, ValueError):
            parsed_year = None

    return {
        "title": str(title).strip() if isinstance(title, str) and title.strip() else None,
        "publisher": str(publisher).strip() if isinstance(publisher, str) and publisher.strip() else None,
        "authors": authors,
        "genres": genres,
        "publication_year": parsed_year,
        "description": (
            str(payload.get("description")).strip()
            if isinstance(payload.get("description"), str) and payload.get("description", "").strip()
            else None
        ),
    }


class MetadataLakeService:
    """Service managing raw provider payload ingestion, deduplication, and offline replay."""

    @staticmethod
    def record_snapshot(
        source: str,
        external_id: str,
        payload: dict[str, Any] | list[Any],
        *,
        identifier_norm: str | None = None,
        media_category: str | None = None,
        schema_version: str = "1.0",
        manifestation_id: int | None = None,
        work_id: int | None = None,
        commit: bool = False,
    ) -> RawMetadataSnapshot | None:
        """Persist or deduplicate a sanitized raw provider payload without failing caller workflows."""
        clean_source = (source or "unknown").strip().lower()[:64] or "unknown"
        clean_ext_id = (external_id or "unknown").strip()[:255] or "unknown"
        sanitized = sanitize_metadata_payload(payload if isinstance(payload, (dict, list)) else {"raw": payload})
        digest = canonical_payload_sha256(sanitized)
        norm_ident = normalize_identifier(identifier_norm)
        now = datetime.now(UTC)

        try:
            with db.session.begin_nested():
                existing = db.session.execute(
                    select(RawMetadataSnapshot).where(
                        RawMetadataSnapshot.source == clean_source,
                        RawMetadataSnapshot.external_id == clean_ext_id,
                        RawMetadataSnapshot.payload_sha256 == digest,
                    )
                ).scalar_one_or_none()
                if existing is not None:
                    existing.last_seen_at = now
                    if norm_ident and not existing.identifier_norm:
                        existing.identifier_norm = norm_ident
                    if media_category and not existing.media_category:
                        existing.media_category = media_category[:64]
                    if manifestation_id and not existing.manifestation_id:
                        existing.manifestation_id = manifestation_id
                    if work_id and not existing.work_id:
                        existing.work_id = work_id
                    snapshot = existing
                else:
                    snapshot = RawMetadataSnapshot(
                        source=clean_source,
                        external_id=clean_ext_id,
                        identifier_norm=norm_ident,
                        media_category=media_category[:64] if media_category else None,
                        schema_version=(schema_version or "1.0")[:16],
                        payload=sanitized,
                        payload_sha256=digest,
                        fetched_at=now,
                        last_seen_at=now,
                        manifestation_id=manifestation_id,
                        work_id=work_id,
                    )
                    db.session.add(snapshot)
                db.session.flush()
            if commit:
                db.session.commit()
            return snapshot
        except (SQLAlchemyError, ValueError, TypeError, OSError) as exc:
            logger.warning("MetadataLakeService.record_snapshot skipped (%s/%s): %s", clean_source, clean_ext_id, exc)
            return None

    @staticmethod
    def replay_snapshot(snapshot_id: int, *, dry_run: bool = False) -> dict[str, Any]:
        """Re-normalize a staged snapshot into FRBR fields without any outbound HTTP calls."""
        snapshot = db.session.get(RawMetadataSnapshot, snapshot_id)
        if snapshot is None:
            raise LookupError(f"Metadata snapshot {snapshot_id} not found")

        payload = snapshot.payload if isinstance(snapshot.payload, dict) else {}
        extracted = _extract_replay_fields(payload)
        updated_fields: list[str] = []

        manif = db.session.get(Manifestation, snapshot.manifestation_id) if snapshot.manifestation_id else None
        work = db.session.get(Work, snapshot.work_id) if snapshot.work_id else None
        if work is None and manif and manif.expression and manif.expression.work:
            work = manif.expression.work

        if work is not None:
            work_meta = dict(work.meta or {})
            work_prov = dict(work_meta.get("_provenance") or {})
            if extracted["authors"] and not work_meta.get("authors"):
                updated_fields.append("work.meta.authors")
                if not dry_run:
                    work_meta["authors"] = extracted["authors"]
                    work_prov["authors"] = snapshot.source
            if extracted["genres"] and not work_meta.get("genres"):
                updated_fields.append("work.meta.genres")
                if not dry_run:
                    work_meta["genres"] = extracted["genres"]
                    work_prov["genres"] = snapshot.source
            if extracted["description"] and not work_meta.get("description"):
                updated_fields.append("work.meta.description")
                if not dry_run:
                    work_meta["description"] = extracted["description"]
                    work_prov["description"] = snapshot.source
            if not dry_run and work_prov:
                work_meta["_provenance"] = work_prov
                work.meta = work_meta
                flag_modified(work, "meta")

        if manif is not None:
            manif_meta = dict(manif.meta or {})
            manif_prov = dict(manif_meta.get("_provenance") or {})
            if extracted["publisher"] and not manif.publisher:
                updated_fields.append("manifestation.publisher")
                if not dry_run:
                    manif.publisher = extracted["publisher"]
                    manif_meta["publisher"] = extracted["publisher"]
                    manif_prov["publisher"] = snapshot.source
            if extracted["publication_year"] and not manif.publication_year:
                updated_fields.append("manifestation.publication_year")
                if not dry_run:
                    manif.publication_year = extracted["publication_year"]
                    manif_prov["publication_year"] = snapshot.source
            if not dry_run and manif_prov:
                manif_meta["_provenance"] = manif_prov
                manif.meta = manif_meta
                flag_modified(manif, "meta")

        if not dry_run and updated_fields:
            db.session.commit()

        return {
            "snapshot_id": snapshot.id,
            "source": snapshot.source,
            "external_id": snapshot.external_id,
            "dry_run": dry_run,
            "extracted": extracted,
            "updated_fields": updated_fields,
            "manifestation_id": manif.id if manif else snapshot.manifestation_id,
            "work_id": work.id if work else snapshot.work_id,
        }
