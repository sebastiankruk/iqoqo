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
"""Pre-sync and preview readiness verification checks for iqoqo instances (iqopresync)."""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
import urllib.request
from pathlib import Path

from iqoqo_cli.env_ops import ENTROPY_REQUIRED_SECRETS, is_ai_mode, log_msg, parse_env_file


def run_presync_check(target_env_path: Path, base_url_override: str | None = None) -> int:
    """Execute pre-sync / preview readiness verification checks."""
    ai_mode = is_ai_mode()
    issues: list[str] = []
    warnings: list[str] = []

    if not ai_mode:
        log_msg("============================================================")
        log_msg("  iqopresync: Pre-Sync & Preview Readiness Verification")
        log_msg("============================================================")

    if not target_env_path.exists():
        issues.append(f"Environment file not found at {target_env_path}")
        env_map: dict[str, str] = {}
    else:
        st = os.stat(target_env_path)
        file_mode = stat.S_IMODE(st.st_mode)
        if file_mode & 0o077 != 0:
            warnings.append(f"Permissive .env permissions ({oct(file_mode)}). Recommended: 0600.")
        _, env_map = parse_env_file(target_env_path)

        for key in ENTROPY_REQUIRED_SECRETS:
            val = env_map.get(key)
            if not val or len(val) < 24 or any(p in val.lower() for p in ("changeme", "placeholder")):
                issues.append(f"Secret '{key}' is missing, too short, or uses placeholder.")

    docker_bin = shutil.which("docker")
    if not docker_bin:
        warnings.append("Docker binary not found on host PATH.")
    else:
        try:
            res = subprocess.run([docker_bin, "info"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
            if res.returncode != 0:
                warnings.append("Docker daemon is not running or current user lacks access.")
        except OSError as exc:
            warnings.append(f"Failed to probe docker daemon: {exc}")

    base_url = base_url_override or env_map.get("NEXT_PUBLIC_FRONTEND_URL") or env_map.get("BASE_URL") or "http://localhost:5000"
    base_url = base_url.rstrip("/")

    probes = (
        ("/api/health", "/api/health", True),
        ("/api/system/status", "/api/system/status", False),
        ("/.well-known/nodeinfo", "NodeInfo discovery", False),
        ("/.well-known/webfinger", "WebFinger discovery", False),
    )
    for path, label, warn_on_unreachable in probes:
        probe_url = f"{base_url}{path}"
        try:
            req = urllib.request.Request(probe_url, headers={"User-Agent": "iqopresync/1.0"})
            with urllib.request.urlopen(req, timeout=3) as response:
                if response.status == 200:
                    if not ai_mode:
                        log_msg(f"  OK {label} reachable ({response.status})")
                elif warn_on_unreachable:
                    warnings.append(f"{label} returned non-200 status: {response.status}")
        except (urllib.error.URLError, OSError, TimeoutError):
            if warn_on_unreachable:
                warnings.append(f"{label} unreachable at {probe_url} (Stack may not be started yet)")

    if issues:
        log_msg("Pre-sync check FAILED:", err=True)
        for iss in issues:
            log_msg(f"  - {iss}", err=True)
        return 2

    if warnings and not ai_mode:
        log_msg("Pre-sync warnings:")
        for w in warnings:
            log_msg(f"  - {w}")

    if ai_mode:
        log_msg("iqopresync: READY")
    else:
        log_msg("iqopresync: All core pre-sync requirements satisfied.")

    return 0
