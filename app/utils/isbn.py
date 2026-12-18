"""ISBN metadata lookup utilities.

Provides ISBN canonicalization and metadata retrieval from two upstream
services, tried in order:

1. **Google Books API** – fast, high availability, good English coverage.
2. **Open Library Books API** – broader language coverage, open data.

Both services are queried with a shared retry policy (3 attempts, 1.5×
exponential back-off) and generous connection / read timeouts so that
slow cold-start DNS or TLS negotiation does not immediately return a 404
to the caller.

Typical usage::

    from app.utils.isbn import canonicalize_isbn, fetch_isbn_metadata

    isbn = canonicalize_isbn(raw_input)
    if isbn is None:
        return error("Invalid ISBN")
    meta = fetch_isbn_metadata(isbn)
    if meta is None:
        return error("Book not found")
"""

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

import logging
import os
import re
import time
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from app.core.telemetry import record_outbound_telemetry

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Provider outcome representation
# ---------------------------------------------------------------------------


class ISBNProviderOutcomeStatus(StrEnum):
    """Status classification for an external ISBN provider attempt."""

    SUCCESS = "success"
    NO_RESULT = "no_result"
    TRANSIENT_FAILURE = "transient_failure"


@dataclass
class ISBNProviderOutcome:
    """Internal outcome model for external ISBN metadata queries."""

    status: ISBNProviderOutcomeStatus
    metadata: dict[str, Any] | None = None
    provider: str = ""
    error_detail: str | None = None


# ---------------------------------------------------------------------------
# HTTP session configuration
# ---------------------------------------------------------------------------

# (connect timeout, read timeout) in seconds.
# Connect: time to establish TCP + TLS with the upstream host.
# Read: time to receive the full response body after the connection is open.
_CONNECT_TIMEOUT: int = 3
_READ_TIMEOUT: int = 7

# Retry policy: 3 attempts on transient errors.
# Delays after failures: ~0.5 s, ~1 s, ~2 s.
_RETRY_POLICY = Retry(
    total=3,
    backoff_factor=0.5,
    status_forcelist=[429, 500, 502, 503, 504],
    allowed_methods=["GET"],
    raise_on_status=False,
)


def _make_session(max_retries: int | None = None) -> requests.Session:
    """Return a :class:`requests.Session` with the shared retry adapter mounted.

    A new session is created per call so that the retry state is never shared
    across different ISBN lookups happening in parallel request threads.

    Args:
        max_retries: Optional retry override. Pass ``0`` to disable urllib3
            retries (single attempt) for bounded optional enrichment calls.
    """
    session = requests.Session()
    session.headers.update({"User-Agent": "iqoqo-catalog-app/1.0 (contact@iqoqo.cc)"})
    retry_cfg: Retry | int = 0 if max_retries == 0 else (_RETRY_POLICY if max_retries is None else max_retries)
    adapter = HTTPAdapter(max_retries=retry_cfg)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    return session


# ---------------------------------------------------------------------------
# ISBN canonicalization
# ---------------------------------------------------------------------------


def canonicalize_isbn(raw: str) -> str | None:
    """Return a canonical 13-digit ISBN string, or ``None`` if invalid.

    Accepts ISBN-10 and ISBN-13 in any common notation (hyphens, spaces,
    mixed case).  ISBN-10 inputs are converted to ISBN-13 (978-prefix).

    Args:
        raw: Raw user input, e.g. ``"978-0-553-38016-8"`` or ``"0553380168"``.

    Returns:
        A 13-digit string (e.g. ``"9780553380163"``), or ``None`` if the
        input cannot be parsed as a valid ISBN.
    """
    # Strip everything except digits and trailing X (ISBN-10 check character).
    stripped = re.sub(r"[^0-9Xx]", "", raw).upper()

    if len(stripped) == 10:
        # Validate ISBN-10 check digit (modulo 11).
        total = sum((10 - i) * (10 if c == "X" else int(c)) for i, c in enumerate(stripped))
        if total % 11 != 0:
            return None
        # Convert to ISBN-13: prepend "978" and recalculate check digit.
        body = "978" + stripped[:9]
        check = (10 - sum((1 if i % 2 == 0 else 3) * int(d) for i, d in enumerate(body)) % 10) % 10
        return body + str(check)

    if len(stripped) == 13:
        # Only 978/979 prefixes are defined by the ISBN-13 standard.
        if stripped[:3] not in ("978", "979"):
            return None
        # Validate ISBN-13 check digit.
        check = (10 - sum((1 if i % 2 == 0 else 3) * int(d) for i, d in enumerate(stripped[:12])) % 10) % 10
        if int(stripped[12]) != check:
            return None
        return stripped

    return None


# ---------------------------------------------------------------------------
# Upstream service adapters
# ---------------------------------------------------------------------------


def _get_google_books_api_key() -> str | None:
    """Retrieve Google Books API key from ConfigService (DB settings) or environment."""
    try:
        from app.core.config_service import ConfigService

        val = ConfigService.get("GOOGLE_BOOKS_API_KEY")
        if val:
            return str(val)
    except Exception:
        pass
    return os.environ.get("GOOGLE_BOOKS_API_KEY")


def _lookup_google_books_outcome(
    isbn: str,
    timeout: tuple[float, float] | float | None = None,
    *,
    max_retries: int | None = None,
) -> ISBNProviderOutcome:
    """Fetch metadata outcome from the Google Books API without leaking secrets.

    Args:
        isbn: A canonical 13-digit ISBN string.
        timeout: Optional (connect, read) timeout tuple or float in seconds.
        max_retries: Optional retry override passed to :func:`_make_session`.

    Returns:
        :class:`ISBNProviderOutcome` indicating success, definitive no-result,
        or transient failure.
    """
    api_key = _get_google_books_api_key()
    url = f"https://www.googleapis.com/books/v1/volumes?q=isbn:{isbn}"
    if api_key:
        url += f"&key={api_key}"

    try:
        session = _make_session(max_retries=max_retries)
        to = timeout if timeout is not None else (_CONNECT_TIMEOUT, _READ_TIMEOUT)
        response = session.get(url, timeout=to)
        response.raise_for_status()
        data = response.json()
    except requests.HTTPError as exc:
        status_code = exc.response.status_code if exc.response is not None else None
        safe_msg = f"HTTP {status_code}" if status_code else "HTTPError"
        logger.warning("Google Books request returned HTTP status %s for ISBN %s", safe_msg, isbn)
        if status_code in (429, 500, 502, 503, 504) or (status_code and status_code >= 500):
            return ISBNProviderOutcome(
                status=ISBNProviderOutcomeStatus.TRANSIENT_FAILURE,
                provider="google_books",
                error_detail=safe_msg,
            )
        return ISBNProviderOutcome(
            status=ISBNProviderOutcomeStatus.NO_RESULT,
            provider="google_books",
            error_detail=safe_msg,
        )
    except (requests.RequestException, ValueError) as exc:
        safe_exc = re.sub(r"key=[^&]+", "key=[REDACTED]", str(exc))
        logger.warning("Google Books request failed for ISBN %s: %s", isbn, safe_exc)
        return ISBNProviderOutcome(
            status=ISBNProviderOutcomeStatus.TRANSIENT_FAILURE,
            provider="google_books",
            error_detail=safe_exc,
        )

    if not data.get("totalItems") or not data.get("items"):
        logger.debug("Google Books: no results for %s", isbn)
        return ISBNProviderOutcome(
            status=ISBNProviderOutcomeStatus.NO_RESULT,
            provider="google_books",
        )

    info = data["items"][0].get("volumeInfo", {})
    title = info.get("title", "").strip()
    if not title:
        return ISBNProviderOutcome(
            status=ISBNProviderOutcomeStatus.NO_RESULT,
            provider="google_books",
        )

    # Normalize optional fields to guard against null / unexpected types.
    raw_description = info.get("description")
    description = raw_description.strip() if isinstance(raw_description, str) else ""

    def __normalize_list_field(field):
        raw_value = info.get(field)
        if isinstance(raw_value, list):
            return [str(v).strip() for v in raw_value if v and str(v).strip()]
        if isinstance(raw_value, str):
            return [str(v).strip() for v in raw_value.strip().split(",") if v and str(v).strip()] if raw_value.strip() else []
        return []

    authors = __normalize_list_field("authors")
    categories = __normalize_list_field("categories")

    # Clone the raw data so we don't mutate the original, then add standard keys
    metadata = dict(info)
    metadata.update(
        {
            "Title": title,
            "Authors": authors,
            "Description": description,
            "Categories": categories,
            "Source": "Google Books",
        }
    )
    return ISBNProviderOutcome(
        status=ISBNProviderOutcomeStatus.SUCCESS,
        metadata=metadata,
        provider="google_books",
    )


def _lookup_google_books(isbn: str) -> dict[str, Any] | None:
    """Fetch metadata from the Google Books API.

    Uses the public (unauthenticated) ``volumes`` endpoint which does not
    require an API key for low-volume lookups.

    Args:
        isbn: A canonical 13-digit ISBN string.

    Returns:
        ``{"Title": str, "Authors": list[str]}`` on success, ``None``
        if the API returns no results or the request fails.
    """
    outcome = _lookup_google_books_outcome(isbn)
    return outcome.metadata if outcome.status == ISBNProviderOutcomeStatus.SUCCESS else None


def fetch_google_books_candidates(query: str, max_results: int = 10) -> list[dict]:
    """Search Google Books by text query and return candidates.

    Args:
        query: Free-text search term (e.g. title).
        max_results: Maximum number of results to return (default 10).

    Returns:
        List of normalised metadata dicts, possibly empty.
    """
    api_key = _get_google_books_api_key()
    url = "https://www.googleapis.com/books/v1/volumes"
    params: dict[str, Any] = {"q": query, "maxResults": min(max_results, 40)}
    if api_key:
        params["key"] = api_key

    try:
        session = _make_session()
        response = session.get(url, params=params, timeout=(_CONNECT_TIMEOUT, _READ_TIMEOUT))
        response.raise_for_status()
        data = response.json()
    except (requests.RequestException, ValueError) as exc:
        safe_exc = re.sub(r"key=[^&]+", "key=[REDACTED]", str(exc))
        logger.debug("Google Books request failed for %s: %s", query, safe_exc)
        return []

    if not data.get("totalItems") or not data.get("items"):
        return []

    def __normalize_list_field(info: dict, field: str):
        raw_value = info.get(field)
        if isinstance(raw_value, list):
            return [str(v).strip() for v in raw_value if v and str(v).strip()]
        if isinstance(raw_value, str):
            return [str(v).strip() for v in raw_value.strip().split(",") if v and str(v).strip()] if raw_value.strip() else []
        return []

    results = []
    for item in data["items"]:
        info = item.get("volumeInfo", {})
        title = info.get("title", "").strip()
        if not title:
            continue

        raw_description = info.get("description")
        description = raw_description.strip() if isinstance(raw_description, str) else ""

        # Get ISBN if present
        isbn = None
        for identifier in info.get("industryIdentifiers", []):
            if identifier.get("type") in ("ISBN_13", "ISBN_10"):
                isbn = canonicalize_isbn(identifier.get("identifier", ""))
                if isbn:
                    break

        metadata = dict(info)
        metadata.update(
            {
                "Title": title,
                "Authors": __normalize_list_field(info, "authors"),
                "Description": description,
                "Categories": __normalize_list_field(info, "categories"),
                "Source": "Google Books",
                "barcode": isbn,
                "data_source": "google_books",
            }
        )

        # Add cover url mapping for frontend consistency
        if "imageLinks" in info and isinstance(info["imageLinks"], dict):
            metadata["cover_url"] = info["imageLinks"].get("thumbnail") or info["imageLinks"].get("smallThumbnail")

        results.append(metadata)

    return results


def _extract_cover_url(value: Any) -> str | None:
    """Normalize a provider cover value (string URL or Open Library size dict) to a string URL."""
    if isinstance(value, str):
        cleaned = value.strip()
        return cleaned or None
    if isinstance(value, dict):
        for key in ("large", "medium", "small", "thumbnail", "smallThumbnail", "url"):
            candidate = value.get(key)
            if isinstance(candidate, str) and candidate.strip():
                return candidate.strip()
    return None


_SERIES_MARKER_RE = re.compile(r"(?i)(?:[,;:\s]+(?:book|vol\.?|volume|tom|t\.|cz\.?|part|nr|no\.?)\s*|[,;\s]+#\s*|;\s*)(\d+(?:\.\d+)?)\s*$")
_TRAILING_PARENS_NUM_RE = re.compile(r"\(\s*(?:book|vol\.?|volume|t\.|cz\.?)?\s*(\d+(?:\.\d+)?)\s*\)\s*$", re.IGNORECASE)
_VOLUME_NUMBER_RE = re.compile(r"(\d+(?:[.,]\d+)?)")


def parse_series_hint(
    raw_title: str,
    raw_volume: str | None = None,
    *,
    source: str = "openlibrary",
) -> dict[str, Any] | None:
    """Parse a series title string and optional MARC volume designation into a structured hint."""
    title = str(raw_title or "").strip().rstrip(" ;:/,")
    if not title:
        return None

    seq_order: float | None = None
    volume_label: str | None = None

    if raw_volume and str(raw_volume).strip():
        vol_clean = str(raw_volume).strip().rstrip(" ;:/,")
        volume_label = vol_clean[:64]
        num_match = _VOLUME_NUMBER_RE.search(vol_clean)
        if num_match:
            seq_order = float(num_match.group(1).replace(",", "."))
    else:
        marker = _SERIES_MARKER_RE.search(title)
        if marker:
            seq_order = float(marker.group(1))
            volume_label = f"#{marker.group(1)}"[:64]
            title = title[: marker.start()].strip().rstrip(" ;:/,-")
        else:
            parens = _TRAILING_PARENS_NUM_RE.search(title)
            if parens:
                seq_order = float(parens.group(1))
                volume_label = f"#{parens.group(1)}"[:64]
                title = title[: parens.start()].strip().rstrip(" ;:/,-")

    if not title:
        return None

    return {
        "series_title": title,
        "sequence_order": seq_order if seq_order is not None else 0.0,
        "volume_label": volume_label,
        "source": source,
        "external_series_id": None,
    }


def extract_openlibrary_series_hints(book: dict[str, Any]) -> list[dict[str, Any]]:
    """Extract normalized series hints from an Open Library ``jscmd=data`` book dict."""
    raw_series = book.get("series")
    if not isinstance(raw_series, list):
        return []
    hints: list[dict[str, Any]] = []
    for entry in raw_series:
        if isinstance(entry, str):
            parsed = parse_series_hint(entry, source="openlibrary")
            if parsed:
                hints.append(parsed)
        elif isinstance(entry, dict) and entry.get("name"):
            parsed = parse_series_hint(str(entry["name"]), raw_volume=entry.get("position"), source="openlibrary")
            if parsed:
                hints.append(parsed)
    return hints


def extract_bn_marc_series_hints(bib: dict[str, Any]) -> list[dict[str, Any]]:
    """Extract normalized series hints from Biblioteka Narodowa MARC21 490/830 fields."""
    hints: list[dict[str, Any]] = []
    seen_titles: set[str] = set()
    marc = bib.get("marc")
    if isinstance(marc, dict) and isinstance(marc.get("fields"), list):
        for field in marc["fields"]:
            if not isinstance(field, dict):
                continue
            for tag in ("830", "490"):
                if tag not in field or not isinstance(field[tag], dict):
                    continue
                sub_a: str | None = None
                sub_v: str | None = None
                for sub in field[tag].get("subfields") or []:
                    if not isinstance(sub, dict):
                        continue
                    if "a" in sub and not sub_a:
                        sub_a = str(sub["a"])
                    elif "v" in sub and not sub_v:
                        sub_v = str(sub["v"])
                if sub_a:
                    parsed = parse_series_hint(sub_a, raw_volume=sub_v, source="bn_marc")
                    if parsed and parsed["series_title"].lower() not in seen_titles:
                        seen_titles.add(parsed["series_title"].lower())
                        hints.append(parsed)

    for fallback_key in ("series", "seria"):
        raw_val = bib.get(fallback_key)
        items = raw_val if isinstance(raw_val, list) else ([raw_val] if isinstance(raw_val, str) else [])
        for entry in items:
            if isinstance(entry, str):
                parsed = parse_series_hint(entry, source="bn_marc")
                if parsed and parsed["series_title"].lower() not in seen_titles:
                    seen_titles.add(parsed["series_title"].lower())
                    hints.append(parsed)
    return hints


def _lookup_open_library_outcome(
    isbn: str,
    timeout: tuple[float, float] | float | None = None,
    *,
    max_retries: int | None = None,
) -> ISBNProviderOutcome:
    """Fetch metadata outcome from the Open Library Books API.

    Args:
        isbn: A canonical 13-digit ISBN string.
        timeout: Optional (connect, read) timeout tuple or float in seconds.
        max_retries: Optional retry override passed to :func:`_make_session`.

    Returns:
        :class:`ISBNProviderOutcome` indicating success, definitive no-result,
        or transient failure.
    """
    url = f"https://openlibrary.org/api/books?bibkeys=ISBN:{isbn}&format=json&jscmd=data"
    try:
        session = _make_session(max_retries=max_retries)
        to = timeout if timeout is not None else (_CONNECT_TIMEOUT, _READ_TIMEOUT)
        response = session.get(url, timeout=to)
        response.raise_for_status()
        data = response.json()
    except requests.HTTPError as exc:
        status_code = exc.response.status_code if exc.response is not None else None
        safe_msg = f"HTTP {status_code}" if status_code else "HTTPError"
        logger.warning("Open Library request returned HTTP status %s for ISBN %s", safe_msg, isbn)
        if status_code in (429, 500, 502, 503, 504) or (status_code and status_code >= 500):
            return ISBNProviderOutcome(
                status=ISBNProviderOutcomeStatus.TRANSIENT_FAILURE,
                provider="open_library",
                error_detail=safe_msg,
            )
        return ISBNProviderOutcome(
            status=ISBNProviderOutcomeStatus.NO_RESULT,
            provider="open_library",
            error_detail=safe_msg,
        )
    except (requests.RequestException, ValueError) as exc:
        logger.warning("Open Library request failed for ISBN %s: %s", isbn, exc)
        return ISBNProviderOutcome(
            status=ISBNProviderOutcomeStatus.TRANSIENT_FAILURE,
            provider="open_library",
            error_detail=str(exc),
        )

    if not data:
        logger.debug("Open Library: no results for %s", isbn)
        return ISBNProviderOutcome(
            status=ISBNProviderOutcomeStatus.NO_RESULT,
            provider="open_library",
        )

    book = next(iter(data.values()))
    title = book.get("title", "").strip()
    if not title:
        return ISBNProviderOutcome(
            status=ISBNProviderOutcomeStatus.NO_RESULT,
            provider="open_library",
        )

    authors = [a.get("name", "") for a in book.get("authors", []) if a.get("name")]

    # Open Library sometimes stores description in 'notes'
    description = book.get("notes", "")
    if isinstance(description, dict):
        description = description.get("value", "")

    categories = [s.get("name", "") for s in book.get("subjects", []) if s.get("name")]

    # Clone raw data and add standard keys.
    metadata = dict(book)
    metadata.pop("authors", None)
    metadata.pop("subjects", None)
    metadata.update(
        {
            "Title": title,
            "Authors": authors,
            "Description": description,
            "Categories": categories,
            "Source": "Open Library",
        }
    )
    ol_cover = _extract_cover_url(book.get("cover"))
    if ol_cover:
        metadata["cover_url"] = ol_cover
    ol_series = extract_openlibrary_series_hints(book)
    if ol_series:
        metadata["series_hints"] = ol_series
    return ISBNProviderOutcome(
        status=ISBNProviderOutcomeStatus.SUCCESS,
        metadata=metadata,
        provider="open_library",
    )


def _lookup_open_library(isbn: str) -> dict[str, Any] | None:
    """Fetch metadata from the Open Library Books API.

    Args:
        isbn: A canonical 13-digit ISBN string.

    Returns:
        ``{"Title": str, "Authors": list[str]}`` on success, ``None``
        if the API returns no results or the request fails.
    """
    outcome = _lookup_open_library_outcome(isbn)
    return outcome.metadata if outcome.status == ISBNProviderOutcomeStatus.SUCCESS else None


def _lookup_biblioteka_narodowa_outcome(
    isbn: str,
    timeout: tuple[float, float] | float | None = None,
    *,
    max_retries: int | None = None,
) -> ISBNProviderOutcome:
    """Fetch metadata outcome from the National Library of Poland (Biblioteka Narodowa) API.

    Open REST API: https://data.bn.org.pl/api/bibs.json?isbnIssn={isbn}
    Requires no authentication. Authoritative catalog for Polish publications (978-83-...).

    Args:
        isbn: A canonical 13-digit ISBN string.
        timeout: Optional (connect, read) timeout tuple or float in seconds.
        max_retries: Optional retry override passed to :func:`_make_session`.

    Returns:
        :class:`ISBNProviderOutcome` indicating success, definitive no-result,
        or transient failure.
    """
    url = f"https://data.bn.org.pl/api/bibs.json?isbnIssn={isbn}"
    try:
        session = _make_session(max_retries=max_retries)
        to = timeout if timeout is not None else (_CONNECT_TIMEOUT, _READ_TIMEOUT)
        record_outbound_telemetry("biblioteka_narodowa", dict(session.headers), url=url)
        response = session.get(url, timeout=to)
        response.raise_for_status()
        data = response.json()
    except requests.HTTPError as exc:
        status_code = exc.response.status_code if exc.response is not None else None
        safe_msg = f"HTTP {status_code}" if status_code else "HTTPError"
        logger.warning("Biblioteka Narodowa returned HTTP %s for ISBN %s", safe_msg, isbn)
        if status_code in (429, 500, 502, 503, 504) or (status_code and status_code >= 500):
            return ISBNProviderOutcome(
                status=ISBNProviderOutcomeStatus.TRANSIENT_FAILURE,
                provider="biblioteka_narodowa",
                error_detail=safe_msg,
            )
        return ISBNProviderOutcome(
            status=ISBNProviderOutcomeStatus.NO_RESULT,
            provider="biblioteka_narodowa",
            error_detail=safe_msg,
        )
    except (requests.RequestException, ValueError) as exc:
        logger.warning("Biblioteka Narodowa request failed for ISBN %s: %s", isbn, exc)
        return ISBNProviderOutcome(
            status=ISBNProviderOutcomeStatus.TRANSIENT_FAILURE,
            provider="biblioteka_narodowa",
            error_detail=str(exc),
        )

    bibs = data.get("bibs") if isinstance(data, dict) else None
    if not bibs or not isinstance(bibs, list):
        return _lookup_bn_primo_outcome(isbn, session=session, timeout=to, max_retries=max_retries)

    bib = bibs[0]
    raw_title = bib.get("title", "")
    title = re.sub(r"\s*[/:]\s*$", "", raw_title).strip()
    if not title:
        return ISBNProviderOutcome(
            status=ISBNProviderOutcomeStatus.NO_RESULT,
            provider="biblioteka_narodowa",
        )

    # Extract authors from MARC fields 100 / 700 if present
    authors: list[str] = []
    marc = bib.get("marc", {})
    if isinstance(marc, dict) and "fields" in marc:
        for f in marc.get("fields", []):
            if isinstance(f, dict):
                for tag in ("100", "700"):
                    if tag in f:
                        subfields = f[tag].get("subfields", [])
                        for sub in subfields:
                            if "a" in sub:
                                name_part = sub["a"].strip().rstrip(",")
                                if "," in name_part:
                                    parts = [p.strip() for p in name_part.split(",", 1)]
                                    name_part = f"{parts[1]} {parts[0]}"
                                if name_part and name_part not in authors:
                                    authors.append(name_part)

    # Fallback to bib.get("author")
    if not authors:
        raw_author = bib.get("author", "")
        if raw_author:
            cleaned = re.sub(r"\(\d{4}[^)]*\)", "", raw_author).strip()
            if "," in cleaned:
                parts = [p.strip() for p in cleaned.split(",", 1)]
                cleaned = f"{parts[1]} {parts[0]}"
            if cleaned:
                authors.append(cleaned)

    publisher = bib.get("publisher", "").strip().rstrip(",")
    if publisher:
        words = publisher.split()
        if len(words) >= 4 and len(words) % 2 == 0:
            half = len(words) // 2
            if words[:half] == words[half:]:
                publisher = " ".join(words[:half])

    year = bib.get("publicationYear")
    genre = bib.get("genre", "")
    form = bib.get("formOfWork", "")
    categories = [c for c in [genre, form] if c]

    metadata = {
        "Title": title,
        "title": title,
        "Authors": authors,
        "authors": authors,
        "publisher": publisher,
        "year": int(year) if str(year).isdigit() else None,
        "publication_date": str(year) if year else None,
        "Categories": categories,
        "categories": categories,
        "Source": "Biblioteka Narodowa",
        "data_source": "biblioteka_narodowa",
        "barcode": isbn,
        "isbn13": isbn,
    }

    bn_series = extract_bn_marc_series_hints(bib)
    if bn_series:
        metadata["series_hints"] = bn_series
        metadata["raw_payload"] = bib

    return ISBNProviderOutcome(
        status=ISBNProviderOutcomeStatus.SUCCESS,
        metadata=metadata,
        provider="biblioteka_narodowa",
    )


def _lookup_bn_primo_outcome(
    isbn: str,
    *,
    session: requests.Session | None = None,
    timeout: tuple[float, float] | float | None = None,
    max_retries: int | None = None,
) -> ISBNProviderOutcome:
    """Fallback to live Biblioteka Narodowa Primo VE REST API when data.bn.org.pl lags."""
    primo_url = (
        f"https://katalogi.bn.org.pl/primaws/rest/pub/pnxs"
        f"?q=isbn,exact,{isbn}&vid=48OMNIS_NLOP:48OMNIS_NLOP&scope=NLOP_IZ_NZ&tab=LibraryCatalog&limit=1"
    )
    try:
        sess = session or _make_session(max_retries=max_retries)
        to = timeout if timeout is not None else (_CONNECT_TIMEOUT, _READ_TIMEOUT)
        resp = sess.get(primo_url, timeout=to)
        resp.raise_for_status()
        payload = resp.json()
    except (requests.RequestException, ValueError):
        return ISBNProviderOutcome(status=ISBNProviderOutcomeStatus.NO_RESULT, provider="biblioteka_narodowa")

    docs = payload.get("docs") if isinstance(payload, dict) else None
    if not docs or not isinstance(docs, list) or not isinstance(docs[0], dict):
        return ISBNProviderOutcome(status=ISBNProviderOutcomeStatus.NO_RESULT, provider="biblioteka_narodowa")

    display = (docs[0].get("pnx") or {}).get("display") or {}
    raw_titles = display.get("title") or []
    raw_title = str(raw_titles[0]).strip() if raw_titles else ""
    title = raw_title.split(" / ", 1)[0].strip() if " / " in raw_title else re.sub(r"\s*[/:]\s*$", "", raw_title).strip()
    if not title:
        return ISBNProviderOutcome(status=ISBNProviderOutcomeStatus.NO_RESULT, provider="biblioteka_narodowa")

    authors: list[str] = []
    for raw_creator in display.get("creator") or []:
        cleaned = str(raw_creator).split("$$", 1)[0]
        cleaned = re.sub(r"\(\d{4}[^)]*\).*$", "", cleaned).strip().rstrip(",")
        if "," in cleaned:
            parts = [p.strip() for p in cleaned.split(",", 1)]
            cleaned = f"{parts[1]} {parts[0]}".strip()
        if cleaned and cleaned not in authors:
            authors.append(cleaned)

    raw_pub = (display.get("publisher") or [""])[0]
    publisher = str(raw_pub).split(" : ", 1)[-1].strip().rstrip(",") if raw_pub else ""

    year_val: int | None = None
    for raw_yr in (display.get("lds05") or []) + (display.get("creationdate") or []):
        m = re.search(r"\b(1\d{3}|20\d{2})\b", str(raw_yr))
        if m:
            year_val = int(m.group(1))
            break

    categories = [str(g).strip() for g in (display.get("genre") or []) if str(g).strip()]
    metadata = {
        "Title": title,
        "title": title,
        "Authors": authors,
        "authors": authors,
        "publisher": publisher,
        "year": year_val,
        "publication_date": str(year_val) if year_val else None,
        "Categories": categories,
        "categories": categories,
        "Source": "Biblioteka Narodowa",
        "data_source": "biblioteka_narodowa",
        "barcode": isbn,
        "isbn13": isbn,
    }
    primo_series: list[dict[str, Any]] = []
    for raw_part in display.get("ispartof") or display.get("series") or []:
        parsed = parse_series_hint(str(raw_part).split("$$", 1)[0], source="bn_marc")
        if parsed:
            primo_series.append(parsed)
    if primo_series:
        metadata["series_hints"] = primo_series
    return ISBNProviderOutcome(
        status=ISBNProviderOutcomeStatus.SUCCESS,
        metadata=metadata,
        provider="biblioteka_narodowa",
    )


def _merge_metadata_gaps(primary: dict[str, Any], secondary: dict[str, Any], primary_name: str, secondary_name: str) -> dict[str, Any]:
    """Merge missing fields from secondary provider into primary metadata.

    Preserves existing primary fields and records field-level provenance in
    ``meta["_provenance"]``.
    """
    merged = dict(primary)
    prov = dict(merged.get("_provenance") or {})

    # Seed existing fields with primary provider if not already tracked
    for k, v in primary.items():
        if k != "_provenance" and v not in (None, "", [], {}) and k not in prov:
            prov[k] = primary_name

    def _is_empty(val: Any) -> bool:
        return val is None or val == "" or val == [] or val == {}

    # Candidate fields to enrich from secondary
    for k, v in secondary.items():
        if k == "_provenance":
            continue
        if _is_empty(merged.get(k)) and not _is_empty(v):
            merged[k] = v
            prov[k] = secondary_name

    # Specifically check cover_url / cover / thumbnail (always normalize dict covers to str URL)
    existing_cover = _extract_cover_url(merged.get("cover_url"))
    if existing_cover:
        merged["cover_url"] = existing_cover
    else:
        sec_cover = (
            _extract_cover_url(secondary.get("cover_url"))
            or _extract_cover_url(secondary.get("cover"))
            or _extract_cover_url(secondary.get("thumbnail"))
        )
        if sec_cover:
            merged["cover_url"] = sec_cover
            prov["cover_url"] = secondary_name

    # Also check Authors vs authors
    if _is_empty(merged.get("Authors")) and not _is_empty(secondary.get("Authors")):
        merged["Authors"] = secondary["Authors"]
        prov["Authors"] = secondary_name

    merged["_provenance"] = prov
    return merged


def _metadata_has_gaps(meta: dict[str, Any]) -> bool:
    """Return True if metadata is missing cover or essential bibliographic attributes."""
    if not meta.get("cover_url") and not meta.get("cover") and not meta.get("thumbnail"):
        return True
    if not meta.get("Authors") and not meta.get("authors") and not meta.get("author"):
        return True
    if not meta.get("publisher") and not meta.get("Publisher"):
        return True
    if not meta.get("publication_date") and not meta.get("publishedDate") and not meta.get("year"):
        return True
    return False


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


_MIN_ENRICHMENT_BUDGET: float = 1.0
_MIN_VIABLE_READ_TIMEOUT: float = 0.8
_POLISH_BN_RESERVED_BUDGET: float = 2.0


def fetch_isbn_metadata(isbn: str, retry_delay: float = 1.0, max_duration: float = 6.0) -> dict[str, Any] | None:
    """Look up book metadata for *isbn* from external sources with gap-filling.

    Tries Google Books first. If Google Books succeeds but has gaps (e.g. missing
    cover art or key metadata), queries Open Library (and Biblioteka Narodowa for Polish
    ISBNs) to enrich missing fields within a total duration bounded by *max_duration*
    (defaults to 6.0s).

    If Google Books fails transiently (e.g. 429/5xx), immediately attempts Open Library
    and Biblioteka Narodowa. If both have no metadata, retries Google Books once after
    *retry_delay*.

    Args:
        isbn: A canonical 13-digit ISBN string. Use :func:`canonicalize_isbn` to
              obtain one from raw user input before calling this function.
        retry_delay: Delay in seconds before a single Google Books retry when
                     Google Books initially failed transiently and fallback providers
                     had no result. Defaults to 1.0.
        max_duration: Overall timeout ceiling in seconds for multi-provider lookups.
                      Defaults to 6.0.

    Returns:
        A dict containing standard keys (Title, Authors, Description, Categories)
        plus raw payload and optional ``_provenance``, or ``None``.
    """
    start_time = time.monotonic()
    is_polish = isbn.startswith("97883") or isbn.startswith("97983")

    def _remaining_time() -> float:
        return max_duration - (time.monotonic() - start_time)

    def _calc_timeout(min_read: float = _MIN_VIABLE_READ_TIMEOUT, max_total: float | None = None) -> tuple[float, float]:
        rem = _remaining_time()
        if max_total is not None:
            rem = min(rem, max_total)
        rem = max(0.1, rem)
        if rem < 1.5:
            conn_to = min(rem * 0.35, 0.6)
            read_to = max(min(rem, min_read), rem - conn_to)
        else:
            conn_to = min(float(_CONNECT_TIMEOUT), rem * 0.4, 1.5)
            read_to = max(min_read, rem - conn_to)
        return (conn_to, read_to)

    google_outcome = _lookup_google_books_outcome(isbn, timeout=_calc_timeout())
    if google_outcome.status == ISBNProviderOutcomeStatus.SUCCESS and google_outcome.metadata:
        logger.info("ISBN %s resolved via Google Books", isbn)
        result = google_outcome.metadata

        # Check for gap-filling from Open Library if gaps exist and viable budget remains
        if _metadata_has_gaps(result) and _remaining_time() >= _MIN_ENRICHMENT_BUDGET:
            logger.debug("Google Books result has gaps for ISBN %s, querying Open Library for enrichment", isbn)
            ol_outcome = _lookup_open_library_outcome(
                isbn,
                timeout=_calc_timeout(min_read=_MIN_VIABLE_READ_TIMEOUT),
                max_retries=0,
            )
            if ol_outcome.status == ISBNProviderOutcomeStatus.SUCCESS and ol_outcome.metadata:
                logger.info("Enriching ISBN %s metadata gaps from Open Library", isbn)
                result = _merge_metadata_gaps(result, ol_outcome.metadata, "google_books", "open_library")

        # Check for gap-filling from Biblioteka Narodowa if gaps still exist (especially for Polish ISBNs)
        if _metadata_has_gaps(result) and is_polish and _remaining_time() >= _MIN_ENRICHMENT_BUDGET:
            logger.debug("Google Books result has gaps for Polish ISBN %s, querying Biblioteka Narodowa", isbn)
            bn_outcome = _lookup_biblioteka_narodowa_outcome(
                isbn,
                timeout=_calc_timeout(min_read=_MIN_VIABLE_READ_TIMEOUT),
                max_retries=0,
            )
            if bn_outcome.status == ISBNProviderOutcomeStatus.SUCCESS and bn_outcome.metadata:
                logger.info("Enriching ISBN %s metadata gaps from Biblioteka Narodowa", isbn)
                result = _merge_metadata_gaps(result, bn_outcome.metadata, "google_books", "biblioteka_narodowa")

        return result

    if google_outcome.status == ISBNProviderOutcomeStatus.NO_RESULT:
        logger.debug("Google Books returned no results for ISBN %s, checking Open Library", isbn)
        if _remaining_time() <= 0:
            logger.warning("Lookup duration ceiling reached before Open Library check for ISBN %s", isbn)
            return None
        if is_polish:
            ol_budget = min(2.5, max(0.5, _remaining_time() - _POLISH_BN_RESERVED_BUDGET))
            ol_outcome = _lookup_open_library_outcome(
                isbn,
                timeout=_calc_timeout(max_total=ol_budget),
                max_retries=0,
            )
        else:
            ol_outcome = _lookup_open_library_outcome(isbn, timeout=_calc_timeout())
        if ol_outcome.status == ISBNProviderOutcomeStatus.SUCCESS:
            logger.info("ISBN %s resolved via Open Library", isbn)
            return ol_outcome.metadata

        if is_polish and _remaining_time() > 0:
            logger.debug("Checking Biblioteka Narodowa for Polish ISBN %s", isbn)
            bn_outcome = _lookup_biblioteka_narodowa_outcome(
                isbn,
                timeout=_calc_timeout(min_read=1.5),
            )
            if bn_outcome.status == ISBNProviderOutcomeStatus.SUCCESS:
                logger.info("ISBN %s resolved via Biblioteka Narodowa", isbn)
                return bn_outcome.metadata

        logger.warning("No metadata found for ISBN %s from Google Books or Open Library", isbn)
        return None

    # Google Books returned transient_failure
    logger.warning("Google Books transient failure for ISBN %s; attempting Open Library immediately", isbn)
    if _remaining_time() <= 0:
        logger.warning("Lookup duration ceiling reached before Open Library fallback for ISBN %s", isbn)
        return None

    if is_polish:
        ol_budget = min(2.5, max(0.5, _remaining_time() - _POLISH_BN_RESERVED_BUDGET))
        ol_outcome = _lookup_open_library_outcome(
            isbn,
            timeout=_calc_timeout(max_total=ol_budget),
            max_retries=0,
        )
    else:
        ol_outcome = _lookup_open_library_outcome(isbn, timeout=_calc_timeout())
    if ol_outcome.status == ISBNProviderOutcomeStatus.SUCCESS:
        logger.info("ISBN %s resolved via Open Library after Google Books transient failure", isbn)
        return ol_outcome.metadata

    if is_polish and _remaining_time() > 0:
        logger.debug("Google Books transient failure, checking Biblioteka Narodowa for Polish ISBN %s", isbn)
        bn_outcome = _lookup_biblioteka_narodowa_outcome(
            isbn,
            timeout=_calc_timeout(min_read=1.5),
        )
        if bn_outcome.status == ISBNProviderOutcomeStatus.SUCCESS:
            logger.info("ISBN %s resolved via Biblioteka Narodowa after Google Books transient failure", isbn)
            return bn_outcome.metadata

    # Open Library has no result (or also failed transiently), and Google Books failed transiently on first attempt
    logger.warning(
        "Fallback providers had no metadata for ISBN %s after Google Books transient failure; retrying Google Books once",
        isbn,
    )
    rem = _remaining_time()
    if rem <= 0:
        logger.warning("Lookup duration ceiling reached before Google Books retry for ISBN %s", isbn)
        return None

    if retry_delay > 0:
        sleep_dur = min(retry_delay, rem)
        time.sleep(sleep_dur)

    if _remaining_time() <= 0:
        logger.warning("Lookup duration ceiling reached after retry delay for ISBN %s", isbn)
        return None

    retry_google_outcome = _lookup_google_books_outcome(isbn, timeout=_calc_timeout())
    if retry_google_outcome.status == ISBNProviderOutcomeStatus.SUCCESS:
        logger.info("ISBN %s resolved via Google Books retry", isbn)
        return retry_google_outcome.metadata

    logger.warning("No metadata found for ISBN %s from any upstream source after retry", isbn)
    return None
