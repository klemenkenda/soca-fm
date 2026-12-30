"""The dashboard of traffic and bicycles of a portal (D-237)."""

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
