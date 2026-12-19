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

from .common import (RateLimiter, already_done, get_session, save_frame, save_raw,
                     write_series_meta)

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
log = logging.getLogger(__name__)


def fetch_year(sess, year: int) -> pd.DataFrame:
    end = min(dt.date(year, 12, 31), dt.date.today())
    r = sess.get(API, params={**BOX, "starttime": f"{year}-01-01", "endtime": f"{end}T23:59:59",
                              "format": "text", "limit": 20000}, timeout=120)
    if r.status_code == 204:
        return pd.DataFrame()
    r.raise_for_status()
    df = pd.read_csv(io.StringIO(r.text.lstrip("#")), sep="|")
    df.columns = [c.strip() for c in df.columns]
    return df


def settled(year: int) -> bool:
    """A year's file is final once the year is 45 days over: late events and revisions are in."""
    return year < (dt.date.today() - dt.timedelta(days=45)).year


def daily_series(ev: pd.DataFrame) -> pd.DataFrame:
    t = pd.to_datetime(ev["Time"], utc=True).dt.floor("D")
    g = ev.assign(day=t).groupby("day")
    out = [pd.DataFrame({"series_id": "emsc:si:event_count", "timestamp": g.size().index, "value": g.size().values}),
           pd.DataFrame({"series_id": "emsc:si:max_magnitude", "timestamp": g["Magnitude"].max().index,
                         "value": g["Magnitude"].max().values})]
    return pd.concat(out)


def add_arguments(p):
    p.add_argument("--start-year", type=int, default=1998)
    p.add_argument("--end-year", type=int, default=dt.date.today().year)
    p.add_argument("--force", action="store_true")


def run(args):
    sess, lim = get_session(), RateLimiter(1.0)
    for y in range(args.start_year, args.end_year + 1):
        name = f"events_{y}"
        if already_done(NAME, name) and not args.force and settled(y):
            continue
        with lim:
            ev = fetch_year(sess, y)
        if ev.empty:
            continue
        save_raw(ev.to_csv(index=False), NAME, f"events_{y}.csv")
        save_frame(daily_series(ev), NAME, name)  # note: days without events are absent (= 0)
    write_series_meta(NAME, [
        {"series_id": "emsc:si:event_count", "domain": DOMAIN, "freq": "1D", "unit": "events",
         "description": f"EMSC events in box {BOX}; missing day = 0"},
        {"series_id": "emsc:si:max_magnitude", "domain": DOMAIN, "freq": "1D", "unit": "M"}])
