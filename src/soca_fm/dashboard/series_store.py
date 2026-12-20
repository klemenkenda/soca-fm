"""Series store: a read-optimised copy of the archive for the sensor explorer.

The raw archive is laid out the way data arrives (per year, per chunk, per day…), so
one series can be spread over hundreds of files (GEE ~290, ECMWF ~390) or hidden in a
huge unsorted file (CDS). The store rewrites each source into a few Parquet files
sorted by (series_id, timestamp) in small row groups, plus a manifest:

    data/dashboard/series_store/<source>/current.json          {"version": "v<stamp>"}
    data/dashboard/series_store/<source>/v<stamp>/part-NN.parquet
    data/dashboard/series_store/<source>/v<stamp>/manifest.pkl
        files : {raw path: (size, mtime)}   archive files included in this build
        series: {series_id: (part, rg_first, rg_last, tmin, tmax, last_t, last_v, n)}

Reading one series = reading 1–2 row groups. Raw files that are new or changed since
the build (and poller snapshots in _polls/) are read directly on top ("delta"), so
new data shows immediately; duplicates resolve in favour of the delta.

The raw archive is never modified. Build:  python -m soca_fm.dashboard.series_store
[--sources a,b] [--if-needed]. The dashboard starts it in the background (low priority)
when a source has accumulated new files.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import pickle
import shutil
import time
import zlib
from pathlib import Path

import numpy as np

from . import plainpickle
from ..ingest.common import DATA_DIR

RAW = DATA_DIR / "raw"
STORE = DATA_DIR / "dashboard" / "series_store"
ROW_GROUP = 32_768
BUCKET_ROWS = 25_000_000
log = logging.getLogger(__name__)


def archive_files(source: str) -> dict[str, tuple[int, float]]:
    """Top-level archive tables of a source (staged _polls are always delta)."""
    out = {}
    for p in sorted((RAW / source).glob("*.parquet")):
        try:
            st = p.stat()
            out[str(p)] = (st.st_size, st.st_mtime)
        except OSError:
            pass
    return out


# ---------------------------------------------------------------------------- build
def _normalise(t):
    """-> pyarrow table (series_id string, timestamp us UTC, value float64)."""
    import pyarrow as pa
    import pyarrow.compute as pc
    sid = t.column("series_id").cast(pa.string())
    ts = t.column("timestamp")
    if pa.types.is_timestamp(ts.type):
        if ts.type.tz is None:
            ts = pc.assume_timezone(ts, "UTC")
        ts = ts.cast(pa.timestamp("us", tz="UTC"), safe=False)   # nanoseconds are cut off, not an error
    else:
        import pandas as pd
        ts = pa.array(pd.to_datetime(ts.to_pandas(), utc=True, errors="coerce"), type=pa.timestamp("us", tz="UTC"))
    v = t.column("value")
    try:
        v = v.cast(pa.float64())
    except Exception:
        import pandas as pd
        v = pa.array(pd.to_numeric(v.to_pandas(), errors="coerce"), type=pa.float64())
    if "quality_flag" in t.column_names:   # flagged invalid (EEA validity -1/-99) -> missing for display
        bad = pc.starts_with(t.column("quality_flag").cast(pa.string()), "-")
        v = pc.if_else(pc.fill_null(bad, False), pa.scalar(None, pa.float64()), v)
    out = pa.table({"series_id": sid, "timestamp": ts, "value": v})
    return out.filter(pc.is_valid(out.column("timestamp")))


def build(source: str) -> dict | None:
    import pyarrow as pa
    import pyarrow.compute as pc
    import pyarrow.parquet as pq
    files = archive_files(source)
    if not files:
        return None
    t0 = time.time()
    total = 0
    for p in files:
        try:
            total += pq.ParquetFile(p).metadata.num_rows
        except Exception:
            pass
    nb = max(1, -(-total // BUCKET_ROWS))
    buckets: list[list] = [[] for _ in range(nb)]
    used = {}
    # oldest file first: for duplicate (series, timestamp) the newest file's row ends last
    for p in sorted(files, key=lambda p: files[p][1]):
        try:
            cols = ["series_id", "timestamp", "value"]
            if "quality_flag" in pq.ParquetFile(p).schema_arrow.names:
                cols.append("quality_flag")
            t = pq.read_table(p, columns=cols)
        except Exception as e:   # being written / not a tidy table
            log.warning("%s: skip %s (%s)", source, Path(p).name, e)
            continue
        used[p] = files[p]
        if not t.num_rows:
            continue
        t = _normalise(t)
        if nb == 1:
            buckets[0].append(t)
            continue
        enc = t.column("series_id").combine_chunks().dictionary_encode()
        bmap = np.array([zlib.crc32(s.encode()) % nb for s in enc.dictionary.to_pylist()], dtype=np.int32)
        rb = bmap[enc.indices.to_numpy(zero_copy_only=False)]
        for b in np.unique(rb):
            buckets[b].append(t.filter(pa.array(rb == b)))
    version = "v" + time.strftime("%Y%m%dT%H%M%S")
    vdir = STORE / source / version
    vdir.mkdir(parents=True, exist_ok=True)
    series = {}
    rows = 0
    for b, parts in enumerate(buckets):
        if not parts:
            continue
        t = pa.concat_tables(parts).combine_chunks()
        buckets[b] = None
        # stable sort: equal (series, timestamp) keep file order (newest last)
        t = t.take(pc.sort_indices(t, [("series_id", "ascending"), ("timestamp", "ascending")]))
        name = f"part-{b:02d}.parquet"
        pq.write_table(t, vdir / name, row_group_size=ROW_GROUP, compression="zstd")
        enc = t.column("series_id").combine_chunks().dictionary_encode()
        idx = enc.indices.to_numpy(zero_copy_only=False)
        names = enc.dictionary.to_pylist()
        ts = t.column("timestamp").combine_chunks().cast("int64").to_numpy(zero_copy_only=False)
        val = t.column("value").combine_chunks().to_numpy(zero_copy_only=False)
        starts = np.concatenate([[0], np.flatnonzero(np.diff(idx)) + 1])
        ends = np.concatenate([starts[1:], [len(idx)]])
        for s, e in zip(starts.tolist(), ends.tolist()):
            j = e - 1
            while j >= s and val[j] != val[j]:   # latest non-missing value
                j -= 1
            series[names[idx[s]]] = (name, s // ROW_GROUP, (e - 1) // ROW_GROUP, int(ts[s]), int(ts[e - 1]),
                                     int(ts[j]) if j >= s else None, float(val[j]) if j >= s else None, e - s)
        rows += t.num_rows
        del t
    man = {"version": version, "built": time.time(), "files": used, "series": series, "rows": rows}
    (vdir / "manifest.pkl").write_bytes(pickle.dumps(man, protocol=pickle.HIGHEST_PROTOCOL))
    tmp = STORE / source / "current.json.tmp"
    tmp.write_text(json.dumps({"version": version}))
    os.replace(tmp, STORE / source / "current.json")
    _cleanup(source, version)
    log.info("%s: %s rows, %d series, %d files -> %s in %.0f s", source, f"{rows:,}", len(series), len(used),
             version, time.time() - t0)
    return man


def _cleanup(source: str, keep: str, grace_s: float = 900) -> None:
    """Remove older versions once no reader can still be using them."""
    for d in (STORE / source).glob("v*"):
        if d.is_dir() and d.name != keep and time.time() - d.stat().st_mtime > grace_s:
            shutil.rmtree(d, ignore_errors=True)


# ---------------------------------------------------------------------------- read
def _utc(x):
    """Any time (statistics of a file, a request's bound) as a pandas Timestamp in UTC; None stays None."""
    if x is None:
        return None
    import pandas as pd
    t = pd.Timestamp(x)
    return t.tz_localize("UTC") if t.tzinfo is None else t.tz_convert("UTC")


class Store:
    """Manifests of all sources, reloaded when a build swaps current.json."""

    def __init__(self):
        self._man: dict[str, tuple[float, dict]] = {}
        self._parts: dict[str, tuple] = {}     # part file -> (footer, [(first, last) timestamp of each row group])

    def _part(self, path: Path) -> tuple:
        """Footer of a part file and the time span of its row groups, read once per file."""
        import pyarrow.parquet as pq
        key = str(path)
        hit = self._parts.get(key)
        if hit is None:
            md = pq.ParquetFile(path).metadata
            col = md.schema.to_arrow_schema().get_field_index("timestamp")
            spans = []
            for i in range(md.num_row_groups):
                st = md.row_group(i).column(col).statistics
                spans.append((_utc(st.min), _utc(st.max)) if st is not None and st.has_min_max else None)
            if len(self._parts) > 400:         # parts of replaced versions
                self._parts.clear()
            hit = self._parts[key] = (md, spans)
        return hit

    def manifest(self, source: str) -> dict | None:
        cur = STORE / source / "current.json"
        try:
            mt = cur.stat().st_mtime
        except OSError:
            return None
        hit = self._man.get(source)
        if hit and hit[0] == mt:
            return hit[1]
        try:
            v = json.loads(cur.read_text())["version"]
            man = plainpickle.loads((STORE / source / v / "manifest.pkl").read_bytes())
        except Exception as e:
            log.warning("series store %s unreadable: %s", source, e)
            return None
        self._man[source] = (mt, man)
        return man

    def delta(self, source: str, files: list[tuple[str, tuple]]) -> list[tuple[str, tuple]]:
        """Inventory entries not (or not identically) in the store build."""
        man = self.manifest(source)
        if not man:
            return files
        inc = man["files"]
        return [(p, c) for p, c in files if p not in inc or inc[p][0] != c[0] or abs(inc[p][1] - c[1]) > 1e-3]

    def read(self, source: str, sid: str, start=None, end=None):
        import pandas as pd
        import pyarrow.parquet as pq
        man = self.manifest(source)
        ent = man and man["series"].get(sid)
        if not ent:
            return None
        part, g0, g1 = ent[:3]
        path = STORE / source / man["version"] / part
        md, spans = self._part(path)
        lo, hi = _utc(start), _utc(end)
        groups = []
        for g in range(g0, g1 + 1):
            # the groups between the first and the last hold this series only, in time order:
            # those outside the asked period need not be read
            if g0 < g < g1 and spans[g] is not None:
                if (lo is not None and spans[g][1] < lo) or (hi is not None and spans[g][0] > hi):
                    continue
            groups.append(g)
        t = pq.ParquetFile(path, metadata=md).read_row_groups(groups, columns=["series_id", "timestamp", "value"])
        df = t.to_pandas()
        df = df[df["series_id"] == sid]
        # the same UTC object as freshly read files: joined with another one, pandas falls back to dtype object
        df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True).dt.tz_convert("UTC")
        if start is not None:
            df = df[df["timestamp"] >= start]
        if end is not None:
            df = df[df["timestamp"] <= end]
        return df

    def info(self, source: str, sid: str):
        """(tmin, tmax, last_t, last_v, n) as pandas Timestamps / floats, or None."""
        import pandas as pd
        man = self.manifest(source)
        ent = man and man["series"].get(sid)
        if not ent:
            return None
        ts = lambda us: None if us is None else pd.Timestamp(us, unit="us", tz="UTC")
        return ts(ent[3]), ts(ent[4]), ts(ent[5]), ent[6], ent[7]


def needs_build(source: str, store: Store | None = None, max_age_h: float = 24, max_share: float = 0.2) -> bool:
    """A build rewrites the whole source (minutes and gigabytes for the large ones), and new files are
    read on top of the store anyway: build when a fifth of the source has changed, else once a day."""
    store = store or Store()
    files = archive_files(source)
    if not files:
        return False
    man = store.manifest(source)
    if not man:
        return True
    inc = man["files"]
    changed = [p for p, c in files.items() if p not in inc or inc[p][0] != c[0] or abs(inc[p][1] - c[1]) > 1e-3]
    removed = [p for p in inc if p not in files]
    if sum(files[p][0] for p in changed) > max_share * max(1, sum(c[0] for c in files.values())):
        return True
    return bool(changed or removed) and time.time() - man["built"] > max_age_h * 3600


LOCK = STORE / ".building"


def building(max_age_s: float = 2700) -> bool:
    """A build is running (its lock is refreshed after every source)."""
    try:
        return time.time() - LOCK.stat().st_mtime < max_age_s
    except OSError:
        return False


def sources() -> list[str]:
    return sorted(p.name for p in RAW.glob("*") if p.is_dir() and not p.name.startswith("_"))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--sources", default="all")
    ap.add_argument("--if-needed", action="store_true", help="only sources with enough new/changed files")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
                        datefmt="%H:%M:%S")
    srcs = sources() if a.sources == "all" else a.sources.split(",")
    store = Store()
    STORE.mkdir(parents=True, exist_ok=True)
    try:
        for s in srcs:
            LOCK.write_text(f"{os.getpid()} {s}")
            if a.if_needed and not needs_build(s, store):
                continue
            try:
                build(s)
            except Exception:
                log.exception("%s: build failed", s)
    finally:
        LOCK.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
