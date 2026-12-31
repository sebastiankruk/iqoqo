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
"""Align item, work intent, and reading-state status CHECK constraints with canonical taxonomy.

Revision ID: v1_4_5_lego_status_checks
Revises: v1_4_0_friends_only_defaults
Create Date: 2026-12-31 20:00:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = "v1_4_5_lego_status_checks"
down_revision = "v1_4_0_friends_only_defaults"
branch_labels = None
depends_on = None

# Frozen canonical status tuples (do NOT import live mutable taxonomy constants).
_CANONICAL_ITEM_STATUSES: tuple[str, ...] = (
    # COLLECTION_STATUSES
    "wish_list",
    "ordered",
    "available",
    "lent",
    "damaged",
    "lost",
    # PROGRESS_STATUSES
    "building",
    "built",
    "dnf",
    "listened",
    "listening",
    "played",
    "playing",
    "read",
    "reading",
    "unread",
    "want_to_build",
    "want_to_listen",
    "want_to_play",
    "want_to_read",
    "want_to_watch",
    "watched",
    "watching",
)

_CANONICAL_WORK_INTENT_STATUSES: tuple[str, ...] = (
    "building",
    "built",
    "dnf",
    "fulfilled",
    "listened",
    "listening",
    "played",
    "playing",
    "read",
    "reading",
    "unread",
    "want_to_build",
    "want_to_listen",
    "want_to_play",
    "want_to_read",
    "want_to_watch",
    "watched",
    "watching",
)

# Legacy pre-v1.4.5 constraint tuples for downgrade().
_LEGACY_ITEM_STATUSES: tuple[str, ...] = (
    "wish_list",
    "ordered",
    "available",
    "lent",
    "damaged",
    "lost",
    "dnf",
    "listened",
    "listening",
    "played",
    "playing",
    "read",
    "reading",
    "unread",
    "want_to_listen",
    "want_to_play",
    "want_to_read",
    "want_to_watch",
    "watched",
    "watching",
)

_LEGACY_WORK_INTENT_STATUSES: tuple[str, ...] = (
    "dnf",
    "fulfilled",
    "listened",
    "listening",
    "played",
    "playing",
    "read",
    "reading",
    "unread",
    "want_to_listen",
    "want_to_play",
    "want_to_read",
    "want_to_watch",
    "watched",
    "watching",
)

_LEGACY_READING_STATE_STATUSES: tuple[str, ...] = (
    "available",
    "lent",
    "borrowed",
    "lost",
    "wish_list",
    "want_to_read",
    "currently_reading",
    "read",
    "dnf",
    "reading",
    "completed",
    "on_hold",
    "unplayed",
    "playing",
    "in_progress",
    "wishlist",
)

# Map retired reading-state values to their canonical equivalents before tightening.
_LEGACY_READING_STATE_MAP: tuple[tuple[str, str], ...] = (
    ("borrowed", "lent"),
    ("currently_reading", "reading"),
    ("completed", "read"),
    ("on_hold", "unread"),
    ("unplayed", "want_to_play"),
    ("in_progress", "reading"),
    ("wishlist", "wish_list"),
)


def _in_clause(column: str, values: tuple[str, ...]) -> str:
    quoted = ", ".join(repr(v) for v in values)
    return f"{column} IN ({quoted})"


def _replace_check_constraint(
    inspector: sa.Inspector,
    table_name: str,
    constraint_name: str,
    expression: str,
    schema: str | None,
) -> None:
    if not inspector.has_table(table_name, schema=schema):
        return
    existing_checks = {c["name"] for c in inspector.get_check_constraints(table_name, schema=schema)}
    with op.batch_alter_table(table_name, schema=schema) as batch_op:
        if constraint_name in existing_checks:
            batch_op.drop_constraint(constraint_name, type_="check")
        batch_op.create_check_constraint(constraint_name, expression)


def _normalize_legacy_reading_state_rows(inspector: sa.Inspector, schema: str | None) -> None:
    if not inspector.has_table("user_item_reading_states", schema=schema):
        return
    table_ref = f'"{schema}"."user_item_reading_states"' if schema else '"user_item_reading_states"'
    bind = op.get_bind()
    for old_val, new_val in _LEGACY_READING_STATE_MAP:
        bind.execute(
            sa.text(f"UPDATE {table_ref} SET status = :new_val WHERE status = :old_val"),
            {"old_val": old_val, "new_val": new_val},
        )


def upgrade() -> None:
    """Update status CHECK constraints to include all canonical taxonomy statuses (incl. LEGO)."""
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    s_inv = "inventory" if bind.dialect.name == "postgresql" else None

    _normalize_legacy_reading_state_rows(inspector, s_inv)

    _replace_check_constraint(
        inspector,
        "items",
        "ck_items_status",
        _in_clause("status", _CANONICAL_ITEM_STATUSES),
        s_inv,
    )
    _replace_check_constraint(
        inspector,
        "user_work_intents",
        "ck_user_work_intents_status",
        _in_clause("status", _CANONICAL_WORK_INTENT_STATUSES),
        s_inv,
    )
    _replace_check_constraint(
        inspector,
        "user_item_reading_states",
        "ck_user_item_reading_states_status",
        _in_clause("status", _CANONICAL_ITEM_STATUSES),
        s_inv,
    )


def downgrade() -> None:
    """Restore pre-v1.4.5 status CHECK constraints.

    Note: Rows using newly added statuses (want_to_build, building, built, or
    reading-state values outside the legacy tuple) must be migrated before
    running downgrade on populated databases.
    """
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    s_inv = "inventory" if bind.dialect.name == "postgresql" else None

    _replace_check_constraint(
        inspector,
        "items",
        "ck_items_status",
        _in_clause("status", _LEGACY_ITEM_STATUSES),
        s_inv,
    )
    _replace_check_constraint(
        inspector,
        "user_work_intents",
        "ck_user_work_intents_status",
        _in_clause("status", _LEGACY_WORK_INTENT_STATUSES),
        s_inv,
    )
    _replace_check_constraint(
        inspector,
        "user_item_reading_states",
        "ck_user_item_reading_states_status",
        _in_clause("status", _LEGACY_READING_STATE_STATUSES),
        s_inv,
    )
