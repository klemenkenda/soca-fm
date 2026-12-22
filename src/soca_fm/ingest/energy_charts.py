"""Fraunhofer ISE energy-charts.info API — Slovenia, no token.

Endpoints (https://api.energy-charts.info):
  public_power?country=si   hourly generation per type + Load + Residual load (2015→)
  price?bzn=SI              day-ahead price EUR/MWh (hourly ≤2025-09, 15-min after)
  cbpf?country=si           cross-border physical flows AT/HR/HU/IT + sum (GW)

``start``/``end`` are local dates; returned timestamps are UTC unix seconds.
Price license: CC BY 4.0 (Bundesnetzagentur | SMARD.de); others: check site terms.
"""

from __future__ import annotations

import datetime as dt
import logging

import pandas as pd

from .chunks import Chunk, plan_days, run_chunks
from .common import RateLimiter, get_session, parse_date, write_series_meta
from .contract import Alias, Connector, Download, Opt, Options, Product
from .meta import SeriesMeta
from .textutil import slug

NAME = "energy_charts"
DOMAIN = "energy"
DESCRIPTION = (
    "Slovenian electricity load, generation per type, day-ahead price, cross-border flows (energy-charts.info)"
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
    attribution="Energy-Charts.info, Fraunhofer ISE (CC BY 4.0)",
    checked="2026-12-19",
)

BASE = "https://api.energy-charts.info"
ENDPOINTS = {
    "public_power": ("public_power", {"country": "si"}, "MW"),
    "price": ("price", {"bzn": "SI"}, "EUR/MWh"),
    "cbpf": ("cbpf", {"country": "si"}, "GW"),
}
log = logging.getLogger(__name__)

SPEC = Connector(
    name=NAME,
    domain=DOMAIN,
    title=DESCRIPTION,
    auth=AUTH,
    provenance=PROVENANCE,
    products=[Product("archive", mode="backfill")],
    options=[Opt("--chunk-days", type=int, default=31, help="days per request")],
    aliases=[Alias("--kinds", to="only")],
    # the commands of the scheduler's download queue
    downloads=[
        Download("", queue="noauth:stats_energy"),
    ],
)
START = dt.date(2015, 1, 1)
REFRESH_OPEN = dt.timedelta(hours=20)  # the running chunk is asked again once a day


def parse(kind: str, js: dict) -> pd.DataFrame:
    ts = pd.to_datetime(js.get("unix_seconds", []), unit="s", utc=True)
    frames = []
    if kind == "price":
        frames.append(
            pd.DataFrame({"series_id": "ec:si:price_day_ahead", "timestamp": ts, "value": js.get("price", [])})
        )
    else:
        key = "production_types" if kind == "public_power" else "countries"
        for s in js.get(key, []):
            sid = f"ec:si:{kind}:{slug(s['name'], letters='unicode', collapse=False)}"
            frames.append(pd.DataFrame({"series_id": sid, "timestamp": ts, "value": s["data"]}))
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


def plan(product: str, opts: Options) -> list[Chunk]:
    """Chunks of ``--chunk-days`` days counted from the start, per kind. A finished chunk keeps the
    name ``<kind>_<first>_<last>``; the running one is ``<kind>_<first>`` until it is full."""
    start, end = opts.start or START, opts.end_or_yesterday()
    days = opts.get("chunk_days", 31)
    out = []
    for kind in opts.items(ENDPOINTS):
        if kind not in ENDPOINTS:
            raise SystemExit(f"energy_charts: unknown kind {kind!r} (known: {', '.join(ENDPOINTS)})")
        for c in plan_days(
            start,
            end,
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
                )
            )
    return out


def run(product: str, opts: Options) -> list[str]:
    sess, lim = get_session(), RateLimiter(1.0)
    meta: dict[str, SeriesMeta] = {}

    def fetch_one(c: Chunk):
        path, params, _ = ENDPOINTS[c.item]
        with lim:
            r = sess.get(
                f"{BASE}/{path}", params={**params, "start": c.start.isoformat(), "end": c.end.isoformat()}, timeout=120
            )
        if r.status_code == 404:
            log.warning("%s %s: 404 (no data)", c.item, c.start)
            return None
        r.raise_for_status()
        return parse(c.item, r.json())

    def after(c: Chunk, df):
        unit = ENDPOINTS[c.item][2]
        for sid in df["series_id"].unique():
            meta[sid] = SeriesMeta(
                sid,
                domain=DOMAIN,
                unit=unit,
                variable=sid.split(":")[-1],
                time_source="feed",
                extra={"region": "SI", "covariate_type": "target_or_past"},
            )

    try:
        return run_chunks(NAME, plan(product, opts), fetch_one, opts, refresh_open_after=REFRESH_OPEN, after=after)
    finally:
        if meta:
            write_series_meta(NAME, meta.values())
