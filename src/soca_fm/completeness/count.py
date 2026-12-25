"""Counts what came and what was due into ``completeness`` (D-204). Raw values are only read.

    python -m soca_fm.completeness hour      today and yesterday, by what the last night learned
    python -m soca_fm.completeness night     the last 62 days, what is usual and how late each feed is, then history
    python -m soca_fm.completeness history   only the months of history, the longest not counted first

From raw values, not from ``obs_1d``: the means of old values may be missing. A source at a time, in a transaction of
its own, so that nothing is held for long. The history of a source is counted in parts that stay, so that a night that
ends early has not worked for nothing, and the source tried longest ago comes first, so that none stands in the way.

It gives way as ``store.stale`` does: not beside the backup and the like, and no longer once the API gets slow.
"""

from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import logging
import threading
import time
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from statistics import median
from typing import Any

import psycopg

from soca_fm import admins_only
from soca_fm.store import db, stale
from soca_fm.store.flags import INVALID, SUSPECT

from . import (
    COMPLETE,
    GONE,
    LEARN,
    ZONE,
    Feed,
    Unit,
    by_day,
    by_month,
    feed_of,
    hours,
    month_number,
    month_start,
    pace,
    reasons,
    rule_of,
    upper,
    usual_day,
)

log = logging.getLogger("soca_fm.completeness")
Conn = psycopg.Connection[Any]
DAYS = 62  # counted again each night: values come late
KEEP = 400  # days that stay by day; older ones are told by month
MINUTES = 40  # of history in one night
SLICE = 10  # of them for one source, then the next has its turn
PART = 4_000_000  # values in a part of a source
MANY = 500  # and series at most
LIMIT = {"hour": "60s", "night": "10min", "history": "10min"}  # for one query, also when this program is gone
OTHERS = (*stale.OTHERS, "stale_means")
AGAIN = dt.timedelta(days=30)  # the months of a source are counted again at most so often
SOON = dt.timedelta(hours=20)  # and while its history is being downloaded: each night
TAUGHT = 7  # days seen from their beginning that teach a delay
SPARE = 3600  # seconds on top of a learned delay
YEAR = 365

_SERIES = """
SELECT s.series_id, s.key, so.source_id, so.name, s.access_class, extract(epoch FROM s.period)::float8, s.entity_id, coalesce(s.n_obs, 0),
       (s.first_ts AT TIME ZONE %(zone)s)::date, (s.last_ts AT TIME ZONE %(zone)s)::date, e.valid_to,
       CASE WHEN l.ts <= now() THEN extract(epoch FROM l.updated_at - l.ts)::float8 END,
       k.usual, k.step, k.best, k.best_day, k.last_day, coalesce(k.season, false), (l.ts AT TIME ZONE %(zone)s)::date
  FROM series s JOIN source so USING (source_id) LEFT JOIN series_latest l USING (series_id)
  LEFT JOIN entity e USING (entity_id) LEFT JOIN completeness_series k USING (series_id)
 WHERE s.backend = 'db' AND s.first_ts IS NOT NULL AND (%(source)s::text IS NULL OR so.name = %(source)s)
"""
_COUNTS = """
SELECT series_id, (ts AT TIME ZONE %(zone)s)::date - DATE '0001-01-01' + 1 AS day, count(value),
       count(*) FILTER (WHERE flag = %(suspect)s), count(*) FILTER (WHERE flag = %(invalid)s)
  FROM obs WHERE series_id = ANY(%(ids)s) AND ts >= %(from)s AND ts < %(to)s GROUP BY 1, 2
"""
_HOURS = """
SELECT (ts AT TIME ZONE %(zone)s)::date - DATE '0001-01-01' + 1 AS day, count(DISTINCT date_trunc('hour', ts))
  FROM obs WHERE series_id = ANY(%(ids)s) AND ts >= %(from)s AND ts < %(to)s AND value IS NOT NULL GROUP BY 1
"""
_MONTHS = """
SELECT series_id, (extract(year FROM t) * 12 + extract(month FROM t) - 1)::int AS month, sum(n)::bigint, sum(d)::bigint, sum(h)::bigint
  FROM (SELECT series_id, date_trunc('month', ts AT TIME ZONE %(zone)s) AS t, count(value) AS n,
               count(*) FILTER (WHERE flag = %(suspect)s) AS d, count(*) FILTER (WHERE flag = %(invalid)s) AS h
          FROM obs WHERE series_id = ANY(%(ids)s) AND ts < %(to)s GROUP BY 1, 2) x GROUP BY 1, 2
"""
_PUT = """
INSERT INTO completeness (source_id, feed, access_class, unit, start, series, usual, came, due, missing, short, silent, places,
                          untold, once, doubtful, hidden, seen_at, done_at)
VALUES (%(source_id)s, %(feed)s, %(access)s, %(unit)s, %(start)s, %(series)s, %(usual)s, %(came)s, %(due)s, %(missing)s, %(short)s,
        %(silent)s, %(places)s, %(untold)s, %(once)s, %(doubtful)s, %(hidden)s, %(now)s, %(done)s)
ON CONFLICT (source_id, feed, access_class, unit, start) DO UPDATE SET
  series = excluded.series, usual = excluded.usual, came = excluded.came, due = excluded.due, missing = excluded.missing,
  short = excluded.short, silent = excluded.silent, places = excluded.places, untold = excluded.untold, once = excluded.once,
  doubtful = excluded.doubtful, hidden = excluded.hidden, done_at = coalesce(completeness.done_at, excluded.done_at)
"""


@dataclass
class Series:
    id: int
    key: str
    source_id: int
    source: str
    access: str
    period_s: float | None
    entity: int | None
    n_obs: int
    first: dt.date
    last: dt.date
    end: dt.date | None
    lag_s: float | None
    usual: int | None
    step: int | None
    best: int | None
    best_day: dt.date | None
    last_day: dt.date | None
    season: bool
    newest: dt.date | None

    def __post_init__(self) -> None:
        self.last = max(self.last, self.newest or self.last)  # last_ts is written once a night
        self.feed = feed_of(self.source, self.key)


@dataclass
class Row:
    """One line of ``completeness`` while it is summed."""

    n: Counter[str]
    empty: dict[int, bool]  # place: nothing came


Rows = dict[tuple[str, str, dt.date], Row]


def _row() -> Row:
    return Row(Counter(), {})


def series_of(conn: Conn, source: str | None = None) -> dict[str, list[Series]]:
    out: dict[str, list[Series]] = defaultdict(list)
    for r in conn.execute(_SERIES, {"zone": str(ZONE), "source": source}).fetchall():
        s = Series(*r)
        out[s.source].append(s)
    return dict(out)


def _midnight(day: int) -> dt.datetime:
    return dt.datetime.combine(dt.date.fromordinal(day), dt.time(), ZONE)


def _add(row: Row, s: Series, unit: Unit, doubtful: int, hidden: int) -> None:
    row.n.update(doubtful=doubtful, hidden=hidden)
    if unit.state == "off":
        return
    if unit.state == "new":
        row.n["untold"] += 1
        return
    row.n.update(series=1, usual=unit.usual, came=unit.came, due=unit.due, missing=unit.missing)
    row.n.update(short=unit.state in ("short", "none"), silent=unit.state == "none")
    if unit.due and s.entity is not None:
        row.empty[s.entity] = row.empty.get(s.entity, True) and unit.state == "none"


NAMES = ("series", "usual", "came", "due", "missing", "short", "silent", "untold", "once", "doubtful", "hidden")


def _write(conn: Conn, source_id: int, unit: str, rows: Rows, now: dt.datetime, lo: dt.date, hi: dt.date) -> None:
    """Replace the lines of a source from ``lo`` to ``hi``. One that is not made any more goes: a feed that is gone,
    or a class of access that its series no longer have."""
    out = []
    for (feed, access, start), row in rows.items():
        n = row.n
        if not (n["series"] or n["untold"] or (unit == "day" and n["once"])):  # a feed that is gone is told by day
            continue
        done = now if n["usual"] and n["came"] >= 0.9 * n["usual"] else None
        out.append(
            {k: n[k] for k in NAMES}
            | {
                "source_id": source_id,
                "feed": feed,
                "access": access,
                "unit": unit,
                "start": start,
                "now": now,
                "done": done,
            }
            | {"places": sum(row.empty.values())}
        )
    conn.execute(
        """DELETE FROM completeness c WHERE source_id = %s AND unit = %s AND start BETWEEN %s AND %s
              AND NOT EXISTS (SELECT FROM unnest(%s::text[], %s::text[], %s::date[]) AS k (feed, access, start)
                               WHERE (k.feed, k.access, k.start) = (c.feed, c.access_class, c.start))""",
        [source_id, unit, lo, hi, *([o[k] for o in out] for k in ("feed", "access", "start"))],
    )
    if out:
        conn.cursor().executemany(_PUT, out)


def _gaps(
    conn: Conn, ids: list[int], unit: str, lo: dt.date, hi: dt.date | None, gaps: Iterable[tuple[int, dt.date, Unit]]
) -> None:
    conn.execute(
        "DELETE FROM completeness_gap WHERE series_id = ANY(%s) AND unit = %s AND start >= %s AND (%s::date IS NULL OR start <= %s)",
        [ids, unit, lo, hi, hi],
    )
    with conn.cursor().copy("COPY completeness_gap (series_id, unit, start, due, came) FROM STDIN") as copy:
        for sid, start, u in gaps:
            copy.write_row((sid, unit, start, u.due, u.came))


# ------------------------------------------------------------------ how late a feed is
def cadence() -> dict[str, float]:
    """{source: seconds between two runs of our quickest job for it}: its values cannot be here sooner."""
    from soca_fm.jobs.services import SERVICES

    out: dict[str, float] = {}
    for s in SERVICES:
        head, _, rest = s.args.partition("soca_fm.ingest ")
        if rest and not head:
            name = rest.split()[0]
            out[name] = min(out.get(name, float("inf")), s.every * 60)
    return out


def _delay(
    conn: Conn, source_id: int, feed: str, rule: Feed, own: list[Series], every_s: float, now: dt.datetime
) -> tuple[float, str]:
    """Seconds after the end of a day until its values are usually here. Learned from the days this job saw from their
    beginning; until there are enough of them, a guess that is rather too long: such a day waits, it is not missing."""
    if rule.delay_h is not None:
        return rule.delay_h * 3600, "published"
    since = now.date() - dt.timedelta(days=60)
    seen = [
        max(0.0, float(r[0]))
        for r in conn.execute(
            """SELECT extract(epoch FROM max(done_at) - ((start + 1)::timestamp AT TIME ZONE %s)) FROM completeness
                WHERE source_id = %s AND feed = %s AND unit = 'day' AND start > %s
                  AND seen_at < ((start + 1)::timestamp AT TIME ZONE %s)
                GROUP BY start HAVING bool_and(done_at IS NOT NULL) ORDER BY start DESC LIMIT %s""",
            [str(ZONE), source_id, feed, since, str(ZONE), LEARN],
        ).fetchall()
    ]
    if len(seen) >= TAUGHT:
        return upper(seen) + SPARE, "learned"
    fresh = [s for s in own if (now.date() - s.last).days <= GONE]  # one that ended long ago does not say how late
    lags = [max(0.0, s.lag_s) for s in fresh or own if s.lag_s is not None]
    return (median(lags) if lags else 0.0) + every_s + SPARE, "guess"


def delays(conn: Conn, source: str, own: list[Series], every_s: float, now: dt.datetime) -> dict[str, float]:
    out = {}
    for feed in {s.feed for s in own}:
        some = [s for s in own if s.feed == feed]
        delay, how = _delay(conn, some[0].source_id, feed, rule_of(source, feed), some, every_s, now)
        out[feed] = delay
        conn.execute(
            """INSERT INTO completeness_feed (source_id, feed, delay_s, delay_from) VALUES (%s, %s, %s, %s)
               ON CONFLICT (source_id, feed) DO UPDATE SET delay_s = excluded.delay_s, delay_from = excluded.delay_from""",
            [some[0].source_id, feed, min(2_000_000_000, round(delay)), how],
        )
    # a feed the source was divided into since has no say any more in how long its gaps wait for a reason
    conn.execute("DELETE FROM completeness_feed WHERE source_id = %s AND feed <> ALL(%s)", [own[0].source_id, list(out)])
    return out


# ------------------------------------------------------------------ days
def _live(s: Series, day: int) -> bool:
    """Counted by day: it had a value within a year. One that is silent for longer is history."""
    return s.last.toordinal() >= day - YEAR and rule_of(s.source, s.feed).by_values


def count_days(
    conn: Conn, source: str, own: list[Series], days: list[int], now: dt.datetime, *, learn: bool, every_s: float = 0
) -> int:
    """Count one source on ``days`` (ordinals, one after another). ``learn``: with the days before them, and what is
    usual is worked out anew; else by what the last night left. Returns how many series were counted."""
    source_id = own[0].source_id
    if learn:
        late = delays(conn, source, own, every_s, now)
    else:
        rows = conn.execute("SELECT feed, delay_s FROM completeness_feed WHERE source_id = %s", [source_id]).fetchall()
        late = {feed: float(s) for feed, s in rows}
    live = [s for s in own if _live(s, days[0])]
    ids = [s.id for s in live]
    span = {"zone": str(ZONE), "suspect": SUSPECT, "invalid": INVALID, "to": _midnight(days[-1] + 1)}
    since = days[0] - (LEARN if learn else 0)
    counts: dict[int, dict[int, int]] = defaultdict(dict)
    marks: dict[tuple[int, int], tuple[int, int]] = {}
    for sid, day, n, doubtful, hidden in conn.execute(
        _COUNTS, {**span, "ids": ids, "from": _midnight(since)}
    ).fetchall():
        counts[sid][day] = n
        if doubtful or hidden:
            marks[sid, day] = (doubtful, hidden)

    rows_: Rows = defaultdict(_row)
    gaps: list[tuple[int, dt.date, Unit]] = []
    learned = []
    today = now.astimezone(ZONE).date().toordinal()
    quiet = _seasonal(
        conn,
        [s for s in live if learn and s.last.toordinal() < today - 7 and s.first.toordinal() < today - 2 * YEAR],
        now,
    )
    for s in live:
        mine = counts.get(s.id, {})
        if s.feed not in late:  # a feed of today: the night will say how late it is
            continue
        season = s.id in quiet if learn else s.season
        told = by_day(
            mine, days, first=s.first.toordinal(), end=s.end.toordinal() if s.end else None, period_s=s.period_s, now=now,
            delay_s=late[s.feed], usual=None if learn else s.usual, last=(s.last_day or s.last).toordinal(), season=season,
            step=None if learn else s.step or 1, asked=s.last.toordinal() if rule_of(source, s.feed).how == "once" else None,
        )  # fmt: skip
        best = s.best or 0
        if learn:
            step = pace([d for d, n in mine.items() if n], (s.period_s or 0) / 86400) if mine else s.step or 1
            usual = usual_day(mine, today, s.period_s) if any(mine.values()) else s.usual
            level = 1 if step > 1 else usual or 0
            old = s.best_day is not None and s.best_day.toordinal() < today - YEAR
            best, best_day = (level, today) if level >= best or old else (best, (s.best_day or now.date()).toordinal())
            seen = max((d for d, n in mine.items() if n and d <= today), default=None)
            last = max(
                x for x in (seen, s.last_day.toordinal() if s.last_day else None, min(s.last.toordinal(), today)) if x
            )
            learned.append(
                (s.id, s.access, usual, step, best, dt.date.fromordinal(best_day), dt.date.fromordinal(last), season)
            )
        ended = s.end.toordinal() if s.end else None
        for day, u in zip(days, told, strict=True):
            row = rows_[s.feed, s.access, dt.date.fromordinal(day)]
            _add(row, s, u, *marks.get((s.id, day), (0, 0)))
            if s.first.toordinal() < day and (ended is None or day < ended):
                row.n["once"] += max(best, u.usual)
            if u.missing > COMPLETE * u.due:
                gaps.append((s.id, dt.date.fromordinal(day), u))

    for feed, access in {(s.feed, s.access) for s in own if rule_of(source, s.feed).how == "hours"}:
        some = [s for s in own if (s.feed, s.access) == (feed, access)]
        _hours(conn, some, days, late.get(feed, 0), now, rows_)
    lo, hi = dt.date.fromordinal(days[0]), dt.date.fromordinal(days[-1])
    _write(conn, source_id, "day", rows_, now, lo, hi)
    _gaps(conn, [s.id for s in own], "day", lo, hi, gaps)
    if learned:
        conn.cursor().executemany(
            """INSERT INTO completeness_series (series_id, access_class, usual, step, best, best_day, last_day, season)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
               ON CONFLICT (series_id) DO UPDATE SET usual = excluded.usual, step = excluded.step, best = excluded.best, best_day = excluded.best_day,
                 last_day = excluded.last_day, season = excluded.season""",
            learned,
        )
    return len(live)


def _hours(conn: Conn, own: list[Series], days: list[int], late: float, now: dt.datetime, rows: dict[Any, Row]) -> None:
    """A feed whose series come and go: the hours of a day in which anything of it came."""
    first = min(s.first for s in own).toordinal()
    fresh = [s.id for s in own if s.last.toordinal() >= days[0]]
    got = dict(
        conn.execute(
            _HOURS, {"zone": str(ZONE), "ids": fresh, "from": _midnight(days[0]), "to": _midnight(days[-1] + 1)}
        ).fetchall()
    )
    for day in days:
        if day <= first:
            continue
        came = min(24, got.get(day, 0))
        over = _midnight(day + 1) + dt.timedelta(seconds=late) <= now
        state = "ok" if came >= 24 else "wait" if not over else "short" if came else "none"
        row = rows[own[0].feed, own[0].access, dt.date.fromordinal(day)]
        row.n.update(
            series=1,
            usual=24,
            came=came,
            due=24 if state != "wait" else 0,
            missing=24 - came if state in ("short", "none") else 0,
        )
        row.n.update(short=state in ("short", "none"), silent=state == "none", once=24)


def _seasonal(conn: Conn, silent: list[Series], now: dt.datetime) -> set[int]:
    """Of the series silent for more than a week those that were silent at this time of the last two years as well."""
    if not silent:
        return set()
    out = {s.id for s in silent}
    for years in (1, 2):
        at = now - dt.timedelta(days=YEAR * years)
        rows = conn.execute(
            "SELECT DISTINCT series_id FROM obs WHERE series_id = ANY(%s) AND ts BETWEEN %s AND %s",
            [sorted(out), at - dt.timedelta(days=7), at + dt.timedelta(days=7)],
        ).fetchall()
        out -= {r[0] for r in rows}
    held = conn.execute(  # and that measured at other times of that year: else it is a hole, not a season
        "SELECT DISTINCT series_id FROM obs WHERE series_id = ANY(%s) AND ts BETWEEN %s AND %s",
        [sorted(out), now - dt.timedelta(days=2 * YEAR), now - dt.timedelta(days=YEAR)],
    ).fetchall()
    return {r[0] for r in held}


# ------------------------------------------------------------------ months of history
Place = tuple[int, int]  # entity and series: the order in which a source is counted


def _key(s: Series) -> Place:
    return (s.entity or 0, s.id)


def part_of(own: list[Series], after: Place | None, this: dt.date) -> list[Series]:
    """The next series to count, the ones of a place together: about ``PART`` values, at least one place."""
    left = sorted(
        (s for s in own if s.first < this and rule_of(s.source, s.feed).by_values and (not after or _key(s) > after)),
        key=_key,
    )
    out: list[Series] = []
    values = 0
    for i, s in enumerate(left):
        full = values + s.n_obs > PART or len(out) >= MANY
        # a place is not split, but one with very many series (a country) is no station and may be
        if (
            out
            and full
            and (s.entity is None or s.entity != left[i - 1].entity or len(out) >= 2 * MANY or values > 2 * PART)
        ):
            break
        out.append(s)
        values += s.n_obs
    return out


def forget_reclassed(conn: Conn) -> None:
    """Where a series has another class of access than when it was counted, the counts of its source go, all of them:
    they are sums, and nothing can be taken out of them. The next runs count the last 62 days and the months again."""
    with conn.transaction():
        moved = conn.execute(
            """UPDATE completeness_series k SET access_class = s.access_class FROM series s
                WHERE s.series_id = k.series_id AND k.access_class <> s.access_class RETURNING s.source_id"""
        ).fetchall()
        if ids := sorted({r[0] for r in moved}):
            log.warning("access changed for %d series: the counts of their %d sources start anew", len(moved), len(ids))
            for table in ("completeness", "completeness_part", "completeness_history", "completeness_hour"):
                conn.execute(f"DELETE FROM {table} WHERE source_id = ANY(%s)", [ids])


def count_part(conn: Conn, some: list[Series], this: dt.date) -> None:
    """The months of these series, added to the sums of their source."""
    rows: Rows = defaultdict(_row)
    gaps: list[tuple[int, dt.date, Unit]] = []
    args = {
        "zone": str(ZONE),
        "suspect": SUSPECT,
        "invalid": INVALID,
        "ids": [s.id for s in some],
        "to": _midnight(this.toordinal()),
    }
    counts: dict[int, dict[int, int]] = defaultdict(dict)
    marks: dict[tuple[int, int], tuple[int, int]] = {}
    for sid, m, n, doubtful, hidden in conn.execute(_MONTHS, args).fetchall():
        counts[sid][m] = int(n)
        if doubtful or hidden:
            marks[sid, m] = (int(doubtful), int(hidden))
    for s in some:
        last = min(s.last, this - dt.timedelta(days=1), (s.end or dt.date.max) - dt.timedelta(days=1))
        if not (mine := counts.get(s.id)) or last < s.first:
            continue
        top = 0
        for m, u in by_month(
            mine, first=s.first, last=last, period_s=s.period_s, once=rule_of(s.source, s.feed).how == "once"
        ):
            row, start = rows[s.feed, s.access, month_start(m)], month_start(m)
            _add(row, s, u, *marks.get((s.id, m), (0, 0)))
            top = max(top, u.usual)
            row.n["once"] += top
            if u.missing > COMPLETE * u.due:
                gaps.append((s.id, start, u))
        for m in range(month_number(last) + 1, month_number(this)):
            rows[s.feed, s.access, month_start(m)].n["once"] += top
    conn.cursor().executemany(
        """INSERT INTO completeness_part AS p (source_id, feed, access_class, start, sums) VALUES (%s, %s, %s, %s, %s)
           ON CONFLICT (source_id, feed, access_class, start) DO UPDATE SET
             sums = (SELECT array_agg(a + b ORDER BY i) FROM unnest(p.sums, excluded.sums) WITH ORDINALITY AS x (a, b, i))""",
        [
            (some[0].source_id, feed, access, start, [*(row.n[k] for k in NAMES), sum(row.empty.values())])
            for (feed, access, start), row in rows.items()
        ],
    )
    _gaps(conn, [s.id for s in some], "month", dt.date.min, None, gaps)
    conn.cursor().executemany(  # what they were counted as
        "INSERT INTO completeness_series (series_id, access_class) VALUES (%s, %s) ON CONFLICT DO NOTHING",
        [(s.id, s.access) for s in some],
    )
    conn.execute(
        "UPDATE completeness_history SET at_entity = %s, at_series = %s WHERE source_id = %s",
        [*_key(some[-1]), some[0].source_id],
    )


def finish(conn: Conn, source_id: int, this: dt.date, now: dt.datetime) -> None:
    """All parts are done: their sums take the place of the months counted before."""
    rows: Rows = {}
    for feed, access, start, sums in conn.execute(
        "SELECT feed, access_class, start, sums FROM completeness_part WHERE source_id = %s", [source_id]
    ).fetchall():
        places = dict.fromkeys(range(sums[-1]), True)
        rows[feed, access, start] = Row(Counter(dict(zip(NAMES, sums[:-1], strict=True))), places)
    _write(conn, source_id, "month", rows, now, dt.date.min, this)
    conn.execute("DELETE FROM completeness_part WHERE source_id = %s", [source_id])
    conn.execute(
        "UPDATE completeness_history SET at_entity = NULL, at_series = NULL, counted_at = %s WHERE source_id = %s",
        [now, source_id],
    )


# ------------------------------------------------------------------ the runs
def others_running(names: tuple[str, ...] = OTHERS) -> str | None:
    return stale.others_running(names)


@dataclass
class Guard:
    """Whether to go on: until the time is up, another job is at work, or the API got slow."""

    until: float = float("inf")
    busy: Callable[[], str | None] = lambda: None
    pulled: threading.Event = field(default_factory=threading.Event)
    why: str = "all done"
    given_up: list[str] = field(default_factory=list)  # what the brake itself cancelled: no failure

    def stop(self) -> bool:
        if self.pulled.is_set():
            self.why = "the API got slow"
        elif time.monotonic() >= self.until:
            self.why = "time is up"
        elif other := self.busy():
            self.why = f"{other} is running"
        else:
            return False
        return True


@contextlib.contextmanager
def _source(conn: Conn, name: str, failed: list[str], limit: str, guard: Guard) -> Iterator[None]:
    """One source, or a part of it, in a transaction of its own; a fault in one does not stop the others. Operators
    read the log of the job, so a source for admins only (D-202) has no name in it."""
    name = admins_only.said(name)
    t0 = time.monotonic()
    try:
        with conn.transaction():
            conn.execute(
                """SELECT set_config('statement_timeout', %s, true), set_config('lock_timeout', '10s', true),
                          set_config('max_parallel_workers_per_gather', '0', true)""",
                [limit],
            )
            yield
    except psycopg.Error as e:
        if conn.closed:
            raise
        log.error("%s: %s", name, type(e).__name__ if admins_only.named(str(e)) else str(e).split("\n")[0])
        failed.append(name)
        if guard.pulled.is_set() and isinstance(e, psycopg.errors.QueryCanceled):
            guard.given_up.append(name)
    else:
        log.info("%s: %.1f s", name, time.monotonic() - t0)


def run(
    conn: Conn, what: str, now: dt.datetime | None = None, *, source: str | None = None, minutes: float = MINUTES,
    days: int = DAYS, guard: Guard | None = None, again: bool = False,
) -> dict[str, Any]:  # fmt: skip
    """``hour``, ``night`` or ``history``. ``conn`` in autocommit. ``again``: the months of ``source`` from the beginning."""
    if again and not source:
        raise ValueError("again is for one source")
    now, guard = now or dt.datetime.now(dt.UTC), guard or Guard()
    failed: list[str] = []
    forget_reclassed(conn)
    every, of = cadence(), series_of(conn, source)
    today = now.astimezone(ZONE).date().toordinal()
    span = [today - 1, today] if what == "hour" else list(range(today - days + 1, today + 1))
    counted = done = explained = 0
    if what != "history":
        for name, own in sorted(of.items()):
            if all(rule_of(name, s.feed).how == "irregular" for s in own) or not any(
                s.last.toordinal() >= today - YEAR for s in own
            ):
                continue
            if guard.stop():
                break
            with _source(conn, name, failed, LIMIT[what], guard):
                counted += count_days(conn, name, own, span, now, learn=what == "night", every_s=every.get(name, 0))
            if what == "hour" and not guard.stop():
                with _source(conn, f"{name}, hours", failed, LIMIT[what], guard):
                    hours.count_hours(conn, name, own, now)
    if what == "night":
        for table in ("completeness", "completeness_gap"):
            conn.execute(f"DELETE FROM {table} WHERE unit = 'day' AND start < %s", [dt.date.fromordinal(today - KEEP)])
        for table in ("completeness_check", "completeness_runs"):
            conn.execute(f"DELETE FROM {table} WHERE start < %s", [dt.date.fromordinal(today - KEEP)])
        if not guard.stop():
            explained = reasons.explain(
                conn,
                now,
                guard.stop,
                lambda name: _source(conn, f"{name}, reasons", failed, LIMIT["night"], guard),
                source,
            )
    if what != "hour" and not guard.stop():
        done = _history(conn, of, now, minutes, failed, guard, again)
    failed = [f for f in failed if f not in guard.given_up]
    return {
        "what": what,
        "series": counted,
        "explained": explained,
        "history": done,
        "failed": failed,
        "why": guard.why,
    }


def being_fetched() -> set[str]:
    """The sources of which the plan of the downloads still lacks parts; none where it cannot be read."""
    from soca_fm.jobs import downloads

    try:
        plan = downloads.history()["downloads"]
    except Exception as e:
        log.warning("the plan of the downloads cannot be read: %s", type(e).__name__)
        return set()
    return {d["source"] for d in plan if d["parts"] and d["parts"]["missing"]}


def _history(
    conn: Conn, of: dict[str, list[Series]], now: dt.datetime, minutes: float, failed: list[str], guard: Guard,
    again: bool = False,
) -> int:  # fmt: skip
    """The months of the sources whose files changed since they were last counted, the one tried longest ago first.
    What fails has been tried as well, so it waits behind the others. Returns how many sources were finished.
    ``again``: from the beginning, whenever it was counted, as after a change of the rule. The months counted before
    stay until all parts are done."""
    guard.until = min(guard.until, time.monotonic() + minutes * 60)
    this = month_start(month_number(now.astimezone(ZONE).date()))
    never = dt.datetime.min.replace(tzinfo=dt.UTC)
    if again:
        ids = [own[0].source_id for own in of.values()]
        with conn.transaction():
            conn.execute("DELETE FROM completeness_part WHERE source_id = ANY(%s)", [ids])
            conn.execute(
                "UPDATE completeness_history SET at_entity = NULL, at_series = NULL WHERE source_id = ANY(%s)", [ids]
            )
    kept = {
        r[0]: r[1:]
        for r in conn.execute(
            "SELECT source_id, tried_at, at_entity, at_series, counted_at, until FROM completeness_history"
        ).fetchall()
    }
    files = dict(conn.execute("SELECT source_id, max(loaded_at) FROM ingest_file GROUP BY 1").fetchall())
    turn: list[tuple[dt.datetime, str, Place | None, dt.date]] = []
    done, fetched = 0, being_fetched()
    for name, own in of.items():
        sid = own[0].source_id
        tried, entity, series, was, until = kept.get(sid, (never, None, None, None, this))
        due = (
            again
            or was is None
            or series is not None
            or (now - was >= (SOON if name in fetched else AGAIN) and files.get(sid, never) > was)
        )
        if due and part_of(own, None, this):
            # a count that goes on over a new month keeps to the months it began with
            on = series is not None
            turn.append((tried, name, (entity, series) if on else None, until if on else this))
    for _, name, after, until in sorted(turn, key=lambda t: t[:2]):
        if guard.stop():
            break
        own, sid = of[name], of[name][0].source_id
        conn.execute(
            """INSERT INTO completeness_history (source_id, tried_at, until) VALUES (%s, %s, %s)
               ON CONFLICT (source_id) DO UPDATE SET tried_at = excluded.tried_at, until = excluded.until""",
            [sid, now, until],
        )
        t0, bad = time.monotonic(), len(failed)
        while (some := part_of(own, after, until)) and time.monotonic() - t0 < SLICE * 60 and not guard.stop():
            with _source(conn, f"{name}, history, {len(some)} series", failed, LIMIT["history"], guard):
                count_part(conn, some, until)
            if len(failed) > bad:
                break
            after = _key(some[-1])
        if not some:
            with _source(conn, f"{name}, history done", failed, LIMIT["history"], guard):
                finish(conn, sid, until, now)
                done += 1
    return done


def main(argv: list[str] | None = None) -> int:
    from soca_fm.jobs.common import low_priority

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    ap = argparse.ArgumentParser(prog="python -m soca_fm.completeness", description=(__doc__ or "").split("\n")[0])
    ap.add_argument("what", choices=("hour", "night", "history"))
    ap.add_argument("--source", help="only this one")
    ap.add_argument("--days", type=int, default=DAYS, help="of the night's run; 400 for the first one")
    ap.add_argument("--minutes", type=float, default=MINUTES, help="for the months of history")
    ap.add_argument(
        "--again", action="store_true", help="with --source: its months from the beginning, after a new rule"
    )
    a = ap.parse_args(argv)
    if a.again and (not a.source or a.what == "hour"):
        ap.error("--again needs --source, and night or history")
    low_priority()
    t0 = time.monotonic()
    # the night counts the same days, and would wait for the same rows
    if a.what == "hour" and (other := others_running(("completeness_night",))):
        log.info("nothing done: %s is running", other)
        return 0
    with db.connect() as conn:
        conn.autocommit = True
        conn.execute("SELECT set_config('application_name', %s, false)", [f"completeness {a.what}"])
        try:
            if a.what == "hour":
                result = run(conn, a.what, source=a.source)
            else:
                with stale.brake(conn) as pulled:
                    guard = Guard(busy=others_running, pulled=pulled)
                    result = run(
                        conn, a.what, source=a.source, minutes=a.minutes, days=min(a.days, KEEP), guard=guard, again=a.again
                    )  # fmt: skip
        finally:
            if not conn.closed:
                conn.execute("SELECT set_config('application_name', 'soca_fm', false)")
                conn.autocommit = False
    log.info("%s in %.0f s", result, time.monotonic() - t0)
    return 1 if result["failed"] else 0


__all__ = ["Guard", "Series", "cadence", "count_days", "count_part", "run", "series_of"]
