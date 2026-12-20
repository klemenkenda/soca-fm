"""Alembic environment: revisions are plain SQL, there are no ORM models.

Where the database is, first match wins:

    the caller's ``config.attributes["url"]``    the test fixture
    ``alembic -x url=postgresql://...``
    the setting SOCA_FM_DATABASE_OWNER_URL        configs/secrets.env on the machine

``-x schema=NAME`` (or ``config.attributes["schema"]``) builds everything in that schema instead of
``public``. Tests use a throw-away schema; replays of rules and back-tests of forecasts will too.
Extensions always live in ``public``, and no revision names a schema for a table.

Migrations are a deliberate step of a deployment (``alembic upgrade head``), never part of a start.
"""

from __future__ import annotations

import re

from alembic import context
from sqlalchemy import create_engine, pool

config = context.config
_x = context.get_x_argument(as_dictionary=True)


def _setting(name: str) -> str | None:
    return config.attributes.get(name) or _x.get(name)


def _url() -> str:
    url = _setting("url")
    if not url:
        from soca_fm.config import value

        url = value("SOCA_FM_DATABASE_OWNER_URL")
    if not url:
        raise SystemExit("No database: set SOCA_FM_DATABASE_OWNER_URL or pass -x url=postgresql://...")
    return re.sub(r"^postgres(ql)?(\+\w+)?://", "postgresql+psycopg://", url)


def run() -> None:
    if context.is_offline_mode():
        raise SystemExit("Offline mode is not supported: the revisions ask the database what it has.")
    schema = _setting("schema")
    if schema and not re.fullmatch(r"[a-z_][a-z0-9_]{0,62}", schema):
        raise SystemExit(f"Not a usable schema name: {schema!r}")
    engine = create_engine(_url(), poolclass=pool.NullPool)
    with engine.connect() as conn:
        if schema:
            conn.exec_driver_sql(f'CREATE SCHEMA IF NOT EXISTS "{schema}"')
            conn.exec_driver_sql(f'SET search_path TO "{schema}", public')
            conn.commit()
        context.configure(connection=conn, target_metadata=None, version_table_schema=schema)
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


run()
