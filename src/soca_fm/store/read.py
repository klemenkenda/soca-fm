"""One function reads any series, whichever backend holds it (plan 07 step 6).

    from soca_fm.store.read import read_series, resolution_for
    df = read_series([412, 90311], "2026-01-01", "2026-12-31", access=access)     # series_id, ts, value
    how = resolution_for([412], start, end, 2000, access=access)
    df = read_series([412], start, end, resolution=how, access=access)            # ... and min, max, n

A series lives in exactly one backend, named by ``series.backend``:

    db        the hypertable ``obs``; with a resolution the continuous aggregates ``obs_1h`` and
              ``obs_1d`` of plan 06 when they exist, else the same buckets computed from ``obs``
    lake      the Parquet parts of ``store.lake`` and the files newer than them, through DuckDB
    forecast  ``forecast_value``: for each series the latest run that has it, unless a run is named

Callers never branch on the backend and get the same frame from each: ``series_id`` int64, ``ts``
datetime64[us, UTC], ``value`` float64, sorted by (series_id, ts); with a resolution ``value`` is the
mean of the bucket, beside ``min``, ``max`` and ``n`` (values in the bucket), as in ``obs_1h``.

Flags that mask (``flag.masks``) hide the value: the row stays with an empty value, and a bucket is
made without it. With ``flags`` the rows as stored have a column ``flag`` too. Buckets are whole: every bucket that ``start`` or ``end`` falls into is computed
from all its rows. An id that the registry does not know gives no rows.

``access`` says who is asking (``soca_fm.auth.Access``, plan 17) and has no default: a request
passes its own, a job or a model passes ``Access.system()``. A series the caller may not see gives
no rows, exactly as an id that does not exist. The check is made on the series' row in the
registry before any backend is read, so it holds for the lake as for the database.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterable, Sequence
from typing import Any

import pandas as pd
import psycopg

from . import db
from .queries.access import Access

# name -> (interval for SQL, width, the continuous aggregate of plan 06)
RESOLUTIONS: dict[str, tuple[str, dt.timedelta, str]] = {
    "1h": ("1 hour", dt.timedelta(hours=1), "obs_1h"),
    "1d": ("1 day", dt.timedelta(days=1), "obs_1d"),
}
RAW_COLUMNS = ["series_id", "ts", "value"]
BUCKET_COLUMNS = [*RAW_COLUMNS, "min", "max", "n"]
_EPOCH = dt.datetime(2000, 1, 3, tzinfo=dt.UTC)  # where the buckets of TimescaleDB and DuckDB start
_US = dt.timedelta(microseconds=1)

type When = dt.datetime | dt.date | str | None  # a pandas Timestamp is a datetime


def _utc(when: When) -> dt.datetime | None:
    """Any time as an aware datetime in UTC; a time without a zone is UTC."""
    if when is None:
        return None
    t = pd.Timestamp(when)
    t = t.tz_localize("UTC") if t.tzinfo is None else t.tz_convert("UTC")
    return t.floor("us").to_pydatetime()  # type: ignore[no-any-return,unused-ignore]


def _floor(t: dt.datetime, width: dt.timedelta) -> dt.datetime:
    return t - (t - _EPOCH) % width


def _frame(frames: Iterable[pd.DataFrame], bucketed: bool, flags: bool = False) -> pd.DataFrame:
    """The parts of the answer as the one frame every backend gives."""
    columns = BUCKET_COLUMNS if bucketed else [*RAW_COLUMNS, "flag"] if flags else RAW_COLUMNS
    parts = [f for f in frames if len(f)]
    out = pd.concat(parts, ignore_index=True) if parts else pd.DataFrame(columns=columns)
    out = out[columns]
    out["series_id"] = out["series_id"].astype("int64")
    out["ts"] = pd.to_datetime(out["ts"], utc=True).astype("datetime64[us, UTC]")
    for c in columns[2:]:
        out[c] = pd.to_numeric(out[c]).astype("int64" if c in ("n", "flag") else "float64")
    return out.sort_values(["series_id", "ts"], kind="stable", ignore_index=True)


def _wrap(rows: str, bucket: str | None, masking: bool, masked: str) -> str:
    """Around a statement that gives (series_id, ts, value, flag): the masking and the buckets.
    ``bucket``: the expression of the bucket's start; ``masked``: the test for a masking flag."""
    if bucket is None:
        value = f"CASE WHEN {masked} THEN NULL ELSE value END" if masking else "value"
        return f"SELECT series_id, ts, {value} AS value, flag FROM ({rows}) r"
    where = f"WHERE NOT ({masked})" if masking else ""
    return (
        f"SELECT series_id, {bucket} AS ts, avg(value) AS value, min(value) AS min, max(value) AS max, count(value) AS n "
        f"FROM ({rows}) r {where} GROUP BY 1, 2"
    )


def _window(column: str, lo: dt.datetime | None, hi: dt.datetime | None, params: dict[str, Any]) -> str:
    out = ""
    if lo is not None:
        out += f" AND {column} >= %(lo)s"
        params["lo"] = lo
    if hi is not None:
        out += f" AND {column} <= %(hi)s"
        params["hi"] = hi
    return out


def _read_db(
    c: psycopg.Connection[Any],
    ids: list[int],
    lo: dt.datetime | None,
    hi: dt.datetime | None,
    resolution: str | None,
    masked: list[int] | None,
) -> pd.DataFrame:
    params: dict[str, Any] = {"ids": ids, "masked": masked or []}
    if resolution and masked is not None:
        aggregate = RESOLUTIONS[resolution][2]
        if c.execute("SELECT to_regclass(%s) IS NOT NULL", [aggregate]).fetchone()[0]:  # type: ignore[index]
            # the name comes from RESOLUTIONS, never from the caller
            query = f"SELECT series_id, ts, mean AS value, min, max, n FROM {aggregate} WHERE series_id = ANY(%(ids)s)"
            return db.fetch_df(query + _window("ts", lo, hi, params), params, conn=c)
    rows = "SELECT series_id, ts, value, flag FROM obs WHERE series_id = ANY(%(ids)s)" + _window("ts", lo, hi, params)
    bucket = "bucket(%(width)s::interval, ts)" if resolution else None
    if resolution:
        params["width"] = RESOLUTIONS[resolution][0]
    return db.fetch_df(_wrap(rows, bucket, masked is not None, "flag = ANY(%(masked)s)"), params, conn=c)


_LATEST_RUN = """
  SELECT s.series_id,
         (SELECT r.run_id FROM forecast_run r
           WHERE r.scenario_run_id IS NULL AND r.status = 'done'
             AND EXISTS (SELECT FROM forecast_value v WHERE v.run_id = r.run_id AND v.series_id = s.series_id)
           ORDER BY r.issue_time DESC LIMIT 1) AS run_id
    FROM unnest(%(ids)s::int[]) AS s(series_id)
"""
_NAMED_RUN = "SELECT s.series_id, %(run)s::bigint AS run_id FROM unnest(%(ids)s::int[]) AS s(series_id)"


def _read_forecast(
    c: psycopg.Connection[Any],
    ids: list[int],
    lo: dt.datetime | None,
    hi: dt.datetime | None,
    resolution: str | None,
    run_id: int | None,
) -> pd.DataFrame:
    """A single value per valid time: the run's value (q = -1), else its median."""
    params: dict[str, Any] = {"ids": ids, "run": run_id, "masked": []}
    rows = (
        "SELECT DISTINCT ON (v.series_id, v.valid_ts) v.series_id, v.valid_ts AS ts, v.value, 0::smallint AS flag "
        f"FROM forecast_value v JOIN ({_LATEST_RUN if run_id is None else _NAMED_RUN}) p "
        "ON p.series_id = v.series_id AND p.run_id = v.run_id WHERE v.q IN (-1, 500)"
        + _window("v.valid_ts", lo, hi, params)
        + " ORDER BY v.series_id, v.valid_ts, v.q"
    )
    bucket = "bucket(%(width)s::interval, ts)" if resolution else None
    if resolution:
        params["width"] = RESOLUTIONS[resolution][0]
    return db.fetch_df(_wrap(rows, bucket, False, ""), params, conn=c)


def _read_lake(
    source: str,
    keys: dict[int, str],
    lo: dt.datetime | None,
    hi: dt.datetime | None,
    resolution: str | None,
    masked: list[int] | None,
) -> pd.DataFrame | None:
    from . import lake  # DuckDB is needed only by who reads a lake series

    found = lake.select(source, keys, lo, hi)
    if found is None:
        return None
    rows, params = found
    bucket = f"time_bucket(INTERVAL '{RESOLUTIONS[resolution][0]}', ts)" if resolution else None
    test = f"flag IN ({', '.join(str(int(f)) for f in masked)})" if masked else "false"
    cur = lake.cursor()
    try:
        return cur.execute(_wrap(rows, bucket, bool(masked), test), params).df()
    finally:
        cur.close()


def read_series(
    series_ids: Sequence[int],
    start: When = None,
    end: When = None,
    *,
    access: Access,
    resolution: str | None = None,
    mask_flags: bool = True,
    run_id: int | None = None,
    flags: bool = False,
    conn: psycopg.Connection[Any] | None = None,
) -> pd.DataFrame:
    """The values of some series, ``start <= ts <= end``. Columns: series_id, ts, value[, min, max, n][, flag].

    ``access``: who is asking; series the caller may not see give no rows.
    ``resolution``: None for the rows as stored, ``"1h"`` or ``"1d"`` for buckets (UTC).
    ``mask_flags``: hide values whose flag masks. ``run_id``: for forecast series, this run instead
    of the latest. ``flags``: with the flag of each value; not with a resolution. ``conn``: the caller's connection, else one from the pool."""
    if resolution is not None and resolution not in RESOLUTIONS:
        raise ValueError(f"resolution must be one of {sorted(RESOLUTIONS)} or None, not {resolution!r}")
    if flags and resolution:
        raise ValueError("a mean has no flag")
    ids = sorted({int(i) for i in series_ids})
    lo, hi = _utc(start), _utc(end)
    if resolution:
        width = RESOLUTIONS[resolution][1]
        lo = _floor(lo, width) if lo else None
        hi = _floor(hi, width) + width - _US if hi else None
    frames: list[pd.DataFrame] = []
    if not ids:
        return _frame(frames, bool(resolution), flags)
    lake_keys: dict[str, dict[int, str]] = {}
    with db.use(conn) as c:
        found = c.execute(
            "SELECT r.series_id, r.key, r.backend, s.name FROM series r JOIN source s USING (source_id) "
            "WHERE r.series_id = ANY(%s) AND " + access.clause("r.access_class", "r.source_id", "r.entity_id"),
            [ids],
        ).fetchall()
        masked: list[int] | None = None
        if mask_flags:
            masked = [int(f) for (f,) in c.execute("SELECT flag_id FROM flag WHERE masks ORDER BY 1")]
        by_backend: dict[str, list[int]] = {}
        for series_id, key, backend, source in found:
            by_backend.setdefault(backend, []).append(int(series_id))
            if backend == "lake":
                lake_keys.setdefault(source, {})[int(series_id)] = key
        if by_backend.get("db"):
            frames.append(_read_db(c, by_backend["db"], lo, hi, resolution, masked))
        if by_backend.get("forecast"):
            frames.append(_read_forecast(c, by_backend["forecast"], lo, hi, resolution, run_id))
    for source, keys in sorted(lake_keys.items()):
        got = _read_lake(source, keys, lo, hi, resolution, masked)
        if got is not None:
            frames.append(got)
    return _frame(frames, bool(resolution), flags)


# ------------------------------------------------------------------ which resolution
def choose_resolution(start: When, end: When, max_points: int, spacing: dt.timedelta | None = None) -> str | None:
    """Raw (None), ``"1h"`` or ``"1d"``: the finest that keeps one series under ``max_points`` between
    ``start`` and ``end``. ``spacing``: the time between two values of the series (its period);
    unknown counts as one minute. Buckets narrower than the spacing are never chosen, and the
    coarsest is the answer when nothing fits."""
    lo, hi = _utc(start), _utc(end)
    if lo is None or hi is None or max_points <= 0:
        raise ValueError("start, end and a positive max_points are needed")
    spacing = spacing if spacing and spacing > dt.timedelta(0) else dt.timedelta(minutes=1)
    span = max(hi - lo, dt.timedelta(0))
    if span / spacing <= max_points:
        return None
    wider = [(name, width) for name, (_, width, _) in RESOLUTIONS.items() if width > spacing]
    for name, width in sorted(wider, key=lambda x: x[1]):
        if span / width <= max_points:
            return name
    return max(wider, key=lambda x: x[1])[0] if wider else None


def resolution_for(
    series_ids: Sequence[int],
    start: When,
    end: When,
    max_points: int,
    *,
    access: Access,
    conn: psycopg.Connection[Any] | None = None,
) -> str | None:
    """``choose_resolution`` for series of the registry: the spacing is the shortest of their
    periods; a series without a period counts with the mean distance of its values."""
    with db.use(conn) as c:
        rows = c.execute(
            "SELECT period, first_ts, last_ts, n_obs FROM series r WHERE series_id = ANY(%s) AND "
            + access.clause("r.access_class", "r.source_id", "r.entity_id"),
            [sorted({int(i) for i in series_ids})],
        ).fetchall()
    spacings = []
    for period, first, last, n in rows:
        if period:
            spacings.append(period)
        elif first and last and n and n > 1:
            spacings.append((last - first) / (n - 1))
    return choose_resolution(start, end, max_points, min(spacings) if spacings else None)


__all__ = ["RESOLUTIONS", "choose_resolution", "read_series", "resolution_for"]
