"""Work on the tables that is done once after the backfill, as the owner (plan 06, steps 13 and 14).

    python -m soca_fm.store.maintenance size                  how large obs is
    python -m soca_fm.store.maintenance compress              the compression policy, then old chunks one by one
    python -m soca_fm.store.maintenance aggregates            fill obs_1h and obs_1d, a year at a time

Order matters: backfill first, then ``compress``, then ``aggregates``. Writing into compressed
chunks is slow, so the policy must not exist while hundreds of millions of rows are still to come.
All three may be run again; they do only what is left. They connect with
``SOCA_FM_DATABASE_OWNER_URL``: the application role may not change a table.
"""

from __future__ import annotations

import argparse
import datetime as dt
import logging
import sys
import time
from typing import Any

import psycopg

from soca_fm import config

log = logging.getLogger("soca_fm.store.maintenance")
COMPRESS_AFTER = "45 days"
AGGREGATES = {"obs_1h": dt.timedelta(hours=1), "obs_1d": dt.timedelta(days=1)}  # the view: the width of its buckets
_EPOCH = dt.datetime(1970, 1, 1, tzinfo=dt.UTC)


def _connect(url: str | None) -> psycopg.Connection[Any]:
    """Each statement on its own: compressing and refreshing must not sit in one long transaction."""
    return psycopg.connect(
        url or config.secret("SOCA_FM_DATABASE_OWNER_URL") or "", autocommit=True, connect_timeout=10
    )


def _regclass(conn: psycopg.Connection[Any], table: str) -> str:
    row = conn.execute("SELECT to_regclass(%s)::text", [table]).fetchone()
    if not row or not row[0]:
        raise SystemExit(f"no table {table} in this schema: run the migrations first")
    return str(row[0])


def size(url: str | None = None, conn: psycopg.Connection[Any] | None = None) -> dict[str, Any]:
    """Bytes of obs with its indexes, and how many of its chunks are compressed."""
    own = conn or _connect(url)
    try:
        row = own.execute(
            """SELECT hypertable_size(%s::regclass), pg_size_pretty(hypertable_size(%s::regclass)),
                      (SELECT count(*) FROM timescaledb_information.chunks
                        WHERE hypertable_schema = current_schema() AND hypertable_name = 'obs'),
                      (SELECT count(*) FROM timescaledb_information.chunks
                        WHERE hypertable_schema = current_schema() AND hypertable_name = 'obs' AND is_compressed)""",
            [_regclass(own, "obs")] * 2,
        ).fetchone()
        assert row is not None
        return {"bytes": int(row[0] or 0), "size": row[1], "chunks": row[2], "compressed": row[3]}
    finally:
        if conn is None:
            own.close()


def compress(
    after: str = COMPRESS_AFTER,
    pause_s: float = 2.0,
    url: str | None = None,
    conn: psycopg.Connection[Any] | None = None,
) -> dict[str, Any]:
    """Add the compression policy (once) and compress the chunks older than ``after``, oldest first."""
    own = conn or _connect(url)
    try:
        obs = _regclass(own, "obs")
        before = size(conn=own)
        own.execute(
            "SELECT add_compression_policy(%s::regclass, compress_after => %s::interval, if_not_exists => true)",
            [obs, after],
        )
        chunks = own.execute(
            """SELECT format('%%I.%%I', chunk_schema, chunk_name), range_start, range_end
                 FROM timescaledb_information.chunks
                WHERE hypertable_schema = current_schema() AND hypertable_name = 'obs'
                  AND NOT is_compressed AND range_end < now() - %s::interval
                ORDER BY range_start""",
            [after],
        ).fetchall()
        for i, (chunk, start, end) in enumerate(chunks):
            t0 = time.monotonic()
            own.execute("SELECT compress_chunk(%s::regclass, if_not_compressed => true)", [chunk])
            log.info(
                "compressed %d of %d: %s (%s to %s) in %.0f s",
                i + 1,
                len(chunks),
                chunk,
                f"{start:%Y-%m}",
                f"{end:%Y-%m}",
                time.monotonic() - t0,
            )
            time.sleep(pause_s)
        return {"before": before, "after": size(conn=own), "compressed_now": len(chunks)}
    finally:
        if conn is None:
            own.close()


def holds_a_bucket(start: dt.datetime, end: dt.datetime, width: dt.timedelta) -> bool:
    """Whether a whole bucket lies between the two; TimescaleDB refuses to refresh less. The buckets of the views begin
    at whole hours and days of UTC (``time_bucket`` without a zone), also where summer time begins or ends."""
    first = _EPOCH + -((_EPOCH - start) // width) * width  # the first bucket that begins at start or later
    return first + width <= end


def aggregates(
    first_year: int | None = None,
    pause_s: float = 2.0,
    url: str | None = None,
    conn: psycopg.Connection[Any] | None = None,
    first_day: dt.date | None = None,
    last_day: dt.date | None = None,
    now: dt.datetime | None = None,
) -> dict[str, int]:
    """Fill the continuous aggregates from the first year of obs to now, a year at a time. ``first_day``: only from
    that day on (values that came later than the views look back by themselves), ``last_day``: up to and with it.
    The answer: how many years of each view were refreshed. In the first days of January the new year has no whole
    bucket yet: it is left to the views' own refresh. ``now``: for the tests."""
    own = conn or _connect(url)
    try:
        row = own.execute("SELECT min(ts) FROM obs").fetchone()
        if not row or row[0] is None:
            return {}
        now = now or dt.datetime.now(dt.UTC)
        since = dt.datetime.combine(first_day, dt.time(), dt.UTC) if first_day else None
        until = now - dt.timedelta(days=1)
        if last_day:
            until = min(until, dt.datetime.combine(last_day + dt.timedelta(days=1), dt.time(), dt.UTC))
        years = range(max(since.year if since else first_year or row[0].year, row[0].year), until.year + 1)
        out: dict[str, int] = {}
        for view, width in AGGREGATES.items():
            name = _regclass(own, view)
            out[view] = 0
            for year in years:
                t0 = time.monotonic()
                start = dt.datetime(year, 1, 1, tzinfo=dt.UTC)
                start = max(start, since) if since else start
                end = min(dt.datetime(year + 1, 1, 1, tzinfo=dt.UTC), until)
                if not holds_a_bucket(start, end, width):
                    continue
                own.execute("CALL refresh_continuous_aggregate(%s::regclass, %s, %s)", [name, start, end])
                log.info("%s: %d refreshed in %.0f s", view, year, time.monotonic() - t0)
                out[view] += 1
                time.sleep(pause_s)
        return out
    finally:
        if conn is None:
            own.close()


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    ap = argparse.ArgumentParser(prog="python -m soca_fm.store.maintenance", description=(__doc__ or "").split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("size", help="size of obs")
    p = sub.add_parser("compress", help="compression policy and the old chunks")
    p.add_argument("--after", default=COMPRESS_AFTER, help="age from which a chunk is compressed")
    p.add_argument("--pause", type=float, default=2.0, help="seconds of rest between two chunks")
    p = sub.add_parser("aggregates", help="fill obs_1h and obs_1d")
    p.add_argument("--from-year", type=int)
    p.add_argument("--from-day", type=dt.date.fromisoformat, help="only from this day on, as 2026-11-17")
    p.add_argument("--to-day", type=dt.date.fromisoformat, help="only up to and with this day")
    p.add_argument("--pause", type=float, default=2.0)
    a = ap.parse_args(argv)
    if a.cmd == "size":
        log.info("obs: %s", size())
    elif a.cmd == "compress":
        res = compress(a.after, a.pause)
        log.info("obs before: %s", res["before"])
        log.info("obs after:  %s (%d chunks compressed now)", res["after"], res["compressed_now"])
    else:
        log.info("refreshed: %s", aggregates(a.from_year, a.pause, first_day=a.from_day, last_day=a.to_day))
    return 0


if __name__ == "__main__":
    sys.exit(main())
