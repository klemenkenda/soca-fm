"""Live pages of Slovenian power plants -> our own archive (neither page keeps any history).

  dem   https://www.dem.si/sl/pretoki/        river flow at 8 hydropower plants and 2 dams on the Drava.
                                             The page gives no time: timestamp = time of our request
  nek   https://www.nek.si/aktualni-podatki   Krško nuclear plant: operating state, energy produced this year,
                                             Sava flow, temperature and warming by the plant, weather at
                                             the plant and in Krško; updated hourly, with the page's own time

  python -m soca_fm.ingest plants_live --repeat-minutes 15
One file per page and UTC day. Values that did not change are stored too.
"""
from __future__ import annotations

import html
import logging
import re
import time

import pandas as pd

from .common import get_session, out_path, save_frame, write_series_meta

NAME = "plants_live"
DOMAIN = "energy"
DESCRIPTION = "Live values of DEM hydropower plants (Drava flow) and the Krško nuclear plant (Sava, weather, output)"
AUTH = None
PROVENANCE = dict(
    publisher="Dravske elektrarne Maribor d.o.o. (DEM) and Nuklearna elektrarna Krško d.o.o. (NEK)",
    landing="https://www.nek.si/aktualni-podatki",
    endpoints=["https://www.dem.si/sl/pretoki/", "https://www.nek.si/aktualni-podatki"],
    licence="DEM: not stated (site copyright notice only); NEK legal notice: no copying or redistribution for "
            "commercial purposes, use for public information and education with the source named",
    licence_short="not stated (DEM); NEK legal notice",
    licence_url="https://www.nek.si/pravna-obvestila",
    attribution="Vir: Dravske elektrarne Maribor, https://www.dem.si/sl/pretoki/; Nuklearna elektrarna Krško, "
                "https://www.nek.si/aktualni-podatki",
    notes="Live pages without history: the archive exists only through our own polling. No data licence: "
          "research use with attribution; ask DEM/NEK before redistributing.",
    watch=["no licence stated (DEM); NEK: no redistribution for commercial purposes"],
    checked="2026-12-19",
)

URLS = {"dem": "https://www.dem.si/sl/pretoki/", "nek": "https://www.nek.si/aktualni-podatki"}
DEM = {   # start of the name on the page -> (station id, lat, lon); coordinates from OpenStreetMap
    "HE Dravograd": ("he_dravograd", 46.5866, 15.0187), "HE Vuzenica": ("he_vuzenica", 46.5933, 15.1523),
    "HE Vuhred": ("he_vuhred", 46.5873, 15.2754), "HE Ožbalt": ("he_ozbalt", 46.5770, 15.4061),
    "HE Fala": ("he_fala", 46.5559, 15.4596), "HE Mariborski otok": ("he_mariborski_otok", 46.5686, 15.6042),
    "HE Zlatoličje": ("he_zlatolicje", 46.4481, 15.7866), "Jez Melje": ("jez_melje", 46.5603, 15.6734),
    "Jez Markovci": ("jez_markovci", 46.3882, 15.9265), "HE Formin": ("he_formin", 46.4027, 16.0318)}
NEK_PLACES = {"Krško": ("krsko", 45.9590, 15.4917), "NEK": ("nek", 45.9382, 15.5159),
              "Reka Sava": ("sava_nek", 45.9382, 15.5159)}
NEK_VARS = {"Relativna vlažnost": ("rel_humidity", "%"), "Hitrost vetra": ("wind_speed", "m/s"),
            "Smer vetra": ("wind_direction", "°"), "Zračni tlak": ("pressure", "hPa"), "Pretok": ("discharge", "m3/s"),
            "Trenutni prirast temperature vode": ("water_temp_rise", "°C")}
log = logging.getLogger(__name__)


def _text(s: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", s))).strip()


def _rec(sid, var, unit, station, name, lat, lon):
    return {"series_id": sid, "domain": DOMAIN, "variable": var, "unit": unit, "station_id": station,
            "station_name": name, "lat": lat, "lon": lon, "region": "SI", "covariate_type": "past"}


def parse_dem(page: str, now: pd.Timestamp):
    rows, meta = [], []
    for name, val in re.findall(r'class="elektrarna-list"><a[^>]*>(.*?)</a><p[^>]*>\s*([\d.,]+)', page, re.S):
        name = _text(name)
        key = next((k for k in DEM if name.startswith(k)), None)
        if key is None:
            log.warning("dem: unknown plant %r", name)
            continue
        st, lat, lon = DEM[key]
        sid = f"dem:{st}:discharge"
        rows.append((sid, now, float(val.replace(".", "").replace(",", "."))))   # decimal comma
        meta.append(_rec(sid, "discharge", "m3/s", st, name, lat, lon))
    return rows, meta


def parse_nek(page: str, now: pd.Timestamp):
    m = re.search(r"Podatki osveženi.*?<b>\s*(\d+\.\s*\d+\.\s*\d{4}\s+\d+:\d+)", page, re.S)
    if not m:
        raise ValueError("nek: no update time on the page")
    ts = (pd.to_datetime(m.group(1).replace(". ", "."), format="%d.%m.%Y %H:%M")
          .tz_localize("Europe/Ljubljana", ambiguous=False, nonexistent="shift_forward").tz_convert("UTC"))
    rows, meta = [], []

    def add(place, var, unit, val):
        st, lat, lon = NEK_PLACES[place]
        name = {"NEK": "Nuclear power plant Krško", "Reka Sava": "Sava at NEK"}.get(place, place)
        sid = f"nek:{st}:{var}"
        rows.append((sid, ts, float(val)))
        meta.append(_rec(sid, var, unit, st, name, lat, lon))

    if st := re.search(r"Stanje elektrarne.*?<strong>(.*?)</strong>", page, re.S):
        add("NEK", "operating", "0/1", _text(st.group(1)).lower() == "obratuje")
    if e := re.search(r'id="counter2">\s*(\d+)', page):
        add("NEK", "energy_year_to_date", "MWh", e.group(1))
    for block in re.split(r'<div class="meteo__location">', page)[1:]:
        place = _text(re.search(r"<h3>(.*?)</h3>", block, re.S).group(1))
        if place not in NEK_PLACES:
            continue
        for k, v in re.findall(r"<dt>(.*?)</dt>\s*<dd><b>\s*(-?[\d.]+)\s*</b>", block, re.S):   # decimal point; *** = no data
            k = _text(re.sub(r"<sup>.*?</sup>", "", k))
            if k == "Temperatura":
                add(place, *(("water_temp", "°C") if place == "Reka Sava" else ("air_temp", "°C")), v)
            elif k in NEK_VARS:
                add(place, *NEK_VARS[k], v)
    return rows, meta


PARSERS = {"dem": parse_dem, "nek": parse_nek}


def _append(df: pd.DataFrame, what: str) -> None:
    """Add rows to the file of their UTC day."""
    for day, g in df.groupby(df["timestamp"].dt.strftime("%Y%m%d")):
        path = out_path(NAME, f"{what}_{day}")
        if path.exists():
            old = pd.read_parquet(path) if path.suffix == ".parquet" else pd.read_csv(path, parse_dates=["timestamp"])
            g = pd.concat([old, g], ignore_index=True).drop_duplicates(["series_id", "timestamp"], keep="last")
        for attempt in range(5):   # Windows: the dashboard may hold the file open for a moment
            try:
                save_frame(g, NAME, f"{what}_{day}")
                break
            except PermissionError:
                if attempt == 4:
                    raise
                time.sleep(2)


def add_arguments(p):
    p.add_argument("--pages", default="dem,nek")


def run(args):
    sess = get_session()
    for what in args.pages.split(","):
        try:
            r = sess.get(URLS[what], timeout=40, headers={"User-Agent": "Mozilla/5.0"})
            r.raise_for_status()
            r.encoding = "utf-8"
            rows, meta = PARSERS[what](r.text, pd.Timestamp.now("UTC").floor("s"))
            if not rows:
                raise ValueError("no values found, the page layout may have changed")
            _append(pd.DataFrame(rows, columns=["series_id", "timestamp", "value"]), what)
            write_series_meta(NAME, meta)
        except Exception as e:   # one page failing must not stop the other
            log.error("%s: %s", what, e)
