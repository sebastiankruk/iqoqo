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
"""Harden SemanticLink/UserWorkIntent uniqueness, stub/ETL checks, RoadmapItem cascades, and promoted F3 FTS.

Revision ID: v1_3_4_review_hardening
Revises: v1_3_2_nightly_etl_and_stubs
Create Date: 2026-12-16 12:00:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "v1_3_4_review_hardening"
down_revision = "v1_3_2_nightly_etl_and_stubs"
branch_labels = None
depends_on = None

_SQLITE_FK_NAMING = {
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
}

_OFFLINE_STUB_CHECK = "status IN ('pending_enrichment', 'resolved', 'failed_permanent', 'cancelled')"
_ETL_RUN_CHECK = "status IN ('running', 'completed', 'failed', 'timed_out', 'cancelled')"


def _schemas() -> tuple[str | None, str | None, bool]:
    bind = op.get_bind()
    is_pg = bind.dialect.name == "postgresql"
    return ("catalog" if is_pg else None, "inventory" if is_pg else None, is_pg)


def _deduplicate_semantic_links(cat_pfx: str) -> None:
    op.execute(
        f"""
        DELETE FROM {cat_pfx}semantic_links
        WHERE id IN (
            SELECT id FROM (
                SELECT id,
                       ROW_NUMBER() OVER (
                           PARTITION BY entity_type, entity_id, external_uri
                           ORDER BY CASE WHEN verified THEN 1 ELSE 0 END DESC,
                                    CASE WHEN status = 'accepted' THEN 1 ELSE 0 END DESC,
                                    CASE WHEN match_strategy = 'manual' THEN 1 ELSE 0 END DESC,
                                    COALESCE(confidence, 0) DESC,
                                    id ASC
                       ) AS rn
                FROM {cat_pfx}semantic_links
            ) ranked
            WHERE rn > 1
        )
        """
    )


def _deduplicate_user_work_intents(inv_pfx: str) -> None:
    order_clause = "CASE WHEN status = 'fulfilled' THEN 1 ELSE 0 END ASC, COALESCE(updated_at, created_at) DESC, id ASC"
    # Work-only rows (both expression_id and manifestation_id NULL)
    op.execute(
        f"""
        DELETE FROM {inv_pfx}user_work_intents
        WHERE id IN (
            SELECT id FROM (
                SELECT id,
                       ROW_NUMBER() OVER (
                           PARTITION BY user_id, work_id
                           ORDER BY {order_clause}
                       ) AS rn
                FROM {inv_pfx}user_work_intents
                WHERE expression_id IS NULL AND manifestation_id IS NULL
            ) ranked
            WHERE rn > 1
        )
        """
    )
    # Work + Expression rows (manifestation_id NULL)
    op.execute(
        f"""
        DELETE FROM {inv_pfx}user_work_intents
        WHERE id IN (
            SELECT id FROM (
                SELECT id,
                       ROW_NUMBER() OVER (
                           PARTITION BY user_id, work_id, expression_id
                           ORDER BY {order_clause}
                       ) AS rn
                FROM {inv_pfx}user_work_intents
                WHERE expression_id IS NOT NULL AND manifestation_id IS NULL
            ) ranked
            WHERE rn > 1
        )
        """
    )
    # Work + Manifestation rows (expression_id NULL, manifestation_id NOT NULL)
    op.execute(
        f"""
        DELETE FROM {inv_pfx}user_work_intents
        WHERE id IN (
            SELECT id FROM (
                SELECT id,
                       ROW_NUMBER() OVER (
                           PARTITION BY user_id, work_id, manifestation_id
                           ORDER BY {order_clause}
                       ) AS rn
                FROM {inv_pfx}user_work_intents
                WHERE expression_id IS NULL AND manifestation_id IS NOT NULL
            ) ranked
            WHERE rn > 1
        )
        """
    )


def _recreate_roadmap_fks(bind, s_cat: str | None, s_inv: str | None, is_pg: bool, ondelete: str) -> None:
    inspector = sa.inspect(bind)
    existing_fks = inspector.get_foreign_keys("roadmap_items", schema=s_cat)
    target_cols = {
        "work_id": ("works", s_cat, "fk_roadmap_items_work_id"),
        "expression_id": ("expressions", s_cat, "fk_roadmap_items_expression_id"),
        "manifestation_id": ("manifestations", s_cat, "fk_roadmap_items_manifestation_id"),
        "item_id": ("items", s_inv, "fk_roadmap_items_item_id"),
    }

    if is_pg:
        for fk in existing_fks:
            cols = fk.get("constrained_columns", [])
            fk_name = fk.get("name")
            if fk_name and len(cols) == 1 and cols[0] in target_cols:
                op.drop_constraint(fk_name, "roadmap_items", schema=s_cat, type_="foreignkey")
        for col, (ref_table, ref_schema, fk_name) in target_cols.items():
            op.create_foreign_key(
                fk_name,
                "roadmap_items",
                ref_table,
                [col],
                ["id"],
                ondelete=ondelete,
                source_schema=s_cat,
                referent_schema=ref_schema,
            )
    else:
        to_drop: list[str] = []
        for fk in existing_fks:
            cols = fk.get("constrained_columns", [])
            if len(cols) != 1 or cols[0] not in target_cols:
                continue
            col = cols[0]
            ref_table = fk.get("referred_table") or target_cols[col][0]
            to_drop.append(fk.get("name") or f"fk_roadmap_items_{col}_{ref_table}")
        with op.batch_alter_table("roadmap_items", schema=None, naming_convention=_SQLITE_FK_NAMING) as batch_op:
            for fk_name in to_drop:
                batch_op.drop_constraint(fk_name, type_="foreignkey")
            for col, (ref_table, _ref_schema, fk_name) in target_cols.items():
                batch_op.create_foreign_key(fk_name, ref_table, [col], ["id"], ondelete=ondelete)


def upgrade() -> None:
    """Apply deduplication, uniqueness indexes, status constraints, roadmap cascades, and F3 FTS."""
    bind = op.get_bind()
    s_cat, s_inv, is_pg = _schemas()
    cat_pfx = f"{s_cat}." if s_cat else ""
    inv_pfx = f"{s_inv}." if s_inv else ""
    inspector = sa.inspect(bind)

    # 1. SemanticLink deduplication + unique index on (entity_type, entity_id, external_uri)
    _deduplicate_semantic_links(cat_pfx)
    sem_indexes = {ix["name"] for ix in inspector.get_indexes("semantic_links", schema=s_cat)}
    if "uq_semantic_links_entity_uri" not in sem_indexes:
        op.create_index(
            "uq_semantic_links_entity_uri",
            "semantic_links",
            ["entity_type", "entity_id", "external_uri"],
            unique=True,
            schema=s_cat,
        )

    # 2. UserWorkIntent deduplication + cross-dialect partial unique indexes
    _deduplicate_user_work_intents(inv_pfx)
    intent_indexes = {ix["name"] for ix in inspector.get_indexes("user_work_intents", schema=s_inv)}
    if "uq_user_intent_work_only" not in intent_indexes:
        op.create_index(
            "uq_user_intent_work_only",
            "user_work_intents",
            ["user_id", "work_id"],
            unique=True,
            schema=s_inv,
            postgresql_where=sa.text("expression_id IS NULL AND manifestation_id IS NULL"),
            sqlite_where=sa.text("expression_id IS NULL AND manifestation_id IS NULL"),
        )
    if "uq_user_intent_work_expr" not in intent_indexes:
        op.create_index(
            "uq_user_intent_work_expr",
            "user_work_intents",
            ["user_id", "work_id", "expression_id"],
            unique=True,
            schema=s_inv,
            postgresql_where=sa.text("manifestation_id IS NULL"),
            sqlite_where=sa.text("manifestation_id IS NULL"),
        )
    if "uq_user_intent_work_manif" not in intent_indexes:
        op.create_index(
            "uq_user_intent_work_manif",
            "user_work_intents",
            ["user_id", "work_id", "manifestation_id"],
            unique=True,
            schema=s_inv,
            postgresql_where=sa.text("expression_id IS NULL AND manifestation_id IS NOT NULL"),
            sqlite_where=sa.text("expression_id IS NULL AND manifestation_id IS NOT NULL"),
        )

    # 3. Normalize stray statuses and enforce CheckConstraints on OfflineScanStub and ETLPluginRun
    op.execute(
        f"""
        UPDATE {inv_pfx}offline_scan_stubs
        SET status = 'pending_enrichment'
        WHERE status IS NULL OR status NOT IN ('pending_enrichment', 'resolved', 'failed_permanent', 'cancelled')
        """
    )
    op.execute(
        f"""
        UPDATE {inv_pfx}etl_plugin_runs
        SET status = 'failed'
        WHERE status IS NULL OR status NOT IN ('running', 'completed', 'failed', 'timed_out', 'cancelled')
        """
    )
    stub_checks = {ck["name"] for ck in inspector.get_check_constraints("offline_scan_stubs", schema=s_inv)}
    if "ck_offline_scan_stubs_status" not in stub_checks:
        with op.batch_alter_table("offline_scan_stubs", schema=s_inv) as batch_op:
            batch_op.create_check_constraint("ck_offline_scan_stubs_status", _OFFLINE_STUB_CHECK)

    etl_checks = {ck["name"] for ck in inspector.get_check_constraints("etl_plugin_runs", schema=s_inv)}
    if "ck_etl_plugin_runs_status" not in etl_checks:
        with op.batch_alter_table("etl_plugin_runs", schema=s_inv) as batch_op:
            batch_op.create_check_constraint("ck_etl_plugin_runs_status", _ETL_RUN_CHECK)

    # 4. Update RoadmapItem FRBR FKs to ON DELETE CASCADE
    _recreate_roadmap_fks(bind, s_cat, s_inv, is_pg, "CASCADE")

    # 5. PostgreSQL immutable_unaccent + promoted F3 Manifestation.fts_simple column
    if is_pg:
        op.execute("CREATE EXTENSION IF NOT EXISTS unaccent WITH SCHEMA public")
        op.execute(
            """
            CREATE OR REPLACE FUNCTION public.immutable_unaccent(text)
            RETURNS text AS $$
                SELECT public.unaccent('public.unaccent'::regdictionary, $1);
            $$ LANGUAGE sql IMMUTABLE PARALLEL SAFE STRICT;
            """
        )
        op.execute("DROP INDEX IF EXISTS catalog.ix_manifestations_fts")
        op.execute("ALTER TABLE catalog.manifestations DROP COLUMN IF EXISTS fts_simple CASCADE")
        op.execute(
            """
            ALTER TABLE catalog.manifestations
            ADD COLUMN fts_simple tsvector GENERATED ALWAYS AS (
                to_tsvector('simple'::regconfig,
                    public.immutable_unaccent((COALESCE(isbn13, ''::character varying))::text) || ' '::text ||
                    public.immutable_unaccent((COALESCE(upc, ''::character varying))::text) || ' '::text ||
                    public.immutable_unaccent((COALESCE(ean, ''::character varying))::text) || ' '::text ||
                    public.immutable_unaccent((COALESCE(publisher, ''::character varying))::text) || ' '::text ||
                    public.immutable_unaccent((COALESCE(label, ''::character varying))::text) || ' '::text ||
                    public.immutable_unaccent((COALESCE(barcode, ''::character varying))::text) || ' '::text ||
                    public.immutable_unaccent((COALESCE(catalog_number, ''::character varying))::text) || ' '::text ||
                    public.immutable_unaccent((COALESCE(format_type, ''::character varying))::text) || ' '::text ||
                    public.immutable_unaccent((COALESCE(format, ''::character varying))::text) || ' '::text ||
                    public.immutable_unaccent((COALESCE(issue_number, ''::character varying))::text) || ' '::text ||
                    public.immutable_unaccent((COALESCE(volume, ''::character varying))::text) || ' '::text ||
                    public.immutable_unaccent((COALESCE(full_barcode, ''::character varying))::text) || ' '::text ||
                    public.immutable_unaccent(COALESCE((meta ->> 'publisher'::text), ''::text)) || ' '::text ||
                    public.immutable_unaccent(COALESCE((meta ->> 'alt_title'::text), ''::text))
                )
            ) STORED
            """
        )
        op.execute("CREATE INDEX IF NOT EXISTS ix_manifestations_fts ON catalog.manifestations USING gin(fts_simple)")


def downgrade() -> None:
    """Revert constraints, indexes, roadmap FKs, and F3 FTS column changes."""
    bind = op.get_bind()
    s_cat, s_inv, is_pg = _schemas()
    inspector = sa.inspect(bind)

    if is_pg:
        op.execute("DROP INDEX IF EXISTS catalog.ix_manifestations_fts")
        op.execute("ALTER TABLE catalog.manifestations DROP COLUMN IF EXISTS fts_simple CASCADE")
        op.execute(
            """
            ALTER TABLE catalog.manifestations
            ADD COLUMN fts_simple tsvector GENERATED ALWAYS AS (
                to_tsvector('simple'::regconfig,
                    public.immutable_unaccent(COALESCE(isbn13, '')) || ' ' ||
                    public.immutable_unaccent(COALESCE(meta->>'publisher', '')) || ' ' ||
                    public.immutable_unaccent(COALESCE(meta->>'alt_title', ''))
                )
            ) STORED
            """
        )
        op.execute("CREATE INDEX IF NOT EXISTS ix_manifestations_fts ON catalog.manifestations USING gin(fts_simple)")
        op.execute(
            """
            CREATE OR REPLACE FUNCTION immutable_unaccent(text)
            RETURNS text AS $$
                SELECT public.unaccent($1);
            $$ LANGUAGE sql IMMUTABLE PARALLEL SAFE STRICT;
            """
        )

    _recreate_roadmap_fks(bind, s_cat, s_inv, is_pg, "RESTRICT")

    etl_checks = {ck["name"] for ck in inspector.get_check_constraints("etl_plugin_runs", schema=s_inv)}
    if "ck_etl_plugin_runs_status" in etl_checks:
        with op.batch_alter_table("etl_plugin_runs", schema=s_inv) as batch_op:
            batch_op.drop_constraint("ck_etl_plugin_runs_status", type_="check")

    stub_checks = {ck["name"] for ck in inspector.get_check_constraints("offline_scan_stubs", schema=s_inv)}
    if "ck_offline_scan_stubs_status" in stub_checks:
        with op.batch_alter_table("offline_scan_stubs", schema=s_inv) as batch_op:
            batch_op.drop_constraint("ck_offline_scan_stubs_status", type_="check")

    intent_indexes = {ix["name"] for ix in inspector.get_indexes("user_work_intents", schema=s_inv)}
    if "uq_user_intent_work_manif" in intent_indexes:
        op.drop_index("uq_user_intent_work_manif", table_name="user_work_intents", schema=s_inv)
    if not is_pg:
        if "uq_user_intent_work_expr" in intent_indexes:
            op.drop_index("uq_user_intent_work_expr", table_name="user_work_intents", schema=s_inv)
        if "uq_user_intent_work_only" in intent_indexes:
            op.drop_index("uq_user_intent_work_only", table_name="user_work_intents", schema=s_inv)

    sem_indexes = {ix["name"] for ix in inspector.get_indexes("semantic_links", schema=s_cat)}
    if "uq_semantic_links_entity_uri" in sem_indexes:
        op.drop_index("uq_semantic_links_entity_uri", table_name="semantic_links", schema=s_cat)
