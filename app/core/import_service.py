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
"""External collection import parsers, dry-run classifier, and FRBR commit service (C161)."""

from __future__ import annotations

import csv
import io
import logging
import re
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import quote

import requests
from sqlalchemy import delete, or_, select
from sqlalchemy.exc import SQLAlchemyError

from app.core.cache import cache
from app.core.f3_validation import ISBNValidationError, normalize_isbn
from app.core.frbr_service import derive_sort_title
from app.core.metadata_lake_service import MetadataLakeService, normalize_identifier
from app.core.taxonomy import MediaCategory, MediaFormat
from app.db import db
from app.db.models import (
    ITEM_VISIBILITIES,
    Contributor,
    Expression,
    ExpressionContribution,
    Item,
    ItemStatusLog,
    Manifestation,
    RawMetadataSnapshot,
    SocialFeedback,
    UserWorkIntent,
    Work,
    WorkContribution,
)
from app.utils.http_client import is_safe_url

logger = logging.getLogger(__name__)

MAX_IMPORT_BYTES = 10 * 1024 * 1024  # 10 MB
MAX_IMPORT_ROWS = 5000
PREVIEW_TTL_SECONDS = 1800

_FORMULA_PREFIX_CHARS = ("=", "+", "-", "@", "\t", "\r")
_PLACEHOLDER_CATALOG_NUMBERS = frozenset({"none", "n/a", "na", "-", "null", "unknown"})


class ExternalImportUpstreamError(RuntimeError):
    """Raised when an external import upstream API fails or times out."""

    def __init__(self, message: str, *, status_code: int = 502) -> None:
        super().__init__(message)
        self.status_code = status_code


def _normalize_catalog_number(value: Any) -> str | None:
    """Normalize Discogs catalog numbers, stripping placeholder values such as 'none' or 'n/a'."""
    text = sanitize_csv_cell(value)
    if not text or text.lower() in _PLACEHOLDER_CATALOG_NUMBERS:
        return None
    return text


def sanitize_csv_cell(value: Any) -> str:
    """Neutralize spreadsheet formula prefixes (=, +, -, @, tab, CR) on imported strings."""
    if value is None:
        return ""
    text = str(value).strip()
    while text and text[0] in _FORMULA_PREFIX_CHARS:
        text = text[1:].lstrip()
    return text


def _clean_goodreads_isbn(raw: Any) -> str | None:
    """Extract clean ISBN digits/X from Goodreads `=\"978...\"` wrapped values."""
    if raw is None:
        return None
    text = str(raw).strip().strip("=").strip('"').strip()
    cleaned = re.sub(r"[-\s]+", "", text).upper()
    if re.fullmatch(r"[\dX]{10,13}", cleaned):
        return cleaned
    return None


def _parse_int(raw: Any) -> int | None:
    text = sanitize_csv_cell(raw)
    if not text:
        return None
    try:
        return int(float(text))
    except (TypeError, ValueError):
        return None


def _parse_date(raw: Any) -> datetime | None:
    text = sanitize_csv_cell(raw)
    if not text:
        return None
    normalized_iso = text[:-1] + "+00:00" if text.endswith("Z") else text
    try:
        parsed = datetime.fromisoformat(normalized_iso)
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
    except ValueError:
        pass
    for fmt in ("%Y/%m/%d", "%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y", "%b %d, %Y", "%B %d, %Y", "%Y-%m", "%Y"):
        try:
            return datetime.strptime(text, fmt).replace(tzinfo=UTC)
        except ValueError:
            continue
    return None


def _normalize_import_isbn13(isbn13: Any, isbn10: Any) -> str | None:
    """Resolve and normalize ISBN-13 / ISBN-10 candidates to canonical 13-digit ISBN-13."""
    for candidate in (isbn13, isbn10):
        if not candidate or not isinstance(candidate, str):
            continue
        cleaned = re.sub(r"[-\s]+", "", candidate.strip()).upper()
        if not cleaned:
            continue
        try:
            normalized = normalize_isbn(cleaned)
            if normalized:
                return normalized
        except ISBNValidationError:
            if len(cleaned) == 13 and cleaned.isdigit():
                return cleaned
    return None


def _map_goodreads_format(binding: str) -> str:
    lowered = binding.lower()
    if "kindle" in lowered or "ebook" in lowered or "e-book" in lowered:
        return MediaFormat.EBOOK
    if "audio" in lowered:
        return MediaFormat.AUDIOBOOK_DIGITAL
    return MediaFormat.BOOK


def _map_discogs_format(fmt: str) -> str:
    lowered = fmt.lower()
    if "vinyl" in lowered or "lp" in lowered or '12"' in lowered or '7"' in lowered:
        return MediaFormat.VINYL
    if "cassette" in lowered:
        return MediaFormat.CASSETTE
    if "blu-ray" in lowered or "bluray" in lowered:
        return MediaFormat.BLURAY
    if "dvd" in lowered:
        return MediaFormat.DVD
    if "cd" in lowered:
        return MediaFormat.CD
    return MediaFormat.VINYL


def _map_goodreads_status(shelf: str) -> str:
    lowered = shelf.lower().strip()
    if lowered == "read":
        return "read"
    if lowered in ("currently-reading", "currently reading"):
        return "reading"
    return "want_to_read"


def parse_goodreads_csv(csv_text: str) -> list[dict[str, Any]]:
    """Parse Goodreads library export CSV into sanitized normalized row dicts."""
    if len(csv_text.encode("utf-8")) > MAX_IMPORT_BYTES:
        raise ValueError("CSV upload exceeds 10 MB maximum size")

    reader = csv.DictReader(io.StringIO(csv_text))
    if not reader.fieldnames or "Title" not in reader.fieldnames:
        raise ValueError("Invalid Goodreads CSV: missing 'Title' column")

    rows: list[dict[str, Any]] = []
    for idx, raw_row in enumerate(reader):
        if idx >= MAX_IMPORT_ROWS:
            raise ValueError(f"CSV upload exceeds maximum of {MAX_IMPORT_ROWS} rows")

        title = sanitize_csv_cell(raw_row.get("Title"))
        author = sanitize_csv_cell(raw_row.get("Author"))
        raw_isbn13 = _clean_goodreads_isbn(raw_row.get("ISBN13"))
        raw_isbn10 = _clean_goodreads_isbn(raw_row.get("ISBN"))
        isbn13 = _normalize_import_isbn13(raw_isbn13, raw_isbn10)
        publisher = sanitize_csv_cell(raw_row.get("Publisher"))
        pub_year = _parse_int(raw_row.get("Year Published")) or _parse_int(raw_row.get("Original Publication Year"))
        shelf = sanitize_csv_cell(raw_row.get("Exclusive Shelf")) or "read"
        date_read = _parse_date(raw_row.get("Date Read"))
        rating = _parse_int(raw_row.get("My Rating"))
        if rating is not None and (rating < 1 or rating > 5):
            rating = None
        raw_shelves = sanitize_csv_cell(raw_row.get("Bookshelves"))
        genres = [
            s.strip() for s in raw_shelves.split(",") if s.strip() and s.strip().lower() not in ("read", "to-read", "currently-reading")
        ]
        binding = sanitize_csv_cell(raw_row.get("Binding"))
        external_id = sanitize_csv_cell(raw_row.get("Book Id")) or isbn13 or raw_isbn10 or f"row-{idx + 1}"

        sanitized_raw = {sanitize_csv_cell(k): sanitize_csv_cell(v) for k, v in raw_row.items() if k is not None}
        rows.append(
            {
                "row_index": idx + 1,
                "source": "goodreads_csv",
                "external_id": external_id,
                "title": title,
                "authors": [author] if author else [],
                "isbn13": isbn13,
                "isbn10": raw_isbn10,
                "identifier": isbn13 or raw_isbn10,
                "publisher": publisher or None,
                "publication_year": pub_year,
                "format": _map_goodreads_format(binding),
                "media_category": MediaCategory.TEXT,
                "exclusive_shelf": shelf.lower(),
                "status": _map_goodreads_status(shelf),
                "date_read": date_read.isoformat() if date_read else None,
                "my_rating": rating,
                "genres": genres,
                "physical_location": None,
                "raw_payload": sanitized_raw,
            }
        )
    return rows


def parse_discogs_csv(csv_text: str) -> list[dict[str, Any]]:
    """Parse Discogs collection export CSV into sanitized normalized row dicts."""
    if len(csv_text.encode("utf-8")) > MAX_IMPORT_BYTES:
        raise ValueError("CSV upload exceeds 10 MB maximum size")

    reader = csv.DictReader(io.StringIO(csv_text))
    if not reader.fieldnames or ("Title" not in reader.fieldnames and "release_id" not in reader.fieldnames):
        raise ValueError("Invalid Discogs CSV: missing 'Title' or 'release_id' column")

    rows: list[dict[str, Any]] = []
    for idx, raw_row in enumerate(reader):
        if idx >= MAX_IMPORT_ROWS:
            raise ValueError(f"CSV upload exceeds maximum of {MAX_IMPORT_ROWS} rows")

        title = sanitize_csv_cell(raw_row.get("Title"))
        artist = sanitize_csv_cell(raw_row.get("Artist"))
        release_id = sanitize_csv_cell(raw_row.get("release_id")) or f"row-{idx + 1}"
        label = sanitize_csv_cell(raw_row.get("Label"))
        catalog_number = _normalize_catalog_number(raw_row.get("Catalog#"))
        fmt = sanitize_csv_cell(raw_row.get("Format"))
        pub_year = _parse_int(raw_row.get("Released"))
        folder = sanitize_csv_cell(raw_row.get("CollectionFolder"))
        rating = _parse_int(raw_row.get("Rating"))
        if rating is not None and (rating < 1 or rating > 5):
            rating = None

        sanitized_raw = {sanitize_csv_cell(k): sanitize_csv_cell(v) for k, v in raw_row.items() if k is not None}
        rows.append(
            {
                "row_index": idx + 1,
                "source": "discogs_csv",
                "external_id": release_id,
                "title": title,
                "authors": [artist] if artist else [],
                "isbn13": None,
                "isbn10": None,
                "identifier": catalog_number or release_id,
                "catalog_number": catalog_number or None,
                "publisher": label or None,
                "publication_year": pub_year,
                "format": _map_discogs_format(fmt),
                "media_category": MediaCategory.MUSIC,
                "exclusive_shelf": "owned",
                "status": "want_to_listen",
                "date_read": None,
                "my_rating": rating,
                "genres": [],
                "physical_location": folder or None,
                "raw_payload": sanitized_raw,
            }
        )
    return rows


def fetch_discogs_user_collection(username: str, token: str | None = None, *, max_rows: int = 1000) -> list[dict[str, Any]]:
    """Fetch a user's Discogs collection via the public/authenticated Discogs API."""
    clean_user = sanitize_csv_cell(username)
    if not clean_user:
        raise ValueError("Discogs username is required")

    effective_max = max(1, min(max_rows, MAX_IMPORT_ROWS))
    headers = {"User-Agent": "iqoqo/1.3.1 (https://iqoqo.org; dev@kruk.me)"}
    if token:
        headers["Authorization"] = f"Discogs token={token.strip()}"

    releases: list[dict[str, Any]] = []
    page = 1
    total_pages = 1
    while page <= total_pages and len(releases) < effective_max:
        url = f"https://api.discogs.com/users/{quote(clean_user, safe='')}/collection/folders/0/releases?per_page=100&page={page}"
        if not is_safe_url(url):
            raise ValueError("Unsafe Discogs URL")
        try:
            resp = requests.get(url, headers=headers, timeout=10.0)
        except requests.Timeout as exc:
            raise ExternalImportUpstreamError("Discogs API request timed out", status_code=503) from exc
        except requests.RequestException as exc:
            raise ExternalImportUpstreamError(f"Discogs API request failed: {exc}", status_code=502) from exc

        if resp.status_code == 429:
            raise ExternalImportUpstreamError(
                "Discogs API rate limit exceeded; retry later, add a personal token, or upload a CSV export",
                status_code=503,
            )
        if resp.status_code >= 500:
            raise ExternalImportUpstreamError(f"Discogs API returned HTTP {resp.status_code}", status_code=502)
        if resp.status_code != 200:
            raise ValueError(f"Discogs API returned HTTP {resp.status_code}")

        try:
            payload = resp.json() or {}
        except ValueError as exc:
            raise ExternalImportUpstreamError("Discogs API returned invalid JSON", status_code=502) from exc

        page_releases = payload.get("releases") or []
        releases.extend(page_releases)
        pagination = payload.get("pagination") or {}
        try:
            total_pages = max(1, int(pagination.get("pages") or 1))
        except (TypeError, ValueError):
            total_pages = 1
        if not page_releases:
            break
        page += 1

    releases = releases[:effective_max]
    rows: list[dict[str, Any]] = []
    for idx, rel in enumerate(releases):
        info = rel.get("basic_information") or {}
        title = sanitize_csv_cell(info.get("title"))
        artists = [sanitize_csv_cell(a.get("name")) for a in (info.get("artists") or []) if isinstance(a, dict) and a.get("name")]
        labels = info.get("labels") or []
        label_name = sanitize_csv_cell(labels[0].get("name")) if labels and isinstance(labels[0], dict) else None
        catno = _normalize_catalog_number(labels[0].get("catno")) if labels and isinstance(labels[0], dict) else None
        formats = info.get("formats") or []
        fmt_name = sanitize_csv_cell(formats[0].get("name")) if formats and isinstance(formats[0], dict) else "vinyl"
        release_id = str(rel.get("id") or info.get("id") or f"api-{idx + 1}")
        rows.append(
            {
                "row_index": idx + 1,
                "source": "discogs_api",
                "external_id": release_id,
                "title": title,
                "authors": artists,
                "isbn13": None,
                "isbn10": None,
                "identifier": catno or release_id,
                "catalog_number": catno or None,
                "publisher": label_name or None,
                "publication_year": _parse_int(info.get("year")),
                "format": _map_discogs_format(fmt_name),
                "media_category": MediaCategory.MUSIC,
                "exclusive_shelf": "owned",
                "status": "want_to_listen",
                "date_read": None,
                "my_rating": _parse_int(rel.get("rating")) or None,
                "genres": [sanitize_csv_cell(g) for g in (info.get("genres") or []) if g],
                "physical_location": None,
                "raw_payload": rel,
            }
        )
    return rows


def _find_matching_manifestation(row: dict[str, Any]) -> Manifestation | None:
    isbn13 = _normalize_import_isbn13(row.get("isbn13"), row.get("isbn10"))
    isbn10 = row.get("isbn10")
    catno = _normalize_catalog_number(row.get("catalog_number"))
    title = row.get("title")

    conditions = []
    if isbn13:
        conditions.append(Manifestation.isbn13 == isbn13)
    if isbn10 and isbn10 != isbn13:
        conditions.append(Manifestation.isbn13 == isbn10)
    if catno:
        conditions.append(Manifestation.catalog_number == catno)
    if conditions:
        manif = db.session.execute(select(Manifestation).where(or_(*conditions)).limit(1)).scalar_one_or_none()
        if manif is not None:
            return manif

    if title:
        return (
            db.session.execute(
                select(Manifestation)
                .join(Expression, Manifestation.expression_id == Expression.id)
                .join(Work, Expression.work_id == Work.id)
                .where(Work.title == title, Manifestation.format == row.get("format"))
                .limit(1)
            )
            .scalars()
            .first()
        )
    return None


def _chunked(values: list[str], size: int = 500) -> list[list[str]]:
    return [values[idx : idx + size] for idx in range(0, len(values), size)]


def _prefetch_preview_manifestations(
    rows: list[dict[str, Any]],
) -> tuple[dict[str, int], dict[str, int], dict[tuple[str, str | None], int]]:
    """Batch-load matching Manifestation IDs for preview rows in chunked SQL IN queries."""
    isbns = sorted(
        {
            val
            for row in rows
            for val in (row.get("isbn13"), row.get("isbn10"), _normalize_import_isbn13(row.get("isbn13"), row.get("isbn10")))
            if val
        }
    )
    catnos = sorted({c for row in rows if (c := _normalize_catalog_number(row.get("catalog_number")))})
    titles = sorted({t for row in rows if (t := row.get("title"))})

    by_isbn: dict[str, int] = {}
    for chunk in _chunked(isbns):
        for mid, isbn_val in db.session.execute(
            select(Manifestation.id, Manifestation.isbn13).where(Manifestation.isbn13.in_(chunk))
        ).all():
            if isbn_val:
                by_isbn.setdefault(isbn_val, int(mid))

    by_catno: dict[str, int] = {}
    for chunk in _chunked(catnos):
        for mid, catno_val in db.session.execute(
            select(Manifestation.id, Manifestation.catalog_number).where(Manifestation.catalog_number.in_(chunk))
        ).all():
            if catno_val:
                by_catno.setdefault(catno_val, int(mid))

    by_title_fmt: dict[tuple[str, str | None], int] = {}
    for chunk in _chunked(titles):
        for mid, work_title, fmt in db.session.execute(
            select(Manifestation.id, Work.title, Manifestation.format)
            .join(Expression, Manifestation.expression_id == Expression.id)
            .join(Work, Expression.work_id == Work.id)
            .where(Work.title.in_(chunk))
        ).all():
            by_title_fmt.setdefault((work_title, fmt), int(mid))

    return by_isbn, by_catno, by_title_fmt


def preview_import_rows(
    user_id: uuid.UUID,
    source: str,
    rows: list[dict[str, Any]],
    *,
    skip_owned: bool = True,
    import_to_read_as_wishlist: bool = True,
) -> dict[str, Any]:
    """Classify parsed import rows without mutating catalog or inventory tables."""
    owned_manif_ids = set(
        db.session.execute(select(Item.manifestation_id).where(Item.owner_id == user_id, Item.collection_status != "wish_list"))
        .scalars()
        .all()
    )
    by_isbn, by_catno, by_title_fmt = _prefetch_preview_manifestations(rows)

    counts = {
        "total": len(rows),
        "matched_existing": 0,
        "will_create_new": 0,
        "duplicate_already_owned": 0,
        "unresolvable": 0,
    }
    classified_rows: list[dict[str, Any]] = []

    for row in rows:
        title = row.get("title")
        if not title:
            status_cls = "unresolvable"
        else:
            catno = _normalize_catalog_number(row.get("catalog_number"))
            norm_isbn13 = _normalize_import_isbn13(row.get("isbn13"), row.get("isbn10"))
            existing_manif_id = (
                by_isbn.get(str(row.get("isbn13") or ""))
                or (by_isbn.get(norm_isbn13) if norm_isbn13 else None)
                or by_isbn.get(str(row.get("isbn10") or ""))
                or (by_catno.get(catno) if catno else None)
                or by_title_fmt.get((str(title), row.get("format")))
            )
            if existing_manif_id is not None:
                if skip_owned and existing_manif_id in owned_manif_ids:
                    status_cls = "duplicate_already_owned"
                else:
                    status_cls = "matched_existing"
            else:
                status_cls = "will_create_new"

        counts[status_cls] += 1
        if len(classified_rows) < 100:
            classified_rows.append(
                {
                    "row_index": row["row_index"],
                    "title": row["title"],
                    "authors": row["authors"],
                    "identifier": row.get("identifier"),
                    "format": row.get("format"),
                    "classification": status_cls,
                    "exclusive_shelf": row.get("exclusive_shelf"),
                }
            )

    preview_id = uuid.uuid4().hex
    cache_key = f"import:preview:{user_id}:{preview_id}"
    preview_payload: dict[str, Any] = {
        "source": source,
        "rows": rows,
        "skip_owned": skip_owned,
        "import_to_read_as_wishlist": import_to_read_as_wishlist,
    }
    cache.set(
        cache_key,
        preview_payload,
        timeout=PREVIEW_TTL_SECONDS,
    )
    # Persist durable copy in PostgreSQL Metadata Lake so separate Celery/Gunicorn workers never lose previews
    try:
        MetadataLakeService.record_snapshot(
            source="import_preview",
            external_id=f"{user_id}:{preview_id}",
            payload=preview_payload,
        )
        db.session.commit()
    except SQLAlchemyError as exc:
        db.session.rollback()
        logger.warning("Failed to persist import preview snapshot %s: %s", preview_id, exc)

    return {
        "preview_id": preview_id,
        "source": source,
        "counts": counts,
        "rows": classified_rows,
    }


def get_cached_preview(user_id: uuid.UUID, preview_id: str) -> dict[str, Any] | None:
    """Retrieve a user-scoped import preview payload from Valkey/Redis or Metadata Lake fallback."""
    cache_key = f"import:preview:{user_id}:{preview_id}"
    cached = cache.get(cache_key)
    if isinstance(cached, dict):
        return cached

    snapshot = (
        db.session.execute(
            select(RawMetadataSnapshot)
            .where(
                RawMetadataSnapshot.source == "import_preview",
                RawMetadataSnapshot.external_id == f"{user_id}:{preview_id}",
            )
            .order_by(RawMetadataSnapshot.id.desc())
            .limit(1)
        )
        .scalars()
        .first()
    )
    if snapshot is not None and isinstance(snapshot.payload, dict):
        cache.set(cache_key, snapshot.payload, timeout=PREVIEW_TTL_SECONDS)
        return snapshot.payload
    return None


def cleanup_import_preview(user_id: uuid.UUID, preview_id: str) -> None:
    """Remove transient preview cache entry, snapshot blob, and expired import_preview rows."""
    cache.delete(f"import:preview:{user_id}:{preview_id}")
    cutoff = datetime.now(UTC) - timedelta(seconds=PREVIEW_TTL_SECONDS)
    try:
        db.session.execute(
            delete(RawMetadataSnapshot).where(
                RawMetadataSnapshot.source == "import_preview",
                or_(
                    RawMetadataSnapshot.external_id == f"{user_id}:{preview_id}",
                    RawMetadataSnapshot.fetched_at < cutoff,
                ),
            )
        )
        db.session.commit()
    except SQLAlchemyError as exc:
        db.session.rollback()
        logger.warning("Failed to purge import preview snapshot %s: %s", preview_id, exc)


def execute_import_rows(
    user_id: uuid.UUID,
    source: str,
    rows: list[dict[str, Any]],
    *,
    skip_owned: bool = True,
    import_to_read_as_wishlist: bool = True,
    visibility: str = "private",
    progress_cb: Any = None,
) -> dict[str, Any]:
    """Persist validated import rows into Metadata Lake + FRBR tiers with per-row isolation."""
    norm_vis = visibility if visibility in ITEM_VISIBILITIES else "private"
    is_hidden = norm_vis != "public"

    created_items = 0
    created_wishlist = 0
    skipped_owned = 0
    failed = 0
    total = len(rows)

    for idx, row in enumerate(rows):
        try:
            title = (row.get("title") or "").strip()
            if not title:
                failed += 1
                continue

            manif = _find_matching_manifestation(row)
            if manif is None:
                work_meta: dict[str, Any] = {}
                if row.get("authors"):
                    work_meta["authors"] = row["authors"]
                if row.get("genres"):
                    work_meta["genres"] = row["genres"]

                work = Work(title=title, sort_title=derive_sort_title(title), meta=work_meta)
                db.session.add(work)
                db.session.flush()

                is_music = row.get("media_category") == MediaCategory.MUSIC
                expr = Expression(
                    work_id=work.id,
                    content_type=row.get("media_category") or MediaCategory.TEXT,
                    language="en",
                )
                db.session.add(expr)
                db.session.flush()

                for seq, author_name in enumerate(row.get("authors") or []):
                    contrib = db.session.execute(
                        select(Contributor).where(Contributor.name == author_name, Contributor.type == "person")
                    ).scalar_one_or_none()
                    if contrib is None:
                        contrib = Contributor(name=author_name, type="person")
                        db.session.add(contrib)
                        db.session.flush()
                    if is_music:
                        db.session.add(
                            ExpressionContribution(
                                expression_id=expr.id,
                                contributor_id=contrib.id,
                                role="performer",
                                sequence=seq,
                            )
                        )
                    else:
                        db.session.add(
                            WorkContribution(
                                work_id=work.id,
                                contributor_id=contrib.id,
                                role="author",
                                sequence=seq,
                            )
                        )

                raw_pub = row.get("publisher")
                clean_pub = str(raw_pub).strip()[:255] if isinstance(raw_pub, str) and raw_pub.strip() else None
                raw_fmt = row.get("format") or MediaFormat.BOOK
                clean_fmt = str(raw_fmt).strip().lower()[:50] if str(raw_fmt).strip() else MediaFormat.BOOK
                manif = Manifestation(
                    expression_id=expr.id,
                    isbn13=_normalize_import_isbn13(row.get("isbn13"), row.get("isbn10")),
                    catalog_number=_normalize_catalog_number(row.get("catalog_number")),
                    publisher=clean_pub,
                    label=clean_pub if is_music else None,
                    publication_year=row.get("publication_year"),
                    format=clean_fmt,
                    format_type=clean_fmt,
                    meta={"title": title},
                )
                db.session.add(manif)
                db.session.flush()
            else:
                work = manif.expression.work if manif.expression else None

            MetadataLakeService.record_snapshot(
                source=row.get("source") or source,
                external_id=str(row.get("external_id") or manif.id),
                payload=row.get("raw_payload") or row,
                identifier_norm=normalize_identifier(row.get("identifier")),
                media_category=row.get("media_category"),
                manifestation_id=manif.id,
                work_id=work.id if work else None,
            )

            if row.get("exclusive_shelf") == "to-read" and import_to_read_as_wishlist and work is not None:
                existing_intent = db.session.execute(
                    select(UserWorkIntent).where(
                        UserWorkIntent.user_id == user_id,
                        UserWorkIntent.work_id == work.id,
                    )
                ).scalar_one_or_none()
                if existing_intent is None:
                    db.session.add(
                        UserWorkIntent(
                            user_id=user_id,
                            work_id=work.id,
                            expression_id=manif.expression_id,
                            manifestation_id=manif.id,
                            status="want_to_read",
                            is_hidden=is_hidden,
                        )
                    )
                    created_wishlist += 1
            elif skip_owned and (
                db.session.execute(
                    select(Item.id).where(
                        Item.owner_id == user_id,
                        Item.manifestation_id == manif.id,
                        Item.collection_status != "wish_list",
                    )
                ).scalar_one_or_none()
                is not None
            ):
                skipped_owned += 1
            else:
                default_status = "want_to_listen" if row.get("media_category") == MediaCategory.MUSIC else "want_to_read"
                new_item = Item(
                    manifestation_id=manif.id,
                    owner_id=user_id,
                    status=row.get("status") or default_status,
                    collection_status="available",
                    physical_location=row.get("physical_location"),
                    visibility=norm_vis,
                    is_hidden=is_hidden,
                )
                db.session.add(new_item)
                db.session.flush()

                if row.get("date_read"):
                    parsed_read_dt = _parse_date(row["date_read"])
                    if parsed_read_dt:
                        db.session.add(
                            ItemStatusLog(
                                item_id=new_item.id,
                                user_id=user_id,
                                old_status="reading",
                                new_status="read",
                                changed_at=parsed_read_dt,
                            )
                        )
                created_items += 1

            rating = row.get("my_rating")
            if rating and work is not None:
                existing_fb = db.session.execute(
                    select(SocialFeedback).where(
                        SocialFeedback.user_id == user_id,
                        SocialFeedback.work_id == work.id,
                    )
                ).scalar_one_or_none()
                if existing_fb is None:
                    db.session.add(
                        SocialFeedback(
                            user_id=user_id,
                            work_id=work.id,
                            rating=int(rating),
                        )
                    )

            db.session.commit()
        except (SQLAlchemyError, ValueError, TypeError) as exc:
            db.session.rollback()
            logger.warning("Import row %s failed: %s", row.get("row_index"), exc)
            failed += 1

        if progress_cb and ((idx + 1) % 20 == 0 or (idx + 1) == total):
            progress_cb(idx + 1, total)

    return {
        "total": total,
        "created_items": created_items,
        "created_wishlist": created_wishlist,
        "skipped_owned": skipped_owned,
        "failed": failed,
    }
