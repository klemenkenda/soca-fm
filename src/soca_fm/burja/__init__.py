"""The burja at Podnanos: every storm since the station began, and the course of one (dashboard "burja", D-150).

A storm is our own count, not ARSO's: gusts of at least ``GUST`` from ``FROM`` to ``TO`` degrees, in at least
``FEWEST`` readings of ten minutes; it is over after ``PAUSE`` without one. The number of storms depends on this rule, so
the answer carries it. Everything is read from the store at each request, and all of it is public (ARSO, CC BY 4.0).
"""

from __future__ import annotations

import datetime as dt
from typing import Any

import pandas as pd

from soca_fm.store import read
from soca_fm.store.queries import registry
from soca_fm.store.queries import wind as query

STATION = "arso:meteo:halfhourly:2663:"  # Podnanos; the name of the feed, its values come every ten minutes
KEYS = {"mean": "veter_hitrost", "gust": "veter_max_hitrost", "direction": "veter_vek_smer", "temperature": "t2m"}
STEP = dt.timedelta(minutes=10)

GUST = 20.0  # m/s, that is 72 km/h
FROM, TO = 20.0, 110.0  # degrees the wind comes from
FEWEST = 6  # readings
PAUSE = dt.timedelta(hours=6)
AROUND = dt.timedelta(hours=6)  # shown before and after a storm

Answer = tuple[dict[str, Any], set[int]]


def group(rows: list[tuple[dt.datetime, float]]) -> list[dict[str, Any]]:
    """The storms in the readings that meet the rule, given in the order of time."""
    storms: list[list[tuple[dt.datetime, float]]] = []
    for row in rows:
        if storms and row[0] - storms[-1][-1][0] <= PAUSE:
            storms[-1].append(row)
        else:
            storms.append([row])
    out = []
    for storm in storms:
        if len(storm) < FEWEST:
            continue
        top_at, top = max(storm, key=lambda r: r[1])  # the first of equal ones
        first, last = storm[0][0], storm[-1][0]
        out.append(
            {"start": first, "end": last, "hours": round((last - first + STEP) / dt.timedelta(hours=1), 1),
             "readings": len(storm), "gust": round(top, 1), "gust_at": top_at}
        )  # fmt: skip
    return out


def _series(conn: Any, access: Any) -> dict[str, dict[str, Any]]:
    """The series of the station by what they measure; empty when one of the winds is not there."""
    found = registry.series_of_keys(conn, access, [STATION + v for v in KEYS.values()])
    got = {name: found[STATION + v] for name, v in KEYS.items() if STATION + v in found}
    return got if {"mean", "gust", "direction"} <= got.keys() else {}


def _storms(conn: Any, access: Any, series: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    gust, direction = series["gust"]["series_id"], series["direction"]["series_id"]
    return group(query.strong(conn, access, gust, direction, GUST, FROM, TO))


def storms(conn: Any, access: Any) -> Answer:
    rule = {"gust": GUST, "from_deg": FROM, "to_deg": TO, "readings": FEWEST, "pause_h": PAUSE / dt.timedelta(hours=1)}
    series = _series(conn, access)
    usual = query.usual(conn, access, series["gust"]["series_id"]) if series else None
    if usual is None:
        return {"rule": rule, "entity_id": None, "first": None, "last": None, "usual": None, "storms": []}, set()
    return {
        "rule": rule,
        "entity_id": series["gust"]["entity_id"],
        "first": usual["first"],
        "last": usual["last"],
        "usual": {k: round(float(usual[k]), 1) for k in ("low", "middle", "high")},
        "storms": _storms(conn, access, series),
    }, {int(s["source_id"]) for s in series.values()}


def course(conn: Any, access: Any, start: dt.datetime) -> Answer | None:
    """Every ten minutes of the storm that begins at ``start``, with some hours around it; None if none begins then."""
    series = _series(conn, access)
    storm = next((s for s in _storms(conn, access, series) if s["start"] == start), None) if series else None
    if storm is None:
        return None
    first, last = storm["start"] - AROUND, storm["end"] + AROUND
    ids = {name: int(s["series_id"]) for name, s in series.items()}
    frame = read.read_series(list(ids.values()), first, last, access=access, conn=conn)
    times = pd.date_range(first, last, freq=STEP)
    body: dict[str, Any] = {"storm": storm, "first": first, "step_s": int(STEP.total_seconds())}
    for name in KEYS:
        one = frame[frame["series_id"] == ids.get(name, -1)].drop_duplicates("ts").set_index("ts")["value"]
        body[name] = [None if pd.isna(v) else round(float(v), 1) for v in one.reindex(times)]
    return body, {int(s["source_id"]) for s in series.values()}
