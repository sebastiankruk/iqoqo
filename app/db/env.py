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
"""Environment resolution helpers for database URLs and canonical BASE_URL origins."""

from __future__ import annotations

import os
from urllib.parse import quote


def is_postgresql_url(url: str | None = None) -> bool:
    """Return True when the given URL (or ambient DATABASE_URL) targets PostgreSQL."""
    raw = (url if url is not None else os.environ.get("DATABASE_URL", "")).strip().lower()
    return raw.startswith(("postgresql://", "postgresql+", "postgres://", "postgres+"))


def resolve_database_url() -> str | None:
    """Return DATABASE_URL or derive a PostgreSQL URL from POSTGRES_* variables."""
    explicit = os.environ.get("DATABASE_URL", "").strip()
    if explicit:
        return explicit

    pg_password = os.environ.get("POSTGRES_PASSWORD", "").strip()
    if not pg_password:
        return None

    pg_user = os.environ.get("POSTGRES_USER", "").strip() or "iqoqo"
    pg_db = os.environ.get("POSTGRES_DB", "").strip() or "iqoqo"
    pg_host = os.environ.get("POSTGRES_HOST", "").strip() or "db"
    pg_port = os.environ.get("POSTGRES_PORT", "").strip() or os.environ.get("DB_PORT", "").strip() or "5432"

    return f"postgresql://{quote(pg_user, safe='')}:{quote(pg_password, safe='')}" f"@{pg_host}:{pg_port}/{quote(pg_db, safe='')}"


def normalize_sqlalchemy_database_url(url: str) -> str:
    """Normalize bare postgres(ql):// URLs to SQLAlchemy's psycopg v3 dialect."""
    trimmed = (url or "").strip()
    if trimmed.startswith("postgres://"):
        return f"postgresql+psycopg://{trimmed[len('postgres://'):]}"
    if trimmed.startswith("postgresql://"):
        return f"postgresql+psycopg://{trimmed[len('postgresql://'):]}"
    return trimmed


def to_libpq_database_url(url: str) -> str:
    """Convert SQLAlchemy psycopg/psycopg2 scheme prefixes into a standard libpq postgresql:// URI."""
    trimmed = (url or "").strip()
    for prefix in ("postgresql+psycopg://", "postgresql+psycopg2://", "postgres://"):
        if trimmed.startswith(prefix):
            return f"postgresql://{trimmed[len(prefix):]}"
    return trimmed


def ensure_database_url_env() -> str | None:
    """Populate os.environ['DATABASE_URL'] from POSTGRES_* when DATABASE_URL is unset."""
    resolved = resolve_database_url()
    if resolved and not os.environ.get("DATABASE_URL", "").strip():
        os.environ["DATABASE_URL"] = resolved
    return resolved


def resolve_frontend_url(default: str = "http://localhost:3000") -> str:
    """Return NEXT_PUBLIC_FRONTEND_URL, falling back to BASE_URL, then default."""
    candidate = os.environ.get("NEXT_PUBLIC_FRONTEND_URL", "").strip() or os.environ.get("BASE_URL", "").strip()
    return (candidate or default).rstrip("/")


def resolve_public_app_url() -> str | None:
    """Return PUBLIC_APP_URL, falling back to NEXT_PUBLIC_FRONTEND_URL or BASE_URL."""
    candidate = (
        os.environ.get("PUBLIC_APP_URL", "").strip()
        or os.environ.get("NEXT_PUBLIC_FRONTEND_URL", "").strip()
        or os.environ.get("BASE_URL", "").strip()
    )
    return candidate.rstrip("/") if candidate else None


def extract_database_name(db_url: str | None = None, *, default: str = "iqoqo") -> str:
    """Extract the database name component from an explicit or configured database URL."""
    resolved = (db_url or os.environ.get("DATABASE_URL") or resolve_database_url() or "").strip()
    if resolved:
        tail = resolved.rsplit("/", 1)[-1].split("?")[0].strip()
        if tail:
            return tail
    return os.environ.get("POSTGRES_DB", "").strip() or default


POSTGRES_SCHEMAS: tuple[str, ...] = ("auth", "catalog", "inventory", "social", "federation", "config")


def bootstrap_postgres_schemas(db_url: str | None = None) -> None:
    """Ensure all iqoqo PostgreSQL schemas and public.unaccent extension exist."""
    resolved = (db_url or os.environ.get("DATABASE_URL") or resolve_database_url() or "").strip()
    if not resolved:
        raise ValueError("Database URL is required to bootstrap PostgreSQL schemas.")
    if not is_postgresql_url(resolved):
        return

    import sqlalchemy as sa

    engine = sa.create_engine(normalize_sqlalchemy_database_url(resolved), isolation_level="AUTOCOMMIT")
    try:
        with engine.connect() as conn:
            for schema_name in POSTGRES_SCHEMAS:
                conn.execute(sa.text(f"CREATE SCHEMA IF NOT EXISTS {schema_name}"))
            conn.execute(sa.text("CREATE EXTENSION IF NOT EXISTS unaccent WITH SCHEMA public"))
    finally:
        engine.dispose()


def confirm_production_execution(db_url: str | None = None, *, default_db_name: str = "iqoqo") -> None:
    """Require non-bypassable typed target DB name confirmation when FLASK_ENV=production."""
    if os.environ.get("FLASK_ENV") != "production":
        return
    target_name = extract_database_name(db_url, default=default_db_name)
    try:
        entered = input(f"Production environment detected. Type target database name '{target_name}' to proceed: ").strip()
    except EOFError as exc:
        raise RuntimeError(
            f"Interactive confirmation required for production database '{target_name}', but no input was received. Aborting."
        ) from exc
    if entered != target_name:
        raise RuntimeError(f"Confirmation mismatch: expected '{target_name}', got '{entered}'. Aborting.")
