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
"""CLI entrypoint for priority-ordered, non-destructive cover rechecking (C165)."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence

from app import create_app
from app.core.cover_recheck_service import run_cover_recheck


def build_parser() -> argparse.ArgumentParser:
    """Build CLI argument parser for ``scripts/refetch_ai_covers.py``."""
    parser = argparse.ArgumentParser(description="Upgrade missing, placeholder, and AI-generated covers using authoritative providers.")
    parser.add_argument("--dry-run", action="store_true", help="Report candidate counts without modifying covers.")
    parser.add_argument("--limit", type=int, default=None, help="Maximum number of manifestations to check.")
    parser.add_argument(
        "--budget-seconds",
        type=float,
        default=1800.0,
        help="Monotonic wall-clock budget in seconds (default: 1800).",
    )
    parser.add_argument("--media-type", type=str, default=None, help="Filter by Expression content_type.")
    parser.add_argument("--force", action="store_true", help="Bypass cover_recheck_at cooldown.")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Execute cover recheck CLI and print JSON summary."""
    args = build_parser().parse_args(list(argv) if argv is not None else None)
    app = create_app()
    with app.app_context():
        summary = run_cover_recheck(
            limit=args.limit,
            budget_seconds=args.budget_seconds,
            media_type=args.media_type,
            dry_run=args.dry_run,
            force=args.force,
        )
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
