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
"""Stdlib-only environment, secret generation, and staging helpers for iqoqo-cli."""

from __future__ import annotations

import importlib.resources
import os
import re
import secrets
import shutil
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ENTROPY_REQUIRED_SECRETS = (
    "SECRET_KEY",
    "JWT_SECRET_KEY",
    "POSTGRES_PASSWORD",
    "REDIS_PASSWORD",
    "ADMIN_PASSWORD",
)
PROFILES = ("standard", "federation_head", "preview")
DEFAULT_RAW_BASE_URL = "https://raw.githubusercontent.com/sebastiankruk/iqoqo/main"


def is_ai_mode() -> bool:
    """Return True if IQOQO_AI_MODE is set in the environment."""
    return os.environ.get("IQOQO_AI_MODE") in ("1", "true", "yes")


def log_msg(msg: str, *, err: bool = False) -> None:
    """Write a line to stdout or stderr and flush immediately."""
    target = sys.stderr if err else sys.stdout
    target.write(f"{msg}\n")
    target.flush()


def parse_env_file(file_path: Path) -> tuple[list[str], dict[str, str]]:
    """Parse an .env file preserving raw lines and extracting key-value map."""
    if not file_path.exists():
        return [], {}
    lines = file_path.read_text(encoding="utf-8").splitlines()
    env_vars: dict[str, str] = {}
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if "=" in stripped:
            k, v = stripped.split("=", 1)
            k = k.strip()
            v = v.strip().strip("'\"")
            env_vars[k] = v
    return lines, env_vars


def update_or_append_env_line(lines: list[str], key: str, value: str) -> list[str]:
    """Update or append key=value in the given lines, preserving format and escaping safely."""
    pattern = re.compile(rf"^\s*(?:export\s+)?{re.escape(key)}\s*=")
    escaped = value.replace("\\", "\\\\").replace('"', '\\"').replace("$", "\\$").replace("`", "\\`")
    formatted = f'{key}="{escaped}"'
    updated = False
    new_lines: list[str] = []

    for line in lines:
        if pattern.match(line):
            new_lines.append(formatted)
            updated = True
        else:
            new_lines.append(line)

    if not updated:
        if new_lines and new_lines[-1].strip():
            new_lines.append("")
        new_lines.append(formatted)

    return new_lines


def generate_secure_secret(bytes_count: int = 32) -> str:
    """Generate cryptographically secure URL-safe secret with specified byte length."""
    return secrets.token_urlsafe(bytes_count)


def mask_secret(secret_val: str | None) -> str:
    """Mask secret value for terminal presentation."""
    if not secret_val:
        return "[EMPTY]"
    if len(secret_val) <= 8:
        return "***"
    return f"{secret_val[:4]}...{secret_val[-4:]}"


def clean_domain_name(domain: str) -> str:
    """Normalize a domain/host string without scheme or trailing slash."""
    return domain.strip().removeprefix("http://").removeprefix("https://").rstrip("/")


def extract_domain_from_env(env_vars: dict[str, str]) -> str:
    """Extract canonical hostname from NEXT_PUBLIC_FRONTEND_URL or BASE_URL."""
    raw = env_vars.get("NEXT_PUBLIC_FRONTEND_URL") or env_vars.get("BASE_URL") or ""
    return clean_domain_name(raw)


def configure_env_content(
    example_path: Path,
    target_env_path: Path,
    *,
    domain: str,
    mode: str,
    admin_email: str,
    rotate_secrets: bool = False,
    existing_vars: dict[str, str] | None = None,
) -> tuple[list[str], dict[str, str]]:
    """Generate .env lines based on .env.example, profile defaults, and generated secrets."""
    base_lines, _ = parse_env_file(example_path)
    if not base_lines and target_env_path.exists():
        base_lines, _ = parse_env_file(target_env_path)

    existing = existing_vars or {}
    lines = list(base_lines)
    result_vars: dict[str, str] = {}

    clean_domain = clean_domain_name(domain)
    if clean_domain in ("localhost", "127.0.0.1") or clean_domain.startswith("localhost:"):
        base_url = f"http://{clean_domain}"
    else:
        base_url = f"https://{clean_domain}"

    for sec_key in ENTROPY_REQUIRED_SECRETS:
        curr_val = existing.get(sec_key)
        if curr_val and not rotate_secrets and not any(p in curr_val.lower() for p in ("changeme", "placeholder")):
            val = curr_val
        else:
            val = generate_secure_secret(32)
        lines = update_or_append_env_line(lines, sec_key, val)
        result_vars[sec_key] = val

    pg_pass = result_vars["POSTGRES_PASSWORD"]
    encoded_pg_pass = urllib.parse.quote(pg_pass, safe="")
    db_url = f"postgresql://iqoqo:{encoded_pg_pass}@db:5432/iqoqo"
    lines = update_or_append_env_line(lines, "DATABASE_URL", db_url)
    result_vars["DATABASE_URL"] = db_url

    lines = update_or_append_env_line(lines, "BASE_URL", base_url)
    lines = update_or_append_env_line(lines, "NEXT_PUBLIC_FRONTEND_URL", base_url)
    lines = update_or_append_env_line(lines, "FEDERATION_BASE_URL", base_url)
    lines = update_or_append_env_line(lines, "NEXT_PUBLIC_INSTANCE_URL", base_url)
    result_vars["BASE_URL"] = base_url
    result_vars["NEXT_PUBLIC_FRONTEND_URL"] = base_url
    result_vars["FEDERATION_BASE_URL"] = base_url

    if admin_email:
        lines = update_or_append_env_line(lines, "ADMIN_EMAIL", admin_email)
        result_vars["ADMIN_EMAIL"] = admin_email

    if mode == "federation_head":
        lines = update_or_append_env_line(lines, "FEDERATION_ENABLED", "true")
        lines = update_or_append_env_line(lines, "FEDERATION_HEAD_MODE", "true")
        lines = update_or_append_env_line(lines, "FLASK_ENV", "production")
        result_vars["FEDERATION_HEAD_MODE"] = "true"
        result_vars["FEDERATION_ENABLED"] = "true"
        result_vars["FLASK_ENV"] = "production"
    elif mode == "preview":
        lines = update_or_append_env_line(lines, "FEDERATION_ENABLED", "true")
        lines = update_or_append_env_line(lines, "FEDERATION_HEAD_MODE", "false")
        lines = update_or_append_env_line(lines, "FLASK_ENV", "production")
        result_vars["FEDERATION_HEAD_MODE"] = "false"
        result_vars["FEDERATION_ENABLED"] = "true"
        result_vars["FLASK_ENV"] = "production"
    else:
        lines = update_or_append_env_line(lines, "FEDERATION_ENABLED", "true")
        lines = update_or_append_env_line(lines, "FEDERATION_HEAD_MODE", "false")
        result_vars["FEDERATION_HEAD_MODE"] = "false"
        result_vars["FEDERATION_ENABLED"] = "true"

    return lines, result_vars


def write_env_file_safely(target_path: Path, lines: list[str]) -> None:
    """Atomically write lines to target file with strict 0600 permissions."""
    resolved = target_path.resolve()
    resolved.parent.mkdir(parents=True, exist_ok=True)
    content = "\n".join(lines).rstrip() + "\n"
    fd, tmp_name = tempfile.mkstemp(prefix=f".{resolved.name}.", suffix=".tmp", dir=str(resolved.parent))
    tmp_path = Path(tmp_name)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, resolved)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def check_production_overwrite_guard(
    target_env_path: Path,
    clean_domain: str,
    non_interactive: bool,
    *,
    confirm_domain: str | None = None,
    yes: bool = False,
) -> bool:
    """Enforce typed confirmation guard when overwriting a production .env file."""
    if not target_env_path.exists():
        return True
    _, curr_vars = parse_env_file(target_env_path)
    if curr_vars.get("FLASK_ENV") == "production":
        expected = extract_domain_from_env(curr_vars) or clean_domain
        if non_interactive:
            if yes and confirm_domain and clean_domain_name(confirm_domain) == expected:
                return True
            log_msg(f"ERROR: Refusing to overwrite production .env at {target_env_path} non-interactively.", err=True)
            return False
        sys.stdout.write(
            f"\nWARNING: {target_env_path} is configured for PRODUCTION.\n"
            f"To confirm replacing it, type the target domain '{expected}': "
        )
        sys.stdout.flush()
        entered = sys.stdin.readline().strip()
        if entered != expected:
            log_msg(f"Aborted: Confirmation mismatch ('{entered}' != '{expected}').", err=True)
            return False
    return True


def check_production_upgrade_guard(
    target_env_path: Path,
    *,
    non_interactive: bool = False,
    confirm_domain: str | None = None,
    yes: bool = False,
) -> bool:
    """Require typed hostname confirmation before upgrading a FLASK_ENV=production stack."""
    if not target_env_path.exists():
        return True
    _, curr_vars = parse_env_file(target_env_path)
    if curr_vars.get("FLASK_ENV") != "production":
        return True
    expected = extract_domain_from_env(curr_vars) or "production"
    if non_interactive:
        if yes and confirm_domain and clean_domain_name(confirm_domain) == expected:
            return True
        log_msg(
            f"ERROR: Production upgrade requires --yes and --confirm-domain '{expected}'.",
            err=True,
        )
        return False

    sys.stdout.write(f"\nWARNING: {target_env_path} is a PRODUCTION deployment.\n" f"Type '{expected}' to confirm upgrade: ")
    sys.stdout.flush()
    entered = sys.stdin.readline().strip()
    if entered != expected:
        log_msg(f"Aborted: Confirmation mismatch ('{entered}' != '{expected}').", err=True)
        return False
    return True


_CORE_TEMPLATES: tuple[str, ...] = ("docker-compose.prebuilt.yml", ".env.example")
_COMPOSE_SUPPORT_FILES: tuple[str, ...] = (
    "docker-compose.yml",
    "docker-compose.monitoring.yml",
    "deploy/otel-collector-local.yaml",
    "deploy/nginx.conf",
    "docs/ontology/iqoqo.ttl",
    "docs/ontology/iqoqo-shapes.ttl",
)
_RUNTIME_DIRS: tuple[str, ...] = (
    "exports",
    "app/static/covers",
    "app/static/gallery",
    "app/static/uploads/raw_covers",
    "data/keys",
    "docs/ontology",
)


def _stage_single_file(
    instance_dir: Path,
    rel_path: str,
    *,
    template_dir: Path | None,
    cwd_dir: Path,
    offline: bool,
    raw_base_url: str,
    required: bool,
) -> None:
    dest = instance_dir / rel_path
    if dest.exists():
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    if template_dir and (template_dir / rel_path).is_file():
        shutil.copy2(template_dir / rel_path, dest)
        return
    if (cwd_dir / rel_path).is_file():
        shutil.copy2(cwd_dir / rel_path, dest)
        return
    try:
        bundled = importlib.resources.files("iqoqo_cli").joinpath("_templates", *rel_path.split("/"))
        if bundled.is_file():
            dest.write_bytes(bundled.read_bytes())
            return
    except (FileNotFoundError, ModuleNotFoundError, TypeError, OSError):
        pass
    if offline or not required:
        if required:
            raise RuntimeError(f"Missing {rel_path} in {instance_dir} (offline mode). Provide --template-dir with local templates.")
        return
    url = f"{raw_base_url.rstrip('/')}/{rel_path}"
    req = urllib.request.Request(url, headers={"User-Agent": "iqoqo-cli/1.3.1"})
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            if resp.status != 200:
                raise RuntimeError(f"HTTP {resp.status} fetching {url}")
            dest.write_bytes(resp.read())
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Failed to download {rel_path} from {url}: {exc}") from exc


def stage_instance_files(
    instance_dir: Path,
    *,
    template_dir: Path | None = None,
    offline: bool = False,
    raw_base_url: str = DEFAULT_RAW_BASE_URL,
) -> None:
    """Ensure Compose manifests, templates, configs, and runtime dirs exist inside instance_dir."""
    instance_dir.mkdir(parents=True, exist_ok=True)
    for rel_dir in _RUNTIME_DIRS:
        (instance_dir / rel_dir).mkdir(parents=True, exist_ok=True)

    cwd_dir = Path.cwd()
    for rel_path in _CORE_TEMPLATES:
        _stage_single_file(
            instance_dir,
            rel_path,
            template_dir=template_dir,
            cwd_dir=cwd_dir,
            offline=offline,
            raw_base_url=raw_base_url,
            required=True,
        )
    # Stage Compose includes & bind-mounted configs (skipping HTTPS download if an explicit mock template_dir is used)
    allow_download = template_dir is None
    for rel_path in _COMPOSE_SUPPORT_FILES:
        _stage_single_file(
            instance_dir,
            rel_path,
            template_dir=template_dir,
            cwd_dir=cwd_dir,
            offline=offline or not allow_download,
            raw_base_url=raw_base_url,
            required=False,
        )
