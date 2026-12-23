"""Natural radiation and the weather: the examples and rules of the dashboard "radioactivity" (D-155, study D-154).

``examples.yaml`` names stations and hours, and holds our own rules. The values come from the store, only for who may
see them: the source (radioaktivnost, URSJV) states no licence, so every function here takes the caller's ``Access``.
Each gives (body, source ids); who does not see the network gets ``allowed: False`` and nothing else, the rules neither.
"""

from __future__ import annotations

import datetime as dt
import functools
from pathlib import Path
from typing import Any

import pandas as pd
import yaml

from soca_fm.store import read
from soca_fm.store.queries import registry

SOURCE, DOSE = "radioaktivnost", "DoseRate"
FINE = dt.timedelta(minutes=10)  # the densest that all stations of the examples report
HALF = dt.timedelta(minutes=30)
DAY = dt.timedelta(days=1)
# The usual level of a station: the middle of these weeks, and where 8 of 10 readings lie. Late summer of 2026: the
# present instruments, no snow. Levels are compared only within one instrument (D-154).
USUAL = (dt.datetime(2026, 8, 1, tzinfo=dt.UTC), dt.datetime(2026, 9, 16, tzinfo=dt.UTC))
FEWEST = 1000  # readings, for a usual level
# where one can play: the best known place, the one with the rule for snow, the one with the clearest nights
PLAY = ("Ljubljana (Bežigrad)", "Rateče", "Iskrba")

Answer = tuple[dict[str, Any], set[int]]


@functools.cache
def examples() -> dict[str, Any]:
    return yaml.safe_load(Path(__file__).with_name("examples.yaml").read_text(encoding="utf-8"))


def _time(text: str | dt.datetime) -> dt.datetime:
    return text if isinstance(text, dt.datetime) else dt.datetime.fromisoformat(text)


def _values(
    frame: pd.DataFrame, series: int, start: dt.datetime, end: dt.datetime, step: dt.timedelta, how: str
) -> list[float | None]:
    """One value per step from ``start`` up to ``end``; None where there is no reading."""
    one = frame[(frame["series_id"] == series) & frame["value"].notna()]
    got = (
        one.groupby(one["ts"].dt.floor(step))["value"]
        .agg(how)
        .reindex(pd.date_range(start, end, freq=step, inclusive="left"))
    )
    return [None if pd.isna(v) else round(float(v), 1) for v in got]


def _read(conn: Any, access: Any, series: list[int], start: dt.datetime, end: dt.datetime) -> pd.DataFrame:
    return read.read_series(series, start, end - dt.timedelta(microseconds=1), access=access, conn=conn)


def _of_arso(conn: Any, access: Any, series: int, start: dt.datetime, end: dt.datetime) -> list[float | None]:
    """Half hours of an ARSO station. It labels each by its end; here, as everywhere on the page, a time is the start."""
    frame = _read(conn, access, [series], start + HALF, end + HALF)
    return _values(frame, series, start + HALF, end + HALF, HALF, "mean")


def _usual(row: dict[str, Any]) -> dict[str, float]:
    return {k: round(float(row[k]), 1) for k in ("low", "middle", "high")}


def _stations(conn: Any, access: Any, entities: list[int] | None = None) -> dict[int, dict[str, Any]]:
    """The stations that the caller sees, by entity, west first."""
    rows = registry.network_stations(conn, access, SOURCE, DOSE, *USUAL, FEWEST, entities)
    return {int(r["entity_id"]): r for r in rows}


def _closed(**empty: Any) -> Answer:
    return {"allowed": False, **empty}, set()


def rain(conn: Any, access: Any) -> Answer:
    """The dose rate and the rain of each example."""
    cases = examples()["rain"]
    known = _stations(conn, access, [c["entity"] for c in cases])
    if not known:
        return _closed(cases=[])
    wet = registry.series_of_keys(conn, access, [c["rain"] for c in cases])
    out, sources = [], set()
    for c in cases:
        station, gauge = known.get(c["entity"]), wet.get(c["rain"])
        if station is None or gauge is None:
            continue
        start, end = _time(c["from"]), _time(c["to"])
        frame = _read(conn, access, [station["series_id"]], start, end)
        sources |= {station["source_id"], gauge["source_id"]}
        out.append({"entity_id": c["entity"], "name": station["name"], "start": start, "usual": _usual(station),
                    "factor": _factors().get(c["name"], 12.0),
                    "dose": _values(frame, station["series_id"], start, end, FINE, "mean"),
                    "rain": _of_arso(conn, access, gauge["series_id"], start, end)})  # fmt: skip
    return {"allowed": True, "cases": out}, sources


def snow(conn: Any, access: Any) -> Answer:
    """Winters from October to May: for every day the median dose rate and the depth of the snow at the same place."""
    places = examples()["snow"]
    known = _stations(conn, access, [p["entity"] for p in places])
    if not known:
        return _closed(winters=[])
    depths = registry.series_of_keys(conn, access, [p["snow"] for p in places])
    out, sources = [], set()
    for p in places:
        station, depth = known.get(p["entity"]), depths.get(p["snow"])
        if station is None or depth is None:
            continue
        sources |= {station["source_id"], depth["source_id"]}
        for winter in p["winters"]:
            year = int(str(winter)[:4])
            first, last = dt.datetime(year, 10, 1, tzinfo=dt.UTC), dt.datetime(year + 1, 6, 1, tzinfo=dt.UTC)
            frame = _read(conn, access, [station["series_id"], depth["series_id"]], first, last)
            out.append({"entity_id": p["entity"], "name": station["name"], "shows": p["shows"], "year": year,
                        "first": first.date(), "dose": _values(frame, station["series_id"], first, last, DAY, "median"),
                        "depth": _values(frame, depth["series_id"], first, last, DAY, "mean")})  # fmt: skip
    return {"allowed": True, "winters": out}, sources


def nights(conn: Any, access: Any) -> Answer:
    """Some dry nights with hardly any wind, at stations in a hollow and on a peak."""
    places = examples()["night"]
    known = _stations(conn, access, [p["entity"] for p in places])
    if not known:
        return _closed(places=[])
    winds = registry.series_of_keys(conn, access, [p["wind"] for p in places])
    out, sources = [], set()
    for p in places:
        station, wind = known.get(p["entity"]), winds.get(p["wind"])
        if station is None or wind is None:
            continue
        start, end = _time(p["from"]), _time(p["to"])
        frame = _read(conn, access, [station["series_id"]], start, end)
        sources |= {station["source_id"], wind["source_id"]}
        out.append({"entity_id": p["entity"], "name": station["name"], "start": start,
                    "dose": _values(frame, station["series_id"], start, end, HALF, "mean"),
                    "wind": _of_arso(conn, access, wind["series_id"], start, end)})  # fmt: skip
    return {"allowed": True, "places": out}, sources


def stations(conn: Any, access: Any) -> Answer:
    """Every station: its place, its height where we can vouch for it, its usual level, and its course while a front passed."""
    known = _stations(conn, access)
    if not known:
        return _closed(start=None, stations=[])
    (front,) = examples()["front"]
    # from before the rain until it has gone in the east
    start, end = _time(front["from"]) - HALF * 2, _time(front["to"]) + HALF * 6
    heights = {h["entity"]: h["elevation_m"] for h in examples()["height"]}
    frame = _read(conn, access, [int(s["series_id"]) for s in known.values()], start, end)
    out = [
        {"entity_id": e, **{k: s[k] for k in ("name", "lon", "lat")}, "elevation_m": heights.get(e), "usual": _usual(s),
         "values": _values(frame, s["series_id"], start, end, HALF, "mean")}
        for e, s in known.items()
    ]  # fmt: skip
    return {"allowed": True, "start": start, "stations": out}, {int(s["source_id"]) for s in known.values()}


def _factors() -> dict[str, float]:
    return {str(k): float(v) for k, v in examples()["rules"]["rain"]["station_factor"].items()}


def rules(conn: Any, access: Any) -> Answer:
    """What the what-if calculates with: our rules (D-154), and the usual level of the places one can choose."""
    names = {h["name"]: h["entity"] for h in examples()["height"]}
    known = _stations(conn, access, [names[n] for n in PLAY])
    if not known:
        return _closed(places=[], courses=[], rain_mm=None, snow_cm=None)
    r = examples()["rules"]
    still = {s["entity"]: s for s in r["night"]["stations"]}
    places = []
    for name in PLAY:
        station = known.get(names[name])
        if station is None:
            continue
        night = still.get(names[name])
        places.append({"entity_id": names[name], "name": station["name"], "usual": _usual(station),
                       "afternoon": round(float(station["afternoon"] or station["middle"]), 1), "factor": _factors()[name],
                       "still": night["still"] if night else None, "still_range": night["before_dawn_8_of_10"] if night else None})  # fmt: skip
    # "1.5 to 2.5" holds up to 2.5 hours
    courses = [
        {"up_to_h": float(c["hours_of_rain"].split()[-1]), **{k: c[k] for k in ("mean", "low", "high")}}
        for c in r["rain"]["courses"]
    ]
    body = {
        "allowed": True,
        "places": places,
        "courses": courses,
        "rain_mm": r["rain"]["valid_mm"],
        "snow_cm": r["snow"]["valid_cm"],
    }
    return body, {int(s["source_id"]) for s in known.values()}
