"""The dashboard of air and noise of a portal (D-237)."""

from __future__ import annotations

import datetime as dt
from typing import Annotated, Any, Literal

import pandas as pd
from fastapi import APIRouter, Query, Request
from starlette.responses import Response

from soca_fm.completeness import ZONE
from soca_fm.store import read
from soca_fm.store.queries import air as queries

from .. import air_noise, models
from ..deps import Caller, Database, credits
from ..models.common import ERRORS, NOT_FOUND
from .orgs import Named, _found, _send

router = APIRouter(prefix="/org", tags=["org"], responses={**ERRORS, **NOT_FOUND})

DUST = ("pm10", "pm2_5")
NOISE = {"noise_den": "all_day", "noise_night": "night"}
HOUR, DAY = 3600, 86400


@router.get("/{slug}/boards/air-noise", response_model=models.AirNoise, summary="Air and noise in a municipality")
def air_and_noise(
    slug: Named,
    request: Request,
    db: Database,
    access: Caller,
    area: Annotated[Literal["own", "around"], Query(description="`around`: also in the neighbours.")] = "own",
) -> Response:
    """Dust at the places the caller may see: the newest hour, the last 24 hours, the last 14 days, by the hour of the
    day, and in calm air and in an inversion against the other hours, over the last 28 days. Beside them the nearest
    official station, with its years by weekday and heating season, and the noise of the last 28 days. Small sensors
    are no official measurement. ``gases``: nitrogen dioxide and ozone, only when a station in the municipality itself
    measures one of them; the hours of now go on from those of the archive of the same station. What there is too
    little of is null. Empty lists: nothing of it is measured there."""
    row = _found(db, access, slug)
    own = row["municipality_id"]
    towns = [own, *(row["neighbour_ids"] if area == "around" else [])]
    conn = db.conn
    now = pd.Timestamp.now(tz=ZONE)
    start = now.normalize() - pd.Timedelta(days=air_noise.DAYS)

    local = queries.series(conn, access, towns)
    station = queries.official(conn, access, own)
    warmth = queries.thermometers(conn, access, own)
    here = queries.inside(conn, access, sorted({r["entity_id"] for r in local}), own)

    def values(rows: list[dict[str, Any]], since: Any, resolution: str | None = None, until: Any = now) -> pd.DataFrame:
        return read.read_series([r["series_id"] for r in rows], since, until, access=access, resolution=resolution, conn=conn)  # fmt: skip

    # of now and by the hour: what comes at least hourly; finer values as means of the hour
    quick = [r for r in {r["series_id"]: r for r in (*local, *station, *warmth)}.values() if r["period_s"] <= HOUR]
    quick = [r for r in quick if r["quantity"] != "noise_level"]
    ends = {r["series_id"] for r in quick if r["time_label"] == "period_end" and r["period_s"] == HOUR}
    whole = [r for r in quick if r["period_s"] == HOUR]
    hours = air_noise.hourly(values(whole, start), ends)
    hours |= air_noise.hourly(values([r for r in quick if r["period_s"] != HOUR], start, "1h"), set())
    turned = air_noise.inversion([(r["elevation_m"], hours[r["series_id"]]) for r in warmth if r["series_id"] in hours])

    def newest(rows: list[dict[str, Any]], quantity: str) -> dict[str, Any] | None:
        """Of several series of a quantity at a place the one with the newest value."""
        found = [r for r in rows if r["quantity"] == quantity and r["series_id"] in hours]
        return max(found, key=lambda r: (hours[r["series_id"]].index[-1], -r["series_id"]), default=None)

    def dust(rows: list[dict[str, Any]], quantity: str, history: pd.DataFrame) -> dict[str, Any] | None:
        r = newest(rows, quantity)
        if r is None:
            return None
        h = hours[r["series_id"]]
        days = air_noise.daily(h)
        wind = newest(rows, "wind_speed")
        shown = [(now.normalize() - pd.Timedelta(days=n)).date() for n in range(air_noise.SHOWN, 0, -1)]
        return {
            "series_id": r["series_id"],
            "ts": h.index[-1],
            "value": air_noise.rounded(h.iloc[-1]),
            "last_24h": air_noise.last_day(h, now),
            "days": [{"day": d, "value": air_noise.rounded(days.get(d))} for d in shown],
            "by_hour": air_noise.by_hour(h, now),
            "calm": air_noise.compared(h, hours[wind["series_id"]] < air_noise.CALM) if wind else None,
            "inversion": air_noise.compared(h, turned),
            **air_noise.patterns(_days(rows, quantity, history)),
        }

    def place(rows: list[dict[str, Any]], history: pd.DataFrame, own: bool) -> dict[str, Any]:
        first = rows[0]
        wind = newest(rows, "wind_speed")
        w = hours[wind["series_id"]] if wind else None
        return {
            **{k: first[k] for k in ("entity_id", "name", "lon", "lat")},
            "own": own,
            "official": any(r["official"] for r in rows if r["quantity"] in DUST),
            "pm10": dust(rows, "pm10", history),
            "pm2_5": dust(rows, "pm2_5", history),
            "wind": None if w is None else {"ts": w.index[-1], "value": air_noise.rounded(w.iloc[-1])},
        }

    of: dict[int, list[dict[str, Any]]] = {}
    for r in local:
        of.setdefault(r["entity_id"], []).append(r)
    dusty = {e: rows for e, rows in of.items() if any(newest(rows, q) for q in DUST)}
    long_ago = now.normalize() - pd.DateOffset(years=air_noise.YEARS)
    every = [r for r in (*(r for rows in dusty.values() for r in rows), *station) if r["quantity"] in DUST]
    every = list({r["series_id"]: r for r in every}.values())
    history = values(every, long_ago, "1d")
    places = [place(rows, history, e in here) for e, rows in dusty.items()]
    beside = None
    if station and any(newest(station, q) for q in DUST):
        beside = place([*station, *(r for r in of.get(station[0]["entity_id"], []) if r["quantity"] == "wind_speed")], history, station[0]["entity_id"] in here)  # fmt: skip

    gases, smelled = _gases(local, hours, values, here, now)

    loud = [r for r in local if r["period_s"] == DAY and r["variable"] in NOISE]
    levels: dict[int, dict[str, Any]] = {}
    sound = values(loud, start)
    for r in loud:
        one = levels.setdefault(
            r["entity_id"],
            {**{k: r[k] for k in ("entity_id", "name", "lon", "lat")}, "own": r["entity_id"] in here, "all_day": [], "night": []},
        )  # fmt: skip
        got = sound[sound["series_id"] == r["series_id"]].dropna(subset=["value"])
        one[NOISE[r["variable"]]] = [
            {"day": pd.Timestamp(t).date(), "value": air_noise.rounded(v)}
            for t, v in zip(got["ts"], got["value"], strict=True)
        ]
    used = {r["source_id"] for rows in dusty.values() for r in rows if r["quantity"] in (*DUST, "wind_speed")}
    used |= {r["source_id"] for r in (*(station if beside else []), *loud, *(warmth if len(turned) else []))}
    used |= smelled
    return _send(
        {
            "at": dt.datetime.now(dt.UTC),
            "area": area,
            "limits": air_noise.LIMITS,
            "places": sorted(places, key=lambda p: (not p["own"], p["name"])),
            "official": beside,
            "inversion_now": bool(turned.iloc[-1])
            if len(turned) and now - turned.index[-1] < pd.Timedelta(hours=4)
            else None,
            "heights": air_noise.telling([r["elevation_m"] for r in warmth]) if len(turned) else [],
            "gases": gases,
            "noise": sorted(levels.values(), key=lambda p: (not p["own"], p["name"])),
            "attribution": credits(request, db, used),
        }
    )


def _gases(
    local: list[dict[str, Any]], hours: dict[int, pd.Series], values: Any, here: set[int], now: pd.Timestamp
) -> tuple[dict[str, Any] | None, set[int]]:
    """Nitrogen dioxide and ozone at each station, and the sources behind them. Series are taken as one only when they
    are of the same station and quantity, hourly means, and official or closed alike."""
    of: dict[tuple[Any, ...], list[dict[str, Any]]] = {}
    for r in local:
        if r["quantity"] in air_noise.GASES and r["period_s"] == HOUR and r["series_id"] in hours:
            of.setdefault((r["quantity"], r["entity_id"], r["official"], r["closed"]), []).append(r)
    if not any(entity in here for _, entity, _, _ in of):
        return None, set()
    year = now.year - 1
    no2 = [r for (quantity, *_), rows in of.items() if quantity == "no2" for r in rows]
    start, end = (pd.Timestamp(year=y, month=1, day=1, tz=ZONE) for y in (year, year + 1))
    history = values(no2, start, "1d", end)
    found: dict[str, list[dict[str, Any]]] = {q: [] for q in air_noise.GASES}
    for (quantity, entity, official, closed), rows in of.items():
        newest = max(rows, key=lambda r: (hours[r["series_id"]].index[-1], -r["series_id"]))
        found[quantity].append(
            {
                **{k: newest[k] for k in ("entity_id", "name", "lon", "lat", "series_id")},
                "own": entity in here,
                "official": official,
                "closed": closed,
                **air_noise.gas(air_noise.joined([hours[r["series_id"]] for r in rows]), now),
                "year_mean": air_noise.year_mean(_days(rows, quantity, history), year) if quantity == "no2" else None,
            }
        )
    return {
        "limits": air_noise.GASES,
        "year": year,
        "ozone_season": now.month in air_noise.OZONE_MONTHS,
        **{q: sorted(rows, key=lambda p: (not p["own"], p["name"])) for q, rows in found.items()},
    }, {r["source_id"] for rows in of.values() for r in rows}


def _days(rows: list[dict[str, Any]], quantity: str, history: pd.DataFrame) -> pd.Series:
    """The means of days over years: the publisher's own where there is one, else those of at least 18 hours."""
    of = [r for r in rows if r["quantity"] == quantity]
    found = pd.Series(dtype=float)
    for own in (True, False):
        ids = [r["series_id"] for r in of if (r["period_s"] == DAY) is own]
        got = history[history["series_id"].isin(ids)].dropna(subset=["value"])
        if not own:
            got = got[got["n"] >= air_noise.HOURS]
        got = pd.Series(
            got["value"].to_numpy(dtype=float), index=pd.to_datetime(got["ts"], utc=True).dt.date.to_numpy()
        )
        found = found.combine_first(got[~got.index.duplicated()]) if len(found) else got[~got.index.duplicated()]
    return found.sort_index()
