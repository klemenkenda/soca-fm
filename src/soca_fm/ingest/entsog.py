"""ENTSOG Transparency Platform: daily natural-gas flows of the Slovenian TSO (Plinovodi).

API (open, no key): https://transparency.entsog.eu/api/v1/operationaldatas
  ?operatorKey=SI-TSO-0001&indicator=Physical%20Flow&periodType=day&from=YYYY-MM-DD&to=...&limit=-1
Points (entry and exit directions each):
  ITP-00079  Murfeld (AT) / Ceršak (SI)      interconnection with Austria
  ITP-00042  Rogatec                          interconnection with Croatia
  ITP-00049  Gorizia (IT) / Šempeter (SI)     interconnection with Italy
  DIS-00059  Distribution (SI)                exit to the distribution networks: in effect the
                                              daily gas consumption of Slovenian distribution
Values are energy per gas day (kWh/d); a gas day runs 06:00-06:00 local time and is stored
at its UTC start. flowStatus (Provisional / Confirmed) is kept as the quality_flag.

The live API serves only the last ~5 years (older data sits in ENTSOG's archive). Closed
years are saved once and never re-downloaded, so the local archive keeps growing past that
window; the last two yearly chunks are refreshed every run (provisional -> confirmed).
The API answers 503 "Too many exports are running" under load: we wait and retry.
"""
from __future__ import annotations

import datetime as dt
import logging
import time

import pandas as pd

from .common import already_done, get_session, save_frame, write_series_meta

NAME = "entsog"
DOMAIN = "energy"
DESCRIPTION = "ENTSOG: daily gas flows of Plinovodi (SI) at the AT/HR/IT borders and the exit to distribution"
AUTH = None
PROVENANCE = dict(
    publisher="ENTSOG (European Network of Transmission System Operators for Gas); Slovenian points operated by "
              "Plinovodi d.o.o.",
    landing="https://transparency.entsog.eu/",
    endpoints=["https://transparency.entsog.eu/api/v1/operationaldatas"],
    licence="ENTSOG Transparency Platform Terms and Conditions of Use",
    licence_short="ENTSOG terms of use",
    licence_url="https://transparency.entsog.eu/pdf/Terms_and_Conditions_of_Use.pdf",
    attribution="ENTSOG Transparency Platform, https://transparency.entsog.eu",
    notes="Terms document located but not yet read in full: check re-use conditions before redistribution.",
    watch=["ENTSOG terms of use: check before redistributing"],
    checked="2026-12-19",
)

API = "https://transparency.entsog.eu/api/v1/operationaldatas"
OPERATOR = "SI-TSO-0001"
WINDOW_YEARS = 5          # what the live API keeps
REFRESH_CHUNKS = 2
# approximate location of the border stations (town), for the map; distribution has none
COORDS = {"ITP-00079": (46.70, 15.68), "ITP-00042": (46.22, 15.70), "ITP-00049": (45.93, 13.64)}
log = logging.getLogger(__name__)


def fetch(sess, indicator: str, a: dt.date, b: dt.date) -> list[dict]:
    params = {"operatorKey": OPERATOR, "indicator": indicator, "periodType": "day",
              "from": a.isoformat(), "to": b.isoformat(), "limit": -1}
    for attempt in range(8):
        r = sess.get(API, params=params, timeout=300)
        if r.status_code == 503:   # "Too many exports are running. Retry later."
            time.sleep(15 * (attempt + 1))
            continue
        if r.status_code == 404:   # no data in the window
            return []
        r.raise_for_status()
        return r.json().get("operationaldatas", [])
    raise RuntimeError(f"ENTSOG still busy after retries ({a}..{b})")


def parse(rows: list[dict]) -> pd.DataFrame:
    if not rows:
        return pd.DataFrame(columns=["series_id", "timestamp", "value", "quality_flag"])
    df = pd.DataFrame(rows)
    return pd.DataFrame({
        "series_id": "entsog:si:" + df["pointKey"] + ":" + df["directionKey"],
        "timestamp": pd.to_datetime(df["periodFrom"], utc=True),
        "value": pd.to_numeric(df["value"], errors="coerce"),
        "quality_flag": df["flowStatus"],
    }).dropna(subset=["value"])


def add_arguments(p):
    p.add_argument("--start", default=None,
                   help=f"first day (default: {WINDOW_YEARS} years ago, the live API window)")
    p.add_argument("--force", action="store_true")
    p.add_argument("--loop-minutes", type=float, default=None, help="repeat every N minutes (e.g. 1440)")


def run(args):
    while True:
        try:
            run_once(args)
        except Exception as e:
            log.error("entsog failed: %s", e)
            if not args.loop_minutes:
                raise
        if not args.loop_minutes:
            break
        log.info("entsog: next run in %.0f min", args.loop_minutes)
        time.sleep(args.loop_minutes * 60)


def run_once(args):
    sess = get_session()
    today = dt.date.today()
    start = (dt.date.fromisoformat(args.start) if args.start
             else today.replace(year=today.year - WINDOW_YEARS) + dt.timedelta(days=2))
    years = list(range(start.year, today.year + 1))
    meta = {}
    for i, y in enumerate(years):
        name = f"physical_flow_{y}"
        if already_done(NAME, name) and not args.force and i < len(years) - REFRESH_CHUNKS:
            continue
        a, b = max(start, dt.date(y, 1, 1)), min(today, dt.date(y, 12, 31))
        rows = fetch(sess, "Physical Flow", a, b)
        df = parse(rows)
        if df.empty:
            log.warning("entsog %d: no data", y)
            continue
        save_frame(df.drop_duplicates(["series_id", "timestamp"], keep="last"), NAME, name)
        for r in rows:
            sid = f"entsog:si:{r['pointKey']}:{r['directionKey']}"
            meta[sid] = {"series_id": sid, "domain": DOMAIN, "freq": "1D", "unit": r["unit"],
                         "variable": f"gas_flow_{r['directionKey']}", "point_key": r["pointKey"],
                         "station_id": r["pointKey"], "station_name": r["pointLabel"],
                         "point_type": r.get("pointType"), "direction": r["directionKey"],
                         "operator": r["operatorLabel"], "dataset": "physical_flow",
                         "region": "SI", "covariate_type": "past",
                         **({"lat": COORDS[r["pointKey"]][0], "lon": COORDS[r["pointKey"]][1],
                             "coords_note": "approximate (town of the border station)"}
                            if r["pointKey"] in COORDS else {}),
                         "timestamp_note": "UTC start of the gas day (06:00 local)",
                         "provenance": "ENTSOG Transparency Platform (operationaldatas, Physical Flow)"}
    write_series_meta(NAME, meta.values())
