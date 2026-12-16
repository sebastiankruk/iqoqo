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
"""Unified PostgreSQL schema and extension bootstrapper for CI and Make targets."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from app.db.env import bootstrap_postgres_schemas  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    """Create canonical iqoqo schemas and unaccent extension when targeting PostgreSQL."""
    parser = argparse.ArgumentParser(description="Bootstrap iqoqo PostgreSQL schemas and extensions.")
    parser.add_argument("--database-url", default=None, help="Target PostgreSQL URL (defaults to DATABASE_URL env).")
    args = parser.parse_args(argv)
    db_url = args.database_url or os.environ.get("DATABASE_URL", "")
    if not db_url:
        return 0
    bootstrap_postgres_schemas(db_url)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
