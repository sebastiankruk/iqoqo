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

"""Unit and API tests for LEGO lookup via Allegro fallback, Rebrickable integration, and format normalization."""

from unittest.mock import patch

from app.api.scanner import _normalize_preview_meta
from app.db import db
from app.db.core import MediaCategory, MediaFormat
from app.db.models import Manifestation
from app.strategies.lego import LegoLookupStrategy
from app.utils.allegro import _extract_allegro_parameters


def test_lego_lookup_allegro_fallback_success() -> None:
    """Verify that scanning a LEGO EAN barcode falls back to Allegro when Rebrickable returns nothing."""
    barcode = "5702018068229"
    allegro_mock_data = {
        "title": "LEGO Icons 10318 Concorde",
        "barcode": barcode,
        "cover_url": "https://a.allegroimg.com/s1024/lego-concorde.jpg",
        "publisher": "LEGO",
        "set_number": "10318",
        "piece_count": 2083,
        "theme": "LEGO Icons",
        "data_source": "allegro",
    }

    with (
        patch("app.strategies.lego.search_rebrickable_sets", return_value=[]),
        patch("app.strategies.lego.fetch_allegro_metadata", return_value=allegro_mock_data) as mock_allegro,
        patch("app.strategies.lego.fetch_rebrickable_set", return_value={"minifig_count": 0, "piece_count": 2083}),
    ):
        strategy = LegoLookupStrategy()
        meta, provider = strategy.lookup(barcode)

        mock_allegro.assert_called_once_with(barcode)
        assert provider == "allegro"
        assert meta is not None
        assert meta["title"] == "LEGO Icons 10318 Concorde"
        assert meta["set_number"] == "10318"
        assert meta["piece_count"] == 2083
        assert meta["category"] == "lego"
        assert meta["format"] == "standard_set"


def test_lego_lookup_candidates_combines_rebrickable_and_allegro() -> None:
    """Verify that lookup_candidates queries Allegro when Rebrickable has fewer than max_results."""
    query = "LEGO Concorde"
    reb_candidates = [{"title": "Concorde", "set_number": "10318-1", "piece_count": 2083}]
    allegro_candidates = [{"title": "LEGO 10318 Samolot Concorde", "barcode": "5702018068229"}]

    with (
        patch("app.strategies.lego.search_rebrickable_sets", return_value=reb_candidates),
        patch("app.strategies.lego.fetch_allegro_candidates", return_value=allegro_candidates),
    ):
        strategy = LegoLookupStrategy()
        candidates = strategy.lookup_candidates(query, max_results=5)

        assert len(candidates) == 2
        assert candidates[0]["title"] == "Concorde"
        assert candidates[1]["title"] == "LEGO 10318 Samolot Concorde"
        assert candidates[1]["data_source"] == "allegro"
        assert candidates[1]["category"] == "lego"
        assert candidates[1]["format"] == "standard_set"


def test_extract_allegro_parameters_lego_fields() -> None:
    """Verify _extract_allegro_parameters extracts LEGO set number, piece count, and theme."""
    raw_params = [
        {"name": "EAN", "values": ["5702018068229"]},
        {"name": "Numer produktu", "values": ["77256"]},
        {"name": "Liczba elementów", "values": ["290 szt."]},
        {"name": "Seria", "valuesLabels": ["Speed Champions"]},
        {"name": "Producent", "valuesLabels": ["LEGO"]},
    ]
    extracted = _extract_allegro_parameters(raw_params)

    assert extracted["barcode"] == "5702018068229"
    assert extracted["set_number"] == "77256"
    assert extracted["piece_count"] == 290
    assert extracted["theme"] == "Speed Champions"
    assert extracted["publisher"] == "LEGO"


def test_normalize_preview_meta_maps_lego_format_hint_to_standard_set() -> None:
    """Verify _normalize_preview_meta maps format_hint='lego' to standard_set instead of BOOK."""
    meta = {"title": "LEGO Speed Champions 77256 Wehikuł czasu z Powrotu do przyszłości"}
    normalized = _normalize_preview_meta(meta, format_hint="lego")

    assert normalized["format"] == MediaFormat.STANDARD_SET


def test_scanner_lookup_lego_barcode_auto_saves_as_lego_category(client, normal_user_headers) -> None:
    """Verify GET /api/lookup/<barcode>?format=lego auto-saves manifestation under LEGO category, not book."""
    barcode = "5702018068229"
    allegro_mock_data = {
        "title": "LEGO Speed Champions 77256 Wehikuł czasu z Powrotu do przyszłości",
        "barcode": barcode,
        "cover_url": "https://a.allegroimg.com/s1024/lego-77256.jpg",
        "publisher": "LEGO",
        "set_number": "77256",
        "piece_count": 290,
        "theme": "Speed Champions",
        "data_source": "allegro",
    }

    with (
        patch("app.strategies.lego.search_rebrickable_sets", return_value=[]),
        patch("app.strategies.lego.fetch_allegro_metadata", return_value=allegro_mock_data),
        patch("app.strategies.lego.fetch_rebrickable_set", return_value=None),
        patch("app.core.ingest.start_cover_processing"),
    ):
        resp = client.get(f"/api/lookup/{barcode}?format=lego", headers=normal_user_headers)
        assert resp.status_code == 200
        payload = resp.get_json()
        assert payload["success"] is True
        data = payload["data"]
        assert data["format"] == "standard_set"
        assert data["category"] == "lego"
        assert data["set_number"] == "77256"
        assert data["manifestation_id"] is not None

        saved = db.session.get(Manifestation, data["manifestation_id"])
        assert saved is not None
        assert saved.format == "standard_set"
        assert saved.format_type == "standard_set"
        assert saved.expression.content_type == MediaCategory.LEGO
        assert saved.ean == barcode


def test_extract_set_number_from_title_ignores_release_year() -> None:
    """Verify _extract_set_number_from_title prefers set number over 4-digit release year."""
    from app.strategies.lego import _extract_set_number_from_title

    assert _extract_set_number_from_title("LEGO 2024 Speed Champions 76924") == "76924"
    assert _extract_set_number_from_title("LEGO Icons 10318 Concorde (2023)") == "10318"
    assert _extract_set_number_from_title("LEGO City 60300") == "60300"
    assert _extract_set_number_from_title("LEGO Vintage 1985") == "1985"


def test_scanner_lookup_lego_gs1_routes_to_lego_even_with_book_hint(client, normal_user_headers) -> None:
    """Verify 570201 GS1 prefix routes to LEGO even when format_hint is 'book'."""
    barcode = "5702018068229"
    allegro_mock = {
        "title": "LEGO Speed Champions 77256 Wehikuł czasu",
        "barcode": barcode,
        "cover_url": "https://a.allegroimg.com/s1024/lego-77256.jpg",
        "publisher": "LEGO",
        "set_number": "77256",
        "piece_count": 290,
        "theme": "Speed Champions",
        "data_source": "allegro",
    }

    with (
        patch("app.strategies.lego.search_rebrickable_sets", return_value=[]),
        patch("app.strategies.lego.fetch_allegro_metadata", return_value=allegro_mock),
        patch("app.strategies.lego.fetch_rebrickable_set", return_value=None),
        patch("app.core.ingest.start_cover_processing"),
    ):
        resp = client.get(f"/api/lookup/{barcode}?format=book", headers=normal_user_headers)
        assert resp.status_code == 200
        data = resp.get_json()["data"]
        assert data["format"] == "standard_set"
        assert data["set_number"] == "77256"


def test_lego_ingest_deduplication(app) -> None:
    """Verify IngestService.ingest_from_meta deduplicates existing LEGO set."""
    from app.core.ingest import IngestService

    with app.app_context():
        meta = {
            "title": "LEGO Technic Bugatti 42083",
            "format": "standard_set",
            "category": "lego",
            "barcode": "5702016116977",
            "set_number": "42083",
            "theme": "Technic",
            "cover_url": "https://img.rebrickable.com/42083.jpg",
        }

        with patch("app.core.ingest.start_cover_processing"):
            m1 = IngestService.ingest_from_meta(meta)
            m2 = IngestService.ingest_from_meta(meta)

            assert m1.id == m2.id
            assert m1.format_type == "standard_set"
            assert m1.barcode == "5702016116977"
            assert m1.expression.content_type == MediaCategory.LEGO
            assert m1.expression.work.meta.get("theme") == "Technic"


def test_normalize_allegro_non_lego_omits_null_lego_keys() -> None:
    """Verify Allegro normalizers omit set_number, piece_count, and theme when not extracted."""
    from app.utils.allegro import _normalize_allegro_offer, _normalize_allegro_product

    movie_payload = {
        "name": "Palimpsest [DVD]",
        "parameters": [
            {"name": "EAN", "values": ["5902683995046"]},
            {"name": "Nośnik", "valuesLabels": ["DVD"]},
            {"name": "Kod producenta", "values": ["12345"]},
        ],
        "images": [{"url": "https://a.allegroimg.com/palimpsest.jpg"}],
    }

    prod = _normalize_allegro_product(movie_payload, "5902683995046")
    offer = _normalize_allegro_offer(movie_payload, "5902683995046")

    for normalized in (prod, offer):
        assert "set_number" not in normalized
        assert "piece_count" not in normalized
        assert "theme" not in normalized


def test_normalize_preview_meta_preserves_movie_with_null_set_number() -> None:
    """Verify _normalize_preview_meta does not coerce movie/book with null set_number into LEGO."""
    movie_meta = {
        "title": "Palimpsest",
        "format": "movie",
        "set_number": None,
        "piece_count": None,
    }
    normalized = _normalize_preview_meta(movie_meta, format_hint="movie")
    assert normalized["format"] == "movie"

    empty_hint_meta = {
        "title": "Palimpsest",
        "set_number": None,
        "piece_count": None,
    }
    normalized_fallback = _normalize_preview_meta(empty_hint_meta, format_hint="video")
    assert normalized_fallback["format"] == MediaFormat.DVD


def test_scan_lego_21065_inventory_and_wishlist(app, client, normal_user_headers) -> None:
    """POST /api/scan persists LEGO 21065 to inventory and wishlist with want_to_build status."""
    from app.db.models import Item, UserWorkIntent

    payload_meta = {
        "title": "Sagrada Família",
        "format": "standard_set",
        "category": "lego",
        "set_number": "21065-1",
        "barcode": "21065",
        "data_source": "rebrickable",
        "theme": "Architecture",
    }

    with patch("app.api.scanner.start_cover_processing"):
        resp_inv = client.post(
            "/api/scan",
            json={
                "barcode": "21065-1",
                "format": "standard_set",
                "collection_status": "available",
                "policy": "inventory",
                "meta": payload_meta,
            },
            headers=normal_user_headers,
        )
        assert resp_inv.status_code == 201, resp_inv.get_json()
        inv_data = resp_inv.get_json()["data"]
        assert inv_data["action"] == "added_to_inventory"

        resp_wish = client.post(
            "/api/scan",
            json={
                "barcode": "21065-1",
                "manifestation_id": inv_data["manifestation_id"],
                "format": "standard_set",
                "collection_status": "wish_list",
                "policy": "wishlist",
            },
            headers=normal_user_headers,
        )
        assert resp_wish.status_code == 201, resp_wish.get_json()
        wish_data = resp_wish.get_json()["data"]
        assert wish_data["action"] == "added_to_wishlist"

    with app.app_context():
        item = db.session.get(Item, inv_data["item_id"])
        assert item is not None
        assert item.status == "want_to_build"
        assert item.collection_status == "available"
        intent = db.session.get(UserWorkIntent, wish_data["intent_id"])
        assert intent is not None
        assert intent.status == "want_to_build"


def test_scan_numeric_lego_not_hijacked_by_discogs(client, normal_user_headers) -> None:
    """Numeric LEGO set numbers must not trigger fetch_discogs_by_id when meta or lego hint is present."""
    payload_meta = {
        "title": "Sagrada Família",
        "format": "standard_set",
        "category": "lego",
        "set_number": "21065-1",
        "barcode": "21065",
        "data_source": "rebrickable",
    }

    with (
        patch("app.api.scanner.fetch_discogs_by_id") as mock_discogs,
        patch("app.api.scanner.start_cover_processing"),
    ):
        resp = client.post(
            "/api/scan",
            json={
                "barcode": "21065",
                "format": "standard_set",
                "collection_status": "available",
                "policy": "inventory",
                "meta": payload_meta,
            },
            headers=normal_user_headers,
        )
        assert resp.status_code == 201
        mock_discogs.assert_not_called()

    with (
        patch("app.api.scanner.fetch_discogs_by_id") as mock_discogs,
        patch("app.api.scanner._ingest_by_hint", side_effect=ValueError("not found")),
    ):
        resp_hint = client.post(
            "/api/scan",
            json={
                "barcode": "99999",
                "format": "lego",
                "collection_status": "available",
                "policy": "inventory",
            },
            headers=normal_user_headers,
        )
        assert resp_hint.status_code == 400
        mock_discogs.assert_not_called()


def test_scan_rollback_atomicity_on_item_insert_failure(app, client, normal_user_headers) -> None:
    """When _scan_to_library fails on DB constraint error, no orphan Work/Expression/Manifestation remains."""
    from sqlalchemy import func, select
    from sqlalchemy.exc import IntegrityError

    from app.db.models import Expression, Work

    with app.app_context():
        work_before = db.session.execute(select(func.count(Work.id))).scalar_one()  # pylint: disable=not-callable
        expr_before = db.session.execute(select(func.count(Expression.id))).scalar_one()  # pylint: disable=not-callable
        man_before = db.session.execute(select(func.count(Manifestation.id))).scalar_one()  # pylint: disable=not-callable

    payload_meta = {
        "title": "Rollback Test Set",
        "format": "standard_set",
        "category": "lego",
        "set_number": "77777-1",
        "barcode": "77777",
        "data_source": "rebrickable",
    }

    with (
        patch("app.api.scanner._scan_to_library", side_effect=IntegrityError("INSERT", {}, Exception("ck_items_status"))),
        patch("app.api.scanner.start_cover_processing") as mock_cover,
    ):
        app.config["PROPAGATE_EXCEPTIONS"] = False
        resp = client.post(
            "/api/scan",
            json={
                "barcode": "77777",
                "format": "standard_set",
                "collection_status": "available",
                "policy": "inventory",
                "meta": payload_meta,
            },
            headers=normal_user_headers,
        )
        assert resp.status_code == 500
        mock_cover.assert_not_called()

    with app.app_context():
        assert db.session.execute(select(func.count(Work.id))).scalar_one() == work_before  # pylint: disable=not-callable
        assert db.session.execute(select(func.count(Expression.id))).scalar_one() == expr_before  # pylint: disable=not-callable
        assert db.session.execute(select(func.count(Manifestation.id))).scalar_one() == man_before  # pylint: disable=not-callable


def test_manual_add_lego_21065_fields_and_dedup(app, client, normal_user_headers) -> None:
    """POST /api/items/manual stores LEGO set number in barcode/meta (not isbn13) and deduplicates."""
    from app.db.models import Item

    # Create a Technic set manually — sub-format must be preserved.
    resp_new = client.post(
        "/api/items/manual",
        json={
            "Title": "Porsche 911 GT3 RS",
            "Authors": ["LEGO"],
            "Format": "technic_set",
            "ISBN": "42056",
            "Publisher": "LEGO",
        },
        headers=normal_user_headers,
    )
    assert resp_new.status_code in (200, 201), resp_new.get_json()
    new_data = resp_new.get_json()["data"]

    with app.app_context():
        man = db.session.get(Manifestation, new_data["manifestation_id"])
        item = db.session.get(Item, new_data["item_id"])
        assert man is not None and item is not None
        assert man.isbn13 is None
        assert man.barcode == "42056"
        assert man.format == "technic_set"
        assert man.format_type == "technic_set"
        assert man.meta.get("set_number") == "42056"
        assert man.meta.get("ISBN") is None
        assert man.expression.content_type == MediaCategory.LEGO
        assert item.status == "want_to_build"

    # Pre-seed a Rebrickable-style manifestation (barcode="21065", meta.set_number="21065-1")
    # and verify manual entry with "21065" reuses it cleanly.
    from app.core.ingest import IngestService

    with app.app_context():
        with patch("app.core.ingest.start_cover_processing"):
            seeded = IngestService.ingest_from_meta(
                {
                    "title": "Sagrada Família",
                    "format": "standard_set",
                    "category": "lego",
                    "barcode": "21065",
                    "set_number": "21065-1",
                    "data_source": "rebrickable",
                }
            )
            seeded_id = seeded.id

    # LIKE wildcard characters must not match unrelated LEGO sets.
    resp_wildcard = client.post(
        "/api/items/manual",
        json={
            "Title": "Wildcard Set",
            "Authors": ["LEGO"],
            "Format": "lego",
            "ISBN": "%",
            "Publisher": "LEGO",
        },
        headers=normal_user_headers,
    )
    assert resp_wildcard.status_code in (200, 201), resp_wildcard.get_json()
    assert resp_wildcard.get_json()["data"]["manifestation_id"] != seeded_id

    resp_dup = client.post(
        "/api/items/manual",
        json={
            "Title": "Sagrada Família",
            "Authors": ["LEGO"],
            "Format": "lego",
            "ISBN": "21065",
            "Publisher": "LEGO",
        },
        headers=normal_user_headers,
    )
    assert resp_dup.status_code in (200, 201), resp_dup.get_json()
    dup_data = resp_dup.get_json()["data"]
    assert dup_data["manifestation_id"] == seeded_id

    with app.app_context():
        item2 = db.session.get(Item, dup_data["item_id"])
        assert item2 is not None
        assert item2.status == "want_to_build"
