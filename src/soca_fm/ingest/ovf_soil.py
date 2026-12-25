"""Soil moisture and temperature at Vasszentmihály, Hungary, 14 km from Slovenia (D-225).

GET https://aszalymonitoring.vizugy.hu/api.php?view=getmeas&varid=&statid=&fromdate=

The drought network of the Hungarian water directorate (OVF) measures in the soil at 10, 20, 30, 45, 60 and 75 cm. Of its
137 stations only this one is within 20 km of Slovenia.

- **Terms:** the page of the terms says that the measurements may be used freely with the source named, and the description
  of the API that they are free for anyone without registration. The general part of the same page gives the site and the app
  for personal, non-commercial use only. That the first holds for what we do is **our reading** (D-225), so the source is
  closed as a whole. If OVF objects, the job stops and the source goes.
- **Requests:** the API gives one quantity at a time. One request at most every 15 minutes, as OVF asks for its data, so that
  the twelve take three hours; each is asked every 6 hours, which is how often stations renew in winter. It asks from the day of
  the newest value that we have. A refusal stops all of it for 24 hours.
- **Moisture** comes in % of the volume of the soil and is stored as a share (m3/m3).
- **Time:** the API gives local time with summer time. The hour that comes twice in October is there once, without saying which
  of the two it is, and is left out.
- **Not taken:** air temperature, humidity and rain, which GeoSphere's station of Güssing has 12 km away; the drought index and
  the water deficit, which are computed.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import math
from typing import Any, ClassVar, NamedTuple

import pandas as pd

from ._resting import RestingPoller
from .common import get_session
from .contract import Connector, Options, Product
from .http import fetch
from .meta import SeriesMeta
from .poller import FeedSpec

log = logging.getLogger("soca_fm.ingest")

NAME = "ovf_soil"
DOMAIN = "meteo"
DESCRIPTION = "Soil moisture and temperature at Vasszentmihály (Hungary), live"
AUTH = None
API = "https://aszalymonitoring.vizugy.hu/api.php"
TERMS = "https://aszalymonitoring.vizugy.hu/index.php?view=usercond"
PROVENANCE = dict(
    publisher="Országos Vízügyi Főigazgatóság (OVF), the Hungarian water directorate",
    landing="https://aszalymonitoring.vizugy.hu/",
    endpoints=[API],
    docs="https://aszalymonitoring.vizugy.hu/makings/api.docx",
    licence="own terms: measurements free to use with the source named, but the general terms of the site and the app are "
    "stricter, not yet confirmed by OVF",
    licence_short="own terms",
    licence_url=TERMS,
    attribution="Országos Vízügyi Főigazgatóság (aszalymonitoring.vizugy.hu)",
    conditions=["with a login only (D-225)", "name the source", "no sale of the raw data", "partly unprocessed values"],
    notes="No standard licence. The terms free the measurements, and the description of the API says that they are free for "
    "anyone without registration; the general part gives the site and the app for personal, non-commercial use. Read on 2026-12-25.",
    watch=["OVF has not yet confirmed our reading of its terms"],
    checked="2026-12-25",
)
EVERY = dt.timedelta(hours=6)
GAP = pd.Timedelta(minutes=15)  # between any two requests
BACK = pd.Timedelta(days=31)  # the longest gap that is filled
ZONE = "Europe/Budapest"
AHEAD = pd.Timedelta(minutes=5)
# the position is given in the Hungarian grid (EOV 448477, 184163); ours after conversion
STATION, NAMED, LAT, LON = "CD0C4525-CD53-488B-AA3B-1DF8B253478F", "Vasszentmihály", 46.9709, 16.3986


class Quantity(NamedTuple):
    varid: int
    variable: str
    unit: str
    label: str
    factor: float = 1


DEPTHS = (10, 20, 30, 45, 60, 75)  # cm; the numbers of the quantities go in this order
FEEDS = {
    **{
        f"moisture{cm}": Quantity(8 + i, f"soil_moisture_{cm}cm", "m3/m3", f"Soil moisture at {cm} cm", 0.01)
        for i, cm in enumerate(DEPTHS)
    },
    **{
        f"temp{cm}": Quantity(2 + i, f"soil_temp_{cm}cm_c", "°C", f"Soil temperature at {cm} cm")
        for i, cm in enumerate(DEPTHS)
    },
}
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
            title="Soil at Vasszentmihály",
            feeds={feed: dt.timedelta(hours=24) for feed in FEEDS},
        )
    ],
    default=("live",),
)


def rows(payload: bytes) -> list[tuple[pd.Timestamp, float]]:
    """(local time, value as it came) of an answer for one station and one quantity."""
    d = json.loads(payload)
    entries = d.get("entries") if isinstance(d, dict) else None
    if not isinstance(entries, list):
        raise ValueError("the answer has no list of entries")
    if entries and isinstance(entries[0], list):  # as it is with values: a list in the list
        entries = entries[0]
    elif entries and "date" not in entries[0]:  # an hour is missing between: {"0": …, "2": …}
        entries = list(entries[0].values())
    out = []
    for e in entries:
        value = float(e["value"]) if e["value"] not in (None, "") else math.nan
        if math.isfinite(value):
            out.append((pd.to_datetime(e["date"], format="%Y-%m-%d %H:%M:%S.%f"), value))
    return out


class Soil(RestingPoller):
    source = NAME
    feeds: ClassVar[dict[str, FeedSpec]] = {feed: FeedSpec(every=EVERY, raw_every=1) for feed in FEEDS}

    def __init__(self, session: Any = None):
        self.session = session

    def _left(self) -> pd.Timedelta:
        """How long nothing may be asked yet."""
        asked = self._notes().get("asked")
        return pd.Timedelta(0) if not asked else max(pd.Timedelta(0), pd.Timestamp(asked) + GAP - self.now())

    def poll(self, feeds, state, *, due_only):
        """One quantity at a time: the one that was asked longest ago."""
        if self._left() > pd.Timedelta(0):
            return {}
        first = min(feeds, key=lambda f: state["feeds"].get(f, {}).get("last") or 0)
        return super().poll([first], state, due_only=due_only)

    def _pause(self, feeds, state):
        return min(self.tick, max(super()._pause(feeds, state), self._left().total_seconds()))

    def fetch(self, feed: str) -> bytes | None:
        self.session = self.session or get_session(retries=0, retry_429=False)
        now = self.now()
        today = now.tz_convert(ZONE).tz_localize(None).normalize()
        newest = dict(self._notes().get("newest") or {})
        since = pd.Timestamp(newest[feed]) if feed in newest else today - pd.Timedelta(days=1)
        self._note(asked=now.isoformat())  # before the request: a restart must not ask at once again
        params = {
            "view": "getmeas",
            "varid": FEEDS[feed].varid,
            "statid": STATION,
            "fromdate": f"{max(since, today - BACK):%Y-%m-%d}",
        }
        r = fetch(self.session, API, params=params, attempts=1, timeout=90, allow_redirects=False)
        payload = self.answer(r).content
        if got := rows(payload):
            newest[feed] = f"{min(max(t for t, _ in got), today):%Y-%m-%d}"
            self._note(newest=newest)
        return payload

    def parse(self, feed: str, payload: bytes, fetched_at: pd.Timestamp) -> tuple[pd.DataFrame, list[SeriesMeta]]:
        q, got = FEEDS[feed], rows(payload)
        local = pd.DatetimeIndex([t for t, _ in got])
        df = pd.DataFrame(
            {
                "series_id": f"{NAME}:{q.variable}",
                "timestamp": local.tz_localize(ZONE, ambiguous="NaT", nonexistent="NaT").tz_convert("UTC"),
                "value": [round(x * q.factor, 4) for _, x in got],
            }
        )
        ahead = df["timestamp"] > fetched_at + AHEAD
        if ahead.any():
            log.error("[%s] %s: %d values are ahead of us and left out", NAME, feed, int(ahead.sum()))
        return df[~ahead].dropna(subset=["timestamp"]), [described(q)]


def described(q: Quantity) -> SeriesMeta:
    return SeriesMeta(
        f"{NAME}:{q.variable}",
        domain=DOMAIN,
        station_id="vasszentmihaly",
        station_name=NAMED,
        variable=q.variable,
        unit=q.unit,
        period="1 hour",
        statistic="instant",
        time_label="instant",
        time_source="feed",
        lat=LAT,
        lon=LON,
        extra={
            "label": q.label,
            "covariate_type": "past",
            "country": "HU",
            "timestamp_note": "UTC, from local time with summer time; whether a value is of the moment or of the hour is not stated",
        },
    )


def run(product: str, opts: Options) -> list[str]:
    return [] if opts.dry_run else Soil().run_product(opts.once)
