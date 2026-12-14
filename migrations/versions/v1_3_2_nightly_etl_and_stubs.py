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
"""Create inventory.etl_plugin_runs and inventory.offline_scan_stubs for C176.

Revision ID: v1_3_2_nightly_etl_and_stubs
Revises: v1_3_1_metadata_lake_snapshots
Create Date: 2026-12-13 17:40:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "v1_3_2_nightly_etl_and_stubs"
down_revision = "v1_3_1_metadata_lake_snapshots"
branch_labels = None
depends_on = None


def _schemas() -> tuple[str | None, str | None, str | None]:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        return ("inventory", "catalog", "auth")
    return (None, None, None)


def _plugin_index_name(inv_schema: str | None) -> str:
    return "ix_inventory_etl_plugin_runs_plugin_name" if inv_schema else "ix_etl_plugin_runs_plugin_name"


def _stub_barcode_index_name(inv_schema: str | None) -> str:
    return "ix_inventory_offline_scan_stubs_barcode" if inv_schema else "ix_offline_scan_stubs_barcode"


def upgrade() -> None:
    """Create etl_plugin_runs and offline_scan_stubs tables and indexes."""
    inv_schema, cat_schema, auth_schema = _schemas()
    cat_pfx = f"{cat_schema}." if cat_schema else ""
    inv_pfx = f"{inv_schema}." if inv_schema else ""
    auth_pfx = f"{auth_schema}." if auth_schema else ""

    op.create_table(
        "etl_plugin_runs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("plugin_name", sa.String(length=64), nullable=False),
        sa.Column("trigger", sa.String(length=32), nullable=False, server_default="nightly"),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="running"),
        sa.Column("started_at", sa.DateTime(), nullable=False),
        sa.Column("finished_at", sa.DateTime(), nullable=True),
        sa.Column("budget_seconds", sa.Integer(), nullable=False, server_default="1800"),
        sa.Column("processed_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("updated_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("failed_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("skipped_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("timed_out", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("summary_json", sa.JSON(), nullable=True),
        schema=inv_schema,
    )
    op.create_index(_plugin_index_name(inv_schema), "etl_plugin_runs", ["plugin_name"], unique=False, schema=inv_schema)
    op.create_index(
        "ix_etl_plugin_runs_plugin_started",
        "etl_plugin_runs",
        ["plugin_name", "started_at"],
        unique=False,
        schema=inv_schema,
    )

    op.create_table(
        "offline_scan_stubs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.UUID(), sa.ForeignKey(f"{auth_pfx}users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("barcode", sa.String(length=128), nullable=False),
        sa.Column("format_hint", sa.String(length=64), nullable=True),
        sa.Column("policy", sa.String(length=32), nullable=False, server_default="owned"),
        sa.Column("client_stub_id", sa.String(length=128), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="pending_enrichment"),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column(
            "resolved_manifestation_id",
            sa.Integer(),
            sa.ForeignKey(f"{cat_pfx}manifestations.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "resolved_item_id",
            sa.Integer(),
            sa.ForeignKey(f"{inv_pfx}items.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("resolved_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint("user_id", "client_stub_id", name="uq_offline_scan_stub_client_id"),
        schema=inv_schema,
    )
    op.create_index(
        _stub_barcode_index_name(inv_schema),
        "offline_scan_stubs",
        ["barcode"],
        unique=False,
        schema=inv_schema,
    )
    op.create_index(
        "ix_offline_scan_stubs_status_created",
        "offline_scan_stubs",
        ["status", "created_at"],
        unique=False,
        schema=inv_schema,
    )
    op.create_index(
        "ix_offline_scan_stubs_user_status",
        "offline_scan_stubs",
        ["user_id", "status"],
        unique=False,
        schema=inv_schema,
    )


def downgrade() -> None:
    """Drop offline_scan_stubs and etl_plugin_runs tables and indexes."""
    inv_schema, _, _ = _schemas()
    op.drop_index("ix_offline_scan_stubs_user_status", table_name="offline_scan_stubs", schema=inv_schema)
    op.drop_index("ix_offline_scan_stubs_status_created", table_name="offline_scan_stubs", schema=inv_schema)
    op.drop_index(_stub_barcode_index_name(inv_schema), table_name="offline_scan_stubs", schema=inv_schema)
    op.drop_table("offline_scan_stubs", schema=inv_schema)

    op.drop_index("ix_etl_plugin_runs_plugin_started", table_name="etl_plugin_runs", schema=inv_schema)
    op.drop_index(_plugin_index_name(inv_schema), table_name="etl_plugin_runs", schema=inv_schema)
    op.drop_table("etl_plugin_runs", schema=inv_schema)
