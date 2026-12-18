"""ENTSO-E Transparency Platform REST API — Slovenian bidding zone (and neighbours' prices).

Token: register at https://transparency.entsoe.eu, then e-mail
transparency@entsoe.eu (subject "Restful API access") and generate the token
under My Account Settings. Put it in ENTSOE_TOKEN (env or configs/secrets.env).

Response: IEC 62325 XML  TimeSeries → Period(timeInterval, resolution) → Point(position, value)
Some documents (imbalance A85/A86) come zipped, possibly as several XML files.
Limit: ≤1 year per request (generation per unit A73: ≤1 day), ~400 requests/min.
Unlike energy-charts this also gives day-ahead LOAD FORECASTS (A65/A01) and
wind/solar forecasts (A69) — usable as issued known-future covariates — and
weekly hydro reservoir filling (A72).

Queries (``--queries``):
  load_actual, load_forecast_da, generation, wind_solar_forecast_da, price_day_ahead,
  hydro_reservoir      SI, as before
  imbalance_price      A85, 15-min, EUR/MWh; ``:excess`` / ``:insufficient`` balance (A04/A05)
  imbalance_volume     A86, 15-min, MWh; ``:up`` / ``:down`` (flowDirection A01/A02)
  installed_capacity   A68, yearly installed capacity per production type (MW)
  flows                physical flows SI <-> AT/HR/HU/IT_NORD (A11)
  exchanges            day-ahead scheduled commercial exchanges SI <-> neighbours (A09)
  prices_neighbours    day-ahead prices of AT, HR, HU, IT_NORD (A44); AT zone from 2018-10
  gen_units            A73 actual generation per unit (NEK, TEŠ 5/6, Brestanica, ČHE Avče…);
                       one request per day, saved per month; series id = unit EIC code,
                       unit name in series.jsonl. Not in the default list (~4400 requests):
                       run it as its own lane.

Chunks are saved once and skipped on later runs, except the last (still open) chunk,
which is re-downloaded every run so recent data keeps flowing.
A03 curves omit points that repeat the previous value; they are expanded here.
"""
from __future__ import annotations

import datetime as dt
import io
import logging
import re
import time
import xml.etree.ElementTree as ET
import zipfile

import pandas as pd

from .common import (RateLimiter, already_done, chunk_years, get_secret, get_session,
                     mark_empty, parse_date, save_frame, write_series_meta, yesterday)

NAME = "entsoe"
DOMAIN = "energy"
DESCRIPTION = ("ENTSO-E Transparency: SI load (+day-ahead forecast), generation per type and per unit, "
               "prices (SI + neighbours), imbalance, flows, exchanges, reservoirs")
AUTH = "ENTSOE_TOKEN"

API = "https://web-api.tp.entsoe.eu/api"
SI = "10YSI-ELES-----O"
NEIGHBOURS = {"AT": "10YAT-APG------L", "HR": "10YHR-HEP------M",
              "HU": "10YHU-MAVIR----U", "IT_NORD": "10Y1001A1001A73I"}
PSR = {"B01": "biomass", "B02": "lignite", "B04": "gas", "B06": "oil", "B10": "hydro_pumped",
       "B11": "hydro_ror", "B12": "hydro_reservoir", "B14": "nuclear", "B15": "other_renewable",
       "B16": "solar", "B17": "waste", "B19": "wind_onshore", "B20": "other"}
PRICE_CATEGORY = {"A04": "excess", "A05": "insufficient"}
DIRECTION = {"A01": "up", "A02": "down"}

# name -> (params, unit, covariate_type)
QUERIES = {
    "load_actual": ({"documentType": "A65", "processType": "A16", "outBiddingZone_Domain": SI}, "MW", "target"),
    "load_forecast_da": ({"documentType": "A65", "processType": "A01", "outBiddingZone_Domain": SI}, "MW", "known_future"),
    "generation": ({"documentType": "A75", "processType": "A16", "in_Domain": SI}, "MW", "target"),
    "wind_solar_forecast_da": ({"documentType": "A69", "processType": "A01", "in_Domain": SI}, "MW", "known_future"),
    "price_day_ahead": ({"documentType": "A44", "in_Domain": SI, "out_Domain": SI,
                         "contract_MarketAgreement.type": "A01"}, "EUR/MWh", "past"),
    "hydro_reservoir": ({"documentType": "A72", "processType": "A16", "in_Domain": SI}, "MWh", "past"),
    "imbalance_price": ({"documentType": "A85", "controlArea_Domain": SI}, "EUR/MWh", "past"),
    "imbalance_volume": ({"documentType": "A86", "controlArea_Domain": SI}, "MWh", "past"),
    "installed_capacity": ({"documentType": "A68", "processType": "A33", "in_Domain": SI}, "MW", "past"),
}
GROUPS = ("flows", "exchanges", "prices_neighbours", "gen_units")
DEFAULT_QUERIES = list(QUERIES) + ["flows", "exchanges", "prices_neighbours"]
UNIT_QUERY = {"documentType": "A73", "processType": "A16", "in_Domain": SI}
log = logging.getLogger(__name__)


def _dur(res: str) -> pd.DateOffset | pd.Timedelta:
    if res == "P1Y":
        return pd.DateOffset(years=1)
    m = re.fullmatch(r"P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?)?", res)
    d, h, mi = (int(x) if x else 0 for x in m.groups())
    return pd.Timedelta(days=d, hours=h, minutes=mi)


def payloads(content: bytes) -> list[str]:
    """Response body -> XML documents (unzipped if the API sent a zip)."""
    if content[:2] == b"PK":
        z = zipfile.ZipFile(io.BytesIO(content))
        return [z.read(n).decode("utf-8") for n in sorted(z.namelist())]
    return [content.decode("utf-8")]


def parse_xml(text: str, query: str, zone: str = "si", units: dict | None = None) -> pd.DataFrame:
    """One XML document -> (series_id, timestamp, value). ``units`` collects A73 unit metadata."""
    root = ET.fromstring(text)
    ns = {"n": root.tag.split("}")[0].strip("{")}
    if root.tag.endswith("Acknowledgement_MarketDocument"):
        reason = root.findtext(".//n:Reason/n:text", default="", namespaces=ns)
        log.info("%s: no data (%s)", query, reason)
        return pd.DataFrame(columns=["series_id", "timestamp", "value"])
    rows = []
    for tsr in root.findall("n:TimeSeries", ns):
        sid = f"entsoe:{zone}:{query}"
        psr = tsr.findtext(".//n:MktPSRType/n:psrType", namespaces=ns)
        if query == "gen_units":
            unit = tsr.find(".//n:PowerSystemResources", ns)
            code = unit.findtext("n:mRID", namespaces=ns)
            sid += ":" + code
            if units is not None:
                units[sid] = {"unit_eic": code, "unit_name": unit.findtext("n:name", namespaces=ns),
                              "production_type": PSR.get(psr, psr)}
        elif psr:
            sid += ":" + PSR.get(psr, psr)
        # generation docs mark consumption (e.g. pumping) via outBiddingZone
        if tsr.find("n:outBiddingZone_Domain.mRID", ns) is not None and query == "generation":
            sid += "_consumption"
        direction = tsr.findtext("n:flowDirection.direction", namespaces=ns)
        if direction and query == "imbalance_volume":
            sid += ":" + DIRECTION.get(direction, direction)
        for per in tsr.findall("n:Period", ns):
            t0 = pd.Timestamp(per.findtext("n:timeInterval/n:start", namespaces=ns))
            t1 = pd.Timestamp(per.findtext("n:timeInterval/n:end", namespaces=ns))
            step = _dur(per.findtext("n:resolution", namespaces=ns))
            pts = {}
            for pt in per.findall("n:Point", ns):
                pos = int(pt.findtext("n:position", namespaces=ns))
                val = (pt.findtext("n:quantity", namespaces=ns) or pt.findtext("n:price.amount", namespaces=ns)
                       or pt.findtext("n:imbalance_Price.amount", namespaces=ns))
                cat = pt.findtext("n:imbalance_Price.category", namespaces=ns)
                if val is not None:
                    pts[pos] = (float(val), cat)
            if not pts:
                continue
            # A03 curves omit repeated points: carry the last value to the end of the period
            n = max(pts) if isinstance(step, pd.DateOffset) else max(max(pts), int((t1 - t0) / step))
            last = None
            for pos in range(1, n + 1):
                last = pts.get(pos, last)
                if last is None:
                    continue
                val, cat = last
                s = sid + (":" + PRICE_CATEGORY.get(cat, cat) if cat else "")
                rows.append((s, t0 + (pos - 1) * step, val))
    return pd.DataFrame(rows, columns=["series_id", "timestamp", "value"])


def jobs_for(queries: list[str]) -> list[tuple]:
    """(chunk name prefix, params, unit, covariate_type, zone, per_day) for each requested query."""
    jobs = []
    for q in queries:
        if q == "flows":
            for cc, eic in NEIGHBOURS.items():
                jobs.append((f"flow_si_to_{cc}", {"documentType": "A11", "in_Domain": eic, "out_Domain": SI}, "MW", "past", "si", False))
                jobs.append((f"flow_{cc}_to_si", {"documentType": "A11", "in_Domain": SI, "out_Domain": eic}, "MW", "past", "si", False))
        elif q == "exchanges":
            for cc, eic in NEIGHBOURS.items():
                jobs.append((f"sched_si_to_{cc}", {"documentType": "A09", "in_Domain": eic, "out_Domain": SI}, "MW", "past", "si", False))
                jobs.append((f"sched_{cc}_to_si", {"documentType": "A09", "in_Domain": SI, "out_Domain": eic}, "MW", "past", "si", False))
        elif q == "prices_neighbours":
            for cc, eic in NEIGHBOURS.items():
                jobs.append(("price_day_ahead", {"documentType": "A44", "in_Domain": eic, "out_Domain": eic,
                                                 "contract_MarketAgreement.type": "A01"},
                             "EUR/MWh", "past", cc.lower(), False))
        elif q == "gen_units":
            jobs.append(("gen_units", UNIT_QUERY, "MW", "target", "si", True))
        else:
            jobs.append((q, *QUERIES[q], "si", False))
    return jobs


def _chunks(start: dt.date, end: dt.date, per_day: bool):
    """(chunk suffix, [(day_from, day_to) request windows]) — yearly, or monthly of daily requests."""
    if not per_day:
        for a, b in chunk_years(start, end):
            yield f"{a.year}", [(a, b)]
        return
    for m in pd.period_range(start, end, freq="M"):
        a = max(start, m.start_time.date())
        b = min(end, m.end_time.date())
        yield f"{m.year}_{m.month:02d}", [(d.date(), d.date()) for d in pd.date_range(a, b)]


def _chunk_name(prefix: str, zone: str, suffix: str) -> str:
    return f"{prefix}_{suffix}" if zone == "si" else f"{prefix}_{zone}_{suffix}"


def add_arguments(p):
    p.add_argument("--start", default="2015-01-01")
    p.add_argument("--end", default=None)
    p.add_argument("--queries", default=",".join(DEFAULT_QUERIES),
                   help=f"comma list of {list(QUERIES) + list(GROUPS)}")
    p.add_argument("--force", action="store_true")


def run(args):
    token = get_secret("ENTSOE_TOKEN")
    start, end = parse_date(args.start), parse_date(args.end, yesterday())
    sess, lim = get_session(), RateLimiter(0.3)
    meta = {}
    units: dict[str, dict] = {}
    for q, params, unit, cov, zone, per_day in jobs_for(args.queries.split(",")):
        chunks = list(_chunks(start, end, per_day))
        for i, (suffix, windows) in enumerate(chunks):
            name = _chunk_name(q, zone, suffix)
            is_open = i == len(chunks) - 1  # last chunk: still growing, always refresh
            if already_done(NAME, name) and not args.force and not is_open:
                continue
            frames, failed = [], False
            for a, b in windows:
                p = {**params, "securityToken": token,
                     "periodStart": f"{a:%Y%m%d}0000",
                     "periodEnd": f"{b + dt.timedelta(days=1):%Y%m%d}0000"}
                r, err = None, None
                for attempt in range(4):   # transient 5xx/599 from ENTSO-E: retry before giving up
                    try:
                        with lim:
                            r = sess.get(API, params=p, timeout=300)
                        err = None
                    except Exception as e:   # never log the request URL: it carries the token
                        r, err = None, type(e).__name__
                    if r is not None and r.status_code < 500:
                        break
                    time.sleep(20 * (attempt + 1))
                if r is None:
                    log.error("%s %s: %s", q, a, err)
                    failed = True
                    continue
                if r.status_code == 401:
                    raise RuntimeError("ENTSO-E authentication failed — check ENTSOE_TOKEN")
                if r.status_code == 400 and "No matching data" in r.text:
                    continue
                if r.status_code != 200:
                    log.error("%s %s: HTTP %s (will retry on the next run)", q, a, r.status_code)
                    failed = True
                    continue
                try:
                    for doc in payloads(r.content):
                        frames.append(parse_xml(doc, q, zone, units))
                except Exception as e:
                    log.error("%s %s: unparsable response (%s)", q, a, type(e).__name__)
                    failed = True
            df = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
            if df.empty:
                if not failed and not is_open:
                    mark_empty(NAME, name)
                continue
            if failed and not is_open:
                log.warning("%s: incomplete, not saved (retry on the next run)", name)
                continue
            df = df.drop_duplicates(["series_id", "timestamp"], keep="last")
            save_frame(df, NAME, name)
            for sid in df["series_id"].unique():
                meta[sid] = {"series_id": sid, "domain": DOMAIN, "unit": unit,
                             "region": zone.upper(), "covariate_type": cov,
                             "dataset": q if zone == "si" else "price_day_ahead_neighbours",
                             **units.get(sid, {})}
        if meta:  # write as we go: gen_units runs for hours
            write_series_meta(NAME, meta.values())


def progress(args) -> tuple[int, int]:
    """(chunks done, chunks planned) for a run with these arguments — read by the dashboard.
    Mirrors the chunk naming of run(); touches only the local archive."""
    start, end = parse_date(args.start), parse_date(args.end, yesterday())
    names = [_chunk_name(q, zone, suffix)
             for q, _, _, _, zone, per_day in jobs_for(args.queries.split(","))
             for suffix, _ in _chunks(start, end, per_day)]
    return sum(already_done(NAME, n) for n in names), len(names)
