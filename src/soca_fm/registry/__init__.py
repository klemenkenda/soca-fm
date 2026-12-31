"""The registry: what every series is (plan 05).

Tables ``source``, ``quantity``, ``entity_type``, ``entity``, ``entity_xref`` and ``series`` are
filled from the connectors' own descriptions, the semantic table and ``raw/<source>/series.jsonl``.

    python -m soca_fm.registry sync [--source X] [--dry-run]
    python -m soca_fm.registry review

    sync(raw, only=...)       everything, or the series of some sources
    series.ensure(...)        keys met in data without metadata (called by the loader)

A sync never deletes: a source, entity or series that disappears from the files keeps its row.
"""

from __future__ import annotations

import contextlib
import hashlib
import logging
import time
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any

import psycopg

from soca_fm import semantics
from soca_fm.store import db

from . import added, entities, quantities, sections, series, sources
from .normalise import NormalRecord

log = logging.getLogger(__name__)
LOCK = 5_005_001  # one sync at a time: pg_advisory_xact_lock


class _DryRun(Exception):
    pass


@contextlib.contextmanager
def _transaction(conn: psycopg.Connection[Any] | None, dry_run: bool) -> Iterator[psycopg.Connection[Any]]:
    """One transaction under the registry lock; rolled back when ``dry_run``."""
    with db.use(conn) as c:
        try:
            with c.transaction():
                c.execute("SELECT pg_advisory_xact_lock(%s)", [LOCK])
                yield c
                if dry_run:
                    raise _DryRun
        except _DryRun:
            pass


def rules_version() -> str:
    """Changes whenever the rules do: the registry's code and its flat files, and the semantic table."""
    h = hashlib.sha256()
    here = Path(__file__).parent
    for path in sorted([*here.glob("*.py"), *here.glob("*.csv"), semantics.TABLE]):
        h.update(path.name.encode())
        h.update(path.read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()[:16]


def signature(raw: Path, name: str, version: str) -> str | None:
    """What a source's metadata file and the rules looked like; None without a file."""
    try:
        st = (Path(raw) / name / "series.jsonl").stat()
    except OSError:
        return None
    return f"{st.st_size}:{st.st_mtime_ns}:{version}"


def _signed(conn: psycopg.Connection[Any]) -> dict[str, str]:
    """{source: the signature its series were last written with}."""
    return dict(
        conn.execute("SELECT name, meta->'registry'->>'signature' FROM source WHERE meta->'registry' ? 'signature'")
    )


def _sign(conn: psycopg.Connection[Any], name: str, sig: str | None) -> None:
    conn.execute(
        "UPDATE source SET meta = jsonb_set(meta, '{registry}', jsonb_build_object('signature', %s::text)) "
        "WHERE name = %s AND meta->'registry'->>'signature' IS DISTINCT FROM %s",
        [sig, name, sig],
    )


def folders(raw: Path) -> list[str]:
    """Sources that have a metadata file."""
    return sorted(p.parent.name for p in Path(raw).glob("*/series.jsonl"))


def read(raw: Path, names: Iterable[str]) -> dict[str, list[NormalRecord]]:
    """{source: its normalised records}."""
    table = semantics.rows()
    return {name: series.normalised(name, series.records(raw, name), table) for name in names}


def sync(
    raw: Path,
    only: Iterable[str] | None = None,
    dry_run: bool = False,
    conn: psycopg.Connection[Any] | None = None,
    modules: dict[str, Any] | None = None,
    force: bool = False,
) -> dict[str, Any]:
    """Bring the registry in line with the files. Returns what changed.

    Sources, quantities, entity types and entities are always done for everything: which codes are
    one station can only be decided with all sources on the table. ``only`` limits the series.
    One transaction for the shared tables, then one per source.

    Cheap when nothing happened: a source whose metadata file has the size and time it had when its
    series were last written is skipped, and when that holds for every source nothing is read at
    all. A change of the rules (this package, its flat files, the semantic table), a change of any
    entity, ``only`` and ``force`` all do the work in full."""
    t0 = time.monotonic()
    raw = Path(raw)
    names = folders(raw)
    wanted = sorted(set(only)) if only else names
    unknown = sorted(set(wanted) - set(names) - sources.ACCESS.keys())
    if unknown:
        raise ValueError(f"no series.jsonl under {raw} for: {', '.join(unknown)}")
    wanted = [name for name in wanted if name in names]  # a source of events alone has no series
    version = rules_version()
    now = {name: signature(raw, name, version) for name in names}
    with db.use(conn) as c:
        before = _signed(c)
    changed = [name for name in wanted if before.get(name) != now[name]]
    if not (changed or only or force or dry_run):
        with _transaction(conn, False) as c:  # a file without series may be new: its date is in the credit
            sources.sync(c, modules, raw)
            added.sync(c, raw)
        return {
            "dry_run": False,
            "unchanged": True,
            "series": {},
            "read": {},
            "seconds": round(time.monotonic() - t0, 1),
        }
    normals = read(raw, names)
    places = entities.administrative() + [n.place for recs in normals.values() for n in recs if n.place]
    groups = entities.clusters(places, entities.overrides())
    out: dict[str, Any] = {"dry_run": dry_run, "series": {}}
    with _transaction(conn, dry_run) as c:
        out["sources"] = sources.sync(c, modules, raw)
        out["added"] = added.sync(c, raw)
        out["quantities"] = quantities.sync(c)
        out["entity_types"] = entities.sync_types(c)
        out["entities"] = entities.apply(c, groups, whole=True)
        out["sections"] = sections.place(c, raw)
        out["regions"] = entities.sync_regions(c)
        out["belong"] = entities.belong(c)
        if dry_run:  # the series need the entities of this transaction
            for name in wanted:
                out["series"][name] = series.sync(c, name, normals[name])
    if not dry_run:
        e = out["entities"]
        moved = e["created"] or e["xrefs"] or e["merged"]  # then any series may belong elsewhere
        for name in wanted if (only or force or moved) else changed:
            with _transaction(conn, False) as c:
                out["series"][name] = series.sync(c, name, normals[name])
                _sign(c, name, now[name])
    out["read"] = {name: len(recs) for name, recs in normals.items() if name in wanted}
    out["seconds"] = round(time.monotonic() - t0, 1)
    return out
