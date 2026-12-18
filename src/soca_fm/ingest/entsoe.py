"""ENTSO-E Transparency Platform REST API — Slovenian bidding zone.

Token: register at https://transparency.entsoe.eu, then e-mail
transparency@entsoe.eu (subject "Restful API access") and generate the token
under My Account Settings. Put it in ENTSOE_TOKEN (env or configs/secrets.env).

Response: IEC 62325 XML  TimeSeries → Period(timeInterval, resolution) → Point(position, quantity|price.amount)
Limit: ≤1 year per request, ~400 requests/min.
Unlike energy-charts this also gives day-ahead LOAD FORECASTS (A65/A01) and
wind/solar forecasts (A69) — usable as issued known-future covariates — and
weekly hydro reservoir filling (A72).
"""
from __future__ import annotations

import datetime as dt
import logging
import re
import xml.etree.ElementTree as ET

import pandas as pd

from .common import (RateLimiter, already_done, chunk_years, get_secret, get_session,
                     mark_empty, parse_date, save_frame, write_series_meta, yesterday)

NAME = "entsoe"
DOMAIN = "energy"
DESCRIPTION = "ENTSO-E Transparency: SI load (+day-ahead forecast), generation per type, prices, flows, reservoirs"
AUTH = "ENTSOE_TOKEN"

API = "https://web-api.tp.entsoe.eu/api"
SI = "10YSI-ELES-----O"
NEIGHBOURS = {"AT": "10YAT-APG------L", "HR": "10YHR-HEP------M",
              "HU": "10YHU-MAVIR----U", "IT_NORD": "10Y1001A1001A73I"}
PSR = {"B01": "biomass", "B02": "lignite", "B04": "gas", "B06": "oil", "B10": "hydro_pumped",
       "B11": "hydro_ror", "B12": "hydro_reservoir", "B14": "nuclear", "B15": "other_renewable",
       "B16": "solar", "B17": "waste", "B19": "wind_onshore", "B20": "other"}

# name -> (params, unit, covariate_type)
QUERIES = {
    "load_actual": ({"documentType": "A65", "processType": "A16", "outBiddingZone_Domain": SI}, "MW", "target"),
    "load_forecast_da": ({"documentType": "A65", "processType": "A01", "outBiddingZone_Domain": SI}, "MW", "known_future"),
    "generation": ({"documentType": "A75", "processType": "A16", "in_Domain": SI}, "MW", "target"),
    "wind_solar_forecast_da": ({"documentType": "A69", "processType": "A01", "in_Domain": SI}, "MW", "known_future"),
    "price_day_ahead": ({"documentType": "A44", "in_Domain": SI, "out_Domain": SI,
                         "contract_MarketAgreement.type": "A01"}, "EUR/MWh", "past"),
    "hydro_reservoir": ({"documentType": "A72", "processType": "A16", "in_Domain": SI}, "MWh", "past"),
}
log = logging.getLogger(__name__)


def _dur(res: str) -> pd.Timedelta:
    m = re.fullmatch(r"P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?)?", res)
    if res == "P7D":
        return pd.Timedelta(days=7)
    d, h, mi = (int(x) if x else 0 for x in m.groups())
    return pd.Timedelta(days=d, hours=h, minutes=mi)


def parse_xml(text: str, query: str) -> pd.DataFrame:
    root = ET.fromstring(text)
    ns = {"n": root.tag.split("}")[0].strip("{")}
    if root.tag.endswith("Acknowledgement_MarketDocument"):
        reason = root.findtext(".//n:Reason/n:text", default="", namespaces=ns)
        log.info("%s: no data (%s)", query, reason)
        return pd.DataFrame()
    rows = []
    for tsr in root.findall("n:TimeSeries", ns):
        sid = f"entsoe:si:{query}"
        psr = tsr.findtext(".//n:MktPSRType/n:psrType", namespaces=ns)
        if psr:
            sid += ":" + PSR.get(psr, psr)
        # generation docs mark consumption (e.g. pumping) via outBiddingZone
        if tsr.find("n:outBiddingZone_Domain.mRID", ns) is not None and query == "generation":
            sid += "_consumption"
        for per in tsr.findall("n:Period", ns):
            t0 = pd.Timestamp(per.findtext("n:timeInterval/n:start", namespaces=ns))
            step = _dur(per.findtext("n:resolution", namespaces=ns))
            for pt in per.findall("n:Point", ns):
                pos = int(pt.findtext("n:position", namespaces=ns))
                val = pt.findtext("n:quantity", namespaces=ns) or pt.findtext("n:price.amount", namespaces=ns)
                rows.append((sid, t0 + (pos - 1) * step, float(val)))
    # NB: A03 curve type omits repeated points; forward-fill on canonicalisation.
    return pd.DataFrame(rows, columns=["series_id", "timestamp", "value"])


def add_arguments(p):
    p.add_argument("--start", default="2015-01-01")
    p.add_argument("--end", default=None)
    p.add_argument("--queries", default=",".join(QUERIES) + ",flows",
                   help=f"comma list of {list(QUERIES)} and 'flows'")
    p.add_argument("--force", action="store_true")


def run(args):
    token = get_secret("ENTSOE_TOKEN")
    start, end = parse_date(args.start), parse_date(args.end, yesterday())
    sess, lim = get_session(), RateLimiter(0.3)
    jobs = []
    for q in args.queries.split(","):
        if q == "flows":
            for cc, eic in NEIGHBOURS.items():
                jobs.append((f"flow_si_to_{cc}", {"documentType": "A11", "in_Domain": eic, "out_Domain": SI}, "MW", "past"))
                jobs.append((f"flow_{cc}_to_si", {"documentType": "A11", "in_Domain": SI, "out_Domain": eic}, "MW", "past"))
        else:
            jobs.append((q, *QUERIES[q]))
    meta = {}
    for q, params, unit, cov in jobs:
        for a, b in chunk_years(start, end):
            name = f"{q}_{a.year}"
            if already_done(NAME, name) and not args.force:
                continue
            p = {**params, "securityToken": token,
                 "periodStart": f"{a:%Y%m%d}0000",
                 "periodEnd": f"{b + dt.timedelta(days=1):%Y%m%d}0000"}
            try:
                with lim:
                    r = sess.get(API, params=p, timeout=300)
            except Exception as e:   # never log the request URL: it carries the token
                log.error("%s %s: %s", q, a.year, type(e).__name__)
                continue
            if r.status_code == 401:
                raise RuntimeError("ENTSO-E authentication failed — check ENTSOE_TOKEN")
            # closed chunk (ended >30 days ago) with no data: remember it, so resumes and the
            # dashboard treat it as done instead of waiting for data that does not exist
            closed = b < yesterday() - dt.timedelta(days=30)
            if r.status_code == 400 and "No matching data" in r.text:
                if closed:
                    mark_empty(NAME, name)
                continue
            if r.status_code != 200:
                log.error("%s %s: HTTP %s (will retry on the next run)", q, a.year, r.status_code)
                continue
            try:
                df = parse_xml(r.text, q)
            except Exception as e:
                log.error("%s %s: unparsable response (%s)", q, a.year, type(e).__name__)
                continue
            if df.empty and closed and "No matching data" in r.text:
                mark_empty(NAME, name)
            if not df.empty:
                df = df.drop_duplicates(["series_id", "timestamp"], keep="last")
                save_frame(df, NAME, name)
                for sid in df["series_id"].unique():
                    meta[sid] = {"series_id": sid, "domain": DOMAIN, "unit": unit,
                                 "region": "SI", "covariate_type": cov}
    write_series_meta(NAME, meta.values())


def progress(args) -> tuple[int, int]:
    """(chunks done, chunks planned) for a run with these arguments — read by the dashboard.
    Mirrors the chunk naming of run(); touches only the local archive."""
    from .common import already_done as _done
    start, end = parse_date(args.start), parse_date(args.end, yesterday())
    qs = []
    for q in args.queries.split(","):
        qs += ([f"flow_si_to_{cc}" for cc in NEIGHBOURS] + [f"flow_{cc}_to_si" for cc in NEIGHBOURS]
               if q == "flows" else [q])
    names = [f"{q}_{a.year}" for q in qs for a, b in chunk_years(start, end)]
    return sum(_done(NAME, n) for n in names), len(names)
