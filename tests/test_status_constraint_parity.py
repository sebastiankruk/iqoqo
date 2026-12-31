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
"""Alembic-head schema parity tests for status CHECK constraints."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest
import sqlalchemy as sa
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from sqlalchemy.exc import IntegrityError

from app.db.core import ITEM_STATUSES, WORK_INTENT_STATUSES

ROOT_DIR = Path(__file__).resolve().parents[1]
MIGRATIONS_DIR = ROOT_DIR / "migrations"
MIGRATION_PATH = MIGRATIONS_DIR / "versions" / "v1_4_5_lego_status_checks.py"


def _load_migration_module() -> ModuleType:
    spec = importlib.util.spec_from_file_location("v1_4_5_lego_status_checks", MIGRATION_PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _get_script_directory() -> ScriptDirectory:
    cfg = Config(str(MIGRATIONS_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(MIGRATIONS_DIR))
    return ScriptDirectory.from_config(cfg)


def test_alembic_single_linear_head_and_revision_length() -> None:
    """Ensure the migration DAG stays strictly linear with revision IDs <= 32 chars."""
    scripts = _get_script_directory()
    heads = scripts.get_heads()
    assert len(heads) == 1, f"Expected single Alembic head, got {heads}"
    assert heads[0] == "v1_4_5_lego_status_checks"
    for rev in scripts.walk_revisions():
        assert len(rev.revision) <= 32, f"Revision ID exceeds VARCHAR(32): {rev.revision}"


def test_migration_frozen_tuples_match_canonical_taxonomy() -> None:
    """Ensure the head migration's status CHECK tuples match app.db.core exactly."""
    mod = _load_migration_module()
    assert set(mod._CANONICAL_ITEM_STATUSES) == set(ITEM_STATUSES)  # pylint: disable=protected-access
    assert set(mod._CANONICAL_WORK_INTENT_STATUSES) == set(WORK_INTENT_STATUSES)  # pylint: disable=protected-access
    for lego_status in ("want_to_build", "building", "built"):
        assert lego_status in mod._CANONICAL_ITEM_STATUSES  # pylint: disable=protected-access
        assert lego_status in mod._CANONICAL_WORK_INTENT_STATUSES  # pylint: disable=protected-access


def test_upgrade_and_check_constraints_accept_all_canonical_statuses(tmp_path: Path) -> None:
    """Run v1_4_5_lego_status_checks.upgrade() on a pre-v1.4.5 schema and test every status."""
    db_path = tmp_path / "parity.sqlite"
    engine = sa.create_engine(f"sqlite:///{db_path}")
    mod = _load_migration_module()

    legacy_item_csv = ", ".join(repr(s) for s in mod._LEGACY_ITEM_STATUSES)  # pylint: disable=protected-access
    legacy_uwi_csv = ", ".join(repr(s) for s in mod._LEGACY_WORK_INTENT_STATUSES)  # pylint: disable=protected-access
    legacy_rs_csv = ", ".join(repr(s) for s in mod._LEGACY_READING_STATE_STATUSES)  # pylint: disable=protected-access

    with engine.begin() as conn:
        conn.execute(sa.text(f"""
                CREATE TABLE items (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    status VARCHAR(50) NOT NULL,
                    collection_status VARCHAR(50) NOT NULL,
                    CONSTRAINT ck_items_status CHECK (status IN ({legacy_item_csv}))
                )
                """))
        conn.execute(sa.text(f"""
                CREATE TABLE user_work_intents (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    status VARCHAR(50) NOT NULL,
                    CONSTRAINT ck_user_work_intents_status CHECK (status IN ({legacy_uwi_csv}))
                )
                """))
        conn.execute(sa.text(f"""
                CREATE TABLE user_item_reading_states (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    status VARCHAR(50) NOT NULL,
                    CONSTRAINT ck_user_item_reading_states_status CHECK (status IN ({legacy_rs_csv}))
                )
                """))
        # Seed a legacy reading-state value to verify upgrade normalizes it safely.
        conn.execute(sa.text("INSERT INTO user_item_reading_states (status) VALUES ('currently_reading')"))
        conn.execute(sa.text("INSERT INTO user_item_reading_states (status) VALUES ('completed')"))

        # Confirm pre-upgrade constraint rejects LEGO status.
        with pytest.raises(IntegrityError):
            conn.execute(sa.text("INSERT INTO items (status, collection_status) VALUES ('want_to_build', 'available')"))

    with engine.begin() as conn:
        ctx = MigrationContext.configure(conn)
        with Operations.context(ctx):
            mod.upgrade()

    with engine.begin() as conn:
        # Legacy reading-state rows migrated cleanly to canonical values.
        statuses = [row[0] for row in conn.execute(sa.text("SELECT status FROM user_item_reading_states ORDER BY id")).all()]
        assert statuses == ["reading", "read"]

        # Every canonical ITEM_STATUS succeeds on items and user_item_reading_states.
        for status in ITEM_STATUSES:
            conn.execute(
                sa.text("INSERT INTO items (status, collection_status) VALUES (:s, 'available')"),
                {"s": status},
            )
            conn.execute(
                sa.text("INSERT INTO user_item_reading_states (status) VALUES (:s)"),
                {"s": status},
            )

        # Every canonical WORK_INTENT_STATUS succeeds on user_work_intents.
        for status in WORK_INTENT_STATUSES:
            conn.execute(
                sa.text("INSERT INTO user_work_intents (status) VALUES (:s)"),
                {"s": status},
            )

    # Invalid statuses are rejected on all three tables.
    for table_sql in (
        "INSERT INTO items (status, collection_status) VALUES ('invalid_status_xyz', 'available')",
        "INSERT INTO user_work_intents (status) VALUES ('invalid_status_xyz')",
        "INSERT INTO user_item_reading_states (status) VALUES ('invalid_status_xyz')",
    ):
        with engine.begin() as conn:
            with pytest.raises(IntegrityError):
                conn.execute(sa.text(table_sql))

    # Downgrade succeeds cleanly after removing non-legacy rows.
    with engine.begin() as conn:
        conn.execute(sa.text("DELETE FROM items"))
        conn.execute(sa.text("DELETE FROM user_work_intents"))
        conn.execute(sa.text("DELETE FROM user_item_reading_states"))
        ctx = MigrationContext.configure(conn)
        with Operations.context(ctx):
            mod.downgrade()

    with engine.begin() as conn:
        with pytest.raises(IntegrityError):
            conn.execute(sa.text("INSERT INTO items (status, collection_status) VALUES ('want_to_build', 'available')"))
    engine.dispose()
