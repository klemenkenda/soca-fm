"""Where the records are: counted per source for the operators' page of the data flow.

A record is one value of a series (the registry's ``n_obs``, kept by the loader and the lake) or one
event. Nothing here reads the values themselves, so the page costs a few scans of small tables.
"""

from __future__ import annotations

from typing import Any

import psycopg
from psycopg.rows import dict_row

from .access import Access

Conn = psycopg.Connection[Any]
Row = dict[str, Any]


def series_records(conn: Conn, access: Access) -> list[Row]:
    """Per source, backend, kind and class of access: how many series and how many of their values."""
    query = f"""
        SELECT so.name AS source, coalesce(so.domain, 'other') AS domain, s.backend, s.kind, s.access_class,
               count(*)::bigint AS series, coalesce(sum(s.n_obs), 0)::bigint AS records
        FROM series s JOIN source so ON so.source_id = s.source_id
        WHERE {access.clause("so.access_class", "so.source_id")}
        GROUP BY 1, 2, 3, 4, 5
    """
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(query).fetchall()


def event_records(conn: Conn, access: Access) -> list[Row]:
    """Per source and class of access: how many events."""
    query = f"""
        SELECT so.name AS source, coalesce(so.domain, 'other') AS domain, e.access_class, count(*)::bigint AS records
        FROM event e JOIN source so ON so.source_id = e.source_id
        WHERE {access.clause("so.access_class", "so.source_id")}
        GROUP BY 1, 2, 3
    """
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(query).fetchall()


def sources(conn: Conn, access: Access) -> list[Row]:
    """Every source the caller may see, also one without a record yet."""
    query = f"""
        SELECT so.name AS source, coalesce(so.domain, 'other') AS domain FROM source so
        WHERE {access.clause("so.access_class", "so.source_id")} ORDER BY so.name
    """
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(query).fetchall()


def file_rows(conn: Conn, access: Access) -> list[Row]:
    """Per source and first word of a file's name (``halfhourly``, ``archive_surface``): how many loaded
    files and how many rows they held. What a part of a download weighs, for the guess of what waits."""
    query = f"""
        SELECT so.name AS source, regexp_replace(substring(f.path from '[^/]+$'), '[_.]?[0-9].*$', '') AS word,
               count(*)::bigint AS files, coalesce(sum(f.rows_read), 0)::bigint AS rows
        FROM ingest_file f JOIN source so ON so.source_id = f.source_id
        WHERE f.status = 'loaded' AND f.path NOT LIKE '%%/\\_polls/%%'
          AND {access.clause("so.access_class", "so.source_id")}
        GROUP BY 1, 2
    """
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(query).fetchall()


def aggregates(conn: Conn) -> dict[str, int]:
    """{view: rows, estimated} of the continuous aggregates (``obs_1h``, ``obs_1d``): counting them would
    read hundreds of millions of rows."""
    query = """
        SELECT view_name::text AS name,
               approximate_row_count(format('%I.%I', materialization_hypertable_schema,
                                            materialization_hypertable_name)::regclass)::bigint AS rows
        FROM timescaledb_information.continuous_aggregates WHERE view_schema = current_schema()
    """
    with conn.cursor(row_factory=dict_row) as cur:
        return {r["name"]: int(r["rows"] or 0) for r in cur.execute(query).fetchall()}


__all__ = ["aggregates", "event_records", "file_rows", "series_records", "sources"]
