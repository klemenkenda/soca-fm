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

from .common import (RateLimiter, already_done, chunk_dates, get_session, parse_date,
                     save_frame, write_series_meta, yesterday)

NAME = "energy_charts"
DOMAIN = "energy"
DESCRIPTION = "Slovenian electricity load, generation per type, day-ahead price, cross-border flows (energy-charts.info)"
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


def _slug(s: str) -> str:
    return "".join(c.lower() if c.isalnum() else "_" for c in s).strip("_")


def parse(kind: str, js: dict) -> pd.DataFrame:
    ts = pd.to_datetime(js.get("unix_seconds", []), unit="s", utc=True)
    frames = []
    if kind == "price":
        frames.append(pd.DataFrame({"series_id": "ec:si:price_day_ahead", "timestamp": ts,
                                    "value": js.get("price", [])}))
    else:
        key = "production_types" if kind == "public_power" else "countries"
        for s in js.get(key, []):
            sid = f"ec:si:{kind}:{_slug(s['name'])}"
            frames.append(pd.DataFrame({"series_id": sid, "timestamp": ts, "value": s["data"]}))
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


def add_arguments(p):
    p.add_argument("--start", default="2015-01-01")
    p.add_argument("--end", default=None, help="default: yesterday")
    p.add_argument("--kinds", default="public_power,price,cbpf")
    p.add_argument("--chunk-days", type=int, default=31)
    p.add_argument("--force", action="store_true", help="re-download existing chunks")


def run(args):
    start, end = parse_date(args.start), parse_date(args.end, yesterday())
    sess, lim = get_session(), RateLimiter(1.0)
    meta = {}
    for kind in args.kinds.split(","):
        path, params, unit = ENDPOINTS[kind]
        for a, b in chunk_dates(start, end, args.chunk_days):
            name = f"{kind}_{a:%Y%m%d}_{b:%Y%m%d}"
            if already_done(NAME, name) and not args.force:
                continue
            with lim:
                r = sess.get(f"{BASE}/{path}", params={**params, "start": a.isoformat(),
                                                        "end": b.isoformat()}, timeout=120)
            if r.status_code == 404:
                log.warning("%s %s: 404 (no data)", kind, a)
                continue
            r.raise_for_status()
            df = parse(kind, r.json())
            save_frame(df, NAME, name)
            for sid in df["series_id"].unique() if not df.empty else []:
                meta[sid] = {"series_id": sid, "domain": DOMAIN, "unit": unit,
                             "variable": sid.split(":")[-1], "region": "SI",
                             "covariate_type": "target_or_past"}
    write_series_meta(NAME, meta.values())
