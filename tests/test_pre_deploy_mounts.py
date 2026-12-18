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
"""Tests for scripts/pre_deploy_mounts.py permission and mount guards."""

from __future__ import annotations

import os
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from scripts.pre_deploy_mounts import DIRECTORY_MOUNTS, WRITABLE_MOUNTS, prepare_deploy_mounts


def test_directory_and_writable_mounts_include_feedback_screenshots() -> None:
    """Verify app/static/feedback_screenshots is prepared and treated as writable."""
    assert "app/static/feedback_screenshots" in DIRECTORY_MOUNTS
    assert "app/static/feedback_screenshots" in WRITABLE_MOUNTS
    assert "app/static/uploads/raw_covers" in DIRECTORY_MOUNTS
    assert "app/static/uploads/raw_covers" in WRITABLE_MOUNTS


def test_prepare_deploy_mounts_enforces_key_permissions_without_setfacl(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Without setfacl, writable dirs and data/keys fall back to sticky 1777 and *.pem stay 0600."""
    monkeypatch.setattr("scripts.pre_deploy_mounts.platform.system", lambda: "Linux")
    monkeypatch.setattr("scripts.pre_deploy_mounts.shutil.which", lambda _cmd: None)

    keys_dir = tmp_path / "data" / "keys"
    keys_dir.mkdir(parents=True, exist_ok=True)
    os.chmod(keys_dir, 0o700)

    pem_file = keys_dir / "actor_private_key.pem"
    pem_file.write_text("-----BEGIN RSA PRIVATE KEY-----\nMIIE...\n", encoding="utf-8")
    os.chmod(pem_file, 0o666)

    env_file = tmp_path / ".env"
    env_file.write_text("SECRET_KEY=test-secret\n", encoding="utf-8")
    os.chmod(env_file, 0o644)

    ret = prepare_deploy_mounts(tmp_path)
    assert ret == 0

    assert keys_dir.stat().st_mode & 0o1777 == 0o1777
    assert (tmp_path / "app/static/feedback_screenshots").stat().st_mode & 0o1777 == 0o1777
    assert pem_file.stat().st_mode & 0o777 == 0o600
    assert env_file.stat().st_mode & 0o777 == 0o600

    for rel_dir in DIRECTORY_MOUNTS:
        target = tmp_path / rel_dir
        assert target.exists()
        assert target.is_dir()


def test_prepare_deploy_mounts_prefers_setfacl_on_linux(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """On Linux with setfacl available, apply base modes before POSIX ACLs for UID 10001."""
    calls: list[list[str]] = []

    def fake_run(cmd: list[str], **_kwargs: object) -> MagicMock:
        calls.append(cmd)
        result = MagicMock()
        result.returncode = 0
        return result

    monkeypatch.setattr("scripts.pre_deploy_mounts.platform.system", lambda: "Linux")
    monkeypatch.setattr("scripts.pre_deploy_mounts.shutil.which", lambda cmd: "/usr/bin/setfacl" if cmd == "setfacl" else None)
    monkeypatch.setattr("scripts.pre_deploy_mounts.subprocess.run", fake_run)

    keys_dir = tmp_path / "data" / "keys"
    keys_dir.mkdir(parents=True, exist_ok=True)
    pem_file = keys_dir / "server.pem"
    pem_file.write_text("MOCK_KEY\n", encoding="utf-8")

    ret = prepare_deploy_mounts(tmp_path)
    assert ret == 0

    assert (tmp_path / "app/static/covers").stat().st_mode & 0o777 == 0o755
    assert (tmp_path / "app/static/feedback_screenshots").stat().st_mode & 0o777 == 0o750
    assert keys_dir.stat().st_mode & 0o777 == 0o700
    assert pem_file.stat().st_mode & 0o777 == 0o600
    assert any("u:10001:rwx,d:u:10001:rwx" in " ".join(c) and "covers" in " ".join(c) for c in calls)
    assert any("u:10001:rwx,d:u:10001:rwx" in " ".join(c) and "feedback_screenshots" in " ".join(c) for c in calls)
    assert any("u:10001:rw,m::rw" in " ".join(c) and "server.pem" in " ".join(c) for c in calls)


def test_prepare_deploy_mounts_repairs_allegro_token_directory(tmp_path: Path) -> None:
    """Verify empty .allegro_token.json directory is replaced with 0600 regular file."""
    token_dir = tmp_path / ".allegro_token.json"
    token_dir.mkdir(parents=True, exist_ok=True)

    ret = prepare_deploy_mounts(tmp_path)
    assert ret == 0

    assert token_dir.is_file()
    assert token_dir.stat().st_mode & 0o777 == 0o600
    assert token_dir.read_text(encoding="utf-8") == "{}\n"


def test_prepare_deploy_mounts_rejects_non_empty_allegro_directory(tmp_path: Path) -> None:
    """Verify non-empty .allegro_token.json directory triggers an error code."""
    token_dir = tmp_path / ".allegro_token.json"
    token_dir.mkdir(parents=True, exist_ok=True)
    (token_dir / "stray.txt").write_text("corrupted", encoding="utf-8")

    ret = prepare_deploy_mounts(tmp_path)
    assert ret != 0
