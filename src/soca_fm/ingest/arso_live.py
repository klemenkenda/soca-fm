"""ARSO live feeds → our own continuous archive. Run on a schedule.

Several ARSO feeds only expose a short rolling window and have no machine-
readable archive. Snapshotting them regularly is the only way to get
sub-daily data for the recent period (and going forward):

  aq     ones_zrak_urni_podatki_7dni.xml   hourly PM10/PM2.5/NO2/NOx/O3/SO2/CO/benzene,
                                           ~24 stations, last 7 days       → run ≥ weekly
  meteo  observationAms_si_latest.xml      ~92 automatic stations, latest obs
                                           → every 30 min (arso_meteo archive lags ~1 day)
  hydro  hidro_podatki_zadnji.xml          ~193 river/sea gauges, latest value
                                           → every 30 min (or arso_hydro --mode recent weekly)

Raw XML snapshots are kept under raw/arso_live/files/ and parsed to tidy frames.
Suggested schedule (Windows Task Scheduler / cron):
  python -m soca_fm.ingest arso_live --feeds aq            daily
  python -m soca_fm.ingest arso_live --feeds meteo,hydro   every 30 min
  python -m soca_fm.ingest arso_hydro --mode recent        weekly
"""
from __future__ import annotations

import datetime as dt
import logging
import xml.etree.ElementTree as ET

import pandas as pd

from .common import get_session, save_frame, save_raw, write_series_meta

NAME = "arso_live"
DOMAIN = "aq"
DESCRIPTION = "Snapshot ARSO rolling feeds (7-day hourly AQ, latest meteo obs, latest hydro) into an archive"
AUTH = None

FEEDS = {
    "aq": "https://www.arso.gov.si/xml/zrak/ones_zrak_urni_podatki_7dni.xml",
    "meteo": "https://meteo.arso.gov.si/uploads/probase/www/observ/surface/text/sl/observationAms_si_latest.xml",
    "hydro": "https://www.arso.gov.si/xml/vode/hidro_podatki_zadnji.xml",
}
AQ_VARS = ["pm10", "pm2.5", "no2", "nox", "o3", "so2", "co", "benzen"]
METEO_VARS = ["t", "rh", "p", "msl", "dd_val", "ff_val", "ffavg_val", "ffmax_val", "rr_val",
              "gSunRadavg", "difSunRadavg", "snow", "vis_val", "tw"]
HYDRO_VARS = {"vodostaj": "water_level_cm", "pretok": "discharge_m3s", "temp_vode": "water_temp_c"}
log = logging.getLogger(__name__)


def _num(x):
    try:
        return float(str(x).replace(",", ".").replace("<", "").strip())
    except (TypeError, ValueError):
        return None


def _cet(s: str):
    """ARSO local timestamp in CET (UTC+1, no DST) → UTC."""
    ts = pd.to_datetime(s, errors="coerce", dayfirst=("." in s))
    return None if pd.isna(ts) else (ts - pd.Timedelta(hours=1)).tz_localize("UTC")


def parse_aq(root):
    rows, meta = [], {}
    for p in root.iter("postaja"):
        sifra = p.get("sifra")
        ts = _cet(p.findtext("datum_do") or "")  # end of the averaging hour
        if ts is None:
            continue
        for v in AQ_VARS:
            val = _num(p.findtext(v))
            if val is not None:
                sid = f"arso:aq:{sifra}:{v.replace('.', '')}:1h"
                rows.append((sid, ts, val))
                meta[sid] = {"series_id": sid, "domain": "aq", "station_id": sifra,
                             "station_name": p.findtext("merilno_mesto"),
                             "lat": p.get("wgs84_sirina"), "lon": p.get("wgs84_dolzina"),
                             "pollutant": v, "unit": "mg/m3" if v == "co" else "µg/m3",
                             "freq": "1h", "time_label": "end of hour"}
    return pd.DataFrame(rows, columns=["series_id", "timestamp", "value"]), list(meta.values())


def parse_meteo(root):
    rows, meta = [], {}
    for m in root.iter("metData"):
        sid0 = (m.findtext("domain_meteosiId") or m.findtext("domain_shortTitle") or "").strip("_ ")
        ts = pd.to_datetime((m.findtext("valid_UTC") or "").replace(" UTC", ""),
                            format="%d.%m.%Y %H:%M", errors="coerce")
        if pd.isna(ts) or not sid0:
            continue
        ts = ts.tz_localize("UTC")
        for v in METEO_VARS:
            val = _num(m.findtext(v))
            if val is not None:
                sid = f"arso:obs:{sid0}:{v}"
                rows.append((sid, ts, val))
                meta[sid] = {"series_id": sid, "domain": "meteo", "station_id": sid0,
                             "station_name": m.findtext("domain_longTitle"),
                             "lat": m.findtext("domain_lat"), "lon": m.findtext("domain_lon"),
                             "elevation": m.findtext("domain_altitude"), "variable": v}
    return pd.DataFrame(rows, columns=["series_id", "timestamp", "value"]), list(meta.values())


def parse_hydro(root):
    rows, meta = [], {}
    for p in root.iter("postaja"):
        sifra = p.get("sifra")
        ts = _cet(p.findtext("datum_cet") or "")
        if ts is None:
            continue
        for tag, var in HYDRO_VARS.items():
            val = _num(p.findtext(tag))
            if val is not None:
                sid = f"arso:hydro:surface:{sifra}:{var}:live"
                rows.append((sid, ts, val))
                meta[sid] = {"series_id": sid, "domain": "hydro", "station_id": sifra,
                             "station_name": p.findtext("merilno_mesto"), "water_body": p.findtext("reka"),
                             "lat": p.get("wgs84_sirina"), "lon": p.get("wgs84_dolzina"), "variable": var}
    return pd.DataFrame(rows, columns=["series_id", "timestamp", "value"]), list(meta.values())


PARSERS = {"aq": parse_aq, "meteo": parse_meteo, "hydro": parse_hydro}


def add_arguments(p):
    p.add_argument("--feeds", default="aq,meteo,hydro")


def run(args):
    sess = get_session()
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M")
    for feed in args.feeds.split(","):
        r = sess.get(FEEDS[feed], timeout=120)
        r.raise_for_status()
        save_raw(r.content, NAME, f"{feed}/{stamp[:8]}/{feed}_{stamp}.xml")
        df, meta = PARSERS[feed](ET.fromstring(r.content))
        save_frame(df, NAME, f"{feed}_{stamp}")
        write_series_meta(NAME, meta)
