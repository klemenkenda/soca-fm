"""Connections to the database: one pool per process, COPY for bulk writes, frames for reads.

    from soca_fm.store import db
    with db.connect() as conn:                 # commits at the end, rolls back on an exception
        db.copy_rows(conn, "obs", ["series_id", "ts", "value"], rows)
    frame = db.fetch_df("SELECT key, unit FROM series WHERE source_id = %s", [3])

The pool is opened on first use, never at import. Values reach SQL as parameters only.
"""

from __future__ import annotations

import contextlib
import threading
from collections.abc import Iterable, Iterator, Mapping, Sequence
from typing import Any

import pandas as pd
import psycopg
from psycopg import sql
from psycopg_pool import ConnectionPool

from soca_fm.config import get_settings

Params = Sequence[Any] | Mapping[str, Any] | None

_pool: ConnectionPool | None = None
_lock = threading.Lock()


def pool() -> ConnectionPool:
    """The pool of this process (1 to 10 connections to SOCA_FM_DATABASE_URL)."""
    global _pool
    with _lock:
        if _pool is None:
            url = get_settings().database_url
            if not url:
                raise RuntimeError("SOCA_FM_DATABASE_URL is not set (configs/secrets.env): no database to talk to.")
            _pool = ConnectionPool(
                url,
                min_size=1,
                max_size=10,
                open=False,
                name="soca_fm",
                kwargs={"connect_timeout": 10, "application_name": "soca_fm"},
            )
            _pool.open()
        return _pool


def close() -> None:
    """Close the pool (at the end of a process, or before the settings change in a test)."""
    global _pool
    with _lock:
        if _pool is not None:
            _pool.close()
            _pool = None


@contextlib.contextmanager
def connect() -> Iterator[psycopg.Connection[Any]]:
    """A connection from the pool: one transaction, committed at the end, rolled back on an exception."""
    with pool().connection() as conn:
        yield conn


@contextlib.contextmanager
def use(conn: psycopg.Connection[Any] | None) -> Iterator[psycopg.Connection[Any]]:
    """The caller's connection (and transaction) if there is one, else one from the pool."""
    if conn is not None:
        yield conn
    else:
        with connect() as own:
            yield own


@contextlib.contextmanager
def steps(conn: psycopg.Connection[Any] | None = None) -> Iterator[psycopg.Connection[Any]]:
    """For long repairs: a connection on which each ``with c.transaction()`` is committed by itself.

    On a usual connection the first query of all, a SELECT too, begins a transaction that lasts to the end, and every
    ``transaction()`` after it is only a savepoint: its locks stay, and others (the loader) wait for the whole run.
    Refuses a connection that is inside a transaction (psycopg's ``ProgrammingError``)."""
    with use(conn) as c:
        before = c.autocommit
        c.autocommit = True
        try:
            yield c
        finally:
            if not c.closed:
                c.autocommit = before


def copy_rows(conn: psycopg.Connection[Any], table: str, columns: Sequence[str], rows: Iterable[Sequence[Any]]) -> int:
    """Write rows with COPY and return how many. ``table`` may be ``schema.table``."""
    stmt = sql.SQL("COPY {} ({}) FROM STDIN").format(
        sql.Identifier(*table.split(".")), sql.SQL(", ").join(sql.Identifier(c) for c in columns)
    )
    n = 0
    with conn.cursor() as cur, cur.copy(stmt) as copy:
        for row in rows:
            copy.write_row(row)
            n += 1
    return n


def fetch_df(query: str, params: Params = None, conn: psycopg.Connection[Any] | None = None) -> pd.DataFrame:
    """The result of a query as a frame; columns are named as in the query."""
    with use(conn) as c, c.cursor() as cur:
        cur.execute(query, params)
        columns = [d.name for d in cur.description or ()]
        return pd.DataFrame(cur.fetchall(), columns=columns)
