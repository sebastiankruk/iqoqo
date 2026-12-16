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
"""Tests for scripts/validate_nginx_example.py."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

from scripts import validate_nginx_example as vne


def test_render_substitutes_known_and_reports_unknown() -> None:
    """render() replaces known placeholders and flags unknown ones."""
    rendered, unknown = vne.render("server_name ${SERVER_NAME}; proxy_pass http://${API_UPSTREAM}:${MY_UNKNOWN};")
    assert "iqoqo.example.com" in rendered
    assert "UNRESOLVED_MY_UNKNOWN" in rendered
    assert unknown == ["MY_UNKNOWN"]


def test_strip_comments_preserves_quoted_hashes_and_blank_comments() -> None:
    """strip_comments() blanks out # comments outside quotes while preserving # inside quotes."""
    src = 'add_header Content-Security-Policy "default-src #self"; # server_tokens off\nlisten 80;'
    stripped = vne.strip_comments(src)
    assert '"default-src #self"' in stripped
    assert "server_tokens off" not in stripped
    assert "listen 80;" in stripped


def test_check_structure_validates_directives_braces_and_nested_upstream() -> None:
    """check_structure() reports missing directives, unbalanced braces, and upstream inside server."""
    rendered, unknown = vne.render(vne.EXAMPLE.read_text())
    assert unknown == []
    assert vne.check_structure(rendered) == []

    broken_braces = rendered + "\n}"
    issues = vne.check_structure(broken_braces)
    assert any("unbalanced braces" in msg for msg in issues)

    nested_upstream = rendered + "\nserver {\n  upstream bad { server 127.0.0.1:5000; }\n}"
    issues_upstream = vne.check_structure(nested_upstream)
    assert any("upstream" in msg for msg in issues_upstream)


def test_wrap_as_http_conf_includes_http_block() -> None:
    """wrap_as_http_conf() wraps rendered snippet inside events + http blocks."""
    wrapped = vne.wrap_as_http_conf("server { listen 80; }")
    assert "events {" in wrapped
    assert "http {" in wrapped
    assert "server { listen 80; }" in wrapped


def test_main_handles_missing_file_unknown_placeholder_and_no_docker(tmp_path: Path, monkeypatch) -> None:
    """main() handles missing config, unknown placeholder, and --no-docker fallback cleanly."""
    # Missing file
    monkeypatch.setattr(sys, "argv", ["validate_nginx_example.py", "--config", str(tmp_path / "missing.conf")])
    assert vne.main() == 1

    # Unknown placeholder
    bad_conf = tmp_path / "bad.conf"
    bad_conf.write_text("server_name ${UNKNOWN_VAR};")
    monkeypatch.setattr(sys, "argv", ["validate_nginx_example.py", "--config", str(bad_conf)])
    assert vne.main() == 1

    # --no-docker with mocked absent nginx returns 0 (structural check passes)
    monkeypatch.setattr(sys, "argv", ["validate_nginx_example.py", "--no-docker"])
    with patch("scripts.validate_nginx_example.shutil.which", return_value=None):
        assert vne.main() == 0


def test_main_mocked_local_nginx_success_and_failure(monkeypatch) -> None:
    """main() delegates to validate_with_nginx when local nginx >= MIN_NGINX is present."""
    monkeypatch.setattr(sys, "argv", ["validate_nginx_example.py", "--no-docker"])
    with (
        patch("scripts.validate_nginx_example.shutil.which", side_effect=lambda cmd: "/usr/sbin/nginx" if cmd == "nginx" else None),
        patch("scripts.validate_nginx_example.nginx_version", return_value=(1, 29, 0)),
        patch(
            "scripts.validate_nginx_example.subprocess.run",
            side_effect=[
                MagicMock(returncode=0, stdout="", stderr=""),  # openssl
                MagicMock(returncode=0, stdout="", stderr="syntax is ok"),  # nginx -t
                MagicMock(returncode=0, stdout="", stderr="nginx version: nginx/1.29.0"),  # nginx -v
            ],
        ),
    ):
        assert vne.main() == 0

    with (
        patch("scripts.validate_nginx_example.shutil.which", side_effect=lambda cmd: "/usr/sbin/nginx" if cmd == "nginx" else None),
        patch("scripts.validate_nginx_example.nginx_version", return_value=(1, 29, 0)),
        patch(
            "scripts.validate_nginx_example.subprocess.run",
            side_effect=[
                MagicMock(returncode=0, stdout="", stderr=""),  # openssl
                MagicMock(returncode=1, stdout="", stderr="emerg: invalid directive"),  # nginx -t fail
            ],
        ),
    ):
        assert vne.main() == 1


def test_runtime_nginx_conf_passes_structural_check() -> None:
    """deploy/nginx.conf satisfies runtime structural security and proxy route checks."""
    runtime_conf = (Path(__file__).resolve().parents[1] / "deploy" / "nginx.conf").read_text(encoding="utf-8")
    rendered, unknown = vne.render(runtime_conf)
    assert unknown == []
    assert vne.check_structure(rendered, runtime_mode=True) == []
