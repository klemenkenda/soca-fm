"""What the overview map draws beneath the data."""

from __future__ import annotations

import contextlib
import datetime as dt
import json
from typing import Annotated, Any

import numpy as np
from fastapi import APIRouter, Path, Query, Request
from starlette.responses import Response

from soca_fm import fields
from soca_fm.ingest import drinking_water
from soca_fm.store.queries import events, registry, traffic, water
from soca_fm.store.queries import fields as stations

from .. import cache, models
from ..access import Access
from ..deps import Caller, Database, Towns, Viewer, credits, get_db
from ..errors import Problem, not_found
from ..models.common import ERRORS, NOT_FOUND

router = APIRouter(tags=["map"], responses=ERRORS)

TTL_BASE = 6 * 3600  # the outlines change when the registry does, rarely


def _shapes(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{**r, "geometry": json.loads(r["geometry"])} for r in rows if r["geometry"]]


def _base() -> dict[str, Any]:
    """What everybody may see of it: one answer for all, so that it can be made ahead (it takes 6 s)."""
    with contextlib.contextmanager(get_db)() as db:
        base = registry.map_base(db.conn, Access.anonymous())
    return {
        "country": json.loads(base["country"]) if base["country"] else None,
        "municipalities": _shapes(base["municipalities"]),
        "rivers": _shapes(base["rivers"]),
        "bands": [{"km": b["km"], "geometry": json.loads(b["geometry"])} for b in base["bands"] if b["geometry"]],
    }


def kept_base() -> cache.Kept:
    return cache.Kept("map/base", TTL_BASE, _base)


@router.get("/map/base", response_model=models.MapBase, summary="The country, its municipalities and larger rivers")
def map_base(request: Request, access: Caller) -> Response:
    """Outlines for a map of Slovenia drawn without tiles: the country, the 212 municipalities and
    the watercourses longer than 40 km with those they flow on through to the next of them,
    simplified to a few thousand points (about 300 m)."""
    found, state = request.app.state.map_base.get()
    return cache.send(request, Access.anonymous(), found, state)


@router.get("/map/roads", response_model=models.MapRoads, summary="Motorways and main roads, for a map of the country")
def map_roads(request: Request, db: Database, access: Caller) -> Response:
    """The public motorways, expressways and main roads as lines, simplified to about 200 m. For a
    closer look there are the vector tiles (`/tiles/roads`)."""

    def build() -> tuple[Any, list[int]]:
        return {"roads": _shapes(registry.map_roads(db.conn))}, []

    return cache.respond(request, access, ttl=TTL_BASE, build=build)


@router.get("/map/grid", response_model=models.MapGrid, summary="The transmission grid, for a map of its own")
def map_grid(request: Request, db: Database, access: Caller) -> Response:
    """The lines of 110, 220 and 400 kV simplified to about 50 m, the substations and the large power
    plants with their power. From open data; it is no operator's model and says nothing about switching."""

    def build() -> tuple[Any, set[int]]:
        grid = registry.map_grid(db.conn, access)
        names = {n for rows in grid.values() for r in rows for n in r["source"]}
        ids = set(registry.source_ids(db.conn, access, sorted(names)).values())
        return {
            "lines": _shapes(grid["lines"]),
            "substations": grid["substations"],
            "plants": grid["plants"],
            "attribution": credits(request, db, ids),
        }, ids

    return cache.respond(request, access, ttl=cache.TTL_LIST, build=build)


@router.get("/map/sites", response_model=models.MapSites, summary="Every place with series, for the map")
def map_sites(request: Request, db: Database, access: Caller, municipalities: Towns = None) -> Response:
    """The places the caller may see series of, with their position and their series counted by
    kind and source: what the map's tree of layers and its markers need in one answer. With `municipality` only series
    with a value of the last two years are counted, and a place without one is left out."""

    def build() -> tuple[Any, list[int]]:
        return registry.map_sites(db.conn, access, municipalities=municipalities), []

    return cache.respond(request, access, ttl=cache.TTL_LIST, build=build)


WATER_SINCE, WATER_SAMPLED = 2024, 2025
# the limit in force since then, by quantity; None: it has none
WATER_LIMITS = {
    "turbidity" if p == "turbidity" else f"water_{p}": limits[-1][1] if limits else None
    for p, (_, _, _, limits) in drinking_water.MAIN.items()
}


@router.get(
    "/map/water-areas",
    response_model=models.MapWaterAreas,
    summary="Supply areas of drinking water, with an approximate place",
)
def map_water_areas(request: Request, db: Database, access: Viewer) -> Response:
    """For those who may see the samples of drinking water; everybody else gets 401 or 403. The samples are of the
    past and do not say whether the water is safe today. The places are approximate (D-197)."""
    source = water.source_id(db.conn)
    if source is None or not access.may_see("restricted", source):
        raise Problem(403, "This needs a grant for the samples of drinking water.")

    def build() -> tuple[Any, set[int]]:
        ids = {source, *registry.source_ids(db.conn, access, ["gurs_rpe"]).values()}  # whose settlements the points are
        items = water.areas(
            db.conn,
            access,
            limits=WATER_LIMITS,
            sampled_since=dt.date(WATER_SAMPLED, 1, 1),
            since=dt.date(WATER_SINCE, 1, 1),
        )
        return {
            "since": WATER_SINCE,
            "sampled_since": WATER_SAMPLED,
            "items": items,
            "attribution": credits(request, db, ids),
        }, ids

    return cache.respond(request, access, ttl=cache.TTL_LIST, build=build)


SLOCLIM = {
    "source": "published",
    "title": "SLOCLIM v2",
    "attribution": "SLOCLIM v2, daily gridded precipitation and temperature for Slovenia",
    "licence": "CC BY 4.0",
    "licence_url": "https://doi.org/10.5281/zenodo.20661640",
}
# whose stations a field is made of: networks of the authorities, not sensors of citizens
STATIONS = {"air_temperature": ["arso_live", "nap"], "pm10": ["arso_live"]}
RANGE = {"air_temperature": (-40.0, 45.0), "pm10": (0.0, 1000.0)}
PM10_LIMIT = 50.0  # the daily limit value: the scale reaches it always, so that clean air looks clean


@router.get("/map/fields", response_model=models.MapFieldList, summary="The quantities the map can draw everywhere")
def map_fields() -> dict[str, Any]:
    """Empty where the climate averages, which every field needs, were not built."""
    offered = fields.FIELDS.values() if fields.climate() is not None else ()
    return {"items": [{"id": f.id, "unit": f.unit, "periods": list(f.periods)} for f in offered]}


@router.get(
    "/map/fields/{id}",
    response_model=models.MapField,
    summary="A quantity on a grid of the country",
    responses=NOT_FOUND,
)
def map_field(
    id: Annotated[str, Path(description="From `/map/fields`.", examples=["air_temperature"])],
    request: Request,
    db: Database,
    access: Caller,
    period: Annotated[str | None, Query(description="One of the field's periods; default: its first.")] = None,
) -> Response:
    """Air temperature now and PM10 of the last day or week are estimated between the stations the
    caller may see; the climate averages are the same for all. A place without a value is empty."""
    field, c = fields.FIELDS.get(id), fields.climate()
    if field is None or c is None:
        raise not_found("field")
    when = period or field.periods[0]
    if when not in field.periods:
        raise Problem(422, f"period is one of {', '.join(field.periods)}.")

    def build() -> tuple[Any, set[int]]:
        head = {"id": id, "period": when, "unit": field.unit}
        if id.endswith("_climate"):
            return {**head, **fields.climate_field(id, when, c), "attribution": [SLOCLIM]}, set()
        now = dt.datetime.now(dt.UTC)
        if id == "air_temperature":
            rows = stations.newest(db.conn, access, id, STATIONS[id], now - dt.timedelta(hours=2))
        else:
            days = 1 if when == "day" else 7  # at least half of the hours
            rows = stations.means(db.conn, access, id, STATIONS[id], now - dt.timedelta(days=days), 12 * days)
        low, high = RANGE[id]
        rows = [r for r in rows if low <= r["value"] <= high]
        lat, lon, v = (np.array([r[k] for r in rows], float) for k in ("lat", "lon", "value"))
        used, own = np.ones(len(rows), bool), []
        if id == "air_temperature":
            found = fields.temperature(lat, lon, v, now.month, c)
            if found is None:
                raise Problem(404, "Too few stations have reported in the last two hours.")
            grid, used = found
            scale = (float(np.floor(np.nanmin(grid))), float(np.ceil(np.nanmax(grid))))
            own = [SLOCLIM]
        else:
            if not rows:
                raise Problem(404, "No station has enough recent values.")
            grid = fields.interpolate(lat, lon, v, c["lat"], c["lon"], reach_km=fields.REACH_KM)
            scale = (0.0, max(PM10_LIMIT, float(v.max())))
        kept = [r for r, u in zip(rows, used, strict=True) if u]
        sources = {r["source_id"] for r in kept}
        return {
            **head,
            **fields.packed(grid, c["lat"], c["lon"], *scale),
            "stations": len(kept),
            "lowest": float(v[used].min()),
            "highest": float(v[used].max()),
            "time": max(r["ts"] for r in kept),
            "attribution": [*credits(request, db, sources), *own],
        }, sources

    return cache.respond(request, access, ttl=cache.TTL_LIST, build=build)


TRAFFIC_FRESH = dt.timedelta(hours=1)  # the counters are asked every 15 minutes
FEW = 60  # vehicles an hour: below that, one slow vehicle would make a jam ...
DENSE = 20.0  # ... unless the road is this full, in percent: then they stand


def _pace(row: dict[str, Any]) -> str:
    """How the traffic of a direction moves against its usual speed (D-099)."""
    if row["speed"] is None or (row["flow"] < FEW and (row["occupancy"] or 0) < DENSE):
        return "unknown"
    share = row["speed"] / row["usual"]
    return "standing" if share < 0.5 else "slow" if share < 0.75 else "slower" if share < 0.9 else "free"


@router.get("/map/traffic", response_model=models.MapTraffic, summary="Traffic now: counted speeds and reported jams")
def map_traffic(request: Request, db: Database, access: Caller) -> Response:
    """Each direction of a road counter with its speed now against its usual one, and the jams that the
    road operators report. Between the counters nothing is known. Empty for who may not see the sources."""

    def build() -> tuple[Any, set[int]]:
        rows = traffic.counters(db.conn, access, dt.datetime.now(dt.UTC), TRAFFIC_FRESH)
        jams = events.events(db.conn, access, types=["congestion"], open=True, limit=500)
        sources = {r["source_id"] for r in rows} | {j["source_id"] for j in jams}
        return {
            "counters": [{**{k: v for k, v in r.items() if k != "source_id"}, "pace": _pace(r)} for r in rows],
            "jams": [
                {
                    "event_id": j["event_id"],
                    "lon": j["lon"],
                    "lat": j["lat"],
                    "start": j["t_start"],
                    "road": j["attrs"].get("road"),
                    "text_en": j["attrs"].get("text_en"),
                    "text_sl": j["attrs"].get("text_sl"),
                }
                for j in jams
                if j["lon"] is not None
            ],
            "time": max((r["ts"] for r in rows), default=None),
            "attribution": credits(request, db, sources),
        }, sources

    return cache.respond(request, access, ttl=cache.TTL_LIST, build=build)
