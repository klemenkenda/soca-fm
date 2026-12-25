"""What the job of the battery has worked out (D-200), in named parts. Who may see it is asked of the price it comes from."""

from __future__ import annotations

from typing import Any

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

Conn = psycopg.Connection[Any]


def part(conn: Conn, name: str) -> dict[str, Any] | None:
    """``body`` and ``computed_at`` of a part."""
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute("SELECT body, computed_at FROM battery_result WHERE part = %s", [name]).fetchone()


def replace(conn: Conn, parts: dict[str, Any], solar: bool = False) -> None:
    """All parts or none, whatever the connection: a reader never meets old and new together. The others go.
    What is reckoned with solar panels (``solar``) is another job's, and neither touches the other's."""
    with conn.transaction():
        conn.execute(
            "DELETE FROM battery_result WHERE part <> ALL (%s) AND starts_with(part, 'solar') = %s",
            [list(parts), solar],
        )
        for name, body in parts.items():
            conn.execute(
                "INSERT INTO battery_result (part, body) VALUES (%s, %s) "
                "ON CONFLICT (part) DO UPDATE SET body = EXCLUDED.body, computed_at = now()",
                [name, Jsonb(body)],
            )
