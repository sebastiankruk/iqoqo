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
"""Dialect-aware search service.

Routes queries to PostgreSQL FTS when available, with ILIKE fallback for SQLite.
"""

import dataclasses
import logging
import re
import unicodedata
from dataclasses import dataclass
from typing import Any

from sqlalchemy import bindparam, exists, select, text
from sqlalchemy.dialects.postgresql import JSONB

from app.api.filters import CatalogFilterBuilder, escape_ilike_term
from app.db import db
from app.db.contributions import Contributor, ExpressionContribution, WorkContribution
from app.db.env import is_postgresql_url
from app.db.models import Expression, Item, Manifestation, Work

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Schema prefixes — mirrors the logic in app/db/core.py.
# Raw SQL must qualify table names when PostgreSQL named schemas are in use.
# ---------------------------------------------------------------------------
_USE_PG = is_postgresql_url()
_CATALOG = "catalog." if _USE_PG else ""
_INVENTORY = "inventory." if _USE_PG else ""
_ALLOWED_SCHEMA_PREFIXES = frozenset({("", ""), ("catalog.", "inventory.")})


def _validated_schema_prefixes() -> tuple[str, str]:
    """Fail closed unless raw SQL uses the application's fixed schema pair."""
    prefixes = (_CATALOG, _INVENTORY)
    if prefixes not in _ALLOWED_SCHEMA_PREFIXES:
        raise ValueError("Unexpected database schema prefix configuration")
    return prefixes


_UNICODE_ESCAPE_RE = re.compile(r"\\u([0-9a-fA-F]{4})")


def normalize_diacritics(s: str) -> str:
    """Normalize text by folding diacritics / accents (e.g. 'miłość' -> 'milosc').

    JSON columns serialise non-ASCII characters as ``\\uXXXX`` escapes, so a
    ``CAST(meta AS TEXT)`` holds ``Mr\\u00f3z`` rather than ``Mróz``. Such escapes
    are decoded first so the folded text matches an unaccented query.
    """
    if not s:
        return ""
    if "\\u" in s:
        s = _UNICODE_ESCAPE_RE.sub(lambda m: chr(int(m.group(1), 16)), s)
    table = str.maketrans(
        {
            "ł": "l",
            "Ł": "L",
            "ø": "o",
            "Ø": "O",
            "đ": "d",
            "Đ": "D",
            "ß": "ss",
            "æ": "ae",
            "Æ": "AE",
            "œ": "oe",
            "Œ": "OE",
        }
    )
    translated = s.translate(table)
    return "".join(c for c in unicodedata.normalize("NFD", translated) if unicodedata.category(c) != "Mn")


def sanitize_search_query(q: str) -> str:
    """Canonicalize apostrophe variants (’ ‘ ʼ -> ') and strip whitespace."""
    if not q:
        return ""
    return q.translate(str.maketrans("’‘ʼ", "'''")).strip()


def _meta_text(column: Any) -> Any:
    """Return *column* (a JSON meta column) as searchable text.

    ``json`` columns keep the ``\\uXXXX`` escapes SQLAlchemy wrote, which no
    server-side unaccent can fold. On PostgreSQL the column is routed through
    ``jsonb`` whose text output holds the real characters; SQLite relies on the
    registered ``unaccent`` function decoding the escapes instead.
    """
    if db.engine.dialect.name == "postgresql":
        return db.cast(db.cast(column, JSONB), db.String)
    return db.cast(column, db.String)


def build_ilike_search_clause(q: str) -> Any:
    """Diacritic-insensitive ILIKE filter over Work, Manifestation and Contributors.

    Requires ``Work`` and ``Manifestation`` in the enclosing query's FROM list.
    Contributors are matched through correlated ``EXISTS`` subqueries so a work
    with several contributors cannot multiply result rows or inflate totals.
    Shared by the item and manifestation ILIKE backends so they cannot drift.
    """
    escaped_q = escape_ilike_term(q)
    search_term = f"%{escaped_q}%"
    norm_term = f"%{normalize_diacritics(escaped_q)}%"
    raw_patterns = [search_term]
    norm_patterns = [norm_term]
    words = [escape_ilike_term(w) for w in q.split() if w.strip()]
    if len(words) > 1:
        # 'Garcia Marquez' -> '%Garcia%Marquez%'
        raw_patterns.append("%" + "%".join(words) + "%")
        norm_patterns.append("%" + "%".join(normalize_diacritics(w) for w in words) + "%")

    unaccent_func = db.func.immutable_unaccent

    def match(expr: Any) -> Any:
        return db.or_(
            *[expr.ilike(p, escape="\\") for p in raw_patterns],
            *[unaccent_func(expr).ilike(p, escape="\\") for p in norm_patterns],
        )

    work_contributor = exists(
        select(1)
        .select_from(WorkContribution)
        .join(Contributor, Contributor.id == WorkContribution.contributor_id)
        .where(WorkContribution.work_id == Work.id, match(Contributor.name))
    )
    expression_contributor = exists(
        select(1)
        .select_from(ExpressionContribution)
        .join(Contributor, Contributor.id == ExpressionContribution.contributor_id)
        .where(ExpressionContribution.expression_id == Expression.id, match(Contributor.name))
    )
    return db.or_(
        match(Work.title),
        match(Manifestation.label),
        match(Manifestation.publisher),
        match(_meta_text(Manifestation.meta["title"])),
        match(_meta_text(Manifestation.meta["alt_title"])),
        match(_meta_text(Manifestation.meta["publisher"])),
        match(_meta_text(Manifestation.meta["label"])),
        match(_meta_text(Manifestation.meta["tags"])),
        match(_meta_text(Manifestation.meta["genres"])),
        match(_meta_text(Work.meta["authors"])),
        match(_meta_text(Work.meta["author"])),
        match(_meta_text(Work.meta["tags"])),
        match(_meta_text(Work.meta["genres"])),
        match(Manifestation.publisher),
        match(Manifestation.label),
        Manifestation.isbn13.ilike(search_term),
        Manifestation.ean.ilike(search_term),
        Manifestation.upc.ilike(search_term),
        Manifestation.barcode.ilike(search_term),
        Manifestation.catalog_number.ilike(search_term),
        work_contributor,
        expression_contributor,
    )


@dataclass(frozen=True)
class ItemSearchFilters:
    """The filter set shared by the item-search backends.

    These parameters were previously passed individually to
    ``_pg_item_fts`` and ``_ilike_item_search``. A sixteen-parameter positional
    run is where a call site stops being readable: ``borrowed_only`` and
    ``missing_cover`` are both ``bool``, so passing one where the other belongs
    is invisible to a type checker and produces wrong rows rather than an error.

    Grouping them also stops the two backends drifting. When the filter list
    lived in two signatures, adding one to the PostgreSQL path and forgetting
    the SQLite path was a silent behaviour split between deployments.

    Frozen so a filter set cannot be mutated while a query is being built.
    """

    statuses: list[str] | None = None
    category: list[str] | None = None
    format_filter: list[str] | None = None
    borrowed_only: bool = False
    missing_cover: bool = False
    missing_id: bool = False
    has_map: bool = False
    tags: list[str] | None = None
    collections: list[str] | None = None
    genres: list[str] | None = None
    publishers: list[str] | None = None
    lod_authority: str | None = None
    lod_status: str | None = None
    owner_only: bool = False
    include_hidden: bool = True
    scope: str = "personal"
    friend_ids: list[Any] | None = None
    household_ids: list[int] | None = None
    visibility: list[str] | None = None
    locations: list[str] | None = None
    excluded_formats: tuple[str, ...] | list[str] | None = None
    expression_kind: tuple[str, ...] | list[str] | None = None


class SearchService:
    """Entry points for item and manifestation search.

    Dispatches to PostgreSQL full-text search when the dialect and the filter set
    allow it, and to ILIKE otherwise. The two backends must return equivalent
    results for the same query; :class:`ItemSearchFilters` is shared between them
    so a filter cannot be added to one and forgotten in the other."""

    @staticmethod
    def search_manifestations(  # pylint: disable=too-many-arguments,too-many-positional-arguments
        q: str,
        limit: int,
        offset: int,
        category: list[str] | None = None,
        expression_kind: list[str] | None = None,
        format_filter: list[str] | None = None,
        missing_cover: bool = False,
        missing_id: bool = False,
        tags: list[str] | None = None,
        collections: list[str] | None = None,
        genres: list[str] | None = None,
        publishers: list[str] | None = None,
        statuses: list[str] | None = None,
        ownership: list[str] | None = None,
        user_id: Any = None,
        lod_authority: str | None = None,
        lod_status: str | None = None,
        has_map: bool = False,
    ) -> tuple[int, list[int]]:
        """Returns (total_count, list_of_manifestation_ids) ordered by relevance."""
        q = sanitize_search_query(q)
        if not q:
            return 0, []

        if db.engine.dialect.name == "postgresql" and not (
            expression_kind
            or tags
            or collections
            or genres
            or publishers
            or statuses
            or ownership
            or has_map
            or lod_authority
            or lod_status
        ):
            try:
                return SearchService._pg_manifestation_fts(q, limit, offset, category, format_filter, missing_cover, missing_id)
            except (db.exc.SQLAlchemyError, db.exc.DBAPIError) as exc:
                logger.exception("PostgreSQL FTS failed, falling back to ILIKE", exc_info=exc)
                db.session.rollback()

        return SearchService._ilike_manifestation_search(
            q,
            limit,
            offset,
            category,
            format_filter,
            missing_cover,
            missing_id,
            expression_kind=expression_kind,
            tags=tags,
            collections=collections,
            genres=genres,
            publishers=publishers,
            statuses=statuses,
            ownership=ownership,
            user_id=user_id,
            lod_authority=lod_authority,
            lod_status=lod_status,
            has_map=has_map,
        )

    @staticmethod
    def search_items(
        q: str,
        user_id: Any,
        limit: int,
        offset: int,
        filters: ItemSearchFilters | None = None,
        **kwargs: Any,
    ) -> tuple[int, list[dict]]:
        """Returns (total_count, list_of_item_data_mappings) ordered by relevance.

        Args:
            q: The free-text query, sanitised below.
            user_id: Owner whose items are searched.
            limit: Maximum rows to return.
            offset: Row offset for pagination.
            filters: The filter set. Built from *kwargs* when omitted, so
                existing keyword call sites keep working unchanged while new
                callers can pass a typed value.
            **kwargs: Any :class:`ItemSearchFilters` field, accepted for
                backwards compatibility with the pre-DTO signature.
        """
        if filters is None:
            # The field names are checked explicitly rather than filtered out: a
            # typo'd filter must raise, because silently ignoring
            # ``missing_covr=True`` would widen the result set and look correct.
            unknown = set(kwargs) - {f.name for f in dataclasses.fields(ItemSearchFilters)}
            if unknown:
                raise TypeError(f"search_items() got unexpected keyword arguments: {sorted(unknown)}")
            filters = ItemSearchFilters(**kwargs)

        q = sanitize_search_query(q)
        if not q:
            return 0, []

        # Full-text search cannot express the facet filters, so a query carrying
        # any of them is routed to ILIKE rather than silently dropping them.
        has_facets = bool(
            filters.tags
            or filters.collections
            or filters.genres
            or filters.publishers
            or filters.has_map
            or filters.lod_authority
            or filters.lod_status
        )

        if db.engine.dialect.name == "postgresql" and not has_facets:
            try:
                return SearchService._pg_item_fts(q, user_id, limit, offset, filters)
            except (db.exc.SQLAlchemyError, db.exc.DBAPIError) as exc:
                logger.exception("PostgreSQL FTS failed for items, falling back to ILIKE", exc_info=exc)
                db.session.rollback()

        return SearchService._ilike_item_search(q, user_id, limit, offset, filters)

    @staticmethod
    def _pg_manifestation_fts(
        q: str,
        limit: int,
        offset: int,
        category: list[str] | None = None,
        format_filter: list[str] | None = None,
        missing_cover: bool = False,
        missing_id: bool = False,
    ) -> tuple[int, list[int]]:
        catalog_prefix, _ = _validated_schema_prefixes()
        w_tsvector_expr = "w.fts_simple"
        m_tsvector_expr = "m.fts_simple"
        w_search_vector_expr = "w.search_vector"
        tsquery_expr = "websearch_to_tsquery('simple', public.immutable_unaccent(:q))"
        params = {"q": q, "limit": limit, "offset": offset}

        contributor_search_sql = f"""
            EXISTS (
                SELECT 1 FROM {catalog_prefix}work_contributions wc
                JOIN {catalog_prefix}contributors c ON c.id = wc.contributor_id
                WHERE wc.work_id = w.id
                AND to_tsvector('simple', public.immutable_unaccent(c.name)) @@ {tsquery_expr}
            )
            OR EXISTS (
                SELECT 1 FROM {catalog_prefix}expression_contributions ec
                JOIN {catalog_prefix}contributors c ON c.id = ec.contributor_id
                WHERE ec.expression_id = e.id
                AND to_tsvector('simple', public.immutable_unaccent(c.name)) @@ {tsquery_expr}
            )
            OR to_tsvector('simple', public.immutable_unaccent(
                coalesce((w.meta::jsonb) ->> 'authors', '') || ' ' ||
                coalesce((w.meta::jsonb) ->> 'author', '') || ' ' ||
                coalesce((w.meta::jsonb) ->> 'tags', '') || ' ' ||
                coalesce((w.meta::jsonb) ->> 'genres', '') || ' ' ||
                coalesce((m.meta::jsonb) ->> 'tags', '') || ' ' ||
                coalesce((m.meta::jsonb) ->> 'genres', '')
            )) @@ {tsquery_expr}
        """

        extra_filters_sql = ""
        if category:
            from app.core.taxonomy import MIXED_MEDIA_FORMAT_CATEGORIES

            cat_list = [str(c).strip().lower() for c in category if str(c).strip()]
            params["category"] = tuple(cat_list)
            mixed_fmts = tuple(sorted({fmt for fmt, cats in MIXED_MEDIA_FORMAT_CATEGORIES.items() if any(c in cats for c in cat_list)}))
            if mixed_fmts:
                params["cat_mixed_formats"] = mixed_fmts
                extra_filters_sql += " AND (e.content_type IN :category" " OR LOWER(TRIM(COALESCE(m.format, ''))) IN :cat_mixed_formats)"
            else:
                extra_filters_sql += " AND e.content_type IN :category"
        if format_filter:
            from app.core.format_normalizer import expand_format_filter, filter_includes_null_format

            expanded_fmt = expand_format_filter(format_filter) or format_filter
            params["format_filter"] = tuple(str(f).strip().lower() for f in expanded_fmt if str(f).strip())
            fmt_coalesce = "LOWER(COALESCE(m.format, m.format_type, m.meta ->> 'format'))"
            if filter_includes_null_format(format_filter):
                extra_filters_sql += (
                    f" AND ({fmt_coalesce} IN :format_filter OR COALESCE(m.format, m.format_type, m.meta ->> 'format') IS NULL)"
                )
            else:
                extra_filters_sql += f" AND {fmt_coalesce} IN :format_filter"
        if missing_cover:
            extra_filters_sql += (
                " AND (m.cover_url IS NULL OR m.cover_url = '') AND (m.meta ->> 'cover_url' IS NULL OR m.meta ->> 'cover_url' = '')"
            )
        if missing_id:
            extra_filters_sql += (
                " AND (m.isbn13 IS NULL OR m.isbn13 = '')"
                " AND (m.upc IS NULL OR m.upc = '')"
                " AND (m.ean IS NULL OR m.ean = '')"
                " AND (m.barcode IS NULL OR m.barcode = '')"
                " AND (m.catalog_number IS NULL OR m.catalog_number = '')"
                " AND (m.meta ->> 'barcode' IS NULL OR m.meta ->> 'barcode' = '')"
                " AND (m.meta ->> 'catalog_number' IS NULL OR m.meta ->> 'catalog_number' = '')"
            )

        count_sql = f"""
        SELECT count(*) FROM {catalog_prefix}manifestations m
        JOIN {catalog_prefix}expressions e ON e.id = m.expression_id
        JOIN {catalog_prefix}works w ON w.id = e.work_id
        WHERE ({w_tsvector_expr} @@ {tsquery_expr} OR {m_tsvector_expr} @@ {tsquery_expr} OR {w_search_vector_expr} @@ {tsquery_expr} OR {contributor_search_sql})
        {extra_filters_sql}
        """
        rows_sql = f"""
        SELECT m.id, ts_rank({w_tsvector_expr} || {m_tsvector_expr} || coalesce({w_search_vector_expr}, ''::tsvector), {tsquery_expr}) as rank
        FROM {catalog_prefix}manifestations m
        JOIN {catalog_prefix}expressions e ON e.id = m.expression_id
        JOIN {catalog_prefix}works w ON w.id = e.work_id
        WHERE ({w_tsvector_expr} @@ {tsquery_expr} OR {m_tsvector_expr} @@ {tsquery_expr} OR {w_search_vector_expr} @@ {tsquery_expr} OR {contributor_search_sql})
        {extra_filters_sql}
        ORDER BY rank DESC, m.id DESC
        LIMIT :limit OFFSET :offset
        """
        count_stmt = text(count_sql)
        rows_stmt = text(rows_sql)
        if category:
            count_stmt = count_stmt.bindparams(bindparam("category", expanding=True))
            rows_stmt = rows_stmt.bindparams(bindparam("category", expanding=True))
        if format_filter:
            count_stmt = count_stmt.bindparams(bindparam("format_filter", expanding=True))
            rows_stmt = rows_stmt.bindparams(bindparam("format_filter", expanding=True))

        total = int(db.session.execute(count_stmt, params).scalar() or 0)
        result_ids = [row[0] for row in db.session.execute(rows_stmt, params).all()]
        return total, result_ids

    @staticmethod
    def _ilike_manifestation_search(  # pylint: disable=too-many-arguments,too-many-positional-arguments
        q: str,
        limit: int,
        offset: int,
        category: list[str] | None = None,
        format_filter: list[str] | None = None,
        missing_cover: bool = False,
        missing_id: bool = False,
        expression_kind: list[str] | None = None,
        tags: list[str] | None = None,
        collections: list[str] | None = None,
        genres: list[str] | None = None,
        publishers: list[str] | None = None,
        statuses: list[str] | None = None,
        ownership: list[str] | None = None,
        user_id: Any = None,
        lod_authority: str | None = None,
        lod_status: str | None = None,
        has_map: bool = False,
    ) -> tuple[int, list[int]]:
        base_query = (
            db.session.query(Manifestation.id)
            .join(Expression, Manifestation.expression_id == Expression.id)
            .join(Work, Expression.work_id == Work.id)
            .filter(build_ilike_search_clause(q))
        )
        # The ILIKE path historically applied the narrower ``Item.status IN
        # (...)`` predicate rather than the full taxonomy semantics, hence
        # ``statuses_style="progress_only"``.
        base_query = CatalogFilterBuilder(base_query, user_id=user_id, statuses_style="progress_only").apply(
            category=category,
            expression_kind=expression_kind,
            fmt=format_filter,
            tags=tags,
            collections=collections,
            genres=genres,
            publishers=publishers,
            statuses=statuses,
            ownership=ownership,
            missing_cover=missing_cover,
            missing_id=missing_id,
            has_map=has_map,
            lod_authority=lod_authority,
            lod_status=lod_status,
        )

        total = base_query.count()
        result_ids = [row[0] for row in base_query.order_by(Manifestation.id.desc()).limit(limit).offset(offset).all()]
        return total, result_ids

    @staticmethod
    def _pg_item_fts(
        q: str,
        user_id: Any,
        limit: int,
        offset: int,
        filters: ItemSearchFilters,
    ) -> tuple[int, list[dict]]:
        # Unpacked into locals so the raw SQL below reads as it did before the
        # DTO. Only the first six fields are unpacked: this backend is reached
        # only when `search_items` has established that no facet filter is set,
        # because hand-written SQL cannot express them. Unpacking the rest
        # would imply they are honoured here.
        (
            statuses,
            category,
            format_filter,
            borrowed_only,
            missing_cover,
            missing_id,
        ) = dataclasses.astuple(
            filters
        )[:6]
        catalog_prefix, inventory_prefix = _validated_schema_prefixes()
        w_tsvector_expr = "w.fts_simple"
        m_tsvector_expr = "m.fts_simple"
        w_search_vector_expr = "w.search_vector"
        tsquery_expr = "websearch_to_tsquery('simple', public.immutable_unaccent(:q))"

        contributor_search_sql = f"""
            EXISTS (
                SELECT 1 FROM {catalog_prefix}work_contributions wc
                JOIN {catalog_prefix}contributors c ON c.id = wc.contributor_id
                WHERE wc.work_id = w.id
                AND to_tsvector('simple', public.immutable_unaccent(c.name)) @@ {tsquery_expr}
            )
            OR EXISTS (
                SELECT 1 FROM {catalog_prefix}expression_contributions ec
                JOIN {catalog_prefix}contributors c ON c.id = ec.contributor_id
                WHERE ec.expression_id = e.id
                AND to_tsvector('simple', public.immutable_unaccent(c.name)) @@ {tsquery_expr}
            )
            OR to_tsvector('simple', public.immutable_unaccent(
                coalesce((w.meta::jsonb) ->> 'authors', '') || ' ' ||
                coalesce((w.meta::jsonb) ->> 'author', '') || ' ' ||
                coalesce((w.meta::jsonb) ->> 'tags', '') || ' ' ||
                coalesce((w.meta::jsonb) ->> 'genres', '') || ' ' ||
                coalesce((m.meta::jsonb) ->> 'tags', '') || ' ' ||
                coalesce((m.meta::jsonb) ->> 'genres', '')
            )) @@ {tsquery_expr}
        """

        params = {"q": q, "limit": limit, "offset": offset, "user_id": user_id}
        if filters.scope == "friends":
            if filters.friend_ids:
                params["friend_ids"] = tuple(str(fid) for fid in filters.friend_ids)
                extra_filters_sql = " AND i.owner_id IN :friend_ids AND i.visibility IN ('public', 'friends_only', 'shared')"
            else:
                extra_filters_sql = " AND 1=0"
        elif filters.scope == "household":
            if filters.household_ids:
                params["household_ids"] = tuple(int(hid) for hid in filters.household_ids)
                extra_filters_sql = " AND i.household_id IN :household_ids"
            else:
                extra_filters_sql = " AND 1=0"
        elif borrowed_only:
            extra_filters_sql = " AND i.lent_to_user_id = :user_id"
        elif filters.owner_only:
            extra_filters_sql = " AND i.owner_id = :user_id"
        else:
            extra_filters_sql = " AND (i.owner_id = :user_id OR i.lent_to_user_id = :user_id)"

        if statuses:
            params["statuses"] = tuple(statuses)
            extra_filters_sql += " AND (i.status IN :statuses OR i.collection_status IN :statuses)"

        if category:
            from app.core.taxonomy import MIXED_MEDIA_FORMAT_CATEGORIES

            cat_set = {str(c).strip().lower() for c in category if str(c).strip()}
            mixed_formats = tuple(fmt for fmt, cats in MIXED_MEDIA_FORMAT_CATEGORIES.items() if any(c in cat_set for c in cats))
            params["category"] = tuple(category)
            if mixed_formats:
                params["mixed_category_formats"] = mixed_formats
                extra_filters_sql += (
                    " AND (e.content_type IN :category"
                    " OR LOWER(COALESCE(m.format, m.format_type, m.meta ->> 'format')) IN :mixed_category_formats)"
                )
            else:
                extra_filters_sql += " AND e.content_type IN :category"

        if filters.expression_kind:
            from app.db.core import EXPRESSION_KINDS

            valid_kinds = set(EXPRESSION_KINDS) | {"studio"}
            kind_sql_parts: list[str] = []
            exact_kinds: list[str] = []
            for raw_k in filters.expression_kind:
                k_norm = str(raw_k).strip().lower()
                if k_norm not in valid_kinds:
                    continue
                if k_norm == "studio":
                    kind_sql_parts.append("e.kind IS NULL")
                else:
                    exact_kinds.append(k_norm)
            if exact_kinds:
                params["expression_kinds"] = tuple(exact_kinds)
                kind_sql_parts.append("e.kind IN :expression_kinds")
            if kind_sql_parts:
                extra_filters_sql += f" AND ({' OR '.join(kind_sql_parts)})"
            else:
                extra_filters_sql += " AND 1=0"

        if format_filter:
            from app.core.format_normalizer import expand_format_filter, filter_includes_null_format

            expanded_fmt = expand_format_filter(format_filter) or format_filter
            params["format_filter"] = tuple(str(f).strip().lower() for f in expanded_fmt if str(f).strip())
            fmt_coalesce = "LOWER(COALESCE(m.format, m.format_type, m.meta ->> 'format'))"
            if filter_includes_null_format(format_filter):
                extra_filters_sql += (
                    f" AND ({fmt_coalesce} IN :format_filter OR COALESCE(m.format, m.format_type, m.meta ->> 'format') IS NULL)"
                )
            else:
                extra_filters_sql += f" AND {fmt_coalesce} IN :format_filter"

        if filters.excluded_formats:
            excl_tuple = tuple(str(f).strip().lower() for f in filters.excluded_formats if str(f).strip())
            if excl_tuple:
                params["excluded_formats"] = excl_tuple
                extra_filters_sql += (
                    " AND (COALESCE(m.format, m.format_type, m.meta ->> 'format') IS NULL"
                    " OR LOWER(COALESCE(m.format, m.format_type, m.meta ->> 'format')) NOT IN :excluded_formats)"
                )

        if missing_cover:
            extra_filters_sql += (
                " AND (m.cover_url IS NULL OR m.cover_url = '') AND (m.meta ->> 'cover_url' IS NULL OR m.meta ->> 'cover_url' = '')"
            )
        if missing_id:
            extra_filters_sql += (
                " AND (m.isbn13 IS NULL OR m.isbn13 = '')"
                " AND (m.upc IS NULL OR m.upc = '')"
                " AND (m.ean IS NULL OR m.ean = '')"
                " AND (m.barcode IS NULL OR m.barcode = '')"
                " AND (m.catalog_number IS NULL OR m.catalog_number = '')"
                " AND (m.meta ->> 'barcode' IS NULL OR m.meta ->> 'barcode' = '')"
                " AND (m.meta ->> 'catalog_number' IS NULL OR m.meta ->> 'catalog_number' = '')"
            )

        if not filters.include_hidden:
            extra_filters_sql += " AND i.is_hidden = FALSE"
        elif filters.scope not in ("friends", "household"):
            extra_filters_sql += " AND (i.owner_id = :user_id OR i.lent_to_user_id = :user_id OR i.visibility != 'private')"

        if filters.visibility:
            allowed_vis = (
                [v for v in filters.visibility if v in ("public", "friends_only", "shared")]
                if filters.scope == "friends"
                else list(filters.visibility)
            )
            if allowed_vis:
                non_public_vis = [v for v in allowed_vis if v != "public"]
                if filters.include_hidden and "public" in allowed_vis and non_public_vis:
                    params["non_public_visibility_filter"] = tuple(non_public_vis)
                    extra_filters_sql += (
                        " AND ((i.visibility = 'public' AND i.is_hidden = FALSE)" " OR i.visibility IN :non_public_visibility_filter)"
                    )
                elif filters.include_hidden and allowed_vis == ["public"]:
                    extra_filters_sql += " AND i.visibility = 'public' AND i.is_hidden = FALSE"
                else:
                    params["visibility_filter"] = tuple(allowed_vis)
                    extra_filters_sql += " AND i.visibility IN :visibility_filter"
            else:
                extra_filters_sql += " AND 1=0"

        if filters.locations:
            loc_tuple = tuple(str(loc).strip() for loc in filters.locations if str(loc).strip())
            if loc_tuple:
                params["location_filter"] = loc_tuple
                if filters.scope == "household":
                    extra_filters_sql += " AND i.physical_location IN :location_filter"
                else:
                    extra_filters_sql += " AND i.owner_id = :user_id AND i.physical_location IN :location_filter"

        count_sql = f"""
        SELECT count(i.id) FROM {catalog_prefix}manifestations m
        JOIN {catalog_prefix}expressions e ON e.id = m.expression_id
        JOIN {catalog_prefix}works w ON w.id = e.work_id
        JOIN {inventory_prefix}items i ON i.manifestation_id = m.id
        WHERE ({w_tsvector_expr} @@ {tsquery_expr} OR {m_tsvector_expr} @@ {tsquery_expr} OR {w_search_vector_expr} @@ {tsquery_expr} OR {contributor_search_sql})
        {extra_filters_sql}
        """
        rows_sql = f"""
        SELECT i.id as item_id, i.owner_id, i.status, i.collection_status,
               i.visibility, i.is_hidden, i.physical_location,
               i.lent_to_user_id, i.lent_to_name, m.id as manifestation_id,
               m.isbn13, w.title, m.cover_url, m.meta as manifestation_meta,
               m.publisher,
               w.meta as work_meta, i.added_at, i.updated_at, e.content_type,
               w.id as work_id, e.id as expression_id,
                ts_rank({w_tsvector_expr} || {m_tsvector_expr} || coalesce({w_search_vector_expr}, ''::tsvector), {tsquery_expr}) as rank
        FROM {catalog_prefix}manifestations m
        JOIN {catalog_prefix}expressions e ON e.id = m.expression_id
        JOIN {catalog_prefix}works w ON w.id = e.work_id
        JOIN {inventory_prefix}items i ON i.manifestation_id = m.id
        WHERE ({w_tsvector_expr} @@ {tsquery_expr} OR {m_tsvector_expr} @@ {tsquery_expr} OR {w_search_vector_expr} @@ {tsquery_expr} OR {contributor_search_sql})
        {extra_filters_sql}
        ORDER BY rank DESC, i.id DESC
        LIMIT :limit OFFSET :offset
        """

        count_stmt = text(count_sql)
        rows_stmt = text(rows_sql)

        if statuses:
            count_stmt = count_stmt.bindparams(bindparam("statuses", expanding=True))
            rows_stmt = rows_stmt.bindparams(bindparam("statuses", expanding=True))
        if category:
            count_stmt = count_stmt.bindparams(bindparam("category", expanding=True))
            rows_stmt = rows_stmt.bindparams(bindparam("category", expanding=True))
        if format_filter:
            count_stmt = count_stmt.bindparams(bindparam("format_filter", expanding=True))
            rows_stmt = rows_stmt.bindparams(bindparam("format_filter", expanding=True))
        if "excluded_formats" in params:
            count_stmt = count_stmt.bindparams(bindparam("excluded_formats", expanding=True))
            rows_stmt = rows_stmt.bindparams(bindparam("excluded_formats", expanding=True))
        if "household_ids" in params:
            count_stmt = count_stmt.bindparams(bindparam("household_ids", expanding=True))
            rows_stmt = rows_stmt.bindparams(bindparam("household_ids", expanding=True))
            rows_stmt = rows_stmt.bindparams(bindparam("excluded_formats", expanding=True))
        if "mixed_category_formats" in params:
            count_stmt = count_stmt.bindparams(bindparam("mixed_category_formats", expanding=True))
            rows_stmt = rows_stmt.bindparams(bindparam("mixed_category_formats", expanding=True))
        if "expression_kinds" in params:
            count_stmt = count_stmt.bindparams(bindparam("expression_kinds", expanding=True))
            rows_stmt = rows_stmt.bindparams(bindparam("expression_kinds", expanding=True))
        if filters.visibility and "visibility_filter" in params:
            count_stmt = count_stmt.bindparams(bindparam("visibility_filter", expanding=True))
            rows_stmt = rows_stmt.bindparams(bindparam("visibility_filter", expanding=True))
        if filters.visibility and "non_public_visibility_filter" in params:
            count_stmt = count_stmt.bindparams(bindparam("non_public_visibility_filter", expanding=True))
            rows_stmt = rows_stmt.bindparams(bindparam("non_public_visibility_filter", expanding=True))
        if filters.locations and "location_filter" in params:
            count_stmt = count_stmt.bindparams(bindparam("location_filter", expanding=True))
            rows_stmt = rows_stmt.bindparams(bindparam("location_filter", expanding=True))

        total = int(db.session.execute(count_stmt, params).scalar() or 0)
        results = db.session.execute(rows_stmt, params).mappings().all()
        return total, [dict(r) for r in results]

    @staticmethod
    def _ilike_item_search(
        q: str,
        user_id: Any,
        limit: int,
        offset: int,
        filters: ItemSearchFilters,
    ) -> tuple[int, list[dict]]:
        # The fallback for every filter combination, including the facet ones,
        # so it unpacks the full DTO.
        (
            statuses,
            category,
            format_filter,
            borrowed_only,
            missing_cover,
            missing_id,
            has_map,
            tags,
            collections,
            genres,
            publishers,
            lod_authority,
            lod_status,
            owner_only,
            include_hidden,
            scope,
            friend_ids,
            household_ids,
            visibility,
            locations,
            excluded_formats,
            expression_kind,
        ) = dataclasses.astuple(filters)

        # Subquery to get matching item IDs. Contributor matching lives inside the
        # shared clause as EXISTS subqueries, so no contributor joins fan out rows.
        matching_items_sub = (
            db.session.query(Item.id)
            .join(Manifestation, Item.manifestation_id == Manifestation.id)
            .join(Expression, Manifestation.expression_id == Expression.id)
            .join(Work, Expression.work_id == Work.id)
            .filter(build_ilike_search_clause(q))
        )

        query = (
            db.session.query(Item, Manifestation, Work, Expression)
            .join(Manifestation, Item.manifestation_id == Manifestation.id)
            .join(Expression, Manifestation.expression_id == Expression.id)
            .join(Work, Expression.work_id == Work.id)
        )

        if scope == "friends":
            if friend_ids:
                query = query.filter(
                    Item.owner_id.in_(friend_ids),
                    Item.visibility.in_(["public", "friends_only", "shared"]),
                )
            else:
                query = query.filter(db.false())
        elif scope == "household":
            if household_ids:
                query = query.filter(Item.household_id.in_(household_ids))
            else:
                query = query.filter(db.false())
        elif borrowed_only:
            query = query.filter(Item.lent_to_user_id == user_id)
        elif owner_only:
            query = query.filter(Item.owner_id == user_id)
        else:
            query = query.filter(db.or_(Item.owner_id == user_id, Item.lent_to_user_id == user_id))

        if missing_cover:
            query = query.filter(
                db.and_(
                    db.or_(Manifestation.cover_url.is_(None), Manifestation.cover_url == ""),
                    db.or_(
                        Manifestation.meta["cover_url"].as_string().is_(None),
                        Manifestation.meta["cover_url"].as_string() == "",
                    ),
                )
            )
        if missing_id:
            query = query.filter(
                db.and_(
                    db.or_(Manifestation.isbn13.is_(None), Manifestation.isbn13 == ""),
                    db.or_(Manifestation.upc.is_(None), Manifestation.upc == ""),
                    db.or_(Manifestation.ean.is_(None), Manifestation.ean == ""),
                    db.or_(Manifestation.barcode.is_(None), Manifestation.barcode == ""),
                    db.or_(Manifestation.catalog_number.is_(None), Manifestation.catalog_number == ""),
                    db.or_(
                        Manifestation.meta["barcode"].as_string().is_(None),
                        Manifestation.meta["barcode"].as_string() == "",
                    ),
                    db.or_(
                        Manifestation.meta["catalog_number"].as_string().is_(None),
                        Manifestation.meta["catalog_number"].as_string() == "",
                    ),
                )
            )

        query = query.filter(Item.id.in_(matching_items_sub))

        if not filters.include_hidden:
            query = query.filter(Item.is_hidden.is_(False))
        elif scope not in ("friends", "household"):
            query = query.filter(db.or_(Item.owner_id == user_id, Item.lent_to_user_id == user_id, Item.visibility != "private"))

        if visibility:
            allowed_vis = [v for v in visibility if v in ("public", "friends_only", "shared")] if scope == "friends" else list(visibility)
            if allowed_vis:
                non_public_vis = [v for v in allowed_vis if v != "public"]
                if filters.include_hidden and "public" in allowed_vis and non_public_vis:
                    query = query.filter(
                        db.or_(
                            db.and_(Item.visibility == "public", Item.is_hidden.is_(False)),
                            Item.visibility.in_(non_public_vis),
                        )
                    )
                elif filters.include_hidden and allowed_vis == ["public"]:
                    query = query.filter(Item.visibility == "public", Item.is_hidden.is_(False))
                else:
                    query = query.filter(Item.visibility.in_(allowed_vis))
            else:
                query = query.filter(db.false())

        if statuses:
            query = query.filter(db.or_(Item.status.in_(statuses), Item.collection_status.in_(statuses)))

        if locations:
            loc_list = [str(loc).strip() for loc in locations if str(loc).strip()]
            if loc_list:
                if scope == "household":
                    query = query.filter(Item.physical_location.in_(loc_list))
                else:
                    query = query.filter(Item.owner_id == user_id, Item.physical_location.in_(loc_list))

        if excluded_formats:
            excl_lower = [str(f).strip().lower() for f in excluded_formats if str(f).strip()]
            if excl_lower:
                resolved_fmt_expr = db.func.lower(
                    db.func.coalesce(Manifestation.format, Manifestation.format_type, Manifestation.meta["format"].as_string())
                )
                query = query.filter(db.or_(resolved_fmt_expr.is_(None), ~resolved_fmt_expr.in_(excl_lower)))

        # The Item -> Manifestation -> Expression -> Work chain is already
        # INNER-joined by the base query above, so the builder must not re-join it.
        query = CatalogFilterBuilder(
            query,
            root=CatalogFilterBuilder.ROOT_ITEM,
            user_id=user_id,
            ensure_frbr_join=False,
        ).apply(
            category=category,
            expression_kind=list(expression_kind) if expression_kind else None,
            fmt=format_filter,
            tags=tags,
            collections=collections,
            genres=genres,
            publishers=publishers,
            missing_cover=missing_cover,
            missing_id=missing_id,
            has_map=has_map,
            lod_authority=lod_authority,
            lod_status=lod_status,
        )

        total = query.count()
        results = query.limit(limit).offset(offset).all()

        mapped_results = []
        for item, manifestation, work, expression in results:
            mapped_results.append(
                {
                    "item_id": item.id,
                    "owner_id": item.owner_id,
                    "status": item.status,
                    "collection_status": item.collection_status,
                    "visibility": item.visibility,
                    "is_hidden": item.is_hidden,
                    "physical_location": item.physical_location,
                    "lent_to_user_id": item.lent_to_user_id,
                    "lent_to_name": item.lent_to_name,
                    "manifestation_id": manifestation.id,
                    "isbn13": manifestation.isbn13,
                    "title": work.title,
                    "cover_url": manifestation.cover_url,
                    "manifestation_meta": manifestation.meta,
                    "publisher": manifestation.publisher,
                    "work_meta": work.meta,
                    "content_type": expression.content_type,
                    "work_id": work.id if work else None,
                    "expression_id": expression.id if expression else None,
                    "added_at": item.added_at,
                    "updated_at": item.updated_at,
                }
            )
        return total, mapped_results
