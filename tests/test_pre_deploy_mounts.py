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


def test_prepare_deploy_mounts_skips_symlinked_mount_directories(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify symlinked writable and key mount directories are never modified."""
    calls: list[list[str]] = []

    def fake_run(cmd: list[str], **_kwargs: object) -> MagicMock:
        calls.append(cmd)
        result = MagicMock()
        result.returncode = 0
        return result

    monkeypatch.setattr("scripts.pre_deploy_mounts.platform.system", lambda: "Linux")
    monkeypatch.setattr("scripts.pre_deploy_mounts.shutil.which", lambda cmd: "/usr/bin/setfacl" if cmd == "setfacl" else None)
    monkeypatch.setattr("scripts.pre_deploy_mounts.subprocess.run", fake_run)

    outside_covers = tmp_path.parent / f"{tmp_path.name}_outside_covers"
    outside_keys = tmp_path.parent / f"{tmp_path.name}_outside_keys"
    outside_covers.mkdir(parents=True, exist_ok=True)
    outside_keys.mkdir(parents=True, exist_ok=True)
    os.chmod(outside_covers, 0o700)
    os.chmod(outside_keys, 0o700)

    deploy_dir = tmp_path / "deploy"
    (deploy_dir / "app" / "static").mkdir(parents=True, exist_ok=True)
    (deploy_dir / "data").mkdir(parents=True, exist_ok=True)
    (deploy_dir / "app" / "static" / "covers").symlink_to(outside_covers)
    (deploy_dir / "data" / "keys").symlink_to(outside_keys)

    try:
        ret = prepare_deploy_mounts(deploy_dir)
        assert ret == 0
        assert outside_covers.stat().st_mode & 0o777 == 0o700
        assert outside_keys.stat().st_mode & 0o777 == 0o700
        assert not any(c[-1] in (str(deploy_dir / "app" / "static" / "covers"), str(outside_covers)) for c in calls)
        assert not any(c[-1] in (str(deploy_dir / "data" / "keys"), str(outside_keys)) for c in calls)
    finally:
        for leftover in (outside_covers, outside_keys):
            if leftover.exists():
                leftover.rmdir()


def test_prepare_deploy_mounts_setfacl_failure_falls_back_to_sticky_1777(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """When setfacl fails at runtime (e.g. noacl FS) or raises OSError, fall back to sticky 1777 with warning."""
    monkeypatch.setattr("scripts.pre_deploy_mounts.platform.system", lambda: "Linux")
    monkeypatch.setattr("scripts.pre_deploy_mounts.shutil.which", lambda cmd: "/usr/bin/setfacl" if cmd == "setfacl" else None)

    def fail_run(_cmd: list[str], **_kwargs: object) -> MagicMock:
        result = MagicMock()
        result.returncode = 1
        return result

    monkeypatch.setattr("scripts.pre_deploy_mounts.subprocess.run", fail_run)
    fed_keys = tmp_path / "data" / "federation_keys"
    fed_keys.mkdir(parents=True, exist_ok=True)
    pem_file = fed_keys / "actor.pem"
    pem_file.write_text("MOCK_KEY\n", encoding="utf-8")
    os.chmod(pem_file, 0o644)

    ret = prepare_deploy_mounts(tmp_path)
    captured = capsys.readouterr()
    assert ret == 0
    assert "'setfacl' failed" in captured.err
    assert (tmp_path / "app/static/covers").stat().st_mode & 0o1777 == 0o1777
    assert (tmp_path / "app/static/feedback_screenshots").stat().st_mode & 0o1777 == 0o1777
    assert fed_keys.stat().st_mode & 0o1777 == 0o1777
    assert pem_file.stat().st_mode & 0o777 == 0o600

    # Also cover OSError raised when launching setfacl
    def raise_oserror(_cmd: list[str], **_kwargs: object) -> MagicMock:
        raise OSError("Exec format error")

    monkeypatch.setattr("scripts.pre_deploy_mounts.subprocess.run", raise_oserror)
    ret2 = prepare_deploy_mounts(tmp_path)
    captured2 = capsys.readouterr()
    assert ret2 == 0
    assert "Failed executing setfacl" in captured2.err
    assert (tmp_path / "app/static/covers").stat().st_mode & 0o1777 == 0o1777


def test_prepare_deploy_mounts_warns_on_third_party_owned_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Third-party-owned directories warn cleanly without crashing or running setfacl/chmod."""
    monkeypatch.setattr("scripts.pre_deploy_mounts.platform.system", lambda: "Linux")
    monkeypatch.setattr("scripts.pre_deploy_mounts.shutil.which", lambda cmd: "/usr/bin/setfacl" if cmd == "setfacl" else None)

    target_dir = tmp_path / "app" / "static" / "feedback_screenshots"
    target_dir.mkdir(parents=True, exist_ok=True)
    os.chmod(target_dir, 0o750)
    keys_dir = tmp_path / "data" / "keys"
    keys_dir.mkdir(parents=True, exist_ok=True)
    foreign_pem = keys_dir / "foreign.pem"
    foreign_pem.write_text("MOCK_KEY\n", encoding="utf-8")
    os.chmod(foreign_pem, 0o640)

    calls: list[list[str]] = []

    def fake_run(cmd: list[str], **_kwargs: object) -> MagicMock:
        calls.append(cmd)
        result = MagicMock()
        result.returncode = 0
        return result

    original_stat = Path.stat

    def fake_stat(self: Path, *, follow_symlinks: bool = True) -> os.stat_result:
        st = original_stat(self, follow_symlinks=follow_symlinks)
        if self in (target_dir, foreign_pem):
            return os.stat_result(
                (st.st_mode, st.st_ino, st.st_dev, st.st_nlink, 65534, st.st_gid, st.st_size, st.st_atime, st.st_mtime, st.st_ctime)
            )
        return st

    monkeypatch.setattr("scripts.pre_deploy_mounts.subprocess.run", fake_run)
    monkeypatch.setattr(Path, "stat", fake_stat)

    ret = prepare_deploy_mounts(tmp_path)
    captured = capsys.readouterr()
    assert ret == 0
    assert "owned by UID 65534" in captured.err
    assert "sudo chown -R" in captured.err
    assert "feedback_screenshots" in captured.err
    assert target_dir.stat().st_mode & 0o777 == 0o750
    assert foreign_pem.stat().st_mode & 0o777 == 0o640
    assert not any("feedback_screenshots" in " ".join(c) for c in calls)
    assert not any("foreign.pem" in " ".join(c) for c in calls)


def test_prepare_deploy_mounts_skips_app_uid_owned_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Directories already owned by UID 10001 are left untouched with no warnings."""
    monkeypatch.setattr("scripts.pre_deploy_mounts.platform.system", lambda: "Linux")
    monkeypatch.setattr("scripts.pre_deploy_mounts.shutil.which", lambda cmd: "/usr/bin/setfacl" if cmd == "setfacl" else None)

    covers_dir = tmp_path / "app" / "static" / "covers"
    covers_dir.mkdir(parents=True, exist_ok=True)
    os.chmod(covers_dir, 0o750)

    calls: list[list[str]] = []

    def fake_run(cmd: list[str], **_kwargs: object) -> MagicMock:
        calls.append(cmd)
        result = MagicMock()
        result.returncode = 0
        return result

    original_stat = Path.stat

    def fake_stat(self: Path, *, follow_symlinks: bool = True) -> os.stat_result:
        st = original_stat(self, follow_symlinks=follow_symlinks)
        if self == covers_dir:
            return os.stat_result(
                (st.st_mode, st.st_ino, st.st_dev, st.st_nlink, 10001, st.st_gid, st.st_size, st.st_atime, st.st_mtime, st.st_ctime)
            )
        return st

    monkeypatch.setattr("scripts.pre_deploy_mounts.subprocess.run", fake_run)
    monkeypatch.setattr(Path, "stat", fake_stat)

    ret = prepare_deploy_mounts(tmp_path)
    captured = capsys.readouterr()
    assert ret == 0
    assert "covers" not in captured.err
    assert covers_dir.stat().st_mode & 0o777 == 0o750
    assert not any(c[-1] == str(covers_dir) for c in calls)


def test_prepare_deploy_mounts_root_chowns_without_setfacl(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """When running as root (UID 0), chown writable and key dirs to 10001:10001 and enforce modes without setfacl."""
    chown_calls: list[tuple[Path, int, int]] = []
    run_calls: list[list[str]] = []

    def fake_chown(path: os.PathLike[str] | str, uid: int, gid: int) -> None:
        chown_calls.append((Path(path), uid, gid))

    def fake_run(cmd: list[str], **_kwargs: object) -> MagicMock:
        run_calls.append(cmd)
        result = MagicMock()
        result.returncode = 0
        return result

    monkeypatch.setattr("scripts.pre_deploy_mounts.platform.system", lambda: "Linux")
    monkeypatch.setattr("scripts.pre_deploy_mounts.os.geteuid", lambda: 0)
    monkeypatch.setattr("scripts.pre_deploy_mounts.shutil.which", lambda cmd: "/usr/bin/setfacl" if cmd == "setfacl" else None)
    monkeypatch.setattr("scripts.pre_deploy_mounts.os.chown", fake_chown)
    monkeypatch.setattr("scripts.pre_deploy_mounts.subprocess.run", fake_run)

    keys_dir = tmp_path / "data" / "keys"
    fed_keys_dir = tmp_path / "data" / "federation_keys"
    keys_dir.mkdir(parents=True, exist_ok=True)
    fed_keys_dir.mkdir(parents=True, exist_ok=True)
    pem_file = keys_dir / "server.pem"
    pem_file.write_text("MOCK_KEY\n", encoding="utf-8")
    os.chmod(pem_file, 0o644)

    ret = prepare_deploy_mounts(tmp_path)
    assert ret == 0
    assert (tmp_path / "app/static/covers", 10001, 10001) in chown_calls
    assert (tmp_path / "app/static/feedback_screenshots", 10001, 10001) in chown_calls
    assert (keys_dir, 10001, 10001) in chown_calls
    assert (fed_keys_dir, 10001, 10001) in chown_calls
    assert (tmp_path / "app/static/covers").stat().st_mode & 0o777 == 0o755
    assert (tmp_path / "app/static/feedback_screenshots").stat().st_mode & 0o777 == 0o750
    assert keys_dir.stat().st_mode & 0o777 == 0o700
    assert fed_keys_dir.stat().st_mode & 0o777 == 0o700
    assert pem_file.stat().st_mode & 0o777 == 0o600
    assert not run_calls


def test_prepare_deploy_mounts_sets_traversal_under_strict_umask(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """app/static and app/static/uploads stay traversable for UID 10001 under umask 0077."""
    monkeypatch.setattr("scripts.pre_deploy_mounts.platform.system", lambda: "Linux")
    monkeypatch.setattr("scripts.pre_deploy_mounts.shutil.which", lambda _cmd: None)
    old_umask = os.umask(0o077)
    try:
        assert prepare_deploy_mounts(tmp_path) == 0
    finally:
        os.umask(old_umask)

    assert (tmp_path / "app" / "static").stat().st_mode & 0o777 == 0o755
    assert (tmp_path / "app" / "static" / "uploads").stat().st_mode & 0o777 == 0o755


def test_prepare_deploy_mounts_skips_symlinked_pem(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A symlinked *.pem must never be chmod'ed (would change the link target)."""
    monkeypatch.setattr("scripts.pre_deploy_mounts.platform.system", lambda: "Linux")
    monkeypatch.setattr("scripts.pre_deploy_mounts.shutil.which", lambda _cmd: None)
    keys_dir = tmp_path / "data" / "keys"
    keys_dir.mkdir(parents=True)
    os.chmod(keys_dir, 0o700)
    outside = tmp_path / "outside_secret.txt"
    outside.write_text("x", encoding="utf-8")
    os.chmod(outside, 0o644)
    (keys_dir / "linked.pem").symlink_to(outside)

    assert prepare_deploy_mounts(tmp_path) == 0
    assert outside.stat().st_mode & 0o777 == 0o644


def test_ownership_hint_shell_quotes_paths(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """The sudo chown remediation hint quotes paths containing spaces without patching Path.stat globally."""
    from scripts import pre_deploy_mounts as mod

    spaced = tmp_path / "dir with space"
    spaced.mkdir()

    class _FakeForeignDir:
        def __str__(self) -> str:
            return str(spaced)

        def is_symlink(self) -> bool:
            return False

        def is_dir(self) -> bool:
            return True

        def stat(self) -> MagicMock:
            return MagicMock(st_uid=65534)

    mod._ensure_writable_dir_perms(
        _FakeForeignDir(),  # type: ignore[arg-type]
        0o750,
        is_linux=True,
        host_uid=os.getuid() + 1,
        setfacl_bin=None,
        warned_no_acl=[False],
    )
    err = capsys.readouterr().err
    assert "sudo chown -R" in err
    assert f"'{spaced}'" in err


def test_prepare_deploy_mounts_sets_traversal_under_umask_027(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """app/static and app/static/uploads remain traversable for UID 10001 under umask 0027."""
    monkeypatch.setattr("scripts.pre_deploy_mounts.platform.system", lambda: "Linux")
    monkeypatch.setattr("scripts.pre_deploy_mounts.shutil.which", lambda _cmd: None)
    old_umask = os.umask(0o027)
    try:
        assert prepare_deploy_mounts(tmp_path) == 0
    finally:
        os.umask(old_umask)

    assert (tmp_path / "app" / "static").stat().st_mode & 0o777 == 0o755
    assert (tmp_path / "app" / "static" / "uploads").stat().st_mode & 0o777 == 0o755


def test_prepare_deploy_mounts_uploads_setfacl_branches(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """app/static/uploads uses 0750+rx ACL on success and falls back to 0755 on non-zero or OSError."""
    monkeypatch.setattr("scripts.pre_deploy_mounts.platform.system", lambda: "Linux")
    monkeypatch.setattr("scripts.pre_deploy_mounts.shutil.which", lambda cmd: "/usr/bin/setfacl" if cmd == "setfacl" else None)

    uploads = tmp_path / "app" / "static" / "uploads"

    # Success branch
    def ok_run(_cmd: list[str], **_kwargs: object) -> MagicMock:
        res = MagicMock()
        res.returncode = 0
        return res

    monkeypatch.setattr("scripts.pre_deploy_mounts.subprocess.run", ok_run)
    assert prepare_deploy_mounts(tmp_path) == 0
    assert uploads.stat().st_mode & 0o777 == 0o750

    # Non-zero returncode fallback to 0755
    def fail_run(cmd: list[str], **_kwargs: object) -> MagicMock:
        res = MagicMock()
        res.returncode = 1 if cmd[-1] == str(uploads) else 0
        return res

    monkeypatch.setattr("scripts.pre_deploy_mounts.subprocess.run", fail_run)
    assert prepare_deploy_mounts(tmp_path) == 0
    assert uploads.stat().st_mode & 0o777 == 0o755

    # OSError fallback to 0755
    def oserror_run(cmd: list[str], **_kwargs: object) -> MagicMock:
        if cmd[-1] == str(uploads):
            raise OSError("setfacl missing")
        res = MagicMock()
        res.returncode = 0
        return res

    monkeypatch.setattr("scripts.pre_deploy_mounts.subprocess.run", oserror_run)
    assert prepare_deploy_mounts(tmp_path) == 0
    assert uploads.stat().st_mode & 0o777 == 0o755


def test_prepare_deploy_mounts_skips_pem_directory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A directory matching *.pem inside data/keys must not be chmod'ed to 0600."""
    monkeypatch.setattr("scripts.pre_deploy_mounts.platform.system", lambda: "Linux")
    monkeypatch.setattr("scripts.pre_deploy_mounts.shutil.which", lambda _cmd: None)
    pem_dir = tmp_path / "data" / "keys" / "not_a_key.pem"
    pem_dir.mkdir(parents=True)
    os.chmod(pem_dir, 0o755)

    assert prepare_deploy_mounts(tmp_path) == 0
    assert pem_dir.stat().st_mode & 0o777 == 0o755
