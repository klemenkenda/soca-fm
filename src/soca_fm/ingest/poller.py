"""Base of the pollers: feeds that show only the present, archived by asking again and again (plan 09 C).

A connector says how to get a feed and how to read it; the base does the rest::

    class Plants(Poller):
        source = "plants_live"
        feeds = {"dem": FeedSpec(every=timedelta(minutes=15), time="fetch"),
                 "nek": FeedSpec(every=timedelta(minutes=15))}
        def fetch(self, feed): ...                      -> bytes, or None for "nothing new"
        def parse(self, feed, payload, fetched_at): ... -> (tidy frame, metadata records)

    Plants().run()               # keep polling
    Plants().run(once=True)      # one poll of every feed, for a job the scheduler starts

What the base owns:

* the loop and the time of each feed; the times of the last polls are kept in
  ``raw/<source>/_polls/state.json``, so a restart does not ask again for what is not due;
* each poll is written whole or not at all, as ``_polls/<UTC day>/<feed>_<stamp>.parquet`` with
  the column ``fetched`` (when we asked);
* the raw answer is kept under ``files/`` where the feed says so;
* at the first poll of a new UTC day the polls of the finished days are merged into one table
  per feed and day, ``<feed>_<day>.parquet``. A value sent twice for the same instant is kept
  once: the latest by default (``keep="last"``: corrections win), the first where a feed says so;
* metadata is written only when it differs from what this feed wrote last time;
* ``SOCA_FM_NO_COMPACT`` (the backup machine) leaves the single polls unmerged;
* one feed that fails is logged as an error and does not stop the others.

A feed without a time of its own is declared ``time="fetch"``: its values carry the time of our
request, and its metadata says ``time_source: "fetch"``.
"""

from __future__ import annotations

import datetime as dt
import gzip
import hashlib
import json
import logging
import os
import re
import shutil
import threading
import time
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import ClassVar

import pandas as pd

from . import common
from .meta import SeriesMeta

log = logging.getLogger("soca_fm.ingest")
_DAY = re.compile(r"^\d{8}$")


@dataclass(frozen=True)
class FeedSpec:
    every: dt.timedelta
    keep: str = "last"  # a value seen twice for one instant: "last" or "first" poll wins
    time: str = "feed"  # where timestamps come from: "feed" or "fetch" (our clock)
    raw_every: int = 0  # keep the raw answer of every n-th poll (0: never, 1: always)
    parsed: bool = True  # False: only the raw answer is kept
    at: dt.timedelta | None = (
        None  # asked so long after every full ``every`` of the clock; None: ``every`` after the last
    )

    def __post_init__(self):
        if self.keep not in ("last", "first"):
            raise ValueError(f"keep must be 'last' or 'first', not {self.keep!r}")
        if self.time not in ("feed", "fetch"):
            raise ValueError(f"time must be 'feed' or 'fetch', not {self.time!r}")
        if self.at is not None and not dt.timedelta(0) <= self.at < self.every:
            raise ValueError(f"at must lie within every, not {self.at}")

    def due(self, last: float) -> float:
        """When the feed is asked next, after a poll at ``last`` (seconds since 1970)."""
        every = self.every.total_seconds()
        if self.at is None:
            return last + every
        at = self.at.total_seconds()
        return ((last - at) // every + 1) * every + at


def _read(path: Path) -> pd.DataFrame:
    return (
        pd.read_parquet(path) if path.suffix == ".parquet" else pd.read_csv(path, parse_dates=["timestamp", "fetched"])
    )


class Poller:
    source: str = ""
    feeds: ClassVar[dict[str, FeedSpec]] = {}
    stamp: str = "%H%M%S"  # of a staged poll's file name (the day is its folder)
    tick: float = 60.0  # longest sleep between two looks at the clock, seconds
    # when a feed is due, those due within this many seconds (at most a tenth of their period) are asked with
    # it, so that feeds whose last polls lie seconds apart stay one round. 0: each at its own second
    slack: float = 0.0
    log_feeds: bool = False  # one log line per feed and poll ("[source] feed: n values"), not one per round

    # ------------------------------------------------------------------ to be written by the connector
    def fetch(self, feed: str) -> bytes | None:
        raise NotImplementedError

    def parse(self, feed: str, payload: bytes, fetched_at: pd.Timestamp) -> tuple[pd.DataFrame, Iterable]:
        raise NotImplementedError

    def raw_name(self, feed: str, fetched_at: pd.Timestamp) -> str:
        """Where the raw answer goes under ``files/``."""
        return f"{fetched_at:%Y%m%d}/{feed}_{fetched_at:%Y%m%dT%H%M%S}.gz"

    def extra_provenance(self, feed: str) -> dict:
        """Fields added to the provenance record of a poll."""
        return {}

    # ------------------------------------------------------------------ places
    @property
    def root(self) -> Path:
        return common.source_dir(self.source) / "_polls"

    @property
    def state_path(self) -> Path:
        return self.root / "state.json"

    def now(self) -> pd.Timestamp:
        return pd.Timestamp.now(tz="UTC").floor("s")

    # ------------------------------------------------------------------ state
    def load_state(self) -> dict:
        """State of the last run; an absent or damaged file means "start as if new"."""
        try:
            s = json.loads(self.state_path.read_text(encoding="utf-8"))
            feeds = s.get("feeds") if isinstance(s, dict) else None
            if not isinstance(feeds, dict):
                raise ValueError("no feeds")
            return {"feeds": {k: v for k, v in feeds.items() if isinstance(v, dict)}}
        except FileNotFoundError:
            return {"feeds": {}}
        except (OSError, ValueError) as e:
            log.warning("[%s] poller state unreadable (%s): starting without it", self.source, e)
            return {"feeds": {}}

    def save_state(self, state: dict) -> None:
        try:
            self.root.mkdir(parents=True, exist_ok=True)
            tmp = self.state_path.with_name(f"state.json.{os.getpid()}.{threading.get_ident()}.part")
            tmp.write_text(json.dumps(state, sort_keys=True), encoding="utf-8")
            common._replace(tmp, self.state_path)
        except OSError as e:  # the state is a convenience: never stop polling for it
            log.warning("[%s] poller state not saved: %s", self.source, e)

    # ------------------------------------------------------------------ one poll of one feed
    def _stage(self, feed: str, df: pd.DataFrame, fetched: pd.Timestamp) -> Path:
        d = self.root / f"{fetched:%Y%m%d}"
        d.mkdir(parents=True, exist_ok=True)
        name = f"{feed}_{fetched.strftime(self.stamp)}"
        path = d / f"{name}.parquet"
        tmp = d / f"{name}.parquet.part"
        df.to_parquet(tmp, index=False)
        common._replace(tmp, path)
        common.record_retrieval(self.source, path, chunk=f"_polls/{name}", df=df, **self.extra_provenance(feed))
        return path

    def _meta(self, feed: str, spec: FeedSpec, metas: Iterable, fstate: dict) -> None:
        items, recs = [], []  # what the writer gets (it knows a SeriesMeta's extra names), and its records
        for m in metas or ():
            if isinstance(m, SeriesMeta):
                if m.time_source is None:
                    m.time_source = spec.time
                items.append(m)
                recs.append(m.record())
            else:
                items.append({**m, "time_source": m.get("time_source") or spec.time})
                recs.append(items[-1])
        if not recs:
            return
        digest = hashlib.sha256(
            json.dumps(
                sorted(recs, key=lambda r: r["series_id"]), sort_keys=True, default=str, ensure_ascii=False
            ).encode("utf-8")
        ).hexdigest()
        if digest == fstate.get("meta") and (common.source_dir(self.source) / "series.jsonl").exists():
            return
        common.write_series_meta(self.source, items)
        fstate["meta"] = digest

    def poll_feed(self, feed: str, state: dict) -> int:
        """Ask once, store what came. Returns the number of values (0: nothing new)."""
        spec = self.feeds[feed]
        fstate = state["feeds"].setdefault(feed, {})
        fetched = self.now()
        n = int(fstate.get("n", 0))
        fstate["last"], fstate["n"] = fetched.timestamp(), n + 1
        payload = self.fetch(feed)
        if payload is None:
            return 0
        if spec.raw_every and n % spec.raw_every == 0:
            body = payload if payload[:2] == b"\x1f\x8b" else gzip.compress(payload)
            common.save_raw(body, self.source, self.raw_name(feed, fetched))
        if not spec.parsed:
            return 0
        df, metas = self.parse(feed, payload, fetched)
        if df is None or df.empty:
            return 0
        missing = {"series_id", "timestamp", "value"} - set(df.columns)
        if missing:
            raise ValueError(f"{feed}: parsed frame lacks {sorted(missing)}")
        df = df.copy()
        df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True, errors="coerce")
        df = df.dropna(subset=["timestamp"])
        df["fetched"] = fetched
        if df.empty:
            return 0
        self._stage(feed, df, fetched)
        fstate["got"] = fetched.timestamp()  # values, not only an answer: atena goes by this (jobs/report.py)
        self._meta(feed, spec, metas, fstate)
        return len(df)

    def poll(self, feeds: Iterable[str], state: dict, *, due_only: bool) -> dict[str, int]:
        """One round over ``feeds``: {feed: values, -1 for a failure}; feeds not due are left out."""
        stats, feeds = {}, list(feeds)

        def wait(feed: str) -> float:  # seconds until the feed is due (0: now)
            last, now = state["feeds"].get(feed, {}).get("last"), time.time()
            if not due_only or last is None or now < last:
                return 0.0
            return max(0.0, self.feeds[feed].due(last) - now)

        def early(feed: str) -> float:  # how long before its time it may be asked; after a failure not at all
            failed = state["feeds"].get(feed, {}).get("failed")
            return 0.0 if failed else min(self.slack, self.feeds[feed].every.total_seconds() / 10)

        together = self.slack > 0 and any(wait(f) == 0 for f in feeds)  # with nothing due, nothing is asked early
        for feed in feeds:
            if wait(feed) > (early(feed) if together else 0.0):
                continue
            try:
                stats[feed] = self.poll_feed(feed, state)
                state["feeds"][feed].pop("failed", None)
                if self.log_feeds:
                    log.info("[%s] %s: %d values", self.source, feed, stats[feed])
            except Exception as e:  # one broken feed must not stop the others
                log.error("[%s] %s failed: %s: %s", self.source, feed, type(e).__name__, e)
                stats[feed] = -1
                if self.slack:
                    state["feeds"][feed]["failed"] = True
        if stats:
            self.save_state(state)
        return stats

    # ------------------------------------------------------------------ day merge
    def compact(self, before: dt.date | None = None) -> list[str]:
        """Merge the staged polls of every day before ``before`` (default: today, UTC) into day tables."""
        if os.environ.get("SOCA_FM_NO_COMPACT", "") not in ("", "0", "false", "no") or not self.root.exists():
            return []
        before = before or self.now().date()
        done = []
        for d in sorted(p for p in self.root.iterdir() if p.is_dir() and _DAY.match(p.name)):
            day = dt.datetime.strptime(d.name, "%Y%m%d").date()
            if day >= before:
                continue
            for feed in sorted({f.name.rsplit("_", 1)[0] for f in d.glob("*.parquet")}):
                name = f"{feed}_{day:%Y%m%d}"
                parts = [_read(f) for f in sorted(d.glob(f"{feed}_*.parquet"))]
                if common.out_path(self.source, name).exists():  # polls that arrived late (from the backup)
                    parts.append(_read(common.out_path(self.source, name)))
                df = pd.concat(parts, ignore_index=True)
                keep = self.feeds[feed].keep if feed in self.feeds else "last"
                if "fetched" in df.columns:  # rows of older files without it count as the earliest
                    df = df.sort_values("fetched", kind="stable", na_position="first")
                df = df.drop_duplicates(["series_id", "timestamp"], keep=keep)
                common.save_frame(df, self.source, name)
                done.append(name)
            shutil.rmtree(d)
            log.info("[%s] merged the polls of %s", self.source, day)
        return done

    # ------------------------------------------------------------------ the loop
    def run(self, feeds: Iterable[str] | None = None, *, once: bool = False) -> dict[str, int]:
        """Poll ``feeds`` (default: all). ``once``: every feed now, then return; else for ever,
        each feed when it is due."""
        feeds = list(feeds) if feeds else list(self.feeds)
        bad = sorted(set(feeds) - set(self.feeds))
        if bad:
            raise SystemExit(f"[{self.source}] unknown feeds: {bad}")
        state = self.load_state()
        while True:
            t0 = time.time()
            try:
                self.compact()
            except Exception as e:  # a merge that fails must not cost a poll
                log.error("[%s] merging the polls failed: %s: %s", self.source, type(e).__name__, e)
            stats = self.poll(feeds, state, due_only=not once)
            if stats and not self.log_feeds:
                log.info(
                    "[%s] poll: %s (%.0f s)",
                    self.source,
                    " ".join(f"{k}={v}" for k, v in stats.items()),
                    time.time() - t0,
                )
            if once:
                return stats
            time.sleep(self._pause(feeds, state))

    def _pause(self, feeds: list[str], state: dict) -> float:
        """Seconds until the next feed is due, between 1 s and ``tick``."""
        now, nxt = time.time(), None
        for f in feeds:
            last = state["feeds"].get(f, {}).get("last")
            due = self.feeds[f].due(last or 0)
            nxt = due if nxt is None else min(nxt, due)
        return min(self.tick, max(1.0, (nxt or now) - now))
