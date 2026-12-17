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
"""Extend work_series_memberships with decimal ordering, labels, and provenance (C189).

Revision ID: v1_4_0_series_decimal_order
Revises: v1_4_0_households_and_reading
Create Date: 2026-12-17 04:10:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "v1_4_0_series_decimal_order"
down_revision = "v1_4_0_households_and_reading"
branch_labels = None
depends_on = None


def _schema() -> str | None:
    bind = op.get_bind()
    return "catalog" if bind.dialect.name == "postgresql" else None


def upgrade() -> None:
    """Add decimal ordering, volume_label, source, external_series_id, and composite index."""
    bind = op.get_bind()
    is_pg = bind.dialect.name == "postgresql"
    schema = "catalog" if is_pg else None
    table_ref = "catalog.work_series_memberships" if is_pg else "work_series_memberships"

    if is_pg:
        op.add_column(
            "work_series_memberships",
            sa.Column("sequence_order", sa.Numeric(10, 3), nullable=False, server_default="0"),
            schema=schema,
        )
        op.add_column(
            "work_series_memberships",
            sa.Column("volume_label", sa.String(length=64), nullable=True),
            schema=schema,
        )
        op.add_column(
            "work_series_memberships",
            sa.Column("source", sa.String(length=50), nullable=False, server_default="manual"),
            schema=schema,
        )
        op.add_column(
            "work_series_memberships",
            sa.Column("external_series_id", sa.String(length=255), nullable=True),
            schema=schema,
        )
    else:
        with op.batch_alter_table("work_series_memberships") as batch_op:
            batch_op.add_column(sa.Column("sequence_order", sa.Numeric(10, 3), nullable=False, server_default="0"))
            batch_op.add_column(sa.Column("volume_label", sa.String(length=64), nullable=True))
            batch_op.add_column(sa.Column("source", sa.String(length=50), nullable=False, server_default="manual"))
            batch_op.add_column(sa.Column("external_series_id", sa.String(length=255), nullable=True))

    op.execute(sa.text(f"UPDATE {table_ref} SET sequence_order = sequence"))
    op.create_index(
        "ix_work_series_memberships_order",
        "work_series_memberships",
        ["series_work_id", "sequence_order", "work_id"],
        unique=False,
        schema=schema,
    )


def downgrade() -> None:
    """Remove decimal ordering, metadata columns, and composite ordering index."""
    bind = op.get_bind()
    is_pg = bind.dialect.name == "postgresql"
    schema = "catalog" if is_pg else None

    op.drop_index("ix_work_series_memberships_order", table_name="work_series_memberships", schema=schema)
    if is_pg:
        op.drop_column("work_series_memberships", "external_series_id", schema=schema)
        op.drop_column("work_series_memberships", "source", schema=schema)
        op.drop_column("work_series_memberships", "volume_label", schema=schema)
        op.drop_column("work_series_memberships", "sequence_order", schema=schema)
    else:
        with op.batch_alter_table("work_series_memberships") as batch_op:
            batch_op.drop_column("external_series_id")
            batch_op.drop_column("source")
            batch_op.drop_column("volume_label")
            batch_op.drop_column("sequence_order")
