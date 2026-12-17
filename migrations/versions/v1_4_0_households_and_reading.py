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
"""Create household tables, Item.household_id, and UserItemReadingState (C190).

Revision ID: v1_4_0_households_and_reading
Revises: v1_3_4_review_hardening
Create Date: 2026-12-17 02:30:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "v1_4_0_households_and_reading"
down_revision = "v1_3_4_review_hardening"
branch_labels = None
depends_on = None

_ITEM_STATUSES = (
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

_SQLITE_FK_NAMING = {
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
}


def _schemas() -> tuple[str | None, str | None]:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        return ("auth", "inventory")
    return (None, None)


def _idx(schema: str | None, table: str, col: str) -> str:
    return f"ix_{schema}_{table}_{col}" if schema else f"ix_{table}_{col}"


def upgrade() -> None:
    """Create household tables, link Item.household_id, and add UserItemReadingState."""
    auth_schema, inv_schema = _schemas()
    auth_pfx = f"{auth_schema}." if auth_schema else ""
    inv_pfx = f"{inv_schema}." if inv_schema else ""

    op.create_table(
        "households",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("created_by", sa.UUID(), sa.ForeignKey(f"{auth_pfx}users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        schema=auth_schema,
    )
    op.create_index(_idx(auth_schema, "households", "created_by"), "households", ["created_by"], unique=False, schema=auth_schema)

    op.create_table(
        "household_members",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "household_id",
            sa.Integer(),
            sa.ForeignKey(f"{auth_pfx}households.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            sa.UUID(),
            sa.ForeignKey(f"{auth_pfx}users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("role", sa.String(length=20), nullable=False, server_default="member"),
        sa.Column("auto_share_items", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("joined_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("household_id", "user_id", name="uq_household_members_household_user"),
        sa.CheckConstraint("role IN ('owner', 'member')", name="ck_household_members_role"),
        schema=auth_schema,
    )
    op.create_index(
        _idx(auth_schema, "household_members", "household_id"),
        "household_members",
        ["household_id"],
        unique=False,
        schema=auth_schema,
    )
    op.create_index(
        _idx(auth_schema, "household_members", "user_id"),
        "household_members",
        ["user_id"],
        unique=False,
        schema=auth_schema,
    )

    op.create_table(
        "household_invites",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "household_id",
            sa.Integer(),
            sa.ForeignKey(f"{auth_pfx}households.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "created_by",
            sa.UUID(),
            sa.ForeignKey(f"{auth_pfx}users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("role", sa.String(length=20), nullable=False, server_default="member"),
        sa.Column("max_uses", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("uses_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("role IN ('owner', 'member')", name="ck_household_invites_role"),
        sa.CheckConstraint("max_uses >= 1", name="ck_household_invites_max_uses"),
        sa.CheckConstraint("uses_count >= 0", name="ck_household_invites_uses_count"),
        schema=auth_schema,
    )
    op.create_index(
        _idx(auth_schema, "household_invites", "household_id"),
        "household_invites",
        ["household_id"],
        unique=False,
        schema=auth_schema,
    )
    op.create_index(
        _idx(auth_schema, "household_invites", "created_by"),
        "household_invites",
        ["created_by"],
        unique=False,
        schema=auth_schema,
    )
    op.create_index(
        _idx(auth_schema, "household_invites", "token_hash"),
        "household_invites",
        ["token_hash"],
        unique=True,
        schema=auth_schema,
    )

    with op.batch_alter_table("items", schema=inv_schema, naming_convention=_SQLITE_FK_NAMING) as batch_op:
        batch_op.add_column(sa.Column("household_id", sa.Integer(), nullable=True))
        batch_op.create_foreign_key(
            "fk_items_household_id_households",
            "households",
            ["household_id"],
            ["id"],
            referent_schema=auth_schema,
            ondelete="SET NULL",
        )
        batch_op.create_index(_idx(inv_schema, "items", "household_id"), ["household_id"], unique=False)

    status_csv = ", ".join(repr(s) for s in _ITEM_STATUSES)
    op.create_table(
        "user_item_reading_states",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "user_id",
            sa.UUID(),
            sa.ForeignKey(f"{auth_pfx}users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "item_id",
            sa.Integer(),
            sa.ForeignKey(f"{inv_pfx}items.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("status", sa.String(length=50), nullable=False, server_default="want_to_read"),
        sa.Column("reading_sessions", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("total_reading_minutes", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("reading_sessions_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("user_id", "item_id", name="uq_user_item_reading_states_user_item"),
        sa.CheckConstraint(f"status IN ({status_csv})", name="ck_user_item_reading_states_status"),
        schema=inv_schema,
    )
    op.create_index(
        _idx(inv_schema, "user_item_reading_states", "user_id"),
        "user_item_reading_states",
        ["user_id"],
        unique=False,
        schema=inv_schema,
    )
    op.create_index(
        _idx(inv_schema, "user_item_reading_states", "item_id"),
        "user_item_reading_states",
        ["item_id"],
        unique=False,
        schema=inv_schema,
    )


def downgrade() -> None:
    """Drop UserItemReadingState, Item.household_id, and household tables."""
    auth_schema, inv_schema = _schemas()

    op.drop_index(
        _idx(inv_schema, "user_item_reading_states", "item_id"),
        table_name="user_item_reading_states",
        schema=inv_schema,
    )
    op.drop_index(
        _idx(inv_schema, "user_item_reading_states", "user_id"),
        table_name="user_item_reading_states",
        schema=inv_schema,
    )
    op.drop_table("user_item_reading_states", schema=inv_schema)

    with op.batch_alter_table("items", schema=inv_schema, naming_convention=_SQLITE_FK_NAMING) as batch_op:
        batch_op.drop_index(_idx(inv_schema, "items", "household_id"))
        batch_op.drop_constraint("fk_items_household_id_households", type_="foreignkey")
        batch_op.drop_column("household_id")

    op.drop_index(
        _idx(auth_schema, "household_invites", "token_hash"),
        table_name="household_invites",
        schema=auth_schema,
    )
    op.drop_index(
        _idx(auth_schema, "household_invites", "created_by"),
        table_name="household_invites",
        schema=auth_schema,
    )
    op.drop_index(
        _idx(auth_schema, "household_invites", "household_id"),
        table_name="household_invites",
        schema=auth_schema,
    )
    op.drop_table("household_invites", schema=auth_schema)

    op.drop_index(
        _idx(auth_schema, "household_members", "user_id"),
        table_name="household_members",
        schema=auth_schema,
    )
    op.drop_index(
        _idx(auth_schema, "household_members", "household_id"),
        table_name="household_members",
        schema=auth_schema,
    )
    op.drop_table("household_members", schema=auth_schema)

    op.drop_index(_idx(auth_schema, "households", "created_by"), table_name="households", schema=auth_schema)
    op.drop_table("households", schema=auth_schema)
