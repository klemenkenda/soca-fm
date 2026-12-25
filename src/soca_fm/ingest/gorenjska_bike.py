"""Shared bikes of GORENJSKA.BIKE, live: free bikes and free docks at each station (D-229).

GET https://www.gorenjska.bike/o-storitvi/postajalisca      the public page of the stations (17 kB)

One system of ten municipalities, among them Škofja Loka (eKOLOka), Kranj (KRsKOLESOM) and Domžale (DBajk). The page draws
its map from a list in its own text, with the counts of every station. We read that list.

- **Terms:** the general terms (22 April 2025) were read to the end in Slovenian and English on 2026-12-25: they are about
  hiring a bike and say nothing on the use of the data. The imprint reserves all rights. The source is closed as a whole.
- **Counts only.** The page also lists single bikes at each station. ``counts`` drops them before anything is saved, and the
  page itself is never kept. Nothing about bikes, trips or riders is stored.
- **Time:** the page gives none, so a value has the time of our look. That a page stands still cannot be seen at once, as
  nothing may move in a night. When all counts have been the same for a day, nothing is stored until one changes.
- **Out of order:** a station with the status MALFUNCTION mostly shows no bikes and all docks free. Its counts are marked as
  suspect.
- **Not taken:** "Za servis CTM", which is a workshop.
- **Winter:** the operators may take bikes away or close the system in the cold months.
- **Requests:** one page every 15 minutes. It has no ETag. A refusal stops all of it for 24 hours.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import re
from typing import Any, ClassVar

import pandas as pd

from ._resting import RestingPoller
from .common import get_session
from .contract import Connector, Options, Product
from .http import fetch
from .meta import SeriesMeta
from .poller import FeedSpec

log = logging.getLogger("soca_fm.ingest")

NAME = "gorenjska_bike"
DOMAIN = "mobility"
DESCRIPTION = "Shared bikes of GORENJSKA.BIKE: free bikes and free docks at each station, live"
AUTH = None
PAGE = "https://www.gorenjska.bike/o-storitvi/postajalisca"
PROVENANCE = dict(
    publisher="GORENJSKA.BIKE: the municipalities of the system",
    landing="https://www.gorenjska.bike/",
    endpoints=[PAGE],
    docs=PAGE,
    licence="not stated by the publisher",
    licence_short="not stated",
    licence_url=PAGE,
    attribution="GORENJSKA.BIKE (www.gorenjska.bike)",
    conditions=["with a login only (D-229)", "counts of stations only, nothing about single bikes"],
    notes="The general terms of 22 April 2025 are about hiring a bike and say nothing on the use of the data; the imprint "
    "reserves all rights. Read on 2026-12-25.",
    watch=["the municipalities have not been asked yet"],
    checked="2026-12-25",
)
EVERY = dt.timedelta(minutes=15)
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
            title="Shared bikes of GORENJSKA.BIKE",
            feeds={"page": dt.timedelta(hours=2)},
        )
    ],
    default=("live",),
)
STILL = pd.Timedelta(days=1)  # so long all counts may stay the same
WORKSHOPS = frozenset({143})  # "Za servis CTM"
LABELS = {"bikes_available": "Bikes available", "docks_free": "Free docks"}
COLUMNS = ["series_id", "timestamp", "value", "quality_flag"]


def counts(page: str) -> list[dict[str, Any]]:
    """The stations in the page's text, with their counts and without the single bikes."""
    found = re.search(r"\blocations\s*=\s*(?=\[)", page)
    if not found:
        raise ValueError("the page has no list of stations")
    out = [
        {
            "id": int(s["id"]),
            "name": " ".join(s["name"].split()),
            "lat": float(s["latitude"]),
            "lon": float(s["longitude"]),
            "docks": int(s["numberOfLocks"]),
            "bikes_available": int(s["numberOfFreeBikes"]),
            "docks_free": int(s["numberOfFreeLocks"]),
            "works": s["status"] == "OPERATIONAL",
        }
        for s in json.JSONDecoder().raw_decode(page, found.end())[0]
        if int(s["id"]) not in WORKSHOPS
    ]
    if not out:
        raise ValueError("the list of stations is empty")
    return out


class Stations(RestingPoller):
    source = NAME
    feeds: ClassVar[dict[str, FeedSpec]] = {"page": FeedSpec(every=EVERY)}

    def __init__(self, session: Any = None):
        self.session = session

    def fetch(self, feed: str) -> bytes | None:
        self.session = self.session or get_session(retries=0, retry_429=False)
        r = fetch(self.session, PAGE, attempts=1, timeout=60, allow_redirects=False)
        found, now = counts(self.answer(r).content.decode("utf-8")), self.now()
        look = {str(s["id"]): [s["bikes_available"], s["docks_free"]] for s in found}
        notes = self._notes()
        if notes.get("look") != look:
            self._note(look=look, since=now.isoformat())
        elif now - pd.Timestamp(notes["since"]) >= STILL:
            log.warning("[%s] all counts are the same since %s: nothing is stored", NAME, notes["since"])
            return None
        return json.dumps(found, ensure_ascii=False).encode()

    def parse(self, feed: str, payload: bytes, fetched_at: pd.Timestamp) -> tuple[pd.DataFrame, list[SeriesMeta]]:
        at, rows, metas = fetched_at.floor("s"), [], []
        for s in json.loads(payload):
            for variable, label in LABELS.items():
                key = f"{NAME}:{s['id']}:{variable}"
                rows.append((key, at, float(s[variable]), None if s["works"] else "malfunction"))
                metas.append(
                    SeriesMeta(
                        key,
                        domain=DOMAIN,
                        station_id=str(s["id"]),
                        station_name=s["name"],
                        variable=variable,
                        unit="count",
                        statistic="instant",
                        time_label="instant",
                        time_source="fetch",
                        lat=s["lat"],
                        lon=s["lon"],
                        extra={
                            "label": label,
                            "docks_total": s["docks"],
                            "covariate_type": "past",
                            "timestamp_note": "UTC, when we looked; the page gives no time",
                        },
                    )
                )
        return pd.DataFrame(rows, columns=COLUMNS), metas


def run(product: str, opts: Options) -> list[str]:
    return [] if opts.dry_run else Stations().run_product(opts.once)
