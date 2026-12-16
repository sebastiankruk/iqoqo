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
"""Main CLI entrypoints for `iqoqo`, `iqoqo-installer`, and `iqopresync` (C186)."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from iqoqo_cli import __version__
from iqoqo_cli.compose_ops import UpgradeOptions, backup_instance_db, run_compose, upgrade_instance
from iqoqo_cli.env_ops import (
    ENTROPY_REQUIRED_SECRETS,
    PROFILES,
    check_production_overwrite_guard,
    clean_domain_name,
    configure_env_content,
    is_ai_mode,
    log_msg,
    mask_secret,
    parse_env_file,
    stage_instance_files,
    write_env_file_safely,
)
from iqoqo_cli.presync import run_presync_check


def _add_instance_flags(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--dir", "-C", default=".", help="Target instance directory (default: .)")
    parser.add_argument("--project", "-p", default=None, help="Explicit Docker Compose project name")
    parser.add_argument("--compose-file", "-f", default=None, help="Explicit Docker Compose file path")
    parser.add_argument("--env-file", default=None, help="Target .env file path (default: <dir>/.env)")


def _run_init(args: argparse.Namespace) -> int:
    instance_dir = Path(args.dir).resolve()
    target_env = Path(args.env_file) if args.env_file else (instance_dir / ".env")
    example_path = Path(args.example_file) if args.example_file else (instance_dir / ".env.example")

    try:
        stage_instance_files(
            instance_dir,
            template_dir=Path(args.template_dir) if getattr(args, "template_dir", None) else None,
            offline=bool(getattr(args, "offline", False)),
        )
    except RuntimeError as exc:
        log_msg(f"ERROR: {exc}", err=True)
        return 1

    domain = args.domain or "localhost:3000"
    clean_domain = clean_domain_name(domain)
    if not check_production_overwrite_guard(
        target_env,
        clean_domain,
        bool(args.non_interactive),
        confirm_domain=getattr(args, "confirm_domain", None),
        yes=bool(getattr(args, "yes", False)),
    ):
        return 1

    _, existing_vars = parse_env_file(target_env)
    lines, result_vars = configure_env_content(
        example_path,
        target_env,
        domain=domain,
        mode=args.mode,
        admin_email=args.admin_email,
        rotate_secrets=bool(args.rotate_secrets),
        existing_vars=existing_vars,
    )
    write_env_file_safely(target_env, lines)

    if is_ai_mode():
        log_msg(f"iqoqo-init: OK env={target_env} mode={args.mode} domain={clean_domain}")
    else:
        log_msg(f"Initialized iqoqo environment at {target_env} (permissions: 0600)")
        for key in ENTROPY_REQUIRED_SECRETS:
            log_msg(f"  {key}: {mask_secret(result_vars.get(key))}")
    return 0


def _dispatch_command(args: argparse.Namespace) -> int:
    """Dispatch parsed CLI subcommands and return exit code."""
    instance_dir = Path(args.dir).resolve()
    compose_file = Path(args.compose_file) if args.compose_file else None
    env_file = Path(args.env_file) if args.env_file else (instance_dir / ".env")
    exit_code = 1

    compose_args_map = {
        "up": ["up", "-d"] + (["--build"] if bool(getattr(args, "build", False)) else []),
        "down": ["down"],
        "status": ["ps"],
    }

    if args.command in ("init", "install"):
        exit_code = _run_init(args)
    elif args.command == "presync":
        exit_code = run_presync_check(env_file, base_url_override=args.base_url)
    elif args.command == "upgrade":
        opts = UpgradeOptions(
            version=args.target_version,
            project=args.project,
            compose_file=compose_file,
            env_file=env_file,
            non_interactive=bool(args.non_interactive),
            confirm_domain=args.confirm_domain,
            yes=bool(args.yes),
            skip_backup=bool(args.skip_backup),
        )
        exit_code = upgrade_instance(instance_dir, opts)
    elif args.command == "backup":
        out = Path(args.output) if args.output else None
        dest = backup_instance_db(instance_dir, output_path=out, project=args.project, compose_file=compose_file, env_file=env_file)
        log_msg(f"Backup written to {dest}")
        exit_code = 0
    elif args.command in compose_args_map:
        exit_code = run_compose(
            instance_dir,
            compose_args_map[args.command],
            project=args.project,
            compose_file=compose_file,
            env_file=env_file,
        ).returncode
    elif args.command == "logs":
        log_args = ["logs", "--tail", str(args.tail)]
        if args.follow:
            log_args.append("-f")
        if args.service:
            log_args.append(args.service)
        exit_code = run_compose(instance_dir, log_args, project=args.project, compose_file=compose_file, env_file=env_file).returncode

    return exit_code


def main(argv: list[str] | None = None) -> int:
    """Primary `iqoqo` multi-instance CLI entrypoint."""
    parser = argparse.ArgumentParser(
        prog="iqoqo",
        description="Multi-instance CLI wrapper for iqoqo deployments.",
    )
    parser.add_argument("--version", action="version", version=f"iqoqo-cli {__version__}")
    subparsers = parser.add_subparsers(dest="command", required=True)

    for cmd_name in ("init", "install"):
        p_init = subparsers.add_parser(cmd_name, help="Initialize or reconfigure an iqoqo instance")
        _add_instance_flags(p_init)
        p_init.add_argument("--domain", "-d", default=None, help="Public domain or hostname")
        p_init.add_argument("--mode", "-m", choices=PROFILES, default="standard", help="Deployment profile")
        p_init.add_argument("--admin-email", "-e", default="admin@iqoqo.local", help="Administrator email")
        p_init.add_argument("--example-file", default=None, help="Path to .env.example template")
        p_init.add_argument("--template-dir", default=None, help="Local directory containing compose/env templates")
        p_init.add_argument("--offline", action="store_true", help="Do not download templates over HTTPS")
        p_init.add_argument("--rotate-secrets", action="store_true", help="Regenerate secrets")
        p_init.add_argument("--non-interactive", action="store_true", help="Run without interactive prompts")
        p_init.add_argument("--yes", action="store_true", help="Confirm non-interactive overwrite")
        p_init.add_argument("--confirm-domain", default=None, help="Confirm production domain for non-interactive overwrite")

    p_presync = subparsers.add_parser("presync", help="Run readiness checks (iqopresync)")
    _add_instance_flags(p_presync)
    p_presync.add_argument("--base-url", default=None, help="Override base URL for HTTP probes")

    p_up = subparsers.add_parser("up", help="Start instance containers")
    _add_instance_flags(p_up)
    p_up.add_argument("--build", action="store_true", help="Rebuild images before starting")

    p_down = subparsers.add_parser("down", help="Stop instance containers")
    _add_instance_flags(p_down)

    p_status = subparsers.add_parser("status", help="Show container status")
    _add_instance_flags(p_status)

    p_logs = subparsers.add_parser("logs", help="Tail container logs")
    _add_instance_flags(p_logs)
    p_logs.add_argument("--follow", "-F", action="store_true", help="Follow log output")
    p_logs.add_argument("--tail", default="100", help="Number of lines to show")
    p_logs.add_argument("service", nargs="?", default=None, help="Optional service name")

    p_upgrade = subparsers.add_parser("upgrade", help="Guarded instance upgrade")
    _add_instance_flags(p_upgrade)
    p_upgrade.add_argument("--version", dest="target_version", default=None, help="Pin IQOQO_VERSION tag")
    p_upgrade.add_argument("--non-interactive", action="store_true", help="Run non-interactively")
    p_upgrade.add_argument("--yes", action="store_true", help="Confirm production upgrade")
    p_upgrade.add_argument("--confirm-domain", default=None, help="Confirm production hostname")
    p_upgrade.add_argument("--skip-backup", action="store_true", help="Skip pre-upgrade DB dump")

    p_backup = subparsers.add_parser("backup", help="Dump instance PostgreSQL database")
    _add_instance_flags(p_backup)
    p_backup.add_argument("--output", "-o", default=None, help="Output SQL file path")

    args = parser.parse_args(argv)
    return _dispatch_command(args)


def installer_main(argv: list[str] | None = None) -> int:
    """`iqoqo-installer` entrypoint delegating to `init`."""
    return main(["init", *(argv if argv is not None else sys.argv[1:])])


def presync_main(argv: list[str] | None = None) -> int:
    """`iqopresync` entrypoint delegating to `presync`."""
    return main(["presync", *(argv if argv is not None else sys.argv[1:])])
