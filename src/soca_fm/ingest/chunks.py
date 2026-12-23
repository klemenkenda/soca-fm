"""Chunks of a download: what is planned, what is left to do, and the loop that does it (plan 09).

A connector says which files a product consists of (``plan_years``, ``plan_months``, ``plan_days`` or
its own list of ``Chunk``), and ``run_chunks`` fetches those that are missing::

    def plan(product, opts):
        return plan_days(opts.start, opts.end, 31, name=lambda a, b, open: f"price_{a:%Y%m%d}" if open
                         else f"price_{a:%Y%m%d}_{b:%Y%m%d}", today=opts.today)

    def run(product, opts):
        return run_chunks(NAME, plan(product, opts), fetch_one, opts, refresh_open_after=timedelta(hours=6))

One rule for all connectors (``todo``):

    closed chunk on disk or marked empty   skip, if it was fetched after its end (see below)
    closed chunk fetched before its end    ask once more
    open chunk on disk                     fetch again when the file is older than ``refresh_open_after``
    open chunk that had nothing            ask again ``recheck_empty_after`` after it was last asked
                                           (remembered in ``_empty_open/``; an ``_empty`` marker of an
                                           open chunk means nothing)
    ``force``                              fetch everything

A chunk is *open* while the provider may still add to it or change it. Its name must not contain
a date that moves: an open chunk is named by its start, and gets its final name when it closes.
The file it replaces (``Chunk.supersedes``) is removed only after the new one is written.

Closed means complete (D-135). A chunk that keeps its name when it closes (a year, a month) may be on
disk with the days up to its last fetch only. So the day of every fetch is kept in ``_written/<name>``,
and a closed chunk is done only if it was fetched after its last day plus ``Chunk.settle``, the time the
provider takes to deliver that day. One that was not is asked once more, when that time has come; the
answer counts whatever it holds, also nothing, so a provider whose data end earlier is not asked for ever.
The time of the file itself says when it was fetched only where no record is, or where it is older than the
record (an older copy was put back). A file copied without its time looks newer, and then the record holds.
The same holds for a marker in ``_empty``: one made before the provider could have the chunk is not the last word.
Chunks that ended, with their ``settle``, before ``RECORDS_FROM`` were all fetched after it: no look.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import fnmatch
import logging
import os
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Any

import pandas as pd

from soca_fm.error_kinds import counted

from . import common

log = logging.getLogger("soca_fm.ingest")

Namer = Callable[[dt.date, dt.date, bool], str]


@dataclass(frozen=True)
class Chunk:
    name: str  # file name without extension, as given to save_frame
    start: dt.date | None = None
    end: dt.date | None = None  # inclusive
    open: bool = False  # may still change at the provider
    item: Any = field(default=None, compare=False)  # what the connector needs to fetch it (kind, station, ...)
    supersedes: tuple[str, ...] = field(default=(), compare=False)  # chunk names (or patterns) it replaces once written
    # a file the connector stores itself (``SAVED``), relative to the source folder
    # (``files/efas_forecast/efas_forecast_20261201.nc``): this file, not ``<name>.parquet``, says it is done
    path: str | None = field(default=None, compare=False)
    settle: dt.timedelta = field(default=dt.timedelta(0), compare=False)  # how late the provider has its last day

    def settled(self, day: dt.date) -> bool:
        """Whether all of the chunk can be had on ``day``. One without an end never changes."""
        return self.end is None or day > self.end + self.settle


class StopRun(Exception):
    """Raised by a fetch function to end the run early without counting a failure (quota used up)."""


SAVED = object()  # returned by a fetch function that stored the chunk itself
SKIPPED = object()  # returned when the chunk cannot be fetched now: nothing stored, nothing marked, no failure


def _open_from(n: int, end: dt.date, today: dt.date, open_last: int) -> int:
    """Index of the first open chunk: the last ``open_last`` ones, if the plan reaches the present."""
    reaches_now = end >= today - dt.timedelta(days=1)
    return n - open_last if reaches_now and open_last > 0 else n


def _build(
    windows: list[tuple[dt.date, dt.date]],
    end: dt.date,
    name: Namer,
    open_last: int,
    today: dt.date | None,
    item: Any,
    settle: dt.timedelta,
) -> list[Chunk]:
    today = today or dt.date.today()
    first_open = _open_from(len(windows), end, today, open_last)
    return [
        Chunk(name(a, b, i >= first_open), a, b, i >= first_open, item, settle=settle)
        for i, (a, b) in enumerate(windows)
    ]


def plan_years(
    start: dt.date,
    end: dt.date,
    *,
    name: Namer,
    open_last: int = 1,
    today: dt.date | None = None,
    item: Any = None,
    settle: dt.timedelta = dt.timedelta(0),
) -> list[Chunk]:
    """One chunk per calendar year between ``start`` and ``end`` (inclusive, cut at both)."""
    w = [(max(start, dt.date(y, 1, 1)), min(end, dt.date(y, 12, 31))) for y in range(start.year, end.year + 1)]
    return _build(w, end, name, open_last, today, item, settle)


def plan_months(
    start: dt.date,
    end: dt.date,
    *,
    name: Namer,
    open_last: int = 1,
    today: dt.date | None = None,
    item: Any = None,
    settle: dt.timedelta = dt.timedelta(0),
) -> list[Chunk]:
    """One chunk per calendar month between ``start`` and ``end`` (inclusive, cut at both)."""
    w, cur = [], dt.date(start.year, start.month, 1)
    while cur <= end:
        nxt = dt.date(cur.year + cur.month // 12, cur.month % 12 + 1, 1)
        w.append((max(start, cur), min(end, nxt - dt.timedelta(days=1))))
        cur = nxt
    return _build(w, end, name, open_last, today, item, settle)


def plan_days(
    start: dt.date,
    end: dt.date,
    days: int,
    *,
    name: Namer,
    open_last: int = 1,
    today: dt.date | None = None,
    item: Any = None,
    settle: dt.timedelta = dt.timedelta(0),
) -> list[Chunk]:
    """Chunks of ``days`` days counted from ``start``; the last one is cut at ``end``."""
    w, cur = [], start
    while cur <= end:
        nxt = min(cur + dt.timedelta(days=days - 1), end)
        w.append((cur, nxt))
        cur = nxt + dt.timedelta(days=1)
    return _build(w, end, name, open_last, today, item, settle)


NEVER = dt.timedelta(days=365000)  # refresh_open_after: an open chunk on disk is not fetched again
RECORDS_FROM = dt.date(2026, 12, 17)  # the first files were fetched on 18 December 2026


def safe(name: str) -> str:
    return "".join(c if c.isalnum() or c in "-_.=" else "_" for c in name)  # as common.out_path


def note_fetched(source: str, chunk: Chunk, day: dt.date | None = None) -> None:
    """Keep the day on which ``chunk`` was fetched, whatever came. ``run_chunks`` does it; a connector with a
    loop of its own calls it. No record for what had long ended (thousands of files of old years)."""
    if chunk.end is None or chunk.end + chunk.settle < RECORDS_FROM:
        return
    d = common.source_dir(source) / "_written"
    d.mkdir(exist_ok=True)
    (d / safe(chunk.name)).write_text(f"{day or dt.date.today():%Y-%m-%d}", "utf-8")


class Archive:
    """What a source has on disk, from one listing per folder (asking the disk about each of
    100,000 chunks takes minutes)."""

    def __init__(self, source: str, today: dt.date | None = None):
        self.today = today or dt.date.today()
        root = common.source_dir(source)
        self.suffix = common.out_path(source, "x").name[1:]
        self.files = self._listed(root)
        self.empty = self._listed(root / "_empty")
        self.open_empty = self._listed(root / "_empty_open")
        self.written = self._listed(root / "_written")
        self.now = time.time()
        self.root, self.folders = root, {}

    @staticmethod
    def _listed(d) -> dict[str, float]:
        try:
            return {e.name: e.stat().st_mtime for e in os.scandir(d) if e.is_file()}
        except OSError:
            return {}

    def age(self, name: str) -> dt.timedelta | None:
        t = self.files.get(safe(name) + self.suffix)
        return None if t is None else dt.timedelta(seconds=max(0.0, self.now - t))

    def on_disk(self, name: str) -> bool:
        return safe(name) + self.suffix in self.files

    def fetched_whole(self, chunk: Chunk, mtime: float) -> bool:
        """Whether the closed ``chunk`` on disk was fetched after its end, or cannot be had whole yet."""
        if chunk.end is None or chunk.end + chunk.settle < RECORDS_FROM or not chunk.settled(self.today):
            return True
        day = dt.date.fromtimestamp(mtime)
        if safe(chunk.name) in self.written:
            with contextlib.suppress(OSError, ValueError):  # a damaged record: the file's own time
                day = min(day, dt.date.fromisoformat((self.root / "_written" / safe(chunk.name)).read_text("utf-8")))
        return chunk.settled(day)

    def _own(self, path: str) -> float | None:
        """Modification time of a file the connector stored itself; one listing per folder."""
        folder, _, name = path.replace("\\", "/").rpartition("/")
        if folder not in self.folders:
            self.folders[folder] = self._listed(self.root / folder) if folder else self.files
        return self.folders[folder].get(name)

    def older(self, chunk: Chunk) -> float | None:
        """Modification time of the newest file that ``chunk`` will replace."""
        found = []
        for old in chunk.supersedes:
            head = old.split("*")[0].split("?")[0].split("[")[0]
            found += [
                t
                for name, t in self.files.items()
                if name.startswith(head) and fnmatch.fnmatchcase(name, old + self.suffix)
            ]
        return max(found, default=None)

    def is_done(self, chunk: Chunk, refresh_open_after: dt.timedelta, recheck_empty_after: dt.timedelta) -> bool:
        if chunk.path is not None:
            t = self._own(chunk.path)
            if not chunk.open:
                return self._nothing(chunk, recheck_empty_after) if t is None else self.fetched_whole(chunk, t)
            age = None if t is None else dt.timedelta(seconds=max(0.0, self.now - t))
        else:
            if not chunk.open:
                t = self.files.get(safe(chunk.name) + self.suffix)
                return self._nothing(chunk, recheck_empty_after) if t is None else self.fetched_whole(chunk, t)
            age = self.age(chunk.name)
        if age is not None:
            return age < refresh_open_after
        return self._asked(chunk, recheck_empty_after)

    def _asked(self, chunk: Chunk, recheck_empty_after: dt.timedelta) -> bool:
        """Whether the chunk had nothing when it was asked a short while ago."""
        asked = self.open_empty.get(chunk.name)
        return asked is not None and self.now - asked < recheck_empty_after.total_seconds()

    def _nothing(self, chunk: Chunk, recheck_empty_after: dt.timedelta) -> bool:
        """A closed chunk not on disk: done if the provider has nothing for it, for good or for now."""
        if chunk.name in self.empty:
            if chunk.end is None or chunk.end + chunk.settle < RECORDS_FROM or not chunk.settled(self.today):
                return True
            return chunk.settled(dt.date.fromtimestamp(self.empty[chunk.name]))  # marked too early: once more
        return not chunk.settled(self.today) and self._asked(chunk, recheck_empty_after)


def is_done(
    source: str, chunk: Chunk, *, refresh_open_after: dt.timedelta, recheck_empty_after: dt.timedelta | None = None
) -> bool:
    """The rule of this module's text for one chunk."""
    return Archive(source).is_done(chunk, refresh_open_after, recheck_empty_after or refresh_open_after)


def mark_open_empty(source: str, name: str) -> None:
    """Remember when an open chunk was asked and had nothing, so it is not asked at every run."""
    d = common.source_dir(source) / "_empty_open"
    d.mkdir(exist_ok=True)
    (d / name).touch()


def todo(
    source: str,
    chunks: Iterable[Chunk],
    *,
    force: bool = False,
    refresh_open_after: dt.timedelta = dt.timedelta(hours=20),
    recheck_empty_after: dt.timedelta | None = None,
    today: dt.date | None = None,
) -> list[Chunk]:
    """The chunks that have to be fetched now, in the order given.

    ``recheck_empty_after``: an open chunk that had nothing when last asked is asked again after
    this long (default: ``refresh_open_after``)."""
    chunks = list(chunks)
    seen: set[str] = set()
    dup = sorted({c.name for c in chunks if c.name in seen or seen.add(c.name)})[:5]
    if dup:
        raise ValueError(f"[{source}] chunk names are not unique: {dup}")
    if force:
        return chunks
    arch = Archive(source, today)
    recheck = recheck_empty_after or refresh_open_after
    return [c for c in chunks if not arch.is_done(c, refresh_open_after, recheck)]


def progress(
    source: str,
    chunks: Iterable[Chunk],
    *,
    refresh_open_after: dt.timedelta = NEVER,
    recheck_empty_after: dt.timedelta = dt.timedelta(days=30),
    today: dt.date | None = None,
) -> tuple[int, int, int]:
    """(chunks done, chunks planned, open chunks not done): what the dashboard and the scheduler show.
    An open chunk on disk counts as done; one that is not shows as still open, not as missing."""
    chunks = list(chunks)
    arch = Archive(source, today)
    done = still_open = 0
    for c in chunks:
        if arch.is_done(c, refresh_open_after, recheck_empty_after):
            done += 1
        elif c.open or not c.settled(arch.today):
            still_open += 1
    return done, len(chunks), still_open


def detail(source: str, chunks: Iterable[Chunk], today: dt.date | None = None) -> dict[str, Any]:
    """What is here and what is missing, for the operators' page: the counts of ``progress`` told apart,
    and the same by year.

    A part is ``here`` (its file is on disk; of an open part also the file under the older name that it
    will replace), ``empty`` (closed, the provider had nothing), ``open`` (not here, and the provider may
    still add to it) or missing, which is the rest; so is a closed part whose file was fetched before its
    end and lacks its last days (``Archive.fetched_whole``): it is asked for once more. ``years``: ``[year, parts, here, empty, open]``; a part
    of several years counts in each of them, one without dates in ``undated`` alone. ``last``: when a part
    came last; ``hours``: the closed parts that came in each of the last 24 hours, the newest first.
    ``open_here``: the open parts that are here, ``as_of``: when the oldest of their files was written; what
    the provider added since is not in it."""
    arch, by_year = Archive(source, today), {}
    n = {"total": 0, "here": 0, "empty": 0, "open": 0, "undated": 0}
    last, hours = 0.0, [0] * 24
    open_here: list[float] = []
    for c in chunks:
        t = arch.files.get(safe(c.name) + arch.suffix) if c.path is None else arch._own(c.path)
        if t is None and c.open and c.supersedes:
            t = arch.older(c)
        if t is not None and not c.open and not arch.fetched_whole(c, t):
            what = "missing"
        elif t is not None:
            what = "here"
            if c.open:
                open_here.append(t)
        elif c.open:
            what = "open"
        elif c.name in arch.empty:
            what, t = "empty", arch.empty[c.name]
        elif not c.settled(arch.today):  # as ``progress``: what is not there yet may still come
            what = "open"
        else:
            what = "missing"
        n["total"] += 1
        if what != "missing":
            n[what] += 1
        if t is not None:
            last = max(last, t)
            ago = int(max(0.0, arch.now - t) // 3600)
            if ago < 24 and not c.open and what != "missing":
                hours[ago] += 1
        if c.start is None:
            n["undated"] += 1
            continue
        for y in range(c.start.year, (c.end or c.start).year + 1):
            row = by_year.setdefault(y, [y, 0, 0, 0, 0])
            row[1] += 1
            if what != "missing":
                row[("here", "empty", "open").index(what) + 2] += 1
    n["missing"] = n["total"] - n["here"] - n["empty"] - n["open"]
    return {
        **n,
        "open_here": len(open_here),
        "as_of": min(open_here, default=None),
        "last": last or None,
        "hours": hours,
        "years": [by_year[y] for y in sorted(by_year)],
    }


def _remove_superseded(source: str, chunk: Chunk) -> None:
    """Remove the files ``chunk`` replaces. An entry is a chunk name, or a pattern with ``*`` / ``?``
    for names with a date that moved (``daily_p1_19810101_????????``)."""
    own = common.out_path(source, chunk.name)
    for old in chunk.supersedes:
        if any(ch in old for ch in "*?["):
            paths = sorted(own.parent.glob(common.out_path(source, "x").name.replace("x", old, 1)))
        else:
            paths = [common.out_path(source, old)]
        for p in paths:
            if p == own or not p.is_file():
                continue
            try:
                p.unlink()
                log.info("[%s] %s replaced by %s", source, p.name, chunk.name)
            except OSError as e:  # a reader holds it: it goes at the next run
                log.warning("[%s] %s not removed: %s", source, p.name, e)


def remove_replaced(source: str, name: str, *old: str) -> None:
    """After ``name`` was written: remove the files it replaces (names, or patterns with ``*`` / ``?``).
    For connectors with a loop of their own; ``run_chunks`` does it from ``Chunk.supersedes``."""
    _remove_superseded(source, Chunk(name, supersedes=tuple(old)))


def _fetched(left: list[Chunk], fetch_one: Callable[[Chunk], Any], workers: int):
    """(chunk, what ``fetch_one`` returned, the exception it raised) in the order of ``left``."""

    def call(c: Chunk):
        try:
            return fetch_one(c), None
        except Exception as e:
            return None, e

    if workers <= 1:
        for c in left:
            yield (c, *call(c))
        return
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [(c, pool.submit(call, c)) for c in left]
        try:
            for c, f in futures:
                yield (c, *f.result())
        finally:  # the run was stopped: what has not started is not started
            for _, f in futures:
                f.cancel()


def run_chunks(
    source: str,
    chunks: Iterable[Chunk],
    fetch_one: Callable[[Chunk], Any],
    opts=None,
    *,
    refresh_open_after: dt.timedelta = dt.timedelta(hours=20),
    recheck_empty_after: dt.timedelta | None = None,
    mark_empty: bool = True,
    after: Callable[[Chunk, pd.DataFrame | None], None] | None = None,
    workers: int = 1,
) -> list[str]:
    """Fetch and store what ``todo`` leaves. Returns the names written (in a dry run: the names it would write).

    ``fetch_one(chunk)`` returns a tidy frame (stored under ``chunk.name``), ``None`` or an empty
    frame (nothing there: a closed chunk is marked empty so it is not asked again), or ``SAVED``
    when it stored the chunk itself, or ``SKIPPED`` when it cannot be fetched now (nothing is stored
    or marked, and it is asked again next run). An exception fails that chunk only: it is logged as
    an error and the run goes on. ``StopRun`` ends the run quietly. ``after(chunk, frame)`` runs
    after each stored chunk (metadata).

    ``workers`` above 1 fetches that many chunks at a time, for providers that are slow and not
    strict. Storing, marking and ``after`` stay in the calling thread, in the order of the plan.

    If a chunk failed and nothing at all was written, the run ends with ``RuntimeError`` so the
    scheduler sees a failed run; it names the kinds of the errors and how many there were."""
    force = bool(getattr(opts, "force", False))
    today = getattr(opts, "today", None) or dt.date.today()
    left = todo(
        source,
        chunks,
        force=force,
        refresh_open_after=refresh_open_after,
        recheck_empty_after=recheck_empty_after,
        today=today,
    )
    if getattr(opts, "dry_run", False):
        return [c.name for c in left]
    written, errors = [], []
    for c, out, error in _fetched(left, fetch_one, workers):
        if isinstance(error, StopRun):
            log.info("[%s] stopping before %s: %s", source, c.name, error)
            break
        if error is not None:  # one chunk must not end the others; the error is counted
            errors.append(error)
            log.error("[%s] %s failed: %s: %s", source, c.name, type(error).__name__, error)
            continue
        if out is SKIPPED:
            log.info("[%s] %s: not now", source, c.name)
            continue
        if out is SAVED:
            frame = None
        elif out is None or (isinstance(out, pd.DataFrame) and out.empty):
            if not mark_empty:
                log.info("[%s] %s: nothing there", source, c.name)
            elif c.open or not c.settled(today):  # what is not there yet may still come
                mark_open_empty(source, c.name)
                log.info("[%s] %s: nothing yet", source, c.name)
            else:
                common.mark_empty(source, c.name)
                note_fetched(source, c, today)  # what an earlier fetch brought stays, and is all there is
            continue
        else:
            frame = out
            if common.save_frame(frame, source, c.name) is None:
                continue
        written.append(c.name)
        note_fetched(source, c, today)
        _remove_superseded(source, c)
        if after is not None:
            after(c, frame)
    if errors and not written:
        raise RuntimeError(f"[{source}] {len(errors)} chunk(s) failed and nothing was written: {counted(errors)}")
    if errors:
        log.warning("[%s] %d chunk(s) failed, %d written", source, len(errors), len(written))
    return written
