from __future__ import annotations

import logging
import os
import re
import ssl
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from sqlalchemy import inspect, text
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.pool import NullPool

from .config import get_settings


logger = logging.getLogger(__name__)

# libpq options that asyncpg does not understand as keyword arguments.
_LIBPQ_ONLY_PARAMS = {"sslmode", "channel_binding", "sslrootcert", "options"}


def _ensure_sqlite_dir(url: str) -> None:
    """Create parent directories for a SQLite database file if needed."""
    match = re.match(r"sqlite[^:]*:///(/.+|[^/].+)", url)
    if match:
        db_path = Path(match.group(1))
        db_path.parent.mkdir(parents=True, exist_ok=True)


def engine_options(url: str) -> tuple[str, dict[str, Any]]:
    """Return a driver-compatible URL and engine keyword arguments."""
    if url.startswith("sqlite"):
        _ensure_sqlite_dir(url)
        return url, {}

    options: dict[str, Any] = {"pool_pre_ping": True, "pool_recycle": 280}
    if url.startswith("postgresql+asyncpg"):
        parts = urlsplit(url)
        query = dict(parse_qsl(parts.query))
        sslmode = query.get("sslmode", "")
        kept = {key: value for key, value in query.items() if key not in _LIBPQ_ONLY_PARAMS}
        url = urlunsplit(parts._replace(query=urlencode(kept)))
        host = parts.hostname or ""
        local = host in {"localhost", "127.0.0.1", "db", "postgres"}
        if sslmode in {"require", "verify-ca", "verify-full"} or (not local and sslmode != "disable"):
            # Managed Postgres providers (Neon, Supabase, Render) require TLS.
            options["connect_args"] = {"ssl": ssl.create_default_context()}
        options.update(pool_size=5, max_overflow=5)
    return url, options


class Base(DeclarativeBase):
    pass


settings = get_settings()
_engine_url, _engine_kwargs = engine_options(settings.database_url)
if os.getenv("DATABASE_NULL_POOL") == "1" and not _engine_url.startswith("sqlite"):
    # One connection per session, no pool: used by the test suite, which runs
    # requests on several event loops that pooled asyncpg connections cannot span.
    _engine_kwargs = {"poolclass": NullPool, **{
        key: value for key, value in _engine_kwargs.items() if key == "connect_args"
    }}
engine = create_async_engine(_engine_url, future=True, **_engine_kwargs)
SessionLocal = async_sessionmaker(engine, expire_on_commit=False)


def database_kind() -> str:
    return engine.url.get_backend_name()


async def get_session() -> AsyncIterator[AsyncSession]:
    async with SessionLocal() as session:
        yield session


def _add_missing_columns(sync_connection) -> None:
    """Additive, idempotent schema upgrade for databases created by older versions.

    create_all() makes new tables but never alters existing ones, so columns
    introduced later are added here. Only nullable or defaulted columns are added.
    """
    inspector = inspect(sync_connection)
    existing_tables = set(inspector.get_table_names())
    dialect = sync_connection.dialect
    for table in Base.metadata.sorted_tables:
        if table.name not in existing_tables:
            continue
        present = {column["name"] for column in inspector.get_columns(table.name)}
        for column in table.columns:
            if column.name in present:
                continue
            column_type = column.type.compile(dialect=dialect)
            default_sql = ""
            default = column.default.arg if column.default is not None and column.default.is_scalar else None
            if isinstance(default, bool):
                default_sql = f" DEFAULT {'TRUE' if default else 'FALSE'}"
                if dialect.name == "sqlite":
                    default_sql = f" DEFAULT {1 if default else 0}"
            elif isinstance(default, (int, float)):
                default_sql = f" DEFAULT {default}"
            elif isinstance(default, str):
                escaped = default.replace("'", "''")
                default_sql = f" DEFAULT '{escaped}'"
            logger.info("Adding column %s.%s", table.name, column.name)
            sync_connection.execute(
                text(f'ALTER TABLE "{table.name}" ADD COLUMN "{column.name}" {column_type}{default_sql}')
            )


async def init_db() -> None:
    from . import models  # noqa: F401

    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
        await connection.run_sync(_add_missing_columns)
        if engine.url.get_backend_name() == "sqlite":
            await connection.execute(text("PRAGMA optimize"))


async def ping_database() -> bool:
    try:
        async with engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
        return True
    except Exception:  # noqa: BLE001 - surfaced as a status flag only
        logger.exception("Database ping failed")
        return False
