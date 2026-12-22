"""Live pages of Slovenian power plants -> our own archive (neither page keeps any history).

  dem   https://www.dem.si/sl/pretoki/        river flow at 8 hydropower plants and 2 dams on the Drava.
                                             The page gives no time: timestamp = time of our request
  nek   https://www.nek.si/aktualni-podatki   Krško nuclear plant: operating state, energy produced this year,
                                             Sava flow, temperature and warming by the plant, weather at
                                             the plant and in Krško; updated hourly, with the page's own time

  python -m soca_fm.ingest plants_live              one poll of both pages (the scheduler: every 15 min)
  python -m soca_fm.ingest plants_live --pages nek

A poller (``ingest/poller.py``): each poll is staged under ``_polls/<UTC day>/`` and the polls of a
finished day are merged into one file per page and day, ``dem_<day>``, ``nek_<day>``. Values that
did not change are stored too.
"""

from __future__ import annotations

import datetime as dt
import html
import logging
import re

import pandas as pd

from . import timeutil
from .common import get_session
from .contract import Alias, Connector, Options, Product
from .meta import SeriesMeta
from .poller import FeedSpec, Poller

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
DEM = {  # start of the name on the page -> (station id, lat, lon); coordinates from OpenStreetMap
    "HE Dravograd": ("he_dravograd", 46.5866, 15.0187),
    "HE Vuzenica": ("he_vuzenica", 46.5933, 15.1523),
    "HE Vuhred": ("he_vuhred", 46.5873, 15.2754),
    "HE Ožbalt": ("he_ozbalt", 46.5770, 15.4061),
    "HE Fala": ("he_fala", 46.5559, 15.4596),
    "HE Mariborski otok": ("he_mariborski_otok", 46.5686, 15.6042),
    "HE Zlatoličje": ("he_zlatolicje", 46.4481, 15.7866),
    "Jez Melje": ("jez_melje", 46.5603, 15.6734),
    "Jez Markovci": ("jez_markovci", 46.3882, 15.9265),
    "HE Formin": ("he_formin", 46.4027, 16.0318),
}
NEK_PLACES = {
    "Krško": ("krsko", 45.9590, 15.4917),
    "NEK": ("nek", 45.9382, 15.5159),
    "Reka Sava": ("sava_nek", 45.9382, 15.5159),
}
NEK_VARS = {
    "Relativna vlažnost": ("rel_humidity", "%"),
    "Hitrost vetra": ("wind_speed", "m/s"),
    "Smer vetra": ("wind_direction", "°"),
    "Zračni tlak": ("pressure", "hPa"),
    "Pretok": ("discharge", "m3/s"),
    "Trenutni prirast temperature vode": ("water_temp_rise", "°C"),
}
log = logging.getLogger(__name__)


def _text(s: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", s))).strip()


def _rec(sid, var, unit, station, name, lat, lon):
    return SeriesMeta(
        sid,
        domain=DOMAIN,
        variable=var,
        unit=unit,
        station_id=station,
        station_name=name,
        lat=lat,
        lon=lon,
        extra={"region": "SI", "covariate_type": "past"},
    )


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
        rows.append((sid, now, float(val.replace(".", "").replace(",", "."))))  # decimal comma
        meta.append(_rec(sid, "discharge", "m3/s", st, name, lat, lon))
    return rows, meta


def parse_nek(page: str, now: pd.Timestamp):
    m = re.search(r"Podatki osveženi.*?<b>\s*(\d+\.\s*\d+\.\s*\d{4}\s+\d+:\d+)", page, re.S)
    if not m:
        raise ValueError("nek: no update time on the page")
    # the repeated autumn hour is read as winter time, as it always was here (D-029)
    ts = timeutil.local_to_utc(
        pd.to_datetime(m.group(1).replace(". ", "."), format="%d.%m.%Y %H:%M"), ambiguous="second"
    )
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
        for k, v in re.findall(
            r"<dt>(.*?)</dt>\s*<dd><b>\s*(-?[\d.]+)\s*</b>", block, re.S
        ):  # decimal point; *** = no data
            k = _text(re.sub(r"<sup>.*?</sup>", "", k))
            if k == "Temperatura":
                add(place, *(("water_temp", "°C") if place == "Reka Sava" else ("air_temp", "°C")), v)
            elif k in NEK_VARS:
                add(place, *NEK_VARS[k], v)
    return rows, meta


PARSERS = {"dem": parse_dem, "nek": parse_nek}


EVERY = dt.timedelta(minutes=15)
SPEC = Connector(
    name=NAME,
    domain=DOMAIN,
    title=DESCRIPTION,
    auth=AUTH,
    provenance=PROVENANCE,
    # a short poll the scheduler starts, on both machines; neither page keeps history
    products=[
        Product(
            "pages",
            mode="periodic",
            every=EVERY,
            critical=True,
            job="plants_live",
            title="Drava hydropower plants and the Krško nuclear plant",
            timeout=dt.timedelta(minutes=10),
            hosts=("sentinel", "atena"),
            chunked=False,
            feeds={"dem": dt.timedelta(minutes=60), "nek": dt.timedelta(minutes=60)},
        )
    ],
    aliases=[Alias("--pages", to="only")],
)


class Plants(Poller):
    source = NAME
    feeds = {
        "dem": FeedSpec(every=EVERY, time="fetch"),  # the page gives no time
        "nek": FeedSpec(every=EVERY),
    }  # the page's own time, hourly

    def __init__(self, session=None):
        self.session = session

    def fetch(self, feed: str) -> bytes:
        self.session = self.session or get_session()
        r = self.session.get(URLS[feed], timeout=40, headers={"User-Agent": "Mozilla/5.0"})
        r.raise_for_status()
        return r.content

    def parse(self, feed: str, payload: bytes, fetched_at: pd.Timestamp):
        rows, meta = PARSERS[feed](payload.decode("utf-8", "replace"), fetched_at)
        if not rows:
            raise ValueError("no values found, the page layout may have changed")
        return pd.DataFrame(rows, columns=["series_id", "timestamp", "value"]), meta


def run(product: str, opts: Options) -> list[str]:
    pages = opts.items(list(URLS))
    bad = [x for x in pages if x not in URLS]
    if bad:
        raise SystemExit(f"plants_live: unknown page {bad[0]!r} (known: {', '.join(URLS)})")
    if opts.dry_run:
        return []
    stats = Plants().run(pages, once=True)  # one page failing does not stop the other
    if stats and all(n < 0 for n in stats.values()):
        raise RuntimeError(f"no page could be read: {', '.join(stats)}")
    return [f"_polls/{k}" for k, n in stats.items() if n > 0]
