"""Slovenian early-warning network for environmental radiation (URSJV): gamma dose rate every 10-30 min.

Public site: https://www.radioaktivnost.si ("Trenutne vrednosti sevanja gama v okolju"). Stations come from the
site's map; values from the same query as its station chart, which accepts any date range (first stations 2004,
most later). Some stations also report precipitation.
  DoseRate     ambient gamma dose rate, nSv/h. Rain washes radon daughters out of the air, so short rises
               with precipitation are natural.
  PrecipSum    precipitation, mm

A chart query takes the server about 10 s whatever its length, so history is read in whole years, one request
at a time. The current year is read again on every run. Timestamps carry an offset and are stored in UTC as
labelled by the source; whether a label marks the start or the end of the interval is not documented.
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import re

import pandas as pd

from .common import (RateLimiter, already_done, get_session, mark_empty, parse_date, save_frame, write_series_meta)

NAME = "radioaktivnost"
DOMAIN = "environment"
DESCRIPTION = "URSJV early-warning network: gamma dose rate (and precipitation) at ~75 stations, 10-30 min, since 2004"
AUTH = None
SITE = "https://www.radioaktivnost.si/rvo_public/"
PROVENANCE = dict(
    publisher="Uprava Republike Slovenije za jedrsko varnost (URSJV, Slovenian Nuclear Safety Administration)",
    landing=SITE + "RVO/Map",
    endpoints=[SITE + "RVO/Map/GetAllMarkers", SITE + "RVO/Map/GetParameters", SITE + "Reports/GetReportData"],
    licence="not stated by the publisher; listed as a public record on podatki.gov.si",
    licence_url=SITE + "RVO/BasicInformation",
    attribution="Vir: Uprava RS za jedrsko varnost, https://www.radioaktivnost.si",
    notes="Read through the public queries of the site's station charts, not a documented API. Automatic measurements.",
    watch=["no licence stated: credit URSJV, ask before redistributing", "undocumented interface: can change"],
    checked="2026-12-19",
)
VIEW = "F4677099-DC58-44BB-A40D-3B5CFB9ACCB0"   # report view behind the station charts
VARS = {"DoseRate": ("nSv/h", "Ambient gamma dose rate"), "PrecipSum": ("mm", "Precipitation")}
log = logging.getLogger(__name__)


def _form(obj, prefix="") -> list[tuple]:
    """jQuery-style form encoding of nested objects, as the site's own page sends it."""
    out = []
    for k, v in (obj.items() if isinstance(obj, dict) else enumerate(obj)):
        name = f"{prefix}[{k}]" if prefix else k
        if isinstance(v, dict) or (isinstance(v, list) and v and isinstance(v[0], (dict, list))):
            out += _form(v, name)
        elif isinstance(v, list):
            out += [(name + "[]", x) for x in v]
        else:
            out.append((name, str(v).lower() if isinstance(v, bool) else v))
    return out


class Site:
    def __init__(self):
        self.sess, self.lim = get_session(), RateLimiter(2)
        self.sess.headers["X-Requested-With"] = "XMLHttpRequest"

    def get(self, path, **params):
        with self.lim:
            r = self.sess.get(SITE + path, params=params, timeout=90)
        r.raise_for_status()
        return r

    def stations(self) -> list[dict]:
        """Fixed stations offered by the public map, with their parameters."""
        local = self.get("RVO/Map/GetAllMarkers").json()["result"]["local"]
        places = {f["properties"]["locationId"]: f for fs in local.values() for f in fs}
        out = {}
        for loc, f in places.items():
            lon, lat = f["geometry"]["coordinates"]
            page = self.get("RVO/Map/ModalChart", locationId=loc, latitude=lat, longitude=lon).text
            m = re.search(r"measurementPoints\s*=\s*(\[.*?\]);", page, re.S)
            for p in json.loads(m.group(1)) if m else []:
                if p["IsMobileUnit"] or p["IntId"] in out:
                    continue
                cols = [x["ViewColumn"] for x in self.get("RVO/Map/GetParameters", measurementPointId=p["Id"]).json()]
                out[p["IntId"]] = {"id": p["IntId"], "name": p["Title"], "lat": lat, "lon": lon,
                                   "cols": [c for c in VARS if c in cols]}
        return [s for s in out.values() if s["cols"]]

    def first_year(self, st: dict) -> int | None:
        m = re.search(r"Date\((-?\d+)", self.get("RVO/Measurement/GetFirstMeasurementDate", parameters=st["cols"][0],
                                                mPoints=st["id"]).text)
        year = pd.Timestamp(int(m.group(1)), unit="ms").year if m else None
        return year if year and year > 1990 else None

    def values(self, st: dict, a: dt.datetime, b: dt.datetime) -> list[dict]:
        t = "DateTimeGraph"
        flt = ['{LeftExpr:"ID_MeasurementPoint", RightExpr:{ConstantValue:[%d]}, Operator:"In"}' % st["id"]] + [
            '{LeftExpr:"%s", RightExpr:{ConstantValue:"%s"}, Operator:"%s"}' % (t, d.strftime("%Y-%m-%dT%H:%M:%S.000Z"), op)
            for d, op in ((a, "GreaterOrEqual"), (b, "LessOrEqual"))]
        req = {"viewId": VIEW, "globalFilters": flt, "reportAggregationRequests": [
            {"RequestId": 1, "CrossFilters": False, "Filters": [], "GroupBy": [t, "MinutePart"], "ClusterBy": [],
             "ClusterByMaxRecords": 10, "AggregateColumns": [
                 {"BaseName": c, "AggregationType": "8" if c == "PrecipSum" else "1", "LimitDirection": "0"}
                 for c in st["cols"]]}]}
        with self.lim:
            r = self.sess.post(SITE + "Reports/GetReportData", data=_form(req), timeout=300)
        r.raise_for_status()
        j = r.json()
        if not j.get("success") or not j["result"][0].get("Success"):
            raise RuntimeError(f"radioaktivnost.si query failed for station {st['id']}: {str(j)[:300]}")
        return j["result"][0]["AggregationResultData"]["Data"]


def parse(rows: list[dict], st: dict) -> pd.DataFrame:
    out = []
    for c in st["cols"]:
        key = next((k for k in (rows[0] if rows else {}) if k.endswith("_" + c)), None)
        out += [(f"{NAME}:{st['id']}:{c}", r["DateTimeGraph"], round(r[key], 3)) for r in rows
                if key and r.get(key) is not None]
    df = pd.DataFrame(out, columns=["series_id", "timestamp", "value"])
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
    return df.drop_duplicates(["series_id", "timestamp"])


def add_arguments(p):
    p.add_argument("--start", default="2004-01-01")
    p.add_argument("--force", action="store_true")


def run(args):
    site, now = Site(), dt.datetime.now(dt.timezone.utc)
    stations = site.stations()
    log.info("%s: %d stations", NAME, len(stations))
    write_series_meta(NAME, [
        {"series_id": f"{NAME}:{s['id']}:{c}", "domain": DOMAIN, "freq": "10-30min", "unit": VARS[c][0], "variable": c,
         "label": f"{VARS[c][1]}, {s['name']}", "station_id": str(s["id"]), "station_name": s["name"],
         "lat": s["lat"], "lon": s["lon"], "region": "SI", "covariate_type": "past",
         "timestamp_note": "UTC, as labelled by the source", "provenance": f"URSJV, {SITE}RVO/Map"}
        for s in stations for c in s["cols"]])
    # newest first, so that every station has recent data early in the first long run
    for year in range(now.year, parse_date(args.start).year - 1, -1):
        for s in stations:
            name = f"{s['id']}_{year}"
            closed = year < now.year - (now.month == 1 and now.day < 8)
            if closed and already_done(NAME, name) and not args.force:
                continue
            if "first" not in s:
                s["first"] = site.first_year(s)
            if s["first"] is None or year < s["first"]:
                continue
            try:
                df = parse(site.values(s, dt.datetime(year, 1, 1), dt.datetime(year, 12, 31, 23, 59, 59)), s)
            except Exception as e:   # one bad station must not stop the rest; retried on the next run
                log.warning("%s %s: %s", NAME, name, e)
                continue
            if not df.empty:
                save_frame(df, NAME, name)
            elif closed:
                mark_empty(NAME, name)
