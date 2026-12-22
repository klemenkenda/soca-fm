"""One row of a small table brought in line, without using up a number each time.

``INSERT … ON CONFLICT DO UPDATE`` takes a new value of the identity column for every row it is given, also where
the row is there and nothing changes. ``source_id`` and ``quantity_id`` end at 32,767; a sync every half an hour
would have used them up within days. So: what is there is updated, and only what is missing is inserted.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import psycopg
from psycopg.types.json import Jsonb


def write(
    conn: psycopg.Connection[Any], table: str, key: str, row: Mapping[str, Any], kept: tuple[str, ...] = ()
) -> int:
    """Write ``row`` into ``table`` by its ``key``. Returns 1 when it was made or changed, else 0.

    ``kept``: keys of ``meta`` that others look after; they stay, and do not count as a change.
    The names come from the code, never from data."""
    columns = list(row)
    names = ", ".join(columns)
    new = f"jsonb_populate_record(NULL::{table}, %(row)s) n"  # each value as the type of its column
    had = ", ".join(f"t.{c}" + "".join(f" - '{k}'" for k in kept if c == "meta") for c in columns)
    pairs = ", ".join(f"'{k}', t.meta->'{k}'" for k in kept)
    put = ", ".join(
        f"n.{c}" + (f" || jsonb_strip_nulls(jsonb_build_object({pairs}))" if kept and c == "meta" else "")
        for c in columns
    )
    params = {"row": Jsonb(dict(row))}
    changed = conn.execute(
        f"UPDATE {table} t SET ({names}) = ROW({put}) FROM {new} WHERE t.{key} = n.{key} "
        f"AND ROW({had}) IS DISTINCT FROM ROW({', '.join(f'n.{c}' for c in columns)})",
        params,
    ).rowcount
    made = conn.execute(
        f"INSERT INTO {table} ({names}) SELECT {', '.join(f'n.{c}' for c in columns)} FROM {new} "
        f"WHERE NOT EXISTS (SELECT FROM {table} t WHERE t.{key} = n.{key}) ON CONFLICT ({key}) DO NOTHING",
        params,
    ).rowcount
    return changed + made
