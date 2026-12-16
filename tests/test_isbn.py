"""Tests for app.utils.isbn – ISBN canonicalization and external metadata lookup.

All external HTTP calls are mocked so these tests run fully offline.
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

from unittest.mock import ANY, MagicMock, patch

import requests

from app.utils.isbn import (
    ISBNProviderOutcome,
    ISBNProviderOutcomeStatus,
    _lookup_biblioteka_narodowa_outcome,
    _lookup_google_books,
    _lookup_google_books_outcome,
    _lookup_open_library,
    _lookup_open_library_outcome,
    canonicalize_isbn,
    fetch_google_books_candidates,
    fetch_isbn_metadata,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _mock_session_get(json_data: object, status_code: int = 200) -> MagicMock:
    """Return a mock session whose ``.get()`` succeeds with *json_data*."""
    mock_response = MagicMock()
    mock_response.status_code = status_code
    mock_response.json.return_value = json_data
    mock_response.raise_for_status.return_value = None

    mock_session = MagicMock()
    mock_session.get.return_value = mock_response
    return mock_session


def _mock_session_raising(exc: Exception) -> MagicMock:
    """Return a mock session whose ``.get()`` raises *exc*."""
    mock_session = MagicMock()
    mock_session.get.side_effect = exc
    return mock_session


# ---------------------------------------------------------------------------
# canonicalize_isbn
# ---------------------------------------------------------------------------


class TestCanonicalizeIsbn:
    """Unit tests for :func:`app.utils.isbn.canonicalize_isbn`."""

    def test_valid_isbn13_plain(self):
        assert canonicalize_isbn("9780553380163") == "9780553380163"

    def test_valid_isbn13_with_hyphens(self):
        assert canonicalize_isbn("978-0-553-38016-3") == "9780553380163"

    def test_valid_isbn13_with_spaces(self):
        assert canonicalize_isbn("978 0 553 38016 3") == "9780553380163"

    def test_valid_isbn13_979_prefix(self):
        # 9791032309919 has a valid check digit (verified manually).
        assert canonicalize_isbn("9791032309919") == "9791032309919"

    def test_valid_isbn10_plain(self):
        # 0553380168 → ISBN-13 9780553380163
        assert canonicalize_isbn("0553380168") == "9780553380163"

    def test_valid_isbn10_with_hyphens(self):
        assert canonicalize_isbn("0-553-38016-8") == "9780553380163"

    def test_valid_isbn10_x_check_digit(self):
        # 000000006X: weighted sum = 2*6 + 1*10 = 22, 22 % 11 == 0 → valid.
        # Converts to ISBN-13 9780000000064.
        assert canonicalize_isbn("000000006X") == "9780000000064"

    def test_polish_isbn_that_was_failing_in_prod(self):
        # 9788380694163 was returning 404 due to the isbnlib bug.
        assert canonicalize_isbn("9788380694163") == "9788380694163"

    def test_invalid_isbn13_bad_check_digit(self):
        assert canonicalize_isbn("9780553380164") is None  # last digit off by one

    def test_invalid_isbn13_wrong_prefix(self):
        assert canonicalize_isbn("1234567890128") is None  # prefix 123, not 978/979

    def test_invalid_isbn10_bad_check_digit(self):
        assert canonicalize_isbn("0553380169") is None  # last digit off by one

    def test_too_short(self):
        assert canonicalize_isbn("12345") is None

    def test_too_long(self):
        assert canonicalize_isbn("97805533801631234") is None

    def test_empty_string(self):
        assert canonicalize_isbn("") is None

    def test_non_numeric_garbage(self):
        assert canonicalize_isbn("not-an-isbn") is None


# ---------------------------------------------------------------------------
# _lookup_google_books
# ---------------------------------------------------------------------------

_GOOGLE_BOOKS_HIT = {
    "totalItems": 1,
    "items": [
        {
            "volumeInfo": {
                "title": "The Hobbit",
                "authors": ["J.R.R. Tolkien"],
            }
        }
    ],
}


class TestLookupGoogleBooks:
    """Unit tests for :func:`app.utils.isbn._lookup_google_books`."""

    def test_success_returns_title_and_authors(self):
        with patch("app.utils.isbn._make_session", return_value=_mock_session_get(_GOOGLE_BOOKS_HIT)):
            result = _lookup_google_books("9780553380163")
        assert result is not None
        assert result["Title"] == "The Hobbit"
        assert result["Authors"] == ["J.R.R. Tolkien"]
        assert result["Source"] == "Google Books"

    def test_no_items_returns_none(self):
        data = {"totalItems": 0, "items": []}
        with patch("app.utils.isbn._make_session", return_value=_mock_session_get(data)):
            result = _lookup_google_books("9780553380163")
        assert result is None

    def test_empty_title_returns_none(self):
        data = {"totalItems": 1, "items": [{"volumeInfo": {"title": "   ", "authors": []}}]}
        with patch("app.utils.isbn._make_session", return_value=_mock_session_get(data)):
            result = _lookup_google_books("9780553380163")
        assert result is None

    def test_missing_volume_info_returns_none(self):
        data = {"totalItems": 1, "items": [{}]}
        with patch("app.utils.isbn._make_session", return_value=_mock_session_get(data)):
            result = _lookup_google_books("9780553380163")
        assert result is None

    def test_request_exception_returns_none(self):
        with patch(
            "app.utils.isbn._make_session",
            return_value=_mock_session_raising(requests.RequestException("timeout")),
        ):
            result = _lookup_google_books("9780553380163")
        assert result is None

    def test_authors_are_preserved(self):
        data = {
            "totalItems": 1,
            "items": [{"volumeInfo": {"title": "Book", "authors": ["Alice", "Bob"]}}],
        }
        with patch("app.utils.isbn._make_session", return_value=_mock_session_get(data)):
            result = _lookup_google_books("9780553380163")
        assert result is not None
        assert result["Authors"] == ["Alice", "Bob"]


# ---------------------------------------------------------------------------
# _lookup_open_library
# ---------------------------------------------------------------------------

_OPEN_LIBRARY_HIT = {
    "ISBN:9780553380163": {
        "title": "The Hobbit",
        "authors": [{"name": "J.R.R. Tolkien"}],
    }
}


class TestLookupOpenLibrary:
    """Unit tests for :func:`app.utils.isbn._lookup_open_library`."""

    def test_success_returns_title_and_authors(self):
        with patch("app.utils.isbn._make_session", return_value=_mock_session_get(_OPEN_LIBRARY_HIT)):
            result = _lookup_open_library("9780553380163")
        assert result is not None
        assert result["Title"] == "The Hobbit"
        assert result["Authors"] == ["J.R.R. Tolkien"]
        assert result["Source"] == "Open Library"

    def test_success_does_not_leak_lowercase_authors_or_subjects(self):
        with patch("app.utils.isbn._make_session", return_value=_mock_session_get(_OPEN_LIBRARY_HIT)):
            result = _lookup_open_library("9780553380163")
        assert result is not None
        assert "authors" not in result
        assert "subjects" not in result
        assert result["Authors"] == ["J.R.R. Tolkien"]

    def test_empty_response_returns_none(self):
        with patch("app.utils.isbn._make_session", return_value=_mock_session_get({})):
            result = _lookup_open_library("9780553380163")
        assert result is None

    def test_empty_title_returns_none(self):
        data = {"ISBN:x": {"title": "", "authors": []}}
        with patch("app.utils.isbn._make_session", return_value=_mock_session_get(data)):
            result = _lookup_open_library("9780553380163")
        assert result is None

    def test_request_exception_returns_none(self):
        with patch(
            "app.utils.isbn._make_session",
            return_value=_mock_session_raising(requests.RequestException("connect timeout")),
        ):
            result = _lookup_open_library("9780553380163")
        assert result is None

    def test_authors_with_empty_names_are_excluded(self):
        data = {
            "ISBN:x": {
                "title": "Some Book",
                "authors": [
                    {"name": "Author One"},
                    {"name": ""},
                    {"url": "http://openlibrary.org/authors/OL123"},
                ],
            }
        }
        with patch("app.utils.isbn._make_session", return_value=_mock_session_get(data)):
            result = _lookup_open_library("9780553380163")
        assert result is not None
        assert result["Authors"] == ["Author One"]


# ---------------------------------------------------------------------------
# fetch_isbn_metadata
# ---------------------------------------------------------------------------


class TestFetchIsbnMetadata:
    """Integration-style tests for :func:`app.utils.isbn.fetch_isbn_metadata`."""

    def test_google_books_hit_is_returned_directly(self):
        expected = {
            "Title": "The Hobbit",
            "Authors": ["J.R.R. Tolkien"],
            "cover_url": "https://example.com/cover.jpg",
            "publisher": "George Allen & Unwin",
            "publication_date": "1937-09-21",
        }
        gb_success = ISBNProviderOutcome(
            status=ISBNProviderOutcomeStatus.SUCCESS,
            metadata=expected,
            provider="google_books",
        )
        with (
            patch("app.utils.isbn._lookup_google_books_outcome", return_value=gb_success) as mock_gb,
            patch("app.utils.isbn._lookup_open_library_outcome") as mock_ol,
        ):
            result = fetch_isbn_metadata("9780553380163")

        assert result == expected
        mock_gb.assert_called_once_with("9780553380163", timeout=ANY)
        mock_ol.assert_not_called()

    def test_falls_back_to_open_library_when_google_books_returns_none(self):
        expected = {"Title": "The Hobbit", "Authors": ["J.R.R. Tolkien"]}
        gb_no_result = ISBNProviderOutcome(
            status=ISBNProviderOutcomeStatus.NO_RESULT,
            provider="google_books",
        )
        ol_success = ISBNProviderOutcome(
            status=ISBNProviderOutcomeStatus.SUCCESS,
            metadata=expected,
            provider="open_library",
        )
        with (
            patch("app.utils.isbn._lookup_google_books_outcome", return_value=gb_no_result) as mock_gb,
            patch("app.utils.isbn._lookup_open_library_outcome", return_value=ol_success) as mock_ol,
        ):
            result = fetch_isbn_metadata("9780553380163")

        assert result == expected
        mock_gb.assert_called_once_with("9780553380163", timeout=ANY)
        mock_ol.assert_called_once_with("9780553380163", timeout=ANY)

    def test_returns_none_when_both_sources_fail(self):
        with (
            patch("app.utils.isbn._lookup_google_books_outcome") as mock_gb_outcome,
            patch("app.utils.isbn._lookup_open_library_outcome") as mock_ol_outcome,
        ):
            mock_gb_outcome.return_value = MagicMock(status="no_result", metadata=None)
            mock_ol_outcome.return_value = MagicMock(status="no_result", metadata=None)
            result = fetch_isbn_metadata("9780553380163")

        assert result is None

    def test_google_transient_failure_falls_back_to_open_library(self):
        """Task 3.1: Google 429/503 fallback to Open Library (The Rough Guide to the USA)."""
        ol_meta = {
            "Title": "The Rough Guide to the USA",
            "Authors": ["Samantha Cook"],
            "Source": "Open Library",
        }
        gb_transient = ISBNProviderOutcome(
            status=ISBNProviderOutcomeStatus.TRANSIENT_FAILURE,
            provider="google_books",
            error_detail="HTTP 503",
        )
        ol_success = ISBNProviderOutcome(
            status=ISBNProviderOutcomeStatus.SUCCESS,
            metadata=ol_meta,
            provider="open_library",
        )

        with (
            patch("app.utils.isbn._lookup_google_books_outcome", return_value=gb_transient) as mock_gb,
            patch("app.utils.isbn._lookup_open_library_outcome", return_value=ol_success) as mock_ol,
        ):
            result = fetch_isbn_metadata("9781843537861", retry_delay=0)

        assert result == ol_meta
        assert result["Title"] == "The Rough Guide to the USA"
        assert result["Source"] == "Open Library"
        mock_gb.assert_called_once_with("9781843537861", timeout=ANY)
        mock_ol.assert_called_once_with("9781843537861", timeout=ANY)

    def test_google_definitive_no_result_does_not_retry_google(self):
        """Task 3.2: Google returns successful empty result; verify Google is NOT retried."""
        gb_no_result = ISBNProviderOutcome(
            status=ISBNProviderOutcomeStatus.NO_RESULT,
            provider="google_books",
        )
        ol_no_result = ISBNProviderOutcome(
            status=ISBNProviderOutcomeStatus.NO_RESULT,
            provider="open_library",
        )

        with (
            patch("app.utils.isbn._lookup_google_books_outcome", return_value=gb_no_result) as mock_gb,
            patch("app.utils.isbn._lookup_open_library_outcome", return_value=ol_no_result) as mock_ol,
        ):
            result = fetch_isbn_metadata("9780553380163", retry_delay=0)

        assert result is None
        # Google should be queried exactly once (no retry on definitive no_result)
        assert mock_gb.call_count == 1
        mock_ol.assert_called_once_with("9780553380163", timeout=ANY)

    def test_google_transient_open_library_empty_google_retry_succeeds(self):
        """Task 3.3: Google fails transiently, OL has no result, single Google retry succeeds."""
        gb_transient = ISBNProviderOutcome(
            status=ISBNProviderOutcomeStatus.TRANSIENT_FAILURE,
            provider="google_books",
            error_detail="HTTP 429",
        )
        ol_no_result = ISBNProviderOutcome(
            status=ISBNProviderOutcomeStatus.NO_RESULT,
            provider="open_library",
        )
        gb_success = ISBNProviderOutcome(
            status=ISBNProviderOutcomeStatus.SUCCESS,
            metadata={"Title": "Retry Success Book", "Authors": ["Jane Doe"], "Source": "Google Books"},
            provider="google_books",
        )

        with (
            patch("app.utils.isbn._lookup_google_books_outcome", side_effect=[gb_transient, gb_success]) as mock_gb,
            patch("app.utils.isbn._lookup_open_library_outcome", return_value=ol_no_result) as mock_ol,
        ):
            result = fetch_isbn_metadata("9780553380163", retry_delay=0)

        assert result is not None
        assert result["Title"] == "Retry Success Book"
        assert mock_gb.call_count == 2
        mock_ol.assert_called_once_with("9780553380163", timeout=ANY)

    def test_polish_isbn_falls_back_to_biblioteka_narodowa(self):
        """Verify that a Polish ISBN (97883...) falls back to BN when Google & OL have no result."""
        gb_none = ISBNProviderOutcome(status=ISBNProviderOutcomeStatus.NO_RESULT, provider="google_books")
        ol_none = ISBNProviderOutcome(status=ISBNProviderOutcomeStatus.NO_RESULT, provider="open_library")
        bn_meta = {"Title": "Lód", "Authors": ["Jacek Dukaj"], "Source": "Biblioteka Narodowa"}
        bn_success = ISBNProviderOutcome(
            status=ISBNProviderOutcomeStatus.SUCCESS,
            metadata=bn_meta,
            provider="biblioteka_narodowa",
        )

        with (
            patch("app.utils.isbn._lookup_google_books_outcome", return_value=gb_none),
            patch("app.utils.isbn._lookup_open_library_outcome", return_value=ol_none),
            patch("app.utils.isbn._lookup_biblioteka_narodowa_outcome", return_value=bn_success) as mock_bn,
        ):
            result = fetch_isbn_metadata("9788308039854")

        assert result == bn_meta
        mock_bn.assert_called_once()

    def test_both_google_attempts_fail_and_chain_continues(self):
        """Task 3.4: Both Google attempts fail transiently, returns None so strategy continues downstream."""
        gb_transient = ISBNProviderOutcome(
            status=ISBNProviderOutcomeStatus.TRANSIENT_FAILURE,
            provider="google_books",
            error_detail="HTTP 500",
        )
        ol_no_result = ISBNProviderOutcome(
            status=ISBNProviderOutcomeStatus.NO_RESULT,
            provider="open_library",
        )

        with (
            patch("app.utils.isbn._lookup_google_books_outcome", side_effect=[gb_transient, gb_transient]) as mock_gb,
            patch("app.utils.isbn._lookup_open_library_outcome", return_value=ol_no_result) as mock_ol,
        ):
            result = fetch_isbn_metadata("9780553380163", retry_delay=0)

        assert result is None
        assert mock_gb.call_count == 2
        mock_ol.assert_called_once_with("9780553380163", timeout=ANY)

        # Verify BookLookupStrategy moves to Allegro when fetch_isbn_metadata returns None
        from app.strategies.book import BookLookupStrategy

        strategy = BookLookupStrategy()
        with (
            patch("app.strategies.book.fetch_isbn_metadata", return_value=None),
            patch("app.strategies.book.fetch_allegro_metadata") as mock_allegro,
        ):
            mock_allegro.return_value = {"Title": "Allegro Book", "Source": "Allegro"}
            meta, provider = strategy.lookup("9780553380163")

        assert meta is not None
        assert provider == "allegro"
        assert meta["data_source"] == "allegro"


def test_google_books_outcome_scrubs_api_key_in_logs():
    """Verify that Google Books HTTP/request error handling redacts API keys."""
    mock_response = MagicMock()
    mock_response.status_code = 429
    mock_response.raise_for_status.side_effect = requests.HTTPError("429 Too Many Requests", response=mock_response)

    mock_session = MagicMock()
    mock_session.get.return_value = mock_response

    with (
        patch.dict("os.environ", {"GOOGLE_BOOKS_API_KEY": "SECRET_KEY_12345"}),
        patch("app.utils.isbn._make_session", return_value=mock_session),
    ):
        outcome = _lookup_google_books_outcome("9780553380163")

    assert outcome.status == ISBNProviderOutcomeStatus.TRANSIENT_FAILURE
    assert outcome.error_detail == "HTTP 429"


@patch("app.utils.isbn._make_session")
def test_fetch_google_books_candidates_url_encoding(mock_session):
    mock_get = MagicMock()
    mock_response = MagicMock()
    mock_response.json.return_value = {"items": []}
    mock_get.return_value = mock_response
    mock_session.return_value.get = mock_get

    fetch_google_books_candidates("Jaś i Małgosia", max_results=5)

    # Verify that requests.get was called with correct params dictionary
    mock_get.assert_called_once()
    args, kwargs = mock_get.call_args
    assert args[0] == "https://www.googleapis.com/books/v1/volumes"
    assert "params" in kwargs
    assert kwargs["params"]["q"] == "Jaś i Małgosia"
    assert kwargs["params"]["maxResults"] == 5


def test_biblioteka_narodowa_outcome_parsing():
    """Verify parsing of Biblioteka Narodowa API JSON bib structures."""
    from app.utils.isbn import ISBNProviderOutcomeStatus, _lookup_biblioteka_narodowa_outcome

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "bibs": [
            {
                "title": "Lód /",
                "publisher": "Wydawnictwo Literackie Wydawnictwo Literackie,",
                "publicationYear": "2007",
                "genre": "Powieść",
                "marc": {
                    "fields": [
                        {
                            "100": {
                                "subfields": [
                                    {"a": "Dukaj, Jacek"},
                                ]
                            }
                        }
                    ]
                },
            }
        ]
    }
    mock_session = MagicMock()
    mock_session.get.return_value = mock_resp

    with patch("app.utils.isbn._make_session", return_value=mock_session):
        outcome = _lookup_biblioteka_narodowa_outcome("9788308039854")

    assert outcome.status == ISBNProviderOutcomeStatus.SUCCESS
    assert outcome.metadata is not None
    assert outcome.metadata["Title"] == "Lód"
    assert outcome.metadata["Authors"] == ["Jacek Dukaj"]
    assert outcome.metadata["publisher"] == "Wydawnictwo Literackie"
    assert outcome.metadata["year"] == 2007
    assert outcome.metadata["Source"] == "Biblioteka Narodowa"


def test_biblioteka_narodowa_records_outbound_telemetry():
    """Verify Biblioteka Narodowa lookup calls record_outbound_telemetry."""
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {"bibs": []}
    mock_session = MagicMock()
    mock_session.get.return_value = mock_resp
    mock_session.headers = {"User-Agent": "test-agent"}

    with (
        patch("app.utils.isbn._make_session", return_value=mock_session),
        patch("app.utils.isbn.record_outbound_telemetry") as mock_telem,
    ):
        _lookup_biblioteka_narodowa_outcome("9788308039854")

    mock_telem.assert_called_once()
    assert mock_telem.call_args[0][0] == "biblioteka_narodowa"


def test_calc_timeout_sub_1_5s_budget():
    """Verify timeout calculation strictly respects sub-1.5s remaining duration."""
    captured_timeouts = []

    def mock_google(isbn, timeout=None):
        captured_timeouts.append(timeout)
        return ISBNProviderOutcome(status=ISBNProviderOutcomeStatus.NO_RESULT, provider="google_books")

    def mock_no_result(_isbn, timeout=None):
        return ISBNProviderOutcome(status=ISBNProviderOutcomeStatus.NO_RESULT, provider="stub")

    with (
        patch("app.utils.isbn._lookup_google_books_outcome", side_effect=mock_google),
        patch("app.utils.isbn._lookup_open_library_outcome", side_effect=mock_no_result),
        patch("app.utils.isbn._lookup_biblioteka_narodowa_outcome", side_effect=mock_no_result),
    ):
        # Pass a very short max_duration (0.4s)
        fetch_isbn_metadata("9780140449136", max_duration=0.4)

    assert len(captured_timeouts) >= 1
    conn_to, read_to = captured_timeouts[0]
    assert conn_to <= 0.4
    assert read_to <= 0.4


def test_biblioteka_narodowa_primo_fallback_parses_new_alma_record():
    """Verify BN Primo VE REST fallback resolves new Alma ISBNs missing from data.bn.org.pl."""
    from app.utils.isbn import ISBNProviderOutcomeStatus, _lookup_biblioteka_narodowa_outcome

    data_bn_resp = MagicMock()
    data_bn_resp.status_code = 200
    data_bn_resp.json.return_value = {"nextPage": "", "bibs": []}

    primo_resp = MagicMock()
    primo_resp.status_code = 200
    primo_resp.json.return_value = {
        "docs": [
            {
                "pnx": {
                    "display": {
                        "title": ["Cięcie / Jo Nesbø ; przełożyła z norweskiego Iwona Zimnicka."],
                        "creator": ["Nesbø, Jo (1960- ) Autor$$QNesbø, Jo (1960- )"],
                        "publisher": ["Wrocław : Wydawnictwo Dolnośląskie. Oddział Publicat"],
                        "lds05": ["2026"],
                        "genre": ["Kryminał", "Powieść"],
                    }
                }
            }
        ]
    }

    mock_session = MagicMock()
    mock_session.get.side_effect = [data_bn_resp, primo_resp]
    mock_session.headers = {"User-Agent": "test-agent"}

    with patch("app.utils.isbn._make_session", return_value=mock_session):
        outcome = _lookup_biblioteka_narodowa_outcome("9788327170255")

    assert outcome.status == ISBNProviderOutcomeStatus.SUCCESS
    assert outcome.metadata is not None
    assert outcome.metadata["Title"] == "Cięcie"
    assert outcome.metadata["Authors"] == ["Jo Nesbø"]
    assert outcome.metadata["publisher"] == "Wydawnictwo Dolnośląskie. Oddział Publicat"
    assert outcome.metadata["year"] == 2026
    assert outcome.metadata["Categories"] == ["Kryminał", "Powieść"]


def test_merge_metadata_normalizes_open_library_cover_dict_to_string():
    """Open Library cover size dicts must normalize to a string URL, never a dict."""
    from app.utils.isbn import _merge_metadata_gaps

    gb = {"Title": "Ósmy grzech", "Authors": ["Piotr Górski"]}
    ol = {
        "Title": "Ósmy grzech",
        "cover": {
            "small": "https://covers.openlibrary.org/b/id/15223041-S.jpg",
            "medium": "https://covers.openlibrary.org/b/id/15223041-M.jpg",
            "large": "https://covers.openlibrary.org/b/id/15223041-L.jpg",
        },
    }
    merged = _merge_metadata_gaps(gb, ol, "google_books", "open_library")
    assert isinstance(merged["cover_url"], str)
    assert merged["cover_url"] == "https://covers.openlibrary.org/b/id/15223041-L.jpg"


def test_make_session_zero_retries_disables_urllib3_retry():
    """Passing max_retries=0 mounts HTTPAdapter with max_retries.total == 0."""
    from app.utils.isbn import _make_session

    sess = _make_session(max_retries=0)
    adapter = sess.get_adapter("https://openlibrary.org")
    assert adapter.max_retries.total == 0


def test_optional_gap_fill_uses_zero_retries_and_skips_when_budget_low():
    """Optional Open Library gap-filling uses max_retries=0 and skips when remaining budget < 1.0s."""
    gb_partial = ISBNProviderOutcome(
        status=ISBNProviderOutcomeStatus.SUCCESS,
        metadata={"Title": "Partial Book", "Authors": ["Author A"]},
        provider="google_books",
    )
    ol_timeout = ISBNProviderOutcome(
        status=ISBNProviderOutcomeStatus.TRANSIENT_FAILURE,
        provider="open_library",
        error_detail="ReadTimeoutError",
    )

    with (
        patch("app.utils.isbn._lookup_google_books_outcome", return_value=gb_partial),
        patch("app.utils.isbn._lookup_open_library_outcome", return_value=ol_timeout) as mock_ol,
    ):
        result = fetch_isbn_metadata("9780553380163", max_duration=6.0)

    assert result is not None
    assert result["Title"] == "Partial Book"
    mock_ol.assert_called_once()
    assert mock_ol.call_args.kwargs.get("max_retries") == 0

    # When remaining budget is below _MIN_ENRICHMENT_BUDGET (1.0s), skip enrichment completely
    with (
        patch("app.utils.isbn._lookup_google_books_outcome", return_value=gb_partial),
        patch("app.utils.isbn._lookup_open_library_outcome") as mock_ol_skipped,
    ):
        result_fast = fetch_isbn_metadata("9780553380163", max_duration=0.5)

    assert result_fast is not None
    mock_ol_skipped.assert_not_called()


def test_polish_isbn_reserves_viable_bn_read_timeout():
    """Polish ISBN fallbacks cap Open Library and reserve >= 1.5s read timeout for Biblioteka Narodowa."""
    gb_none = ISBNProviderOutcome(status=ISBNProviderOutcomeStatus.NO_RESULT, provider="google_books")
    ol_none = ISBNProviderOutcome(status=ISBNProviderOutcomeStatus.NO_RESULT, provider="open_library")
    bn_ok = ISBNProviderOutcome(
        status=ISBNProviderOutcomeStatus.SUCCESS,
        metadata={"Title": "Cięcie", "Authors": ["Jo Nesbø"], "Source": "Biblioteka Narodowa"},
        provider="biblioteka_narodowa",
    )

    with (
        patch("app.utils.isbn._lookup_google_books_outcome", return_value=gb_none),
        patch("app.utils.isbn._lookup_open_library_outcome", return_value=ol_none) as mock_ol,
        patch("app.utils.isbn._lookup_biblioteka_narodowa_outcome", return_value=bn_ok) as mock_bn,
    ):
        result = fetch_isbn_metadata("9788327170255", max_duration=6.0)

    assert result is not None
    assert result["Title"] == "Cięcie"
    assert mock_ol.call_args.kwargs.get("max_retries") == 0
    bn_timeout = mock_bn.call_args.kwargs.get("timeout")
    assert isinstance(bn_timeout, tuple)
    assert bn_timeout[1] >= 1.5


def test_fetch_isbn_metadata_respects_monotonic_clock_budget_exhaustion():
    """Advancing monotonic clock exhausts remaining budget cleanly and prevents runaway Open Library retries."""
    gb_none = ISBNProviderOutcome(status=ISBNProviderOutcomeStatus.TRANSIENT_FAILURE, provider="google_books", error_detail="timeout")
    # Simulated monotonic clock: 0.0 on deadline init, then 6.5 after Google Books (exceeds 6.0s deadline)
    clock_ticks = iter([0.0, 6.5, 6.6, 6.7, 6.8])

    with (
        patch("app.utils.isbn.time.monotonic", side_effect=lambda: next(clock_ticks, 7.0)),
        patch("app.utils.isbn._lookup_google_books_outcome", return_value=gb_none),
        patch("app.utils.isbn._lookup_open_library_outcome") as mock_ol,
    ):
        result = fetch_isbn_metadata("9780553380163", max_duration=6.0)

    assert result is None
    mock_ol.assert_not_called()
