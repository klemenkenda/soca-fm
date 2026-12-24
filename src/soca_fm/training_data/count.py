"""Judges every measured series for the training data, once a week (D-207).

    python -m soca_fm.training_data judge

Reads the hourly and daily means (about 140 million rows, some minutes) and, from the files, the series of satellites by
the week (D-219), in a transaction that can write nothing, then replaces the judgement in one short one. It gives way as
the other jobs of the night do: not beside the backup and the like, and it stops when the API gets slow; the judgement
of the week before then stays.
"""

from __future__ import annotations

import argparse
import datetime as dt
import io
import json
import logging
import time
from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import psycopg
import pyarrow as pa
import pyarrow.csv as pc

from soca_fm import admins_only
from soca_fm.auth import Access
from soca_fm.store import db, read, stale

from . import context
from .judge import A, Reason, copies, judge
from .sets import DAYS, SATELLITE, Series, choose, config, days_of, few, left_from_space

log = logging.getLogger("soca_fm.training_data")
Conn = psycopg.Connection[Any]
OTHERS = (*stale.OTHERS, "stale_means", "completeness_night")
BATCH = {"1d": 80, "1h": 30}
LAKE = 200  # series of one source read from the files at once
VIEW = {"1d": ("obs_1d", 86400), "1h": ("obs_1h", 3600)}
SUMS = ("sum", "count")
EPOCH = dt.date(1970, 1, 1)
LIMIT = "5min"  # for one query
DAY_AHEAD = {"price": ("ec:si:price_day_ahead", "entsoe:si:price_day_ahead")}  # the open one first

_SERIES = """
SELECT r.series_id, r.key, s.name, coalesce(q.code, ''), coalesce(r.variable, ''), coalesce(r.statistic, ''), r.entity_id,
       extract(epoch FROM r.period)::float8, r.backend, r.first_ts, r.last_ts, coalesce(r.n_obs, 0),
       -- the range of the quantity is in its unit; a series in another unit has a range of its own
       coalesce(CASE WHEN r.unit IS DISTINCT FROM q.unit THEN (r.meta ->> 'valid_min')::float8 ELSE q.valid_min END, '-Infinity'),
       coalesce(CASE WHEN r.unit IS DISTINCT FROM q.unit THEN (r.meta ->> 'valid_max')::float8 ELSE q.valid_max END, 'Infinity'),
       ST_Y(ST_Centroid(e.geom)), ST_X(ST_Centroid(e.geom)), r.kind
  FROM series r JOIN source s USING (source_id) LEFT JOIN quantity q USING (quantity_id) LEFT JOIN entity e USING (entity_id)
 WHERE r.kind = ANY(%s) AND r.backend IN ('db', 'lake') AND r.first_ts IS NOT NULL AND s.name <> ALL(%s)
 ORDER BY r.series_id
"""
_ABOVE = "SELECT dst_id, src_id FROM relation WHERE type = 'upstream_of' AND attrs ? 'river_km_between' ORDER BY 1, 2"


@dataclass
class Row:
    """A series of the registry with its judgement."""

    s: Series
    key: str
    backend: str
    first: dt.datetime
    last: dt.datetime
    lo: float
    hi: float
    place: context.Place
    have: list[int] = field(default_factory=list)  # values by month, also outside the stretches
    stuck: float = 0.0
    start: dt.date | None = None  # days of the first and last value that counts
    end: dt.date | None = None
    soon: dt.date | None = None  # when a young series that goes on will be long enough


def step_of(period_s: float | None, per_day: float) -> str:
    """Used by the hour if it is measured at least hourly; many series state no period."""
    return "1h" if (period_s <= 3600 if period_s else per_day >= 12) else "1d"


def first_day(step: str, number: Any) -> Any:
    """The first day of a step, in days since 1970. A week begins on Monday; 1 January 1970 was a Thursday."""
    return number * 7 - 3 if step == "1w" else number // 24 if step == "1h" else number


def registry(conn: Conn, now: dt.datetime) -> list[Row]:
    cfg = config()
    out = []
    for r in conn.execute(_SERIES, [cfg["kinds"], sorted(admins_only.NAMES)]).fetchall():
        (
            sid,
            key,
            source,
            quantity,
            variable,
            statistic,
            entity,
            period,
            backend,
            first,
            last,
            n,
            lo,
            hi,
            lat,
            lon,
            kind,
        ) = r
        days = (last - first).total_seconds() / 86400
        step = "1w" if kind == SATELLITE else step_of(period, n / max(days, 1))
        s = Series(sid, source, quantity, variable, statistic, entity, step, key=key, origin=kind)
        row = Row(s, key, backend, first, last, lo, hi, context.Place(lat, lon), start=first.date(), end=last.date())
        if kind == SATELLITE and quantity in cfg["satellite"]["range"]:
            row.lo, row.hi = cfg["satellite"]["range"][quantity]
        rule = cfg["steps"][step]
        floor = rule["floor"] * DAYS[step]
        if kind == SATELLITE and (why := left_from_space(key)):
            s.reason = Reason(why)
        elif quantity in cfg["never"]:
            s.reason = Reason(cfg["never"][quantity])
        elif key.startswith(tuple(cfg["household_keys"])):
            s.reason = Reason("household")
        elif key in cfg["doubtful_keys"]:
            s.reason = Reason("doubtful")
        elif period and period > 86400 * DAYS[step] and kind != SATELLITE:
            s.reason = Reason("samples", round(365.25 * 86400 / period, 1), 365)
        elif days < floor - 1:
            s.reason = Reason("too_short", round(days / 365.25, 2), round(floor / 365.25, 2))
            going = now - last < dt.timedelta(days=14) and few(s) is None
            if going and n / max(days, 1) >= rule["filled"] / max(DAYS[step], 1):
                row.soon = first.date() + dt.timedelta(days=int(floor))
        out.append(row)
    return out


def _date(day: int) -> dt.date:
    return EPOCH + dt.timedelta(days=int(day))


def on_steps(row: Row, at: A, mean: A, n: A, low: A, high: A) -> tuple[int, A]:
    """The means of a series as an array from its first step that counts; ``at``: the numbers of the steps."""
    ok = (low >= row.lo) & (high <= row.hi)
    value = mean
    if not len(at):  # its means are not computed yet
        return 0, np.empty(0)
    if row.s.step == "1h":
        usual = np.bincount(n.astype(int)).argmax()
        whole = row.s.statistic in SUMS
        ok &= n >= (1.0 if whole else 0.75) * usual - 1e-9
        if whole:
            value = mean * n
    at, value = at[ok], value[ok]
    if not len(at):
        return 0, np.empty(0)
    y = np.full(int(at[-1] - at[0]) + 1, np.nan)
    y[at - at[0]] = value
    return int(at[0]), y


def settle(row: Row, first: int, y: A) -> tuple[int, A] | None:
    """Judge a series and keep what was found. Returns its days, to look for copies; None if it is left out."""
    cfg, s = config(), row.s
    found = judge(y, cfg["steps"][s.step], zero_is_normal=s.quantity in cfg["zero_is_normal"])
    s.reason, row.stuck = found.reason, found.stuck
    if not len(y):
        return None
    per = 24 if s.step == "1h" else 1
    day = first_day(s.step, first + np.arange(len(y)))
    if s.step == "1w":  # a week counts where it ends, as in the export
        s.stretches = [(_date(day[a]), _date(day[b - 1] + 6)) for a, b in found.stretches]
        row.start, day = _date(day[0]), day + 6
        row.end = _date(day[-1])
    else:
        s.stretches = [(_date(day[a]), _date(day[b - 1])) for a, b in found.stretches]
        row.start, row.end = _date(day[0]), _date(day[-1])
    month = day.astype("datetime64[D]").astype("datetime64[M]").astype(int)
    s.month0 = int(month[0])
    row.have = np.bincount(month - s.month0, weights=found.known).astype(int).tolist()
    s.used = np.bincount(month - s.month0, weights=found.used).astype(int).tolist()
    if found.reason:
        return None
    z = np.where(found.used, y, np.nan)
    if per == 1:
        return first, z
    at = day - day[0]
    n = np.bincount(at, weights=np.isfinite(z))
    total = np.bincount(at, weights=np.nan_to_num(z))
    return int(day[0]), np.where(n >= 12, total / np.maximum(n, 1), np.nan)


def _means(conn: Conn, step: str, ids: list[int]) -> tuple[A, ...] | None:
    """Series, step number, mean, count, least and greatest, sorted by the first two."""
    view, seconds = VIEW[step]
    buffer = io.BytesIO()
    query = f"""COPY (SELECT series_id, (extract(epoch FROM ts) / {seconds})::int, mean, n, min, max FROM {view}
                       WHERE series_id = ANY(%s) AND mean IS NOT NULL) TO STDOUT (FORMAT csv)"""
    with conn.cursor().copy(query, [ids]) as copy:
        for block in copy:
            buffer.write(block)
    if not buffer.tell():
        return None
    buffer.seek(0)
    names = ["series", "at", "mean", "n", "low", "high"]
    kinds = [pa.int32(), pa.int64(), pa.float64(), pa.int32(), pa.float64(), pa.float64()]
    table = pc.read_csv(
        buffer,
        read_options=pc.ReadOptions(column_names=names),
        convert_options=pc.ConvertOptions(column_types=dict(zip(names, kinds, strict=True))),
    )
    cols = [table[k].to_numpy() for k in names]
    order = np.lexsort((cols[1], cols[0]))
    return tuple(c[order] for c in cols)


def _of_db(conn: Conn, rows: list[Row], step: str) -> Iterator[tuple[Row, int, A]]:
    if not rows:
        return  # there is no step of a week in the database
    for i in range(0, len(rows), BATCH[step]):
        some = rows[i : i + BATCH[step]]
        got = _means(conn, step, [r.s.id for r in some])
        for r in some:
            if got is None:
                yield r, 0, np.empty(0)
                continue
            a, b = np.searchsorted(got[0], (r.s.id, r.s.id + 1))
            yield (r, *on_steps(r, *(c[a:b] for c in got[1:])))
        if i // BATCH[step] % 10 == 0:
            log.info("%s: %d of %d", step, i + len(some), len(rows))


def _of_lake(rows: list[Row]) -> Iterator[tuple[Row, int, A]]:
    """Read as they are, by the same rules."""
    import pandas as pd

    by: dict[str, list[Row]] = defaultdict(list)
    for r in rows:
        by[r.s.source].append(r)
    for some in (x[i : i + LAKE] for x in by.values() for i in range(0, len(x), LAKE)):
        frame = read.read_series([r.s.id for r in some], None, None, access=Access.system())
        frame = frame[frame["value"].notna()]
        parts = dict(iter(frame.groupby("series_id")))
        for r in some:
            part = parts.get(r.s.id)
            if part is None:
                yield r, 0, np.empty(0)
                continue
            since = part["ts"] - pd.Timestamp(0, tz="UTC")
            if r.s.step == "1w":
                # one pass outside the range is a cloud, not a week without a value
                ok = part["value"].between(r.lo, r.hi)
                part, day = part[ok], since[ok] // pd.Timedelta(days=1)
                at = (day + days_of(r.key) - 1 + 3) // 7
            else:
                at = since // pd.Timedelta(seconds=VIEW[r.s.step][1])
            g = part["value"].groupby(at.to_numpy()).agg(["mean", "count", "min", "max"]).sort_index()
            yield (r, *on_steps(r, g.index.to_numpy(), *(g[c].to_numpy() for c in ("mean", "count", "min", "max"))))


def look(conn: Conn, now: dt.datetime) -> tuple[list[Row], dict[int, list[context.Beside]]]:
    """Judge everything; writes nothing."""
    cfg = config()
    rows = registry(conn, now)
    todo: dict[str, list[Row]] = defaultdict(list)
    for r in rows:
        if r.s.reason is None:
            todo["lake" if r.backend == "lake" else r.s.step].append(r)
    log.info("%d series, %d to be read", len(rows), sum(map(len, todo.values())))
    days: dict[int, tuple[int, A]] = {}
    for part in (_of_db(conn, todo["1d"], "1d"), _of_db(conn, todo["1h"], "1h"), _of_lake(todo["lake"])):
        for r, first, y in part:
            if (found := settle(r, first, y)) is not None:
                days[r.s.id] = found
    same: dict[tuple[str, str], list[int]] = defaultdict(list)
    for r in rows:
        if r.s.reason is None and few(r.s) is None and r.s.quantity not in cfg["satellite"]["one_per_place"]:
            same[r.s.quantity, r.s.step].append(r.s.id)
    pairs = []
    for (_, step), ids in same.items():
        common = int(cfg["copies"]["common"] / max(DAYS[step], 1))  # hours are compared as days
        for i, j, equal in copies([days[i][0] for i in ids], [days[i][1] for i in ids], cfg["copies"]["equal"], common):
            pairs.append((ids[i], ids[j], equal))
    series = [r.s for r in rows]
    choose(series, pairs)
    above: dict[int, list[int]] = defaultdict(list)
    for low, high in conn.execute(_ABOVE).fetchall():
        above[low].append(high)
    good = {r.key: r.s.id for r in rows if r.s.reason is None}
    ahead = {
        code: next(good[k] for k in keys if k in good) for code, keys in DAY_AHEAD.items() if good.keys() & set(keys)
    }
    places = {r.s.entity: r.place for r in rows if r.s.entity is not None}
    return rows, context.choose(series, places, above, ahead)


def write(conn: Conn, rows: list[Row], beside: dict[int, list[context.Beside]], now: dt.datetime) -> None:
    """Replace the judgement, in the caller's transaction."""
    conn.execute("DELETE FROM training_beside")
    conn.execute("DELETE FROM training_series")
    there = {i for (i,) in conn.execute("SELECT series_id FROM series").fetchall()}  # one may be gone since
    columns = "series_id, step, first_day, last_day, reason, reason_n, reason_of, copy_of, stretches, month0, have, used, stuck, soon"
    with conn.cursor().copy(f"COPY training_series ({columns}) FROM STDIN") as copy:
        for r in rows:
            s = r.s
            if s.id not in there:
                continue
            why = s.reason or Reason("")
            spans = json.dumps([[a.isoformat(), b.isoformat()] for a, b in s.stretches])
            copy.write_row((s.id, s.step, r.start, r.end, why.code or None, why.n, why.of, s.copy_of, spans, s.month0,
                            r.have, s.used, round(r.stuck, 4), r.soon))  # fmt: skip
    with conn.cursor().copy("COPY training_beside (target, place, series_id, known, why, code, km) FROM STDIN") as copy:
        for target, some in beside.items():
            for i, b in enumerate(some):
                if target in there and (b.series is None or b.series in there):
                    copy.write_row((target, i, b.series, b.known, b.why, b.code or None, b.km))
    conn.execute("DELETE FROM training_run")
    conn.execute(
        "INSERT INTO training_run (judged_at, version, series, taken) VALUES (%s, %s, %s, %s)",
        [now, config()["version"], len(rows), sum(r.s.reason is None for r in rows)],
    )


def run(conn: Conn, now: dt.datetime | None = None) -> dict[str, int]:
    """Read in one transaction, write in another."""
    now = now or dt.datetime.now(dt.UTC)
    with conn.transaction():
        conn.execute("SET TRANSACTION READ ONLY")
        conn.execute("SELECT set_config('statement_timeout', %s, true)", [LIMIT])
        rows, beside = look(conn, now)
    with conn.transaction():
        write(conn, rows, beside, now)
    return {"series": len(rows), "taken": sum(r.s.reason is None for r in rows)}


def main(argv: list[str] | None = None) -> int:
    from soca_fm.jobs.common import low_priority

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    argparse.ArgumentParser(
        prog="python -m soca_fm.training_data judge", description=(__doc__ or "").split("\n")[0]
    ).parse_args(argv)
    low_priority()
    if other := stale.others_running(OTHERS):
        log.error("nothing done: %s is running", other)
        return 1  # tried again by the scheduler
    t0 = time.monotonic()
    with db.connect() as conn:
        conn.autocommit = True
        try:
            with stale.brake(conn) as pulled:
                try:
                    result = run(conn)
                except psycopg.errors.QueryCanceled:
                    if not pulled.is_set():
                        raise
                    log.error("stopped: the API got slow. The last judgement stays")
                    return 1
        finally:
            if not conn.closed:
                conn.autocommit = False
    log.info("%s in %.0f s", result, time.monotonic() - t0)
    return 0
