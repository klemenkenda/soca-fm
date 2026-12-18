"""Shared infrastructure for all downloaders.

Conventions
-----------
Every source writes *tidy long-format* tables::

    series_id | timestamp (UTC) | value [| quality_flag]

plus one ``series.jsonl`` metadata file per source with one JSON record per
``series_id`` (source, variable, unit, freq, lat/lon or region, description...).

Files land in ``<DATA_DIR>/raw/<source>/``.  DATA_DIR defaults to ``./data``
and can be overridden with the ``SOCA_FM_DATA_DIR`` environment variable.
Parquet is used when ``pyarrow`` is installed, otherwise gzipped CSV.

Downloads are resumable: ``already_done()`` lets a source skip chunks whose
output file exists.
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import os
import threading
import time
from pathlib import Path
from typing import Iterable, Iterator

import pandas as pd
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

PROJECT_ROOT = Path(__file__).resolve().parents[3]
DATA_DIR = Path(os.environ.get("SOCA_FM_DATA_DIR", PROJECT_ROOT / "data"))
RAW_DIR = DATA_DIR / "raw"
CACHE_DIR = DATA_DIR / "_cache"
SECRETS_FILE = PROJECT_ROOT / "configs" / "secrets.env"

USER_AGENT = "soca-fm-ingest/0.1 (research time-series downloader)"

log = logging.getLogger("soca_fm.ingest")

try:  # optional parquet support
    import pyarrow  # noqa: F401

    HAS_PARQUET = True
except ImportError:  # pragma: no cover
    HAS_PARQUET = False


def setup_logging(verbose: bool = False) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )


# --------------------------------------------------------------------------- #
# Secrets / credentials
# --------------------------------------------------------------------------- #
def _load_secrets_file() -> dict[str, str]:
    out: dict[str, str] = {}
    if SECRETS_FILE.exists():
        for line in SECRETS_FILE.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip().strip('"').strip("'")
    return out


def get_secret(name: str, required: bool = True) -> str | None:
    """Read a credential from the environment or ``config/secrets.env``."""
    val = os.environ.get(name) or _load_secrets_file().get(name)
    if required and not val:
        raise RuntimeError(
            f"Missing credential {name!r}. Set it as an environment variable or "
            f"add '{name}=...' to {SECRETS_FILE} (see configs/secrets.env.example)."
        )
    return val


# --------------------------------------------------------------------------- #
# HTTP
# --------------------------------------------------------------------------- #
def get_session(retries: int = 5, backoff: float = 1.5, retry_429: bool = True) -> requests.Session:
    """requests.Session with retry/backoff on transient errors (and 429 unless
    ``retry_429=False``, for APIs whose 429 means a long quota window)."""
    s = requests.Session()
    retry = Retry(
        total=retries,
        backoff_factor=backoff,
        status_forcelist=((429,) if retry_429 else ()) + (500, 502, 503, 504),
        respect_retry_after_header=retry_429,  # else urllib3 silently sleeps on 429 Retry-After
        allowed_methods=frozenset({"GET", "POST", "HEAD"}),
        raise_on_status=False,  # return the final response; callers check status
    )
    adapter = HTTPAdapter(max_retries=retry, pool_maxsize=16)
    s.mount("http://", adapter)
    s.mount("https://", adapter)
    s.headers["User-Agent"] = USER_AGENT
    return s


class RateLimiter:
    """Simple thread-safe min-interval limiter: ``with limiter: request()``."""

    def __init__(self, min_interval_s: float):
        self.min_interval = min_interval_s
        self._last = 0.0
        self._lock = threading.Lock()

    def __enter__(self):
        with self._lock:
            wait = self._last + self.min_interval - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            self._last = time.monotonic()
        return self

    def __exit__(self, *exc):
        return False


def cached_download(url: str, name: str, session: requests.Session | None = None,
                    max_age_days: float | None = None) -> Path:
    """Download ``url`` once into the cache dir and return the local path."""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    path = CACHE_DIR / name
    if path.exists():
        age = (time.time() - path.stat().st_mtime) / 86400
        if max_age_days is None or age < max_age_days:
            return path
    sess = session or get_session()
    r = sess.get(url, timeout=120)
    r.raise_for_status()
    # unique temp name: several processes may fill the cache concurrently
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.part")
    tmp.write_bytes(r.content)
    try:
        tmp.replace(path)
    except PermissionError:  # Windows: another process holds/just wrote the file
        tmp.unlink(missing_ok=True)
        if not path.exists():
            raise
    return path


# --------------------------------------------------------------------------- #
# Dates
# --------------------------------------------------------------------------- #
def parse_date(s: str | dt.date | None, default: dt.date | None = None) -> dt.date:
    if s is None:
        if default is None:
            raise ValueError("date required")
        return default
    if isinstance(s, dt.date):
        return s
    return dt.date.fromisoformat(s)


def chunk_dates(start: dt.date, end: dt.date, days: int) -> Iterator[tuple[dt.date, dt.date]]:
    """Yield inclusive (chunk_start, chunk_end) windows of at most ``days`` days."""
    cur = start
    while cur <= end:
        nxt = min(cur + dt.timedelta(days=days - 1), end)
        yield cur, nxt
        cur = nxt + dt.timedelta(days=1)


def chunk_years(start: dt.date, end: dt.date) -> Iterator[tuple[dt.date, dt.date]]:
    for y in range(start.year, end.year + 1):
        yield max(start, dt.date(y, 1, 1)), min(end, dt.date(y, 12, 31))


def yesterday() -> dt.date:
    return dt.date.today() - dt.timedelta(days=1)


# --------------------------------------------------------------------------- #
# Storage
# --------------------------------------------------------------------------- #
def source_dir(source: str) -> Path:
    d = RAW_DIR / source
    d.mkdir(parents=True, exist_ok=True)
    return d


def _ext() -> str:
    return ".parquet" if HAS_PARQUET else ".csv.gz"


def out_path(source: str, name: str) -> Path:
    safe = "".join(c if c.isalnum() or c in "-_.=" else "_" for c in name)
    return source_dir(source) / f"{safe}{_ext()}"


def already_done(source: str, name: str) -> bool:
    """True if the chunk was saved, or was previously found to be empty."""
    return out_path(source, name).exists() or (source_dir(source) / "_empty" / name).exists()


def mark_empty(source: str, name: str) -> None:
    """Remember that a (closed) chunk has no data so resumes skip it."""
    d = source_dir(source) / "_empty"
    d.mkdir(exist_ok=True)
    (d / name).touch()


def save_frame(df: pd.DataFrame, source: str, name: str) -> Path | None:
    """Save a tidy frame (series_id, timestamp, value [, quality_flag]).

    Extra columns (e.g. ``issue_time`` for archived forecasts) are kept.
    Quality flags are stored as-is and never used to drop rows.
    """
    if df is None or df.empty:
        log.warning("[%s] %s: empty, nothing saved", source, name)
        return None
    missing = {"series_id", "timestamp", "value"} - set(df.columns)
    if missing:
        raise ValueError(f"frame for {source}/{name} lacks columns {missing}")
    df = df.copy()
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True, errors="coerce")
    df["value"] = pd.to_numeric(df["value"], errors="coerce")
    df = df.dropna(subset=["timestamp"]).sort_values(["series_id", "timestamp"])
    path = out_path(source, name)
    tmp = path.with_name(path.name + ".part")
    if HAS_PARQUET:
        df.to_parquet(tmp, index=False)
    else:
        df.to_csv(tmp, index=False, compression="gzip")
    tmp.replace(path)
    log.info("[%s] saved %s (%d rows, %d series)", source, path.name, len(df),
             df["series_id"].nunique())
    return path


def save_raw(content: bytes | str, source: str, name: str) -> Path:
    """Store an unparsed payload (e.g. NetCDF, JSON) under raw/<source>/files/."""
    p = source_dir(source) / "files" / name
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".part")
    if isinstance(content, str):
        tmp.write_text(content, encoding="utf-8")
    else:
        tmp.write_bytes(content)
    tmp.replace(p)
    return p


def write_series_meta(source: str, records: Iterable[dict]) -> Path:
    """Merge series metadata into raw/<source>/series.jsonl (keyed by series_id)."""
    path = source_dir(source) / "series.jsonl"
    existing: dict[str, dict] = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                rec = json.loads(line)
                existing[rec["series_id"]] = rec
    for rec in records:
        rec = {"source": source, **rec}
        existing[rec["series_id"]] = {**existing.get(rec["series_id"], {}), **rec}
    with path.open("w", encoding="utf-8") as f:
        for rec in existing.values():
            f.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")
    return path


def tidy(df: pd.DataFrame, id_cols: list[str] | str, time_col: str, value_cols: list[str],
         prefix: str) -> pd.DataFrame:
    """Melt a wide frame into tidy (series_id, timestamp, value).

    series_id = prefix + ':' + '/'.join(id_cols values) + ':' + value column name
    """
    if isinstance(id_cols, str):
        id_cols = [id_cols]
    long = df.melt(id_vars=id_cols + [time_col], value_vars=value_cols,
                   var_name="variable", value_name="value")
    ids = long[id_cols].astype(str).agg("/".join, axis=1) if id_cols else ""
    long["series_id"] = prefix + ":" + ids + ":" + long["variable"].astype(str)
    return long.rename(columns={time_col: "timestamp"})[["series_id", "timestamp", "value"]]


_PERIOD_PATTERNS = [
    (r"^(\d{4})M(\d{2})$", lambda y, m: f"{y}-{m}-01"),          # SiStat 2000M01
    (r"^(\d{4})-(\d{2})$", lambda y, m: f"{y}-{m}-01"),          # Eurostat 2000-01
    (r"^(\d{4})Q([1-4])$", lambda y, q: f"{y}-{3 * int(q) - 2:02d}-01"),
    (r"^(\d{4})-Q([1-4])$", lambda y, q: f"{y}-{3 * int(q) - 2:02d}-01"),
    (r"^(\d{4})-?S([12])$", lambda y, h: f"{y}-{6 * int(h) - 5:02d}-01"),  # semesters 2024-S1, 2024S2
    (r"^(\d{4})$", lambda y: f"{y}-01-01"),
]


def parse_period(code: str) -> pd.Timestamp | None:
    """Statistical period code -> period-start timestamp.

    Handles 2000M01, 2000-01, 2000Q1, 2000-Q1, 2000-S1, 2000, 2026-W40 (ISO week, Monday),
    and plain ISO dates. Trailing annotations like ' (provisional data)' are ignored.
    """
    import re

    code = str(code).strip().split(" ")[0]
    m = re.fullmatch(r"(\d{4})-?W(\d{2})", code)
    if m:
        return pd.Timestamp(dt.date.fromisocalendar(int(m[1]), int(m[2]), 1))
    for pat, fn in _PERIOD_PATTERNS:
        m = re.fullmatch(pat, code)
        if m:
            return pd.Timestamp(fn(*m.groups()))
    try:
        return pd.Timestamp(code)
    except ValueError:
        return None


def jsonstat_frame(js: dict, prefix: str, day_dim: str | None = None,
                   ) -> tuple[pd.DataFrame, dict[str, dict]]:
    """Flatten a JSON-stat 2.0 dataset (SiStat, Eurostat) into tidy rows.

    series_id = prefix + ':' + '/'.join(codes of non-time dims).
    ``day_dim``: optional day-of-month dimension combined with the time code to
    form daily timestamps (value '0' = total is skipped).
    Returns (frame with quality_flag from JSON-stat 'status', {series_id: dims-labels}).
    """
    import itertools

    ids, sizes = js["id"], js["size"]
    time_dims = js.get("role", {}).get("time") or [d for d in ids if d.lower() == "time"]
    tdim = time_dims[0]
    cats, labels = [], {}
    for d in ids:
        cat = js["dimension"][d]["category"]
        idx = cat["index"]
        cats.append(sorted(idx, key=idx.get) if isinstance(idx, dict) else list(idx))
        labels[d] = cat.get("label", {})
    n = 1
    for s in sizes:
        n *= s
    vals, status = js.get("value", []), js.get("status") or {}
    get_v = (lambda i: vals.get(str(i))) if isinstance(vals, dict) else (lambda i: vals[i])
    get_s = (lambda i: status.get(str(i))) if isinstance(status, dict) else (lambda i: status[i])
    other = [d for d in ids if d != tdim and d != day_dim]
    rows, meta = [], {}
    period_cache: dict[str, pd.Timestamp | None] = {}
    for i, combo in enumerate(itertools.product(*cats)):
        v = get_v(i)
        if v is None:
            continue
        rec = dict(zip(ids, combo))
        code = rec[tdim]
        if code not in period_cache:
            period_cache[code] = parse_period(code)
        ts = period_cache[code]
        if ts is None:
            continue
        if day_dim and day_dim in rec:
            day = int(rec[day_dim])
            if day == 0:
                continue
            try:
                ts = ts.replace(day=day)
            except ValueError:
                continue
        key = "/".join(rec[d] for d in other)
        sid = f"{prefix}:{key}" if key else prefix
        rows.append((sid, ts, v, get_s(i) if status else None))
        if sid not in meta:
            meta[sid] = {d: labels[d].get(rec[d], rec[d]) for d in other}
    df = pd.DataFrame(rows, columns=["series_id", "timestamp", "value", "quality_flag"])
    return df, meta
