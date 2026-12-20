"""What the loader did: the files it has seen, per source and one by one (the ledger ``ingest_file``)."""

from __future__ import annotations

from typing import Any

import psycopg
from psycopg.rows import dict_row

from .access import Access

Conn = psycopg.Connection[Any]
Row = dict[str, Any]


def by_source(conn: Conn, access: Access, *, hours: int = 24) -> list[Row]:
    """Per source: when a file of it was last loaded, and the files, rows and failures of the last hours."""
    query = f"""
        SELECT so.name AS source, max(f.loaded_at) AS last_loaded,
               count(*) FILTER (WHERE f.loaded_at > now() - %(span)s::interval) AS files,
               coalesce(sum(f.rows_loaded) FILTER (WHERE f.loaded_at > now() - %(span)s::interval), 0)::bigint AS rows_loaded,
               count(*) FILTER (WHERE f.status = 'failed' AND f.loaded_at > now() - %(span)s::interval) AS failed
        FROM ingest_file f JOIN source so ON so.source_id = f.source_id
        WHERE {access.clause("so.access_class", "so.source_id")}
        GROUP BY so.name ORDER BY so.name
    """
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(query, {"span": f"{int(hours)} hours"}).fetchall()


def recent_files(conn: Conn, access: Access, *, source: str | None = None, limit: int = 50) -> list[Row]:
    """The files the loader finished last, the newest first."""
    query = f"""
        SELECT f.file_id, f.path, so.name AS source, f.bytes, f.mtime, f.rows_read, f.rows_loaded, f.series_new,
               f.first_ts, f.last_ts, f.status, f.error, f.host, f.loaded_at
        FROM ingest_file f JOIN source so ON so.source_id = f.source_id
        WHERE {access.clause("so.access_class", "so.source_id")}
          {"AND so.name = %(source)s" if source is not None else ""}
        ORDER BY f.loaded_at DESC, f.file_id DESC LIMIT %(limit)s
    """
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(query, {"source": source, "limit": limit}).fetchall()


__all__ = ["by_source", "recent_files"]
