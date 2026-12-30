"""When the sources came and what is made with them (D-174): the store's part. ``soca_fm.api.uses`` puts it together."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

import psycopg
from psycopg.rows import dict_row

from soca_fm.store.existing import existing

from .access import Access

Conn = psycopg.Connection[Any]
Row = dict[str, Any]


def _rows(conn: Conn, query: str, params: Row | None = None) -> list[Row]:
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(query, params).fetchall()


def since(conn: Conn, access: Access) -> dict[int, Row]:
    """Per source the caller sees: when its first data came, when a file was last fetched, its events and records."""
    query = f"""
        SELECT so.source_id, coalesce((so.meta->>'added')::timestamptz, f.first) AS added_at, f.last AS fetched_at,
               coalesce(e.n, 0) AS n_events, e.first_ts, e.last_ts, coalesce(r.n, p.n, (so.meta->'in_file'->>'n')::bigint, 0) AS n_records
          FROM source so
          LEFT JOIN (SELECT source_id, min(mtime) FILTER (WHERE mtime >= '2026-12-18 00:54:16+00') AS first,
                            max(mtime) AS last FROM ingest_file GROUP BY 1) f USING (source_id)
          LEFT JOIN (SELECT ev.source_id, count(*) AS n, min(ev.t_start) AS first_ts, max(ev.t_start) AS last_ts
                       FROM event ev WHERE {access.clause("ev.access_class", "ev.source_id", event="ev")} GROUP BY 1) e USING (source_id)
          LEFT JOIN (SELECT split_part(register, ':', 1) AS name, sum(rows)::bigint AS n
                       FROM register_import GROUP BY 1) r ON r.name = so.name
          LEFT JOIN (SELECT en.attrs->'register'->>'source' AS name, count(*) AS n FROM entity en
                      WHERE en.attrs ? 'register' AND {existing("en")} AND {access.clause("en.access_class")} GROUP BY 1) p ON p.name = so.name
         WHERE so.publisher IS NOT NULL
    """
    return {r["source_id"]: r for r in _rows(conn, query)}


def of_series(conn: Conn, access: Access, series: Iterable[int], keys: Iterable[str] = ()) -> dict[int, int]:
    """{series: its source}, of those the caller sees, by number or by key."""
    rows = conn.execute(
        "SELECT s.series_id, s.source_id FROM series s WHERE (s.series_id = ANY(%s) OR s.key = ANY(%s)) "
        f"AND {access.clause('s.access_class', 's.source_id', 's.entity_id')}",
        [list(series), list(keys)],
    ).fetchall()
    return {int(a): int(b) for a, b in rows}


def of_keys(conn: Conn, access: Access, keys: Iterable[str]) -> set[int]:
    return set(of_series(conn, access, (), keys).values())


def of_quantities(conn: Conn, access: Access, *, official: bool = False) -> dict[str, set[int]]:
    """{quantity: the sources whose newest values a map of it can show}; ``official``: of the state's own series only."""
    rows = conn.execute(
        "SELECT DISTINCT q.code, s.source_id FROM series s JOIN series_latest l USING (series_id) "
        f"JOIN quantity q USING (quantity_id) WHERE l.value IS NOT NULL AND l.ts > now() - interval '30 days' {'AND s.official' if official else ''} AND {access.clause('s.access_class', 's.source_id', 's.entity_id')}"
    ).fetchall()
    found: dict[str, set[int]] = {}
    for code, source_id in rows:
        found.setdefault(code, set()).add(int(source_id))
    return found


def of_events(conn: Conn, access: Access) -> dict[str, set[int]]:
    """{type of event: its sources}."""
    rows = conn.execute(
        f"SELECT DISTINCT ev.type, ev.source_id FROM event ev WHERE {access.clause('ev.access_class', 'ev.source_id', event='ev')}"
    ).fetchall()
    found: dict[str, set[int]] = {}
    for code, source_id in rows:
        found.setdefault(code, set()).add(int(source_id))
    return found


def run_inputs(conn: Conn, group: str, model: str) -> Any:
    """What the newest run of a model wrote down of what it was given for a group. No access check: the caller of
    this names only sources that the reader sees."""
    row = conn.execute(
        "SELECT r.inputs->'groups'->%(g)s FROM forecast_run r JOIN model m USING (model_id) WHERE m.name = %(m)s "
        "AND r.scenario_run_id IS NULL AND r.inputs->'groups' ? %(g)s ORDER BY r.issue_time DESC LIMIT 1",
        {"g": group, "m": model},
    ).fetchone()
    return row[0] if row else None


def specs(conn: Conn, access: Access) -> list[Row]:
    """The dashboards the caller sees, with their documents."""
    return _rows(
        conn,
        f"SELECT d.slug, d.title_en, d.title_sl, d.spec FROM dashboard d WHERE {access.clause('d.access_class')} ORDER BY d.slug",
    )
