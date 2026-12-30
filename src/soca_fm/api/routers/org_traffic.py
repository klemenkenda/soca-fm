"""The dashboards of a portal about traffic: of roads and bicycles, and of a city (D-237)."""

from __future__ import annotations

from typing import Annotated, Any, Literal

import pandas as pd
from fastapi import APIRouter, Query, Request
from starlette.responses import Response

from soca_fm.completeness import ZONE
from soca_fm.store import read
from soca_fm.store.queries import roads as queries
from soca_fm.store.queries.air import inside

from .. import models, roads
from ..deps import Caller, Database, credits
from ..models.common import ERRORS, NOT_FOUND
from .orgs import Named, _found, _send

router = APIRouter(prefix="/org", tags=["org"], responses={**ERRORS, **NOT_FOUND})

BIKE_HOURS = 48  # a station whose counts stand still sends nothing new for a day
ROAD_HOURS = 3
PARK_HOURS = 3


@router.get(
    "/{slug}/boards/traffic", response_model=models.RoadsBikes, summary="Traffic and bicycles in a municipality"
)
def traffic_and_bicycles(
    slug: Named,
    request: Request,
    db: Database,
    access: Caller,
    area: Annotated[Literal["own", "around"], Query(description="`around`: also in the neighbours.")] = "own",
) -> Response:
    """The road counters the caller may see, by direction: the speed now against the usual one, the newest whole hour
    against the same hour of such days, today so far, and the usual course of a workday and of a day off over the last
    28 days, each with the number of days behind it. The bicycle stations with their free bikes, and the road weather.
    Roadworks are events (`/events?type=roadworks`). Empty lists: nothing of it is there."""
    row = _found(db, access, slug)
    own = row["municipality_id"]
    towns = [own, *(row["neighbour_ids"] if area == "around" else [])]
    conn = db.conn
    now = pd.Timestamp.now(tz=ZONE)

    lanes = queries.lanes(conn, access, towns)
    bikes = queries.newest(conn, access, towns, queries.BIKES, "bike_station", BIKE_HOURS)
    weather = queries.newest(conn, access, towns, queries.WEATHER, "road", ROAD_HOURS)
    here = inside(conn, access, sorted({r["entity_id"] for r in (*lanes, *bikes, *weather)}), own)
    since = now.normalize() - pd.Timedelta(days=roads.DAYS)
    values = read.read_series([r["series_id"] for r in lanes], since, now, access=access, resolution="1h", conn=conn)

    counters: dict[int, dict[str, Any]] = {}
    directions: dict[tuple[int, str], list[dict[str, Any]]] = {}
    for r in lanes:
        counters.setdefault(r["entity_id"], {**_place(r, here), "road": r["road"], "directions": []})
        directions.setdefault((r["entity_id"], r["direction"]), []).append(r)
    for (entity, name), rows in directions.items():
        ids = [r["series_id"] for r in rows if r["variable"] == "veh_per_h"]
        if not ids:
            continue
        hours = roads.vehicles(values, ids)
        usual = roads.course(hours, now)
        counters[entity]["directions"].append(
            {
                "name": name,
                "series_id": ids[0],
                "now": roads.pace(rows, values, now),
                "hour": roads.last_hour(hours, usual, now),
                "today": roads.today(hours, now),
                "usual": usual,
            }
        )
    used = {r["source_id"] for r in (*lanes, *bikes, *weather)}
    return _send(
        {
            "at": now.to_pydatetime(),
            "area": area,
            "day": roads.kind(now.date()),
            "counters": _sorted({k: c for k, c in counters.items() if c["directions"]}),
            "bikes": _sorted(_values(bikes, here)),
            "weather": _sorted(_values(weather, here)),
            "attribution": credits(request, db, used),
        }
    )


@router.get(
    "/{slug}/boards/city-traffic", response_model=models.CityTraffic, summary="Car parks and bicycle stations of a city"
)
def city_traffic(
    slug: Named,
    request: Request,
    db: Database,
    access: Caller,
    area: Annotated[Literal["own", "around"], Query(description="`around`: also in the neighbours.")] = "own",
) -> Response:
    """The car parks the caller may see with their free spaces, beside the usual ones in this hour once three weeks of
    counts are there, and the bicycle stations with their free bikes and docks. A car park without a position is in no
    municipality and so not among them. The road counters are in `boards/traffic`. Empty lists: nothing of it is there."""
    row = _found(db, access, slug)
    own = row["municipality_id"]
    towns = [own, *(row["neighbour_ids"] if area == "around" else [])]
    conn = db.conn
    now = pd.Timestamp.now(tz=ZONE)
    found = queries.newest(conn, access, towns, queries.PARKS, "car_park", PARK_HOURS)
    parks = {r["entity_id"]: r for r in reversed(found)}  # the newest of a place comes first
    bikes = queries.newest(conn, access, towns, queries.BIKES, "bike_station", BIKE_HOURS)
    here = inside(conn, access, sorted({r["entity_id"] for r in (*found, *bikes)}), own)
    long = [r["series_id"] for r in parks.values() if now - r["first_ts"] >= pd.Timedelta(days=roads.PARK_DAYS)]
    since = now.normalize() - pd.Timedelta(days=roads.DAYS)
    values = read.read_series(long, since, now, access=access, resolution="1h", conn=conn) if long else None
    out: dict[int, dict[str, Any]] = {}
    for r in parks.values():
        hours = roads.vehicles(values, [r["series_id"]]) if values is not None else pd.Series(dtype=float)
        usual, days = roads.usual_free(hours, pd.Timestamp(r["first_ts"]), now)
        free, capacity = r["value"], r["capacity"]
        out[r["entity_id"]] = {
            **_place(r, here),
            "series_id": r["series_id"],
            "ts": r["ts"],
            "free": None if free is None else round(free),
            "capacity": round(capacity) if capacity and (free is None or free <= capacity) else None,
            "since": r["first_ts"],
            "usual": usual,
            "days": days,
        }
    return _send(
        {
            "at": now.to_pydatetime(),
            "area": area,
            "day": roads.kind(now.date()),
            "parks": _sorted(out),
            "bikes": _sorted(_values(bikes, here)),
            "attribution": credits(request, db, {r["source_id"] for r in (*parks.values(), *bikes)}),
        }
    )


def _place(r: dict[str, Any], here: set[int]) -> dict[str, Any]:
    return {**{k: r[k] for k in ("entity_id", "name", "lon", "lat")}, "own": r["entity_id"] in here}


def _values(rows: list[dict[str, Any]], here: set[int]) -> dict[int, dict[str, Any]]:
    """The newest of each quantity at each place; the rows of a quantity come with the newest first."""
    out: dict[int, dict[str, Any]] = {}
    for r in rows:
        one = out.setdefault(r["entity_id"], {**_place(r, here), "docks": r["docks"], "values": {}})
        one["values"].setdefault(r["quantity"], {k: r[k] for k in ("series_id", "ts", "value", "unit")})
    return out


def _sorted(places: dict[int, dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(places.values(), key=lambda p: (not p["own"], p["name"]))
