"""EEA Air Quality Download Service — all Slovenian sampling points. No auth.

  POST https://eeadmz1-downloads-api-appservice.azurewebsites.net/ParquetFile/urls
       {"countries":["SI"], "cities":[], "pollutants":[<URIs>], "dataset":1|2|3,
        "dateTimeStart":..., "dateTimeEnd":..., "aggregationType":"hour"|"day"|null,
        "source":"Api"}  -> text/csv list of parquet URLs (one per sampling point × pollutant)

  dataset 1 = E2a      up-to-date, unverified (current year)
          2 = E1a      verified (2013 → last reported year)
          3 = Airbase  historical (2002–2012)

ARSO's own hourly archive is not machine-readable, so this is THE historical AQ
source (it is ARSO's officially reported data). Each parquet file holds the full
record for one sampling point/pollutant; the date filter only selects files.
Columns: Samplingpoint, Pollutant, Start, End, Value, Unit, AggType, Validity,
Verification, ResultTime, DataCapture, FkObservationLog.
Validity (1 valid, 2/3 valid with notes, -1 invalid, -99 maintenance) and
Verification are kept as quality_flag "validity/verification" — never dropped.

Requires pyarrow to convert to tidy form (raw parquet is always stored).
Station coordinates (--stations-only refreshes them without downloading data):
  1. EEA PanEuropean_metadata.csv (complete, but often 403/503), else
  2. TOAR-II station register (FZ Jülich, EEA-derived; ~30 of the SI EoI codes):
     https://toar-data.fz-juelich.de/api/v2/stationmeta/?country=SI&limit=None
License: CC BY 4.0 (EEA).
"""
from __future__ import annotations

import datetime as dt
import io
import logging

import pandas as pd

from .common import (HAS_PARQUET, RateLimiter, already_done, get_session, record_retrieval, save_frame,
                     source_dir, write_series_meta)

NAME = "eea_aq"
DOMAIN = "aq"
DESCRIPTION = "EEA air quality (ARSO-reported) for all SI sampling points: PM10, PM2.5, NO2, O3, SO2, CO, benzene (2002→)"
AUTH = None
PROVENANCE = dict(
    publisher="European Environment Agency (EEA); Slovenian data reported by ARSO under the Ambient Air Quality "
              "Directives",
    landing="https://eeadmz1-downloads-webapp.azurewebsites.net/",
    endpoints=["https://eeadmz1-downloads-api-appservice.azurewebsites.net/ParquetFile/urls",
               "https://discomap.eea.europa.eu/map/fme/metadata/PanEuropean_metadata.csv",
               "https://toar-data.fz-juelich.de/api/v2/stationmeta/"],
    licence="CC BY 4.0 (EEA); station coordinates from TOAR-II also CC BY 4.0",
    licence_url="https://www.eea.europa.eu/en/legal-notice",
    attribution="European Environment Agency, Air Quality Download Service (data reported by ARSO). "
                "Station coordinates where EEA has none: TOAR-II database, https://toar-data.fz-juelich.de "
                "(terms: https://toar-data.fz-juelich.de/footer/terms-of-use.html)",
    checked="2026-12-19",
)

API = "https://eeadmz1-downloads-api-appservice.azurewebsites.net"
POLLUTANTS = {"PM10": 5, "PM2.5": 6001, "NO2": 8, "O3": 7, "SO2": 1, "CO": 10, "NOX": 9,
              "C6H6": 20}
DATASETS = {1: "E2a", 2: "E1a", 3: "Airbase"}
META_URL = "https://discomap.eea.europa.eu/map/fme/metadata/PanEuropean_metadata.csv"
TOAR_URL = "https://toar-data.fz-juelich.de/api/v2/stationmeta/"
log = logging.getLogger(__name__)


# years to scan per dataset (the service returns nothing for long windows)
YEARS = {3: range(1990, 2013), 2: range(2013, dt.date.today().year + 1),
         1: range(dt.date.today().year - 1, dt.date.today().year + 1)}


def parquet_urls(sess, dataset: int, pollutants: list[str], agg: str, year: int) -> list[str]:
    body = {"countries": ["SI"], "cities": [],
            "pollutants": [f"http://dd.eionet.europa.eu/vocabulary/aq/pollutant/{POLLUTANTS[p]}"
                           for p in pollutants],
            "dataset": dataset,
            "dateTimeStart": f"{year}-01-01T00:00:00Z",
            "dateTimeEnd": f"{year}-12-31T23:59:59Z",
            "aggregationType": agg, "source": "Api"}
    r = sess.post(f"{API}/ParquetFile/urls", json=body, timeout=300)
    r.raise_for_status()
    return [l.strip() for l in r.content.decode("utf-8-sig").splitlines()
            if l.strip().startswith("http")]


def to_tidy(path) -> pd.DataFrame:
    df = pd.read_parquet(path)
    pol = {v: k for k, v in POLLUTANTS.items()}
    code = df["Pollutant"].astype(int).map(lambda c: pol.get(c, str(c)))
    agg = df["AggType"].astype(str)
    sp = df["Samplingpoint"].astype(str).str.replace("SI/", "", regex=False)
    return pd.DataFrame({
        "series_id": "eea:aq:" + sp + ":" + code + ":" + agg,
        "timestamp": pd.to_datetime(df["Start"], utc=True),
        "value": df["Value"],
        "quality_flag": df["Validity"].astype(str) + "/" + df["Verification"].astype(str),
    })


def station_metadata(sess) -> pd.DataFrame | None:
    try:
        r = sess.get(META_URL, timeout=120)
        r.raise_for_status()
        m = pd.read_csv(io.BytesIO(r.content), dtype=str, sep=None, engine="python")
        mask = m.apply(lambda c: c.astype(str).str.startswith("SI")).any(axis=1)
        return m[mask]
    except Exception as e:
        log.warning("EEA station metadata unavailable (%s); coords can be joined later "
                    "(arso_live aq feed also carries coords of ARSO stations)", e)
        return None


def station_coords(sess, meta: pd.DataFrame | None = None) -> pd.DataFrame:
    """code, name, lat, lon, station_type, area, coord_source per SI EoI station code."""
    rows = {}
    if meta is not None and {"AirQualityStationEoICode", "Latitude", "Longitude"} <= set(meta.columns):
        for r in meta.drop_duplicates("AirQualityStationEoICode").itertuples():
            rows[r.AirQualityStationEoICode] = {
                "code": r.AirQualityStationEoICode, "name": None,
                "lat": float(r.Latitude), "lon": float(r.Longitude),
                "station_type": getattr(r, "AirQualityStationType", None),
                "area": getattr(r, "AirQualityStationArea", None), "coord_source": "EEA metadata"}
    try:
        r = sess.get(TOAR_URL, params={"country": "SI", "limit": "None"}, timeout=120)
        r.raise_for_status()
        for st in r.json():
            c = st.get("coordinates") or {}
            for code in st.get("codes") or []:
                if not str(code).startswith("SI0") or c.get("lat") is None:
                    continue
                rec = rows.setdefault(code, {"code": code, "lat": float(c["lat"]), "lon": float(c["lng"]),
                                             "station_type": st.get("type"), "area": st.get("type_of_area"),
                                             "coord_source": "TOAR-II (EEA)"})
                rec["name"] = rec.get("name") or st.get("name")
    except Exception as e:
        log.warning("TOAR-II station register unavailable: %s", e)
    return pd.DataFrame(list(rows.values()))


def update_series_coords(st: pd.DataFrame) -> tuple[int, list[str]]:
    """Write coordinates/names into existing series metadata; returns (#series, codes still missing)."""
    import json
    path = source_dir(NAME) / "series.jsonl"
    if not path.exists() or st.empty:
        return 0, []
    lut = {r["code"]: r for r in st.to_dict("records")}
    recs, missing = [], set()
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        m = json.loads(line)
        c = lut.get(m.get("station_code"))
        if not c:
            missing.add(m.get("station_code"))
            continue
        recs.append({"series_id": m["series_id"], "lat": c["lat"], "lon": c["lon"],
                     "coord_source": c["coord_source"],
                     **({"station_name": c["name"]} if c.get("name") else {}),
                     **({"station_type": c["station_type"]} if c.get("station_type") else {})})
    write_series_meta(NAME, recs)
    return len(recs), sorted(x for x in missing if x)


def add_arguments(p):
    p.add_argument("--datasets", default="3,2,1", help="1=E2a (recent), 2=E1a (verified), 3=Airbase")
    p.add_argument("--pollutants", default=",".join(POLLUTANTS))
    p.add_argument("--agg", default=None, choices=["hour", "day"],
                   help="restrict to hourly or daily series (default: all)")
    p.add_argument("--force", action="store_true")
    p.add_argument("--stations-only", action="store_true",
                   help="only refresh station coordinates in the series metadata")


def run(args):
    sess, lim = get_session(), RateLimiter(0.2)
    pols = args.pollutants.split(",")
    meta = station_metadata(sess)
    if meta is not None:
        meta.to_csv(source_dir(NAME) / "stations_eea.csv", index=False)
    if args.stations_only:
        st = station_coords(sess, meta)
        if not st.empty:
            st.to_csv(source_dir(NAME) / "station_coords.csv", index=False)
        n, missing = update_series_coords(st)
        log.info("station coordinates: %d codes known (%s); %d series updated; still missing: %s",
                 len(st), st["coord_source"].value_counts().to_dict() if not st.empty else {}, n,
                 " ".join(missing) or "none")
        return
    for ds in [int(x) for x in args.datasets.split(",")]:
        # the service returns nothing for aggregationType=null or multi-year
        # windows → query per aggregation type and per year, then de-duplicate
        urls = sorted({u for agg in ([args.agg] if args.agg else ["hour", "day"])
                       for y in YEARS[ds] for u in parquet_urls(sess, ds, pols, agg, y)})
        log.info("%s: %d parquet files", DATASETS[ds], len(urls))
        fdir = source_dir(NAME) / "files" / DATASETS[ds]
        fdir.mkdir(parents=True, exist_ok=True)
        for url in urls:
            fname = url.rsplit("/", 1)[-1]
            local = fdir / fname
            refresh = ds == 1  # E2a files grow daily; verified/historical are static
            if not local.exists() or args.force or refresh:
                with lim:
                    r = sess.get(url, timeout=300)
                if r.status_code != 200:
                    log.error("%s: HTTP %s", url, r.status_code)
                    continue
                local.write_bytes(r.content)
                record_retrieval(NAME, local, chunk=f"files/{DATASETS[ds]}/{fname}", content=r.content)
            name = f"{DATASETS[ds]}_{fname.replace('.parquet', '')}"
            if not HAS_PARQUET or (already_done(NAME, name) and not (args.force or refresh)):
                continue
            df = to_tidy(local)
            save_frame(df, NAME, name)
            write_series_meta(NAME, [
                {"series_id": sid, "domain": DOMAIN, "dataset": DATASETS[ds],
                 "sampling_point": sid.split(":")[2], "station_code": sid.split(":")[2].split("_")[0].replace("SPO-", ""),
                 "pollutant": sid.split(":")[3],
                 "freq": {"hour": "1h", "day": "1D"}.get(sid.split(":")[4], sid.split(":")[4]),
                 "unit": "mg/m3" if sid.split(":")[3] == "CO" else "µg/m3"}
                for sid in df["series_id"].unique()])
    if not HAS_PARQUET:
        log.warning("pyarrow missing: parquet files downloaded but not converted "
                    "(pip install pyarrow, then re-run)")
