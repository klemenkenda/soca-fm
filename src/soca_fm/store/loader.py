"""The loader: tables of the raw files into the store, each exactly once (plan 06).

    connector -- save_frame --> data/raw/<source>/x.parquet
                     `- notice -> data/outbox/<utc>-<host>-<pid>-<n>.json
    loader (one process, a service of the scheduler): takes the notices oldest first, loads each
    table in one transaction, writes its line in the ledger (``ingest_file``) and only then moves
    the notice to ``outbox/done/<day>/``.

    python -m soca_fm.store.loader run                      the service: follow the outbox
    python -m soca_fm.store.loader backfill --source X      load what the files of X hold and the store does not
    python -m soca_fm.store.loader reconcile                nightly: files against ledger, then exact counts
    python -m soca_fm.store.loader verify --sample 200      the store against the files, series by series
    python -m soca_fm.store.loader status                   what is loaded, what waits, what failed

What holds, whatever stops in the middle:

* A table is in the store whole or not at all, and the ledger says so in the same transaction.
  The key is (path, SHA-256 of the bytes that were read): the same file twice changes nothing.
* The connectors never wait for the database. Without it the notices pile up and are loaded later.
* The latest value wins (PLAN.md O-7). Notices are loaded in the order of writing; a file that
  ``backfill`` or ``reconcile`` finds only fills what is missing when a newer file of its source
  has already been loaded for the same span of time.
* Rows without a time are left out; a missing value is kept only with a remark of the provider.
  Quality remarks become flags (``store/flags.py``), they never drop a row.

Sources of the lake (plan 07) are not loaded. Tables with ``issue_time`` are forecasts and go to
``forecast_value``, every run as issued (D-005).
"""

from __future__ import annotations

import argparse
import concurrent.futures
import contextlib
import dataclasses
import datetime as dt
import hashlib
import io
import itertools
import json
import logging
import math
import os
import random
import re
import shutil
import socket
import sys
import time
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path
from typing import Any, cast

import psycopg
import psycopg_pool
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.csv as pacsv
import pyarrow.parquet as pq

from soca_fm import registry
from soca_fm.ingest import common as ingest
from soca_fm.registry import normalise
from soca_fm.registry import series as registry_series
from soca_fm.registry import sources as registry_sources

from . import db
from .flags import MASKING, flag_of

log = logging.getLogger(__name__)
UTC = dt.UTC
Conn = psycopg.Connection[Any]

POLL_S = 5.0  # the service looks at the outbox this often
BATCH = 200  # staged polls of one source loaded in one transaction
TAKE = 2000  # notices read from the outbox in one look
KEEP_DONE_DAYS = 7  # notices of loaded files are kept this long, for a look at what happened
COPY_ROWS = 500_000  # rows per piece handed to COPY
SERIES_LAG = dt.timedelta(hours=1)  # series.last_ts may be this far behind (series_latest is exact)
SETTLE_S = 900  # reconcile: a file younger than this may still have its notice under way
MIN_FREE_GB = 100.0  # backfill and reconcile stop when the data disk has less free
MISSING_OK = 10  # reconcile: more files than this without a ledger line means the notices are lost
UNKNOWN = "not a table of the raw layout"  # nor a file of events: perhaps of a source newer than this process
_OK = ("loaded", "superseded", "skipped")  # ledger states that mean "dealt with"
_TS = pa.timestamp("us", tz="UTC")

# raw/<source>/<name>.parquet or raw/<source>/_polls/<day>/<name>.parquet: the tables the loader reads
TABLE = re.compile(r"^raw/(?P<source>[^/_][^/]*)/(?:_polls/(?P<day>\d{8})/)?(?P<name>[^/]+)\.parquet$")
# Tables that a connector announces but keeps for itself: every reading in them also comes in a table above. Each
# is named, not a whole folder: a new source that wrote only to such a place would lose its readings unseen.
WORKING = frozenset({"raw/radioaktivnost/_polls/live/latest.parquet"})  # its days: ``radioaktivnost.stage_days``
_DAY_TABLE = re.compile(r"^(?P<feed>.+)_(?P<day>\d{8})$")

# For tests: called with the name of a step ("copied", "loaded") inside the transaction of a file.
fault: Callable[[str], None] | None = None


class LoadError(Exception):
    """This file cannot be loaded as it is (not a tidy table, unreadable): a person should look."""


@dataclasses.dataclass
class LoadResult:
    path: str
    source: str
    status: str  # loaded | skipped | gone
    reason: str = ""
    sha256: str | None = None
    rows_read: int = 0
    rows_loaded: int = 0  # rows added to the store or changed in it
    rows_new: int = 0
    series_new: int = 0
    unknown_flags: dict[str, int] = dataclasses.field(default_factory=dict)
    seconds: float = 0.0


@dataclasses.dataclass(frozen=True)
class BronzeFile:
    path: str  # relative to the data directory, forward slashes
    bytes: int
    mtime: dt.datetime


# ------------------------------------------------------------------ places
def data_dir() -> Path:
    return Path(ingest.DATA_DIR)


def outbox() -> Path:
    return Path(ingest.OUTBOX_DIR)


def relative(path: Path | str) -> str:
    """A path as the ledger writes it: relative to the data directory, forward slashes."""
    p = Path(path)
    if not p.is_absolute():
        return p.as_posix()
    try:
        return p.resolve().relative_to(data_dir().resolve()).as_posix()
    except ValueError:
        return p.as_posix()


def _mtime(seconds: float) -> dt.datetime:
    """A file's time to the millisecond: the same on every reading, and through the database and back."""
    return dt.datetime.fromtimestamp(int(seconds * 1000) / 1000, UTC)


def is_lake(source: str) -> bool:
    return normalise.backend(source, {}) == "lake"


def bronze_files(source: str) -> list[BronzeFile]:
    """The tables of a source, oldest first. Staged polls only where their day table does not hold them
    yet: no table of that day, or a poll younger than it (a day may be merged before it is over)."""
    root = data_dir() / "raw" / source
    out: list[BronzeFile] = []
    tables: dict[str, float] = {}
    for p in root.glob("*.parquet"):
        st = p.stat()
        tables[p.stem] = st.st_mtime
        out.append(BronzeFile(f"raw/{source}/{p.name}", st.st_size, _mtime(st.st_mtime)))
    for p in root.glob("_polls/*/*.parquet"):
        day, feed = p.parent.name, p.stem.rsplit("_", 1)[0]
        if not re.fullmatch(r"\d{8}", day):
            continue
        try:
            st = p.stat()
        except FileNotFoundError:  # merged into its day table while we were listing
            continue
        if st.st_mtime <= tables.get(f"{feed}_{day}", float("-inf")):
            continue
        out.append(BronzeFile(f"raw/{source}/_polls/{day}/{p.name}", st.st_size, _mtime(st.st_mtime)))
    return sorted(out, key=lambda f: (f.mtime, f.path))


# ------------------------------------------------------------------ reading a file
def _instants(col: Any) -> Any:
    """A column of times as microseconds in UTC; what is finer is cut off, what is no time is missing."""
    if pa.types.is_timestamp(col.type):
        if col.type.tz is None:
            col = pc.assume_timezone(col, "UTC")
        if col.type.unit == "ns":  # pandas 3 writes nanoseconds: floor, a plain cast refuses to lose them
            col = pc.floor_temporal(col, 1, "microsecond")
        return col.cast(_TS)
    import pandas as pd

    ts = pd.to_datetime(col.to_pandas(), utc=True, errors="coerce").dt.floor("us")
    return pa.chunked_array([pa.array(ts, type=_TS)])


def _numbers(col: Any) -> Any:
    """A column of values as float64; NaN and what is no number are missing."""
    try:
        v = col.cast(pa.float64())
    except (pa.ArrowInvalid, pa.ArrowNotImplementedError):
        import pandas as pd

        v = pa.chunked_array([pa.array(pd.to_numeric(col.to_pandas(), errors="coerce"), type=pa.float64())])
    return pc.if_else(pc.is_nan(v), pa.scalar(None, pa.float64()), v)


def _encode(col: Any) -> tuple[list[Any], Any]:
    """(the distinct values, for every row the index of its value or null)."""
    enc = col.cast(pa.large_string()).combine_chunks().dictionary_encode()
    return enc.dictionary.to_pylist(), enc.indices


def _flags(source: str, col: Any) -> tuple[Any, dict[str, int]]:
    """Flag ids of a column of remarks, and the remarks nobody has a rule for with their counts."""
    texts, index = _encode(col)
    ids, unknown = [], []
    for i, text in enumerate(texts):
        flag, known = flag_of(source, text)
        ids.append(flag)
        if not known:
            unknown.append(i)
    flags = pc.fill_null(pc.take(pa.array(ids, pa.int16()), index), 0) if texts else pa.nulls(len(index), pa.int16())
    counts: dict[str, int] = {}
    if unknown:
        seen = {c["values"].as_py(): c["counts"].as_py() for c in pc.value_counts(index)}
        counts = {str(texts[i])[:80]: int(seen.get(i, 0)) for i in unknown}
    return pc.fill_null(flags, 0), counts


@dataclasses.dataclass
class Parsed:
    keys: list[str]  # the series keys of the file
    table: Any  # k (index into keys), ts, value, flag; for a forecast also issue and model
    rows_read: int
    forecast: bool
    unknown_flags: dict[str, int]


def parse(data: bytes, source: str) -> Parsed:
    """A raw table as the store wants it: times in UTC, numbers, flag ids, one row per series and instant."""
    try:
        pf = pq.ParquetFile(pa.BufferReader(data))
        names = pf.schema_arrow.names
        lacks = sorted({"series_id", "timestamp", "value"} - set(names))
        if lacks:
            raise LoadError(f"not a tidy table: no column {', '.join(lacks)}")
        wanted = ("series_id", "timestamp", "value", "quality_flag", "issue_time", "model")
        t = pf.read(columns=[c for c in wanted if c in names])
    except (pa.ArrowException, OSError) as e:
        raise LoadError(f"not readable as parquet: {type(e).__name__}: {e}") from e
    forecast = "issue_time" in names
    n = t.num_rows
    if not n:
        return Parsed([], None, 0, forecast, {})
    keys, k = _encode(t.column("series_id"))
    cols: dict[str, Any] = {"k": k, "ts": _instants(t.column("timestamp")), "value": _numbers(t.column("value"))}
    unknown: dict[str, int] = {}
    if "quality_flag" in names:
        cols["flag"], unknown = _flags(source, t.column("quality_flag"))
    else:
        cols["flag"] = pa.repeat(pa.scalar(0, pa.int16()), n)
    keep = pc.and_(pc.is_valid(cols["k"]), pc.is_valid(cols["ts"]))
    if forecast:
        cols["issue"] = _instants(t.column("issue_time"))
        model = t.column("model").cast(pa.large_string()) if "model" in names else pa.nulls(n, pa.large_string())
        cols["model"] = pc.fill_null(model, "")
        keep = pc.and_(pc.and_(keep, pc.is_valid(cols["issue"])), pc.is_valid(cols["value"]))
        unique = ["k", "ts", "issue", "model"]
    else:  # a missing value says something only with a remark
        keep = pc.and_(keep, pc.or_(pc.is_valid(cols["value"]), pc.not_equal(cols["flag"], 0)))
        unique = ["k", "ts"]
    out = pa.table(cols).filter(keep).combine_chunks()
    if out.num_rows:  # the last row of an instant wins, in the order of the file
        row = pa.array(range(out.num_rows), pa.int64())
        last = (
            out.select(unique).append_column("row", row).group_by(unique, use_threads=False).aggregate([("row", "max")])
        )
        if last.num_rows < out.num_rows:
            rows = last.column("row_max").combine_chunks()
            out = out.take(rows.take(pc.sort_indices(rows)))
    return Parsed([str(x) for x in keys], out, n, forecast, unknown)


# ------------------------------------------------------------------ into the store
_STAGE_OBS = """
CREATE TEMP TABLE IF NOT EXISTS _obs (series_id int, ts timestamptz, value float8, flag smallint)
ON COMMIT DELETE ROWS
"""
_STAGE_FC = """
CREATE TEMP TABLE IF NOT EXISTS _fc (series_id int, valid_ts timestamptz, value float8, issue_time timestamptz, model text)
ON COMMIT DELETE ROWS
"""
# One statement: the rows go in (in key order, so two loaders never wait for each other in a ring),
# and the series learn their span. A series row is wide and every poll touches thousands of them,
# so it is rewritten only for a first value, an earlier start, many new rows, or an end that has
# fallen behind by SERIES_LAG; ``reconcile`` makes the three columns exact every night.
_UPSERT = """
WITH up AS (
  INSERT INTO obs (series_id, ts, value, flag)
  SELECT series_id, ts, value, flag FROM _obs ORDER BY series_id, ts
  ON CONFLICT (series_id, ts) DO {action}
  RETURNING series_id, (xmax = 0) AS added),
n AS (SELECT series_id, count(*) FILTER (WHERE added) AS added, count(*) AS written FROM up GROUP BY 1),
span AS (SELECT series_id, min(ts) AS lo, max(ts) AS hi FROM _obs GROUP BY 1),
touched AS (
  UPDATE series s
     SET first_ts = least(s.first_ts, span.lo), last_ts = greatest(s.last_ts, span.hi),
         n_obs = coalesce(s.n_obs, 0) + coalesce(n.added, 0)
    FROM span LEFT JOIN n USING (series_id)
   WHERE s.series_id = span.series_id
     AND (s.first_ts IS NULL OR span.lo < s.first_ts OR span.hi >= s.last_ts + %(lag)s OR coalesce(n.added, 0) >= 1000)
  RETURNING 1)
SELECT coalesce(sum(added), 0)::bigint, coalesce(sum(written), 0)::bigint FROM n
"""
# A 9 that got a name later (6, 7, 8: D-199) is left to ``set_flags``: a table of many years would name all its values
# in one transaction, and the means of all series over all these years would be made again.
_OVERWRITE = """UPDATE SET value = EXCLUDED.value, flag = EXCLUDED.flag
     WHERE obs.value IS DISTINCT FROM EXCLUDED.value
        OR (obs.flag <> EXCLUDED.flag AND NOT (obs.flag = 9 AND EXCLUDED.flag IN (6, 7, 8)))"""
# The newest row with a value per series; the one before it becomes prev_*. Written only when it
# is newer than what is there, or the same instant with another value. A newest value whose flag
# hides it does not become the one before: that keeps the last one a reader may see.
_LATEST = """
INSERT INTO series_latest AS l (series_id, ts, value, flag, prev_ts, prev_value, updated_at)
SELECT series_id, ts, value, flag, prev_ts, prev_value, now() FROM (
  SELECT DISTINCT ON (series_id) series_id, ts, value, flag,
         lead(ts) OVER w AS prev_ts, lead(value) OVER w AS prev_value
    FROM _obs WHERE value IS NOT NULL
  WINDOW w AS (PARTITION BY series_id ORDER BY ts DESC)
   ORDER BY series_id, ts DESC) new
ON CONFLICT (series_id) DO UPDATE SET
  ts = EXCLUDED.ts, value = EXCLUDED.value, flag = EXCLUDED.flag, updated_at = now(),
  prev_ts = CASE WHEN EXCLUDED.ts = l.ts THEN l.prev_ts WHEN EXCLUDED.prev_ts >= l.ts THEN EXCLUDED.prev_ts
                 WHEN l.flag = ANY(%(masking)s) THEN l.prev_ts ELSE l.ts END,
  prev_value = CASE WHEN EXCLUDED.ts = l.ts THEN l.prev_value WHEN EXCLUDED.prev_ts >= l.ts THEN EXCLUDED.prev_value
                    WHEN l.flag = ANY(%(masking)s) THEN l.prev_value ELSE l.value END
WHERE EXCLUDED.ts > l.ts
   OR (EXCLUDED.ts = l.ts AND (EXCLUDED.value IS DISTINCT FROM l.value OR EXCLUDED.flag <> l.flag))
"""
# After a load with hidden values: a value before the newest that is hidden now gives way to the last
# one before it that is not, at most 30 days back; without one there is none.
_PREV_HIDDEN = """
UPDATE series_latest l SET (prev_ts, prev_value) = (
  SELECT o.ts, o.value FROM obs o
   WHERE o.series_id = l.series_id AND o.ts < l.prev_ts AND o.ts >= l.prev_ts - interval '30 days'
     AND o.value IS NOT NULL AND o.flag <> ALL(%(masking)s)
   ORDER BY o.ts DESC LIMIT 1)
WHERE l.series_id IN (SELECT series_id FROM _obs WHERE flag = ANY(%(masking)s))
  AND EXISTS (SELECT FROM obs p WHERE p.series_id = l.series_id AND p.ts = l.prev_ts AND p.flag = ANY(%(masking)s))
"""
# A value taken back (a row without one, that says so with a flag) may have been the newest: the newest is then the last
# one that is left, and a series without any has none.
_TAKEN_BACK = """
WITH gone AS (
  DELETE FROM series_latest l USING _obs n, obs o
   WHERE n.series_id = l.series_id AND n.ts = l.ts AND n.value IS NULL
     AND o.series_id = l.series_id AND o.ts = l.ts AND o.value IS NULL
  RETURNING l.series_id, l.ts)
SELECT series_id, ts FROM gone
"""
_LEFT = """
INSERT INTO series_latest (series_id, ts, value, flag, prev_ts, prev_value, updated_at)
SELECT series_id, ts, value, flag, lead(ts) OVER w, lead(value) OVER w, now()
  FROM (SELECT series_id, ts, value, flag FROM obs
         WHERE series_id = %s AND ts < %s AND value IS NOT NULL ORDER BY ts DESC LIMIT 2) o
WINDOW w AS (ORDER BY ts DESC) ORDER BY ts DESC LIMIT 1
ON CONFLICT (series_id) DO NOTHING
"""
# only what is missing: a conflict would use up a number of the smallint `model_id` at every load
_FC_MODELS = """
INSERT INTO model (name, version, kind) SELECT DISTINCT model, 'provider', 'nwp' FROM _fc f
 WHERE NOT EXISTS (SELECT FROM model m WHERE m.name = f.model AND m.version = 'provider')
ON CONFLICT (name, version) DO NOTHING
"""
_FC_RUNS = """
INSERT INTO forecast_run (model_id, issue_time, inputs)
SELECT DISTINCT m.model_id, f.issue_time, jsonb_build_object('source', %(source)s::text)
  FROM _fc f JOIN model m ON m.name = f.model AND m.version = 'provider'
ON CONFLICT (model_id, issue_time, scenario_run_id) DO NOTHING
"""
# A run's values are never touched by another run; the same run read again may correct them.
_FC_VALUES = """
INSERT INTO forecast_value AS v (run_id, series_id, valid_ts, q, value)
SELECT r.run_id, f.series_id, f.valid_ts, -1, f.value
  FROM _fc f
  JOIN model m ON m.name = f.model AND m.version = 'provider'
  JOIN forecast_run r ON r.model_id = m.model_id AND r.issue_time = f.issue_time AND r.scenario_run_id IS NULL
 ORDER BY f.series_id, f.valid_ts, r.run_id
ON CONFLICT (series_id, valid_ts, run_id, q) DO UPDATE SET value = EXCLUDED.value
  WHERE v.value IS DISTINCT FROM EXCLUDED.value
"""
_LEDGER = """
INSERT INTO ingest_file AS f (path, source_id, sha256, bytes, mtime, rows_read, rows_loaded, series_new,
                              first_ts, last_ts, status, error, host)
VALUES (%(path)s, %(source_id)s, %(sha256)s, %(bytes)s, %(mtime)s, %(rows_read)s, %(rows_loaded)s, %(series_new)s,
        %(first_ts)s, %(last_ts)s, %(status)s, %(error)s, %(host)s)
ON CONFLICT (path, sha256) DO UPDATE SET
  (bytes, mtime, rows_read, rows_loaded, series_new, first_ts, last_ts, status, error, host, loaded_at) =
  (EXCLUDED.bytes, EXCLUDED.mtime, EXCLUDED.rows_read, EXCLUDED.rows_loaded, EXCLUDED.series_new, EXCLUDED.first_ts,
   EXCLUDED.last_ts, EXCLUDED.status, EXCLUDED.error, EXCLUDED.host, now())
"""


def _copy(conn: Conn, table: str, t: Any) -> None:
    """An Arrow table into a (temporary) table of the same columns, as CSV through COPY."""
    stmt = psycopg.sql.SQL("COPY {} FROM STDIN (FORMAT csv)").format(psycopg.sql.Identifier(table))
    options = pacsv.WriteOptions(include_header=False)
    with conn.cursor() as cur, cur.copy(stmt) as copy:
        for batch in t.to_batches(max_chunksize=COPY_ROWS):
            buf = io.BytesIO()
            pacsv.write_csv(batch, buf, options)
            copy.write(buf.getvalue())


def series_ids(conn: Conn, source: str, keys: list[str]) -> tuple[dict[str, tuple[int, str]], int]:
    """{key: (series id, backend)} and how many series were registered for it just now."""
    query = "SELECT key, series_id, backend FROM series WHERE key = ANY(%s)"
    known = {k: (int(i), str(b)) for k, i, b in conn.execute(query, [keys])}
    missing = [k for k in keys if k not in known and k and "\x00" not in k]
    if not missing:
        return known, 0
    conn.execute("SELECT pg_advisory_xact_lock(%s)", [registry.LOCK])  # not while the registry is at work
    new = registry_series.ensure(conn, source, missing)
    known.update({k: (int(i), str(b)) for k, i, b in conn.execute(query, [missing])})
    return known, new


def _resolved(parsed: Parsed, ids: dict[str, tuple[int, str]]) -> Any:
    """The rows whose series this store holds, with the series id instead of the key."""
    wanted = ("db", "forecast") if parsed.forecast else ("db",)
    by_index = [ids[k][0] if k in ids and ids[k][1] in wanted else None for k in parsed.keys]
    t = parsed.table
    sid = pc.take(pa.array(by_index, pa.int32()), t.column("k"))
    t = t.drop_columns(["k"]).add_column(0, "series_id", sid)
    return t.filter(pc.is_valid(t.column("series_id")))


def _store_obs(conn: Conn, t: Any, overwrite: bool) -> tuple[int, int]:
    """(rows added, rows added or changed)."""
    conn.execute(_STAGE_OBS)
    conn.execute("TRUNCATE _obs")
    _copy(conn, "_obs", t.select(["series_id", "ts", "value", "flag"]))
    if t.num_rows > 100_000:
        conn.execute("ANALYZE _obs")
    if fault:
        fault("copied")
    # A table that reaches back into compressed chunks (a yearly archive written again) makes TimescaleDB
    # decompress what it compares; its limit of 100,000 tuples per transaction would refuse the file.
    conn.execute("SET LOCAL timescaledb.max_tuples_decompressed_per_dml_transaction = 0")
    row = conn.execute(_UPSERT.format(action=_OVERWRITE if overwrite else "NOTHING"), {"lag": SERIES_LAG}).fetchone()
    masking = {"masking": list(MASKING)}
    conn.execute(_LATEST, masking)
    if pc.any(pc.is_in(t.column("flag"), pa.array(MASKING, t.column("flag").type))).as_py():
        conn.execute(_PREV_HIDDEN, masking)
    if t.column("value").null_count:
        for series, ts in conn.execute(_TAKEN_BACK).fetchall():
            conn.execute(_LEFT, [series, ts])
    assert row is not None
    return int(row[0]), int(row[1])


def _store_forecast(conn: Conn, t: Any, source: str) -> int:
    conn.execute(_STAGE_FC)
    conn.execute("TRUNCATE _fc")
    name = t.column("model").cast(pa.string())
    model = pc.if_else(pc.equal(name, ""), source, pc.binary_join_element_wise(source, name, ":"))
    staged = pa.table(
        {
            "series_id": t.column("series_id"),
            "valid_ts": t.column("ts"),
            "value": t.column("value"),
            "issue_time": t.column("issue"),
            "model": model,
        }
    )
    _copy(conn, "_fc", staged)
    if fault:
        fault("copied")
    conn.execute(_FC_MODELS)
    conn.execute(_FC_RUNS, {"source": source})
    return int(conn.execute(_FC_VALUES).rowcount)


def _ledger(conn: Conn, source_id: int, path: str, sha256: str | None, **fields: Any) -> None:
    row = {
        "bytes": None,
        "mtime": None,
        "rows_read": None,
        "rows_loaded": None,
        "series_new": None,
        "first_ts": None,
        "last_ts": None,
        "error": None,
        **fields,
    }
    conn.execute(_LEDGER, {**row, "path": path, "source_id": source_id, "sha256": sha256, "host": socket.gethostname()})


def _supersede(conn: Conn, source: str, source_id: int, path: str, sha256: str, mtime: dt.datetime | None) -> None:
    """An older content of this file, and the staged polls a day table replaces, are history. A poll
    written after the table is not in it and stays as it is."""
    conn.execute(
        "UPDATE ingest_file SET status = 'superseded' WHERE path = %s AND sha256 IS DISTINCT FROM %s AND status = 'loaded'",
        [path, sha256],
    )
    m = TABLE.match(path)
    day = _DAY_TABLE.match(m["name"]) if m and not m["day"] else None
    if day:
        polls = f"^raw/{re.escape(source)}/_polls/{day['day']}/{re.escape(day['feed'])}_[0-9T]+\\.parquet$"
        conn.execute(
            "UPDATE ingest_file SET status = 'superseded' WHERE source_id = %s AND status = 'loaded' "
            "AND path LIKE %s AND path ~ %s AND (%s::timestamptz IS NULL OR mtime IS NULL OR mtime <= %s)",
            [source_id, f"raw/{source}/\\_polls/{day['day']}/%", polls, mtime, mtime],
        )


def _same_again(conn: Conn, path: str, sha256: str, size: int, mtime: dt.datetime) -> None:
    """A file written again with the same content: note its new time, or the night takes it for one without a notice."""
    conn.execute(
        "UPDATE ingest_file SET bytes = %s, mtime = %s WHERE path = %s AND sha256 = %s AND mtime IS DISTINCT FROM %s",
        [size, mtime, path, sha256, mtime],
    )


def _newer_loaded(conn: Conn, source_id: int, mtime: dt.datetime, lo: Any, hi: Any) -> bool:
    """Has a younger file of this source been loaded for an overlapping span of time?"""
    row = conn.execute(
        "SELECT EXISTS (SELECT FROM ingest_file WHERE source_id = %s AND status IN ('loaded', 'superseded') "
        "AND mtime > %s AND first_ts <= %s AND last_ts >= %s)",
        [source_id, mtime, hi, lo],
    ).fetchone()
    return bool(row and row[0])


def _split(t: Any, parts: int) -> list[Any]:
    """The rows by series id modulo ``parts``: no two parts ever touch the same series."""
    rest = pc.subtract(t.column("series_id"), pc.multiply(pc.divide(t.column("series_id"), parts), parts))
    return [p for p in (t.filter(pc.equal(rest, i)) for i in range(parts)) if p.num_rows]


def load_file(
    path: Path | str,
    source: str,
    *,
    conn: Conn | None = None,
    overwrite: bool | None = True,
    known_sha: str | None = None,
    workers: int = 1,
) -> LoadResult:
    """Load one raw table; safe to call again for the same file.

    ``overwrite``: True, a value that is already in the store is replaced by this file's (the rule
    for files in the order of their writing); None, only if no younger file of the source was
    loaded for the same span (files found later, out of order). ``known_sha``: the hash the notice
    carries, to skip a loaded file without reading it. ``workers`` above 1 writes a large table
    through several connections, split by series: faster, but then a crash can leave a part
    loaded without a ledger line, and the file is simply loaded again."""
    t0 = time.monotonic()
    rel = relative(path)
    full = data_dir() / rel
    res = LoadResult(rel, source, "skipped")
    m = TABLE.match(rel)
    if rel in WORKING:
        res.reason = "a working copy: its readings come in other tables"
        return res
    if not m:
        from soca_fm.events import files as event_files  # events import the store: not at the top

        if event_files.kind_of(rel) is not None:  # a raw file of events (plan 10): its own reader
            return cast(LoadResult, event_files.load_file(rel, source, conn=conn, known_sha=known_sha))
        res.reason = UNKNOWN
        return res
    if is_lake(source):
        res.reason = "a source of the lake"
        return res
    seen = "SELECT rows_read FROM ingest_file WHERE path = %s AND sha256 = %s AND status = ANY(%s)"
    with db.use(conn) as c, c.transaction():
        if known_sha and c.execute(seen, [rel, known_sha, list(_OK)]).fetchone():
            res.reason, res.sha256 = "loaded before", known_sha
            with contextlib.suppress(OSError):  # gone or replaced meanwhile: nothing to note
                st = full.stat()
                if hashlib.sha256(full.read_bytes()).hexdigest() == known_sha:
                    _same_again(c, rel, known_sha, st.st_size, _mtime(st.st_mtime))
            return res
    try:
        st = full.stat()
        data = full.read_bytes()
    except FileNotFoundError:
        res.status, res.reason = "gone", "the file is not there any more"
        return res
    res.sha256 = hashlib.sha256(data).hexdigest()
    parsed = parse(data, source)
    del data
    res.rows_read, res.unknown_flags = parsed.rows_read, parsed.unknown_flags
    mtime = _mtime(st.st_mtime)
    if workers > 1 and parsed.keys:  # the other connections must see the series this file brings
        with db.use(conn) as c, c.transaction():
            res.series_new = series_ids(c, source, parsed.keys)[1]
    with db.use(conn) as c, c.transaction():
        if c.execute(seen, [rel, res.sha256, list(_OK)]).fetchone():
            res.reason = "loaded before"
            _same_again(c, rel, res.sha256, st.st_size, mtime)
            return res
        source_id = registry_sources.ensure(c, source)
        ids, new = series_ids(c, source, parsed.keys) if parsed.keys else ({}, 0)
        res.series_new += new
        t = _resolved(parsed, ids) if parsed.table is not None else None
        lo = hi = None
        if t is not None and t.num_rows:
            span = pc.min_max(t.column("ts")).as_py()
            lo, hi = span["min"], span["max"]
            if parsed.forecast:
                res.rows_loaded = res.rows_new = _store_forecast(c, t, source)
            else:
                over = overwrite if overwrite is not None else not _newer_loaded(c, source_id, mtime, lo, hi)
                parts = _split(t, workers) if workers > 1 and t.num_rows > COPY_ROWS else []
                if len(parts) > 1:
                    res.rows_new, res.rows_loaded = _store_parts(parts, over)
                else:
                    res.rows_new, res.rows_loaded = _store_obs(c, t, over)
            res.status = "loaded"
        else:
            res.reason = "no rows for this store" if parsed.rows_read else "empty"
        _supersede(c, source, source_id, rel, res.sha256, mtime)
        _ledger(
            c,
            source_id,
            rel,
            res.sha256,
            bytes=st.st_size,
            mtime=mtime,
            rows_read=res.rows_read,
            rows_loaded=res.rows_loaded,
            series_new=res.series_new,
            first_ts=lo,
            last_ts=hi,
            status=res.status,
            error=res.reason or None,
        )
        if res.status == "loaded":
            c.execute("SELECT pg_notify('obs_loaded', %s)", [source])
            _events_of_table(c, rel, source)
        if fault:
            fault("loaded")
    res.seconds = time.monotonic() - t0
    return res


def _events_of_table(conn: Conn, rel: str, source: str) -> None:
    """Events that are read from tidy tables (ENTSO-E outages, plan 10), in a transaction of their
    own inside the file's: a table whose events cannot be read is still loaded, and a person hears of it."""
    from soca_fm.events import files as event_files

    if event_files.kind_of(rel) is None:
        return
    try:
        with conn.transaction():
            event_files.after_table(conn, rel, source)
    except Exception as e:
        if _transient(e):
            raise
        log.error("[%s] events of %s not read: %s: %s", source, rel, type(e).__name__, str(e).splitlines()[0][:300])


def _store_parts(parts: list[Any], overwrite: bool) -> tuple[int, int]:
    def one(part: Any) -> tuple[int, int]:
        with db.connect() as c:
            return _store_obs(c, part, overwrite)

    with concurrent.futures.ThreadPoolExecutor(len(parts)) as pool:
        done = list(pool.map(one, parts))
    return sum(a for a, _ in done), sum(b for _, b in done)


def save_loaded(df: Any, source: str, name: str, conn: Conn) -> LoadResult:
    """For repairs that mark the store first and then write the file: the file is replaced and loaded here, and only then
    the notice goes out. The loader finds it loaded before, and the two never load the same file side by side."""
    done: list[LoadResult] = []
    ingest.save_frame(df, source, name, ready=lambda path: done.append(load_file(path, source, conn=conn)))
    return done[0]


def record_failure(path: str, source: str, error: str, conn: Conn | None = None) -> None:
    """A file that could not be loaded gets a ledger line saying why."""
    rel = relative(path)
    try:
        sha: str | None = hashlib.sha256((data_dir() / rel).read_bytes()).hexdigest()
    except OSError:
        sha = None
    with db.use(conn) as c, c.transaction():
        if sha is None:  # no content to tell lines apart: one line per path
            c.execute("DELETE FROM ingest_file WHERE path = %s AND sha256 IS NULL", [rel])
        _ledger(c, registry_sources.ensure(c, source), rel, sha, status="failed", error=error[:1000])


# ------------------------------------------------------------------ the service: follow the outbox
@dataclasses.dataclass(frozen=True)
class Notice:
    file: Path
    path: str
    source: str
    sha256: str | None

    @property
    def poll(self) -> bool:
        return "/_polls/" in self.path


def _move(file: Path, folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    with contextlib.suppress(FileNotFoundError):
        os.replace(file, folder / file.name)


def _done(n: Notice) -> None:
    _move(n.file, outbox() / "done" / n.file.name[:8])


def pending(limit: int = TAKE) -> list[Notice]:
    """The oldest notices of the outbox (names begin with the time of writing)."""
    try:
        names = sorted(e.name for e in os.scandir(outbox()) if e.name.endswith(".json") and e.is_file())
    except FileNotFoundError:
        return []
    out = []
    for name in names[:limit]:
        file = outbox() / name
        try:
            d = json.loads(file.read_text(encoding="utf-8"))
            out.append(Notice(file, str(d["path"]), str(d["source"]), d.get("sha256")))
        except FileNotFoundError:
            continue
        except (OSError, ValueError, KeyError, TypeError) as e:
            log.error("notice %s is not readable (%s): moved to outbox/failed", name, type(e).__name__)
            _move(file, outbox() / "failed")
    return out


def batches(notices: list[Notice]) -> Iterator[list[Notice]]:
    """Notices in order; staged polls of one source go together, up to BATCH, while nothing else
    of that source lies between them."""
    taken: set[Path] = set()
    for i, n in enumerate(notices):
        if n.file in taken:
            continue
        batch = [n]
        if n.poll:
            for other in notices[i + 1 :]:
                if len(batch) >= BATCH:
                    break
                if other.source != n.source or other.file in taken:
                    continue
                if not other.poll:
                    break
                batch.append(other)
        taken.update(b.file for b in batch)
        yield batch


def _transient(e: BaseException) -> bool:
    """The database is away or busy, not the file bad: try again later, keep the notice. A limit of the
    configuration is not that: the same file meets it every time, and waiting would hold every notice behind it."""
    if isinstance(e, psycopg.errors.ConfigurationLimitExceeded):
        return False
    return isinstance(e, psycopg.OperationalError | psycopg.InterfaceError | psycopg_pool.PoolTimeout)


def process(batch: list[Notice]) -> list[LoadResult]:
    """Load the files of a batch in one transaction and put their notices away. A bad file fails
    alone: its notice goes to ``outbox/failed`` and its ledger line says why."""
    try:
        with db.connect() as conn, conn.transaction():  # the files' own transactions nest in this one
            results = [load_file(n.path, n.source, conn=conn, known_sha=n.sha256) for n in batch]
    except Exception as e:
        if _transient(e):
            raise
        if len(batch) > 1:
            return [r for n in batch for r in process([n])]
        n = batch[0]
        log.error("[%s] %s not loaded: %s: %s", n.source, n.path, type(e).__name__, str(e).splitlines()[0][:300])
        record_failure(n.path, n.source, f"{type(e).__name__}: {e}")
        _move(n.file, outbox() / "failed")
        return []
    for n, r in zip(batch, results, strict=True):
        if r.reason == UNKNOWN:
            log.warning("[%s] %s is of no kind known here: its notice waits for the next start", n.source, n.path)
            _move(n.file, outbox() / "unknown")
        else:
            _done(n)
    return results


def _again() -> int:
    """Put the notices that the last loader did not know back into the outbox: after an update this one may."""
    files = sorted((outbox() / "unknown").glob("*.json"))
    for file in files:
        _move(file, outbox())
    return len(files)


def drain() -> tuple[int, int]:
    """Load everything the outbox holds now: (files, rows added or changed). The scheduler hears
    of every round, so a long queue after an outage does not look like a loader that hangs."""
    files = rows = 0
    while True:
        notices = pending()
        if not notices:
            return files, rows
        by_source: dict[str, list[LoadResult]] = {}
        t0, before = time.monotonic(), rows
        for batch in batches(notices):
            for r in process(batch):
                by_source.setdefault(r.source, []).append(r)
        for source, rs in by_source.items():
            loaded = [r for r in rs if r.status == "loaded"]
            flags = {k: v for r in rs for k, v in r.unknown_flags.items()}
            if loaded:
                log.info(
                    "[%s] %d files: %d rows read, %d new, %d changed%s",
                    source,
                    len(loaded),
                    sum(r.rows_read for r in loaded),
                    sum(r.rows_new for r in loaded),
                    sum(r.rows_loaded - r.rows_new for r in loaded),
                    f", flags without a rule: {sorted(flags)[:5]}" if flags else "",
                )
            files += len(loaded)
            rows += sum(r.rows_loaded for r in loaded)
        log.debug("%d notices in %.1f s", len(notices), time.monotonic() - t0)
        _beat(rows - before)


def _beat(rows: int) -> None:
    """Tell the scheduler we are alive and the database answers (feed "heartbeat" of the job record)."""
    for hook in ingest.ON_WRITE:
        hook("loader", "heartbeat", "load", rows)


def _prune_done() -> None:
    limit = f"{dt.datetime.now(UTC) - dt.timedelta(days=KEEP_DONE_DAYS):%Y%m%d}"
    try:
        old = [d for d in (outbox() / "done").iterdir() if d.is_dir() and d.name < limit]
    except FileNotFoundError:
        return
    for d in old:
        shutil.rmtree(d, ignore_errors=True)


def run(once: bool = False, poll_s: float = POLL_S) -> int:
    """The service. Never gives up on the database: without it the notices wait."""
    log.info("loader started; outbox %s; %d notices tried again", outbox(), _again())
    down_since: float | None = None
    pinged = pruned = 0.0
    while True:
        try:
            files, _ = drain()
            if files:
                pinged = time.monotonic()
            elif time.monotonic() - pinged > 30:  # nothing to load: ask the database, so that silence means trouble
                with db.connect() as conn:
                    conn.execute("SELECT 1")
                pinged = time.monotonic()
                _beat(0)
            if down_since is not None:
                log.info("the database answers again after %.0f s", time.monotonic() - down_since)
                down_since = None
        except Exception as e:
            if not _transient(e):
                raise
            if down_since is None:  # expected when the database restarts: say it once, the scheduler has its own check
                down_since = time.monotonic()
                log.warning("the database does not answer (%s): notices wait in the outbox", type(e).__name__)
            if once:
                return 1
            time.sleep(min(60.0, poll_s * 3))
            continue
        if once:
            return 0
        if time.monotonic() - pruned > 3600:
            pruned = time.monotonic()
            _prune_done()
        time.sleep(poll_s)


# ------------------------------------------------------------------ backfill and reconcile
def _ledger_of(conn: Conn, source: str) -> tuple[dict[str, set[tuple[int, dt.datetime]]], set[str]]:
    """({path: the (bytes, mtime) dealt with}, paths that failed) of a source."""
    done: dict[str, set[tuple[int, dt.datetime]]] = {}
    failed: set[str] = set()
    query = "SELECT path, bytes, mtime, status FROM ingest_file f JOIN source s USING (source_id) WHERE s.name = %s"
    for path, size, mtime, status in conn.execute(query, [source]):
        if status in _OK:
            done.setdefault(path, set()).add((size, mtime))
        else:
            failed.add(path)
    return done, failed


def missing(source: str, conn: Conn | None = None) -> tuple[list[BronzeFile], set[str]]:
    """(the tables of a source that the ledger does not know as they are now, oldest first; failed paths)."""
    with db.use(conn) as c:
        done, failed = _ledger_of(c, source)
    return [f for f in bronze_files(source) if (f.bytes, f.mtime) not in done.get(f.path, ())], failed


def backfill(source: str, workers: int = 1, limit: int | None = None, min_free_gb: float = 0) -> dict[str, Any]:
    """Load every table of a source that is not in the store, oldest first, without notices."""
    if is_lake(source):
        raise SystemExit(f"{source} is a source of the lake (plan 07): nothing to load into the database")
    todo, _ = missing(source)
    out: dict[str, Any] = {"source": source, "files": len(todo), "loaded": 0, "failed": 0, "rows_read": 0, "rows": 0}
    t0 = last = time.monotonic()
    for i, f in enumerate(todo[:limit] if limit else todo):
        if min_free_gb and shutil.disk_usage(data_dir()).free < min_free_gb * 1e9:
            raise SystemExit(f"less than {min_free_gb:g} GB free on the disk of the data: stopped")
        try:
            r = load_file(f.path, source, overwrite=None, workers=workers)
        except Exception as e:
            if _transient(e):
                raise
            log.error("[%s] %s not loaded: %s: %s", source, f.path, type(e).__name__, str(e).splitlines()[0][:300])
            record_failure(f.path, source, f"{type(e).__name__}: {e}")
            out["failed"] += 1
            continue
        out["loaded"] += r.status == "loaded"
        out["rows_read"] += r.rows_read
        out["rows"] += r.rows_loaded
        for hook in ingest.ON_WRITE:
            hook(source, "backfill", "load", r.rows_loaded)
        if time.monotonic() - last > 30:
            last, dur = time.monotonic(), time.monotonic() - t0
            log.info(
                "[%s] %d of %d files, %s rows read, %.0f rows/s",
                source,
                i + 1,
                len(todo),
                f"{out['rows_read']:,}",
                out["rows_read"] / dur,
            )
    out["seconds"] = round(time.monotonic() - t0, 1)
    out["rows_per_s"] = round(out["rows_read"] / max(out["seconds"], 0.001))
    if not limit or limit >= len(todo):  # every file was tried: from now on the night keeps this source whole
        mark_backfilled(source)
    return out


_FLAGS_DIFFER = """
CREATE TEMP TABLE _flags ON COMMIT DROP AS
SELECT n.series_id, n.ts, n.value, n.flag FROM _obs n JOIN obs o USING (series_id, ts)
 WHERE o.flag <> n.flag AND o.value IS NOT DISTINCT FROM n.value
"""
# ON CONFLICT and not UPDATE ... FROM: into a compressed chunk it unpacks only the rows of these series
_FLAGS_SET = """
INSERT INTO obs AS o (series_id, ts, value, flag)
SELECT * FROM unnest(%s::int[], %s::timestamptz[], %s::float8[], %s::smallint[])
ON CONFLICT (series_id, ts) DO UPDATE SET flag = EXCLUDED.flag
 WHERE o.flag <> EXCLUDED.flag AND o.value IS NOT DISTINCT FROM EXCLUDED.value
"""
_FLAGS_LATEST = """
UPDATE series_latest l SET flag = n.flag, updated_at = now() FROM _obs n
 WHERE (l.series_id, l.ts) = (n.series_id, n.ts) AND l.flag <> n.flag AND l.value IS NOT DISTINCT FROM n.value
"""


def set_flags(path: Path | str) -> dict[str, Any]:
    """Give the values of a loaded table the flags that ``flags.py`` knows today; safe to repeat. A loaded file is
    never loaded again, so a remark that gets a flag of its own reaches the old values only this way. No value
    changes; where the store holds another value than the file, nothing is done.

    Every instant is a transaction of its own: TimescaleDB notes the first and the last instant that a transaction
    writes, and the means of all series between them are made again at night (``stale.py``)."""
    rel = relative(path)
    m = TABLE.match(rel)
    if not m or rel in WORKING:
        raise SystemExit(f"{rel} is not a table of the store")
    source = rel.split("/")[1]
    data = (data_dir() / rel).read_bytes()
    sha = hashlib.sha256(data).hexdigest()
    parsed = parse(data, source)
    if parsed.forecast or parsed.table is None or is_lake(source):
        raise SystemExit(f"{rel} holds no observations of the store")
    t0 = time.monotonic()
    with db.connect() as c:
        with c.transaction():
            if not c.execute(
                "SELECT 1 FROM ingest_file WHERE path = %s AND sha256 = %s AND status = ANY(%s)", [rel, sha, list(_OK)]
            ).fetchone():
                raise SystemExit(f"{rel} is not loaded as it is now: the loader comes first")
            ids = {
                k: (int(i), str(b))
                for k, i, b in c.execute(
                    "SELECT key, series_id, backend FROM series WHERE key = ANY(%s)", [parsed.keys]
                )
            }
            c.execute(_STAGE_OBS)
            _copy(c, "_obs", _resolved(parsed, ids).select(["series_id", "ts", "value", "flag"]))
            c.execute("ANALYZE _obs")
            c.execute(_FLAGS_DIFFER)
            rows = c.execute("SELECT ts, series_id, value, flag FROM _flags ORDER BY ts, series_id").fetchall()
            latest = c.execute(_FLAGS_LATEST).rowcount
        done = 0
        for ts, group in itertools.groupby(rows, key=lambda r: r[0]):
            part = list(group)
            with c.transaction():
                done += c.execute(
                    _FLAGS_SET,
                    [[r[1] for r in part], [ts] * len(part), [r[2] for r in part], [r[3] for r in part]],
                ).rowcount
    days = len({r[0] for r in rows})
    return {"file": rel, "values": done, "instants": days, "latest": latest, "seconds": round(time.monotonic() - t0, 1)}


def mark_backfilled(source: str, conn: Conn | None = None) -> None:
    """Write down that the history of a source has been loaded (``source.meta.loader.backfilled``,
    the time of the first complete backfill). Only then does ``reconcile`` look after the source."""
    with db.use(conn) as c, c.transaction():
        c.execute(
            "UPDATE source SET meta = jsonb_set(meta, '{loader}', jsonb_build_object('backfilled', now()::text)) "
            "WHERE source_id = %s AND NOT coalesce(meta->'loader' ? 'backfilled', false)",
            [registry_sources.ensure(c, source)],
        )


_EXACT = """
UPDATE series s SET first_ts = a.lo, last_ts = a.hi, n_obs = a.n
  FROM (SELECT o.series_id, min(o.ts) AS lo, max(o.ts) AS hi, count(*) AS n
          FROM obs o JOIN series USING (series_id) JOIN source src USING (source_id)
         WHERE src.name = %s GROUP BY 1) a
 WHERE s.series_id = a.series_id AND (s.first_ts, s.last_ts, s.n_obs) IS DISTINCT FROM (a.lo, a.hi, a.n)
"""


def exact_counts(source: str, conn: Conn | None = None) -> int:
    """first_ts, last_ts and n_obs of a source's series as the rows say; returns the series corrected."""
    with db.use(conn) as c, c.transaction():
        return int(c.execute(_EXACT, [source]).rowcount)


def backfilled_sources(conn: Conn | None = None) -> list[str]:
    """Sources whose history a ``backfill`` has loaded to the end. A source with a few files in the
    ledger does not count: the service loads every new file from the first day, and if that were
    enough, the night would start loading two hundred million rows of history by itself."""
    query = "SELECT name FROM source WHERE meta->'loader' ? 'backfilled' ORDER BY 1"
    with db.use(conn) as c:
        return [name for (name,) in c.execute(query)]


def reconcile(only: Iterable[str] | None = None, min_free_gb: float = MIN_FREE_GB) -> dict[str, Any]:
    """Files against the ledger for every source whose history is loaded (``backfilled_sources``;
    ``only`` names others at the caller's risk): load what is missing or has changed, then make
    the series' counts exact. Stops, like a backfill, when the data disk runs short. ``lost`` counts the files the notices should
    have brought (older than SETTLE_S, never tried): more than a handful means the path is broken."""
    now = dt.datetime.now(UTC)
    out: dict[str, Any] = {"sources": {}, "lost": 0, "loaded": 0, "failed": 0}
    for source in sorted(only) if only else backfilled_sources():
        if is_lake(source):
            continue
        todo, failed = missing(source)
        lost = sum(1 for f in todo if (now - f.mtime).total_seconds() > SETTLE_S and f.path not in failed)
        res = backfill(source, min_free_gb=min_free_gb) if todo else {"loaded": 0, "failed": 0, "rows": 0}
        fixed = exact_counts(source)
        out["sources"][source] = {
            "missing": len(todo),
            "lost": lost,
            "loaded": res["loaded"],
            "failed": res["failed"],
            "rows": res["rows"],
            "series_corrected": fixed,
        }
        for key in ("lost", "loaded", "failed"):
            out[key] += out["sources"][source][key]
        if todo or fixed:
            log.info("[%s] %s", source, out["sources"][source])
    return out


# ------------------------------------------------------------------ verify: the store against the files
def _bronze_series(source: str, keys: list[str]) -> dict[str, tuple[int, Any, Any, float]]:
    """{key: (rows, first, last, sum of values)} read from the files with the old reading rules:
    all tables oldest first, the last row of an instant wins."""
    import pandas as pd

    parts = []
    for f in bronze_files(source):
        try:
            names = pq.ParquetFile(data_dir() / f.path).schema_arrow.names
            cols = [c for c in ("series_id", "timestamp", "value", "quality_flag") if c in names]
            t = pq.read_table(data_dir() / f.path, columns=cols, filters=[("series_id", "in", keys)])
        except (pa.ArrowException, OSError, KeyError):
            continue
        if t.num_rows:
            parts.append(t.to_pandas())
    if not parts:
        return {}
    df = pd.concat(parts, ignore_index=True)
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True, errors="coerce").dt.floor("us")
    df["value"] = pd.to_numeric(df["value"], errors="coerce")
    flagged = df["quality_flag"].map(lambda x: flag_of(source, x)[0] != 0) if "quality_flag" in df else False
    df = df[df["timestamp"].notna() & (df["value"].notna() | flagged)]
    df = df.drop_duplicates(["series_id", "timestamp"], keep="last")
    out = {}
    for key, g in df.groupby("series_id"):
        out[str(key)] = (
            len(g),
            g["timestamp"].min().to_pydatetime(),
            g["timestamp"].max().to_pydatetime(),
            float(g["value"].sum()),
        )
    return out


def _same(a: float, b: float) -> bool:
    return a == b or (a != a and b != b) or math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-9)


def verify(sample: int = 200, only: Iterable[str] | None = None, seed: int | None = None) -> dict[str, Any]:
    """Compare random series with the files: number of rows, first, last and sum must be equal."""
    query = """
        SELECT src.name, s.key, s.series_id FROM series s JOIN source src USING (source_id)
         WHERE s.backend = 'db' AND src.name = ANY(%s) ORDER BY s.series_id"""
    stats = """
        SELECT series_id, count(*), min(ts), max(ts), coalesce(sum(value), 0) FROM obs
         WHERE series_id = ANY(%s) GROUP BY 1"""
    with db.connect() as c:
        names = sorted(only) if only else backfilled_sources(c)
        rows = c.execute(query, [names]).fetchall()
        picked = random.Random(seed).sample(rows, min(sample, len(rows)))
        in_db = {int(r[0]): r[1:] for r in c.execute(stats, [[int(r[2]) for r in picked]])}
    by_source: dict[str, list[tuple[str, int]]] = {}
    for name, key, sid in picked:
        by_source.setdefault(name, []).append((key, int(sid)))
    out: dict[str, Any] = {"series": len(picked), "sources": len(by_source), "rows": 0, "differences": []}
    for name, wanted in sorted(by_source.items()):
        bronze = _bronze_series(name, [k for k, _ in wanted])
        for key, sid in wanted:
            files = bronze.get(key, (0, None, None, 0.0))
            store = in_db.get(sid, (0, None, None, 0.0))
            out["rows"] += int(store[0])
            if (files[0], files[1], files[2]) != (store[0], store[1], store[2]) or not _same(files[3], float(store[3])):
                out["differences"].append({"source": name, "key": key, "files": files, "store": tuple(store)})
    return out


# ------------------------------------------------------------------ status
def status() -> dict[str, Any]:
    query = """
        SELECT s.name, f.status, count(*), coalesce(sum(f.rows_read), 0)::bigint, max(f.loaded_at)
          FROM ingest_file f JOIN source s USING (source_id) GROUP BY 1, 2 ORDER BY 1, 2"""
    with db.connect() as c:
        ledger = [
            {"source": n, "status": s, "files": k, "rows_read": r, "last": str(t)} for n, s, k, r, t in c.execute(query)
        ]
        failed = c.execute(
            "SELECT path, error, loaded_at FROM ingest_file WHERE status = 'failed' ORDER BY loaded_at DESC LIMIT 20"
        ).fetchall()
    try:
        waiting = sum(1 for e in os.scandir(outbox()) if e.name.endswith(".json"))
    except FileNotFoundError:
        waiting = 0
    return {
        "waiting": waiting,
        "ledger": ledger,
        "failed": [{"path": p, "error": (e or "")[:200], "at": str(t)} for p, e, t in failed],
    }


# ------------------------------------------------------------------ command line
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m soca_fm.store.loader", description=(__doc__ or "").split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("run", help="the service: load what the outbox announces")
    p.add_argument("--once", action="store_true", help="empty the outbox and stop")
    p = sub.add_parser("backfill", help="load the tables of a source that are not in the store")
    p.add_argument("--source", required=True, action="append", help="may be given several times; loaded in this order")
    p.add_argument("--workers", type=int, default=1, help="connections for one large table (at most 8)")
    p.add_argument("--limit", type=int, help="stop after this many files (to measure)")
    p.add_argument("--min-free-gb", type=float, default=MIN_FREE_GB, help="stop when the data disk has less free")
    p = sub.add_parser("flags", help="give the values of a loaded table the flags that are known today")
    p.add_argument("--file", required=True, action="append", help="as raw/drinking_water/samples.parquet")
    p = sub.add_parser("reconcile", help="files against the ledger, then exact counts")
    p.add_argument("--source", action="append")
    p = sub.add_parser("verify", help="compare random series with the files")
    p.add_argument("--sample", type=int, default=200)
    p.add_argument("--source", action="append")
    p.add_argument("--seed", type=int)
    sub.add_parser("status", help="ledger and outbox in numbers")
    a = ap.parse_args(argv)
    if not logging.getLogger().handlers:
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    try:
        if a.cmd == "run":
            return run(once=a.once)
        if a.cmd == "backfill":
            for source in a.source:
                res = backfill(source, max(1, min(8, a.workers)), a.limit, a.min_free_gb)
                log.info("[%s] backfill: %s", source, res)
                exact_counts(source)
                print(json.dumps(res))
            return 0
        if a.cmd == "flags":
            for file in a.file:
                print(json.dumps(set_flags(file)))
            return 0
        if a.cmd == "reconcile":
            rec = reconcile(a.source)
            if not a.source:  # and the raw files of events, for the kinds a backfill has reached
                from soca_fm.events import files as event_files

                rec["events"] = event_files.reconcile()
            print(json.dumps(rec, default=str))
            if rec["lost"] > MISSING_OK:
                log.error(
                    "%d files were in no notice and had to be found by comparing: the notice path is broken",
                    rec["lost"],
                )
                return 1
            return 0
        if a.cmd == "verify":
            ver = verify(a.sample, a.source, a.seed)
            for d in ver["differences"][:50]:
                print(json.dumps(d, default=str))
            print(
                f"{ver['series']} series of {ver['sources']} sources, {ver['rows']:,} rows: "
                f"{len(ver['differences'])} differences"
            )
            return 1 if ver["differences"] else 0
        print(json.dumps(status(), indent=1, default=str))
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
