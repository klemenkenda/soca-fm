"""The dashboard of a portal about the water under a city (D-237)."""

from __future__ import annotations

from typing import Annotated, Any, Literal

import pandas as pd
from fastapi import APIRouter, Query, Request
from starlette.responses import Response

from soca_fm.completeness import ZONE
from soca_fm.store import read
from soca_fm.store.queries import city_water as queries
from soca_fm.store.queries.air import inside

from .. import city_water, models
from ..deps import Caller, Database, credits
from ..models.common import ERRORS, NOT_FOUND
from .orgs import Named, _found, _send

router = APIRouter(prefix="/org", tags=["org"], responses={**ERRORS, **NOT_FOUND})


@router.get("/{slug}/boards/city-water", response_model=models.CityWater, summary="The water under a city")
def water_under_the_city(
    slug: Named,
    request: Request,
    db: Database,
    access: Caller,
    area: Annotated[Literal["own", "around"], Query(description="`around`: also in the neighbours.")] = "own",
) -> Response:
    """The wells with a level of the last four days, beside the years of their archive at this time of the year; the
    flow of the rivers and the rain of the last 30 days. Levels only: nothing here is about drinking water. `usual` is
    null where the height of the well's surface is not known or its archive has fewer than ten years."""
    row = _found(db, access, slug)
    own = row["municipality_id"]
    towns = [own, *(row["neighbour_ids"] if area == "around" else [])]
    now = pd.Timestamp.now(tz=ZONE)
    today = now.date()
    rows = queries.series(db.conn, access, towns)
    of: dict[tuple[int, str], list[dict[str, Any]]] = {}
    for r in rows:
        of.setdefault((r["entity_id"], r["quantity"]), []).append(r)  # the newest first
    here = inside(db.conn, access, sorted({r["entity_id"] for r in rows}), own)

    def values(rows: list[dict[str, Any]], days: int | None) -> pd.DataFrame:
        since = None if days is None else now.normalize() - pd.Timedelta(days=days)
        return read.read_series([r["series_id"] for r in rows], since, now, access=access, resolution="1d", conn=db.conn)  # fmt: skip

    def place(r: dict[str, Any]) -> dict[str, Any]:
        same = {k: r[k] for k in ("entity_id", "name", "lon", "lat", "water", "series_id", "ts", "value")}
        return {**same, "own": r["entity_id"] in here}

    def listed(days: pd.Series, digits: int) -> list[dict[str, Any]]:
        return [{"day": d, "value": round(float(v), digits)} for d, v in days.items()]

    fresh = {e: s for (e, q), s in of.items() if q == queries.DEPTH and now - s[0]["ts"] < city_water.FRESH}
    heights = city_water.heights()
    ground = {e: heights.get((s[0]["origin"] or "").removeprefix("arso_hydro:")) for e, s in fresh.items()}
    archives = {e: of[e, queries.ARCHIVE] for e, g in ground.items() if g is not None and (e, queries.ARCHIVE) in of}
    lately = values([r for s in fresh.values() for r in s], city_water.COURSE)
    long = values([r for s in archives.values() for r in s], None)
    wells = []
    for e, s in fresh.items():
        days = city_water.daily(lately, [r["series_id"] for r in s])
        usual, height = None, ground[e]
        if e in archives and height is not None:
            archive = city_water.daily(long, [r["series_id"] for r in archives[e]])
            usual = city_water.usual(archive, height, s[0]["value"], today)
        wells.append({**place(s[0]), "days": listed(days, 0), "surface_known": height is not None, "usual": usual})

    rivers = {e: s for (e, q), s in of.items() if q == "discharge"}
    rain = {e: s for (e, q), s in of.items() if q == "precipitation"}
    shown = values([r for s in (*rivers.values(), *rain.values()) for r in s], city_water.SHOWN)

    def courses(places: dict[int, list[dict[str, Any]]], digits: int) -> list[dict[str, Any]]:
        got = [{**place(s[0]), "days": listed(city_water.daily(shown, [r["series_id"] for r in s]), digits)} for s in places.values()]  # fmt: skip
        return sorted(got, key=lambda p: (not p["own"], p["name"]))

    used = {r["source_id"] for s in (*fresh.values(), *archives.values(), *rivers.values(), *rain.values()) for r in s}
    return _send(
        {
            "at": now.to_pydatetime(),
            "area": area,
            "wells": sorted(wells, key=lambda p: (not p["own"], p["usual"] is None, p["name"])),
            "rivers": courses(rivers, 2),
            "rain": courses(rain, 1),
            "attribution": credits(request, db, used),
        }
    )
