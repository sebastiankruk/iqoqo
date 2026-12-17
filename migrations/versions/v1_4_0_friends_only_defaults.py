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
"""Set friends_only server defaults for user visibility columns.

Revision ID: v1_4_0_friends_only_defaults
Revises: v1_4_0_series_decimal_order
Create Date: 2026-12-17 17:00:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = "v1_4_0_friends_only_defaults"
down_revision = "v1_4_0_series_decimal_order"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Update server defaults on auth.users visibility and default_item_visibility to friends_only."""
    bind = op.get_bind()
    is_pg = bind.dialect.name == "postgresql"
    inspector = sa.inspect(bind)
    auth_schema = "auth" if is_pg else None

    if inspector.has_table("users", schema=auth_schema):
        columns = {col["name"] for col in inspector.get_columns("users", schema=auth_schema)}
        with op.batch_alter_table("users", schema=auth_schema) as batch_op:
            if "visibility" in columns:
                batch_op.alter_column(
                    "visibility",
                    existing_type=sa.String(20),
                    server_default="friends_only",
                )
            if "default_item_visibility" in columns:
                batch_op.alter_column(
                    "default_item_visibility",
                    existing_type=sa.String(20),
                    existing_nullable=False,
                    server_default="friends_only",
                )


def downgrade() -> None:
    """Restore previous server defaults on auth.users visibility columns."""
    bind = op.get_bind()
    is_pg = bind.dialect.name == "postgresql"
    inspector = sa.inspect(bind)
    auth_schema = "auth" if is_pg else None

    if inspector.has_table("users", schema=auth_schema):
        columns = {col["name"] for col in inspector.get_columns("users", schema=auth_schema)}
        with op.batch_alter_table("users", schema=auth_schema) as batch_op:
            if "visibility" in columns:
                batch_op.alter_column(
                    "visibility",
                    existing_type=sa.String(20),
                    server_default=None,
                )
            if "default_item_visibility" in columns:
                batch_op.alter_column(
                    "default_item_visibility",
                    existing_type=sa.String(20),
                    existing_nullable=False,
                    server_default="private",
                )
