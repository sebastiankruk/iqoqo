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
"""CLI utility to replay Metadata Lake snapshots without external network calls (C160)."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

from sqlalchemy import select

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import create_app
from app.core.metadata_lake_service import MetadataLakeService
from app.db import db
from app.db.core import RawMetadataSnapshot


def replay_snapshots_batch(
    *,
    source: str | None = None,
    limit: int = 100,
    dry_run: bool = True,
) -> dict[str, Any]:
    """Replay up to ``limit`` Metadata Lake snapshots using keyset SQL pagination."""
    processed = 0
    updated = 0
    last_id = 0
    remaining = max(1, limit)

    while remaining > 0:
        batch_limit = min(remaining, 100)
        stmt = (
            select(RawMetadataSnapshot.id).where(RawMetadataSnapshot.id > last_id).order_by(RawMetadataSnapshot.id.asc()).limit(batch_limit)
        )
        if source:
            stmt = stmt.where(RawMetadataSnapshot.source == source.strip().lower())
        ids = list(db.session.execute(stmt).scalars().all())
        if not ids:
            break
        for sid in ids:
            last_id = int(sid)
            processed += 1
            remaining -= 1
            res = MetadataLakeService.replay_snapshot(last_id, dry_run=dry_run)
            if res["updated_fields"]:
                updated += 1
    return {"processed": processed, "updated": updated, "dry_run": dry_run}


def main(argv: list[str] | None = None) -> int:
    """Parse CLI flags and execute Metadata Lake replay."""
    parser = argparse.ArgumentParser(description="Replay Metadata Lake snapshots into FRBR entities offline.")
    parser.add_argument("--source", default=None, help="Filter snapshots by provider source slug.")
    parser.add_argument("--limit", type=int, default=100, help="Maximum number of snapshots to process.")
    parser.add_argument("--dry-run", action="store_true", help="Inspect updates without committing to DB.")
    args = parser.parse_args(argv)

    app = create_app()
    with app.app_context():
        summary = replay_snapshots_batch(source=args.source, limit=args.limit, dry_run=args.dry_run)
    print(f"Processed={summary['processed']} Updated={summary['updated']} DryRun={summary['dry_run']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
