# 10 Events: things that happen at a time and a place

**Phase 2.** Depends on 04, 05; uses the loader's file-notice path from 06.

**State, 2026-12-20:** deployed on sentinel (code at 16:30, migration 0010) and the history read into the live database between 16:55 and 17:02: steps 1 to 8 (types, the importers for earthquakes, lightning, police accidents, NAP road events and roadworks, 112 interventions, grid outages), 10 (the loader's dispatch and the notices for raw files), 11 (`python -m soca_fm.events backfill`) and the list part of 12 (`GET /events`, `/events/types`, `/events/{id}`, GeoJSON). **Done** (2026-12-20): all six acceptance checks passed on the live system. By the owner's decisions of that day, official warnings (step 9), the tiles of events (step 12), the derived counts (step 14) and the links from events to entities are now in plan 12 (D-038, D-045); the heatmaps stay as they are (step 13 is dropped). Where the build differs from this text is in D-036.

**In the live database after the backfill** (no file failed): 1,843,550 events, 1.1 GB with indexes.

| Kind | Files | Events |
|---|---|---|
| Lightning | 30 months, from 2024-07 | 1,106,538 |
| 112 interventions | 22 yearly reports, from 2005, and the live list | 389,721 (96 of them live) |
| Police accidents | 18 years, 2009 to 2026-06 | 333,355, 95.8 % with a place |
| Earthquakes | EMSC 29 files from 1998; ARSO's list | 11,532 and 41; 12 are pairs of the same quake |
| Grid outages | 23 hourly tables, from 2015 | 1,960 (1,537 planned, 423 forced) |
| NAP road events and roadworks | 642 polls, from 2026-12-18 | 403, of which 196 open |

Known gaps: grid outages carry no unit or line name, because the ENTSO-E series in the registry have no `unit_name` in `meta` yet; the police gaps (November and December 2025) are not recorded in `source.meta.gaps`.

**Suggested model:** Sonnet. Each importer is a contained parser with clear input and output. Use Opus for the privacy review of the 112 importer (step 7).

## Goal

Accidents, emergency interventions, earthquakes, lightning, roadworks, road events, grid outages and official warnings are rows in `event` with type, time span, geometry, severity and provider id; they can be listed, mapped, counted and used by rules and scenarios. The count series that exist today stay as they are.

## Read first

- `src/soca_fm/dashboard/heatmap_sources.py` (it is the only reader of the event side files today; shows where each lives and how it is parsed)
- `src/soca_fm/ingest/sos112.py` (`run_live`, privacy rules), `police_accidents.py`, `arso_potresi.py`, `seismic_emsc.py`, `lightning.py`, `nap.py` (events, roadworks, TISA feeds and the raw gz payloads), `entsoe.py` (outages)
- `docs/DECISIONS.md` D-018, D-024, D-025
- Plan 04 `event`, `event_type`

## Where the events are today

| Kind | Stored as | Position | History |
|---|---|---|---|
| Police traffic accidents | yearly zips in `raw/police_accidents/files/`; daily counts as series | exact; D48/GK to 2014, D96/TM from 2015 (D-024) | 2009→, published months late |
| NAP road events, roadworks, TISA | gz payloads per poll in `raw/nap/files/`; counts as series | road geometry or point | from 2026-12-18 |
| 112 interventions (SPIN) | archive: per-year tables aggregated to series; live: `raw/sos112/files/live_events.parquet` | archive: municipality only; live: rounded to about 1 km, none for medical help | archive 2005→; live from 2026-12-18 |
| Earthquakes | `raw/arso_potresi/files/events.csv`, `raw/seismic/files/*.csv` | epicentre | ARSO 30 days rolling; EMSC 1998→ |
| Lightning | `raw/lightning/files/flashes_<YYYY-MM>.csv` | flash position | satellite era |
| Grid outages | ENTSO-E outage documents inside `entsoe` tables | unit or line, no geometry | 2014→ |

## Steps

### A. Types and severity

1. Seed `event_type` from a flat file `src/soca_fm/events/event_types.csv` (`code, parent, name_en, name_sl, severity_scale`). First level: `traffic_accident`, `road_event` (children: `congestion`, `closure`, `obstacle`, `weather_condition`), `roadworks`, `intervention` (children by SPIN group: `fire`, `technical`, `natural`, `medical`, …), `earthquake`, `lightning`, `grid_outage` (`planned`, `forced`), `official_warning` (`wind`, `rain`, `snow`, `flood`, `heat`, …), `threshold_exceedance` (written by plan 11 when a hazard alert closes, so past exceedances are searchable as events).
2. Severity 0–4 per type, documented in the CSV: accidents by the police classification (material damage … fatal); earthquakes by magnitude bands; official warnings by colour (green … red); interventions by number of units; outages by MW.

### B. Importers (`src/soca_fm/events/`)

Common shape: `import_<kind>(paths) -> int` reads bronze files, builds a frame with the `event` columns and upserts on `(source_id, ext_id)` with `COPY` + `ON CONFLICT … DO UPDATE SET t_end, severity, magnitude, attrs, last_seen`. Geometry is built in SQL from lon/lat (`ST_SetSRID(ST_MakePoint(…), 4326)`), projected coordinates are transformed in SQL (`ST_Transform`), not in Python.

3. **Earthquakes**: ARSO list and EMSC list. `ext_id` = provider's event id. The same quake from both providers is two events linked by `attrs.same_as` when origin times differ by under 30 s and epicentres by under 30 km; the ARSO one is primary for Slovenia.
4. **Lightning**: one event per flash is too many for the generic table in the long run (check the row count first; if a year exceeds about 5 M, store flashes in their own hypertable `lightning_flash(ts, geom, …)` and write only storm-cell summaries as events). Decide from the measured count and record the decision.
5. **Police accidents**: one event per accident with day (time of day only as far as published), severity, municipality; coordinates transformed with the right source system per year (EPSG:3912 to 2014, EPSG:3794 from 2015, as established in D-024). Keep only the fields the heatmap keeps today (day, severity, place): no personal attributes. Snap to a road segment entity when within 50 m (port `RoadNet.nearest`; with PostGIS this is a `<->` nearest-neighbour query on the segment table).
6. **NAP events and roadworks**: parse the stored DATEX II payloads (the parser exists in `heatmap_sources._reported`; move it here). `ext_id` = situation record id; `t_start`/`t_end` from validity; update `last_seen` at every poll in which the record is present and set `t_end` to the last poll time when it disappears. `attrs`: record type, road, direction, Slovenian text.
7. **112 interventions**: archive rows have municipality only → `entity_id` of the municipality, no geometry. Live rows: rounded position as stored; **never** store the free text; no position for medical help (D-025). `access_class = 'restricted'` until the licence question with URSZR is settled. Costs go to `magnitude` only for the archive type that has them, in EUR (the tolar conversion exists).
8. **Grid outages**: from the ENTSO-E outage tables: unit or line name, start, end, unavailable MW, planned or forced. Link to `power_plant` / `power_line` entities when plan 12 has them.
9. *Moved to plan 12, step 14 (D-038).* ~~**Official warnings** (new connector, `ingest/arso_warnings.py`): ARSO publishes weather and hydrological warnings per region; *verify the current feed address and format (CAP XML is expected) before writing the parser*. Store the raw CAP file per poll (bronze), one event per (region, hazard, validity). Poll every 10–15 minutes through the ARSO gate. These are shown first wherever our own alerts are shown (PLAN.md O-5).~~

### C. Wiring

10. The loader (plan 06) gains a dispatch table `source → event importer`: a notice for `raw/sos112/files/live_events.parquet` or a NAP events payload triggers the importer for that file. For payloads saved with `save_raw` extend the notice to raw files of a listed set of feeds (plan 06 step 1 limits notices to tidy tables).
11. Backfill command: `python -m soca_fm.events backfill --kind accidents|…`.
12. API (plan 08): `GET /events` with filters; GeoJSON. *The vector tiles layer `events` with `type`, `severity`, `t_start` moved to plan 12, step 7 (D-038).*
13. *Dropped (D-038): the event heatmaps keep reading the raw files, and `heatmap_sources._reported` stays where it is.* ~~Port the event heatmaps (`earthquakes`, `lightning`, `interventions`, `accidents`) to SQL over `event` (grid with `ST_SnapToGrid` or road-segment aggregation), behind the same `/layers` endpoints. Check each against the old output on the same period.~~
14. *Moved to plan 12, step 15 (D-045).* ~~Derived series: a nightly job writes counts per type, municipality and day into `obs` as `derived` series, replacing the per-connector aggregation over time. Do not remove the existing count series; mark the new ones as the preferred source in the registry once they agree.~~

## Acceptance checks

Run on sentinel's live database on 2026-12-20 after the backfill, reading only.

- [x] Counts per year of police accidents in `event` equal the yearly sums of the existing `police:si:accidents:*` series. *All 18 years, 2009 to 2026, equal `police:si:accidents:total` exactly (from 23,113 in 2011 to 15,044 in 2020).*
- [x] 2023-08-04 (floods) and 2014-02-02 (ice storm) show the intervention peaks named in D-025. *2023-08-04: 5,793 incidents (4,561 natural disasters), the highest day of 2023, whose median day has 50. 2014-02-02: 566 (499 natural disasters), the highest day of 2014, median 36.*
- [x] Median distance of motorway accidents to the nearest motorway segment is a few metres for both coordinate eras (the D-024 check, as a test on a sample). *Accidents the police mark as on a motorway, against the 32,194 motorway segments of NAP: median 0.5 m in 2013 and 2014 (D48/GK), 0.8 m in 2015 and 2016, 1.2 m in 2024 (D96/TM); the 90th percentile is under 5 m in every year. Measured by hand on all such accidents of five years; the repository's test compares the transformation with the heatmaps' own on points, not with the motorways.*
- [x] Re-importing any file changes no row except `last_seen`. *On the live database, 2026-12-20: `events backfill --again` for outages, earthquakes, accidents, interventions and lightning, one after another (1.84 million rows, 102 files), with a fingerprint of every row without `last_seen` before and after: the same for each kind, no row new or changed. Live 112 events are left out of the comparison (their list changes every 15 minutes). NAP polls were not read again: `--again` replays them in their order and passes through earlier states, and a test checks that it ends in the same state.*
- [x] An intervention of the medical group has no geometry; no event row contains the SPIN free text (test on a fixture that includes it). *Live: 7,352 medical interventions, none with a geometry. The attributes of 112 events are counts, costs, codes and names of types, centres and municipalities; the longest text among them has 68 characters. Places of live 112 events have two decimals (about 1 km).*
- [x] `GET /events?type=earthquake&start=…` answers in under 100 ms. *Through HTTP on sentinel (port 8001, anonymous, 2026-12-20): earthquakes since 2026-06, seven different requests so that none comes from the cache: 99 ms the first, 22 ms the median, 12 ms the fastest. A thousand earthquakes since 2020 (400 kB): 7 ms median. Serious accidents of 2019: 30 ms median. The query alone takes 4 to 9 ms. The first request after a start is at the limit.*
- ~~Old and new heatmaps of the same period differ by less than 1 % of total count.~~ *Dropped with step 13 (D-038).*

## Pitfalls

- NAP records without a stable id: build `ext_id` from a hash of type, location and start time, and say so in `attrs`.
- Events that span days must not be counted once per day in the derived daily counts unless the type's rule says so (roadworks: active days; accidents: start day).
- The police files lack November and December 2025 (D-024). Record known gaps in `source.meta.gaps` so dashboards can show them instead of a false zero.
- Time zones: police and SPIN daily values are local days; events carry real instants where known, otherwise the local day's start with `attrs.time_precision = 'day'`.

## Out of scope

Event detection from series (plan 11 writes `threshold_exceedance`). Linking events to their consequences (scenarios, plan 14).
