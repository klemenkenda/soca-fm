# Current architecture

*State of the code and of both machines on 2026-12-19 (code at `f49690a`; sentinel and atena inspected over ssh the same evening). Numbers marked "measured" were taken on sentinel that day. This repository is public: no addresses, passwords or tokens in this file.*

Related: [PLAN.md](PLAN.md) (where this is going), `DEPLOYMENT.md` (on the branch `worktree-slovenia-ts-downloaders`: how to operate the machines), [docs/DECISIONS.md](docs/DECISIONS.md) (why things are as they are), [DATA-CATALOGUE.md](DATA-CATALOGUE.md) (sources).

## 1. What the system is today

A Python package, `soca_fm`, that started as the data foundation for a Slovenian time-series foundation model (SOČA-FM, see [PROPOSAL.md](PROPOSAL.md)) and has grown into the beginning of a national digital twin:

| Capability | State |
|---|---|
| Download historic data | 42 sources, 1.43 billion rows, 172,204 series, 85 GB (measured) |
| Collect live data | 24 supervised services; 4 are "current data only" feeds with a backup poller on a second machine |
| Describe the data | One flat semantic table (394 rows), per-source `series.jsonl`, provenance record per file |
| Warn | 19 threshold rows (air quality, radiation, high water), evaluated in the web server when a page asks |
| Watch the data collection | Supervisor judges feeds and runs, sends e-mail; shown on every page |
| Show | One web site, four pages: collection progress, sensor map with heatmaps, catalogue, jobs |
| Model, forecast, simulate | **Nothing.** No canonical dataset, no model code, no forecast store, no scenario engine |
| Infrastructure model | **Nothing.** Stations and road segments exist only as metadata of series |
| Users, roles, API contract | **Nothing.** Public, no login, undocumented JSON endpoints |

The code is 23.6k lines: 50 ingest modules (about 11k lines), the dashboard (about 4.5k Python, 3.3k JS/CSS/HTML), the job supervisor (1.2k), 24 test files. It was written in two days (193 commits on 2026-12-18 and 19) by several parallel coding sessions, which explains most of the inconsistency described in §8.

## 2. Machines

```
laptop ── git push ──> GitHub (public) ── git pull ──> sentinel ── https ──> public web site
                           └───────────── git pull ──> atena ─── missed polls (ssh) ──> sentinel
```

| | sentinel (`sentinel.ijs.si`) | atena (`atena.ijs.si`) |
|---|---|---|
| Role | Everything: downloads, all data, web site | Backup poller, way round ARSO blocks, watchdog of sentinel |
| OS | Windows 11 Pro (a workstation) | Ubuntu 20.04 (out of standard support), shared with other projects |
| Hardware | Xeon W-2145 8c/16t, 256 GB RAM, RTX 2080 Ti 11 GB | 16 cores, 125 GB RAM, no GPU |
| Disks | `D:` SSD 954 GB (660 free) holds code and data; `C:` SSD 1.9 TB (1 TB free); `E:` RAID-5 HDD 26.5 TB (9.8 TB free), unused by this project | one 916 GB disk, 734 GB free |
| Python | 3.12 in a `uv` venv (pandas 3.1, pyarrow 26, torch 2.11) | **system 3.8**, no root; pyproject says `>=3.10` |
| Code | `D:\Users\Klemen\soca-fm`, branch `worktree-slovenia-ts-downloaders` at `f49690a` | `~/soca-fm`, same branch at `74722bb` (several commits behind) |
| Start | Windows task "SOCA-FM supervisor" at boot and every 5 min | user crontab, `@reboot` and every 5 min |
| Other | Docker Desktop and WSL2 (Ubuntu 24.04) installed but stopped | Docker in use by other projects; `psql` present |
| Data | 85 GB raw + 19.5 GB derived copy for the web site | 9.6 MB (recent polls only) |

Planned but not in use: **e3black** (6 × RTX PRO 6000 96 GB, training; refused our ssh keys on 2026-12-19) and EuroHPC **Vega**.

Branches: both servers run `worktree-slovenia-ts-downloaders`. `main` has one commit the branch lacks (PROPOSAL update) and the branch has one `main` lacks (`DEPLOYMENT.md`). There is no CI, no release, no tag.

## 3. Layers as built

```
                    ┌────────────────────────── jobs/ (supervisor) ──────────────────────────┐
                    │ services.py: what runs and how often   alerts.py: e-mail               │
                    └───────┬───────────────────────────────────────────────┬───────────────┘
                            │ starts, watches                               │ starts
   providers ──HTTP──> ingest/<source>.py ──> data/raw/<source>/*.parquet    ▼
   (ARSO, NAP, ELES,        │  common.py       series.jsonl, files/, _polls/  dashboard/ (one process, ports 80+443)
    Copernicus, …)          │                  _empty/                        │  collect.py   inventory scan (15 min)
                            └─> data/provenance/<source>/retrievals-*.jsonl   │  series_store second copy of all data
                                                                              │  sensors.py   sites, readings, warnings
   semantics.csv, thresholds.csv (in the package) ───────────────────────────>│  catalogue.py, profile.py, heatmaps.py
                                                                              └─> static/ (plain JS, Leaflet, uPlot)
```

### 3.1 Ingest (`src/soca_fm/ingest/`)

- **Contract.** A module defines `NAME`, `DOMAIN`, `DESCRIPTION`, `AUTH`, `PROVENANCE`, `add_arguments(parser)` and `run(args)`. `cli.py` discovers modules and gives each a sub-command: `python -m soca_fm.ingest <source> …`. Every source also accepts `--repeat-minutes`.
- **Shared helpers** (`common.py`): `get_session` (retries, provenance hook), `save_frame` (tidy frame → one Parquet file, written atomically), `save_raw` (payload → `files/`), `already_done` / `mark_empty` (resume by file existence), `write_series_meta` (merge into `series.jsonl`), `tidy`, `jsonstat_frame`, date chunking, a rate limiter, secrets from the environment or `configs/secrets.env`.
- **Data model (D-003).** Tidy long: `series_id | timestamp (UTC) | value [| quality_flag]`, plus extra columns where needed (`issue_time`, `model` for forecasts; `n_pixels` for satellite statistics). `series_id` = `<source>:<…>:<variable>`. Metadata per series is a free-form JSON record in `raw/<source>/series.jsonl`.
- **Three modes**, not distinguished by the contract:
  - *bulk history*: resumable chunk loops (`bulk.py` groups them into "profiles" and "lanes");
  - *periodic*: run, fetch what is new, exit;
  - *pollers* (`nap`, `traffic --what nap`, `arso_live`): a loop that stages each poll under `_polls/` and merges a day into one file at the first poll of the next UTC day.
- **Provenance (D-021).** Every written file gets a JSON line under `data/provenance/<source>/` with the requests made (secrets redacted), SHA-256, rows, time span, git commit, host and command line. `ON_WRITE` callbacks tell the supervisor's child process about each write.
- **ARSO access** (`_arso_net.py`): a cross-process request gate, and an ssh tunnel through atena when ARSO stops answering sentinel.

### 3.2 Storage (`data/`, files only)

| Path | Content | Size (measured) |
|---|---|---|
| `raw/<source>/*.parquet` | The archive: 22.8k files, one per chunk as it arrived (per year, per station, per day, per run…) | 85 GB with payloads |
| `raw/<source>/files/` | Unparsed payloads (NetCDF, zip, gz, CSV) | part of the above; E-OBS 35 GB, published datasets 25 GB, CDS 14.6 GB |
| `raw/<source>/_polls/` | Staged polls of the live sources | small |
| `raw/<source>/series.jsonl` | Metadata; NAP's is 27 MB for 105k series | 46 MB in all |
| `provenance/` | Retrieval records | 20 MB |
| `dashboard/series_store/` | A second, sorted copy of every source for the charts | **19.5 GB** |
| `dashboard/filecache.pkl` | Pickled inventory: per file, the set of its series ids | 128 MB |
| `dashboard/profiles/`, `heatmaps/`, `tiles/` | Derived tables and caches of the web site | small |
| `dashboard/tls/`, `dashboard/acme/` | TLS private key and Let's Encrypt account key | secret |
| `jobs/` | Supervisor state (`state.json`), run records, history, alerts log | small |
| `private/` | Files that must not be published (meter-to-customer mapping) | small |
| `semantic/` | Exports of the two CSV tables | small |

There is no database. Everything that needs an index builds its own in memory or as a pickle.

**Row counts by source (measured):** ERA5-Land and floods from CDS 820 M; ARSO meteorology 198 M; Open-Meteo 82 M; CMEMS 65 M; radiation 41 M; SUNSEED meters 37 M; ECMWF forecasts 34 M; published datasets 27 M; all others below 16 M each. The live NAP feeds hold 105,016 series but only 1.2 M rows so far (two days).

### 3.3 Semantics and thresholds

- `semantics.csv` (394 rows): one row per (source, variable) with wildcards: long name, quantity, unit, setting, outdoor, kind (measured / model / forecast / satellite / derived / statistic), valid range. Applied at read time; raw data is never changed.
- `thresholds.csv` (19 rows): value, averaging period, level (limit / warning / alarm), persistence, maximum age, legal basis. Station-specific high-water levels come from the metadata (`meta:0..2`). *Since 2026-12-21 gone: its rows are rules of `src/soca_fm/rules/rules.csv` (plan 11).*
- Evaluation (`thresholds.py`) is a pure function. It is called **only** from the web server's `/api/sensors/warnings`, when somebody has the sensor page open. Nothing records a warning, nothing sends one, nothing knows when one started or ended. *Since 2026-12-21 gone with the table: the rules engine records alerts with their start and end, and the API serves them (`/api/v1/alerts`, `/api/v1/series/{id}/rules`; plan 11).*

### 3.4 Jobs (`src/soca_fm/jobs/`, D-023)

- One supervisor per machine (`python -m soca_fm.jobs run`), 15 s tick. `services.py` is the single list: 22 ingest services, the dashboard and `pull_backup`.
- Each job is a separate process started through `jobs.child`, which runs the module in-process and keeps a run record (`data/jobs/runs/<job>.json`: exit code, errors logged, writes, last write per feed). Jobs outlive the supervisor; it finds them again by pid and start time.
- Health rules: per-feed silence limits for the four critical "current data only" services, "no good run for 1.5 × period + 1 h" for the rest, crash loops, free disk under 50 GB, web site not answering, peer machine silent.
- Alerts: open / closed, e-mail on open, on close and daily while open, at most one mail per 10 min; log in `alerts.jsonl`.
- One-off downloads are resumed "lane by lane" from `bulk.py` profiles with a growing pause when a run makes no progress. On 2026-12-19, 14 of them were still open and **5 were running outside the supervisor** ("by hand"), started before it existed.
- atena runs the same supervisor with `SOCA_FM_ROLE=atena`: NAP, traffic counters and plants in parallel, ARSO only when sentinel has been silent for about 8 minutes. sentinel's `pull_backup` copies only the polls it missed.

### 3.5 Web site (`src/soca_fm/dashboard/`)

- Standard library only: `ThreadingHTTPServer`, one handler class, one `do_GET` if/elif chain, HTTP/1.0 (no keep-alive), ports 80 and 443 on `0.0.0.0`, Let's Encrypt certificate obtained and renewed by its own ACME code.
- Background threads in the same process: inventory scanner (15 min), download planner (2 min), store keeper and profile keeper (10 min, each spawning a subprocess), tile prefetch, certificate watcher.
- Endpoints (all GET, all unauthenticated, none versioned or documented): `/api/status`, `/api/progress`, `/api/history`, `/api/rescan`, `/api/jobs`, `/api/alerts`, `/api/jobs/log`, `/api/sensors/{sites,site,series,warnings,outline}`, `/api/heatmaps`, `/api/heatmaps/grid`, `/api/catalogue/{sources,source,coverage,series,browse}`, `/tiles/<map>/<z>/<x>/<y>.jpg` (a caching proxy to the GURS WMS).
- Front end: four pages of plain JavaScript without a build step; Leaflet and uPlot from a CDN; English only; polling only (20 s to 10 min).
- Heatmaps (D-024): ten layers of three kinds (density, field, lines) computed on request from raw files and kept in memory for 10 minutes.

## 4. How one reading travels today

Example: an ARSO river level, published at 12:00.

1. `arso_live --loop` fetches the page at its next 30-minute turn and writes `raw/arso_live/_polls/…parquet` (and a provenance line; the child process notes the write for the feed "hydro").
2. The dashboard's inventory scanner notices the new file at its next 15-minute scan, reads its `series_id` and `timestamp` columns in full, and adds the file with its set of series ids to `filecache.pkl`.
3. A user opens the sensor page. `/api/sensors/warnings` reads five days of data for every alerting series (full history of each from the store, plus every delta file), evaluates the thresholds and returns the list. The answer is kept for 120 s.
4. The user opens the station. `/api/sensors/series` reads the series' whole history from the store, reads every staged poll that contains it, merges, masks values outside the valid range and downsamples.
5. Within the hour the store keeper notices that the source has changed files and **rewrites the whole source** into a new store version.
6. Next UTC day the poller merges the staged polls into a day file.

Worst case from publication to a visible warning: 30 min (poll) + 15 min (scan) + 2 min (cache), and only if somebody is looking.

## 5. Measured behaviour (sentinel, 2026-12-19 evening, from localhost)

| Request | Cold | Warm |
|---|---:|---:|
| `/api/sensors/sites` (3,530 sites) | **19.7 s** | 0.07 s |
| `/api/sensors/warnings` | **7.1 s** | 0.03 s (120 s cache) |
| `/api/heatmaps/grid?id=temperature&period=now` | 2.9 s | 10 min cache |
| `/api/status` | 1.0 s | 1.0 s |
| `/api/catalogue/sources`, `/coverage` | 1.0 s | – |
| `/api/catalogue/browse`, `/source`, `/series` | 0.2–0.3 s | – |
| `/api/jobs`, `/api/alerts`, `/api/progress`, static pages | < 0.02 s | – |

- "Cold" returns after every change of any `series.jsonl`, and the pollers rewrite theirs at every poll, so the sensor page is cold many times an hour.
- The series store rebuild of `arso_meteo` (198.8 M rows) ran at 19:45 and again at 20:43, **190 s each, with a process of 15.3 GB**. It reruns whenever the source has new files, i.e. as long as the backfill runs or the poller writes.
- `series_store.log` shows a failed build (`ArrowInvalid: Casting from timestamp[ns] to timestamp[us] would lose data`), so at least one source is served from raw files only.
- The dashboard process itself holds 262 MB; 40 Python processes were running in all.

## 6. Why it is slow

In order of effect:

1. **No store that can answer "latest value" or "this series from A to B".** The archive is laid out as data arrived. The series store fixes one-series reads but has no time index inside a series: any range reads the whole history, and each call re-parses the file footer.
2. **Full rewrites instead of appends.** The store rewrites a whole source on change (190 s, 15 GB for one source). `write_series_meta` rewrites the whole `series.jsonl` on every call (27 MB for NAP every 15 min), which invalidates the sensor index, which is rebuilt inside a request with a quadratic site merge (the 19.7 s above).
3. **The inventory is the file index.** A 128 MB pickle holding a set of id strings per file is scanned linearly on every site, series and warnings request, and is at most as fresh as the 15-minute scan. The scan reads two full columns per changed file instead of the Parquet footer, and walks every directory every time.
4. **Everything in one process under one lock.** Scanner, planner, pandas work and JSON serialisation share a GIL with request handling; `State.lock` is held across a PowerShell call.
5. **Warnings are computed on demand** by re-reading days of data for every alerting series, with a Python call per value.
6. **HTTP/1.0, `Cache-Control: no-store` on everything, no compression of static files.** Every asset and every map tile is a new TLS handshake and a full download.
7. **Heatmaps read hundreds of small files** per cold request (a week of traffic = every staged poll).
8. **A second copy of the data** (19.5 GB now; it will follow the archive) just to make charts possible.

## 7. Why it is inconsistent

- **Many truths for the same fact.** Series counts and first/last dates come from four places (inventory, store manifest, profiles, `series.jsonl`) that disagree by construction. `series.jsonl` is parsed by five different functions; the variable of a series is derived by three copies of the same list with different fallbacks; quality-flag masking exists twice and valid-range handling three times.
- **Site identity differs between pages.** The catalogue and the sensor map compute site ids differently, so "open on map" silently fails for merged sites.
- **Metadata is free-form.** `series.jsonl` has no schema: field names for the same concept vary between sources (see §8), and nothing validates a record.
- **Events are forced into the series shape.** Accidents, 112 interventions, earthquakes, lightning and roadworks are stored partly as counts per period, partly as side files (`files/live_events.parquet`, zips, gz payloads) that only the heatmap code knows how to read.
- **Three words, four meanings.** Supervisor "alerts" (collection problems, level `critical`), threshold "warnings" and "alarms" (level of a value), the flag `alerts` on a threshold, and the CSV column `alert_sources`.
- **Constants are scattered.** Freshness limits live in JS (48 h, 3 d), in Python (56 h, 5 d) and in CSV; cache lifetimes are 20, 30, 60, 120, 240 and 600 s in seven caching styles.
- **Two schedulers' worth of history.** `bulk.py` profiles, `services.py`, `EXTRA_DOWNLOADS` and `COVERED_LANES` together decide what runs; `covering()` matches command strings to reconcile them, and five downloads still run outside supervision.
- **Machine time vs feed time.** Some pollers stamp with the machine clock; both machines had clock errors on 2026-12-19 (10 min and 4.4 min).
- **Naming.** The package, repository and site are called SOČA-FM (a forecasting model) while the product is turning into a digital twin. `RAW` is defined in seven modules; `PROFILES` means two different things.

## 8. Ingest layer in detail

*From a module-by-module reading of the code; file-count effects are derived from the code, not all measured.*

### 8.1 One contract, fifty dialects

| Concept | Variants in use |
|---|---|
| Start of range | `--start` (a date in most modules, a period code in eurostat), `--start-year` (5 modules), `--from-year` (2) |
| End of range | `--end`, `--end-year`, `--to-year` |
| What to fetch | `--what`, `--datasets`, `--dataset`, `--products`, `--product`, `--queries`, `--kinds`, `--feeds`, `--pages`, `--groups`, `--tables`, `--layers`, `--platforms`, `--api`, `--mode` |
| Run repeatedly | `--loop` (arso_live), `--loop-minutes` (6 modules), generic `--repeat-minutes` (plants_live depends on it), one-shot `--latest` / `--live` for the supervisor |
| Redo | `--force` in most; missing in 7 modules; `--refetch` in atena |
| "This chunk is still open, fetch it again" | Twelve separate implementations: `REFRESH_CHUNKS`, `is_open`, `refresh`, `closed`, `settled()`, `wanted_years`, `_empty_open` mtime, `_open` suffix, `_partial` suffix, `current_end`, … |
| Retry | `get_session` retries 5 times; eleven modules add their own loop on top, each with a different back-off |
| Local time → UTC | Twelve implementations with different rules for the repeated autumn hour (drop it, take summer, take winter, shift forward, or fall back to the fetch time) |
| Slug, number parsing, point-in-polygon, tag stripping | 6, 4, 2 and 2 copies |
| Progress for the dashboard | `progress()` re-implements the module's chunk naming by hand in 11 modules, returning 2 or 3 values |

### 8.2 Series identity

- The id prefix often differs from the source name and folder: `ec:` (energy_charts), `om:` (open_meteo), `power:` (nasa_power), `cds:`, `emsc:` (seismic), `spin:` (sos112), `cal:`, `eo:`, `dem:` / `nek:` (plants_live), `drsi:` (traffic), `wob:` (goriva).
- One prefix from several sources: `nap:` comes from `raw/nap` and from `raw/traffic`; `arso:` from four sources; the same river station appears as `arso:hydro:surface:<id>:…:daily`, `:hourly` and `:live`.
- Frequency is part of the id only sometimes (`:daily`, `:1h`, `:1d_mean`, `:30min`); segment order varies (station then variable in most, variable then site in `eo_sites` and `gee`).
- Ids are parsed by position in at least eight modules and in the dashboard, so the grammar cannot be changed in one place.
- Ids have drifted without migration: Koper's sea level exists under an old Slovenian column slug and under `water_level_cm`.
- The same physical station has no common identity across sources: ARSO's river gauge in the archive, in the live feed and in the 2020 crawl are three unrelated sets of series that the dashboard merges by name and distance.

### 8.3 Metadata (`series.jsonl`)

| Concept | Field names found |
|---|---|
| Station | `station_id`, `station`, `site`, `point_id`, `zone`, `sampling_point` + `station_code`, `station_pk`, `meter`, `point_key` |
| Name | `station_name`, `name`, `site_name`, `point_name`, `zone_name`, `region_name`, `label` |
| Variable | `variable`, `pollutant`, `param`, `band`, `statistic` |
| Frequency | `1D`, `1d`, `1h`, `15min`, `P10D`, `~5min`, `1-2min`, `"10min (2021→) / 30min"`, `irregular`, missing |
| Unit | `m3/s`, `µg/m3`, `°C`, `deg`, `°`, `"1"`, `bool`, `0/1`, `count`, an XML tag name, missing |
| Time meaning | `timestamp_note`, `time_label`, `timestamp_means`, or not stated |
| Quality flag values | `suspect`, `gap_filled`, `provisional`, `Provisional` / `Confirmed`, `BO1`, `C` / `E`, numeric codes, empty string, null |

- `lat` / `lon` are strings in `arso_live` and numbers elsewhere.
- `write_series_meta` reads the whole file, merges and rewrites it in place: no temporary file, no lock across processes, so a reader can see half a file and two writers can lose each other's records. It is called inside loops (per station block, per chunk, per feed poll).
- No metadata at all is written for the NAP traffic counters, the ECMWF forecasts and one imported counter.

### 8.4 Pollers

- `arso_live.compact` and `nap.compact` are near copies with **opposite rules for duplicates**: ARSO keeps the latest value (corrections win), NAP keeps the first.
- Three more merge styles: read the day file, append, rewrite (`plants_live`, `sos112 --live`); a rolling 48 h file (`radioaktivnost --latest`).
- No merging at all: NAP traffic counters (one file per poll, about 96 a day at 15 minutes, 288 if polled at the feed's 5), fuel-price snapshots, `arso_hydro --mode recent` (one file per station per run day, each with the full 30-day window, so a value is stored about 30 times).
- Poller state lives in memory (`arso_live` last-poll times, NAP's metadata and token), so a restart polls everything again.
- **Machine time as the timestamp**: Drava plants, NAP feeds without a time of their own (charging points, events, border delays), fuel snapshots, earthquake `first_seen`. NAP and the counters also substitute the fetch time when a local time is ambiguous.

### 8.5 Time conventions of daily values

Local calendar day stamped as 00:00 UTC (ARSO daily, fuel, police, 112 daily, calendar), true UTC days (earthquakes), gas day at its UTC start (ENTSOG, GIE), "local solar day" (NASA POWER). Only some sources record which.

### 8.6 Known defects

| Defect | Where |
|---|---|
| Hourly groundwater is depth below surface in cm but labelled metres above sea level | `arso_hydro.VARS["nivo"]`; the 2020 crawl importer has it right |
| Crash on 29 February | `entsog.py:108`, `today.replace(year=…)` |
| The last chunk gets a new file name every day and the old ones stay | `energy_charts`, `gee` (end date in the name); `nasa_power` and CDS points after 30 days |
| `_partial` files never removed | `ecmwf_opendata`, `modis_ornl` |
| Empty answers are neither stored nor marked, so they are asked again every run | `cdse_stats`, `open_meteo`, `sistat`, `eurostat` |
| Fuel snapshots (intraday, machine time) and history (local date) share one series id | `goriva` |
| Series depend on what earlier years contained in the same process | `sos112.aggregate` mutates module globals |
| An import error makes a source vanish from the CLI with only a warning | `cli.discover` |
| The secret redaction also removes harmless parameters containing `key`, `user`, `auth` | `common._SECRET_NAME` |
| A personal account and personal paths are defaults in the code | `_arso_net.py`, `atena.py`, `sunseed.py` |
| Changing `--vars` or `--params` does not invalidate chunks already on disk | `already_done` checks the file name only |
| A failed store build leaves a source without the fast path | `series_store.log`, timestamp cast |

### 8.7 Tests

24 files, about a minute, no credentials needed. Well covered: parsers, time corrections, provenance, thresholds, the ARSO gate, the supervisor's judging. Not covered: `write_series_meta`, `already_done`, `save_frame` atomicity, 18 modules' `run`, the web server, the series store, the inventory, and any rule that would hold all sources to one id or metadata schema.

## 9. Operational risks

The list of operational risks of the running machines is kept outside the repository, with the owner. The plans that refer to it (01, 03, 17, 18) name the items they deal with.

## 10. What is worth keeping

- **The connectors.** Fifty working downloaders with the providers' quirks written down (time zones, units, missing-value codes, quotas, blocks). This is the hard-won part.
- **Provenance per file** and the `PROVENANCE` registry with licences. Rare, and required for a system ministries will rely on.
- **The decision log.** Every odd choice has a reason on record.
- **The supervisor's behaviour**: per-feed staleness, survival of restarts, backup poller that fills only holes. The design is right; only its inputs need tidying.
- **The semantic and threshold tables as reviewable flat files** with legal bases and links.
- **The raw archive as an immutable landing zone.** Nothing below proposes changing how raw files are written.
- **The dashboard's content**: site merging rules, heatmap methods (road snapping, anomaly interpolation of temperature), naming rules. The *logic* moves; the serving code does not.
