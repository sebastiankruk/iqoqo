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
"""Idempotent cleanup utility for legacy cross-tier FRBR metadata drift (C170).

Removes carrier/Manifestation keys erroneously copied onto ``Work.meta``
(``publisher``) and Work/Expression keys copied onto ``Manifestation.meta``
(``Authors``, ``mechanics``, ``Mechanics``, ``work_kind``, ``issn``).

Uses keyset SQL pagination (``WHERE id > last_id ORDER BY id LIMIT batch_size``)
so memory stays bounded regardless of catalog size.

Usage:
    python scripts/clean_frbr_meta_drift.py --dry-run
    python scripts/clean_frbr_meta_drift.py --apply
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from typing import Any

from sqlalchemy import exists, or_, select
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.ingest import MANIFESTATION_DISALLOWED_META_KEYS, WORK_DISALLOWED_META_KEYS
from app.db.contributions import Contributor
from app.db.core import Expression, Manifestation, SemanticLink, Work


def _clean_model_meta_batches(
    session: Session,
    model_cls: Any,
    disallowed_keys: frozenset[str],
    *,
    dry_run: bool = True,
    batch_size: int = 500,
) -> tuple[int, int]:
    """Scan ``model_cls`` via keyset pagination and strip disallowed keys from ``meta``."""
    inspected = 0
    cleaned = 0
    last_id = 0

    while True:
        stmt = select(model_cls).where(model_cls.id > last_id).order_by(model_cls.id.asc()).limit(batch_size)
        rows = session.execute(stmt).scalars().all()
        if not rows:
            break

        batch_modified = False
        for row in rows:
            last_id = int(row.id)
            inspected += 1
            meta = row.meta
            if not isinstance(meta, dict) or not any(k in meta for k in disallowed_keys):
                continue
            cleaned += 1
            if not dry_run:
                row.meta = {k: v for k, v in meta.items() if k not in disallowed_keys}
                flag_modified(row, "meta")
                batch_modified = True

        if batch_modified and not dry_run:
            session.commit()

    return inspected, cleaned


def _clean_orphaned_semantic_links_batches(
    session: Session,
    *,
    dry_run: bool = True,
    batch_size: int = 500,
) -> tuple[int, int]:
    """Scan ``SemanticLink`` via keyset pagination and remove rows pointing to deleted entities."""
    inspected = 0
    cleaned = 0
    last_id = 0

    orphan_predicate = or_(
        ~SemanticLink.entity_type.in_(("work", "expression", "manifestation", "contributor")),
        (SemanticLink.entity_type == "work") & ~exists().where(Work.id == SemanticLink.entity_id),
        (SemanticLink.entity_type == "expression") & ~exists().where(Expression.id == SemanticLink.entity_id),
        (SemanticLink.entity_type == "manifestation") & ~exists().where(Manifestation.id == SemanticLink.entity_id),
        (SemanticLink.entity_type == "contributor") & ~exists().where(Contributor.id == SemanticLink.entity_id),
    )

    while True:
        stmt = select(SemanticLink.id).where(SemanticLink.id > last_id).order_by(SemanticLink.id.asc()).limit(batch_size)
        batch_ids = list(session.execute(stmt).scalars().all())
        if not batch_ids:
            break

        inspected += len(batch_ids)
        first_id = int(batch_ids[0])
        last_id = int(batch_ids[-1])

        orphan_stmt = (
            select(SemanticLink)
            .where(
                SemanticLink.id >= first_id,
                SemanticLink.id <= last_id,
                orphan_predicate,
            )
            .order_by(SemanticLink.id.asc())
        )
        orphans = list(session.execute(orphan_stmt).scalars().all())
        if not orphans:
            continue

        cleaned += len(orphans)
        if not dry_run:
            for link in orphans:
                session.delete(link)
            session.commit()

    return inspected, cleaned


def clean_frbr_meta_drift(
    session: Session,
    *,
    dry_run: bool = True,
    batch_size: int = 500,
) -> dict[str, int]:
    """Inspect and optionally strip legacy cross-tier keys from Work/Manifestation meta and orphaned SemanticLinks."""
    works_inspected, works_cleaned = _clean_model_meta_batches(
        session,
        Work,
        WORK_DISALLOWED_META_KEYS,
        dry_run=dry_run,
        batch_size=batch_size,
    )
    manifs_inspected, manifs_cleaned = _clean_model_meta_batches(
        session,
        Manifestation,
        MANIFESTATION_DISALLOWED_META_KEYS,
        dry_run=dry_run,
        batch_size=batch_size,
    )
    links_inspected, links_cleaned = _clean_orphaned_semantic_links_batches(
        session,
        dry_run=dry_run,
        batch_size=batch_size,
    )
    return {
        "works_inspected": works_inspected,
        "works_cleaned": works_cleaned,
        "manifestations_inspected": manifs_inspected,
        "manifestations_cleaned": manifs_cleaned,
        "semantic_links_inspected": links_inspected,
        "orphaned_semantic_links_cleaned": links_cleaned,
    }


def _confirm_production_execution() -> None:
    """Require interactive confirmation of target DB name when running against production."""
    if os.environ.get("FLASK_ENV") != "production":
        return
    db_url = os.environ.get("DATABASE_URL", "")
    target_name = db_url.rsplit("/", 1)[-1].split("?")[0] or "iqoqo"
    entered = input(f"Production environment detected. Type target database name '{target_name}' to proceed: ").strip()
    if entered != target_name:
        raise RuntimeError(f"Confirmation mismatch: expected '{target_name}', got '{entered}'. Aborting.")


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for idempotent FRBR cross-tier metadata drift cleanup."""
    parser = argparse.ArgumentParser(description="Clean cross-tier Work.meta and Manifestation.meta key drift.")
    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument("--dry-run", action="store_true", help="Inspect without mutating DB rows (default).")
    mode_group.add_argument("--apply", action="store_true", help="Persist cleanup updates in batches.")
    parser.add_argument("--batch-size", type=int, default=500, help="Keyset batch size (default: 500).")
    args = parser.parse_args(argv)

    if args.batch_size <= 0:
        raise ValueError("--batch-size must be a positive integer.")

    dry_run = not args.apply
    if not dry_run:
        _confirm_production_execution()

    from app import create_app
    from app.db import db

    app = create_app()
    with app.app_context():
        summary = clean_frbr_meta_drift(db.session, dry_run=dry_run, batch_size=args.batch_size)
        mode_label = "DRY RUN" if dry_run else "APPLIED"
        print(
            f"[{mode_label}] works_inspected={summary['works_inspected']} works_cleaned={summary['works_cleaned']} "
            f"manifestations_inspected={summary['manifestations_inspected']} manifestations_cleaned={summary['manifestations_cleaned']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
