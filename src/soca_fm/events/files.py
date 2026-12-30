"""Which raw files hold events, and how one of them gets into the store.

``KINDS`` is the dispatch table of plan 10: a path under ``data/raw`` names its kind, the kind
names the reader. The loader (``store/loader.py``) asks here for every notice that is not a tidy
table, and after loading an outage table of ENTSO-E. ``backfill`` reads what the ledger
(``ingest_file``) does not know yet; ``reconcile`` does the same for the kinds that were started.

A file is one transaction: its events, what follows from them (earthquake twins, ended road
events) and its ledger line. Files are told apart in the ledger by path and content, as the
loader does for tables.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import hashlib
import logging
import re
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import psycopg

from soca_fm.registry import sources as registry_sources
from soca_fm.store import db

from . import (
    accidents,
    celje_cuts,
    earthquakes,
    hotspots,
    interventions,
    lightning,
    outages,
    power_cuts,
    road,
    warnings,
)
from .store import Parsed, Written, upsert

log = logging.getLogger(__name__)
Conn = psycopg.Connection[Any]
UTC = dt.UTC


@dataclasses.dataclass(frozen=True)
class Kind:
    name: str  # what ``backfill --kind`` takes
    source: str
    pattern: re.Pattern[str]  # of the path below the data directory, forward slashes
    parse: Callable[[Path], Parsed] | None = None
    together: Callable[[list[Path]], Parsed] | None = None  # for a kind whose files are read as one
    after: Callable[[Conn, Path], Any] | None = None  # in the same transaction, once the events are in
    seen: Callable[[Path], dt.datetime] | None = None  # when the provider said so; default: the file's time


def _link(conn: Conn, _path: Path) -> int:
    return earthquakes.link(conn)


def _names(conn: Conn, _path: Path) -> int:
    return int(conn.execute(outages.NAMES, {"source": outages.SOURCE}).rowcount)


KINDS = [
    Kind("earthquakes", "arso_potresi", re.compile(r"^raw/arso_potresi/files/events\.csv$"), earthquakes.parse_arso, after=_link),
    Kind("earthquakes", "seismic", re.compile(r"^raw/seismic/files/events_\d{4}\.csv$"), earthquakes.parse_emsc, after=_link),
    Kind("lightning", "lightning", re.compile(r"^raw/lightning/files/flashes_\d{4}-\d{2}\.csv$"), lightning.parse),
    Kind("accidents", "police_accidents", re.compile(r"^raw/police_accidents/files/pn\d{4}\.zip$"), accidents.parse),
    Kind("road", "nap", re.compile(r"^raw/nap/files/\d{8}/(?:events_tisa|events|roadworks)_\d{8}T\d{6}\.gz$"),
         road.parse, after=road.close, seen=lambda p: road.poll_time(p)[1]),
    Kind("interventions", "sos112", re.compile(r"^raw/sos112/files/interventions_\d{4}\.json\.gz$"), interventions.parse_archive,
         after=interventions.no_place),
    Kind("interventions", "sos112", re.compile(r"^raw/sos112/files/live_events\.parquet$"), interventions.parse_live,
         after=interventions.no_place),
    Kind("outages", "entsoe", re.compile(r"^raw/entsoe/outage_[a-z]+_(?:\d{4}(?:_\d{2})?|recent)\.parquet$"),
         together=outages.parse, after=_names),
    Kind("hotspots", "firms", re.compile(r"^raw/firms/files/hotspots\.csv$"), hotspots.parse),
    Kind("warnings", "meteoalarm", re.compile(r"^raw/meteoalarm/files/\d{8}/warnings_\d{8}T\d{6}\.json\.gz$"),
         warnings.parse, after=warnings.close, seen=warnings.poll_time),
    Kind("power_cuts", "power_cuts", re.compile(r"^raw/power_cuts/files/\d{8}/(?:maribor|gorenjska|primorska)_\d{8}T\d{6}\.json\.gz$"),
         power_cuts.parse, after=power_cuts.after, seen=power_cuts.poll_time),
    Kind("celje_cuts", "celje_cuts", re.compile(r"^raw/celje_cuts/files/\d{8}/celje_\d{8}T\d{6}\.json\.gz$"),
         celje_cuts.parse, after=celje_cuts.after, seen=celje_cuts.poll_time),
]  # fmt: skip
NAMES = sorted({k.name for k in KINDS})


def kind_of(path: str) -> Kind | None:
    """The kind of a path relative to the data directory, or None: not a file of events."""
    return next((k for k in KINDS if k.pattern.match(path)), None)


def is_table(kind: Kind) -> bool:
    """Is this kind read from tidy tables, which the loader also loads as series?"""
    return kind.together is not None


def _data_dir() -> Path:
    from soca_fm.store import loader

    return loader.data_dir()


def _mtime(path: Path) -> dt.datetime:
    return dt.datetime.fromtimestamp(int(path.stat().st_mtime * 1000) / 1000, UTC)


def siblings(kind: Kind) -> list[Path]:
    """Every file of a kind that is on the disk now, by path."""
    root = _data_dir()
    base = root / "raw" / kind.source
    found = base.glob("*.parquet") if is_table(kind) else (base / "files").rglob("*")
    return sorted(p for p in found if p.is_file() and kind.pattern.match(p.relative_to(root).as_posix()))


def read(kind: Kind, path: Path) -> tuple[Parsed, dt.datetime]:
    """The events of a file (for a kind read as one: of all its files) and when they were said."""
    if kind.together is not None:
        paths = siblings(kind)
        return kind.together(paths), max((_mtime(p) for p in paths), default=_mtime(path))
    assert kind.parse is not None
    return kind.parse(path), kind.seen(path) if kind.seen else _mtime(path)


def write(conn: Conn, kind: Kind, path: Path, again: bool = False) -> tuple[Parsed, Written]:
    """Read a file and write its events and what follows from them; no ledger line."""
    parsed, seen = read(kind, path)
    with conn.transaction():
        written = upsert(conn, kind.source, parsed, seen, again=again)
        if kind.after is not None:
            kind.after(conn, path)
    return parsed, written


def load_file(path: Path | str, source: str, *, conn: Conn | None = None, known_sha: str | None = None,
              again: bool = False) -> Any:  # fmt: skip
    """One file of events into the store, with its line in the ledger; safe to call again.
    Returns the loader's ``LoadResult``."""
    from soca_fm.store import loader

    t0 = time.monotonic()
    rel = loader.relative(path)
    res = loader.LoadResult(rel, source, "skipped")
    kind = kind_of(rel)
    if kind is None or kind.source != source:
        res.reason = "not a file of events"
        return res
    full = loader.data_dir() / rel
    seen = "SELECT 1 FROM ingest_file WHERE path = %s AND sha256 = %s AND status = ANY(%s)"
    with db.use(conn) as c, c.transaction():
        if known_sha and not again and c.execute(seen, [rel, known_sha, list(loader._OK)]).fetchone():
            res.reason, res.sha256 = "loaded before", known_sha
            return res
    try:
        st = full.stat()
        res.sha256 = hashlib.sha256(full.read_bytes()).hexdigest()
    except FileNotFoundError:
        res.status, res.reason = "gone", "the file is not there any more"
        return res
    with db.use(conn) as c, c.transaction():
        if not again and c.execute(seen, [rel, res.sha256, list(loader._OK)]).fetchone():
            res.reason = "loaded before"
            return res
        parsed, written = write(c, kind, full, again=again)
        res.rows_read = parsed.rows_read or len(parsed.rows)
        res.rows_new, res.rows_loaded = written.new, written.rows
        res.status = "loaded"
        source_id = registry_sources.ensure(c, source)
        c.execute(
            "UPDATE ingest_file SET status = 'superseded' WHERE path = %s AND sha256 IS DISTINCT FROM %s AND status = 'loaded'",
            [rel, res.sha256],
        )
        span = (parsed.rows["t_start"].min(), parsed.rows["t_start"].max()) if len(parsed.rows) else (None, None)
        loader._ledger(
            c,
            source_id,
            rel,
            res.sha256,
            bytes=st.st_size,
            mtime=loader._mtime(st.st_mtime),
            rows_read=res.rows_read,
            rows_loaded=res.rows_loaded,
            series_new=0,
            first_ts=None if span[0] is None else span[0].to_pydatetime(),
            last_ts=None if span[1] is None else span[1].to_pydatetime(),
            status="loaded",
            error=None,
        )
        c.execute("SELECT pg_notify('obs_loaded', %s)", [source])
    res.seconds = time.monotonic() - t0
    return res


def after_table(conn: Conn, path: str, source: str) -> Written | None:
    """Called by the loader after it loaded a tidy table: the events that are read from tables."""
    kind = kind_of(path)
    if kind is None or kind.source != source or not is_table(kind):
        return None
    _, written = write(conn, kind, _data_dir() / path)
    return written


# ------------------------------------------------------------------ backfill and reconcile
def missing(name: str, conn: Conn | None = None) -> list[tuple[Kind, Path]]:
    """The files of the kinds of this name that the ledger does not know as they are now, in the
    order in which they were said (a polled feed must be read in its order). Kinds read from
    tables are not listed: their ledger lines are the loader's."""
    from soca_fm.store import loader

    root = loader.data_dir()
    out: list[tuple[Kind, Path]] = []
    with db.use(conn) as c:
        for kind in (k for k in KINDS if k.name == name and not is_table(k)):
            done, _ = loader._ledger_of(c, kind.source)
            for p in siblings(kind):
                st = p.stat()
                if (st.st_size, loader._mtime(st.st_mtime)) not in done.get(p.relative_to(root).as_posix(), ()):
                    out.append((kind, p))
    return _in_order(out)


def _in_order(files: list[tuple[Kind, Path]]) -> list[tuple[Kind, Path]]:
    return sorted(files, key=lambda kp: (kp[0].seen(kp[1]) if kp[0].seen else _mtime(kp[1]), kp[1].as_posix()))


def started(conn: Conn | None = None) -> list[str]:
    """The kinds with at least one file in the ledger: those a backfill has reached."""
    from soca_fm.store import loader

    root = loader.data_dir()
    out = set()
    with db.use(conn) as c:
        for kind in KINDS:
            done, _ = loader._ledger_of(c, kind.source)
            if any(kind.pattern.match(path) for path in done) and (root / "raw" / kind.source).exists():
                out.add(kind.name)
    return sorted(out)


def backfill(name: str, limit: int | None = None, again: bool = False) -> dict[str, Any]:
    """Read every file of a kind that is not in the store yet. ``again``: every file, whatever the
    ledger says (after a change of the importer)."""
    from soca_fm.store import loader

    if name not in NAMES:
        raise SystemExit(f"no kind of events named {name!r}: one of {', '.join(NAMES)}")
    kinds = [k for k in KINDS if k.name == name]
    every = [(k, p) for k in kinds if not is_table(k) for p in siblings(k)]
    todo = _in_order(every) if again else missing(name)
    # a kind read from tables is read as one, from all of them: one of its files stands for all
    todo += [(k, found[0]) for k in kinds if is_table(k) and (found := siblings(k))]
    out: dict[str, Any] = {"kind": name, "files": len(todo), "loaded": 0, "failed": 0, "rows_read": 0, "new": 0, "changed": 0}  # fmt: skip
    t0 = last = time.monotonic()
    for i, (kind, p) in enumerate(todo[:limit] if limit else todo):
        try:
            if is_table(kind):  # the ledger lines of tables are the loader's
                with db.connect() as c:
                    parsed, written = write(c, kind, p, again=again)
                rows_read, new, rows = parsed.rows_read, written.new, written.rows
            else:
                r = load_file(p, kind.source, again=again)
                rows_read, new, rows = r.rows_read, r.rows_new, r.rows_loaded
        except Exception as e:
            if loader._transient(e):
                raise
            log.error("[%s] %s not read: %s: %s", kind.source, p.name, type(e).__name__, str(e).splitlines()[0][:300])
            if not is_table(kind):
                loader.record_failure(loader.relative(p), kind.source, f"{type(e).__name__}: {e}")
            out["failed"] += 1
            continue
        out["loaded"] += 1
        out["rows_read"] += rows_read
        out["new"] += new
        out["changed"] += rows - new
        if time.monotonic() - last > 30:
            last = time.monotonic()
            log.info("[%s] %d of %d files, %s events new", name, i + 1, len(todo), f"{out['new']:,}")
    out["seconds"] = round(time.monotonic() - t0, 1)
    return out


def reconcile() -> dict[str, Any]:
    """For every kind a backfill has reached: read the files the notices did not bring."""
    out: dict[str, Any] = {}
    for name in started():
        if missing(name):
            out[name] = backfill(name)
            log.info("[events] %s", out[name])
    return out


__all__ = ["KINDS", "NAMES", "Kind", "after_table", "backfill", "kind_of", "load_file", "missing", "reconcile", "started"]  # fmt: skip
