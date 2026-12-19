"""ARSO live feeds → our own continuous archive. Run on a schedule.

Several ARSO feeds only expose a short rolling window and have no machine-
readable archive. Snapshotting them regularly is the only way to get
sub-daily data for the recent period (and going forward):

  aq     ones_zrak_urni_podatki_7dni.xml   hourly PM10/PM2.5/NO2/NOx/O3/SO2/CO/benzene,
                                           ~24 stations, last 7 days       → run ≥ weekly
  aq_daily ones_zrak_dnevni_podatki_zadnji.xml  ARSO's official daily statistics for the
                                           previous day: PM10/PM2.5/SO2 daily means, max hourly
                                           NO2/O3/SO2, max 8-h O3/CO, ~24 stations → daily
  meteo  observationAms_si_latest.xml      ~92 automatic stations, latest obs
                                           → every 30 min (arso_meteo archive lags ~1 day)
  hydro  hidro_podatki_zadnji.xml          ~193 river/sea gauges, latest value
                                           → every 30 min (or arso_hydro --mode recent weekly)

Raw XML snapshots are kept under raw/arso_live/files/ and parsed to tidy frames.
Either schedule single runs (Task Scheduler / cron), or keep one process running:
  python -m soca_fm.ingest arso_live --loop                every feed at its own interval
                                                           (EVERY_MIN: aq, aq_daily 6 h; meteo, hydro 30 min)
In loop mode each snapshot is staged under raw/arso_live/_polls/<day>/ and at the first
poll of a new UTC day the previous day is merged into <feed>_<YYYYMMDD>.parquet with
repeated values (overlapping windows) removed.
"""
from __future__ import annotations

import datetime as dt
import gzip
import logging
import os
import shutil
import time
import xml.etree.ElementTree as ET

import pandas as pd

from ._arso_net import arso_session, turn
from .common import out_path, record_retrieval, save_frame, save_raw, source_dir, write_series_meta

NAME = "arso_live"
DOMAIN = "aq"
DESCRIPTION = "Snapshot ARSO rolling feeds (7-day hourly AQ, latest meteo obs, latest hydro) into an archive"
AUTH = None
PROVENANCE = dict(
    publisher="Agencija Republike Slovenije za okolje (ARSO, Slovenian Environment Agency)",
    landing="https://meteo.arso.gov.si/met/sl/weather/observ/surface/",
    endpoints=["https://www.arso.gov.si/xml/zrak/ones_zrak_urni_podatki_7dni.xml",
               "https://www.arso.gov.si/xml/zrak/ones_zrak_dnevni_podatki_zadnji.xml",
               "https://meteo.arso.gov.si/uploads/probase/www/observ/surface/text/sl/observationAms_si_latest.xml",
               "https://www.arso.gov.si/xml/vode/hidro_podatki_zadnji.xml"],
    docs="https://www.arso.gov.si/zrak/kakovost%20zraka/podatki/",
    licence="CC BY 4.0 (ARSO lists its monitoring data on OPSI as 'Priznanje avtorstva (CC BY 4.0)', "
            "no restrictions, cite the source); the ARSO pages themselves state no licence",
    licence_url="https://podatki.gov.si/dataset/podatki-o-meritvah-na-samodejnih-meteoroloskih-postajah",
    attribution="Vir: ARSO",
    notes="Rolling feeds (latest value, 7-day AQ window): the archive exists only through our own polling, so the "
          "provenance records are the only evidence of when each value was seen.",
    checked="2026-12-19",
)

FEEDS = {
    "aq": "https://www.arso.gov.si/xml/zrak/ones_zrak_urni_podatki_7dni.xml",
    "aq_daily": "https://www.arso.gov.si/xml/zrak/ones_zrak_dnevni_podatki_zadnji.xml",
    "meteo": "https://meteo.arso.gov.si/uploads/probase/www/observ/surface/text/sl/observationAms_si_latest.xml",
    "hydro": "https://www.arso.gov.si/xml/vode/hidro_podatki_zadnji.xml",
}
AQ_VARS = ["pm10", "pm2.5", "no2", "nox", "o3", "so2", "co", "benzen"]
AQ_DAILY_VARS = ["pm10_dnevna", "pm2.5_dnevna", "so2_dnevna", "no2_max_urna", "o3_max_urna", "so2_max_urna",
                 "o3_max_8urna", "co_max_8urna"]
DAILY_STAT = {"dnevna": "mean", "max_urna": "max1h", "max_8urna": "max8h"}
EVERY_MIN = {"aq": 360, "aq_daily": 360, "meteo": 30, "hydro": 30}
METEO_VARS = ["t", "rh", "p", "msl", "dd_val", "ff_val", "ffavg_val", "ffmax_val", "rr_val",
              "gSunRadavg", "difSunRadavg", "snow", "vis_val", "tw"]
HYDRO_VARS = {"vodostaj": "water_level_cm", "pretok": "discharge_m3s", "temp_vode": "water_temp_c",
              # sea buoy 9400 (OB Piran, NIB): wave direction is only published in this feed
              "znacilna_visina_valov": "wave_height_m", "smer_valovanja": "wave_dir_deg"}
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


def parse_aq_daily(root):
    """Previous day's official statistics; timestamp = the (CET) day at 00:00 UTC."""
    rows, meta = [], {}
    for p in root.iter("postaja"):
        sifra = p.get("sifra")
        day = pd.to_datetime(p.findtext("datum") or "", errors="coerce")
        if pd.isna(day):
            continue
        ts = day.tz_localize("UTC")
        for v in AQ_DAILY_VARS:
            val = _num(p.findtext(v))
            if val is None:
                continue
            pol, stat = v.split("_", 1)
            stat = DAILY_STAT[stat]
            sid = f"arso:aq:{sifra}:{pol.replace('.', '')}:1d_{stat}"
            rows.append((sid, ts, val))
            meta[sid] = {"series_id": sid, "domain": "aq", "station_id": sifra,
                         "station_name": p.findtext("merilno_mesto"),
                         "lat": p.get("wgs84_sirina"), "lon": p.get("wgs84_dolzina"),
                         "pollutant": pol, "statistic": stat, "unit": "mg/m3" if pol == "co" else "µg/m3",
                         "freq": "1d", "time_label": "calendar day (CET)"}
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
        # three high-water thresholds, published for the station's leading quantity only
        high = {var: [_num(p.findtext(f"{n}_vv_{tag}")) for n in ("prvi", "drugi", "tretji")]
                for tag, var in (("vodostaj", "water_level_cm"), ("pretok", "discharge_m3s"))}
        for tag, var in HYDRO_VARS.items():
            val = _num(p.findtext(tag))
            if val is not None:
                sid = f"arso:hydro:surface:{sifra}:{var}:live"
                rows.append((sid, ts, val))
                meta[sid] = {"series_id": sid, "domain": "hydro", "station_id": sifra,
                             "station_name": p.findtext("merilno_mesto"), "water_body": p.findtext("reka"),
                             "lat": p.get("wgs84_sirina"), "lon": p.get("wgs84_dolzina"), "variable": var}
                if None not in high.get(var, [None]):
                    meta[sid]["high_water"] = high[var]
    return pd.DataFrame(rows, columns=["series_id", "timestamp", "value"]), list(meta.values())


PARSERS = {"aq": parse_aq, "aq_daily": parse_aq_daily, "meteo": parse_meteo, "hydro": parse_hydro}


def add_arguments(p):
    p.add_argument("--feeds", default="aq,aq_daily,meteo,hydro")
    p.add_argument("--loop", action="store_true",
                   help="keep running; poll each feed every EVERY_MIN minutes, merge snapshots daily")


def _snapshot(sess, feed: str, staged: bool) -> int:
    now = dt.datetime.now(dt.timezone.utc)
    stamp = now.strftime("%Y%m%dT%H%M")
    with turn(NAME):
        r = sess.get(FEEDS[feed], timeout=120)
    r.raise_for_status()
    save_raw(gzip.compress(r.content) if staged else r.content, NAME,
             f"{feed}/{stamp[:8]}/{feed}_{stamp}.xml" + (".gz" if staged else ""))
    df, meta = PARSERS[feed](ET.fromstring(r.content))
    write_series_meta(NAME, meta)
    if not staged:
        save_frame(df, NAME, f"{feed}_{stamp}")
    elif not df.empty:
        d = source_dir(NAME) / "_polls" / stamp[:8]
        d.mkdir(parents=True, exist_ok=True)
        df.assign(fetched=pd.Timestamp(now)).to_parquet(d / f"{feed}_{stamp}.parquet", index=False)
        record_retrieval(NAME, d / f"{feed}_{stamp}.parquet", chunk=f"_polls/{feed}_{stamp}", df=df)
    return len(df)


def compact(before: dt.date) -> None:
    root = source_dir(NAME) / "_polls"
    if not root.exists() or os.environ.get("SOCA_FM_NO_COMPACT"):   # the backup on atena keeps single polls
        return
    for d in sorted(p for p in root.iterdir() if p.is_dir()):
        day = dt.datetime.strptime(d.name, "%Y%m%d").date()
        if day >= before:
            continue
        for feed in sorted({f.name.rsplit("_", 1)[0] for f in d.glob("*.parquet")}):
            parts = [pd.read_parquet(f) for f in sorted(d.glob(f"{feed}_*.parquet"))]
            if out_path(NAME, f"{feed}_{day:%Y%m%d}").exists():   # polls that arrived late (from the backup)
                parts.append(pd.read_parquet(out_path(NAME, f"{feed}_{day:%Y%m%d}")))
            df = pd.concat(parts, ignore_index=True)
            # later snapshots may carry corrected values → keep the latest
            df = df.sort_values("fetched").drop_duplicates(["series_id", "timestamp"], keep="last")
            save_frame(df, NAME, f"{feed}_{day:%Y%m%d}")
        shutil.rmtree(d)


def run(args):
    sess = arso_session()
    feeds = [f.strip() for f in args.feeds.split(",") if f.strip()]
    if not args.loop:
        for feed in feeds:
            _snapshot(sess, feed, staged=False)
        return
    last: dict[str, float] = {}
    while True:
        compact(before=dt.datetime.now(dt.timezone.utc).date())
        for feed in feeds:
            if time.time() - last.get(feed, 0) >= EVERY_MIN[feed] * 60:
                try:
                    n = _snapshot(sess, feed, staged=True)
                    log.info("[arso_live] %s: %d values", feed, n)
                except Exception as e:  # keep the loop alive
                    log.error("[arso_live] %s failed: %s", feed, e)
                last[feed] = time.time()
        time.sleep(60)
