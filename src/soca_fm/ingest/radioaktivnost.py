"""Slovenian early-warning network for environmental radiation (URSJV): gamma dose rate every 10-30 min.

Public site: https://www.radioaktivnost.si ("Trenutne vrednosti sevanja gama v okolju"). Stations come from the
site's map; values from the same query as its station chart, which accepts any date range (first stations 2004,
most later). Some stations also report precipitation.
  DoseRate     ambient gamma dose rate, nSv/h. Rain washes radon daughters out of the air, so short rises
               with precipitation are natural.
  PrecipSum    precipitation, mm

A chart query takes the server about 10 s whatever its length, so history is read in whole years, one request
at a time. The current year is read again on every run. Timestamps carry an offset and are stored in UTC as
labelled by the source; whether a label marks the start or the end of the interval is not documented. Until
2 September 2018 the source's labels are one hour late (D-158): stored as they came, with a note on the page.

  latest     (product; the old ``--latest``) the last hours of dose rate at all known stations in one request
             (~10 s), for the warnings on the sensor map; every 30 min. Kept for two days in
             _polls/live/latest.parquet; the daily run writes the same readings to the archive.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import os
import re
import time
from pathlib import Path

import pandas as pd

from .chunks import SKIPPED, Chunk, run_chunks
from .common import RateLimiter, record_retrieval, source_dir, write_series_meta
from .common import _replace as replace_file  # atomic, patient with a reader on Windows
from .contract import Alias, Connector, Options, Product
from .http import calm_session
from .meta import SeriesMeta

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
VIEW = "F4677099-DC58-44BB-A40D-3B5CFB9ACCB0"  # report view behind the station charts
VARS = {"DoseRate": ("nSv/h", "Ambient gamma dose rate"), "PrecipSum": ("mm", "Precipitation")}
POLL_H, KEEP_H = 6, 48
START = dt.date(2004, 1, 1)
REFRESH_OPEN = dt.timedelta(hours=1)  # an open year is read again by every run of the job (daily)
log = logging.getLogger(__name__)

SPEC = Connector(
    name=NAME,
    domain=DOMAIN,
    title=DESCRIPTION,
    auth=AUTH,
    provenance=PROVENANCE,
    products=[
        # one file per station and year; the stations come from the site's map (or, offline, from series.jsonl)
        Product(
            "archive",
            mode="periodic",
            every=dt.timedelta(days=1),
            job="radioaktivnost",
            title="Radiation monitoring network",
            timeout=dt.timedelta(minutes=2880),
            late=dt.timedelta(minutes=4500),
        ),  # planned from the stations of the last run
        Product(
            "latest",
            mode="periodic",
            every=dt.timedelta(minutes=30),
            job="radioaktivnost_live",
            args="--latest",
            title="Radiation: latest readings for the warnings",
            timeout=dt.timedelta(minutes=15),
            chunked=False,
        ),
    ],
    default=("archive",),
    aliases=[Alias("--latest", to="product", value="latest", takes_value=False)],
)


def _form(obj, prefix="") -> list[tuple]:
    """jQuery-style form encoding of nested objects, as the site's own page sends it."""
    out = []
    for k, v in obj.items() if isinstance(obj, dict) else enumerate(obj):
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
        self.sess, self.lim = calm_session(), RateLimiter(2)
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
                out[p["IntId"]] = {
                    "id": p["IntId"],
                    "name": p["Title"],
                    "lat": lat,
                    "lon": lon,
                    "cols": [c for c in VARS if c in cols],
                }
        return [s for s in out.values() if s["cols"]]

    def first_year(self, st: dict) -> int | None:
        m = re.search(
            r"Date\((-?\d+)",
            self.get("RVO/Measurement/GetFirstMeasurementDate", parameters=st["cols"][0], mPoints=st["id"]).text,
        )
        year = pd.Timestamp(int(m.group(1)), unit="ms").year if m else None
        return year if year and year > 1990 else None

    def values(self, st: dict, a: dt.datetime, b: dt.datetime) -> list[dict]:
        return self.query([st["id"]], st["cols"], a, b)

    def query(self, ids: list[int], cols: list[str], a: dt.datetime, b: dt.datetime, by_station=False) -> list[dict]:
        t = "DateTimeGraph"
        flt = ['{LeftExpr:"ID_MeasurementPoint", RightExpr:{ConstantValue:%s}, Operator:"In"}' % json.dumps(ids)] + [
            '{LeftExpr:"%s", RightExpr:{ConstantValue:"%s"}, Operator:"%s"}'
            % (t, d.strftime("%Y-%m-%dT%H:%M:%S.000Z"), op)
            for d, op in ((a, "GreaterOrEqual"), (b, "LessOrEqual"))
        ]
        req = {
            "viewId": VIEW,
            "globalFilters": flt,
            "reportAggregationRequests": [
                {
                    "RequestId": 1,
                    "CrossFilters": False,
                    "Filters": [],
                    "GroupBy": ["ID_MeasurementPoint"] * by_station + [t, "MinutePart"],
                    "ClusterBy": [],
                    "ClusterByMaxRecords": 10,
                    "AggregateColumns": [
                        {"BaseName": c, "AggregationType": "8" if c == "PrecipSum" else "1", "LimitDirection": "0"}
                        for c in cols
                    ],
                }
            ],
        }
        with self.lim:
            r = self.sess.post(SITE + "Reports/GetReportData", data=_form(req), timeout=300)
        r.raise_for_status()
        j = r.json()
        if not j.get("success") or not j["result"][0].get("Success"):
            raise RuntimeError(f"radioaktivnost.si query failed for stations {str(ids)[:60]}: {str(j)[:300]}")
        return j["result"][0]["AggregationResultData"]["Data"]


def parse(rows: list[dict], st: dict) -> pd.DataFrame:
    out = []
    for c in st["cols"]:
        key = next((k for k in (rows[0] if rows else {}) if k.endswith("_" + c)), None)
        out += [
            (f"{NAME}:{st['id']}:{c}", r["DateTimeGraph"], round(r[key], 3))
            for r in rows
            if key and r.get(key) is not None
        ]
    df = pd.DataFrame(out, columns=["series_id", "timestamp", "value"])
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
    return df.drop_duplicates(["series_id", "timestamp"])


def poll_latest(site: Site, now: dt.datetime) -> int:
    """Dose rate of the last hours at every station of series.jsonl, merged into the two-day live file."""
    ids = []
    with (source_dir(NAME) / "series.jsonl").open(encoding="utf-8") as f:
        for line in f:
            m = json.loads(line) if line.strip() else {}
            if m.get("variable") == "DoseRate":
                ids.append(int(m["station_id"]))
    rows = site.query(sorted(ids), ["DoseRate"], now - dt.timedelta(hours=POLL_H), now, by_station=True)
    by_id: dict[int, list] = {}
    for r in rows:
        by_id.setdefault(r["ID_MeasurementPoint"], []).append(r)
    frames = [parse(rs, {"id": i, "cols": ["DoseRate"]}) for i, rs in by_id.items()]
    new = pd.concat([f for f in frames if len(f)], ignore_index=True) if any(len(f) for f in frames) else None
    if new is None:
        raise RuntimeError(f"radioaktivnost.si returned no dose rate for the last {POLL_H} h")
    path = source_dir(NAME) / "_polls" / "live" / "latest.parquet"
    path.parent.mkdir(parents=True, exist_ok=True)
    df = pd.concat([pd.read_parquet(path), new], ignore_index=True) if path.exists() else new
    df = df[df["timestamp"] >= pd.Timestamp(now) - pd.Timedelta(hours=KEEP_H)]
    df = df.drop_duplicates(["series_id", "timestamp"], keep="last").sort_values(["series_id", "timestamp"])
    tmp = path.with_suffix(".tmp")
    df.to_parquet(tmp, index=False)
    for i in range(10):  # Windows refuses to replace a file while the dashboard reads it
        try:
            os.replace(tmp, path)
            break
        except PermissionError:
            if i == 9:
                raise
            time.sleep(0.5)
    record_retrieval(NAME, path, chunk="_polls/latest", df=new)
    stage_days(df, new)
    log.info(
        "%s: %d readings, %d of %d stations in the last %d h",
        NAME,
        len(new),
        new["series_id"].nunique(),
        len(ids),
        POLL_H,
    )
    return len(new)


def stage_days(df: pd.DataFrame, new: pd.DataFrame) -> list[Path]:
    """Hand the readings to the loader: one table per UTC day, ``_polls/<day>/latest.parquet``, written
    again at every poll that brought readings of that day (the loader takes the newest content; the
    latest value wins). ``df`` is the live file after the poll, ``new`` what this poll brought. A day of
    the live file that has no table yet is written too, so the first poll brings in all it holds.

    Without this the store saw radiation only once a day, through the year tables of the archive job."""
    root = source_dir(NAME) / "_polls"
    day_of = df["timestamp"].dt.strftime("%Y%m%d")
    days = set(new["timestamp"].dt.strftime("%Y%m%d")) | {
        d for d in set(day_of) if not (root / d / "latest.parquet").exists()
    }
    out = []
    for day in sorted(days):
        rows = df[day_of == day]
        if rows.empty:
            continue
        path = root / day / "latest.parquet"
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name("latest.parquet.part")
        rows.to_parquet(tmp, index=False)
        replace_file(tmp, path)
        record_retrieval(NAME, path, chunk=f"_polls/{day}/latest", df=rows)
        out.append(path)
    return out


def cached_stations() -> list[dict]:
    """The stations of the last run, from series.jsonl: {"id", "cols"}. Empty before the first run."""
    path = source_dir(NAME) / "series.jsonl"
    cols: dict[int, set] = {}
    if path.exists():
        with path.open(encoding="utf-8") as f:
            for line in f:
                m = json.loads(line) if line.strip() else {}
                if m.get("variable") in VARS and m.get("station_id"):
                    cols.setdefault(int(m["station_id"]), set()).add(m["variable"])
    return [{"id": i, "cols": [c for c in VARS if c in cs]} for i, cs in sorted(cols.items())]


def chunks_of(stations: list[dict], opts: Options) -> list[Chunk]:
    """One file per station and year, newest year first, so that every station has recent data early in the
    first long run. The current year is open; so is the previous one until 8 January."""
    open_from = opts.today.year - (opts.today.month == 1 and opts.today.day < 8)
    first, last = (opts.start or START).year, (opts.end or opts.today).year
    return [
        Chunk(f"{s['id']}_{y}", dt.date(y, 1, 1), dt.date(y, 12, 31), y >= open_from, s)
        for y in range(last, first - 1, -1)
        for s in stations
    ]


def plan(product: str, opts: Options) -> list[Chunk]:
    """The archive of the stations of the last run (offline: they are read from series.jsonl)."""
    return chunks_of(cached_stations(), opts)


def run(product: str, opts: Options) -> list[str] | None:
    if product == "latest":
        if not opts.dry_run:
            poll_latest(Site(), dt.datetime.now(dt.timezone.utc))
        return [] if opts.dry_run else None
    if opts.dry_run:
        return run_chunks(NAME, plan(product, opts), None, opts, refresh_open_after=REFRESH_OPEN)
    site = Site()
    stations = site.stations()
    log.info("%s: %d stations", NAME, len(stations))
    write_series_meta(
        NAME,
        [
            SeriesMeta(
                f"{NAME}:{s['id']}:{c}",
                domain=DOMAIN,
                station_id=str(s["id"]),
                station_name=s["name"],
                variable=c,
                unit=VARS[c][0],
                lat=s["lat"],
                lon=s["lon"],
                time_source="feed",
                extra={
                    "freq": "10-30min",
                    "label": f"{VARS[c][1]}, {s['name']}",
                    "region": "SI",
                    "covariate_type": "past",
                    "timestamp_note": "UTC, as labelled by the source",
                    "provenance": f"URSJV, {SITE}RVO/Map",
                },
            )
            for s in stations
            for c in s["cols"]
        ],
    )

    def fetch_one(c: Chunk):
        s, year = c.item, c.start.year
        if "first" not in s:
            s["first"] = site.first_year(s)
            if s["first"] is None:
                log.warning("%s station %s: no first measurement date, skipped", NAME, s["id"])
        if s["first"] is None:
            return SKIPPED  # not known when it began: asked again, nothing marked
        if year < s["first"]:
            return None  # before the station existed
        return parse(site.values(s, dt.datetime(year, 1, 1), dt.datetime(year, 12, 31, 23, 59, 59)), s)

    # the open years are read again on every scheduled run; a failed station-year is logged and read again next run
    # a closed year without values is marked empty by the runner and not asked again
    return run_chunks(NAME, chunks_of(stations, opts), fetch_one, opts, refresh_open_after=REFRESH_OPEN)
