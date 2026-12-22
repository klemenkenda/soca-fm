"""``docs/INVENTORY.md``: what the store holds, per source, counted from the database.

Only what the repository may show: the names of the sources are in its code, and beside them stand
numbers and dates. Files are those the loader has read; the sizes are of those files.
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Any

import psycopg

from soca_fm.config import PROJECT_ROOT

OUT = PROJECT_ROOT / "docs" / "INVENTORY.md"

QUERY = """
SELECT so.name, so.access_class, coalesce(s.n, 0), coalesce(s.n_obs, 0), s.first_ts, s.last_ts,
       coalesce(e.n, 0), coalesce(f.n, 0), coalesce(f.bytes, 0)
FROM source so
LEFT JOIN (SELECT source_id, count(*) FILTER (WHERE kind IS DISTINCT FROM 'reading') AS n, sum(coalesce(n_obs, 0))::bigint AS n_obs, min(first_ts) AS first_ts,
                  max(last_ts) AS last_ts FROM series GROUP BY 1) s USING (source_id)
LEFT JOIN (SELECT source_id, count(*) AS n FROM event GROUP BY 1) e USING (source_id)
LEFT JOIN (SELECT source_id, count(DISTINCT path) AS n, sum(bytes)::bigint AS bytes FROM ingest_file
           WHERE status = 'loaded' GROUP BY 1) f USING (source_id)
ORDER BY so.name
"""


def size(n: float) -> str:
    for unit in ("B", "kB", "MB", "GB"):
        if n < 1024:
            return f"{n:.0f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


def render(rows: list[tuple[Any, ...]], now: dt.datetime) -> str:
    def day(ts: dt.datetime | None) -> str:
        return f"{ts:%Y-%m-%d}" if ts else ""

    lines = [
        "# Data inventory",
        "",
        f"*What the store holds, written on {now:%Y-%m-%d} by `python -m soca_fm.registry inventory`. Do not edit by hand.*",
        "",
        "`public`, `restricted` and `internal` say who may see the data of a source (`docs/LICENCES.md`). Series may end",
        "in the future: forecasts and calendars; the values of forecast runs are not counted. A source without series or events gives other tables, such as the registers.",
        "",
        "| Source | Access | Series | Values | First | Last | Events | Files read | Their size |",
        "|---|---|---:|---:|---|---|---:|---:|---:|",
    ]
    for name, access, series, values, first, last, events, files, bytes_ in rows:
        lines.append(
            f"| {name} | {access} | {series:,} | {values:,} | {day(first)} | {day(last)} | {events:,} | {files:,} | {size(bytes_)} |"
        )
    series, values, events, files, bytes_ = (sum(r[i] for r in rows) for i in (2, 3, 6, 7, 8))
    lines.append(
        f"| **{len(rows)} sources** | | **{series:,}** | **{values:,}** | | | **{events:,}** | **{files:,}** | **{size(bytes_)}** |"
    )
    return "\n".join(lines) + "\n"


def write(conn: psycopg.Connection[Any], out: Path = OUT) -> Path:
    rows = conn.execute(QUERY).fetchall()
    out.write_text(render(rows, dt.datetime.now(dt.UTC)), encoding="utf-8", newline="\n")
    return out
