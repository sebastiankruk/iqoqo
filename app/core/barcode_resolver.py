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
"""Shared core barcode lookup and ingestion waterfall (decoupled from Flask API)."""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import or_, select

from app.core.ingest import IngestService
from app.core.taxonomy import CATEGORY_INGEST_METHOD
from app.db import db
from app.db.core import Item, Manifestation
from app.utils.issn import is_977_periodical_barcode, is_valid_issn, parse_issn_or_977

logger = logging.getLogger(__name__)


def get_manifestation_filters(code: str) -> list[Any]:
    """Return SQLAlchemy filter expressions matching a manifestation by any identifier."""
    return [
        Manifestation.full_barcode == code,
        Manifestation.isbn13 == code,
        Manifestation.upc == code,
        Manifestation.ean == code,
        Manifestation.meta["isbn"].as_string() == code,
        Manifestation.meta["barcode"].as_string() == code,
        Manifestation.meta["discogs_id"].as_string() == code,
        Manifestation.meta["hash_id"].as_string() == code,
    ]


def find_manifestation_locally(code: str, *, user_id: Any = None) -> Manifestation | None:
    """Find a manifestation locally by identifier or an owned item's local barcode."""
    clean_code = code.strip()
    parsed_serial = parse_issn_or_977(clean_code)
    if parsed_serial is not None:
        if parsed_serial.get("full_barcode"):
            exact_full = (
                db.session.execute(select(Manifestation).where(Manifestation.full_barcode == parsed_serial["full_barcode"]))
                .scalars()
                .first()
            )
            if isinstance(exact_full, Manifestation):
                return exact_full
        return None

    result = db.session.execute(select(Manifestation).filter(or_(*get_manifestation_filters(clean_code)))).scalars().first()
    if isinstance(result, Manifestation):
        return result

    if user_id:
        stmt = select(Item).where(Item.local_barcode == clean_code, Item.owner_id == user_id)
        item = db.session.execute(stmt).scalars().first()
        if item and isinstance(item.manifestation, Manifestation):
            return item.manifestation
    return None


def ingest_by_hint(barcode: str, category_hint: str | None, format_hint: str | None) -> Manifestation:
    """Waterfall helper to ingest a barcode into a Manifestation based on format/category hints."""
    if len(barcode) == 13 and barcode.startswith("570201"):
        category_hint = "lego"
    elif is_977_periodical_barcode(barcode) or is_valid_issn(barcode) or format_hint in ("magazine", "journal", "periodical", "serial"):
        return IngestService.ingest_serial_issue(barcode)

    ingest_map = {cat: getattr(IngestService, method) for cat, method in CATEGORY_INGEST_METHOD.items()}

    logger.info("Ingesting barcode=%s format_hint=%s category_hint=%s", barcode, format_hint, category_hint)

    if category_hint in ingest_map:
        result: Manifestation = ingest_map[category_hint](barcode)
        return result

    if category_hint == "text" or format_hint == "audiobook":
        return IngestService.ingest_from_isbn(barcode)

    if len(barcode) == 13 and barcode.startswith("570201"):
        try:
            return IngestService.ingest_lego_from_barcode(barcode)
        except ValueError:
            pass

    is_isbn_like = len(barcode) == 13 and (barcode.startswith("978") or barcode.startswith("979")) or len(barcode) == 10
    if is_isbn_like:
        try:
            return IngestService.ingest_from_isbn(barcode)
        except ValueError:
            return IngestService.ingest_audio_from_barcode(barcode)

    for ingest_func in [
        IngestService.ingest_audio_from_barcode,
        IngestService.ingest_video_from_barcode,
        IngestService.ingest_game_from_barcode,
        IngestService.ingest_lego_from_barcode,
        IngestService.ingest_puzzle_from_barcode,
        IngestService.ingest_from_isbn,
    ]:
        try:
            return ingest_func(barcode)
        except ValueError:
            continue

    raise ValueError("Exhausted all ingestion methods")
