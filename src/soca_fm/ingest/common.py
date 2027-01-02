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

Provenance (D-021)
------------------
Every file a source writes gets a retrieval record in
``<DATA_DIR>/provenance/<source>/retrievals-<date>-<host>-<pid>.jsonl``: when
it was fetched (UTC), the requests that fetched it (credentials redacted),
SHA-256, size, rows and time span, the code commit and the command line.
``save_frame``/``save_raw``/``mark_empty`` record automatically; HTTP requests
made through ``get_session()`` are captured by a response hook. Clients that do
not use ``requests`` (cdsapi, copernicusmarine, Earth Engine) call
``note_request()`` with what they asked for; files written outside
``save_*`` call ``record_retrieval()``. The static facts per source (publisher,
landing page, licence, citation) live in each module's ``PROVENANCE`` dict.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import logging
import os
import re
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Callable, Iterable, Iterator
from urllib.parse import parse_qsl, urlsplit

import pandas as pd
import requests

from .. import config
from . import http as _http
from .http import (
    USER_AGENT,
    FetchError,
    fetch,
    get_session,
    is_secret_name,  # noqa: F401  (re-exported)
    redact_obj,
    redact_url,
)

# The names below are imported all over the package (and replaced in tests): they stay, the
# values come from the settings (soca_fm.config).
PROJECT_ROOT = config.PROJECT_ROOT
DATA_DIR = config.get_settings().data_dir
RAW_DIR = DATA_DIR / "raw"
CACHE_DIR = DATA_DIR / "_cache"
PROVENANCE_DIR = DATA_DIR / "provenance"
OUTBOX_DIR = DATA_DIR / "outbox"  # notices for the loader (plan 06): one small file per table written
SECRETS_FILE = config.SECRETS_FILE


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
    """The secrets file's values (read again only when the file has changed)."""
    return dict(config.secrets_file(SECRETS_FILE))


def get_secret(name: str, required: bool = True) -> str | None:
    """Read a credential from the environment or ``configs/secrets.env``."""
    return config.secret(name, required, SECRETS_FILE)


# --------------------------------------------------------------------------- #
# HTTP
# --------------------------------------------------------------------------- #
# get_session, fetch and the redaction of credentials live in http.py; the names stay importable from here.


# --------------------------------------------------------------------------- #
# Job status for the dashboard: a live process that is only waiting says so
# --------------------------------------------------------------------------- #
def report_waiting(state: str, why: str, seconds: float | None = None) -> None:
    """``state``: "queued" (behind another job) or "waiting" (asleep for ``seconds``).
    Cleared by report_working(); the dashboard ignores files of dead processes."""
    try:
        d = CACHE_DIR / "job_status"
        d.mkdir(parents=True, exist_ok=True)
        now = time.time()
        (d / f"{os.getpid()}.json").write_text(
            json.dumps(
                {
                    "pids": [os.getpid(), os.getppid()],  # parent: the venv launcher the dashboard lists
                    "state": state,
                    "why": why,
                    "since": now,
                    "until": now + seconds if seconds else None,
                }
            ),
            encoding="utf-8",
        )
    except OSError:  # status is cosmetic: never stop a download for it
        pass


def report_working() -> None:
    try:
        (CACHE_DIR / "job_status" / f"{os.getpid()}.json").unlink(missing_ok=True)
    except OSError:
        pass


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


def cached_download(
    url: str, name: str, session: requests.Session | None = None, max_age_days: float | None = None
) -> Path:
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
# Provenance (D-021): one retrieval record per written file
# --------------------------------------------------------------------------- #
# Request bodies to these paths carry credentials (OAuth token endpoints, logins): never recorded.
_NO_BODY_PATH = re.compile(r"(?i)(token|oauth|openid|login|auth)")
_MAX_REQUESTS_KEPT = 50  # distinct requests listed per record (the total is counted)
_MAX_PENDING = 5000  # pending requests kept per thread between two saves
_pending = threading.local()
_prov_lock = threading.Lock()
_code_version: dict | None = None


def utcnow_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def _request_body(req) -> object | None:
    """Small JSON or form body of a POST, redacted; None for anything else."""
    body = getattr(req, "body", None)
    if not body or _NO_BODY_PATH.search(urlsplit(req.url).path):
        return None
    if isinstance(body, bytes):
        try:
            body = body.decode("utf-8")
        except UnicodeDecodeError:
            return None
    if not isinstance(body, str):  # streamed or file bodies
        return None
    ctype = (req.headers.get("Content-Type") or "").lower()
    try:
        if "json" in ctype:
            obj = redact_obj(json.loads(body))
        elif "x-www-form-urlencoded" in ctype:
            obj = redact_obj(dict(parse_qsl(body, keep_blank_values=True)))
        else:
            return None
    except ValueError:
        return None
    text = json.dumps(obj, ensure_ascii=False, default=str)
    return obj if len(text) <= 4000 else text[:4000] + "…"


def _provenance_hook(r, *args, **kwargs):
    """requests response hook (installed by get_session): remember the request."""
    try:
        req = r.request
        entry = {"method": req.method, "url": redact_url(req.url), "status": r.status_code, "at": utcnow_iso()}
        if req.method in ("POST", "PUT"):
            body = _request_body(req)
            if body is not None:
                entry["body"] = body
        if req.headers.get("Range"):
            entry["byte_range"] = True
        _push_request(entry)
    except Exception:  # provenance must never break a download
        pass
    return r


if _provenance_hook not in _http.RESPONSE_HOOKS:
    _http.RESPONSE_HOOKS.append(_provenance_hook)


def _push_request(entry: dict) -> None:
    lst = getattr(_pending, "reqs", None)
    if lst is None:
        lst = _pending.reqs = []
    lst.append(entry)
    if len(lst) > _MAX_PENDING:  # a loop that fetches without saving: keep the newest
        _pending.dropped = getattr(_pending, "dropped", 0) + len(lst) - _MAX_PENDING // 2
        del lst[: len(lst) - _MAX_PENDING // 2]


def annotate_request(**kw) -> None:
    """Add fields to this thread's latest captured request (e.g. the proxy it went through)."""
    lst = getattr(_pending, "reqs", None)
    if lst:
        lst[-1].update(kw)


def note_request(entry: dict | str) -> None:
    """Remember a request made in this thread; the next record written from this
    thread lists it. HTTP through ``get_session()`` is captured automatically; call
    this for other clients, e.g. ``note_request({"api": "cdsapi", "dataset": ds,
    "request": req})``. Secret-looking keys are redacted."""
    if isinstance(entry, str):
        entry = {"request": entry}
    entry = redact_obj(dict(entry))
    if isinstance(entry.get("url"), str):
        entry["url"] = redact_url(entry["url"])
    entry.setdefault("at", utcnow_iso())
    _push_request(entry)


def pending_requests() -> list[dict]:
    """Copy of this thread's requests not yet attached to a saved file."""
    return [dict(e) for e in getattr(_pending, "reqs", None) or []]


def restore_requests(reqs: list[dict]) -> None:
    """Set them again, when one download is saved as several files."""
    _pending.reqs = [dict(e) for e in reqs]


def _take_requests() -> tuple[list[dict], int]:
    """Pending requests of this thread, deduplicated (repeats counted), and clear them."""
    lst = getattr(_pending, "reqs", None) or []
    total = len(lst) + getattr(_pending, "dropped", 0)
    _pending.reqs, _pending.dropped = [], 0
    out: dict[tuple, dict] = {}
    for e in lst:
        key = (
            e.get("method"),
            e.get("url"),
            json.dumps(e.get("body"), sort_keys=True, default=str),
            json.dumps(e.get("request"), sort_keys=True, default=str),
            e.get("api"),
            e.get("dataset"),
        )
        if key in out:
            o = out[key]
            o["n"] = o.get("n", 1) + 1
            o["last_at"] = e.get("at")
            if e.get("status") is not None:
                o["status"] = e["status"]
        else:
            out[key] = dict(e)
    return list(out.values())[:_MAX_REQUESTS_KEPT], total


def code_version() -> dict:
    """Commit of the code doing the download (once per process)."""
    global _code_version
    if _code_version is None:
        info: dict = {"package": "soca-fm"}
        try:

            def git(*a):
                return subprocess.run(["git", "-C", str(PROJECT_ROOT), *a], capture_output=True, text=True, timeout=10)

            r = git("rev-parse", "HEAD")
            if r.returncode == 0:
                info["commit"] = r.stdout.strip()
                info["dirty"] = bool(git("status", "--porcelain", "--untracked-files=no").stdout.strip())
        except (OSError, subprocess.SubprocessError):
            pass
        _code_version = info
    return _code_version


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 22), b""):
            h.update(chunk)
    return h.hexdigest()


def provenance_file(source: str, stem: str) -> Path:
    d = PROVENANCE_DIR / source
    d.mkdir(parents=True, exist_ok=True)
    return d / f"{stem}.jsonl"


ON_WRITE: list = []  # callbacks (source, chunk, kind, rows) after every saved file; see soca_fm.jobs.child
_notice_n = 0
_notice_lock = threading.Lock()


def write_notice(source: str, file: str, sha256: str | None, rows: int | None, kind: str) -> Path | None:
    """Tell the loader (``soca_fm.store.loader``) that a table was written: a small file in the outbox.

    ``file`` is relative to the data directory, with forward slashes. The notice is written under
    another name and renamed, so the loader never reads half of one; names sort by the time of
    writing, and by their number where the clock has not moved. Nothing is written where
    ``SOCA_FM_NO_OUTBOX`` is set (a machine without a loader).
    A notice that cannot be written is logged and forgotten (the loader's nightly comparison of
    files and ledger finds the table): it must never fail a download. Standard library only."""
    global _notice_n
    if os.environ.get("SOCA_FM_NO_OUTBOX", "") not in ("", "0", "false", "no"):
        return None
    try:
        with _notice_lock:
            _notice_n += 1
            n = _notice_n
        now = dt.datetime.now(dt.timezone.utc)
        name = f"{now:%Y%m%dT%H%M%S%f}-{socket.gethostname()}-{os.getpid()}-{n:06d}.json"  # Windows: many in one tick
        OUTBOX_DIR.mkdir(parents=True, exist_ok=True)
        tmp = OUTBOX_DIR / (name + ".part")
        tmp.write_text(
            json.dumps({"path": file, "source": source, "sha256": sha256, "rows": rows, "kind": kind}), encoding="utf-8"
        )
        os.replace(tmp, OUTBOX_DIR / name)
        return OUTBOX_DIR / name
    except OSError as e:
        log.warning("[%s] notice for the loader not written: %s", source, e)
        return None


# Files that are not tidy tables but hold events (plan 10): the loader hears of these too. The readers
# are in soca_fm.events.files (KINDS); a test keeps the two lists the same.
EVENT_FILES = re.compile(
    r"^raw/(?:arso_potresi/files/events\.csv|seismic/files/events_\d{4}\.csv|lightning/files/flashes_\d{4}-\d{2}\.csv"
    r"|police_accidents/files/pn\d{4}\.zip|nap/files/\d{8}/(?:events_tisa|events|roadworks)_\d{8}T\d{6}\.gz"
    r"|sos112/files/interventions_\d{4}\.json\.gz|sos112/files/live_events\.parquet"
    r"|meteoalarm/files/\d{8}/warnings_\d{8}T\d{6}\.json\.gz"
    r"|firms/files/hotspots\.csv"
    r"|celje_cuts/files/\d{8}/celje_\d{8}T\d{6}\.json\.gz"
    r"|power_cuts/files/\d{8}/(?:maribor|gorenjska|primorska)_\d{8}T\d{6}\.json\.gz)$"
)


def note_events_file(source: str, path: Path | str, content: bytes | None = None) -> Path | None:
    """A notice for the loader if ``path`` is a file of events; never raises."""
    try:
        p = Path(path)
        rel = p.resolve().relative_to(DATA_DIR.resolve()).as_posix()
        if not EVENT_FILES.match(rel):
            return None
        sha = hashlib.sha256(content).hexdigest() if content is not None else sha256_file(p)
        return write_notice(source, rel, sha, None, "events")
    except (OSError, ValueError) as e:
        log.warning("[%s] notice for the events of %s not written: %s", source, path, e)
        return None


def record_retrieval(
    source: str,
    path: Path | str | None = None,
    *,
    chunk: str | None = None,
    df: pd.DataFrame | None = None,
    content: bytes | None = None,
    kind: str = "download",
    request: dict | str | None = None,
    **extra,
) -> None:
    """Append one provenance record for a file ``source`` wrote (never raises).

    ``kind``: download (fetched now), empty (asked, nothing there), derived (built
    from earlier downloads; set automatically when this thread made no request since
    the last record). ``request`` describes a non-HTTP request (see note_request).
    """
    try:
        if request is not None:
            note_request(request)
        reqs, total = _take_requests()
        rec: dict = {"source": source, "chunk": chunk, "kind": kind, "written_at": utcnow_iso()}
        if path is not None:
            p = Path(path)
            try:
                rec["file"] = p.resolve().relative_to(DATA_DIR.resolve()).as_posix()
            except ValueError:
                rec["file"] = str(p)
            rec["chunk"] = chunk or p.name
            if p.is_file():
                rec["bytes"] = p.stat().st_size
                rec["sha256"] = hashlib.sha256(content).hexdigest() if content is not None else sha256_file(p)
        if df is not None and len(df):
            ts = pd.to_datetime(df["timestamp"], utc=True, errors="coerce")
            rec.update(
                rows=int(len(df)), series=int(df["series_id"].nunique()), first=str(ts.min()), last=str(ts.max())
            )
        rec["requests"] = reqs
        if total > len(reqs):
            rec["n_requests"] = total
        if kind == "download" and not reqs:
            rec["kind"] = "derived"
        rec.update({k: v for k, v in extra.items() if v is not None})
        rec.update(code=code_version(), host=socket.gethostname(), argv=[Path(sys.argv[0]).name] + sys.argv[1:])
        line = json.dumps(rec, ensure_ascii=False, default=str) + "\n"
        f = provenance_file(source, f"retrievals-{dt.date.today():%Y%m%d}-{socket.gethostname()}-{os.getpid()}")
        with _prov_lock, f.open("a", encoding="utf-8") as fh:
            fh.write(line)
        if df is not None and len(df) and "bytes" in rec and not Path(rec["file"]).is_absolute():
            write_notice(source, rec["file"], rec.get("sha256"), rec.get("rows"), rec["kind"])  # a tidy table
        for hook in ON_WRITE:
            hook(source, rec.get("chunk"), rec["kind"], rec.get("rows"))
    except Exception as e:  # provenance must never break a download
        log.warning("[%s] provenance record failed: %s", source, e)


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


def current_end(source: str, prefix: str, end: dt.date, max_age_days: int = 30) -> dt.date:
    """End date for sources that store a whole history in one file per point, named ``..._<start>_<end>``.

    With "yesterday" as the end every day asks for all files anew. While the newest files
    are at most ``max_age_days`` behind, go on with their end date (also after an interruption)."""
    ends = []
    for f in source_dir(source).glob(f"{prefix}*_{'[0-9]' * 8}.*"):
        try:
            ends.append(dt.datetime.strptime(f.name.split(".")[0][-8:], "%Y%m%d").date())
        except ValueError:
            continue
    ends = [e for e in ends if e <= end and (end - e).days <= max_age_days]
    return max(ends) if ends else end


def mark_empty(source: str, name: str) -> None:
    """Remember that a (closed) chunk has no data so resumes skip it."""
    d = source_dir(source) / "_empty"
    d.mkdir(exist_ok=True)
    (d / name).touch()
    record_retrieval(source, chunk=name, kind="empty")


def save_frame(
    df: pd.DataFrame, source: str, name: str, ready: Callable[[Path], None] | None = None
) -> Path | None:
    """Save a tidy frame (series_id, timestamp, value [, quality_flag]).

    Extra columns (e.g. ``issue_time`` for archived forecasts) are kept.
    Quality flags are stored as-is and never used to drop rows. ``ready`` is called with the
    file when it is in its place and before the loader hears of it.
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
    if ready:
        ready(path)
    log.info("[%s] saved %s (%d rows, %d series)", source, path.name, len(df), df["series_id"].nunique())
    record_retrieval(source, path, chunk=name, df=df)
    return path


def save_raw(content: bytes | str, source: str, name: str) -> Path:
    """Store an unparsed payload (e.g. NetCDF, JSON) under raw/<source>/files/."""
    p = source_dir(source) / "files" / name
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".part")
    data = content.encode("utf-8") if isinstance(content, str) else content
    tmp.write_bytes(data)
    tmp.replace(p)
    record_retrieval(source, p, chunk=name, content=data)
    note_events_file(source, p, data)
    return p


def _no_nan(x):
    """NaN and infinity are not JSON: a station without coordinates must not make its line unreadable."""
    if isinstance(x, float):
        return x if x == x and abs(x) != float("inf") else None
    if isinstance(x, dict):
        return {k: _no_nan(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_no_nan(v) for v in x]
    return x


def _replace(tmp: Path, path: Path, tries: int = 200) -> None:
    for i in range(tries):
        try:
            tmp.replace(path)
            return
        except PermissionError:  # Windows: a reader has the file open
            if i == tries - 1:
                raise
            time.sleep(0.01 + 0.005 * (i % 7))


class _FileLock:
    """One writer at a time across processes: a lock file created exclusively, taken over when stale."""

    def __init__(self, path: Path, wait_s: float = 60, stale_s: float = 120):
        self.path, self.wait_s, self.stale_s = path, wait_s, stale_s

    def __enter__(self):
        end = time.monotonic() + self.wait_s
        while True:
            try:
                os.close(os.open(str(self.path), os.O_CREAT | os.O_EXCL | os.O_WRONLY))
                return self
            except (FileExistsError, PermissionError):
                try:
                    if time.time() - self.path.stat().st_mtime > self.stale_s:
                        self.path.unlink()
                        continue
                except OSError:
                    pass
                if time.monotonic() > end:  # better a rare lost merge than a download that never ends
                    log.warning("lock %s not released in %d s: going on without it", self.path.name, self.wait_s)
                    return self
                time.sleep(0.05)

    def __exit__(self, *exc):
        try:
            self.path.unlink()
        except OSError:
            pass
        return False


def write_series_meta(source: str, records: Iterable) -> Path:
    """Merge series metadata (``meta.SeriesMeta`` or dicts) into raw/<source>/series.jsonl (keyed by series_id).

    The file is written only if the merge changes it (pollers call this at every poll, and readers
    rebuild their indexes when it changes), through a temporary file, so a reader never sees half
    of it; a lock file keeps two processes of one source from losing each other's records."""
    from .meta import to_records  # SeriesMeta or dicts; validated there (plan 09)

    records = to_records(source, records)
    path = source_dir(source) / "series.jsonl"
    with _FileLock(path.with_name("series.jsonl.lock")):
        existing: dict[str, dict] = {}
        old = ""
        if path.exists():
            old = path.read_text(encoding="utf-8")
            for line in old.splitlines():
                if line.strip():
                    try:
                        rec = json.loads(line)
                    except ValueError:  # a line damaged by an earlier, unprotected write
                        continue
                    existing[rec["series_id"]] = rec
        for rec in records:
            rec = {"source": source, **rec}
            existing[rec["series_id"]] = {**existing.get(rec["series_id"], {}), **rec}
        new = "".join(json.dumps(_no_nan(rec), ensure_ascii=False, default=str) + "\n" for rec in existing.values())
        if new == old:
            return path
        tmp = path.with_name(f"series.jsonl.{os.getpid()}.{threading.get_ident()}.part")
        with tmp.open("w", encoding="utf-8", newline="\n") as f:
            f.write(new)
        try:
            _replace(tmp, path)
        except PermissionError:  # a reader that never lets go: write in place, as before
            log.warning("[%s] series.jsonl is held open by a reader: written in place", source)
            with path.open("w", encoding="utf-8", newline="\n") as f:
                f.write(new)
            tmp.unlink(missing_ok=True)
    return path


def tidy(df: pd.DataFrame, id_cols: list[str] | str, time_col: str, value_cols: list[str], prefix: str) -> pd.DataFrame:
    """Melt a wide frame into tidy (series_id, timestamp, value).

    series_id = prefix + ':' + '/'.join(id_cols values) + ':' + value column name
    """
    if isinstance(id_cols, str):
        id_cols = [id_cols]
    long = df.melt(id_vars=id_cols + [time_col], value_vars=value_cols, var_name="variable", value_name="value")
    ids = long[id_cols].astype(str).agg("/".join, axis=1) if id_cols else ""
    long["series_id"] = prefix + ":" + ids + ":" + long["variable"].astype(str)
    return long.rename(columns={time_col: "timestamp"})[["series_id", "timestamp", "value"]]


_PERIOD_PATTERNS = [
    (r"^(\d{4})M(\d{2})$", lambda y, m: f"{y}-{m}-01"),  # SiStat 2000M01
    (r"^(\d{4})-(\d{2})$", lambda y, m: f"{y}-{m}-01"),  # Eurostat 2000-01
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


def jsonstat_frame(
    js: dict,
    prefix: str,
    day_dim: str | None = None,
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
