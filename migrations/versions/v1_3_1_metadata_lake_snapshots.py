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
"""Create catalog.raw_metadata_snapshots table for C160 Metadata Lake.

Revision ID: v1_3_1_metadata_lake_snapshots
Revises: v1_2_0_item_physical_location
Create Date: 2026-12-10 23:12:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "v1_3_1_metadata_lake_snapshots"
down_revision = "v1_2_0_item_physical_location"
branch_labels = None
depends_on = None


def _catalog_schema() -> str | None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        return "catalog"
    return None


def _source_index_name(schema: str | None) -> str:
    return "ix_catalog_raw_metadata_snapshots_source" if schema else "ix_raw_metadata_snapshots_source"


def upgrade() -> None:
    """Create catalog.raw_metadata_snapshots table and deduplication/lookup indexes."""
    schema = _catalog_schema()
    pfx = f"{schema}." if schema else ""
    op.create_table(
        "raw_metadata_snapshots",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("source", sa.String(length=64), nullable=False),
        sa.Column("external_id", sa.String(length=255), nullable=False),
        sa.Column("identifier_norm", sa.String(length=64), nullable=True),
        sa.Column("media_category", sa.String(length=64), nullable=True),
        sa.Column("schema_version", sa.String(length=16), nullable=False, server_default="1.0"),
        sa.Column("payload", sa.JSON().with_variant(JSONB(), "postgresql"), nullable=False),
        sa.Column("payload_sha256", sa.String(length=64), nullable=False),
        sa.Column("fetched_at", sa.DateTime(), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(), nullable=False),
        sa.Column(
            "manifestation_id",
            sa.Integer(),
            sa.ForeignKey(f"{pfx}manifestations.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "work_id",
            sa.Integer(),
            sa.ForeignKey(f"{pfx}works.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.UniqueConstraint("source", "external_id", "payload_sha256", name="uq_raw_metadata_snapshot_dedup"),
        schema=schema,
    )
    op.create_index(_source_index_name(schema), "raw_metadata_snapshots", ["source"], unique=False, schema=schema)
    op.create_index(
        "ix_raw_metadata_snapshots_identifier_norm",
        "raw_metadata_snapshots",
        ["identifier_norm"],
        unique=False,
        schema=schema,
    )
    op.create_index(
        "ix_raw_metadata_snapshots_manifestation_id",
        "raw_metadata_snapshots",
        ["manifestation_id"],
        unique=False,
        schema=schema,
    )
    op.create_index(
        "ix_raw_metadata_snapshots_work_id",
        "raw_metadata_snapshots",
        ["work_id"],
        unique=False,
        schema=schema,
    )


def downgrade() -> None:
    """Drop catalog.raw_metadata_snapshots table and its indexes."""
    schema = _catalog_schema()
    op.drop_index("ix_raw_metadata_snapshots_work_id", table_name="raw_metadata_snapshots", schema=schema)
    op.drop_index("ix_raw_metadata_snapshots_manifestation_id", table_name="raw_metadata_snapshots", schema=schema)
    op.drop_index("ix_raw_metadata_snapshots_identifier_norm", table_name="raw_metadata_snapshots", schema=schema)
    op.drop_index(_source_index_name(schema), table_name="raw_metadata_snapshots", schema=schema)
    op.drop_table("raw_metadata_snapshots", schema=schema)
