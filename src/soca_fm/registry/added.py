"""When a source came: the moment its first data were in the system (D-174).

One meaning for all sources, and one trace: the time of the oldest file we wrote for it. A file keeps that time
when it is loaded again, unlike ``ingest_file.loaded_at`` (which for most says 20 December 2026, the day everything
was moved into the database). It is looked up once per source, on the disk and in the ledger, and kept in
``source.meta->'added'``; until the registry has been here, ``since`` in ``store.queries.arrivals`` answers from the ledger.
"""

from __future__ import annotations

import csv
import datetime as dt
import io
import os
import zipfile
from pathlib import Path
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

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


def addresses(raw: Path) -> tuple[str, int] | None:
    """The newest file of GURS's register of addresses and how many house numbers it holds. The register stays a
    file, read to place the health care, so the store cannot count it."""
    files = sorted((raw / "gurs_rn" / "files").glob("addresses_*.zip"))
    if not files:
        return None
    with zipfile.ZipFile(files[-1]) as z:
        member = next(n for n in z.namelist() if n.lower().endswith(".csv"))
        with z.open(member) as f:  # a house number with flats has a row per flat
            rows = csv.DictReader(io.TextIOWrapper(f, encoding="utf-8-sig"))
            return files[-1].name, len({r["EID_HISNA_STEVILKA"] for r in rows})


def count_files(conn: psycopg.Connection[Any], raw: Path) -> int:
    """Writes ``source.meta.in_file`` = {file, n} for the source that is kept as a file, once per file. How many."""
    row = conn.execute("SELECT source_id, meta->'in_file'->>'file' FROM source WHERE name = 'gurs_rn'").fetchone()
    newest = max((p.name for p in (raw / "gurs_rn" / "files").glob("addresses_*.zip")), default=None)
    if row is None or newest is None or row[1] == newest:
        return 0
    counted = addresses(raw)
    if counted is None:
        return 0
    conn.execute(
        "UPDATE source SET meta = coalesce(meta, '{}') || %s WHERE source_id = %s",
        [Jsonb({"in_file": {"file": counted[0], "n": counted[1]}}), row[0]],
    )
    return 1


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
    count_files(conn, Path(raw))
    return n
