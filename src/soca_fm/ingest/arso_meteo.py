"""ARSO meteorological archive (WebMet "Arhiv"), no auth.

  locations.xml?d1=..&d2=..&type=<station types>&lang=si          station list
  data.xml?lang=si&vars=<pids>&group=<gid>&type=<dataset>&id=<ids>&d1=..&d2=..

Datasets (station types: 4 automatic, 3 main, 2 climatological, 1 precipitation):
  halfhourly  automatic stations — 30-min until 2020, 10-min from 2021 (type 4)
  daily       1948→ (types 1,2,3)
  monthly     1948→ (types 1,2,3)

Payload is a JS object literal inside XML CDATA (``AcademaPUJS.set({...})``).
Time keys = minutes since 1800-01-01 00:00 in FIXED CET (UTC+1, no DST).
The backend times out after ~15 s (HTTP 502): chunk 10-min data by ≤1 month
and daily data by ≤5 years, requests sequential. Lag ≈ 1 day.
Politeness: one worker by default and a pause of --pause seconds (default 15, so at
most 4 requests a minute) after every response; a failed chunk is retried once, at the
same pace. After OUTAGE_AFTER consecutive failures the run pauses OUTAGE_PAUSE_MIN
minutes and sends one request; each further failure doubles the pause, up to
OUTAGE_PAUSE_MAX_MIN. All requests also pass the gate shared by every ARSO job
(_arso_net: 20 s apart, daily limit, fallback through atena) (the backend was down most of 2026-12-18, and ARSO then stopped
answering sentinel altogether), rather than walking through every station.
Order: newest years first, for all stations, then back in time; daily and monthly are
fetched BLOCK_YEARS years per request.
A block of years with any failed chunk is neither saved nor marked empty, so the next
run fetches it again: saved years are complete, empty markers mean "no data".
License: free reuse with attribution "Vir: ARSO" (ZDMHOSS čl. 14).
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pandas as pd

from ._arso_net import arso_session, backfill, long_sleep, turn
from .common import (pending_requests, restore_requests, source_dir, already_done, mark_empty, parse_date,
                     save_frame, write_series_meta, yesterday)

NAME = "arso_meteo"
DOMAIN = "meteo"
DESCRIPTION = "ARSO station archive: 10/30-min automatic stations (1990s→), daily/monthly climate (1948→)"
AUTH = None
PROVENANCE = dict(
    publisher="Agencija Republike Slovenije za okolje (ARSO, Slovenian Environment Agency)",
    landing="https://meteo.arso.gov.si/met/sl/archive/",
    endpoints=["https://meteo.arso.gov.si/webmet/archive"],
    licence="CC BY 4.0 (ARSO lists its monitoring data on OPSI as 'Priznanje avtorstva (CC BY 4.0)', "
            "no restrictions, cite the source); the ARSO pages themselves state no licence",
    licence_url="https://podatki.gov.si/dataset/podatki-o-meritvah-na-samodejnih-meteoroloskih-postajah",
    attribution="Vir: ARSO",
    checked="2026-12-19",
)

BASE = "https://meteo.arso.gov.si/webmet/archive"
EPOCH = pd.Timestamp("1800-01-01")

# dataset -> (group, default var pids, default station types, chunk days, default start)
DATASETS = {
    # p mean, T2m inst/mean/min/max, RH inst, precip, wind mean/dir/max, global/diffuse rad
    "halfhourly": ("halfhourlyData0", "12,2,15,16,17,4,26,21,23,24,27,28", "4", 31, "1991-01-01"),
    # Tmean, Tmax, Tmin, Tmin5cm, precip 24h@07, snow total, new snow, sunshine, cloud, RH, p, wind
    "daily": ("dailyData0", "35,38,36,37,85,88,89,41,46,40,33,43", "1,2,3", 5 * 366, "1948-01-01"),
    # Tmean, mean Tmax, mean Tmin, abs Tmax, abs Tmin, precip total, max daily precip, sunshine, cloud, max snow
    "monthly": ("monthlyData0", "101,105,106,108,110,136,137,129,133,140", "1,2,3", 35 * 366, "1948-01-01"),
}
# Years fetched together per station (files stay one per year). Measured 2026-12-19: daily 5 years
# 5.7 s (1 year: 1.5 s), monthly 35 years 4.0 s, 10-min 1 month 6.7 s; the backend gives up at ~15 s.
BLOCK_YEARS = {"halfhourly": 1, "daily": 5, "monthly": 35}
OUTAGE_AFTER = 5          # consecutive failed requests that count as a backend outage
OUTAGE_PAUSE_MIN = 15     # minutes to wait before trying again; doubles while the outage lasts
OUTAGE_PAUSE_MAX_MIN = 240
RECHECK_DAYS = 30         # a still-open year without data (closed station) is asked again after this
ATTEMPTS = 2              # per chunk, each paced like any other request
STATION_TYPES = {"1": "precipitation", "2": "climatological", "3": "main", "4": "automatic"}
log = logging.getLogger(__name__)


# --------------------------------------------------------------------------- #
def _open_marker(name: str):
    return source_dir(NAME) / "_empty_open" / name


def recently_empty(name: str) -> bool:
    """The year is not over, but it had no data when asked less than RECHECK_DAYS ago."""
    try:
        return time.time() - _open_marker(name).stat().st_mtime < RECHECK_DAYS * 86400
    except OSError:
        return False


def js_literal_to_obj(text: str):
    """Parse the ``AcademaPUJS.set({...})`` JS object literal into Python."""
    m = re.search(r"AcademaPUJS\.set\(\s*(\{.*\})\s*\)", text, re.S)
    if not m:
        raise ValueError("unexpected WebMet payload: " + text[:200])
    src, out, i, n = m.group(1), [], 0, len(m.group(1))
    while i < n:  # quote bare keys outside of string literals
        c = src[i]
        if c == '"':
            j = i + 1
            while src[j] != '"':
                j += 2 if src[j] == "\\" else 1
            out.append(src[i:j + 1])
            i = j + 1
        elif c.isalpha() or c == "_":
            j = i
            while j < n and (src[j].isalnum() or src[j] == "_"):
                j += 1
            k = j
            while k < n and src[k].isspace():
                k += 1
            word = src[i:j]
            out.append(f'"{word}"' if k < n and src[k] == ":" else word)
            i = j
        else:
            out.append(c)
            i += 1
    return json.loads("".join(out))


def _station_cache(d1, d2, types):
    from .common import CACHE_DIR
    return CACHE_DIR / f"arso_meteo_stations_{types.replace(',', '+')}_{d1:%Y%m%d}_{d2:%Y}.json"


def stations(sess, d1: dt.date, d2: dt.date, types: str, timeout: float = 120) -> pd.DataFrame:
    r = sess.get(f"{BASE}/locations.xml", params={"d1": d1.isoformat(), "d2": d2.isoformat(),
                                                   "type": types, "lang": "si"}, timeout=timeout)
    r.raise_for_status()
    r.encoding = "utf-8"
    pts = js_literal_to_obj(r.text).get("points", {})
    df = pd.DataFrame([{"id": k.lstrip("_"), **v} for k, v in pts.items()])
    try:  # station ids for progress() (the dashboard), so it need not ask the slow WebMet backend
        f = _station_cache(d1, d2, types)
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(sorted(df["id"].astype(str))) if len(df) else "[]")
    except Exception:
        pass
    return df


def station_ids_cached(d1: dt.date, d2: dt.date, types: str, dataset: str = "*") -> list[str]:
    """Station ids without waiting on WebMet: the cached list, else the ids already archived.
    A stale or missing cache is refreshed in the background (one request, no retries)."""
    import threading
    import time
    f = _station_cache(d1, d2, types)
    if not f.exists() or time.time() - f.stat().st_mtime > 86400:
        def refresh():
            try:
                stations(arso_session(), d1, d2, types, timeout=60)
            except Exception as e:
                log.debug("station list refresh failed: %s", e)
        threading.Thread(target=refresh, daemon=True).start()
    if f.exists():
        return json.loads(f.read_text())
    d = source_dir(NAME)
    if not d.exists():
        return []
    seen = {p.stem.split("_")[1] for p in d.glob(f"{dataset}_*_*.parquet")}
    seen |= {p.name.split("_")[1] for p in (d / "_empty").glob(f"{dataset}_*_*")}
    return sorted(seen)


def parse_data(obj: dict, dataset: str) -> pd.DataFrame:
    params = obj.get("params", {})
    rows = []
    for sid, recs in obj.get("points", {}).items():
        st = sid.lstrip("_")
        for tkey, vals in recs.items():
            minutes = int(tkey.lstrip("_"))
            for pk, v in vals.items():
                if pk in params:
                    rows.append((st, minutes, params[pk]["name"], v))
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame(rows, columns=["station", "minutes", "var", "value"])
    local_cet = EPOCH + pd.to_timedelta(df["minutes"], unit="min")
    if dataset == "halfhourly":  # instantaneous → true UTC
        df["timestamp"] = (local_cet - pd.Timedelta(hours=1)).dt.tz_localize("UTC")
    else:  # daily/monthly: period label (local calendar day/month)
        df["timestamp"] = local_cet.dt.normalize().dt.tz_localize("UTC")
    df["series_id"] = f"arso:meteo:{dataset}:" + df["station"] + ":" + df["var"]
    return df[["series_id", "timestamp", "value"]]


class Pacer:
    """Serialises requests, sleeps `pause` s after each response, and waits out outages:
    after OUTAGE_AFTER consecutive failures every worker pauses OUTAGE_PAUSE_MIN minutes,
    doubling up to OUTAGE_PAUSE_MAX_MIN until a request succeeds."""

    def __init__(self, pause: float):
        self.pause = pause
        self.fails = 0
        self.outage_min = OUTAGE_PAUSE_MIN
        self.lock = threading.Lock()

    def __enter__(self):
        self.lock.acquire()
        if self.fails >= OUTAGE_AFTER:
            log.warning("WebMet: %d consecutive failures — backend down? pausing %d min",
                        self.fails, self.outage_min)
            long_sleep(self.outage_min * 60, "WebMet does not answer")
            self.outage_min = min(self.outage_min * 2, OUTAGE_PAUSE_MAX_MIN)
            self.fails = OUTAGE_AFTER - 1   # one more failure pauses again
        return self

    def __exit__(self, exc_type, *exc):
        if exc_type:
            self.fails += 1
        else:
            self.fails, self.outage_min = 0, OUTAGE_PAUSE_MIN
        time.sleep(self.pause)
        self.lock.release()
        return False


def fetch(sess, lim, dataset: str, vars_: str, station: str, a: dt.date, b: dt.date):
    group = DATASETS[dataset][0]
    with lim:
        r = sess.get(f"{BASE}/data.xml", params={
            "lang": "si", "vars": vars_, "group": group, "type": dataset, "id": station,
            "d1": a.isoformat(), "d2": b.isoformat()}, timeout=60)
        if r.status_code == 502:
            raise TimeoutError(f"502 for {station} {a}..{b} (backend timeout or outage)")
        r.raise_for_status()
    r.encoding = "utf-8"
    obj = js_literal_to_obj(r.text)
    return obj, parse_data(obj, dataset)


# --------------------------------------------------------------------------- #
def add_arguments(p):
    p.add_argument("--dataset", default="halfhourly", choices=list(DATASETS))
    p.add_argument("--start", default=None, help="default: dataset start (see module doc)")
    p.add_argument("--end", default=None, help="default: yesterday")
    p.add_argument("--stations", default="all", help="'all' or comma-separated WebMet ids")
    p.add_argument("--station-types", default=None, help="override, e.g. '3' for main stations")
    p.add_argument("--vars", default=None, help="override var pids, comma-separated")
    p.add_argument("--chunk-days", type=int, default=None)
    p.add_argument("--workers", type=int, default=1,
                   help="parallel stations; requests stay serialised, so >1 only overlaps parsing")
    p.add_argument("--pause", type=float, default=15.0, help="seconds to wait after each response")
    p.add_argument("--force", action="store_true")
    p.add_argument("--list-stations", action="store_true")


def run(args):
    with backfill(NAME):
        _run(args)


def _run(args):
    group, vars_, types, chunk, dstart = DATASETS[args.dataset]
    vars_ = args.vars or vars_
    types = args.station_types or types
    chunk = args.chunk_days or chunk
    start, end = parse_date(args.start or dstart), parse_date(args.end, yesterday())
    sess = arso_session(wait=True, pause=args.pause)   # shared gate, atena fallback, daily limit
    lim = Pacer(args.pause)
    wait = OUTAGE_PAUSE_MIN

    while True:   # the station list comes from WebMet too: wait out an outage
        try:
            with turn(NAME):
                st = stations(sess, start, end, types)
            break
        except Exception as e:
            log.warning("WebMet station list unavailable (%s); retrying in %d min", str(e)[:120], wait)
            long_sleep(wait * 60, "WebMet station list unavailable")
            wait = min(wait * 2, OUTAGE_PAUSE_MAX_MIN)
    if args.list_stations:
        print(st.to_string())
        return
    if args.stations != "all":
        st = st[st["id"].isin(args.stations.split(","))]
    log.info("%d stations, %s → %s", len(st), start, end)
    write_series_meta(NAME, [])  # ensure file exists

    def do_block(job):
        """One station, years y0..y1: fetch what is missing, save one file per year."""
        row, y0, y1 = job
        sid, meta = row["id"], {}
        years = [y for y in range(y0, y1 + 1)
                 if args.force or not (already_done(NAME, f"{args.dataset}_{sid}_{y}")
                                       or recently_empty(f"{args.dataset}_{sid}_{y}"))]
        if not years:
            return
        with turn(NAME, yield_after=True):
            cur, last = max(start, dt.date(years[0], 1, 1)), min(end, dt.date(years[-1], 12, 31))
            parts, failed = [], 0
            while cur <= last:
                nxt = min(cur + dt.timedelta(days=chunk - 1), last)
                for attempt in range(1, ATTEMPTS + 1):
                    try:
                        obj, df = fetch(sess, lim, args.dataset, vars_, sid, cur, nxt)
                        break
                    except Exception as e:
                        log.error("station %s %s..%s (attempt %d/%d): %s", sid, cur, nxt, attempt, ATTEMPTS, e)
                else:
                    df, obj = pd.DataFrame(), {}
                    failed += 1
                if not df.empty:
                    parts.append(df)
                    for p in obj.get("params", {}).values():
                        meta[f"arso:meteo:{args.dataset}:{sid}:{p['name']}"] = (p.get("unit"), p.get("l"), p.get("pid"))
                cur = nxt + dt.timedelta(days=1)
            if failed:   # incomplete: keep nothing, the next run refetches the block
                log.warning("station %s %d-%d: %d chunk(s) failed — not saved, will retry", sid, years[0], years[-1], failed)
                return
            df = pd.concat(parts) if parts else pd.DataFrame()
            reqs = pending_requests()   # the same requests belong to every year of the block
            for y in years:
                # a one-year block is kept whole: its first hour (CET) is the previous year in UTC
                part = df if df.empty or y0 == y1 else df[df["timestamp"].dt.year == y]
                restore_requests(reqs)
                if not part.empty:
                    save_frame(part, NAME, f"{args.dataset}_{sid}_{y}")
                elif min(end, dt.date(y, 12, 31)) < yesterday() - dt.timedelta(days=30):
                    mark_empty(NAME, f"{args.dataset}_{sid}_{y}")  # don't re-query closed years without data
                else:
                    f = _open_marker(f"{args.dataset}_{sid}_{y}")
                    f.parent.mkdir(exist_ok=True)
                    f.touch()
            restore_requests([])
            if meta:
                with meta_lock:
                    write_series_meta(NAME, [
                        {"series_id": k, "domain": DOMAIN, "dataset": args.dataset, "station_id": sid,
                         "station_name": row.get("name"), "station_type": STATION_TYPES.get(str(row.get("type"))),
                         "lat": row.get("lat"), "lon": row.get("lon"), "elevation": row.get("alt"),
                         "unit": u, "description": l, "pid": pid,
                         "freq": {"halfhourly": "10min (2021→) / 30min", "daily": "1D", "monthly": "1M"}[args.dataset]}
                        for k, (u, l, pid) in meta.items()])

    meta_lock = threading.Lock()
    size = BLOCK_YEARS[args.dataset]
    rows = [r for _, r in st.iterrows()]
    jobs = [(r, max(y1 - size + 1, start.year), y1)          # newest years first, all stations, then back
            for y1 in range(end.year, start.year - 1, -size) for r in rows]
    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        for _ in ex.map(do_block, jobs):
            pass


def progress(args) -> tuple[int, int]:
    """(chunks done, chunks planned) for a run with these arguments — read by the dashboard.
    Mirrors the chunk naming of run(); touches only the local archive (plus one station-list request)."""
    from .common import out_path
    group, vars_, types, chunk, dstart = DATASETS[args.dataset]
    types = args.station_types or types
    start, end = parse_date(args.start or dstart), parse_date(args.end, yesterday())
    ids = station_ids_cached(start, end, types, args.dataset)
    if args.stations != "all":
        ids = [i for i in ids if i in args.stations.split(",")]
    # a year ending within 30 days is still open: run() fetches it again later and never marks it empty
    cutoff = yesterday() - dt.timedelta(days=30)
    # one listing per folder: asking the disk about each of ~100,000 chunks takes minutes
    def listed(d):
        return {e.name for e in os.scandir(d)} if d.is_dir() else set()
    root = source_dir(NAME)
    files, empty, asked = listed(root), listed(root / "_empty"), listed(root / "_empty_open")
    suffix = out_path(NAME, "x").name[1:]
    done = opn = 0
    for sid in ids:
        for y in range(start.year, end.year + 1):
            name = f"{args.dataset}_{sid}_{y}"
            if name + suffix in files or name in empty or (name in asked and recently_empty(name)):
                done += 1
            elif min(end, dt.date(y, 12, 31)) >= cutoff:
                opn += 1
    return done, len(ids) * (end.year - start.year + 1), opn
