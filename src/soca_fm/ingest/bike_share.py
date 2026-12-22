"""Shared bikes in Slovenia, live: bikes and free docks at every station of eight systems.

API: GBFS, the open format of shared mobility (JSON, no auth). BicikeLJ (Ljubljana) and MBajk (Maribor) from
  JCDecaux (GBFS 3.0); the systems of Nomago Bikes from nextbike (GBFS 2.3): Bicikel (Ljubljana and around),
  Kolesce (Celje and around), Go2Go (Nova Gorica, and Gorizia across the border), Zanaprej (Zagorje) and
  Korobajk (Koroška).

An answer holds the present state and nothing older; the feeds renew it every minute or faster. It is asked
every 10 minutes, about 6 kB compressed for all systems together; names and places of the stations once a day.

- The time of a value is the feed's own ``last_updated``. JCDecaux's ``last_reported`` of a station is not it:
  it stayed hours old while the counts of the station changed (2026-12-22).
- A station that does not rent is ``closed`` in ``quality_flag`` (a system may close for the winter); one that is
  not installed is left out.
- Bikes and free docks need not add up to the docks: some bikes and docks are out of order, and at nextbike's
  stations more bikes may stand than there are docks.

Only counts of stations are taken: nothing about single bikes, trips or riders.

History: the same quantities at 36 stations of BicikeLJ from January to October 2014 are in ``atena``
(``bundle2014``); the registry puts them at the same stations. No other archive was found.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import json
import logging
from typing import Any, ClassVar

import pandas as pd

from .common import RateLimiter, get_session
from .contract import Connector, Options, Product
from .http import fetch
from .meta import SeriesMeta
from .poller import FeedSpec, Poller

NAME = "bike_share"
DOMAIN = "mobility"
DESCRIPTION = "Shared bikes in Slovenia: bikes and free docks at each station (BicikeLJ, MBajk, Nomago Bikes), live"
AUTH = None
JCDECAUX = "https://api.cyclocity.fr/contracts/{}/gbfs/v3"
NEXTBIKE = "https://gbfs.nextbike.net/maps/gbfs/v2/nextbike_{}/sl"


@dataclasses.dataclass(frozen=True)
class System:
    title: str
    base: str
    country: str = "SI"


SYSTEMS = {
    "bicikelj": System("BicikeLJ", JCDECAUX.format("ljubljana")),
    "mbajk": System("MBajk", JCDECAUX.format("maribor")),
    "bicikel": System("Bicikel", NEXTBIKE.format("cc")),
    "kolesce": System("Kolesce", NEXTBIKE.format("cn")),
    "go2go": System("Go2Go", NEXTBIKE.format("ce")),
    "go2go_gorizia": System("Go2Go Gorizia", NEXTBIKE.format("cd"), "IT"),
    "zanaprej": System("Zanaprej", NEXTBIKE.format("cf")),
    "korobajk": System("Korobajk", NEXTBIKE.format("cx")),
}
PROVENANCE = dict(
    publisher="JCDecaux (BicikeLJ, MBajk); nextbike GmbH and Nomago d.o.o. (Nomago Bikes)",
    landing="https://developer.jcdecaux.com/",
    endpoints=[f"{s.base}/station_status.json" for s in SYSTEMS.values()],
    docs="https://gbfs.org/",
    licence="Licence Ouverte 1.0 (Etalab) for BicikeLJ and MBajk, CC0 1.0 for Nomago Bikes, both named in the feeds "
    "themselves",
    licence_short="Licence Ouverte 1.0; CC0 1.0",
    licence_url="https://developer.jcdecaux.com/files/Open-Licence-fr.pdf",
    attribution="JCDecaux (BicikeLJ, MBajk); nextbike / Nomago Bikes",
    notes="The Licence Ouverte asks for the producer's name and the date of the last update.",
    watch=[],
    checked="2026-12-22",
)
EVERY = dt.timedelta(minutes=10)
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
            title="Shared bikes",
            feeds={k: dt.timedelta(hours=2) for k in SYSTEMS},
        )
    ],
)
LABELS = {"bikes_available": "Bikes available", "docks_free": "Free docks"}
COLUMNS = ["series_id", "timestamp", "value", "quality_flag"]
log = logging.getLogger(__name__)


def text(name: Any) -> str:
    """A name: plain text in GBFS 2, a list with languages in GBFS 3."""
    if isinstance(name, str):
        return name.strip()
    return str(next((n["text"] for n in name if n.get("language") == "sl"), name[0]["text"])).strip()


def moment(value: Any) -> pd.Timestamp:
    """The feed's time: seconds since 1970 in GBFS 2, ISO 8601 in GBFS 3."""
    t = pd.Timestamp(value, unit="s", tz="UTC") if isinstance(value, (int, float)) else pd.Timestamp(value)
    return t.tz_convert("UTC").floor("s")


def parse(system: str, information: dict, status: dict) -> tuple[pd.DataFrame, list[SeriesMeta]]:
    """The two answers of a system -> tidy frame and the records of the series in it."""
    places = {str(s["station_id"]): s for s in information["data"]["stations"]}
    at, about = moment(status["last_updated"]), SYSTEMS[system]
    rows, metas = [], []
    for s in status["data"]["stations"]:
        code = str(s["station_id"])
        place = places.get(code)
        if place is None or not s["is_installed"]:
            continue
        bikes = s["num_vehicles_available"] if "num_vehicles_available" in s else s["num_bikes_available"]
        for variable, value in (("bikes_available", bikes), ("docks_free", s.get("num_docks_available"))):
            if value is None:
                continue
            key = f"{NAME}:{system}:{code}:{variable}"
            rows.append((key, at, float(value), None if s["is_renting"] else "closed"))
            metas.append(
                SeriesMeta(
                    key,
                    domain=DOMAIN,
                    station_id=f"{system}:{code}",
                    station_name=text(place["name"]),
                    variable=variable,
                    unit="count",
                    statistic="instant",
                    time_label="instant",
                    time_source="feed",
                    lat=place["lat"],
                    lon=place["lon"],
                    extra={
                        "label": LABELS[variable],
                        "country": about.country,
                        "system": about.title,
                        "docks_total": place.get("capacity"),
                        "covariate_type": "past",
                        "timestamp_note": "UTC, when the feed was last renewed",
                    },
                )
            )
    return pd.DataFrame(rows, columns=COLUMNS), metas


class Bikes(Poller):
    source = NAME
    feeds: ClassVar[dict[str, FeedSpec]] = {k: FeedSpec(every=EVERY) for k in SYSTEMS}

    def __init__(self, session=None):
        self.session, self.limiter = session, RateLimiter(0.5)
        self.places: dict[str, tuple[dt.date, dict]] = {}
        self.renewed: dict[str, Any] = {}

    def _get(self, system: str, name: str) -> dict:
        self.session = self.session or get_session()
        url = f"{SYSTEMS[system].base}/{name}.json"
        r = fetch(self.session, url, attempts=2, backoff=10, limiter=self.limiter, timeout=30)
        r.raise_for_status()
        answer = r.json()
        if not answer["data"]["stations"]:
            raise ValueError(f"{system}: no station in {name}")
        return answer

    def fetch(self, feed: str) -> bytes | None:
        status = self._get(feed, "station_status")
        if self.renewed.get(feed) == status["last_updated"]:
            return None  # the feed stands still: a value is not repeated under a new time
        today, held = self.now().date(), self.places.get(feed)
        ids = {str(s["station_id"]) for s in status["data"]["stations"]}
        if held is None or held[0] != today:
            held = self.places[feed] = (today, self._get(feed, "station_information"))
            unknown = ids - {str(s["station_id"]) for s in held[1]["data"]["stations"]}
            if unknown:
                log.warning("[%s] %s: %d stations without a place are left out", NAME, feed, len(unknown))
        self.renewed[feed] = status["last_updated"]
        return json.dumps({"information": held[1], "status": status}).encode()

    def parse(self, feed: str, payload: bytes, fetched_at: pd.Timestamp) -> tuple[pd.DataFrame, list[SeriesMeta]]:
        answer = json.loads(payload)
        return parse(feed, answer["information"], answer["status"])


def run(product: str, opts: Options) -> list[str]:
    if opts.dry_run:
        return []
    poller = Bikes()
    if not opts.once:
        poller.run()  # for ever
    stats = poller.run(once=True)
    if stats and all(n < 0 for n in stats.values()):
        raise RuntimeError("no system could be read")
    return [f"_polls/{k}" for k, n in stats.items() if n > 0]
