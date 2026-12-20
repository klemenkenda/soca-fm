"""The lake: research corpora as sorted Parquet, read through DuckDB (plan 07, D-032).

The large sources that the twin reads rarely and the model training reads in bulk (reanalysis,
satellite statistics, national statistics, published datasets: ``registry.normalise.LAKE``) are not
loaded into the database. Their bronze files are rewritten, per source, into a few Parquet files:

    <data>/lake/<source>/current.json                 {"version": "v<stamp>"}
    <data>/lake/<source>/v<stamp>/part-NNNN.parquet   series_id int32, ts timestamp[us, UTC], value float64,
                                                      flag int16; sorted by (series_id, ts); zstd; row groups
                                                      of 64k rows; about 20 M rows a part
    <data>/lake/<source>/v<stamp>/_series.parquet     key, series_id: the registry ids this version was built with
    <data>/lake/<source>/v<stamp>/_manifest.json      version, built_at, files {name: sha256, bytes, mtime_ns},
                                                      skipped, parts [{file, rows, bytes, series_min, series_max}]

A part holds a range of series ids, so one series is in one part and its rows are contiguous: a read
opens the parts whose range holds the series and touches the row groups whose statistics do.
``series_id`` is the id of the registry: a lake belongs to the database it was built with.

    python -m soca_fm.store.lake build [--source X ...] [--if-needed | --force]
    python -m soca_fm.store.lake status
    python -m soca_fm.store.lake verify [--source X ...]     rows in the lake = deduplicated rows in bronze

A build never loads a source into memory: DuckDB stages the rows in a file under ``_cache/duckdb``
and sorts one part at a time. For a time stamp that several files give, the newest file wins, and
inside a file the last row (PLAN.md O-7, as in the loader). Bronze files that are new or changed
since the build are read on top of the parts (the "delta"), so nothing waits for a rebuild.
Nothing under ``data/raw`` is ever written. Readers use ``store.read.read_series``, not this module.

Needs the ``lake`` extra.
"""

from __future__ import annotations

import argparse
import contextlib
import dataclasses
import datetime as dt
import functools
import hashlib
import json
import logging
import os
import re
import shutil
import sys
import threading
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq

from soca_fm import config
from soca_fm.config import get_settings

from . import flags

log = logging.getLogger(__name__)

LAYOUT = 1  # of the files above; a build with another number is rebuilt
PART_ROWS = 20_000_000
ROW_GROUP = 65_536
REBUILD_SHARE = 0.10  # of the source's bytes that must have changed ...
REBUILD_AGE_S = 7 * 86400.0  # ... or the age of a build that is behind at all
GRACE_S = 900.0  # an old version is kept this long for readers that still hold it
DELTA_TTL_S = 60.0  # how long a reader trusts its list of files newer than the build
LOCK_STALE_S = 12 * 3600.0
_NAME = re.compile(r"^[a-z][a-z0-9_]*$")

# what a build needs to know about keys: {key: series_id} of those that belong in the lake
Resolver = Callable[[list[str]], dict[str, int]]


# ------------------------------------------------------------------ places
def raw_dir() -> Path:
    return get_settings().data_dir / "raw"


def lake_dir() -> Path:
    """Where the lake is: SOCA_FM_LAKE_DIR, else <data>/lake."""
    v = config.value("SOCA_FM_LAKE_DIR")
    return Path(v) if v else get_settings().data_dir / "lake"


def temp_dir() -> Path:
    """Scratch space of the builds: SOCA_FM_LAKE_TEMP, else <data>/_cache/duckdb."""
    v = config.value("SOCA_FM_LAKE_TEMP")
    return Path(v) if v else get_settings().data_dir / "_cache" / "duckdb"


def sources() -> list[str]:
    """The sources the lake holds (the list of plan 07, kept beside the registry's rules)."""
    from soca_fm.registry import normalise

    return sorted(normalise.LAKE)


def _checked(source: str) -> str:
    if not _NAME.match(source):
        raise ValueError(f"not a source name: {source!r}")
    return source


def _lit(text: str | Path) -> str:
    """A string as an SQL literal (file names and keys; never anything from a request)."""
    return "'" + str(text).replace("'", "''") + "'"


def _write_json(path: Path, obj: Any) -> None:
    """Atomically; on Windows the replace waits for a reader that has the file open."""
    tmp = path.with_name(f"{path.name}.{os.getpid()}.part")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")
    for attempt in range(20):
        try:
            tmp.replace(path)
            return
        except PermissionError:
            if attempt == 19:
                raise
            time.sleep(0.1)


# ------------------------------------------------------------------ bronze
@dataclasses.dataclass(frozen=True)
class Bronze:
    """One top-level table of a source, as it was when listed."""

    path: Path
    bytes: int
    mtime_ns: int

    @property
    def name(self) -> str:
        return self.path.name

    def same(self, entry: Mapping[str, Any] | None) -> bool:
        return bool(entry) and (entry["bytes"], entry["mtime_ns"]) == (self.bytes, self.mtime_ns)  # type: ignore[index]


def bronze_files(source: str) -> list[Bronze]:
    """The tidy tables of a source: ``raw/<source>/*.parquet``, oldest first.

    Raw payloads and grids are under ``files/``, staged polls under ``_polls/``: neither is listed."""
    out = []
    for p in (raw_dir() / _checked(source)).glob("*.parquet"):
        try:
            st = p.stat()
        except OSError:
            continue
        out.append(Bronze(p, st.st_size, st.st_mtime_ns))
    return sorted(out, key=lambda b: (b.mtime_ns, b.name))


def _shape(path: Path) -> tuple[bool, str]:
    """(has a flag column, "") of a tidy table, or (False, why it is not read)."""
    try:
        schema = pq.read_schema(path)
    except (OSError, pa.ArrowException) as e:
        return False, f"unreadable: {type(e).__name__}"
    names = set(schema.names)
    if not {"series_id", "timestamp", "value"} <= names:
        return False, "not a tidy table"
    if "issue_time" in names:
        return False, "forecast-shaped (issue_time): belongs to the backend 'forecast'"
    return "quality_flag" in names and not pa.types.is_null(schema.field("quality_flag").type), ""


@functools.lru_cache(maxsize=8192)
def _flag_sql(source: str, path: Path, bytes_: int, mtime_ns: int) -> str:
    """The id of the flag as an expression over ``f``, the text of the file's ``quality_flag``.

    The texts this file holds are asked once and put through the loader's table (``flags.flag_of``:
    it knows the sources' own codes); a text it does not know is 9, "other"."""
    cur = cursor()
    try:
        found = cur.execute(
            f"SELECT DISTINCT CAST(quality_flag AS VARCHAR) FROM read_parquet({_lit(path.as_posix())}) "
            "WHERE quality_flag IS NOT NULL"
        ).fetchall()
    finally:
        cur.close()
    known = {text: flags.flag_of(source, text)[0] for (text,) in found}
    cases = " ".join(f"WHEN f = {_lit(t)} THEN {int(i)}" for t, i in sorted(known.items()) if i != flags.OTHER)
    return f"CASE WHEN f IS NULL THEN {flags.OK} {cases} ELSE {flags.OTHER} END"


def _scan_sql(source: str, b: Bronze, has_flag: bool, order: int) -> str:
    """One bronze file as (key, ts, value, flag, ord), by the rules of the loader (plan 06, D-031):
    time stamps in UTC at microseconds, rows without a time or a key dropped, rows without a value
    (null or NaN) kept only when a flag says why. ``ord`` grows with the file's age rank and the
    row's place in the file."""
    flag = _flag_sql(source, b.path, b.bytes, b.mtime_ns) if has_flag else "0"
    f = "CAST(quality_flag AS VARCHAR)" if has_flag else "NULL"
    return f"""
        SELECT key, ts, value, CAST({flag} AS SMALLINT) AS flag, ord FROM (
          SELECT CAST(series_id AS VARCHAR) AS key, TRY_CAST("timestamp" AS TIMESTAMPTZ) AS ts,
                 CASE WHEN isnan(v) THEN NULL ELSE v END AS value, {f} AS f,
                 {order << 32} + file_row_number AS ord
          FROM (SELECT *, TRY_CAST(value AS DOUBLE) AS v FROM read_parquet({_lit(b.path.as_posix())}, file_row_number = true))
        ) WHERE ts IS NOT NULL AND key IS NOT NULL AND (value IS NOT NULL OR {flag} <> 0)"""


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while block := f.read(4 << 20):
            h.update(block)
    return h.hexdigest()


# ------------------------------------------------------------------ versions
@dataclasses.dataclass(frozen=True)
class Version:
    source: str
    dir: Path
    manifest: dict[str, Any]

    @property
    def name(self) -> str:
        return str(self.manifest["version"])

    def parts(self, ids: Sequence[int] | None = None) -> list[Path]:
        """The part files, or only those whose range of series ids holds one of ``ids``."""
        out = []
        for p in self.manifest["parts"]:
            if ids is None or any(p["series_min"] <= i <= p["series_max"] for i in ids):
                out.append(self.dir / p["file"])
        return out

    def keys(self) -> dict[str, int]:
        """{key: series_id} this version was built with."""
        t = pq.read_table(self.dir / "_series.parquet")
        return dict(zip(t.column("key").to_pylist(), t.column("series_id").to_pylist(), strict=True))


_versions: dict[str, tuple[int, Version]] = {}
_deltas: dict[str, tuple[float, str, list[tuple[Bronze, bool]]]] = {}
_cache_lock = threading.Lock()


def current(source: str) -> Version | None:
    """The version readers use, or None before the first build. Read again when a build swapped it."""
    pointer = lake_dir() / _checked(source) / "current.json"
    try:
        stamp = pointer.stat().st_mtime_ns
    except OSError:
        return None
    hit = _versions.get(str(pointer))
    if hit and hit[0] == stamp:
        return hit[1]
    try:
        name = json.loads(pointer.read_text(encoding="utf-8"))["version"]
        vdir = pointer.parent / name
        version = Version(source, vdir, json.loads((vdir / "_manifest.json").read_text(encoding="utf-8")))
    except (OSError, ValueError, KeyError) as e:
        log.warning("[%s] the lake's current version cannot be read: %s", source, e)
        return None
    with _cache_lock:
        _versions[str(pointer)] = (stamp, version)
    return version


def delta(source: str, version: Version | None) -> list[tuple[Bronze, bool]]:
    """Bronze files that the version does not hold as they are now: (file, has a flag column), oldest first.

    By size and time only (no hashing: this is asked on reads), and remembered for a minute."""
    now = time.monotonic()
    name = version.name if version else ""
    hit = _deltas.get(str(lake_dir() / source))
    if hit and hit[1] == name and now - hit[0] < DELTA_TTL_S:
        return hit[2]
    built = version.manifest["files"] if version else {}
    skipped = version.manifest.get("skipped", {}) if version else {}
    out = []
    for b in bronze_files(source):
        if b.same(built.get(b.name)) or b.same(skipped.get(b.name)):
            continue
        has_flag, why = _shape(b.path)
        if not why:
            out.append((b, has_flag))
    with _cache_lock:
        _deltas[str(lake_dir() / source)] = (now, name, out)
    return out


def forget() -> None:
    """Drop what this process remembers about versions and deltas (tests; after a build in-process)."""
    with _cache_lock:
        _versions.clear()
        _deltas.clear()
    _flag_sql.cache_clear()


# ------------------------------------------------------------------ reading
_con: duckdb.DuckDBPyConnection | None = None
_con_lock = threading.Lock()


def _settings(con: duckdb.DuckDBPyConnection, memory: str, temp: Path | None = None) -> None:
    con.execute("SET GLOBAL TimeZone = 'UTC'")  # buckets and casts must not depend on the machine
    con.execute(f"SET GLOBAL memory_limit = {_lit(memory)}")
    con.execute(f"SET GLOBAL threads = {int(config.value('SOCA_FM_LAKE_THREADS', '4'))}")
    if temp is not None:
        con.execute(f"SET GLOBAL temp_directory = {_lit(temp.as_posix())}")


def connection() -> duckdb.DuckDBPyConnection:
    """The DuckDB of this process: in memory, holding nothing but settings and the views of ``views``."""
    global _con
    with _con_lock:
        if _con is None:
            con = duckdb.connect(":memory:")
            _settings(con, config.value("SOCA_FM_LAKE_READ_MEMORY", "4GB"))
            con.execute("SET GLOBAL parquet_metadata_cache = true")  # footers of the parts are read once
            _con = con
        return _con


def cursor() -> duckdb.DuckDBPyConnection:
    """A cursor of the process's connection: one per thread, safe beside the others."""
    return connection().cursor()


def close() -> None:
    global _con
    with _con_lock:
        if _con is not None:
            _con.close()
            _con = None
    forget()


def views() -> list[str]:
    """Register ``lake_<source>`` (the parts of the current version) for every built source and
    return the names. For looking around and for bulk reads; they do not include the delta."""
    out = []
    with _cursor() as cur:
        for source in sources():
            version = current(source)
            if version is None or not version.manifest["parts"]:
                continue
            files = ", ".join(_lit(p.as_posix()) for p in version.parts())
            cur.execute(f"CREATE OR REPLACE VIEW lake_{source} AS SELECT * FROM read_parquet([{files}])")
            out.append(f"lake_{source}")
    return out


@contextlib.contextmanager
def _cursor() -> Iterator[duckdb.DuckDBPyConnection]:
    cur = cursor()
    try:
        yield cur
    finally:
        cur.close()


def select(
    source: str, keys: Mapping[int, str], start: dt.datetime | None = None, end: dt.datetime | None = None
) -> tuple[str, list[Any]] | None:
    """SQL (DuckDB) and its parameters for the rows (series_id, ts, value, flag) of some series of
    one source, ``start <= ts <= end``: the parts, and on top of them the files newer than the build.
    ``keys``: {series_id: key}. None when there is nothing to read."""
    version = current(source)
    ids = sorted(int(i) for i in keys)
    if not ids:
        return None
    params: list[Any] = []

    def window(column: str) -> str:
        out = ""
        if start is not None:
            out += f" AND {column} >= ?"
            params.append(start)
        if end is not None:
            out += f" AND {column} <= ?"
            params.append(end)
        return out

    selects = []
    parts = version.parts(ids) if version else []
    if parts:
        files = ", ".join(_lit(p.as_posix()) for p in parts)
        if len(ids) <= 1000:
            wanted = f"series_id IN ({', '.join(map(str, ids))})"
        else:
            wanted = "series_id IN (SELECT unnest(?::INTEGER[]))"
            params.append(ids)
        selects.append(
            f"SELECT series_id, ts, value, flag, -1 AS ord FROM read_parquet([{files}]) WHERE {wanted}{window('ts')}"
        )
    newer = delta(source, version)
    if newer:
        if version is None:
            log.warning("[%s] is not built yet: reading %d bronze files directly", source, len(newer))
        scans = " UNION ALL ".join(_scan_sql(source, b, has_flag, n) for n, (b, has_flag) in enumerate(newer))
        params += [[keys[i] for i in ids], ids]
        selects.append(
            "SELECT k.series_id, d.ts, d.value, d.flag, d.ord "
            "FROM (SELECT unnest(?::VARCHAR[]) AS key, unnest(?::INTEGER[]) AS series_id) k "
            f"JOIN ({scans}) d ON d.key = k.key WHERE true{window('d.ts')}"
        )
    if not selects:
        return None
    if not newer:
        return f"SELECT series_id, ts, value, flag FROM ({selects[0]})", params
    return (
        f"SELECT series_id, ts, value, flag FROM ({' UNION ALL '.join(selects)}) "
        "QUALIFY row_number() OVER (PARTITION BY series_id, ts ORDER BY ord DESC) = 1",
        params,
    )


# ------------------------------------------------------------------ building
def registry_resolver(source: str, conn: Any = None) -> Resolver:
    """Keys -> ids from the registry; keys nobody described are registered first (``series.ensure``).
    Series that the registry gives to another backend (forecasts) are left out."""
    from soca_fm.registry import series
    from soca_fm.store import db

    def resolve(keys: list[str]) -> dict[str, int]:
        with db.use(conn) as c:
            added = series.ensure(c, source, keys)
            if added:
                log.info("[%s] %d series registered from data (to review)", source, added)
            rows = c.execute("SELECT key, series_id, backend FROM series WHERE key = ANY(%s)", [keys]).fetchall()
        return {k: int(i) for k, i, backend in rows if backend == "lake"}

    return resolve


def _stage(
    con: duckdb.DuckDBPyConnection,
    source: str,
    files: Sequence[tuple[Bronze, bool]],
    resolve: Resolver,
    skipped: dict[str, Any],
) -> tuple[int, int]:
    """Fill ``staged`` (series_id, ts, value, flag, ord) and ``ids`` (key, series_id) from the files,
    one at a time. Returns (rows in the files, rows staged). A file DuckDB cannot read is skipped."""
    con.execute("CREATE TABLE ids (key VARCHAR PRIMARY KEY, series_id INTEGER)")
    con.execute("CREATE TABLE staged (series_id INTEGER, ts TIMESTAMPTZ, value DOUBLE, flag SMALLINT, ord BIGINT)")
    asked: set[str] = set()
    rows_read = rows_staged = 0
    for order, (b, has_flag) in enumerate(files):
        try:
            found = con.execute(
                f"SELECT DISTINCT CAST(series_id AS VARCHAR) FROM read_parquet({_lit(b.path.as_posix())}) "
                "WHERE series_id IS NOT NULL"
            ).fetchall()
            new = sorted({k for (k,) in found} - asked)
            if new:
                asked.update(new)
                known = resolve(new)
                if known:
                    con.execute(
                        "INSERT INTO ids SELECT unnest(?::VARCHAR[]), unnest(?::INTEGER[])",
                        [list(known), list(known.values())],
                    )
            n = con.execute(
                "INSERT INTO staged SELECT i.series_id, s.ts, s.value, s.flag, s.ord "
                f"FROM ({_scan_sql(source, b, has_flag, order)}) s JOIN ids i ON i.key = s.key"
            ).fetchone()
            rows_read += int(pq.read_metadata(b.path).num_rows)
        except (duckdb.Error, OSError, pa.ArrowException) as e:
            log.warning("[%s] skipped: %s", b.name, e)
            skipped[b.name] = {"bytes": b.bytes, "mtime_ns": b.mtime_ns, "why": f"unreadable: {type(e).__name__}"}
            continue
        rows_staged += int(n[0]) if n else 0
    return rows_read, rows_staged


def _ranges(counts: Sequence[tuple[int, int]], target: int) -> list[tuple[int, int]]:
    """Series ids (sorted, with their row counts) cut into ranges of about ``target`` rows."""
    out: list[tuple[int, int]] = []
    first, rows = None, 0
    for series_id, n in counts:
        if first is None:
            first = series_id
        rows += n
        if rows >= target:
            out.append((first, series_id))
            first, rows = None, 0
    if first is not None:
        out.append((first, counts[-1][0]))
    return out


@contextlib.contextmanager
def _stage_db(source: str, tag: str) -> Iterator[duckdb.DuckDBPyConnection]:
    """A DuckDB in a folder of its own under the scratch space, removed afterwards."""
    work = temp_dir() / f"{source}-{tag}-{os.getpid()}"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    con = duckdb.connect(str(work / "stage.duckdb"))
    try:
        _settings(con, config.value("SOCA_FM_LAKE_MEMORY", "16GB"), work / "tmp")
        yield con
    finally:
        con.close()
        shutil.rmtree(work, ignore_errors=True)


@contextlib.contextmanager
def _lock(source: str) -> Iterator[None]:
    """One build of a source at a time, also between processes."""
    path = lake_dir() / source / ".building"
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        owner = path.read_text(encoding="utf-8")
        age = time.time() - path.stat().st_mtime
    except FileNotFoundError:
        owner, age = "", 0.0
    if owner:
        from soca_fm.jobs.common import born  # is that process still there?

        pid = int(owner.split()[1]) if owner.split()[1:2] and owner.split()[1].isdigit() else None
        if age < LOCK_STALE_S and born(pid) is not None:
            raise RuntimeError(f"a build of {source} is running ({owner}): {path}")
        log.warning("[%s] the build with %s left its lock behind: taken over", source, owner)
        path.unlink(missing_ok=True)
    try:
        with open(path, "x", encoding="utf-8") as f:
            f.write(f"pid {os.getpid()}")
    except FileExistsError:
        raise RuntimeError(f"a build of {source} has just started: {path}") from None
    try:
        yield
    finally:
        path.unlink(missing_ok=True)


def _classify(source: str) -> tuple[list[tuple[Bronze, bool]], dict[str, Any]]:
    files, skipped = [], {}
    for b in bronze_files(source):
        has_flag, why = _shape(b.path)
        if why:
            skipped[b.name] = {"bytes": b.bytes, "mtime_ns": b.mtime_ns, "why": why}
            log.warning("[%s] %s is left out: %s", source, b.name, why)
        else:
            files.append((b, has_flag))
    return files, skipped


def build(source: str, *, resolve: Resolver | None = None, conn: Any = None) -> dict[str, Any] | None:
    """Rewrite one source into a new version and make it current. Returns its manifest, or None
    when the source has no tidy table.

    ``resolve``: where ids come from; by default the registry (``conn`` or the pool), which then
    also gets first_ts, last_ts and n_obs of every series built."""
    _checked(source)
    use_registry = resolve is None
    resolve = resolve or registry_resolver(source, conn)
    t0 = time.time()
    with _lock(source):
        files, skipped = _classify(source)
        if not files:
            log.info("[%s] no tidy tables: nothing to build", source)
            return None
        stamp = time.strftime("%Y%m%dT%H%M%S", time.gmtime())
        home = lake_dir() / source
        while (home / f"v{stamp}").exists():  # two builds within one second
            stamp += "x"
        tmp = home / f"v{stamp}.tmp"
        shutil.rmtree(tmp, ignore_errors=True)
        tmp.mkdir(parents=True)
        with ThreadPoolExecutor(4) as pool:  # hashing releases the lock of the interpreter
            hashes = list(pool.map(lambda fb: _sha256(fb[0].path), files))
        with _stage_db(source, "build") as con:
            rows_read, rows_staged = _stage(con, source, files, resolve, skipped)
            counts = con.execute("SELECT series_id, count(*) FROM staged GROUP BY 1 ORDER BY 1").fetchall()
            parts: list[dict[str, Any]] = []
            for n, (lo, hi) in enumerate(_ranges(counts, PART_ROWS)):
                name = f"part-{n:04d}.parquet"
                con.execute(
                    f"""
                    COPY (SELECT series_id, ts, value, flag FROM staged WHERE series_id BETWEEN {int(lo)} AND {int(hi)}
                          QUALIFY row_number() OVER (PARTITION BY series_id, ts ORDER BY ord DESC) = 1
                          ORDER BY series_id, ts)
                    TO {_lit((tmp / name).as_posix())} (FORMAT parquet, COMPRESSION zstd, ROW_GROUP_SIZE {ROW_GROUP})
                    """
                )
                meta = pq.read_metadata(tmp / name)
                parts.append(
                    {
                        "file": name,
                        "rows": int(meta.num_rows),
                        "bytes": (tmp / name).stat().st_size,
                        "series_min": int(lo),
                        "series_max": int(hi),
                    }
                )
            con.execute(
                "COPY (SELECT key, series_id FROM ids WHERE series_id IN (SELECT DISTINCT series_id FROM staged) "
                f"ORDER BY series_id) TO {_lit((tmp / '_series.parquet').as_posix())} (FORMAT parquet)"
            )
            stats: list[tuple[Any, ...]] = []
            if parts:
                listed = ", ".join(_lit((tmp / p["file"]).as_posix()) for p in parts)
                stats = con.execute(
                    f"SELECT series_id, min(ts), max(ts), count(*) FROM read_parquet([{listed}]) GROUP BY 1 ORDER BY 1"
                ).fetchall()
        manifest: dict[str, Any] = {
            "layout": LAYOUT,
            "source": source,
            "version": f"v{stamp}",
            "built_at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
            "seconds": round(time.time() - t0, 1),
            "duckdb": duckdb.__version__,
            "rows": sum(p["rows"] for p in parts),
            "series": len(stats),
            "rows_read": rows_read,  # in the files; the difference to "rows": other backends, no time or value, duplicates
            "rows_staged": rows_staged,  # of lake series, before duplicates are removed
            "files": {
                b.name: {"sha256": h, "bytes": b.bytes, "mtime_ns": b.mtime_ns}
                for (b, _), h in zip(files, hashes, strict=True)
                if b.name not in skipped
            },
            "skipped": skipped,
            "parts": parts,
        }
        _write_json(tmp / "_manifest.json", manifest)
        final = home / f"v{stamp}"
        tmp.rename(final)
        _write_json(home / "current.json", {"version": final.name})
        forget()
        _cleanup(source, final.name)
    if use_registry and stats:
        _record_stats(stats, conn)
    log.info(
        "[%s] %s rows of %d series from %d files -> %d parts, %.0f MB, in %.0f s",
        source,
        f"{manifest['rows']:,}",
        len(stats),
        len(manifest["files"]),
        len(parts),
        sum(p["bytes"] for p in parts) / 1e6,
        time.time() - t0,
    )
    return manifest


def _cleanup(source: str, keep: str) -> None:
    """Remove versions that no reader can still hold, and what a build that died left behind."""
    now = time.time()
    for d in (lake_dir() / source).glob("v*"):
        if not d.is_dir() or d.name == keep:
            continue
        try:
            age = now - d.stat().st_mtime
        except OSError:
            continue
        if age > (LOCK_STALE_S if d.name.endswith(".tmp") else GRACE_S):
            shutil.rmtree(d, ignore_errors=True)  # a reader that still has a part open: next time


def _record_stats(stats: Sequence[tuple[Any, ...]], conn: Any = None) -> int:
    """first_ts, last_ts and n_obs of the lake series, as the parts have them (for ``db`` series the
    loader keeps these). Returns the number of rows changed."""
    from soca_fm.store import db

    with db.use(conn) as c:
        c.execute(
            "CREATE TEMP TABLE _lake_stats (series_id int PRIMARY KEY, first_ts timestamptz, last_ts timestamptz, "
            "n_obs bigint) ON COMMIT DROP"
        )
        db.copy_rows(c, "_lake_stats", ["series_id", "first_ts", "last_ts", "n_obs"], stats)
        n = c.execute(
            """
            UPDATE series s SET first_ts = t.first_ts, last_ts = t.last_ts, n_obs = t.n_obs
              FROM _lake_stats t
             WHERE s.series_id = t.series_id AND s.backend = 'lake'
               AND (s.first_ts, s.last_ts, s.n_obs) IS DISTINCT FROM (t.first_ts, t.last_ts, t.n_obs)
            """
        ).rowcount
        c.execute("DROP TABLE _lake_stats")
    return int(n)


def build_reason(source: str, *, conn: Any = None, registry: bool = False, now: float | None = None) -> str | None:
    """Why the source should be built now, or None.

    A build rewrites the whole source (820 M rows for the largest) and new files are read on top of
    the parts anyway. So: never built; or the files differ from the manifest and more than a tenth
    of the bytes changed, or the build is older than a week. A download campaign in progress does
    not rebuild the source every day; run ``build --force`` when it is finished.
    With ``registry``: also when a key of the build has another id in the registry now."""
    files, _ = _classify_quietly(source)
    if not files:
        return None
    version = current(source)
    if version is None:
        return "never built"
    man = version.manifest
    if man.get("layout") != LAYOUT:
        return "the layout changed"
    if registry and _ids_differ(version, conn):
        return "the registry gives other ids than the build has"
    changed = 0
    for b in files:
        entry = man["files"].get(b.name)
        if b.same(entry):
            continue
        if entry and entry["bytes"] == b.bytes and entry["sha256"] == _sha256(b.path):
            continue  # touched, not changed
        changed += b.bytes
    names = {b.name for b in files}
    changed += sum(e["bytes"] for name, e in man["files"].items() if name not in names)
    if not changed:
        return None
    share = changed / max(1, sum(b.bytes for b in files))
    if share > REBUILD_SHARE:
        return f"{share:.0%} of the bytes changed"
    built = dt.datetime.fromisoformat(man["built_at"]).timestamp()
    if (now if now is not None else time.time()) - built > REBUILD_AGE_S:
        return f"files changed and the build is older than {REBUILD_AGE_S / 86400:.0f} days"
    return None


def needs_build(source: str, **kw: Any) -> bool:
    return build_reason(source, **kw) is not None


def _classify_quietly(source: str) -> tuple[list[Bronze], dict[str, Any]]:
    """As ``_classify``, but what an earlier build left out for a reason that still holds is not looked at again."""
    version = current(source)
    skipped = version.manifest.get("skipped", {}) if version else {}
    files = []
    for b in bronze_files(source):
        if b.same(skipped.get(b.name)):
            continue
        if (version and b.name in version.manifest["files"]) or not _shape(b.path)[1]:
            files.append(b)
    return files, skipped


def _ids_differ(version: Version, conn: Any = None) -> bool:
    from soca_fm.store import db

    built = version.keys()
    with db.use(conn) as c:
        rows = c.execute(
            "SELECT key, series_id FROM series WHERE key = ANY(%s) AND backend = 'lake'", [list(built)]
        ).fetchall()
    return {k: int(i) for k, i in rows} != built


def verify(source: str) -> dict[str, Any]:
    """Acceptance check: the rows of the current version against the bronze files it was built from,
    deduplicated on (series, time) and counted on their own."""
    version = current(source)
    if version is None:
        return {"source": source, "built": False}
    man, keys = version.manifest, version.keys()
    files, moved = [], []
    for b in bronze_files(source):
        if b.same(man["files"].get(b.name)):
            files.append((b, _shape(b.path)[0]))
        elif b.name in man["files"]:
            moved.append(b.name)
    with _stage_db(source, "verify") as con:
        _stage(con, source, files, lambda ks: {k: keys[k] for k in ks if k in keys}, {})
        row = con.execute("SELECT count(*) FROM (SELECT 1 FROM staged GROUP BY series_id, ts)").fetchone()
    bronze = int(row[0]) if row else 0
    lake = sum(int(pq.read_metadata(p).num_rows) for p in version.parts())
    return {
        "source": source,
        "built": True,
        "version": version.name,
        "lake_rows": lake,
        "bronze_rows": bronze,
        "equal": lake == bronze and not moved,
        "changed_since_build": moved,
    }


# ------------------------------------------------------------------ command line
def _low_priority() -> None:
    """Builds must not compete with the pollers and the site."""
    try:
        if sys.platform == "win32":
            import ctypes

            k = ctypes.windll.kernel32
            k.GetCurrentProcess.restype = ctypes.c_void_p
            k.SetPriorityClass.argtypes = [ctypes.c_void_p, ctypes.c_uint]
            k.SetPriorityClass(k.GetCurrentProcess(), 0x4000)  # BELOW_NORMAL_PRIORITY_CLASS
        else:
            os.nice(10)
    except (OSError, AttributeError) as e:
        log.warning("could not lower the priority: %s", e)


def status() -> list[dict[str, Any]]:
    out = []
    for source in sources():
        version = current(source)
        row: dict[str, Any] = {"source": source, "bronze_files": len(bronze_files(source))}
        if version:
            man = version.manifest
            row.update(
                version=version.name,
                built_at=man["built_at"],
                rows=man["rows"],
                series=man["series"],
                parts=len(man["parts"]),
                mb=round(sum(p["bytes"] for p in man["parts"]) / 1e6, 1),
                seconds=man["seconds"],
                skipped=len(man.get("skipped", {})),
            )
        row["delta_files"] = len(delta(source, version))
        row["build"] = build_reason(source) or ""
        out.append(row)
    return out


def _print(rows: list[dict[str, Any]], columns: Sequence[str]) -> None:
    def text(v: Any) -> str:
        return "" if v is None else f"{v:,}" if isinstance(v, int) and not isinstance(v, bool) else str(v)

    cells = [[text(r.get(c)) for c in columns] for r in rows]
    width = [max(len(c), *(len(r[i]) for r in cells)) if cells else len(c) for i, c in enumerate(columns)]
    for line in [list(columns), *cells]:
        sys.stdout.write("  ".join(v.ljust(w) for v, w in zip(line, width, strict=True)).rstrip() + "\n")


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m soca_fm.store.lake", description="The lake of research corpora.")
    sub = ap.add_subparsers(dest="command", required=True)
    b = sub.add_parser("build", help="rewrite sources into sorted parts")
    b.add_argument("--source", action="append", help="one source (repeatable); default: all lake sources")
    b.add_argument(
        "--if-needed", action="store_true", help="only sources whose files changed enough (see build_reason)"
    )
    b.add_argument("--force", action="store_true", help="build although little changed, e.g. after a download campaign")
    sub.add_parser("status", help="what is built, what waits")
    v = sub.add_parser("verify", help="count the lake's rows against the deduplicated bronze rows")
    v.add_argument("--source", action="append")
    a = ap.parse_args(argv)
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)-7s %(name)s: %(message)s", datefmt="%H:%M:%S"
    )
    if a.command == "status":
        _print(
            status(),
            (
                "source",
                "version",
                "built_at",
                "rows",
                "series",
                "parts",
                "mb",
                "seconds",
                "bronze_files",
                "delta_files",
                "skipped",
                "build",
            ),
        )
        return 0
    chosen = [_checked(s) for s in (a.source or sources())]
    if a.command == "verify":
        results = [verify(s) for s in chosen]
        _print(results, ("source", "version", "lake_rows", "bronze_rows", "equal", "changed_since_build"))
        return 0 if all(r.get("equal", True) for r in results) else 1
    from soca_fm.store import db

    if not db.fetch_df("SELECT 1 FROM series LIMIT 1").shape[0]:
        log.error("the registry is empty: the lake takes its series ids from it (python -m soca_fm.registry sync)")
        return 1
    _low_priority()
    failed = 0
    for source in chosen:
        try:
            reason = "forced" if a.force or not a.if_needed else build_reason(source, registry=True)
            if reason is None:
                continue
            log.info("[%s] building: %s", source, reason)
            build(source)
        except Exception:  # one source must not stop the others; the scheduler counts the error
            log.exception("[%s] build failed", source)
            failed += 1
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
