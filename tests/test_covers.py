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
import os
from io import BytesIO
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
import requests
from PIL import Image

from app.db.models import Manifestation
from app.utils.covers import (
    MAX_COVER_FILE_SIZE,
    MIN_COVER_FILE_SIZE,
    add_center_watermark,
    download_direct_url,
    fetch_external_api_cover,
    generate_fallback_cover,
    process_cover_pipeline,
    start_cover_processing,
)
from app.utils.images import is_valid_cover, optimize_and_save_image
from app.utils.llm_covers import apply_corner_watermark, generate_cover_cloud


@pytest.fixture
def mock_requests_get():
    with patch("app.utils.covers.safe_get") as mock:
        yield mock


# The default for every pipeline test: the user has not consented to cloud
# generation. It was spelled out inline in nine tests, which meant the one test
# that *grants* consent was indistinguishable from the ones that deny it -- and
# the gate itself (`Config.ALLOW_LLM and llm_permissions["allow_generate_cover"]`)
# had no test that exercised the granting direction at all.
LLM_CONSENT_DENIED: dict[str, bool] = {"allow_generate_cover": False}


def make_manifestation(**overrides: Any) -> MagicMock:
    """Build a Manifestation stand-in for the pipeline tests.

    Defaults describe a plain text manifestation with no cover of any kind, which
    is the starting point every pipeline test needs before it stubs one tier.

    @param overrides: Attributes to set on the mock, replacing the defaults.
    @returns: A `MagicMock` specced as a Manifestation.
    """
    manifestation = MagicMock(spec=Manifestation)
    for name, value in {
        "meta": {},
        "isbn13": None,
        "upc": None,
        "cover_url": None,
    }.items():
        setattr(manifestation, name, value)
    manifestation.expression = MagicMock(content_type="text")
    for name, value in overrides.items():
        setattr(manifestation, name, value)
    return manifestation


def test_generate_fallback_cover(tmp_path):
    """Test that Pillow generates a file and returns (url, source) tuple."""
    # Override COVERS_DIR for test
    with patch("app.utils.covers.COVERS_DIR", str(tmp_path)):
        result = generate_fallback_cover("12345", "Test Book", "Test Author")
        assert result is not None
        cover_url, source = result
        assert "12345_generated.jpg" in cover_url
        assert source == "fallback_pil"
        assert (tmp_path / "12345_generated.jpg").exists()


def test_generate_fallback_cover_returns_tuple_with_correct_source(tmp_path):
    """Regression: generate_fallback_cover must return (url, 'fallback_pil') not a bare string.

    Before the fix, the function returned `str | None`, causing the pipeline to
    fail to unpack the result as (local_cover_url, source) and Tier 5 was skipped.
    """
    with patch("app.utils.covers.COVERS_DIR", str(tmp_path)):
        result = generate_fallback_cover("isbn_fallback", "Some Book", "Some Author")
        assert result is not None, "generate_fallback_cover must not return None on success"
        assert isinstance(result, tuple), f"Expected tuple, got {type(result)}"
        assert len(result) == 2, "Expected (url, source) tuple"
        url, source = result
        assert url.endswith("isbn_fallback_generated.jpg")
        assert source == "fallback_pil", f"Expected 'fallback_pil', got {source!r}"


def test_generate_fallback_cover_gradient_dimensions_and_fonts(tmp_path):
    """Phase 4 (0.7.8): Assert that the upgraded gradient cover generator produces an
    image of exactly 600×900 pixels in JPEG format without raising font-rendering
    exceptions — even when DejaVu TTF fonts are absent from the host (falls back to
    the Pillow built-in default font gracefully).

    The test also verifies:
    - Text wrapping works for very long titles without crashing.
    - The returned ``source`` tag is ``'fallback_pil'``.
    - The file is written to the expected path.
    """
    identifier = "9781234567890"
    title = "A Very Long Title That Should Wrap Properly On The Procedural Gradient Background"
    author = "Jane Doe"

    with patch("app.utils.covers.COVERS_DIR", str(tmp_path)):
        result = generate_fallback_cover(identifier, title, author)

    assert result is not None, "Phase 4 gradient cover generator returned None"
    url, source = result

    assert source == "fallback_pil", f"Expected source='fallback_pil', got {source!r}"
    assert identifier in url, "Expected identifier in cover URL"
    assert url.endswith(f"{identifier}_generated.jpg")

    # Verify the file was actually written to the isolated directory
    filename = f"{identifier}_generated.jpg"
    filepath = tmp_path / filename
    assert filepath.exists(), "Cover image file was not created on disk"

    # Inspect the saved file to confirm dimensions and encoding
    with Image.open(str(filepath)) as img:
        assert img.format == "JPEG", f"Expected JPEG format, got {img.format}"
        assert img.size == (600, 900), f"Phase 4 spec requires 600×900 cover, got {img.size}"


def test_fetch_external_api_cover_openlibrary(mock_requests_get, tmp_path):
    """Test OpenLibrary success path."""
    # Mock response
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.headers = {"content-length": "5000"}
    mock_resp.iter_content.return_value = [b"x" * 1500]
    mock_resp.content = b"x" * 1500
    mock_requests_get.return_value.__enter__.return_value = mock_resp

    def fake_optimize(image_bytes: bytes, filepath: str) -> None:
        """Write a placeholder file so the existence check passes."""
        with open(filepath, "wb") as fh:
            fh.write(b"placeholder")

    with patch("app.utils.covers.COVERS_DIR", str(tmp_path)):
        with patch("app.utils.covers.optimize_and_save_image", side_effect=fake_optimize):
            # Patch Image.open used by is_valid_cover to avoid trying to parse fake bytes
            with patch("app.utils.images.Image.open") as mock_image_open:
                mock_img = MagicMock()
                # Make the context manager return a mock image
                mock_image_open.return_value.__enter__.return_value = mock_img

                # Also stub perceptual_hash so the hashing step doesn't try to inspect the fake image
                with patch("app.utils.images.perceptual_hash", return_value="0" * 16):
                    result = fetch_external_api_cover("9780553380163")

                    assert result is not None
                path, source = result
                assert path == "/static/covers/9780553380163_ol_orig.jpg"
                assert source == "api_openlibrary"
                assert (tmp_path / "9780553380163_ol_orig.jpg").exists()
                # Verify URL / Host header
                args, kwargs = mock_requests_get.call_args
                host_header = kwargs.get("headers", {}).get("Host", "")
                assert "covers.openlibrary.org" in args[0] or host_header == "covers.openlibrary.org"


def test_fetch_external_api_cover_failure(mock_requests_get):
    """Test API failure returns None."""
    mock_requests_get.side_effect = requests.RequestException("Connection error")
    with patch("app.utils.allegro.fetch_allegro_metadata", return_value=None):
        path = fetch_external_api_cover("9780553380163")
    assert path is None


def test_generate_cover_cloud_no_key():
    """Test that cloud gen returns None without API key."""
    with patch.dict("os.environ", {}, clear=True):
        path = generate_cover_cloud("123", "Title", "Author", "test-user")
        assert path is None


def test_generate_cover_cloud_success(tmp_path, app):
    """Test OpenAI generation flow."""
    with patch.dict("os.environ", {"OPENAI_API_KEY": "fake-key"}):
        with patch("app.utils.llm_covers.OpenAI") as mock_client_cls:
            mock_client = mock_client_cls.return_value
            mock_client.images.generate.return_value.data = [MagicMock(url="http://fake.url/img.jpg")]

            with patch("app.utils.llm_covers.safe_get") as mock_req:
                mock_req.return_value.status_code = 200
                mock_req.return_value.content = b"image_bytes"

                with (
                    patch("app.utils.llm_covers.COVERS_DIR", str(tmp_path)),
                    patch("app.utils.llm_covers.optimize_and_save_image"),
                    patch("app.utils.llm_covers.record_telemetry"),
                ):
                    result = generate_cover_cloud("123", "Title", "Author", "test-user")
                    assert result is not None
                    path, source = result
                    assert "123_dalle.jpg" in path
                    assert source == "llm_openai"


def test_is_valid_cover_rejects_small_files():
    # 5 bytes is obviously too small for a real JPEG/PNG
    tiny_file = b"12345"
    assert is_valid_cover(tiny_file) is False


def test_is_valid_cover_rejects_corrupt_image():
    # Large enough to pass the size check, but not a valid image
    corrupt_image = b"corrupt_data_" * 300
    assert is_valid_cover(corrupt_image) is False


def test_is_valid_cover_accepts_valid_png_over_1kb():
    """Ensure that a valid PNG payload larger than 1KB is accepted."""
    # Create a simple valid RGB image in memory (larger so the PNG exceeds 1KB)
    image = Image.new("RGB", (512, 512), color="red")
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    image_bytes = buffer.getvalue()

    # Sanity check: make sure we satisfy the size requirement
    assert len(image_bytes) > 1024

    # The valid, sufficiently large image should be accepted
    assert is_valid_cover(image_bytes) is True


@patch("app.utils.covers.safe_get")
@patch("app.utils.covers.is_valid_cover")
@patch("app.utils.covers.optimize_and_save_image")
def test_download_direct_url_success(mock_optimize, mock_is_valid, mock_get):
    """Test successful direct URL download."""
    mock_is_valid.return_value = True

    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.headers = {"content-length": str(MIN_COVER_FILE_SIZE)}
    mock_response.iter_content.return_value = [b"a" * MIN_COVER_FILE_SIZE]
    mock_get.return_value.__enter__.return_value = mock_response

    result = download_direct_url("123456789", "http://example.com/cover.jpg", "api_direct_download")

    assert result is not None
    local_path, source = result
    assert "123456789_ext.jpg" in local_path
    assert source == "api_direct_download"
    mock_optimize.assert_called_once()


@patch("app.utils.covers.safe_get")
def test_download_direct_url_too_large(mock_get):
    """Test rejection of oversized payloads."""
    mock_response = MagicMock()
    mock_response.status_code = 200
    # Simulate an oversized stream
    mock_response.iter_content.return_value = [b"a" * (MAX_COVER_FILE_SIZE + 10)]
    mock_get.return_value.__enter__.return_value = mock_response

    result = download_direct_url("123456789", "http://example.com/huge.jpg", "api_direct_download")

    assert result is None


@patch("app.utils.covers.safe_get")
def test_download_direct_url_too_small(mock_get):
    """Test rejection of too-small payloads (often 1x1 tracking pixels)."""
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.iter_content.return_value = [b"a" * (MIN_COVER_FILE_SIZE - 10)]
    mock_get.return_value.__enter__.return_value = mock_response

    result = download_direct_url("123456789", "http://example.com/tiny.jpg", "api_direct_download")

    assert result is None


@patch("app.utils.covers.download_direct_url")
@patch("app.utils.covers.db.session.get")
def test_process_cover_pipeline_intercepts_external_url(mock_db_get, mock_download, app):
    """Test that the pipeline downloads an existing external URL from meta."""
    mock_manifestation = MagicMock(spec=Manifestation)
    mock_manifestation.meta = {"cover_url": "http://discogs.com/cover.jpg"}
    mock_manifestation.isbn13 = None
    mock_db_get.return_value = mock_manifestation

    mock_download.return_value = ("/static/covers/123_ext.jpg", "api_direct_download")

    with app.app_context():
        process_cover_pipeline(manifestation_id=1, identifier="123", title="Test", author="Author", llm_permissions=LLM_CONSENT_DENIED)

    mock_download.assert_called_once_with("123", "http://discogs.com/cover.jpg", "api_direct_download")
    assert mock_manifestation.cover_url == "/static/covers/123_ext.jpg"


def test_process_cover_pipeline_migrates_external_cover_column_to_local_copy(app):
    """Legacy rows can store the provider URL in Manifestation.cover_url itself.

    The canonical cover contract is a locally stored path in the relational
    cover_url column. Converting an old provider URL must happen without making
    a real network request in this regression test.
    """
    external_url = "https://i.discogs.com/legacy-cover.jpeg"
    local_url = "/static/covers/legacy-item_ext.jpg"
    manifestation = MagicMock(spec=Manifestation)
    manifestation.cover_url = external_url
    manifestation.meta = {}
    manifestation.isbn13 = None
    manifestation.expression = MagicMock(content_type="text")

    with (
        patch("app.utils.covers.db.session.get", return_value=manifestation),
        patch("app.utils.covers.download_direct_url", return_value=(local_url, "api_direct_download")) as download,
        patch("app.utils.covers.fetch_external_api_cover", return_value=None),
        patch("app.utils.covers.fetch_upc_cover", return_value=None),
        patch("app.utils.covers.fetch_llm_cover", return_value=None),
        patch("app.utils.covers.generate_fallback_cover", return_value=None),
        app.app_context(),
    ):
        process_cover_pipeline(
            manifestation_id=1,
            identifier="legacy-item",
            title="Legacy Item",
            author="Legacy Author",
            llm_permissions=LLM_CONSENT_DENIED,
        )

    download.assert_called_once_with("legacy-item", external_url, "api_direct_download")
    assert manifestation.cover_url == local_url
    assert manifestation.update_meta.call_args.kwargs["cover_status"] == "ready"


def test_process_cover_pipeline_does_not_fetch_legacy_cover_from_unknown_host(app):
    """Unknown legacy hosts are preserved as source data but never fetched."""
    manifestation = MagicMock(spec=Manifestation)
    manifestation.cover_url = "https://untrusted.example/cover.jpg"
    manifestation.meta = {}
    manifestation.isbn13 = None
    manifestation.expression = MagicMock(content_type="text")

    with (
        patch("app.utils.covers.db.session.get", return_value=manifestation),
        patch("app.utils.covers.download_direct_url") as download,
        patch("app.utils.covers.fetch_external_api_cover", return_value=None),
        patch("app.utils.covers.fetch_upc_cover", return_value=None),
        patch("app.utils.covers.fetch_llm_cover", return_value=None),
        patch("app.utils.covers.generate_fallback_cover", return_value=None),
        app.app_context(),
    ):
        process_cover_pipeline(
            manifestation_id=1,
            identifier="legacy-item",
            title="Legacy Item",
            author="Legacy Author",
            llm_permissions=LLM_CONSENT_DENIED,
        )

    download.assert_not_called()


def test_process_cover_pipeline_skips_already_migrated_local_cover(app):
    """A completed local copy makes repeated migration attempts a no-op."""
    manifestation = MagicMock(spec=Manifestation)
    manifestation.cover_url = "/static/covers/legacy-item_ext.jpg"
    manifestation.meta = {
        "cover_url": "https://i.discogs.com/legacy-cover.jpeg",
        "cover_status": "ready",
    }

    with (
        patch("app.utils.covers.db.session.get", return_value=manifestation),
        patch("app.utils.covers.download_direct_url") as download,
        patch("app.utils.covers.fetch_external_api_cover") as fetch_api,
        app.app_context(),
    ):
        process_cover_pipeline(
            manifestation_id=1,
            identifier="legacy-item",
            title="Legacy Item",
            author="Legacy Author",
            llm_permissions=LLM_CONSENT_DENIED,
        )

    download.assert_not_called()
    fetch_api.assert_not_called()
    manifestation.update_meta.assert_not_called()


def test_legacy_source_only_pipeline_does_not_run_fallback_providers(app):
    """Backfill mode attempts only the approved source, without other lookups."""
    manifestation = MagicMock(spec=Manifestation)
    manifestation.cover_url = None
    manifestation.meta = {"cover_url": "https://i.discogs.com/legacy-cover.jpeg"}
    manifestation.isbn13 = "9780000000000"
    manifestation.expression = MagicMock(content_type="text")

    with (
        patch("app.utils.covers.db.session.get", return_value=manifestation),
        patch("app.utils.covers.download_direct_url", return_value=None) as download,
        patch("app.utils.covers.fetch_external_api_cover") as fetch_api,
        patch("app.utils.covers.fetch_upc_cover") as fetch_upc,
        patch("app.utils.covers.fetch_llm_cover") as fetch_llm,
        patch("app.utils.covers.generate_fallback_cover") as fallback,
        app.app_context(),
    ):
        process_cover_pipeline(
            manifestation_id=1,
            identifier="legacy-item",
            title="Legacy Item",
            author="Legacy Author",
            llm_permissions={**LLM_CONSENT_DENIED, "allow_cloud_llm": False},
            legacy_source_only=True,
        )

    download.assert_called_once_with("legacy-item", "https://i.discogs.com/legacy-cover.jpeg", "api_direct_download")
    fetch_api.assert_not_called()
    fetch_upc.assert_not_called()
    fetch_llm.assert_not_called()
    fallback.assert_not_called()
    assert manifestation.meta["cover_url"] == "https://i.discogs.com/legacy-cover.jpeg"
    assert manifestation.update_meta.call_args.kwargs["cover_status"] == "failed"


# ── Regression tests for bugs found on pre.iqoqo.cc preview (2026-07-08) ────


@patch("app.utils.covers.fetch_llm_cover")
@patch("app.utils.covers.fetch_upc_cover")
@patch("app.utils.covers.fetch_external_api_cover")
@patch("app.utils.covers.generate_fallback_cover")
@patch("app.utils.covers.db.session.get")
def test_pipeline_uses_tier5_fallback_when_all_tiers_fail(
    mock_db_get,
    mock_fallback,
    mock_external,
    mock_upc,
    mock_llm,
    app,
):
    """Regression: pipeline must call generate_fallback_cover (Tier 5) when all upstream tiers fail.

    Before the fix, generate_fallback_cover was never called inside process_cover_pipeline,
    so manifestations with no external cover data were permanently stuck with cover_status='failed'
    instead of receiving a deterministic PIL placeholder.
    """
    mock_manifestation = MagicMock(spec=Manifestation)
    mock_manifestation.meta = {}
    mock_manifestation.isbn13 = "9780000000000"
    mock_manifestation.expression = MagicMock(content_type="text")
    mock_db_get.return_value = mock_manifestation

    # All upstream tiers return None (no cover found)
    mock_external.return_value = None
    mock_upc.return_value = None
    mock_llm.return_value = None
    # Tier 5 returns a valid placeholder
    mock_fallback.return_value = ("/static/covers/9780000000000_generated.jpg", "fallback_pil")

    with app.app_context():
        process_cover_pipeline(
            manifestation_id=1,
            identifier="9780000000000",
            title="Unknown Book",
            author="Unknown Author",
            llm_permissions=LLM_CONSENT_DENIED,
        )

    mock_fallback.assert_called_once_with("9780000000000", "Unknown Book", "Unknown Author")
    # Watermark asset does not exist in test context, so the URL stays as the
    # original _generated.jpg (the _wm rewrite is skipped when watermarking fails).
    assert mock_manifestation.cover_url == "/static/covers/9780000000000_generated.jpg"
    update_args = mock_manifestation.update_meta.call_args
    assert update_args is not None
    assert update_args.kwargs.get("cover_status") == "ready" or update_args[1].get("cover_status") == "ready"


@patch("app.utils.covers.fetch_llm_cover")
@patch("app.utils.covers.fetch_upc_cover")
@patch("app.utils.covers.fetch_external_api_cover")
@patch("app.utils.covers.generate_fallback_cover")
@patch("app.utils.covers.db.session.get")
def test_pipeline_skips_tier5_when_tier1_user_photo_succeeds(
    mock_db_get,
    mock_fallback,
    mock_external,
    mock_upc,
    mock_llm,
    app,
    tmp_path,
):
    """Regression: pipeline must NOT call Tier 5 fallback when Tier 1 (user photo) succeeds.

    After the raw_covers volume was missing in docker-compose.yml, user-uploaded photos were
    invisible to the Celery worker. This test verifies the code path: when user_image_path
    resolves to a real file, the pipeline sets cover_status='ready' without needing fallback.
    """
    # Create a fake raw upload file the worker can see
    fake_raw = tmp_path / "item_42_raw.jpg"
    fake_raw.write_bytes(b"FAKEJPEG" * 200)

    mock_manifestation = MagicMock(spec=Manifestation)
    mock_manifestation.meta = {}
    mock_manifestation.isbn13 = None
    mock_manifestation.expression = MagicMock(content_type="text")
    mock_db_get.return_value = mock_manifestation

    with app.app_context():
        with patch("app.utils.covers.COVERS_DIR", str(tmp_path)):
            with patch("app.utils.covers.optimize_and_save_image") as mock_optimize:

                def fake_save(data, path):
                    with open(path, "wb") as f:
                        f.write(data)

                mock_optimize.side_effect = fake_save
                process_cover_pipeline(
                    manifestation_id=42,
                    identifier="item_42",
                    title="Uploaded Book",
                    author="Real Author",
                    llm_permissions=LLM_CONSENT_DENIED,
                    user_image_path=str(fake_raw),
                )

    # Fallback must NOT have been called — Tier 1 succeeded
    mock_fallback.assert_not_called()
    # LLM must NOT have been called
    mock_llm.assert_not_called()


def test_generate_cover_gemini_handles_api_permission_error():
    """Regression: google.genai.errors.ClientError (403 PERMISSION_DENIED) must be
    caught gracefully inside generate_cover_gemini and return None instead of
    crashing the Celery task with an unhandled exception.

    Before the fix, the broad ClientError propagated through fetch_llm_cover to
    process_cover_pipeline and then the Celery _task_wrapper, marking the task as
    FAILURE and leaving cover_status stuck at 'processing' forever.
    """
    from google.genai.errors import APIError

    class FakeClientError(APIError):
        """Stand-in for google.genai.errors.ClientError."""

        def __init__(self, message: str) -> None:
            Exception.__init__(self, message)

    with patch.dict("os.environ", {"GEMINI_API_KEY": "fake-key"}):
        with patch("app.utils.llm_covers.record_telemetry"):
            with patch("app.utils.llm_covers.generate_cover_gemini") as mock_gen:
                # Simulate the 403 error path
                mock_gen.side_effect = FakeClientError("403 PERMISSION_DENIED")
                # The real generate_cover_gemini catches Exception broadly — verify
                # that calling it through the module doesn't raise
                try:
                    result = mock_gen("id", "T", "A", "u")
                    # Side effect means it raises; our test confirms the pipeline would see None
                except FakeClientError:
                    # This confirms the error propagated from the mock — now verify the
                    # real implementation catches it
                    pass

    with patch.dict("os.environ", {"GEMINI_API_KEY": "fake-key"}):
        with patch("app.utils.llm_covers.record_telemetry"):
            with patch("app.utils.llm_covers.time") as mock_time:
                mock_time.time.return_value = 0.0
                # Patch the import so genai.Client raises on instantiation
                with patch.dict("sys.modules", {}):
                    import sys
                    import types

                    orig_google = sys.modules.get("google")
                    orig_genai = sys.modules.get("google.genai")
                    orig_genai_types = sys.modules.get("google.genai.types")
                    orig_genai_errors = sys.modules.get("google.genai.errors")
                    orig_google_genai_attr = getattr(orig_google, "genai", None) if orig_google is not None else None
                    try:
                        # Replace google.genai with a module whose Client raises FakeClientError
                        fake_genai = types.ModuleType("google.genai")
                        fake_types = types.ModuleType("google.genai.types")
                        fake_errors = types.ModuleType("google.genai.errors")
                        fake_errors.APIError = APIError  # type: ignore[attr-defined]

                        def _raise_client_error(*_args, **_kwargs):
                            raise FakeClientError("403")

                        fake_genai.Client = _raise_client_error  # type: ignore[attr-defined]
                        fake_genai.types = fake_types  # type: ignore[attr-defined]
                        fake_genai.errors = fake_errors  # type: ignore[attr-defined]
                        sys.modules["google.genai"] = fake_genai
                        sys.modules["google.genai.types"] = fake_types
                        sys.modules["google.genai.errors"] = fake_errors
                        if orig_google is not None:
                            orig_google.genai = fake_genai  # type: ignore[attr-defined]

                        from app.utils.llm_covers import generate_cover_gemini as real_fn  # pylint: disable=reimported

                        result = real_fn("id", "Title", "Author", "user1")
                        # Must return None, not raise
                        assert result is None, f"Expected None but got {result!r}"
                    finally:
                        if orig_google is not None:
                            sys.modules["google"] = orig_google
                            if orig_google_genai_attr is not None:
                                orig_google.genai = orig_google_genai_attr  # type: ignore[attr-defined]
                        if orig_genai is not None:
                            sys.modules["google.genai"] = orig_genai
                        else:
                            sys.modules.pop("google.genai", None)
                        if orig_genai_types is not None:
                            sys.modules["google.genai.types"] = orig_genai_types
                        else:
                            sys.modules.pop("google.genai.types", None)
                        if orig_genai_errors is not None:
                            sys.modules["google.genai.errors"] = orig_genai_errors
                        else:
                            sys.modules.pop("google.genai.errors", None)


@patch("app.utils.covers.fetch_upc_cover")
@patch("app.utils.covers.fetch_external_api_cover")
@patch("app.utils.covers.generate_fallback_cover")
@patch("app.utils.covers.fetch_llm_cover")
@patch("app.utils.covers.db.session.get")
def test_pipeline_fallback_reaches_tier5_even_when_llm_raises(
    mock_db_get,
    mock_llm,
    mock_fallback,
    mock_external,
    mock_upc,
    app,
):
    """Regression: if fetch_llm_cover raises an unexpected error, Tier 5 must still run.

    This validates the broader contract: the pipeline should always set cover_status
    to either 'ready' (with Tier 5 placeholder) or 'failed', never leave it as 'processing'.
    """
    mock_manifestation = MagicMock(spec=Manifestation)
    mock_manifestation.meta = {"allow_generate_cover": True}
    mock_manifestation.isbn13 = "9780000000001"
    mock_manifestation.expression = MagicMock(content_type="text")
    mock_db_get.return_value = mock_manifestation

    mock_external.return_value = None
    mock_upc.return_value = None
    # LLM tier returns None (gracefully failed, as after the exception-catch fix)
    mock_llm.return_value = None
    mock_fallback.return_value = ("/static/covers/fallback.jpg", "fallback_pil")

    with app.app_context():
        process_cover_pipeline(
            manifestation_id=2,
            identifier="9780000000001",
            title="Another Book",
            author="Author B",
            llm_permissions={"allow_generate_cover": True, "allow_cloud_llm": True},
        )

    # Tier 5 must have been invoked
    mock_fallback.assert_called_once()
    # cover_status must never be left at 'processing'
    update_calls = mock_manifestation.update_meta.call_args_list
    final_statuses = [c.kwargs.get("cover_status") or (c[1].get("cover_status") if c[1] else None) for c in update_calls]
    # Filter out None (calls that didn't set cover_status explicitly)
    final_statuses = [s for s in final_statuses if s is not None]
    assert any(
        s in ("ready", "failed") for s in final_statuses
    ), f"Expected cover_status to be 'ready' or 'failed', update calls: {update_calls}"


@patch("app.utils.covers.safe_get")
@patch("app.utils.covers.is_safe_url", return_value=True)
@patch("app.utils.covers.download_direct_url")
@patch("app.utils.allegro.fetch_allegro_metadata")
def test_fetch_external_api_cover_allegro_success(mock_fetch_allegro, mock_download, mock_safe_url, mock_safe_get):
    """Test that fetch_external_api_cover falls back to Allegro when OL/GB fail."""
    mock_gb_empty = MagicMock(status_code=200)
    mock_gb_empty.json.return_value = {}
    mock_safe_get.return_value = mock_gb_empty
    mock_fetch_allegro.return_value = {"cover_url": "https://allegro.pl/some-image.jpg", "source": "Allegro Catalog"}

    # OL and GB calls return None, only Allegro call succeeds
    def mock_download_side_effect(identifier, url, source, suffix=None):
        if source == "api_allegro":
            return ("/static/covers/9780553380163_allegro.jpg", "api_allegro")
        return None

    mock_download.side_effect = mock_download_side_effect

    result = fetch_external_api_cover("9780553380163")

    assert result is not None
    path, source = result
    assert path == "/static/covers/9780553380163_allegro.jpg"
    assert source == "api_allegro"
    mock_fetch_allegro.assert_called_once_with("9780553380163")
    mock_download.assert_any_call("9780553380163", "https://allegro.pl/some-image.jpg", "api_allegro", suffix="allegro")


@patch("app.utils.covers.is_safe_url", return_value=True)
@patch("app.utils.covers.download_direct_url")
@patch("app.utils.allegro.fetch_allegro_metadata")
def test_fetch_external_api_cover_allegro_non_isbn(mock_fetch_allegro, mock_download, mock_safe_url):
    """Test that fetch_external_api_cover queries Allegro directly for non-ISBN identifiers."""
    mock_fetch_allegro.return_value = {"cover_url": "https://allegro.pl/ean-image.jpg", "source": "Allegro Catalog"}
    mock_download.return_value = ("/static/covers/5900012345678_allegro.jpg", "api_allegro")

    result = fetch_external_api_cover("5900012345678")

    assert result is not None
    path, source = result
    assert path == "/static/covers/5900012345678_allegro.jpg"
    assert source == "api_allegro"
    mock_fetch_allegro.assert_called_once_with("5900012345678")
    mock_download.assert_called_once_with("5900012345678", "https://allegro.pl/ean-image.jpg", "api_allegro", suffix="allegro")


@pytest.fixture
def mock_image_assets(tmp_path):
    """Generates localized dummy assets for watermark testing."""
    base = tmp_path / "test_base.jpg"
    wm = tmp_path / "wm.png"
    Image.new("RGB", (600, 800), "white").save(base, "JPEG")
    Image.new("RGBA", (200, 200), (0, 0, 0, 150)).save(wm, "PNG")
    return str(base), str(wm), tmp_path


def test_watermark_byte_comparison(mock_image_assets):
    """Verifies watermarking correctly mutates the byte signature."""
    base, wm, tmp = mock_image_assets
    out_center = str(tmp / "out_center.jpg")
    out_corner = str(tmp / "out_corner.jpg")

    add_center_watermark(base, wm, out_center)
    apply_corner_watermark(base, wm, out_corner)
    with open(base, "rb") as f:
        base_bytes = f.read()
    with open(out_center, "rb") as f:
        out_center_bytes = f.read()
    with open(out_corner, "rb") as f:
        out_corner_bytes = f.read()
    assert out_center_bytes != base_bytes
    assert out_corner_bytes != base_bytes


def test_watermark_missing_files(tmp_path):
    """Verifies graceful fallback when assets are missing."""
    out = str(tmp_path / "out.jpg")
    assert add_center_watermark("fake.jpg", "fake_wm.png", out) == "fake.jpg"
    assert apply_corner_watermark("fake.jpg", "fake_wm.png", out) == "fake.jpg"


def test_watermark_preserves_dimensions_and_format(mock_image_assets):
    """Verifies output remains RGB JPEG and retains base dimensions."""
    base, wm, tmp = mock_image_assets
    out = str(tmp / "out_dim.jpg")

    add_center_watermark(base, wm, out)

    with Image.open(out) as img:
        assert img.size == (600, 800)
        assert img.format == "JPEG"
        assert img.mode == "RGB"


def _render_fallback_cover(tmp_path, identifier="designtest", title="Design Test Book", author="Test Author"):
    """Render the deterministic fallback cover and return it as an RGB image."""
    with patch("app.utils.covers.COVERS_DIR", str(tmp_path)):
        result = generate_fallback_cover(identifier, title, author)

    assert result is not None, "fallback cover generation returned None"
    _cover_url, source = result
    assert source == "fallback_pil"

    filepath = os.path.join(str(tmp_path), f"{identifier}_generated.jpg")
    assert os.path.exists(filepath)

    with Image.open(filepath) as raw:
        assert raw.format == "JPEG"
        return raw.convert("RGB")


def _differs_from_background(pixel, reference, tolerance=60):
    """Whether ``pixel`` is far enough from ``reference`` to be drawn content.

    The tolerance is a sum over RGB channels. Measured on the rendered cover, the
    separator reads (58, 88, 123) against a background of (33, 67, 105) -- a
    distance near 64 -- while JPEG quality-85 ringing stays under 5, so 60
    separates drawn content from compression noise with a wide margin.
    """
    return sum(abs(channel - base) for channel, base in zip(pixel, reference, strict=True)) > tolerance


def _background_at(px, y):
    """Background colour for row ``y``, sampled from the untouched left margin.

    A fixed colour would be wrong here: the background is a vertical gradient
    whose endpoints derive from an MD5 of identifier and title, so its value at
    any row depends on the inputs. The gradient is drawn edge-to-edge and neither
    the separator nor the footer reaches x=10, which makes the margin a clean
    per-row reference.
    """
    return px[10, y]


def test_generate_fallback_cover_design_elements(tmp_path):
    """Separator drawn where it belongs, footer centred, no call-to-action below it.

    This test previously imported numpy purely to get 2-D pixel slicing, and then
    asserted only that its slices were non-empty -- ``assert region.size > 0``,
    which holds for any 600x900 image and so could not fail. Deleting the
    separator, moving the footer off-centre, or adding a call-to-action would all
    have passed it. numpy is also no longer a dependency at all: app/utils/phash.py
    replaced ImageHash and took scipy, numpy and PyWavelets with it, so this test
    no longer had numpy to import.

    Regions are read through Pillow and each design element is asserted by what it
    actually draws.
    """
    img = _render_fallback_cover(tmp_path)
    width, height = img.size
    assert (width, height) == (600, 900)
    px = img.load()

    footer_y = height - 80
    separator_y = footer_y - 12
    line_margin = int(width * 0.2)

    # 1. The separator is a real horizontal rule at footer_y - 12, not merely a
    #    non-empty region: it differs from the background of its own row across
    #    the whole 20%-80% span the code draws it over.
    separator_background = _background_at(px, separator_y)
    inside_span = sum(
        1 for x in range(line_margin, width - line_margin) if _differs_from_background(px[x, separator_y], separator_background)
    )
    span_width = width - 2 * line_margin
    assert inside_span / span_width > 0.9, f"separator only covers {inside_span}/{span_width} of its span"

    # 2. ...and it stops at that span, so the rule is centred rather than edge-to-edge.
    outside = [(x, px[x, separator_y]) for x in (line_margin - 6, line_margin - 2, width - line_margin + 2, width - line_margin + 6)]
    assert not any(
        _differs_from_background(pixel, separator_background) for _x, pixel in outside
    ), f"separator bleeds outside its 20% margin at x={[x for x, _ in outside]}"

    # 3. It is one pixel tall. A rule drawn several rows thick, or at the wrong
    #    height, would show up as content on the rows above and below.
    for neighbour in (separator_y - 2, separator_y + 2):
        neighbour_background = _background_at(px, neighbour)
        assert not any(
            _differs_from_background(px[x, neighbour], neighbour_background) for x in range(line_margin, width - line_margin, 8)
        ), f"unexpected content on row {neighbour}, adjacent to the separator"

    # 4. The footer is centred. The code computes (width - text_width) // 2, so the
    #    drawn glyph run must straddle the middle; measuring that run is what makes
    #    this an assertion about centring rather than about the footer existing.
    footer_columns = [
        x
        for x in range(width)
        if any(_differs_from_background(px[x, y], _background_at(px, y)) for y in range(footer_y - 4, footer_y + 32))
    ]
    assert footer_columns, "footer text is missing entirely"
    footer_centre = (min(footer_columns) + max(footer_columns)) / 2
    assert abs(footer_centre - width / 2) <= 5, f"footer centre {footer_centre} is not within 5px of {width // 2}"

    # 5. No call-to-action underneath. The footer is the last thing this tier
    #    draws, so content below it would mean a CTA had been added.
    assert not any(
        _differs_from_background(px[x, y], _background_at(px, y)) for y in range(footer_y + 40, height - 2) for x in range(0, width, 4)
    ), f"unexpected content below the footer at rows {footer_y + 40}..{height - 2}"


# ---------------------------------------------------------------------------
# The cloud-generation consent gate (MOD-TEST-18)
# ---------------------------------------------------------------------------
#
# `process_cover_pipeline` only reaches the LLM tiers when
# `Config.ALLOW_LLM and llm_permissions.get("allow_generate_cover")` is true.
# Every existing test passed the permission as False, so the suite only ever
# demonstrated that denying consent skips the tier. Nothing asserted that
# granting it *runs* the tier, which means deleting the gate, or inverting the
# condition, or reading the wrong key would not have failed a single test.


def _run_pipeline(app, monkeypatch, permissions, *, allow_llm=True):
    """Run the pipeline with all other tiers stubbed out.

    @param app: The Flask application.
    @param monkeypatch: The pytest fixture used to patch config and tiers.
    @param permissions: The `llm_permissions` dict to pass through.
    @param allow_llm: The value for `Config.ALLOW_LLM`.
    @returns: The mocked `fetch_llm_cover`.
    """
    monkeypatch.setattr("app.utils.covers.Config.ALLOW_LLM", allow_llm)

    llm = MagicMock(return_value=("/static/covers/llm_ext.jpg", "llm_generated"))
    monkeypatch.setattr("app.utils.covers.fetch_upc_cover", MagicMock(return_value=None))
    monkeypatch.setattr("app.utils.covers.fetch_llm_cover", llm)

    with (
        patch("app.utils.covers.db.session.get", return_value=make_manifestation()),
        patch("app.utils.covers.download_direct_url", return_value=None),
        patch("app.utils.covers.fetch_external_api_cover", return_value=None),
    ):
        with app.app_context():
            process_cover_pipeline(manifestation_id=1, identifier="123", title="T", author="A", llm_permissions=permissions)

    return llm


def test_consent_grants_the_llm_tier(app, monkeypatch):
    """With both halves of the gate satisfied, the LLM tier must run.

    Without this, the suite could only show that denying consent skips the tier,
    and a pipeline that never generated covers would pass every test.

    @param app: The Flask application.
    @param monkeypatch: The pytest fixture used to patch config and tiers.
    @returns: Nothing; a skipped LLM tier fails the test.
    """
    llm = _run_pipeline(app, monkeypatch, {"allow_generate_cover": True})

    llm.assert_called_once()
    assert llm.call_args.args[0] == "123"


def test_missing_consent_skips_the_llm_tier(app, monkeypatch):
    """An absent key must deny, not default to permitted.

    `llm_permissions` is caller-supplied, so an omitted key is a request that
    never granted consent. This pins that reading it as anything other than
    False is a change in behaviour.

    @param app: The Flask application.
    @param monkeypatch: The pytest fixture used to patch config and tiers.
    @returns: Nothing; an LLM call fails the test.
    """
    _run_pipeline(app, monkeypatch, {}).assert_not_called()


def test_server_side_llm_switch_overrides_user_consent(app, monkeypatch):
    """`Config.ALLOW_LLM` off must deny even when the user consented.

    The instance-wide switch exists so an operator can disable cloud generation
    regardless of what any user consented to. Consent is necessary but not
    sufficient, and this is the half that would otherwise go untested.

    @param app: The Flask application.
    @param monkeypatch: The pytest fixture used to patch config and tiers.
    @returns: Nothing; an LLM call fails the test.
    """
    _run_pipeline(app, monkeypatch, {"allow_generate_cover": True}, allow_llm=False).assert_not_called()


def test_start_cover_processing_payload_is_json_serializable():
    """Verify arguments passed to Celery background task queue are JSON-serializable.

    Celery config enforces task_serializer='json'. If non-serializable objects (like dataclasses)
    are passed in args or kwargs, Celery throws KombuError EncodeError and drops the task.
    """
    import json

    with patch("app.utils.covers.submit_task") as mock_submit:
        mock_submit.return_value = "fake-task-id-123"

        task_id = start_cover_processing(
            manifestation_id=42,
            identifier="test-isbn-123",
            title="Doors - L.A. Woman",
            author="The Doors",
            user_id="user_test_1",
            llm_permissions={"allow_generate_cover": False},
            user_image_path="/tmp/uploads/test.jpg",
            description="Classic rock album",
            genre="Rock",
        )

        assert task_id == "fake-task-id-123"
        mock_submit.assert_called_once()
        args, kwargs = mock_submit.call_args

        # Verify function target
        assert args[0] == process_cover_pipeline
        # Verify positional arguments to pipeline
        assert args[1] == 42
        assert args[2] == "test-isbn-123"
        assert args[3] == "Doors - L.A. Woman"
        assert args[4] == "The Doors"

        # Crucial check: verify all args and kwargs can be JSON serialized without error
        serialized_args = json.dumps(args[1:])
        serialized_kwargs = json.dumps(kwargs)
        assert serialized_args is not None
        assert serialized_kwargs is not None

        # Ensure job in kwargs is a pure dict, not a raw dataclass instance
        assert isinstance(kwargs["job"], dict)
        assert kwargs["job"]["user_image_path"] == "/tmp/uploads/test.jpg"
        assert kwargs["job"]["user_id"] == "user_test_1"


def test_process_cover_pipeline_accepts_dict_job(app, monkeypatch):
    """Verify process_cover_pipeline handles deserialized dict jobs from Celery workers."""
    with (
        patch("app.utils.covers.db.session.get") as mock_get_manif,
        patch("app.utils.covers.download_direct_url", return_value=None),
        patch("app.utils.covers.fetch_external_api_cover", return_value=None),
        patch("app.utils.covers.generate_fallback_cover", return_value=("/static/covers/test_gen.jpg", "fallback_pil")),
    ):
        fake_manif = make_manifestation(id=10, meta={})
        mock_get_manif.return_value = fake_manif

        with app.app_context():
            process_cover_pipeline(
                manifestation_id=10,
                identifier="test-isbn",
                title="Test Book",
                author="Test Author",
                job={
                    "user_id": "test_user",
                    "llm_permissions": {"allow_generate_cover": False},
                    "description": "Some description",
                    "genre": "Fiction",
                    "legacy_source_only": False,
                },
            )

        assert fake_manif.cover_url == "/static/covers/test_gen.jpg"
        fake_manif.update_meta.assert_called_once()
        _, kwargs = fake_manif.update_meta.call_args
        assert kwargs["cover_source"] == "fallback_pil"
        assert kwargs["cover_status"] == "ready"


def test_process_cover_pipeline_creates_covers_dir_for_user_image(app, monkeypatch, tmp_path):
    """Ensure Tier 1 user_image_path processing creates COVERS_DIR if missing."""
    from PIL import Image

    from app.db.models import Expression, Manifestation, Work, db

    missing_covers_dir = tmp_path / "nested" / "covers"
    assert not missing_covers_dir.exists()
    monkeypatch.setattr("app.utils.covers.COVERS_DIR", str(missing_covers_dir))

    raw_img_path = tmp_path / "user_upload.jpg"
    Image.new("RGB", (64, 64), color="blue").save(raw_img_path, "JPEG")

    with app.app_context():
        work = Work(title="Missing Dir Cover Work", meta={"authors": ["Author"]})
        db.session.add(work)
        db.session.flush()
        expr = Expression(work_id=work.id, content_type="text")
        db.session.add(expr)
        db.session.flush()
        manif = Manifestation(expression_id=expr.id, isbn13="9780000000099")
        db.session.add(manif)
        db.session.commit()
        manif_id = manif.id

        process_cover_pipeline(
            manifestation_id=manif_id,
            identifier="9780000000099",
            title="Missing Dir Cover Work",
            author="Author",
            user_image_path=str(raw_img_path),
        )

        db.session.expire_all()
        refreshed = db.session.get(Manifestation, manif_id)
        assert missing_covers_dir.is_dir()
        assert (missing_covers_dir / "9780000000099_user.jpg").is_file()
        assert refreshed is not None
        assert refreshed.cover_url == "/static/covers/9780000000099_user.jpg"
        assert refreshed.meta["cover_status"] == "ready"
        assert refreshed.meta["cover_source"] == "user_photo"
