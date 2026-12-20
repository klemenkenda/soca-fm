"""What the database itself is: versions, extensions, the schema's revision, its tables."""

from __future__ import annotations

from typing import Any

import psycopg
from psycopg.rows import dict_row

from .. import db


def server_version(conn: psycopg.Connection[Any] | None = None) -> str:
    with db.use(conn) as c:
        row = c.execute("SHOW server_version").fetchone()
    return str(row[0]) if row else ""


def extensions(conn: psycopg.Connection[Any] | None = None) -> dict[str, str]:
    """{extension: version} of what is installed in this database."""
    with db.use(conn) as c:
        return dict(c.execute("SELECT extname, extversion FROM pg_extension ORDER BY extname").fetchall())


def revision(conn: psycopg.Connection[Any] | None = None) -> str | None:
    """The Alembic revision of the current schema; None before the first migration."""
    with db.use(conn) as c:
        if not c.execute("SELECT to_regclass('alembic_version')").fetchone()[0]:  # type: ignore[index]
            return None
        row = c.execute("SELECT version_num FROM alembic_version").fetchone()
    return row[0] if row else None


def tables(conn: psycopg.Connection[Any] | None = None) -> list[dict[str, Any]]:
    """Our tables in the current schema: name, estimated rows, total size in bytes, hypertable or not."""
    query = """
        SELECT c.relname AS name, greatest(c.reltuples, 0)::bigint AS rows_estimate,
               pg_total_relation_size(c.oid) AS bytes,
               EXISTS (SELECT FROM timescaledb_information.hypertables h
                       WHERE h.hypertable_schema = n.nspname AND h.hypertable_name = c.relname) AS hypertable
        FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = current_schema() AND c.relkind IN ('r', 'p')
          AND c.relname NOT IN ('alembic_version', 'spatial_ref_sys')
        ORDER BY c.relname
    """
    with db.use(conn) as c, c.cursor(row_factory=dict_row) as cur:
        return cur.execute(query).fetchall()
