"""Fraunhofer ISE energy-charts.info API — Slovenia, and the day-ahead price of three neighbours; no token.

Endpoints (https://api.energy-charts.info):
  public_power?country=si   hourly generation per type + Load + Residual load (2015→)
  price?bzn=SI              day-ahead price EUR/MWh (hourly ≤2025-09, 15-min after)
  cbpf?country=si           cross-border physical flows AT/HR/HU/IT + sum (GW)
  price?bzn=AT|HU|IT-North  the same price of the neighbours, from September 2025 (D-179)

``start``/``end`` are local dates; returned timestamps are UTC unix seconds.
Price license: CC BY 4.0 (Bundesnetzagentur | SMARD.de) for the zones the API names, SI, AT, HU and
IT-North among them. Every other zone, HR too, is "for private and internal use only", also in derived
form: never add one. Each answer states its licence, and a price under another one is not stored.

Prices are asked to the end of tomorrow, as they are settled about noon of the day before; the rest ends with yesterday.

The API allows 2 requests a minute per endpoint, so each endpoint has a pace of its own here.

Load is wrong in single hours at the source. Those we know (``ODD_HOURS``) get ``quality_flag="suspect"``, the values stay as they
came (D-215). ``mark_stored`` gives the mark to files that are on disk already, without a request.
"""

from __future__ import annotations

import datetime as dt
import json
import logging

import pandas as pd
import requests

from . import http, updates
from .chunks import Chunk, plan_days, run_chunks
from .common import RateLimiter, get_session, parse_date, save_frame, source_dir, write_series_meta
from .contract import Alias, Connector, Opt, Options, Product
from .meta import SeriesMeta
from .textutil import slug

NAME = "energy_charts"
DOMAIN = "energy"
DESCRIPTION = (
    "Slovenian electricity load, generation per type, cross-border flows, day-ahead price also of AT, HU and IT-North "
    "(energy-charts.info)"
)
AUTH = None
PROVENANCE = dict(
    publisher="Fraunhofer Institute for Solar Energy Systems ISE (Energy-Charts)",
    landing="https://www.energy-charts.info/",
    endpoints=["https://api.energy-charts.info"],
    docs="https://api.energy-charts.info/",
    licence="CC BY 4.0 unless stated otherwise for a series",
    licence_short="CC BY 4.0",
    licence_url="https://api.energy-charts.info/",
    attribution="Energy-Charts.info, Fraunhofer ISE (CC BY 4.0); prices: Bundesnetzagentur | SMARD.de (CC BY 4.0)",
    checked="2026-12-23",
)

BASE = "https://api.energy-charts.info"
ENDPOINTS = {
    "public_power": ("public_power", {"country": "si"}, "MW"),
    "price": ("price", {"bzn": "SI"}, "EUR/MWh"),
    "cbpf": ("cbpf", {"country": "si"}, "GW"),
    "price_at": ("price", {"bzn": "AT"}, "EUR/MWh"),
    "price_hu": ("price", {"bzn": "HU"}, "EUR/MWh"),
    "price_it_north": ("price", {"bzn": "IT-North"}, "EUR/MWh"),
}
REGIONS = {"price_at": "AT", "price_hu": "HU", "price_it_north": "IT_NORD"}  # whose series it is; else SI
NEIGHBOURS_FROM = dt.date(2025, 9, 1)  # all that is needed of them (D-179)
PACE = 31.0  # seconds between two requests to one endpoint: 2 a minute are allowed
log = logging.getLogger(__name__)

SPEC = Connector(
    name=NAME,
    domain=DOMAIN,
    title=DESCRIPTION,
    auth=AUTH,
    provenance=PROVENANCE,
    products=[
        Product(
            "archive",
            mode="periodic",
            every=dt.timedelta(days=1),
            at="15:00",  # some hours after noon, when tomorrow's prices are settled
            job="energy_charts",
            title="Energy-Charts: load, generation and flows up to yesterday, day-ahead prices up to tomorrow",
            timeout=dt.timedelta(minutes=90),  # the first run has about 50 requests at 2 a minute
            late=dt.timedelta(days=3),
        )
    ],
    options=[Opt("--chunk-days", type=int, default=31, help="days per request")],
    aliases=[Alias("--kinds", to="only")],
    # no command in a download queue: beside the daily job it would double the requests
)
START = dt.date(2015, 1, 1)
# Hours (UTC) whose load is wrong at the source: found by comparison with other sources, each looked at by a person. Not in the list:
# 1 and 2 December 2019 at 21 UTC, where the sources do not agree, and the step of September 2025, a new way of counting (D-156)
ODD_HOURS = pd.DatetimeIndex([f"{t}:00" for t in (
    "2015-02-08 09", "2019-01-01 12", "2019-03-06 13", "2019-03-07 15", "2019-03-08 20", "2019-04-08 11", "2019-04-09 08",
    "2019-04-09 09", "2019-04-09 10", "2019-07-18 23", "2019-07-19 00", "2019-07-19 01", "2019-07-19 02", "2019-07-19 03",
    "2019-07-29 22", "2019-07-29 23", "2019-07-30 00", "2019-07-30 03", "2019-10-24 21", "2020-03-04 20", "2022-07-11 04",
    "2022-08-10 02", "2023-02-08 17", "2023-04-01 22", "2023-11-07 17", "2023-11-07 18", "2023-11-07 19", "2023-11-07 20",
    "2023-11-07 21", "2024-07-27 19", "2025-02-20 11", "2026-02-04 17", "2026-02-04 18", "2026-02-06 23", "2026-10-23 05",
    "2026-10-23 06", "2026-10-27 06", "2026-10-28 06", "2026-10-28 17",
)], tz="UTC")  # fmt: skip
OF_LOAD = tuple(f"ec:si:public_power:{k}" for k in ("load", "residual_load", "renewable_share_of_load"))
REFRESH_OPEN = dt.timedelta(hours=20)  # the running chunk is asked again once a day
# after no answer, a server error (5xx) or a refusal: one try a day, however often the job starts. Not less than a day: the next try would come
# earlier after each bad day, in the end before the prices are out
LEAVE_ALONE = dt.timedelta(hours=24)


def _mark(df: pd.DataFrame) -> pd.DataFrame:
    """With the hours of ``ODD_HOURS`` marked; a table without any keeps its columns."""
    odd = df["series_id"].isin(OF_LOAD) & pd.to_datetime(df["timestamp"], utc=True).isin(ODD_HOURS)
    return df.assign(quality_flag=odd.map({True: "suspect", False: None}).astype(object)) if odd.any() else df


def mark_stored() -> list[str]:
    """Write the stored tables again that hold hours of ``ODD_HOURS`` without the mark; the loader then loads them. Safe to
    repeat. The names of the tables written. After a change of ``ODD_HOURS``:

        python -c "from soca_fm.ingest import energy_charts as e; print(e.mark_stored())"
    """
    done = []
    for path in sorted(source_dir(NAME).glob("public_power_*.parquet")):
        old = pd.read_parquet(path)
        new = _mark(old.drop(columns="quality_flag", errors="ignore"))
        before = old["quality_flag"].eq("suspect") if "quality_flag" in old else pd.Series(False, index=old.index)
        after = new["quality_flag"].eq("suspect") if "quality_flag" in new else pd.Series(False, index=new.index)
        if not before.equals(after):
            save_frame(new, NAME, path.stem)
            done.append(path.stem)
    return done


def parse(kind: str, js: dict) -> pd.DataFrame:
    ts = pd.to_datetime(js.get("unix_seconds", []), unit="s", utc=True)
    frames = []
    if kind.startswith("price"):
        zone = kind.removeprefix("price").strip("_") or "si"
        frames.append(
            pd.DataFrame({"series_id": f"ec:{zone}:price_day_ahead", "timestamp": ts, "value": js.get("price", [])})
        )
    else:
        key = "production_types" if kind == "public_power" else "countries"
        for s in js.get(key, []):
            sid = f"ec:si:{kind}:{slug(s['name'], letters='unicode', collapse=False)}"
            frames.append(pd.DataFrame({"series_id": sid, "timestamp": ts, "value": s["data"]}))
    df = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
    return _mark(df) if kind == "public_power" and len(df) else df


def plan(product: str, opts: Options) -> list[Chunk]:
    """Chunks of ``--chunk-days`` days counted from the start, per kind. A finished chunk keeps the
    name ``<kind>_<first>_<last>``; the running one is ``<kind>_<first>`` until it is full. Prices go to the end of
    tomorrow, unless the caller names an end."""
    start, end = opts.start or START, opts.end_or_yesterday()
    days = opts.get("chunk_days", 31)
    out = []
    for kind in opts.items(ENDPOINTS):
        if kind not in ENDPOINTS:
            raise SystemExit(f"energy_charts: unknown kind {kind!r} (known: {', '.join(ENDPOINTS)})")
        price = ENDPOINTS[kind][0] == "price"
        for c in plan_days(
            max(start, NEIGHBOURS_FROM) if kind in REGIONS else start,
            opts.today + dt.timedelta(days=1) if price and opts.end is None else end,
            days,
            today=opts.today,
            item=kind,
            name=lambda a, b, is_open, k=kind: f"{k}_{a:%Y%m%d}" if is_open else f"{k}_{a:%Y%m%d}_{b:%Y%m%d}",
        ):
            # files of this window written while it was running: under its start alone, or (by the
            # older code) with the last day of that run in the name
            partial = tuple(
                f"{kind}_{c.start:%Y%m%d}_{c.start + dt.timedelta(days=i):%Y%m%d}"
                for i in range((c.end - c.start).days + (1 if c.open else 0))
            )
            out.append(
                Chunk(
                    c.name,
                    c.start,
                    c.end,
                    c.open,
                    kind,
                    supersedes=partial if c.open else (f"{kind}_{c.start:%Y%m%d}",) + partial,
                    # a price chunk closes on its last day, whose prices are all known: it is not asked once more
                    settle=dt.timedelta(days=-1) if price else dt.timedelta(0),
                )
            )
    return out


def _told_to_wait(r: requests.Response) -> float | None:
    """Seconds to wait after a 429, as the API says; a minute when it does not."""
    if r.status_code != 429:
        return None
    after = r.headers.get("Retry-After", "")
    return max(float(after), 1.0) if after.isdigit() else 60.0


def _no_answer_file():
    return source_dir(NAME) / "_asked" / "no_answer.json"


def _left_alone() -> str:
    """Why the API is not to be asked now; empty when it may be."""
    try:
        last = json.loads(_no_answer_file().read_text("utf-8"))
        at = dt.datetime.fromisoformat(last["at"])
    except (OSError, ValueError, KeyError):
        return ""
    if dt.datetime.now(dt.UTC) - at >= LEAVE_ALONE:
        return ""
    return f"{last['why']} at {at:%Y-%m-%d %H:%M} UTC, one try a day"


def _note_no_answer(why: str) -> None:
    updates._save_state(_no_answer_file(), {"at": dt.datetime.now(dt.UTC).isoformat(), "why": why})


def run(product: str, opts: Options) -> list[str]:
    sess = get_session(retries=0)  # the quick retries of a session would not keep the pace
    lims = {path: RateLimiter(PACE) for path, _, _ in ENDPOINTS.values()}
    meta: dict[str, SeriesMeta] = {}
    silent = "" if opts.force else _left_alone()  # why the API is not asked (again)

    def fetch_one(c: Chunk):
        nonlocal silent
        if silent:
            raise http.FetchError(f"not asked: {silent}")
        path, params, _ = ENDPOINTS[c.item]
        try:
            r = http.fetch(
                sess,
                f"{BASE}/{path}",
                params={**params, "start": c.start.isoformat(), "end": c.end.isoformat()},
                limiter=lims[path],
                quota_wait=_told_to_wait,
                max_quota_waits=5,
                attempts=1,
            )
        except http.FetchError as e:
            silent = str(e)
            _note_no_answer(silent)
            raise
        if r.status_code in (403, 429) or r.status_code >= 500:
            silent = f"HTTP {r.status_code}"
            _note_no_answer(silent)
        if r.status_code == 404:
            log.warning("%s %s: 404 (no data)", c.item, c.start)
            return None
        r.raise_for_status()
        js = r.json()
        if path == "price" and "CC BY 4.0" not in str(js.get("license_info")):
            raise ValueError(
                f"the price is not under CC BY 4.0 any more, not stored: {str(js.get('license_info'))[:200]}"
            )
        return parse(c.item, js)

    def after(c: Chunk, df):
        unit = ENDPOINTS[c.item][2]
        for sid in df["series_id"].unique():
            meta[sid] = SeriesMeta(
                sid,
                domain=DOMAIN,
                unit=unit,
                variable=sid.split(":")[-1],
                time_source="feed",
                extra={"region": REGIONS.get(c.item, "SI"), "covariate_type": "target_or_past"},
            )

    try:
        return run_chunks(NAME, plan(product, opts), fetch_one, opts, refresh_open_after=REFRESH_OPEN, after=after)
    finally:
        if meta:
            write_series_meta(NAME, meta.values())
