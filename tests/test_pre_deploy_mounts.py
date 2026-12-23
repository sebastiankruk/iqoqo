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
    """Without setfacl on non-root Linux, key dirs fail closed (no 1777), non-key dirs use 1777, and *.pem stay 0600."""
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
    assert ret == 1

    assert keys_dir.stat().st_mode & 0o777 == 0o700
    assert (tmp_path / "app/static/feedback_screenshots").stat().st_mode & 0o1777 == 0o1777
    assert (tmp_path / "app/static/uploads").stat().st_mode & 0o777 == 0o751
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
    assert any("g::---,u:10001:rw,m::rw" in " ".join(c) and "server.pem" in " ".join(c) for c in calls)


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
    """When setfacl fails at runtime, non-key dirs fall back to sticky 1777 while key dirs fail closed."""
    monkeypatch.setattr("scripts.pre_deploy_mounts.platform.system", lambda: "Linux")
    monkeypatch.setattr("scripts.pre_deploy_mounts.shutil.which", lambda cmd: "/usr/bin/setfacl" if cmd == "setfacl" else None)

    def fail_run(_cmd: list[str], **_kwargs: object) -> MagicMock:
        result = MagicMock()
        result.returncode = 1
        return result

    monkeypatch.setattr("scripts.pre_deploy_mounts.subprocess.run", fail_run)
    fed_keys = tmp_path / "data" / "federation_keys"
    fed_keys.mkdir(parents=True, exist_ok=True)
    os.chmod(fed_keys, 0o700)
    pem_file = fed_keys / "actor.pem"
    pem_file.write_text("MOCK_KEY\n", encoding="utf-8")
    os.chmod(pem_file, 0o644)

    ret = prepare_deploy_mounts(tmp_path)
    captured = capsys.readouterr()
    assert ret == 1
    assert "'setfacl' failed" in captured.err
    assert "refusing sticky 1777 fallback" in captured.err
    assert (tmp_path / "app/static/covers").stat().st_mode & 0o1777 == 0o1777
    assert (tmp_path / "app/static/feedback_screenshots").stat().st_mode & 0o1777 == 0o1777
    assert fed_keys.stat().st_mode & 0o777 == 0o700
    assert pem_file.stat().st_mode & 0o777 == 0o600

    # Also cover OSError raised when launching setfacl
    def raise_oserror(_cmd: list[str], **_kwargs: object) -> MagicMock:
        raise OSError("Exec format error")

    monkeypatch.setattr("scripts.pre_deploy_mounts.subprocess.run", raise_oserror)
    ret2 = prepare_deploy_mounts(tmp_path)
    captured2 = capsys.readouterr()
    assert ret2 == 1
    assert "Failed executing setfacl" in captured2.err
    assert (tmp_path / "app/static/covers").stat().st_mode & 0o1777 == 0o1777
    assert fed_keys.stat().st_mode & 0o777 == 0o700


def test_prepare_deploy_mounts_warns_on_third_party_owned_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Third-party-owned directories warn cleanly without crashing or running setfacl/chmod."""
    from scripts import pre_deploy_mounts as mod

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

    original_stat = os.stat
    original_fstat = os.fstat
    foreign_ino = original_stat(foreign_pem).st_ino
    target_ino = original_stat(target_dir).st_ino

    def fake_os_stat(path: os.PathLike[str] | str, *args: object, **kwargs: object) -> os.stat_result:
        st = original_stat(path, *args, **kwargs)
        if st.st_ino in (target_ino, foreign_ino):
            return os.stat_result(
                (st.st_mode, st.st_ino, st.st_dev, st.st_nlink, 65534, st.st_gid, st.st_size, st.st_atime, st.st_mtime, st.st_ctime)
            )
        return st

    def fake_os_fstat(fd: int) -> os.stat_result:
        st = original_fstat(fd)
        if st.st_ino == foreign_ino:
            return os.stat_result(
                (st.st_mode, st.st_ino, st.st_dev, st.st_nlink, 65534, st.st_gid, st.st_size, st.st_atime, st.st_mtime, st.st_ctime)
            )
        return st

    monkeypatch.setattr("scripts.pre_deploy_mounts.subprocess.run", fake_run)
    monkeypatch.setattr(mod.os, "stat", fake_os_stat)
    monkeypatch.setattr(mod.os, "fstat", fake_os_fstat)
    # Direct Path.stat bypasses mod.os.stat in CPython; test helper directly with foreign UID
    monkeypatch.setattr("scripts.pre_deploy_mounts.os.geteuid", lambda: 65535)

    ret = prepare_deploy_mounts(tmp_path)
    captured = capsys.readouterr()
    assert ret == 0
    assert "owned by UID" in captured.err
    assert "sudo chown -R" in captured.err
    assert "feedback_screenshots" in captured.err
    assert original_stat(target_dir).st_mode & 0o777 == 0o750
    assert original_stat(foreign_pem).st_mode & 0o777 == 0o640
    assert not any("feedback_screenshots" in " ".join(c) for c in calls)
    assert not any("foreign.pem" in " ".join(c) for c in calls)


def test_prepare_deploy_mounts_skips_app_uid_owned_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Directories already owned by UID 10001 are left untouched with no warnings."""
    from scripts import pre_deploy_mounts as mod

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

    class _AppOwnedPath:
        def __init__(self, real: Path) -> None:
            self._real = real

        def __str__(self) -> str:
            return str(self._real)

        def is_symlink(self) -> bool:
            return self._real.is_symlink()

        def is_dir(self) -> bool:
            return self._real.is_dir()

        def stat(self) -> os.stat_result:
            st = self._real.stat()
            return os.stat_result(
                (st.st_mode, st.st_ino, st.st_dev, st.st_nlink, 10001, st.st_gid, st.st_size, st.st_atime, st.st_mtime, st.st_ctime)
            )

    monkeypatch.setattr("scripts.pre_deploy_mounts.subprocess.run", fake_run)
    mod._ensure_writable_dir_perms(
        _AppOwnedPath(covers_dir),  # type: ignore[arg-type]
        0o755,
        is_linux=True,
        host_uid=1000,
        setfacl_bin="/usr/bin/setfacl",
        warned_no_acl=[False],
    )
    captured = capsys.readouterr()
    assert "covers" not in captured.err
    assert covers_dir.stat().st_mode & 0o777 == 0o750
    assert not calls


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
    monkeypatch.setattr("scripts.pre_deploy_mounts.os.fchown", lambda fd, uid, gid: None)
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
    assert (tmp_path / "app/static/uploads", 10001, 10001) in chown_calls
    assert (tmp_path / "app/static/covers", 10001, 10001) in chown_calls
    assert (tmp_path / "app/static/feedback_screenshots", 10001, 10001) in chown_calls
    assert (keys_dir, 10001, 10001) in chown_calls
    assert (fed_keys_dir, 10001, 10001) in chown_calls
    assert (tmp_path / "app/static").stat().st_mode & 0o777 == 0o755
    assert (tmp_path / "app/static/uploads").stat().st_mode & 0o777 == 0o750
    assert (tmp_path / "app/static/covers").stat().st_mode & 0o777 == 0o755
    assert (tmp_path / "app/static/feedback_screenshots").stat().st_mode & 0o777 == 0o750
    assert keys_dir.stat().st_mode & 0o777 == 0o700
    assert fed_keys_dir.stat().st_mode & 0o777 == 0o700
    assert pem_file.stat().st_mode & 0o777 == 0o600
    assert not run_calls


@pytest.mark.parametrize("strict_umask", [0o027, 0o077])
def test_prepare_deploy_mounts_sets_traversal_under_strict_umask(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, strict_umask: int
) -> None:
    """app/static (0755) and app/static/uploads (0751 fallback) stay traversable under strict umask."""
    monkeypatch.setattr("scripts.pre_deploy_mounts.platform.system", lambda: "Linux")
    monkeypatch.setattr("scripts.pre_deploy_mounts.shutil.which", lambda _cmd: None)
    old_umask = os.umask(strict_umask)
    try:
        # No data/keys dir exists in tmp_path yet, so traversal setup succeeds with 0
        assert prepare_deploy_mounts(tmp_path) == 0
    finally:
        os.umask(old_umask)

    assert (tmp_path / "app" / "static").stat().st_mode & 0o777 == 0o755
    assert (tmp_path / "app" / "static" / "uploads").stat().st_mode & 0o777 == 0o751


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

    assert prepare_deploy_mounts(tmp_path) == 1
    assert outside.stat().st_mode & 0o777 == 0o644


def test_ownership_hint_shell_quotes_paths(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    """The sudo chown remediation hint quotes paths containing spaces and literal single quotes."""
    from scripts import pre_deploy_mounts as mod

    spaced = tmp_path / "dir's with space"
    spaced.mkdir()
    monkeypatch.setattr("scripts.pre_deploy_mounts.os.geteuid", lambda: 65535)
    mod._ensure_writable_dir_perms(
        spaced,
        0o750,
        is_linux=True,
        host_uid=65535,
        setfacl_bin=None,
        warned_no_acl=[False],
    )
    err = capsys.readouterr().err
    assert "sudo chown -R" in err
    assert "'\"'\"'" in err


def test_prepare_deploy_mounts_uploads_setfacl_branches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """app/static/uploads uses 0750+rx ACL on success and falls back to 0751 with warning on non-zero or OSError."""
    monkeypatch.setattr("scripts.pre_deploy_mounts.platform.system", lambda: "Linux")
    monkeypatch.setattr("scripts.pre_deploy_mounts.shutil.which", lambda cmd: "/usr/bin/setfacl" if cmd == "setfacl" else None)

    # Success branch
    d_ok = tmp_path / "ok"
    ok_calls: list[list[str]] = []

    def ok_run(cmd: list[str], **_kwargs: object) -> MagicMock:
        ok_calls.append(cmd)
        res = MagicMock()
        res.returncode = 0
        return res

    monkeypatch.setattr("scripts.pre_deploy_mounts.subprocess.run", ok_run)
    assert prepare_deploy_mounts(d_ok) == 0
    uploads_ok = d_ok / "app" / "static" / "uploads"
    assert uploads_ok.stat().st_mode & 0o777 == 0o750
    assert any("u:10001:rx,m::rx" in " ".join(c) and str(uploads_ok) in c for c in ok_calls)

    # Non-zero returncode fallback to 0751 with warning
    d_fail = tmp_path / "fail"
    uploads_fail = d_fail / "app" / "static" / "uploads"

    def fail_run(cmd: list[str], **_kwargs: object) -> MagicMock:
        res = MagicMock()
        res.returncode = 1 if cmd[-1] == str(uploads_fail) else 0
        return res

    monkeypatch.setattr("scripts.pre_deploy_mounts.subprocess.run", fail_run)
    assert prepare_deploy_mounts(d_fail) == 0
    assert uploads_fail.stat().st_mode & 0o777 == 0o751
    assert "'setfacl' failed" in capsys.readouterr().err

    # OSError fallback to 0751 with warning
    d_err = tmp_path / "err"
    uploads_err = d_err / "app" / "static" / "uploads"

    def oserror_run(cmd: list[str], **_kwargs: object) -> MagicMock:
        if cmd[-1] == str(uploads_err):
            raise OSError("setfacl missing")
        res = MagicMock()
        res.returncode = 0
        return res

    monkeypatch.setattr("scripts.pre_deploy_mounts.subprocess.run", oserror_run)
    assert prepare_deploy_mounts(d_err) == 0
    assert uploads_err.stat().st_mode & 0o777 == 0o751
    assert "Failed executing setfacl" in capsys.readouterr().err


def test_prepare_deploy_mounts_skips_pem_directory_with_setfacl(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A directory matching *.pem inside data/keys must not be chmod'ed or passed to setfacl."""
    calls: list[list[str]] = []

    def ok_run(cmd: list[str], **_kwargs: object) -> MagicMock:
        calls.append(cmd)
        res = MagicMock()
        res.returncode = 0
        return res

    monkeypatch.setattr("scripts.pre_deploy_mounts.platform.system", lambda: "Linux")
    monkeypatch.setattr("scripts.pre_deploy_mounts.shutil.which", lambda cmd: "/usr/bin/setfacl" if cmd == "setfacl" else None)
    monkeypatch.setattr("scripts.pre_deploy_mounts.subprocess.run", ok_run)
    pem_dir = tmp_path / "data" / "keys" / "not_a_key.pem"
    pem_dir.mkdir(parents=True)
    os.chmod(pem_dir, 0o755)

    assert prepare_deploy_mounts(tmp_path) == 0
    assert pem_dir.stat().st_mode & 0o777 == 0o755
    assert not any(str(pem_dir) in c for c in calls)


def test_prepare_deploy_mounts_rejects_symlinked_env_and_allegro_token(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Symlinked .env is untouched and symlinked .allegro_token.json fails validation."""
    monkeypatch.setattr("scripts.pre_deploy_mounts.platform.system", lambda: "Darwin")
    target = tmp_path / "outside.txt"
    target.write_text("x", encoding="utf-8")
    os.chmod(target, 0o644)
    (tmp_path / ".env").symlink_to(target)
    (tmp_path / ".allegro_token.json").symlink_to(target)

    assert prepare_deploy_mounts(tmp_path) == 1
    assert target.stat().st_mode & 0o777 == 0o644
