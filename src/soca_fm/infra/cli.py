"""Command line of the infrastructure importers.

    python -m soca_fm.infra units [--layer municipalities ...]   the GURS spatial units -> entity
    python -m soca_fm.infra rivers [--again] [--open]            the DRSV river network -> river_edge,
                                                                 watercourses, gauges on them
    python -m soca_fm.infra downstream NAME                      the gauges below a gauge, in order
    python -m soca_fm.infra roads [--again]                      the GURS road network -> road_edge, bridges, tunnels
    python -m soca_fm.infra route LON LAT LON LAT                the shortest way on the public roads, in km
    python -m soca_fm.infra health [--again]                     RIZDDZ -> hospitals, health centres, pharmacies, care homes
    python -m soca_fm.infra stations [--again]                   OpenStreetMap -> fire and police stations
    python -m soca_fm.infra plants [--again]                     owners' lists, OpenStreetMap -> plants, airfields
    python -m soca_fm.infra again REGISTER [--force]             fetch and import health, stations or plants anew, then
                                                                 count what hangs on the places (jobs, D-194)
    python -m soca_fm.infra floods [--layers L,..] [--again]     DRSV flood hazard map -> hazard_zone
    python -m soca_fm.infra exposed MUNICIPALITY [--scenario Q100]  critical entities in the flood zones
    python -m soca_fm.infra population [--again]                 Census 2021 grid of 1 km -> pop_grid
    python -m soca_fm.infra utilities [--layers L,..] [--again] power, gas, wastewater, airports of the GURS cadastre
    python -m soca_fm.infra buildings [--again]        the buildings, with their estimated residents
    python -m soca_fm.infra landslides                 the landslide map's grade at buildings and critical entities
    python -m soca_fm.infra catchments                 the hydrographic areas of DRSV
    python -m soca_fm.infra reservoirs                 reservoirs and earth dams
    python -m soca_fm.infra lakes                      lakes, and the gauges on them
    python -m soca_fm.infra water-places               an approximate place for the supply areas of drinking water
    python -m soca_fm.infra cerknica [--again]         Lake Cerknica and its area by the level (job, every 30 minutes)
    python -m soca_fm.infra travel-times               how long high water takes between gauges (job, weekly)
    python -m soca_fm.infra wildfire                   fire risk of the forest near buildings and critical entities
    python -m soca_fm.infra eic                        plants and lines behind ENTSO-E's EIC codes
    python -m soca_fm.infra exposure                   count again what lies in the hazard zones
    python -m soca_fm.infra dependencies               assumed supply areas, places with a single road in
    python -m soca_fm.infra cascade ID [ID ...] [--hours 24]  what could be affected when these are out of service
    python -m soca_fm.infra check                                the numbers of plan 12's checks

The raw files come from their connectors first (``python -m soca_fm.ingest gurs_rpe``,
``python -m soca_fm.ingest drsv_hidro --layers lines``, ``python -m soca_fm.ingest gurs_kgi``).
"""

from __future__ import annotations

import argparse
import json
import logging
from datetime import UTC, datetime, timedelta

from soca_fm.config import get_settings
from soca_fm.registry import entities
from soca_fm.store import db

from . import (
    buildings,
    catchments,
    cerknica,
    eic,
    exposure,
    graph,
    hazards,
    health,
    lakes,
    landslides,
    maptiles,
    plants,
    population,
    registers,
    reservoirs,
    rivers,
    road_access,
    roads,
    stations,
    supply,
    travel_times,
    units,
    utilities,
    water_places,
    wildfire,
)

log = logging.getLogger("soca_fm.infra")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m soca_fm.infra", description=(__doc__ or "").split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("units", help="municipalities, administrative units and settlements of the GURS register")
    p.add_argument(
        "--layer", action="append", choices=list(units.LAYERS), help="may be given several times; default: all"
    )
    p = sub.add_parser("rivers", help="the river network of the DRSV hydrography, and the gauges on it")
    p.add_argument("--again", action="store_true", help="import the file even if the table holds it already")
    p.add_argument("--open", action="store_true", help="list the gauges that could not be placed")
    p = sub.add_parser("downstream", help="the gauges below a gauge, with river kilometres")
    p.add_argument("name", help="the gauge's name as in the registry, e.g. 'Radovljica I'")
    p = sub.add_parser("roads", help="the road network of the GURS cadastre of public infrastructure")
    p.add_argument("--again", action="store_true", help="import the file even if the table holds it already")
    p = sub.add_parser("route", help="the shortest way on the public roads between two points")
    for name in ("lon1", "lat1", "lon2", "lat2"):
        p.add_argument(name, type=float)
    p = sub.add_parser("health", help="hospitals, health centres, pharmacies and care homes of RIZDDZ")
    p.add_argument("--again", action="store_true", help="import the files even if the database holds them already")
    p = sub.add_parser("stations", help="fire and police stations of OpenStreetMap")
    p.add_argument("--again", action="store_true", help="import the file even if the database holds it already")
    p = sub.add_parser("floods", help="the zones of DRSV's flood hazard map")
    p.add_argument("--layers", help=f"comma-separated, of {', '.join(hazards.LAYERS)} (default all on disk)")
    p.add_argument("--again", action="store_true", help="import the files even if the table holds them already")
    p = sub.add_parser("exposed", help="the entities of critical types in a municipality's flood zones")
    p.add_argument("municipality")
    p.add_argument("--scenario", default="Q100", choices=["Q10", "Q100", "Q500"])
    p = sub.add_parser("population", help="residents per cell of 1 km, Census 2021")
    p.add_argument("--again", action="store_true", help="import the file even if the table holds it already")
    p = sub.add_parser("buildings", help="the buildings of the GURS real estate cadastre, with estimated residents")
    p.add_argument("--again", action="store_true", help="import the file even if the table holds it already")
    sub.add_parser("landslides", help="the grade of the landslide map at every building and critical entity")
    sub.add_parser("catchments", help="the hydrographic areas of DRSV, four levels")
    sub.add_parser("reservoirs", help="reservoirs and earth dams of the state water cadastre")
    sub.add_parser("lakes", help="lakes of the state water cadastre, and the gauges on them")
    sub.add_parser("water-places", help="an approximate place for each supply area of drinking water")
    p = sub.add_parser("cerknica", help="Lake Cerknica and its area, calculated from the level")
    p.add_argument("--again", action="store_true", help="the whole history (a new curve, or ARSO's archive has grown)")
    sub.add_parser("travel-times", help="how long high water takes from gauge to gauge on the Sora rivers")
    sub.add_parser("wildfire", help="the fire risk of the forest near every building and critical entity")
    sub.add_parser("eic", help="the plants and lines behind the EIC codes of ENTSO-E's outages")
    sub.add_parser("exposure", help="count again what lies in the hazard zones, per municipality")
    p = sub.add_parser("plants", help="power plants and airfields of their owners and of OpenStreetMap")
    p.add_argument("--again", action="store_true", help="import the file even if the database holds it already")
    p = sub.add_parser("utilities", help="power, gas, wastewater and airports of the GURS cadastre")
    p.add_argument("--layers", help=f"comma-separated, of {', '.join(utilities.LAYERS)} (default all on disk)")
    p.add_argument("--again", action="store_true", help="import the files even if the database holds them already")
    sub.add_parser("dependencies", help="assumed supply areas, and places with a single road in (DEPENDENCY-MODEL.md)")
    p = sub.add_parser("cascade", help="what could be affected when these entities are out of service")
    p.add_argument("failed", type=int, nargs="+", help="entity ids")
    p.add_argument("--hours", type=float, default=24)
    p = sub.add_parser("again", help="fetch and import a register, and count again what hangs on its places")
    p.add_argument("register", choices=list(registers.REGISTERS))
    p.add_argument("--force", action="store_true", help="also when the last run failed today")
    sub.add_parser("check", help="the numbers of the acceptance checks")
    a = ap.parse_args(argv)
    if not logging.getLogger().handlers:
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    if a.cmd == "again":  # several transactions, each with a connection of its own
        print(json.dumps(registers.job(a.register, get_settings().data_dir, a.force), ensure_ascii=False, default=str))
        return 0
    with db.connect() as conn:
        if a.cmd == "units":
            entities.sync_types(conn)
            res = units.run(conn, get_settings().data_dir, a.layer)
            log.info("[units] %s", res)
            print(json.dumps(res))
        elif a.cmd == "rivers":
            entities.sync_types(conn)
            got = rivers.run(conn, get_settings().data_dir, a.again)
            open_ = got.pop("open")
            log.info("[rivers] %s", got)
            print(json.dumps(got))
            if a.open:
                for g in open_:
                    print(json.dumps(g, ensure_ascii=False))
        elif a.cmd == "downstream":
            found = conn.execute(
                "SELECT entity_id FROM entity WHERE type = 'monitoring_station' AND attrs->>'kind' = 'hydro' "
                "AND name = %s ORDER BY entity_id",
                [a.name],
            ).fetchall()
            if not found:
                raise SystemExit(f"no river gauge is called {a.name!r}")
            for (gauge,) in found:
                print(" -> ".join(f"{name} ({km:.1f} km)" for _i, name, km in rivers.downstream(conn, gauge)))
        elif a.cmd == "roads":
            entities.sync_types(conn)
            done = roads.run(conn, get_settings().data_dir, a.again)
            log.info("[roads] %s", done)
            print(json.dumps(done))
        elif a.cmd == "route":
            km = roads.route_km(conn, (a.lon1, a.lat1), (a.lon2, a.lat2))
            print("no way between the two points" if km is None else f"{km:.1f} km")
        elif a.cmd == "health":
            entities.sync_types(conn)
            done = health.run(conn, get_settings().data_dir, a.again)
            log.info("[health] %s", done)
            print(json.dumps(done, ensure_ascii=False))
        elif a.cmd == "stations":
            entities.sync_types(conn)
            done = stations.run(conn, get_settings().data_dir, a.again)
            log.info("[stations] %s", done)
            print(json.dumps(done, ensure_ascii=False))
        elif a.cmd == "plants":
            entities.sync_types(conn)
            done = plants.run(conn, get_settings().data_dir, a.again)
            log.info("[plants] %s", done)
            print(json.dumps(done, ensure_ascii=False))
        elif a.cmd == "floods":
            layers = [x.strip() for x in a.layers.split(",")] if a.layers else None
            unknown = [x for x in layers or [] if x not in hazards.LAYERS]
            if unknown:
                raise SystemExit(f"unknown layer {unknown[0]!r} (known: {', '.join(hazards.LAYERS)})")
            for done in hazards.run(conn, get_settings().data_dir, layers, a.again):
                log.info("[floods] %s", done)
                print(json.dumps(done))
        elif a.cmd == "population":
            done = population.run(conn, get_settings().data_dir, a.again)
            log.info("[population] %s", done)
            print(json.dumps(done))
        elif a.cmd == "buildings":
            done = buildings.run(conn, get_settings().data_dir, a.again)
            log.info("[buildings] %s", done)
            print(json.dumps(done))
        elif a.cmd == "landslides":
            done = landslides.run(conn, get_settings().data_dir)
            log.info("[landslides] %s", done)
            print(json.dumps(done))
        elif a.cmd == "catchments":
            entities.sync_types(conn)
            done = catchments.run(conn, get_settings().data_dir)
            log.info("[catchments] %s", done)
            print(json.dumps(done))
        elif a.cmd == "reservoirs":
            entities.sync_types(conn)
            done = reservoirs.run(conn, get_settings().data_dir)
            log.info("[reservoirs] %s", done)
            print(json.dumps(done))
        elif a.cmd == "lakes":
            entities.sync_types(conn)
            done = lakes.run(conn, get_settings().data_dir)
            log.info("[lakes] %s", done)
            print(json.dumps(done))
        elif a.cmd == "water-places":
            done = water_places.run(conn)
            log.info("[water-places] %s", done)
            print(json.dumps(done))
        elif a.cmd == "cerknica":
            done = cerknica.run(conn, a.again)
            log.info("[cerknica] %s", done)
            print(json.dumps(done))
        elif a.cmd == "travel-times":
            done = travel_times.run(conn)
            log.info("[travel-times] %s", done)
            print(json.dumps(done))
        elif a.cmd == "wildfire":
            done = wildfire.run(conn, get_settings().data_dir)
            log.info("[wildfire] %s", done)
            print(json.dumps(done))
        elif a.cmd == "eic":
            done = eic.run(conn)
            log.info("[eic] %s", done)
            print(json.dumps(done))
        elif a.cmd == "exposure":
            done = exposure.refresh(conn)
            log.info("[exposure] %s", done)
            print(json.dumps(done))
        elif a.cmd == "dependencies":
            entities.sync_types(conn)
            for name, done in (
                ("supply", supply.run(conn, get_settings().data_dir)),
                ("road_access", road_access.run(conn)),
            ):
                log.info("[%s] %s", name, done)
                print(json.dumps(done, ensure_ascii=False))
        elif a.cmd == "cascade":
            try:
                answer = graph.both(conn, a.failed, datetime.now(UTC), timedelta(hours=a.hours))
            except ValueError as e:
                raise SystemExit(str(e)) from None
            names = dict(conn.execute("SELECT entity_id, type || ' ' || name FROM entity WHERE entity_id = ANY(%s)",
                                      [[r.entity_id for part in ("known", "with_assumed") for r in answer[part]["rows"]]]).fetchall())  # fmt: skip
            for lump in answer["not_followed"]:
                print(f"not followed: {lump}, many lines without a name in one")
            for part in ("known", "with_assumed"):
                found = answer[part]
                print(f"{part}: {json.dumps(found['people'])}")
                for r in found["rows"]:
                    print(f"  {r.effect:15} {r.resource:6} {r.confidence:8} backup {r.backup:12} {names[r.entity_id]}")
        elif a.cmd == "utilities":
            entities.sync_types(conn)
            layers = [x.strip() for x in a.layers.split(",")] if a.layers else None
            unknown = [x for x in layers or [] if x not in utilities.LAYERS]
            if unknown:
                raise SystemExit(f"unknown layer {unknown[0]!r} (known: {', '.join(utilities.LAYERS)})")
            for done in utilities.run(conn, get_settings().data_dir, layers, a.again):
                log.info("[utilities] %s", done)
                print(json.dumps(done))
        elif a.cmd == "exposed":
            mid = hazards.municipality_id(conn, a.municipality)
            if mid is None:
                raise SystemExit(f"no municipality {a.municipality!r} with an outline")
            for _id, etype, name in hazards.exposed(conn, mid, a.scenario):
                print(f"{etype:15} {name}")
        else:
            print(
                json.dumps(
                    {
                        **units.check(conn),
                        "rivers": rivers.check(conn),
                        "roads": roads.check(conn),
                        "health": health.check(conn),
                        "floods": hazards.check(conn),
                        "population": population.check(conn),
                        "utilities": utilities.check(conn),
                        "buildings": buildings.check(conn),
                        "landslides": landslides.check(conn),
                        "catchments": catchments.check(conn),
                        "reservoirs": reservoirs.check(conn),
                        "lakes": lakes.check(conn),
                        "water_places": water_places.check(conn),
                        "wildfire": wildfire.check(conn),
                        "eic": eic.check(conn),
                        "exposure": exposure.check(conn),
                        "tiles": maptiles.check(conn),
                    },
                    ensure_ascii=False,
                )
            )
    return 0
