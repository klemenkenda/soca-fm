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
  load_neighbours      actual total load of AT, HR, HU, IT_NORD (A65) from 2022 (D-193); a zone without any
                       last year is asked again for this year once in 30 days
  gen_units            A73 actual generation per unit (NEK, TEŠ 5/6, Brestanica, ČHE Avče…);
                       one request per day, saved per month; series id = unit EIC code,
                       unit name in series.jsonl. Not in the default list (~4400 requests):
                       run it as its own lane.

Market extras (not in the default list; the daily loop on sentinel asks for "all"):
  generation_forecast_da, wind_solar_forecast_id, wind_solar_forecast_current
                       day-ahead total generation forecast; later solar/wind forecast versions
  net_position_da      day-ahead net position, export positive (Core + Italian border)
  ntc                  day-ahead transfer capacity SI <-> neighbours (explicit/NTC borders: Italy)
  outages              hourly MW unavailable per generation unit and 0/1 per transmission line,
                       planned and forced apart, from A80/A78 events. 0 = no outage reported;
                       a unit or line without any outage in a year has no rows in that year.
                       What ENTSO-E refuses (HTTP 400) for a quarter is asked by months, and a month with too
                       many outages for one answer by halves, down to a day. What it refuses even so is
                       not asked again once the year is closed, and has no zeros: not known.
                       Latest revision of each event: NOT what was known at the time
  balancing            aFRR energy price (A84/A67, 4 s -> 1-min mean, 2026->), mFRR (15 min)
  reserves             contracted FCR/aFRR/mFRR capacity: volume and price (A81, 2020->)

Chunks are saved once and skipped on later runs, except the last (still open) chunk,
which is re-downloaded every run so recent data keeps flowing (also the previous one for
10 days after it closes). That is the daily run, and it ends with yesterday; only what is published the day
before (``DAY_AHEAD``) is asked up to the end of tomorrow.

The product ``hourly`` (D-177) brings today: load, generation per type, border flows and outages, in
``<query>_recent`` beside the yearly files. It asks for what is newer than what the files hold and again for
the day before (``AGAIN``), where a later answer wins; corrections of older hours come with the daily run.
ENTSO-E gives the newest quarter before it is complete (a load of 0), so of load and generation it
is kept only when a later one has come (``_settled``). A short 0 in both directions of a border between large
flows is marked ``suspect`` (``_doubtful``), in the daily run too (``_mark_year``). A run takes about four minutes, as ENTSO-E answers slowly. Outages can be revised, so they are asked whole for the last days,
up to the hour that is running; ``until`` in their last hour is the announced end of an outage still going on.
A03 curves omit points that repeat the previous value; they are expanded here, whatever the curve type says. The
daily run logs the curve type and how many places were filled (``_tell_curves``), to know where that is wrong.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import io
import itertools
import logging
import re
import zipfile

import pandas as pd

from . import limits
from .xmlsafe import fromstring as xml_fromstring

from . import common, http
from .chunks import Chunk, StopRun, is_done, run_chunks
from .common import RateLimiter, chunk_years, get_secret, get_session, write_series_meta
from .contract import Alias, Connector, Options, Product
from .meta import SeriesMeta

NAME = "entsoe"
DOMAIN = "energy"
DESCRIPTION = (
    "ENTSO-E Transparency: SI load (+day-ahead forecast), generation per type and per unit, "
    "prices and load (SI + neighbours), imbalance, flows, exchanges, reservoirs"
)
AUTH = "ENTSOE_TOKEN"
PROVENANCE = dict(
    publisher="ENTSO-E (European Network of Transmission System Operators for Electricity); data owned by the "
    "TSOs (ELES for Slovenia) and other primary owners",
    landing="https://transparency.entsoe.eu/",
    endpoints=["https://web-api.tp.entsoe.eu/api"],
    licence="Transparency Platform terms. Since 2019 TSO-owned data may be re-used without asking permission; "
    "data not on ENTSO-E's 'List of data available for free re-use' needs the owner's permission",
    licence_short="ENTSO-E Transparency Platform terms",
    licence_url="https://www.entsoe.eu/news/2019/02/01/"
    "tsos-increase-number-of-open-data-available-through-entso-e-s-transparency-platform/",
    attribution="ENTSO-E Transparency Platform, https://transparency.entsoe.eu",
    notes="Day-ahead prices come from power exchanges, not TSOs, and may not be on the free re-use list: check the "
    "list (Transparency Platform knowledge base) before redistributing derived price data. The platform's "
    "static terms pages were not reachable by script on 2026-12-19 (HTTP 400).",
    watch=["re-use without permission only for data on ENTSO-E's free re-use list"],
    checked="2026-12-19",
)

API = "https://web-api.tp.entsoe.eu/api"
SI = "10YSI-ELES-----O"
NEIGHBOURS = {
    "AT": "10YAT-APG------L",
    "HR": "10YHR-HEP------M",
    "HU": "10YHU-MAVIR----U",
    "IT_NORD": "10Y1001A1001A73I",
}
PSR = {
    "B01": "biomass",
    "B02": "lignite",
    "B04": "gas",
    "B06": "oil",
    "B10": "hydro_pumped",
    "B11": "hydro_ror",
    "B12": "hydro_reservoir",
    "B14": "nuclear",
    "B15": "other_renewable",
    "B16": "solar",
    "B17": "waste",
    "B19": "wind_onshore",
    "B20": "other",
}
PRICE_CATEGORY = {"A04": "excess", "A05": "insufficient"}
DIRECTION = {"A01": "up", "A02": "down"}

# name -> (params, unit, covariate_type)
QUERIES = {
    "load_actual": ({"documentType": "A65", "processType": "A16", "outBiddingZone_Domain": SI}, "MW", "target"),
    "load_forecast_da": (
        {"documentType": "A65", "processType": "A01", "outBiddingZone_Domain": SI},
        "MW",
        "known_future",
    ),
    "generation": ({"documentType": "A75", "processType": "A16", "in_Domain": SI}, "MW", "target"),
    "wind_solar_forecast_da": ({"documentType": "A69", "processType": "A01", "in_Domain": SI}, "MW", "known_future"),
    "price_day_ahead": (
        {"documentType": "A44", "in_Domain": SI, "out_Domain": SI, "contract_MarketAgreement.type": "A01"},
        "EUR/MWh",
        "past",
    ),
    "hydro_reservoir": ({"documentType": "A72", "processType": "A16", "in_Domain": SI}, "MWh", "past"),
    "imbalance_price": ({"documentType": "A85", "controlArea_Domain": SI}, "EUR/MWh", "past"),
    "imbalance_volume": ({"documentType": "A86", "controlArea_Domain": SI}, "MWh", "past"),
    "installed_capacity": ({"documentType": "A68", "processType": "A33", "in_Domain": SI}, "MW", "past"),
}
QUERIES_MARKET = {
    "generation_forecast_da": ({"documentType": "A71", "processType": "A01", "in_Domain": SI}, "MW", "known_future"),
    "wind_solar_forecast_id": ({"documentType": "A69", "processType": "A40", "in_Domain": SI}, "MW", "known_future"),
    "wind_solar_forecast_current": ({"documentType": "A69", "processType": "A18", "in_Domain": SI}, "MW", "past"),
    "net_position_da": (
        {
            "documentType": "A25",
            "businessType": "B09",
            "contract_MarketAgreement.Type": "A01",
            "in_Domain": SI,
            "out_Domain": SI,
        },
        "MW",
        "known_future",
    ),
}
RESERVES = {"fcr": "A52", "afrr": "A51", "mfrr": "A47"}
AGREEMENT = {"daily": "A01", "monthly": "A03"}
START = {
    "load_neighbours": dt.date(2022, 1, 1),
    "afrr_price": dt.date(2026, 1, 1),
    "mfrr_price": dt.date(2023, 9, 1),
    "reserve": dt.date(2020, 1, 1),
}
OUTAGE_TYPE = {"A53": "planned", "A54": "forced"}
GROUPS_MARKET = ("ntc", "outages", "balancing", "reserves")
GROUPS = ("flows", "exchanges", "prices_neighbours", "load_neighbours", "gen_units") + GROUPS_MARKET
DEFAULT_QUERIES = list(QUERIES) + ["flows", "exchanges", "prices_neighbours", "load_neighbours"]
UNIT_QUERY = {"documentType": "A73", "processType": "A16", "in_Domain": SI}
log = logging.getLogger(__name__)


def _dur(res: str) -> pd.DateOffset | pd.Timedelta:
    if res == "P1Y":
        return pd.DateOffset(years=1)
    m = re.fullmatch(r"P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?", res)
    d, h, mi, sec = (int(x) if x else 0 for x in m.groups())
    return pd.Timedelta(days=d, hours=h, minutes=mi, seconds=sec)


def payloads(content: bytes) -> list[str]:
    """Response body -> XML documents (unzipped if the API sent a zip)."""
    if content[:2] == b"PK":
        z = zipfile.ZipFile(io.BytesIO(content))
        return [limits.member(z, n).decode("utf-8") for n in sorted(z.namelist())]
    return [content.decode("utf-8")]


def _note_curve(seen: dict | None, tsr, ns: dict, pts: dict[int, float], n: int) -> None:
    """Adds one period to ``seen``: curve type -> periods, places, and those we fill, also with 0. Changes nothing."""
    if seen is None:
        return
    count = seen.setdefault(tsr.findtext("n:curveType", namespaces=ns) or "not given", [0, 0, 0, 0])
    last, filled, zeros = None, 0, 0
    for pos in range(1, n + 1):
        if pos in pts:
            last = pts[pos]
        elif last is not None:
            filled += 1
            zeros += last == 0
    for i, more in enumerate((1, n, filled, zeros)):
        count[i] += more


def _tell_curves(name: str, seen: dict) -> None:
    for curve, (periods, places, filled, zeros) in sorted(seen.items()):
        log.info(
            "[%s] %s: curve type %s, %d periods, %d places, %d filled, %d of them with 0",
            NAME, name, curve, periods, places, filled, zeros,
        )  # fmt: skip


def parse_xml(
    text: str, query: str, zone: str = "si", units: dict | None = None, seen: dict | None = None
) -> pd.DataFrame:
    """One XML document -> (series_id, timestamp, value). ``units`` collects A73 unit metadata, ``seen`` the
    curve types and how much was filled (``_note_curve``)."""
    root = xml_fromstring(text)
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
                units[sid] = {
                    "unit_eic": code,
                    "unit_name": unit.findtext("n:name", namespaces=ns),
                    "production_type": PSR.get(psr, psr),
                }
        elif psr:
            sid += ":" + PSR.get(psr, psr)
        # generation docs mark consumption (e.g. pumping) via outBiddingZone
        if tsr.find("n:outBiddingZone_Domain.mRID", ns) is not None and query == "generation":
            sid += "_consumption"
        direction = tsr.findtext("n:flowDirection.direction", namespaces=ns)
        if direction and (query == "imbalance_volume" or query.split("_")[0] in ("afrr", "mfrr", "reserve")):
            sid += ":" + (
                "symmetric"
                if query.startswith("reserve") and direction == "A03"
                else DIRECTION.get(direction, direction)
            )
        sign = -1 if query == "net_position_da" and tsr.findtext("n:in_Domain.mRID", namespaces=ns) == SI else 1
        if query.startswith("reserve"):  # every point has an amount and a price: two series
            rows += _reserve_rows(tsr, ns, sid, units, seen)
            continue
        for per in tsr.findall("n:Period", ns):
            t0 = pd.Timestamp(per.findtext("n:timeInterval/n:start", namespaces=ns))
            t1 = pd.Timestamp(per.findtext("n:timeInterval/n:end", namespaces=ns))
            step = _dur(per.findtext("n:resolution", namespaces=ns))
            pts = {}
            for pt in per.findall("n:Point", ns):
                pos = int(pt.findtext("n:position", namespaces=ns))
                val = (
                    pt.findtext("n:quantity", namespaces=ns)
                    or pt.findtext("n:price.amount", namespaces=ns)
                    or pt.findtext("n:imbalance_Price.amount", namespaces=ns)
                    or pt.findtext("n:activation_Price.amount", namespaces=ns)
                )
                cat = pt.findtext("n:imbalance_Price.category", namespaces=ns) if query == "imbalance_price" else None
                if val is not None:
                    pts[pos] = (sign * float(val), cat)
            if not pts:
                continue
            # A03 curves omit repeated points: carry the last value to the end of the period
            n = max(pts) if isinstance(step, pd.DateOffset) else max(max(pts), int((t1 - t0) / step))
            _note_curve(seen, tsr, ns, {k: v for k, (v, _) in pts.items()}, n)
            last = None
            for pos in range(1, n + 1):
                last = pts.get(pos, last)
                if last is None:
                    continue
                val, cat = last
                s = sid + (":" + PRICE_CATEGORY.get(cat, cat) if cat else "")
                rows.append((s, t0 + (pos - 1) * step, val))
    return pd.DataFrame(rows, columns=["series_id", "timestamp", "value"])


def _reserve_rows(tsr, ns, sid, units, seen=None):
    rows = []
    for per in tsr.findall("n:Period", ns):
        t0, t1 = (pd.Timestamp(per.findtext(f"n:timeInterval/n:{k}", namespaces=ns)) for k in ("start", "end"))
        step = _dur(per.findtext("n:resolution", namespaces=ns))
        for what, tag, unit in (("volume", "quantity", "MW"), ("price", "procurement_Price.amount", "EUR/MW")):
            pts = {
                int(pt.findtext("n:position", namespaces=ns)): float(v)
                for pt in per.findall("n:Point", ns)
                if (v := pt.findtext(f"n:{tag}", namespaces=ns)) is not None
            }
            if not pts:
                continue
            if units is not None:
                units[f"{sid}:{what}"] = {"unit": unit}
            _note_curve(seen, tsr, ns, pts, int((t1 - t0) / step))
            last = None
            for pos in range(1, int((t1 - t0) / step) + 1):  # A03: repeated points are left out
                last = pts.get(pos, last)
                if last is not None:
                    rows.append((f"{sid}:{what}", t0 + (pos - 1) * step, last))
    return rows


def parse_outage(text: str, units: dict | None = None) -> pd.DataFrame:
    """One A80/A78 event -> intervals (series_id, start, end, value): MW unavailable, or 1 for a line."""
    root = xml_fromstring(text)
    ns = {"n": root.tag.split("}")[0].strip("{")}
    rows = []
    if root.findtext("n:docStatus/n:value", namespaces=ns) != "A09":  # A09 = cancelled
        for tsr in root.findall("n:TimeSeries", ns):
            get = lambda tag, el=tsr: el.findtext(f"n:{tag}", namespaces=ns)
            kind = OUTAGE_TYPE.get(get("businessType"), get("businessType"))
            unit_tag = "production_RegisteredResource.pSRType.powerSystemResources."
            if get(unit_tag + "mRID"):
                nominal = get(unit_tag + "nominalP")
                if nominal is None:
                    continue
                code = get(unit_tag + "mRID")
                sid = f"entsoe:si:outage_generation:{code}:{kind}"
                if units is not None:
                    units[sid] = {
                        "unit_eic": code,
                        "unit_name": get(unit_tag + "name"),
                        "outage_type": kind,
                        "nominal_mw": float(nominal),
                        "unit": "MW",
                    }
                for per in tsr.findall("n:Available_Period", ns):
                    t0, t1 = (
                        pd.Timestamp(per.findtext(f"n:timeInterval/n:{k}", namespaces=ns)) for k in ("start", "end")
                    )
                    step = _dur(get("resolution", per))
                    pts = sorted(
                        (int(get("position", pt)), float(get("quantity", pt))) for pt in per.findall("n:Point", ns)
                    )
                    edges = [t0 + (pos - 1) * step for pos, _ in pts] + [t1]
                    rows += [
                        (sid, edges[i], edges[i + 1], max(0.0, float(nominal) - q)) for i, (_, q) in enumerate(pts)
                    ]
                continue
            t0, t1 = (
                pd.Timestamp(f"{get(k + '_DateAndOrTime.date')}T{get(k + '_DateAndOrTime.time')}")
                for k in ("start", "end")
            )
            for res in tsr.findall("n:Asset_RegisteredResource", ns):
                code = get("mRID", res)
                sid = f"entsoe:si:outage_line:{code}:{kind}"
                if units is not None:
                    units[sid] = {"unit_eic": code, "unit_name": get("name", res), "outage_type": kind, "unit": "0/1"}
                rows.append((sid, t0, t1, 1.0))
    return pd.DataFrame(rows, columns=["series_id", "start", "end", "value"])


def outages_hourly(ev: pd.DataFrame, a: dt.date, b: dt.date, stop: pd.Timestamp | None = None) -> pd.DataFrame:
    """Events -> hourly series over days a..b (or up to ``stop``): worst value touching each hour, 0 when none
    is reported."""
    if stop is None:
        stop = pd.Timestamp(b + dt.timedelta(days=1), tz="UTC")
    hours = pd.date_range(pd.Timestamp(a, tz="UTC"), stop, freq="h", inclusive="left")
    out = []
    for sid, g in ev.groupby("series_id"):
        v = pd.Series(0.0, index=hours)
        for e in g.itertuples():
            m = (hours < e.end) & (hours + pd.Timedelta(hours=1) > e.start)
            v[m] = v[m].clip(lower=e.value)  # overlapping events (and revisions) are not summed
        if v.any():
            out.append(pd.DataFrame({"series_id": sid, "timestamp": hours, "value": v.to_numpy()}))
    return pd.concat(out, ignore_index=True) if out else pd.DataFrame()


def jobs_for(queries: list[str]) -> list[tuple]:
    """(chunk name prefix, params, unit, covariate_type, zone, per_day) for each requested query.
    per_day: False = one request per yearly chunk, True = monthly chunks of daily requests,
    "month" / "quarter" = yearly chunks of monthly / quarterly requests.
    params can be a list: every parameter set is requested for every window of a chunk."""
    jobs = []
    if queries == ["all"]:
        queries = DEFAULT_QUERIES + list(QUERIES_MARKET) + list(GROUPS_MARKET) + ["gen_units"]
    for q in queries:
        if q == "flows":
            for cc, eic in NEIGHBOURS.items():
                jobs.append(
                    (
                        f"flow_si_to_{cc}",
                        {"documentType": "A11", "in_Domain": eic, "out_Domain": SI},
                        "MW",
                        "past",
                        "si",
                        False,
                    )
                )
                jobs.append(
                    (
                        f"flow_{cc}_to_si",
                        {"documentType": "A11", "in_Domain": SI, "out_Domain": eic},
                        "MW",
                        "past",
                        "si",
                        False,
                    )
                )
        elif q == "exchanges":
            for cc, eic in NEIGHBOURS.items():
                jobs.append(
                    (
                        f"sched_si_to_{cc}",
                        {"documentType": "A09", "in_Domain": eic, "out_Domain": SI},
                        "MW",
                        "past",
                        "si",
                        False,
                    )
                )
                jobs.append(
                    (
                        f"sched_{cc}_to_si",
                        {"documentType": "A09", "in_Domain": SI, "out_Domain": eic},
                        "MW",
                        "past",
                        "si",
                        False,
                    )
                )
        elif q == "prices_neighbours":
            for cc, eic in NEIGHBOURS.items():
                jobs.append(
                    (
                        "price_day_ahead",
                        {
                            "documentType": "A44",
                            "in_Domain": eic,
                            "out_Domain": eic,
                            "contract_MarketAgreement.type": "A01",
                        },
                        "EUR/MWh",
                        "past",
                        cc.lower(),
                        False,
                    )
                )
        elif q == "load_neighbours":
            for cc, eic in NEIGHBOURS.items():
                params, unit, cov = QUERIES["load_actual"]
                jobs.append(("load_actual", {**params, "outBiddingZone_Domain": eic}, unit, "past", cc.lower(), False))
        elif q == "gen_units":
            jobs.append(("gen_units", UNIT_QUERY, "MW", "target", "si", True))
        elif q == "ntc":
            for cc, eic in NEIGHBOURS.items():
                for name, i, o in ((f"ntc_si_to_{cc}", eic, SI), (f"ntc_{cc}_to_si", SI, eic)):
                    jobs.append(
                        (
                            name,
                            {
                                "documentType": "A61",
                                "contract_MarketAgreement.Type": "A01",
                                "in_Domain": i,
                                "out_Domain": o,
                            },
                            "MW",
                            "known_future",
                            "si",
                            False,
                        )
                    )
        elif q == "outages":
            jobs.append(
                ("outage_generation", {"documentType": "A80", "biddingZone_Domain": SI}, "MW", "past", "si", "month")
            )
            # one chunk for all borders: a line can be listed under several; both directions list the same lines
            jobs.append(
                (
                    "outage_line",
                    [{"documentType": "A78", "in_Domain": SI, "out_Domain": eic} for eic in NEIGHBOURS.values()],
                    "0/1",
                    "past",
                    "si",
                    "quarter",
                )
            )
        elif q == "balancing":
            jobs.append(
                (
                    "afrr_price",
                    {"documentType": "A84", "processType": "A67", "controlArea_Domain": SI},
                    "EUR/MWh",
                    "past",
                    "si",
                    True,
                )
            )
            jobs.append(
                (
                    "mfrr_price",
                    {"documentType": "A84", "processType": "A60", "controlArea_Domain": SI},
                    "EUR/MWh",
                    "past",
                    "si",
                    "month",
                )
            )
        elif q == "reserves":
            for r, process in RESERVES.items():
                for agr, code in AGREEMENT.items():
                    jobs.append(
                        (
                            f"reserve_{r}_{agr}",
                            {
                                "documentType": "A81",
                                "businessType": "B95",
                                "processType": process,
                                "type_MarketAgreement.Type": code,
                                "controlArea_Domain": SI,
                            },
                            "MW",
                            "past",
                            "si",
                            "month",
                        )
                    )
        else:
            jobs.append((q, *{**QUERIES, **QUERIES_MARKET}[q], "si", False))
    return jobs


def _start_for(q: str, start: dt.date) -> dt.date:
    """Skip years in which a product did not exist yet."""
    return max([start] + [d for k, d in START.items() if q.startswith(k)])


def _chunks(start: dt.date, end: dt.date, per_day):
    """(chunk suffix, [(day_from, day_to) request windows]) — yearly, or monthly of daily requests."""
    if per_day is not True:
        for a, b in chunk_years(start, end):
            if not per_day:
                yield f"{a.year}", [(a, b)]
            else:
                yield (
                    f"{a.year}",
                    [
                        (max(a, p.start_time.date()), min(b, p.end_time.date()))
                        for p in pd.period_range(a, b, freq={"month": "M", "quarter": "Q"}[per_day])
                    ],
                )
        return
    for m in pd.period_range(start, end, freq="M"):
        a = max(start, m.start_time.date())
        b = min(end, m.end_time.date())
        yield f"{m.year}_{m.month:02d}", [(d.date(), d.date()) for d in pd.date_range(a, b)]


def _chunk_name(prefix: str, zone: str, suffix: str) -> str:
    return f"{prefix}_{suffix}" if zone == "si" else f"{prefix}_{zone}_{suffix}"


ALL_QUERIES = DEFAULT_QUERIES + list(QUERIES_MARKET) + list(GROUPS_MARKET) + ["gen_units"]
SPEC = Connector(
    name=NAME,
    domain=DOMAIN,
    title=DESCRIPTION,
    auth=AUTH,
    provenance=PROVENANCE,
    products=[
        Product(
            "queries",
            mode="periodic",
            every=dt.timedelta(minutes=1440),
            job="entsoe",
            title="ENTSO-E electricity market and generation",
            args="--queries all",
            timeout=dt.timedelta(minutes=2880),
            late=dt.timedelta(minutes=4500),
        ),
        Product(
            "hourly",
            mode="periodic",
            every=dt.timedelta(minutes=60),
            job="entsoe_hourly",
            title="ENTSO-E today: load, generation, border flows, outages",
            args="hourly",
            timeout=dt.timedelta(minutes=45),
            late=dt.timedelta(minutes=360),
            chunked=False,
        ),
    ],
    default=("queries",),
    # the queries are the items of the run: --only a,b (default: DEFAULT_QUERIES; "all": every query)
    aliases=[Alias("--queries", to="only", map={"all": ",".join(ALL_QUERIES)})],
)
START_DEFAULT = dt.date(2015, 1, 1)
REFRESH_OPEN = dt.timedelta(hours=1)  # an open chunk is asked again on every run (the service runs daily)
EMPTY_AGAIN = dt.timedelta(days=30)  # a neighbour that publishes nothing is asked again after this
DAY_AHEAD = ("price_day_ahead", "load_forecast_da", "wind_solar_forecast_da", "generation_forecast_da")
# closed years asked once more, if their file is from before this: a month had been given up as a whole
ONCE_MORE = {"outage_line_2016": dt.datetime(2026, 12, 25, tzinfo=dt.UTC)}
OPEN_DAYS = 10  # a chunk stays open until its last day is this old
HOURLY = ("load_actual", "generation", "flows", "outages")
HOURLY_BACK = dt.timedelta(days=10)  # the hourly run looks back no further; older gaps are the daily run's
AGAIN = dt.timedelta(hours=24)  # asked again every hour: single quarters came as a false 0 even 15 hours later
LAGS = dt.timedelta(hours=3)  # a kind of generation further behind the newest than this is not waited for
UNFINISHED = ("load_actual", "generation")  # their newest value can be a part of the whole
ZERO_FOR = dt.timedelta(hours=1)  # a border with no flow at all for longer than this can be out of service
EVER = pd.Timestamp(0, tz="UTC")  # before all that is stored
ZERO_BESIDE = 100.0  # MW: a flow that passes through 0 is smaller than this just before or after
SILENT = dt.timedelta(days=2)  # a series this far behind the newest of its query has ended: it is not waited for


def _queries(opts: Options) -> list[str]:
    qs = opts.items(DEFAULT_QUERIES)
    if qs == ["all"]:
        qs = list(ALL_QUERIES)
    known = {*QUERIES, *QUERIES_MARKET, *GROUPS}
    bad = [q for q in qs if q not in known]
    if bad:
        raise SystemExit(f"entsoe: unknown query {bad[0]!r} (known: 'all', {', '.join(sorted(known))})")
    return qs


def plan(product: str, opts: Options) -> list[Chunk]:
    """One file per query (and neighbour) and year, or per month for the queries of single days
    (``gen_units``, ``afrr_price``). The last chunk and those that closed in the last ten days are open.
    What is published the day before is asked to the end of tomorrow, unless the caller names an end; so on
    31 December its next year begins. Which chunks are still open does not depend on that.
    ``Chunk.item`` is (query, parameters, unit, covariate type, zone, request windows)."""
    if product == "hourly":
        return []  # its few files are written over: nothing to work through
    start, end = opts.start or START_DEFAULT, opts.end_or_yesterday()
    out = []
    for q, params, unit, cov, zone, per_day in jobs_for(_queries(opts)):
        until = opts.today + dt.timedelta(days=1) if q in DAY_AHEAD and opts.end is None else end
        chunks = list(_chunks(_start_for(_dataset(q, zone), start), until, per_day))
        for i, (suffix, windows) in enumerate(chunks):
            is_open = i == len(chunks) - 1 or windows[-1][1] > end - dt.timedelta(days=OPEN_DAYS)
            out.append(
                Chunk(
                    _chunk_name(q, zone, suffix),
                    windows[0][0],
                    windows[-1][1],
                    is_open,
                    item=(q, params, unit, cov, zone, windows),
                )
            )
    return out


def _dataset(q: str, zone: str) -> str:
    """The query as the series' ``dataset``: what is asked for the neighbours has a name of its own."""
    return q if zone == "si" else {"load_actual": "load_neighbours"}.get(q, f"{q}_neighbours")


def _nothing_there(c: Chunk) -> bool:
    """A neighbour's open year is left alone while ENTSO-E had nothing for the year before and, less than
    ``EMPTY_AGAIN`` ago, nothing for this one: it does not publish that zone."""
    if c.item[4] == "si" or not c.open or c.start is None:
        return False
    before = common.source_dir(NAME) / "_empty" / _chunk_name(c.item[0], c.item[4], str(c.start.year - 1))
    return before.exists() and is_done(NAME, c, refresh_open_after=REFRESH_OPEN, recheck_empty_after=EMPTY_AGAIN)


def _series_meta(sid: str, q: str, unit: str, cov: str, zone: str, found: dict) -> SeriesMeta:
    """``found``: what the parser learned about the series (unit code and name, type; a ``unit`` of its own)."""
    found = dict(found)
    return SeriesMeta(
        sid,
        domain=DOMAIN,
        unit=found.pop("unit", unit),
        time_source="feed",
        extra={
            "region": zone.upper(),
            "covariate_type": cov,
            "dataset": _dataset(q, zone),
            **found,
        },
    )


class RequestFailed(Exception):
    """One request did not succeed; it is logged already."""


class Refused(RequestFailed):
    """ENTSO-E does not want to answer this request (HTTP 400): the same one will not do better tomorrow."""


class TooMany(Refused):
    """More outages than ENTSO-E puts in one answer: a shorter time can be had."""


def _reason(text: str) -> str:
    """What ENTSO-E says of a refusal, in one line."""
    said = re.search(r"<text>(.*?)</text>", text, re.S)
    return " ".join((said[1] if said else re.sub(r"<[^>]*>", " ", text)).split())[:300] or "no reason given"


def _request(sess, lim, token: str, prm: dict, q: str, start: str, end: str):
    """One request for ``start`` to ``end`` (YYYYMMDDhhmm, UTC); None when ENTSO-E has nothing there."""
    p = {**prm, "securityToken": token, "periodStart": start, "periodEnd": end}
    day = f"{start[:4]}-{start[4:6]}-{start[6:8]}"
    try:  # transient 5xx/599 from ENTSO-E: four tries; no message here has the request URL (token)
        r = http.fetch(
            sess,
            API,
            params=p,
            timeout=300,
            attempts=4,
            backoff=lambda n: 20 * (n + 1),
            retry_on=range(500, 600),
            limiter=lim,
        )
    except http.FetchError as e:
        log.error("%s %s: %s", q, day, e)
        raise RequestFailed from None
    if r.status_code == 401:
        raise StopRun("ENTSO-E authentication failed")
    if r.status_code == 400 and "No matching data" in r.text:
        return None
    if r.status_code == 400:
        log.error("%s %s to %s: refused: %s", q, day, end[:8], _reason(r.text).replace(token, "***"))
        raise TooMany if "exceeds the allowed maximum" in r.text else Refused
    if r.status_code != 200:
        log.error("%s %s: HTTP %s (will retry on the next run)", q, day, r.status_code)
        raise RequestFailed
    return r


# ------------------------------------------------------------------ today, every hour (D-177)
def _utcnow() -> pd.Timestamp:
    return pd.Timestamp.now(tz="UTC")


def _stored(name: str, since: pd.Timestamp) -> pd.DataFrame:
    """The rows of a stored table from ``since`` on; an empty frame when there is no such table."""
    path = common.out_path(NAME, name)
    if not path.exists():
        return pd.DataFrame(columns=["series_id", "timestamp", "value"])
    d = pd.read_parquet(path)
    return d[d["timestamp"] >= since].reset_index(drop=True)


def _by_year(q: str, since: pd.Timestamp, now: pd.Timestamp) -> pd.DataFrame:
    """What the daily run has stored of ``q`` since then."""
    return pd.concat([_stored(f"{q}_{y}", since) for y in range(since.year, now.year + 1)], ignore_index=True)


def _missing_from(held: pd.DataFrame, since: pd.Timestamp) -> pd.Timestamp:
    """From when on to ask: after the last value of the series that is furthest behind."""
    if held.empty:
        return since
    ends = []
    for _, ts in held.groupby("series_id")["timestamp"]:
        ts = ts.drop_duplicates().sort_values()
        ends.append(ts.iloc[-1] + (ts.diff().min() if len(ts) > 1 else pd.Timedelta(0)))
    return min(e for e in ends if e >= max(ends) - SILENT)


def _settled(new: pd.DataFrame, recent: pd.DataFrame, q: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Both without the values that may be unfinished: the newest of each series in the answer. A quarter of
    generation also waits until every kind is past it, or the sum of the kinds would be too small; a kind more
    than ``LAGS`` behind the newest is not waited for."""
    last = new.groupby("series_id")["timestamp"].max()
    until = last
    if q == "generation":
        ends = pd.concat([recent, new]).groupby("series_id")["timestamp"].max()
        until = last.clip(upper=ends[ends >= ends.max() - LAGS].min())
    # a newest value stored before is taken back too; an older one was settled then
    unsure = recent["timestamp"] >= recent["series_id"].map(last)
    return new[new["timestamp"] < new["series_id"].map(until)], recent[~unsure]


def _doubtful(out: pd.DataFrame, back: pd.DataFrame) -> pd.DatetimeIndex:
    """The times when both directions of a border are exactly 0 for less than an hour, with a large flow before
    and after: ENTSO-E sends such quarters and the balance of the country contradicts them (D-177). At the end of the
    table the flow before decides, until a later one has come."""
    both = pd.concat(
        [d.drop_duplicates("timestamp", keep="last").set_index("timestamp")["value"] for d in (out, back)], axis=1
    )
    flow = both.dropna().sort_index().max(axis=1)
    marked = []
    for _, run in flow.groupby((flow == 0).ne((flow == 0).shift()).cumsum()):
        i, j = flow.index.get_loc(run.index[0]), flow.index.get_loc(run.index[-1])
        if run.iloc[0] != 0 or i == 0 or run.index[-1] - run.index[0] >= ZERO_FOR:
            continue
        beside = [flow.iloc[i - 1], *flow.iloc[j + 1 : j + 2]]
        if min(beside) >= ZERO_BESIDE:
            marked += list(run.index)
    return pd.DatetimeIndex(marked, tz="UTC")


def _marked(pair: dict[str, pd.DataFrame], beside: dict[str, pd.DataFrame]) -> dict[str, pd.DataFrame]:
    """The tables of both directions of a border with their doubtful zeros marked: the one place for both jobs.
    What stands ``beside`` them counts as a neighbour only and is not marked."""
    when = _doubtful(*(pd.concat([d for d in (beside[q], pair[q]) if len(d)] or [pair[q]]) for q in pair))
    return {
        q: d.assign(quality_flag=d["timestamp"].isin(when).map({True: "suspect", False: None}).astype(object))
        for q, d in pair.items()
    }


def _is_marked(d: pd.DataFrame) -> pd.Series:
    return d["quality_flag"].eq("suspect") if "quality_flag" in d else pd.Series(False, index=d.index)


def _mark_flows(tables: dict[str, pd.DataFrame], since: pd.Timestamp, now: pd.Timestamp) -> dict[str, pd.DataFrame]:
    """The new tables of the flows with their doubtful zeros marked, and the other direction's where its marks
    change. The daily run's hours count as neighbours; they are never marked."""
    done = {}
    for cc in NEIGHBOURS:
        pair = (f"flow_si_to_{cc}", f"flow_{cc}_to_si")
        if not any(q in tables for q in pair):
            continue
        held = {q: _stored(f"{q}_recent", since) for q in pair}
        new = {q: tables.get(q, held[q]) for q in pair}
        for q, d in _marked(new, {q: _by_year(q, since, now) for q in pair}).items():
            if q in tables or list(_is_marked(d)) != list(_is_marked(held[q])):
                done[q] = d
    return done


def _mark_year(q: str, year: str, df: pd.DataFrame | None = None) -> dict[str, pd.DataFrame]:
    """The daily run's tables of a border and year with their doubtful zeros marked, by the name of their query:
    ``q``, of which ``df`` is a new table not stored yet, and the other direction. The hours that only the hourly
    job has count as neighbours. Empty when the other direction is not there."""
    out, into = q.removeprefix("flow_").split("_to_")
    pair = {x: _stored(f"{x}_{year}", EVER) for x in (q, f"flow_{into}_to_{out}")}
    if df is not None:
        pair[q] = df
    if any(d.empty for d in pair.values()):
        return {}
    return _marked(pair, {x: _stored(f"{x}_recent", EVER) for x in pair})


def _hourly_values(ask, q: str, since: pd.Timestamp, now: pd.Timestamp) -> pd.DataFrame | None:
    """The table ``<q>_recent`` with what is new, or None when nothing is."""
    daily, recent = _by_year(q, since, now), _stored(f"{q}_recent", since)[["series_id", "timestamp", "value"]]
    # what the daily run brought meanwhile is the later word: it is not repeated from here, or the older
    # value would be loaded over the corrected one
    last = daily.groupby("series_id")["timestamp"].max()

    def newer(d: pd.DataFrame) -> pd.DataFrame:
        if daily.empty:
            return d
        end = d["series_id"].map(last)
        return d[end.isna() | (d["timestamp"] > end)]

    recent = newer(recent)
    missing = _missing_from(pd.concat([daily, recent], ignore_index=True), since)
    start, stop = max(since, missing - AGAIN), now.floor("15min")
    got = [parse_xml(doc, q) for doc in ask(start, stop)]
    got = [f for f in got if not f.empty]
    if not got:
        return None
    new = newer(pd.concat(got, ignore_index=True))
    new = new[(new["timestamp"] >= since) & (new["timestamp"] < now)]
    if new.empty:
        return None
    before = recent
    if q in UNFINISHED:
        new, recent = _settled(new, recent, q)
    parts = [d for d in (recent, new) if not d.empty]
    if not parts:
        return None
    out = pd.concat(parts, ignore_index=True).drop_duplicates(["series_id", "timestamp"], keep="last")
    if len(out) == len(before) and len(out.merge(before, on=["series_id", "timestamp", "value"])) == len(out):
        return None
    return out


def _still_out_until(ev: pd.DataFrame, now: pd.Timestamp) -> pd.Timestamp:
    """The announced end of what is out of service at ``now``, over the stretches that follow each other."""
    end = now
    for e in ev[ev["value"] > 0].sort_values("start").itertuples():
        if e.start <= end:
            end = max(end, e.end)
    return end.ceil("h")


def _hourly_outages(ask, q: str, since: pd.Timestamp, now: pd.Timestamp, units: dict) -> pd.DataFrame | None:
    """The table ``<q>_recent`` whole, from the first day the daily run does not have (at least yesterday) to
    the hour that is running, or None when it is as before."""
    daily, recent = _by_year(q, since, now), _stored(f"{q}_recent", since)
    start = now.normalize() - pd.Timedelta(days=1)
    if daily.empty:
        start = since
    else:
        start = max(since, min(start, daily["timestamp"].max().normalize() + pd.Timedelta(days=1)))
    stop = now.floor("h") + pd.Timedelta(hours=1)
    ev = [parse_outage(doc, units) for doc in ask(start, stop) if "Acknowledgement" not in doc[:200]]
    ev = [e for e in ev if not e.empty]
    out = pd.DataFrame()
    if ev:
        events = pd.concat(ev, ignore_index=True)
        out = outages_hourly(events, start.date(), now.date(), stop)
        if not out.empty:
            ends = {sid: _still_out_until(g, now) for sid, g in events.groupby("series_id")}
            running = (out["timestamp"] == stop - pd.Timedelta(hours=1)) & (out["value"] > 0)
            out["until"] = out["series_id"].map(ends).where(running).astype("datetime64[us, UTC]")
    # an outage that was here an hour ago and is withdrawn: say so with zeros, or its hours would stay
    gone = set(recent.loc[recent["value"] > 0, "series_id"]) - set(out["series_id"] if len(out) else ())
    if gone:
        hours = pd.date_range(start, stop, freq="h", inclusive="left")
        zeros = [pd.DataFrame({"series_id": sid, "timestamp": hours, "value": 0.0}) for sid in sorted(gone)]
        out = pd.concat([d for d in (out, *zeros) if len(d)], ignore_index=True)
    if out.empty:
        return None
    if "until" not in out:
        out["until"] = pd.Series(pd.NaT, index=out.index, dtype="datetime64[us, UTC]")
    return out


def run_hourly(opts: Options) -> list[str]:
    queries = opts.items(list(HOURLY))
    bad = [q for q in queries if q not in HOURLY]
    if bad:
        raise SystemExit(f"entsoe hourly: unknown query {bad[0]!r} (known: {', '.join(HOURLY)})")
    jobs = jobs_for(queries)
    if opts.dry_run:
        return [f"{q}_recent" for q, *_ in jobs]
    token = get_secret("ENTSOE_TOKEN")
    # slower than the daily run, which may be under way: together they stay within 400 requests a minute
    sess, lim = get_session(), RateLimiter(1.0)
    now = _utcnow()
    since = (now - HOURLY_BACK).normalize()
    written, failed, flows = [], 0, {}

    def save(df: pd.DataFrame, q: str, unit: str, cov: str, zone: str, units: dict) -> None:
        common.save_frame(df, NAME, f"{q}_recent")
        sids = df["series_id"].unique()
        write_series_meta(NAME, [_series_meta(sid, q, unit, cov, zone, units.get(sid, {})) for sid in sids])
        written.append(f"{q}_recent")

    for q, params, unit, cov, zone, _ in jobs:
        units: dict[str, dict] = {}

        def ask(start: pd.Timestamp, stop: pd.Timestamp, q=q, params=params) -> list[str]:
            docs = []
            for prm in params if isinstance(params, list) else [params]:
                r = _request(sess, lim, token, prm, q, f"{start:%Y%m%d%H%M}", f"{stop:%Y%m%d%H%M}")
                docs += payloads(r.content) if r is not None else []
            return docs

        try:
            if q.startswith("outage"):
                df = _hourly_outages(ask, q, since, now, units)
            else:
                df = _hourly_values(ask, q, since, now)
        except StopRun:
            raise RuntimeError("ENTSO-E authentication failed: check ENTSOE_TOKEN") from None
        except RequestFailed:  # what is stored stays as it is; the next hour asks again
            failed += 1
            continue
        except Exception as e:  # one query must not end the others; the response is not quoted
            log.error("%s: unusable response (%s)", q, type(e).__name__)
            failed += 1
            continue
        if df is None:
            log.info("[%s] %s: nothing new", NAME, q)
            continue
        if q.startswith("flow_"):  # judged together with the other direction
            flows[q] = df
        else:
            save(df, q, unit, cov, zone, units)
    about = {q: (unit, cov, zone) for q, _, unit, cov, zone, _ in jobs}
    for q, df in _mark_flows(flows, since, now).items():
        save(df, q, *about[q], {})
    if failed == len(jobs):
        raise RuntimeError(f"[{NAME}] all {failed} queries of the hour failed")
    return written


def _once_more(c: Chunk) -> bool:
    path = common.out_path(NAME, c.name)
    return c.name in ONCE_MORE and path.exists() and path.stat().st_mtime < ONCE_MORE[c.name].timestamp()


def run(product: str, opts: Options) -> list[str]:
    if product == "hourly":
        return run_hourly(opts)
    plan_ = [c for c in plan(product, opts) if opts.force or not _nothing_there(c)]
    plan_ = [dataclasses.replace(c, open=True) if _once_more(c) else c for c in plan_]
    if opts.dry_run:
        return run_chunks(NAME, plan_, None, opts, refresh_open_after=REFRESH_OPEN)
    token = get_secret("ENTSOE_TOKEN")
    sess, lim = get_session(), RateLimiter(0.3)
    units: dict[str, dict] = {}
    auth_failed = []

    def fetch_one(c: Chunk):
        q, params, unit, cov, zone, windows = c.item
        frames, failed, seen = [], False, {}
        refused: list[tuple[dt.date, dt.date]] = []
        todo = list(itertools.product(windows, params if isinstance(params, list) else [params]))
        while todo:
            (a, b), prm = todo.pop(0)
            try:
                r = _request(sess, lim, token, prm, q, f"{a:%Y%m%d}0000", f"{b + dt.timedelta(days=1):%Y%m%d}0000")
            except StopRun:
                auth_failed.append(True)
                raise
            except Refused as e:
                months = [w for _, ws in _chunks(a, b, "month") for w in ws]
                if not q.startswith("outage"):
                    failed = True
                elif len(months) > 1:
                    todo[:0] = [(w, prm) for w in months]
                elif isinstance(e, TooMany) and a < b:  # an outage in both halves counts once: ``outages_hourly``
                    mid = a + (b - a) // 2
                    todo[:0] = [((a, mid), prm), ((mid + dt.timedelta(days=1), b), prm)]
                else:
                    log.error("%s: %s to %s cannot be had: the hours stay unknown", c.name, a, b)
                    refused.append((a, b))
                continue
            except RequestFailed:
                failed = True
                continue
            if r is None:
                continue
            try:
                for doc in payloads(r.content):
                    if q.startswith("outage") and "Acknowledgement" not in doc[:200]:
                        frames.append(parse_outage(doc, units))
                        continue
                    f = parse_xml(doc, q, zone, units, seen)
                    if q == "afrr_price" and not f.empty:  # 4 s -> 1 min
                        f = (
                            f.assign(timestamp=f["timestamp"].dt.floor("min"))
                            .groupby(["series_id", "timestamp"], as_index=False)["value"]
                            .mean()
                        )
                    frames.append(f)
            except Exception as e:
                log.error("%s %s: unparsable response (%s)", q, a, type(e).__name__)
                failed = True
        _tell_curves(c.name, seen)
        frames = [f for f in frames if not f.empty]
        df = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
        if q.startswith("outage") and not df.empty:
            df = outages_hourly(df, windows[0][0], windows[-1][1])
        if refused and not df.empty:  # 0 would say that nothing was out
            day = df["timestamp"].dt.date
            for a, b in refused:
                df = df[(df["value"] > 0) | ~day.between(a, b)]
                day = day[df.index]
        if refused and df.empty:
            failed = True  # nothing known, and not "nothing there"
        if q.startswith("reserve") and not df.empty:  # contracts cross the year end: keep each in one chunk
            df = df[df["timestamp"].dt.year == windows[0][0].year]
        if failed and (df.empty or not c.open or c.name in ONCE_MORE):
            raise RuntimeError(f"{c.name}: incomplete, not saved (retry on the next run)")
        if df.empty:
            return None
        df = df.drop_duplicates(["series_id", "timestamp"], keep="last")
        if q.startswith("flow_"):  # by the other direction as it is stored; what is new in both is marked below
            df = _mark_year(q, c.name.rsplit("_", 1)[1], df).get(q, df)
        return df

    def after(c: Chunk, df):
        q, _, unit, cov, zone, _ = c.item
        write_series_meta(
            NAME,
            [  # as we go: gen_units runs for hours
                _series_meta(sid, q, unit, cov, zone, units.get(sid, {})) for sid in df["series_id"].unique()
            ],
        )

    written = run_chunks(NAME, plan_, fetch_one, opts, refresh_open_after=REFRESH_OPEN, after=after)
    for name in written:
        if name.startswith("flow_"):  # both directions are new now
            q, year = name.rsplit("_", 1)
            for x, d in _mark_year(q, year).items():
                if list(_is_marked(d)) != list(_is_marked(_stored(f"{x}_{year}", EVER))):
                    common.save_frame(d, NAME, f"{x}_{year}")
    if auth_failed:
        raise RuntimeError("ENTSO-E authentication failed: check ENTSOE_TOKEN")
    return written
