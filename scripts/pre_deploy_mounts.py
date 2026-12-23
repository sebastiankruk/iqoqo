#!/usr/bin/env python3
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
"""
Pre-deploy Mount and Permission Guards.

Ensures that:
  - Secrets file (.env) has 0600 permissions.
  - File-target mount sources (.allegro_token.json, deploy/nginx.conf) are regular files.
    If .allegro_token.json is an empty directory created by Docker, replaces it with a regular file.
    If a file-target source is a non-empty directory, aborts immediately.
  - Directory-target mount sources (app/static/covers, gallery, uploads/raw_covers,
    feedback_screenshots, data, exports, shared, scripts, docs/ontology) are created
    with container-safe permissions (POSIX ACLs via setfacl on Linux when available,
    or sticky 1777 fallback on host-owned writable mounts), preventing root-owned
    directory creation by Docker.
"""

from __future__ import annotations

import argparse
import os
import platform
import shlex
import shutil
import stat
import subprocess
import sys
from pathlib import Path

APP_UID = 10001
APP_GID = 10001

DIRECTORY_MOUNTS = [
    "app/static/covers",
    "app/static/gallery",
    "app/static/uploads/raw_covers",
    "app/static/feedback_screenshots",
    "data",
    "exports",
    "scripts",
    "shared",
    "docs/ontology",
]

WRITABLE_MOUNTS = {
    "app/static/covers",
    "app/static/gallery",
    "app/static/uploads/raw_covers",
    "app/static/feedback_screenshots",
    "data",
    "exports",
}

PUBLIC_MOUNTS = {
    "app/static/covers",
    "app/static/gallery",
}


def _apply_mount_acl(target_dir: Path, base_mode: int, host_uid: int, setfacl_bin: str) -> bool:
    """Apply base mode followed by POSIX ACLs granting UID 10001 rwx access.

    chmod MUST execute before setfacl because POSIX chmod updates the ACL mask
    to the group permission bits. Returns True on success, False if setfacl
    fails (e.g., filesystem lacks ACL support).
    """
    os.chmod(target_dir, base_mode)
    acl_spec = f"u:{APP_UID}:rwx,d:u:{APP_UID}:rwx,d:u:{host_uid}:rwx,m::rwx"
    result = subprocess.run(
        [setfacl_bin, "-m", acl_spec, str(target_dir)],
        check=False,
        capture_output=True,
        text=True,
    )
    return result.returncode == 0


def _ensure_writable_dir_perms(
    target_dir: Path,
    base_mode: int,
    *,
    is_linux: bool,
    host_uid: int,
    setfacl_bin: str | None,
    warned_no_acl: list[bool],
    allow_sticky_fallback: bool = True,
    errors: list[str] | None = None,
) -> None:
    """Ensure a writable mount directory grants access to UID 10001 safely."""
    if target_dir.is_symlink() or not target_dir.is_dir():
        return

    owner_uid = target_dir.stat().st_uid
    if host_uid == 0:
        try:
            os.chown(target_dir, APP_UID, APP_GID)
            os.chmod(target_dir, base_mode)
        except OSError as exc:
            print(f"⚠️ Warning: Could not align ownership/mode on {target_dir}: {exc}", file=sys.stderr)
        return

    if owner_uid == APP_UID:
        # Already owned by container appuser (e.g., existing prod tree); leave untouched.
        return

    if owner_uid != host_uid:
        print(
            f"⚠️ Warning: '{target_dir}' is owned by UID {owner_uid} (not current UID {host_uid} or {APP_UID}). "
            f"Run 'sudo chown -R {host_uid}:{os.getgid()} {shlex.quote(str(target_dir))}' if container writes fail.",
            file=sys.stderr,
        )
        return

    if is_linux and setfacl_bin:
        try:
            if _apply_mount_acl(target_dir, base_mode, host_uid, setfacl_bin):
                return
            if not allow_sticky_fallback:
                msg = (
                    f"'setfacl' failed on sensitive key directory '{target_dir}' (filesystem may lack POSIX ACL support); "
                    "refusing sticky 1777 fallback. Enable ACLs or run as root."
                )
                if errors is not None:
                    errors.append(msg)
                else:
                    print(f"❌ Error: {msg}", file=sys.stderr)
                return
            print(
                f"⚠️ Warning: 'setfacl' failed on {target_dir} (filesystem may lack ACL support); " "falling back to sticky 1777.",
                file=sys.stderr,
            )
        except OSError as exc:
            if not allow_sticky_fallback:
                msg = f"Failed executing setfacl on sensitive key directory '{target_dir}': {exc}. Refusing sticky 1777 fallback."
                if errors is not None:
                    errors.append(msg)
                else:
                    print(f"❌ Error: {msg}", file=sys.stderr)
                return
            print(f"⚠️ Warning: Failed executing setfacl on {target_dir}: {exc}", file=sys.stderr)
    elif is_linux:
        if not allow_sticky_fallback:
            msg = (
                f"Sensitive key directory '{target_dir}' requires POSIX ACLs ('setfacl') or root ownership on Linux; "
                "refusing sticky 1777 fallback. Install 'acl' ('sudo apt-get install -y acl') or run as root."
            )
            if errors is not None:
                errors.append(msg)
            else:
                print(f"❌ Error: {msg}", file=sys.stderr)
            return
        if not warned_no_acl[0]:
            print(
                "⚠️ Warning: 'setfacl' (acl package) is not installed on this Linux host. "
                "Install it with 'sudo apt-get install -y acl' for least-privilege POSIX ACL mount permissions; "
                "falling back to sticky 1777 on host-owned writable directories.",
                file=sys.stderr,
            )
            warned_no_acl[0] = True

    if not allow_sticky_fallback:
        return

    try:
        os.chmod(target_dir, 0o1777)
    except OSError:
        pass


def prepare_deploy_mounts(deploy_dir_path: Path) -> int:
    deploy_dir = deploy_dir_path.resolve()
    deploy_dir.mkdir(parents=True, exist_ok=True)

    errors: list[str] = []

    # 1. Tighten .env permissions (0600)
    env_file = deploy_dir / ".env"
    if env_file.exists() and env_file.is_file() and not env_file.is_symlink():
        try:
            os.chmod(env_file, 0o600)
        except OSError as e:
            print(f"⚠️ Warning: Could not set 0600 on {env_file}: {e}", file=sys.stderr)

    # 2. File-target mount: .allegro_token.json
    allegro_token = deploy_dir / ".allegro_token.json"
    if allegro_token.is_symlink():
        errors.append(f"File-target mount source '{allegro_token}' must not be a symlink.")
    elif allegro_token.exists():
        if allegro_token.is_dir():
            # Check if directory is empty
            try:
                entries = list(allegro_token.iterdir())
                if not entries:
                    # Empty directory created by Docker: remove and replace with file
                    allegro_token.rmdir()
                    allegro_token.write_text("{}\n", encoding="utf-8")
                    os.chmod(allegro_token, 0o600)
                    print(f"🔧 Repaired {allegro_token}: replaced empty root directory with regular file.")
                else:
                    errors.append(
                        f"Mount source '{allegro_token}' is a non-empty directory ({len(entries)} items). "
                        "A regular file is required. Preserve contents and replace with regular file manually."
                    )
            except OSError as exc:
                errors.append(f"Cannot inspect or repair directory '{allegro_token}': {exc}")
        elif allegro_token.is_file():
            try:
                os.chmod(allegro_token, 0o600)
            except OSError:
                pass
    else:
        # Create missing .allegro_token.json as file with 0600
        try:
            allegro_token.write_text("{}\n", encoding="utf-8")
            os.chmod(allegro_token, 0o600)
        except OSError as exc:
            errors.append(f"Cannot create required token file '{allegro_token}': {exc}")

    # 3. File-target mount: deploy/nginx.conf and otel-collector configs
    nginx_conf = deploy_dir / "deploy" / "nginx.conf"
    if nginx_conf.exists() and nginx_conf.is_dir():
        errors.append(f"File-target mount source '{nginx_conf}' is a directory instead of a regular file.")

    for otel_file_name in ("otel-collector-local.yaml", "otel-collector-prod.yaml"):
        otel_file = deploy_dir / "deploy" / otel_file_name
        if otel_file.exists() and otel_file.is_dir():
            errors.append(f"File-target mount source '{otel_file}' is a directory instead of a regular file.")

    # 4. Directory-target mounts: create missing dirs and apply least-privilege permissions
    is_linux = platform.system() == "Linux"
    host_uid = os.geteuid() if hasattr(os, "geteuid") else os.getuid()
    setfacl_bin = shutil.which("setfacl") if is_linux else None
    warned_no_acl = [False]

    for rel_dir in DIRECTORY_MOUNTS:
        target_dir = deploy_dir / rel_dir
        base_mode = 0o755 if rel_dir in PUBLIC_MOUNTS else 0o750
        if target_dir.exists():
            if not target_dir.is_dir() and not target_dir.is_symlink():
                errors.append(f"Expected directory mount source '{target_dir}' is a regular file.")
            elif rel_dir in WRITABLE_MOUNTS:
                _ensure_writable_dir_perms(
                    target_dir,
                    base_mode,
                    is_linux=is_linux,
                    host_uid=host_uid,
                    setfacl_bin=setfacl_bin,
                    warned_no_acl=warned_no_acl,
                )
        else:
            try:
                target_dir.mkdir(parents=True, exist_ok=True)
                if rel_dir in WRITABLE_MOUNTS:
                    _ensure_writable_dir_perms(
                        target_dir,
                        base_mode,
                        is_linux=is_linux,
                        host_uid=host_uid,
                        setfacl_bin=setfacl_bin,
                        warned_no_acl=warned_no_acl,
                    )
                else:
                    os.chmod(target_dir, 0o755)
            except OSError as exc:
                errors.append(f"Cannot create mount directory '{target_dir}': {exc}")

    # 4b. Parent traversal: bind mounts below app/static must be reachable by UID 10001
    # even when the process runs under a strict umask (0027/0077) that made
    # mkdir(parents=True) create these parents unreadable.
    for parent_rel, parent_mode, fallback_mode, parent_acl in (
        ("app/static", 0o755, 0o755, None),
        ("app/static/uploads", 0o750, 0o751, f"u:{APP_UID}:rx,m::rx"),
    ):
        parent_dir = deploy_dir / parent_rel
        if parent_dir.is_symlink() or not parent_dir.is_dir():
            continue
        try:
            if host_uid not in (0, parent_dir.stat().st_uid):
                continue
            if parent_acl and is_linux and setfacl_bin and host_uid != 0:
                os.chmod(parent_dir, parent_mode)
                try:
                    result = subprocess.run(
                        [setfacl_bin, "-m", parent_acl, "--", str(parent_dir)],
                        check=False,
                        capture_output=True,
                        text=True,
                    )
                    if result.returncode != 0:
                        print(
                            f"⚠️ Warning: 'setfacl' failed on {parent_dir} (exit {result.returncode}); "
                            f"falling back to execute-only traversal mode {oct(fallback_mode)}.",
                            file=sys.stderr,
                        )
                        os.chmod(parent_dir, fallback_mode)
                except OSError as exc:
                    print(f"⚠️ Warning: Failed executing setfacl on {parent_dir}: {exc}", file=sys.stderr)
                    os.chmod(parent_dir, fallback_mode)
            elif parent_acl and host_uid == 0:
                os.chown(parent_dir, APP_UID, APP_GID)
                os.chmod(parent_dir, parent_mode)
            else:
                os.chmod(parent_dir, fallback_mode)
        except OSError as exc:
            print(f"⚠️ Warning: Could not set traversal mode on {parent_dir}: {exc}", file=sys.stderr)

    # 5. Protect actor key directories (data/keys, data/federation_keys): 0700 + ACL required on non-root Linux
    for key_rel in ("data/keys", "data/federation_keys"):
        keys_dir = deploy_dir / key_rel
        if keys_dir.exists() and keys_dir.is_dir() and not keys_dir.is_symlink():
            _ensure_writable_dir_perms(
                keys_dir,
                0o700,
                is_linux=is_linux,
                host_uid=host_uid,
                setfacl_bin=setfacl_bin,
                warned_no_acl=warned_no_acl,
                allow_sticky_fallback=False,
                errors=errors,
            )
            for pem in keys_dir.glob("*.pem"):
                fd: int | None = None
                try:
                    open_flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
                    fd = os.open(pem, open_flags)
                    st = os.fstat(fd)
                    if not stat.S_ISREG(st.st_mode):
                        continue
                    if host_uid in (0, st.st_uid):
                        os.fchmod(fd, 0o600)
                        if host_uid == 0:
                            os.fchown(fd, APP_UID, APP_GID)
                        elif is_linux and setfacl_bin:
                            try:
                                pem_acl = subprocess.run(
                                    [setfacl_bin, "-m", f"g::---,u:{APP_UID}:rw,m::rw", "--", str(pem)],
                                    check=False,
                                    capture_output=True,
                                    text=True,
                                )
                                if pem_acl.returncode != 0:
                                    print(
                                        f"⚠️ Warning: 'setfacl' failed on key file {pem} (exit {pem_acl.returncode}).",
                                        file=sys.stderr,
                                    )
                            except OSError as exc:
                                print(f"⚠️ Warning: Failed executing setfacl on key file {pem}: {exc}", file=sys.stderr)
                except OSError:
                    continue
                finally:
                    if fd is not None:
                        os.close(fd)

    if errors:
        print("❌ Pre-deploy mount validation failed:", file=sys.stderr)
        for err in errors:
            print(f"  • {err}", file=sys.stderr)
        return 1

    print(f"✅ Pre-deploy mount validation passed for {deploy_dir}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verify and prepare bind-mount sources before docker compose up.")
    parser.add_argument(
        "deploy_dir",
        type=Path,
        nargs="?",
        default=Path("."),
        help="Target deployment directory (default: current directory)",
    )
    args = parser.parse_args(argv)
    return prepare_deploy_mounts(args.deploy_dir)


if __name__ == "__main__":
    sys.exit(main())
