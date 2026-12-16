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
"""Multi-instance Docker Compose lifecycle, backup, and guarded upgrade helpers."""

from __future__ import annotations

import os
import re
import subprocess
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from iqoqo_cli.env_ops import (
    check_production_upgrade_guard,
    log_msg,
    parse_env_file,
    update_or_append_env_line,
    write_env_file_safely,
)


def resolve_compose_file(instance_dir: Path, explicit_compose: Path | None = None) -> Path:
    """Resolve Compose file: explicit -> docker-compose.prebuilt.yml -> docker-compose.yml."""
    if explicit_compose is not None:
        if explicit_compose.exists():
            return explicit_compose
        raise FileNotFoundError(f"Compose file not found: {explicit_compose}")

    for candidate_name in ("docker-compose.prebuilt.yml", "docker-compose.yml"):
        candidate = instance_dir / candidate_name
        if candidate.exists():
            return candidate
    raise FileNotFoundError(f"No docker-compose.prebuilt.yml or docker-compose.yml found in {instance_dir}")


def resolve_project_name(instance_dir: Path, explicit_project: str | None = None) -> str:
    """Return explicit --project or derive a safe Compose project name from instance_dir."""
    if explicit_project and explicit_project.strip():
        return explicit_project.strip()
    _, env_map = parse_env_file(instance_dir / ".env")
    if env_map.get("COMPOSE_PROJECT_NAME"):
        return env_map["COMPOSE_PROJECT_NAME"]
    slug = instance_dir.resolve().name.lower().replace(".", "-").replace("_", "-")
    return slug or "iqoqo"


def build_compose_cmd(
    instance_dir: Path,
    *,
    project: str | None = None,
    compose_file: Path | None = None,
    env_file: Path | None = None,
    args: list[str] | tuple[str, ...] = (),
) -> list[str]:
    """Construct an isolated `docker compose -p <project> -f <file> --env-file <env>` command."""
    resolved_compose = resolve_compose_file(instance_dir, compose_file)
    resolved_env = env_file or (instance_dir / ".env")
    resolved_project = resolve_project_name(instance_dir, project)
    cmd = ["docker", "compose", "-p", resolved_project, "-f", str(resolved_compose)]
    if resolved_env.exists():
        cmd.extend(["--env-file", str(resolved_env)])
    cmd.extend(args)
    return cmd


def run_compose(
    instance_dir: Path,
    args: list[str],
    *,
    project: str | None = None,
    compose_file: Path | None = None,
    env_file: Path | None = None,
    capture_output: bool = False,
) -> subprocess.CompletedProcess[str]:
    """Execute a scoped Docker Compose command with shell=False."""
    cmd = build_compose_cmd(
        instance_dir,
        project=project,
        compose_file=compose_file,
        env_file=env_file,
        args=args,
    )
    return subprocess.run(cmd, cwd=str(instance_dir), check=False, text=True, capture_output=capture_output)


def normalize_app_version(raw: str) -> str:
    """Normalize semver tags (v1.3.1 -> 1.3.1) for GHCR tags while preserving channel names."""
    cleaned = raw.strip()
    if not cleaned or any(ch.isspace() for ch in cleaned):
        raise ValueError(f"Invalid version tag: {raw!r}")
    if re.match(r"^[vV]\d", cleaned):
        return cleaned[1:]
    return cleaned


def backup_instance_db(
    instance_dir: Path,
    *,
    output_path: Path | None = None,
    project: str | None = None,
    compose_file: Path | None = None,
    env_file: Path | None = None,
) -> Path:
    """Dump the PostgreSQL database from the instance's `db` container into backups/."""
    resolved_env = env_file or (instance_dir / ".env")
    _, env_map = parse_env_file(resolved_env)
    pg_user = env_map.get("POSTGRES_USER", "iqoqo")
    pg_db = env_map.get("POSTGRES_DB", "iqoqo")

    if output_path is None:
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        backups_dir = instance_dir / "backups"
        backups_dir.mkdir(parents=True, exist_ok=True)
        output_path = backups_dir / f"iqoqo-{stamp}.sql"
    else:
        output_path.parent.mkdir(parents=True, exist_ok=True)

    cmd = build_compose_cmd(
        instance_dir,
        project=project,
        compose_file=compose_file,
        env_file=resolved_env,
        args=["exec", "-T", "db", "pg_dump", "-U", pg_user, pg_db],
    )
    fd = os.open(output_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "wb") as out_fh:
            res = subprocess.run(cmd, cwd=str(instance_dir), check=False, stdout=out_fh, stderr=subprocess.PIPE)
    except Exception:
        output_path.unlink(missing_ok=True)
        raise
    if res.returncode != 0:
        output_path.unlink(missing_ok=True)
        stderr_text = (
            res.stderr.decode("utf-8", errors="replace").strip()
            if isinstance(res.stderr, (bytes, bytearray))
            else str(res.stderr or "").strip()
        )
        raise RuntimeError(f"Database backup failed (exit {res.returncode}): {stderr_text}")
    os.chmod(output_path, 0o600)
    return output_path


@dataclass(frozen=True)
class UpgradeOptions:
    """Grouped parameters for guarded multi-instance upgrade execution."""

    version: str | None = None
    project: str | None = None
    compose_file: Path | None = None
    env_file: Path | None = None
    non_interactive: bool = False
    confirm_domain: str | None = None
    yes: bool = False
    skip_backup: bool = False


def upgrade_instance(instance_dir: Path, options: UpgradeOptions | None = None) -> int:
    """Guarded instance upgrade: confirm prod -> backup DB -> pin version -> pull -> up -> migrate -> healthcheck."""
    opts = options or UpgradeOptions()
    resolved_env = opts.env_file or (instance_dir / ".env")
    if not check_production_upgrade_guard(
        resolved_env,
        non_interactive=opts.non_interactive,
        confirm_domain=opts.confirm_domain,
        yes=opts.yes,
    ):
        return 1

    if not opts.skip_backup:
        backup_path = backup_instance_db(
            instance_dir,
            project=opts.project,
            compose_file=opts.compose_file,
            env_file=resolved_env,
        )
        log_msg(f"Pre-upgrade backup written to {backup_path}")

    if opts.version and resolved_env.exists():
        clean_version = normalize_app_version(opts.version)
        lines, _ = parse_env_file(resolved_env)
        lines = update_or_append_env_line(lines, "APP_VERSION", clean_version)
        write_env_file_safely(resolved_env, lines)

    for step_args in (
        ["pull"],
        ["up", "-d"],
        ["exec", "-T", "web", "flask", "db", "upgrade"],
    ):
        res = run_compose(
            instance_dir,
            step_args,
            project=opts.project,
            compose_file=opts.compose_file,
            env_file=resolved_env,
        )
        if res.returncode != 0:
            log_msg(f"Upgrade step failed: {' '.join(step_args)}", err=True)
            return res.returncode

    _, env_map = parse_env_file(resolved_env)
    base_url = (env_map.get("NEXT_PUBLIC_FRONTEND_URL") or env_map.get("BASE_URL") or "http://localhost:5000").rstrip("/")
    health_url = f"{base_url}/api/health"
    try:
        req = urllib.request.Request(health_url, headers={"User-Agent": "iqoqo-cli/1.4.0"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            if resp.status != 200:
                log_msg(f"Healthcheck returned HTTP {resp.status}", err=True)
                return 1
    except (urllib.error.URLError, OSError, TimeoutError) as exc:
        log_msg(f"Healthcheck warning at {health_url}: {exc}", err=True)
        return 1

    log_msg("Upgrade completed and /api/health verified.")
    return 0
