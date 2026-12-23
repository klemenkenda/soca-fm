"""When a source came: the moment its first data were in the system (D-174).

One meaning for all sources, and one trace: the time of the oldest file we wrote for it. A file keeps that time
when it is loaded again, unlike ``ingest_file.loaded_at`` (which for most says 20 December 2026, the day everything
was moved into the database). It is looked up once per source, on the disk and in the ledger, and kept in
``source.meta->'added'``; until the registry has been here, ``since`` in ``store.queries.arrivals`` answers from the ledger.
"""

from __future__ import annotations

import datetime as dt
import os
from pathlib import Path
from typing import Any

import psycopg

# the first commit of the project: a file with an older time was unpacked with the time its publisher gave it
BEGAN = dt.datetime(2026, 12, 18, 0, 54, 16, tzinfo=dt.UTC)


def first_file(folder: Path, now: dt.datetime | None = None) -> dt.datetime | None:
    """The time of the oldest file under ``folder`` that can be ours."""
    lo, hi = BEGAN.timestamp(), (now or dt.datetime.now(dt.UTC)).timestamp()
    oldest = None
    for where, _, names in os.walk(folder):
        for name in names:
            try:
                at = os.stat(os.path.join(where, name)).st_mtime
            except OSError:  # gone meanwhile
                continue
            if lo <= at <= hi and (oldest is None or at < oldest):
                oldest = at
    return dt.datetime.fromtimestamp(oldest, dt.UTC) if oldest is not None else None


def sync(conn: psycopg.Connection[Any], raw: Path) -> int:
    """Writes it for every source that has data and no such time yet. How many."""
    n = 0
    missing = conn.execute(
        """SELECT s.source_id, s.name, (SELECT min(f.mtime) FROM ingest_file f
                                         WHERE f.source_id = s.source_id AND f.mtime BETWEEN %s AND now())
             FROM source s WHERE NOT s.meta ? 'added'""",
        [BEGAN],
    ).fetchall()
    for source_id, name, loaded in missing:
        found = [t for t in (loaded, first_file(Path(raw) / name)) if t is not None]
        if found:
            conn.execute(
                "UPDATE source SET meta = meta || jsonb_build_object('added', %s::text) WHERE source_id = %s",
                [min(found).astimezone(dt.UTC).isoformat(timespec="seconds"), source_id],
            )
            n += 1
    return n
