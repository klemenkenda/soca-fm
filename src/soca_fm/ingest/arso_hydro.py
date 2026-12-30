"""ARSO hydrology: rivers (water level, discharge, water temperature), the sea
and groundwater levels. No auth.

Sea stations (river "Jadransko morje"):
  9350  Koper - kapitanija   tide gauge: sea level (cm) and sea temperature at 1 m;
                             validated archive 1957→ and hourly recent pages
  9400  OB Piran (NIB)       buoy Vida: sea temperature, wave height and period,
                             current speed at 2 m and 10 m; recent pages only
                             (full 30-min history 2008→: nib_buoy)
  9410  Debeli Rtič          buoy with the same variables; recent pages only
                             (silent since 2026-06)
The buoys are not in the hidarhiv menus, so they are added to the station table
from SEA_BUOYS. Recent-page sea columns are mapped to the archive's names
(Gladina morja -> water_level_cm, Temperatura morja -> water_temp_c), so Koper's
daily and hourly series share variable names.

archive  Validated DAILY archive (hidarhiv), CSV, whole history in one request:
           pov_arhiv_tab.php?p_postaja=<sifra>&p_od_leto=1900&p_do_leto=2030&b_oddo_CSV=1
             -> Datum;vodostaj (cm);pretok (m3/s);temp. vode (°C)
           pod_arhiv_tab.php?... (groundwater) -> Datum;Nivo v absolutnih kotah (m n.m.)
         Station lists are scraped from the <select> menus (257 rivers, 28 aquifers).
         NB: validated data currently ends 2024-12-31.
recent   HOURLY last ~30 days from the AMP pages (H<sifra>_t_30.html,
         G<sifra>_t_30.html), of every station of the archive's menus; most have no such
         page. By hand only: the two products below ask those that have one.
wells    the same pages of the wells, every day.
rivers   the same pages of the rivers and the sea, for the hours that arso_live does not
         have: a station is asked once a week while a whole day of it is missing there (D-141).
stations Station table: coords and flood thresholds of active stations from
         https://www.arso.gov.si/xml/vode/hidro_podatki_zadnji.xml, other coords from
         ARSO's INSPIRE downloads (ETRS89 lat/lon GML): surface stations by šifra,
         groundwater stations by name (their INSPIRE ids differ from the archive's).
         Also writes the coordinates into existing series metadata.

Times on AMP pages are taken as CET (UTC+1, ARSO convention 'datum_cet').
Politeness: every request passes the gate shared by all ARSO jobs (_arso_net: 20 s or
--pause seconds apart, daily limit, fallback through atena), station-list lookups included; a run stops after MAX_FAILS consecutive failed stations (rerun to resume).
License: "Vir: ARSO".
"""

from __future__ import annotations

import datetime as dt
import io
import logging
import time

import pandas as pd
from bs4 import BeautifulSoup

from . import limits
from .xmlsafe import fromstring as xml_fromstring

from ._arso_net import arso_session, backfill, long_sleep, turn
from .chunks import Chunk, StopRun, run_chunks
from .common import save_raw, source_dir, write_series_meta
from .contract import Alias, Connector, Download, Opt, Options, Product
from .meta import SeriesMeta
from .textutil import to_number
from .timeutil import cet_to_utc

NAME = "arso_hydro"
DOMAIN = "hydro"
MAX_FAILS = 5  # consecutive failed stations: ARSO is down or refusing us, stop asking
DESCRIPTION = "ARSO rivers/sea/groundwater: validated daily archive (1900s→2024) + hourly recent pages"
AUTH = None
PROVENANCE = dict(
    publisher="Agencija Republike Slovenije za okolje (ARSO, Slovenian Environment Agency)",
    landing="https://vode.arso.gov.si/hidarhiv/",
    endpoints=[
        "https://vode.arso.gov.si/hidarhiv",
        "https://www.arso.gov.si/vode/podatki/",
        "https://www.arso.gov.si/xml/vode/hidro_podatki_zadnji.xml",
        "https://gis.arso.gov.si/geoserver/ows",
        "https://gis.arso.gov.si/related/atom/inspire/data/SI.ARSO.HIDR_MER_POV_VOD.zip",
        "https://gis.arso.gov.si/related/atom/inspire/data/SI.ARSO.HID_MON_PODZ_VOD.zip",
        "https://download.geonames.org/export/dump/SI.zip",
    ],
    licence="CC BY 4.0 (ARSO lists its monitoring data on OPSI as 'Priznanje avtorstva (CC BY 4.0)', "
    "no restrictions, cite the source); the ARSO pages themselves state no licence",
    licence_url="https://podatki.gov.si/dataset/hidroloski-monitoring-podzemnih-voda-meritve-gladine-podzemne-vode",
    attribution="Vir: ARSO. Approximate station positions: GeoNames (CC BY 4.0), https://www.geonames.org",
    notes="Validated archive (hidarhiv) lags about one year; the AMP pages ('recent') hold the last 30 days only, "
    "so the sub-daily archive is built from our own repeated retrievals (see provenance records).",
    checked="2026-12-19",
)

HIDARHIV = "https://vode.arso.gov.si/hidarhiv"
AMP = "https://www.arso.gov.si/vode/podatki"
LATEST_XML = "https://www.arso.gov.si/xml/vode/hidro_podatki_zadnji.xml"
INSPIRE = {  # INSPIRE ATOM downloads (EnvironmentalMonitoringFacility, EPSG:4258 lat lon)
    "surface": "https://gis.arso.gov.si/related/atom/inspire/data/SI.ARSO.HIDR_MER_POV_VOD.zip",
    "ground": "https://gis.arso.gov.si/related/atom/inspire/data/SI.ARSO.HID_MON_PODZ_VOD.zip",
}
KIND = {"surface": "pov_arhiv_tab.php", "ground": "pod_arhiv_tab.php"}
VARS = {
    "vodostaj": "water_level_cm",
    "pretok": "discharge_m3s",
    "temp. vode": "water_temp_c",
    "temperatura vode": "water_temp_c",
    "nivo": "gw_level_m_asl",
    # sea stations (recent pages)
    "gladina morja": "water_level_cm",
    "temperatura morja": "water_temp_c",
    "višina valov": "wave_height_m",
    "perioda valovanja": "wave_period_s",
    "hitrost morskega toka 2m": "current_speed_2m_cms",
    "hitrost morskega toka 10m": "current_speed_10m_cms",
}
# The recent pages of the wells give "nivo" as the water table relative to the ground surface in cm
# (negative: below it); only the validated archive gives metres above sea level. Same name as in the
# 2020 crawl of these pages (atena).
RECENT_GROUND = {"gw_level_m_asl": "gw_level_rel_surface_cm"}
NEAR_SEA = 10.0  # metres: the two wells by the coast stand at about 2, all others above 13
UNITS = {
    "water_level_cm": "cm",
    "discharge_m3s": "m3/s",
    "water_temp_c": "°C",
    "gw_level_m_asl": "m a.s.l.",
    "gw_level_rel_surface_cm": "cm",
    "wave_height_m": "m",
    "wave_period_s": "s",
    "current_speed_2m_cms": "cm/s",
    "current_speed_10m_cms": "cm/s",
}
# Sea buoys absent from the hidarhiv menus (no validated archive): recent pages only.
# 9400 position from hidro_podatki_zadnji.xml; 9410 is not in that feed (approximate).
SEA_BUOYS = [
    {
        "sifra": "9400",
        "station_name": "OB Piran (NIB)",
        "water_body": "Jadransko morje",
        "kind": "surface",
        "lat": 45.55084,
        "lon": 13.54542,
        "coord_source": "hidro_podatki_zadnji",
    },
    {
        "sifra": "9410",
        "station_name": "Debeli Rtič",
        "water_body": "Jadransko morje",
        "kind": "surface",
        "lat": 45.59,
        "lon": 13.70,
        "coord_source": "approximate (cape)",
    },
]
log = logging.getLogger(__name__)


def _options(html: str, name: str) -> list[tuple[str, str]]:
    soup = BeautifulSoup(html, "lxml")
    sel = soup.find("select", attrs={"name": name})
    if not sel:
        return []
    return [(o.get("value", o.text).strip(), " ".join(o.text.split())) for o in sel.find_all("option")]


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
    r = sess.get(
        f"{HIDARHIV}/{KIND[kind]}",
        params={"p_postaja": sifra, "p_od_leto": y0, "p_do_leto": y1, "b_oddo_CSV": 1},
        timeout=120,
    )
    r.raise_for_status()
    text = r.content.decode("utf-8", errors="replace")
    if not text.startswith("Datum"):
        return pd.DataFrame()
    df = pd.read_csv(io.StringIO(text), sep=";", dtype=str)
    df["timestamp"] = pd.to_datetime(df["Datum"], format="%d.%m.%Y", errors="coerce")
    long = df.melt(id_vars="timestamp", value_vars=[c for c in df.columns if c not in ("Datum", "timestamp")])
    long["series_id"] = f"arso:hydro:{kind}:{sifra}:" + long["variable"].map(_var) + ":daily"
    long["value"] = pd.to_numeric(long["value"].astype("string").str.replace(",", "."), errors="coerce")
    return mark_levels(long.dropna(subset=["value"])[["series_id", "timestamp", "value"]])


def mark_levels(df: pd.DataFrame) -> pd.DataFrame:
    """The daily levels of wells that cannot be metres above the sea, marked ``invalid``: 0 and below, as ARSO's archive has
    them where nothing was measured (and in two wells for all days, which look like depths below the ground). In a well
    whose other levels lie below ``NEAR_SEA`` they can be real and stay as they are."""
    level = df["series_id"].str.fullmatch(r"arso:hydro:ground:[^:]+:gw_level_m_asl:daily") & df["value"].notna()
    low = level & df["value"].le(0)
    if not low.any():
        return df
    usual = df[level & df["value"].gt(0)].groupby("series_id")["value"].median()
    wrong = low & ~df["series_id"].map(usual).lt(NEAR_SEA)
    if not wrong.any():
        return df
    flags = df["quality_flag"] if "quality_flag" in df else pd.Series(None, index=df.index, dtype=object)
    return df.assign(quality_flag=flags.astype(object).mask(wrong, "invalid"))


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
    return recent_frame(tables[-1], kind, sifra)  # the first match is the page layout table wrapping the data table


def recent_frame(t: pd.DataFrame, kind: str, sifra: str) -> pd.DataFrame:
    """The data table of a recent page -> tidy rows."""
    t["timestamp"] = cet_to_utc(pd.to_datetime(t["Datum"], format="%d.%m.%Y %H:%M", errors="coerce"))  # D-004
    long = t.melt(id_vars="timestamp", value_vars=[c for c in t.columns if c not in ("Datum", "timestamp")])
    var = long["variable"].map(_var)
    if kind == "ground":
        var = var.replace(RECENT_GROUND)
    long["series_id"] = f"arso:hydro:{kind}:{sifra}:" + var + ":hourly"
    long["value"] = pd.to_numeric(
        long["value"].astype("string").str.replace(",", "."), errors="coerce"
    )  # "-" = no data
    return long.dropna(subset=["value", "timestamp"])[["series_id", "timestamp", "value"]]


def latest_metadata(sess) -> pd.DataFrame:
    r = sess.get(LATEST_XML, timeout=60)
    r.raise_for_status()
    save_raw(r.content, NAME, f"hidro_podatki_zadnji_{dt.date.today():%Y%m%d}.xml")
    root = xml_fromstring(r.content)
    rows = []
    for p in root.iter("postaja"):
        rec = dict(p.attrib)
        for ch in p:
            rec[ch.tag] = (ch.text or "").strip()
        rows.append(rec)
    return pd.DataFrame(rows)


def _norm_name(s) -> str:
    return "".join(str(s).lower().split())


def inspire_stations(sess, kind: str) -> pd.DataFrame:
    """localId, name, lat, lon of ARSO's INSPIRE monitoring facilities."""
    import zipfile

    r = sess.get(INSPIRE[kind], timeout=120)
    r.raise_for_status()
    save_raw(r.content, NAME, f"inspire_{kind}.zip")
    rows = []
    with zipfile.ZipFile(io.BytesIO(r.content)) as z:
        for n in z.namelist():
            if not n.lower().endswith(".gml"):
                continue
            root = xml_fromstring(limits.member(z, n))
            for fac in root.iter():
                if not fac.tag.endswith("EnvironmentalMonitoringFacility"):
                    continue
                rec = {}
                for e in fac.iter():
                    tag = e.tag.rsplit("}", 1)[-1]
                    if tag == "localId" and "id" not in rec:
                        rec["id"] = (e.text or "").strip()
                    elif tag == "name" and "name" not in rec:
                        rec["name"] = (e.text or "").strip()
                    elif tag == "pos" and "lat" not in rec:
                        lat, lon = (float(x) for x in e.text.split()[:2])  # EPSG:4258: lat lon
                        rec["lat"], rec["lon"] = lat, lon
                if rec.get("id") and "lat" in rec:
                    rows.append(rec)
    return pd.DataFrame(rows)


def add_inspire_coords(sess, st: pd.DataFrame) -> pd.DataFrame:
    """Fill missing lat/lon from INSPIRE: surface by šifra, groundwater by station name."""
    st = st.copy()
    st["coord_source"] = st["lat"].where(st["lat"].isna(), "hidro_podatki_zadnji") if "lat" in st else None
    for kind in ("surface", "ground"):
        try:
            ins = inspire_stations(sess, kind)
        except Exception as e:
            log.warning("INSPIRE %s stations unavailable: %s", kind, e)
            continue
        if kind == "surface":
            lut = {r.id: (r.lat, r.lon) for r in ins.itertuples()}
            key = st["sifra"].astype(str)
        else:  # "Podgorje (Pod -1/14)" vs archive "Podgorje (Pod-1/14)"
            lut = {_norm_name(r.name): (r.lat, r.lon) for r in ins.itertuples()}  # " - " occurs inside "(Men - 2/14)"
            key = st["station_name"].map(_norm_name)
        miss = (st["kind"] == kind) & st["lat"].isna()
        hit = miss & key.isin(lut.keys())
        st.loc[hit, "lat"] = [lut[k][0] for k in key[hit]]
        st.loc[hit, "lon"] = [lut[k][1] for k in key[hit]]
        st.loc[hit, "coord_source"] = "inspire" if kind == "surface" else "inspire (name match)"
        log.info(
            "INSPIRE %s: %d facilities, filled %d of %d missing coordinates",
            kind,
            len(ins),
            int(hit.sum()),
            int(miss.sum()),
        )
    return st


GEONAMES_SI = "https://download.geonames.org/export/dump/SI.zip"  # CC BY 4.0
WFS = "https://gis.arso.gov.si/geoserver/ows"  # ARSO GIS ("Atlas okolja"); layer names discovered
WFS_LAYER_HINTS = ("HIDR", "HID_", "POV_VOD", "PODZ", "VODOMER", "MM_HID")


def wfs_layers(sess) -> list[str]:
    """Hydrological-station feature types offered by ARSO's WFS (raises if the service is down)."""
    r = sess.get(WFS, params={"service": "WFS", "version": "2.0.0", "request": "GetCapabilities"}, timeout=60)
    r.raise_for_status()
    root = xml_fromstring(r.content)
    names = [
        e.text
        for e in root.iter()
        if e.tag.endswith("}Name") and e.text and any(h in e.text.upper() for h in WFS_LAYER_HINTS)
    ]
    return sorted(set(names))


def wfs_coords(sess, st: pd.DataFrame) -> pd.DataFrame:
    """Official coordinates from ARSO's WFS for stations whose position is missing or approximate.
    The id attribute is whichever property matches most archive šifre; GeoJSON in EPSG:4326."""
    st = st.copy()
    ids = set(st["sifra"].astype(str))
    names = {_norm_name(n): s for n, s in zip(st["station_name"], st["sifra"].astype(str))}
    found: dict[str, tuple[float, float, str]] = {}
    for layer in wfs_layers(sess):
        r = sess.get(
            WFS,
            params={
                "service": "WFS",
                "version": "2.0.0",
                "request": "GetFeature",
                "typeNames": layer,
                "outputFormat": "application/json",
                "srsName": "EPSG:4326",
            },
            timeout=180,
        )
        if r.status_code != 200 or not r.headers.get("content-type", "").startswith("application/json"):
            log.warning("WFS layer %s: HTTP %s %s", layer, r.status_code, r.headers.get("content-type"))
            continue
        feats = [f for f in r.json().get("features", []) if (f.get("geometry") or {}).get("type") == "Point"]
        if not feats:
            continue
        props = feats[0].get("properties", {}).keys()

        def score(k):
            return sum(str(f["properties"].get(k, "")).strip().split(".")[0] in ids for f in feats)

        key = max(props, key=score, default=None)
        by_id = key is not None and score(key) >= max(5, len(feats) // 10)
        n0 = len(found)
        for f in feats:
            lon, lat = f["geometry"]["coordinates"][:2]  # GeoJSON: lon, lat
            if not (45 < lat < 47.5 and 13 < lon < 17):
                continue
            sid = str(f["properties"].get(key, "")).strip().split(".")[0] if by_id else None
            if sid not in ids:  # fall back to the station name
                nm = next(
                    (
                        str(v)
                        for k, v in f["properties"].items()
                        if "IME" in k.upper() or "NAZIV" in k.upper() or "NAME" in k.upper()
                    ),
                    "",
                )
                sid = names.get(_norm_name(nm)) or names.get(_norm_name(nm.split(" - ")[0]))
            if sid and sid not in found:
                found[sid] = (lat, lon, f"wfs:{layer}")
        log.info(
            "WFS %s: %d features, id field %s, %d stations matched",
            layer,
            len(feats),
            key if by_id else "(by name)",
            len(found) - n0,
        )
    upd = st["sifra"].astype(str).map(found)
    want = upd.notna() & (st["lat"].isna() | st["coord_source"].astype(str).str.startswith("approximate"))
    st.loc[want, "lat"] = [v[0] for v in upd[want]]
    st.loc[want, "lon"] = [v[1] for v in upd[want]]
    st.loc[want, "coord_source"] = [v[2] for v in upd[want]]
    log.info("WFS: official coordinates for %d stations (replacing approximate/missing)", int(want.sum()))
    return st


def _place(name: str) -> str:
    """'Šoštanj I' -> 'Šoštanj', 'Črnci (S-1059)' -> 'Črnci', 'Bača pri Modreju' stays."""
    import re

    s = re.sub(r"\(.*?\)", "", str(name)).strip()
    s = re.sub(r"\s+(?:[IVX]+|\d+)$", "", s).strip()
    return s.split(" - ")[0].strip()


def add_settlement_coords(sess, st: pd.DataFrame) -> pd.DataFrame:
    """Approximate positions for stations still without coordinates: the settlement the
    station is named after (GeoNames populated places). Ambiguous names (>10 km apart)
    are left empty. Marked coord_source='approximate (settlement)'."""
    import math
    import zipfile

    st = st.copy()
    try:
        r = sess.get(GEONAMES_SI, timeout=120)
        r.raise_for_status()
    except Exception as e:
        log.warning("GeoNames unavailable: %s", e)
        return st
    save_raw(r.content, NAME, "geonames_SI.zip")
    with zipfile.ZipFile(io.BytesIO(r.content)) as z:
        g = pd.read_csv(
            z.open("SI.txt"),
            sep="\t",
            header=None,
            quoting=3,
            dtype=str,
            usecols=[1, 2, 4, 5, 6],
            names=["name", "ascii", "lat", "lon", "fclass"],
        )
    g = g[g["fclass"].isin(["P", "S", "L"])]  # populated places first; sites/areas (e.g. springs, mills)
    g["lat"], g["lon"] = g["lat"].astype(float), g["lon"].astype(float)
    g["key"] = g["name"].map(_norm_name)
    cand = {k: list(zip(v["lat"], v["lon"], v["fclass"])) for k, v in g.groupby("key")}
    filled = 0
    for i in st.index[st["lat"].isna()]:
        c = cand.get(_norm_name(_place(st.at[i, "station_name"])))
        if not c:
            continue
        pref = [x for x in c if x[2] == "P"] or c
        spread = max(math.dist((a[0], a[1] * 0.69), (b[0], b[1] * 0.69)) for a in pref for b in pref) * 111
        if spread > 10:
            continue
        st.at[i, "lat"] = sum(x[0] for x in pref) / len(pref)
        st.at[i, "lon"] = sum(x[1] for x in pref) / len(pref)
        st.at[i, "coord_source"] = "approximate (settlement)"
        filled += 1
    log.info("GeoNames: approximate settlement positions for %d stations", filled)
    return st


def update_series_coords(st: pd.DataFrame) -> int:
    """Write station coordinates into existing series metadata (no data download)."""
    import json

    path = source_dir(NAME) / "series.jsonl"
    if not path.exists():
        return 0
    lut = {
        str(r.sifra): (float(r.lat), float(r.lon), r.coord_source)
        for r in st.dropna(subset=["lat", "lon"]).itertuples()
    }
    recs = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        m = json.loads(line)
        c = lut.get(str(m.get("station_id")))
        if c:
            recs.append({"series_id": m["series_id"], "lat": c[0], "lon": c[1], "coord_source": c[2]})
    write_series_meta(NAME, recs)
    return len(recs)


# --------------------------------------------------------------------------- #
SPEC = Connector(
    name=NAME,
    domain=DOMAIN,
    title=DESCRIPTION,
    auth=AUTH,
    provenance=PROVENANCE,
    lane="arso",
    products=[
        Product("archive", mode="backfill"),  # one file per station, whole history
        Product("recent", mode="periodic"),  # one file per station and run day
        # the hourly record of every well that has such a page, before its 30 days are over (D-118)
        Product(
            "wells",
            mode="periodic",
            every=dt.timedelta(minutes=30),
            job="arso_wells",
            # before the forecast of 08:20; half of the wells have yesterday's first hours by then (D-121)
            args="--mode wells --between 06:40-08:10",
            title="ARSO groundwater: hourly record of the wells",
            timeout=dt.timedelta(hours=10),
            late=dt.timedelta(days=4),
        ),
        # the hours of the rivers that arso_live does not have, before the page's 30 days are over (D-141)
        Product(
            "rivers",
            mode="periodic",
            every=dt.timedelta(days=1),  # looks every day; a station is due once a week at most
            job="arso_rivers",
            args="--mode rivers",
            title="ARSO rivers: hourly record of the gauges without live values",
            timeout=dt.timedelta(hours=30),  # each page waits for a unit of the weather archive
            late=dt.timedelta(days=4),
        ),
        Product("stations", mode="import", chunked=False),
    ],  # the station table and coordinates
    default=("archive",),
    options=[
        Opt("--kinds", default="surface,ground"),
        Opt("--between", help="wells: ask only between these times of the day (UTC), 06:40-08:10"),
        Opt("--stations", default="all", help="'all' or comma-separated sifra codes"),
        Opt("--pause", type=float, default=15.0, help="seconds to wait after each response"),
        Opt(
            "--wait-wfs",
            type=float,
            default=0,
            help="stations: retry every HOURS until ARSO's WFS answers, then update and exit",
        ),
    ],
    aliases=[
        Alias("--mode", to="product"),
        Alias("--from-year", to="start", year=True),
        Alias("--to-year", to="end", year=True),
    ],
    # the commands of the scheduler's download queue
    downloads=[
        Download("--mode archive", queue="noauth:arso_hydro"),
        Download("--mode stations --wait-wfs 12", queue="noauth:arso_hydro_stations"),
    ],
)
FIRST_YEAR = 1900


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
        st["lat"], st["lon"] = pd.to_numeric(st["lat"], errors="coerce"), pd.to_numeric(st["lon"], errors="coerce")
        st = add_inspire_coords(sess, st)
        st = add_settlement_coords(sess, st)
        try:
            st = wfs_coords(sess, st)
        except Exception as e:  # ARSO GIS portal often down (503)
            log.warning("ARSO WFS unavailable (%s) — positions stay approximate where marked", e)
        st.to_csv(path, index=False)
    extra = pd.DataFrame([b for b in SEA_BUOYS if b["sifra"] not in set(st["sifra"].astype(str))])
    if not extra.empty:
        st = pd.concat([st, extra], ignore_index=True)
    return st[st["kind"].isin(kinds)]


def _stations_offline(kinds: list[str]) -> pd.DataFrame:
    """The station table without asking ARSO: the table kept by the last run, else the stations
    that have a file in the archive."""
    from .common import CACHE_DIR

    if (CACHE_DIR / "arso_hydro_stations.csv").exists():
        return _station_table(None, kinds)
    d = source_dir(NAME)
    names = {p.name.split(".")[0] for p in d.glob("archive_*_*.*")} | {
        p.name for p in (d / "_empty").glob("archive_*_*")
    }
    rows = [{"sifra": n.split("_")[2], "kind": n.split("_")[1]} for n in sorted(names) if len(n.split("_")) == 3]
    rows += [b for b in SEA_BUOYS if b["sifra"] not in {r["sifra"] for r in rows}]
    st = pd.DataFrame(rows, columns=["sifra", "kind"]) if not rows else pd.DataFrame(rows)
    return st[st["kind"].isin(kinds)]


def _seen_path():
    return source_dir(NAME) / "_recent_seen.json"


def load_seen() -> dict[str, pd.Timestamp]:
    """The newest instant stored per hourly series by the recent pages. Absent or damaged: nothing
    is known, and the next run stores the whole page as the runs before plan 09 did."""
    import json

    try:
        raw = json.loads(_seen_path().read_text(encoding="utf-8"))
        return {k: pd.Timestamp(v) for k, v in raw.items()} if isinstance(raw, dict) else {}
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, TypeError) as e:
        log.warning("%s: the record of stored instants is unreadable (%s): starting without it", NAME, e)
        return {}


def _save_seen(seen: dict) -> None:
    import json
    import os

    from .common import _replace

    path = _seen_path()
    tmp = path.with_name(f"{path.name}.{os.getpid()}.part")
    tmp.write_text(json.dumps({k: v.isoformat() for k, v in sorted(seen.items())}), encoding="utf-8")
    _replace(tmp, path)


def only_new(df: pd.DataFrame, seen: dict) -> pd.DataFrame:
    """The rows of a recent page (30 days, hourly) that are newer than what we stored for their series."""
    if df.empty or not seen:
        return df
    last = df["series_id"].map(seen)
    return df[last.isna() | (df["timestamp"] > last)]


def _chunks(product: str, st: pd.DataFrame, opts: Options) -> list[Chunk]:
    if product == "archive":  # the buoys have no validated archive
        st = st[~st["sifra"].astype(str).isin({b["sifra"] for b in SEA_BUOYS})]
    if opts.get("stations", "all") != "all":
        st = st[st["sifra"].isin(opts.stations.split(","))]
    stamp = "" if product == "archive" else f"_{opts.today:%Y%m%d}"
    return [Chunk(f"{product}_{s['kind']}_{s['sifra']}{stamp}", item=s) for _, s in st.iterrows()]


def _wells() -> pd.DataFrame:
    """The wells with an hourly page: those a run of ``recent`` or ``wells`` found one for. The others
    of the archive have none, and asking for 450 missing pages a day would be of no use."""
    d = source_dir(NAME)
    have = {p.name.split("_")[2] for p in d.glob("recent_ground_*_*.parquet")}
    have |= {k.split(":")[3] for k in load_seen() if k.startswith("arso:hydro:ground:")}
    st = _stations_offline(["ground"])
    known = st[st["sifra"].astype(str).isin(have)]
    rest = pd.DataFrame([{"sifra": s, "kind": "ground"} for s in sorted(have - set(known["sifra"].astype(str)))])
    return pd.concat([known, rest], ignore_index=True) if len(rest) else known


RIVERS_EVERY = dt.timedelta(days=7)
RIVERS_SINCE = dt.date(2026, 12, 19)  # every page is asked once from this day on: the hours of 18 December
LIVE_DAYS = range(2, 9)  # days back that arso_live must have; yesterday's file may not be written yet


WELLS_FIRST = (dt.time(6, 30), dt.time(8, 20))  # UTC: the wells are read for the forecast of 08:20 (D-121)


def _after_wells(now: dt.datetime) -> float:
    """Seconds a river page has to wait so that it does not compete with the wells; 0 outside their time."""
    if not WELLS_FIRST[0] <= now.time() < WELLS_FIRST[1]:
        return 0.0
    return (dt.datetime.combine(now.date(), WELLS_FIRST[1], now.tzinfo) - now).total_seconds()


def _live_days(today: dt.date) -> dict[str, set[dt.date]]:
    """The days of ``LIVE_DAYS`` on which the feed ``hydro`` of arso_live has a value, by station."""
    first = today - dt.timedelta(days=LIVE_DAYS[-1])
    out: dict[str, set[dt.date]] = {}
    for p in source_dir("arso_live").glob("hydro_*.parquet"):
        if p.name.split("_")[1][:8] < f"{first:%Y%m%d}":
            continue
        df = pd.read_parquet(p, columns=["series_id", "timestamp"])
        days = pd.to_datetime(df["timestamp"], utc=True).dt.date
        for sifra, d in set(zip(df["series_id"].str.split(":").str[3], days, strict=True)):
            out.setdefault(sifra, set()).add(d)
    return out


def _river_pages() -> tuple[set[str], dict[str, str]]:
    """The gauges known to have an hourly page, and the last day (YYYYMMDD) each was asked."""
    d = source_dir(NAME)
    asked: dict[str, str] = {}
    known = {k.split(":")[3] for k in load_seen() if k.startswith("arso:hydro:surface:")}
    for p in [*d.glob("recent_surface_*_*.parquet"), *(d / "_empty").glob("recent_surface_*_*")]:
        _, _, sifra, day = p.name.split(".")[0].split("_")
        asked[sifra] = max(asked.get(sifra, ""), day)
        if p.suffix == ".parquet":
            known.add(sifra)
    return known, asked


def _rivers(today: dt.date) -> pd.DataFrame:
    """The gauges to ask today: those known to have an hourly page, not asked for a week, of which
    arso_live lacks a whole day. Read from the files, so a gauge that drops out of the feed is taken
    up by itself. A page that failed was not asked and is due again the next day."""
    known, asked = _river_pages()
    live = _live_days(today)
    wanted = {today - dt.timedelta(days=n) for n in LIVE_DAYS}
    due = []
    for sifra in sorted(known):
        last = asked.get(sifra, "")
        if last == f"{today:%Y%m%d}":  # stays in today's plan: run_chunks sees that it is done
            due.append(sifra)
        elif last < f"{RIVERS_SINCE:%Y%m%d}":
            due.append(sifra)
        elif last <= f"{today - RIVERS_EVERY:%Y%m%d}" and not wanted <= live.get(sifra, set()):
            due.append(sifra)
    st = _stations_offline(["surface"])
    have = st[st["sifra"].astype(str).isin(due)]
    rest = sorted(set(due) - set(have["sifra"].astype(str)))
    if rest:
        have = pd.concat([have, pd.DataFrame([{"sifra": s, "kind": "surface"} for s in rest])], ignore_index=True)
    return have


def plan(product: str, opts: Options) -> list[Chunk]:
    """archive: one file per station (``archive_<kind>_<sifra>``), asked once. recent: one file per
    station and run day (``recent_<kind>_<sifra>_<day>``) with the rows newer than those of the
    runs before it."""
    if product == "wells":  # the same files as of "recent": a page asked today is not asked again
        return _chunks("recent", _wells(), opts)
    if product == "rivers":
        return _chunks("recent", _rivers(opts.today), opts)
    return _chunks(product, _stations_offline(opts.get("kinds", "surface,ground").split(",")), opts)


def _within(span: str, now: dt.datetime | None = None) -> bool:
    """Whether it is between two times of the day in UTC, "06:40-08:10"."""
    a, b = span.split("-")
    return a <= f"{now or dt.datetime.now(dt.timezone.utc):%H:%M}" < b


def run(product: str, opts: Options) -> list[str] | None:
    if opts.dry_run:
        return [] if product == "stations" else run_chunks(NAME, plan(product, opts), lambda c: None, opts)
    if product == "wells":  # a live service: it does not queue behind the archives, only for its turn
        if opts.get("between") and not _within(opts.get("between")):
            return []  # not the time of day; a page asked today is not asked again anyway
        return _run(product, opts, arso_session(pause=opts.get("pause", 15.0)), ["ground"])
    if product == "rivers":
        return _run(product, opts, arso_session(pause=opts.get("pause", 15.0)), ["surface"])
    sess = arso_session(wait=True, pause=opts.get("pause", 15.0))  # paces every request; failures: rerun to resume
    kinds = opts.get("kinds", "surface,ground").split(",")
    wait_wfs = opts.get("wait_wfs", 0)
    if product == "stations" and wait_wfs:
        while True:
            try:
                with turn(NAME):
                    n = len(wfs_layers(sess))
                log.info("ARSO WFS answers: %d station layers", n)
                break
            except Exception as e:
                log.info("ARSO WFS still unavailable (%s); next try in %.1f h", e, wait_wfs)
                long_sleep(wait_wfs * 3600, "ARSO GIS server (WFS) is down")
    with backfill(NAME):
        return _run(product, opts, sess, kinds)


def _run(product: str, opts: Options, sess, kinds) -> list[str] | None:
    wells, rivers = product == "wells", product == "rivers"
    if wells:
        product, st = "recent", _wells()
    elif rivers:
        if not _river_pages()[0]:
            raise RuntimeError("no gauge with an hourly page is known: run --mode recent --kinds surface once")
        product, st = "recent", _rivers(opts.today)
    else:
        with turn(NAME, yield_after=True):
            st = _station_table(sess, kinds, refresh=(product == "stations"))
    if product == "stations":
        n = update_series_coords(st)
        have = st["lat"].notna()
        log.info(
            "stations: %d of %d with coordinates (%s); %d series updated",
            int(have.sum()),
            len(st),
            st.loc[have, "coord_source"].value_counts().to_dict(),
            n,
        )
        for kind in ("surface", "ground"):
            m = st[(st["kind"] == kind) & ~have]
            log.info("%s stations still without coordinates: %d", kind, len(m))
        return None
    todo = _chunks(product, st, opts)
    log.info("%d stations (%s), mode=%s", len(todo), ",".join(kinds), product)
    if wells and not todo:
        raise RuntimeError("no well with an hourly page is known: run --mode recent --kinds ground once")
    y0 = opts.start.year if opts.start else FIRST_YEAR
    y1 = opts.end.year if opts.end else opts.today.year
    fails = [0]
    seen = load_seen() if product == "recent" else {}

    def fetch_one(c: Chunk):
        s = c.item
        if rivers and (wait := _after_wells(dt.datetime.now(dt.timezone.utc))):
            long_sleep(wait, "the wells come first until 08:20 UTC")
        try:
            with turn(NAME, yield_after=True):
                df = (
                    fetch_archive(sess, s["kind"], s["sifra"], y0, y1)
                    if product == "archive"
                    else fetch_recent(sess, s["kind"], s["sifra"])
                )
        except Exception:
            fails[0] += 1
            if fails[0] >= MAX_FAILS:  # ARSO is down or refusing us: stop asking
                log.error(
                    "%s %s failed, the %dth station in a row: stopping, rerun later to resume",
                    s["kind"],
                    s["sifra"],
                    fails[0],
                )
                raise StopRun(f"{fails[0]} stations failed in a row") from None
            raise
        fails[0] = 0
        return only_new(df, seen) if product == "recent" else df

    def after(c: Chunk, df):
        s = c.item
        if product == "recent":  # after the file is on disk: what it holds need not be stored again
            seen.update(df.groupby("series_id")["timestamp"].max().to_dict())
            _save_seen(seen)
        write_series_meta(
            NAME,
            [
                SeriesMeta(
                    sid,
                    domain=DOMAIN,
                    station_id=s["sifra"],
                    station_name=_text(s.get("station_name")),
                    lat=to_number(s.get("lat")),
                    lon=to_number(s.get("lon")),
                    variable=sid.split(":")[4],
                    unit=UNITS.get(sid.split(":")[4]),
                    period="1 day" if sid.endswith(":daily") else "1 hour",
                    time_label="local_day" if sid.endswith(":daily") else None,
                    time_source="feed",
                    extra={
                        "water_body": _text(s.get("water_body")),
                        "kind": s["kind"],
                        "gauge_zero_m": _text(s.get("kota_0")),
                        "freq": "1D" if sid.endswith(":daily") else "1h",
                    },
                )
                for sid in df["series_id"].unique()
            ],
        )

    # archive: a station listed but without archived values at all (e.g. 5400) is marked empty.
    # recent: a page with nothing new is marked too, under the name of the day, so it is asked once a day
    return run_chunks(NAME, todo, fetch_one, opts, after=after)


def _text(x):
    """A value of the station table: None for a missing one (NaN in a table read from disk)."""
    return None if x is None or (isinstance(x, float) and x != x) else x
