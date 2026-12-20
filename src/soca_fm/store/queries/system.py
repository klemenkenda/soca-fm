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
    """The Alembic revision of the current schema; None before the first migration, and None for a
    role that may not read the version table (it belongs to the owner alone: ``grants.py``)."""
    with db.use(conn) as c:
        if not c.execute("SELECT to_regclass('alembic_version')").fetchone()[0]:  # type: ignore[index]
            return None
        if not c.execute("SELECT has_table_privilege('alembic_version', 'SELECT')").fetchone()[0]:  # type: ignore[index]
            return None
        row = c.execute("SELECT version_num FROM alembic_version").fetchone()
    return row[0] if row else None


def loader_state(conn: psycopg.Connection[Any] | None = None) -> dict[str, Any]:
    """When the loader last finished a file and how many seconds ago that was; both None before the first."""
    query = """
        SELECT max(loaded_at) AS last_loaded, EXTRACT(epoch FROM now() - max(loaded_at))::float8 AS lag_s
        FROM ingest_file
    """
    with db.use(conn) as c, c.cursor(row_factory=dict_row) as cur:
        return cur.execute(query).fetchone() or {"last_loaded": None, "lag_s": None}


def database_facts(conn: psycopg.Connection[Any] | None = None) -> dict[str, Any]:
    """The database server for the operators' page: version, size, connections, since when it runs."""
    query = """
        SELECT current_setting('server_version') AS version, pg_database_size(current_database()) AS size_bytes,
               (SELECT count(*) FROM pg_stat_activity WHERE datname = current_database())::int AS connections,
               current_setting('max_connections')::int AS max_connections, pg_postmaster_start_time() AS started
    """
    with db.use(conn) as c, c.cursor(row_factory=dict_row) as cur:
        return cur.execute(query).fetchone() or {}


def source_credits(conn: psycopg.Connection[Any] | None = None) -> dict[int, dict[str, Any]]:
    """{source_id: who to credit}, for the attribution that goes with every answer. Not a listing of
    sources: an answer credits only the sources of rows its caller was already allowed to read."""
    query = "SELECT source_id, name, title, attribution, licence, licence_url FROM source"
    with db.use(conn) as c, c.cursor(row_factory=dict_row) as cur:
        return {int(r.pop("source_id")): r for r in cur.execute(query).fetchall()}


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
