"""Take a source for admins only out again, with all that was collected of it (D-202).

    python -m soca_fm.registry remove <source>          what would be deleted; nothing is
    python -m soca_fm.registry remove <source> --yes    deletes it

Only for the sources of ``soca_fm.admins_only``: they are collected on the condition that this is possible.
Its files, its logs, its notices to the loader and its rows go. Its job must be paused first, or it would
collect anew. The files are never copied to the backup (``jobs.backup.SKIP``), but the nightly dumps of the
database hold its events until they are replaced: 14 days on this machine, four weeks on the other one.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import psycopg

from soca_fm import admins_only
from soca_fm.jobs import common as jobs

# in the order in which they can go; what hangs on the source itself (its grants) goes with it
TABLES = ("event", "news", "ingest_file")


class Refused(Exception):
    """Nothing was deleted, and why."""


def _paths(name: str, data: Path) -> list[Path]:
    found = [data / "raw" / name, data / "_cache" / name]
    for folder in (data / "logs", data / "outbox"):
        found += sorted(p for p in folder.glob("*") if admins_only.named(p.name) and name in p.name)
    return [p for p in found if p.exists()]


def plan(conn: psycopg.Connection[Any], name: str, data: Path) -> dict[str, Any]:
    """What there is of the source: files with their size, rows by table. Changes nothing."""
    if name not in admins_only.NAMES:
        raise Refused(f"{name} is not a source for admins only: this command does not touch it")
    paths = _paths(name, data)
    files = [f for p in paths for f in ([p] if p.is_file() else p.rglob("*")) if f.is_file()]
    row = conn.execute("SELECT source_id FROM source WHERE name = %s", [name]).fetchone()
    counts = {}
    for table in (*TABLES, "source_grant", "series"):
        found = conn.execute(f"SELECT count(*) FROM {table} WHERE source_id = %s", [row[0] if row else None]).fetchone()
        counts[table] = int(found[0]) if found else 0
    return {
        "source": name,
        "source_id": row[0] if row else None,
        "paths": paths,
        "files": len(files),
        "bytes": sum(f.stat().st_size for f in files),
        "rows": counts,
    }


def remove(conn: psycopg.Connection[Any], name: str, data: Path) -> dict[str, Any]:
    """Delete it: first the rows, in one transaction, then the files. Can be run again if it was cut off."""
    found = plan(conn, name, data)
    if not (jobs.CONTROL / f"pause-{name}").exists():
        raise Refused(f"its job is not paused: run `python -m soca_fm.jobs pause {name}` first")
    if found["rows"]["series"]:
        raise Refused("it has series, which this command does not know how to delete")
    with conn.transaction():
        for table in TABLES:
            conn.execute(f"DELETE FROM {table} WHERE source_id = %s", [found["source_id"]])
        conn.execute("DELETE FROM source WHERE source_id = %s", [found["source_id"]])
    for p in found["paths"]:
        if p.is_dir():
            shutil.rmtree(p)
        else:
            p.unlink(missing_ok=True)
    return found


def said(found: dict[str, Any], done: bool) -> str:
    """The plan in lines, for the person at the command line."""
    lines = [f"{found['source']}: {'deleted' if done else 'would be deleted, nothing is yet'}"]
    lines += [f"  {p}" for p in found["paths"]]
    lines.append(f"  {found['files']} files, {found['bytes'] / 1e6:.1f} MB")
    lines += [f"  {n} rows of {table}" for table, n in found["rows"].items()]
    lines.append(
        "  Left: the dumps of the database made before hold its events, up to 14 days here and four weeks on the backup machine."
    )
    if not done:
        lines.append("  This cannot be undone. Pause its job, then run the command again with --yes.")
    return "\n".join(lines)
