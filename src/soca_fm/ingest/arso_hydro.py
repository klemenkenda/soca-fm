"""ARSO hydrology: rivers (water level, discharge, water temperature), sea level
(Koper 9350, Piran 9400) and groundwater levels. No auth.

archive  Validated DAILY archive (hidarhiv), CSV, whole history in one request:
           pov_arhiv_tab.php?p_postaja=<sifra>&p_od_leto=1900&p_do_leto=2030&b_oddo_CSV=1
             -> Datum;vodostaj (cm);pretok (m3/s);temp. vode (°C)
           pod_arhiv_tab.php?... (groundwater) -> Datum;Nivo v absolutnih kotah (m n.m.)
         Station lists are scraped from the <select> menus (257 rivers, 28 aquifers).
         NB: validated data currently ends 2024-12-31.
recent   HOURLY last ~30 days from the AMP pages (H<sifra>_t_30.html,
         G<sifra>_t_30.html). Run regularly (e.g. weekly) to fill the gap between
         the validated archive and today and to build a sub-daily archive.
stations Current station metadata (coords, flood thresholds) from
         https://www.arso.gov.si/xml/vode/hidro_podatki_zadnji.xml

Times on AMP pages are taken as CET (UTC+1, ARSO convention 'datum_cet').
License: "Vir: ARSO".
"""
from __future__ import annotations

import datetime as dt
import io
import logging
import xml.etree.ElementTree as ET

import pandas as pd
from bs4 import BeautifulSoup

from .common import (RateLimiter, already_done, get_session, save_frame, save_raw,
                     write_series_meta)

NAME = "arso_hydro"
DOMAIN = "hydro"
DESCRIPTION = "ARSO rivers/sea/groundwater: validated daily archive (1900s→2024) + hourly recent pages"
AUTH = None

HIDARHIV = "https://vode.arso.gov.si/hidarhiv"
AMP = "https://www.arso.gov.si/vode/podatki"
LATEST_XML = "https://www.arso.gov.si/xml/vode/hidro_podatki_zadnji.xml"
KIND = {"surface": "pov_arhiv_tab.php", "ground": "pod_arhiv_tab.php"}
VARS = {"vodostaj": "water_level_cm", "pretok": "discharge_m3s", "temp. vode": "water_temp_c",
        "temperatura vode": "water_temp_c", "nivo": "gw_level_m_asl"}
log = logging.getLogger(__name__)


def _options(html: str, name: str) -> list[tuple[str, str]]:
    soup = BeautifulSoup(html, "lxml")
    sel = soup.find("select", attrs={"name": name})
    if not sel:
        return []
    return [(o.get("value", o.text).strip(), " ".join(o.text.split()))
            for o in sel.find_all("option")]


def list_stations(sess, kind: str) -> pd.DataFrame:
    url = f"{HIDARHIV}/{KIND[kind]}"
    r = sess.get(url, timeout=60)
    r.encoding = r.apparent_encoding or "utf-8"
    rows = []
    for val, label in _options(r.text, "p_vodotok"):
        rr = sess.get(url, params={"p_vodotok": val}, timeout=60)
        rr.encoding = rr.apparent_encoding or "utf-8"
        for sifra, sname in _options(rr.text, "p_postaja"):
            rows.append({"sifra": sifra, "station_name": sname, "water_body": label, "kind": kind})
    return pd.DataFrame(rows).drop_duplicates("sifra")


def _var(col: str) -> str:
    c = col.lower()
    for k, v in VARS.items():
        if c.startswith(k):
            return v
    return c.split("(")[0].strip().replace(" ", "_")


def fetch_archive(sess, kind: str, sifra: str, y0: int, y1: int) -> pd.DataFrame:
    r = sess.get(f"{HIDARHIV}/{KIND[kind]}", params={
        "p_postaja": sifra, "p_od_leto": y0, "p_do_leto": y1, "b_oddo_CSV": 1}, timeout=120)
    r.raise_for_status()
    text = r.content.decode("utf-8", errors="replace")
    if not text.startswith("Datum"):
        return pd.DataFrame()
    df = pd.read_csv(io.StringIO(text), sep=";", dtype=str)
    df["timestamp"] = pd.to_datetime(df["Datum"], format="%d.%m.%Y", errors="coerce")
    long = df.melt(id_vars="timestamp", value_vars=[c for c in df.columns if c not in ("Datum", "timestamp")])
    long["series_id"] = f"arso:hydro:{kind}:{sifra}:" + long["variable"].map(_var) + ":daily"
    long["value"] = pd.to_numeric(long["value"].astype("string").str.replace(",", "."), errors="coerce")
    return long.dropna(subset=["value"])[["series_id", "timestamp", "value"]]


def fetch_recent(sess, kind: str, sifra: str) -> pd.DataFrame:
    prefix, sub = ("H", "amp") if kind == "surface" else ("G", "podzem_amp")
    r = sess.get(f"{AMP}/{sub}/{prefix}{sifra}_t_30.html", timeout=60)
    if r.status_code == 404:
        return pd.DataFrame()
    r.raise_for_status()
    r.encoding = "utf-8"
    tables = [t for t in pd.read_html(io.StringIO(r.text)) if "Datum" in t.columns]
    if not tables:
        return pd.DataFrame()
    t = tables[0]
    t["timestamp"] = (pd.to_datetime(t["Datum"], format="%d.%m.%Y %H:%M", errors="coerce")
                      - pd.Timedelta(hours=1)).dt.tz_localize("UTC")
    long = t.melt(id_vars="timestamp", value_vars=[c for c in t.columns if c not in ("Datum", "timestamp")])
    long["series_id"] = f"arso:hydro:{kind}:{sifra}:" + long["variable"].map(_var) + ":hourly"
    return long.dropna(subset=["value", "timestamp"])[["series_id", "timestamp", "value"]]


def latest_metadata(sess) -> pd.DataFrame:
    r = sess.get(LATEST_XML, timeout=60)
    r.raise_for_status()
    save_raw(r.content, NAME, f"hidro_podatki_zadnji_{dt.date.today():%Y%m%d}.xml")
    root = ET.fromstring(r.content)
    rows = []
    for p in root.iter("postaja"):
        rec = dict(p.attrib)
        for ch in p:
            rec[ch.tag] = (ch.text or "").strip()
        rows.append(rec)
    return pd.DataFrame(rows)


# --------------------------------------------------------------------------- #
def add_arguments(p):
    p.add_argument("--mode", default="archive", choices=["archive", "recent", "stations"])
    p.add_argument("--kinds", default="surface,ground")
    p.add_argument("--stations", default="all", help="'all' or comma-separated sifra codes")
    p.add_argument("--from-year", type=int, default=1900)
    p.add_argument("--to-year", type=int, default=dt.date.today().year)
    p.add_argument("--force", action="store_true")


def _station_table(sess, kinds, refresh=False) -> pd.DataFrame:
    from .common import CACHE_DIR
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    path = CACHE_DIR / "arso_hydro_stations.csv"
    if path.exists() and not refresh:
        st = pd.read_csv(path, dtype=str)
    else:
        st = pd.concat([list_stations(sess, k) for k in ("surface", "ground")])
        meta = latest_metadata(sess).rename(columns={"wgs84_dolzina": "lon", "wgs84_sirina": "lat"})
        keep = [c for c in ("sifra", "lon", "lat", "kota_0", "reka", "merilno_mesto") if c in meta]
        st = st.merge(meta[keep], on="sifra", how="left")
        st.to_csv(path, index=False)
    return st[st["kind"].isin(kinds)]


def run(args):
    sess, lim = get_session(), RateLimiter(0.5)
    kinds = args.kinds.split(",")
    st = _station_table(sess, kinds, refresh=(args.mode == "stations"))
    if args.mode == "stations":
        print(st.to_string())
        return
    if args.stations != "all":
        st = st[st["sifra"].isin(args.stations.split(","))]
    log.info("%d stations (%s), mode=%s", len(st), ",".join(kinds), args.mode)
    stamp = dt.date.today().strftime("%Y%m%d")
    for _, s in st.iterrows():
        name = f"{args.mode}_{s['kind']}_{s['sifra']}" + ("" if args.mode == "archive" else f"_{stamp}")
        if already_done(NAME, name) and not args.force:
            continue
        with lim:
            try:
                df = (fetch_archive(sess, s["kind"], s["sifra"], args.from_year, args.to_year)
                      if args.mode == "archive" else fetch_recent(sess, s["kind"], s["sifra"]))
            except Exception as e:
                log.error("%s %s: %s", s["kind"], s["sifra"], e)
                continue
        if df.empty:
            continue
        save_frame(df, NAME, name)
        unit = {"water_level_cm": "cm", "discharge_m3s": "m3/s", "water_temp_c": "°C",
                "gw_level_m_asl": "m a.s.l."}
        write_series_meta(NAME, [
            {"series_id": sid, "domain": DOMAIN, "station_id": s["sifra"],
             "station_name": s["station_name"], "water_body": s["water_body"], "kind": s["kind"],
             "lat": s.get("lat"), "lon": s.get("lon"), "gauge_zero_m": s.get("kota_0"),
             "variable": sid.split(":")[4], "unit": unit.get(sid.split(":")[4]),
             "freq": "1D" if sid.endswith(":daily") else "1h"}
            for sid in df["series_id"].unique()])


def progress(args) -> tuple[int, int]:
    """(chunks done, chunks planned) for a run with these arguments — read by the dashboard.
    Mirrors the chunk naming of run(); touches only the local archive."""
    from .common import already_done as _done
    if args.mode not in ("archive", "recent"):
        return 0, 0
    from .common import CACHE_DIR
    if not (CACHE_DIR / "arso_hydro_stations.csv").exists():   # never query ARSO from the dashboard
        return 0, 0
    st = _station_table(None, args.kinds.split(","))
    if args.stations != "all":
        st = st[st["sifra"].isin(args.stations.split(","))]
    stamp = dt.date.today().strftime("%Y%m%d")
    names = [f"{args.mode}_{s['kind']}_{s['sifra']}" + ("" if args.mode == "archive" else f"_{stamp}")
             for _, s in st.iterrows()]
    return sum(_done(NAME, n) for n in names), len(names)
