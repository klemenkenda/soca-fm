# 12 Entities, critical infrastructure, hazard and population layers

**Phase 2 (register) and phase 4 (layers, dependencies).** Depends on 04, 05.

**Suggested model:** Opus for the importers, the river and road graphs and the exposure SQL. **Fable** for part D (the dependency model): it is a modelling decision with consequences for every scenario, and it needs judgement about what can honestly be inferred from public data. Sonnet for the simple register importers (part B rows marked "simple") and the tile endpoints.

## State (2026-12-20)

Begun. Deployed on sentinel on 2026-12-20 (about 21:00): part A (the entity types), register B1 (connector `gurs_rpe`, importer `soca_fm.infra.units`: municipalities, administrative units and settlements with outlines and official codes, D-048), and of step 15 the link from 112 interventions to their municipality. In the live database: 212 municipalities and 58 administrative units got their outline (no entity was made twice), 6,035 settlements are new, and 389,726 interventions of 112 carry their municipality. 17 older events of the live 112 list, which the list no longer holds, stay without one. Deployed on 2026-12-20 (23:00): the river network of step 4 (D-055): connector `drsv_hidro`, table `river_edge`, watercourses as entities, gauges placed on them and chained downstream. Deployed on 2026-12-21 (00:25): the road network of step 5 with the bridges and tunnels of B9 (D-059): connector `gurs_kgi`, table `road_edge`. Deployed on 2026-12-21 (01:15): of B4 the health group (hospitals, health centres, pharmacies, care homes; D-064). Deployed on sentinel on 2026-12-21 (02:07-02:22): of part E the river flood zones (D-067; Q10, Q100, Q500 and the area of validity, 147,809 zones). Deployed on sentinel on 2026-12-21 (02:36): the vector tiles of step 7 (D-071). Deployed on 2026-12-21 (04:13-04:23): of step 15 the links of accidents and road events (and of any event with a place) to their municipality, and of accidents and road events to their road (D-073); the population grid B6 (D-075). Deployed on 2026-12-21 (04:45): B7, the gas transmission network, wastewater plants and airports (D-077). Deployed on 2026-12-21 (05:04-05:07): the buildings B5 and the exposure of step 12 (D-080). Deployed on 2026-12-21 (05:32-05:36): of part E the landslides, and the catchments of B2 (D-083). Deployed on 2026-12-21 (05:43-05:55): the derived counts of step 16 (D-084), and the reservoirs and dams of B8 (D-085). Deployed on 2026-12-21 (06:27-06:32): of part E the wildfire, and the links from grid outages to plants and lines (step 15, D-086). Outages name their unit or line by EIC code only and wait for an open list of these codes. Open: B4 without the health group (no open national register found), of part E the earthquake hazard (ARSO's servers were down on 2026-12-21), step 13. Part D is written (D-091): assumed supply areas, places with a single road in, `infra.graph.cascade`; deployed on 2026-12-21 (14:48-14:55). The single road accesses were checked against OpenStreetMap, all of them, and corrected (D-096; deployed 16:55).

The design of part D: `docs/DEPENDENCY-MODEL.md` was reviewed by the owner on 2026-12-21 (D-043, D-089): all proposals agreed, and the grid is taken from the GURS cadastre, not from OpenStreetMap. Where it differs from steps 8 to 10 below, the document holds: it adds the entity type `supply_area`, gives assumed supply areas as a range, has no assumed links for water, and returns effects (`supply_lost`, `out_of_service`, …) in place of one `fails_at`.

## Goal

The twin knows the things that matter in a crisis (where they are, what they are, what they depend on, who lives nearby) and the hazards that threaten them, well enough to answer "what is exposed" and "what else fails if this fails", with every approximation labelled.

## Read first

- Plan 04 `entity`, `entity_type`, `relation`; plan 05 part D
- `src/soca_fm/ingest/static_layers.py`, `geo.py`, `scripts/build_eo_sites.py` (what static geodata already exists under `raw/static/`)
- `src/soca_fm/dashboard/road_net.py`, `road_segments.py` (the NAP road network as used for accidents)
- PLAN.md §4.3 (data still to obtain; **everything there is "to verify"**)

## Principle

Each dataset enters through a **connector** like any other source (`ingest/<name>.py` with `PROVENANCE`, licence, retrieval record, raw files kept under `raw/<name>/files/`), then an importer in `src/soca_fm/infra/` turns it into entities, relations or layers. No hand-loaded shapefiles. Before writing a connector: find the current download address, format and licence, and write them into `PROVENANCE`; if the licence does not allow use, stop and report.

## A. Types

1. Extend `entity_types.csv` (`critical = true` where marked *):

   | Group | Types |
   |---|---|
   | Administration | `country`, `statistical_region`, `admin_unit`, `municipality`, `settlement` |
   | Water | `river_reach`, `catchment`, `water_body`, `dam`*, `reservoir`, `flood_defence` |
   | Energy | `power_plant`*, `substation`*, `power_line`*, `gas_station_node`*, `gas_pipeline`*, `fuel_station`, `fuel_depot`* |
   | Transport | `road_segment`, `road_junction`, `bridge`*, `tunnel`*, `railway_segment`, `railway_station`, `border_crossing`*, `airport`*, `port`* |
   | Health and care | `hospital`*, `health_centre`*, `pharmacy`, `care_home`* |
   | Protection | `fire_station`*, `police_station`*, `civil_protection_unit`*, `shelter`, `siren` |
   | Society | `school`, `kindergarten`, `public_building` |
   | Utilities | `water_source`*, `water_treatment`*, `wastewater_plant`*, `telecom_site`* |
   | Other | `building` (only aggregated, see B5), `monitoring_station`, … (plan 05) |

## B. Registers to import (in this order)

| # | Layer | First source to try (*verify*) | Kind |
|---|---|---|---|
| B1 | Municipalities, administrative units, settlements with polygons and official codes | GURS register of spatial units | simple |
| B2 | River network and catchments with flow direction | ARSO / DRSV hydrography; fallback EU-Hydro (Copernicus) | graph |
| B3 | Road network with classes | NAP segment geometry already used (`road_net.py`); complement with DRSI road sections; OpenStreetMap for local roads | graph |
| B4 | Points of interest: hospitals, health centres, care homes, schools, fire and police stations, pharmacies | OpenStreetMap extract for Slovenia (ODbL: share-alike, attribution; record it) as the start; official registers (health ministry, education ministry, URSZR) replace it per type when obtained | simple |
| B5 | Buildings with use and floor area | GURS building cadastre | large (about 1.2 M rows): keep in its own table `building(geom, use, area, floors, municipality_id)`, **not** in `entity`; only aggregated per grid cell and municipality |
| B6 | Population on a grid (and by age where available) | SURS grid statistics (100 m / 1 km) | raster-like table `pop_grid(cell_id, geom, total, age_0_14, age_65_plus, year)` |
| B7 | Power: plants, substations, lines ≥ 110 kV | OpenStreetMap `power=*`; ELES line names already in `eles` series (`eles:line_flow:<slug>`) to match; plants from ENTSO-E unit lists already collected | graph, approximate |
| B8 | Dams and reservoirs | hydropower companies' public lists; OSM | simple |
| B9 | Bridges and tunnels | derived from road network attributes where present | simple |

*B3 and B9 are built otherwise (D-059): all public roads and paths come from the GURS cadastre of public infrastructure (CC BY 4.0, through GURS's download application), with their class; the NAP segments have no geometry, DRSI's axis is not open, OpenStreetMap is not needed. Bridges and tunnels are the cadastre's structures, not derived.*

*B7 is built otherwise (D-077): substations, lines of 110 kV and more and hydropower plants come from the GURS cadastre, not OpenStreetMap, and carry ELES's names of their flow series where these match. Thermal plants are not named in the cadastre.*

*B5 is built (D-080): a point per building from the GURS real estate cadastre, never its owners, with residents estimated from the census grid.*

*B6 is built (D-075): Eurostat's Census 2021 grid of 1 km, the counts SURS reported (`pop_grid`); SURS's own finer grid has no open download that was found.*

*B4 is begun otherwise (D-064): hospitals, health centres, pharmacies and care homes come from RIZDDZ, the official register of providers of health care, placed with GURS's register of addresses; not from OpenStreetMap. A hospital is an institution, as NIJZ counts. Fire and police stations come from OpenStreetMap at the owner's wish (D-101; deployed on 2026-12-21, 18:28), until there is an official list. Kindergartens wait for a register; schools are set aside by the owner (2026-12-21).*

*B2 is half built (D-055): the lines of the DRSV hydrography (CC BY 4.0), 406,871 segments with direction of flow. The catchments are DRSV's hydrographic areas in four levels (D-083), each the land draining directly into its stretch.*

*B1 is built (D-048): the register is read through the open WFS of GURS, CC BY 4.0. Statistical regions keep the outline of the registry (GISCO, 1:1 M); the register gives them their official code and tells which region a municipality is in.*

For each: connector → importer → `entity` (+ `entity_xref` with the register's own id, scheme named after the register) → tests on a clipped fixture (one municipality).

2. Every imported entity carries `attrs.origin` (register and date) and `geom_quality`. OSM-derived ones are `approximate` unless confirmed by an official register.
3. `located_in` relations are **not** stored for everything: compute containment with a spatial join when needed, and materialise only `entity.parent_id` = municipality for point entities (one `UPDATE … FROM municipality WHERE ST_Contains`), refreshed by the importer.

## C. Networks as graphs

4. **Rivers**: `river_reach` entities with `relation(upstream_of)` between consecutive reaches. Snap every hydrological `monitoring_station` to its reach (nearest reach within 200 m with a matching river name where the station metadata has one; otherwise flag for review). Derived relation `upstream_of` between gauges (transitive closure limited to the next gauge downstream) with `attrs.river_km_between` when lengths are known. Check on the Sava: Radovljica → Šentjakob → Litija → Hrastnik → Čatež must come out in order.
   *Built otherwise (D-055): the segments are rows of `river_edge`, not entities; a named watercourse is an entity of type `watercourse`; a gauge is placed by the name of its water, within 200 m when its own position is known and within 2 km of its settlement when only that is known (277 of 478 gauges, until ARSO's coordinates arrive). On the register of 2026-12-14 the Sava's gauges come out in order.*
5. **Roads**: table `road_edge(edge_id, src_node, dst_node, geom, class, length_m, free_flow_s, entity_id)` and `road_node`. Build from the segment geometry (split at shared end points; tolerance 5 m). Install `pgrouting` if available on the host for shortest paths; otherwise export to `networkx`/`igraph` in the scenario worker (the graph fits in memory). Attach live travel times: NAP FCD series are per segment (`series.entity_id` = the segment).
   *Built otherwise (D-059): `road_edge` without `road_node` (a node is a number) and without `free_flow_s` (no speed is assumed per class); not directed; shortest paths in Python, no pgRouting. On the file of 2026-12-19 the largest connected part holds 98.41 % of the public length and Ljubljana–Maribor is 124.7 km (OSRM on OpenStreetMap: 125.7 km).*
6. **Power**: `substation` and `power_line` entities with `connects` relations. Match ELES line-flow series to lines by name (the slug table in `eles.py`) and write `series.entity_id`. Mark the whole graph `attrs.completeness = 'transmission only, from open data'`.
7. Vector tiles for every network and point layer: SQL functions `tiles_entities(z, x, y, types text[])` returning `ST_AsMVT`, simplified per zoom (`ST_SimplifyPreserveTopology` with tolerance by zoom; drop minor roads under z 10). Served by plan 08, cached by Caddy. The same for events (moved here from plan 10, D-038): a layer `events` over the table `event` with `type`, `severity`, `t_start`, filtered by the caller's access like `GET /events`.
   *Built otherwise (D-071): one route `GET /api/v1/tiles/{layer}/{z}/{x}/{y}.mvt` with the layers roads, rivers, entities, floods and events, built by queries in Python (the caller's access as in the rest of the API) rather than SQL functions, cached by the API.*

## D. Dependencies between infrastructures (design first, then code)

8. Write `docs/DEPENDENCY-MODEL.md` before coding. *(Draft written 2026-12-20; the table below was its starting point.)* It must state, per relation type, what evidence supports it:

   | Relation | Meaning | How obtained | Confidence label |
   |---|---|---|---|
   | `supplies` substation → area | which substation feeds a municipality or grid cell | **not public**; first approximation by nearest substation within the same distribution company's area; replaced when a distribution company provides feeder data | `assumed` |
   | `depends_on` asset → substation | a hospital needs electricity | from `supplies` of its location; `attrs.backup_hours` when known (hospitals have generators) | `assumed` |
   | `depends_on` asset → road access | reachable only by these edges | computed from the road graph (bridges of the graph, single-access settlements) | `derived` |
   | `depends_on` water system → power, → source | pumping needs power | by agreement with utilities only | `declared` |
   | `upstream_of` | water flows from A to B | hydrography | `derived` |

   The document also fixes: how a failure propagates (immediately, after `backup_hours`, with a probability), what is out of scope (control systems, telecom interdependencies until data exists), and how results are worded so that an `assumed` link never reads as a fact.
9. Store `relation.attrs.confidence ∈ {declared, derived, assumed}` and `relation.source`. Every API response and scenario result that uses an `assumed` link carries that label through to the user interface.
10. `infra/graph.py`: `cascade(failed: set[entity_id], at: datetime, horizon: timedelta) -> DataFrame[entity_id, fails_at, via, confidence]`: breadth-first over `depends_on` and `supplies` with delays; a recursive CTE for small cases, in-memory graph for large. Deterministic; unit-tested on a hand-made graph of ten nodes.
    *Built (D-091) in memory for all cases: 0.1 s on the whole country. Effects in place of `fails_at`, as DEPENDENCY-MODEL.md §5 says.*

## E. Hazard layers

11. Table `hazard_zone(hazard_zone_id, hazard text, scenario text, level smallint, geom geometry(MultiPolygon,4326), source_id, attrs)`, GiST index, geometries subdivided (`ST_Subdivide(geom, 256)`) for fast intersection.
    *River floods built (D-067): `hazard_zone` with `zone_id` and `source` (the connector's name) in place of `source_id`; scenarios Q10, Q100, Q500 and `valid` (where the map's results hold), from DRSV's integral flood hazard map; hazard classes later. Landslides (D-083): the 1:25,000 warning map is a raster, so its grade is kept at each building and critical entity (`hazard_at`), not as zones.*

    | Hazard | `scenario` values | Source (*verify*) |
    |---|---|---|
    | River and coastal flood | return periods Q10, Q100, Q500; hazard classes | DRSV / eVode flood maps |
    | Earthquake | design ground acceleration bands | ARSO seismic hazard map |
    | Landslide | susceptibility classes | GeoZS |
    | Wildfire | risk classes | Forest Service |
    | Industrial (later) | planning zones around major-hazard sites | ministry register |
12. Precomputed exposure: materialised view `exposure_static(hazard, scenario, level, municipality_id, entity_type, n_entities, people, building_area_m2)` from intersections of `hazard_zone` with point entities, `pop_grid` and `building`. Refresh when a layer changes. This makes the standard questions instant; ad-hoc polygons are computed on request (plan 14).
    *Built (D-080) as a table that `infra exposure` refreshes, for floods; `GET /api/v1/exposure`.*
13. Cost coefficients: table `unit_cost(asset_class, hazard, level, eur_per_unit, unit, basis, basis_url)`: replacement or damage cost per m² of building by use, per km of road by class, per affected person-day. **Every row needs a citable basis** (national damage-assessment methodology, published studies). Without a basis, no row: the dashboards then show counts and areas, not euros.
    *Set aside by the owner on 2026-12-21.*

## F. Official warnings (moved here from plan 10, D-038)

14. **Official warnings** (new connector, `ingest/arso_warnings.py`): ARSO publishes weather and hydrological warnings per region; *verify the current feed address and format (CAP XML is expected) before writing the parser*. Store the raw CAP file per poll (bronze), one event per (region, hazard, validity), type `official_warning` and its sub-types (they are in `events/event_types.csv` already). Poll every 10–15 minutes through the ARSO gate. The importer is one more kind in `events/files.py` (`KINDS`), with its file pattern in `ingest/common.EVENT_FILES`; link each event to the region or municipality entities of part B. These are shown first wherever our own alerts are shown (PLAN.md O-5); plan 11, step 18 reads them.

    *Declarations of fire danger by URSZR are not in it: they are published as news and PDF, and its site smok.sos112.si names no open feed.* *Built (D-094) on MeteoAlarm's feed, which carries ARSO's weather, avalanche and flood warnings in one place under CC BY 4.0: connector `ingest/meteoalarm.py`, reader `events/warnings.py`; deployed on 2026-12-21 (15:46-15:50). An outline in place of a link to an entity. Showing them first beside our own alerts is the web's part (plan 15).*

## G. Events and entities (moved here from plan 10, D-045)

15. **Link the events to entities**, once parts B and C have brought them: 112 interventions to their municipality (`attrs.municipality_mid` holds the code, `attrs.municipality` the name), police accidents to the municipality by place and to the nearest road segment within 50 m, NAP road events to their road segment, grid outages to `power_plant` and `power_line` (this also needs `unit_name` in the `meta` of the ENTSO-E series, which is empty today). Write `event.entity_id` with one `UPDATE` per kind and let the importers (`src/soca_fm/events/`) set it for new events.
16. **Derived counts**: a nightly job writes counts per event type, municipality and day into `obs` as `derived` series, replacing the per-connector aggregation over time. Do not remove the existing count series; mark the new ones as the preferred source in the registry once they agree (the yearly counts of police accidents in `event` already equal `police:si:accidents:total`). An event that spans days counts by its type's rule (roadworks: active days; accidents: the day it began). Record the known gaps of the police files (November and December 2025) in `source.meta.gaps`.

## Acceptance checks

- [x] Every municipality has a polygon and code; the polygons' union differs from the national border by under 0.1 % of area. *Live, 2026-12-20: 212 of 212 municipalities with outline and code. The register has no layer of the border, so the comparison is with its other layers: the municipalities' union is 20,273.44 km², equal to the sum of their areas (they overlap by 0.0004 km²), and the settlements and the administrative units each add up to 20,273.36 km²: 0.0004 % apart. Not compared with a border from another publisher.*
- [x] Gauge order on the Sava, Drava and Soča comes out correct (test). *Live, 2026-12-20, register of 2026-12-14: Sava from Radovljica: Podnart, Okroglo, Kranj, Prebačevo, Mavčiče, Medno, Tacen, Črnuče, Šentjakob, Litija, Hrastnik, Radeče, Čatež, Jesenice na Dolenjskem (172 km). Soča from Log Čezsoški: Kobarid, Kamno, Volarje, Solkan (65 km). Drava below the Meža: Vuhred, Maribor, Ptuj, Borl, Zavrč, Ormož. 398 of 478 gauges with a position are placed, 210 of them by their settlement only, so the order within one settlement and the kilometres to a kilometre or two are not yet sure; HE Dravograd, Kršovec and 160 others have no position and are not in the chain. The test (`tests/test_infra_rivers.py`) checks the order on a hand-made network.*
- [x] Shortest path Ljubljana–Maribor on the road graph is within 5 % of a reference distance; the graph has one giant connected component covering > 98 % of edge length. *Live, 2026-12-21, cadastre file of 2026-12-19: Prešernov trg to Glavni trg 124.7 km; reference 125.7 km, the car route of the OSRM demo server on OpenStreetMap asked on 2026-12-20: −0.8 %. The largest connected part holds 98.41 % of the length of the public roads (135,333 edges, 39,997 km; 957 parts). Narrowly over the line: most other parts are short roads whose ends miss the network by under a metre, and no tolerance is added (D-059).*
- [x] `SELECT count(*) FROM entity WHERE type='hospital'` matches the official number of hospitals (state the source of the reference in the test). *Live, 2026-12-21, RIZDDZ of 2026-12-20: 27 public hospitals, as NIJZ counts them in the Health statistical yearbook 2023, chapter 8, table 2 (10 general, 11 special, 6 clinics); the reference is in `infra/health.py` and its test. All 31 hospital entities include 4 private ones (`attrs.register.public` false), which NIJZ's table of public institutes leaves out (D-064).*
- [x] An intersection query "entities of critical types inside Q100 flood zones in municipality X" answers in under 200 ms. *On sentinel on 2026-12-21: Ljubljana, 79 critical entities (all bridges) in 34 ms, the median of five runs (`python -m soca_fm.infra check`); Celje 20 entities (bridges, the general hospital, the health centre, a care home).*
- [x] `docs/DEPENDENCY-MODEL.md` reviewed by the owner before part D code merges. *Reviewed on 2026-12-21 (D-089).*
- [x] Tiles at z 7 for the whole country are under 500 kB each. *On sentinel on 2026-12-21: the two tiles of zoom 7 over Slovenia, all five layers together, 338 kB at most (roads 115, rivers 142, entities 60, events 20 kB; flood zones start at zoom 10), `python -m soca_fm.infra check`.*

## Pitfalls

- Coordinate systems: Slovenian registers come in D96/TM (EPSG:3794), older ones in D48/GK (EPSG:3912; needs the national transformation, not a plain projection change, to be accurate to metres). Transform in PostGIS and check against known points.
- OSM is share-alike: keep OSM-derived tables separable (`attrs.origin = 'osm'`) so they can be excluded from anything redistributed under other terms.
- The building cadastre is large; import with `COPY` and build indexes after.
- Do not show individual residential buildings or their attributes in any public view; aggregate.
- Critical-infrastructure locations combined with dependencies are sensitive even when each part is public. Default `access_class = 'internal'` for `relation` rows of type `supplies`/`depends_on` and for the cascade endpoint (plan 17).
- "Assumed" supply areas will be wrong in places. The label is not decoration: scenarios must not present cascades over assumed links as predictions.

## Out of scope

Hydraulic or power-flow simulation (the twin overlays and propagates; it does not solve physics; see plan 14 for what is and is not claimed). Indoor or asset-condition data.
