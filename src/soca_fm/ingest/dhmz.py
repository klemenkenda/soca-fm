"""Weather across the Croatian border, live: ten stations of DHMZ within about 20 km of Slovenia (D-224).

GET https://vrijeme.hr/hrvatska_n.xml

One file for all of Croatia (20 kB), with the state of one hour. DHMZ writes it again several times in that hour, and some
stations come only with a later writing. It is asked every half hour, with the ETag of the last answer: what has not
changed is not downloaded.

- **Time:** ``Datum`` and ``Termin`` are local time with summer time. Old public copies of the file say so: the
  hour 20 was written at 18:36 UTC on 13 September 2026, and at 19:46 UTC on 25 December. In October the hour 2 comes
  twice, and the file does not say which it is: both are left out.
- **Humidity 0** stands for a dead sensor (Bosiljevo), ``-`` for no value.
- **Pressure** is reduced to sea level; with a ``*`` it is the pressure at the station (Parg).
- **Wind direction** is one of eight; here in degrees, and none in a calm (``C``).

Only the stations' measurements are taken, not the words for the weather nor the tendency of the pressure.
"""

from __future__ import annotations

import datetime as dt
import logging
from typing import Any, ClassVar, NamedTuple

import pandas as pd

from ._resting import RestingPoller
from .common import get_session
from .contract import Connector, Options, Product
from .http import fetch
from .meta import SeriesMeta
from .poller import FeedSpec
from .textutil import to_number
from .xmlsafe import fromstring as xml_fromstring

log = logging.getLogger("soca_fm.ingest")

NAME = "dhmz"
DOMAIN = "weather"
DESCRIPTION = "Weather across the Croatian border (DHMZ), live"
AUTH = None
API = "https://vrijeme.hr/hrvatska_n.xml"
PROVENANCE = dict(
    publisher="Državni hidrometeorološki zavod (DHMZ), Croatia",
    landing="https://meteo.hr/proizvodi.php?section=podaci&param=xml_korisnici",
    endpoints=[API],
    docs="https://meteo.hr/proizvodi.php?section=podaci&param=xml_korisnici",
    licence="Open Licence - The Republic of Croatia (Otvorena dozvola): any use, with the source and the date of the "
    "last update named, the data set linked and changes said",
    licence_short="Open Licence - The Republic of Croatia",
    licence_url="https://data.gov.hr/open-licence-republic-croatia",
    attribution="Izvor: DHMZ, https://vrijeme.hr/hrvatska_n.xml",
    notes="Changed by us: the wind direction is given in degrees, and values that stand for none are left out.",
    watch=[],
    checked="2026-12-25",
)
EVERY = dt.timedelta(minutes=30)
ZONE = "Europe/Zagreb"
AHEAD = pd.Timedelta(minutes=5)
OLD = pd.Timedelta(hours=6)  # a file that stands still, or a midnight with the wrong date
# code -> name in the file
STATIONS = {
    "parg": "Parg-Čabar",
    "crni_lug": "Crni Lug - NP Risnjak",
    "bosiljevo": "Bosiljevo",
    "ogulin": "Ogulin",
    "karlovac": "Karlovac",
    "krapina": "Krapina",
    "varazdin": "Varaždin",
    "strigova": "Štrigova",
    "rijeka": "Rijeka",
    "opatija": "Opatija",
}
CODES = {name: code for code, name in STATIONS.items()}


class Quantity(NamedTuple):
    unit: str
    label: str


QUANTITIES = {
    "air_temp_c": Quantity("°C", "Air temperature"),
    "rh_pct": Quantity("%", "Relative humidity"),
    "pressure_msl_hpa": Quantity("hPa", "Air pressure reduced to sea level"),
    "pressure_hpa": Quantity("hPa", "Air pressure at station level"),
    "wind_speed_ms": Quantity("m/s", "Wind speed"),
    "wind_dir_deg": Quantity("°", "Wind direction"),
}
WAYS = {way: 45.0 * i for i, way in enumerate(("N", "NE", "E", "SE", "S", "SW", "W", "NW"))}
SPEC = Connector(
    name=NAME,
    domain=DOMAIN,
    title=DESCRIPTION,
    auth=AUTH,
    provenance=PROVENANCE,
    products=[
        Product(
            "live",
            mode="poll",
            every=EVERY,
            job=NAME,
            args="live",
            title="Weather across the Croatian border",
            feed_limit=dt.timedelta(hours=4),
        )
    ],
    default=("live",),
)


def hour_of(root: Any) -> pd.Timestamp | None:
    """The hour of the file in UTC; None for the one that comes twice in October."""
    day = pd.to_datetime(root.findtext("DatumTermin/Datum").strip(), format="%d.%m.%Y")
    local = day + pd.Timedelta(hours=int(root.findtext("DatumTermin/Termin")))
    at = pd.DatetimeIndex([local]).tz_localize(ZONE, ambiguous="NaT")[0]
    return None if pd.isna(at) else at.tz_convert("UTC")


def measured(data: Any) -> dict[str, float]:
    """{variable: value} of one station."""

    def text(tag: str) -> str:
        return (data.findtext(tag) or "").strip()

    pressure = text("Tlak")
    got = {
        "air_temp_c": to_number(text("Temp")),
        "rh_pct": to_number(text("Vlaga")) or None,
        "pressure_hpa" if pressure.endswith("*") else "pressure_msl_hpa": to_number(pressure.rstrip("*")),
        "wind_speed_ms": to_number(text("VjetarBrzina")),
        "wind_dir_deg": WAYS.get(text("VjetarSmjer")),
    }
    if not got["wind_speed_ms"]:
        got["wind_dir_deg"] = None
    return {k: v for k, v in got.items() if v is not None and v == v}


def described(code: str, variable: str, lat: float, lon: float) -> SeriesMeta:
    q = QUANTITIES[variable]
    return SeriesMeta(
        f"{NAME}:{code}:{variable}",
        domain=DOMAIN,
        station_id=code,
        station_name=STATIONS[code],
        variable=variable,
        unit=q.unit,
        period="1 hour",
        statistic="instant",
        time_label="instant",
        time_source="feed",
        lat=lat,
        lon=lon,
        extra={
            "label": q.label,
            "country": "HR",
            "covariate_type": "past",
            "timestamp_note": "UTC, from local time with summer time; whether a value is of the moment or a mean is not stated",
        },
    )


class Weather(RestingPoller):
    source = NAME
    feeds: ClassVar[dict[str, FeedSpec]] = {"weather": FeedSpec(every=EVERY)}

    def __init__(self, session: Any = None):
        self.session = session
        self.version: str | None = None  # the ETag of the last answer that was stored
        self.coming: str | None = None
        self.seen: dict[str, tuple[pd.Timestamp, float]] = {}

    def fetch(self, feed: str) -> bytes | None:
        self.session = self.session or get_session(retries=0, retry_429=False)
        ask = {"If-None-Match": self.version} if self.version else {}
        r = fetch(self.session, API, headers=ask, attempts=1, timeout=60, allow_redirects=False)
        if r.status_code == 304:
            return None
        self.coming = self.answer(r).headers.get("ETag")
        return r.content

    def parse(self, feed: str, payload: bytes, fetched_at: pd.Timestamp) -> tuple[pd.DataFrame, list[SeriesMeta]]:
        """What the answers before did not have: the same hour is written several times."""
        root = xml_fromstring(payload)
        found = {CODES[n]: g for g in root.findall("Grad") if (n := (g.findtext("GradIme") or "").strip()) in CODES}
        if not found:
            raise ValueError("none of our stations is in the file")
        at, rows, metas = hour_of(root), [], []
        if at is None:
            return pd.DataFrame(), []
        if not -AHEAD <= fetched_at - at <= OLD:
            raise ValueError(f"the file is of {at:%Y-%m-%d %H:%M} UTC, which cannot be now")
        for code, g in found.items():
            lat, lon = float(g.findtext("Lat")), float(g.findtext("Lon"))
            for variable, value in measured(g.find("Podatci")).items():
                metas.append(described(code, variable, lat, lon))
                rows.append((metas[-1].series_id, at, value))
        new = [r for r in rows if self.seen.get(r[0]) != r[1:]]
        return pd.DataFrame(new, columns=["series_id", "timestamp", "value"]), metas

    def poll_feed(self, feed: str, state: dict) -> int:
        n = super().poll_feed(feed, state)
        if self.coming:  # only now are the values on the disk
            self.version, self.coming = self.coming, None
        return n

    def _stage(self, feed: str, df: pd.DataFrame, fetched: pd.Timestamp) -> Any:
        path = super()._stage(feed, df, fetched)
        self.seen.update({k: (t, v) for k, t, v in df[["series_id", "timestamp", "value"]].itertuples(index=False)})
        return path


def run(product: str, opts: Options) -> list[str]:
    return [] if opts.dry_run else Weather().run_product(opts.once)
