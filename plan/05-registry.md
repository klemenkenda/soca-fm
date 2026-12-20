# 05 Registry: sources, quantities, entities, series

**Phase 1.** Depends on 04.

**Suggested model:** Opus for the importers and matching rules (many judgement calls on messy metadata); Sonnet for the mechanical parts (source and quantity import, tests, the review CLI). Have Fable review the entity-matching rules once before the first full run.

## State (2026-12-20)

**Done and deployed** (pull request #17; deployed with `e3f0980` on 2026-12-20). The job `registry` filled the live `twin` at 15:54: 170,431 series, 110,368 entities, in 26.5 s. The checks below were first run in a throw-away schema of `twin_test` and then repeated read-only on the live database; where the live numbers differ they are given as "live". One thing is left to the loader (plan 06): keys that exist only in data files, see the first check. What differs from the text below, with the reasons in D-030:

- **Merging rules** as settled on the data: within one kind of station only, between exact positions only; EEA stations by distance (their metadata has no ARSO code); the 500 m rule for stations of one name.
- **Step 11:** `series.official` is filled; `alert_sources` in `thresholds.csv` stays until plan 11 reads it.
- **Step 13:** two more entity types, `street_light` and `land_patch`.
- **Step 22:** a run is skipped per source by the size and time of `series.jsonl` and by a hash of the rules, so that an edited semantic table takes effect by itself. The call from the loader is plan 06; `series.ensure` is ready for it.
- **Pitfall "groundwater":** the quantity is `groundwater_level_rel_surface` (cm), which the semantic table already had, not a new `groundwater_depth`.
- **Also there:** `registry lock KEY [--unlock]` and `registry quantities` (writes `quantities.csv` from the semantic table).
- **Left for the owner:** the access classes (`registry/sources.py`, PLAN.md O-4) and the Slovenian names of the quantities.

## Goal

Every series that exists in `data/raw` has one row in `series`, tied to a source, a quantity and, where it is measured somewhere, an entity. One physical station is one entity, however many sources report it. The registry is the only place that answers "what is this series".

## Read first

- `src/soca_fm/semantics.py`, `semantics.csv` (matching rules, wildcards, `{placeholders}`)
- `src/soca_fm/dashboard/sensors.py`: `SensorIndex.refresh` and its helpers (site keys, merges, categories). **These are the rules to port.**
- `src/soca_fm/dashboard/catalogue.py`: `_meta_records`, naming (`semantics.distinguish`)
- `src/soca_fm/ingest/provenance.py` (how `PROVENANCE` dicts are collected)
- CURRENT_ARCHITECTURE.md §8.2, §8.3
- `tests/test_names.py`

## Deliverables

- `src/soca_fm/registry/`: `sources.py`, `quantities.py`, `entities.py`, `series.py`, `normalise.py`, `cli.py`
- `python -m soca_fm.registry sync [--source X] [--dry-run]` and `… review`
- `src/soca_fm/registry/quantities.csv`, `entity_types.csv`, `overrides.csv` (reviewable flat files, like the semantic table)
- Tests with small `series.jsonl` fixtures per source family

## Steps

### A. Sources

1. `sources.sync()`: for every ingest module with `NAME`, upsert `source` from `NAME`, `DOMAIN`, `DESCRIPTION` and its `PROVENANCE` dict (`publisher`, `landing`, `licence`, `licence_url`, `attribution`, `watch`). Keep the full dict in `meta`.
2. `access_class`: `public` when the licence is an open one and `watch` is empty; `internal` for `sunseed`, `atena` (legacy crawls with unsettled licences) and anything under `data/private`; otherwise `restricted`. Put the mapping in a table in the code with one line of reason each, and let the owner review it (PLAN.md O-4).

### B. Quantities

3. Derive the first `quantities.csv` from `semantics.csv`: one row per distinct `(quantity, unit, setting)`; `code` is a snake-case English token (`air_temperature`, `water_level`, `discharge`, `pm10`, `dose_rate`, `traffic_flow`, `electric_load`, …). Units in one spelling (see step 8). Slovenian names are filled in by hand later; leave the column.
4. Where `semantics.csv` repeats one quantity per source (`water_temp_c` under `arso_hydro`, `arso_live`, `atena`), they map to **one** quantity. Valid range on the quantity is the widest of the rows; a per-series override goes to `series.meta.valid_min/max`.
5. `semantics.csv` stays the editable mapping `(source, variable) → quantity code` : add a column `quantity_code`. `semantics.lookup` keeps working for the old dashboard.

### C. Normalising metadata (`normalise.py`)

One function `normalise(source, record) -> NormalRecord` that reads a `series.jsonl` record in any of today's dialects and returns fixed fields. Table-driven: a dict of field aliases per concept, with per-source exceptions listed explicitly.

6. Station code: first present of `station_id`, `station`, `site`, `point_id`, `zone`, `sampling_point`, `station_pk`, `meter`, `point_key`. Name: `station_name`, `name`, `site_name`, `point_name`, `zone_name`, `region_name`, `label`. Variable: `semantics.variable_of`.
7. `lat` / `lon`: accept strings; reject values outside 44–48 N, 12–18 E unless the source is in an allow-list of sources with foreign points (ENTSO-E zones, gas storage, ECMWF grid).
8. Unit: map spellings to one (`µg/m3`→`ug/m3`, `°C`→`Cel`, `deg`/`°`→`deg`, `"1"`→`1`, `count`→`{count}`); unknown spellings are kept and flagged `needs_review`.
9. Period and statistic from `freq` and friends: `1D`/`1d`→`1 day`, `P10D`→`10 days`, `15min`→`15 minutes`, `~5min`→`5 minutes`, ranges and `irregular`→NULL. Statistic from `statistic`, id suffix (`1d_mean`, `1d_max`) or the semantic row.
10. `time_label`: `local_day` for daily values of sources listed in D-004 and CURRENT_ARCHITECTURE §8.5; `period_end` where the metadata says so (ARSO hourly air quality; SUNSEED 2016–17); else `instant` or `period_start`. `time_source = 'fetch'` for the feeds listed in §8.4.
11. `kind` and `official` from the semantic row (`kind` column) and the source: official = measured by the responsible authority (`arso_*`, `eea_aq`, `radioaktivnost`, `nap` road weather, `eles*`, …). This replaces `alert_sources` in `thresholds.csv`.
12. `backend`: `forecast` for `ecmwf_opendata`, Open-Meteo previous runs, EFAS/CAMS forecasts; `lake` for `copernicus_cds`, `open_meteo` archive, `cmems`, `eobs`, `nasa_power`, `gee`, `cdse_stats`, `eo_sites`, `sistat`, `eurostat`, `published`, `modis_ornl`; `db` for the rest. One table in the code; plan 07 owns the lake list.

### D. Entities

13. `entity_types.csv`: start with `monitoring_station` (subtype in `attrs.kind`: meteo, hydro, groundwater, air_quality, radiation, sea, road_weather, citizen), `traffic_counter`, `road_segment`, `car_park`, `charging_site`, `border_crossing`, `power_plant`, `substation`, `power_line`, `gas_point`, `fuel_station`, `smart_meter`, `grid_point` (model points), `municipality`, `admin_unit`, `statistical_region`, `country`, `bidding_zone`. Plan 12 adds the infrastructure types.
14. Administrative entities first: country, 12 statistical regions (geometry from `ingest/geo.py` NUTS3), municipalities when plan 12 brings their polygons. Series with only a `region` or `zone` attach to these.
15. Stations: for each normalised record with a station code, find or create the entity through `entity_xref (scheme, code)`. `scheme` is the provider's identifier space, **not** the source: ARSO river gauges use `arso_hydro` whether they come from `arso_hydro`, `arso_live` or the 2020 crawl in `atena`.
16. Cross-provider merges, ported from `SensorIndex.refresh` with their tests: ARSO live onto ARSO archive stations; EEA sampling points onto ARSO air-quality stations (by EEA station code where the metadata has it, else by name and distance under 300 m); NIB buoy Vida = ARSO 9400; stations within 500 m with the same normalised name; DARS and DRSI road-weather stations are **not** merged. Every automatic merge writes `attrs.merged_from` and can be undone by a row in `overrides.csv` (`scheme, code, action=split|merge, target`).
17. `geom_quality`: `approximate` or `settlement` wherever the metadata has `coord_source` or `approx`; smart meters and 112 keep their coarse positions (plan 00 §4).
18. Entities are never deleted by a sync. A station that disappears from the metadata keeps its row; `valid_to` is set only by hand.

### E. Series

19. `series.sync(source)`: read `raw/<source>/series.jsonl`, normalise, upsert on `key`. Fields derived from metadata are overwritten on each sync **unless** the row has `meta.locked = true` (set by the review tool after a manual fix). The original record is stored verbatim in `meta.raw`.
20. Series found in data but not in metadata (NAP counters, ECMWF, see §8.3): the loader (plan 06) calls `series.ensure(keys, source)` which registers them with `needs_review = true`, parsing what it can from the key with a per-source pattern table (`ecmwf:<lat>_<lon>:<param>` → grid point entity and quantity).
21. `review` CLI: lists series with `needs_review`, unmatched quantities, entities without geometry, units not in the vocabulary; counts per source. Its output is the to-do list for the semantic table.
22. Schedule `registry sync` as a service every 30 min (cheap: skip sources whose `series.jsonl` mtime is unchanged) and call it for one source from the loader when it meets unknown keys.

## Acceptance checks

- [x] `SELECT count(*) FROM series` ≥ the number of distinct keys in all `series.jsonl` (172k today), and every key in a sample of 1,000 random rows of raw data resolves. *(2026-12-20 on sentinel: 167,212 distinct keys in 39 files, 167,212 rows, none missing. Of 1,000 random rows from 41 sources, 917 had a registered key; the other 83 (54 keys: ECMWF forecasts, NAP counters, one MODIS and one border-delay series) have no metadata record anywhere and were registered by `series.ensure`, as the loader will do: all 54 got an entity, 53 a quantity, all are marked for review. None left unresolved. **Live, 16:02:** 170,431 keys in 39 files, 170,432 rows (one more, registered from data by the lake), none missing. Of another 1,000 random raw rows, 951 resolve; the other 49 are ECMWF forecasts and NAP counters, which have no metadata record and are registered by the loader when it loads their files. The loader had run for minutes only, so this part closes with the backfill of plan 06.)*
- [x] Koper tide gauge, Vida buoy, one Sava gauge, Ljubljana Bežigrad (meteo and air quality) each resolve to **one** entity with series from every source that reports them. Write these five as tests against a fixture. *(On sentinel: Koper `arso_hydro:9350`, 4 archive and 2 live series; Vida `arso_hydro:9400` + `nib_buoy:vida`, 1 + 1 + 56; Čatež I `arso_hydro:3850`, 6 + 3; Ljubljana Bežigrad weather `arso_meteo:1895` + `1828` + the live code, 20 + 12; LJ Bežigrad air quality `arso_aq:E403` + `eea_station:SI0003A`, 13 + 11. In `tests/test_registry.py` as rules and against the database. Live: the same five, with the same codes and series counts.)*
- [x] Number of `monitoring_station` entities is within 5 % of the old site list's merged site count for the same categories (3,530 sites in all today); differences explained in the pull request. *(Old list, stations of the same kinds: 1,209 (hydrology 890, weather 189, air quality 45, radiation 73, citizen sensors 11, buoy 1). Registry, with a position: 1,175 (−2.8 %): weather 159, because 30 classic and automatic stations of one place are now one; hydrology 886; air quality 46. The registry also has 390 hydrological stations without a position, which the old list, made for the map, leaves out, and 279 road-weather stations, which the old list counts among 296 NAP sites. 1,844 in all. Live: the same counts per kind.)*
- [x] `needs_review` share under 2 % of series outside `sistat`, `eurostat` and `nap` segment series; the rest is listed by the review tool. *(2 of 41,409: two fuel stations whose position is 0, 0. 0.005 %. Live: 3 of 41,518, the third a MODIS series registered from data without a unit.)*
- [x] Running `sync` twice changes no row (`xmin` unchanged for a sample). *(On sentinel: the second run finds nothing changed and reads nothing (0.05 s); a third, forced one compares everything (16 s) and writes nothing; `xmin` unchanged on all 167,212 series, 107,256 entities, 42 sources, 132 quantities and 20 entity types. The first run takes 27 s. Live: a forced run with `--dry-run`, which compares everything and rolls back, found 0 sources, 0 entities and 0 series to change, in 15.8 s.)*
- [x] No series has a unit outside the vocabulary without `needs_review`. *(0; the review lists no unit outside the vocabulary. Live: 0.)*
- [x] Definition of done (plan 00 §5), the part that needs the deployment: `twin` on sentinel filled by the job `registry`, `jobs status` ok on both machines. *(2026-12-20: filled at 15:54 by the job; `jobs status` on sentinel at 16:09 shows `registry` and every other service ok; atena was checked at the deployment (docs/CHANGELOG.md) and does not run this job.)*

## Pitfalls

- Do not rename keys. Old and new ids of the same quantity (Koper `gladina_morja_[cm]` vs `water_level_cm`) become two series rows pointing to the same entity and quantity; add `meta.same_as` and let plan 06 load both.
- Hourly ARSO groundwater is depth below surface in cm mislabelled as m a.s.l. (CURRENT_ARCHITECTURE §8.6). Map it to quantity `groundwater_depth`, unit `cm`, in the registry now; the connector fix is plan 09.
- NAP has 105k series, most of them road segments. Create `road_segment` entities lazily in bulk (`COPY`), not one statement each.
- Name matching must fold case and diacritics (`č`, `š`, `ž`) and ignore suffixes such as "- reka"; reuse `_norm_name` from `arso_hydro.py` after reading both versions (they differ).
- The sync must never run inside a request or block the loader for long: batch per source, one transaction per source.

## Out of scope

Infrastructure entities and relations (plan 12). Changing connectors (plan 09). A UI for editing the registry (the flat files and `overrides.csv` are the interface for now).
