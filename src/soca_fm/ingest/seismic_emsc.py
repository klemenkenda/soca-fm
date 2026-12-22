"""Earthquake catalogue for Slovenia and surroundings — EMSC FDSN event service.

ARSO publishes only the last ~4 weeks (potresi.arso.gov.si/sc/potresi/public);
the EMSC catalogue includes ARSO-authored locations/magnitudes historically.
  https://www.seismicportal.eu/fdsnws/event/1/query?minlat=..&format=text&starttime=..&endtime=..
Output: event list (raw) + daily series (event count, max magnitude) per region box.
License: EMSC terms (free, attribution).
"""

from __future__ import annotations

import datetime as dt
import io
import logging

import pandas as pd

from .chunks import Chunk, run_chunks
from .common import RateLimiter, get_session, save_raw, write_series_meta
from .contract import Alias, Connector, Options, Product
from .meta import SeriesMeta, period

NAME = "seismic"
DOMAIN = "geo"
DESCRIPTION = "EMSC FDSN earthquake catalogue around Slovenia → daily event counts / max magnitude"
AUTH = None
PROVENANCE = dict(
    publisher="EMSC (Euro-Mediterranean Seismological Centre)",
    landing="https://www.seismicportal.eu/",
    endpoints=["https://www.seismicportal.eu/fdsnws/event/1/query"],
    docs="https://www.seismicportal.eu/fdsn-wsevent.html",
    licence="CC BY 4.0",
    licence_url="https://www.seismicportal.eu/fdsn-wsevent.html",
    attribution="EMSC, Euro-Mediterranean Seismological Centre, https://www.seismicportal.eu (CC BY 4.0)",
    checked="2026-12-19",
)

API = "https://www.seismicportal.eu/fdsnws/event/1/query"
BOX = {"minlat": 45.2, "maxlat": 47.1, "minlon": 13.0, "maxlon": 16.9}
FIRST_YEAR = 1998
REFRESH_OPEN = dt.timedelta(hours=1)  # an open year: at every run of the 6-hourly job
log = logging.getLogger(__name__)

SPEC = Connector(
    name=NAME,
    domain=DOMAIN,
    title=DESCRIPTION,
    auth=AUTH,
    provenance=PROVENANCE,
    products=[
        Product(
            "events",
            mode="periodic",
            every=dt.timedelta(minutes=360),
            job="seismic",
            title="EMSC earthquakes (heatmap on the sensor map)",
            timeout=dt.timedelta(minutes=60),
        )
    ],
    aliases=[Alias("--start-year", to="start", year=True), Alias("--end-year", to="end", year=True)],
)


def fetch_year(sess, year: int, today: dt.date | None = None) -> pd.DataFrame:
    end = min(dt.date(year, 12, 31), today or dt.date.today())
    r = sess.get(
        API,
        params={**BOX, "starttime": f"{year}-01-01", "endtime": f"{end}T23:59:59", "format": "text", "limit": 20000},
        timeout=120,
    )
    if r.status_code == 204:
        return pd.DataFrame()
    r.raise_for_status()
    df = pd.read_csv(io.StringIO(r.text.lstrip("#")), sep="|")
    df.columns = [c.strip() for c in df.columns]
    return df


def settled(year: int, today: dt.date | None = None) -> bool:
    """A year's file is final once the year is 45 days over: late events and revisions are in."""
    return year < ((today or dt.date.today()) - dt.timedelta(days=45)).year


def daily_series(ev: pd.DataFrame) -> pd.DataFrame:
    t = pd.to_datetime(ev["Time"], utc=True).dt.floor("D")
    g = ev.assign(day=t).groupby("day")
    out = [
        pd.DataFrame({"series_id": "emsc:si:event_count", "timestamp": g.size().index, "value": g.size().values}),
        pd.DataFrame(
            {
                "series_id": "emsc:si:max_magnitude",
                "timestamp": g["Magnitude"].max().index,
                "value": g["Magnitude"].max().values,
            }
        ),
    ]
    return pd.concat(out)


def plan(product: str, opts: Options) -> list[Chunk]:
    """One file per year, ``events_<year>``. A year is open until it is 45 days over (it is fetched again at
    every run); then it is final."""
    first = (opts.start or dt.date(FIRST_YEAR, 1, 1)).year
    last = (opts.end or dt.date(opts.today.year, 12, 31)).year
    return [
        Chunk(f"events_{y}", dt.date(y, 1, 1), dt.date(y, 12, 31), open=not settled(y, opts.today), item=y)
        for y in range(first, last + 1)
    ]


def run(product: str, opts: Options) -> list[str]:
    sess, lim = get_session(), RateLimiter(1.0)

    def fetch_one(c: Chunk):
        with lim:
            ev = fetch_year(sess, c.item, opts.today)
        if ev.empty:
            return None
        save_raw(ev.to_csv(index=False), NAME, f"events_{c.item}.csv")
        return daily_series(ev)  # note: days without events are absent (= 0)

    try:
        return run_chunks(NAME, plan(product, opts), fetch_one, opts, refresh_open_after=REFRESH_OPEN)
    finally:
        if not opts.dry_run:
            write_series_meta(
                NAME,
                [
                    SeriesMeta(
                        "emsc:si:event_count",
                        domain=DOMAIN,
                        unit="events",
                        period=period("1D"),
                        statistic="sum",
                        time_label="period_start",
                        time_source="feed",
                        extra={"freq": "1D", "description": f"EMSC events in box {BOX}; missing day = 0"},
                    ),
                    SeriesMeta(
                        "emsc:si:max_magnitude",
                        domain=DOMAIN,
                        unit="M",
                        period=period("1D"),
                        statistic="max",
                        time_label="period_start",
                        time_source="feed",
                        extra={"freq": "1D"},
                    ),
                ],
            )
