"""Chunks of a download: what is planned, what is left to do, and the loop that does it (plan 09).

A connector says which files a product consists of (``plan_years``, ``plan_months``, ``plan_days`` or
its own list of ``Chunk``), and ``run_chunks`` fetches those that are missing::

    def plan(product, opts):
        return plan_days(opts.start, opts.end, 31, name=lambda a, b, open: f"price_{a:%Y%m%d}" if open
                         else f"price_{a:%Y%m%d}_{b:%Y%m%d}", today=opts.today)

    def run(product, opts):
        return run_chunks(NAME, plan(product, opts), fetch_one, opts, refresh_open_after=timedelta(hours=6))

One rule for all connectors (``todo``):

    closed chunk on disk or marked empty   skip
    open chunk on disk                     fetch again when the file is older than ``refresh_open_after``
    open chunk marked empty                fetch again (the marker of an open chunk means nothing)
    ``force``                              fetch everything

A chunk is *open* while the provider may still add to it or change it. Its name must not contain
a date that moves: an open chunk is named by its start, and gets its final name when it closes.
The file it replaces (``Chunk.supersedes``) is removed only after the new one is written.
"""
from __future__ import annotations

import datetime as dt
import logging
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable

import pandas as pd

from . import common

log = logging.getLogger("soca_fm.ingest")

Namer = Callable[[dt.date, dt.date, bool], str]


@dataclass(frozen=True)
class Chunk:
    name: str                               # file name without extension, as given to save_frame
    start: dt.date | None = None
    end: dt.date | None = None              # inclusive
    open: bool = False                      # may still change at the provider
    item: Any = field(default=None, compare=False)        # what the connector needs to fetch it (kind, station, ...)
    supersedes: tuple[str, ...] = field(default=(), compare=False)   # chunk names (or patterns) it replaces once written


class StopRun(Exception):
    """Raised by a fetch function to end the run early without counting a failure (quota used up)."""


SAVED = object()    # returned by a fetch function that stored the chunk itself


def _open_from(n: int, end: dt.date, today: dt.date, open_last: int) -> int:
    """Index of the first open chunk: the last ``open_last`` ones, if the plan reaches the present."""
    reaches_now = end >= today - dt.timedelta(days=1)
    return n - open_last if reaches_now and open_last > 0 else n


def _build(windows: list[tuple[dt.date, dt.date]], end: dt.date, name: Namer, open_last: int,
           today: dt.date | None, item: Any) -> list[Chunk]:
    today = today or dt.date.today()
    first_open = _open_from(len(windows), end, today, open_last)
    return [Chunk(name(a, b, i >= first_open), a, b, i >= first_open, item) for i, (a, b) in enumerate(windows)]


def plan_years(start: dt.date, end: dt.date, *, name: Namer, open_last: int = 1, today: dt.date | None = None,
               item: Any = None) -> list[Chunk]:
    """One chunk per calendar year between ``start`` and ``end`` (inclusive, cut at both)."""
    w = [(max(start, dt.date(y, 1, 1)), min(end, dt.date(y, 12, 31))) for y in range(start.year, end.year + 1)]
    return _build(w, end, name, open_last, today, item)


def plan_months(start: dt.date, end: dt.date, *, name: Namer, open_last: int = 1, today: dt.date | None = None,
                item: Any = None) -> list[Chunk]:
    """One chunk per calendar month between ``start`` and ``end`` (inclusive, cut at both)."""
    w, cur = [], dt.date(start.year, start.month, 1)
    while cur <= end:
        nxt = dt.date(cur.year + cur.month // 12, cur.month % 12 + 1, 1)
        w.append((max(start, cur), min(end, nxt - dt.timedelta(days=1))))
        cur = nxt
    return _build(w, end, name, open_last, today, item)


def plan_days(start: dt.date, end: dt.date, days: int, *, name: Namer, open_last: int = 1,
              today: dt.date | None = None, item: Any = None) -> list[Chunk]:
    """Chunks of ``days`` days counted from ``start``; the last one is cut at ``end``."""
    w, cur = [], start
    while cur <= end:
        nxt = min(cur + dt.timedelta(days=days - 1), end)
        w.append((cur, nxt))
        cur = nxt + dt.timedelta(days=1)
    return _build(w, end, name, open_last, today, item)


def _age(source: str, name: str) -> dt.timedelta | None:
    p = common.out_path(source, name)
    try:
        return dt.timedelta(seconds=max(0.0, time.time() - p.stat().st_mtime))
    except OSError:
        return None


def is_done(source: str, chunk: Chunk, *, refresh_open_after: dt.timedelta) -> bool:
    """The rule of this module's text for one chunk."""
    if not chunk.open:
        return common.already_done(source, chunk.name)
    age = _age(source, chunk.name)
    return age is not None and age < refresh_open_after


def todo(source: str, chunks: Iterable[Chunk], *, force: bool = False,
         refresh_open_after: dt.timedelta = dt.timedelta(hours=20)) -> list[Chunk]:
    """The chunks that have to be fetched now, in the order given."""
    chunks = list(chunks)
    names = [c.name for c in chunks]
    if len(set(names)) != len(names):
        dup = sorted({n for n in names if names.count(n) > 1})[:5]
        raise ValueError(f"[{source}] chunk names are not unique: {dup}")
    if force:
        return chunks
    return [c for c in chunks if not is_done(source, c, refresh_open_after=refresh_open_after)]


def progress(source: str, chunks: Iterable[Chunk]) -> tuple[int, int]:
    """(chunks on disk or marked empty, chunks planned): what the dashboard and the scheduler show."""
    chunks = list(chunks)
    return sum(common.already_done(source, c.name) for c in chunks), len(chunks)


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
            except OSError as e:      # a reader holds it: it goes at the next run
                log.warning("[%s] %s not removed: %s", source, p.name, e)


def run_chunks(source: str, chunks: Iterable[Chunk], fetch_one: Callable[[Chunk], Any], opts=None, *,
               refresh_open_after: dt.timedelta = dt.timedelta(hours=20), mark_empty: bool = True,
               after: Callable[[Chunk, pd.DataFrame | None], None] | None = None) -> list[str]:
    """Fetch and store what ``todo`` leaves. Returns the names written (in a dry run: the names it would write).

    ``fetch_one(chunk)`` returns a tidy frame (stored under ``chunk.name``), ``None`` or an empty
    frame (nothing there: a closed chunk is marked empty so it is not asked again), or ``SAVED``
    when it stored the chunk itself. An exception fails that chunk only: it is logged as an error
    and the run goes on. ``StopRun`` ends the run quietly. ``after(chunk, frame)`` runs after each
    stored chunk (metadata).

    If a chunk failed and nothing at all was written, the run ends with ``RuntimeError`` so the
    scheduler sees a failed run."""
    force = bool(getattr(opts, "force", False))
    left = todo(source, chunks, force=force, refresh_open_after=refresh_open_after)
    if getattr(opts, "dry_run", False):
        return [c.name for c in left]
    written, failed = [], 0
    for c in left:
        try:
            out = fetch_one(c)
        except StopRun as e:
            log.info("[%s] stopping before %s: %s", source, c.name, e)
            break
        except Exception as e:          # one chunk must not end the others; the error is counted
            failed += 1
            log.error("[%s] %s failed: %s: %s", source, c.name, type(e).__name__, e)
            continue
        if out is SAVED:
            frame = None
        elif out is None or (isinstance(out, pd.DataFrame) and out.empty):
            if mark_empty and not c.open:
                common.mark_empty(source, c.name)
            else:
                log.info("[%s] %s: nothing yet", source, c.name)
            continue
        else:
            frame = out
            if common.save_frame(frame, source, c.name) is None:
                continue
        written.append(c.name)
        _remove_superseded(source, c)
        if after is not None:
            after(c, frame)
    if failed and not written:
        raise RuntimeError(f"[{source}] {failed} chunk(s) failed and nothing was written")
    if failed:
        log.warning("[%s] %d chunk(s) failed, %d written", source, failed, len(written))
    return written
