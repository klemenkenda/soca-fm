"""Car parks of Ljubljana, live: free spaces at the car parks of the city's company LPT.

A table on a public page (HTML, no auth), 18 kB compressed, renewed every 5 minutes and asked every 10. It holds
the present state and nothing older.

- **Free spaces are those for visitors** ("Dnevni uporabniki", paying by the hour or day). Spaces let by the month
  are counted apart on the page, where all of them were 0 on 2026-12-22: they are not taken.
- **Only car parks that give a number**, 24 of 51 on 2026-12-22. Those for tenants only, the P+R sites and those
  with a parking meter say no more than open or full.
- **The page's clock has no date** ("Nazadnje osveženo: 22:27", local time): the day is the one that puts it last
  before our request. A clock that stands still stores nothing, and one that is over an hour old is an error: a page
  that hangs would otherwise bring old counts under a new day.
- ``capacity`` in the metadata is the number of spaces for visitors that the page gives beside the free ones; it can
  be far below the size of the car park (336 of 715 at Kongresni trg).

Places: from each car park's own page on 2026-12-22, and from OpenStreetMap (ODbL) where LPT gives none; three
have none. They are kept here, so that one request is enough for all.

History: LPT publishes no archive. A crawl of 16 car parks from January to October 2014 lies in the bundle that
``atena`` reads (``bundle2014``); on 2026-12-22 it was not loaded.
"""

from __future__ import annotations

import datetime as dt
import html
import re
from typing import ClassVar, NamedTuple

import pandas as pd

from .common import get_session
from .contract import Connector, Options, Product
from .http import fetch
from .meta import SeriesMeta
from .poller import FeedSpec, Poller

NAME = "lpt_parking"
DOMAIN = "mobility"
DESCRIPTION = "Car parks of Ljubljana (LPT): free spaces, live"
AUTH = None
URL = "https://www.lpt.si/parkirisca/informacije-za-parkiranje/prikaz-zasedenosti-parkirisc"
PROVENANCE = dict(
    publisher="Javno podjetje Ljubljanska parkirišča in tržnice, d.o.o. (JP LPT)",
    landing=URL,
    endpoints=[URL],
    docs=None,
    licence="not stated by the publisher",
    licence_short="not stated",
    licence_url="https://www.lpt.si/o-podjetju/informacije-javnega-znacaja",
    attribution="JP LPT d.o.o., https://www.lpt.si; places of four car parks © OpenStreetMap contributors",
    notes="no terms of use on lpt.si (looked for on 2026-12-22); ask LPT before redistributing",
    watch=["LPT states no licence"],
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
            title="Car parks of Ljubljana",
            feeds={"parks": dt.timedelta(hours=2)},
        )
    ],
)
OSM = "OpenStreetMap"
# the last part of the address of a car park's page: (lat, lon) and, where it is not LPT's, who gives it
PLACES: dict[str, tuple[float, float] | tuple[float, float, str]] = {
    "bezigrad": (46.06251, 14.50828),
    "dolenjska-cesta-strelisce": (46.03929, 14.51751),
    "gosarjeva-ulica": (46.07451, 14.51806),
    "gospodarsko-razstavisce": (46.06186, 14.5101),
    "komanova-ulica": (46.08834, 14.51307),
    "ph-kongresni-trg": (46.05007, 14.50366, OSM),
    "ph-kozolec": (46.05679, 14.50491, OSM),
    "kranjceva-ulica": (46.07022, 14.52209),
    "linhartova": (46.06291, 14.50921),
    "metelkova-ulica": (46.05725, 14.51630, OSM),
    "mirje": (46.04677, 14.49441, OSM),
    "pr-barje": (46.02694, 14.49995),
    "pr-dolgi-most": (46.03658, 14.46329),
    "povsetova-ulica": (46.05113, 14.5291),
    "sanatorij-emona": (46.05375, 14.50892),
    "slovenceva-ulica": (46.08864, 14.50735),
    "tivoli-i": (46.05653, 14.50049),
    "tivoli-ii": (46.05985, 14.49715),
    "trg-mladinskih-delovnih-brigad": (46.04715, 14.49595),
    "trg-prekomorskih-brigad": (46.06857, 14.48933),
    "stembalova-ulica": (46.07912, 14.51537),
    "zale-i": (46.06862, 14.52884),
    "zale-ii": (46.06822, 14.53308),
    "zale-iii": (46.06797, 14.52603),
    "zale-iv": (46.0695, 14.52705),
    "zale-v": (46.0748, 14.53126),
    "pr-jezica": (46.0982, 14.51613),
    "pr-stanezice": (46.10733, 14.44779),
    "ph-src-stozice": (46.0805, 14.52368),
    "tacen": (46.11826, 14.46151),
    "bratislavska": (46.06957, 14.55051),
    "bs4": (46.08703, 14.51416),
    "ph-litijska-pesarska": (46.04803, 14.54823),
}
ZONE = "Europe/Ljubljana"
OLDEST = pd.Timedelta(hours=1)
CLOCK = re.compile(r"Nazadnje osveženo:\s*(\d{1,2}):(\d{2})")
PARK = re.compile(r'<a\b[^>]*href="[^"]*/([^"/]+)/?"[^>]*>(.*?)</a>', re.S)
CELL = re.compile(r'<p class="w-1/3">\s*([^<]*?)\s*</p>')


class Park(NamedTuple):
    code: str
    name: str
    free: int
    spaces: int


def read(page: str) -> tuple[str, list[Park]]:
    """The page -> its clock and the car parks that give numbers."""
    clock, head, body = CLOCK.search(page), page.find("Dnevni uporabniki"), page.find("<tbody>")
    if clock is None or not 0 <= head < body:
        raise ValueError("the page does not have the table of car parks that is known")
    titles = [t for t in CELL.findall(page[head:body]) if t]
    if titles[:2] != ["Prosta", "Na voljo"]:
        raise ValueError(f"the columns of the table are others: {titles}")
    parks = []
    for row in page[body : page.index("</tbody>", body)].split("<tr>")[1:]:
        link, cells = PARK.search(row), CELL.findall(row)
        if link and len(cells) >= 2 and cells[0].isdigit() and cells[1].isdigit():
            name = " ".join(html.unescape(link[2]).split())
            parks.append(Park(link[1], name, int(cells[0]), int(cells[1])))
    if not parks:
        raise ValueError("no car park gives a number")
    return f"{int(clock[1]):02d}:{clock[2]}", parks


def moment(clock: str, asked: pd.Timestamp) -> pd.Timestamp:
    """The last time before ``asked`` (UTC) when the clocks showed ``clock``; two minutes ahead of ours are allowed."""
    today, found = asked.tz_convert(ZONE).normalize().tz_localize(None), []
    for day in (today - pd.Timedelta(days=1), today, today + pd.Timedelta(days=1)):
        for summer in (True, False):  # the hour that comes twice in October
            t = pd.Timestamp(f"{day:%Y-%m-%d} {clock}").tz_localize(ZONE, ambiguous=summer, nonexistent="NaT")
            if t is not pd.NaT and t <= asked + pd.Timedelta(minutes=2):
                found.append(t.tz_convert("UTC"))
    return max(found)


def parse(page: str, asked: pd.Timestamp) -> tuple[pd.DataFrame, list[SeriesMeta]]:
    clock, parks = read(page)
    at = moment(clock, asked)
    if asked - at > OLDEST:
        raise ValueError(f"the page stands still: its clock says {clock}, we asked at {asked:%Y-%m-%d %H:%M} UTC")
    rows, metas = [], []
    for p in parks:
        key, place = f"{NAME}:{p.code}:free_spaces", PLACES.get(p.code)
        rows.append((key, at, float(p.free)))
        metas.append(
            SeriesMeta(
                key,
                domain=DOMAIN,
                station_id=p.code,
                station_name=p.name,
                variable="free_spaces",
                unit="count",
                statistic="instant",
                time_label="instant",
                time_source="feed",
                lat=place[0] if place else None,
                lon=place[1] if place else None,
                coord_source=place[2] if place and len(place) == 3 else None,
                extra={
                    "label": "Free car-park spaces",
                    "capacity": p.spaces,
                    "covariate_type": "past",
                    "timestamp_note": "UTC, from the page's clock (local time without a date)",
                },
            )
        )
    return pd.DataFrame(rows, columns=["series_id", "timestamp", "value"]), metas


class Parks(Poller):
    source = NAME
    feeds: ClassVar[dict[str, FeedSpec]] = {"parks": FeedSpec(every=EVERY)}

    def __init__(self, session=None):
        self.session, self.clock = session, None

    def fetch(self, feed: str) -> bytes | None:
        self.session = self.session or get_session()
        r = fetch(self.session, URL, attempts=2, backoff=10, timeout=30)
        r.raise_for_status()
        clock, _ = read(r.content.decode("utf-8"))
        if clock == self.clock:
            return None  # the page stands still: a count is not repeated under a new time
        self.clock = clock
        return r.content

    def parse(self, feed: str, payload: bytes, fetched_at: pd.Timestamp) -> tuple[pd.DataFrame, list[SeriesMeta]]:
        return parse(payload.decode("utf-8"), fetched_at)


def run(product: str, opts: Options) -> list[str]:
    if opts.dry_run:
        return []
    poller = Parks()
    if not opts.once:
        poller.run()  # for ever
    stats = poller.run(once=True)
    if any(n < 0 for n in stats.values()):
        raise RuntimeError("the page of the car parks could not be read")
    return [f"_polls/{k}" for k, n in stats.items() if n > 0]
