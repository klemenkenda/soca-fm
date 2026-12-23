"""The last 24 hours, hour by hour (D-204). An hour is judged by the same hour of the seven days before: the median of
what a series brought then is what it owes now, so one that reports only by day, or once a day, is not blamed.

How late a feed is within a day is learned from how old its newest value was at each run of the last week. A feed that
comes once a day is almost always older than a day at some run: all its hours wait, and only its days are judged.
"""

from __future__ import annotations

import datetime as dt
from collections import defaultdict
from collections.abc import Iterable
from typing import Any, Protocol

import psycopg

from . import COMPLETE, rule_of

Conn = psycopg.Connection[Any]
HOUR = dt.timedelta(hours=1)
SHOWN = 24
RUNS = 24  # so many runs before anything is said of a feed
SPARE = 900.0  # seconds: our count runs once an hour, a little after

_SAME = """
SELECT series_id, slot, sum(n) FILTER (WHERE day = 0)::int, (array_agg(n ORDER BY n DESC) FILTER (WHERE day > 0))[4]::int, max(newest)
  FROM (SELECT series_id, back %% 24 AS slot, back / 24 AS day, count(*) AS n, max(ts) AS newest
          FROM (SELECT series_id, ts, ceil(extract(epoch FROM %(to)s - ts) / 3600)::int - 1 AS back
                  FROM obs WHERE series_id = ANY(%(ids)s) AND ts >= %(from)s AND ts < %(to)s AND value IS NOT NULL) x
         GROUP BY 1, 2, 3) y
 GROUP BY 1, 2
"""


class Counted(Protocol):
    @property
    def id(self) -> int: ...
    @property
    def feed(self) -> str: ...
    @property
    def access(self) -> str: ...
    @property
    def last(self) -> dt.date: ...


def late(conn: Conn, source_id: int, now: dt.datetime) -> dict[str, float]:
    """{feed: seconds after an hour until its values are usually here}, of the feeds seen often enough."""
    rows = conn.execute(
        """SELECT feed, percentile_disc(0.9) WITHIN GROUP (ORDER BY behind_s) FROM completeness_behind
            WHERE source_id = %s AND at > %s AND at < %s GROUP BY feed HAVING count(*) >= %s""",
        [source_id, now - dt.timedelta(days=7), now, RUNS],
    ).fetchall()
    return {feed: float(s) + SPARE for feed, s in rows}


def count_hours(conn: Conn, source: str, own: Iterable[Counted], now: dt.datetime) -> None:
    """The last 24 whole hours of one source, in place of those counted before."""
    everything = list(own)
    recent = now.date() - dt.timedelta(days=8)
    some = {s.id: s for s in everything if s.last >= recent and rule_of(source, s.feed).how == "time"}
    if not everything:
        return
    source_id = conn.execute("SELECT source_id FROM source WHERE name = %s", [source]).fetchone()[0]  # type: ignore[index]
    to = now.replace(minute=0, second=0, microsecond=0)
    waits = late(conn, source_id, now)
    rows: dict[tuple[str, str, int], dict[str, int]] = defaultdict(lambda: dict.fromkeys(("series", "short", "silent", "due", "came", "missing"), 0))  # fmt: skip
    gaps: list[tuple[int, dt.datetime, int, int]] = []
    newest: dict[str, dt.datetime] = {}
    for sid, slot, came, usual, last in conn.execute(
        _SAME, {"ids": list(some), "from": to - 8 * SHOWN * HOUR, "to": to}
    ).fetchall():
        s = some[sid]
        newest[s.feed] = max(last, newest.get(s.feed, last))
        if s.feed not in waits or not usual:
            continue
        row = rows[s.feed, s.access, slot]
        came = min(came or 0, usual)
        row["series"] += 1
        row["came"] += came
        if to - slot * HOUR + dt.timedelta(seconds=waits[s.feed]) > now:
            continue  # it is not due yet
        row["due"] += usual
        if usual - came > COMPLETE * usual:
            row["missing"] += usual - came
            row["short"] += 1
            row["silent"] += came == 0
            gaps.append((sid, to - (slot + 1) * HOUR, usual, came))
    conn.execute("DELETE FROM completeness_hour WHERE source_id = %s", [source_id])
    conn.execute("DELETE FROM completeness_hour_gap WHERE series_id = ANY(%s)", [[s.id for s in everything]])
    conn.cursor().executemany(
        """INSERT INTO completeness_hour (source_id, feed, access_class, start, series, short, silent, due, came, missing)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
        [
            (source_id, feed, access, to - (slot + 1) * HOUR, *(r[k] for k in ("series", "short", "silent", "due", "came", "missing")))
            for (feed, access, slot), r in rows.items()
        ],
    )  # fmt: skip
    with conn.cursor().copy("COPY completeness_hour_gap (series_id, start, due, came) FROM STDIN") as copy:
        for gap in gaps:
            copy.write_row(gap)
    conn.cursor().executemany(
        """INSERT INTO completeness_behind (source_id, feed, at, behind_s) VALUES (%s, %s, %s, %s)
           ON CONFLICT (source_id, feed, at) DO NOTHING""",
        [(source_id, feed, now, round((now - last).total_seconds())) for feed, last in newest.items()],
    )
    conn.execute(
        "DELETE FROM completeness_behind WHERE source_id = %s AND at < %s", [source_id, now - dt.timedelta(days=8)]
    )
