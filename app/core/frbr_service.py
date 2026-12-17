"""This module provides services for creating FRBR-compliant objects."""

# pylint: disable=too-many-lines

import dataclasses
import itertools
import json
import logging
import re
from collections.abc import Generator, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime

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
from decimal import Decimal, InvalidOperation
from typing import TYPE_CHECKING, Any, cast
from urllib.parse import quote, urlsplit, urlunsplit

import bleach
import sqlalchemy
from rdflib import BNode, Graph, Literal, Namespace, URIRef
from rdflib.namespace import OWL, RDF, RDFS, XSD
from sqlalchemy import and_, or_, select, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import joinedload, selectinload
from sqlalchemy.sql import func

from app.core import frbr_merge
from app.core.iri import canonical_frbr_iri, canonical_related_iri
from app.core.ontology_validation import (
    validate_container_not_linked_as_expansion,
    validate_work_not_expansion_aggregated,
)
from app.core.taxonomy import FORMAT_ALIAS_TO_CATEGORY, FORMAT_TO_CATEGORY
from app.db.audio import Contributor, ExpressionContribution, WorkContribution, WorkPart
from app.db.contributions import WorkSeriesMembership
from app.db.core import (
    DUPLICATE_STATUS_DISMISSED,
    DUPLICATE_STATUS_MERGED,
    DUPLICATE_STATUS_PENDING,
    EXPRESSION_KIND_LIVE_PERFORMANCE,
    EXPRESSION_KINDS,
    WORK_LINK_TYPE_IS_EXPANSION_OF,
    WORK_LINK_TYPES,
    DuplicateCandidate,
    EntityAuditLog,
    Expression,
    ImageScan,
    Item,
    Manifestation,
    SemanticLink,
    UserCollectionItem,
    Work,
    WorkExpansionLink,
)
from app.db.models import db
from app.db.video import ManifestationContribution

_logger_frbr = logging.getLogger(__name__)

if TYPE_CHECKING:
    from app.db.games import ContainerAggregation

_LEADING_ARTICLES_RE = re.compile(r"^(?:the|a|an|ten|ta|to)\s+", re.IGNORECASE)


def _safe_iri(value: str) -> str | None:
    """Return a valid IRI string for *value*, or ``None`` if it cannot be safely encoded.

    - Absolute URLs (``http://`` / ``https://``) have each component re-encoded
      so spaces, Unicode, and reserved characters are percent-escaped while
      preserving scheme, host, and existing structure.
    - Relative paths are joined to ``None`` base (caller must prepend base_url).
    - Values that cannot be parsed at all return ``None`` so the caller can
      skip the optional triple rather than crashing graph serialization.
    """
    if not value:
        return None
    raw = str(value).strip()
    if not raw:
        return None
    try:
        if raw.startswith(("http://", "https://")):
            parts = urlsplit(raw)
            # Re-encode path and query so spaces / unicode become %XX
            safe_path = quote(parts.path, safe="/:@!$&'()*+,;=-._~%")
            safe_query = quote(parts.query, safe=":@!$&'()*+,;=-._~%?/")
            safe_frag = quote(parts.fragment, safe=":@!$&'()*+,;=-._~%?/")
            rebuilt = urlunsplit((parts.scheme, parts.netloc, safe_path, safe_query, safe_frag))
            # Final validation: rdflib URIRef must accept it
            return rebuilt
        # Relative path: encode each segment
        segments = raw.split("/")
        encoded_segments = [quote(seg, safe="") for seg in segments if seg]
        return "/".join(encoded_segments)
    except (ValueError, TypeError, AttributeError):
        _logger_frbr.debug("Skipping unencodable IRI: %r", raw)
        return None


def derive_sort_title(title: str) -> str:
    """Derive alphabetical sort title by stripping leading articles (The, A, An, Ten, Ta, To)."""
    if not title:
        return ""
    return _LEADING_ARTICLES_RE.sub("", title).strip()


# Cultural surname particles that stay lowercase when they appear as interior
# words in a personal name (e.g. "Ludwig van Beethoven", "Leonardo da Vinci").
_NAME_PARTICLES: frozenset[str] = frozenset(
    {
        "van",
        "von",
        "der",
        "den",
        "de",
        "del",
        "da",
        "di",
        "du",
        "la",
        "le",
        "lo",
        "te",
        "ter",
        "ten",
    }
)

_INITIAL_RE = re.compile(r"^[a-zA-Z]\.?$")


def _capitalize_name_word(word: str, *, is_first: bool) -> str:
    """Capitalize a single name token according to FRBR cataloging rules.

    Handles hyphenated compounds (``jean-luc`` → ``Jean-Luc``), single-letter
    initials (``j.`` → ``J.``), and cultural particles that remain lowercase
    when they appear as interior words (``van``, ``von``, ``de`` …).
    """
    if not word:
        return word

    # Hyphenated compound: capitalize each segment independently.
    if "-" in word:
        return "-".join(_capitalize_name_word(seg, is_first=is_first and idx == 0) for idx, seg in enumerate(word.split("-")))

    lower = word.lower()

    # Interior cultural particle stays lowercase.
    if not is_first and lower in _NAME_PARTICLES:
        return lower

    # Single-letter initial (``j`` or ``j.``) → ``J.``
    if _INITIAL_RE.match(word):
        return lower.upper() + ("." if not word.endswith(".") else "")

    # Default: capitalize first letter, lowercase the rest.
    return lower[0].upper() + lower[1:]


def normalize_contributor_name(name: str) -> str:
    """Normalize whitespace and capitalize a contributor display name.

    Rules:
      * Strip leading/trailing whitespace; collapse internal runs to one space.
      * Capitalize each word, preserving interior lowercase cultural particles
        (``van``, ``von``, ``de``, ``da``, ``del``, ``di``, ``le``, ``la``,
        ``der``, ``den``, ``du``, ``lo``, ``te``, ``ter``, ``ten``).
      * Hyphenated compounds capitalize each segment (``jean-luc`` → ``Jean-Luc``).
      * Single-letter initials collapse with dots (``j. r. r.`` → ``J.R.R.``).

    Examples:
        >>> normalize_contributor_name("gabriel garcia marquez")
        'Gabriel Garcia Marquez'
        >>> normalize_contributor_name("ludwig van beethoven")
        'Ludwig van Beethoven'
        >>> normalize_contributor_name("jean-luc godard")
        'Jean-Luc Godard'
        >>> normalize_contributor_name("j. r. r. tolkien")
        'J.R.R. Tolkien'
    """
    if not name:
        return ""
    cleaned = " ".join(name.split())
    if not cleaned:
        return ""

    words = cleaned.split(" ")
    capitalized: list[str] = []

    # Detect initials-only prefix so we can collapse "j. r. r." → "J.R.R."
    initial_run_end = 0
    for idx, w in enumerate(words):
        bare = w.rstrip(".")
        if len(bare) == 1 and bare.isalpha():
            initial_run_end = idx + 1
        else:
            break

    if initial_run_end > 1:
        collapsed = "".join(words[i].rstrip(".").upper() + "." for i in range(initial_run_end))
        # Remove trailing space after last initial dot — initials run together.
        collapsed = collapsed.strip()
        capitalized.append(collapsed)
        remaining_start = initial_run_end
    else:
        remaining_start = 0

    for idx in range(remaining_start, len(words)):
        is_first = len(capitalized) == 0
        capitalized.append(_capitalize_name_word(words[idx], is_first=is_first))

    return " ".join(capitalized)


def normalize_authors_list(raw_authors: Any) -> list[str]:
    """Convert heterogeneous author representations into a sanitized list of strings.

    Accepts:
      * A list or tuple of strings (or stringifiable items).
      * A JSON-serialized list string (e.g. ``'["Remigiusz Mr\\u00f3z"]'`` or ``'[]'``).
      * A single author string (e.g. ``"Remigiusz Mróz"``).
      * A comma- or semicolon-separated string of authors (e.g. ``"Author A, Author B"``).
      * ``None`` or empty containers/strings -> ``[]``.

    Returns:
        A list of non-empty, stripped author names.
    """
    if raw_authors is None:
        return []

    if isinstance(raw_authors, str):
        val = raw_authors.strip()
        if not val:
            return []

        # Attempt to decode stringified JSON (e.g. '["Remigiusz Mróz"]')
        if (val.startswith("[") and val.endswith("]")) or (val.startswith('"') and val.endswith('"')):
            try:
                parsed = json.loads(val)
                if isinstance(parsed, list):
                    return normalize_authors_list(parsed)
                if isinstance(parsed, str):
                    val = parsed.strip()
            except (json.JSONDecodeError, ValueError):
                pass

        # Handle raw unicode escape sequences (e.g. r"\u00f3")
        if r"\u" in val:
            try:
                val = val.encode("utf-8").decode("unicode_escape")
            except Exception:
                pass

        if val.startswith("[") and val.endswith("]"):
            val = val[1:-1].strip()

        # Split on semicolon or comma if multiple authors
        if ";" in val or "," in val:
            parts = re.split(r"[;,]", val)
            return [p.strip().strip("'\"") for p in parts if p.strip().strip("'\"")]

        clean_val = val.strip("'\"")
        return [clean_val] if clean_val else []

    if isinstance(raw_authors, (list, tuple, set)):
        result: list[str] = []
        for item in raw_authors:
            if item is None:
                continue
            if isinstance(item, str):
                item_str = item.strip()
                if not item_str:
                    continue
                if item_str.startswith("[") and item_str.endswith("]"):
                    result.extend(normalize_authors_list(item_str))
                else:
                    if r"\u" in item_str:
                        try:
                            item_str = item_str.encode("utf-8").decode("unicode_escape")
                        except Exception:
                            pass
                    clean_item = item_str.strip("'\"")
                    if clean_item:
                        result.append(clean_item)
            elif isinstance(item, dict):
                name = item.get("name") or item.get("display_name") or item.get("title")
                if name and str(name).strip():
                    result.append(str(name).strip())
            else:
                s = str(item).strip()
                if s:
                    result.append(s)
        return result

    if isinstance(raw_authors, dict):
        name = raw_authors.get("name") or raw_authors.get("display_name") or raw_authors.get("title")
        if name and str(name).strip():
            return [str(name).strip()]
        authors_inner = raw_authors.get("authors") or raw_authors.get("Authors")
        if authors_inner is not None:
            return normalize_authors_list(authors_inner)
        return []

    s = str(raw_authors).strip()
    return [s] if s else []


def parse_agent_input(
    raw_agents: Any,
    default_role: str = "author",
) -> list[dict[str, Any]]:
    """Parse heterogeneous contributor payloads into a uniform list of dicts.

    Accepts:
      * A list of dicts with ``name`` and optional ``role`` / ``sequence`` keys.
      * A list of plain strings (each string becomes one contributor with
        *default_role*).
      * A single comma- or semicolon-separated string (legacy ``meta.authors``
        style).
      * ``None`` / empty values → empty list.

    Each name is run through :func:`normalize_contributor_name` so that
    downstream persistence always stores consistently capitalized display
    names.  Empty / whitespace-only names are filtered out.

    Returns:
        A list of ``{"name": str, "role": str, "sequence": int}`` dicts.
    """
    if raw_agents is None:
        return []

    items: list[dict[str, Any]] = []

    if isinstance(raw_agents, str):
        # Parse through normalize_authors_list to handle JSON strings, unicode escapes, etc.
        names = normalize_authors_list(raw_agents)
        for seq, part in enumerate(names):
            name = normalize_contributor_name(part)
            if name:
                items.append({"name": name, "role": default_role, "sequence": seq})
        return items

    if isinstance(raw_agents, list):
        for seq, entry in enumerate(raw_agents):
            if isinstance(entry, dict):
                raw_name = entry.get("name") or entry.get("display_name") or ""
                name = normalize_contributor_name(str(raw_name))
                if not name:
                    continue
                role = str(entry.get("role") or default_role).strip() or default_role
                sequence = int(entry.get("sequence", seq))
                items.append({"name": name, "role": role, "sequence": sequence})
            elif isinstance(entry, str):
                name = normalize_contributor_name(entry)
                if name:
                    items.append({"name": name, "role": default_role, "sequence": seq})
            # Skip unrecognized entry types silently.
        return items

    return []


ALLOWED_DESCRIPTION_TAGS: list[str] = [
    "a",
    "b",
    "blockquote",
    "br",
    "code",
    "em",
    "h1",
    "h2",
    "h3",
    "h4",
    "i",
    "li",
    "ol",
    "p",
    "pre",
    "strong",
    "u",
    "ul",
]

ALLOWED_DESCRIPTION_ATTRIBUTES: dict[str, list[str]] = {
    "a": ["href", "title", "target", "rel"],
}

ALLOWED_DESCRIPTION_PROTOCOLS: list[str] = ["http", "https", "mailto"]


def sanitize_metadata_description(meta: dict[str, Any] | None) -> dict[str, Any] | None:
    """
    Sanitize incoming metadata description fields using bleach.

    Strips prohibited HTML markup (such as script or iframe elements) while preserving
    safe formatting tags. Operates in-place on the dictionary.
    """
    if not meta or not isinstance(meta, dict):
        return meta
    for key in list(meta.keys()):
        if isinstance(key, str) and key.lower() == "description":
            val = meta[key]
            if isinstance(val, str):
                meta[key] = bleach.clean(
                    val,
                    tags=ALLOWED_DESCRIPTION_TAGS,
                    attributes=ALLOWED_DESCRIPTION_ATTRIBUTES,
                    protocols=ALLOWED_DESCRIPTION_PROTOCOLS,
                    strip=True,
                )
    return meta


def create_work(
    title: str,
    meta: dict[str, Any] | None = None,
    sort_title: str | None = None,
    raw_payload: dict[str, Any] | None = None,
    *,
    issn: str | None = None,
    eissn: str | None = None,
    work_kind: str | None = None,
) -> Work:
    """
    Creates a new Work.

    Args:
        title: The title of the work
        meta: Additional metadata for the work
        sort_title: Alphabetical sort key (auto-derived from title if None)
        raw_payload: Verbatim provider payload JSON
        issn: Optional print ISSN (e.g. '1507-5966')
        eissn: Optional electronic ISSN
        work_kind: Optional classification discriminator (e.g. 'serial')

    Returns:
        The created Work object
    """
    if meta is None:
        meta = {}
    sanitize_metadata_description(meta)
    if sort_title is None and title:
        sort_title = derive_sort_title(title)
    resolved_issn = issn or (meta.get("issn") if isinstance(meta, dict) else None)
    resolved_eissn = eissn or (meta.get("eissn") if isinstance(meta, dict) else None)
    resolved_kind = work_kind or (meta.get("work_kind") if isinstance(meta, dict) else None)
    work = Work(
        title=title,
        sort_title=sort_title,
        issn=resolved_issn,
        eissn=resolved_eissn,
        work_kind=resolved_kind,
        meta=meta,
        raw_payload=raw_payload,
    )
    db.session.add(work)
    db.session.commit()
    return work


def create_expression(
    work_id: int,
    content_type: str = "text",
    language: str = "en",
    meta: dict[str, Any] | None = None,
    kind: str | None = None,
    raw_payload: dict[str, Any] | None = None,
) -> Expression:
    """
    Creates a new Expression for a Work.

    Args:
        work_id: The ID of the parent work
        content_type: Type of content (e.g., 'text', 'sound', 'notated_music')
        language: Language code (e.g., 'en', 'pl')
        meta: Additional metadata for the expression
        kind: FRBRoo expression kind (see :data:`app.db.core.EXPRESSION_KINDS`).
              ``None`` (default) means a studio/ordinary realization.  Use
              ``"live_performance"`` for concert recordings.
        raw_payload: Verbatim provider payload JSON

    Returns:
        The created Expression object

    Raises:
        ValueError: If *kind* is not in the controlled vocabulary.
    """
    if meta is None:
        meta = {}
    sanitize_metadata_description(meta)
    if kind is not None and kind not in EXPRESSION_KINDS:
        raise ValueError(f"Invalid expression kind {kind!r}; must be one of {EXPRESSION_KINDS}")
    expression = Expression(
        work_id=work_id,
        content_type=content_type,
        language=language,
        meta=meta,
        kind=kind,
        raw_payload=raw_payload,
    )
    db.session.add(expression)
    db.session.commit()
    return expression


def create_manifestation(  # pylint: disable=too-many-arguments,too-many-positional-arguments,redefined-builtin
    expression_id: int,
    isbn13: str | None = None,
    upc: str | None = None,
    ean: str | None = None,
    publisher: str | None = None,
    publication_date: Any | None = None,
    meta: dict[str, Any] | None = None,
    format: str | None = None,
    label: str | None = None,
    barcode: str | None = None,
    catalog_number: str | None = None,
    raw_payload: dict[str, Any] | None = None,
    format_type: str | None = None,
    *,
    cover_url: str | None = None,
    issue_number: str | None = None,
    cumulative_issue_number: int | None = None,
    volume: str | None = None,
    publication_year: int | None = None,
    publication_month: int | None = None,
    ean_addon: str | None = None,
    full_barcode: str | None = None,
) -> Manifestation:
    """
    Creates a new Manifestation for an Expression.

    Args:
        expression_id: The ID of the parent expression
        isbn13: ISBN-13 identifier
        upc: UPC identifier
        ean: EAN identifier
        publisher: Publisher name
        publication_date: Date of publication
        meta: Additional metadata (e.g., Title, Authors, cover images)
        format: Canonical format marker (e.g. 'dvd', 'bluray_audio')
        label: Publisher / record label name
        barcode: Generic barcode
        catalog_number: Catalog number
        raw_payload: Verbatim provider payload JSON
        format_type: Physical format type (e.g., 'hardcover', 'paperback', 'vinyl')

    Returns:
        The created Manifestation object
    """
    if meta is None:
        meta = {}
    else:
        meta = dict(meta)
    sanitize_metadata_description(meta)

    # Import shared validation utilities
    from app.core.f3_validation import (
        ISBNValidationError,
        extract_promoted_key_case_insensitive,
        normalize_isbn,
        validate_format_type,
        validate_publisher,
    )

    # Normalize ISBN using shared validation
    if isbn13 is None:
        cand_isbn = extract_promoted_key_case_insensitive(meta, "isbn13")
        if not cand_isbn:
            cand_isbn = extract_promoted_key_case_insensitive(meta, "isbn")
        if cand_isbn and isinstance(cand_isbn, str):
            try:
                isbn13 = normalize_isbn(cand_isbn)
            except ISBNValidationError:
                # Skip invalid ISBNs - they won't be stored
                isbn13 = None
    elif isbn13 and isinstance(isbn13, str):
        try:
            isbn13 = normalize_isbn(isbn13)
        except ISBNValidationError:
            isbn13 = None

    # Normalize publisher using shared validation
    if publisher is None:
        cand_pub = extract_promoted_key_case_insensitive(meta, "publisher")
        if cand_pub and isinstance(cand_pub, str):
            publisher = validate_publisher(cand_pub, strict=False)
    elif publisher and isinstance(publisher, str):
        publisher = validate_publisher(publisher, strict=False)

    # Normalize format_type using shared validation
    if format_type is None:
        cand_fmt = (
            extract_promoted_key_case_insensitive(meta, "format_type")
            or format
            or extract_promoted_key_case_insensitive(meta, "format")
            or extract_promoted_key_case_insensitive(meta, "video_format")
            or extract_promoted_key_case_insensitive(meta, "format_name")
        )
        if cand_fmt and isinstance(cand_fmt, str):
            format_type = validate_format_type(cand_fmt, strict=False)
    elif format_type and isinstance(format_type, str):
        format_type = validate_format_type(format_type, strict=False)

    if format is None:
        format = format_type or meta.get("format") or meta.get("video_format") or meta.get("format_name")
    if label is None:
        label = meta.get("label") or meta.get("studio") or meta.get("imprint") or publisher
    if barcode is None:
        barcode = meta.get("barcode") or meta.get("identifier") or ean or upc or isbn13
    if catalog_number is None:
        catalog_number = meta.get("catalog_number") or meta.get("catno") or meta.get("sku")
    resolved_cover_url = cover_url or (str(meta.get("cover_url")).strip() if meta.get("cover_url") else None)

    # Prune promoted and cross-tier leak keys from metadata (case-insensitive)
    pruned_keys_lower = {"isbn13", "isbn", "publisher", "format_type", "authors", "author", "mechanics", "work_kind", "issn"}
    for k in [key for key in meta.keys() if isinstance(key, str) and key.lower() in pruned_keys_lower]:
        del meta[k]

    resolved_issue = issue_number or meta.get("issue_number")
    resolved_cum = cumulative_issue_number if cumulative_issue_number is not None else meta.get("cumulative_issue_number")
    resolved_vol = volume or meta.get("volume")
    resolved_pub_year = publication_year if publication_year is not None else meta.get("publication_year")
    resolved_pub_month = publication_month if publication_month is not None else meta.get("publication_month")
    resolved_addon = ean_addon or meta.get("ean_addon")
    resolved_full_barcode = full_barcode or meta.get("full_barcode") or (f"{ean}{resolved_addon}" if ean and resolved_addon else None)

    manifestation = Manifestation(
        expression_id=expression_id,
        isbn13=isbn13,
        upc=upc,
        ean=ean,
        publisher=publisher,
        publication_date=publication_date,
        cover_url=resolved_cover_url,
        format_type=format_type,
        format=format,
        label=label,
        barcode=barcode,
        catalog_number=catalog_number,
        issue_number=resolved_issue,
        cumulative_issue_number=resolved_cum,
        volume=resolved_vol,
        publication_year=resolved_pub_year,
        publication_month=resolved_pub_month,
        ean_addon=resolved_addon,
        full_barcode=resolved_full_barcode,
        meta=meta,
        raw_payload=raw_payload,
    )
    db.session.add(manifestation)
    db.session.commit()

    try:
        from app.core.tasks import link_manifestation_lod_task

        link_manifestation_lod_task.delay(manifestation.id)
    except Exception as exc:  # pylint: disable=broad-except
        _logger_frbr.debug("Failed to dispatch LOD task for manifestation %d: %s", manifestation.id, exc)

    return manifestation


def create_item(
    manifestation_id: int,
    owner_id: str,
    status: str = "available",
    condition: str | None = None,
    meta: dict[str, Any] | None = None,
    raw_payload: dict[str, Any] | None = None,
) -> Item:
    """
    Creates a new Item for a Manifestation.

    Args:
        manifestation_id: The ID of the parent manifestation
        owner_id: The ID of the owner
        status: Status of the item (e.g., 'available', 'lent', 'lost', 'wish_list')
        condition: Condition of the item
        meta: Additional metadata
        raw_payload: Verbatim provider payload JSON
    """
    if meta is None:
        meta = {}
    item = Item(
        manifestation_id=manifestation_id,
        owner_id=owner_id,
        status=status,
        condition=condition,
        meta=meta,
        raw_payload=raw_payload,
    )
    db.session.add(item)
    db.session.commit()
    return item


def get_or_create_book_manifestation(
    isbn: str, title: str, authors: list | None = None, publisher: str | None = None
) -> Manifestation | None:
    """
    Get or create a complete FRBR hierarchy for a book.

    This is a convenience function that creates Work -> Expression -> Manifestation
    if they don't exist, or returns the existing Manifestation.

    Args:
        isbn: ISBN-13 or ISBN-10
        title: Book title
        authors: List of author names
        publisher: Publisher name

    Returns:
        The Manifestation object
    """
    clean_isbn = isbn.replace("-", "").replace(" ", "").strip() if isbn else ""

    # Check if manifestation already exists
    manifestation: Manifestation | None = None
    if clean_isbn:
        manifestation = Manifestation.query.filter_by(isbn13=clean_isbn).first()  # type: ignore[assignment]
    if not manifestation and isbn:
        manifestation = Manifestation.query.filter_by(isbn13=isbn).first()  # type: ignore[assignment]

    clean_authors = normalize_authors_list(authors) if authors else []

    if manifestation:
        # Update metadata if provided (authors belong on Work tier, publisher on Manifestation tier)
        changed = False
        if publisher and not manifestation.publisher:
            manifestation.publisher = publisher.strip()[:255]
            changed = True
        if title:
            meta_copy = dict(manifestation.meta or {})
            meta_copy["Title"] = title
            manifestation.meta = meta_copy
            changed = True
        if clean_authors and manifestation.expression and manifestation.expression.work:
            work_obj = manifestation.expression.work
            w_meta = dict(work_obj.meta or {})
            if not w_meta.get("authors"):
                w_meta["authors"] = clean_authors
                work_obj.meta = w_meta
            for author_name in clean_authors:
                contrib = get_or_create_contributor(author_name, "person")
                if contrib:
                    add_work_contribution(work_obj.id, contrib.id, "author")
            changed = True
        if changed:
            db.session.commit()
        return manifestation

    # Create the full FRBR hierarchy (store authors strictly on Work tier)
    work_meta: dict[str, Any] = {"original_language": "en"}
    if clean_authors:
        work_meta["authors"] = clean_authors
    work = create_work(title=title, meta=work_meta)
    for author_name in clean_authors:
        contrib = get_or_create_contributor(author_name, "person")
        if contrib:
            add_work_contribution(work.id, contrib.id, "author")
    expression = create_expression(work_id=work.id, content_type="text", language="en")

    metadata: dict[str, Any] = {"Title": title}

    manifestation = create_manifestation(
        expression_id=expression.id,
        isbn13=clean_isbn or isbn,
        publisher=publisher,
        format_type="book",
        meta=metadata,
    )

    return manifestation


def get_or_create_contributor(name: str, contributor_type: str = "person") -> Contributor | None:
    """
    Get an existing contributor by name, or create a new one.

    Args:
        name: Display name of the contributor.
        contributor_type: ``'person'`` or ``'organization'``.

    Returns:
        The existing or newly created :class:`~app.db.audio.Contributor`.
    """
    from sqlalchemy.exc import IntegrityError

    contributor: Contributor | None = Contributor.query.filter_by(name=name, type=contributor_type).first()  # type: ignore[assignment]
    if contributor:
        return contributor

    try:
        contributor = Contributor(name=name, type=contributor_type)
        db.session.add(contributor)
        db.session.commit()
        return contributor
    except IntegrityError:
        db.session.rollback()
        return Contributor.query.filter_by(name=name, type=contributor_type).first()  # type: ignore[no-any-return]


def add_work_contribution(
    work_id: int,
    contributor_id: int,
    role: str,
    sequence: int = 0,
) -> WorkContribution:
    """
    Link a contributor to a Work with a creative role (Composition Event).

    Args:
        work_id: ID of the parent :class:`~app.db.core.Work`.
        contributor_id: ID of the :class:`~app.db.audio.Contributor`.
        role: Creative role (see :data:`~app.db.audio.WORK_CONTRIBUTION_ROLES`).
        sequence: Display order when multiple contributors share the same role.

    Returns:
        The created :class:`~app.db.audio.WorkContribution`.
    """
    contribution = WorkContribution(
        work_id=work_id,
        contributor_id=contributor_id,
        role=role,
        sequence=sequence,
    )
    db.session.add(contribution)
    db.session.commit()
    return contribution


def add_expression_contribution(
    expression_id: int,
    contributor_id: int,
    role: str,
    sequence: int = 0,
) -> ExpressionContribution:
    """
    Link a contributor to an Expression with a performance role (Performance Event).

    Args:
        expression_id: ID of the parent :class:`~app.db.core.Expression`.
        contributor_id: ID of the :class:`~app.db.audio.Contributor`.
        role: Performance role (see :data:`~app.db.audio.EXPRESSION_CONTRIBUTION_ROLES`).
        sequence: Display order when multiple contributors share the same role.

    Returns:
        The created :class:`~app.db.audio.ExpressionContribution`.
    """
    contribution = ExpressionContribution(
        expression_id=expression_id,
        contributor_id=contributor_id,
        role=role,
        sequence=sequence,
    )
    db.session.add(contribution)
    db.session.commit()
    return contribution


def create_work_part(container_work_id: int, part_work_id: int, sequence: int = 0) -> WorkPart:
    """
    Declare that a Work is a part of a container Work (F15 Complex Work).

    Args:
        container_work_id: ID of the box-set or anthology :class:`~app.db.core.Work`.
        part_work_id: ID of the member :class:`~app.db.core.Work`.
        sequence: Display order of the part within the container.

    Returns:
        The created :class:`~app.db.audio.WorkPart`.
    """
    work_part = WorkPart(
        container_work_id=container_work_id,
        part_work_id=part_work_id,
        sequence=sequence,
    )
    db.session.add(work_part)
    db.session.commit()
    return work_part


def add_manifestation_contribution(
    manifestation_id: int,
    contributor_id: int,
    role: str,
    sequence: int = 0,
) -> ManifestationContribution:
    """
    Link a contributor to a Manifestation with a publication role (Publication Event).

    Args:
        manifestation_id: ID of the parent :class:`~app.db.core.Manifestation`.
        contributor_id: ID of the :class:`~app.db.audio.Contributor`.
        role: Publication role (see :data:`~app.db.video.MANIFESTATION_VIDEO_ROLES`).
        sequence: Display order when multiple contributors share the same role.

    Returns:
        The created :class:`~app.db.video.ManifestationContribution`.
    """
    contribution = ManifestationContribution(
        manifestation_id=manifestation_id,
        contributor_id=contributor_id,
        role=role,
        sequence=sequence,
    )
    db.session.add(contribution)
    db.session.commit()
    return contribution


# ---------------------------------------------------------------------------
# FRBRoo F16 Container Work (board games)
# ---------------------------------------------------------------------------


def add_container_component(
    container_work_id: int,
    component_name: str,
    *,
    aggregated_work_id: int | None = None,
    aggregated_item_id: int | None = None,
    quantity: int = 1,
) -> "ContainerAggregation":
    """
    Add a component to an F16 Container Work (e.g., a board game box).

    Exactly one of ``aggregated_work_id`` (for abstract Works like a rulebook)
    or ``aggregated_item_id`` (for physical components like board/pieces) must
    be provided — enforced by the ``ck_container_aggregation_type_match``
    check constraint on the model.

    Args:
        container_work_id: ID of the container :class:`~app.db.core.Work` (the box).
        component_name: Human-readable label (e.g., ``"Rulebook"``, ``"Main Board"``).
        aggregated_work_id: Optional Work ID for an aggregated Work (rulebook).
        aggregated_item_id: Optional Item ID for an aggregated physical component.
        quantity: Number of these components in the box (default 1).

    Returns:
        The created :class:`~app.db.games.ContainerAggregation`.

    Raises:
        ValueError: If both or neither of the aggregated IDs are provided.
    """
    from app.db.games import ContainerAggregation

    if (aggregated_work_id is None) == (aggregated_item_id is None):
        raise ValueError(
            "Exactly one of aggregated_work_id (rulebook Work) or aggregated_item_id (physical component Item) must be provided."
        )

    if aggregated_work_id is not None:
        validate_work_not_expansion_aggregated(aggregated_work_id)

    aggregated_type = "work" if aggregated_work_id is not None else "item"
    agg = ContainerAggregation(
        container_work_id=container_work_id,
        aggregated_type=aggregated_type,
        aggregated_work_id=aggregated_work_id,
        aggregated_item_id=aggregated_item_id,
        component_name=component_name,
        quantity=quantity,
    )
    db.session.add(agg)
    db.session.commit()
    return agg


def link_expansion_to_base(
    base_work_id: int,
    expansion_work_id: int,
    link_type: str = WORK_LINK_TYPE_IS_EXPANSION_OF,
) -> WorkExpansionLink:
    """
    Reify an expansion relationship between two F1 Works.

    Creates a :class:`~app.db.core.WorkExpansionLink` row and enforces the
    SHACL constraint that an expansion Work must not be aggregated into an F16
    Container Work.

    Args:
        base_work_id: ID of the base game Work.
        expansion_work_id: ID of the expansion Work.
        link_type: Controlled link type (default ``is_expansion_of``).

    Returns:
        The created or existing :class:`~app.db.core.WorkExpansionLink`.

    Raises:
        ValueError: If *link_type* is unknown or the ontology guard fires.
    """
    if link_type not in WORK_LINK_TYPES:
        raise ValueError(f"Invalid work link type {link_type!r}; must be one of {WORK_LINK_TYPES}")

    validate_container_not_linked_as_expansion(expansion_work_id)
    validate_work_not_expansion_aggregated(expansion_work_id)

    existing: WorkExpansionLink | None = (
        WorkExpansionLink.query.filter_by(
            base_work_id=base_work_id,
            expansion_work_id=expansion_work_id,
            link_type=link_type,
        )
        .order_by(WorkExpansionLink.id.asc())
        .first()
    )
    if existing is not None:
        return existing

    link = WorkExpansionLink(
        base_work_id=base_work_id,
        expansion_work_id=expansion_work_id,
        link_type=link_type,
    )
    db.session.add(link)
    db.session.commit()
    return link


def get_or_create_rulebook_work(container_work: Work, title: str | None = None) -> Work:
    """
    Get or create the aggregated Rulebook Work inside an F16 Container.

    The rulebook is a sibling Work whose title is derived from the container
    (``"<container title> — Rulebook"``) unless explicitly overridden.  If a
    rulebook Work is already aggregated into the container, it is returned
    as-is (idempotent).

    Args:
        container_work: The container (box) :class:`~app.db.core.Work`.
        title: Optional explicit title for the rulebook Work.

    Returns:
        The rulebook :class:`~app.db.core.Work` (already linked via
        :class:`~app.db.games.ContainerAggregation` with
        ``aggregated_type='work'`` and ``component_name='Rulebook'``).
    """
    from app.db.games import ContainerAggregation

    # Look for an existing aggregated Work component named 'Rulebook'
    existing = (
        ContainerAggregation.query.filter_by(
            container_work_id=container_work.id,
            aggregated_type="work",
            component_name="Rulebook",
        )
        .order_by(ContainerAggregation.id.asc())
        .first()
    )
    if existing and existing.aggregated_work_id:
        return db.session.get(Work, existing.aggregated_work_id)  # type: ignore[return-value]

    rulebook_title = title or f"{container_work.title} — Rulebook"
    rulebook = create_work(title=rulebook_title, meta={"aggregated_into_work_id": container_work.id})
    add_container_component(
        container_work_id=container_work.id,
        component_name="Rulebook",
        aggregated_work_id=rulebook.id,
        quantity=1,
    )
    return rulebook


def serialize_container_aggregation(container_work: Work | None) -> dict[str, Any]:
    """
    Serialize an F16 Container Work's contents for API payloads.

    Returns a dict with two keys:

    - ``works``  — aggregated Works (e.g. Rulebook) with ``work_id``, ``title``, ``quantity``.
    - ``items``  — aggregated Items (physical components) with ``item_id``,
      ``component_name``, ``quantity``.

    Safe to call with ``None`` — returns empty buckets.
    """
    result: dict[str, Any] = {"works": [], "items": []}
    if container_work is None:
        return result

    for agg in getattr(container_work, "aggregates", None) or []:
        if agg.aggregated_type == "work" and agg.aggregated_work_id:
            work = db.session.get(Work, agg.aggregated_work_id)
            result["works"].append(
                {
                    "aggregation_id": agg.id,
                    "work_id": agg.aggregated_work_id,
                    "title": getattr(work, "title", None),
                    "component_name": agg.component_name,
                    "quantity": agg.quantity or 1,
                }
            )
        elif agg.aggregated_type == "item" and agg.aggregated_item_id:
            result["items"].append(
                {
                    "aggregation_id": agg.id,
                    "item_id": agg.aggregated_item_id,
                    "component_name": agg.component_name,
                    "quantity": agg.quantity or 1,
                }
            )
    return result


# --- UPDATE METHODS ---


def sync_entity_contributions(
    entity: Work | Expression | Manifestation,
    contributions: list[dict[str, Any]],
) -> None:
    """Reconcile an entity's contribution rows with *contributions*.

    Accepts a list of dicts shaped ``{"name": str, "role": str, "sequence": int}``
    (as produced by :func:`parse_agent_input`).  For each entry the function
    resolves (or creates) a :class:`Contributor` row and then:

      * Adds missing contribution links.
      * Updates ``sequence`` on existing links.
      * Removes contribution links that are no longer present in *contributions*.

    The entire reconciliation runs inside a single database transaction so
    partial failures roll back cleanly.

    The correct contribution table is chosen based on the concrete type of
    *entity* (``Work`` → :class:`WorkContribution`, ``Expression`` →
    :class:`ExpressionContribution`, ``Manifestation`` →
    :class:`ManifestationContribution`).
    """
    if entity is None:
        return

    # Pick the right contribution model and FK column.
    if isinstance(entity, Work):
        contrib_cls = WorkContribution
        fk_attr = "work_id"
    elif isinstance(entity, Expression):
        contrib_cls = ExpressionContribution
        fk_attr = "expression_id"
    elif isinstance(entity, Manifestation):
        contrib_cls = ManifestationContribution
        fk_attr = "manifestation_id"
    else:
        return

    entity_id = entity.id

    # Fetch existing contribution rows for this entity.
    existing: list[Any] = list(db.session.execute(select(contrib_cls).where(getattr(contrib_cls, fk_attr) == entity_id)).scalars().all())

    # Build lookup: (contributor_id, role) → contribution row
    existing_lookup: dict[tuple[int, str], Any] = {}
    for row in existing:
        existing_lookup[(row.contributor_id, row.role)] = row

    desired_keys: set[tuple[int, str]] = set()

    for entry in contributions:
        name = entry.get("name")
        if not name:
            continue
        role = str(entry.get("role") or "contributor").strip()
        sequence = int(entry.get("sequence", 0))

        contributor = get_or_create_contributor(name, contributor_type="person")
        if contributor is None:
            continue

        key = (contributor.id, role)
        desired_keys.add(key)

        if key in existing_lookup:
            row = existing_lookup[key]
            if row.sequence != sequence:
                row.sequence = sequence
        else:
            new_row = contrib_cls(
                **{fk_attr: entity_id},
                contributor_id=contributor.id,
                role=role,
                sequence=sequence,
            )
            db.session.add(new_row)

    # Remove obsolete rows.
    for key, row in existing_lookup.items():
        if key not in desired_keys:
            db.session.delete(row)

    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        _logger_frbr.exception("sync_entity_contributions failed for %s id=%s", type(entity).__name__, entity_id)
        raise


def update_work(
    work_id: int,
    title: str | None = None,
    sort_title: str | None = None,
    meta: dict[str, Any] | None = None,
    raw_payload: dict[str, Any] | None = None,
    contributions: list[dict[str, Any]] | None = None,
    series_memberships: list[dict[str, Any]] | None = None,
) -> Work:
    """
    Update an existing Work.

    Args:
        work_id: The ID of the work to update
        title: New title for the work
        sort_title: New alphabetical sort title
        meta: Metadata to merge with existing
        raw_payload: Verbatim provider payload JSON
        contributions: Optional structured contribution list to reconcile.

    Returns:
        The updated Work object
    """
    work = db.session.get(Work, work_id)
    if work is None:
        raise ValueError(f"Work with id {work_id} not found")

    if title is not None:
        work.title = title
        if sort_title is None:
            work.sort_title = derive_sort_title(title)
    if sort_title is not None:
        work.sort_title = sort_title
    if raw_payload is not None:
        work.raw_payload = raw_payload
    current_meta = dict(work.meta or {})
    if meta is not None:
        sanitize_metadata_description(meta)
        current_meta.update(meta)

    if "authors" in current_meta:
        current_meta["authors"] = normalize_authors_list(current_meta["authors"])

    work.meta = current_meta
    db.session.commit()

    if contributions is not None:
        sync_entity_contributions(work, contributions)
        author_names = [
            c["name"]
            for c in sorted(contributions, key=lambda x: int(x.get("sequence", 0)))
            if str(c.get("role", "author")).lower() in ("author", "creator", "writer", "contributor") and c.get("name")
        ]
        if not author_names:
            author_names = [c["name"] for c in sorted(contributions, key=lambda x: int(x.get("sequence", 0))) if c.get("name")]
        current_meta = dict(work.meta or {})
        current_meta["authors"] = author_names
        work.meta = current_meta
        db.session.commit()
    elif meta is not None and "authors" in meta:
        desired_contributions = [
            {"name": author_name, "role": "author", "sequence": idx} for idx, author_name in enumerate(current_meta.get("authors", []))
        ]
        sync_entity_contributions(work, desired_contributions)
    if series_memberships is not None:
        from app.db.models import WorkPart, WorkSeriesMembership

        # Batch-fetch existing memberships and legacy parts using SQLAlchemy 2.0
        existing_memberships = {
            m.series_work_id: m
            for m in db.session.execute(select(WorkSeriesMembership).where(WorkSeriesMembership.work_id == work.id)).scalars().all()
        }
        existing_legacy_parts = {
            wp.container_work_id: wp for wp in db.session.execute(select(WorkPart).where(WorkPart.part_work_id == work.id)).scalars().all()
        }

        # Validate desired series works and build desired map (series_id -> sequence_order)
        desired_series_map: dict[int, tuple[int, Decimal]] = {}
        for sm_dict in series_memberships:
            raw_s_id = sm_dict.get("series_work_id") or sm_dict.get("series_id")
            if raw_s_id is None:
                continue
            series_id = int(raw_s_id)
            if series_id == work.id:
                continue
            series_work = db.session.get(Work, series_id)
            if not series_work:
                raise ValueError(f"Series Work with id {series_id} does not exist")
            raw_order = sm_dict.get("sequence_order") if sm_dict.get("sequence_order") is not None else sm_dict.get("sequence", 0)
            try:
                dec_order = Decimal(str(raw_order))
            except (InvalidOperation, ValueError, TypeError):
                dec_order = Decimal("0")
            desired_series_map[series_id] = (int(dec_order), dec_order)

        # Add new or update existing memberships
        for s_id, (seq, dec_order) in desired_series_map.items():
            if s_id in existing_memberships:
                existing_memberships[s_id].sequence = seq
                existing_memberships[s_id].sequence_order = dec_order
            else:
                db.session.add(
                    WorkSeriesMembership(
                        work_id=work.id,
                        series_work_id=s_id,
                        sequence=seq,
                        sequence_order=dec_order,
                    )
                )

        for s_id, (seq, _) in desired_series_map.items():
            if s_id in existing_memberships:
                existing_memberships[s_id].sequence = seq
            if s_id in existing_legacy_parts:
                existing_legacy_parts[s_id].sequence = seq
            else:
                db.session.add(WorkPart(container_work_id=s_id, part_work_id=work.id, sequence=seq))

        # Remove memberships that are no longer desired
        for s_id, mem in existing_memberships.items():
            if s_id not in desired_series_map:
                db.session.delete(mem)
                if s_id in existing_legacy_parts:
                    db.session.delete(existing_legacy_parts[s_id])

        db.session.commit()

    return work


@dataclass(frozen=True)
class ExpressionChange:
    """A partial update to an :class:`Expression`.

    Every field is optional and ``None`` means "leave unchanged", so this is a
    patch rather than a replacement. It is frozen because a change is assembled
    once and then applied; mutating it mid-apply would make the resulting
    expression depend on evaluation order.

    This replaces seven optional parameters. They were all ``| None``, so
    passing ``language`` where ``kind`` was meant was invisible to a type
    checker -- and ``kind`` is validated against a controlled vocabulary, so the
    mistake showed up as a puzzling ``ValueError`` far from the call site.
    """

    work_id: int | None = None
    content_type: str | None = None
    language: str | None = None
    meta: dict[str, Any] | None = None
    kind: str | None = None
    raw_payload: dict[str, Any] | None = None
    contributions: list[dict[str, Any]] | None = None


def _expression_change(change: "ExpressionChange | None", kwargs: dict[str, Any]) -> ExpressionChange:
    """Build an :class:`ExpressionChange` from an explicit value or legacy kwargs."""
    if change is not None:
        return change
    if not kwargs:
        return ExpressionChange()
    unknown = set(kwargs) - {f.name for f in dataclasses.fields(ExpressionChange)}
    if unknown:
        raise TypeError(f"update_expression() got unexpected keyword arguments: {sorted(unknown)}")
    return ExpressionChange(**kwargs)


def update_expression(
    expression_id: int,
    change: ExpressionChange | None = None,
    **kwargs: Any,
) -> Expression:
    """
    Update an existing Expression.

    Args:
        expression_id: The ID of the expression to update.
        change: The fields to change. May also be supplied as individual
            keyword arguments, which is what existing call sites do; a field
            name that is not a member raises ``TypeError`` rather than being
            ignored.

    Returns:
        The updated Expression object

    Raises:
        ValueError: If the Expression/Work does not exist, or *kind* is not in
                    the controlled vocabulary.
        TypeError: If an unknown field name is passed.
    """
    change = _expression_change(change, kwargs)
    (
        work_id,
        content_type,
        language,
        meta,
        kind,
        raw_payload,
        contributions,
    ) = dataclasses.astuple(change)

    expr = db.session.get(Expression, expression_id)
    if expr is None:
        raise ValueError(f"Expression with id {expression_id} not found")

    if work_id is not None:
        work = db.session.get(Work, work_id)
        if work is None:
            raise ValueError(f"Work with id {work_id} not found")
        expr.work_id = work_id
    if content_type is not None:
        expr.content_type = content_type
        child_manifs = db.session.execute(select(Manifestation).where(Manifestation.expression_id == expr.id)).scalars().all()
        for m in child_manifs:
            _sync_manifestation_carrier_type(m, content_type)
    if language is not None:
        expr.language = language
    if kind is not None:
        if kind not in EXPRESSION_KINDS:
            raise ValueError(f"Invalid expression kind {kind!r}; must be one of {EXPRESSION_KINDS}")
        expr.kind = kind
    if raw_payload is not None:
        expr.raw_payload = raw_payload
    if meta is not None:
        sanitize_metadata_description(meta)
        current_meta = dict(expr.meta or {})
        current_meta.update(meta)
        expr.meta = current_meta
    db.session.commit()
    if contributions is not None:
        sync_entity_contributions(expr, contributions)
    return expr


def clear_expression_kind(expression_id: int) -> Expression:
    """
    Reset an Expression's ``kind`` to ``None`` (studio/ordinary realization).

    Args:
        expression_id: The ID of the expression to reset.

    Returns:
        The updated Expression object.
    """
    expr = db.session.get(Expression, expression_id)
    if expr is None:
        raise ValueError(f"Expression with id {expression_id} not found")
    expr.kind = None
    db.session.commit()
    return expr


def is_live_performance(expression: Expression | None) -> bool:
    """Return ``True`` iff *expression* is typed as a live-performance Event."""
    return bool(expression is not None and expression.kind == EXPRESSION_KIND_LIVE_PERFORMANCE)


def serialize_contributions(
    work: Work | None = None,
    expression: Expression | None = None,
    manifestation: Manifestation | None = None,
) -> dict[str, list[dict[str, Any]]]:
    """Serialize FRBRoo event contributions for API payloads.

    Returns a dict with three keys, each an ordered list of contributor dicts
    (``name``, ``role``, ``sequence``, ``contributor_id``):

    - ``creators``   — Work-level Composition Event rows (``WorkContribution``).
    - ``performers`` — Expression-level Performance Event rows (``ExpressionContribution``).
    - ``publishers`` — Manifestation-level Publication Event rows (``ManifestationContribution``).

    Any entity left as ``None`` contributes an empty list to its bucket.  The
    serializer tolerates lazy-loaded relationships and missing backrefs so it
    is safe to call from any API surface.
    """
    creators: list[dict[str, Any]] = []
    performers: list[dict[str, Any]] = []
    publishers: list[dict[str, Any]] = []

    if work is not None:
        for wc in getattr(work, "contributions", None) or []:
            contributor = getattr(wc, "contributor", None)
            creators.append(
                {
                    "contributor_id": wc.contributor_id,
                    "name": getattr(contributor, "name", None),
                    "role": wc.role,
                    "sequence": wc.sequence or 0,
                }
            )
        creators.sort(key=lambda c: (c["role"], c["sequence"], c["name"] or ""))

    if expression is not None:
        for ec in getattr(expression, "contributions", None) or []:
            contributor = getattr(ec, "contributor", None)
            performers.append(
                {
                    "contributor_id": ec.contributor_id,
                    "name": getattr(contributor, "name", None),
                    "role": ec.role,
                    "sequence": ec.sequence or 0,
                }
            )
        performers.sort(key=lambda c: (c["role"], c["sequence"], c["name"] or ""))

    if manifestation is not None:
        for mc in getattr(manifestation, "contributions", None) or []:
            contributor = getattr(mc, "contributor", None)
            publishers.append(
                {
                    "contributor_id": mc.contributor_id,
                    "name": getattr(contributor, "name", None),
                    "role": mc.role,
                    "sequence": mc.sequence or 0,
                }
            )
        publishers.sort(key=lambda c: (c["role"], c["sequence"], c["name"] or ""))

    return {"creators": creators, "performers": performers, "publishers": publishers}


def get_or_create_live_performance_expression(
    work_id: int,
    content_type: str = "music",
    language: str = "en",
    venue: str | None = None,
    performance_date: Any | None = None,
    performers: list[tuple[str, str]] | None = None,
    meta: dict[str, Any] | None = None,
) -> Expression:
    """
    Get or create a Performance Event Expression for a live recording.

    Concerts are modeled as an Expression of the parent Work with
    ``kind='live_performance'``.  Performers, venue, and date are captured via
    :class:`ExpressionContribution` rows (Performance Event); venue/date land
    in the expression ``meta`` JSON when provided.

    Args:
        work_id: ID of the parent Work (e.g., the tour/album being performed).
        content_type: Typically ``"music"`` or ``"movie"`` (concert video).
        language: BCP-47 language tag.
        venue: Optional venue name, stored in ``meta['venue']``.
        performance_date: Optional date of the performance, stored ISO in
                          ``meta['performance_date']``.
        performers: Optional list of ``(name, role)`` tuples added as
                    :class:`ExpressionContribution` rows (e.g.,
                    ``[("Miles Davis Quintet", "band")]``).
        meta: Extra ``meta`` keys to merge.

    Returns:
        The existing or newly created Expression with
        ``kind='live_performance'``.
    """
    # Prefer reusing an existing live_performance Expression for the same Work
    # with the same venue/date when one already exists (idempotent).
    existing = (
        Expression.query.filter_by(work_id=work_id, kind=EXPRESSION_KIND_LIVE_PERFORMANCE, content_type=content_type)
        .order_by(Expression.id.asc())
        .first()
    )

    merged_meta: dict[str, Any] = dict(meta or {})
    if venue:
        merged_meta["venue"] = venue
    if performance_date:
        merged_meta["performance_date"] = performance_date.isoformat() if hasattr(performance_date, "isoformat") else str(performance_date)

    if existing is not None:
        # Merge any newly provided venue/date/meta into the existing row.
        if merged_meta:
            current = dict(existing.meta or {})
            current.update({k: v for k, v in merged_meta.items() if v is not None})
            existing.meta = current
            db.session.commit()
        expr = existing
    else:
        expr = create_expression(
            work_id=work_id,
            content_type=content_type,
            language=language,
            meta=merged_meta,
            kind=EXPRESSION_KIND_LIVE_PERFORMANCE,
        )

    for name, role in performers or []:
        contributor = get_or_create_contributor(name, contributor_type="person")
        if contributor is not None:
            already = ExpressionContribution.query.filter_by(expression_id=expr.id, contributor_id=contributor.id, role=role).first()
            if already is None:
                add_expression_contribution(expression_id=expr.id, contributor_id=contributor.id, role=role)

    return cast(Expression, expr)


def update_manifestation(  # pylint: disable=too-many-arguments,too-many-positional-arguments,redefined-builtin
    manifestation_id: int,
    expression_id: int | None = None,
    isbn13: str | None = None,
    upc: str | None = None,
    ean: str | None = None,
    publisher: str | None = None,
    publication_date: Any | None = None,
    meta: dict[str, Any] | None = None,
    format: str | None = None,
    label: str | None = None,
    barcode: str | None = None,
    catalog_number: str | None = None,
    raw_payload: dict[str, Any] | None = None,
    format_type: str | None = None,
    contributions: list[dict[str, Any]] | None = None,
) -> Manifestation:
    """
    Update an existing Manifestation.

    Args:
        manifestation_id: The ID of the manifestation to update
        expression_id: New parent expression ID
        isbn13: New ISBN-13
        upc: New UPC
        ean: New EAN
        publisher: New publisher name
        publication_date: New publication date
        meta: Metadata to merge with existing
        format: New canonical format
        label: New label
        barcode: New barcode
        catalog_number: New catalog number
        raw_payload: Verbatim provider payload JSON
        format_type: New physical format type (e.g., 'hardcover', 'paperback', 'vinyl')
        contributions: Optional structured contribution list to reconcile.

    Returns:
        The updated Manifestation object
    """
    manif = db.session.get(Manifestation, manifestation_id)
    if manif is None:
        raise ValueError(f"Manifestation with id {manifestation_id} not found")

    if expression_id is not None:
        expr = db.session.get(Expression, expression_id)
        if expr is None:
            raise ValueError(f"Expression with id {expression_id} not found")
        manif.expression_id = expression_id
    if isbn13 is not None:
        if isbn13:
            from app.core.f3_validation import ISBNValidationError, normalize_isbn

            try:
                manif.isbn13 = normalize_isbn(isbn13)
            except ISBNValidationError:
                cleaned_isbn = isbn13.replace("-", "").replace(" ", "").strip().upper()
                manif.isbn13 = cleaned_isbn[:13] if cleaned_isbn else None
        else:
            manif.isbn13 = None
    if upc is not None:
        manif.upc = upc
    if ean is not None:
        manif.ean = ean
    if publisher is not None:
        manif.publisher = publisher.strip()[:255] if publisher else None
    if publication_date is not None:
        manif.publication_date = publication_date
    normalized_format_type = format_type.strip().lower()[:50] if format_type else None
    normalized_format = format.strip().lower()[:50] if format else None
    effective_format = normalized_format_type or normalized_format

    if format_type is not None:
        manif.format_type = normalized_format_type
        if normalized_format_type and format is None:
            manif.format = normalized_format_type
    if format is not None:
        manif.format = format
        if format_type is None and format:
            manif.format_type = normalized_format
    if label is not None:
        manif.label = label
    if barcode is not None:
        manif.barcode = barcode
    if catalog_number is not None:
        manif.catalog_number = catalog_number
    if raw_payload is not None:
        manif.raw_payload = raw_payload
    if meta is not None:
        sanitize_metadata_description(meta)
        current_meta = dict(manif.meta or {})
        current_meta.update(meta)
        if effective_format is None:
            meta_carrier = meta.get("format_type") or meta.get("type") or meta.get("format") or meta.get("Format")
            if meta_carrier:
                effective_format = str(meta_carrier).strip().lower()[:50]
                manif.format = str(meta_carrier)
                manif.format_type = effective_format
        if effective_format:
            current_meta["type"] = effective_format
            if manif.expression:
                category = FORMAT_TO_CATEGORY.get(effective_format) or FORMAT_ALIAS_TO_CATEGORY.get(effective_format) or effective_format
                manif.expression.content_type = category

        if "format_type" in meta and format_type is None and meta["format_type"]:
            manif.format_type = str(meta["format_type"]).strip().lower()[:50]
        if ("publisher" in meta or "Publisher" in meta) and publisher is None:
            cand_pub = meta.get("publisher") or meta.get("Publisher")
            if cand_pub:
                manif.publisher = str(cand_pub).strip()[:255]
        if ("isbn13" in meta or "isbn" in meta) and isbn13 is None:
            cand_isbn = meta.get("isbn13") or meta.get("isbn")
            if cand_isbn:
                from app.core.f3_validation import ISBNValidationError, normalize_isbn

                try:
                    manif.isbn13 = normalize_isbn(str(cand_isbn))
                except ISBNValidationError:
                    cleaned_isbn = str(cand_isbn).replace("-", "").replace(" ", "").strip().upper()
                    manif.isbn13 = cleaned_isbn[:13] if cleaned_isbn else None

        pruned_lower = {"isbn13", "isbn", "publisher", "format_type", "authors", "author", "mechanics", "work_kind", "issn"}
        for k in [key for key in current_meta if str(key).lower() in pruned_lower or str(key).lower() == "format"]:
            current_meta.pop(k, None)

        manif.meta = current_meta
    else:
        if effective_format and manif.expression:
            category = FORMAT_TO_CATEGORY.get(effective_format) or FORMAT_ALIAS_TO_CATEGORY.get(effective_format) or effective_format
            manif.expression.content_type = category
        if manif.meta or effective_format:
            current_meta = dict(manif.meta or {})
            modified = False
            pruned_lower = {"isbn13", "isbn", "publisher", "format_type", "authors", "author", "mechanics", "work_kind", "issn"}
            for k in [key for key in current_meta if str(key).lower() in pruned_lower]:
                current_meta.pop(k, None)
                modified = True
            if format_type is not None or format is not None:
                for k in [key for key in current_meta if str(key).lower() == "format"]:
                    current_meta.pop(k, None)
                    modified = True
                if effective_format and current_meta.get("type") != effective_format:
                    current_meta["type"] = effective_format
                    modified = True
            if modified:
                manif.meta = current_meta

    db.session.commit()
    if contributions is not None:
        sync_entity_contributions(manif, contributions)
    return manif


def apply_custodian_provider_merge(
    manifestation_id: int,
    selections: dict[str, dict[str, Any]],
    user_id: Any = None,
) -> dict[str, Any]:
    """Atomically apply custodian-selected provider fragments across FRBR tiers.

    Acquires row-level locks on Work, Expression, and Manifestation in ascending ID
    order to prevent deadlocks, updates chosen attributes, maintains field-level
    provenance in meta["_provenance"], and records an EntityAuditLog entry.

    Args:
        manifestation_id: ID of the manifestation to update.
        selections: Dictionary keyed by tier ('work', 'expression', 'manifestation'),
            containing field names and their selected value dict:
            e.g. {"work": {"title": {"value": "Dune", "provider": "google_books"}}}
            or direct values with separate provenance:
            {"work": {"title": "Dune"}, "_provenance": {"title": "google_books"}}
        user_id: ID of the acting custodian/administrator.

    Returns:
        Dict summarizing updated entities and changes.
    """
    manif = db.session.get(Manifestation, manifestation_id)
    if manif is None:
        raise ValueError(f"Manifestation with id {manifestation_id} not found")

    expr = db.session.get(Expression, manif.expression_id) if manif.expression_id else None
    work = db.session.get(Work, expr.work_id) if expr and expr.work_id else None

    # Deterministic lock ordering across entities: lock strictly in canonical FRBR
    # hierarchy order (Work -> Expression -> Manifestation) to prevent transaction deadlocks
    entities_to_lock: list[tuple[type, int]] = []
    if work:
        entities_to_lock.append((Work, work.id))
    if expr:
        entities_to_lock.append((Expression, expr.id))
    entities_to_lock.append((Manifestation, manif.id))

    for model_cls, ent_id in entities_to_lock:
        db.session.execute(
            select(model_cls).where(model_cls.id == ent_id).with_for_update().execution_options(populate_existing=True)
        ).scalar_one_or_none()

    diff_log: dict[str, Any] = {"work": {}, "expression": {}, "manifestation": {}}

    # Handle Work tier
    work_sel = selections.get("work") or {}
    if work and work_sel:
        work_meta = dict(work.meta or {})
        work_prov = dict(work_meta.get("_provenance") or {})
        for field, item in work_sel.items():
            if field == "_provenance" or field == "provenance":
                continue
            val = item.get("value") if isinstance(item, dict) and "value" in item else item
            prov = item.get("provider") if isinstance(item, dict) else selections.get("_provenance", {}).get(field)

            if field == "title" and val is not None:
                old_val = work.title
                work.title = str(val).strip()
                work.sort_title = derive_sort_title(work.title)
                diff_log["work"]["title"] = {"before": old_val, "after": work.title}
            elif field in ("authors", "Authors") and val is not None:
                old_val = work_meta.get("authors")
                clean_authors = normalize_authors_list(val)
                work_meta["authors"] = clean_authors
                desired_contribs = [{"name": a, "role": "author", "sequence": idx} for idx, a in enumerate(clean_authors)]
                sync_entity_contributions(work, desired_contribs)
                diff_log["work"]["authors"] = {"before": old_val, "after": clean_authors}
            elif val is not None:
                old_val = work_meta.get(field)
                work_meta[field] = val
                diff_log["work"][field] = {"before": old_val, "after": val}

            if prov:
                work_prov[field] = str(prov)

        if work_prov:
            work_meta["_provenance"] = work_prov
        sanitize_metadata_description(work_meta)
        work.meta = work_meta

    # Handle Expression tier
    expr_sel = selections.get("expression") or {}
    if expr and expr_sel:
        expr_meta = dict(expr.meta or {})
        expr_prov = dict(expr_meta.get("_provenance") or {})
        for field, item in expr_sel.items():
            if field == "_provenance" or field == "provenance":
                continue
            val = item.get("value") if isinstance(item, dict) and "value" in item else item
            prov = item.get("provider") if isinstance(item, dict) else selections.get("_provenance", {}).get(field)

            if field == "language" and val is not None:
                old_val = expr.language
                expr.language = str(val).strip()
                diff_log["expression"]["language"] = {"before": old_val, "after": expr.language}
            elif field in ("content_type", "type") and val is not None:
                old_val = expr.content_type
                expr.content_type = str(val).strip()
                diff_log["expression"]["content_type"] = {"before": old_val, "after": expr.content_type}
            elif field == "kind" and val is not None:
                old_val = expr.kind
                expr.kind = str(val).strip()
                diff_log["expression"]["kind"] = {"before": old_val, "after": expr.kind}
            elif val is not None:
                old_val = expr_meta.get(field)
                expr_meta[field] = val
                diff_log["expression"][field] = {"before": old_val, "after": val}

            if prov:
                expr_prov[field] = str(prov)

        if expr_prov:
            expr_meta["_provenance"] = expr_prov
        sanitize_metadata_description(expr_meta)
        expr.meta = expr_meta

    # Handle Manifestation tier
    manif_sel = selections.get("manifestation") or {}
    if manif_sel:
        from datetime import date

        from app.core.f3_validation import ISBNValidationError, normalize_isbn, validate_format_type

        manif_meta = dict(manif.meta or {})
        manif_prov = dict(manif_meta.get("_provenance") or {})
        for field, item in manif_sel.items():
            if field in ("_provenance", "provenance"):
                continue
            val = item.get("value") if isinstance(item, dict) and "value" in item else item
            prov = item.get("provider") if isinstance(item, dict) else selections.get("_provenance", {}).get(field)

            if field in ("publisher", "Publisher") and val is not None:
                old_val = manif.publisher
                manif.publisher = str(val).strip()[:255]
                diff_log["manifestation"]["publisher"] = {"before": old_val, "after": manif.publisher}
            elif field in ("publication_date", "PublicationDate", "date") and val is not None:
                old_val = str(manif.publication_date) if manif.publication_date else None
                parsed_date: date | None = val if isinstance(val, date) else None
                if parsed_date is None:
                    try:
                        parsed_date = date.fromisoformat(str(val).strip()[:10])
                    except ValueError:
                        parsed_date = None
                if parsed_date is not None:
                    manif.publication_date = parsed_date
                    diff_log["manifestation"]["publication_date"] = {"before": old_val, "after": parsed_date.isoformat()}
            elif field in ("isbn13", "isbn", "ISBN13", "ISBN") and val is not None:
                old_val = manif.isbn13
                try:
                    clean_isbn = normalize_isbn(str(val))
                except ISBNValidationError:
                    stripped = str(val).replace("-", "").replace(" ", "").strip().upper()
                    clean_isbn = stripped[:13] if stripped else None
                if clean_isbn:
                    manif.isbn13 = clean_isbn
                    diff_log["manifestation"]["isbn13"] = {"before": old_val, "after": clean_isbn}
            elif field in ("cover_url", "cover") and val is not None:
                old_val = manif.cover_url or manif_meta.get("cover_url")
                clean_cover = str(val).strip()
                manif.cover_url = clean_cover
                manif_meta["cover_url"] = clean_cover
                diff_log["manifestation"]["cover_url"] = {"before": old_val, "after": clean_cover}
            elif field in ("format", "Format", "format_type", "FORMAT_TYPE") and val is not None:
                old_val = manif.format_type or manif.format
                clean_fmt = validate_format_type(str(val), strict=False)
                if clean_fmt:
                    manif.format = clean_fmt
                    manif.format_type = clean_fmt
                    diff_log["manifestation"]["format_type"] = {"before": old_val, "after": clean_fmt}
            elif field in ("label", "Label") and val is not None:
                old_val = manif.label
                manif.label = str(val).strip()[:255]
                diff_log["manifestation"]["label"] = {"before": old_val, "after": manif.label}
            elif field == "barcode" and val is not None:
                old_val = manif.barcode
                manif.barcode = str(val).strip()[:50]
                diff_log["manifestation"]["barcode"] = {"before": old_val, "after": manif.barcode}
            elif field == "ean" and val is not None:
                old_val = manif.ean
                manif.ean = str(val).strip()[:20]
                diff_log["manifestation"]["ean"] = {"before": old_val, "after": manif.ean}
            elif field == "upc" and val is not None:
                old_val = manif.upc
                manif.upc = str(val).strip()[:20]
                diff_log["manifestation"]["upc"] = {"before": old_val, "after": manif.upc}
            elif field in ("catalog_number", "catno") and val is not None:
                old_val = manif.catalog_number
                manif.catalog_number = str(val).strip()[:100]
                diff_log["manifestation"]["catalog_number"] = {"before": old_val, "after": manif.catalog_number}
            elif val is not None:
                old_val = manif_meta.get(field)
                manif_meta[field] = val
                diff_log["manifestation"][field] = {"before": old_val, "after": val}

            if prov:
                manif_prov[field] = str(prov)

        if manif_prov:
            manif_meta["_provenance"] = manif_prov
        pruned_lower = {"isbn13", "isbn", "publisher", "format_type", "authors", "author", "mechanics", "work_kind", "issn"}
        for k in [key for key in manif_meta if str(key).lower() in pruned_lower]:
            manif_meta.pop(k, None)
        sanitize_metadata_description(manif_meta)
        manif.meta = manif_meta

    # Write EntityAuditLog
    audit = EntityAuditLog(
        entity_type="manifestation",
        entity_id=manif.id,
        actor_id=user_id,
        change_type="provider_merge",
        diff=diff_log,
    )
    db.session.add(audit)
    db.session.commit()

    return {
        "manifestation_id": manif.id,
        "expression_id": expr.id if expr else None,
        "work_id": work.id if work else None,
        "diff": diff_log,
    }


def update_item(
    item_id: int,
    manifestation_id: int | None = None,
    status: str | None = None,
    condition: str | None = None,
    meta: dict[str, Any] | None = None,
    raw_payload: dict[str, Any] | None = None,
) -> Item:
    """
    Update an existing Item.

    Args:
        item_id: The ID of the item to update
        manifestation_id: New parent manifestation ID
        status: New status
        condition: New condition
        meta: Metadata to merge with existing
        raw_payload: Verbatim provider payload JSON

    Returns:
        The updated Item object
    """
    item = db.session.get(Item, item_id)
    if item is None:
        raise ValueError(f"Item with id {item_id} not found")

    if manifestation_id is not None:
        manif = db.session.get(Manifestation, manifestation_id)
        if manif is None:
            raise ValueError(f"Manifestation with id {manifestation_id} not found")
        item.manifestation_id = manifestation_id
    if status is not None:
        item.status = status
    if condition is not None:
        item.condition = condition
    if raw_payload is not None:
        item.raw_payload = raw_payload
    if meta is not None:
        current_meta = dict(item.meta or {})
        current_meta.update(meta)
        item.meta = current_meta
    db.session.commit()
    return item


# ---------------------------------------------------------------------------
# FRBR Relation Management Services
# ---------------------------------------------------------------------------


#: Allowed entity types for reassign (child levels).
_REASSIGN_ALLOWED_TYPES: frozenset[str] = frozenset({"expression", "manifestation", "item"})
#: Allowed entity types for merge (parent levels).
_MERGE_ALLOWED_TYPES: frozenset[str] = frozenset({"work", "expression", "manifestation"})
#: Allowed entity types for split (parent levels).
_SPLIT_ALLOWED_TYPES: frozenset[str] = frozenset({"work", "expression", "manifestation"})

#: Map from child entity type to its parent entity class and FK attribute.
_REASSIGN_PARENT_MAP: dict[str, tuple[Any, str]] = {
    "expression": (Work, "work_id"),
    "manifestation": (Expression, "expression_id"),
    "item": (Manifestation, "manifestation_id"),
}

#: Map from entity type to its child entity class and FK attribute.
_ENTITY_CHILD_MAP: dict[str, tuple[Any, str]] = {
    "work": (Expression, "work_id"),
    "expression": (Manifestation, "expression_id"),
    "manifestation": (Item, "manifestation_id"),
}

#: Map from entity type to its ORM class.
_ENTITY_CLASS_MAP: dict[str, Any] = {
    "work": Work,
    "expression": Expression,
    "manifestation": Manifestation,
    "item": Item,
}


def _get_entity_or_raise(entity_type: str, entity_id: int) -> Any:
    """Fetch an entity by type and ID, raising ValueError if not found."""
    cls = _ENTITY_CLASS_MAP.get(entity_type)
    if cls is None:
        raise ValueError(f"Invalid entity_type: {entity_type!r}")
    entity = db.session.get(cls, entity_id)
    if entity is None:
        raise ValueError(f"{cls.__name__} with id {entity_id} not found")
    return entity


def _has_cycle(entity_type: str, entity_id: int, new_parent_id: int) -> bool:
    """Return True if assigning new_parent_id would create a cycle."""
    parent_cls, _ = _REASSIGN_PARENT_MAP[entity_type]
    # Check if the new parent is the entity itself (only possible if same type)
    if entity_type == "work" and new_parent_id == entity_id:
        return True
    # Walk up the parent chain to detect cycles.
    # We track (class, id) pairs since IDs are not globally unique across tables.
    entity_cls = _ENTITY_CLASS_MAP[entity_type]
    visited: set[tuple[type, int]] = {(entity_cls, entity_id)}
    current_id: int | None = new_parent_id
    current_cls = parent_cls
    while current_id is not None:
        if (current_cls, current_id) in visited:
            return True
        visited.add((current_cls, current_id))
        parent = db.session.get(current_cls, current_id)
        if parent is None:
            break
        # Determine the parent's parent
        if isinstance(parent, Work):
            break  # Work has no parent in FRBR hierarchy
        if isinstance(parent, Expression):
            current_id = parent.work_id
            current_cls = Work
        elif isinstance(parent, Manifestation):
            current_id = parent.expression_id
            current_cls = Expression
        elif isinstance(parent, Item):
            current_id = parent.manifestation_id
            current_cls = Manifestation
        else:
            break
    return False


def _merge_metadata(target_meta: dict[str, Any] | None, source_meta: dict[str, Any] | None) -> dict[str, Any]:
    """Merge source metadata into target, preserving target keys and deduping lists."""
    result = dict(target_meta or {})
    source = dict(source_meta or {})
    sanitize_metadata_description(result)
    sanitize_metadata_description(source)
    for key, value in source.items():
        if key not in result:
            result[key] = value
        else:
            # If both are lists, merge and dedupe
            if isinstance(result[key], list) and isinstance(value, list):
                merged = list(result[key])
                for item in value:
                    if item not in merged:
                        merged.append(item)
                result[key] = merged
    return result


def reassign_frbr_parent(
    entity_type: str,
    entity_id: int,
    new_parent_id: int,
    user_id: Any | None = None,
) -> Any:
    """Reassign an entity's parent to a new parent at the adjacent FRBR level.

    Args:
        entity_type: One of ``"expression"``, ``"manifestation"``, or ``"item"``.
        entity_id: The ID of the entity to reassign.
        new_parent_id: The ID of the new parent entity.
        user_id: Optional UUID of the acting user for audit logging.

    Returns:
        The updated entity.

    Raises:
        ValueError: If validation fails (invalid type, not found, cycle detected).
    """
    if entity_type not in _REASSIGN_ALLOWED_TYPES:
        raise ValueError(f"Invalid entity_type for reassign: {entity_type!r}. " f"Must be one of {sorted(_REASSIGN_ALLOWED_TYPES)}")

    entity = _get_entity_or_raise(entity_type, entity_id)
    parent_cls, parent_fk_attr = _REASSIGN_PARENT_MAP[entity_type]

    new_parent = db.session.get(parent_cls, new_parent_id)
    if new_parent is None:
        raise ValueError(f"{parent_cls.__name__} with id {new_parent_id} not found")

    old_parent_id = getattr(entity, parent_fk_attr)

    # Prevent cycles
    if _has_cycle(entity_type, entity_id, new_parent_id):
        raise ValueError("Reassignment would create a cycle in the FRBR hierarchy")

    # Perform reassignment
    setattr(entity, parent_fk_attr, new_parent_id)

    # Record audit log
    audit = EntityAuditLog(
        entity_type=entity_type,
        entity_id=entity_id,
        actor_id=user_id,
        change_type="reassign",
        diff={
            "parent_fk": parent_fk_attr,
            "old_parent_id": old_parent_id,
            "new_parent_id": new_parent_id,
        },
    )
    db.session.add(audit)
    db.session.commit()
    return entity


#: Audit ``change_type`` per tier, so a single query reconstructs every merge
#: regardless of whether it came from this entry point or the review queue.
_MERGE_CHANGE_TYPES: dict[str, str] = {
    "work": "merge_work",
    "expression": "merge_expression",
    "manifestation": "merge_manifestation",
}


def merge_frbr_entities(
    entity_type: str,
    source_id: int,
    target_id: int,
    user_id: Any | None = None,
    *,
    commit: bool = True,
) -> Any:
    """Merge two entities at the same FRBR level, reparenting children and contributions.

    Every table that references the tier is re-pointed onto the surviving entity
    by :mod:`app.core.frbr_merge`, so wishlist entries, box-set memberships,
    work expansions, container aggregations, social feedback, notes and
    escalation requests follow the survivor instead of being destroyed by the
    source row's ``ON DELETE CASCADE``.

    Args:
        entity_type: One of ``"work"``, ``"expression"``, or ``"manifestation"``.
        source_id: The ID of the source entity (to be deleted).
        target_id: The ID of the target entity (to be kept).
        user_id: Optional UUID of the acting user for audit logging.
        commit: When ``True`` (default), commit on success and roll back on
            failure; when ``False``, flush changes so a caller's transaction
            owns commit and rollback.

    Returns:
        The target entity (with merged children and metadata).

    Raises:
        ValueError: If validation fails.
    """
    if entity_type not in _MERGE_ALLOWED_TYPES:
        raise ValueError(f"Invalid entity_type for merge: {entity_type!r}. " f"Must be one of {sorted(_MERGE_ALLOWED_TYPES)}")
    if source_id == target_id:
        raise ValueError("Cannot merge an entity with itself")

    _get_entity_or_raise(entity_type, source_id)
    _get_entity_or_raise(entity_type, target_id)

    entity_cls = _ENTITY_CLASS_MAP[entity_type]

    try:
        # Lock both rows in ascending id order so a concurrent merge of the same
        # pair cannot interleave and double-consolidate, then validate against
        # the locked DB state.
        locked = frbr_merge.lock_pair(entity_cls, source_id, target_id)
        by_id = {row.id: row for row in locked}
        if source_id not in by_id or target_id not in by_id:
            raise ValueError("One of the entities no longer exists; the merge was aborted")
        source = by_id[source_id]
        target = by_id[target_id]

        if entity_type == "expression":
            if source.language != target.language:
                raise ValueError(f"Cannot merge Expressions with different languages: {source.language!r} vs {target.language!r}")
            if source.content_type != target.content_type:
                raise ValueError(
                    f"Cannot merge Expressions with different content types: {source.content_type!r} vs {target.content_type!r}"
                )

        # Re-point every referencing table for this tier.  Child entities and
        # contributions are included in the map, so this replaces the previous
        # hand-rolled per-tier blocks that covered only two of thirteen columns.
        repointed = frbr_merge.repoint_references(entity_type, source_id, target_id)

        # Merge metadata
        target.meta = _merge_metadata(target.meta, source.meta)

        if entity_type == "manifestation":
            # FRBRoo F3: identifiers belong to the Manifestation and nowhere else.
            frbr_merge.consolidate_manifestation_identifiers(target, source)

        # Record audit log and tombstone
        extra_diff = {
            "migrated_children": repointed.get(_ENTITY_CHILD_MAP[entity_type][0].__name__ + "." + _ENTITY_CHILD_MAP[entity_type][1], 0),
            "migrated_contributions": repointed.get("WorkContribution.work_id")
            or repointed.get("ExpressionContribution.expression_id")
            or repointed.get("ManifestationContribution.manifestation_id")
            or 0,
        }
        frbr_merge.record_merge_tombstone(
            entity_type=entity_type,
            source_id=source_id,
            target_id=target_id,
            actor_id=user_id,
            repointed=repointed,
            extra_diff=extra_diff,
        )

        # Tombstone pending duplicate candidates referencing the source entity
        # in the same transaction so no stale review row outlives the merge.
        now = datetime.now(UTC)
        db.session.execute(
            update(DuplicateCandidate)
            .where(
                DuplicateCandidate.entity_tier == entity_type,
                DuplicateCandidate.status == DUPLICATE_STATUS_PENDING,
                or_(
                    and_(DuplicateCandidate.source_id == source_id, DuplicateCandidate.target_id == target_id),
                    and_(DuplicateCandidate.source_id == target_id, DuplicateCandidate.target_id == source_id),
                ),
            )
            .values(
                status=DUPLICATE_STATUS_MERGED,
                resolved_at=now,
                resolved_by_id=user_id,
            )
        )
        db.session.execute(
            update(DuplicateCandidate)
            .where(
                DuplicateCandidate.entity_tier == entity_type,
                DuplicateCandidate.status == DUPLICATE_STATUS_PENDING,
                or_(
                    DuplicateCandidate.source_id == source_id,
                    DuplicateCandidate.target_id == source_id,
                ),
            )
            .values(
                status=DUPLICATE_STATUS_DISMISSED,
                resolved_at=now,
                resolved_by_id=user_id,
            )
        )

        # Drop the source with a Core-level DELETE; an ORM delete would cascade
        # delete-orphan over re-pointed children (see frbr_merge.delete_source_row).
        frbr_merge.delete_source_row(source)
        if commit:
            db.session.commit()
        else:
            db.session.flush()
    except Exception:
        if commit:
            db.session.rollback()
        raise

    return target


def split_frbr_entity(
    entity_type: str,
    source_id: int,
    child_ids_to_split: list[int],
    new_entity_attrs: dict[str, Any],
    user_id: Any | None = None,
) -> Any:
    """Split selected children from an entity into a newly created sibling entity.

    Args:
        entity_type: One of ``"work"``, ``"expression"``, or ``"manifestation"``.
        source_id: The ID of the source entity.
        child_ids_to_split: IDs of children to move to the new entity.
        new_entity_attrs: Attributes for the new entity (e.g., ``{"title": "..."}``
            for a Work).
        user_id: Optional UUID of the acting user for audit logging.

    Returns:
        The newly created entity.

    Raises:
        ValueError: If validation fails.
    """
    if entity_type not in _SPLIT_ALLOWED_TYPES:
        raise ValueError(f"Invalid entity_type for split: {entity_type!r}. " f"Must be one of {sorted(_SPLIT_ALLOWED_TYPES)}")
    if not child_ids_to_split:
        raise ValueError("child_ids_to_split must not be empty")

    source = _get_entity_or_raise(entity_type, source_id)
    child_cls, child_fk_attr = _ENTITY_CHILD_MAP[entity_type]

    # Validate all children exist and belong to source
    children: list[Any] = list(
        db.session.execute(
            select(child_cls).where(
                child_cls.id.in_(child_ids_to_split),
                getattr(child_cls, child_fk_attr) == source_id,
            )
        )
        .scalars()
        .all()
    )
    if len(children) != len(child_ids_to_split):
        raise ValueError(f"Some child IDs do not exist or do not belong to {entity_type} {source_id}")

    # Determine the parent of the source (so the new entity inherits it)
    if entity_type == "work":
        # Work has no parent; new Work is standalone
        new_entity_parent_attrs: dict[str, Any] = {}
    elif entity_type == "expression":
        new_entity_parent_attrs = {"work_id": source.work_id}
    else:  # manifestation
        new_entity_parent_attrs = {"expression_id": source.expression_id}

    # Build attributes for the new entity
    entity_cls = _ENTITY_CLASS_MAP[entity_type]
    create_attrs = {**new_entity_parent_attrs, **new_entity_attrs}

    # Create the new entity
    new_entity = entity_cls(**create_attrs)
    db.session.add(new_entity)
    db.session.flush()  # Get the new entity's ID

    # Reparent selected children from source to new entity
    reparented_count = 0
    for child in children:
        setattr(child, child_fk_attr, new_entity.id)
        reparented_count += 1

    # Record audit log on the source entity
    audit = EntityAuditLog(
        entity_type=entity_type,
        entity_id=source_id,
        actor_id=user_id,
        change_type="split",
        diff={
            "new_entity_id": new_entity.id,
            "reparented_children": reparented_count,
            "child_ids": child_ids_to_split,
        },
    )
    db.session.add(audit)
    db.session.commit()
    return new_entity


#: Media category → its canonical ``unknown_*`` placeholder format,
#: derived from the taxonomy so it stays in sync automatically.
_CATEGORY_TO_UNKNOWN_FORMAT = {category: fmt for fmt, category in FORMAT_TO_CATEGORY.items() if fmt.startswith("unknown_")}


def _resolve_carrier_format(current_format: Any, new_type: str) -> str:
    """
    Resolve the carrier format to store after a content-type change.

    A real carrier (e.g. ``bluray``, ``vinyl``) whose category matches the new
    type is preserved. A carrier from another category (the type genuinely
    changed category) or a type-like/empty value degrades to the category's
    ``unknown_*`` placeholder instead of clobbering the carrier with the
    content type itself.

    Args:
        current_format: The format currently stored (column or meta value).
        new_type: The new content type being applied (e.g. ``movie``, ``music``).

    Returns:
        The carrier format to persist.
    """
    new_category = FORMAT_ALIAS_TO_CATEGORY.get(new_type.strip().lower())
    current = str(current_format or "").strip().lower()
    if current in FORMAT_TO_CATEGORY and (new_category is None or FORMAT_TO_CATEGORY[current] == new_category):
        return current
    if new_category:
        unknown = _CATEGORY_TO_UNKNOWN_FORMAT.get(new_category)
        if unknown:
            return unknown
    return current or new_type


def _sync_type_meta(meta: dict[str, Any], current_format: Any, new_type: str) -> str:
    """
    Sync a type change into an entity meta dict, preserving the carrier format.

    Sets ``type`` to the new type, resolves the canonical carrier via
    :func:`_resolve_carrier_format`, and strips redundant ``format``/``Format``
    keys from ``meta`` so structural ``Manifestation.format_type`` / ``format``
    columns remain the single source of truth.

    Args:
        meta: The entity meta dict to mutate.
        current_format: The authoritative current carrier (e.g. ``format_type`` or ``format`` column).
        new_type: The new content type.

    Returns:
        The resolved carrier format.
    """
    carrier = _resolve_carrier_format(current_format or meta.get("format") or meta.get("Format"), new_type)
    meta["type"] = new_type
    for key in [k for k in meta if str(k).lower() == "format"]:
        meta.pop(key, None)
    return carrier


def _sync_manifestation_carrier_type(manif: Manifestation, new_type: str, *, clean_items: bool = False) -> str:
    """Resolve and sync carrier format onto Manifestation columns while stripping stale meta format keys."""
    m_meta = dict(manif.meta or {})
    carrier = _sync_type_meta(m_meta, manif.format_type or manif.format, new_type)
    manif.meta = m_meta
    if hasattr(manif, "format"):
        manif.format = carrier
    if hasattr(manif, "format_type"):
        manif.format_type = carrier.strip().lower()[:50] if carrier else None
    if clean_items:
        _sync_manifestation_items_type(manif.id)
    return carrier


_CARRIER_TYPE_DRIFT_KEYS = ("format", "Format", "type")


def _prune_carrier_type_keys(entity: Any) -> None:
    """Strip carrier/type drift keys from Work, Expression, or Item metadata."""
    raw_meta = getattr(entity, "meta", None)
    if not isinstance(raw_meta, dict) or not raw_meta:
        return
    if any(k in raw_meta for k in _CARRIER_TYPE_DRIFT_KEYS):
        cleaned = dict(raw_meta)
        for key in _CARRIER_TYPE_DRIFT_KEYS:
            cleaned.pop(key, None)
        entity.meta = cleaned


def _sync_manifestation_items_type(manifestation_id: int) -> None:
    """Strip stale carrier/format keys from child Items instead of duplicating Manifestation carrier data."""
    child_items = db.session.execute(select(Item).where(Item.manifestation_id == manifestation_id)).scalars().all()
    for item in child_items:
        _prune_carrier_type_keys(item)


def update_frbr_entity_type(
    entity_class: Any,
    entity_id: int,
    new_type: str,
) -> Any:
    """
    Update the type of a FRBR entity and adapt parent/child entities without polluting Work or Item meta.

    Carrier formats (``bluray``, ``vinyl`` …) live exclusively on Manifestations;
    valid carriers survive category changes while invalid or type-like values degrade
    to the category's ``unknown_*`` placeholder.  Stale ``type``/``format``/``Format``
    keys on Work, Expression, and Item metadata are pruned rather than duplicated.
    """
    entity = db.session.get(entity_class, entity_id)
    if not entity:
        raise ValueError(f"{entity_class.__name__} with id {entity_id} not found")

    if entity_class == Manifestation:
        _sync_manifestation_carrier_type(entity, new_type, clean_items=True)
        if entity.expression:
            entity.expression.content_type = new_type
            _prune_carrier_type_keys(entity.expression)
            if entity.expression.work:
                _prune_carrier_type_keys(entity.expression.work)
    elif entity_class == Expression:
        entity.content_type = new_type
        _prune_carrier_type_keys(entity)
        if entity.work:
            _prune_carrier_type_keys(entity.work)
        child_manifs = db.session.execute(select(Manifestation).where(Manifestation.expression_id == entity.id)).scalars().all()
        for m in child_manifs:
            _sync_manifestation_carrier_type(m, new_type, clean_items=True)
    elif entity_class == Work:
        _prune_carrier_type_keys(entity)
        child_exprs = db.session.execute(select(Expression).where(Expression.work_id == entity.id)).scalars().all()
        for sub_expr in child_exprs:
            sub_expr.content_type = new_type
            _prune_carrier_type_keys(sub_expr)
            sub_manifs = db.session.execute(select(Manifestation).where(Manifestation.expression_id == sub_expr.id)).scalars().all()
            for m in sub_manifs:
                _sync_manifestation_carrier_type(m, new_type, clean_items=True)

    db.session.commit()
    return entity


# FRBR entity classes use the documented PURL namespace. Structural
# relationships use the IFLA FRBRer namespace (as in the JSON-LD context).
FRBR = Namespace("http://purl.org/vocab/frbr/core#")
FRBRER = Namespace("http://iflastandards.info/ns/frbr/frbrer/")
FRBROO = Namespace("http://iflastandards.info/ns/fr/frbr/frbroo/")
SIOC = Namespace("http://rdfs.org/sioc/ns#")
SCHEMA = Namespace("https://schema.org/")
PROV = Namespace("http://www.w3.org/ns/prov#")
IQOQO = Namespace("https://iqoqo.org/ontology#")


def _frbr_uri(entity_type: str, entity_id: object, base_url: str) -> URIRef:
    """Return one of the four canonical FRBR identity IRIs."""
    return URIRef(canonical_frbr_iri(entity_type, entity_id, base_url))


def _related_uri(entity_type: str, entity_id: object, base_url: str) -> URIRef:
    """Return a canonical IRI for an enriched related entity."""
    return URIRef(canonical_related_iri(entity_type, entity_id, base_url))


# Schema.org type mapping for content types
SCHEMA_TYPE_MAP = {
    "text": SCHEMA.Book,
    "audiobook": SCHEMA.Audiobook,
    "music": SCHEMA.MusicAlbum,
    "movie": SCHEMA.Movie,
    "board_game": SCHEMA.Game,
    "puzzle": SCHEMA.Product,
    "concert": SCHEMA.MusicEvent,
    "lego": SCHEMA.Product,
}


def _add_provenance_triples(
    g: Graph,
    m_uri: URIRef,
    meta: dict[str, Any],
    raw_payload: dict[str, Any] | None = None,
    isbn: str | None = None,
) -> None:
    """Extract external provenance and attach prov:wasDerivedFrom."""
    prov_url = meta.get("source_url") or meta.get("provenance_url") or meta.get("was_derived_from") or meta.get("provenance")
    if prov_url and str(prov_url).startswith(("http://", "https://")):
        safe_prov = _safe_iri(str(prov_url))
        if safe_prov is not None:
            g.add((m_uri, PROV.wasDerivedFrom, URIRef(safe_prov)))
        return

    # Check for multi-provider field provenance in meta["_provenance"] or meta["provenance"]
    provenance_map = meta.get("_provenance")
    if not isinstance(provenance_map, dict):
        provenance_map = meta.get("provenance")

    sources_to_add: set[str] = set()
    if isinstance(provenance_map, dict):
        for prov_val in provenance_map.values():
            if prov_val and isinstance(prov_val, str):
                sources_to_add.add(prov_val)

    if not sources_to_add:
        source = meta.get("data_source") or meta.get("source") or meta.get("provider")
        if not source and raw_payload:
            source = raw_payload.get("source") or raw_payload.get("data_source")
        if source:
            sources_to_add.add(str(source))

    if not sources_to_add:
        return

    for source_entry in sorted(sources_to_add):
        source_str = source_entry.lower()
        if source_str.startswith(("http://", "https://")):
            safe_prov = _safe_iri(source_entry)
            if safe_prov is not None:
                g.add((m_uri, PROV.wasDerivedFrom, URIRef(safe_prov)))
        elif "google" in source_str:
            if isbn:
                g.add((m_uri, PROV.wasDerivedFrom, URIRef(f"https://www.googleapis.com/books/v1/volumes?q=isbn:{isbn}")))
            else:
                g.add((m_uri, PROV.wasDerivedFrom, URIRef("https://books.google.com")))
        elif "openlibrary" in source_str or "open_library" in source_str:
            olid = meta.get("openlibrary_id") or meta.get("olid")
            if olid:
                g.add((m_uri, PROV.wasDerivedFrom, URIRef(f"https://openlibrary.org/books/{olid}")))
            elif isbn:
                g.add((m_uri, PROV.wasDerivedFrom, URIRef(f"https://openlibrary.org/isbn/{isbn}")))
            else:
                g.add((m_uri, PROV.wasDerivedFrom, URIRef("https://openlibrary.org")))
        elif "musicbrainz" in source_str:
            mbid = meta.get("musicbrainz_id") or meta.get("mbid")
            if mbid:
                g.add((m_uri, PROV.wasDerivedFrom, URIRef(f"https://musicbrainz.org/release/{mbid}")))
            else:
                g.add((m_uri, PROV.wasDerivedFrom, URIRef("https://musicbrainz.org")))
        elif "bgg" in source_str or "boardgamegeek" in source_str:
            bgg_id = meta.get("bgg_id") or meta.get("boardgamegeek_id")
            if bgg_id:
                g.add((m_uri, PROV.wasDerivedFrom, URIRef(f"https://boardgamegeek.com/boardgame/{bgg_id}")))
            else:
                g.add((m_uri, PROV.wasDerivedFrom, URIRef("https://boardgamegeek.com")))
        elif "allegro" in source_str:
            allegro_url = meta.get("allegro_url")
            if allegro_url:
                safe_allegro = _safe_iri(str(allegro_url))
                if safe_allegro is not None:
                    g.add((m_uri, PROV.wasDerivedFrom, URIRef(safe_allegro)))
            else:
                g.add((m_uri, PROV.wasDerivedFrom, URIRef("https://allegro.pl")))


def _emit_expression_rdf_triples(
    g: Graph,
    e_uri: URIRef,
    *,
    language: str | None = None,
    tags: Iterable[Any] = (),
    is_concert: bool = False,
    performers: Iterable[Any] = (),
    start_date: Any = None,
    location: Any = None,
) -> None:
    """Emit Expression-scoped RDF triples (language, SIOC topics, and live performance events)."""
    if language:
        g.add((e_uri, SCHEMA.inLanguage, Literal(str(language))))
    for tag in tags:
        if tag:
            g.add((e_uri, SIOC.topic, Literal(tag)))
    if not is_concert:
        return
    g.add((e_uri, RDF.type, SCHEMA.MusicEvent))
    for p in performers:
        performer_name = p.get("name") if isinstance(p, dict) else p
        if performer_name:
            performer_node = BNode()
            g.add((performer_node, RDF.type, SCHEMA.Person))
            g.add((performer_node, SCHEMA.name, Literal(str(performer_name))))
            g.add((e_uri, SCHEMA.performer, performer_node))
    if start_date:
        g.add((e_uri, SCHEMA.startDate, Literal(str(start_date))))
    if location:
        g.add((e_uri, SCHEMA.location, Literal(str(location))))


def _emit_semantic_link_triple(g: Graph, subj_uri: URIRef, link: Any) -> None:
    """Emit RDF equivalence or seeAlso triples for one accepted SemanticLink."""
    ext_uri = link.get("external_uri") if isinstance(link, dict) else getattr(link, "external_uri", None)
    if not ext_uri:
        return
    safe_ext = _safe_iri(str(ext_uri))
    if safe_ext is None or not safe_ext.startswith(("http://", "https://")):
        return
    authority = str(link.get("authority", "") if isinstance(link, dict) else getattr(link, "authority", "")).strip().lower()
    ext_ref = URIRef(safe_ext)
    if authority == "custom_url":
        g.add((subj_uri, RDFS.seeAlso, ext_ref))
        g.add((subj_uri, SCHEMA.sameAs, ext_ref))
    else:
        g.add((subj_uri, OWL.sameAs, ext_ref))
        g.add((subj_uri, SCHEMA.sameAs, ext_ref))


def _emit_series_membership_rdf(
    g: Graph,
    w_uri: URIRef,
    s_uri: URIRef,
    *,
    work_id: Any = None,
    sequence: int | None = None,
    sequence_order: Any = None,
    prev_work_id: Any = None,
    next_work_id: Any = None,
) -> None:
    """Emit CreativeWorkSeries, legacy series triples, and scoped ListItem ordering triples."""
    g.add((s_uri, RDF.type, SCHEMA.CreativeWorkSeries))
    g.add((w_uri, SCHEMA.partOfSeries, s_uri))
    g.add((w_uri, SCHEMA.isPartOf, s_uri))
    if sequence is not None:
        g.add((w_uri, SCHEMA.position, Literal(sequence, datatype=XSD.integer)))

    entry_suffix = f"#entry-{work_id}" if work_id is not None else f"#entry-{str(w_uri).rstrip('/').rsplit('/', 1)[-1]}"
    list_item_uri = URIRef(f"{s_uri}{entry_suffix}")
    g.add((list_item_uri, RDF.type, SCHEMA.ListItem))
    g.add((list_item_uri, SCHEMA.item, w_uri))
    g.add((list_item_uri, SCHEMA.isPartOf, s_uri))
    effective_order = sequence_order if sequence_order is not None else sequence
    if effective_order is not None:
        try:
            g.add((list_item_uri, SCHEMA.position, Literal(Decimal(str(effective_order)).normalize(), datatype=XSD.decimal)))
        except (InvalidOperation, ValueError, TypeError):
            pass
    if prev_work_id is not None:
        g.add((list_item_uri, SCHEMA.previousItem, URIRef(f"{s_uri}#entry-{prev_work_id}")))
    if next_work_id is not None:
        g.add((list_item_uri, SCHEMA.nextItem, URIRef(f"{s_uri}#entry-{next_work_id}")))


def _enrich_dict_item(g: Graph, item: dict[str, Any], base_url: str) -> None:
    """Enrich graph with relational and provenance metadata from a plain dictionary item."""
    m_id = item.get("manifestation_id")
    e_id = item.get("expression_id")
    w_id = item.get("work_id")
    m_uri = _frbr_uri("manifestation", m_id, base_url) if m_id is not None else None
    e_uri = _frbr_uri("expression", e_id, base_url) if e_id is not None else None
    w_uri = _frbr_uri("work", w_id, base_url) if w_id is not None else None

    if m_uri is not None:
        if item.get("publisher"):
            g.add((m_uri, SCHEMA.publisher, Literal(str(item["publisher"]))))
        pub_date = item.get("publication_date") or item.get("date_published") or item.get("year")
        if pub_date:
            g.add((m_uri, SCHEMA.datePublished, Literal(str(pub_date))))

        cover = item.get("cover_url") or item.get("image")
        if cover:
            encoded_cover = _safe_iri(str(cover))
            if encoded_cover is not None:
                img_iri = encoded_cover if encoded_cover.startswith(("http://", "https://")) else f"{base_url}/{encoded_cover}"
                g.add((m_uri, SCHEMA.image, URIRef(img_iri)))
            else:
                _logger_frbr.warning("Skipping malformed cover URL for manifestation %s", m_id)

        for c in item.get("contributors", []):
            if isinstance(c, dict):
                c_name = c.get("name")
                c_type = c.get("type", "person")
                c_id = c.get("id", c_name)
                c_uri = _related_uri("contributors", c_id, base_url)
                g.add((c_uri, RDF.type, SCHEMA.Person if c_type == "person" else SCHEMA.Organization))
                if c_name:
                    g.add((c_uri, SCHEMA.name, Literal(c_name)))
                g.add((m_uri, SCHEMA.contributor, c_uri))
            elif isinstance(c, str):
                c_uri = _related_uri("contributors", c, base_url)
                g.add((c_uri, RDF.type, SCHEMA.Person))
                g.add((c_uri, SCHEMA.name, Literal(c)))
                g.add((m_uri, SCHEMA.contributor, c_uri))

        _add_provenance_triples(g, m_uri, item, isbn=item.get("isbn"))

    if e_uri is not None and item.get("language"):
        g.add((e_uri, SCHEMA.inLanguage, Literal(str(item["language"]))))

    if w_uri is not None:
        is_part_of = item.get("is_part_of") or item.get("container_work_id")
        if is_part_of:
            p_uri = URIRef(str(is_part_of)) if str(is_part_of).startswith("http") else _frbr_uri("work", is_part_of, base_url)
            g.add((w_uri, SCHEMA.isPartOf, p_uri))
            g.add((p_uri, SCHEMA.hasPart, w_uri))

        has_part = item.get("has_part")
        if has_part:
            p_list = has_part if isinstance(has_part, list) else [has_part]
            for p in p_list:
                p_uri = URIRef(str(p)) if str(p).startswith("http") else _frbr_uri("work", p, base_url)
                g.add((w_uri, SCHEMA.hasPart, p_uri))
                g.add((p_uri, SCHEMA.isPartOf, w_uri))

    for link in item.get("semantic_links", []):
        link_status = link.get("status", "accepted") if isinstance(link, dict) else getattr(link, "status", "accepted")
        if link_status == "accepted":
            e_type = link.get("entity_type") if isinstance(link, dict) else getattr(link, "entity_type", "manifestation")
            e_id_link = link.get("entity_id") if isinstance(link, dict) else getattr(link, "entity_id", None)
            target_uri: URIRef | None
            if e_type == "contributor":
                target_uri = _related_uri("contributors", e_id_link, base_url) if e_id_link else None
            elif e_type == "work":
                target_uri = w_uri
            elif e_type == "expression":
                target_uri = e_uri
            else:
                target_uri = m_uri
            if target_uri is not None:
                _emit_semantic_link_triple(g, target_uri, link)

    if w_uri is not None:
        work_id_val = item.get("work_id")
        for sm in item.get("series_memberships", []):
            series_id = sm.get("series_work_id") if isinstance(sm, dict) else getattr(sm, "series_work_id", None)
            seq = sm.get("sequence") if isinstance(sm, dict) else getattr(sm, "sequence", None)
            seq_order = sm.get("sequence_order") if isinstance(sm, dict) else getattr(sm, "sequence_order", None)
            prev_w = sm.get("previous_work") if isinstance(sm, dict) else None
            next_w = sm.get("next_work") if isinstance(sm, dict) else None
            prev_id = prev_w.get("id") if isinstance(prev_w, dict) else None
            next_id = next_w.get("id") if isinstance(next_w, dict) else None
            if series_id:
                s_uri = URIRef(str(series_id)) if str(series_id).startswith("http") else _frbr_uri("work", series_id, base_url)
                _emit_series_membership_rdf(
                    g,
                    w_uri,
                    s_uri,
                    work_id=work_id_val,
                    sequence=seq,
                    sequence_order=seq_order,
                    prev_work_id=prev_id,
                    next_work_id=next_id,
                )

    for rel in item.get("work_relations", []):
        rel_src = rel.get("source_work_id") if isinstance(rel, dict) else getattr(rel, "source_work_id", None)
        rel_tgt = rel.get("target_work_id") if isinstance(rel, dict) else getattr(rel, "target_work_id", None)
        if rel_src and rel_tgt:
            src_uri = URIRef(str(rel_src)) if str(rel_src).startswith("http") else _frbr_uri("work", rel_src, base_url)
            tgt_uri = URIRef(str(rel_tgt)) if str(rel_tgt).startswith("http") else _frbr_uri("work", rel_tgt, base_url)
            g.add((src_uri, FRBROO.R2_is_derivative_of, tgt_uri))
            g.add((src_uri, SCHEMA.isBasedOn, tgt_uri))


def _enrich_graph_from_db(
    g: Graph,
    items: list[Any],
    base_url: str,
    collection_uri: str | URIRef | None = None,
    enrichment_profile: str = "public",
) -> None:
    """Add contributor, WorkPart, ImageScan, provenance, and UserCollection triples from DB.

    Args:
        g: The RDF graph to enrich.
        items: List of items to enrich.
        base_url: Base URL for generating URIs.
        collection_uri: Optional collection URI for hasPart/isPartOf relationships.
        enrichment_profile: "public" for public-safe enrichment (excludes private data),
                           "full" for authenticated export (includes all data).
    """
    if collection_uri:
        coll_uri_ref = URIRef(str(collection_uri))
        g.add((coll_uri_ref, RDF.type, SCHEMA.Collection))
        for item in items:
            if isinstance(item, dict):
                m_id = item.get("manifestation_id")
                i_id = item.get("id")
            else:
                if hasattr(item, "manifestation_id"):
                    m_id = item.manifestation_id
                    i_id = getattr(item, "id", None)
                elif hasattr(item, "expression_id"):
                    m_id = getattr(item, "id", None)
                    i_id = None
                else:
                    m_id = None
                    i_id = None

            if m_id is not None:
                m_uri = _frbr_uri("manifestation", m_id, base_url)
                g.add((coll_uri_ref, SCHEMA.hasPart, m_uri))
                g.add((m_uri, SCHEMA.isPartOf, coll_uri_ref))
            if i_id and i_id != m_id:
                i_uri = _frbr_uri("item", i_id, base_url)
                g.add((coll_uri_ref, SCHEMA.hasPart, i_uri))
                g.add((i_uri, SCHEMA.isPartOf, coll_uri_ref))

    for item in items:
        if isinstance(item, dict):
            _enrich_dict_item(g, item, base_url)

    seen_works: set[int] = set()
    seen_expressions: set[int] = set()
    seen_manifestations: set[int] = set()
    seen_items: set[int] = set()
    seen_contributors: set[int] = set()
    work_anchor_ids: set[int] = set()
    expr_anchor_ids: set[int] = set()

    for item in items:
        if isinstance(item, dict):
            continue  # Handled above via _enrich_dict_item

        # Resolve IDs from ORM objects
        if hasattr(item, "manifestation_id") and hasattr(item, "manifestation"):
            # Item object
            db_item = item
            seen_items.add(db_item.id)
            m = db_item.manifestation
            if not m:
                if db_item.manifestation_id:
                    seen_manifestations.add(db_item.manifestation_id)
                continue
            seen_manifestations.add(m.id)
            if m.expression:
                seen_expressions.add(m.expression.id)
                if m.expression.work:
                    seen_works.add(m.expression.work.id)
                elif m.expression.work_id:
                    seen_works.add(m.expression.work_id)
            elif m.expression_id:
                seen_expressions.add(m.expression_id)
        elif hasattr(item, "expression_id"):
            # Manifestation object
            m = item
            seen_manifestations.add(m.id)
            if hasattr(m, "expression") and m.expression:
                seen_expressions.add(m.expression.id)
                if m.expression.work:
                    seen_works.add(m.expression.work.id)
                elif m.expression.work_id:
                    seen_works.add(m.expression.work_id)
            elif m.expression_id:
                seen_expressions.add(m.expression_id)
        elif hasattr(item, "work_id"):
            # Expression anchor: enrich parent Work plus child Manifestations
            seen_expressions.add(item.id)
            expr_anchor_ids.add(item.id)
            if item.work_id:
                seen_works.add(item.work_id)
            for m_child in getattr(item, "manifestations", []) or []:
                if getattr(m_child, "id", None) is not None:
                    seen_manifestations.add(m_child.id)
        elif hasattr(item, "expressions") or isinstance(item, Work):
            # Work anchor: recursively enrich child Expressions and grandchild Manifestations
            seen_works.add(item.id)
            work_anchor_ids.add(item.id)
            for expr_child in getattr(item, "expressions", []) or []:
                if getattr(expr_child, "id", None) is not None:
                    seen_expressions.add(expr_child.id)
                    expr_anchor_ids.add(expr_child.id)
                for m_child in getattr(expr_child, "manifestations", []) or []:
                    if getattr(m_child, "id", None) is not None:
                        seen_manifestations.add(m_child.id)

    try:
        from sqlalchemy import or_

        from app.db.core import WorkExpansionLink, WorkRelation
        from app.db.games import ContainerAggregation

        # Expand SQL child IDs for direct Work/Expression anchor objects even when relationships were not eager-loaded
        try:
            if work_anchor_ids:
                child_expr_ids = db.session.execute(select(Expression.id).where(Expression.work_id.in_(work_anchor_ids))).scalars().all()
                for ce_id in child_expr_ids:
                    seen_expressions.add(ce_id)
                    expr_anchor_ids.add(ce_id)
            if expr_anchor_ids:
                child_manif_ids = (
                    db.session.execute(select(Manifestation.id).where(Manifestation.expression_id.in_(expr_anchor_ids))).scalars().all()
                )
                for cm_id in child_manif_ids:
                    seen_manifestations.add(cm_id)
        except (SQLAlchemyError, RuntimeError):
            pass

        # WorkContributions
        if seen_works:
            contribs = (
                db.session.execute(
                    select(WorkContribution)
                    .options(joinedload(WorkContribution.contributor))
                    .where(WorkContribution.work_id.in_(seen_works))
                )
                .scalars()
                .all()
            )
            for wc in contribs:
                seen_contributors.add(wc.contributor_id)
                w_uri = _frbr_uri("work", wc.work_id, base_url)
                c_uri = _related_uri("contributors", wc.contributor_id, base_url)
                g.add((c_uri, RDF.type, IQOQO.Contributor))
                g.add((c_uri, RDF.type, SCHEMA.Person if wc.contributor and wc.contributor.type == "person" else SCHEMA.Organization))
                if wc.contributor:
                    g.add((c_uri, SCHEMA.name, Literal(wc.contributor.name)))
                g.add((w_uri, SCHEMA.contributor, c_uri))
                g.add((w_uri, FRBRER.creator, c_uri))
                if wc.role.lower() in {"author", "creator"}:
                    g.add((w_uri, SCHEMA.author, c_uri))

        # ExpressionContributions
        if seen_expressions:
            expr_contribs = (
                db.session.execute(
                    select(ExpressionContribution)
                    .options(joinedload(ExpressionContribution.contributor))
                    .where(ExpressionContribution.expression_id.in_(seen_expressions))
                )
                .scalars()
                .all()
            )
            for ec in expr_contribs:
                seen_contributors.add(ec.contributor_id)
                e_uri = _frbr_uri("expression", ec.expression_id, base_url)
                c_uri = _related_uri("contributors", ec.contributor_id, base_url)
                g.add((c_uri, RDF.type, IQOQO.Contributor))
                g.add((c_uri, RDF.type, SCHEMA.Person if ec.contributor and ec.contributor.type == "person" else SCHEMA.Organization))
                if ec.contributor:
                    g.add((c_uri, SCHEMA.name, Literal(ec.contributor.name)))
                g.add((e_uri, SCHEMA.contributor, c_uri))
                g.add((e_uri, SCHEMA.performer, c_uri))

        # ManifestationContributions
        if seen_manifestations:
            m_contribs = (
                db.session.execute(
                    select(ManifestationContribution)
                    .options(joinedload(ManifestationContribution.contributor))
                    .where(ManifestationContribution.manifestation_id.in_(seen_manifestations))
                )
                .scalars()
                .all()
            )
            for mc in m_contribs:
                seen_contributors.add(mc.contributor_id)
                m_uri = _frbr_uri("manifestation", mc.manifestation_id, base_url)
                c_uri = _related_uri("contributors", mc.contributor_id, base_url)
                g.add((c_uri, RDF.type, IQOQO.Contributor))
                g.add((c_uri, RDF.type, SCHEMA.Person if mc.contributor and mc.contributor.type == "person" else SCHEMA.Organization))
                if mc.contributor:
                    g.add((c_uri, SCHEMA.name, Literal(mc.contributor.name)))
                g.add((m_uri, SCHEMA.contributor, c_uri))

        # WorkParts (container aggregation)
        if seen_works:
            parts = db.session.execute(select(WorkPart).where(WorkPart.container_work_id.in_(seen_works))).scalars().all()
            for wp in parts:
                container_uri = _frbr_uri("work", wp.container_work_id, base_url)
                part_uri = _frbr_uri("work", wp.part_work_id, base_url)
                g.add((part_uri, SCHEMA.isPartOf, container_uri))
                g.add((container_uri, SCHEMA.hasPart, part_uri))

        # ImageScans - only include in full profile (authenticated exports)
        if enrichment_profile == "full" and seen_manifestations:
            scans = db.session.execute(select(ImageScan).where(ImageScan.manifestation_id.in_(seen_manifestations))).scalars().all()
            clean_base = base_url.rstrip("/")
            for scan in scans:
                m_uri = _frbr_uri("manifestation", scan.manifestation_id, base_url)
                encoded_path = _safe_iri(str(scan.file_path))
                if encoded_path is not None:
                    img_uri = URIRef(f"{clean_base}/{encoded_path.lstrip('/')}")
                    g.add((m_uri, SCHEMA.image, img_uri))
                    scan_uri = URIRef(f"{clean_base}/image-scans/{scan.id}")
                    g.add((scan_uri, RDF.type, IQOQO.ImageScan))
                    g.add((scan_uri, IQOQO.scanManifestation, m_uri))
                    g.add((scan_uri, IQOQO.filePath, Literal(str(scan.file_path))))
                    g.add((scan_uri, SCHEMA.contentUrl, img_uri))
                    if scan.scan_type:
                        g.add((scan_uri, IQOQO.scanType, Literal(str(scan.scan_type))))
                    if scan.source:
                        g.add((scan_uri, IQOQO.scanSource, Literal(str(scan.source))))
                else:
                    _logger_frbr.warning("Skipping malformed ImageScan path for manifestation %s", scan.manifestation_id)

        # UserCollections - only include in full profile (authenticated exports)
        # Private collection names should not be exposed in public RDF
        if enrichment_profile == "full" and seen_items:
            links = db.session.execute(select(UserCollectionItem).where(UserCollectionItem.item_id.in_(seen_items))).scalars().all()
            for link in links:
                coll = link.collection
                if coll:
                    coll_uri = _related_uri("collections", coll.id, base_url)
                    i_uri = _frbr_uri("item", link.item_id, base_url)
                    g.add((coll_uri, RDF.type, SCHEMA.Collection))
                    g.add((coll_uri, SCHEMA.name, Literal(coll.name)))
                    g.add((coll_uri, SCHEMA.hasPart, i_uri))
                    g.add((i_uri, SCHEMA.isPartOf, coll_uri))

        # Manifestations enrichment: publisher, datePublished, image, prov:wasDerivedFrom
        if seen_manifestations:
            manifests = db.session.execute(select(Manifestation).where(Manifestation.id.in_(seen_manifestations))).scalars().all()
            for m in manifests:
                m_uri = _frbr_uri("manifestation", m.id, base_url)
                if m.publisher:
                    g.add((m_uri, SCHEMA.publisher, Literal(m.publisher)))
                pub_date = (
                    getattr(m, "publication_date", None)
                    or (m.meta.get("publication_date") if m.meta else None)
                    or (m.meta.get("year") if m.meta else None)
                )
                if pub_date:
                    g.add((m_uri, SCHEMA.datePublished, Literal(str(pub_date))))
                cover = getattr(m, "cover_url", None) or (m.meta.get("cover_url") if m.meta else None)
                if cover:
                    encoded_cover = _safe_iri(str(cover))
                    if encoded_cover is not None:
                        img_iri = encoded_cover if encoded_cover.startswith(("http://", "https://")) else f"{base_url}/{encoded_cover}"
                        g.add((m_uri, SCHEMA.image, URIRef(img_iri)))
                    else:
                        _logger_frbr.warning("Skipping malformed cover URL for manifestation %s", m.id)

                _add_provenance_triples(g, m_uri, m.meta or {}, getattr(m, "raw_payload", None), getattr(m, "isbn13", None))

        # Expressions enrichment: inLanguage, sioc:topic, live-concert MusicEvent strictly on e_uri
        if seen_expressions:
            exprs = (
                db.session.execute(
                    select(Expression)
                    .options(selectinload(Expression.contributions).selectinload(ExpressionContribution.contributor))
                    .where(Expression.id.in_(seen_expressions))
                )
                .scalars()
                .all()
            )
            for expr in exprs:
                e_uri = _frbr_uri("expression", expr.id, base_url)
                expression_meta = expr.meta if isinstance(expr.meta, dict) else {}
                expr_tags = expression_meta.get("tags") or expression_meta.get("Tags") or []
                is_live = expr.kind == EXPRESSION_KIND_LIVE_PERFORMANCE
                event_date = (
                    expression_meta.get("start_date") or expression_meta.get("performance_date") or expression_meta.get("event_date")
                )
                venue = expression_meta.get("location") or expression_meta.get("venue")
                _emit_expression_rdf_triples(
                    g,
                    e_uri,
                    language=getattr(expr, "language", None),
                    tags=expr_tags,
                    is_concert=is_live,
                    start_date=event_date,
                    location=venue,
                )
                if is_live:
                    for contribution in getattr(expr, "contributions", []) or []:
                        contributor = getattr(contribution, "contributor", None)
                        contributor_uri = _related_uri("contributors", contribution.contributor_id, base_url)
                        contributor_type = SCHEMA.Person if contributor and contributor.type == "person" else SCHEMA.Organization
                        g.add((contributor_uri, RDF.type, contributor_type))
                        if contributor:
                            g.add((contributor_uri, SCHEMA.name, Literal(contributor.name)))
                        g.add((e_uri, SCHEMA.performer, contributor_uri))

        # OpenCollections / legacy meta URIs for Manifestation and Work
        if seen_manifestations:
            m_rows = db.session.execute(select(Manifestation).where(Manifestation.id.in_(seen_manifestations))).scalars().all()
            for m_obj in m_rows:
                lod_links = (m_obj.meta or {}).get("lod_links") if isinstance(m_obj.meta, dict) else None
                oc_uri = lod_links.get("opencollections_uri") if isinstance(lod_links, dict) else None
                safe_oc = _safe_iri(str(oc_uri)) if oc_uri else None
                if safe_oc is not None:
                    m_uri = _frbr_uri("manifestation", m_obj.id, base_url)
                    oc_ref = URIRef(safe_oc)
                    g.add((m_uri, OWL.sameAs, oc_ref))
                    g.add((m_uri, SCHEMA.sameAs, oc_ref))
                    g.add((m_uri, RDFS.seeAlso, oc_ref))

        if seen_works:
            w_rows = db.session.execute(select(Work).where(Work.id.in_(seen_works))).scalars().all()
            for w_obj in w_rows:
                lod_links = (w_obj.meta or {}).get("lod_links") if isinstance(w_obj.meta, dict) else None
                oc_uri = lod_links.get("opencollections_uri") if isinstance(lod_links, dict) else None
                safe_oc = _safe_iri(str(oc_uri)) if oc_uri else None
                if safe_oc is not None:
                    w_uri = _frbr_uri("work", w_obj.id, base_url)
                    oc_ref = URIRef(safe_oc)
                    g.add((w_uri, OWL.sameAs, oc_ref))
                    g.add((w_uri, SCHEMA.sameAs, oc_ref))
                    g.add((w_uri, RDFS.seeAlso, oc_ref))

        # WorkSeriesMembership (CreativeWorkSeries + scoped ListItem + partOfSeries/position)
        if seen_works:
            series_members = (
                db.session.execute(
                    select(WorkSeriesMembership)
                    .where(WorkSeriesMembership.work_id.in_(seen_works))
                    .order_by(WorkSeriesMembership.sequence_order.asc(), WorkSeriesMembership.work_id.asc())
                )
                .scalars()
                .all()
            )
            series_ids_for_neighbors = list({sm.series_work_id for sm in series_members})
            neighbor_lookup: dict[tuple[int, int], tuple[int | None, int | None]] = {}
            if series_ids_for_neighbors:
                ordered_subq = (
                    select(
                        WorkSeriesMembership.series_work_id.label("series_work_id"),
                        WorkSeriesMembership.work_id.label("work_id"),
                        func.lag(WorkSeriesMembership.work_id)
                        .over(
                            partition_by=WorkSeriesMembership.series_work_id,
                            order_by=[WorkSeriesMembership.sequence_order.asc(), WorkSeriesMembership.work_id.asc()],
                        )
                        .label("prev_work_id"),
                        func.lead(WorkSeriesMembership.work_id)
                        .over(
                            partition_by=WorkSeriesMembership.series_work_id,
                            order_by=[WorkSeriesMembership.sequence_order.asc(), WorkSeriesMembership.work_id.asc()],
                        )
                        .label("next_work_id"),
                    )
                    .where(WorkSeriesMembership.series_work_id.in_(series_ids_for_neighbors))
                    .subquery()
                )
                for n_row in db.session.execute(
                    select(
                        ordered_subq.c.series_work_id,
                        ordered_subq.c.work_id,
                        ordered_subq.c.prev_work_id,
                        ordered_subq.c.next_work_id,
                    ).where(ordered_subq.c.work_id.in_(seen_works))
                ).all():
                    neighbor_lookup[(int(n_row.series_work_id), int(n_row.work_id))] = (
                        int(n_row.prev_work_id) if n_row.prev_work_id else None,
                        int(n_row.next_work_id) if n_row.next_work_id else None,
                    )

            for sm in series_members:
                w_uri = _frbr_uri("work", sm.work_id, base_url)
                s_uri = _frbr_uri("work", sm.series_work_id, base_url)
                prev_wid, next_wid = neighbor_lookup.get((sm.series_work_id, sm.work_id), (None, None))
                _emit_series_membership_rdf(
                    g,
                    w_uri,
                    s_uri,
                    work_id=sm.work_id,
                    sequence=sm.sequence,
                    sequence_order=sm.sequence_order,
                    prev_work_id=prev_wid,
                    next_work_id=next_wid,
                )

            # WorkExpansionLink (expansion_work -> base_work)
            exp_links = (
                db.session.execute(
                    select(WorkExpansionLink).where(
                        (WorkExpansionLink.expansion_work_id.in_(seen_works)) | (WorkExpansionLink.base_work_id.in_(seen_works))
                    )
                )
                .scalars()
                .all()
            )
            for el in exp_links:
                exp_uri = _frbr_uri("work", el.expansion_work_id, base_url)
                base_uri = _frbr_uri("work", el.base_work_id, base_url)
                g.add((exp_uri, SCHEMA.isPartOf, base_uri))
                g.add((base_uri, SCHEMA.hasPart, exp_uri))

            # Confirmed cross-media WorkRelation (derived_work -> source_work)
            work_relations = (
                db.session.execute(
                    select(WorkRelation).where(
                        (WorkRelation.source_work_id.in_(seen_works)) | (WorkRelation.target_work_id.in_(seen_works))
                    )
                )
                .scalars()
                .all()
            )
            for wr in work_relations:
                src_uri = _frbr_uri("work", wr.source_work_id, base_url)
                tgt_uri = _frbr_uri("work", wr.target_work_id, base_url)
                g.add((src_uri, FRBROO.R2_is_derivative_of, tgt_uri))
                g.add((src_uri, SCHEMA.isBasedOn, tgt_uri))

            # ContainerAggregation (container_work -> aggregated_work / aggregated_item)
            aggs = (
                db.session.execute(select(ContainerAggregation).where(ContainerAggregation.container_work_id.in_(seen_works)))
                .scalars()
                .all()
            )
            clean_base = base_url.rstrip("/")
            for agg in aggs:
                c_uri = _frbr_uri("work", agg.container_work_id, base_url)
                agg_uri = URIRef(f"{clean_base}/container-aggregations/{agg.id}")
                g.add((agg_uri, RDF.type, IQOQO.ContainerAggregation))
                g.add((agg_uri, RDF.type, FRBROO.F16_Container_Work))
                g.add((agg_uri, IQOQO.containerWork, c_uri))
                g.add((c_uri, RDF.type, IQOQO.Work))
                if agg.component_name:
                    g.add((agg_uri, IQOQO.componentName, Literal(str(agg.component_name))))
                if agg.quantity is not None:
                    g.add((agg_uri, IQOQO.quantity, Literal(int(agg.quantity), datatype=XSD.integer)))
                if agg.aggregated_type == "work" and agg.aggregated_work_id:
                    t_uri = _frbr_uri("work", agg.aggregated_work_id, base_url)
                    g.add((c_uri, SCHEMA.hasPart, t_uri))
                    g.add((t_uri, SCHEMA.isPartOf, c_uri))
                    g.add((agg_uri, IQOQO.aggregatedWork, t_uri))
                    g.add((t_uri, RDF.type, IQOQO.Work))
                elif agg.aggregated_type == "item" and agg.aggregated_item_id:
                    t_uri = _frbr_uri("item", agg.aggregated_item_id, base_url)
                    g.add((c_uri, SCHEMA.hasPart, t_uri))
                    g.add((t_uri, SCHEMA.isPartOf, c_uri))
                    g.add((agg_uri, IQOQO.aggregatedItem, t_uri))
                    g.add((t_uri, RDF.type, IQOQO.Item))

        # Accepted SemanticLinks for Work, Expression, Manifestation, and Contributor
        sem_clauses = []
        if seen_works:
            sem_clauses.append((SemanticLink.entity_type == "work") & (SemanticLink.entity_id.in_(seen_works)))
        if seen_expressions:
            sem_clauses.append((SemanticLink.entity_type == "expression") & (SemanticLink.entity_id.in_(seen_expressions)))
        if seen_manifestations:
            sem_clauses.append((SemanticLink.entity_type == "manifestation") & (SemanticLink.entity_id.in_(seen_manifestations)))
        if seen_contributors:
            sem_clauses.append((SemanticLink.entity_type == "contributor") & (SemanticLink.entity_id.in_(seen_contributors)))
        if sem_clauses:
            sem_links = db.session.execute(select(SemanticLink).where(SemanticLink.status == "accepted", or_(*sem_clauses))).scalars().all()
            for sl in sem_links:
                if sl.entity_type == "contributor":
                    subj_uri = _related_uri("contributors", sl.entity_id, base_url)
                else:
                    subj_uri = _frbr_uri(sl.entity_type, sl.entity_id, base_url)
                _emit_semantic_link_triple(g, subj_uri, sl)
    except (SQLAlchemyError, AttributeError, KeyError):
        pass


_AUDIO_CONTENT_TYPES = {"music", "audio", "sound"}
_AUDIO_RELEASE_FORMATS = {
    "vinyl",
    "cd",
    "sacd",
    "cassette",
    "audio_cd",
    "lp",
    "7_inch",
    "12_inch",
    "minidisc",
    "reel_to_reel",
    "tape",
    "8_track",
    "bluray_audio",
    "cd_dvd_combo",
    "unknown_audio",
}


def _emit_audio_rdf_triples(
    g: Graph,
    m_uri: URIRef,
    m_elem: Any,
    meta: dict[str, Any] | None,
    content_type: str | None = None,
) -> None:
    """Emit Schema.org MusicAlbum/MusicRelease and pressing triples for audio manifestations."""
    from app.core.taxonomy import FORMAT_TO_CATEGORY

    meta_dict = meta if isinstance(meta, dict) else {}
    raw_format = (
        meta_dict.get("music_release_format")
        or meta_dict.get("format")
        or (getattr(m_elem, "format", None) if m_elem is not None and not isinstance(m_elem, dict) else None)
        or (getattr(m_elem, "format_type", None) if m_elem is not None and not isinstance(m_elem, dict) else None)
        or (m_elem.get("format") if isinstance(m_elem, dict) else None)
    )
    norm_ct = (content_type or "").strip().lower()
    norm_fmt = str(raw_format or "").strip().lower()

    # Never emit audio pressing triples if the resolved carrier format belongs to a non-music category (e.g. movie DVD)
    mapped_cat = FORMAT_TO_CATEGORY.get(norm_fmt)
    if mapped_cat is not None and mapped_cat != "music":
        return

    has_audio_hint = any(meta_dict.get(k) for k in ("catalog_number", "catno", "record_label", "matrix_runout", "music_release_format"))
    if norm_ct not in _AUDIO_CONTENT_TYPES and norm_fmt not in _AUDIO_RELEASE_FORMATS and not has_audio_hint:
        return

    g.add((m_uri, RDF.type, SCHEMA.MusicAlbum))
    g.add((m_uri, RDF.type, SCHEMA.MusicRelease))

    if raw_format:
        g.add((m_uri, SCHEMA.musicReleaseFormat, Literal(str(raw_format))))

    record_label = (
        meta_dict.get("record_label")
        or meta_dict.get("label")
        or meta_dict.get("publisher")
        or (getattr(m_elem, "publisher", None) if m_elem is not None and not isinstance(m_elem, dict) else None)
        or (m_elem.get("publisher") if isinstance(m_elem, dict) else None)
    )
    if record_label:
        g.add((m_uri, SCHEMA.recordLabel, Literal(str(record_label))))

    catno = meta_dict.get("catalog_number") or meta_dict.get("catno")
    if catno:
        g.add((m_uri, SCHEMA.catalogNumber, Literal(str(catno))))

    gtin = (
        meta_dict.get("ean")
        or meta_dict.get("upc")
        or meta_dict.get("gtin13")
        or (getattr(m_elem, "isbn13", None) if m_elem is not None and not isinstance(m_elem, dict) else None)
        or (m_elem.get("ean") or m_elem.get("upc") if isinstance(m_elem, dict) else None)
    )
    if gtin:
        g.add((m_uri, SCHEMA.gtin13, Literal(str(gtin))))

    pub_date = (
        meta_dict.get("release_year")
        or meta_dict.get("publication_year")
        or meta_dict.get("publication_date")
        or meta_dict.get("year")
        or (getattr(m_elem, "publication_date", None) if m_elem is not None and not isinstance(m_elem, dict) else None)
    )
    if pub_date:
        g.add((m_uri, SCHEMA.datePublished, Literal(str(pub_date))))

    country = meta_dict.get("country") or meta_dict.get("country_of_origin")
    if country:
        g.add((m_uri, SCHEMA.countryOfOrigin, Literal(str(country))))

    matrix_runout = meta_dict.get("matrix_runout")
    if matrix_runout:
        g.add((m_uri, IQOQO.matrixRunout, Literal(str(matrix_runout))))

    raw_lod = meta_dict.get("lod_links")
    lod_links: dict[str, Any] = raw_lod if isinstance(raw_lod, dict) else {}
    for uri_key in ("discogs_uri", "musicbrainz_uri"):
        raw_uri = lod_links.get(uri_key) or meta_dict.get(uri_key)
        if raw_uri:
            safe_uri = _safe_iri(str(raw_uri))
            if safe_uri:
                g.add((m_uri, OWL.sameAs, URIRef(safe_uri)))


def _emit_lego_rdf_triples(g: Graph, m_uri: URIRef, meta: dict[str, Any] | None) -> None:
    """Emit LEGO set number, piece count, and minifigure count triples."""
    if not meta:
        return
    set_num = meta.get("set_number") or meta.get("set_num")
    if set_num:
        g.add((m_uri, IQOQO.setNumber, Literal(str(set_num), datatype=XSD.string)))

    piece_cnt = meta.get("piece_count") if meta.get("piece_count") is not None else meta.get("num_parts")
    if piece_cnt is not None:
        try:
            g.add((m_uri, IQOQO.pieceCount, Literal(int(piece_cnt), datatype=XSD.integer)))
        except (ValueError, TypeError):
            pass

    minifig_cnt = meta.get("minifig_count") if meta.get("minifig_count") is not None else meta.get("num_minifigs")
    if minifig_cnt is not None:
        try:
            g.add((m_uri, IQOQO.minifigCount, Literal(int(minifig_cnt), datatype=XSD.integer)))
        except (ValueError, TypeError):
            pass


def _emit_cartographic_rdf_triples(g: Graph, m_uri: URIRef, meta: dict[str, Any] | None, base_url: str) -> None:
    """Emit cartographic scale, projection, and map attachment triples without double-slash URLs."""
    if not meta:
        return
    scale = meta.get("map_scale") or meta.get("scale")
    proj = meta.get("map_projection") or meta.get("projection")
    if scale:
        g.add((m_uri, IQOQO.mapScale, Literal(str(scale), datatype=XSD.string)))
    if proj:
        g.add((m_uri, IQOQO.mapProjection, Literal(str(proj), datatype=XSD.string)))

    raw_attachments = meta.get("map_attachments")
    if isinstance(raw_attachments, list):
        clean_base = base_url.rstrip("/")
        for idx, att in enumerate(raw_attachments):
            if not isinstance(att, dict):
                continue
            att_title = att.get("title") or f"Map Attachment #{idx + 1}"
            att_type = att.get("type") or "fold_out_insert"
            att_img = att.get("image_url")

            from urllib.parse import quote

            att_id = str(att.get("id") or idx)
            att_node = URIRef(f"{str(m_uri)}#map-{quote(att_id, safe='')}")
            g.add((m_uri, IQOQO.hasMapAttachment, att_node))
            g.add((att_node, RDF.type, IQOQO.MapAttachment))
            g.add((att_node, IQOQO.mapTitle, Literal(str(att_title), datatype=XSD.string)))
            g.add((att_node, IQOQO.mapType, Literal(str(att_type), datatype=XSD.string)))
            if att_img:
                safe_img = _safe_iri(str(att_img))
                if safe_img:
                    clean_img = safe_img.lstrip("/")
                    img_val = safe_img if safe_img.startswith(("http://", "https://")) else f"{clean_base}/{clean_img}"
                    g.add((att_node, IQOQO.mapImageUrl, Literal(str(img_val), datatype=XSD.string)))


def _emit_serial_rdf_triples(
    g: Graph,
    w_uri: URIRef | None,
    m_uri: URIRef | None,
    work_obj: Any = None,
    manif_obj: Any = None,
    meta_dict: dict[str, Any] | None = None,
) -> None:
    """Emit FRBRoo F18_Serial_Work and Schema.org Periodical/PublicationIssue triples."""
    m_meta = meta_dict if isinstance(meta_dict, dict) else {}
    w_meta = getattr(work_obj, "meta", None) if work_obj is not None else None
    w_meta = w_meta if isinstance(w_meta, dict) else {}

    issn = getattr(work_obj, "issn", None) or w_meta.get("issn") or m_meta.get("issn")
    eissn = getattr(work_obj, "eissn", None) or w_meta.get("eissn") or m_meta.get("eissn")
    work_kind = getattr(work_obj, "work_kind", None) or w_meta.get("work_kind") or m_meta.get("work_kind")

    is_serial = work_kind == "serial" or bool(issn) or bool(eissn)
    if is_serial and w_uri is not None:
        g.add((w_uri, RDF.type, FRBROO.F18_Serial_Work))
        g.add((w_uri, RDF.type, IQOQO.SerialWork))
        g.add((w_uri, RDF.type, SCHEMA.Periodical))
        if work_kind:
            g.add((w_uri, IQOQO.workKind, Literal(str(work_kind))))
        if issn:
            g.add((w_uri, SCHEMA.issn, Literal(str(issn))))
            g.add((w_uri, IQOQO.issn, Literal(str(issn))))
        if eissn:
            g.add((w_uri, IQOQO.eissn, Literal(str(eissn))))

    if m_uri is None:
        return

    issue_number = getattr(manif_obj, "issue_number", None) if manif_obj is not None else None
    issue_number = issue_number or m_meta.get("issue_number")
    cum_issue = getattr(manif_obj, "cumulative_issue_number", None) if manif_obj is not None else None
    if cum_issue is None:
        cum_issue = m_meta.get("cumulative_issue_number")
    volume = getattr(manif_obj, "volume", None) if manif_obj is not None else None
    volume = volume or m_meta.get("volume")
    pub_year = getattr(manif_obj, "publication_year", None) if manif_obj is not None else None
    if pub_year is None:
        pub_year = m_meta.get("publication_year")
    pub_month = getattr(manif_obj, "publication_month", None) if manif_obj is not None else None
    if pub_month is None:
        pub_month = m_meta.get("publication_month")
    ean_addon = getattr(manif_obj, "ean_addon", None) if manif_obj is not None else None
    ean_addon = ean_addon or m_meta.get("ean_addon")
    full_barcode = getattr(manif_obj, "full_barcode", None) if manif_obj is not None else None
    full_barcode = full_barcode or m_meta.get("full_barcode")
    ean = getattr(manif_obj, "ean", None) if manif_obj is not None else None
    ean = ean or m_meta.get("ean")
    m_format = getattr(manif_obj, "format", None) if manif_obj is not None else None
    m_format = m_format or m_meta.get("format")

    if ean:
        g.add((m_uri, SCHEMA.gtin13, Literal(str(ean))))

    is_issue = (
        is_serial
        or any(val is not None and val != "" for val in (issue_number, cum_issue, volume, ean_addon, full_barcode))
        or m_format == "magazine"
    )
    if not is_issue:
        return

    g.add((m_uri, RDF.type, SCHEMA.PublicationIssue))
    g.add((m_uri, RDF.type, IQOQO.PublicationIssue))
    if issue_number:
        g.add((m_uri, SCHEMA.issueNumber, Literal(str(issue_number))))
        g.add((m_uri, IQOQO.issueNumber, Literal(str(issue_number))))
    if cum_issue is not None:
        cum_issue_int = _safe_optional_int(cum_issue)
        if cum_issue_int is not None:
            g.add((m_uri, IQOQO.cumulativeIssueNumber, Literal(cum_issue_int, datatype=XSD.integer)))
    if volume:
        g.add((m_uri, SCHEMA.volumeNumber, Literal(str(volume))))
        g.add((m_uri, IQOQO.volume, Literal(str(volume))))
    pub_year_int = _safe_optional_int(pub_year)
    pub_month_int = _safe_optional_int(pub_month)
    if pub_year_int is not None:
        g.add((m_uri, IQOQO.publicationYear, Literal(pub_year_int, datatype=XSD.integer)))
        if (m_uri, SCHEMA.datePublished, None) not in g:
            date_str = f"{pub_year_int:04d}-{pub_month_int:02d}" if pub_month_int is not None else f"{pub_year_int:04d}"
            g.add((m_uri, SCHEMA.datePublished, Literal(date_str)))
    if pub_month_int is not None:
        g.add((m_uri, IQOQO.publicationMonth, Literal(pub_month_int, datatype=XSD.integer)))
    if ean_addon:
        g.add((m_uri, IQOQO.eanAddon, Literal(str(ean_addon))))
    if full_barcode:
        g.add((m_uri, IQOQO.fullBarcode, Literal(str(full_barcode))))


def _safe_optional_int(value: Any) -> int | None:
    """Parse an integer metadata field safely, returning None on malformed legacy strings."""
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _load_work_contributor_names(items: list[Any]) -> dict[int, set[str]]:
    """Pre-load normalized contributor names per Work to avoid emitting redundant BNode creators."""
    work_ids: set[int] = set()
    for it in items:
        if isinstance(it, dict):
            wid = it.get("work_id")
            if isinstance(wid, int):
                work_ids.add(wid)
        elif hasattr(it, "manifestation_id") and hasattr(it, "manifestation"):
            m = it.manifestation
            if m and getattr(m, "expression", None) and m.expression.work_id:
                work_ids.add(int(m.expression.work_id))
        elif hasattr(it, "expression_id") and getattr(it, "expression", None) and it.expression.work_id:
            work_ids.add(int(it.expression.work_id))
        elif hasattr(it, "work_id") and getattr(it, "work_id", None):
            work_ids.add(int(it.work_id))
        elif (hasattr(it, "expressions") or isinstance(it, Work)) and getattr(it, "id", None):
            work_ids.add(int(it.id))

    if not work_ids:
        return {}
    try:
        rows = (
            db.session.execute(
                select(WorkContribution).options(joinedload(WorkContribution.contributor)).where(WorkContribution.work_id.in_(work_ids))
            )
            .scalars()
            .all()
        )
    except (SQLAlchemyError, RuntimeError):
        return {}

    names_by_work: dict[int, set[str]] = {}
    for wc in rows:
        if wc.contributor and wc.contributor.name:
            names_by_work.setdefault(int(wc.work_id), set()).add(wc.contributor.name.strip().lower())
    return names_by_work


def _emit_bnode_authors(g: Graph, w_uri: URIRef, authors: list[Any], covered_names: set[str]) -> None:
    """Emit fallback BNode creator/author resources only for authors lacking Contributor rows."""
    for author in authors:
        author_name = author.get("name") if isinstance(author, dict) else author
        if not author_name:
            continue
        clean_name = str(author_name).strip()
        if not clean_name or clean_name.lower() in covered_names:
            continue
        author_node = BNode()
        g.add((author_node, RDF.type, SCHEMA.Person))
        g.add((author_node, SCHEMA.name, Literal(clean_name)))
        g.add((w_uri, FRBRER.creator, author_node))
        g.add((w_uri, SCHEMA.author, author_node))


def build_collection_rdf_graph(
    items: list[Any],
    base_url: str,
    collection_uri: str | URIRef | None = None,
    enrichment_profile: str = "public",
) -> Graph:
    """
    Build an in-memory RDF Graph for a list of collection items/manifestations
    supporting FRBRer, SIOC (for tags), and Schema.org profiles.

    Args:
        items: List of items to serialize.
        base_url: Base URL for generating URIs.
        collection_uri: Optional collection URI for hasPart/isPartOf relationships.
        enrichment_profile: "public" for public-safe enrichment (excludes private data),
                           "full" for authenticated export (includes all data).
    """
    g = Graph()
    g.bind("frbr", FRBR)
    g.bind("frbrer", FRBRER)
    g.bind("frbroo", FRBROO)
    g.bind("sioc", SIOC)
    g.bind("schema", SCHEMA)
    g.bind("prov", PROV)
    g.bind("iqoqo", IQOQO)
    g.bind("owl", OWL)
    g.bind("xsd", XSD)
    covered_contributors_by_work = _load_work_contributor_names(items)

    for item in items:
        m_uri: URIRef | None = None
        e_uri: URIRef | None = None
        w_uri: URIRef | None = None
        expression_meta: dict[str, Any] = {}
        # Resolve whether dict or db object
        if isinstance(item, dict):
            item_id = item.get("id")
            manifestation_id = item.get("manifestation_id")
            expression_id = item.get("expression_id")
            work_id = item.get("work_id")
            title = item.get("title", "Untitled")
            isbn = item.get("isbn")
            authors = item.get("authors", [])
            tags = item.get("tags", [])
            status = item.get("status")
            collection_status = item.get("collection_status")
            condition = item.get("condition")
            local_barcode = item.get("local_barcode")
            physical_location = item.get("physical_location") if enrichment_profile == "full" else None
            content_type = item.get("content_type")
            expression_kind = item.get("expression_kind")
            expression_meta = item.get("expression_meta") or {}
            publisher = item.get("publisher")
            language = item.get("language")
            publication_date = item.get("publication_date") or item.get("date_published") or item.get("year")
            cover_url = item.get("cover_url") or item.get("image")
        else:
            item_id = getattr(item, "id", None)
            if hasattr(item, "manifestation_id"):
                # Database Item object (never fabricate synthetic Expression/Work IDs when parent links are absent)
                manifestation_id = item.manifestation_id
                expression_id = None
                work_id = None
                title = "Untitled"
                isbn = None
                authors = []
                tags = []
                status = getattr(item, "status", None)
                collection_status = getattr(item, "collection_status", None)
                condition = getattr(item, "condition", None)
                local_barcode = getattr(item, "local_barcode", None)
                physical_location = getattr(item, "physical_location", None) if enrichment_profile == "full" else None
                content_type = None
                expression_kind = None
                expression_meta = {}
                publisher = None
                language = None
                publication_date = None
                cover_url = None

                m = item.manifestation
                if m:
                    manifestation_id = m.id
                    expression_id = m.expression_id
                    title = getattr(m, "title", "Untitled") or "Untitled"
                    isbn = m.isbn13
                    publisher = getattr(m, "publisher", None)
                    publication_date = (
                        getattr(m, "publication_date", None)
                        or (m.meta.get("publication_date") if m.meta else None)
                        or (m.meta.get("year") if m.meta else None)
                    )
                    cover_url = getattr(m, "cover_url", None) or (m.meta.get("cover_url") if m.meta else None)
                    if m.expression:
                        expression_id = m.expression.id
                        work_id = m.expression.work_id
                        content_type = m.expression.content_type
                        expression_kind = m.expression.kind
                        expression_meta = m.expression.meta or {}
                        language = getattr(m.expression, "language", None)
                        if m.expression.work:
                            work_id = m.expression.work.id
                            title = m.expression.work.title or title
                            if m.expression.work.meta:
                                authors = m.expression.work.meta.get("authors", []) or m.expression.work.meta.get("Authors", [])
                        if not authors and m.meta:
                            authors = m.meta.get("authors", []) or m.meta.get("Authors", [])
                        if m.expression.meta:
                            tags = m.expression.meta.get("tags", []) or m.expression.meta.get("Tags", [])
                    elif m.meta:
                        authors = m.meta.get("authors", []) or m.meta.get("Authors", [])
            elif hasattr(item, "work_id"):
                # Database Expression object
                expression_id = item.id
                work_id = item.work_id
                content_type = getattr(item, "content_type", None)
                expression_kind = getattr(item, "kind", None)
                expression_meta = getattr(item, "meta", None) or {}
                w_title = getattr(item.work, "title", "Untitled") if getattr(item, "work", None) else "Untitled"
                authors = []
                if getattr(item, "work", None) and item.work.meta:
                    authors = item.work.meta.get("authors", []) or item.work.meta.get("Authors", [])

                w_uri = _frbr_uri("work", work_id, base_url) if work_id is not None else None
                e_uri = _frbr_uri("expression", expression_id, base_url)
                if w_uri is not None:
                    g.add((w_uri, RDF.type, FRBR.Work))
                    g.add((w_uri, RDF.type, IQOQO.Work))
                    g.add((w_uri, RDF.type, SCHEMA.CreativeWork))
                    g.add((w_uri, SCHEMA.name, Literal(w_title)))
                    _emit_bnode_authors(g, w_uri, authors, covered_contributors_by_work.get(int(work_id), set()))
                    g.add((e_uri, FRBRER.expressionOf, w_uri))
                g.add((e_uri, RDF.type, FRBR.Expression))
                g.add((e_uri, RDF.type, IQOQO.Expression))
                expr_tags = expression_meta.get("tags") or expression_meta.get("Tags") or []
                is_live_expr = content_type == "concert" or expression_kind == EXPRESSION_KIND_LIVE_PERFORMANCE
                _emit_expression_rdf_triples(
                    g,
                    e_uri,
                    language=getattr(item, "language", None),
                    tags=expr_tags,
                    is_concert=is_live_expr,
                    start_date=(
                        expression_meta.get("start_date") or expression_meta.get("performance_date") or expression_meta.get("event_date")
                    ),
                    location=expression_meta.get("location") or expression_meta.get("venue"),
                )

                specific_type = SCHEMA_TYPE_MAP.get(content_type) if content_type else None
                for m_elem in getattr(item, "manifestations", []):
                    m_uri = _frbr_uri("manifestation", m_elem.id, base_url)
                    g.add((m_uri, RDF.type, FRBR.Manifestation))
                    g.add((m_uri, RDF.type, IQOQO.Manifestation))
                    g.add((m_uri, RDF.type, SCHEMA.CreativeWork))
                    if specific_type and specific_type != SCHEMA.MusicEvent:
                        g.add((m_uri, RDF.type, specific_type))
                    g.add((m_uri, FRBRER.embodimentOf, e_uri))
                    g.add((m_uri, SCHEMA.name, Literal(m_elem.title or w_title)))
                    if m_elem.isbn13:
                        g.add((m_uri, SCHEMA.isbn, Literal(m_elem.isbn13)))
                    _emit_serial_rdf_triples(
                        g, w_uri, m_uri, work_obj=getattr(item, "work", None), manif_obj=m_elem, meta_dict=getattr(m_elem, "meta", None)
                    )
                    _emit_lego_rdf_triples(g, m_uri, getattr(m_elem, "meta", None))
                    _emit_cartographic_rdf_triples(g, m_uri, getattr(m_elem, "meta", None), base_url)
                    _emit_audio_rdf_triples(g, m_uri, m_elem, getattr(m_elem, "meta", None), content_type=content_type)
                    if m_elem.cover_url:
                        encoded_cover = _safe_iri(str(m_elem.cover_url))
                        if encoded_cover is not None:
                            clean_base = base_url.rstrip("/")
                            clean_cover = encoded_cover.lstrip("/")
                            img_iri = encoded_cover if encoded_cover.startswith(("http://", "https://")) else f"{clean_base}/{clean_cover}"
                            g.add((m_uri, SCHEMA.image, URIRef(img_iri)))
                        else:
                            _logger_frbr.warning("Skipping malformed cover URL for manifestation %s", m_elem.id)
                continue
            elif hasattr(item, "expressions") or isinstance(item, Work):
                # Database Work object
                work_id = item.id
                title = getattr(item, "title", "Untitled") or "Untitled"
                authors = []
                if getattr(item, "meta", None):
                    authors = item.meta.get("authors", []) or item.meta.get("Authors", [])

                w_uri = _frbr_uri("work", work_id, base_url)
                g.add((w_uri, RDF.type, FRBR.Work))
                g.add((w_uri, RDF.type, IQOQO.Work))
                g.add((w_uri, RDF.type, SCHEMA.CreativeWork))
                g.add((w_uri, SCHEMA.name, Literal(title)))
                _emit_serial_rdf_triples(g, w_uri, None, work_obj=item)
                _emit_bnode_authors(g, w_uri, authors, covered_contributors_by_work.get(int(work_id), set()))

                for expr_elem in getattr(item, "expressions", []):
                    e_uri = _frbr_uri("expression", expr_elem.id, base_url)
                    g.add((e_uri, RDF.type, FRBR.Expression))
                    g.add((e_uri, RDF.type, IQOQO.Expression))
                    g.add((e_uri, FRBRER.expressionOf, w_uri))
                    expr_ct = getattr(expr_elem, "content_type", None)
                    expr_kind = getattr(expr_elem, "kind", None)
                    expr_meta = getattr(expr_elem, "meta", None) or {}
                    expr_tags = expr_meta.get("tags") or expr_meta.get("Tags") or []
                    is_live_expr = expr_ct == "concert" or expr_kind == EXPRESSION_KIND_LIVE_PERFORMANCE
                    _emit_expression_rdf_triples(
                        g,
                        e_uri,
                        language=getattr(expr_elem, "language", None),
                        tags=expr_tags,
                        is_concert=is_live_expr,
                        start_date=(expr_meta.get("start_date") or expr_meta.get("performance_date") or expr_meta.get("event_date")),
                        location=expr_meta.get("location") or expr_meta.get("venue"),
                    )
                    specific_type = SCHEMA_TYPE_MAP.get(expr_ct) if expr_ct else None
                    for m_elem in getattr(expr_elem, "manifestations", []):
                        m_uri = _frbr_uri("manifestation", m_elem.id, base_url)
                        g.add((m_uri, RDF.type, FRBR.Manifestation))
                        g.add((m_uri, RDF.type, IQOQO.Manifestation))
                        g.add((m_uri, RDF.type, SCHEMA.CreativeWork))
                        if specific_type and specific_type != SCHEMA.MusicEvent:
                            g.add((m_uri, RDF.type, specific_type))
                        g.add((m_uri, FRBRER.embodimentOf, e_uri))
                        g.add((m_uri, SCHEMA.name, Literal(m_elem.title or title)))
                        if m_elem.isbn13:
                            g.add((m_uri, SCHEMA.isbn, Literal(m_elem.isbn13)))
                        _emit_serial_rdf_triples(g, w_uri, m_uri, work_obj=item, manif_obj=m_elem, meta_dict=getattr(m_elem, "meta", None))
                        _emit_lego_rdf_triples(g, m_uri, getattr(m_elem, "meta", None))
                        _emit_cartographic_rdf_triples(g, m_uri, getattr(m_elem, "meta", None), base_url)
                        _emit_audio_rdf_triples(
                            g,
                            m_uri,
                            m_elem,
                            getattr(m_elem, "meta", None),
                            content_type=expr_ct,
                        )
                        if m_elem.cover_url:
                            encoded_cover = _safe_iri(str(m_elem.cover_url))
                            if encoded_cover is not None:
                                clean_base = base_url.rstrip("/")
                                clean_cover = encoded_cover.lstrip("/")
                                img_iri = (
                                    encoded_cover if encoded_cover.startswith(("http://", "https://")) else f"{clean_base}/{clean_cover}"
                                )
                                g.add((m_uri, SCHEMA.image, URIRef(img_iri)))
                            else:
                                _logger_frbr.warning("Skipping malformed cover URL for manifestation %s", m_elem.id)
                continue
            else:
                # Database Manifestation object (never fabricate synthetic Expression/Work IDs when parent links are absent)
                manifestation_id = item_id
                expression_id = getattr(item, "expression_id", None)
                work_id = None
                title = getattr(item, "title", "Untitled") or "Untitled"
                isbn = getattr(item, "isbn13", None)
                authors = []
                tags = []
                status = getattr(item, "status", None)
                collection_status = getattr(item, "collection_status", None)
                condition = getattr(item, "condition", None)
                local_barcode = getattr(item, "local_barcode", None)
                physical_location = getattr(item, "physical_location", None) if enrichment_profile == "full" else None
                content_type = None
                expression_kind = None
                expression_meta = {}
                publisher = getattr(item, "publisher", None)
                language = None
                publication_date = (
                    getattr(item, "publication_date", None)
                    or (item.meta.get("publication_date") if getattr(item, "meta", None) else None)
                    or (item.meta.get("year") if getattr(item, "meta", None) else None)
                )
                cover_url = getattr(item, "cover_url", None) or (item.meta.get("cover_url") if getattr(item, "meta", None) else None)

                if hasattr(item, "expression") and item.expression:
                    expr = item.expression
                    expression_id = expr.id
                    work_id = expr.work_id
                    content_type = expr.content_type
                    expression_kind = expr.kind
                    expression_meta = expr.meta or {}
                    language = getattr(expr, "language", None)
                    if expr.work:
                        work_id = expr.work.id
                        title = expr.work.title or title
                        if expr.work.meta:
                            authors = expr.work.meta.get("authors", []) or expr.work.meta.get("Authors", [])
                    if not authors and getattr(item, "meta", None):
                        authors = item.meta.get("authors", []) or item.meta.get("Authors", [])
                    if expr.meta:
                        tags = expr.meta.get("tags", []) or expr.meta.get("Tags", [])
                elif getattr(item, "meta", None):
                    authors = item.meta.get("authors", []) or item.meta.get("Authors", [])

        m_uri = _frbr_uri("manifestation", manifestation_id, base_url) if manifestation_id is not None else None
        e_uri = _frbr_uri("expression", expression_id, base_url) if expression_id is not None else None
        w_uri = _frbr_uri("work", work_id, base_url) if work_id is not None else None

        # FRBR + iqoqo Core Declarations (emitted strictly for resolved non-None entities)
        if m_uri is not None:
            g.add((m_uri, RDF.type, FRBR.Manifestation))
            g.add((m_uri, RDF.type, IQOQO.Manifestation))
            g.add((m_uri, RDF.type, SCHEMA.CreativeWork))
            g.add((m_uri, SCHEMA.name, Literal(title)))
        if e_uri is not None:
            g.add((e_uri, RDF.type, FRBR.Expression))
            g.add((e_uri, RDF.type, IQOQO.Expression))
        if w_uri is not None:
            g.add((w_uri, RDF.type, FRBR.Work))
            g.add((w_uri, RDF.type, IQOQO.Work))
            g.add((w_uri, RDF.type, SCHEMA.CreativeWork))
            g.add((w_uri, SCHEMA.name, Literal(title)))

        # Manifestation embodies Expression, Expression is expression of Work
        if m_uri is not None and e_uri is not None:
            g.add((m_uri, FRBRER.embodimentOf, e_uri))
        if e_uri is not None and w_uri is not None:
            g.add((e_uri, FRBRER.expressionOf, w_uri))

        # Add specific Schema.org type based on content_type (excluding MusicEvent which belongs strictly to Expression)
        specific_type = SCHEMA_TYPE_MAP.get(content_type) if content_type else None
        if m_uri is not None and specific_type and specific_type != SCHEMA.MusicEvent:
            g.add((m_uri, RDF.type, specific_type))

        if m_uri is not None:
            if isbn:
                g.add((m_uri, SCHEMA.isbn, Literal(isbn)))

            if publisher:
                g.add((m_uri, SCHEMA.publisher, Literal(publisher)))

            if publication_date:
                g.add((m_uri, SCHEMA.datePublished, Literal(str(publication_date))))

            if cover_url:
                encoded_cover = _safe_iri(str(cover_url))
                if encoded_cover is not None:
                    clean_base = base_url.rstrip("/")
                    clean_cover = encoded_cover.lstrip("/")
                    img_iri = encoded_cover if encoded_cover.startswith(("http://", "https://")) else f"{clean_base}/{clean_cover}"
                    g.add((m_uri, SCHEMA.image, URIRef(img_iri)))
                else:
                    _logger_frbr.warning("Skipping malformed cover URL for manifestation %s", manifestation_id)

        # LEGO, Cartographic & Audio Manifestation attributes (F3)
        m_meta_dict: dict[str, Any] = {}
        m_inst_for_audio: Any = None
        if isinstance(item, dict):
            m_meta_dict = dict(item.get("manifestation_meta") or item.get("meta") or {})
            m_inst_for_audio = item
            for k in (
                "set_number",
                "piece_count",
                "minifig_count",
                "map_scale",
                "scale",
                "map_projection",
                "projection",
                "map_attachments",
                "format",
                "music_release_format",
                "record_label",
                "label",
                "publisher",
                "catalog_number",
                "catno",
                "ean",
                "upc",
                "gtin13",
                "publication_year",
                "release_year",
                "publication_date",
                "year",
                "country",
                "country_of_origin",
                "matrix_runout",
                "lod_links",
                "discogs_uri",
                "musicbrainz_uri",
            ):
                if k in item and k not in m_meta_dict:
                    m_meta_dict[k] = item[k]
        else:
            m_inst = item if hasattr(item, "expression_id") else getattr(item, "manifestation", None)
            m_inst_for_audio = m_inst
            m_meta_dict = (m_inst.meta or {}) if m_inst and hasattr(m_inst, "meta") and m_inst.meta else {}

        work_inst_for_serial = None
        if not isinstance(item, dict):
            m_ref = item if hasattr(item, "expression_id") else getattr(item, "manifestation", None)
            expr_ref = getattr(m_ref, "expression", None) if m_ref is not None else None
            work_inst_for_serial = getattr(expr_ref, "work", None) if expr_ref is not None else None
        else:
            m_meta_dict_for_serial = dict(m_meta_dict)
            for serial_k in (
                "issn",
                "eissn",
                "work_kind",
                "issue_number",
                "cumulative_issue_number",
                "volume",
                "publication_year",
                "publication_month",
                "ean_addon",
                "full_barcode",
            ):
                if serial_k in item and serial_k not in m_meta_dict_for_serial:
                    m_meta_dict_for_serial[serial_k] = item[serial_k]
            m_meta_dict = m_meta_dict_for_serial

        if m_uri is not None:
            _emit_serial_rdf_triples(
                g,
                w_uri,
                m_uri,
                work_obj=work_inst_for_serial,
                manif_obj=m_inst_for_audio,
                meta_dict=m_meta_dict,
            )
            _emit_lego_rdf_triples(g, m_uri, m_meta_dict)
            _emit_cartographic_rdf_triples(g, m_uri, m_meta_dict, base_url)
            _emit_audio_rdf_triples(g, m_uri, m_inst_for_audio, m_meta_dict, content_type=content_type)

            # Format-specific Schema.org assertions
            m_format = item.get("format") if isinstance(item, dict) and "format" in item else m_meta_dict.get("format")
            if m_format == "cartographic_map":
                g.add((m_uri, RDF.type, SCHEMA.Map))
        elif w_uri is not None:
            _emit_serial_rdf_triples(
                g,
                w_uri,
                None,
                work_obj=work_inst_for_serial,
                manif_obj=None,
                meta_dict=m_meta_dict,
            )

        if w_uri is not None:
            covered_names = covered_contributors_by_work.get(int(work_id), set()) if isinstance(work_id, int) else set()
            _emit_bnode_authors(g, w_uri, authors, covered_names)

        # Handle specific item tracking if item instances exist
        if item_id:
            i_uri = _frbr_uri("item", item_id, base_url)
            g.add((i_uri, RDF.type, FRBR.Item))
            g.add((i_uri, RDF.type, IQOQO.Item))
            if m_uri is not None:
                g.add((i_uri, FRBRER.exemplarOf, m_uri))
            if status:
                g.add((i_uri, IQOQO.status, Literal(status)))
            if collection_status:
                g.add((i_uri, IQOQO.collection_status, Literal(collection_status)))
            if condition:
                g.add((i_uri, IQOQO.condition, Literal(condition)))
            if local_barcode:
                g.add((i_uri, IQOQO.local_barcode, Literal(local_barcode)))
            if physical_location:
                g.add((i_uri, IQOQO.physicalLocation, Literal(physical_location)))
                g.add((i_uri, SCHEMA.location, Literal(physical_location)))

            # LEGO Item attributes (F5)
            i_meta_dict: dict[str, Any] = {}
            if isinstance(item, dict):
                i_meta_dict = item.get("item_meta") or item.get("meta") or {}
                build_status = item.get("build_status") or i_meta_dict.get("build_status")
                missing_pieces = item["missing_pieces_count"] if "missing_pieces_count" in item else i_meta_dict.get("missing_pieces_count")
                instructions_included = (
                    item["instructions_included"] if "instructions_included" in item else i_meta_dict.get("instructions_included")
                )
            else:
                i_meta_dict = (item.meta or {}) if hasattr(item, "meta") and item.meta else {}
                build_status = i_meta_dict.get("build_status")
                missing_pieces = i_meta_dict.get("missing_pieces_count")
                instructions_included = i_meta_dict.get("instructions_included")

            if build_status:
                g.add((i_uri, IQOQO.buildStatus, Literal(str(build_status), datatype=XSD.string)))
            if missing_pieces is not None:
                try:
                    g.add((i_uri, IQOQO.missingPiecesCount, Literal(int(missing_pieces), datatype=XSD.integer)))
                except (ValueError, TypeError):
                    pass
            if instructions_included is not None:
                g.add((i_uri, IQOQO.instructionsIncluded, Literal(bool(instructions_included), datatype=XSD.boolean)))

            # Cartographic Item attributes (F5)
            map_insert_present = (
                item["map_insert_present"]
                if isinstance(item, dict) and "map_insert_present" in item
                else i_meta_dict.get("map_insert_present")
            )
            if map_insert_present is not None:
                g.add((i_uri, IQOQO.mapInsertPresent, Literal(bool(map_insert_present), datatype=XSD.boolean)))

        # External LOD semantic links for Manifestation
        m_obj = item if hasattr(item, "expression_id") else getattr(item, "manifestation", None)
        if m_uri is not None and m_obj and hasattr(m_obj, "semantic_links"):
            for sl in getattr(m_obj, "semantic_links", []) or []:
                if getattr(sl, "status", None) == "accepted":
                    _emit_semantic_link_triple(g, m_uri, sl)

        # External LOD semantic links and series memberships for Work
        w_obj = None
        if hasattr(item, "expressions") or isinstance(item, Work):
            w_obj = item
        elif m_obj and getattr(m_obj, "expression", None) and getattr(m_obj.expression, "work", None):
            w_obj = m_obj.expression.work

        if w_uri is not None and w_obj and hasattr(w_obj, "semantic_links"):
            for sl in getattr(w_obj, "semantic_links", []) or []:
                if getattr(sl, "status", None) == "accepted":
                    _emit_semantic_link_triple(g, w_uri, sl)

        if w_uri is not None and w_obj and hasattr(w_obj, "series_memberships"):
            for sm in getattr(w_obj, "series_memberships", []) or []:
                s_uri = _frbr_uri("work", sm.series_work_id, base_url)
                _emit_series_membership_rdf(
                    g,
                    w_uri,
                    s_uri,
                    work_id=getattr(w_obj, "id", None),
                    sequence=getattr(sm, "sequence", None),
                    sequence_order=getattr(sm, "sequence_order", None),
                )

        # Specialized Expression-tier emission: inLanguage, sioc:topic, and Concerts (MusicEvent)
        is_concert = content_type == "concert" or expression_kind == EXPRESSION_KIND_LIVE_PERFORMANCE
        is_concert = bool(is_concert or (isinstance(item, dict) and item.get("is_concert")))
        if not is_concert and not isinstance(item, dict):
            expr = getattr(item, "expression", None) or (
                item.manifestation.expression if hasattr(item, "manifestation") and item.manifestation else None
            )
            if expr and getattr(expr, "kind", None) == EXPRESSION_KIND_LIVE_PERFORMANCE:
                is_concert = True
            if m_obj and getattr(m_obj, "format", None) == "concert":
                is_concert = True

        if e_uri is not None:
            if isinstance(item, dict):
                p_list = item.get("performers") or item.get("performer") or ()
                c_date = item.get("start_date") or item.get("performance_date")
                c_loc = item.get("location") or item.get("venue")
            else:
                e_meta_dict = expression_meta if isinstance(expression_meta, dict) else {}
                p_list = ()
                c_date = e_meta_dict.get("start_date") or e_meta_dict.get("performance_date") or e_meta_dict.get("event_date")
                c_loc = e_meta_dict.get("location") or e_meta_dict.get("venue")
            if isinstance(p_list, str):
                p_list = [p_list]
            _emit_expression_rdf_triples(
                g,
                e_uri,
                language=language,
                tags=tags,
                is_concert=is_concert,
                performers=p_list,
                start_date=c_date,
                location=c_loc,
            )

        # Specialized domain mapping for Board Games
        is_board_game = (content_type == "board_game") or (isinstance(item, dict) and item.get("content_type") == "board_game")
        if not is_board_game and not isinstance(item, dict):
            m_obj = item if hasattr(item, "expression_id") else getattr(item, "manifestation", None)
            if m_obj and getattr(m_obj, "format_type", None) == "game":
                is_board_game = True

        if is_board_game and m_uri is not None:
            g.add((m_uri, RDF.type, SCHEMA.Game))
            min_p = None
            max_p = None
            num_p = None
            if isinstance(item, dict):
                min_p = item.get("min_players")
                max_p = item.get("max_players")
                num_p = item.get("number_of_players")
            else:
                m_obj = item if hasattr(item, "expression_id") else getattr(item, "manifestation", None)
                meta_dict = (m_obj.meta or {}) if m_obj else {}
                min_p = meta_dict.get("min_players")
                max_p = meta_dict.get("max_players")
                num_p = meta_dict.get("number_of_players")

            if min_p is not None and max_p is not None:
                player_str = str(min_p) if min_p == max_p else f"{min_p}-{max_p}"
                g.add((m_uri, SCHEMA.numberOfPlayers, Literal(player_str)))
            elif min_p is not None:
                g.add((m_uri, SCHEMA.numberOfPlayers, Literal(f"{min_p}+")))
            elif num_p:
                g.add((m_uri, SCHEMA.numberOfPlayers, Literal(str(num_p))))

    # --- Enrichment pass: Contributors, WorkParts, ImageScans, UserCollections ---
    _enrich_graph_from_db(g, items, base_url, collection_uri=collection_uri, enrichment_profile=enrichment_profile)
    return g


def _eager_load_items_fallback(items: list[Any]) -> list[Any]:
    """Ensure ORM instances in items have their FRBR relations eagerly loaded.

    If un-hydrated Item or Manifestation instances are detected, re-queries them
    in a single batch using joinedload across Item -> Manifestation -> Expression -> Work.
    """
    if not items:
        return items

    orm_items: list[Any] = []
    item_ids: list[int] = []
    manifestation_ids: list[int] = []

    for it in items:
        if isinstance(it, dict):
            continue
        if hasattr(it, "manifestation_id") and hasattr(it, "id") and it.id is not None:
            item_ids.append(it.id)
            orm_items.append(it)
        elif hasattr(it, "expression_id") and hasattr(it, "id") and it.id is not None:
            manifestation_ids.append(it.id)
            orm_items.append(it)

    if not orm_items:
        return items

    needs_hydration = False
    for it in orm_items:
        try:
            insp = sqlalchemy.inspect(it)
            if hasattr(it, "manifestation_id"):
                if "manifestation" in insp.unloaded:
                    needs_hydration = True
                    break
                m = it.manifestation
                if m is not None:
                    m_insp = sqlalchemy.inspect(m)
                    if "expression" in m_insp.unloaded:
                        needs_hydration = True
                        break
                    e = m.expression
                    if e is not None:
                        e_insp = sqlalchemy.inspect(e)
                        if "work" in e_insp.unloaded:
                            needs_hydration = True
                            break
            elif hasattr(it, "expression_id"):
                if "expression" in insp.unloaded:
                    needs_hydration = True
                    break
                e = it.expression
                if e is not None:
                    e_insp = sqlalchemy.inspect(e)
                    if "work" in e_insp.unloaded:
                        needs_hydration = True
                        break
        except (SQLAlchemyError, AttributeError, KeyError):
            pass

    if not needs_hydration:
        return items

    try:
        hydrated_items_map: dict[int, Any] = {}
        if item_ids:
            stmt = (
                select(Item)
                .options(
                    joinedload(Item.manifestation).joinedload(Manifestation.expression).joinedload(Expression.work),
                    selectinload(Item.manifestation)
                    .selectinload(Manifestation.expression)
                    .selectinload(Expression.work)
                    .selectinload(Work.series_memberships),
                )
                .where(Item.id.in_(item_ids))
            )
            for loaded_item in db.session.execute(stmt).scalars().unique().all():
                hydrated_items_map[loaded_item.id] = loaded_item

        hydrated_manifestations_map: dict[int, Any] = {}
        if manifestation_ids:
            m_stmt = (
                select(Manifestation)
                .options(
                    joinedload(Manifestation.expression).joinedload(Expression.work),
                    selectinload(Manifestation.expression).selectinload(Expression.work).selectinload(Work.series_memberships),
                )
                .where(Manifestation.id.in_(manifestation_ids))
            )
            for loaded_m in db.session.execute(m_stmt).scalars().unique().all():
                hydrated_manifestations_map[loaded_m.id] = loaded_m

        result: list[Any] = []
        for it in items:
            if isinstance(it, dict):
                result.append(it)
            elif hasattr(it, "manifestation_id") and it.id in hydrated_items_map:
                result.append(hydrated_items_map[it.id])
            elif hasattr(it, "expression_id") and it.id in hydrated_manifestations_map:
                result.append(hydrated_manifestations_map[it.id])
            else:
                result.append(it)
        return result
    except (SQLAlchemyError, AttributeError, KeyError):
        return items


def stream_collection_to_rdf(
    items_iterable: Iterable[Any],
    base_url: str,
    output_format: str = "nt",
    chunk_size: int = 50,
    collection_uri: str | URIRef | None = None,
    enrichment_profile: str = "public",
) -> Generator[str, None, None]:
    """
    Generator that streams serialized RDF chunks for large collections.
    Supports 'nt' (N-Triples), 'turtle', and 'json-ld'.
    Processes items in chunks without loading entire collections into memory.

    Args:
        items_iterable: Iterable of items to serialize.
        base_url: Base URL for generating URIs.
        output_format: Output format ('nt', 'turtle', or 'json-ld').
        chunk_size: Number of items per chunk.
        collection_uri: Optional collection URI for hasPart/isPartOf relationships.
        enrichment_profile: "public" for public-safe enrichment, "full" for authenticated export.
    """
    iterator = iter(items_iterable)
    first_chunk = True

    while True:
        chunk = list(itertools.islice(iterator, chunk_size))
        if not chunk:
            break

        chunk = _eager_load_items_fallback(chunk)
        g = build_collection_rdf_graph(chunk, base_url, collection_uri=collection_uri, enrichment_profile=enrichment_profile)

        if output_format in ("nt", "n-triples", "ntriples"):
            chunk_nt = g.serialize(format="nt")
            if chunk_nt:
                yield chunk_nt
        elif output_format == "turtle":
            chunk_ttl = g.serialize(format="turtle")
            if first_chunk:
                first_chunk = False
                yield chunk_ttl
            else:
                lines = [
                    line for line in chunk_ttl.splitlines(keepends=True) if not (line.startswith("@prefix") or line.startswith("PREFIX"))
                ]
                yield "".join(lines).lstrip()
        elif output_format == "json-ld":
            context = {
                "frbr": str(FRBR),
                "frbroo": str(FRBROO),
                "iqoqo": str(IQOQO),
                "sioc": str(SIOC),
                "schema": str(SCHEMA),
                "prov": str(PROV),
                "title": "schema:name",
                "isbn": "schema:isbn",
                "author": "schema:author",
            }
            # Serialize as JSON-LD with @graph container for valid streaming
            chunk_jsonld = g.serialize(format="json-ld", context=context, indent=2)
            if chunk_jsonld:
                import json

                try:
                    chunk_data = json.loads(chunk_jsonld)
                    # Extract the graph items
                    if isinstance(chunk_data, list):
                        graph_items = chunk_data
                    elif isinstance(chunk_data, dict) and "@graph" in chunk_data:
                        graph_items = chunk_data["@graph"]
                    else:
                        graph_items = [chunk_data]

                    if first_chunk:
                        # First chunk: yield opening with context
                        yield '{\n  "@context": ' + json.dumps(context, indent=2) + ',\n  "@graph": [\n'
                        items_json = ",\n".join(json.dumps(item, indent=2) for item in graph_items)
                        yield items_json
                        first_chunk = False
                    else:
                        # Subsequent chunks: yield only items with leading comma
                        items_json = ",\n".join(json.dumps(item, indent=2) for item in graph_items)
                        yield ",\n" + items_json
                except json.JSONDecodeError as exc:
                    _logger_frbr.warning("Skipping unparseable JSON-LD streaming chunk: %s", exc)
        else:
            first_chunk = False

    # Close the JSON-LD document if we started one
    if output_format == "json-ld" and not first_chunk:
        yield "\n  ]\n}\n"


def serialize_collection_to_rdf(
    items: list[Any],
    base_url: str,
    output_format: str = "json-ld",
    collection_uri: str | URIRef | None = None,
    enrichment_profile: str = "public",
) -> str:
    """
    Serializes a list of collection items/manifestations into semantic RDF graphs
    supporting FRBRer, SIOC (for tags), and Schema.org profiles.

    Args:
        items: List of items to serialize.
        base_url: Base URL for generating URIs.
        output_format: Output format ('nt', 'turtle', or 'json-ld').
        collection_uri: Optional collection URI for hasPart/isPartOf relationships.
        enrichment_profile: "public" for public-safe enrichment, "full" for authenticated export.
    """
    items = _eager_load_items_fallback(items)
    g = build_collection_rdf_graph(items, base_url, collection_uri=collection_uri, enrichment_profile=enrichment_profile)

    if output_format in ("nt", "n-triples", "ntriples"):
        return g.serialize(format="nt")

    if output_format == "json-ld":
        context = {
            "frbr": str(FRBR),
            "frbroo": str(FRBROO),
            "iqoqo": str(IQOQO),
            "sioc": str(SIOC),
            "schema": str(SCHEMA),
            "prov": str(PROV),
            "title": "schema:name",
            "isbn": "schema:isbn",
            "author": "schema:author",
        }
        return g.serialize(format="json-ld", context=context, indent=4)

    return g.serialize(format="turtle")


COMPLETED_ROLLUP_STATUSES: tuple[str, ...] = ("read", "listened", "watched", "played", "built")
IN_PROGRESS_ROLLUP_STATUSES: tuple[str, ...] = ("reading", "listening", "watching", "playing", "building")
INTENT_ROLLUP_STATUSES: tuple[str, ...] = ("want_to_read", "want_to_listen", "want_to_watch", "want_to_play", "want_to_build")
DNF_ROLLUP_STATUSES: tuple[str, ...] = ("dnf",)

_ROLLUP_STATUS_PRIORITY: dict[str, int] = {
    **dict.fromkeys(COMPLETED_ROLLUP_STATUSES, 4),
    **dict.fromkeys(IN_PROGRESS_ROLLUP_STATUSES, 3),
    **dict.fromkeys(INTENT_ROLLUP_STATUSES, 2),
    **dict.fromkeys(DNF_ROLLUP_STATUSES, 1),
}

_ROLLUP_TIE_BREAK_ORDER: dict[str, int] = {
    status: idx
    for idx, status in enumerate((*COMPLETED_ROLLUP_STATUSES, *IN_PROGRESS_ROLLUP_STATUSES, *INTENT_ROLLUP_STATUSES, *DNF_ROLLUP_STATUSES))
}


def compute_work_reading_rollup(user_id: Any, work_ids: Iterable[int]) -> dict[int, dict[str, Any]]:
    """Compute user-scoped consumption rollup per Work in a single batched GROUP BY query.

    Aggregates both owned ``Item`` statuses (including private/hidden copies owned
    by ``user_id``) and per-user ``UserItemReadingState`` rows on owned or active
    household-shared copies across all ``Expression`` and ``Manifestation``
    records of each requested ``Work``, applying strict precedence:
    completed > in_progress > intent > dnf.

    Returns ``{work_id: {"work_reading_status": str | None, "completed_manifestation_ids": list[int]}}``.
    """
    if user_id is None:
        return {}

    unique_work_ids = sorted({int(wid) for wid in work_ids if wid is not None and int(wid) > 0})
    if not unique_work_ids:
        return {}

    from sqlalchemy import and_, case, or_

    from app.db.auth import HouseholdMember
    from app.db.core import UserItemReadingState

    household_subq = select(HouseholdMember.household_id).where(HouseholdMember.user_id == user_id)
    effective_status = func.coalesce(
        UserItemReadingState.status,
        case((Item.owner_id == user_id, Item.status), else_=None),
    )

    stmt = (
        select(
            Expression.work_id,
            effective_status.label("effective_status"),
            Manifestation.id,
            func.count(Item.id),  # pylint: disable=not-callable
        )
        .select_from(Item)
        .join(Manifestation, Item.manifestation_id == Manifestation.id)
        .join(Expression, Manifestation.expression_id == Expression.id)
        .outerjoin(
            UserItemReadingState,
            and_(
                UserItemReadingState.item_id == Item.id,
                UserItemReadingState.user_id == user_id,
            ),
        )
        .where(
            Expression.work_id.in_(unique_work_ids),
            effective_status.isnot(None),
            or_(
                Item.owner_id == user_id,
                and_(
                    UserItemReadingState.user_id == user_id,
                    Item.household_id.in_(household_subq),
                ),
            ),
        )
        .group_by(Expression.work_id, effective_status, Manifestation.id)
        .order_by(Expression.work_id.asc(), effective_status.asc(), Manifestation.id.asc())
    )
    rows = db.session.execute(stmt).all()

    grouped: dict[int, dict[str, Any]] = {}
    for wid, raw_status, manifestation_id, _count in rows:
        if wid is None or not raw_status:
            continue
        status = str(raw_status).strip().lower()
        rank = _ROLLUP_STATUS_PRIORITY.get(status, 0)
        if rank == 0:
            continue
        score = (rank, -_ROLLUP_TIE_BREAK_ORDER.get(status, 999))
        entry = grouped.setdefault(
            int(wid),
            {
                "best_score": (0, -1000),
                "work_reading_status": None,
                "completed_manifestation_ids": set(),
            },
        )
        if status in COMPLETED_ROLLUP_STATUSES and manifestation_id is not None:
            entry["completed_manifestation_ids"].add(int(manifestation_id))
        if score > entry["best_score"]:
            entry["best_score"] = score
            entry["work_reading_status"] = status

    return {
        wid: {
            "work_reading_status": entry["work_reading_status"],
            "completed_manifestation_ids": sorted(entry["completed_manifestation_ids"]),
        }
        for wid, entry in grouped.items()
    }
