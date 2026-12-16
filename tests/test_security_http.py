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
from unittest.mock import Mock, patch

import defusedxml
import pytest
import requests

from app.utils.bgg import fetch_bgg_metadata
from app.utils.http_client import SSRFError, is_ip_blocked, safe_get, safe_post, validate_local_service_url


def test_safe_get_http_timeout() -> None:
    """Verify safe_get properly passes and handles underlying HTTP timeouts."""
    with patch("requests.Session.get") as mock_get, patch("app.utils.http_client._resolve_with_timeout") as mock_resolve:
        mock_resolve.return_value = [[None, None, None, None, ["93.184.216.34"]]]
        mock_get.side_effect = requests.exceptions.Timeout("HTTP connection timed out")

        with pytest.raises(requests.exceptions.Timeout):
            safe_get("http://example.com", timeout=0.001)


def test_bgg_xxe_prevention() -> None:
    """Verify BGG parser correctly blocks XXE without successful exploitation."""
    xxe_payload = b'<?xml version="1.0"?><!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]><root>&xxe;</root>'

    with patch("requests.get") as mock_get:
        mock_response = Mock()
        mock_response.content = xxe_payload
        mock_response.text = xxe_payload.decode("utf-8")
        mock_response.raise_for_status = Mock()
        mock_get.return_value = mock_response

        try:
            result = fetch_bgg_metadata("Catan")
            assert result is None
        except defusedxml.DefusedXmlException:
            pass


def test_is_ip_blocked_unwraps_ipv4_mapped_and_blocks_cgnat_unspecified_multicast_reserved(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """IPv4-mapped metadata, CGNAT, unspecified, multicast, and reserved IPs remain blocked even with loopback allowed."""
    monkeypatch.setenv("FEDERATION_ALLOW_LOOPBACK", "true")
    for blocked_ip in (
        "::ffff:169.254.169.254",
        "100.64.0.1",
        "0.0.0.0",
        "::",
        "224.0.0.1",
        "240.0.0.1",
    ):
        assert is_ip_blocked(blocked_ip) is True
    # IPv4-mapped loopback is allowed only when FEDERATION_ALLOW_LOOPBACK=true
    assert is_ip_blocked("::ffff:127.0.0.1") is False


def test_safe_get_trust_env_false_session_close_and_cross_origin_header_strip() -> None:
    """safe_get disables env proxies, closes its Session, and strips sensitive headers across origins."""
    mock_redirect = Mock()
    mock_redirect.is_redirect = True
    mock_redirect.headers = {"location": "https://other.example/final"}

    mock_final = Mock()
    mock_final.is_redirect = False
    mock_final.status_code = 200

    seen_trust_env: list[bool] = []
    responses = [mock_redirect, mock_final]

    def spy_get(self_sess, url, **kwargs):
        seen_trust_env.append(self_sess.trust_env)
        return responses[len(seen_trust_env) - 1]

    with (
        patch("app.utils.http_client._resolve_with_timeout", return_value=[[None, None, None, None, ["93.184.216.34"]]]),
        patch("requests.Session.get", new=spy_get),
        patch("requests.Session.close") as mock_close,
    ):
        call_headers_log: list[dict[str, str]] = []
        orig_spy = spy_get

        def recording_spy(self_sess, url, **kwargs):
            call_headers_log.append(dict(kwargs.get("headers") or {}))
            return orig_spy(self_sess, url, **kwargs)

        with patch("requests.Session.get", new=recording_spy):
            resp = safe_get(
                "http://example.com/start",
                headers={
                    "Authorization": "Bearer secret",
                    "Cookie": "sid=123",
                    "Signature": "sig-val",
                    "User-Agent": "iqoqo-test",
                },
            )
        assert resp is mock_final
        assert seen_trust_env == [False, False]
        assert mock_close.called
        hop2_headers = call_headers_log[1]
        assert "Authorization" not in hop2_headers
        assert "Cookie" not in hop2_headers
        assert "Signature" not in hop2_headers
        assert "Host" not in hop2_headers
        assert hop2_headers.get("User-Agent") == "iqoqo-test"


def test_safe_post_302_switches_to_get_without_body() -> None:
    """safe_post switches to GET without body/json/Content-Type/Authorization on HTTP 302 redirects."""
    mock_redirect = Mock()
    mock_redirect.is_redirect = True
    mock_redirect.status_code = 302
    mock_redirect.headers = {"location": "https://other.example/after"}

    mock_final = Mock()
    mock_final.is_redirect = False
    mock_final.status_code = 200

    with (
        patch("app.utils.http_client._resolve_with_timeout", return_value=[[None, None, None, None, ["93.184.216.34"]]]),
        patch("requests.Session.post", return_value=mock_redirect) as mock_post,
        patch("requests.Session.get", return_value=mock_final) as mock_get,
    ):
        resp = safe_post(
            "https://example.com/submit",
            json={"secret": "payload"},
            headers={"Authorization": "Bearer topsecret", "Content-Type": "application/json"},
        )
        assert resp is mock_final
        mock_post.assert_called_once()
        mock_get.assert_called_once()
        hop2_headers = mock_get.call_args.kwargs["headers"]
        assert "Authorization" not in hop2_headers
        assert "Content-Type" not in hop2_headers


def test_validate_local_service_url_blocks_dns_metadata_allows_rfc1918() -> None:
    """validate_local_service_url allows loopback/RFC1918 LAN IPs and blocks metadata resolved via DNS."""
    assert validate_local_service_url("http://127.0.0.1:11434", "OLLAMA_URL") == "http://127.0.0.1:11434"
    assert validate_local_service_url("http://192.168.1.50:11434/", "OLLAMA_URL") == "http://192.168.1.50:11434"

    with patch(
        "app.utils.http_client._resolve_with_timeout",
        return_value=[[None, None, None, None, ["169.254.169.254"]]],
    ):
        with pytest.raises(ValueError, match="must not target"):
            validate_local_service_url("http://rebind-meta.local:11434", "OLLAMA_URL")


def test_llm_covers_save_image_sanitization_and_traversal(tmp_path) -> None:
    """save_image sanitizes traversal filenames inside COVERS_DIR and rejects empty components."""
    from app.utils.llm_covers import save_image

    with patch("app.utils.llm_covers.COVERS_DIR", str(tmp_path)), patch("app.utils.llm_covers.optimize_and_save_image") as spy_save:
        save_image(b"bytes", "../../evil", "dalle")
        saved_path = spy_save.call_args.args[1]
        assert saved_path.startswith(str(tmp_path.resolve()))
        assert ".." not in saved_path

        with pytest.raises(ValueError, match="Invalid cover image"):
            save_image(b"bytes", "..", "dalle")
