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
"""Interactive & non-interactive installer and pre-sync readiness verification wizard.

Provides zero-trust 256-bit cryptographic secret generation, 0600 file permission enforcement,
profile selection (standard, preview, federation_head), and comprehensive pre-flight / post-deploy
readiness checks (`iqopresync`).
"""

from __future__ import annotations

import argparse
import os
import shutil
import sys
import time
from pathlib import Path

_CLI_DIR = str(Path(__file__).resolve().parents[1] / "cli")
if _CLI_DIR not in sys.path:
    sys.path.insert(0, _CLI_DIR)

from iqoqo_cli.env_ops import (  # noqa: E402
    ENTROPY_REQUIRED_SECRETS,
    PROFILES,
    check_production_overwrite_guard,
    configure_env_content,
    generate_secure_secret,
    is_ai_mode,
    log_msg,
    mask_secret,
    parse_env_file,
    update_or_append_env_line,
    write_env_file_safely,
)
from iqoqo_cli.presync import run_presync_check  # noqa: E402

__all__ = [
    "ENTROPY_REQUIRED_SECRETS",
    "PROFILES",
    "check_production_overwrite_guard",
    "configure_env_content",
    "generate_secure_secret",
    "is_ai_mode",
    "log_msg",
    "mask_secret",
    "parse_env_file",
    "run_presync_check",
    "update_or_append_env_line",
    "write_env_file_safely",
    "main",
]


def main(argv: list[str] | None = None) -> int:
    """CLI Entry point for installer and presync checker."""
    parser = argparse.ArgumentParser(
        prog="iqoqo-installer",
        description="iqoqo interactive/non-interactive installer and iqopresync readiness tool.",
    )
    parser.add_argument("--domain", "-d", help="Public domain or hostname (e.g. library.example.com or localhost:3000)")
    parser.add_argument("--mode", "-m", choices=PROFILES, default="standard", help="Deployment profile")
    parser.add_argument("--admin-email", "-e", default="admin@iqoqo.local", help="Initial administrator email")
    parser.add_argument("--env-file", default=".env", help="Target .env file path (default: .env)")
    parser.add_argument("--example-file", default=".env.example", help="Template .env.example path")
    parser.add_argument("--non-interactive", action="store_true", help="Run without interactive prompts")
    parser.add_argument("--rotate-secrets", action="store_true", help="Force re-generation of all cryptographic keys")
    parser.add_argument("--presync-check", action="store_true", help="Run iqopresync verification checks on environment")
    parser.add_argument("--check-url", help="Base URL to verify during presync check")

    args = parser.parse_args(argv)

    target_env = Path(args.env_file)
    example_env = Path(args.example_file)

    # Mode: Presync check only
    if args.presync_check:
        return run_presync_check(target_env, base_url_override=args.check_url)

    domain = args.domain
    mode = args.mode
    admin_email = args.admin_email

    # Interactive prompt if domain missing and not in non-interactive mode
    if not domain and not args.non_interactive:
        sys.stdout.write("Enter public domain/hostname [localhost:3000]: ")
        sys.stdout.flush()
        val = sys.stdin.readline().strip()
        domain = val if val else "localhost:3000"

        sys.stdout.write(f"Select profile ({'/'.join(PROFILES)}) [standard]: ")
        sys.stdout.flush()
        pval = sys.stdin.readline().strip().lower()
        if pval in PROFILES:
            mode = pval

        sys.stdout.write(f"Admin email [{admin_email}]: ")
        sys.stdout.flush()
        eval_ = sys.stdin.readline().strip()
        if eval_:
            admin_email = eval_
    elif not domain:
        domain = "localhost:3000"

    clean_domain = domain.strip().removeprefix("http://").removeprefix("https://").rstrip("/")

    # Check overwrite guard
    if not check_production_overwrite_guard(target_env, clean_domain, args.non_interactive):
        return 1

    # Backup existing if present
    if target_env.exists():
        backup_path = target_env.with_suffix(f".bak.{int(time.time())}")
        shutil.copy2(target_env, backup_path)
        os.chmod(backup_path, 0o600)
        if not is_ai_mode():
            log_msg(f"Backed up existing {target_env} to {backup_path}")

    _, existing_vars = parse_env_file(target_env) if target_env.exists() else ([], {})
    lines, generated_vars = configure_env_content(
        example_env,
        target_env,
        domain=clean_domain,
        mode=mode,
        admin_email=admin_email,
        rotate_secrets=args.rotate_secrets,
        existing_vars=existing_vars,
    )

    write_env_file_safely(target_env, lines)

    if is_ai_mode():
        log_msg(f"iqoqo-installer: {target_env} written successfully (mode={mode}).")
    else:
        log_msg(f"\n✅ Created hardened {target_env} with 0600 permissions.")
        log_msg(f"  Mode:           {mode}")
        log_msg(f"  Frontend URL:   {generated_vars.get('NEXT_PUBLIC_FRONTEND_URL')}")
        log_msg(f"  Admin Email:    {generated_vars.get('ADMIN_EMAIL')}")
        log_msg(f"  Secret Key:     {mask_secret(generated_vars.get('SECRET_KEY'))}")
        log_msg(f"  JWT Secret Key: {mask_secret(generated_vars.get('JWT_SECRET_KEY'))}")
        log_msg(f"  Postgres Pass:  {mask_secret(generated_vars.get('POSTGRES_PASSWORD'))}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
