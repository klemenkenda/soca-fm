"""Earthquakes: the list ARSO keeps of its own network, and the EMSC catalogue.

The two providers give the same earthquake different ids, times (to a few seconds) and places (to
a few kilometres), so each keeps its own event. ``link`` then names the pairs: origin times less
than 30 s and epicentres less than 30 km apart, each the other's nearest. Both get
``attrs.same_as``; the EMSC one gets ``attrs.primary = false``, because for Slovenia the ARSO
location is the better one.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd
import psycopg

from .store import Parsed, band

ARSO, EMSC = "arso_potresi", "seismic"
BANDS = (2.0, 3.0, 4.0, 5.0)  # severity 0 below magnitude 2, ... 4 from magnitude 5
SAME_S, SAME_M = 30, 30_000


def _rows(d: pd.DataFrame, attrs: list[dict[str, Any]]) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "type": "earthquake",
            "ext_id": d["id"].astype(str).to_numpy(),
            "t_start": d["time"].to_numpy(),
            "x": d["lon"].to_numpy(),
            "y": d["lat"].to_numpy(),
            "srid": 4326,
            "geom_quality": "exact",
            "severity": [band(m, BANDS) for m in d["magnitude"]],
            "magnitude": d["magnitude"].to_numpy(),
            "attrs": attrs,
        }
    )


def parse_arso(path: Path) -> Parsed:
    """``raw/arso_potresi/files/events.csv``: the archive the connector keeps of ARSO's 30-day feed.
    An event ARSO took back (``withdrawn_at``) is not an event."""
    d = pd.read_csv(path, dtype={"event_id": "Int64"})
    d = d.dropna(subset=["event_id", "time"])
    d["time"] = pd.to_datetime(d["time"], utc=True, format="ISO8601")
    d = d.rename(columns={"event_id": "id"})
    gone = d["withdrawn_at"].notna()
    live = d[~gone]
    keys = {"depth_km": "depth_km", "n_stations": "n_stations", "location": "place", "felt": "felt",
            "felt_reports": "felt_reports", "intensity": "intensity", "ems": "ems"}  # fmt: skip
    attrs = [{"magnitude_type": "ML", **{new: r[old] for old, new in keys.items()}} for r in live.to_dict("records")]
    return Parsed(_rows(live, attrs), gone=d.loc[gone, "id"].astype(str).tolist(), rows_read=len(d))


def parse_emsc(path: Path) -> Parsed:
    """``raw/seismic/files/events_<year>.csv``: one year of the EMSC catalogue around Slovenia."""
    d = pd.read_csv(path, dtype={"EventID": str})
    d = d.rename(
        columns={"EventID": "id", "Time": "time", "Latitude": "lat", "Longitude": "lon", "Magnitude": "magnitude"}
    ).dropna(subset=["id", "time"])
    d["time"] = pd.to_datetime(d["time"], utc=True, format="ISO8601")
    keys = {"Depth/km": "depth_km", "MagType": "magnitude_type", "Author": "author", "EventLocationName": "place"}
    attrs = [{new: r.get(old) for old, new in keys.items()} for r in d.to_dict("records")]
    return Parsed(_rows(d, attrs), rows_read=len(d))


_PAIRS = """
WITH near AS (
  SELECT a.event_id AS a_id, b.event_id AS b_id, a.ext_id AS a_ext, b.ext_id AS b_ext,
         abs(extract(epoch FROM a.t_start - b.t_start)) AS dt,
         ST_Distance(a.geom::geography, b.geom::geography) AS m
    FROM event a JOIN source sa ON sa.source_id = a.source_id AND sa.name = %(arso)s
    JOIN event b ON b.type = 'earthquake'
         AND b.t_start BETWEEN a.t_start - make_interval(secs => %(s)s) AND a.t_start + make_interval(secs => %(s)s)
    JOIN source sb ON sb.source_id = b.source_id AND sb.name = %(emsc)s
   WHERE a.type = 'earthquake' AND a.geom IS NOT NULL AND b.geom IS NOT NULL
), best AS (
  SELECT *, row_number() OVER (PARTITION BY a_id ORDER BY dt, m, b_id) AS ra,
            row_number() OVER (PARTITION BY b_id ORDER BY dt, m, a_id) AS rb
    FROM near WHERE dt < %(s)s AND m < %(m)s
), pair AS (SELECT * FROM best WHERE ra = 1 AND rb = 1)
"""
_LINK_ARSO = (
    _PAIRS
    + """
UPDATE event e SET attrs = e.attrs || x.say
  FROM (SELECT a_id, jsonb_build_object('same_as', jsonb_build_object('source', %(emsc)s::text, 'ext_id', b_ext)) AS say
          FROM pair) x
 WHERE e.event_id = x.a_id AND NOT e.attrs @> x.say
"""
)
_LINK_EMSC = (
    _PAIRS
    + """
UPDATE event e SET attrs = e.attrs || x.say
  FROM (SELECT b_id, jsonb_build_object('primary', false,
                                        'same_as', jsonb_build_object('source', %(arso)s::text, 'ext_id', a_ext)) AS say
          FROM pair) x
 WHERE e.event_id = x.b_id AND NOT e.attrs @> x.say
"""
)


def link(conn: psycopg.Connection[Any]) -> int:
    """Name the earthquakes both providers list. Returns the events that learned of their twin."""
    params = {"arso": ARSO, "emsc": EMSC, "s": SAME_S, "m": SAME_M}
    return int(conn.execute(_LINK_ARSO, params).rowcount) + int(conn.execute(_LINK_EMSC, params).rowcount)


__all__ = ["ARSO", "EMSC", "link", "parse_arso", "parse_emsc"]
