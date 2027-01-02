# SOČA-FM decision log

This log records methodological and engineering decisions for the SOČA-FM paper. Each entry gives the context, the decision, the alternatives considered and the rationale, so the methods section can be reconstructed and every choice can be revisited. Research questions (RQs) are defined separately (*to be written*); decisions that bear on a future RQ are tagged **[RQ?]**.

Format: `D-<nnn> | date | area`, followed by **Decision**, **Context**, **Alternatives**, **Rationale** and **Consequences**.

---

### D-001 | 2026-12-18 | data: scope of the corpus
- **Decision:** Prioritise hydrology, air quality and meteorology as targets. Energy, marine, mobility and socio-economic series are collected as covariates or optional targets. Satellite and reanalysis products serve as covariates and as an extended pretraining corpus.
- **Context:** PROPOSAL §2.1 and §4.1. The digital twin is environmental.
- **Alternatives:** A broad "everything Slovenian" corpus (economy, finance) for maximum diversity.
- **Rationale:** Training data should match the downstream tasks. Macro indicators are kept only as a small, cheap diversity set (SiStat, Eurostat), not as a focus.
- **Consequences:** Economic and finance sources (ECB, BSI, SBITOP) are noted but not prioritised. **[RQ?]** Does adding out-of-domain Slovenian series help or hurt?

### D-002 | 2026-12-18 | data: acquisition only through versioned scripts
- **Decision:** Every dataset is obtained by a script in `src/soca_fm/ingest/` (`python -m soca_fm.ingest <source>`). No manual downloads.
- **Context:** User requirement; reproducibility for the paper.
- **Alternatives:** Ad-hoc notebooks or manual portal downloads.
- **Rationale:** The corpus must be re-creatable from code plus credentials. The scripts are idempotent and resumable: chunk-level skip-if-exists, plus "empty" markers for closed chunks that have no data.
- **Consequences:** Data not available through an API (the ALADIN-SI archive, historical hourly DRSI traffic counts) is listed as a "request" item and enters only through a documented `manual/` folder.

### D-003 | 2026-12-18 | data: raw storage schema
- **Decision:** Raw layer is in tidy long format, `series_id | timestamp (UTC) | value [| quality_flag]`, one Parquet file per chunk. Each source also has a `series.jsonl` metadata file (unit, frequency, coordinates, station, covariate type). `series_id` = `<source>:<…>:<variable>`.
- **Context:** PROPOSAL §4.2 canonical data model.
- **Alternatives:** Wide per-station CSVs; Zarr; a database.
- **Rationale:** Long format is source-agnostic, append-friendly and maps directly onto TSFM loaders such as AutoGluon/Chronos `item_id/timestamp/target`. Parquet is compact and typed. Quality flags are kept and never used to drop rows (PROPOSAL §4.2).
- **Consequences:** Canonicalisation (resampling, aggregation rules, covariate alignment) is a separate later step, not done at ingest.

### D-004 | 2026-12-18 | data: time handling
- **Decision:** All timestamps are stored in UTC. Source-specific conventions are converted at ingest:
  - ARSO WebMet uses **fixed CET (UTC+1, no DST)**, so 1 h is subtracted. This was verified: 10-minute steps stay uniform across the DST change.
  - ARSO hydro and AQ local times are also treated as CET.
  - Daily and monthly values keep their **period-start label** (local calendar day) and are not shifted.
  - AQ hourly values from ARSO XML are labelled by the **end** of the averaging hour; this is recorded in the metadata.
- **Rationale:** Prevents silent 1–2 h misalignment between targets and covariates, which matters for 1–72 h horizons.

### D-005 | 2026-12-18 | data: known-future covariates must be as-issued forecasts
- **Decision:** Collect archived *issued* NWP and flood/AQ forecasts:
  - Open-Meteo Previous Runs (`previous_day1..7`; ECMWF IFS and ICON from 2024).
  - ECMWF open data GRIB2 on AWS (from 2023-01-18).
  - EFAS forecasts (from 2018) and CAMS Europe forecasts (from 2023-12).

  Reanalysis (ERA5/ERA5-Land, CAMS reanalysis) is labelled as a *past* covariate or an "oracle" upper bound only.
- **Context:** PROPOSAL §4.3 (leakage).
- **Alternatives:** Use ERA5 as a stand-in for forecasts.
- **Rationale:** Training on observed or reanalysed future weather overstates skill in operation.
- **Consequences:** The archived-forecast period is short (2023/2024→). This supports the two-stage training plan in PROPOSAL §4.3. **[RQ?]** How much skill comes from as-issued vs. oracle covariates?

### D-006 | 2026-12-18 | data: air-quality history from EEA, not ARSO
- **Decision:** The historical hourly and daily AQ record comes from the EEA Air Quality Download Service (Airbase 2002–2012, E1a verified 2013→, E2a current). ARSO XML is snapshotted only to bridge the most recent days.
- **Context:** ARSO's own AQ archive is available only as PDFs.
- **Rationale:** EEA holds the officially reported ARSO data in machine-readable form, with validity and verification flags.
- **Quirk recorded:** The service returns **no files for multi-year windows or `aggregationType=null`**. The script therefore queries per year and per aggregation type and de-duplicates.

### D-007 | 2026-12-18 | data: hydrology archive gap
- **Decision:** Use the ARSO validated daily archive (to 2024-12-31) and run the hourly 30-day pages regularly to build the recent record.
- **Context:** No machine source covers 2025-01 to "last 30 days".
- **Consequences:** Train/validation/test splits for hydrology must respect the gap. An ARSO data request may close it. The sub-daily hydro history before our own archive starts is unavailable.

### D-008 | 2026-12-18 | data: spatial sampling for gridded products
- **Decision:** Gridded or reanalysis products are extracted at three point sets:
  - 20 representative towns and stations (alpine, karst, coast, Pannonian);
  - the area-weighted centroids of the **12 NUTS3 statistical regions** (GISCO 2021);
  - a regular 0.25° grid clipped to the border (39 points; 0.1° gives 232).

  Zonal satellite statistics use the 12 NUTS3 polygons.
- **Alternatives:** Full grids (TB-scale); municipalities (212) everywhere.
- **Rationale:** PROPOSAL §7 says to extract points early rather than store grids. The sets cover the climatic diversity at low cost, and finer grids can be added via `--points grid:0.1`.

### D-009 | 2026-12-18 | data: Open-Meteo licence caveat
- **Decision:** Use Open-Meteo for fast research extraction (ERA5/ERA5-Land, CAMS, previous runs). Keep CDS ERA5-timeseries and ADS scripts as the licence-clean path.
- **Rationale:** The free Open-Meteo API is non-commercial. If the digital twin is deployed commercially, the CDS route (CC BY) or a paid key (`OPEN_METEO_API_KEY`) is needed.

### D-010 | 2026-12-18 | engineering: package name and layout
- **Decision:** Package `soca_fm` under `src/`, with ingest modules in `src/soca_fm/ingest/` (one module per source, auto-discovered by the CLI).
- **Context:** PROPOSAL §8 and the project name SOČA-FM.

### D-011 | 2026-12-18 | infrastructure: execution host
- **Decision:** Bulk downloads, tests and later training run on **sentinel**:
  - Hardware: Xeon W-2145, 8 cores / 16 threads; 256 GB RAM; RTX 2080 Ti 11 GB; CUDA 13.1.
  - Storage: code and data in `D:\Users\Klemen\soca-fm`, about 765 GB free.
- **Consequences:** 11 GB VRAM allows zero-shot inference and fine-tuning of small and medium TSFMs (Chronos-2 ~120M, TTM, TimesFM ~200M with care). Larger continued pretraining belongs on Vega (PROPOSAL §7).

### D-012 | 2026-12-18 | data: calendar is computed, then validated
- **Decision:** Slovenian public holidays and work-free days are computed from law (ZPDPD rules, Easter algorithm, the 2013–2016 exception for 2 January) and cross-checked against the official OPSI list.
- **Result:** 416 work-free days for 2000–2027 are identical. School holidays come from OpenHolidays (2019→, east/west winter-break split).
- **Rationale:** The calendar is a known-future covariate and must extend beyond any published list.

### D-013 | 2026-12-18 | infrastructure: GPU characterisation on sentinel
- **Measured** with `scripts/gpu_check.py --chronos`:
  - Software: torch 2.11.0+cu128, cuDNN 9.19.
  - Device: RTX 2080 Ti, compute capability 7.5, 11 GB, 68 SMs.
  - Matmul (8192²): **9.0 TFLOPS FP32** and **43.6 TFLOPS FP16** (tensor cores).
  - Chronos-2 zero-shot: 64 hourly series, horizon 48, 3 quantiles in **0.67 s**.
- **Finding:** the Windows driver has *CUDA system-memory fallback* enabled. Allocations of 213 GB "succeeded" on the 11 GB card, spilling into host RAM.
- **Decision:** Use **FP16 autocast**, not bf16; Turing has no native bf16 even though torch reports `bf16_supported`. Keep per-run memory within physical VRAM by monitoring peak allocation, or disable "CUDA – Sysmem Fallback Policy" in the NVIDIA Control Panel for benchmark runs.
- **Rationale:** Silent spill-over makes throughput numbers irreproducible and would distort the latency and cost metrics in SI-Bench (PROPOSAL §6).

### D-014 | 2026-12-18 | data: Open-Meteo request budget
- **Context:** The free tier allows about 600/min, 5k/h and 10k/day weighted calls. Weight ≈ locations × ⌈variables/10⌉ × ⌈days/14⌉. The first plan needed about 155k calls for previous runs alone: 32 points × 2 models × 7 variables × 8 lead days. It exhausted the hourly quota within minutes.
- **Decision:**
  - **Previous runs:** ECMWF IFS 0.25° only, 4 variables (T2m, precipitation, 10 m wind, shortwave radiation), lead days {1,2,3,5,7}.
  - **ERA5-Land archive:** 10 core variables (weight 1).
  - **Quota handling:** 429 responses make the downloader wait for the quota reset and continue. It does not abort.
- **Rationale:**
  - Leads 1–3 cover the 1–72 h AQ and hydro horizons; leads 5–7 cover the 10-day meteo horizon (PROPOSAL §2.1).
  - ICON-EU duplicates information at lower skill and only runs to day 3–5.
  - Bulk ERA5 belongs on the CDS route (D-009) once a CDS key is available.
- **Consequences:** Open-Meteo collection spans several days. It is resumable at chunk level.

### D-015 | 2026-12-18 | data: published research datasets
- **Decision:** Add a `published` source for Zenodo and PANGAEA records with Slovenian time series. Downloads are md5-verified where the repository provides checksums. Per-dataset converters write the tidy schema.
- **Core set:**
  - groundwater levels at 53 Ljubljana piezometers (2015–2026);
  - SLOCLIM v2 (daily 500 m P/Tmax/Tmin, 1950–2024), extracted at the standard point sets;
  - Ljubljana building energy and a 900 kW PV plant;
  - STREAM transformer loads (15 min);
  - a household load;
  - Telraam traffic for Ljubljana and Nova Gorica;
  - hydropower inflow *scenarios*, kept separate as projections, not observations;
  - Land Patch Samples (Šircelj, Kenda, Koprivec 2020; S2 temporal *features*, so evaluation labels rather than sequences).
- **Excluded or optional:** CC-BY-NC data (Ashcroft rescued observations); the eo-learn EOPatches, which have no stated licence and total 375 GB.
- **Data-quality note:** Telraam local timestamps in ISO format were initially parsed day-first. That silently dropped about 60% of the Ljubljana rows (34.6k vs. 85.6k), and it was fixed. Converters now detect ISO formats explicitly.

### D-016 | 2026-12-18 | data: NWP forecasts stored cropped, in issue-time schema
- **Context:** Global IFS fields cost ~0.7 MB each, which is ~100 MB per run and ~150 GB for 2023→2026 at 00z. Only Slovenia ±0.5° is needed.
- **Decision:** Decode each GRIB2 message at download time and keep the 0.25° (0.4° before 2024-02) cells in 45–47.3 N, 13–17 E. Rows are stored as `series_id = ecmwf:<lat>_<lon>:<param>`, `timestamp = valid time`, `value`, `issue_time`, `model`. The model layout is detected per run, because the bucket moved from `0p4-beta` to `ifs/0p25`. Raw GRIB is kept only with `--keep-grib`.
- **Consequences:**
  - ~40 kB per run.
  - The resolution change in 2024 is a known discontinuity, recorded per row in `model`. [RQ?: does the model need resolution-invariant NWP covariates?]
  - Point and catchment aggregation happens later, in the dataset layer.

### D-017 | 2026-12-18 | data: additional sources added overnight
- **E-OBS v34** (0.1°, daily 1950–2025): complements SLOCLIM (P/T only) with RH, pressure, wind and radiation. It is extracted at the standard point sets. Licence is research/non-commercial, flagged per series.
- **Police traffic accidents** (2009→): aggregated to daily counts nationally, per severity and per administrative unit (58 units, explicit zeros). These are a mobility/socio target candidate and a weather-impact signal.
- **S5P 1 km grid** (published): turned out to be *annual* means per cell (2019–2024). It is kept raw as a static/annual covariate and not converted to series.

## D-018: Archiving NAP live road data (2026-12-18)

**Context.** NAP (nap.si) publishes only the current state of each road-data feed; there is no history. Permission for 34 datasets was granted on 2026-12-18 (valid until 2029-12-18).

**Decision.** A poller (`python -m soca_fm.ingest nap --loop-minutes 15`) fetches 15 dynamic feeds every 15 minutes and parses them into the tidy schema:
- road weather (DARS, DRSI-1, DRSI-2), wind, motorway travel times, FCD segment travel times: one series per station or segment and quantity, at the measurement time reported by the feed;
- public and truck parking: vacant spaces, vehicles, occupancy per facility;
- EV charging (Prometej): number of charging points per status, per site and nationally, at poll time;
- events, TISA events, roadworks: number of active situation records per type, nationally, at poll time;
- border delays: numeric properties per crossing (the feed is empty in December).

Only DATEX II v3.3 versions are parsed; the v2.3 duplicates and the large counters DATEX feed (32 MB/poll, same data as the GeoJSON counters archived by `traffic --what nap`) are not polled. FCD keeps only travel time (free-flow time is static and stored in metadata; delay is derivable). Timestamps without an offset (FCD) are read as Europe/Ljubljana.

Each poll is staged as one small table per feed; at the first poll of a new UTC day the previous day is merged into `<feed>_<YYYYMMDD>.parquet` and repeated measurements (same series and timestamp seen in several polls) are dropped. A gzip copy of the raw payload is kept for the small feeds (weather, wind, parking, events, roadworks, border delays, TMP; VMS hourly), so categorical content (road-surface state, event descriptions, VMS texts) can be parsed later. Expected size is roughly 100 MB/day.

**Consequences.** The archive starts on 2026-12-18, so these series are short for pre-training; they matter mainly for evaluation and as covariates in the most recent period. Stations reporting stale readings (some road-weather stations last updated weeks ago) appear with their own measurement time, not the poll time. [RQ?] Does a short, dense, recent multi-sensor archive help a foundation model more than long, sparse series?

## D-019: Earth Engine for MODIS, Sentinel-1 and Sentinel-5P (2026-12-18)

**Context.** ORNL DAAC refused our MODIS requests (host limit of 10 concurrent requests, then HTTP 400 even at 3 workers), and the free CDSE Statistical API quota ran out after Sentinel-2 NDVI.

**Decision.** Zonal statistics are computed in Google Earth Engine (`python -m soca_fm.ingest gee`) under the Cloud project already used by the wheat-detector work:
- MODIS (MOD13Q1 NDVI/EVI, MOD11A1 day/night LST, MCD15A3H LAI/FPAR, MOD16A2GF ET/PET, MOD17A2H GPP, MOD10A1 snow cover) for the 12 NUTS3 regions and the 20 representative towns. A town is a buffer of 1.5 native pixels, so a pixel centre always falls inside.
- Sentinel-1 GRD (IW mode, VV and VH in dB) per region, separately for ascending and descending passes, since backscatter depends on viewing geometry.
- Sentinel-5P OFFL L3 (NO₂, CO, O₃, SO₂, HCHO, aerosol index) per region.

Each image is reduced to the mean and the number of valid pixels per zone, at native resolution (S1 at 100 m). Several images on the same day and zone (overlapping orbits) are merged into a pixel-weighted daily mean. The valid-pixel count is kept in `n_pixels`, never used to drop rows. Values are in physical units (scale factors applied; LST in °C).

**Consequences.** The Sentinel-1 series from Earth Engine (terrain-corrected, dB) differ from the CDSE Statistical API product, and Sentinel-2 NDVI stays from CDSE. The two sources are not mixed within a series: series ids are prefixed `gee:` and `cdse:`. LAI, ET and GPP have no values over built-up areas, water and bare rock, so 3 of the 32 zones (likely Koper, Ljubljana centre, Kredarica) are empty for those products.

## D-020: Marine in-situ sensors from ARSO and NIB (2026-12-18)

**Context.** Besides the Koper tide gauge, ARSO's hydro pages carry two buoys, 9400 "OB Piran (NIB)" and 9410 Debeli Rtič, which are missing from the hidarhiv menus and so were never fetched. ARSO keeps only the last 30 days of them. Station 9400 is NIB's buoy Vida, whose own web app exports the full record since 2008 at 30-min resolution, with more variables than ARSO shows: bottom temperature, salinity, a current profile, oxygen, PAR and meteorology.

**Decision.**
- New source `nib_buoy`. It downloads one Excel export per variable group and year (scalar groups sea, waves, oxygen, wind, air; vector group with wind and wave direction and currents at 2–22 m) and stores tidy series `nib:buoy:vida:<variable>:30min`. NIB timestamps are local time (Europe/Ljubljana with DST): they match ARSO's CET copy at lag 0 in December, and the PAR daylight centre moves from 12.3 h to 13.5 h between December and June. The repeated autumn hour is ambiguous and dropped. Values outside physical ranges, such as the 655.35 wave-direction sentinel and 500 cm/s current spikes, are kept with `quality_flag="suspect"`.
- `arso_hydro --mode recent` adds the two buoys from a fixed list (they have no validated archive). Recent-page sea columns map to the archive's variable names, so Koper's daily and hourly series share `water_level_cm` and `water_temp_c`. "-" cells now become missing values.
- `arso_live` also keeps the buoy's wave height and direction; wave direction is published only in that feed.
- www.nib.si does not send its intermediate certificate. Instead of disabling verification, the intermediate is fetched from the certificate's AIA URL and appended to a cached copy of the certifi bundle.

**Consequences.** Vida gives a 2008→ sub-daily marine target and covariate set next to the Koper tide gauge (1957→) and the gridded CMEMS products. ARSO's buoy series (`arso:hydro:surface:9400:*`) duplicate part of Vida at hourly resolution; prefer `nib_buoy` for training. Earlier recent-mode files for Koper used the ids `…:9350:gladina_morja:hourly` and `…:9350:temperatura_morja:hourly`; they are the same quantities as `water_level_cm` and `water_temp_c`. NIB publishes the data openly but states no licence, so they are treated as research use with attribution. [RQ?] Do in-situ buoy profiles improve sea-level and sea-temperature forecasts over CMEMS reanalysis covariates alone?

## Semantic layer (2026-12-18)

- **One flat table**, `src/soca_fm/semantics.csv`, one row per (source, variable), with `*` wildcards and a catch-all row last. Columns:
  - `long_name`, `quantity`, `unit` (the unit the values are stored in), `setting` (air, surface water, ground water, sea, soil, snow, road surface, land surface, atmosphere column, traffic, power grid, market, building, socio-economic, calendar);
  - `outdoor` (yes / no / empty when it is not a physical sensor), `kind` (measured / model / forecast / satellite / derived / statistic);
  - `valid_min`/`valid_max`, the physically plausible range for Slovenia, for example air temperature −50…50 °C (the national record is 40.8 °C).
  - We chose a flat table over an ontology (e.g. SOSA/SSN) so that domain experts can review and edit it in a spreadsheet, and it joins directly onto `series.jsonl`.
- **Raw data stays untouched.** Values outside the range are treated as errors (missing-value codes −999/9999, placeholder prices of 0.001, typos) only when read: hidden and counted in the sensor explorer, and to be masked in training. `python -m soca_fm.semantics --export` writes `data/semantic/series_semantics.parquet` (series_id → semantic columns).
- **Ranges allow known noise:** small negative gas concentrations (to −5 µg/m³) are instrument noise near zero, and tiny ERA5 negatives are numerical; neither is an error.
- First check (store, 2026-12-18): 120,158 series described, all except `eles` (7). Largest share outside the range: EEA −9999/9999 codes, ARSO −999/999 in wind, humidity and pressure, and the hourly ARSO groundwater series. The last carry negative values under `gw_level_m_asl`, probably depth below the surface; this is a downloader issue to fix.

### Warning and alarm thresholds (2026-12-19)

- **Second flat table**, `src/soca_fm/thresholds.csv`, read by `thresholds.py`: value, averaging period, level (limit / warning / alarm), how many periods in a row, legal basis and link. Export: `data/semantic/thresholds.parquet`.
- **Air:** Directive (EU) 2024/2881, Annex I (information threshold = warning, alert threshold = alarm; limits and the ozone target are only drawn). Numbers read from the adopted text (PE-CONS 88/1/24 REV 1). Transposition was due 2026-12-11. We found no amended Slovenian decree; the decree of 2011 has a higher NO2 alarm (400 instead of 200 µg/m³) and no PM alarm. ARSO already warns at 50 µg/m³ PM2.5 (press, December 2026).
- **Radiation:** 250 and 500 nSv/h, the `WarningThreshold` and `AlarmThreshold` that URSJV's site returns for all 73 dose-rate meters. Operational levels, not limits in law. URSJV's network alarm needs three stations at once; we mark single stations. `radioaktivnost --latest` reads all stations in one request every 30 minutes; the daily run stays the archive.
- **Rivers, lakes, sea:** the three high-water thresholds ARSO publishes per station for its leading quantity, stored as `high_water` in `series.jsonl`. Showing the first two as warning and the third as alarm is our choice, not ARSO's.
- **A value is compared only with thresholds of its own averaging period.** Hourly PM is judged by the mean of its last 24 h (at least 18 hours), an approximation of the calendar-day mean in the law. The directive's condition on the area a station represents (100 km²) is not checked.
- **Only official measurements raise warnings**, and only recent ones (hydro 6 h, hourly air 12 h, daily air 56 h, radiation 6 h). Models and citizen sensors just show the lines.

## D-021: Provenance of every source and every file (2026-12-19)

**Context.** Sources were described in this log, in DATA-CATALOGUE.md and in module docstrings, but nothing recorded when a file was fetched, with which request, by which code, or which version of a published dataset it is. The metadata of the published datasets went to `raw/published/datasets.jsonl`, which parallel lanes overwrote: on sentinel 3 of 15 records survived. The licence summary was loose (e.g. "Copernicus: CC BY 4.0", while CMEMS and the CEMS flood products have their own licences).

**Decision.**
- **Registry.** Every source module has a `PROVENANCE` dict: `publisher`, `landing`, `endpoints`, `docs`, `licence` and `licence_url` (the page that states it), `attribution` (text to print), `citations` and `products` (with DOIs), `notes`, `watch` (licence conditions to settle before redistribution or commercial use) and `checked` (date the links and licence were last checked). A test fails for a source without the required fields.
- **Automatic retrieval records.** `get_session()` hooks every HTTP response. `save_frame`, `save_raw` and `mark_empty` append one JSON line per file to `data/provenance/<source>/retrievals-<date>-<host>-<pid>.jsonl`: UTC time; the requests made since the previous record (method, URL, status, time, JSON/form body, repeats counted); SHA-256, bytes, rows, series, first and last timestamp; git commit (and whether the tree was dirty), host and command line. Clients outside `requests` (cdsapi, copernicusmarine, earthengine) report their request with `note_request`. Files written directly call `record_retrieval`.
- **No secrets in records.** Credentials in URLs, and query values or body fields named like token, key, secret, password, signature, session, user or email, become `REDACTED`. Bodies of token and login endpoints are never kept.
- **Outside `raw/`.** Records live in `data/provenance/`, so the dashboard, the inventory and the readers are unaffected, and recording never rewrites data.
- **Published datasets.** One record per dataset, `provenance/published/records/<key>.json`: DOI, concept DOI, version, publication date, creators, repository licence, formatted citation, and each file with the repository MD5, the local MD5 check and the retrieval time. `published` writes it atomically, and `provenance --published` refreshes it and flags newer Zenodo versions. This replaces `raw/published/datasets.jsonl`.
- **Backfill.** Files written by code that predates this decision (everything downloaded on sentinel from 2026-12-18 02:23 CET until the D-021 code is deployed there) are recorded from the files themselves: per file, creation and last-modification time (UTC), size, SHA-256 and MD5, marked *reconstructed*. Their exact requests cannot be recovered beyond the module code at the time and the logs in `data/logs`.
- **Report.** `python -m soca_fm.ingest provenance --backfill --published --check-links --report` writes `docs/PROVENANCE.md` (summary, licence watch list, sources, published datasets, link check). Regenerate it after every download campaign; never edit it by hand.
- **Rule for every new source:** fill in `PROVENANCE` (all required fields, links checked that day). Download through `get_session` and `save_frame`/`save_raw`, or call `record_retrieval`/`note_request`. Regenerate the report.

**Consequences.** Every file in the corpus can be traced to a publisher, a licence, a citation and a retrieval time. Files from 2026-12-19 on can also be traced to the exact request and code version. The audit surfaced these licence conditions:
- **Non-commercial only:** E-OBS (ECA&D policy) and the free Open-Meteo API.
- **Share-alike:** OpenHolidays (ODbL).
- **Permission needed to redistribute:** ENTSO-E data outside its free re-use list, and JAO data.
- **No licence stated:** ELES, Borzen, NIB, DEM, goriva.si and the NAP feeds.

None of these blocks research use, but each must be settled before the corpus, or a model trained on it, is published or used commercially.

## D-022: Elektro Primorska load data from SUNSEED (2026-12-19)

**Decision.** Import both load data sets found in the SUNSEED (EU FP7 619437) archive on sentinel with `sunseed`, plus the Dark Sky weather for Nova Gorica. Elektro Primorska owns the load data (stated by K. Kenda). All of it is public on the dashboard (approved by K. Kenda). No documentation came with the files. The site and unit of the older set come from an unpublished 2017 paper draft found later; the other points were derived from the data.

| | Smart meters 2016–2017 | Load 2011–2015 |
|---|---|---|
| Content | 419 meters: energy, some with reactive energy, voltage, current | 26 distinct meters (30 columns, 4 copies) |
| Period | 2016-04-06 → 2017-04-05 | 2011-02-08 → 2015-02-01 |
| Resolution | 15 min (392 meters), 1 h (27) | 15 min |
| Place | Koper 228, Kromberk / Nova Gorica 80, Razdrto 70, not given 41 | Kromberk test field: industrial zone fed by the 110/20 kV substation Gorica |
| Unit | Wh per interval | kW |
| Clock in the file | UTC, end of interval | CET all year (UTC+1), start or end unknown |
| Most likely origin | SUNSEED field trial | Historical data of the SUNSEED test field Kromberk |

- **Origin (inferred).** SUNSEED started in 2014-02; its end is given as 2017-01-31 (CORDIS) or August 2017 (Kažič, Kenda, Mladenić, KDD 2018), so the 2016–2017 data falls in its last phase. The project plan lists a "Feeder Meblo" with about 70 measurement points and about 900 points in all, so the 419 are probably part of the trial. The KDD paper reports 750 smart-meter nodes in the testbed. The older data comes from the feature table of the "Sunseed Learning Curves" notebook (Sensors 2019 paper); that paper gives no place, owner or dates.
- **Units and clock, 2016–2017.** Energy divided by three-phase V·I is 0.25 for directly connected meters, i.e. Wh per 15 min. Solar generation is centred on 11.2 UTC. Voltage and current are kept as read at the meter (secondary side of instrument transformers where present).
- **Place and unit, 2011–2015.** The draft `Draft_2017_12_08.KK.docx` (Dropbox, "Energy forecast") describes the data: Elektro Primorska, test field Kromberk, 50 nodes, about 20 smart meters of industrial consumers, the other nodes calculated along the grid, 2011-01-01 → 2015-02-19. It gives statistics for four named meters, and ours are equal for 2013-01-07 → 2013-01-20 (means 524.98, 107.44, 11.89, 1.56), so it is the same data. Its table gives kW, one figure labels the same numbers kWh. kW is supported by the load level: the feeder averages 632 in 2014, the 2016–2017 Kromberk meters about 670 kW together. The draft does not link points on its map to meter numbers, so all meters share one position.
- **Independent evidence for the place.** The weather columns match ARSO Bilje (mean difference of daily extremes 0.25–0.30 °C; next station ≥ 1.4 °C). Load drops on Slovenian-only holidays but not on Italian ones.
- **Clock, 2011–2015.** Load profiles jump by one hour at every clock change while the weather columns do not, and they run 60 min ahead of similar 2016–2017 meters in UTC. Hence loads are CET without summer time and the weather columns are local time.
- **Structure and gaps, 2011–2015.** Seven meters are sums of others (one only within 0.2 %), stored in the metadata as `sum_of`; use either parents or children, not both, when adding up. Leading zeros are dropped. Zero runs of 30 days or more are flagged `suspect`; several meters share one from 2011-10-22 to 2012-01-25, which also lowers their sums. The table has no empty cells, so shorter gaps may have been filled. The total roughly triples from 2012 to 2013, partly because more meters report. Weather, lag and rolling columns are not imported.
- **Same zone, no meter-to-meter link.** Both sets cover Kromberk, but the older numbers occur in none of the 419 node names, and weekly profiles give no clear match.
- **Weather.** Dark Sky values are interpolated from stations; daily maxima are 2.6 °C below ARSO Bilje (r = 0.993), so ARSO is preferred.
- **Privacy.** Original node names contain customer names and meter serials, so series carry a neutral number, the transformer station or area, and the type of connection. The mappings stay in `data/private/` on sentinel. Positions are settlement-level and marked approximate.

**Open.** Terms for redistribution (Elektro Primorska). Positions of the single meters: SUNSEED deliverable D4.2.1 "Smart grid forecasting algorithms and mechanisms description" (Kažič et al., JSI, 2015; COBISS 29471015) may have them; the project website is offline and no copy was found in Dropbox.

## D-023: One scheduler for all data collection, with a backup on a second machine (2026-12-19)

**Decision.** All live services, unfinished downloads and the web site run under one supervisor (`python -m soca_fm.jobs`, package `src/soca_fm/jobs`). `services.py` is the only list of what runs and how often. No loop is started by hand any more.

- **Start and recovery.** The Windows task "SOCA-FM supervisor" starts it at boot without a login and again within 5 minutes if it stops. Jobs are separate processes: they survive a restart of the supervisor, which finds them again by process id and start time.
- **Periodic sources** (e.g. ELES, Borzen, ENTSO-E) are started when due and end after one run; a failed run is repeated after 5, 15 and then 60 minutes. Pollers with a state in memory (NAP, ARSO) stay running and are restarted when they end.
- **One-off downloads** resume lane by lane until their plan is complete. After a run without progress the pause grows from 1 to 72 h (quotas, outages).
- **What counts as a problem.** For the sources that publish only current data (NAP, traffic counters, plants, ARSO live) every feed has its own limit on the time since its last file, so one silent feed is noticed although the poller runs. Others are judged by their last successful run.
- **Alerts.** E-mail when a critical problem opens, is solved, and once a day while open; the web site shows them on every page and lists all jobs at `/jobs/`.
- **Backup.** atena polls NAP, the traffic counters and the plants in parallel, and ARSO only when sentinel has been silent for about 8 minutes (ARSO blocks machines that ask too often). atena also sends the alert when sentinel is down.

**Consequence for the data.** Polls from atena enter the archive only inside holes of sentinel's own polls (longer than 1.6 periods), so the sampling interval stays the same. They carry a provenance record with `kind: imported` and `imported_from: atena.ijs.si`.

**Alternatives.** One Windows task per source (no view of feeds, no shared queue for downloads); a workflow system such as Airflow or Prefect (a server and database to maintain for about 20 jobs).

**Tested on 2026-12-19.** Killed poller: back after 7 s. Supervisor, pollers and web site killed: all back after 133 s, started by the Windows task alone. *(2026-12-21: sentinel rebooted without warning; all services were started 54 s after Windows.)*

## D-025: Emergency interventions from the 112 system SPIN (2026-12-19)

**Decision.** `sos112` imports the public intervention report of SPIN (URSZR, spin3.sos112.si), which goes back to 2005, and polls the live list of the public map every 15 minutes.

- **Two measures.** An *incident* is a distinct start time, type and municipality; an *intervention* is one unit at one place. Both are kept because storms distort each of them: many damaged places share one entered time (incidents too low), and the report lists every unit at every place (interventions, people and costs too high).
- **Check.** Incidents per year are 94–111 % of the event count SPIN publishes itself in most years, 124–130 % in 2014, 2020, 2024 and 2026, and 259 % in 2023. SPIN counts a whole storm or flood as one event. The largest disasters fall on the right days (ice storm 2014-02-02, floods 2023-08-04).
- **Delay.** Units report late. The last 2 days are left out, the last 30 days are flagged `provisional` and fetched again every 6 hours. The live list fills the gap as separate series, because it has fewer types.
- **Costs** before 2007 are in tolars (median 45,000 in December 2006, 260 in January 2007) and are converted at 239.64 SIT/EUR.
- **Privacy.** The live list has a text per incident that can be about identifiable people. It is not stored; places are rounded to about 1 km and left out for help to ill people.

**Open.** SPIN states no licence and is not listed on OPSI: confirm with URSZR before redistributing the data.

## D-024: Heatmaps on the sensor map (2026-12-19)

**Decision.** Event and road heatmaps of the sensor map can be shown together, each in its own colour; where roads coincide, the lower layer is drawn as a wider band. Of the maps that colour the whole country (`field`) only one is shown at a time, because two colour scales on top of each other cannot be read. `dashboard/heatmaps.py` is the only list; the page draws whatever it contains. Three kinds: `density` (events, summed), `field` (a value everywhere, never summed) and `lines` (a value per stretch of road).

- **Slow traffic.** The NAP vehicle data lists only stretches that take at least twice the free-flow time. "Now" shows the speed there; "24 h" and "Week" show how often a stretch was listed. Stretches listed in 75 % of the checks or more are left out, because their free-flow time must be wrong.
- **Accidents.** Police files since 2009, one count per accident; only day, severity and place are kept. Each accident is put on the nearest road of NAP's vehicle-data network if one is within 50 m, and the counts are spread only along connected roads (about 150 m, serious ones 300 m), as accidents per km and year. A quarter of the accidents is not shown: car parks, streets missing from that network, no position. November and December 2025 are missing in the police file.
- **Accidents of the last 24 h and week.** The police publish months later, so these two periods show the accidents that road operators announce on NAP (`Accident` records of the events feed, polled every 15 min since 2026-12-18), one mark each on the nearest road, coloured by age. They are mostly on motorways and main roads and carry no severity, so they are not comparable with the police counts and there is no such view for serious accidents. The 112 live list (SPIN) is not used: its places are kept only to about 1 km, too coarse to put on a road, and it repeats part of the NAP accidents.
- **112 interventions.** From the live list of SPIN (places to about 1 km, none for help to ill people), kept since 2026-12-18. The SPIN archive has only the municipality, so there are no longer periods yet.
- **Grid of the police files.** Coordinates are D48/GK up to the 2014 file and D96/TM from 2015, which the files do not say. Evidence: accidents on motorways lie 2–3 m (median) from the motorway this way and some 170–200 m from the nearest road the other way round. The first version read all years as D48, so accidents from 2015 on were drawn about 600 m off.
- **Air temperature.** Station differences from the monthly normal (SLOCLIM 1991–2020) are interpolated and added back to the normal, so height is taken into account. Stations more than 7 °C off their neighbours are dropped.
- **PM10.** Shown only within 10 km of a station; 22 stations do not support a map of the whole country.
- **Climate.** Precipitation and temperature for three periods share one colour scale, so they can be compared.

**One-off inputs.** `python -m soca_fm.dashboard.climate_grids` and `python -m soca_fm.dashboard.road_segments <file>` write to `data/dashboard/heatmaps/`. Heatmaps whose input is missing are not offered.

## D-026: Legacy IJS crawls on atena, 2014 and 2019–2020 (2026-12-19)

**Context.** atena.ijs.si keeps raw crawls of public Slovenian feeds made by two IJS projects, NRG4CAST (EU FP7 600074) and iot-rapids. The feeds themselves publish no history, so for these periods the copies are the only record we know of.

**Decision.** Import them with one module, `atena`. Extraction runs on atena, read-only over ssh; the de-duplicated zips are kept under `raw/atena/files/extract/`, so the build can be repeated without atena (`--offline`).

| Product | Content | Period | Resolution |
|---|---|---|---|
| `goriva` | goriva.si price changes, 535 station rows → 526 stations; merged into `goriva` | 2019-01-29 → 2020-09-16 | daily |
| `counters2020` | road counters: flow, speed, gap per lane | 2020-06-22 → 2020-08-21 | 5 min |
| `bundle2014` | road counters (+ occupancy), bora wind, Bicikelj, LPT car parks; raw: traffic events, radar images | 2014-01-01 → 2014-10-16 | 2–5 min |
| `arso2020` | ARSO river and groundwater pages | 2020-05-23 → 2020-09-16 | 30 min / 1 h |
| `miren` | 18 street lamps; Kromberk counter after the bundle ends | 2014-04-07 → 2014-11-16 | 6 min |

- **Fuel prices.** The old table has no station ids, so stations are matched on postcode, street and name, only against stations that existed by October 2020. Prices already in force when the crawl began start on its first day. The days between this crawl and the git-scraper (2020-09-17 → 09-30) carry the last price, flagged `gap_filled`. The crawl sees a station only once its price changes, so the national median of each fuel starts when 80 % of its usual number of stations is present.
- **Counters.** Lane ids equal the live NAP ids (`nap:counter:<lane>`, stored as `nap_series_id`). They stay separate series because the periods do not touch. Flow is the 5-minute count × 12. The status code (0–6) is undocumented and stored as `quality_flag`.
- **Clocks.** Feed epochs are UTC, with one exception: the 2014 DRSC counter feed subtracted the local offset twice, so its epochs are 1 h early in winter and 2 h early in summer. Each snapshot also carries its local time, which gives the correction exactly. ARSO pages are CET all year, labelled UTC by the crawler: shifted by −1 h. The Miren logs are in Ljubljana local time: the lamps switch at local dusk and dawn, and the Kromberk counter matches the corrected 2014 counter data with r = 0.9995.
- **Units inferred from the data.** Bora wind is km/h: the February 2014 peaks reach 112, not plausible in m/s. The car-park field counts free spaces (high at night, lowest at midday). The lamp value labelled kWh behaves as power in W.
- **Bicikelj: two crawlers, one faulty.** In January, September and October 2014 a second crawler wrote to the same files. Its station number is only a list position, and in autumn its `updated` time is 2 h early. Its stations are identified by name (all 36 match), its time is taken from the `timestamp` field, and it is used only where the main crawler has no reading within 10 min.
- **ARSO 2020 stays separate from `arso_hydro`**, because it holds unchecked live values. File names are matched to ARSO station codes with a table shipped in the code (`assets/arso_amp2020_stations.csv`), since ARSO blocks sentinel. Check against the ARSO archive: daily means have a median r ≥ 0.998 for level, discharge and temperature. Groundwater is the depth relative to the surface in cm, not m a.s.l.
- **Miren lamps: approximate position.** The platform's coordinates (one pair per lamp) lie near Solkan, about 8 km north of Miren. The user says the lamps were in Miren, so all 18 share one approximate position there (45.8954, 13.6081; `coord_source` = "approximate (settlement)"). The original values are kept as `source_lat` / `source_lon`.
- **Left out.** The SUNSEED meters and weather on atena are the same data as `sunseed` (D-022).

**Status.** In the live corpus: `miren` (2026-12-19) and `arso2020` (2026-12-21: 676 series, 3.26 M values; in the registry its series belong to ARSO's gauges and wells by ARSO's code, scheme `arso_hydro`, the four wells without a code to scheme `atena_amp`). The other products wait in a scratch folder on sentinel.

**Open.** The meaning of the counter status code. The ARSO code of four groundwater wells, which keep `amp-<name>` ids. Licences: goriva.si, the PIC/DRSC/DARS feeds, Bicikelj and LPT state none, so ask before redistributing.

## D-027: The database runs in Docker on sentinel, its data in a Docker volume (2026-12-20)

**Context.** Plan 04 asked for PostgreSQL as a native Windows service on sentinel, because Docker Desktop stops when nobody is logged in. The owner decided on 2026-12-20 to run it in Docker for now, with the data on E: (the large RAID disk), and to choose the production host later (PLAN.md O-2).

**Measured on sentinel** with the image `timescale/timescaledb-ha:pg17` and `pgbench` (scale 30, 4 clients, 20 s), same settings both times:

| Data folder | First start | Filling the tables | Transactions per second | After `docker restart` |
|---|---|---|---|---|
| A folder on E:, mounted into the container | 65 s | 128 s | 21 | crash recovery: the shutdown had not finished in time |
| A Docker volume (inside Docker's own disk image, on C:) | 6 s | 6 s | 1,626 | clean |

A Windows folder reaches a Linux container through a file-sharing layer; PostgreSQL's many small synchronous writes are what it is worst at.

**Decision.**
- The data lives in the Docker volume `soca-fm-twin_pgdata`. The dumps go to E: (`E:\Backup\soca-fm\db\`), with one a week on atena. "Data on E:" holds for the copies, not for the live files.
- One compose file for every machine (`deploy/compose.dev.yml`), with a file of settings per machine on top (`deploy/compose.sentinel.yml`). The port is bound to `127.0.0.1`.
- Docker's disk image was not moved to E:. That would put every container of the machine on the slow disk, and it is a setting of the machine, not of this project.

**Consequences.**
- *(Since 2026-12-21 the account signs in by itself and Docker Desktop starts with it, so the database came back alone after a reboot, in under three minutes. What follows holds when that sign-in fails.)* **The database does not come back after a reboot until Docker Desktop is started in the owner's session.** Collection does not depend on it (PLAN.md §2), and the scheduler raises a `database` alert. The reboot test of the phase 1 gate will show this. The ways out are the native service described in plan 04 or the Linux host of plan 18.
- Starting Docker Desktop also starts six containers of other projects that are set to restart always; they open ports to the network (see the change log of 2026-12-20).
- The volume shares C: with Windows (about 1,000 GB free on 2026-12-20). The store is expected to need 15 to 60 GB; plan 06 watches it during the backfill.
- Moving later is a dump and a restore: rehearsed at 2 million rows in 5.4 s and 7.9 s.

## D-028: Schema review before the first migration (2026-12-20)

**Context.** Plan 04 gives the schema in full and asks for one review against plans 05–14 before it is first applied, because changing it later is the expensive part.

**Decision.** The schema went in as designed where it is expensive to change: the keys and types of `obs` and `forecast_value`, integer series ids, the registry's identity columns. Fifteen smaller points were changed; the table is in [plan/04](../plan/04-database.md) under "Schema review". The ones that would have caused wrong data rather than slow queries:

- `forecast_run` is unique on model, issue time and scenario run **with NULLs counted as equal**; otherwise two live runs of one model and issue time could both exist.
- `event.ext_id` is required, so that a second import of a file can never add rows.
- `relation` has an access class, so that assumed supply and dependency links can be kept internal (plan 12).
- A notification row is unique per alert, change, channel and recipient (reminders excepted), so that two evaluators cannot send twice (plan 11).

**Rules that follow for later plans.**
- The migrations are the truth; the DDL in plan 04 is the first design.
- No revision names a schema for a table, and extensions are created in `public`: the same revisions build a throw-away schema with `alembic -x schema=NAME upgrade head`. Tests use this now; rule replays and forecast back-tests will.
- A revision that creates a table ends with `grants.apply(op.get_bind())`. A table that the read-only role must not see is added to `PRIVATE` in `store/grants.py`. `tests/test_schema.py` lists the tables and fails for one without rights.
- Statements that need TimescaleDB carry the comment `-- timescale`. The fallback to plain partitions is described in plan 04 and not built.

## D-029: The connector contract (2026-12-20)

**Context.** Plan 09: fifty connectors, each with its own arguments, chunk rules, retry loop, time conversion and metadata names (CURRENT_ARCHITECTURE §8). The plan left some choices open; they are settled here.

**Decision.** Every connector declares `SPEC = Connector(...)` (`ingest/contract.py`) and offers `run(product, opts)` and, for products made of chunks, `plan(product, opts)`. The command line, the dashboard's progress and (plan 09 F) the scheduler read `SPEC`. Shared helpers: `timeutil`, `textutil`, `http`, `chunks`, `meta`, `poller`.

- **A product is one job, not one feed.** The plan's sketch shows one poll product per feed. A poller is one process that asks several feeds, and the scheduler watches each feed of that one job, so a product carries `feeds={feed: limit}` and `--only` picks feeds. Job names stay as they are (`Product(job=...)`).
- **Jobs that the scheduler starts every few minutes stay that way** (`plants_live`, `radioaktivnost_live`, `sos112_live`): mode `periodic`, each run one round of the poller. The poller's state file makes this equal to a loop.
- **Several products in one command** (`arso_hydro archive,recent`): a small extension of `<name> <product>`, needed for the old `--what a,b`.
- **The repeated autumn hour.** `timeutil.local_to_utc` gives no time (`NaT`) unless the connector chooses `first` or `second`; `timeutil.is_ambiguous` lets a connector keep the row and flag it `suspect`. A migrated connector keeps the rule it had, by argument. The table below lists every connector whose rule is not the default; it grows with the migrations.
- **Open chunks.** A chunk the provider may still change is named by its start alone and gets its full name when it closes (`price_20261119`, later `price_20261119_20261219`). Closed chunks keep the names they have. The file an open chunk replaces is removed only after the new one is written (`Chunk.supersedes`); this is the one place where code removes a file under `raw/`. Files that an older run left behind for a window that is closed and on disk are not touched: they are listed for the owner, who decides.
- **One rule for what is left to do** (`chunks.todo`): closed and on disk or marked empty: skip; open: fetch again when older than the connector's `refresh_open_after`; an empty marker on an open chunk means nothing.
- **A failed chunk** is logged as an error and the run goes on. A run in which a chunk failed and nothing was written ends with a non-zero exit code.
- **Metadata.** `SeriesMeta` has the fixed fields of plan 05 §C and raises on a wrong type, period spelling or coordinate. Its `extra` is written at the top level of the record, and `aliases` repeats a fixed field under the name the old readers expect, so the current site keeps working until the registry (plan 05) reads the fixed names. Records already in `series.jsonl` are not rewritten. Plain dicts of connectors not yet migrated are still accepted: numeric text in `lat` / `lon` becomes a number, and names outside the known set draw one warning per source.
- **Metadata in a dry run.** The plan asks that metadata written in a dry run validate as `SeriesMeta`. A dry run has no data, so it writes none. Instead `SeriesMeta` validates when it is built, in every run and in every parser test.
- **Redaction** (`http.is_secret_name`): an exact list of parameter names plus anything containing `secret`, `passw` or `token`. `keyword`, `userType`, `station_key` are no longer removed from provenance records.
- **Import errors.** `python -m soca_fm.ingest <name>` imports only that connector; if it cannot be imported the run fails. Listing all connectors logs each broken one as an error.
- **Pull requests.** Plan 00 asks for one branch and one pull request per plan, plan 09 for one per connector. Taken: one commit per connector; one pull request for the framework and the connectors that are only downloaded on request or on a timetable; one pull request per live poller, because each needs 48 hours on sentinel before atena follows; one for the scheduler.

- **Two short polls stay off the poller base.** `sos112 --live` replaces a 48-hour window of incidents in month files (`live_<YYYYMM>`): an incident changes while it is open, so there is no "first" or "latest" row per instant to merge, and the files are an events table, not a tidy day table. `radioaktivnost --latest` keeps one rolling file of the last 48 hours for the warnings; the archive product stores the same values for good. Both are small, run under the scheduler as before, and are declared as periodic products.
- **Reports are not connectors.** `inventory` and `provenance` read the archive and write a report; they have no provider, product or plan and keep `add_arguments` / `run(args)`.
- **The scheduler reads the connectors** (part F). A product that names a `job` is a service; `Product.args` is what the scheduler puts after the connector's name, and it is today's command, so logs, records and alerts continue (`nap --loop-minutes 15`). The old spellings therefore stay as aliases. The archive downloads are `Connector.downloads`: a command and the name of its queue. A connector that cannot be imported is a critical problem of the supervisor, because its services would silently be missing from the list.
- **Queues, not one job per provider.** The plan asks for `Connector(lane="arso")` with one job per lane at a time. Taken literally, `arso_live` (always running) would block every ARSO download, and the daily `arso_hydro recent` (30 days at the provider) would wait behind weeks of `arso_meteo` history. What is kept: a queue runs one command at a time (as the lanes of `bulk.py` did), the queue is declared on the connector, and ARSO requests of all processes pass the gate in `_arso_net.py`. `lane="arso"` marks the connectors behind that gate.
- **Order.** Services are listed with current-data jobs first, then by period. Inside a queue, the commands of one connector keep their order; connectors follow each other by name (`eobs` now before `published`, both without a quota in common).
- **One rule for a measurement seen in two polls: the latest poll wins** (owner, 2026-12-20, PLAN.md O-7). `nap` kept the first until then; no poller sets `keep="first"` any more. Day tables already on disk are not rewritten. While sentinel runs the new `nap` and atena the old, their day tables may differ exactly where the provider changed a value between two polls.

**Connectors whose rule for the repeated hour is not the default**

| Connector | Rule kept | Why |
|---|---|---|
| `eles` | repeated hour: the first of the two; skipped hour: no time | the export lists the repeated hour once, as summer time; the rule the files on disk were written with |
| `sos112` | repeated hour: the first of the two | an incident needs a time; the count of the day is the same either way |
| `plants_live` (Krško page) | repeated hour: the second of the two (winter time) | the rule the day tables were written with; the page is read every 15 minutes, so the hour is not lost |
| `nap` (feeds that send local time without an offset) | as `traffic` below | as `traffic` below |
| `traffic` (NAP counters) | repeated hour: the pass we are in when we ask (`timeutil.local_to_utc_near`) | a live reading is at most minutes old, so the time of the request tells the two passes apart. Before, the time of the request itself was stored |
| `borzen` (balancing market) | skipped hour: no time (repeated hour: the default) | the rows of both hours were dropped before; kept so that the files do not change |
| `nib_buoy` | skipped hour: no time (repeated hour: the default) | as above |
| `published` (converters with local time) | skipped hour: no time (repeated hour: the default) | as above |
| `arso_potresi` | skipped hour: no time (repeated hour: the default); the zone depends on the field (UTC or local) | as above |

The default is: repeated hour → no time, skipped hour → moved forward. `gie` (06:00), `borzen` forecasts and `calendar` (00:00, 12:00) convert times that are never repeated or skipped. `arso_meteo`, `arso_hydro` and the ARSO pages of 2020 in `atena` are winter time all year (`cet_to_utc`, D-004), so no rule applies. The other live pollers are added when they are migrated.

**Names on disk.** `tests/fixtures/raw_listing/` holds the file names of `data/raw` on sentinel on 2026-12-20. The contract test plans every migrated connector as of that day and fails if a file on disk is not named by the plan.

## D-030: The registry: what is one station, one quantity, one unit (2026-12-20)

**Context.** Plan 05 fills `source`, `quantity`, `entity_type`, `entity`, `entity_xref` and `series` from the connectors' descriptions, the semantic table and the `series.jsonl` files (167,212 series in 39 files on sentinel). The plan left the matching rules and several tables to be settled on the real metadata.

**Decision.**

- **A code belongs to the provider's list, not to the source** (`entity_xref.scheme`): `arso_hydro` for ARSO's hydrological stations whether the archive or the live feed reports them, `arso_meteo` (archive numbers), `arso_live_meteo` (the live feed's own names), `arso_aq`, `eea_station`, `nib_buoy`, `nap_<dataset>`, `drsi_counter`, `nap_counter`, `point` (the named model points shared by ERA5, E-OBS, Open-Meteo, NASA POWER, …), `nuts`, `iso3166`, and so on. The list is the table in `registry/normalise.py: place_of`.
- **Which codes are one station** (`registry/entities.py`), only ever within one kind of station, and only between positions that are exact:
  1. an ARSO live weather station is the nearest archive station within 500 m (103 of 104; all within 28 m);
  2. an EEA station is the nearest ARSO air-quality station within 300 m, or within 500 m when the names agree (20 merged, the farthest at 428 m; Murska Sobota-Rakičan at 418 m with another name stays apart, as do the old stations 600 m and more away);
  3. two stations of one kind and one name within 500 m are one (33 cases: the classic and the automatic station of one place, a station that was moved);
  4. road-weather stations of DARS and DRSI are never merged;
  5. `registry/overrides.csv` merges or splits by hand (the buoy Vida is ARSO station 9400; the gauges 3370, 3343 and 8453 stand on another water than their neighbours of the same name).
  A weather station and an air-quality station at one address stay two entities. Every merge is written to `attrs.merged_from` with its rule and distance, listed by `registry review`, and undone by a `split` row. Stations whose position is a settlement centre are never merged by distance.
- **A sync never deletes and never renumbers.** An entity keeps its id through merges and splits; one that loses all its codes stays, with `attrs.merged_into`. A series that leaves the metadata keeps its row. A row with `meta.locked` is not touched (`registry lock KEY`).
- **Quantities.** `semantics.csv` has a new column `quantity_code`; `registry/quantities.csv` (132 rows) is written from it by `registry quantities` and carries the unit, the setting and the widest valid range. A range narrower than the quantity's is kept on the series (`meta.valid_min/max`). `sistat` and `eurostat` have no quantity: their 25,283 series are statistical tables with a unit per table, and get one when a dashboard needs them.
- **Units** in one spelling, UCUM where it has one (`Cel`, `ug/m3`, `deg`, `{count}`); the vocabulary is `normalise.UNITS`. The unit of a series is the one of the semantic table; what the connector wrote stays in `meta.raw`.
- **Hourly groundwater** of ARSO (CURRENT_ARCHITECTURE §8.6) is registered as `groundwater_level_rel_surface` in cm, the quantity the semantic table already had for the corrected key, not as a new `groundwater_depth`: the values are negative below the surface, so "depth" would have the wrong sign.
- **Sea gauges.** The stations whose water body is the sea (Koper 9350, the buoy 9400) get `sea_level` and `sea_temperature` instead of `water_level` and `water_temperature`, under the old column names and the new ones.
- **Access class** per source is the table `registry/sources.py: ACCESS`, one line of reason each: `public` for an open licence with nothing left to settle, `internal` for `sunseed` and `atena`, `restricted` otherwise (130,755 of the series, most of them NAP road segments). It is the owner's to review (PLAN.md O-4).
- **Official** (measured by the responsible authority) is the table `normalise.OFFICIAL`. `alert_sources` in `thresholds.csv` stays until the rules of plan 11 read `series.official`; the old pages still use it.
- **Two entity types added** to the plan's list: `street_light` (the lamps of the Miren pilot) and `land_patch` (the satellite sample sites).
- **Cheap when nothing changed.** A source's series are written only when its `series.jsonl` (size and time) or the rules (the package, its flat files, the semantic table) changed since they were last written; the signature is in `source.meta.registry`. With nothing changed a run reads no file (0.05 s on sentinel); a full run takes 27 s.
- **The application role may create temporary tables** (`store.admin bootstrap` grants it): the registry stages its rows in them, and the loader will. Found on sentinel, where the first run as `twin_app` was refused.

**Rules that follow for later plans.**
- A new connector needs a line in `ACCESS`, a rule in `place_of` if its series have a place, and `quantity_code` in its semantic rows; the tests fail without the first, `registry review` lists the others.
- The loader (plan 06) calls `registry.series.ensure(conn, source, keys)` for keys it meets without metadata; they are registered from the pattern table `normalise._KEY_PATTERNS` and marked for review.
- Old and new names of one variable are two series of one entity and one quantity; the old one names the new one in `meta.same_as` when both exist with the same ending.

## D-031: The loader: what "exactly once" and "latest wins" mean in practice (2026-12-20)

**Context.** Plan 06 brings the raw tables into `obs` through notices and a ledger. Written and tested against a local database; not yet run on sentinel, so the numbers of the plan's acceptance checks are still to come. The plan left these choices open or they came out differently.

**Decision.**

- **The key of a file is its path and the SHA-256 of the bytes that were read**, not the hash in the notice: the file may have been replaced between notice and load. The notice's hash only saves reading a file that is already in the ledger.
- **Which rows go in.** Rows without a time or without a series key are left out. A missing value (also `NaN`) is kept only when the provider's remark maps to a flag other than `ok`; otherwise the row says nothing and is left out. `verify` applies the same rule to the files. Within a file the last row of an instant wins.
- **Latest wins, by the order of writing.** Notices are loaded in name order (time of writing), each overwriting what differs. A file found without a notice (`backfill`, `reconcile`) overwrites too, unless a younger file (by modification time) of the same source was already loaded for an overlapping span of time; then it only fills what is missing. So a backfill running beside the live loader never puts an old value over a newer one. Two known corners: a poll imported from the backup is "written" after our own later polls and may win until the day table (which orders by the time of the request) is loaded after midnight; and a table rewritten with fewer rows leaves the dropped rows in the store (the loader never deletes), which `verify` reports as a difference.
- **`series_latest` holds the newest row that has a value**, as the series store did ("latest non-missing"), and `prev_*` the one before it. It changes only for a newer instant, or the same instant with another value.
- **`series.first_ts`, `last_ts`, `n_obs` may lag.** A series row is wide and a NAP poll touches a hundred thousand of them every 15 minutes; rewriting them all each time would bloat the table. The loader writes the row for a first value, an earlier start, a thousand new rows or an end more than an hour behind; `loader_reconcile` makes all three exact every night, and so does the end of a backfill. Readers that need the present use `series_latest`.
- **One batch, one transaction.** Up to 200 staged polls of one source are loaded in one transaction, each file in a savepoint. If one fails the batch is rolled back and its files are loaded one by one, so the bad one fails alone.
- **What is the database's fault is not the file's.** Connection errors, a full disk, a deadlock (`OperationalError`) leave the notice where it is and are logged once as a warning; the loop tries again and the scheduler's own checks raise the alerts (`database`, and `loader` when the heartbeat stops). Everything else marks the file `failed`.
- **Flags** (`store/flags.py`): common words in any case; EEA `validity/verification` (negative validity `invalid`, unverified `provisional`); ENTSOG `Provisional`; GIE `E` `estimated`; Borzen `BO1` `provisional`. The road counters' undocumented status codes are `other` and not reported. Anything else is `other` and named in the log.
- **Forecast tables** (`issue_time` present) go to `forecast_value` with `q = -1`; the model is `<source>:<model column>`, version `provider`, kind `nwp`; one run per model and issue time. Reading the same run again may correct its values, another run never touches them (D-005).
- **`--workers`** splits one large table by series id across connections instead of loading several files side by side: files of one source overlap (`arso_hydro` stores each value about thirty times), and files loaded in parallel would break "latest wins" and wait for each other's rows.
- **The aggregates are in a migration** (0008, `obs_1h` and `obs_1d`, created empty), not made by hand after the backfill: the schema stays in one place and CI builds it. They leave out flag 4 as a literal list (`flags.MASKING`; a test compares the three places) and count only real values in `n`. They answer in real time (`materialized_only = false`). The compression policy and the filling of history stay manual steps after the backfill (`store.maintenance`).
- **The nightly reconcile looks after a source only after a completed backfill** (`source.meta.loader.backfilled`, kept by the registry's sync), and keeps the free-disk limit. As first merged it took every source with one loaded file, which the service produces on the first day for any source that is being downloaded: the night would have loaded the whole history of `arso_meteo` by itself, without the disk limit. Found during the deployment on 2026-12-20; the job was paused before it ever ran. `verify` without `--source` samples the same sources.
- **A staged poll counts until a day table that is younger holds it.** A poller may merge a day before it is over (at a restart), and the polls that follow are in no table yet. So the listing of a source's files (`bronze_files`, used by backfill, reconcile and verify) leaves a poll out only when its day table was written after it, and loading a day table marks only the older polls `superseded`. Found on sentinel on 2026-12-20: `verify` reported 24 differences for `plants_live` because it did not read the six polls written after the day table; the store was right.
- **A file written again with the same content keeps its ledger line, with the new time.** A connector may rewrite a table without changing a byte; the loader skips it (same path and SHA-256) and notes the file's new modification time, since reconcile compares size and time. Without that the night counted such files as missing, and as lost, for ever (seen on sentinel on 2026-12-20: three of `radioaktivnost`, one of `sos112`). Until 2026-12-25 the time was noted only when the file came without the hash of a notice, so files with a good notice still counted as lost.
- **The loader lifts TimescaleDB's limit on decompressed tuples for its own writes** (`SET LOCAL timescaledb.max_tuples_decompressed_per_dml_transaction = 0` in the transaction of a file). A table that reaches back into compressed chunks, such as a yearly archive written again every hour, makes the database decompress what it compares, and the default of 100,000 tuples refuses the file. A limit of the configuration is also no longer taken for an absent database: such a file is marked failed and the queue goes on. Found on sentinel on 2026-12-20, forty minutes after the first compression: `sos112/archive_2026` (267,000 rows) stopped the queue for 14 minutes; the loader retried the same batch every 20 seconds and 23 notices waited behind it. Until the fix was deployed the limit was lifted for the role `twin_app` in the database.
- **Notices of loaded files are kept seven days** under `outbox/done/<day>/`, then removed by the loader.
- **Not done here:** plan 06 F (retiring the series store, the inventory scan and the pickles) waits for plan 08 and the owner's yes; the acceptance checks that need sentinel (the day-long latency measurement, ten minutes without PostgreSQL, sizes before and after compression).

**Rules that follow for later plans.**
- Code that writes a tidy table under `data/raw` outside `save_frame` and the poller must call `ingest.common.write_notice`, or the table waits for the night.
- Whoever changes `flag.masks` changes `flags.MASKING` and writes a revision that rebuilds `obs_1h` and `obs_1d`.
- Listeners (plan 11) get `NOTIFY obs_loaded` with the source name once per loaded file, after commit.

## D-032: The lake: research corpora as sorted Parquet behind one read function (2026-12-20)

**Context.** Plan 07 keeps the twelve research sources (`registry.normalise.LAKE`; 1.03 billion rows in 3,693 files on sentinel) out of the database and replaces their share of the old series store. The plan left open how exactly a build is made out of core, what happens to flags, to forecast-shaped series and to registry ids, and what "the same frame from every backend" means.

**Decision.**

- **Layout.** `data/lake/<source>/current.json` names a version; `v<stamp>/part-NNNN.parquet` holds `series_id int32, ts timestamp[us, UTC], value float64, flag int16`, sorted by `(series_id, ts)`, zstd, row groups of 64k rows. A part is a range of series ids of about 20 M rows, so a series is in one part; the manifest lists each part's range and a read opens only the parts it needs. The manifest names bronze files relative to `raw/<source>/` with sha256, size and time.
- **A build** (`store/lake.py`) stages the bronze files **one at a time** into a DuckDB file under `_cache/duckdb`, then removes duplicates and sorts **one part at a time**. Not one `read_parquet([...], union_by_name=true)` with a window over the whole source, as the plan sketched: the files of one source differ in types (time in ns, ms or us; integer values; flag columns of type null), a file that cannot be read is then left out alone, and memory is bounded by a part, not by the source. `copernicus_cds`: 236 s, 4.8 GB peak.
- **Rows** follow the loader's rules (D-031), so that a series means the same in either backend: time in UTC at microseconds; a row without a time is dropped; a row without a value (null or NaN) is kept only when a flag says why; for one time stamp the newest file wins (by modification time, then name) and inside a file the last row (PLAN.md O-7).
- **Flags** are stored as ids, through the loader's table (`store/flags.flag_of(source, text)`, D-031): one table for both backends. A build asks each file for the texts it holds and maps them once. What the lake sources hold today besides empty: Eurostat `p` (provisional) and `b`, `i` (other); SiStat `M` (other); Telraam writes its uptime, a number, into the column (other).
- **Forecast-shaped data is not in the lake.** No lake source writes `issue_time` today. A file that has the column is left out (listed under `skipped` in the manifest), and series that the registry gives the backend `forecast` are left out of the parts although they are in a lake source's files: 640 Open-Meteo "previous runs" series (15.9 M of the 85.5 M rows of that source are not in its parts). They have no `issue_time` column either, so the loader's forecast path will not take them as they are: **open**, for plan 06 or 13.
- **The ids in the lake are the registry's.** Each version keeps `_series.parquet` (key, id); the job compares it with the registry before deciding and builds anew when a key has another id. A lake is not copied between databases; an export is.
- **When to build.** Never built; or the files differ from the manifest (size and time, then sha256) and more than 10 % of the bytes changed or the build is older than 7 days; `--force` after a download campaign. Readers decide what is newer than the build by size and time alone (no hashing on a read), so a file that was only touched is read twice until the next build, which costs time and changes nothing.
- **`read_series`** (`store/read.py`) returns `series_id int64, ts datetime64[us, UTC], value float64`, sorted, and with a resolution also `min`, `max`, `n`. It has two arguments more than the plan: `run_id` (a forecast run instead of the latest) and `conn`.
  - Resolutions are `1h` and `1d`, buckets in UTC. **Buckets are whole**: every bucket that `start` or `end` falls into is computed from all its rows, so that a bucket has one value whoever asks; `n` counts its values, as `obs_1h` does.
  - For `db` series the continuous aggregates `obs_1h` and `obs_1d` (migration 0008) are used, and the same buckets are computed from `obs` when masked values are asked for or the views are missing. A test compares the two, and both with the lake.
  - For `forecast` series: for each series the latest finished run outside scenarios that has a value of it; the single value (`q = -1`), else the median.
  - **Masking is by flag only** (`flag.masks`): the row stays, the value is empty, and a bucket is made without it. The valid range of the semantic table is not applied here, because a continuous aggregate cannot apply it and the answer must not depend on the resolution. Where the range is applied (the loader, as a flag; or the rules of plan 11) is still to decide.
  - Access classes are not checked: the caller passes ids it may show (plans 08 and 17).
- **Resolution choice** (`choose_resolution`, `resolution_for`): raw, `1h` or `1d`, the finest that keeps a series under a number of points; never a bucket narrower than the series' own period.
- **Training export** (`store/export.py`): `data/<source>.parquet` in the tidy schema of D-003 (`series_id` is the key, `timestamp`, `value`) with `flag` and the registry's `quantity, unit, entity_id, lat, lon, kind, period_s` on every row, plus `series.parquet` and `export.json`. Backends `db` and `lake`; forecasts as issued are not part of it.
- **Not backed up**: `lake` is left out of the mirror like the old series store; it is built from `data/raw`.

**Measured on sentinel** (2026-12-20, registry in a test schema, lake in a scratch folder, both removed afterwards): numbers in `plan/07-lake.md`. In short: 12 sources built in under 7 minutes; 4.83 GB; one year of an hourly ERA5-Land series in 0.02 s, all 77 years in 0.16 s; rows equal to the deduplicated bronze rows for every source.

**Rules that follow for later plans.**
- Readers of series call `store.read.read_series`; nothing outside `store/` opens `data/lake` or branches on `series.backend`.
- Model code reads an export, not `data/raw`.
- A new lake source needs only its name in `registry.normalise.LAKE`; moving a source between `db` and `lake` needs a decision, because the loader and the lake both skip what is not theirs.

## D-033: Login with Google or GitHub, by invitation only (2026-12-20)

**Context.** Plan 17 had passwords of our own first and "single sign-on later" through one column `app_user.oidc_sub`. The owner wants people to log in with accounts they already have. Plans 08 and 17 also named each other as a dependency.

**Decision** (the owner's, 2026-12-20).

- **Two ways to log in: Google and GitHub.** No Facebook. No passwords of our own for now; `app_user.password_hash` stays in the schema, unused.
- **By invitation only.** An admin creates the account for a named person and institution and sends a one-time link; the first Google or GitHub login through that link binds that identity to the account. A login that is not bound to an account is refused and creates nothing. There is no self-registration, also not for public data: what is public needs no login.
- **The first admin is the GitHub account `klemenkenda`**, written by a command run once at deployment. There is no role above `admin`.
- **One user, several identities**: a table `user_identity (provider, subject)` replaces `oidc_sub`. The subject is the provider's permanent id, never an e-mail address or a user name. Identities are never linked by e-mail.
- **A role says what one may do, a grant what one may see.** `viewer`, `analyst`, `operator` and `admin` unlock functions. Data that is not public is unlocked per source by `source_grant`, to a person or to an institution, up to `restricted` or up to `internal`. Entities, relations, scenarios and dashboards belong to no source; for them each account has a ceiling, `app_user.data_class`. A new account has no grants and the ceiling `public`, so an invited person sees exactly what the public sees until an admin decides otherwise. An admin sees everything. An API token without the scope `read:restricted` sees public data, whoever owns it.
- **No new dependency for login.** The two flows are written on `requests`. Google's ID token is not checked by signature: it reaches us directly from Google's token endpoint over TLS in exchange for a code and our client secret, and OpenID Connect Core 3.1.3.7 allows the TLS check to stand in for the signature in that case. Issuer, audience, expiry and nonce are checked. Both flows carry `state` (bound to the browser by a cookie, single use, ten minutes, kept in the table `login_state`) and PKCE.
- **What is kept of a refused login**: the provider and the provider's id of the account, no name and no address. From GitHub only the id and the user name are read (scope `read:user`); the profile's address is not verified and is not kept.
- **The return address** is built from the existing setting `SOCA_FM_SITE_URL`: `<site>/api/v1/auth/callback/<provider>`.
- **Plan 17 is done in two parts.** Part 1 (threat model, schema, the library `soca_fm/auth/` with `Access`) needs only the database and is merged before plan 08 starts. Part 2 (endpoint tests, second factor, hardening, audit page, licences, personal data) follows plan 08.

**Rules that follow for later plans.**
- Plan 08 builds every query function that returns classed data with `Access` as a required argument, from the first endpoint; its `/auth/*` handlers only call `soca_fm/auth/`.
- A second factor of our own (TOTP) is still required for `operator` and `admin` before any outside user gets such a role (plan 17 step 9).
- Adding a provider is one implementation of the provider interface and one value in the `CHECK` on `user_identity.provider`.
- Jobs, models and the command line pass `Access.system()`, explicitly; no query function has a default for `access`.
- `store.read.read_series` and `resolution_for` take `access` (changing D-032, which left the check to the caller): a series the caller may not see gives no rows, as an unknown id does. The check is on the series' row in the registry, so it holds for the lake too. `store` types it against a protocol of its own and imports nothing from `auth`.
- Whoever adds a table that holds accounts, secrets or grants adds it to `store/grants.py` `PRIVATE`.

## D-034: The API: what the first version of `/api/v1` is and where it differs from plan 08 (2026-12-20)

**Context.** Plan 08 names the stack (FastAPI, sync handlers over `soca_fm.store`, an in-process cache, Caddy in front) and the endpoints. This is what was built first (steps A, B, C and E for the registry and the values) and what was decided on the way. Logging in is plan 17; the API was built beside it against an agreed interface.

**Decision.**

- **Built now:** `health`, `ready`, `sources`, `quantities`, `entities` (list, one, `related`), `series` (list, one, `by-key`, `data`), `data/query`, `latest`. **Not yet:** events, alerts, forecasts, scenarios, layers, tiles, dashboards (their plans add them), `/ops/*` and `/auth/*` (need plan 17), step D (the old pages; needs Caddy on sentinel and a filled database) and step F.
- **Who asks.** Every query function of `store/queries` that returns classed rows takes the caller's `Access` and puts `access.clause(...)` into its WHERE; the store names only that one method (`store/queries/access.py`, a protocol), so it still imports nothing from above. `Access` is `soca_fm.auth.Access` (plan 17, D-033); `api/access.py` is the one place where the API imports it. The `/auth` endpoints are not in yet, so a caller is anonymous or shows an API token.
- **Values are read only for ids the caller may see.** `read_series` takes the caller's `Access` and gives no rows for a series the caller may not see (D-033), which looks like an empty range. So the handlers first ask `queries.registry.visible_series(conn, access, ids)` and answer 404 when it gives fewer series than were asked for, for one id and for a `data/query` of many alike.
- **A source is listed** when the caller may see the source itself or at least one of its series. Attribution is taken from the sources of the rows an answer was made from (`queries.system.source_credits`), without a second access check: it credits only what the caller was already given.
- **Answers are not passed through their Pydantic models.** The models make the OpenAPI document; handlers serialise the store's rows directly (with `orjson` at first, since D-037 with the standard library) and the tests hold every answer against its model with unknown fields forbidden. Validating a large answer a second time would cost more than making it.
- **The cache** keeps the serialised body, gzip-compressed from 1 kB, with a weak ETag; the key is path, sorted query, `access.cache_key` and what the handler adds (language, a hash of a POST body). Times to live as in the plan; additionally one entity and one series (they carry latest values) 15 s. `Cache-Control` is `public` for anonymous callers and `private` for everybody else, with the time the entry has left. Limits: 5000 entries and 256 MB per worker; one answer above an eighth of that is not kept.
- **Invalidation.** One thread per worker listens to `obs_loaded` on its own connection and drops the *live* entries (latest values, ranges that reach the present) made from the source the loader names. If the database is away it tries again every 5 s; entries then simply run out.
- **The connection is taken only when a handler first needs it**, so a cached answer for an anonymous caller touches no database. Each request's transaction sets `statement_timeout` to 30 s and the time zone to UTC (`set_config(..., true)`), so that no role or pool setting is needed and times never leave in local time.
- **Requests per minute** (60 anonymous per address, 600 per account) are counted where the caller becomes known, in the `Access` dependency, not in middleware; `health` and `ready` are not counted. Each worker counts for itself.
- **Lists** are ordered by numeric id and continue after an id; the cursor is that id, encoded. A name search (`q`) is `ILIKE` on the trigram index, with the word's own `%` and `_` taken literally; results are in id order, not by similarity.
- **`entities?within=`** means: touches the geometry of that entity (`ST_Intersects`), not "has it as parent".
- **`latest`** gives one row per entity: the official series of the quantity if the entity has one, else the freshest. A value whose flag masks is null, its time stays. `alert_level` is the highest level of the alerts open on that series.
- **`series/{id}/data`**: `end` is exclusive (the store's read is inclusive, so the handler asks up to one microsecond before). A bucket that holds only masked values is absent, not null, because the continuous aggregates have no such row. The limit of a million values is checked before reading, from what the registry knows of the series (period, or first, last and count). CSV is not cached.
- **`series.meta`** is shown for public series only and never its `raw` member.
- **Not done from step A:** the service entry in `jobs/services.py`. With it the supervisor on sentinel would start the API on the next pull, before the `api` extra is installed there and before anything listens in front of it; it goes in with the deployment (step D).
- **`thresholds` of a series** are left out until plan 11 says what a threshold that "applies" is.

**Consequences.** Plans 10 to 15 add routers under `src/soca_fm/api/routers/` and queries under `store/queries/`, each taking `Access`. `docs/openapi.json` is committed and a test compares it with the generated document, so the document depends on the versions of FastAPI and Pydantic: after an upgrade of either, regenerate it.

## D-035: The API: operators' endpoints, the fuzz test, how latency is measured (2026-12-20)

**Context.** After the first part of plan 08 (D-034) was merged, the parts that need neither sentinel nor real data were done.

**Decision.**

- **`/ops/jobs`, `/ops/jobs/{name}/log`, `/ops/ingest`** need the scope `ops`: an operator who is logged in holds it, a token only if it was made with it. Anonymous is 401, anybody else 403. They are never cached (`no-store`).
- **`/ops/jobs` gives the supervisor's record as it is**, with its times in seconds since 1970, not ISO 8601 as elsewhere in the API. The record is free-form and the jobs page reads it in this shape; it is rewritten when plan 15 replaces that page. The reader moved from `dashboard/jobs.py` to `jobs/report.py`, so the API does not import the old site; the old module still offers the same names.
- **A job's log** is given only for names the supervisor knows, so the name in the address can never choose a file. Lines pass through `jobs.common.clean`, which blanks addresses and credentials.
- **`/ops/ingest`** lists the loader's ledger filtered by the caller's access to the source, like everything else: an operator without a grant on a restricted source does not see its files.
- **The public `age_s` of the old `/api/jobs`**, which atena's watchdog reads without a token, has no counterpart yet. It stays on the old server until step D decides where it goes (`/ready` is the likely place).
- **Fuzz test.** `tests/test_api_fuzz.py` generates requests from the OpenAPI document (schemathesis), as nobody and as an admin, and checks that no answer is a 500 and that every answer has the shape the document gives. The `/auth/*` endpoints are left out: they change accounts and would call the providers; they have their own tests. A value the database cannot take (`psycopg.DataError`: a NUL character, a number beyond its type) is answered 422.
- **Latency** is measured by `scripts/api_latency.py`: each question cold (an argument the cache has not seen) and warm, medians against the budgets of the plan. An argument the API does not know is part of the cache key, which is what makes a cold request possible; the cache is bounded, so this cannot fill memory. `scripts/api_bench_twin.py` makes an invented twin in the test database for trying it without real data; its numbers do not count as the acceptance check.
- **Requests per minute** can be set (`SOCA_FM_API_RATE_ANONYMOUS`, `SOCA_FM_API_RATE_AUTHENTICATED`); the defaults are the plan's.

## D-036: Events: one table, one upsert, the loader's dispatch (2026-12-20)

**Context.** Plan 10 turns the side files that only the heatmap code could read into rows of `event`. This is what was built first (steps 1 to 8, 10, 11 and the list part of 12) and what the plan left open or what came out differently.

**Decision.**

- **Lightning stays in `event`.** Counted on sentinel: 298 thousand flashes in the second half of 2024, 379 thousand in 2025, 430 thousand in 2026. The plan asks for a table of its own from about 5 million a year. A flash has no id at the provider: its id is its time and place as the file writes them.
- **One upsert on `(source_id, ext_id)`** (`events/store.py`). An event carries `last_seen`, the time the provider said so: the time of the poll for a polled feed, the file's time otherwise. A reading changes an event only if it is newer than `last_seen`. So reading a file twice changes nothing, a later file that says the same moves `last_seen` only, and an old file read late never overwrites a newer state. Attributes are merged, so what another step wrote beside the importer's keys (`same_as`) stays.
- **Access class.** An event takes the class of its source at the time of writing (`registry/sources.py`): police accidents, EMSC earthquakes and lightning are public; 112, NAP, ARSO's earthquake feed and ENTSO-E are restricted.
- **Places are transformed in the database.** D48/GK needs the national seven-parameter shift, and a database may know EPSG:3912 with a three-parameter one (tens of metres off). Given in words the transformation is right everywhere but about 200 times slower (measured: 1.8 ms a point against 0.008 ms), so before each file of old coordinates the importer compares the two on four points and uses the database's own definition where they agree to a metre, the words otherwise. A test holds the result against `grid_to_wgs84` of the heatmaps (D-024) to half a metre, for both eras.
- **Type codes are unique words with their parent in front** where a bare word would be ambiguous: `intervention_fire`, `warning_flood`, `grid_outage_forced`. Beyond the plan's list: `reported_accident` (an accident a road operator announced on NAP: not a police record and not comparable with one, D-024), `restriction`, `road_event_other`, `intervention_other`. `event_type.severity_scale` (migration 0010) says in words what 0 to 4 mean.
- **Earthquakes.** ARSO's and EMSC's record of one quake stay two events. Pairs less than 30 s and 30 km apart, each the other's nearest, get `attrs.same_as`; the EMSC one gets `primary: false`. An event ARSO withdrew is deleted.
- **Police accidents.** Only day, hour, class, place and administrative unit are read (`usecols`): nothing about the people reaches even the importer's memory. The police give the hour, not the minute: `attrs.time_precision`.
- **NAP.** One situation record is one event, in the feeds `events` and `roadworks`. `events_tisa` repeats records of `events` with less said: it only moves `last_seen` and adds records the other feed lacks. A record is `open` while its feed lists it; the first poll of its feed without it sets `t_end` to the last poll that had it. Only a poll newer than the last sighting can end a record.
- **112.** One incident (start, type, municipality) is one event; units, people and cost are summed over the report's rows and the cost in euros is the magnitude. The report names only the municipality: no geometry, and the municipality's name and code wait in `attrs` for the entities of plan 12. The live list and the report describe the same incidents under ids that cannot be matched: live events carry `attrs.live = true`, and a count must take one or the other. Help with ill people never gets a position, and the importer reads only the columns it names.
- **Grid outages are read back from the hourly tables**, because the connector keeps no outage documents: an unbroken run of hours above zero per unit or line. Times are to the hour, and two outages of one unit that touch become one. All outage tables are read together (runs cross the yearly files), and an outage that a later download no longer shows is deleted.
- **Dispatch.** `events/files.py` (`KINDS`) says which raw file is which kind. `ingest/common.save_raw` writes a notice for those files (`EVENT_FILES`; a test keeps the two lists the same), `sos112` for its `live_events.parquet`. The loader gives a notice that is not a tidy table to `events.files.load_file` and, after loading an outage table, reads the outages; a failure there is logged and does not fail the table. Event files have lines in `ingest_file` like tables.
- **Reconcile reads only kinds that have begun.** The nightly `loader reconcile` reads missed event files only for kinds that already have a file in the ledger. This holds a kind back only where nothing writes notices for it: a job that saves a raw file of events leaves a notice, the loader reads that file, and from then on reconcile reads the rest of the kind's history. Only a poller that was not restarted (`nap`) waits for `events backfill --kind …`. (Corrected after the deployment: the first text said that the first backfill is always a person's decision. On sentinel all six kinds were read by hand on 2026-12-20.)
- **`GET /events`** filters on the event's beginning, newest first, with a cursor of (start, id). `type` includes the types below it; an unknown type is 404. `open` is for road events.

**Tried on real files** (a sample copied from sentinel to the development machine, into a throw-away schema): police accidents of 2014 and 2025 give 18,316 and 17,186 events, the yearly sums of `police:si:accidents:total`; no accident lies outside Slovenia and 6 % have no usable place; 2023-08-04 has 4,561 natural-disaster incidents against 124 incidents of all types on an average day of 2023; 474 polls of NAP give 272 road events; 23 outage tables give 1,960 outages; the 100 newest earthquakes of half a year come back in 5 ms. Reading everything a second time changed no row.

**Open.** Official warnings (the feed is to verify). Tiles, the heatmaps on SQL and the nightly counts. Entity links: municipalities, road segments (the 50 m snap), plants and lines do not exist as entities until plan 12. Nothing is deployed, and no acceptance check that needs sentinel's data in the database has been run.

## D-037: The API writes JSON with the standard library, not orjson (2026-12-20)

**Context.** Plan 08 names `orjson` for the answers, and D-034 built on it. The dependency audit of plan 17 (`pip-audit`, checked again for this decision) reports four advisories against orjson 3.13.0, the newest release, none with a fixed version: PYSEC-2026-4404 and PYSEC-2026-4406 are heap buffer overflows in `dumps` of lists and nested arrays, where the first "crashes the process or exposes data from an earlier request in the returned JSON"; PYSEC-2026-4403 lets `loads` put a value into the wrong field; PYSEC-2026-4405 concerns released memoryviews. `dumps` made every answer of the API, from lists that hold providers' strings beside numbers. A leak from one request into another is a leak across callers that no access check can stop.

**Decision.**

- `orjson` is out of the extra `api` and out of the package; a test fails if anything under `src/soca_fm` imports it. When the API was changed it ran nowhere, so nothing was exposed.
- `api/cache.py` `dumps` uses `json` with the same contract: compact, UTF-8, times in UTC with `Z`, numpy arrays as lists, NaN and the infinities as null (the rows are copied for that only when the encoder meets one). One difference, on purpose: a time with another zone leaves as the same instant in UTC, where orjson kept its offset. Problem JSON is written in ASCII, since it repeats the path of the request.
- **Cost**, measured on a laptop: the latest values of 5000 entities take about 27 ms to write (1 MB before compression), thirty years of daily buckets about 33 ms, a million raw values about 1.4 s. The first is a fifth to a quarter of the 100 ms budget of `latest`; the figures on sentinel decide whether that endpoint needs a leaner shape.
- orjson may come back when a release fixes all four and the audit is clean; the place to change is `cache.dumps` alone.

## D-038: Plan 10 is cut down: warnings and tiles move, the heatmaps stay as they are (2026-12-20)

**Context.** After the events were in the live database (D-036), four parts of plan 10 were not built: official warnings, vector tiles of events, the event heatmaps on SQL, and the nightly counts. The owner decided about three of them.

**Decision.**

- **Official warnings** (the ARSO connector and its importer) move to plan 12, step 14: they come with the other new data, and they need the regions as entities. The event types for them exist already.
- **Vector tiles of events** move to plan 12, step 7, beside the tiles of entities.
- **The event heatmaps are not ported to SQL.** They keep reading the raw files (`dashboard/heatmap_sources.py`), and the DATEX parser there stays. The acceptance check that compared old and new heatmaps is gone with it. Consequence: there are two readers of the same raw files, the heatmaps and the importers of events; a change in a file's format has to be made in both.
- **Still in plan 10:** the nightly derived counts (step 14) and the links from events to entities, which wait for plan 12.

## D-039: Plan 17 part 2: the second factor, XML from providers, what is checked by tests (2026-12-20)

**Context.** Part 2 of plan 17 is what can be built once the API exists. This records the choices made while building it; the owner has not yet confirmed them.

**Decision.**

- **Second factor: a code from an authenticator app (TOTP, RFC 6238), written on the standard library.** Required for `operator` and `admin` at every login, whichever provider was used. Until the code is given the session acts as an `analyst`: it sees what the person's grants allow, reaches no operators' or admin endpoint and can make no token. So nothing has to be remembered per endpoint: the role itself is lower.
- **The key is shown as text and as an `otpauth:` link, not as a QR code.** A QR code needs either a new package or a script in the page; the page allows neither. The web application (plan 15) may draw one.
- **The key is stored as it is**, in `app_user`, which the read-only role cannot read. Encrypting it with a key from the secrets file would protect against a stolen database dump only; noted in the threat model.
- **A code works once** (the last accepted time step is kept), one step of clock drift is accepted, five tries a minute per account.
- **A lost phone**: an admin, or the command line, forgets the key; the person's sessions end and the next login shows a new key. No recovery codes.
- **XML from providers is parsed in one module, `ingest/xmlsafe.py`, with `defusedxml`** (a new package for every machine that collects). **If the package is missing, the standard parser is used and a warning is logged at every start.** A machine that was updated without installing packages must go on collecting: a missed poll of a live feed cannot be fetched again, and the feeds come from a few known publishers over TLS. The tests fail without the package, so CI cannot pass this way.
- **Three rules about access are tests, not conventions** (`tests/test_access_rules.py`): every endpoint takes the caller or is on a list with a reason; every query function that reads a classed table has a required `access` and uses it; endpoint modules run no SQL. A fourth test calls every GET endpoint as nobody and as a person without grants, with the ids and names of hidden things, and looks for them in the answers; the same walk as an admin must find all of them, or the test is not looking at anything.
- **The audit log is read through `GET /auth/audit` and `python -m soca_fm.auth audit`**; there is no page. CSV cells that a spreadsheet would run as a formula are made plain text.
- **Unpacking stops at a limit** (`ingest/limits.py`: 1 GiB for one unpacked file, 256 MiB for a document parsed whole), far above what any provider sends. The size of a plain answer is not capped: every connector fetches in its own way, and a time limit bounds it; the connector contract (plan 09) is where one cap for all belongs.
- **The dashboard's two cache files stay pickles, read by a loader that can build values only** (`dashboard/plainpickle.py`: numbers, text, containers, times). Changing the format would make the running site rebuild its stores for no gain: the files go with the old dashboard (plan 15). A changed file can now be wrong, but cannot run anything.
- **`pip-audit` checks what CI installs, on every pull request**; an exception is a flag in the workflow plus a decision here. Dependabot opens update pull requests weekly. There is no lock file yet: it comes with the image (plan 18).
- **The weekly digest is a command** (`python -m soca_fm.auth digest`); sending it is for plan 11.
- **The licence register is a generated file, `docs/LICENCES.md`**, not a table kept by hand: it cannot drift from what the connectors say.

**Moved out of plan 17 (owner, 2026-12-20).** What concerns production waits until there is one: the readings by the owner and the data-protection officer, the review from outside, the edge, the host and the backups are now plan 18 part G.

**Not decided here.** Retention of the audit log (two years proposed).

## D-040: The old web site passes `/api/v1` on to the API until there is an edge (2026-12-20)

**Context.** The owner wants to log in on sentinel now. Logging in needs the API under the site's HTTPS address, and ports 80 and 443 there belong to the old dashboard process; Caddy (plan 18) is not installed.

**Decision.** The dashboard's server forwards every request under `/api/v1` to the API on the loopback address (`SOCA_FM_API_UPSTREAM`), with the visitor's true address in `X-Forwarded-For` and any such header of the visitor's dropped. The API is the supervisor's job `api`. Request bodies over 1 MiB are refused; answers are passed back whole, headers and cookies unchanged.

**Consequences.** The whole API is public from the moment the setting is there, not only the login: anonymous callers get public data, the rest is behind grants (plan 17). The limits per address are the API's own. One Python thread of the site is held per API request. Emptying the setting closes it again without a restart. Caddy replaces the forwarder with plan 18; the code is then removed.

## D-041: The API: ready without the schema's revision; one worker on Windows (2026-12-20)

**Context.** The first start of the API on sentinel showed two defects. `/ready` answered 503 although the database worked: the API's role may not read Alembic's version table, which belongs to the owner alone (`store/grants.py`), and the readiness check took that refusal for a database that is down, without logging why. And one of the two uvicorn workers died at the start with `WinError 10022` in `listen()`; uvicorn started another.

**Decision.**

- **No new grant.** The version table stays the owner's; a role that only serves has no need of it. `system.revision` asks first whether the caller may read the table and gives `None` if not, so `schema_revision` in `/ready` is null on sentinel. Who needs the revision asks as the owner (`python -m soca_fm.store.admin`).
- **Ready means the database answers the API's own questions** (here: the loader's state). When it does not, the answer stays a bare `unavailable`, and the log gets one warning with the kind of error and its first line.
- **One worker process on Windows, two elsewhere**, as the default of `python -m soca_fm.api`; `--workers` still overrides. On Windows uvicorn's workers inherit the listening socket and the failure can return at every start. One process is enough there: handlers run in a pool of threads, answers are cached, and the rate limit and the cache are then exact instead of per worker. If sentinel's measurements say otherwise, the answer is two services on two ports behind Caddy, not shared sockets.

## D-042: The web application's skeleton: what was chosen where plan 15 left it open (2026-12-20)

**Context.** Step A of plan 15 names the stack. Building it met a few things the plan did not settle, and two that reality settled differently. The owner has not yet confirmed these.

**Decision.**

- **The client of the API is `openapi-fetch` over types generated by `openapi-typescript` from `docs/openapi.json`.** The types are committed (`web/src/api/schema.d.ts`); CI fails when they are not those of the document. One place adds the language and, to requests that change something, the header the API asks for.
- **TypeScript stays at 5.x** while `openapi-typescript` and `typescript-eslint` do not take 7.
- **"No text outside the locale files" is a rule of our own in `web/eslint.config.js`**, thirty lines. `eslint-plugin-i18next` reported nothing at all under ESLint 10, without an error.
- **Inter is bundled** (`@fontsource-variable/inter`); the old pages fetch it from Google, which the plan forbids for the application.
- **Ages are written by `Intl.RelativeTimeFormat`**, which has the four Slovenian plural forms itself. i18next's plural rules remain for counted nouns in sentences.
- **Slovenian numbers group digits only from five digits on** (`1234`, `12.345`): that is the locale's own rule (CLDR), left as it is.
- **One table of pages (`web/src/pages.tsx`) gives the routes and the navigation, each with the least role that may open it.** Dashboards will be added to it from `GET /dashboards`. Hiding is a convenience: the API decides about data.
- **The address the application is served under is a build setting** (`SOCA_DT_BASE`, default `/`), since the old site holds `/` until its pages are replaced. Where it is first served is not decided here.
- **Logging in leaves the application**: its login page lists the providers and links to the API's `/auth/login/{provider}`, which returns to the page the person came from. The second factor stays on the API's plain page for now.

**Found on the way.** `docs/openapi.json` had references that pointed at nothing (the GeoJSON answers of `/entities` and `/events`), which stopped the generator. They are written out in place now, and a test refuses such a reference.

**Not decided here.** Where and how the built application is served before plan 18 (the old site could hand out `web/dist` under a path of its own).

## D-043: The dependency model: effects, not failures; assumed supply areas as ranges (2026-12-20, draft, not yet reviewed by the owner)

**Context.** Plan 12 part D asks for `docs/DEPENDENCY-MODEL.md` before any code. Public data say where substations are, not whom they feed.

**Decision** (the document has the reasons).

- **Three labels, as planned** (`declared`, `derived`, `assumed`); a conclusion has the label of its weakest link.
- **The model says what is lost, not that something fails.** Effects are `cut_off`, `supply_lost`, `out_of_service` and `no_road_access`. `out_of_service` needs a known backup time that runs out; with unknown backup the chain stops at `supply_lost`. `cascade` returns these in place of one `fails_at`.
- **A failed line or power plant has no effect of its own.** Effects start at a substation that is failed or has no line left.
- **Assumed supply areas** are the nearest 110 kV substation inside the distribution company's territory, stored as entities of a new type `supply_area`. Figures on them are ranges: the part where the second nearest substation is almost as near counts as contested.
- **No assumed links for water, gas, heat or telecommunications**, no megawatts, no probabilities, no default backup hours without a citation.
- **Two answers always**: over declared and derived links only, and over all.

## D-044: Scenarios: four kinds of claim, renamed indicators, validation stated in advance (2026-12-20, draft, not yet reviewed by the owner)

**Context.** Plan 14 asks for the specification of each scenario type, what it may claim and its validation, before the worker is built. Plans 12 and 13, on which the types stand, are not started.

**Decision** (`docs/SCENARIOS.md`).

- **Written now** is what needs no data: the kinds of claim (`count`, `computed`, `could`, `statistical`) and the words each allows, the keys every result carries in `scenario_run.summary`, the indicator list, the limits in both languages. Types 1 and 2 are specified provisionally, types 3 and 4 not yet.
- **Indicators say what was counted.** `people_affected` and its kin become `people_in_area`, `settlements_isolated` becomes `settlements_no_access`, `assets_failed_cascade` becomes `assets_affected`; `load_unserved_mw` is dropped. Each indicator says whether its rows may be added up.
- **Validation is written before the run**: the flood of August 2023 for type 1 (footprint from Copernicus EMS, reference from 112 interventions and the damage assessment), a signed detour and the cut-off upper Meža valley of the same flood for type 2. Marks trigger a search for the cause; a type stays *experimental* until its file in `docs/validation/` is merged.

## D-045: Plan 10 is closed; counts and entity links go to plan 12 (2026-12-20)

**Context.** After D-038 two things of plan 10 were not built: the nightly counts per type, municipality and day, and the links from events to entities. Both need the municipalities, road segments, plants and lines that plan 12 brings. All six acceptance checks of plan 10 had passed on the live system.

**Decision** (the owner's). The derived counts and the entity links move to plan 12 (part G, steps 15 and 16), and plan 10 is done. Until then an event names its municipality or unit only in `attrs`, and the count series of the connectors stay the source for counts.

## D-046: The old pages are not moved onto the API; the old site is retired with plan 15 (2026-12-20)

**Context.** Step D of plan 08 moved the four old pages (sensor map, catalogue, heat maps, jobs) onto `/api/v1` one call at a time behind a `useV1` switch, and one of the plan's six acceptance checks asked for them to work that way. When the step was about to start, the list of what those pages need and the API does not offer was: warnings (alerts come with plan 11), the catalogue's inventory of files, the heat maps' coverage, a jobs view readable without logging in, and the old string ids of sites. Each would be an endpoint built for a page that plan 15 replaces.

**Decision** (the owner's, 2026-12-20).

- The old pages stay on the old server's own endpoints until the web application of plan 15 replaces them; that application reads `/api/v1` from the start. Steps 11 to 13 of plan 08 and the check "the four old pages work with `useV1`" are removed. Plan 08 has five acceptance checks.
- Step 10 stays: Caddy in front, one origin for the API and the pages, whichever pages those are.
- No endpoint is added to `/api/v1` for the old pages. What the new pages need is decided in their plans (11 to 15).
- **Still owed before the old site is switched off:** the age of the supervisor's last sign of life, which atena's watchdog reads from the old `/api/jobs` without logging in (D-035), needs a place in the API, likely `/ready`. Until then the old server must keep answering that address.
- The old series store's retirement (plan 06 part F) follows the old site, not this plan.

## D-047: The web application is served on port 8443 of sentinel until there is an edge (2026-12-20)

**Context.** The application of plan 15 had no address: the old site holds `/` on ports 80 and 443 until its pages are replaced, and Caddy comes with plan 18. The owner asked for another port on sentinel and left the choice of it.

**Decision.**

- **Port 8443, HTTPS, served by the old site's process** (`soca_fm.dashboard --app-port 8443`, the job `dashboard`). It uses the same certificate, so a renewal reaches both ports, and it needs no job, no certificate and no forwarder of its own. On that port the process answers three things only: `/api/v1` is passed on to the API, a file of `web/dist` is sent, and every other address gets the application's page. Nothing of the old site is reachable there.
- **The application is built on sentinel** (`npm ci && npm run build` in `web/`, Node is installed there), by hand at a deployment that changes `web/`. `web/dist` is not committed. Without a build the port answers 503 and says so.
- **A login comes back through the old site.** The provider knows one address to return to, the one on port 443, and the session cookie holds for every port of the host. The application therefore names `/to-app/<page>` as the place to return to (build setting `SOCA_DT_LOGIN_RETURN=/to-app`), and the old site sends that on to port 8443.
- **A content security policy on that port**: own files only, styles inline allowed (the charts set them), no framing.

**Step B, what was chosen.**

- **A chart's range ends at the series' last value, not at today**, so an archive that ends in 2024 shows 2024. The default range is a year for daily series and a week for finer ones.
- **The file offered for download holds the values the chart shows** (same range, same resolution): that is the cap on its size. The whole history at full resolution is for the API.
- **Missing measurements are drawn as holes**: where two neighbours are more than one and a half steps apart, no line joins them. This is drawing, not downsampling; the values are the API's.
- **The first chart of an entity is the newest and finest series of its first quantity**; the others load when asked for.
- **"Events nearby" is a box of about 8 km around the entity**, the ten newest.
- **The operations page reads the supervisor's record as it is** (`/ops/jobs`), whose shape the API does not type; the page names the few fields it uses.

*Replaced by D-050 the same day: the application is on 443 and port 8443 was never taken into use.*

**Consequences.** Port 8443 must be open in the firewall of sentinel and reachable from where people sit; from outside the institute it may not be. With plan 18 the edge serves the application under the main address and this port, `/to-app` and the handler go.

## D-048: Spatial units from the GURS register; how an event names its entity (2026-12-20)

**Context.** Plan 12 begins with the administrative units (B1). The registry already had the 212 municipalities and 58 administrative units as entities without an outline, made from the names in the 112 and police series. Events could not be tied to them.

**Decision.**

- **Source.** The register of spatial units (RPE) of GURS through its open WFS, no login: municipalities, administrative units, statistical regions and settlements. GURS's general terms give all its data as CC BY 4.0 with the source named, so the source `gurs_rpe` is `public`. The layers are kept as served (GeoJSON, D96/TM), one file per layer; a layer on disk is fetched again only with `--force`, because outlines change a few times a year.
- **No second entity for a known unit.** The importer (`soca_fm.infra.units`) takes the entity that carries the register's identifier, else the one other sources made: a municipality by the name the 112 series use (`obcina:<slug>`), an administrative unit by the police files' name, a region by its name. All 212 municipalities and 58 administrative units of the live registry match this way; only settlements are new entities.
- **Codes are cross-references**: `gurs_eid` (18 digits, every unit), `gurs_obcina`, `gurs_upravna_enota`, `gurs_statisticna_regija`, `gurs_naselje` (municipality code times 1000 plus the settlement's), and `gurs_obcina_mid`: the older eight-digit identifier, which is digits 10 to 17 of the new one and which the 112 reports carry. All 212 identifiers in the 112 reports are found this way.
- **`attrs.register`** holds what the register says (identifier, code, date of its last change). The registry's sync rewrites `attrs` of the entities it knows, so `register` joins the keys it keeps (`registry/entities.py`, `KEPT_ATTRS`). It does not touch an outline it has no position for. The name of a known entity stays the registry's.
- **Statistical regions keep the registry's outline** (GISCO, 1:1 M), which `sync_regions` writes at every sync: two writers of one column would undo each other. The register's outline is used to find the region of a municipality and is not stored. To be settled when a map needs the exact regions.
- **Parents**: settlement → municipality (the register says it), municipality → statistical region (where its inner point lies), administrative unit → country. Containment of anything else is computed when asked (plan 12, step 3).
- **An event names its entity as its provider does** (plan 12, step 15): an importer of events may give `entity_key`, `"<scheme>:<code>"` of `entity_xref`, and the upsert looks the entity up. A code the registry does not know leaves the event unlinked and is no error, so the importers work before and after a register is in. The 112 report gives `gurs_obcina_mid:<MID>`, the live list `obcina:<slug of the name>`. Events already stored get their municipality when their files are read again (`events backfill --kind interventions --again`).
- **Entity types.** `entity_types.csv` has the types of plan 12, part A. `border_crossing` becomes critical, as the plan marks it. `supply_area` (D-043) waits for the owner's review of the dependency model.

**Not decided here.** Police accidents and road events get no `entity_id` yet: an accident belongs to a municipality and to a road segment, and `event` has one column. With the outlines in, the municipality of any event with a place is a spatial join.

## D-049: Anomaly detection is a plan of its own (21), tied to the rules engine as forecasting is (2026-12-20, draft)

**Context.** Anomaly detection existed only as an optional last part of plan 13 (`off_forecast`: a value outside the forecast's interval) and as one row in plan 19. The data-quality kinds of plan 11 (`stale`, `range`, `flatline`, `spike`, `gap`, `neighbour`) need no idea of what is usual, so a drifting sensor, or a quiet motorway on a working morning, passes all of them. The owner asked for a plan, linked to plan 11 the way forecasting is.

**Decision** (the plan is the owner's request; its content is a draft and not yet reviewed).

- **[Plan 21](../plan/21-anomaly-detection.md)**, phase 3. It delivers expected bands (quantiles per series and calendar slot, from history; or the interval of a short-lead forecast; later a model's score). Plan 11's engine evaluates them as one rule kind, `unexpected`, and owns the alerts: no second engine and no second alert table.
- **Two outcomes, two words.** Outside the band while neighbours are inside is *suspect*: class `data`. Outside together with the neighbours, or explained by an event, is *unusual*: class `hazard`, level `info`, rolled up per area. No new alert class.
- **Such a verdict never suppresses a hazard alert**, unlike `range`, `flatline` and `spike` (plan 11 step 7): a flood is the most unusual value a gauge shows.
- **`off_forecast` moves** from plan 13 part F to plan 21 and is built once, there.
- **No history of scores is stored** at first: alerts keep what fired, and a past score can be recomputed from data before its date. To revisit if plan 19 wants scores as training input.
- **Nothing is enabled before the evaluation** of plan 21 part E: injected faults, a one-year replay against a budget of alerts, and known days.

**Open, for the owner:** the first set of quantities, the budgets of alerts, and whether *unusual* may ever be more than `info`.

## D-050: The web application takes ports 443 and 80; the old pages are removed (2026-12-20)

**Context.** D-046 said the old site goes as a whole when the application replaces it, and D-047 put the application on port 8443 meanwhile. The owner then asked for the application on the default ports and for the old pages to be removed now, before the application has a map.

**Decision.**

- **The process of the job `dashboard` serves the application at `/`** on 443, with 80 redirecting, and keeps what is not a page: the redirect and HSTS, the certificate and its renewal, the forwarder of `/api/v1` (D-040), the tile proxy for the map to come, and the two answers the machines ask for (`/api/jobs` for atena's watchdog, `/api/alerts` for the supervisor's check of its own site). Port 8443, `--app-port`, `/to-app` and the build setting `SOCA_DT_LOGIN_RETURN` go: a login returns straight to the page.
- **Removed from the code**: the four pages (`dashboard/static`), their endpoints (`/api/status`, `/api/progress`, `/api/history`, `/api/rescan`, `/api/sensors/*`, `/api/heatmaps*`, `/api/catalogue/*`, `/api/jobs/log`, `/ops-login`), the threads that fed them (inventory scan, series store and profile builds, sensor index, tile prefetch, download planner) and the modules only they used: `sensors`, `catalogue`, `heatmaps`, `heatmap_sources`, `grids`, `climate_grids`, `road_net`, `road_segments`, `series_store`, `profile`, `plainpickle`, and the class `collect.Inventory`.
- **The operators' token of the old site goes with it** (`SOCA_FM_OPS_TOKEN`, `SOCA_FM_OPS_NETWORKS`). Operators' data is behind the login and the role operator, through `/api/v1/ops`.
- **Kept though no page uses it now**: `dashboard/progress.py` (the scheduler's job `plan` calls its `plan()`), with `schedule.py`, `dashboard/jobs.py` and the rest of `collect.py`, which make the table "still to download". Whether that table returns through the API or the code goes is decided with the operations page.
- **Dropped from view by the owner's instruction, not replaced yet**: the sensor map with warnings above thresholds, the ten heatmaps (D-024), the download progress table and the growth chart, the old catalogue's coverage and profile views, "rescan now". Plan 15 lists them under its first acceptance check with the plan that brings each back, or none.

**Consequences.** Until plan 15 step C there is no map on the site. The process no longer reads `data/raw` or builds anything, so it starts in a second and holds little memory; nothing writes `data/dashboard/series_store`, `filecache.pkl`, `inventory.json`, `history.jsonl`, `profiles` or `heatmaps` any more, and they stay on sentinel until the owner says to delete them. An old address of a page (`/sensors/`, `/jobs/`) now shows the application's "not found" page; an old `/api/...` address answers 404.

## D-051: Rules engine: what an alert is, and where the plan's text was changed (2026-12-20)

**Context.** Plan 11, parts A and B. The plan fixed the vocabulary and the state transitions; writing them showed four places where its text could not be followed as written, and several choices it left open.

**Decision.**

- **Every step of a family has its own alert.** The plan said that a higher rule of the same family closes the lower alert into itself, and its acceptance check asks for exactly one alert per gauge and level with a correct start and end. On a falling river the two contradict each other: either the second level gets a second alert on the way down, or the third stays open while the river is at the first. So the alerts are nested: the first level from its first value above to its end, the second and third inside it. The news follows the top step: `opened`, then `escalated` (with `evidence.escalated_from`); a step that opens or ends under an open higher one says nothing; the end of the top step names the step that goes on (`still_open`).
- **The time of an alert is the time of the data.** `opened_at` is the first value at which the rule fires (for "three days in a row" that is the third day), `closed_at` the first value of the stay below. An alert ends when the values stayed below `value - hysteresis` (5 % unless the rule says otherwise) for one period of the rule, at least 30 minutes. Without fresh values it is kept and marked (`evidence.stale_since`) and ends after four times the rule's `max_age` with the reason `no data`.
- **What began and ended before a pass saw it is history, not news**: it is written as a closed alert and nobody is told.
- **A threshold of level `info` opens no alert.** It is a line in a chart (the daily limits and the ozone target), as `limit` was.
- **High-water levels come from the series, not from the entity** (`value_from = series_meta:high_water.N`). ARSO publishes them for the station's leading quantity only, and the registry keeps them where the feed has them, in the series' record. An entity attribute would not say whether the numbers are a discharge or a level. `entity_attr:<name>` is implemented for values that do belong to a thing.
- **A daily value ages from the end of its day**: 32 hours after it, which is the old 56 hours from the label.
- **A suspect sensor announces nothing.** While a `range` or `flatline` alert is open on a series, its values take no part in hazard rules; a hazard alert that began inside the suspect values ends at once (reason `suspect data`), an older one waits for values that can be trusted. The data alert lists the rules it holds back (`evidence.suppresses`).
- **`range` and `stale` are judged from `series_latest` alone**, one statement each, whatever the number of series; `flatline` and the thresholds read the values of the series that changed, one statement per family. Only a fresh value opens a `range` alert.
- **Many silent series of one source are one alert about the source** (a fifth of its live series, at least ten: subject `source:<name>`), and no new alerts about its series meanwhile. This holds whether or not the scheduler's "feed silent" is in the table yet. A series silent for more than seven days is given up: nobody waits for it.
- **`flatline` only for official air and radiation series; `stale` only for the sources that publish current data.** Both from the dry run on the live database (state in plan 11): a calm river is flat for hours, and an archive is "stale" by nature.
- **Two evaluators take turns per rule and subject** (an advisory lock inside the transaction); the unique index of plan 04 stays as the guard behind it. A message is a job in the queue `notify` with the key `alert:<id>:<what>`.

**Not done here.** The `threshold_exceedance` event of step 8 and the area roll-up of step 9 wait for a source row of the engine and for `located_in` (plan 12). The old `thresholds.py` and `thresholds.csv` stay until the API serves the rules of a series (step 17); a test keeps the two tables equal until then.

**Consequences.** One pass over everything takes 15 s on sentinel; a pass over what one load brought reads a few hundred series. The engine is not a service yet: the plan asks for a replay over history first (part D), and nobody reads the queue `notify` before part C.

## D-052: Plan 08's checks are closed on brief runs; the alerts budget goes to plan 11 (2026-12-20)

**Context.** Plan 08's latency check named five budgets; the fifth, `alerts?state=open` under 50 ms, is for an endpoint that plan 11 builds. The other checks asked for a run during a poll and for the access rules on sentinel.

**Decision** (the owner's rule: what a plan cannot measure and a later plan can moves to the later plan).

- The alerts budget is an acceptance check of plan 11. `scripts/api_latency.py` gets the fifth question there.
- The four other budgets, the run across a poll and the access check were measured on sentinel on 2026-12-20 and are ticked with their numbers in plan 08. They are brief runs (three requests per question; six minutes across a poll), as the owner decided for all plans; a day of measuring is a candidate of plan 20.
- Limits said beside the ticks, not hidden by them: the access check on sentinel was made as nobody, since no logged-in account without a grant exists there yet (the tests cover that case); `sunseed` has no values loaded; the API runs as one worker.

*This decision was first merged as D-050 (pull request 61) and was lost from this file, with the ticks it explains, when a later change was merged over it; it is restored here under a free number.*

## D-053: Plan 08 is closed; the edge goes to plan 18, interchange to plan 11, the watchdog reads `/ready` (2026-12-20)

**Context.** With its five acceptance checks ticked (D-052), plan 08 still listed three things that were never checks: Caddy in front (step 10), the interchange formats (step F, "after phase 2, listed here for completeness"), and a home for the supervisor's sign of life that atena's watchdog read from the old site (D-035, D-046).

**Decision.**

- **Caddy is plan 18's.** Its step 5 (the Caddyfile) and step 26 (the edge) already describe it, on a machine that plan decides; plan 17 moved its own edge step there for the same reason. On sentinel the web server of the job `dashboard` stands in (D-040, D-050). Step 10 of plan 08 is struck with a pointer.
- **Interchange is plan 11's**, in its part "Presentation and exchange": CAP 1.2 was already there, the SensorThings facade is listed beside it without a check of its own.
- **`/ready` carries `supervisor_age_s`**: seconds since the scheduler of the machine wrote its state, null when it never did. It is public, like the `age_s` of the old `/api/jobs`, and says nothing else about the jobs. It is given also with status 503, since the watchdog must tell "the database is down" from "the supervisor is down". It is read from the supervisor's state file, not from the database.
- **atena's watchdog asks `/api/v1/ready` first** and the old `/api/jobs` when the API does not answer, answers 404 or 502, or does not carry the field. So the order of deploying the two machines does not matter, and the old address may go when nothing asks it any more.
- Plan 08 is done. New endpoints belong to the plans that need them.

## D-054: The operations pages show both machines; the supervisor measures its machine (2026-12-20)

**Context.** The owner asked for hardware, the processes on each server and their state, and a board of the live services. The supervisor's record had one free-space number and no hardware; atena was known on sentinel only as four job states copied every 30 minutes.

**Decision.**

- **The supervisor measures its own machine** (`jobs/machine.py` → `data/jobs/machine.json`): facts (processor, cores, memory, system, boot), use now (processor, memory, every fixed disk with the data disk marked, load on Linux), the processes of its jobs with what they started, Python processes of the project it did not start (command lines cleaned like log lines), and the eight largest processes by memory, names only. A point every 5 minutes for a day. It runs in a thread of the supervisor, because on Windows asking every process for its memory takes seconds; the ranking by memory is made every 5 minutes for the same reason.
- **`psutil` becomes a dependency.** Without it a machine records only its disks, so nothing breaks before it is installed.
- **atena is asked by sentinel over ssh**, every 5 minutes (job `peer_status`), with the ssh that `pull_backup` already uses. atena serves nothing and accepts no connection it did not have. The last answer stays when atena is silent, with the reason, and the page says how old it is.
- **One endpoint, `GET /api/v1/ops/machines`** (scope `ops`), gives both machines with their supervisor's records and the database server (version, size, connections, since when it runs, loader lag). `/ops/jobs` stays as it is.
- **The pages:** Machines (meters, a day of processor, memory and free space, the database, all open problems of both machines), Live services (every live service on both machines side by side: health, age of the newest data against its period, the last runs, late feeds by name), Processes, Jobs and logs (with the downloads), Loader. Logs are sentinel's only.

**Consequences.** Logs of atena and process control (restart, pause) are not on the page; they stay on the command line. The supervisor on sentinel spends a few seconds of a thread every 5 minutes on the ranking. A machine's clock is shown as the supervisor measured it (hourly).

## D-055: The river network: segments in a table of their own, watercourses as entities, gauges placed by name (2026-12-20)

**Context.** Plan 12 step 4 asked for `river_reach` entities linked by `upstream_of`, each gauge put on the nearest reach within 200 m. Three things were found when the source was looked at. The hydrography of DRSV (CC BY 4.0, the whole register as shapefiles, replaced about weekly) has 407 thousand segments of watercourses: far too many to be entities. It is clean: every segment is drawn in the direction of flow and ends exactly where the next begins, and names its watercourse (`VODE_ID`). And of the 478 river gauges with a position, 277 carry the position of their settlement and not their own, because ARSO's map service with the official coordinates has not answered for weeks; a rule of 200 m places 248 gauges.

**Decision.**

- **Source: DRSV hydrography**, connector `drsv_hidro`, the files kept under the date the server gives for them, so a newer download never overwrites an older one. ARSO's map service is down and DRSV's (geohub.gov.si) refuses automated clients; neither is used. EU-Hydro stays the fallback that was not needed.
- **Segments are rows of `river_edge`** (migration 0012), with the node each starts and ends at; two segments share a node when their end points are equal to the centimetre. The table is replaced whole at an import; `register_import` says which file it holds. Ditches (the second shapefile of the same zip, 130 thousand) are left out.
- **A watercourse with a name is an entity**, of a new type `watercourse` (4,875 of 72,211; code `drsv_vode:<VODE_ID>`), called by the name most of its length carries. `river_reach` stays in the type list unused: a reach between two gauges or confluences may be wanted later, but nothing needs it as an entity now, and a watercourse is not a reach.
- **Shapefiles are read by 100 lines of our own** (`infra/shapefile.py`) and not by GDAL: lines and text attributes are all the registers need, and GDAL on Windows is a dependency every machine would carry.
- **A gauge is placed by the name of its water**, and the reach depends on how well its position is known: 200 m for a gauge whose own position is known, 2 km for one known only by its settlement, which is then put on the point of that river nearest to the settlement and says so (`attrs.position = 'settlement'`). A gauge with no watercourse of that name in reach is not placed; the command lists those. On the register of 2026-12-14 that places 398 gauges (188 by their own position, 210 by their settlement); 80 with a position are not placed (a settlement of the same name elsewhere, a name spelt differently, lakes) and 162 have no position.
- **Relations** carry `source = 'derived:river_network'` and `attrs.confidence = 'derived'`: gauge `measures` watercourse, gauge `upstream_of` the next gauge downstream with `river_km_between`, watercourse `upstream_of` the watercourse it ends in. The importer owns the relations of that source and removes those that no longer hold; others are not touched.

**Consequences.** The order of gauges along a river holds between settlements, not within one, while positions are those of settlements, and the kilometres are then good to a kilometre or two. When ARSO's coordinates arrive (the job `arso_hydro --mode stations --wait-wfs` waits for them), `python -m soca_fm.infra rivers` places the gauges anew; nothing else has to change. The table costs about 290 MB. Catchments (the other half of B2) are not imported yet.

## D-056: Replay of the rules; the engine runs, quietly (2026-12-20)

**Context.** Plan 11, part D: before a rule is switched on it is run over history. The plan asked for a scratch schema. The replays it names met what the database holds: no river values finer than a day before November 2026, no air-quality history in `obs` before 11 December 2026.

**Decision.**

- **A replay writes into temporary tables**, copies of `rule` and `alert` that stand in front of the real ones for one connection and end with it. No right to create a schema is needed, nothing is left behind, and no mistake in the code can reach the real tables by their plain names. The report is made before the connection ends and sets the replayed alerts beside the real ones of the same time.
- **A replay takes the time of a value as the time it became known**, for a mean the end of its period: on the morning of a day nobody knows its mean. The service allows an hour ahead for clocks that disagree; a replay allows nothing.
- **A reading is compared with readings.** A rule without an averaging period (high water, dose rate) holds for series of instantaneous values only. `--daily-means` lifts this for one replay: a daily mean above a level proves that the level was passed that day, misses a short peak, and gives beginning and end in whole days. That is how the floods of August 2023 were replayed.
- **What a station publishes with one series of a quantity holds for its other series of that quantity**: the high-water levels of the live feed for the same gauge in the archive (the old pages did the same for their lines).
- **`flatline` counts only values above a floor** (10 µg/m³ for PM, NO2, SO2 and ozone, 1 mg/m³ for CO, none for the dose rate). Ozone on a winter night and SO2 at a background site rest at the detection limit for hours: 26 false alerts in ten days without the floor, none with it. A stuck sensor matters where it could hold a hazard alert up or fake one, and every hazard threshold is far above the floor.
- **The engine becomes a service of the scheduler now, started with `--quiet`**: alerts are written and nobody is told. The replays gave no reason to hold the thresholds back, and an alert table that fills from today is what parts C and E need to be built against. `--quiet` goes when the worker of part C reads the queue `notify`.

**Consequences.** `python -m soca_fm.rules replay` is the tool for every later change of `rules.csv`. The mark "not ready" (more than 5 alerts per station and year, or 1,000 at once) is arithmetic over the replayed stretch: over ten days chosen for their smog it says little, and the report says so. The 282 open `range` alerts of the first pass are faults of the semantic table and end when plan 05 corrects the ranges.

## D-057: Forecasting, first part: what a model may see, where runs and back-tests are kept, how skill is counted (2026-12-20)

**Context.** Plan 13 was started. The live store was looked at first (read only): no forecast of anybody is in `forecast_value` yet (the ECMWF runs are files under `data/raw`, the source is registered, the loader had not brought them in; its backfill did so later the same night, after this look); the live hourly feeds are days old (`arso_live` rivers since 2026-12-18, air since 2026-12-11, traffic counters since 2026-12-18); the hourly river pages of `arso_hydro` cover 2026-11-17 to 2026-12-17; ELES has hourly values since 2014. The plan left open, or had wrong, the points below. This is the evaluation design the plan asks a careful reader for, so it is written out.

**Decision.**

- **The grid.** A grid point `e` stands for the step `(e - step, e]`. A value belongs to the step in which the time it describes ends: an instant at its time stamp, a mean labelled by the start of its period at `ts + period`, one labelled by the end at `ts`. A step's number follows the series' statistic (last, mean, sum). A step with fewer than three quarters of the values of a regular series (all of them for a sum) is missing. Nothing is interpolated. Series labelled by local day, or with a period longer than the step, are refused.
- **What was known.** A value enters a context only if its time ended at or before the issue time. A live run uses what the store holds. A forecast for a past issue time (a back-test, or a run made late) counts a value as known from the end of its step plus the **publication lag** of its source, a table in `targets.yaml` measured from `series_latest` on 2026-12-20 (ARSO live 1 h, ELES 7 h, ELES 15-minute data 3 h). One function builds both; they differ in that table only.
- **A limit that cannot be removed:** the store keeps the newest version of a value. A source that corrects its values later looks better in a back-test than it was on the day. `eea_aq` stands in for the ARSO live air feed in back-tests under the live feed's lag; its verified values would in truth come months later.
- **History series.** The live feeds are too young to be a context. A target may name older sources (`history`): the same quantity at the same entity, used only where the target itself has no value, each under its own label rule and lag. If a source has several such series for a target, none is used. How many steps came from history is kept with the run.
- **Forecasts of others as covariates** (`dataset.as_issued`): for every series the newest run whose issue time **plus the time the provider needs to publish it** is not after our issue time. The plan said "the latest run issued before `issue_time`"; a provider's issue time is the nominal start of its run and its files come hours later, so that rule would have let a back-test see a run six or seven hours before anybody could. The function exists and is tested; no model uses covariates yet: none were in the store when this was written.
- **A run** is one row of `forecast_run` per model and issue time, as the schema has it; the groups it has covered are named in `inputs.groups`, each with its context window, missing shares, code commit and timing. A group is written once per model and issue time, in one transaction. No change to `forecast_run` was needed, and the loader's own insert of provider runs is untouched.
- **Where a forecast stands.** `valid_ts` is the time stamp the target series itself would carry for that step (the start of the step where the series labels periods by their start, the end otherwise), so a forecast lies on its observations without a shift.
- **Quantiles:** 0.01, 0.05, 0.1, 0.25, 0.5, 0.75, 0.9, 0.95, 0.99. The outer two are what plan 21 asks of a short-lead forecast.
- **A series without enough context is left out for every model alike** (too few known steps, or its newest value too old), so that models are compared on the same cases. A model's answer for a step is all its quantiles or nothing; it is clipped to the valid range of the quantity and its quantiles are put in order.
- **Baselines.** Persistence and seasonal naive take their quantiles from the context: the spread of the differences at the same distance, centred on their median, so that the median forecast is the textbook value. Fewer than 30 differences: no forecast.
- **Back-tests write files, not a scratch schema** (`data/forecast/backtest/<group>/<period>/`: forecasts, scores in the columns of `forecast_score`, the skill table). A back-test forecast was never issued and does not belong in `forecast_value`; the application role may not create schemas; and files are what goes into a pull request or to plan 19.
- **Scores compare like with like.** `forecast_score` (migration 0013) has the plan's columns and three more: `n_all`, `mae_ref`, `pinball_ref`. A model is compared with the reference (seasonal naive) on exactly the cells for which both gave a forecast and an observation exists; the reference's errors on those cells stand in the same row. Skill is formed per series and joined by the geometric mean (PROPOSAL §6): series differ in size by orders of magnitude. `lead_bucket` is the first hour of the bucket (1, 7, 25, 49, 73). `crps_approx` is twice the pinball loss integrated over the quantile levels by the trapezium rule.
- **One file, one line** adds a model: `models/<name>.py` with `make()`, and its name in a group of `targets.yaml`.
- **Nothing runs on a schedule yet.** `python -m soca_fm.forecast run --due` is what a service will call; it is not in `services.py`, and migration 0013 is not applied on sentinel. On sentinel the code only read the database, from a worktree of its own.

**How much a schedule would store.** Rows of `forecast_value` a day **for each model**, with nine quantiles:

| Group | Series | Horizon | Hourly | Every 6 h |
|---|---:|---:|---:|---:|
| power | 6 | 168 | – | 36,000 |
| rivers | 329 | 72 | 5,117,000 | 853,000 |
| air | 66 | 72 | 1,026,000 | 171,000 |
| sea | 4 | 72 | 62,000 | 10,000 |
| traffic | 1,552 | 48 | 16,091,000 | – |

The plan's hourly schedule for rivers and air, with four models, is about 25 million rows a day; all of `obs` is about 400 million. `targets.yaml` therefore says every six hours for rivers, air and sea (about a million rows a day for each model, 0.8 thousand million a year for the two baselines), and traffic is off.

**First numbers** (baselines only, read from sentinel on 2026-12-20; rivers, air and sea over two quiet weeks, 2026-12-02 to 2026-12-15, every six hours; power over 53 days; skill of persistence against seasonal naive by MAE, and the share of observations inside the 10–90 % band of seasonal naive):

| Group | Series | 1–6 h | 7–24 h | 25–48 h | 49–72 h | Band of seasonal naive |
|---|---:|---:|---:|---:|---:|---:|
| rivers | 326 | +0.64 | +0.22 | +0.16 | +0.10 | 95–97 % |
| air | 48 | +0.31 | −0.02 | −0.00 | −0.08 | 67–70 % |
| sea | 3 | +0.14 | −0.34 | −0.21 | −0.10 | 87–95 % |
| power | 6 | −0.76 | −0.08 | −0.48 | −0.63 | 70–79 % |

They say three things. For rivers the stronger naive forecast is persistence, not seasonal naive: a model for rivers must beat both, whatever the skill column is measured against. For power the newest ELES value is seven hours old at issue time, which is why "the last value" is so poor in the first hours. And the bands taken from the context are too wide for rivers in quiet weather and somewhat narrow for air: calibration per lead (the plan's conformal step) will be needed. These are not the plan's 30-day tables, which also ask for ETS and Chronos-2.

**Over a year, on the archives** (added after the owner's answer to the second question below; sentinel, read only, files only; skill of persistence against seasonal naive by MAE):

| Group | Period, issue times | Series forecast | 1–6 h | 7–24 h | 25–48 h | 49–72 h | beyond | Band of seasonal naive |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| power | 2025-12 to 2026-11, 302 | 6 | −0.38 | −0.44 | −0.66 | −0.77 | −0.84 | 77–78 % |
| air_history (EEA, hourly) | 2025-12 to 2026-11, 302 | 58 of 80 | +0.11 | −0.15 | −0.11 | −0.13 | – | 78–79 % |
| rivers_daily (ARSO archive) | 2023 to 2024, 102 | 384 of 1,175 | – | +0.76 | +0.56 | +0.44 | +0.29 | 73–74 % |
| groundwater_daily (ARSO archive) | 2023-01 to 2025-09, 72 | 143 of 580 | – | +0.96 | +0.93 | +0.90 | +0.47 | 74–78 % |

Over a year the bands hold 73 to 79 % of the observations, inside the plan's 70 to 90 %: the 95 % and 67 % of the two-week runs were the short window. For rivers and groundwater persistence is the naive forecast to beat, for power and air seasonal naive. Most series of the two ARSO archives ended before the test years, hence the counts. The lead buckets were made for hourly targets: for the 90 days of groundwater nearly everything falls into "beyond", so daily groups need buckets of their own (days and weeks) before their tables say much. The daily archives are validated data that came a year later; these runs ask what a model would have done had each value arrived the next day.

**Rivers, summer 2020** (added 2026-12-21, once the crawl of ARSO's pages was in the corpus, D-026; group `rivers`, the crawl as history; 66 issue times from 2020-06-25 to 2020-09-11, 292 to 307 of 329 series): skill of persistence against seasonal naive by MAE +0.60 (1 to 6 h), +0.15 (7 to 24 h), +0.07 (25 to 48 h), +0.02 (49 to 72 h); the band of seasonal naive holds 76 to 79 %. In December 2026 the same group gave +0.64, +0.22, +0.16, +0.10. This is the only hourly record of the gauges besides the last 30 days: a second test period, too short to train on.

**Open, for the owner.**

1. What is kept of a run, and how often rivers and air are issued (the table above). Candidates: six-hourly as now; hourly with a shorter horizon; only gauges that have high-water levels; the outer quantiles only for short leads. **Decided by the owner, 2026-12-21:** a run is kept whole (every step, all nine quantiles) for 90 days; after that only the forecast itself, the median, at the lead times 1, 3, 6, 12, 24, 48 and 72 h stays, for good (`retention` in `targets.yaml`, `forecast/retain.py`). This is the one exception to "a stored forecast is never changed or deleted": rows go, no value changes, and the run records it. The scores are made while a run is whole and are kept for ever; the bands of an old run cannot be scored anew. The groups stay at every six hours: rivers then hold about 77 million rows of whole runs for each model at any time, and add about 9,000 rows a day for good.
2. Whether the first groups may start running on sentinel (a service, migration 0013), baselines only, so that scoring has something to score by the time better models come. **Answered 2026-12-20:** there is plenty of history, and models are to learn and be tested on it, not on the live feeds alone. So the archives became groups of their own (below), and live runs are not needed for the models to have something to stand on; when they start is still to be said.
3. The ECMWF runs were loaded the same night, after this part was written. Covariates, the nearest-point selection and the leak test with the `oracle` label are therefore the next step, no longer blocked.
4. Whether the forecasts run straight from the scheduler (a job every few minutes that issues what is due) or through the `job` queue as PLAN.md §3.2 says. The first is less machinery while a cycle takes seconds on the CPU; the queue earns its place when the GPU is shared. **Decided by the owner, 2026-12-20: through the `job` queue**, as PLAN.md §3.2 has it. The scheduler puts a job in for every group that is due, a worker takes it; `forecast run --due` stays as the way to do the same by hand.

## D-058: The catalogue as a graph, and Parquet downloads for people of IJS (2026-12-20)

**Context.** The owner asked for the catalogue to work as the old one did: from a theme to a source with pictures on the way. They also asked that IJS users may download the data as Parquet, with a group made if needed. The old catalogue read files on disk and went with the old site (D-050).

**Decision.**

- **`GET /api/v1/catalogue`** counts the series the caller sees by domain, quantity and source: a few hundred rows, made in well under a second from the registry. With `source`, it also lists that source's variables with their series, values and time span, at most 200. `q` searches the key, the provider's variable, the quantity's names and the place's name. `/series` accepts the same search and the filters `domain` and `variable`.
- **The page:** a graph of columns (field → quantity → source → variable) with bands for the paths the series take, counts on every node, and the choices in the address. Below it are the matching series, and while nothing is chosen, all sources with licence and coverage. A source's page shows its variables over time.
- **Who may download:** a person whose account has the institution `IJS` (or `JSI`), and every admin. No new group: the institution is already on every account, and grants by institution already exist (D-033). The list is `DOWNLOAD_ORGS` in `auth/access.py`. `/auth/me` says `may_download`.
- **`GET /api/v1/download`** writes the selected series (by the same filters, or by ids) as one Parquet file: `series_id`, `key`, `ts` (UTC), `value`, zstd. Flagged values are left out. The file's metadata holds the units and the attribution. It is limited to 5,000 series and 100 million values (by the registry's counts). It reads 200 series at a time into a spooled file. Only what the caller sees is in it. `pyarrow` becomes a dependency of the base install.

**Consequences.** A large download holds one API worker while it is written. The limits keep that to minutes; a queue of exports is for later, if people need more. The value profiles of the old catalogue (histograms per source) are not back yet. They stay with plan 16.

## D-059: The road network from the cadastre of public infrastructure, fetched through JGP (2026-12-20)

**Context.** Plan 12 step 5 named the NAP segment geometry (`road_net.py`), DRSI road sections and OpenStreetMap. `road_net.py` went with the old pages; the 105 thousand FCD segments in the registry have no geometry. DRSI's digital axis of state roads is on OPSI as "not publicly accessible, reuse for research only". OpenStreetMap is share-alike. GURS's cadastre of public infrastructure (ZK GJI, CC BY 4.0) holds every public road as lines reported by its managers, with the road's category and section, and the structures on them. Its WFS refuses whole-country requests and points to GURS's download application JGP, where the file of the whole country is prepared about weekly (100 MB).

**Decision.**

- **Source: the cadastre's roads, through JGP**, connector `gurs_kgi`. The application's own interface is used the way the application uses it (`result` names the prepared file and its date, `file` gives a short-lived address). A file is kept under the date in its name, so a newer one never overwrites an older one. Fetched by hand.
- **Road axes are rows of `road_edge`** (migration 0014), with the node at each end; two lines share a node when their ends are equal to the centimetre, as for the rivers (D-055). Not directed: the cadastre does not say what is one-way, and motorways are drawn per carriageway. All axes are kept, forest roads and paths too; `public_road` marks the categorised public roads (classes 1 to 13), and the graph's checks are on those.
- **Bridges and tunnels are entities** (types `bridge`, `tunnel`, code `gurs_gji:<EID>`), from the structures of the same file: bridge, overpass, viaduct, road on piers, footbridge; tunnel, gallery, cut-and-cover. Underpasses and railways over a road are not entities of the road. This is register B9, without deriving anything.
- **No travel times yet.** A free-flow time would be a speed assumed per class; the live FCD travel times come when the FCD segments get a geometry. The graph answers distances, reachability and single points of access.
- **No routing extension in the database.** A shortest path is a Dijkstra in Python over the 135 thousand public edges (0.3 s); pgRouting can come when the scenario worker needs many paths.
- **The reference of the check** is the car route between Prešernov trg in Ljubljana and Glavni trg in Maribor on the OSRM demo server (OpenStreetMap), 125.7 km, asked once on 2026-12-20 and written into the code; the check does not ask it again.

**Consequences.** On the file of 2026-12-19: 155,691 road axes (62,590 km), of them 135,333 public (39,997 km); the largest connected part holds 98.41 % of the public length (957 parts; most others are short pieces whose ends miss by under a metre: at 0.5 m it would be 99.1 %, but no tolerance is added); Ljubljana to Maribor is 124.7 km, 0.8 % under the reference; 7,290 bridges and 129 tunnels. Some names in the cadastre were read once in the wrong code page by a manager; the importer turns them back.

## D-060: The application's look: light and analytical, one accent, fields by colour (2026-12-20)

**Context.** The owner asked for the application to look like a professional, serious tool, with as little on screen as possible (the language switch, for one), more room, and colour in the catalogue. They chose a light analytical look over a dark control room.

**Decision.**

- **Light first.** A cool grey canvas, white surfaces with hairline borders and no glass or gradients, deep navy text. The dark theme stays as a choice, stepped from the same system. Without a stored choice the system's preference decides.
- **One accent, the Soča's teal** (`#007c78`), for links, the current page, focus and primary actions only. Status colours are fixed and always carry a word beside them.
- **Public Sans** (a typeface made for public-sector software) with tabular figures, in place of Inter. Sentence case throughout.
- **The frame:** a sidebar with the mark, icon and name per page, and the person at its foot. Language, theme and logging out are in the person's menu (for nobody: beside "Log in"). Without a stored choice, the language follows the browser: English for English browsers, else Slovenian. The header bar is gone except on narrow screens.
- **Fields by colour:** the catalogue's fields fall into seven families (water, weather, air, energy, mobility and safety, earth observation, society), each with a fixed slot of the validated categorical palette (dataviz reference). The graph's nodes and bands, the sources table and a source's coverage chart wear them. A legend names them, and every coloured mark also says its name, so colour is never the only cue.
- **Room:** larger margins and gaps, taller table rows and controls; the tokens keep their names so every page follows.

**Consequences.** The palette lives in `web/src/tokens.css`; a page that needs a colour takes a token, never a literal. A new domain belongs in a family in `components/catalogue/fields.ts`; otherwise it shows as "other".

## D-061: Notifications of alerts; the radiation rules judged as the network judges itself (2026-12-20)

**Context.** Plan 11, part C and step 4. The replay of 2025 (D-056) showed that the radiation thresholds as ported from the old pages would have sent 117 alerts in a year, none of them a hazard: the yearly test of each probe with a source, one meter at a time for half an hour, and radon washed down by rain.

**Decision.**

- **Two conditions more for a threshold**, as columns of `rules.csv` and keys of `rule.params` (no migration): `hold`, how long a reading must stay above (a silence longer than that begins the count again), and `together`, how many series of the rule must be above at once (each within an hour). The dose-rate warning holds for an hour; the alarm needs three meters, as the network's own alarm does.
- **The worker of the queue `notify` sends; subscriptions say to whom.** A subscription names classes (default hazard), a least level (default warning), optionally quantities, a language (default Slovenian) and quiet hours. Area filters wait for `located_in` (plan 12). A Slovenian message names the quantity in English where the registry has no Slovenian name yet.
- **One message per change of an alert and recipient** (the unique index of `notification`); a job that is tried again sends only what failed. **At most 10 messages an hour to one recipient**, then one digest. **A reminder once a day** for an alarm that stays open and that nobody acknowledged; acknowledging stops it and leaves the alert open.
- **Quiet hours let alarms through and drop the rest.** What falls into them is not sent later: the alert page has it, and a morning burst of stale warnings would teach people to ignore the mail.
- **Hazard alerts go to subscriptions marked `team` only, until `SOCA_FM_RULES_OUTBOUND` is set** (PLAN.md O-5). Every hazard message says that the operation is a test.
- **The scheduler's problems stand in the alert table as system alerts but are not notified**: the scheduler mails them itself, and must go on doing so when the database is away (step 4). A state file older than five minutes ends nothing: the scheduler is then down, and atena says so.
- **A webhook's secret is kept in its subscription's filter** and printed once when the subscription is made; it signs the body (HMAC-SHA256, header `X-Soca-Signature`). SMS is an interface without a provider.
- **The notifier runs as a job now; the engine stays `--quiet`.** Without jobs on the queue and without subscriptions the worker sends nothing. Telling begins when `--quiet` is taken from the job `rules` and somebody has subscribed: a decision of the team, not of a deployment.

**Consequences.** The acknowledgement is a command now and becomes `POST /alerts/{id}/ack` with part E. Notifications outside the team need `SOCA_FM_RULES_OUTBOUND=1`, after the alerts have been watched by the team for a while.

## D-062: The overview and the map: drawn by the browser from three small answers; tiles from Esri and OpenStreetMap (2026-12-21)

**Context.** The owner asked for an overview of what the twin knows now (sensors, heatmaps, events) and for the map page of the old site back: a tree of layers, search, "live only", a place's series and chart beside the map, heatmaps, and a fading veil outside Slovenia over OpenStreetMap.

**Decision.**

- **The overview is the first page.** Under the store's counts, a map of Slovenia drawn as SVG from outlines (no tiles), with one layer at a time: stations by their newest value (only those measured in the last day; classes by quantiles in one hue, temperatures in seven classes around 0 °C, cold to warm with a grey middle), or the last day's events per cell of a 0.05° grid. Beside it the last 24 hours by kind of event and the latest events (lightning counted, not listed); below, a week of events by hour as a heatmap. Every colour has a legend, a hover tells the number, and the stations can be shown as a table.
- **The map page** keeps the old page's way of working: a tree of kind of data (measured, satellite, models and forecasts, statistics), field and source with checkboxes, saved in the browser; measured places only until someone chooses. A search, "live only" (a value in the last 48 hours), the places without a position listed below, event layers over 24 hours or 7 days each in its own colour of the categorical palette, and a place's series with a chart beside the map. Leaflet draws it and is fetched only with this page.
- **Background maps:** OpenStreetMap by default, Esri's muted grey, terrain and imagery as choices; no keys. The site's policy now allows images from these two hosts and no others. OpenStreetMap's tiles alone carry the site's origin as Referer, as its rules ask.
- **Three answers of the API:** `GET /map/base` (the country, municipalities, rivers over 40 km and nine rounded bands from 10 to 70 km outside the border, simplified; cached six hours), `GET /map/sites` (every place with series the caller may see, counted by kind and source; road stretches without a position left out) and `GET /events/summary` (counts by type and hour and by type and cell). All three follow the caller's access like every other answer.
- **Large counts** read 1.1B, 902.9M, 34.2K (1,1 mrd., 902,9 mio., 34,2 tis.); the suffixes are fixed in the code, not left to the browser.

**Consequences.** The rule alerts are not on the overview yet: the alert table holds none. A new event type with no parent of its own needs a place in the map's list of event layers to be offered there.

## D-063: Who sees which alert; CAP while the alerts are a test (2026-12-21)

**Context.** Plan 11, part E: the API of alerts and the CAP export. The owner gave no answer to who may see which alert, nor to whether CAP is public while the alerts are a test; these are the defaults taken, to be changed if wanted.

**Decision.**

- **Hazard alerts are for everybody who may see the series they are about**, as the old site's banner of alerts was. An alert on a restricted series is as restricted as its values; a caller who may not see an alert is told it does not exist (404).
- **System and data alerts are for callers with the scope `ops`** (operators): a silent feed or a sensor out of range is a matter of operation, and their titles name sources and stations of every class.
- **Acknowledging** (`POST /alerts/{id}/ack`) needs an operator who is logged in (since 2026-12-23 no token does) and the header of our own page; it is written to the audit log. It stops the reminders and leaves the alert open.
- **Answers for operators are not cached**; the others are, for ten seconds (an anonymous answer and an operator's never share an entry).
- **CAP is public, with `status` Test** and a note that the operation is a test, until `SOCA_FM_RULES_OUTBOUND` is set; then `Actual`. Only hazard alerts of level warning and above have a CAP message. The area is a circle of 5 km round the station until municipalities are tied to stations (`located_in`, plan 12). The tests validate every message against the OASIS schema (CAP-v1.2.xsd, kept in `tests/fixtures/cap`).
- **`/series/{id}/rules` lists every threshold that holds for a series**, with `alerts` false for a line that opens no alert there: a limit of level info, or an official limit on a series that is not official. A citizen's sensor is drawn against the same lines and alarms nobody.

**Consequences.** The old pages' threshold code (`thresholds.py`, used by `semantics.py` and the old dashboard) stays until the new site draws its lines from `/series/{id}/rules`: step 20 of plan 11 is the work of the site (plan 15). Official warnings as hazard alerts (step 18) wait for plan 12 step 14.

## D-064: Hospitals, health centres, pharmacies and care homes from the register of providers of health care (2026-12-21)

**Context.** Plan 12 named an OpenStreetMap extract as the start of register B4, to be replaced per type by official registers, and acceptance check 4 asks that the number of hospitals match an official number. Slovenia keeps one official register of all providers of health care, RIZDDZ (NIJZ); ZZZS publishes it every night as one XML file (`bpi.zip`, 0.5 MB) with the kind of each provider (general hospital, special hospital, clinic, primary care, pharmacy, social care institution, …), its legal status, its locations, address and municipality, but no coordinates. GURS publishes the register of addresses with a point for every house number (CC BY 4.0), through the same download application as the cadastre of public infrastructure (D-059). OpenStreetMap is share-alike, and counts buildings, not institutions.

**Decision.**

- **The health group of B4 comes from RIZDDZ** (connector `zzzs_rizddz`), placed with **GURS's register of addresses** (connector `gurs_rn`; the JGP code shared with `gurs_kgi` is in `ingest/jgp.py`). Both fetched by hand. The addresses are read from the file, not written to the database.
- **Hospital = institution.** General and special hospitals and clinics, one entity per institution (the register's superior provider, else the basic one: the 89 rows of UKC Ljubljana are one hospital), at the address of its seat. This is how NIJZ counts. Private hospitals are entities too, marked `public: false`. The transfusion institute, filed as a clinic, is not a hospital. **Health centre** = a public institute of primary care, per institution. **Pharmacy** and **care home** (social care institutions) = per location.
- **The check** compares the public hospitals with NIJZ's Health statistical yearbook 2023, chapter 8, table 2: 27 public hospitals (10 general, 11 special, 6 clinics).
- **Placing an address**: the same postal code (else municipality), house number and letter, and a street or settlement of the same name, allowing for abbreviations, a missing "ulica" and names cut short (`geom_quality` exact); else the middle of the settlement's addresses (`settlement`).
- **Access**: the register is public by law, but its electronic publication states no licence (the page says "all rights reserved"). Following the rule for sources (O-4), the source is `restricted` and so are its entities, until ZZZS or NIJZ say otherwise; this is in the source's `watch`.
- The rest of B4 (schools, kindergartens, fire and police stations) waits for its own official registers.

**Consequences.** On the register of 2026-12-20: 31 hospitals (27 public, matching NIJZ; 4 private), 60 health centres, 385 pharmacies, 252 care homes; 724 of the 728 placed at their house number, 4 at their settlement. The 60 health centres are not NIJZ's 62 "zdravstveni domovi" one to one: the register files Osnovno zdravstvo Gorenjske, which runs several health centres, as one institute, and two student services and an ambulance service as public primary care; no check is made on them. Anonymous visitors do not see these entities while the source is restricted.

## D-065: Threshold lines on the charts; scales on the overview that show the weather (2026-12-21)

**Context.** The owner asked for warning and alarm lines on the charts (orange and red), and for the overview's map scales to say something: a citizen thermometer at -110 °C had spread the temperature classes over a hundred degrees. For snow and precipitation they asked for bars.

**Decision.**

- **Lines on a chart** are the thresholds `GET /series/{id}/rules` gives (D-063, plan 11): warning dashed in orange, alarm in red, a limit of level info grey and dashed. A line far above the data is listed under the chart, with what it is compared with and its basis, but not drawn, so it does not flatten the curve.
- **Series carry the name of their place** (`place`), when the caller may see the place, for the catalogue's descriptions.
- **Scales on the overview's map** are drawn from the values that are plausible: inside the quantity's valid range and within eight median deviations of the median. What is left out is counted under the map, with the names in the hover. Air temperature has even steps (0.5, 1, 2, 2.5, 5 °C) over the middle 90 % of the values, six blue shades below zero and six orange above, zero always an edge when a value is below it. Water temperature has even steps in one hue; discharge and wind keep quantile classes, worked out anew from what is shown. Snow depth and precipitation are amounts and are drawn as bars on one scale, a dot where there is none.

**Consequences.** A new threshold rule shows on the charts of its series without a change to the pages.

## D-066: A first look at a series in the catalogue; open warnings on the overview and the map; the licence before every download (2026-12-21)

**Context.** The owner asked for an exploratory analysis below a series chosen in the catalogue, for a description beside the key of a series as the old site had, for "show on the map", for the alerts to be shown, and for the user to agree to the licence of the data before a download, as a dialog.

**Decision.**

- **First look.** Choosing a series in the catalogue's list (the choice is in the address, `?series=`) shows below the list its chart with the threshold lines and, from the last year of the series (at the finest resolution under 20 000 values): the number of values and the share missing, mean and standard deviation, median, the range of the middle 90 %, the lowest and highest with their days; the spread of the values as bars with the threshold lines; a typical day by hour of local time (only when every hour has at least seven values); a typical year by month (over the whole history by day when it is longer than a year); the share of each year's days that have a value. Worked out in the browser from what `/series/{id}/data` returns; the threshold logic stays in the API (plan 15, pitfalls).
- **Description of a series.** The list says where (the place, linked to its page, with a pin to it on the map) and what (statistic and period, "official"), then the key.
- **Show on the map.** `/map?place=<entity>` opens the place's panel and draws its dot whatever the layers say; linked from the list, the first look, the series page and the place page.
- **Open warnings.** The overview has a card of the open hazard alerts, alarms first, each a link to its place on the map. The map draws them as triangles (warning amber, alarm red: the status colours, with the level in words in the tooltip and the list) above the places, with a list in the layers panel; operators may add the alerts on the data. From `GET /alerts` (D-063).
- **Licence before a download.** Every download (Parquet of a choice, of a source or of a series, CSV of a chart) opens a dialog with the licence of each source in the file, its link and how to cite it; the file is fetched only after the box "I will use these data under the licences above and cite the sources" is ticked. Asked every time: one file may hold other sources than the last. Nothing is recorded on the server.

**Consequences.** The old site's warning layer and site profiles are back (plan 15, the list of old features). The agreement is a statement of the person in the browser, not a record; a record per download would need a table and is not made.

## D-067: Flood zones from DRSV's integral flood hazard map, in hazard_zone (2026-12-21)

**Context.** Plan 12 part E asks for a table of hazard zones, subdivided for fast intersection, with river floods from DRSV first, and acceptance check 5 asks that "entities of critical types inside Q100 flood zones in municipality X" answer in under 200 ms. DRSV publishes the integral flood hazard map (IKPN, CC BY 4.0 on OPSI) on the same server as the hydrography (D-055): the areas flooded at the 10-, 100- and 500-year flow as shapefiles (61 to 93 MB each), and the areas where its results are valid.

**Decision.**

- **The four layers are layers of the connector `drsv_hidro`** (`flood_q10`, `flood_q100`, `flood_q500`, `flood_valid`): same publisher, server, licence and way of keeping files.
- **Table `hazard_zone`** (migration 0015) as plan 12 drew it: hazard, scenario, level, the zone's code, source, attributes, and the geometry in pieces of at most 256 points (`ST_Subdivide`, in D96/TM) with a GiST index. Each layer replaces its own rows; the same file is not imported twice. `level` stays empty: the hazard classes (IKRPN) are another layer, for later.
- **The validity areas are a scenario (`valid`)**, not a mask: outside them the map says nothing, so "not in a Q100 zone" means "not flooded at Q100" only inside them. The question does not clip by them; an interface that shows "dry" should.
- **Rings are put together by their role.** A shapefile polygon is outer rings (clockwise) and holes; each hole goes to the smallest outer ring around it, and PostGIS repairs the result by structure (`ST_MakeValid(…, 'method=structure')`). `ST_BuildArea`, tried first, lost 28 % of the area on zones whose rings touch.
- **The question** (`hazards.exposed`, `python -m soca_fm.infra exposed`) takes the entities of critical types (`entity_type.critical`) inside the municipality's outline that intersect a zone of the scenario. Lines count (a bridge over the river is in the zone).

**Consequences.** On the map of 2026-10-27: Q10 343.0 km² in 51,621 zones, Q100 579.5 km² in 54,627, Q500 746.9 km² in 41,145; validity areas 1,817.9 km². The stored area equals the area the map states (two zones of 0.00001 m² are dropped). In Ljubljana 79 critical entities stand in Q100 zones, all bridges; the question takes 31 to 97 ms (check 5). The import takes about 8 minutes for the four layers.

## D-068: The alerts page; the count of open warnings in the menu (2026-12-21)

**Context.** Plan 15 step 9 (alerts: open and past, filters, incident grouping, acknowledge with a note) and the alert bell of step 2. The API has them since D-063 (`GET /alerts`, `POST /alerts/{id}/ack`, `/cap/{id}`).

**Decision.**

- `/alerts` lists open, closed or all alerts, newest first, a hundred at a time; filters by level and, for operators, by kind (hazard, data, system) and by quantity, kept in the address. Others than operators are asked for hazards only, whatever the address says (the API would refuse the rest).
- **Incidents.** Open alerts about one subject (a series above its first and second high-water level) are one row led by the highest level, then the highest threshold; the others are listed inside it. Grouping only: which alerts open is the API's (plan 15 pitfalls). Closed alerts stay one row each.
- An alert opens to its text, opened, closed and acknowledged times, peak, quantity, basis (a link only to an address of the web), its series, its place on the map and, for a hazard, its CAP message.
- **Acknowledging.** An operator acknowledges an open alert with a note of up to 500 characters (the API needs the session with the second factor and our header; a refusal says so).
- **The bell** is a count beside "Alerts" in the menu: amber, red when one of the open warnings is an alarm; on the icon when the menu is small. It counts hazards for everybody.

**Consequences.** No filter by area yet: the API has none; it comes with the areas of plan 12 if wanted.

## D-069: Spikes, gaps and neighbours; hazard alerts as events; a quantity's range only in its unit (2026-12-21)

**Context.** Plan 11 step 3 left `spike`, `gap` and `neighbour` for after a look at what `range`, `flatline` and `stale` raised; step 8 left the `threshold_exceedance` events for want of a source row. What the first three raised on sentinel (283 open `range` alerts) was almost all the semantic table, not sensors.

**Decision.**

- **A spike is one value out of line with both sides of it:** a step away of at least `least` and back again with the next value, each step larger than k robust standard deviations of the steps of the trailing day, and at least the series' resolution (its smallest step). A level that changes and stays is no spike; a value is judged when the next one has come. The first version (any jump beyond k deviations) fired on integer-degree road-weather sensors whose usual step is zero, and on a morning rise that partly stayed. Rules for air temperature (least 5 °C) and air pressure (3 hPa), official series only; never on hazard quantities, where a sudden rise is the news.
- **A gap is counted against what the series usually delivers:** the values of the last day (ending an hour ago) against the daily count of the week before, because the live readings declare no period. Only series that usually deliver at least 24 values a day and still deliver; a silent series is the `stale` rule's. Threshold: more than half missing.
- **Neighbours only for PM10 and PM2.5, and only citizens' sensors are judged:** hourly means against the median of at least three stations of the same quantity within 30 km (official ones included), at another station, beyond 4 robust deviations and 20 µg/m³ for three hours (24 hours since 29 December 2026, D-231). Judging the official stations too gave 57 alerts in ten days at Kranj, Celje, Ptuj and Maribor: a street or chimneys near a station, not a fault. Temperature and pressure are left out: altitude and the winter inversions of the basins make a neighbour's value no expectation.
- **The replay of 12 to 21 December 2026** (every 30 minutes): `spike_temperature` 6 alerts on road-weather sensors (one value of 15, 22, 15 °C at night), `spike_pressure` none, `gap` none, `neighbour_pm` 4 alerts on three citizens' sensors, one to two hours each.
- The heavier `gap` and `neighbour` run every 15 minutes, not at every pass. Two new columns of `rules.csv`: `near` (km) and `least` (in the quantity's unit).
- **A hazard alert is also an event** of plan 10's type `threshold_exceedance`, of the engine's own source `soca_rules`: written when the alert opens, its end when it closes, one row per alert. The event keeps its series' access class; one that is not public is visible only to who sees everything, since a grant on the series' source does not reach the engine's source. The replay writes its events into a temporary table.
- **A quantity's valid range holds only for series stored in the quantity's unit.** Gas stocks kept in GWh were held to a range in TWh.
- **Wind sensor height is metres above sea level** (the owner): its range 0 to 3000 m, not 0 to 100.

**Consequences.** Deployment needs `registry sync --source nap --force` (the new range of the wind sensor height), `rules sync` (the new rules and the source `soca_rules`) and `jobs restart rules`. The 247 open alerts on the wind sensor height and the 4 on gas end by themselves at the next pass. The fuel prices of 0.001 and the counts of charging points remain for the registry (plan 05).

## D-070: Wall mode, print and a list of the map's places (2026-12-21)

**Context.** Plan 15 steps 22 (wall mode), 24 (a list alternative for map content) and 25 (print). There are no dashboards yet (plan 16), so the wall cycles pages.

**Decision.**

- **Wall mode.** `?kiosk=1` on any page shows it without the menu, at 1.3 times the size. It goes through the overview, the alerts and the map in turn every 60 s (`cycle=overview,alerts,map`, `every=` in seconds, at least 15; `cycle=none` stays). It polls also while the tab is hidden, asks the browser to keep the screen on, refetches when the connection returns, and shows a red line when the connection is lost or `/ready` says the loader is more than 30 minutes behind.
- **Print.** `@media print` drops the menu, the buttons and the map's panels, and keeps sections, figures and rows whole on a page. Each page prints its content; dashboards will use it.
- **The map as a list.** The layers panel lists the places shown (by name, at most 300, the search narrows), each a button that opens the place: everything on the map is reachable without panning.

**Consequences.** When dashboards exist, the wall cycles them instead of pages.

## D-071: Vector tiles from the API, one layer per request, built by queries rather than SQL functions (2026-12-21)

**Context.** Plan 12 step 7 asks for vector tiles of every network and point layer, simplified per zoom, minor roads dropped under zoom 10, served by the API of plan 08; and for events a layer filtered by the caller's access like `GET /events`. Acceptance check 7: tiles of zoom 7 over the whole country under 500 kB each. The plan named SQL functions `tiles_entities(z, x, y, types)`.

**Decision.**

- **`GET /api/v1/tiles/{layer}/{z}/{x}/{y}.mvt`**, layers `roads`, `rivers`, `entities`, `floods`, `events`; one layer per request, so each is cached and refreshed on its own (the networks for 6 hours, the events for a minute, in the API's own cache, compressed like every answer).
- **Queries in Python, not SQL functions** (`store/queries/tiles.py`): the caller's access becomes part of the query the same way as everywhere else in the API (`Access.clause`), with no migration for every change of a layer.
- **By zoom**: roads class 1-4 under zoom 8, to 7 under 10, every public road from 10, forest roads and paths from 13; rivers wider than 10 m under 9, than 2 m under 11; entities of critical types only under 10; flood zones from 10 (at 9 one tile of Ljubljana's Q100 zones is 410 kB); events of the last 7 days (1-31). Lines and areas simplified by about a pixel.
- **The check** (`infra/maptiles.py`, in `python -m soca_fm.infra check`) measures every tile of zoom 7 over Slovenia, all layers together, as a caller who sees everything.

**Consequences.** On the laptop's copy of the registers the largest tile of zoom 7 is 317 kB, all layers together (roads 117, rivers 142, entities 59 kB). The web application does not draw the tiles yet; its client types know the route.

## D-072: End-to-end paths in Playwright against a fixture API; the size of the first load in CI (2026-12-21)

**Context.** Plan 15 asks for Playwright paths (acceptance) and performance budgets against a fixture API (step 23).

**Decision.**

- **Playwright** (Chromium) runs `web/e2e/` on the built application (`vite preview`). The API is answered inside the browser from a table in `web/e2e/api.ts`, no database or server; a request nobody expected is answered 404 and fails the path. The paths are: situation → station → chart with its thresholds; catalogue search → licence → CSV; an operator acknowledges an alert with a note; the language switches. Running a saved scenario is a skipped placeholder until plan 14.
- A download is checked by its address, not its content: the browser fetches it outside the page's routes.
- **Budget.** `npm run budget` after the build: the JavaScript of the first load (the entry and what `index.html` preloads) under 300 kB gzipped, and the map's code a chunk of its own. Today 169 kB.

**Consequences.** CI's web job installs Chromium (about a minute; timeout 15 min). The timings of step 23 (interactive under 2 s, 60 fps) need Lighthouse on a machine like the users'; not yet.

## D-073: Events belong to the municipality they lie in; accidents and road events name their road (2026-12-21)

**Context.** Plan 12 step 15 links events to entities: 112 interventions to their municipality (done, D-048), police accidents to their municipality and the nearest road within 50 m, NAP road events to their road, grid outages to power plants and lines. An event has one `entity_id`; roads are rows of `road_edge`, not entities (D-059), and their `edge_id` changes with every import.

**Decision.**

- **`event.entity_id`** of an event with a point in Slovenia and no entity of its own is the municipality it lies in, for every source (accidents, road events, earthquakes, lightning). An event linked by its importer keeps its link.
- **`event.attrs.road_edge`** of a police accident or a NAP road event: the nearest categorised public road within 50 m, by the cadastre's line id (`ext_id`), its section, class and distance. Forest and cycle roads are not considered: they would take accidents from the road beside them.
- **`events/links.py`**: new events are linked on the importer's staged rows, before they are written; those written before by `python -m soca_fm.events link`, in pieces of 50,000 events.
- **Outages wait for the power network** (B7): there is no line or plant entity to link them to yet.

**Consequences.** `GET /events?entity=<municipality>` and every count by municipality now cover accidents, road events, earthquakes and lightning, not only 112. On sentinel, 92.5 % of a sample of 20,000 accidents lie within 50 m of a public road.

## D-074: No SensorThings interface (2026-12-21)

**Context.** `PLAN.md` foresaw a read-only OGC SensorThings facade for other systems; it moved from plan 08 to plan 11 (D-053) and was never begun.

**Decision.** The owner: it is not built. Other systems read the JSON API under `/api/v1`, and alerts as CAP 1.2.

**Consequences.** Plan 11 waits only for plan 12 (area roll-up, the area filter of subscriptions, municipalities in CAP, official warnings).

## D-075: Population from Eurostat's Census 2021 grid, Slovenia's own file (2026-12-21)

**Context.** Plan 12, B6 asks for the population on a grid, by age, from SURS. No open download of SURS's own grid was found. Eurostat publishes the grid of the 2021 census, 1 km, with the counts each statistical office reported.

**Decision.**

- **Connector `census_grid`**: Eurostat's archive (version 3, CC BY 4.0) is read and only Slovenia's file in it is kept, unchanged. In the merged European table a border cell counts both countries; in Slovenia's file only its residents.
- **Table `pop_grid`** (migration 0017): one row per cell with residents: total, 0-14, 15-64, 65 and over. A withheld count is NULL, never 0.
- **People in an area** (`population.residents`): a cell partly inside counts by the part of its area. Good for municipalities; for an area narrower than a cell, such as a flood zone, a rough estimate that must be called one.

**Consequences.** 20,980 cells, 13,379 with residents, 2,108,912 people: 65 fewer than SURS's 2,108,977 for the same day. Ljubljana comes out at 294,110 (SURS: 294,464). The figures are of 1 January 2021 and place people at their registered residence, not where they are by day.

## D-076: Icons of alerts by what they regard, type and severity; each rule says its own numbers (2026-12-21)

**Context.** Every alert was the same triangle, and an alert on a sensor without data read "threshold NaN" on the map (owner, 2026-12-21). `last_value` means something else for each rule: a measurement for a threshold, but hours, a share or a count of repeats for the rules on the data.

**Decision.**

- One icon for lists, map and overview (`web/src/components/alerts`). The shape is what the alert regards: a triangle for a hazard, a circle for one sensor, a square for a source or the system. The symbol is its type: water, air, radiation, temperature; no signal, missing values, a flat line, out of range, a spike, far from its neighbours; collection. A warning is outlined in amber, an alarm filled in red. The alerts page explains them.
- One line of text per rule, in the same place: a threshold alert says value and threshold; a silent sensor how long no measurement has come and when the last one was; the others the share missing, the value that stays, the limit passed, the jump, the median of the neighbours. The peak is shown for hazards only.
- `formatNumber` writes a dash for what is no number, so that "NaN" cannot appear anywhere.

## D-077: Power, gas, wastewater plants and airports from the GURS cadastre of public infrastructure (2026-12-21)

**Context.** Plan 12, B7 names OpenStreetMap as the first source for the power network. The cadastre that gave the roads (D-059) also holds the electricity, gas and sewage networks and the airports, CC BY 4.0, reported by their operators.

**Decision.**

- **Source: the cadastre**, connector `gurs_kgi`, importer `infra/utilities.py`. Entities are made only of what a crisis view needs: substations of 110 kV and more, lines of 110, 220 and 400 kV, hydropower plants, the gas transmission network (the operator is whoever runs the border stations), municipal wastewater plants, airports. The distribution networks are not imported.
- **One installation, one entity.** The cadastre has a row for a fence, a building and a yard; objects of one type close together are one entity, with the code of each (`gurs_gji_obj`). Sections of one line are one line by name and voltage, unnamed ones where they touch.
- **No duplicates of other sources.** Dams of the plant connector and the border points of ENTSOG are found by place and keep their name.
- **ELES's flow series** lead to their line by voltage and the two places (`entity_xref`, scheme `eles_line`). Both circuits of a double line lead to one geometry.
- **`connects`** from line to substation is derived from geometry (within 200 m), marked `confidence = derived` and "transmission only, from open data". It is no operator's model of the network and says nothing about switching.
- Rows that are plainly miscoded are left out: underground 220 and 400 kV cables (there are none), cathodic protection, gas pipes under a voltage code, abandoned objects.

**Consequences.** 76 substations, 206 lines, 18 hydropower plants, 186 gas stations, 470 transmission pipelines, 324 wastewater plants, 6 airports. An installation without a usable name is called after its settlement and marked `unnamed`; lines without a name are "Vod 110 kV". A line's name may stand on part of its route only, the rest being an unnamed line. 19 of 27 flow series find their line; the others name routes the cadastre splits at stations between. Outages carry EIC codes, for which no open list was found yet. Left out: thermal plants and ports (no usable names), and the water supply, whose file GURS flags with a warning.

## D-078: Dashboards are documents checked by the API; the editor writes the same document (2026-12-21)

**Context.** Plan 15 part D: new dashboards by configuration, not by programming, with an editor for analysts.

**Decision.**

- **One schema, the API's.** The Pydantic model `DashboardSpec` (`api/models/dashboards.py`) is the definition; the application has its types from `docs/openapi.json`, as for every answer. The plan's second copy in `web/src/dashboard/schema.json` is not made: two copies differ sooner or later. The API refuses a document whose widgets overlap, leave the 12 columns, have no place, or refer to a filter the dashboard does not have.
- **Nine widgets**: map of a quantity, chart of a series, one number (the newest value, or open alarms or warnings), open warnings, ranking of places, newest events, events counted by kind or day, a year by days, text. They draw with the parts of the overview and the series page. `scenario_compare` comes with plan 14.
- **Filters** are the period and one quantity, both in the address. A filter by area waits until the API can select by area.
- **Who.** `analyst` and `admin` make and change dashboards, logged in in the browser (an API token cannot). One that everybody sees is an admin's to make and to change. A dashboard gives no access to data: each widget asks the API as the person looking.
- **Versions.** Whoever saves says which version they edited; if another was saved since, the answer is 409 and the editor keeps the changes on the page. The last 20 versions are kept (migration 0018) and any of them can be brought back in the editor. There is no deletion yet.
- **Text widgets** know headings, lists, bold and links, made into elements by 70 lines of our own. HTML stays text, and only `http(s)` and our own pages can be linked.
- **The layout** is ours too (`web/src/dashboard/layout.ts`): a widget put on another pushes it down, holes close. Moving and resizing work with the mouse, a finger and the arrow keys. A library for it would bring its own styles and no keyboard.

**Consequences.** Wall mode takes dashboards in turn too: `?kiosk=1&cycle=overview,d:rivers`. Playwright builds a dashboard with five widgets, saves it and finds it after a reload.

## D-079: The time budgets are measured in the page by Playwright, not by Lighthouse (2026-12-21)

**Context.** Plan 15 step 23 asks for the first page to be interactive within 2 s on a mid laptop and for the map to pan and zoom at 60 frames a second, checked in CI with Lighthouse. Lighthouse measures the loading of a page, not a map that is being moved, and it would be a second driver of the browser beside Playwright.

**Decision.** `web/e2e/budgets.spec.ts` measures both in the built application, with the answers of `web/e2e/heavy.ts`, as many places, outlines and alerts as sentinel answered on this day, rounded up.

- **Interactive**: every station is on the map and the last task that would have kept a click waiting (over 50 ms) is over. The processor is slowed to half and the line to 10 Mbit/s with 40 ms.
- **Pan and zoom**: 2000 places, the veil, the background and 40 alerts. The usual frame takes no longer than 1/60 s, and nine of ten no longer than two of them.

**Consequences.** On the development machine: interactive after 1.1 to 1.4 s; frames of 16.7 ms. The background tiles are answered by the test, so the speed of their servers is not in these numbers.

## D-080: Buildings without their owners, residents estimated per building, exposure counted in advance (2026-12-21)

**Context.** Plan 12, B5 asks for the buildings with use and floor area, step 12 for what lies in the hazard zones per municipality. A census cell of 1 km is wider than most flood zones, so the share of a cell's area says little about the people in a zone.

**Decision.**

- **Connector `gurs_kn`**, GURS real estate cadastre, CC BY 4.0. The published archive also names the owners and managers of every part of a building. **Only the buildings, their parts and one code list are written to disk**; the rest passes through a temporary file and is gone.
- **Table `building`**, not entities: a point, the main use (the group with the largest area; cellars and garages count only where there is nothing else), all codes of use, areas, floors, dwellings, year, municipality.
- **`people` is an estimate**: the residents of each census cell spread over the residential area of its buildings. It is for sums over an area. A single building, or its estimate, is not shown in any public view.
- **`exposure_static`** is a table that `infra exposure` rebuilds, not a materialised view: the application's role refreshes it without owning it. Each count stands beside the municipality's total. Only entities of class `public` are counted.
- **`GET /api/v1/exposure`** gives the sums by category or by municipality and says that residents are an estimate. The scenario `valid` tells where the flood map says anything.

**Consequences.** 1,173,376 buildings; 2,108,835 of 2,108,912 residents are placed, 77 live in cells without a residential building. In the Q100 zones: 36,147 buildings and about 78,000 residents (Ljubljana 13,500, Celje 10,300, Jesenice 5,200). A building counts by its point: one whose edge alone is flooded is missed. The flood map covers the buildings of about 650,000 residents; elsewhere it says nothing.

## D-081: The map's layers over the whole country come from the API, packed (2026-12-21)

**Context.** The old map had ten heatmaps (D-024), built by the site's own process from files. The new map showed only events of a day or a week. Plan 15 asks that every old feature is in the application or dropped with the owner's agreement.

**Decision.** The rules of D-024 stay: event layers together, each in its colour; of the quantities that colour the whole country one at a time.

- **Events** (`GET /events/density`): counts per cell of 0.025 degrees for 30 days, 1 year, 3 years or all years, from the database. The period of police accidents ends with the newest one, because the police publish months later. Serious accidents are a choice under the accidents (severity 3 and 4). Accidents are counted per cell, no longer spread along roads: that needed NAP's network, whose shapes are not in the store.
- **Quantities** (`GET /map/fields/{id}`): computed when asked for and cached, from the stations the caller may see. Temperature and PM10 use the networks of the authorities, not citizens' sensors. The answer is one byte a cell, in rows evenly spaced in web Mercator, so the browser only colours it.
- **Climate**: built once from SLOCLIM into `data/fields/climate.npz` on cells of 1 km. Without the file no quantity is offered.
- **Slow traffic** is not in the application: the shapes of NAP's 107,000 stretches are only in a table of about 3 GB that is not kept. The owner decides whether to fetch it or to drop the layer.

**Consequences.** Most 112 interventions have no place, so their long periods show only those that do. Nothing runs in the background for these layers.

## D-082: Forecasting, second part: Chronos-2 and ETS, bands that hold what they say, which model runs and which is shown (2026-12-21)

The owner asked that the gap to plan 13's acceptance checks be closed. This records what was built for it, what was measured, and what follows from the numbers.

**Models.** Two more behind the interface of D-057, each one file in `src/soca_fm/models/`:

- `chronos2`: Chronos-2 as it comes (zero-shot), each series alone, no covariates yet. On sentinel's GPU in half precision; against full precision its values differ by 0.02 % in the median case and 1.4 % at the 99th percentile. One forecast of all 326 river series takes 0.2 s and **0.78 GB** of GPU memory at its peak (power 0.47 GB): far under the 9 GB of the plan. The weights are read from the machine's cache, without asking the hub.
- `ets`: exponential smoothing with additive errors and the daily cycle, with no trend or a damped one by AICc. With `statsmodels`, not `statsforecast` as the plan says: `statsforecast` would take pandas from 3 back to 2 in the environment that runs the whole corpus. It fits a series in about 0.04 s.

A context that ends in values not yet published is cut at its newest value and forecast that much further, in every model alike.

**Back-tests** (read-only on sentinel's database, every six hours, 2026-11-20 to 2026-12-20, 120 issue times; skill is one minus the model's mean absolute error over that of seasonal naive, the geometric mean over series; coverage is how often the 10-90 % band held the measured value):

| Rivers, 326 series | 1-6 h | 7-24 h | 25-48 h | 49-72 h | coverage |
|---|---:|---:|---:|---:|---|
| persistence | +0.62 | +0.21 | +0.13 | +0.06 | 87 to 90 % |
| Chronos-2 | +0.60 | +0.16 | +0.08 | +0.03 | 73 to 79 % |
| ETS | -0.33 | -1.27 | -0.63 | -0.59 | 86 to 93 % |
| seasonal naive | 0 | 0 | 0 | 0 | 87 to 92 % |

| Air, 48 series | 1-6 h | 7-24 h | 25-48 h | 49-72 h | coverage |
|---|---:|---:|---:|---:|---|
| Chronos-2 | +0.43 | +0.15 | +0.17 | +0.16 | 69 to 76 % |
| ETS | +0.33 | +0.03 | +0.03 | -0.05 | 79 to 95 % |
| persistence | +0.32 | 0.00 | +0.01 | -0.07 | 70 to 77 % |
| seasonal naive | 0 | 0 | 0 | 0 | 70 to 73 % |

Chronos-2 on the other two groups: sea (3 series, the same 30 days) +0.53, +0.19, +0.14, +0.12 with 74 to 78 % coverage; power (6 series, daily issue times of six months to 2026-12-20) +0.53, +0.47, +0.34, +0.24 and +0.12 at four to seven days, with 72 to 75 % coverage up to three days and 69.6 % beyond.

What the numbers say:

- **Air, power, sea:** Chronos-2 is better than both naive forecasts at every lead time. It runs there and is the model shown.
- **Rivers:** in the median Chronos-2 does not beat persistence, so by the rule of D-057 (a model for rivers must beat both) on this month alone persistence would stay the model shown (the summer of 2020, below, decides otherwise). Its band is the far better one though (pinball skill +0.77, +0.45, +0.29, +0.12 against +0.65, +0.21, +0.08, -0.01), and the band is what a warning will be made from, so it runs for rivers too and collects live scores. The month had little high water; nothing here says how either does on a flood wave. That needs the precipitation forecast as a covariate (step 4) and the event scores (step 16).
- **ETS** is worse than naive on rivers and no better than persistence on air. It stays in the code for back-tests and runs nowhere.

**Rivers over the summer of 2020, added the same day.** The back-test on the IJS crawl (D-026; 80 daily issue times from 2020-06-25 to 2020-09-12, 308 series) ended after the lines above were written, and it changes the choice for rivers:

| Rivers, summer 2020 | 1-6 h | 7-24 h | 25-48 h | 49-72 h | coverage |
|---|---:|---:|---:|---:|---|
| Chronos-2 | +0.68 | +0.37 | +0.31 | +0.28 | 75 to 80 % |
| persistence | +0.63 | +0.18 | +0.07 | -0.01 | 75 to 82 % |
| ETS | +0.39 | -0.25 | -0.25 | -0.31 | 89 to 93 % |
| seasonal naive | 0 | 0 | 0 | 0 | 75 to 79 % |

In a summer with storms Chronos-2 beats both naive forecasts at every lead time, by a wide margin beyond six hours; in the quiet month above it is level with persistence. Taken together it meets the rule of D-057, so **Chronos-2 is the model shown for rivers too**. Persistence keeps running beside it and the live scores will say whether this holds.

**Bands.** A band that is too narrow or too wide is corrected by one factor per lead bucket, by which every quantile is moved from the median (`forecast/calibrate.py`): the 80th percentile, over the cells of a back-test, of how many half-widths the measured value lay from the median. The factors are written by hand into `targets.yaml` (`calibration` of a group), are kept with each run's inputs, and every back-test reports them (`band_factor` in its summary). The median is never moved. Used once so far: Chronos-2 on air held 69 % at two and three days; with the factors of the first fifteen days (1.04, 1.14, 1.23, 1.19) it held 76, 80, 81 and 77 % on the fifteen days after, which it had not seen. Rivers were left alone: inside the range over the month, and the factors of the first half (below 1) would have been wrong for the second. Power beyond three days (69.6 %) is at the edge and is left as it is until there are live scores.

**A live run** no longer fails as a whole when a model other than the reference fails (GPU busy, library missing): the failure is logged, that model has no forecast for that issue time, the others are stored. A back-test still stops at any error. A run keeps what its model cost (`inputs.groups.<group>.model`: seconds, device, GPU peak).

**Open.** Weather covariates and the test of a deliberate leak (step 4, first acceptance check); event scores and forecast rules with the replay of August 2023 (steps 16 to 19); the live check of 24 issue times is due on 2026-12-27.

## D-083: Landslides as a grade at each building, not as zones; the hydrographic areas as catchments (2026-12-21)

**Context.** Plan 12, part E asks for a landslide layer and B2 for catchments. DRSV publishes both under its general terms (CC BY 4.0): the warning map of Geološki zavod Slovenije at 1:25,000, as a raster of 5 m with six grades, and the hydrographic areas in four levels.

**Decision.**

- **The raster is not turned into polygons**: 1.6 billion cells in six grades would make millions of zones. The grade is looked up at every building's point and along every critical entity (every 25 m, the largest counts) and kept in `hazard_at` (migration 0020). `infra/geotiff.py` reads the one kind of TIFF this is; no GDAL is added.
- **Scenarios of the exposure**: `very_high` (grade 5), `high` (4 and more), `medium` (3 and more), `valid` (mapped at all). Each holds the worse ones, as Q100 holds Q10.
- **The combined map** is used (the largest of slides, rock falls and debris flows).
- **Catchments** are entities of type `catchment`, the upper level as parent. An area is the land draining directly into its stretch, not all that lies upstream; the two are not to be confused when rain over a catchment is compared with a flow.

**Consequences.** 649,426 of 1,173,376 buildings lie where the map exists; 93,486 stand on ground of grade 4 or 5, with an estimated 113,000 residents. The map shows where slides may start, not how far they run, and is accurate to 25 m: a reason to look closer at a place, no forecast. 774 catchments; each level covers the country (20,273 km2). There is no map layer of the landslide grades.

**Not done, and why.** Earthquake: ARSO's seismic hazard map has only a map service, which was out of order. Wildfire: the Forest Service's record names no download. Schools, kindergartens, fire and police stations: no national register is open for download; the buildings' use (`education`, `emergency`) stands in for them in the exposure.

## D-084: Events counted per day and municipality from the event table; zero and unknown are kept apart (2026-12-21)

**Context.** Each connector counted its own events, by its own places, and the police's counts were never loaded. Plan 21 (what is unusual) wants accidents and interventions per municipality and day; plan 12 step 16 asks for one way of counting.

**Decision.** `events/counts.py`, once a day:

- **One series per type for the country, and per municipality** for accidents, all interventions and six kinds of them, lightning, road events and roadworks. Rare kinds are counted for the country only: 212 series of zeros say nothing. The series belong to the source of the events, so its access class holds (interventions and road events need a login).
- **Zero means none; no value means not known.** Days before a source begins, days the police have not published yet, and November and December 2025, which their file lacks, have no value. The gap is also in `source.meta.gaps`.
- **An event counts on the local day it began.** Roadworks count on each day they were seen active; a planned end is not believed.
- Everything is worked out anew each time and only differences are written, so late and corrected files need no special care.

**Consequences.** About 14 million values. Compressed they are small (69 MB on a trial with as many). Checked against the older series of the 112 centre: the same on 8,021 of 8,023 days, the two others being the newest, where records came later. The older `rescue` series holds medical help as well, which is a type of its own here. The older series stay; the new ones are to be preferred for accidents (the police's own count series hold no values in the store) and wherever a municipality is meant.

**Not counted.** Earthquakes (two catalogues hold the same shocks), grid outages (no place) and the alerts of our own rules.

## D-085: Reservoirs and earth dams from the state water cadastre; a flow series belongs to its power line (2026-12-21)

**Context.** Plan 12 (B8) named the hydropower companies' lists and OpenStreetMap as sources of dams and reservoirs. DRSV's hydrography, already used for the rivers, holds both under CC BY 4.0.

**Decision.**

- **Reservoirs** are its areas "akumulacijsko jezero" and "suhi zadrževalnik". The register cuts them at bridges; pieces of one watercourse within 15 m are joined. At 40 m the chain of reservoirs on the Drava would become one. Under 0.1 ha nothing is kept.
- **Dams** are its objects "zemeljska pregrada", as points, named after the reservoir within 30 m. The 430 weirs ("jez") stay out: they are weirs of a few metres in most cases, and nothing in the register tells the few large ones apart.
- **ELES's flow series** (19 of 27) get the power line as their entity instead of the country. The registry does this itself, since it writes the field at every run.

**Consequences.** 125 reservoirs (31.1 km2) and 68 dams, 36 of them at a known reservoir. The register states no height, volume or owner, and does not hold the concrete dams of the river power plants as dams; those are in the store as power plants. What would be flooded if a dam broke is not known from open data.

## D-086: Wildfire as the worst forest within 100 m; outages belong to their plant or line (2026-12-21)

**Context.** Part E asks for a wildfire layer. The Forest Service classes every forest section in four degrees of fire risk; the catalogue's record names no download, but its public web feature service has the layer. Step 15 left ENTSO-E's outages without a plant or line: the list of EIC codes had not been found.

**Decision.**

- **Connector `zgs`** takes the layer from the service. No licence is named; the viewer's manual says that the data are public through these services and that the source must be named. So the source is `public`, with that reason on record.
- **The degree belongs to the forest.** For a building or a critical entity the worst forest within 100 m counts. The 100 m are ours, not the Forest Service's. The scale is turned round in `hazard_at`: 4 is the worst, as with landslides. Scenarios: `very_high`, `high`, `medium`, `low` (any forest that near).
- **EIC codes**: `events/eic.csv`, kept by hand from ENTSO-E's public lists, names 53 codes of Slovenia and what they are here. Šoštanj, TE-TOL, Brestanica and Avče were in no register: they are entities now, in their municipality but without a position, so no hazard counts them.

**Consequences.** 61,913 buildings have forest of high or very high fire risk within 100 m, 25,938 of them very high. The degree is part of ten-year plans: it says how a forest is, not how dry it is today. Outages of foreign lines stay without an entity. Beričevo-Kleče, Podlog-Žerjavinec and Heviz-Cirkovce have a name only: the cadastre holds no line of that name.

## D-087: The first page is a board of parts with a coloured sign; what a visitor is told of the system (2026-12-21)

**Context.** The overview of 2026-12-20 carried numbers, a map, warnings and feeds at once, and the owner found it too full. The system has many parts (loading, averaging, rules, forecasts, backups), and nobody could see at a glance which of them works.

**Decision.**

- `/` shows only tiles: a name and a sign (green circle, orange triangle, red octagon, grey for unknown; the shape differs too, for those who do not see the colours). A click opens the details beside the board, with a link to the page that has more. The address keeps what is open (`?open=system.backup`).
- The sections are Slovenia now, forecasts, loading and storage, rules and processing, site and machines, live data, data sources. The old overview is unchanged at `/now`; all other pages stay.
- `GET /status` gathers the states from the scheduler's record and from the database.
- **Everybody who is logged in sees the state of the parts**, with a reason in general words and the times. The scheduler's own words (errors, paths, commands) are only for scope `ops`. Sources and feeds the caller may not see are left out and only counted. Alerts on sensors and sources are shown to operators, as before.
- A forecast group is orange when its newest run is an hour behind the schedule and red when two more were missed. Its accuracy is one number per range of lead times: 1 minus the geometric mean, over the series, of the error relative to the simple reference, from the back-tests.
- Averaging and compression (timers of the database) are orange after 4 periods without a success and red after 12.

**Consequences.** A new service of the scheduler appears under "Other" until it gets a place in `api/status.py`; a test fails to remind us. In wall mode `status` is the board and `overview` the old overview.

**Moved (the owner, later the same day).** The board is the first page of Operations (`/ops`), for operators. The first page for everybody is Slovenia now (`/`; `/now` leads there). The machines are at `/ops/machines`. In wall mode `status` needs an operator.

**Who sees which page (the owner, later the same day).** Somebody who is not logged in sees Slovenia now (also at `/`), the map, forecasts, alerts and public dashboards; every value in them comes from a source of class `public`, whose licence allows it. The board, the catalogue and the pages of the sources need a login, and so do `GET /status` and `GET /catalogue`. `GET /sources` stays open, for the attribution the licences ask for is read from it, and so do the series, which the map and the charts need. Because a login is looked up in the database, the board cannot be opened while the database is down; `/ready` then still answers.

## D-088: Weather forecasts as inputs of a forecast, as issued; the oracle; Chronos-2 with weather runs for air (2026-12-21)

The owner asked for the weather inputs of plan 13 (step 4) and with them the first acceptance check.

**What a model may read.** A group of `targets.yaml` may name `covariates`: a source whose runs are in `forecast_value` (ECMWF open data) and fields made of its variables. Rivers: rain and temperature. Air: wind speed, temperature and rain. `forecast/weather.py` puts them into the context:

- Only runs that were out at the issue time. A run of ECMWF named 00 UTC is public about eight hours later; `publication_lag.ecmwf_opendata` is nine hours, and a group cannot name a source that has no lag there. A live run reads what the store holds.
- For every hour the newest such run that covers it, behind the issue time as ahead of it. The past of a field is therefore ECMWF's own shortest forecast of each hour: the same kind of number as its future, and no measured weather is needed.
- A run gives values every 6 hours (later 12 and 24). Temperature and wind are read between them along a straight line; rain, a sum counted from the start of the run, becomes the amount per hour, spread evenly over each interval.
- Each target takes the nearest grid point that has values in the runs at hand (on the 0.25° grid never more than about 17 km away). The point is where the key of the ECMWF series says it is: only 58 of the 228 grid points have an entity with a geometry. For a river the point nearest to the gauge is not the rain over its catchment; the catchments of D-083 are the next step.
- The weather is fetched only when a model of the run reads it.

**The oracle and the leak.** `backtest --oracle` holds no run back: the hours ahead are filled from runs made after the issue time. That is a leak made on purpose, to see what a perfect weather forecast would be worth. Such a context is labelled `oracle`; its forecasts cannot be stored and its scores cannot be kept, by the code and not by habit. A context that holds a run from after its cutoff without the label raises `Leak`: the builder checks what it really read, and `run.check` checks what any context says it read. `backtest.against_oracle` compares a back-test with its oracle per lead time. The test of the deliberate leak (`tests/test_forecast.py`) uses a target that follows the weather: the oracle is 12 to 37 % better than the honest back-test, and the same leak passed off as a forecast is caught, by the guard and, with the guard taken away, by the comparison.

**`chronos2_nwp`.** Chronos-2 as it comes, given the fields as known future (the covariate interface of `chronos-forecasting` 3). Nothing is trained. A series without a grid point, or without a value ahead, is forecast as by `chronos2`.

**Back-tests** (sentinel, read-only, 2026-11-20 to 2026-12-20, every six hours, 120 issue times; skill against seasonal naive as in D-082):

| Group | Model | 1-6 h | 7-24 h | 25-48 h | 49-72 h | coverage of 10-90 % |
|---|---|---:|---:|---:|---:|---|
| Air (48 series) | Chronos-2 (band calibrated, D-082) | +0.43 | +0.15 | +0.17 | +0.15 | 78 to 80 % |
| | Chronos-2 with weather, as issued | +0.46 | +0.26 | +0.31 | +0.31 | 76 to 78 % |
| | Chronos-2 with weather, oracle | +0.46 | +0.27 | +0.32 | +0.33 | 76 to 78 % |
| Rivers (326 series) | Chronos-2 | +0.60 | +0.16 | +0.08 | +0.04 | 72 to 79 % |
| | Chronos-2 with weather, as issued | +0.59 | +0.16 | +0.05 | +0.01 | 73 to 79 % |
| | Chronos-2 with weather, oracle | +0.59 | +0.16 | +0.04 | +0.00 | 72 to 80 % |

What the numbers say:

- **Air: weather helps at every lead time**, most beyond six hours, and for each of the four pollutants (PM10 at two to three days: +0.34 against +0.15). Its band holds 76 to 78 % as it comes.
- **Rivers: no gain in this month.** The error of the median is the same or slightly worse; the pinball loss is better (+0.36 against +0.29 at 25 to 48 h), so the band is better placed. It was a quiet month, the rain is that of one grid point, and ECMWF's open archive starts in 2023, so the summer of 2020, when the rivers moved, cannot be tested this way.
- **The oracle is hardly better than the forecast**: 0 to 3 % less error on air, 0 to 1.5 % on rivers. The oracle here is ECMWF's own shortest forecast, not measured weather, and within three days ECMWF's forecast of wind and temperature changes little between runs. So on these data the comparison with the oracle cannot tell a leak from a forecast (`against_oracle` marks most cells for that reason); what guards the real back-tests is the check of the runs read, not the skill. The comparison would speak with measured weather as the oracle, or at longer leads.

**Decisions.**

- Air runs `chronos2_nwp` beside the others and shows it. Its scores of the back-test are kept as history.
- Rivers keep Chronos-2 without weather. `chronos2_nwp` stays available for back-tests; it is to be tried again with rain over the catchment and on a wet period after 2023.
- The first acceptance check of plan 13 is met, with the limit named above.

**Consequences.** A live run of air reads about a month of ECMWF runs at each issue time. If the weather cannot be read, or ECMWF's runs stop arriving for more than ten days, `chronos2_nwp` has no forecast for that issue time and the page shows its last one; the other models are stored as before.

## D-089: The dependency model is agreed; the grid comes from the GURS cadastre (2026-12-21)

**Context.** `docs/DEPENDENCY-MODEL.md` (D-043) waited for the owner's review. It took substations from OpenStreetMap; meanwhile the cadastre is imported (D-077). Checking the cadastre's substations for the supply areas showed none in the whole north-east.

**Decision.**

- The owner agreed to all proposals of §11: assumed supply areas are shown to analysts and above, always as a range and marked; no probabilities; no megawatts; no default backup hours, backup is "unknown"; no water without declared data; the Slovenian wording stands.
- Substations and lines come from GURS, not OpenStreetMap.
- **Correction of the import of utilities:** four of the five distribution companies register a substation as a single point called "Razdelilna trans.postaja" or "0". The importer took points by name only and dropped them. A point run by a distribution company now counts, if a line of 110 kV or more passes within 200 m as before. `attrs.register.operators` names the companies that run a station, by their registration numbers in the cadastre.

**Consequences.** 114 substations instead of 76, and 277 connections instead of 220. A company with several stations in one settlement gives them the same name ("RTP Maribor"), marked `unnamed`. Counts of critical entities in hazard areas made before the correction lack 38 stations.

## D-090: The exposure dashboard, single buildings for admins only, and a situation board (2026-12-21)

**Context.** The first dashboard of plan 16 is number 9, exposure: its data are ready (D-080 to D-086) and the scenarios of plan 14 need the same view. The owner wants two entries: a classical dashboard that also shows which particular buildings are endangered, and a map over the whole screen for a situation room, with nothing on it but the mark, the title and a link to the licences.

**Decision.**

- **Four widgets** (`exposure_map`, `exposure_summary`, `exposure_ranking`, `exposure_buildings`) follow one choice of hazard, degree, measure and municipality, kept in the address. A dashboard with them needs `filters.hazard`.
- **Single buildings are for admins**: `GET /exposure/buildings` asks for the role and for access to every class of data. The sums per municipality stay public. A building is listed with its use, size and age and the worst degree that reaches it; residents are not, because the estimate does not hold for a house.
- **"Not mapped" is not zero.** Municipalities outside the flood or landslide map are grey, those covered in part have a dashed edge and say how much is covered.
- **Definitions in files**: `web/dashboards/*.json`, loaded with `python -m soca_fm.api.dashboards sync`. What somebody has saved in the editor is left alone unless `--only <slug> --force` is given, for that one dashboard (2026-12-23).
- **The board** (`/board`) is a page of its own, not a dashboard on the wall. It draws its own map, so no tile service has to be reached or credited; `/licences` credits every source. Live things (open hazard alerts, events of the last 24 hours) are filled; standing risks are outlined and worded as risk, five municipalities a hazard at most, and give way where there is no room. Residents are rounded to two figures. What began or was first told within the last hour glows. An accident or a road closure leaves the board when the road feed ends it (`open` false); `/situation` keeps it for the day, as ended. The 112 records never say that an intervention is over, so those stay for 24 hours. Radiation above a warning level (rules `dose_rate_*`) is urgent: first, largest and with a line over the map for as long as the alert is open. Every icon leads to `/situation`, the dashboard that complements the board; both read the same hook, so they show the same. Motorways and main roads, a clock and the time of the last load are on it as well. A red line appears only when something is wrong: no connection, missing data, nobody logged in.
- **ARSO's official warnings come before our own** on the board and in `/situation` (O-5, D-094), after radiation. They have ARSO's colours, its name and a shape of their own (a square). An area has one icon for all its warnings and is drawn as the worst in force; a stronger one that is only announced gets a line beside it. New is what ARSO issued within the hour. After our own come the thresholds that the forecasts expect to be passed (D-093), with a broken outline and always with their probability.
- **The details name their origin**, in the page and not only in `/licences`: publisher, what the data mean, date and licence. For the danger areas the date is that of the file the tables hold (`register_import`), not of the newest one on disk; where the publisher gives no date (ZGS) it is the day we fetched it, and the page says so. What we chose or computed ourselves (the 100 m to a forest, the residents per building, a rule, a forecast) is said to be ours.

- **The dashboards page shows cards with a live picture**: the page itself, drawn on a screen of 1280 x 800 and scaled down, when its card comes into view. No stored screenshots: they would grow old, have one language and one theme, and could show a visitor what only others may see. A picture cannot be clicked into or read out, and draws only the widgets it has room for. The widgets of an opened dashboard ask for their data when they come into view. A chart asks once for all it shows (`GET /series/{id}/chart`), and all the numbers of a dashboard ask together (`GET /series/latest`), so that a dashboard keeps to 15 calls. Sources and licences are named once, under the widgets (owner, 2026-12-21); a widget is as high as its content. Orange and red stay the colours of warnings and alarms, so no series gets them. ECMWF's temperature and wind for the nearest grid point are drawn as issued and named as ECMWF's: they are not a forecast of the station.
- **Files name a series by its key** (`series_key`), not by its number; `sync` looks the number up and leaves out a dashboard whose series is missing. A dashboard has a sentence about itself (`about_sl`, `about_en`) and a mark `draft`.

**Consequences.** The board of a logged-out screen lacks 112 interventions and road events and says so; a session ends after 7 days at the latest, so a screen in a room has to be logged in again. The dashboard is marked as a draft: nobody of its audience has used it yet (plan 16 step 1).

## D-091: Dependencies: supply areas by company from the cadastre, single road accesses, the cascade in memory (2026-12-21)

**Context.** The reviewed dependency model (D-089) left the building of it open: whose territory a village is in, how the uncertain part of an area is kept, how a road can be an entity.

**Decision.**

- **Territory by who runs the poles.** The cadastre names who runs each of 640,000 poles, cabinets and transformer stations; a settlement belongs to the company with the most of them. No list of municipalities is needed.
- **The uncertain part is exact.** Where a second substation is less than 1.25 times as far as the nearest, the place is contested; that border is a circle, so the core is an intersection of circles. Residents are kept by the set of stations that might feed them, so any set of failed stations gives a true range and nobody is counted twice.
- **A single access is an entity** (`road_segment`, class `internal`): consecutive road edges with the same places behind them. The road graph has gaps; a road ending within 2 m of another counts as joined here, though not in `road_edge` (D-059), because a missed single access is better than an invented one.
- **Unnamed power lines are not followed** when one entity stands for many lines: the answer lists them instead of naming 23 substations cut off.
- The cascade runs in memory over all links. It has no API route: scenario type 3 brings it, with the agreed wording. The links are read by class `internal` only.

**Consequences.** 96 supply areas over the whole country, 77 % of residents in cores; 751 road stretches that alone cut off 546 settlements, 11 hospital sites and 62 care homes. `cut_off` comes from a grid without parallel circuits and is found too often. The check of single accesses on a map followed on the same day (D-096: 705 stretches, 488 settlements).

## D-092: Forecasts are issued at 02:20, 08:20, 14:20 and 20:20 UTC; ECMWF's runs are fetched as they come (2026-12-21)

The owner asked for the best time to make the forecasts. What decides it is when their inputs arrive. Measured on 2026-12-21:

| Input | When it is in our store |
|---|---|
| ARSO rivers and sea (`arso_live`) | every half hour, 17 to 46 minutes after the time of the value; at an issue time every series had its newest hour |
| ARSO air quality (`arso_live`) | about three hours behind at every issue time, whatever the minute: that is how the provider publishes |
| ELES (`eles`, `eles_slovenija`) | fetched every six hours; three to six hours behind at the issue times |
| ECMWF 00 UTC run | in ECMWF's bucket at 07:34 UTC (20 and 21 December); the 12 UTC run at 19:34 |

Before this, ECMWF was the input worst served. The job asked every twelve hours, at hours set by its last restart, only for the 00 UTC run and only up to **yesterday's**. A forecast therefore read weather that was 28 to 52 hours old.

**Decisions.**

- The job `ecmwf_opendata` asks every half hour, up to today's runs, and also takes the 12 UTC run of today and the two days before (`--recent-hours 12`; no archive of 12 UTC runs is built). A run that is not there yet costs a few requests and is asked again.
- The four live groups are issued at **02:20, 08:20, 14:20 and 20:20 UTC** (`offset: 140min`), in place of 00:20, 06:20, 12:20 and 18:20. At 08:20 and 20:20 the newest ECMWF run is eight hours old, at the other two fourteen. In Slovenian time that is 09:20 and 21:20 in winter, 10:20 and 22:20 in summer: a fresh forecast at the start of the working day.
- All four groups keep one schedule. Rivers and sea would do as well at any minute; one schedule is one thing to watch and one batch on the GPU.
- `publication_lag.ecmwf_opendata` is 8 h (was 9): a back-test at 08:20 then reads the run the live forecast reads.

**Not changed.** Every six hours stays (D-057). Power would gain from an issue time right after the ELES fetch, but that job's hours move with every restart: the scheduler knows periods, not times of day. A job that runs at set times is the remedy, for ELES and ECMWF alike; until then ECMWF is simply asked often. Air's three hours are the provider's.

**Consequences.** The count of issue times in a row for the plan's live check goes on over the change (one interval is two hours longer). Back-tests of periods before today have only 00 UTC runs, so they are slightly harder on a model that reads weather than the live schedule is. 12 UTC runs add about 32,000 rows a day to `forecast_value`.

## D-093: Warnings from forecasts, kept apart from what was measured (2026-12-21)

Plan 13, steps 17 and 18: rule kind `forecast_exceedance`, one rule (`forecast_threshold`) for rivers and air.

- **What it holds against what.** The newest forecast of the model shown for a group against the threshold rules that already exist for the series (high water, limits of air quality). It has no numbers of its own, so a changed threshold changes both.
- **When.** The probability of being above the threshold at some step within 7 days (or as far as the forecast reaches) is at least 0.5: more likely than not. It is read from the quantiles; beyond the outermost quantile only that bound is known, so a forecast never says more than 90 or 99 %. The probability is of the most probable single step, not of the whole period, so it is rather too low.
- **0.5 is not tuned.** It has not been tested against history; the back-tests score the forecast, not the warnings. Hits and false alarms are to be counted before anybody relies on it.
- **Means and days on end** use the measured hours before the forecast. The quantiles of the hours are averaged, as if they moved together: the band of a mean is rather too wide.
- **One per series**, about the highest threshold expected, renewed at every run. It ends when a later run falls below 0.35, when the measured alert opens (`evidence.measured_alert`), or when there is no forecast for 8 hours.
- **Kept apart.** Level at most `warning`; not in `GET /alerts` but in `GET /forecasts/warnings`; no event, no CAP message, no notification. On screen a broken outline and the word "expected". A visitor sees it where they see the series.
- **The alerts page also lists the incidents that the board shows** (fires, accidents, closed roads, felt earthquakes of the last 24 hours). They are reports of others, not alerts of the rules: no level, nobody acknowledges them. The municipalities at risk on the board are a standing exposure, not something that happens, and are not listed.

## D-094: Official warnings come from MeteoAlarm; a missing message means withdrawn (2026-12-21)

Plan 12, step 14. Connector `meteoalarm`, reader `events/warnings.py`.

- **One feed, not ARSO's pages.** MeteoAlarm's feed for Slovenia carries the messages of both of ARSO's services, weather (with avalanches and the coast) and waters (floods by river area), with the outline of each area, under CC BY 4.0. ARSO's own files hold the weather only, one file per region and hazard, and no licence is stated with them. So the connector is not called `arso_warnings` and does not pass the ARSO gate.
- **One event per office, hazard, area and beginning.** A message that changes the colour or the end changes the event. Green says "no warning" and makes no event.
- **A message missing before its end was replaced or withdrawn.** The feed drops a replaced message at once and keeps one that ran out for about four days. The event ends at the poll that no longer has it (`ended_early`); one that had not begun is deleted. An answer that is not a list of warnings is an error and ends nothing.
- **Every 10 minutes**, kept only when a message came or went.
- **An area, not a place.** The outline is stored; the event is tied to no municipality, because it covers many. Municipalities are found by the map (`bbox`). `GET /events?type=official_warning&ends_after=<now>` gives what is in force or announced.
- **The words are the office's own**, not translated: the waters write in English only.
- **Ours stay apart.** These events are not alerts of our rules and close or open none.
- Set aside by the owner on the same day: schools (B4) and damage in euros (step 13).

## D-095: Alerts grouped by area; plan 11 is closed (2026-12-21)

Plan 11, steps 9, 18 and 19.

- **Open hazard alerts are grouped by quantity and area** in `GET /alerts/areas`: a query, not a table. The area is the statistical region, because 212 municipalities would leave a storm as many lines; `by=municipality` gives the finer view. The alerts page shows one line from three places on; fewer stay single.
- **The municipality of a station is computed** from the outlines at each request, not stored (plan 12 step 3). A station in none is grouped without an area.
- **A CAP message has the outline of the municipality**, simplified to about 100 m, instead of a circle of 5 km. The circle stays for a station that lies in none.
- **Official warnings do not become alerts of ours** (the owner). The site lists them first, from the events (D-094); copies among the alerts would be the same warning in two places.
- **The area filter of a subscription and one mail per area** wait until notifications are switched on (the owner; plan 18 item 31).

## D-096: Places with a single road in, checked against OpenStreetMap; roads go on across the border (2026-12-21)

Plan 12, part D; amends D-091. All 546 settlements said to have a single road in were compared with the OpenStreetMap extract of Slovenia (Geofabrik, 2026-12-21): is there another way for a car when that stretch is closed? 441 no (81 %), 99 yes, 6 could not be judged. OpenStreetMap is used for this check only; nothing of it is stored.

- **What was wrong.** 14 places have their second road through Italy, Austria or Croatia, and the cadastre ends at the border. Others hang on gaps of a few metres in the cadastre, or on roads the cadastre has as forest roads, whose own gaps were not closed.
- **The border.** A public road up to class 9 that ends within 30 m of the border goes on, and all of these are joined outside. 128 of 141 such roads do go on in OpenStreetMap. Of the public paths (class 10) that end there only about one in three does, so they only set `minor_road`.
- **Gaps** up to 5 m count as joined (2 m before), of forest and uncategorised roads too. Longer ones were tried: 20 m removed 7 more wrong places and 6 right ones.
- **Result.** 488 settlements on 705 stretches. 324 are without the mark `minor_road`; of these OpenStreetMap confirms 290 and contradicts 29 (63 of 469 before).
- **What stays wrong.** About one unmarked place in eleven has another road on OpenStreetMap: roads that the cadastre lacks or has as not public, and gaps longer than 5 m. The confidence stays `derived`. OpenStreetMap may itself be wrong, and it does not say whether a truck gets through.

## D-097: Passwords of our own beside GitHub and Google, and groups of people (2026-12-21)

The owner's wish: accounts with a username and a password, and a place in the portal to manage people and put them into groups. It changes D-033, which had no passwords.

- **Still by invitation only.** An admin makes the account and sends the one-time link; through it the person chooses a password or links GitHub or Google. A forgotten password is replaced the same way. Nobody but its person ever knows a password: an admin cannot set or see one in the portal. The command line has `passwd`, which asks for it at the keyboard.
- **scrypt from the standard library** (N = 2^15, r = 8, p = 1: 32 MB for one guess), with a salt; `argon2id`, which plan 17 named, would have been a new dependency. At most four hashes are worked out at a time.
- **At least 10 characters**, not one of the first anybody would try, without the username in it. No rules about kinds of characters and no expiry.
- **Limits.** Ten tries in a minute from one address, as for the other logins, and ten in a quarter of an hour at one account from anywhere. The second can be used to lock somebody out of the password login for that time; GitHub still works. Counted in the API's memory: a restart forgets them.
- **The second factor stays required** for `operator` and `admin`, however they log in.
- **Every refusal is the same answer** and costs the same work, also for a name that does not exist. A name that nobody has is not written to the audit log: it may be a password typed into the wrong field.
- **A new password ends the account's other sessions.**
- **A group opens sources, a role stays with the person.** `source_grant` is for a person, an institution or a group; members see what is granted to any of these. Groups have no role: what somebody may do is read in one place.
- **The pages belong to the portal** (`/login`, `/login/code`, `/account`, `/people`); the API answers JSON or leads there.

## D-098: Scenarios, first part: the framework and what lies inside a footprint (2026-12-21)

**Context.** D-044 specified type 1 before the flood zones, buildings and residents of plan 12 existed. They exist now (D-067, D-075, D-080), and differ from what was supposed.

**Decision.**

- **Type 1 counts as `exposure_static` counts** (D-080): a building by its point, not its outline; residents as the estimate per building, not as shares of census cells. So a zone gives the same numbers in a scenario and on the map, which a test compares. What is new are drawn outlines, surroundings of an entity, roads, ages and the list of facilities.
- **Floods only among the zones.** Landslides and wildfire are grades at buildings and facilities, not areas.
- **A scenario is not changed after it was saved**, and not deleted through the API. Other assumptions are another scenario, so what a run says about its assumptions stays true. One run of a scenario at a time.
- **A run is one transaction with one view of the database.** A failed run keeps its error, has no rows and is not tried again by itself. It is given up after ten minutes in one statement.
- **Scenarios are `internal`, always, and need a login even to be told that they do not exist** (401). Saving and running need the scope `write:scenarios`, which a token may hold, and the right to see internal data. So facilities of every class are counted: hospitals, health centres and care homes are `restricted` (D-064), and a result without them would read as if none lay inside. The counts for everybody (`GET /exposure`) leave them out.
- **Fewer than ten residents in a drawn outline are not stored as a number.** The draft kept the number and hid it when shown.
- **Buffers reach 25 km**, not 50: a circle of 50 km is larger than the 2,000 km2 allowed.

**Consequences.** Job `scenarios` of the supervisor; no migration. The type is marked *experimental* in every answer until `docs/validation/flood-2023.md` exists.

## D-099: Traffic now comes from the counters and the reported jams, not from NAP's stretches (2026-12-21)

The owner's choice, instead of the old map's layer of slow road stretches (D-024, D-081).

- **What is shown.** Each direction of a road counter with its speed now, and the jams that the road operators report to NAP and that are still open. Between the counters nothing is known, and the page says so.
- **Usual speed.** Per lane the 85th percentile of the hourly means of the last 14 days, of hours in which vehicles passed all the time (a counter without vehicles reports 0 km/h). The speed limit in the feed is no measure: it says 50 km/h on roads driven at 97. With fewer than 12 such hours a lane has no usual speed.
- **A direction** is its lanes weighted by their vehicles, with the usual speed weighted the same way. From 90 % of the usual speed it is free, from 75 % a little slower, from 50 % slow, below that almost standing. Below 60 vehicles an hour nothing is said, unless a lane is occupied for 20 % of the time or more: then they stand.
- **Checked** on 2026-12-21 at 17:20: the slowest were Malence, the southern and the northern bypass of Ljubljana, which NAP reported as jams at the same time.
- **A counter that is always slow** counts as usual: this shows what is out of the ordinary, not where roads are too small.
- **The old layer** needs the shapes of 107,000 stretches from a table of about 3 GB. It waits in the backlog (`PLAN.md`); the travel times are still collected.

## D-100: R2, RMSE and an error in percent beside the skill of a forecast (2026-12-21)

The owner asked which model makes a forecast and how good it is, in numbers people know. Adds to D-057, changes none of its scores.

- **What is kept.** `forecast_score` has the mean and the variance of the measured values of the compared cells (`y_mean`, `y_var`, revision 0023). R2 is 1 minus the squared error over the spread of the measured values around their mean over all rows taken together.
- **Scores from before** get them from the store (`python -m soca_fm.forecast measured`): of all hours the forecasts of that day could reach in the lead bucket, because the cells themselves are gone. Near the exact value, not equal to it.
- **In a row of the table:** back-tests only, the first 24 hours ahead. Live scores are not mixed in.
- **Percent** is the mean absolute error over the mean measured value, and only where zero means none: not for levels and temperatures.
- **On the page of a model** the numbers of a group are medians over its series. The skill stays the geometric mean of D-057.
- **Models beside each other** are compared only on the forecasts that every model tried in the group made. The models were tried on different periods (the river model with rain and snow in a calm December, Chronos-2 in the summer of 2020 too), and over all of their own forecasts the better one looked worse.
- **No R2** for a series whose spread is below a thousandth of its size: there is nothing to explain. Below 0 only "below 0" is shown.
- **What R2 hides.** A slow river has a high R2 with any model, the simplest too. The page of a model therefore shows it beside the other models, and says so.

## D-101: Fire and police stations come from OpenStreetMap (2026-12-21)

Plan 12, register B4. The owner asked for them from OpenStreetMap, since no open national register of either was found. Connector `osm`, importer `infra/stations.py`.

- **The nightly extract of Geofabrik, in parts.** The public query servers were overloaded all day. The extract is a zip of 0.8 GB; its two layers of points of interest are read with requests for parts of the file, 5 MB in a few seconds, without a new dependency.
- **What it gives** (extract of 2026-12-20): 912 fire stations and 111 police places in Slovenia. For comparison: about 1,300 volunteer fire societies, and 99 police stations by the police's own page. So some fire stations are missing, and the police places include offices, administrations and doubles in kind.
- **Left out:** offices of the fire brigades' associations, training grounds, border crossings, municipal wardens. Two objects of a kind within 100 m are one place.
- **The kind is read from the name** (`attrs.register.kind`) and is `unknown` where the name does not say. Most fire stations are houses of volunteers, not manned at all hours: do not read a count as a readiness.
- **Kept separable.** The licence is the ODbL (share-alike): `attrs.origin` begins with `osm:`, `geom_quality` is `approximate`. An entity's page and the exposure answers credit it. A database given on under other terms must leave these out.
- **Counted like other critical places** in the exposure, and in the dependencies (assumed supply area, single road in): 93 fire stations and 17 police places have a single road in.
- An official list replaces them when there is one.

## D-102: River forecasts read the rain, the snow and the gauges upstream (2026-12-21)

The owner asked that a river forecast consider the gauges upstream and the weather: the snow lying, temperature and rain. Until now each gauge was forecast from its own record alone; the weather at the nearest grid point had not helped (D-088).

**What is new.** `forecast/runoff.py` gives a gauge two inputs:

- **`runoff`**: the flow its catchment should give, from a small conceptual model (HBV: a snowpack in five bands of elevation, soil, a fast and a slow store, the channel; `forecast/_hbv.py`), run in steps of six hours from two years before the issue time and on through ECMWF's forecast. Snow, wet soil and slow flow are therefore what the weather since then has made them.
- **`upstream`**: the discharge measured at the gauges next above, together. Past only.

**The catchment** is every stream that flows to the gauge on the register of waters (D-055); rain and temperature are the mean over the grid points around those streams, by their length. The areas of D-083 were not needed. Abroad nothing is seen: the Drava, the Mura and the Kolpa lack most of their catchment, and there the gauges upstream carry what is known.

**The fit** (`forecast/runoff_fit.py`, a few minutes, writes `forecast/runoff.json`): 14 parameters for each of 151 gauges on ARSO's daily discharge of 1995 to 2018 and ERA5-Land from Copernicus (CC BY). In 2019 to 2024, which the fit has not seen, the Kling-Gupta efficiency is 0.76 in the middle (0.54 and 0.87 at 10 and 90 % of the gauges; 1 is perfect). The simulated snow follows ERA5-Land's snow depth (correlation 0.93). It has not been compared with ARSO's snow stations.

**`chronos2_runoff`** is the mean of three forecasts of Chronos-2: from the gauge alone, with `runoff`, and with both inputs. Nothing in Chronos-2 is trained.

**Back-tests.** Hourly, 2026-12-02 to 12-18, every 12 hours, 33 issue times, 326 series, ECMWF as issued; skill against seasonal naive:

| Model | 1-6 h | 7-24 h | 25-48 h | 49-72 h | coverage of 10-90 % |
|---|---:|---:|---:|---:|---|
| Chronos-2 | +0.55 | +0.10 | +0.06 | +0.04 | 74 to 81 % |
| Chronos-2 with runoff | +0.56 | +0.19 | +0.20 | +0.18 | 76 to 81 % |
| the same, oracle | +0.56 | +0.19 | +0.21 | +0.20 | 76 to 80 % |

Daily means, 2023 and 2024, ECMWF as issued, every sixth day, 148 gauges, made with a prototype of the same method; less error than persistence:

| Model | day 1 | day 2 | day 3 | highest 5 % of flows, day 2: error | and bias |
|---|---:|---:|---:|---:|---:|
| Chronos-2 | 16 % | 23 % | 19 % | 5 % more | -76 % |
| Chronos-2 with runoff | 30 % | 44 % | 40 % | 33 % less | -47 % |

Hourly in the summer of 2020, with ERA5-Land in place of a forecast (so better weather than anyone had): 34 against 32 % less error than seasonal naive at 7 to 24 h, 30 against 30 at 25 to 48 h, 24 against 26 at 49 to 72 h.

**What it does not do.**

- **An extreme flood is still far too low.** On the morning of 3 August 2023 it gave 13 % of the peak in the middle over the 41 gauges that rose above eight times their mean, on the 4th 14 % (Chronos-2: 10 and 7 %), and only on the 5th, when the water was there, 73 % (41 %). Even its 90 % quantile gave a fifth to a quarter of the peak the day before. It must not be read as a flood forecast; ARSO's warnings are that.
- In the first six hours the newest value held (persistence, +0.65) is still better in the mean over series, as before.
- Dams and power plants are not known to it.

**Tried and not taken:** the simulated flow alone (better in wet years, worse than Chronos-2 from the second day in summer); the logarithm of the flow (runs away on small streams). The weights of the three were chosen on the same periods as shown; the wet years and the live scores to come are the fairer test.

**Consequences.** A run of the group reads two years of ECMWF runs at each issue time. If they cannot be read, or ECMWF is silent for days, `chronos2_runoff` has no forecast for that issue time and the others are stored. The run keeps the snow of each catchment at the issue time (`inputs.groups.rivers.runoff.snow_mm`). 28 days of hourly context hold few floods to learn from; a longer one is to be tried as the hourly record grows.

## D-103: A map of the objects themselves, drawn from our own vector tiles (2026-12-21)

The owner asked for a page like the map, without sensor data, that shows every entity the twin can depict, "so that we are aware of all that is possible".

- **`/objects`**, open to everybody, each caller seeing what their role allows. Every type of the vocabulary is listed: counted, with those that have no position, and at the end the types of which there is nothing (the two reasons, no data and no permission, are not told apart, so that nothing is given away).
- **No measurement is on it.** Measuring places are there as places, folded and off at first; what is measured is on the object's own page.
- **Vector tiles, on Leaflet.** The answers as GeoJSON hold at most 5,000 objects; bridges, settlements and pipelines are more or heavier. The tiles of plan 12 step 7 are decoded with `@mapbox/vector-tile` and `pbf` (BSD) and drawn on a canvas; the map library stays the one the portal has.
- **Tiles of types asked for by name** hold areas too, and at every zoom; without names the old rule stays (critical types from afar, no areas). What is smaller than about three pixels is a point, or a bridge would vanish from afar.
- **Tiles are counted apart** in the requests per minute, five times the allowance: a visitor without a login has 60 a minute, which one look around the map would use up.
- **Colour is the group, shape is the type** (`web/src/components/map/entityKinds.ts`). A type added to the vocabulary shows in the last group until it is named there.

## D-104: River forecasts are mixed with a net that can go beyond the record (2026-12-21)

The owner asked what to use for floods: something that can go beyond the values observed, so not trees; a linear regression, an MLP, or more advanced deep learning; with past values and their aggregates over the catchment as inputs. The models of our earlier study of river levels (`rok-klancic/foundation-models`: ridge, LightGBM, N-HiTS, TFT, TimesFM, Chronos-2) were looked at too. Fine-tuning Chronos-2, which that study also prepares, was not tried.

**The comparison.** Daily mean flow of about 140 gauges, one to three days ahead. Learnt from 1995 to 2018 with ERA5-Land; tested on 2023 and 2024 with ECMWF's forecasts as issued. Less error than persistence on day 1, 2 and 3:

| Model | all days | highest 5 % of flows |
|---|---|---|
| Chronos-2 with runoff (D-102) | 30 / 44 / 40 % | 27 / 34 / 28 % |
| linear, per gauge, 79 inputs | 28 / 43 / 40 % | 40 / 49 / 37 % |
| linear, floods weighted | 6 / 24 / 26 % | 41 / 49 / 38 % |
| MLP, the same inputs | 43 / 52 / 48 % | 40 / 46 / 37 % |
| **MLP, floods weighted** | 40 / 50 / 46 % | 40 / 51 / 41 % |
| LSTM, 120 days | 41 / 49 / 45 % | 46 / 51 / 42 % |
| LSTM with states passed along the river network | 41 / 49 / 45 % | 44 / 51 / 41 % |
| Temporal Fusion Transformer | 41 / 49 / 46 % | 48 / 52 / 43 % |
| N-HiTS (trained for less long) | 30 / 42 / 41 % | 37 / 48 / 37 % |
| mean of MLP, LSTM, network, TFT | 42 / 50 / 46 % | 46 / 52 / 42 % |

All of them have a straight-line path from the inputs to the answer, so that none is bound by what it has seen. A temporal convolution and a plain transformer were stopped before they were tested: they were slow and, on 2019 to 2022, the convolution was no better. The LSTM, the network and the TFT were trained once each, the MLP and the linear models are not tuned beyond what is said here; differences of two or three points mean little.

**Decision.** The MLP with floods weighted (`forecast/river_net.py`). The deep sequence models are up to seven points better on the first day of high flows and equal after it; the MLP needs no GPU and no library, reads the 28 days of context there are, is fitted in a minute, and what it is given can be read in one function.

- **Inputs** (76): the past flow with its changes over 1 to 10 days, means and highest values over 3 to 28; the same of the gauges next upstream and of all gauges upstream together; the simulated flow of the catchment; its rain over 1 to 28 days, temperature and snow; for the days ahead the simulated flow, rain, temperature, melt, and rain times how wet the catchment is.
- **Beyond the record**: with 200 mm of rain in a day on a river at its mean flow it answers 22 times the mean flow, with 800 mm 90 times, in the middle over the gauges.
- **Fit** (`forecast/river_net_fit.py`, `river_net.npz`): the shipped one on 1995 to 2024; every number in this entry that is said to be a test is of one fitted to the end of 2018.

**`river_mix`** is what is shown. The net knows days, not hours, and not where the river stands this hour. So the hourly forecast of `chronos2_runoff` is moved so that its daily means come 25 % of the way to the net's on the first day, 50 % on the second and third. The weights were chosen on the summer of 2020, the one other period with hourly values. Water levels are moved by the rating curve of the gauge. If the net has missed to the same side on nearly all of the last 14 days (a river diverted, a gauge moved since 2024), the median miss is taken off.

**By the hour**, less error than persistence at 7-24, 25-48 and 49-72 h, discharge, the gauge in the middle and the highest 5 % of flows:

| | middle gauge | high flows |
|---|---|---|
| Summer 2020, ERA5-Land's rain: Chronos-2 with runoff | 26 / 27 / 30 % | 12 / 8 / 7 % |
| the same: `river_mix` | 28 / 32 / 31 % | 18 / 20 / 17 % |
| 2 to 18 December 2026, ECMWF as issued: Chronos-2 with runoff | 0 / 11 / 14 % | 0 / 20 / 17 % |
| the same: `river_mix` | 8 / 31 / 31 % | 9 / 46 / 36 % |

In December it was better than `chronos2_runoff` at about three gauges in four, and worse at some small and dammed ones. The correction for a constant miss was added after seeing December, so that period is not a clean test of it.

The shipped files through the back-test of the system, all 326 series, 2 to 18 December, 33 issue times; skill against seasonal naive (coverage of the 10-90 % band):

| Model | 1-6 h | 7-24 h | 25-48 h | 49-72 h |
|---|---:|---:|---:|---:|
| Chronos-2 with runoff | +0.56 (81 %) | +0.19 (79 %) | +0.20 (78 %) | +0.18 (76 %) |
| `river_mix` | +0.56 (82 %) | +0.19 (83 %) | +0.25 (84 %) | +0.20 (82 %) |
| `river_mix`, oracle | +0.56 | +0.20 | +0.27 | +0.26 |

**Warnings of high water, replayed.** ARSO's first high-water level, daily means, every third day of 2023 and 2024, only from days on which the gauge was still below it; it was passed within three days 166 times:

| Warn when the probability is at least | Chronos-2 with runoff: right / for nothing | `river_mix`: right / for nothing |
|---|---|---|
| 50 % (the rule of D-093) | 7 / 10 | 23 / 16 |
| 25 % | 25 / 49 | 62 / 76 |
| 10 % | 53 / 202 | 92 / 295 |

The rule stays at 50 %: 41 % of its warnings are for nothing, already more than the one in three that plan 13 names, and at 25 % it would be more than half. It finds one crossing in seven. For the second and third level it finds next to nothing.

**August 2023, replayed by the day** (the fifth acceptance check of plan 13; the owner agreed on 2026-12-21 to a replay in days, there being no hourly record). 56 gauges passed the first level, 36 on 4 August and 20 on the 5th. First warning before the day it was passed:

| | two days or more | one day | that morning | never |
|---|---:|---:|---:|---:|
| Chronos-2 with runoff, 50 % | 0 | 0 | 3 | 53 |
| `river_mix`, 50 % | 1 | 2 | 6 | 47 |
| `river_mix`, 25 % | 5 | 3 | 9 | 39 |
| `river_mix`, 10 % | 9 | 5 | 10 | 32 |

In the seven weeks before (15 June to 2 August), counting each gauge and day apart, `river_mix` warned for nothing 0, 1 and 5 times at 50, 25 and 10 %, and also missed all 46 passings of the first level at 50 %. **So the system would not have warned of the flood of August 2023.** ARSO's warnings are what to follow. The days are means; the hourly peaks were higher and the levels were passed earlier than counted here.

**What limits it now is the rain.** For 3 August noon to the end of the 4th the stations measured 172 mm over the catchments in the middle, ERA5-Land has 79, and ECMWF's runs of the 2nd to the 4th had 35 to 47. No model of rivers makes good for that. Next would be a finer forecast of rain or an ensemble, and the rain measured at ARSO's stations for the days behind.

**Consequences.** `chronos2` alone is no longer run for rivers, so that no more is stored than before; its back-tests stay. After every new `runoff.json` the net has to be fitted again. Gauges outside the 151, and water levels without a rating curve, keep the forecast of `chronos2_runoff`.

## D-105: ICON's rain is not collected for the river forecast (2026-12-21)

D-104 ends with the forecast of rain as what limits floods, and a finer one as the next thing to try. It was tried on past data before anything was built, under the condition that ICON is collected live only if it is clearly better.

**The test** (research only, D-009: nothing of it is in the system). Open-Meteo's archive of previous runs has ICON-EU (6.5 km), ICON-D2 (2 km, one day ahead only) and ECMWF IFS 0.25° from early 2024, each as forecast 1, 2 and 3 days before. Both providers were taken from it, so that their rain is equally old. The flood of August 2023 is before it and could not be tested. Read at the 83 points of the 0.25° grid the catchments use, so ICON's finer grid is not used in full.

**Rain** over 151 catchments against ARSO's stations, daily, February 2024 to early December 2026. Error is the mean absolute one after each forecast is scaled to the stations' total, against ECMWF's; the last columns are for catchment days of 60 mm and more:

| | error, day 1 / 2 / 3 | found, day 1 / 2 / 3 | of those forecast, for nothing |
|---|---|---|---|
| ECMWF | – | 43 / 38 / 38 % | 34 / 32 / 42 % |
| ICON-EU | 1 % less / 2 % more / 4 % more (none beyond chance) | 63 / 53 / 51 % | 42 / 44 / 48 % |
| ICON-D2 | 4 % more | 62 % | 41 % |
| mean of ECMWF and ICON-EU | **10 / 8 / 8 % less** | 54 / 50 / 45 % | 30 / 29 / 33 % |

**Rivers.** The net of D-104 fitted to the end of 2018 (without the Chronos-2 part of `river_mix`), 328 days of 2024, the only year with both this archive and the daily record of flow. Only the rain of the days ahead was changed, each scaled to ERA5-Land on 2025 and 2026. The first high-water level was passed within three days 120 times, most of them in September and October:

| Rain ahead | less error than persistence, all days | highest 5 % of flows | warnings at 50 %: right / for nothing |
|---|---|---|---|
| ECMWF | 40 / 47 / 46 % | 36 / 41 / 39 % | 37 / 32 |
| ICON-EU | 36 / 38 / 35 % | 36 / 38 / 36 % | 46 / 106 |
| ICON-D2 on day 1, then ICON-EU | 39 / 40 / 36 % | 39 / 40 / 37 % | 43 / 106 |
| mean of ECMWF and ICON-EU | 40 / 46 / 44 % | 37 / 43 / 41 % | 43 / 48 |
| ERA5-Land, as if the rain were known | 40 / 47 / 49 % | 34 / 42 / 44 % | 35 / 34 |

**Decision.** Not collected. ICON alone makes the rivers worse and gives three times as many warnings for nothing. The mean of the two is better rain, but on rivers it is within chance of ECMWF alone (high flows about 3 % less error, 90 % interval from 4 to 5 % worse to 5 to 7 % better), and it gives 6 more right warnings for 16 more for nothing.

**What it says about D-104.** Even ERA5-Land's rain of the days ahead takes at most 5 to 7 % off the error, on the third day. The net has learnt on ERA5-Land, which has half to two thirds of the stations' rain on the wettest days, and cannot make use of better rain than that. So the rain it learns from comes before a better forecast of it: the stations' rain for the past days (about 3 points on day 1, tried on 2026-12-21, no better warnings) and, not tried, as the rain ahead in training too.

One year with two wet spells is little for floods. The mean is worth another look when the net has learnt from the stations' rain, or when more of 2025 and 2026 has a daily record of flow.

## D-106: A place has a name that people use; its code stays inside (2026-12-21)

The owner: "names like `weather_drsi2 216` mean nothing to me".

- **At the source, not on the page.** The registry gives the name, so the map, the charts, the alerts, the files and the API all say the same. The provider's code stays in `entity_xref`, in `attrs.origin` and in the series' key, which do not change.
- **The provider's own name first.** NAP's feeds in DATEX II v3 have only numbers. The same stations in the older v2.3 feeds, and the tables of car parks and charging sites, have names; the poller asks for them once a day. Station 216 of DRSI is Pečica. "CVP - " (road weather station) before a name is left out, and a charging site also gets its town when the name does not say it.
- **Else the settlement it stands in**, for a thing with a position (DRSI's station "Test", the grid points of SLOCLIM, which had the code of their region for a name).
- **Else words and the number** ("Road section 1000", "Air quality station SI0035A"), never the code of a feed.
- **Titles of alerts** begin with the name of the place and are changed with it, the closed ones too.
- **Not done:** the 155,330 road sections of the floating-car data have a road but no name in NAP's table (109 MB); 11 old air-quality stations have neither name nor position in what we have from the EEA. Positions of car parks and charging sites are in the same tables and are not read yet.

## D-107: Road sections of the floating-car data have a line and the name of their road (2026-12-22)

The owner: "road segments do not show in my objects chart, it says that 155,357 are without a position". Changes the last point of D-106.

- **From NAP's own table.** `b2b.fcd.datexii33.locations` has the line and the road of 781,496 sections, among them every one of the 155,377 in the feed. It dates from March 2023 and is 110 MB (3 GB unpacked), so it is fetched once by hand (`ingest nap sections`) and kept as a file of 27 MB.
- **The registry places them**, not an importer run by hand: some new sections appear in the feed every day, and each sync places those from the file.
- **Name: the road and the settlement** at the middle of the section: "A2 near Hrušica", "Main road G2-106 near Ribnica". Local roads are "Local road near ...", as their numbers are on no sign. Sections of one road in one settlement have the same name; the map tells them apart.
- **On the map of objects by zoom**, as the roads are: motorways, expressways and main roads from afar, then regional roads, all from zoom 12. The panel says so.
- **Not in `/map/sites`:** the map of measurements would have to load 155,377 more places at once.

## D-108: The lines of NAP's road sections are not shown to visitors (2026-12-22)

The owner decided so when the sections of D-107 were on the map. The table with their lines came under the terms of NAP's B2B registration, and no public licence was found. The class of these entities is `restricted`: a person sees them, their names and their lines after logging in, when the account's `data_class` allows it. The positions of NAP's stations, car parks and charging sites stay public, as before. To open them again: one line in `registry/normalise.py`, once NAP's terms are known to allow it.

## D-115: The second factor is optional, and is set up with a QR code (2026-12-22)

The owner: "currently, we do not need 2FA, there is no emergency, so this should be optional". Changes D-039 and the last word of D-097 on it.

- **Who has set one up is asked for the code at every login**, as before. Who has not gets the full role at once. It is set up and turned off on the page My account, by an `operator` or `admin`.
- **What is given up:** a stolen password or GitHub account of an admin without one opens everything. The limits on tries, the rules for passwords and the audit log stay.
- **One setting brings the duty back**, for the time before outside users get such a role: `SOCA_FM_REQUIRE_SECOND_FACTOR=1`. It holds for open sessions too.
- **The QR code is drawn in the browser** (`qrcode.react`), so that the key is in no picture that a server makes or keeps. The key as text stays under it, for those who cannot scan.

## D-109: atena takes over single feeds that sentinel cannot get (2026-12-22)

*Who decides, and by what, was changed the same day by D-116.*

On 21 December the ssh key of sentinel stopped working at 22:29. The weather of ARSO comes over atena since ARSO's server does not answer sentinel, so it stopped, until 00:07. atena stood by, as D-023 has it, for a sentinel that is silent as a whole; this one was collecting everything else. The owner had expected atena to step in.

**Decision.** Sentinel's supervisor names the live feeds it has not got for 1.5 of their periods, of the services atena stands by for (only `arso_live` today), and `/api/v1/ready` gives them as `hand_over`. atena, which asks that address every 2 minutes, runs the service with those feeds only, and stops when they are no longer named.

- **Sentinel decides**, because it knows why a feed is missing. Nothing is handed over while ARSO refuses sentinel or drops it through atena too (the pause of the gate, `_arso_net`), so that atena is not blocked as well, nor while a person has paused the job.
- **Not both all the time**: ARSO blocks who asks too often, and atena is the way round it.
- **How a poll gets into the archive** is unchanged: `pull_backup` takes what falls into a hole of sentinel's own polls (D-023). It needs the same ssh key. Without it the polls wait on atena, for up to 14 days.
- When the site does not answer, atena stays with what it was last told, until after about 8 minutes it takes over everything.

**What it does not do.** The first 45 minutes of a failure stay a hole of up to an hour or so for weather and rivers: the feeds show only the present.

## D-110: Indicators are worked out when asked for, not written to `obs` (2026-12-22)

Plan 16 had a job that computes indicators and writes them as series. Those that count events are such series already (`events/counts.py`). The others are queries behind `GET /indicators/{code}`: they say how things are now, they depend on what the caller may see (a stored number would show a visitor the count of alerts they may not know of), and the slowest takes 0.9 s on sentinel and is cached for 5 minutes. What is lost is their history. One whose past is needed becomes a series then.

The days above the PM10 limit use the hours of ARSO's feed and of the EEA's archive together, unchecked values included, so the number is not the official one; the definition says so.

## D-111: A fuel price of 0.001 is no price, and not out of range (2026-12-22)

**Context.** The stations of goriva.si (SHELL most of all) send a price of 0.001 EUR/L for a fuel they do not sell. It lies below the range of `fuel_price` (0.3 to 5), so the rule `range` held about 30 series at once as faulty sensors, alert by alert, while the value says only that there is no price. The raw data and the charts already treat it as an error, hidden when read ("Semantic layer", plan 15).

**Decision.** A placeholder of a source is no value: the rule `range` does not judge it (`PLACEHOLDERS` in `rules/engine.py`, for now `goriva`: 0.001). An open alert whose newest value is a placeholder ends for want of values, as one whose value is masked. Typos (1020 for 1.020) are still out of range and still alerted.

**Consequences.** No migration, no rules sync: `jobs restart rules`. The open alerts on 0.001 end at the rule's next passes. The raw files and stored values stay as they are.

## D-116: atena judges by sentinel's data, and collects the official warnings too (2026-12-22)

With D-109 sentinel named the feeds it was missing. The owner called that bad design: a sentinel that is wrong about itself gets no help. It was also wrong in one case: a stored raw answer counted as "got the feed", even when no value could be read from it. The owner asked for a check of whether sentinel gets data, not whether the machine is up; for ARSO not to be polled by both all the time; and for the live sources that cannot be had later to run on atena too.

**Decision.**

- The poller notes when values of a feed were last stored. `/api/v1/ready` gives these ages as they are (`feeds_age_s`), without the supervisor or the database. **atena decides**: more than 1.5 periods without values, and it collects that feed. This replaces `hand_over`.
- If atena cannot learn the ages four times in a row (about 8 minutes), it collects everything it stands by for. "Not known" counts as "not collected".
- What stays from D-109: nobody asks in sentinel's place while ARSO refuses it or a person paused the job (`feeds_paused`).
- **`meteoalarm` runs on both machines.** A warning that is replaced or withdrawn leaves the feed at once. Its files are kept only when something changed, so `pull_backup` compares the messages, not the times, and takes over the changes sentinel missed, half an hour after they were seen.

**Looked at and left on sentinel**, because an outage loses nothing that cannot be fetched afterwards: `sos112_live` (the list goes back a day and a half, and the archive has every incident), `radioaktivnost_live` (the archive takes any dates), `lightning` (EUMETSAT's archive), `ecmwf_opendata` (runs of July 2026 were still in the bucket), `arso_potresi` (a window of 30 days), `goriva` (a public hourly archive). The preliminary hourly series of the 112 list would keep a hole after an outage of more than a day and a half.

**What it does not do.** Weather and rivers show only the present, so a failure of sentinel's polls alone still costs up to about 45 minutes of them, and an outage of the machine about 8.

## D-117: ARSO's air quality is asked for by the hour, the seven days only to fill (2026-12-22)

**Context.** `arso_live` asked for ARSO's 7-day hourly air quality file (1.2 MB) every six hours. More than 99 % of each answer was stored already, and the data in the portal was up to six hours behind ARSO, so the rule `stale` opened alerts on NOx, NO₂ and CO at stations that were fine, before each next download. Asking for the same file every hour would have been 29 MB a day of what we have. The owner: no redundant downloads, in general.

**Decision.**
- `aq_latest` (ARSO's `ones_zrak_urni_podatki_zadnji.xml`, the last hour of all stations, 7.5 kB) every hour.
- `aq` (the 7 days) only to fill what `aq_latest` missed: once when the job starts, after a skipped hour, after a failed request of `aq_latest`. Otherwise it is not asked for, and it is not watched for staleness (it would hand itself over to atena).
- Every request of `arso_live` carries the version of the last answer (`If-None-Match`). An answer that has not changed (304) is not downloaded, parsed or kept.
- A correction ARSO makes to an hour it already published is no longer picked up, unless that hour is filled for another reason. ARSO's official daily statistics (`aq_daily`) stay as they were.

**Consequences.** About 0.2 MB a day instead of 4.8 MB, and air quality at most about an hour behind ARSO. To deploy: pull, `jobs restart arso_live` right after one of its polls; the same pull on atena. No migration. The new feed's day tables are `aq_latest_<day>.parquet` beside `aq_<day>.parquet`; the series and their keys are the same.

## D-118: Groundwater is a live source (2026-12-22)

The hourly record of ARSO's wells was read once, on 18 December. ARSO's pages hold 30 days, and nothing in the schedule read them again. The owner: groundwater "should be a live service".

**Decision.** Two ways, for two purposes.

- **`wells`, a feed of `arso_live`, every 30 minutes, one request.** ARSO's map of the wells carries the newest reading of about 70 wells in the texts of its points. About half report every half hour, the others once a day. atena stands by for it like for the other feeds. Stored as depth from the surface in cm, negative below it, as the hourly pages have it. ARSO's map names the wells and not their codes, so `ingest/assets/arso_wells.csv` says which is which; a name that is not in it is logged. Two wells (Hrastje ŠM-1/2c, Levec Le-2/01) are not in the archive and have codes of ours, `pod01` and `pod02`.
- **`arso_wells`, once a day (`arso_hydro --mode wells`)**: the page of every well that has one, 127 of about 580. It brings the full hourly record and the wells that are not on the map. It asks without queueing behind the archives, which take weeks, and only waits for its turn at the ARSO gate.

**An unchanged answer counts as having the data** (`arso_live`). Since D-117 ARSO's feeds are asked "only if changed". The daily air values change once a day, so by D-116 atena would have collected them for most of every day.

**What it costs**: about 175 requests a day more to ARSO, of the 1,500 the archives may use.

## D-119: A citizen PM sensor in fog or at the top of its range is no measurement, and late days are judged too (2026-12-22)

Sostro's citizen sensor (11115, an SDS011) read PM10 of 675 to 1,304 ug/m3 from 17 to 20 December, at humidity
of exactly 100 %, while ARSO's stations in Ljubljana had 3 to 20. No rule caught it. Sensor.Community's
archive brings a day at once, the day after, and the rule `neighbour_pm` judged only the last five hours.

**Decision.**
- `sensor_community` flags PM `invalid` (hidden from readers and alerts, kept in the raw files) in a quarter hour
  in which the humidity sensor of the same place reads 95 % or more, and at 999.9 ug/m3 or above, the top of the
  SDS011's range. Water droplets in fog are counted as particles; at the top the sensor no longer measures.
- `neighbour_pm` looks back two days (`NEIGHBOUR_BACK`; since D-231 the 24 hours in a row and two days). An hour judged before is not judged again: an alert opens
  only after the last one of the series ended.

**Next**: the live values of Sensor.Community (plan 11, C), so that citizen sensors are minutes behind, not a day.

## D-120: Citizen sensors are read live, the archive corrects them the day after (2026-12-22)

Sensor.Community's archive brings a day the day after (D-119), so a citizen sensor could not take part in what
is happening now.

**Decision.** A second product of `sensor_community`, `live`: a loop (`sensor_community_live`, on sentinel)
that asks the live API for Slovenia every 5 minutes. One request of about 2 kB brings the readings of the last
5 minutes, so nothing is downloaded twice (about 0.5 MB a day). Each reading is asked for once.
- The values go to the same series as the archive's (`sensor_community:<sensor>:<var>`), as 15-minute means.
  The loop keeps the readings of the last half hour in memory and writes again the means of the quarter hours
  a poll touched. The archive's file of the day comes later and is newer, so its means replace the live ones.
- The same flags as the archive's (D-119): PM in humid air and at the top of the sensor's range is `invalid`.
- Not on atena and not critical: a gap is filled by the archive the day after.

## D-121: Groundwater is forecast for seven days by three models of our own (2026-12-22)

The owner asked for the best groundwater models we can build, starting from two published ones (Kenda, Peternelj et
al. 2020; Klančič and Kenda 2024), and then for the best of them live.

**What was compared.** 34 models on 75 wells, tested on 2024 and 2025 with ECMWF's forecasts as they were issued. Median
over the wells of the R2 of the change since today, at 1, 3, 5 and 7 days:

| | 1 | 3 | 5 | 7 |
|---|---|---|---|---|
| linear regression on the features of the 2024 paper (our rebuild) | 0.52 | 0.53 | 0.54 | 0.42 |
| the same features, trees for each well | 0.65 | 0.67 | 0.65 | 0.53 |
| + rain from many more stations | 0.71 | 0.69 | 0.66 | 0.55 |
| + recharge from a snow and soil balance, neighbouring wells | 0.72 | 0.70 | 0.68 | 0.57 |
| mean of an LSTM, a small network and those trees | 0.74 | 0.73 | 0.70 | 0.61 |
| **the version that runs** (levels at most 30 days back) | **0.75** | **0.74** | **0.71** | **0.61** |

The last row was fitted to the end of 2023, the others to 2021 or 2022, so the rows are not strictly alike. Its mean error
is 2.2, 5.8, 9.1 and 13.1 cm, against 5.1, 13.4, 19.6 and 24.5 cm for "no change". The models that run were then
fitted again to the end of 2025. Chronos-2 as it comes was far behind (0.54 at three days with rain and recharge).

**Decision.** `groundwater_mix`, group `groundwater`: daily means of the next seven days, once a day at 08:20 UTC, at the
wells with an hourly page that were in the archive the models learned from (at most 111).
- **Levels at most 30 days back**: the hourly record begins on 17 November 2026, the daily archive ends in 2025.
- **Rain from the fifth day on is the mean of the season**, as it was tested. ECMWF's own days 5 to 7 are not used yet.
- **Evaluated with numpy** (`forecast/wells.py`); LightGBM is needed only for the fit. The weights are too large for the
  repository: `data/forecast/groundwater_mix.npz`.
- **The pages of the wells are asked between 06:40 and 08:10 UTC.** *Corrected on 23 December:* the reason given here
  first, that the wells which report once a day, at 06 UTC, are in by then, was wrong. ARSO publishes their day only
  around the next midnight: the page of the 23rd at 07 UTC ends on the 22nd at 05 or 06 UTC, as it does at night. The
  hour is kept, since it does no harm (the live feeds waited 15 seconds at most).
- **A forecast may start from the first hours of yesterday** since 23 December: D-180.
- **The height of the ground** (the pages give the depth, the models learned heights above the sea) is known to the centimetre for 65 wells, from the readings of summer 2020 (D-026). At the other 42 wells with a page the level counts as average for the well.
  Tried on 70 days of 2024 and 2025 with the height taken away: 2.4, 6.3, 9.9 and 14.9 cm instead of 2.1, 5.4, 8.7 and 13.6.
- The time stamp of a value is the end of its day, as for every group.

**Not done**: fine-tuned Chronos-2, TFT, N-HiTS, TimesFM, river levels beside the wells, ECMWF's rain after day 4.

## D-122: How long a scenario may take: 30 seconds for a municipality, two minutes for the country (2026-12-22)

The owner: 5 seconds for the whole country beside 30 seconds for one town "is just wrong kpi". Plan 14 had it so because the country's standard zones were to be read from `exposure_static`. Type 1 computes them instead (D-098), since it also gives roads, ages and the list of facilities, which that table does not hold.

**Decision.** One municipality under 30 s, the whole country under 2 minutes, which is also what the page tells the user. Measured on sentinel with the 100-year flood zone: Celje 2.3 s, the country 85 s. Results for the country are not computed in advance.

## D-123: How sentinel reaches ARSO is watched, and ssh to atena has a key of its own (2026-12-22)

ARSO does not answer sentinel directly (a firewall, it seems), so every ARSO request goes through an ssh
tunnel to atena. On 21 December atena logged 33 logins from sentinel cut off midway, and five weather polls
were lost. sentinel's key has a passphrase. When the Windows ssh-agent cannot give it, ssh waits at a prompt
nobody sees, BatchMode or not. After 30 s the tunnel gives up and kills it.

**Decision.**
- **Seen by the operators** (`supervisor.arso_route`, on the alerts of the operations pages): the tunnel is
  down (critical, until it opens again); ARSO does not answer sentinel directly (warning, while requests go
  through atena); requests to ARSO are paused (warning). `_arso_net` records when the tunnel last opened and
  failed, and when the direct way last failed.
- **A tunnel is tried three times** (after 5 and 20 s) before a poll is given up.
- **`SOCA_FM_ATENA_KEY`**: a key without passphrase, used only for ssh to atena (the tunnel, the pull of
  missed polls, the off-site backup), with `IdentitiesOnly` and no agent. On atena it is limited to
  sentinel's address and to no pty and no forwarding of agents or X11.
- **The pull of missed polls remembers what it took** (`backup.json` `taken`). A poll merged into a day table
  can vanish from it when sentinel's own poll of the same instants wins; it then looked missing again, and was
  taken every half hour. ARSO's seven days (`aq`) only fill, so no poll of it is a hole.
- **atena standing in with some feeds** is judged on the Live page by those feeds alone (`covers`).

## D-124: A forecast that does worse than naive is flagged and warns of nothing (2026-12-22)

Plan 13, step 14; `forecast/serve.py` (`worse_than_reference`), `rules/engine.py`. The owner asked for it and closed plan 13 with it.

- **What is compared.** The live forecasts of the model shown for a group against the reference, seasonal naive, over the last 30 days of issue, all lead times together: the mean absolute error per series, the ratios joined by the geometric mean.
- **Worse means below zero, after at least seven days with scores.** With fewer days nothing is said: one odd day must not silence the warnings of floods.
- **What happens.** Open warnings of the group end (`closed_reason` "forecast worse than naive", with the skill in `live_skill`) and none opens. The forecast itself is still made, shown and scored, and the page Operations marks the group as needing attention, reason `worse`. When the skill is above zero again, warnings open again by themselves.
- **For the whole group**, as the plan says. A single series that did badly in the back-tests was left out already (the rule's `least`, D-093).
- **Against seasonal naive, not persistence.** In calm weeks persistence is hard to beat on rivers, and a flood after them is what the warnings are for.

On the first day of scores no group is below zero: rivers +0.88, power +0.70, air +0.44, sea +0.01. The first day on which a group can be flagged is about 28 December.

## D-125: ELES's quarter hours are fetched every 15 minutes, two days at a time (2026-12-22)

The owner asked why Elektro Ljubljana is read once a week. That source (`elektro_ljubljana`) is one set of files a year; 2024 is the only edition on podatki.gov.si and we have it, so it stays weekly. The live load of the same network is in `eles_slovenija` (`offtake_elektro_ljubljana`), which was fetched every six hours.

Measured on 22 December, 03:20 to 03:55 UTC, every five minutes: the report was refreshed at 03:16, 03:28 and 03:43, and each of the last two refreshes brought one more quarter hour, 28 minutes after its end.

**Decision.**

- The job runs every 15 minutes and takes yesterday and today (`recent_consumption`, `recent_production`): 12 kB and two seconds.
- The four open months are asked in full once a day, not four times. ELES corrects late (net consumption comes after about 80 days).
- The report's address is remembered for a day, and found again at once when a query fails. Finding it costs 140 kB, more than ten times the data. For the same reason the report is not asked first whether it has news.
- Traffic, compressed: about 2.5 MB a day, before about 5 MB.
- `publication_lag.eles_slovenija` in the forecasts stays 3 h: the models were tested with it.

## D-126: The travel times of road sections are readings, not time series (2026-12-22)

The owner saw the number of time series grow with every download: 170,431 on 20 December, 239,511 on the 22nd. About 53,000 of the new ones were road sections of NAP's floating-car data. "These are not time series, the roads."

- **What they are.** NAP gives the travel time of a section only when a car drove over it. Half of the 156,504 sections had one or two values in four days, 9 % had twenty or more. No section is there twice: each number has its own line in NAP's table, which knows 781,496.
- **Decision.** They get the kind `reading` in the registry (`normalise.ROAD_READINGS`). They are not counted as series, not in the catalogue, not in the list of series and not on the map of measurements. Beside the number of series the first page counts what is no series: events, buildings, places and facilities, road sections (the owner). The data flow page has them as records already. A section still shows its readings on its own page.
- **Nothing is moved or deleted.** They stay rows of `series` and `obs`, and new ones are still added. A table of their own waits for the slow-traffic layer, which will say what it must answer (`PLAN.md` §7a).
- **Counter lanes, motorway travel times, parking and charging sites stay series**: they are measured at a fixed place all the time.

## D-127: A colour means one thing on every page, and large counts are written 1.94M (2026-12-22)

The owner: temperatures under 10 °C must not be shown in warm colours, kinds of events need colours of their own, earthquakes should be coloured by magnitude and not by their number, and the same field should have the same colour everywhere.

**Decision.** `web/src/colours.ts` holds what a colour means; pages take colours from there and from `tokens.css`, not from lists of their own.

- **Temperatures** (air and water) have fixed colours by degree: violet and blue for frost, blue to green up to 12 °C, yellow for mild, orange from 20, red from 30. The steps of a legend still follow the values of the day, so that a winter day can be told apart; 5 °C has the same colour in January and in July.
- **Events** have a hue for their kind, and its strength says how many there were. **Earthquakes** are coloured by magnitude in five steps (under 1, 1, 2, 3, from 4), on the map also by size.
- **Wind** is violet, since blue is water; snow is light blue, rain blue.
- **Counts** from a million on are written 1.94M (1,94 mio.) with two decimals always; the exact number is in the tooltip.
- **Credits** name the provider without its own "Vir:", since "Data sources:" is before it, and the licence by its name. The page Data and licences has the full texts.

The first page also shows what the last 24 hours brought and how that compares with the day before (`GET /api/v1/growth`: numbers only, open to everybody, as the totals of D-126).

## D-128: The rivers across the Italian border are read live, and only live (2026-12-22)

ARSO's gauges end at the border, and the Soča goes on. The civil protection of Friuli Venezia Giulia publishes its network through an open API (CC BY 4.0): new source `pc_fvg`.

- **What.** Water level, discharge, water temperature, sea level and waves inside 13.2-14.0° E, 45.5-46.6° N: about 60 stations. The same API has rain, wind, temperature and snow; those are not taken yet.
- **No history.** The terms say that bulk downloads are not allowed and that automatic clients must not ask very often. So there is no backfill: a poll every 15 minutes asks for the time since the last good poll and one hour before it (about 30 kB), and after an outage for two days at most. Older series are given by the publisher on request; whether to ask is for the owner.
- **Sea level is a quantity of its own**, `sea_level_igm`. Koper's gauge counts from its own zero (values from 50 to 500 cm), these from the Italian height datum (around 0). Under one code they would be compared.
- **Not official** in the sense of the registry: the readings are not validated and the Slovenian flood thresholds do not hold for them, so no hazard alert comes from them.
- The river of a gauge is not stated by the API. For ten gauges it is taken from OpenStreetMap and kept as `river` (corrected 2026-12-22: Savogna d'Isonzo is on the Vipava, not on the Soča; the Soča's discharge is at Gorizia). The gauges are not placed on the river network yet.

## D-129: The board shows a standing risk only where something makes it matter, and counts people by the strength of it (2026-12-22)

**Context.** The board (D-090) always shaded the municipalities with the most people in the zones of floods, landslides and forest fires. The owner asked why Ljubljana was on it on a day when nothing happened: on a board of the situation, a shaded municipality reads as a warning. The people were always those of a 100-year flood, whatever was going on.

**Decision.** `web/src/components/board/risks.ts`:

- **When.** Flood: ARSO warns of floods or rain, or a gauge of a river or the sea is above a warning level or expected to be. Landslide: ARSO warns of rain. Wildfire: ARSO warns of fire. In force or announced. ARSO's warning counts for the municipalities whose middle lies in its area, a gauge for the one it stands in.
- **How many people.** Yellow, orange and red stand for the 10-, 100- and 500-year flood; for the very high, the high and the medium grade of landslide and fire. A warning of ours counts as yellow, an alarm as orange. The strongest cause decides. The difference is large: Ljubljana has about 970, 13,500 and 27,000 people at the three floods.
- **This reading is ours.** ARSO does not say how far water will reach. The page behind the board says so, and lists all three extents.
- **At most five municipalities a risk**, those with the most people, chosen among those concerned; under 50 people is less than the estimate can tell.
- `/situation` lists the places with the most people at any time, at the 100-year flood and the high grades, as before.

**Tried and not done.** The flood zones themselves in place of whole municipalities: at the size of the country they are slivers, and all but Ljubljansko barje disappeared under their icons. Landslides and fires have no zones in the database, only a grade for each building.

## D-130: A level that changes at once and stays is an alert, and many of one source at once are one alarm (2026-12-22)

**Context.** The owner found the first case of plan 21: the estimated consumption of Slovenia, as ELES reports it, fell to about a fifth within a quarter of an hour and stayed there. In the same quarter of an hour the offtake of all distribution networks became exactly 0, most of the production nearly so, and the sun stood still: a fault of the report, not of the grid. No rule said anything: the low value is inside the valid range, `spike` wants the value to come back, `flatline` and `stale` do not regard it.

**Decision.**

- **Rule kind `jump`** (class `data`), judged at the value itself: a step of at least `least`, larger than k times the usual large step (the 99 % quantile of the steps of 7 days). It needs no expected band, so it comes before part A of the plan. It ends with a step back of at least half the size, near the old level, or after a day ("new level"). "Past the middle between the levels" was tried as the end and dropped: the hours of a day cross it.
- **Not judged:** a step over missing values, and a series that rests more than half of the week (a pump, or the sun in winter).
- **`jump_load`, warning**, for the consumption series. Production is left out: plants are switched on and off (gas 38 and coal 18 such steps in four years).
- **`jump_power_source`, alarm**, one alert about the source when four or more of its series, production included, jump within an hour. The series keep their own alerts in the list, but nobody is told of each. (The page of a series does not show alerts on its data yet.)
- **The word is what happened, not why.** The alert does not claim a fault: a blackout would look alike. Telling them apart needs an independent source (part C, attribution).
- **It never holds back a hazard alert** (plan 21, step 12).

**Measured before it was switched on.** ELES's quarter hours since January 2023, 23 series: one or two alerts a consumption series, none for large customers, five for the pumps of Avče; the largest number of series jumping within an hour was two, and 12 on 22 December 2026. A replay by the engine from 9 September to shortly before the fault: no alert. Level shifts put into the national consumption at 40 random moments each: 98 % found at the first value at -30 %, 65 % at -20 %, 18 % at -15 %, none at -10 %.

**What ELES corrected.** ELES replaced the zeros the same afternoon, before the rule was live. The alarm was therefore seen in a dry run and a replay on the values as first published, not in the live table. A smaller step stayed in the same quarter of an hour, at one network and in the sum of all, and these two warnings are open. Whether the grid or the report made it is not known.

**Known limits.** `least` is 100 MW for all, too much for a small network: of shifts of -50 % at Elektro Celje 48 % are found, of -30 % none. Smaller and slow changes are for the expected bands. The values themselves are not masked: charts and forecasts still read them.

## D-131: Austrian weather stations: the checked archive and the live feed are one series (2026-12-22)

**Context.** Rain and snow in Carinthia and Styria reach Slovenia as the flow of the Drava and the Mura, and ARSO's stations end at the border. GeoSphere Austria gives its automatic stations through an open API (CC BY 4.0): new connector `geosphere`.

- **What.** 51 stations south of 47.1° N and east of 12.9° E, eight quantities, every 10 minutes. The live data set holds three months, the climate archive goes back to 1992.
- **One series.** The two data sets number the stations differently. They were paired by position and three days of every pair compared: temperature and gusts equal in every value, rain within 0.1 mm, pressure equal; humidity differs by at most 1 %, snow by up to 3 cm, radiation by up to 6 W/m² (12 at Klagenfurt in October, where that month was compared too). So live and past values have one key. A pair is the present site: what the provider measured at an earlier site of the same town is left out.
- **A month comes from one of them.** It is live until 14 days after its end, then it is taken from the archive once, and the checked values replace the live ones. The live feed never asks for a month that the archive gives. Where the archive has no value, the live one stays.
- **From 2021 by default**, about 19 million values a year (113 million). All since 1992 would be several times that; whether to take it is for the owner: `geosphere history --start 1992-06-01`.
- **Requests.** One of about 45 kB every 10 minutes (6.5 MB a day), and for the history two a month of data, at most 180 an hour; the provider allows 240.
- **Not official** in the sense of the registry: no Slovenian threshold holds for them, so no hazard alert comes from them.

## D-132: Alerts on values that look wrong are a class of their own (2026-12-22)

**Context.** The class `data` held two matters: that nothing comes (`stale`, `gap`) and that what comes looks wrong (`range`, `flatline`, `spike`, `jump`, `neighbour`). The owner looked for the warnings on ELES (D-130) and asked that they be told apart from "data is not coming". On sentinel 31 of the 37 open alerts of the class were silent sensors; the six others were lost among them.

**Decision** (the owner's request; it replaces "no new alert class" of D-049).

- **Class `values`** for the five kinds that judge a value; `data` keeps the two that judge whether there is one. The kind decides the class, and `rules.csv` is checked for it. Migration 0024 moves the rules and their alerts, past ones too.
- **Seen by operators only**, as `data` and `system`: such an alert doubts a source and is no message to the public.
- **Shown first.** The page Alerts opens for operators with hazards and unusual values; missing data and the system are a click away. The menu counts unusual values beside Alerts, and no longer among the troubles beside Operations.
- **Subscriptions** name the class `values` for themselves. There were none when this was changed.
- *Suspect* of plan 21 (a value outside its band, neighbours inside) will be of this class.

## D-133: The Drava and the Mura above the border come from eHYD's open service (2026-12-22)

**Context.** ARSO's gauges begin at the border, and most of the water of the Drava and the Mura comes from Austria. The Austrian ministry publishes the newest reading of about 300 gauges as an open data set (data.gv.at, CC BY 4.0): new connector `ehyd`.

- **What.** The gauges of the two basins, chosen by the first three digits of the gauge's number and by a box. The Raab and its tributaries, which flow to Hungary, are left out. Rivers give discharge, lakes their level above the gauge's own zero.
- **The published service, not the web site.** `robots.txt` of the server shuts out all crawlers, but data.gv.at names this address as the service of the data set. It is asked for one box every 15 minutes, about 5 kB (0.5 MB a day).
- **No history in this source.** eHYD's site has daily means from 1951 on (first year by gauge), but names no licence for those files, only that reprinting them is allowed for non-commercial use when the source is named. They need a source of their own that is not public.
- **Not official** in the sense of the registry: no Slovenian threshold holds for these gauges, so no hazard alert comes from them.

## D-134: What is missing of the history is told by parts and years (2026-12-22)

The operators asked for a picture of the downloads that are not finished yet, with the data that are missing.

**Decision.** The page counts the parts that the connectors plan (`chunks.detail`), by the years they reach into:

- *here*: the file is on the disk. An open part counts also when only the file under its older name is there, and only through what the connector itself declares (`Chunk.supersedes`); the page then says of which day it is;
- *missing*: closed at the provider and not here, or here without its last days (D-135). Finished means that nothing is missing, whatever the last run ended with;
- *not closed yet* and *nothing at the provider* are neither here nor missing.

The end of a download is given as a span between its speed over the last day and over the last three hours: when a provider is down for a day the two differ tenfold, and either one alone would mislead. Of those that only wait no end is given.

**Not done.** Gaps inside the files that did arrive are not looked for, and the page says so.

## D-135: A closed part is complete only if it was fetched after its end (2026-12-22)

**Context.** An archive is fetched in parts (a year, a month, eight days), and a closed part on disk counted as done, whenever it was written. A part that keeps its name when it closes then stays as it was at its last fetch. On 1 January 2027 that would have frozen the year 2026 of `cmems`, `nib_buoy`, `cdse_stats`, `police_accidents` and `open_meteo` at 18 December, and in February that of `arso_meteo`. It had already happened to `open_meteo prevruns` (18 to 20 December missing) and to the newest files of `cams_eu_forecast`.

**Decision.**

- **Done means fetched after the last day plus `settle`**, the time the provider takes to deliver that day: none by default; NIB 2 days, Open-Meteo 7, Copernicus grids 8, Sentinel statistics 10, ARSO's archive 31, reanalyses of the sea 60, GloFAS and the police 120.
- **Asked once more means once.** When the time has come the part is asked for again, and the answer counts whatever it holds, also nothing: accidents that end in June are not asked for at every run. Only a failure is tried again.
- **The day of the fetch is kept beside the files** (`raw/<source>/_written/<part>`). The time of the file counts where there is no record, or where it is older (an older copy was put back). A file copied without its time looks newer, and then the record holds. The files of before have no record: on sentinel the times of 76 of them, the 2026 parts of six sources, agree with the retrieval records.
- **Old parts are not looked at**: what had ended, with its `settle`, before 17 December 2026 was fetched after its end, because the first download was on the 18th.
- **`arso_meteo` asks only for the days since**, from a week before its newest value, and adds them to the file: about 125 requests in place of 1,500 for the half-hourly stations.
- A file of a Copernicus grid is replaced only when the new one has arrived.

**Left for later** (the owner's to decide): how often open parts are refreshed during the year. Decided on 23 December 2026 (D-188):

### How each archive is kept up to date (the table that D-135 left open)

Decided by the owner on 23 December 2026: every archive is refreshed, also those that no page uses. The rule for all: a connector fetches what is new, and whole histories only where there is no other way. Sizes and dates are those of 23 December.

**A. Stood still, a job is or will be made**

| Archive | Newest value | One run asks | How often | State |
|---|---|---|---|---|
| `eea_aq` E2a | 18 Dec | 4 lists, 75 files if all changed, about 40 MB | weekly, Thursday 03:10 | this decision |
| `gee` | 17 Dec | about 15 computations, 1 MB; compute quota by the month | weekly, Friday 03:10 | this decision |
| `cmems` | 17 Dec | the catalogue 5 times; new days of what was updated, at most 15 MB | weekly, Sunday 03:10 | this decision |
| `eo_sites` | 17 Dec | 3 computations, 5 MB; same quota as `gee` | monthly, on the 3rd at 13:00 | this decision |
| `nasa_power` | 16 Dec | 32 requests for about 4 months, under 1 MB | monthly, on the 5th at 13:00 | this decision |
| `open_meteo` archive, air quality | 17 Dec | 8 requests, about 4 months and 40 days; 10,000 calls a day | monthly, on the 7th at 13:00 | this decision |
| `cdse_stats` NDVI | 7 Dec | 12 requests for about 2 months; about 10,000 units a month, ran out before | monthly, on the 9th at 13:00 | this decision |
| `copernicus_cds` points | 11 Dec | 96 requests for about 4 months in place of the 3 GB since 1940 | monthly, on the 11th at 13:00 | this decision |

**B. Registers, fetched by hand; an importer has to follow the file**

| Register | One run | How often |
|---|---|---|
| `zzzs_rizddz` | 2 requests, 0.5 MB | monthly |
| `osm` places; power lines | 3 requests, 5 MB; 0.3 GB | monthly; half-yearly |
| `gurs_rn`, `gurs_kn` | 3 requests each, 109 and 94 MB | quarterly |
| `gurs_kgi`, `gurs_rpe` | 15 and 16 requests, 536 and 19 MB | half-yearly |
| `drsv_hidro` | 12 requests, 525 MB; only files with a new date | half-yearly |
| `traffic` counts by year, bicycles | about 40 files, 10 MB | yearly |
| `calendar` | reaches to 2028 | yearly |
| `zgs` | 90 MB | every few years |

What happens to an entity that is gone from the new file is decided with each register, before its first run.

**C. Goes on by itself:** `open_meteo` past forecasts, `geosphere` history, `cams_eu_forecast`, `efas_forecast`, `efas_historical`, `glofas_historical`; the weekly jobs of `sistat`, `eurostat`, `firms`, `gurs_etn` and `elektro_ljubljana`.

**D. Versions and closed series:** `eobs` (38 GB) only when a new version is wanted; `eea_aq` E1a once a year, when a year is verified; Airbase is closed; `published` is looked through every half year (`provenance --published`). Never: `modis_ornl`, `atena`, `sunseed`, `census_grid`, `static`.

**E. Waits:** `arso_meteo` beyond its 13 main stations and `arso_hydro` (ends in 2024), whose queue of over 200,000 parts needs an order of its own; `police_accidents` for the owner; `ehyd_daily` and `energetika-portal` are not in the repository.

**Order:** A in the order above, then `zzzs_rizddz` and `osm`, GURS and DRSV last.

## D-136: Lakes from the state water cadastre (2026-12-22)

**Context.** The owner missed lakes among the objects. The type `water_body` was there and empty; the register of water areas that gives the reservoirs (D-085) holds the lakes too, under CC BY 4.0.

**Decision.**

- **Lakes** are its areas of standing water called lake or pond, oxbow, intermittent lake or flooded pit, from 1 ha on, and those with a name of their own from 0.1 ha on, for the lakes in the mountains. "Ribnik" and the like are words, not names.
- **One lake, one entity.** Along the shores the register has slivers with the lake's name; pieces of one name within 300 m are one lake.
- **A gauge measures its lake** when the water it gives has the lake's name and lies within 300 m, or 2 km when only the gauge's settlement is known.
- **Not taken over:** whether a lake is natural. The register says so of Velenjsko jezero, which lies where a mine sank.

**Consequences.** 266 water bodies with 19.9 km2 in the register's file of 14 December 2026: 180 lakes and ponds, 45 oxbows, 41 flooded pits; 64 have a name of their own. **Lake Cerknica is not among them**: the register has no area for it. OpenStreetMap has it, in a layer of the extract that the connector `osm` does not fetch (`gis_osm_water_a_free_1`, 3.5 MB); taking it from there, under the ODbL and kept apart, is a later step. The lakes in Carinthia that `ehyd` measures are outside this register.

## D-137: The buoy Vida has a dashboard drawn for it, and three things in its data are left out (2026-12-22)

**Context.** The place Vida has 65 series: 56 of NIB, 2 of ARSO and 7 old copies of ARSO's in `atena`. 42 of NIB's are one thing, the current east and north at 21 depths. A list of them tells nobody what the sea is like, and the owner asked for a dashboard with drawings.

- **One kind of widget, `buoy`, with six views**, in a chunk that only this dashboard loads. The drawing is the way in: each value stands where it is measured, with its own date, since the parts of the buoy report separately.
- **Two moments, never mixed.** NIB has sent no waves, currents and bottom temperature since 27 September 2026. The drawing begins with the last moment that all parts have, dated; *Newest* shows what is measured now, with the ended parts empty. When all parts report again, only the newest is left. The page says that NIB has sent nothing, not that an instrument is broken: that is not known.
- **Speed and direction, never east and north.** Means are made of the components, not of the directions.
- **NIB's value is shown, for the sea at 3 m ARSO's when it is fresher**; the page says which.
- **Currents at 20 to 22 m are left out.** Their median speed is 45 to 62 cm/s at 21 and 22 m in every year since 2008, against 7 to 15 at 13 m, probably an echo of the sea bed.
- **A high wave needs wind.** The six highest readings (up to 8.6 m) came at 2 to 4 m/s. A day counts as a storm when its strongest wind is at least 3 m/s for each metre of the wave; in the eight highest true storms it was over 4. The days left out are counted on the page.
- **Values that a sensor cannot measure** (air at 62 °C) are said to be faults.
- **Access** is that of the source: the dashboard is restricted, a test keeps the widget off public ones, and it offers no download.

## D-138: A citizen sensor that has failed is information, not an alert (2026-12-22)

**Context.** Two BME280 chips of Sensor.Community had four `range` alerts open: Deskle (-149.14 °C, 648 hPa, 0 %; so since June at the latest) and Ljubljana, Štepanjsko naselje (-147.21 °C, 632 hPa, 100 %; since 21 December). The provider's files hold the same numbers, so it is no matter of units. Frozen values like these fit a chip that answers with an empty reading. The sensors are not ours and only their owners can repair them (the owner: "this can only be informative, not a constant alert"). The humidity stuck at 100 % also hid the PM values of the same place.

**Decision.**

- **One impossible reading condemns the chip for that quarter hour.** Temperature outside -40 to 60 °C or pressure outside 800 to 1100 hPa: temperature, pressure and humidity of the sensor are all `invalid`. At Deskle a plausible temperature came now and then beside a frozen pressure. The raw files keep the numbers.
- **Its humidity judges no PM.** PM without a believable humidity stays visible, as at places that have no humidity sensor.
- **A flagged value opens no alert and ends an open one at once**, for every source: readers do not see the value, so there is nothing to warn them of.
- **It is said where one looks at the sensor**: "not usable" on the page of the place, a sentence on that of the series.
- When the sensor is repaired its values are shown again by themselves.

**Not covered:** a humidity stuck at 100 % beside a plausible temperature and pressure (Ljubljana, Sostro, all of December) still hides the PM there.

## D-139: Shared bikes are live from the open GBFS feeds, and the crawl of 2014 is their past (2026-12-22)

**Context.** The twin had bikes and free docks of BicikeLJ from a crawl of 2014 and nothing since. Eight bike-sharing systems now publish the state of their stations openly (GBFS): new connector `bike_share`.

**Decision.**

- **Counts of stations only**, every 10 minutes: 358 stations, two series each, about 100,000 values a day. The feeds also list single bikes: these are not taken, since their movements are trips of people.
- **The time is the feed's `last_updated`.** JCDecaux's `last_reported` stayed hours old at stations whose counts changed. When a feed stands still nothing is stored, so old counts get no new time.
- **A station is an entity** of the new type `bike_station`. A closed one keeps its counts with the flag `closed`.
- **2014 and today are the same quantities at the same entity**, but two series: they come from two sources, with twelve years between. A station of 2014 is today's when it has the same number and stood within 150 m; else it is one of its own. The crawl itself could not be compared here: its files are not on the machine this was written on.

**Consequences.** No other archive of these systems was found, so 2015 to 2026 stay empty.

## D-140: The hourly values of EEA carry the end of their hour (2026-12-22)

**Context.** `eea_aq` stores the column `Start` of EEA's files as UTC, and its series passed as labelled by the start of the hour. Compared with ARSO's own feed, which gives the end of the hour in UTC, 41 of 75 series of 2026 agree best at exactly equal stamps. So `Start` is in UTC+1, and the stored stamp is the true end of the hour. The summer hours of citizen sensors and a file fetched on 22 December say the same.

**Decision.**

- **The label changes, not the data.** The hourly series say `period_end`. 11.6 million values keep their time, and the two sources still have equal stamps for equal hours.
- **The label is written into series already on disk**, because the files of finished years are never fetched again.
- **Daily series stay as they are**: they are stamped with their date. The 16 series EEA calls `var` were not compared and stay too.
- **2001 to 2004 get a note, no correction.** They lie about one hour later than the years after, at nearly all stations, for a reason not known. Ozone of 2000 has no usable course of the day.

**Consequences.** Days above a limit are counted from the right hours (2026: 98 station-days above 50 µg/m3 or 100, depending on the label; no station above 35 days). The air forecasts filled gaps of ARSO's feed with values one hour off; their back-tests have to be run again.

## D-144: Every power plant and airfield whose place is given, small ones as a type of their own (2026-12-22)

**Context.** The twin had 23 power plants, four of them without a position, and 6 airports under the names of villages. No register of plants with positions is open: the declarations at the Energy Agency carry none, and the cadastre has only areas of hydropower plants. The user allowed OpenStreetMap for this and wants all plants shown, whatever their size.

**Decision.**

- **Owners first, then the cadastre, then OpenStreetMap.** `infra/places.csv` holds the plants of Soške elektrarne (29) and the four large ones of Savske elektrarne, positions of three thermal plants, and the airports Portorož and Cerklje ob Krki. Neither owner states a licence, so only facts are taken and the owner is named. What OpenStreetMap has within 400 m of a hydropower plant (100 m solar, 1 km others), or under the same name within 3 km, is that plant.
- **Two new types that are not critical**, `small_power_plant` (under 10 MW, or of unknown power) and `airfield`. As critical ones they would have put hundreds of roofs among the critical places in flood zones, burnt areas and landslides, and airstrips among what depends on a substation. New in those counts are only the 9 large plants, the 4 that get a position, and 2 airports.
- **Objects close together are one plant**: 1,850 solar objects become 712 places.
- **No owners.** The connector drops the tag `operator`. A small hydropower plant keeps its name only when it begins with a settlement or watercourse within 5 km, since many are called after a family; a name with a sole trader's in it is dropped. A plant without a name is called after its settlement, with a number where there are several, which it keeps.
- **Not taken:** emergency generators, plants that give only heat, what is disused, what has no kind.
- **The whole extract is read once and thrown away** (0.3 GB, by hand, at most once a month and only when there is a newer one); half a megabyte stays. ODbL: everything of it has the origin `osm:<id>`.

**Consequences.** The map says that it shows about 1 in 90 solar plants (69,641 with 1,571 MW at the end of 2025, by the ministry). The three airports the cadastre has no name for get the names people know, and a nameless hydropower plant is called MHE, not HE: "HE Cerkno" was a small one, 2 km from the plant of that name.

## D-154: Why natural radiation rises and falls: what our data show (2026-12-22)

**Context.** The owner wants a page where people learn why the dose rate of gamma rays outdoors rises and falls. Studied: URSJV's 73 stations since 2004, 34 of them within 250 m of a rain gauge of ARSO since 2015, in half hours. The source states no licence, so this text and `radiation/examples.yaml` hold findings and pointers, no measured values.

**What holds.**
- **Rain** (3,009 rains of 2025 and 2026, the present instruments). The level rises together with the rain. A short shower gives the highest value within about an hour of its beginning, a rain of three to five hours after about two hours (times count from the start of the half hour in which the rain begins; ARSO labels its end). When the rain has ended, 6 parts of 10 of the rise are left after half an hour, 3 after an hour, nothing after two or three. Typical highest rise: 33 % for 2 to 5 mm in three hours, 47 % for 5 to 10, 66 % for 10 to 20, 94 % above 20. On dry days at the same hours the average stays within about 1 % (26,498 beginnings of rain since 2015).
- **Rule for rain:** 12 nSv/h times the square root of the millimetres in the first six hours, from 1 to 50 mm. Fitted on 2025; half of the 1,405 rains of 2026 lay within 9 nSv/h. Eight of ten rains lie between half and nearly twice the rule. Intensity adds hardly anything. After more than a week without rain the same rain gives about a quarter more. The rise is about a quarter less than usual on Kredarica, Krvavec and Rudno polje, about a quarter more at Maribor and Bilje.
- **Rain on snow** at Rateče: 25 cases, no difference proven (0.87 of the rise on bare ground, between 0.75 and 1.12).
- **Snow, at Rateče:** 10 cm take away 13 %, 30 cm 26 %, a metre 34 %. Tested on 21 winters, each left out in turn: error 9 nSv/h, without the snow 31.
- **Still nights without rain:** the level before dawn is higher than in the afternoon, by 7 % in nights with hardly any wind and by less than 1 % in windy ones (25,847 nights); 15 % at Iskrba, 14 % at Novo mesto, nothing on the peaks. This fits radon gathering near the ground; we do not measure radon.
- **Of rises above 30 %, 95 % or more had rain in the four hours before** (17 % of any hours have).

**What does not hold.**
- **Sun:** afternoons are the same with much and with little sun (15,188 dry days). It matters only through the still night after a clear day, and through melting.
- **Snow on Kredarica:** no change under metres of snow. We do not know why.
- **Height:** no line through the stations (44 of them, 2 to 2,513 m, r² below 0.01). The ground differs more. The part from space can only be shown as calculated.
- Small and not for the page: drying soil (3 to 4 % more after ten dry days, gone after twenty), air pressure (0.1 % per hPa).

**Care.** The level at most stations steps in 2010 to 2011 and in 2022 to 2024, probably with new instruments: levels are compared only within one instrument. **Time steps too** (D-158): until its change of system on 1 to 3 September 2018 the source labels its readings one hour late, dose and rain alike; whoever uses values before 3 September 2018 takes one hour off. The old instruments also gave a new dose only every 60 to 90 minutes, so rises come up to about an hour later and flatter, until the change of instrument (2022 to 2024 by station). That is no error of the clock and is not shifted. The stored values stay as they are; whatever depends on the hour here uses 2025 and 2026 only. Some days of 2025 with single high readings that do not go with rain are left out; we do not know their cause. URSJV itself writes that heavy rain can raise the readings for a few hours to at most three times the usual (gov.si, early warning network).

## D-146: The level and area of Lake Cerknica for the coming days (2026-12-22)

**Context.** The owner wants to see on the lake's dashboard what may happen with it. The rain that ECMWF forecast is stored with every run since January 2023, so a forecast can be tested with what was really known.

**Decision.** `lake_level`, group `lake_cerknica`: the daily mean of the level at Dolenje Jezero for ten days, once a day at 08:20 UTC. One set of boosted trees reads the level of the last week, the rain of the last 90 days, ECMWF's rain ahead and the season. It was fitted on ARSO's days of 1990 to 2024 with rain from ERA5-Land (CC BY; not E-OBS, whose licence is non-commercial). `scripts/fit_cerknica_level.py` fits and tests; `forecast/lake_level.npz` holds the trees (45 kB).

Test: fitted to 2022, asked on 708 days of 2023 and 2024 with the forecasts of those mornings. Mean error in cm by day ahead:

| | 1 | 3 | 5 | 7 | 10 |
|---|---|---|---|---|---|
| As on the last day | 6.6 | 18.8 | 29.6 | 38.9 | 50.5 |
| Rain ahead unknown | 3.9 | 11.1 | 19.8 | 28.3 | 39.6 |
| With ECMWF's rain | 3.1 | 8.4 | 13.4 | 18.6 | 26.8 |

- It is better than "as on the last day" on all ten days, in both years and both halves of the year (the script prints each).
- **The band** (5 to 95 %) comes from these errors, apart for much and little rain ahead. Taken from one year it held too few values of 2023, so it is 1.25 times as wide: now at least 90 % on every day in either year.
- **After the seventh day rain is hardly foreseen** (correlation with what fell 0.5 on the seventh day, 0.3 on the eighth). The answer says so in `rain_days`, for the page to show.
- **The area** of each day comes from the curve of D-143. Its range holds the error of the level and that of the curve, taken as independent. Above 480 cm there is no area.
- **A series of its own**, `soca:cerknica:level:daily`: ARSO's archive since 1954, then the mean of each whole local day of the live gauge. On the gauge's own series the scores of this forecast and of the river forecasts would overwrite each other.
- **When the rain is late**, the newest earlier run is read: yesterday's reaches one day less far, so the last day is missing. Without any run there is no forecast, only the two reference models. A forecast older than 36 hours is not shown as one.
- **Beyond the forecast: courses, not a forecast.** What the lake did in earlier years in the 60 days after a similar level (15 cm) at this time of the year (15 days). Similar to the newest reading, on its day: at first it was the mean of the day before, and on 22 December, with the lake rising by 30 cm in a day, all courses lay too low.

**Consequences.** `weather.py` gives the rain of a step as the growth of the sum over the whole step. Before, a step longer than the run's own got only its last interval; no group used that. The forecasts are scored each day like the others, against "as on the last day".

## D-143: The area of Lake Cerknica is calculated from its gauge and shown as a range (2026-12-22)

**Context.** The lake comes and goes, so no register has it. A study (`docs/studies/cerknica.md`) found that the level at Dolenje Jezero (ARSO 5680) gives its area: fitted on 54 clear Sentinel-2 scenes of October to April, with a mean error of 76 ha on years not used for the fit. In December 2026 the satellites saw 29 to 227 ha more than the curve, for a reason not known. The owner chose to show what there is now, and to have a better model designed meanwhile.

**Decision.**

- **The lake is an entity** of the type `water_body`. Its shape is the largest extent seen from space (17.2 km²).
- **Its area is three derived series**: the area and both ends of the range that holds 9 of 10 errors on years not used for the fit. Never one number alone, always with its time and "calculated by us, not measured".
- **By the day since 1954, and at the times of the gauge since 17 November 2026.** Between them nothing: ARSO has not published the levels of 2025 to 16 November 2026. The zero of the gauge has very probably not moved since 1954 (the study); that the lake bed is the same is assumed.
- **The page says that the images of December 2026 were used for the range**, so the range is not tested on newer ones. Where there is no area it says why: an old level, one too high, or none.
- **The page says that the area is probably too low.** An independent map by ZRC SAZU (January 2026) has 1.5 to 2.4 km² more at 140 to 420 cm, above what our own errors allow at most of those levels (the study has the table). **The upper end of the range therefore reaches to that map**, until there is a better model; the middle stays ours.
- **No area above 480 cm**: no scene was seen there. That leaves out 568 of 25,754 days, the highest floods (61 days in 2014).
- **May to September** the page says that it is less certain: satellites cannot check it, since plants hide the water.
- **The curve is a file in the repository**, made by `scripts/build_cerknica.py`. The server fetches no scenes.
- The series belong to the source `arso_hydro`: silence is noticed at the gauge, not twice.

**Consequences.** After a new curve, or when ARSO publishes another year: `soca_fm.infra cerknica --again`. The averages by hour and day of years before the last month are not filled by themselves: the pages read the daily series as they are, but who asks the API for averages before 2008 gets none until `store.maintenance aggregates` has run over those years. **The outline** is that of the nearest 10 cm of level, from the level at which each pixel turned to water on the images; from 250 cm on, since below it the lake is scattered water (overlap with the images 0.49, above it 0.85).

## D-141: Hourly river pages only where the live feed has none (2026-12-22)

**Context.** ARSO's pages with the last 30 days by the hour were a download of the queue, with one part per station and day. The plan so named 1,229 new parts each midnight and could never end; only 321 of the stations have such a page. At one request in 20 seconds or more it would have taken most of the 1,500 requests a day from the weather archive. What is really missing is small: 18 of 194 gauges are not in `arso_live`, and all lack some hours of 18 December.

**Decision.**

- **A job of its own, `arso_rivers`**, like that of the wells: it waits only for its turn between two units of the archives. One request to ARSO at a time and the pace stay.
- **First every known page once**, for the hours of 18 December. Then **a gauge is due when it was not asked for a week and `arso_live` lacks a whole day of it**, two to eight days back. This is read from the files each day, not from a list: a gauge that drops out of the feed is taken up by itself, and all are when the feed itself was down for a day.
- **The wells come first**: between 06:30 and 08:20 UTC the job asks nothing, since the forecast of groundwater needs the wells by then.
- **A failed page is due again the next day.** The page holds 30 days and only rows newer than the stored ones are kept, so three lost weeks are made up.
- **A download taken out of the code ends**, its process too.

**Not covered:** gaps in `arso_live` shorter than a day, and gauges that get an hourly page later; `--mode recent --kinds surface` by hand finds those.

## D-145: Power cuts from the distributors' own pages, with a login only (2026-12-22)

**Context.** Nobody publishes Slovenia's power cuts as open data. The five distributors show them on their pages. Gorenjska and Primorska allow non-commercial use; Maribor allows use within the law, with the source named; Ljubljana and Celje forbid copying and passing on without their written permission.

**Decision.**

- **Maribor, Gorenjska and Primorska are read; Ljubljana and Celje are not**, until they permit it. The map says so, since an empty area would read as "no cuts".
- **The source is `restricted`**: the same rule holds in the API, on the map, in counts and downloads.
- **No house numbers.** They are dropped in the connector, before the first file is written, and so is the name of a station's branch, which can be a house. The street or settlement stays.
- **Planned and unplanned are types of their own**, apart from `grid_outage`, which is ENTSO-E's power stations and lines.
- **A cut that leaves the list** ends then, or is deleted when it had not begun. Each distributor has files of its own, so that a silent site ends nothing.

**Consequences.** No history before the first run. The number of customers cut off is not known: nobody states it.

## D-147: Nine large substations that the cadastre lacks (2026-12-22)

**Context.** The cadastre gave 114 substations of 110 kV or more. OpenStreetMap has some that are not among them, beside power plants above all.

**Decision.**

- **Eight are added to the table of D-144** (`infra/places.csv`), with positions from OpenStreetMap and so with the origin `osm:<id>`: the yards of HE Mavčiče, HE Solkan, HE Doblar and HE Formin, RP Hudo, RTP Slovenska Bistrica, RTP Ruše (industrial zone) and RTP Šoštanj (400, 220 and 110 kV). Of each the cadastre itself has a line within 90 m.
- **RTP Kobarid is added as likely**: OpenStreetMap gives 110 kV, but the cadastre has no line to it. Its panel says so.
- **A line is tied to them only when the voltage fits.** A line of 400 kV passes 154 m from the yard of HE Formin and does not end there. The stations of the cadastre do not tell their voltages, so for them nothing changes.
- **Not taken:** Straža, which is in Croatia (Hum na Sutli); two without a name or voltage near Selce and Vič; two where 200,000 V stands for 20 kV; the railway's substations, of which OpenStreetMap has seven, too few to show as if they were all.

**Consequences.** They count as critical. They feed no supply area, since no distribution company is named for them.

## D-148: Lake Cerknica has a dashboard with one slider from 1954 into the days ahead (2026-12-22)

**Context.** The area of the lake is known by the day since 1954 (D-143), and the owner asked for a dashboard with a slider through time, the future included.

- **One grid instead of 25,000 outlines.** A picture of 34 kB holds for every 10 m the level that floods it; the browser draws any day from it. The levels of all days and the curve come in one answer of the API.
- **The areas are made in the browser from the curve that the API sends**, by the same straight lines as in `cerknica.area()`. A new curve needs no change of the page.
- **Three kinds of days look different.** The past; today, with the newest reading; and the days ahead, violet and dashed, the water striped where only a higher level would reach. Without a forecast the slider ends today and says so.
- **What is not known stays empty.** Days without a level are hatched on the slider and grey in the drawing, and play runs through them. Above the highest level seen from space there is no area. Below 250 cm there is no outline: specks show how much water there is, not where.
- **Scenery is named as scenery**: hills, trees, reeds, birds and the colours of the floor.

## D-149: The snow on Kredarica has a dashboard, counted by winters (2026-12-22)

**Context.** ARSO's daily depth and new snow at Kredarica (2513 m) go back to 1955, with 50 days missing, all in autumn 1955. The owner asked for a dashboard like those of the buoy Vida and Lake Cerknica: the snow growing and melting, this winter against all others.

- **A winter runs from August to July** and is named by both years. The deepest snow mostly comes in March to May, and some lies into July. A winter that is not over, or lacks more than 60 days, is drawn but not ranked.
- **The drawing has one scale for what is measured**: the pole, the snow at the pole, a person of 175 cm and the usual range.
- **The hut is a photograph, and the snow is calculated into it** (the owner's wish, same day). Bojan Marušič took it on 11 July 2015 and gave it away under CC0 (Wikimedia Commons, `Kredarica 2.jpg`); the page names the photographer and links to it, though CC0 does not ask for that. People and a company's sign are taken out. `scripts/build_kredarica_scene.py` makes the pictures in the repository from the original, which is not kept here. No height of the hut is published: the scale rests on about 12.5 m from the terrace to the ridge, and the page calls it an estimate.
- **The weather in the picture is measured, not invented:** flakes by the day's new snow, sun by the hours of sunshine (by cloud where they are missing, dull where both are), drops only when the snow got less on a day above zero. The snow on the mountain and the roof follows the depth at the hut, and the page says that it is not measured. At the faster speeds of Play some days are drawn together; paused, the picture shows the day itself.
- **"Usual" is the middle and the range of 8 in 10 years**, not the mean and the standard deviation: the depths are lopsided. Both are in the notes. The words from "much less" to "much more than usual" go by the place among the other years.
- **Zero is called "no snow cover"**, not "0 cm": it means no continuous cover at the station.
- **No trend is claimed.** The page gives the means of the winters beginning in 1961-1990 and 1991-2020, and says that single winters differ far more and that we do not know whether the place of measuring ever moved. Depths are rounded to 5 cm since about 1985.
- **No forecast.** It would need the snowfall of a weather model for this height and a model of settling and melting, tested on this record.
- **Whole series by the day are a route of their own** (`/series/days`), general and not made for this page, so that the next dashboard with a slider through time needs no new one.

**Consequences.** The page is as fresh as the daily archive we hold, and says the date of the last value.

## D-152: Free spaces at Ljubljana's car parks from the page of LPT, with a login only (2026-12-22)

**Context.** The twin had no car park in Ljubljana. The city's company LPT shows the state of its car parks on a public page. It names no licence and no terms of use, its robots.txt allows everything, and there is no open feed.

**Decision.**

- **`restricted`** until LPT says otherwise, as for ELES and Borzen: the owner agreed on 2026-12-22. The car parks as objects are restricted too, with name and place only. An object has no source of its own, so an account that is cleared for restricted data sees that they exist without a grant for LPT, but no number.
- **Only car parks that give a number** (24 of 51), and only the spaces for visitors. A word such as "free" or "open" is not made into a number.
- **The page's clock is the time of a value.** It has no date, so a page that stands still stores nothing, and a clock over an hour old is an error.
- **Places** come from LPT's pages, for four car parks from OpenStreetMap (marked in `coord_source`). PH Kolezija, PH Rog and Pokopališče Polje are given by neither and have no position.
- **2014 is a step of its own.** The crawl of 16 car parks was never loaded (`atena`, `bundle2014`). Its car parks have other numbers; which is which today is to be checked before the two are joined.

**Consequences.** No history between 2014 and the first run. A change of the page's layout stops the source with an error instead of giving wrong counts.

## D-151: The daily values of 13 main weather stations are asked for every day (2026-12-22)

**Context.** The archive of ARSO's weather stations is a download: an open year is read once and completed after its end (D-135). So the daily values of the main stations ended on 16 or 17 December, the day before they were read. The live feed has no snow depth for Kredarica, and its dashboard needs one. How often open parts are refreshed was left to the owner, who approved this for these stations only.

**Decision.**

- **A job of its own, `arso_meteo_main`, for a fixed list of 13 stations.** It is a list and not "every station with a daily file", since the archive will bring files of more than a thousand others.
- **One request per station and day.** The day is noted before the station is asked, so neither a failure nor a restart asks twice. The next day brings what was lost.
- **From the first day that is not whole, not from the newest value.** ARSO has precipitation and snow of a day before its temperature: on 18 December 7 of the 13 stations had 17 December only in part. A variable silent for a week has ended and holds nothing back.
- **Between 10:00 and 20:00 UTC** (since 28 December 2026 between 03:30 and 06:00, see below), away from the wells and their forecast (06:30 to 08:20). It waits only for its turn between two units of the archive, not for the end of the archive, and keeps the 1,500 requests a day.
- **The archive's own completion in February stays.** It catches corrections of the last week of the year; earlier corrections are not looked for.
- **A silent ARSO shows.** After two days without a new value from any station the job reports failure, and Operations warns two days later.

**Not known yet:** at what hour ARSO adds a day. The newest value is expected to be one or two days old.

**Changed on 28 December 2026: between 03:30 and 06:00 UTC.** The round at about 11:00 local time met HTTP 502 on 23, 25, 26 and 27 December and brought data only on the 24th. Our download on another computer had no 502 in some 1,600 requests between 02:00 and 11:00 local time on 24 and 27 December, but five times three in a row between 11:20 and 16:33 on the 27th. Two nights are an indication, no proof. The early round loses no day: at 11:00 on 24 December ARSO had no temperature of the day before for any of the 13 stations and its precipitation for 7, and in the night of 18 December, too, 7 had the day before in part. What is not whole is asked for again the next day, as before.

## D-153: The wind feed of NAP is stored as it comes, in m/s (2026-12-22)

**Context.** DATEX II defines `windSpeed` in km/h, and the road weather stations of NAP follow it. The separate feed `b2b.wind`, eight stations in the Vipava valley, does not. ARSO's station at Podnanos, 143 m from that of the feed, reads 3.74 times as much over 82 common hours (correlation 0.97). All 6,864 values are whole tenths of km/h divided by 3.6.

**Decision.** The label is corrected to m/s and the values stay as they came. Turning them into km/h would have meant rewriting stored values, their hourly and daily means and the files, for the same information. `semantics.csv` can now name one dataset of a source (`wind:windSpeed`), which wins over the plain variable.

**If the feed is ever corrected**, its values become 3.6 times larger from one day to the next, and the label has to change from that day on. The valid range of m/s (75 and 90) catches only the strongest of them.

## D-150: The burja at Podnanos, one storm at a time, with a rule of our own for what a storm is (2026-12-23)

**Context.** The owner wants dashboards that show one thing well. ARSO's station at Podnanos has the wind every ten minutes since July 2015, in public data.

**Decision.**

- **What one storm is, is our rule, and the page says so:** gusts of at least 72 km/h (20 m/s) from between 20 and 110 degrees, in at least 6 readings of ten minutes; it is over after 6 hours without one. Another rule gives another number of storms, so the answer of the API carries the rule. No official warning levels are named on the page.
- **Storms are found in the store at each request**, never kept in a file: `/api/v1/burja/storms` and `/api/v1/burja/storm`. All of it is public (ARSO, CC BY 4.0).
- **The series of the archive only.** The live observations of the same station are another series with other steps; they are not joined, so the newest storm is as new as the archive.
- **The outline of Nanos is the true one**, as seen from the station, computed from the Copernicus DEM (GLO-30) that we hold as part of the source `static`. No photograph is used. `scripts/build_burja_scene.py` paints the picture; woods, rock and fields follow slope and height, so they are no map.
- **Measured and drawn are kept apart.** The wind sock, the trees and the grass follow the readings. The cloud on the ridge, the swell between two readings, the leaves, the lorry and the village are drawn, and the page says so.
- **The force on a person, an umbrella and a lorry is calculated** by one formula with rounded values that the page lists. It does not say whether a lorry would tip over.
- **Storms by month are averages a year**, as the station has measured some months in more years than others.

**Not shown.** Whether a road was closed, and any forecast.

## D-176: The electricity of a day on a map; direction on old line flows only where it is proved (2026-12-23)

**Context.** The owner wants an animated dashboard of the grid with the power of the plants, and the flow of power if we have it. We hold production and use by the quarter of an hour (ELES), the flow over each border and the output of some units (ENTSO-E), the lines and plants (D-172), and hourly flows on 27 series of lines from ELES, but only from 1 January 2015 to 16 January 2017.

**Decision.**

- **`restricted`, both the page and the values.** Neither ELES nor ENTSO-E allows us to show the values to everybody. The two answers under `/api/v1/power-grid` give each caller only the parts of the sources they have a grant for; who has none gets `allowed: false` and no number.
- **Light moves only over the borders, and stands for the whole border.** No light runs along a line: the register has many lines only in pieces, and the present flow on them is not known to us. A line without a measurement glows evenly, and the key says so.
- **A plant has a disc only if it has values of its own:** Krško, Šoštanj (units 5 and 6), Brestanica (gas units 4 and 5) and Avče. The others are dashed rings; their power is only in the sums by kind.
- **The exchange is measured where all four borders have a value, else calculated** as production minus use and pumping, and the page says which. Over 60 days up to 21 December 2026 (some 5,650 quarters of an hour) the two differed by less than 1 MW in the middle case and by 4 MW at the 95th percentile. Without pumping in the sum the 95th percentile is 169 MW.
- **A zero that the balance contradicts is a gap.** ENTSO-E sometimes gives 0 in both directions for a single quarter of an hour between hundreds of MW. Of 151 quarters with such a double zero in 60 days, 146 agree with the balance within 10 MW and 5 miss it by more than 100 MW; none lies between. Above 50 MW the border has no value there, and the exchange is calculated. Where the balance itself is not known, the mark `suspect` that the store gives to a short double zero (D-177) decides.
- **Every part says until when it is known.** The page opens on today at the newest value, or on yesterday while today has less than an hour or its newest value is more than four hours old.
- **The newest quarter of an hour of each series is left out.** ELES and ENTSO-E both give it before it is complete: on 23 December the last quarter of hydro, gas and use was visibly too low.
- **The old flows are a part of their own**, with their date beside the picture. Values above 3,000 MW are left out as errors of the source (the store has some near -5,000,000; D-175 marks them invalid).

**The direction of the old flows.** ELES does not document the sign. We set the lines that cross a border against ENTSO-E's flow over that border in the same hours, by least squares:

| Border | Hours | Lines | Factor of each line | Median error of the fit |
|---|---|---|---|---|
| Austria | 17,907 | 3 | 0.97 to 0.99 | 7.8 MW |
| Croatia | 17,848 | 8 | 0.95 to 1.04 | 1.0 MW |
| Italy | 9,372 | 2 | 0.66 and 1.96 | 246 MW |

- For Austria and Croatia plus is out of Slovenia. In each half of the period the factors lie between 0.91 and 1.08. The plain sum of the three lines to Austria differs from the border flow by 7.5 MW on average, at a mean size of 489 MW (correlation 0.995); shifted by an hour it falls to 0.954.
- The order of the names is no guide: Obersielach-Podlog and Tumbri-Krško are plus towards the first name, Maribor-Kainachtal towards the second.
- For Italy it is not proved: ENTSO-E has values for about half of the hours only, and they do not fit. For the lines within Slovenia it is not proved either. We tried the balance at five stations, without the values above 3,000 MW. At Maribor, Podlog and Krško the factors are 0.3 to 0.8 and the median error is 54 to 84 MW; at Divača they change between the halves of the period. Beričevo comes closest (median error 16 MW): the lines to Krško and Podlog have factors of 0.93 to 0.99, but the two to Okroglo have 1.34 and 1.38, and their values never fall below 0, so they may have lost their sign at the source. On these the page shows thickness only, and the API gives no sign.

**Not shown.** The present flow on any line, and any flow that we calculated for a line.

## D-155: Natural radiation on a dashboard one can play with, for people with access only (2026-12-23)

**Context.** The owner wants the effects of D-154 to be seen and tried out: rain, snow, still nights and height, with a what-if. The network behind `radioaktivnost` states no licence, so its values may not be shown to everybody.

**Decision.**

- **The page is closed, not only its values** (the owner's words: "make it closed first"). `/dashboards/radioactivity` is `restricted`, as the one of the buoy Vida: whoever may not see restricted dashboards does not find it in the list, and its address answers 404. The values are guarded a second time: the five answers under `/api/v1/radiation` give them only to who has a grant for `radioaktivnost`; everybody else gets `allowed: false` and no number. This includes the what-if: its rules and usual levels are our own findings, but they were taken from these values. Opening a part of it is a separate decision of the owner.
- **Two rights are needed to open it and see values:** the data class of the account (at least `restricted`, for the page) and the grant for the source (for the values). One without the other gives either no page, or a page that says whom it is for.
- **The examples are named in a file** (`src/soca_fm/radiation/examples.yaml`): which rain, winter, night and stations, with the reason for each. The values are read from the store on every request, never copied into the repository.
- **Measured and calculated are never mixed.** Each part says which it is. The what-if is the rules of the study: the rise of a rain goes with the square root of the mm, with a course by its length; snow holds back up to a third; a still night adds a share per hour. Rain on snow is a plain sum. Still nights count only without rain and snow, as they were studied only so. They are counted from the level of the afternoons, as in the study. The rule for snow is from Rateče and says so at the other places. The curve of a rain is an average of many, so a single rain typically peaks higher than the curve: about a tenth for rains of up to 5 hours, about a third for longer ones.
- **The sun has no control.** It has no effect of its own in the data; it works through mixing the air and melting the snow.
- **No line for height**, and no number for the rays from space: the data show no line.
- **The place is an illustration of the fields at Rateče** (the owner's wish), painted by `scripts/build_radiation_scene.py` from a photograph by Tiia Monto (Wikimedia Commons, CC BY-SA 3.0), in summer and under snow. The two pictures are under the same licence, and the page names author, source and licence below them. The photograph itself is not in the repository.
- **Dots, rays and weather are drawn, and the page says so.** The number of dots on the ground follows the level; one dot is no amount.

**Not shown.** Why the level at Kredarica does not fall under snow. That the rise in still nights is radon: it is likely, but radon is not measured at these stations.

## D-158: Radiation readings before September 2018 keep the source's time, one hour late (2026-12-22)

**Context.** Older readings of `radioaktivnost` come late against ARSO's rain at the same place: about two hours until 2018, about one hour after that, none once the instruments were changed. There are two causes.

**Shown.**

- **The source's labels were one hour late until its change of system.** Its precipitation is ARSO's own, the same numbers, so the shift can be read exactly. The last value one hour late is of 2 September 2018, 22:00 UTC, the first one on time of 3 September, 11:00 UTC. Most stations have no dose rate in between. Against ARSO's daily precipitation the hour shows in nearly every year from 2006 to 2018 at ten stations. It is the same in summer and in winter.
- **It is not our reading.** A station's year is read in one request and every row is treated alike, but the change lies in the middle of 2018.
- **The older instruments gave a new dose rate only every 60 to 90 minutes.** A rise therefore shows up to about an hour late, also in years when the precipitation is on time. This ends between 2022 and 2024, depending on the station (Kredarica: 2024).

**Not shown.** That the old labels are winter time (UTC+1) passed on as UTC: it fits, but the source does not say so. Anything before 2006. For the dose rate the hour is very likely rather than shown: its delay behind the station's own precipitation is about the same before and after the change (0.5 to 1 hour), and behind ARSO's it fell from about 1.6 to 0.6 hours, but these correlations are weak (0.1 to 0.2) and only agree between stations.

**Decision.**

- **A note, no correction.** It stands on the page of the source and on every series that began before 3 September 2018. A correction would touch 16.3 million values (10.4 million of dose rate, 5.9 million of precipitation) and their hourly and daily means, the store would differ from what the source publishes, and the dose rate would still be late because of the instruments.
- **Whoever compares older values** takes one hour off every time before 3 September 2018, and compares the dose rate over two to three hours. The precipitation is not a second measurement beside ARSO's.

**Consequences.** Warnings use current readings only and are not affected.

## D-159: What flats and houses are sold for, per municipality and month (2026-12-22)

**Context.** The twin held nothing on the property market. GURS publishes its register of sales (Evidenca trga nepremičnin) under CC BY 4.0, a file per year since 2007, through the download service we already use. A deal in it has an address and a price: even without names it can point to a person.

**Decision.**

- **Only counts and medians per municipality and month are stored.** Single deals stay in the raw files: not in the database, the API, the map, the search or this repository, tests included. A median needs at least 5 sales.
- **No median may give a single deal away.** Two overlapping windows that differ by one sale do: in the files of 2025 and 2026, 18 of 1,532 pairs of neighbour windows gave the exact price of one sale. So a municipality has medians of whole calendar years only: two years share no sale, and every year with 5 sales or more has its price. (On the first day overlapping windows were also written where at least 5 sales had come in and 5 dropped out; they pushed out one December in nine.) The medians of a month and of the last twelve months are for the country only. Prices are rounded, flats to 10 EUR per m² and houses to 5,000 EUR, as the median of an odd number of sales is the price of one of them. What a newer table no longer gives is taken back from the database, so no old value stands beside the new ones. Still possible: who keeps old copies can compare them after a late deal came in; the rounding blurs that.
- **One to four sales are never given as a number**, nor written into the database. A municipality has one number of sales a year, that of the calendar year: 0, or 5 and more; otherwise the API says `<5`. There are no monthly numbers per municipality, from which one could be worked out.
- **The municipalities are those of today.** Two that older files name in short are joined to their names of today. Ankaran and Mirna, younger than the register, have nothing before their first whole year in the files (2015 and 2012), not a 0. The files write names in capitals, so a municipality keeps the name that another source gives it. A sale under a name that is no municipality of today counts for the country only.
- **Which deals count:** free market and voluntary auctions, without those GURS marks as another kind of deal; the whole of one flat or one house. A deal with several flats, or with a shop beside the flat, is left out, as its price cannot be divided; parking spaces, garages, side rooms and land may come with it. Newly built ones are left out, as they are sold with VAT and at other prices.
- **The price** is that of the contract, for flats per m² of **usable** area (without balconies, cellars and garages), as GURS does it. Left out as errors: usable area under 10 m²; under 200 or over 20,000 EUR per m²; houses under 5,000 or over 5 million EUR. For houses with land GURS gives no price per m², so we give the median price of a house.
- **Market deals "with unsuitable data" count** (since 23 December 2026). GURS gave that mark to 68 % of all deals of 2021, but to about a tenth of the sales of flats of 2019. Without them 270 flats would have been sold in 2021 in place of 7,380. GURS marks deals only since 2015: before, deals that are none of the market cannot be told apart.
- **A sale reported twice counts once.** From 2008 to 2013 about a quarter of the sales of single flats is in the register twice, under two numbers, as two parties reported them. The same home sold again within 60 days is one sale.
- **From 2010.** In 2008 three flats in five have no usable area, in 2009 one in five, and the prices of the others lie above those GURS published.
- **The job stops when a year falls out of line**: with less than half the sales of the years beside it no table is written, and somebody looks at the codes in the files.
- **Few municipalities have 5 sales in a month**, so the shortest time for a municipality is a year.
- **The month is that of the contract. It is written 120 days after its end**, and only when the files of all that time are here. Of the contracts of 2025, 83 % were registered within 60 days of the end of the month and 94 % within 120. The newest months are therefore left out by rule, not shown as a fall in sales.
- **Looked for once a week**: this year's and last year's file, fetched only when their date is new; older years once. The date of the database is kept and shown.

**Checked** against GURS's own yearly reports for 2014 and 2017, for the whole country (23 December 2026). "Sample" is what GURS made its averages from; we compare the same average, though the page shows medians, which are lower.

| | flats, sample | ours | EUR per m², GURS | ours | houses, sample | ours | EUR, GURS | ours |
|---|---|---|---|---|---|---|---|---|
| 2010 | 5,435 | 6,021 | 1,740 | 1,765 | 1,964 | 1,847 | 124,000 | 123,900 |
| 2011 | 5,457 | 5,995 | 1,710 | 1,740 | 2,059 | 2,017 | 120,000 | 117,200 |
| 2012 | 5,328 | 5,683 | 1,630 | 1,618 | 2,162 | 1,946 | 119,000 | 114,500 |
| 2013 | 4,902 | 5,060 | 1,510 | 1,509 | 1,750 | 1,884 | 114,000 | 107,300 |
| 2014 | 5,967 | 5,938 | 1,460 | 1,423 | 2,144 | 2,204 | 105,000 | 105,300 |
| 2015 | 5,745 | 6,495 | 1,450 | 1,449 | 2,133 | 2,195 | 108,000 | 109,700 |
| 2016 | 6,884 | 7,696 | 1,520 | 1,521 | 2,697 | 2,563 | 113,000 | 111,800 |
| 2017 | 7,136 | 8,059 | 1,610 | 1,633 | 2,958 | 2,780 | 117,000 | 115,800 |

The half-year reports give medians: flats 2,350 in the first half of 2022 (ours 2,308) and 3,070 in that of 2025 (ours 3,041); houses 136,000 (130,000) and 180,000 (175,000). GURS counts more sales than we do, 10,836 flats in 2021 to our 7,380, as it also counts new ones, shares and deals with several flats. Prices of 2018 to 2021, 2023 and 2024 were not compared: those reports were too large to open.

**Checked before that** against published medians for used flats in 2025. Those of Ljubljana and Maribor were found in press reports on GURS's yearly report; those of Kranj and Celje only at Global Property Guide. The yearly report of 2025 itself was not opened.

| EUR per m² | published | ours |
|---|---|---|
| Ljubljana | 5,050 | 4,936 |
| Maribor | 2,670 | 2,659 |
| Kranj | 3,620 | 3,619 |
| Celje | 2,660 | 2,635 |

The differences were not traced. Two likely reasons: GURS's areas may not be the municipalities, and it worked from another date of the register.

**Consequences.** GURS changed how deals are reported in the second half of 2013 and the first half of 2015, so compare across these with care. Months already written can change a little when late deals come in. Rents (from 2013, same service) are left for later: how much of the market they cover was not checked.

## D-163: Every kind of power plant has an icon of its own (2026-12-23)

**Context.** The user wants to tell solar, wind and hydro power plants apart on the map of objects, each by a different icon. The map showed two types by size, large and small, with one bolt.

**Decision.**

- **The kind comes from the registers (D-144)**, which have it for 858 of 859 plants. Two are told when reading, in one place (`store/queries/plants.py`), and not stored: pumped storage by the name ČHE (Avče is `hydro` in its register), and Krško, whose object was made from the plant's own feed. What has no kind, or one we have no word for, is "other or not known", never guessed.
- **Ten icons, told apart by shape and not only by colour**: solar, wind, hydro, pumped storage, thermal, nuclear, biomass, biogas, waste, other. From afar the 713 solar plants are dots, as other common objects are; every other kind keeps its icon.
- **The two types stay** (`power_plant` is critical, `small_power_plant` is not), so exposure and supply areas do not change. In the list they are one line that opens into the kinds; on the map a large plant has a larger icon.
- **Power is shown as a number, not as size**: it is known for 64 plants only.
- **Switching a kind off asks for nothing**: the tiles carry all kinds, and the map leaves out what is off.

**Consequences.** Large and small plants can no longer be switched on apart from each other on this map.

## D-164: Events are told in one line and stand in three phases (2026-12-23)

**Context.** Lists of events showed little more than the name of the type, the furthest in the future first: eleven times "Planned power cut", without a place, a length or a distributor.

**Decision.**

- **One place makes the line** (`web/src/eventLine.ts`), for all types and every list: what, where, when and for how long, how strong, who says so. What the source does not say is left out. An end that is not known is said.
- **Three phases, decided by the API** (`phase` of `/events`), so that each list has pages of its own: `now`, `coming` (the nearest first), `over` (the latest first). Without the parameter the order is as before.
- **An intervention counts as going on for six hours.** Nobody publishes its end; the board uses the same time.
- **An event without an end that its source has not listed for a day is over.** One that is still listed goes on, however long ago it began.
- **An unplanned cut that lies ahead is called "power cut"**, without "unplanned", until it begins. Elektro Primorska lists such cuts (Bovec, 23 December, seen the evening before). Its page describes the kind as a failure that has happened and is being repaired, which does not explain a start in the future. The type is stored as the distributor gives it.
- **The week by hour of Slovenia now has every earthquake** (the owner, 23 December), coloured by its magnitude; one that both ARSO and EMSC have counts once for who may see both. The rest of that page and the situation board keep to magnitude 2 and more.

**Consequences.** After six hours an intervention that still goes on stands under "over". Lightning is left out of the lists of the dashboard and of Slovenia now, as it comes in hundreds.

## D-165: The situation board can play a busy day of the past, and nobody can take it for live (2026-12-23)

**Context.** The user wants to show the board on one of the busiest days, by a small button "Demo". On a quiet day the board has little to show. It hangs in situation rooms, so a day of the past must never pass for the present.

**Decision.**

- **The day is 4 August 2023**, the floods: by far the most interventions of 112 in the store, more than twice those of the next day.
- **It is the board itself.** `BoardPicture` gets its data and its clock from outside: from `useLive`, or from the day. The rules are the same, so whatever the board learns to show looks the same here. The first version was a picture of its own, with counts by municipality and rain; the user wanted our own board, and it was replaced on the same day.
- **Only what we hold is shown.** Interventions stand for six hours in their municipality, near ones of a kind together, as on every day. ARSO's official warnings of that day are not held; they are missing, and the page says so.
- **The gauges are in alarm all day, by the mean of the day**, and each says so beside its value. Of 2023 we keep daily means: a mean above a high-water level says that the level was passed, not when, and no hour is made up. The people at risk are today's estimate (D-129), not the number of people hit.
- **Our model's warnings are those it would have given by that day** (the replay of D-104): four gauges, marked as the model's. One forecast is from the day before; the other three stand from 10:00, when the weather model's run of that night could have been there. The folded text says that the model would have missed most of this flood. The replay is no part of the store, so the four stand in the code.
- **It is marked all the time**: a line "DEMO · 4 August 2023 · not live", a thin frame, and the clock named as the time of that day. No mark leads to a page, because the pages show the present.
- **The live board comes first.** The demonstration ends at once when radiation is raised, when an alarm or a red warning of ARSO opens that was not there at its start, and when the connection is lost or the data are too old. It ends by itself after one run, and after ten minutes also when paused. It never starts by itself, it is not in the address, so a reload shows the live board, and a screen without mouse and touch has no button.
- **It only reads** (`GET /demo/days`, `GET /demo/days/{day}`). High water is worked out by the query and never written as an alert, so nobody is told.
- **Interventions stay restricted.** Whoever may not see them gets no day and no button. The day is worked out by the API and kept in its memory; no file of it is in the repository.

**Consequences.** Another day is one line in `store/queries/demo.py`, but its texts have to be checked first: they say what is missing on this day.

The day also showed what the live board does in a great flood: with 45 gauges in alarm their names lay on each other, and interventions covered the triangles. Now a warning always lies over the events, an alarm over the warnings, and an alarm always keeps its name. A warning without room shows only the name of its gauge, or only its mark.

## D-170: The situation board colours the municipalities by the interventions of the last 24 hours per inhabitant (2026-12-23)

**Context.** The marks say where something happens, but not how hard a place is hit for its size. The user liked this colouring in the first version of the demonstration and asked for it on the normal board, perhaps by the number of inhabitants.

**Decision.**

- **The interventions of 112 that the board shows, of the last 24 hours, per 1,000 inhabitants.** Not since midnight, or the map would be empty every night. Closures, earthquakes and accidents told by others are not counted: the same accident often comes from 112 too.
- **From three events on.** One event in a municipality of a few hundred people would otherwise shine brightest. It is a plain rule that can be said in a line; since 2018 one municipality in the country reaches it on the middle day.
- **The steps are fixed: 0.5, 1, 3 and 10 per 1,000.** From the store: an ordinary day (15 events in the whole country) colours nothing. On the stormy 27 March 2026 it was 56 municipalities, 27 of them between 1 and 3, 16 between 3 and 10 and two above. On 4 August 2023 the hardest hit had about 30.
- **Below everything else.** The tint of an alarm replaces it. The key stands only on a day with a colour, so a quiet board looks as before. A click on a municipality gives its numbers, and a screen reader gets them as a list.
- **The inhabitants** are those of the 1 km grid of the Census 2021 that we hold, by area, now part of `GET /map/base`. An estimate, good for a rate.
- **Access**: worked out in the browser from the events that the caller may see. Without interventions there is no colour, and a click says nothing: "0 interventions" would be untrue for whoever may not see them.

**Consequences.** The board read at most the newest 1,000 events of 24 hours, which was too few on the worst days (4,674 on 4 August 2023), so older marks would have been missing. It now reads all pages, up to 10,000 events. The demonstration has the colouring by itself, since it is the same board.

## D-160: The sinking bed of the Mura is told by the water at the same flow, in a drawn picture (2026-12-23)

**Decision.** A dashboard shows how high the water stands at Petanjci and Gornja Radgona on days with the same flow (100, 200 and 500 m³/s), for every year, and compares 1957 to 1966 with 2015 to 2024 everywhere. The scene is a bank cut open, drawn by `scripts/build_mura_scene.py`; only the water in it follows the measurements, and "The bed is drawn, not measured" stands in the picture.

**Why.** A level alone falls also when there is less water. At the same flow it falls when the river has made itself more room. The levels can be compared because, by ARSO's table of 2022, the zero of the gauge is valid since 25 December 1955 at Petanjci and since 16 July 1945 at Gornja Radgona. A survey of cross-sections further up (Austrian and Slovenian study, 1970 to 2000: about 50 cm on average, at most 120 cm) agrees.

**How.** For a year or a period, a straight line through the days whose flow lies within a tenth of the chosen one is read at that flow; at least 8 days, else there is no number. At 500 m³/s hardly a year has enough days, so only the two periods are compared. The page calculates it from the daily means of `/series/days`.

**Care.** ARSO works out the flow from the level, with curves corrected by measurements, so the two are not independent. Left out: Petanjci until 15 April 1956. Missing there: 2008, and early August 2023 to 10 April 2024. No cause is named for the lower water of 2024, nor for the fall and return at Gornja Radgona in 1996 to 1999. Older tables of ARSO give Petanjci a zero 11 cm higher (193.763 m); unexplained, and said on the page.

## D-162: The tables of the statistical office and of Eurostat are asked for once a week, only those updated (2026-12-23)

**Context.** `sistat` was a download: a table on disk is not asked for again, so prices, tourism, employment and the rest would have stayed at 18 December 2026. The office's public list gives the time of the last update of every table in one answer.

**Decision.**

- **A job of its own, `sistat_refresh`, once a week.** One request for the list, then only the tables whose time of update is not that of our copy, one after the other. A week and not a month: a table is fetched only when it has changed, so the check costs one request, and new figures come within a week.
- **The whole table is replaced**, because the office also corrects older months. The old file stays until the new one is whole. A table that comes back empty or with a tenth fewer values does not replace ours: the run fails, and `--force` takes it over after somebody has looked.
- **A table that is gone from the list fails the run**, since the office may have given it a new number. The other tables are fetched all the same. After a failure of a table the office is not asked again until the next day.
- The download stays as it is: it brings tables we do not have yet.
- **Eurostat the same way, `eurostat_refresh`**, with its table of contents (2 MB) as the list. That gives a day and no hour, and a dataset may be updated twice in a day: a copy made on the day of the update is fetched once more the next time.
- **The rules stand in one place, `ingest/updates.py`**; a connector only reads the list and fetches a table.

**Consequences.** New values are read at once, on top of the lake. The dates in the catalogue follow with the next build of the lake, at most about a week later.

## D-166: The power of a plant comes from any source we hold, with its name beside it (2026-12-23)

**Context.** Of the 32 large power plants 10 had a power. OpenStreetMap has it for 14 more, but the import left out what it has of a plant that a better source already brought, and the power went with it.

**Decision.**

- **OpenStreetMap's power is passed on** to the plant that is here when each is the other's nearest of its kind (within 400 m for hydropower) and the plant is drawn as a whole. It is kept as `attrs.power` with its source, beside the register and not in it, since every import of a register writes that anew.
- **Never over a power we have**: the register's own goes first, also when it comes later.
- **Krško 696 MW and Šoštanj 844 MW come from ENTSO-E's units** (`places.csv`, source `entsoe`). Šoštanj is unit 5 (305) and unit 6 (539); unit 4 has not produced since January 2019, so OpenStreetMap's 1,029 MW is out of date.
- **ENTSO-E's unit "NE Krško SLO" is the whole plant**, not the Slovenian half as our table said: its hourly production reaches 707.8 MW and its outages count 696 MW. Nothing calculated with a half; ELES's series of the plant are of the whole too.
- **What is not sure stays empty**: TE-TOL (OpenStreetMap says 124 MW, ENTSO-E has two of its units), Brestanica (two of its units), HE Krško, Cerkno, Lovrenc, Predoslje.

**Consequences.** 26 of the 32 have a power. The type of a plant does not change with it: Melje, Markovci and Ceršak stay `power_plant` though they are under 10 MW. Taking them and three more small ones out would change at most six of the 10,438 critical places in the hazard views, and two of them are dams.

## D-167: Power cuts are drawn as marks, the planned ones quietly (2026-12-23)

**Context.** The user asked for the power cuts on the situation board and on the map. The map had them as coloured squares that had to be switched on. On a working day there are many: the lists of 22 December name more than fifty of Elektro Maribor alone.

**Decision.**

- **A crossed-out plug, in one form everywhere.** Not a bolt, which stands for power plants and substations. Full: no power now. Black and yellow: nobody planned it. An outline: announced, also when the distributor calls it unplanned (D-164).
- **On the map from the start**: what goes on now and what begins within 24 hours. The other events there still have to be chosen.
- **Near ones are one mark.** It shows the most important cut and counts only those like it, so a full mark with a 2 means two without power now. The others are in the popup.
- **A place known only by its settlement has a broken ring.** Cuts without a place are counted in words and listed, not drawn.
- **The pages say that Elektro Ljubljana and Elektro Celje are missing**, since an empty map there would read as "no cuts".
- **Without access to the source nothing is asked for**, so no number or gap can tell of it.

**Consequences.** The board gets the same marks, the planned ones small and without a name, so that they never cover a fire or a flood; the same holds there for fog and other dangerous weather on the roads. The demonstration (D-165) shows none of them.

## D-177: ENTSO-E is asked every hour for today, and once a day for the corrections (2026-12-23)

**Context.** ENTSO-E came once a day and ended with yesterday, so border flows and outages were 19 to 43 hours old and no outage that goes on now could be shown.

**Decision.**

- **An hourly job for four things**: load, generation by kind, border flows, outages. At most 15 requests, one a second at most, so that with the daily run it stays under ENTSO-E's 400 a minute. Generation by unit stays with the daily run: ENTSO-E publishes it days late.
- **Only what is newer is asked for**: from the last value of the series that is furthest behind. A series two days behind the others has ended and is not waited for. The job looks back ten days at most.
- **The last 24 hours are asked for again** in the same request, and a later answer wins. ENTSO-E itself sends single quarters of a border flow as 0 that the balance of the country contradicts, and had not corrected them hours later, nor a day later in the one case we followed.
- **A 0 in both directions of a border, for less than an hour and with at least 100 MW before and after, is stored as doubtful** (`suspect`). The mark does not hide the value. It goes when a corrected value comes. An hour or more of 0 is not marked, as the line can be out of service.
- **Both jobs mark by the same function** (`_marked`), since 23 December. At first the daily run stored such a 0 without a mark, in the belief that ENTSO-E would have corrected it by then. It marks the years it asks for again, so the closed years stay as they are.
- **What supports the rule** is a count of 2026 by whole hours: at the border with northern Italy generation, load and the other borders contradict the 0 in 17 of the 20 marked hours that could be judged; without a 0 about 2 % of the hours look so by chance. For the other borders there is no proof either way: two marked hours in 2026, neither could be judged. Nor for the years before, for which there is no whole balance.
- **Not settled:** ten long runs of 0 at the border with Italy in 2026 are not marked. Whether they are real, ENTSO-E's gap or our filling of points that were not sent is being looked at. For that the daily run logs the curve type of each table and how many places were filled; it changes no value.
- **The newest quarter of load and generation is not kept until a later one has come.** ENTSO-E gives it before it is complete: the first run got a load of 0. A quarter of generation also waits for all kinds, but not for one more than three hours behind. So both are one quarter older than what ENTSO-E shows.
- **The daily run has the last word.** The hourly values stand in tables of their own (`<query>_recent`) and leave out what the yearly file has, so that no older value is loaded over a corrected one.
- **Outages are asked whole for yesterday and today**, since they are revised. Their hours go up to the one that is running, not into the future. The announced end is kept beside them and becomes the end of the event. A withdrawn outage is set to zero.

**Consequences.** An outage that is announced but has not begun is still not shown. At the first run ENTSO-E was about half an hour late, a quarter more for Italy.

## D-175: What is measured at a unit belongs to its plant, and a plant without measurements says so (2026-12-23)

**Context.** The user opened a wind turbine of 15 kW and found no series, though its power was shown. It has none, but ENTSO-E's series of single units (8 of production, 16 of outages) did hang on Slovenia instead of their plants, as "electricity market value".

**Decision.**

- **The unit's EIC code decides** (`events/eic.csv`, already used for outages as events). A code without a plant leaves the series with the country: 28W-G-000000061Q has no name at ENTSO-E either.
- **The name is that of our table**, because ENTSO-E calls the whole plant Krško "NE Krško SLO" (D-166).
- **Every dataset of ENTSO-E in megawatts has its row in the semantic table.** The row that catches the rest keeps imbalance and the content of reservoirs. Forecasts of load and of sun are of the kind `forecast`.
- **Generation may go down to -50 MW**: a unit that stands still draws power for itself (Šoštanj 6 down to -35). A forecast is cut at the series' own lowest valid value where that is higher, so for ELES's series of Krško still at 0.
- **A plant without production says so.** Only who sees everything reads that we have none. Everybody else reads one sentence, the same at every plant, so it does not tell where something is hidden.
- **The link to the whole country uses Energy-Charts**, which is public, so every reader can open it.

- **An impossible flow on a line is flagged `invalid` by the connector** (above 250, 500 and 2,000 MW at 110, 220 and 400 kV: limits set by us, not by ELES; the highest real flows are 98, 330 and 1,272). Values are masked by flag only (D-032), and the rule `range` judges only the newest value of a series.

**Consequences.** Nothing sums the series of Slovenia by quantity, so no figure changes. The page of Slovenia loses the units and shows ENTSO-E's production beside that of Energy-Charts and ELES.

## D-168: A series is late by its own pace, on the overview as in the alerts (2026-12-23)

**Context.** A third of the wells report once a day. The rule `stale` waits 36 hours for them (`meta.silent_after_h`), but the overview's "Series that deliver" and "Silent the longest" waited only 6. On 23 December they counted 65 series of `arso_live` as late; 48 of them were wells on time.

**Decision.** Both indicators wait as long as the rule does: three periods of the series, the least time of the rule, or the series' own `silent_after_h`, whichever is longest. Official daily values were already given three days by their period.

**Consequences.** 17 series of `arso_live` stay late, and those really are: nine of Kredarica, which ARSO's answer has not had since 18 December, and eight single ones. Alerts do not change.

## D-172: The electricity grid is a view of its own on the map of objects, without flows (2026-12-23)

**Context.** The owner asked to visualise the grid for the power of the plants. We hold 206 lines, the large substations and 32 large plants. The flows on single lines that we hold (ELES) are a closed archive, January 2015 to 16 January 2017, and ELES does not document their sign.

**Decision.**

- **A view, not a layer:** it shows the grid and nothing else, since among all objects the lines are lost. Lines differ by colour and by width; the colours are neither the blue of water nor those of a warning.
- **The sign of a plant grows with its power**, the area beyond the smallest sign in proportion. A plant whose power no source gives has the smallest sign with a broken edge and says so. The small plants are left out: we hold one in many.
- **No flow on single lines**: an archive of ten years ago is not shown on a map that reads as now.
- **Names:** 84 lines have none in the register. Such a line says between which two substations it runs when exactly two are tied to it (18 of the 84); with one or with three nothing is said.
- **The key does not count lines**: the register has some only in pieces of a few hundred metres, others once for each circuit, so a number would say nothing. The page says that a line which breaks off is not whole in the cadastre.
- **One answer, `GET /map/grid`**, lines simplified to about 50 m, asked for only when the view is chosen.

**Consequences.** The map says that it is from open data and does not know what is switched on. Flows at the borders and outages of now need ENTSO-E's data more often than once a day; until then they are not shown.

## D-169: Hot spots from satellites are shown as what they are, not as fires (2026-12-23)

**Context.** NASA's FIRMS gives every pixel of 375 m that a satellite finds much hotter than what is around it. The files are open, without a key. From 2012 to 2025 there are 5,590 such pixels in Slovenia.

**Decision.**

- **The word is "toplotna točka s satelita"**, never fire, and each line says that it is no report of a fire.
- **Known sources of heat are a type of their own.** The cement works at Anhovo and the steelworks at Jesenice make three of four points. Nine more places came back on at least ten days in at least seven years and almost only by day. Shopping centres, factories and greenhouses stand there, so it is probably the sun on a roof; the page says "probably". The list is `events/heat_places.csv`.
- **The military ground of Poček is not in that list**: it comes back too, but what is seen there may burn.
- **Every pixel of every pass is an event**, about 90 a year besides the known sources. They are not joined into fires, as that would claim more than is seen.
- **Live from NOAA-20 and NOAA-21**, each file fetched only when it changed. Suomi NPP ended on 2 November 2026.
- **The yearly file has the last word** over the live rows of its satellite, once NASA puts it out.
- **Public**: NASA's data are open. It asks for a credit and a link to its disclaimer.

**Consequences.** From January 2026 to a week before the first run there is nothing until the yearly file of 2026 is out, and of NOAA-21 nothing at all, since NASA has no yearly files of it. Clouds hide everything: no hot spot does not mean no fire.

## D-171: Respiratory infections come from ECDC's weekly files, Slovenia only (2026-12-23)

**Context.** The twin had nothing on illness. NIJZ publishes the week's flu report as a document; the same figures stand in ECDC's ERVISS as files, since week 25 of 2022.

**Decision.**

- **Two files of ECDC, public**: CC BY 4.0, the source named in ECDC's words. Only Slovenia's rows are kept.
- **Asked once a day by their headers**, fetched only when the ETag changed. The files have no smaller part to ask for.
- **A value given twice and differently is left out.** The release of 18 December 2026 holds the one before too, in no order that tells which copy is newer. Eight values of week 49 differ; they stay out until a release settles them.
- **What it is, is said**: a sample of chosen practices, neither all the sick nor all the tests.
- **Not taken**: hospital admissions (none from Slovenia), and COVID-19 hospital figures, which end in early 2025.

**Consequences.** A new week comes about four days after its end. A virus type that ECDC adds is logged as an error and left out until it has a name here.

## D-174: A source is added when its first file was in the system (2026-12-23)

**Context.** The user asked for a dashboard of the recently added sources, with the time each was added. Nothing recorded it: the ledger's load times are mostly those of the move to the present store on 20 December.

**Decision.**

- **Added = the time of the oldest file kept of the source**, for all of them alike, and the page says so. The registry sync writes it once into `source.meta.added`; no request reads the disk, and a new source gets it by itself. A time before the project began is not believed.
- **Forecasts** are read from the newest run of each model: its targets, and the inputs it names. A source whose older values only stand in where the target has none, also in the back-tests, is named as "past values".
- **Dashboards** are found by asking what their widgets ask for, among values of the last 30 days, not from a list kept by hand.
- **Nobody learns of what they may not see**: the sources, the forecasts and the dashboards are filtered by the access of the reader, the counts too.
- **Nothing is fixed to the first five days.** The units of the axis, the steps of the zoom, what counts as new (24 hours, later 7 or 30 days) and the busiest day, week or month follow the length of the story. Marks that find no place are joined into one with their number.

**Consequences.** The plain name and the half sentence of a source stand in `registry/plain.csv`; a source without a line there shows its title from the registry.

## D-173: The river net learns from the rain of ARSO's stations, and is on trial beside the one in use (2026-12-23)

The user would like a finer forecast of rain, so that the river warnings catch more floods such as that of August 2023. D-105 had found that better rain ahead did not help, and named the likely reason: the net had learnt on ERA5-Land, which has about half of the stations' rain on the days that make floods. This is the study that followed, on past data only.

**The rain.** Over 151 catchments, on days with 20, 40, 60 and 100 mm at the stations, ERA5-Land has 69, 61, 56 and 48 % of it.

**The test.** The net of D-104 alone (daily mean flow, not `river_mix`), fitted to the end of 2022 from 1995, five nets averaged; 685 issue days of 2023 and 2024; the first high-water level was passed within three days 502 times. ARSO's archive has the stations from 2015, about 50 a year to 2022 and over 100 since 2024; before 2015 stands ERA5-Land, brought to their total. "As now" was given ERA5-Land's own rain for the past days, which the live system does not have in time: it is flattered, if anything.

With ECMWF's rain ahead, less error than persistence on day 1, 2 and 3, and warnings within three days:

| Net | all days | highest 5 % of flows | at 50 %: right / missed / for nothing |
|---|---|---|---|
| as now (ERA5-Land) | 42 / 47 / 46 % | 41 / 42 / 38 % | 148 / 354 / 188 |
| rain of the stations, past and ahead | 45 / 48 / 46 % | 44 / 43 / 37 % | 154 / 348 / 207 |
| **the same, and the runoff model driven by it** | 51 / 50 / 48 % | 52 / 44 / 39 % | 147 / 355 / 145 |
| **the same, only stations that report live** | 51 / 50 / 48 % | 51 / 44 / 39 % | 149 / 353 / 145 |

By lead time, all stations:

| Net | day 1 | day 2 | day 3 |
|---|---|---|---|
| as now | 62 / 108 / 64 | 67 / 172 / 79 | 49 / 227 / 113 |
| with the runoff model | 75 / 95 / 57 | 66 / 173 / 65 | 45 / 231 / 88 |

- **The error** is 7.4 % smaller with the stations that report live (90 % range, drawn by weeks, 6.0 to 8.8), in 2023 as in 2024. Asked for beforehand were 4 %, with the range above 2 %.
- **The warnings** are as many right ones; the fewer for nothing are within chance and all of 2023. Not proven.
- Station rain only for the past days, or without the runoff model, gains next to nothing.

**August 2023.** 56 gauges passed the first level. Warned at least a day before at 50 %: 6 as now, 10 with the live stations; never: 40 and 36. **Had the rain been known, the net would have warned 47 of the 56 a day before (48 with the live stations) and missed 8 (7).** The net in use would have missed 28 even then. So the net can now make use of better rain, and what limits such a flood is the forecast of the rain.

**Finer rain**, February to December 2024 only, 120 crossings, all stations:

| Rain ahead | at 50 %: right / missed / for nothing | error against as now with ECMWF |
|---|---|---|
| as now, ECMWF | 29 / 91 / 26 | – |
| ECMWF | 32 / 88 / 36 | 7.6 % less |
| mean of ECMWF and ICON-EU | 52 / 68 / 51 | 7.2 % less |
| ICON-D2 on day 1, then the mean | 50 / 70 / 59 | 6.1 % less |
| ICON-EU | 55 / 65 / 103 | 5.4 % more |

With 50 for nothing allowed to each, the mean has 52 right, ECMWF 42 and the net in use 37. That is one year with two wet spells, and the best of many combinations looks better than it is. ICON-EU's rain is collected from now on (D-178); ICON-D2 is not.

**Decision.** Not shown yet. `river_mix_stations` runs beside `river_mix`: the same Chronos-2 forecast, moved towards the new net (`river_net_stations.npz`, fitted to the end of 2024) with the inputs of `station_rain.py`. The rain behind the issue time is that of the 99 stations with a live running total; what they do not have, as 18 to 21 December 2026, stays ECMWF's. Every run reads the last two years from the store anew, so half hours of the archive that come later are used from the next run on, without a change here. The daily job `arso_meteo_main` does not bring them: it asks for daily values of 13 stations. The archive's files of 2026 are asked for again once the year is settled, from February 2027.

- **On trial means that nobody is told**: such a model is named under `trial` and not among the `models` of a group, from which every page and list is made; asked for by its name the API answers as for a model there is not.
- **It cannot be in the way**: a job of its own that waits for the stored scheduled run.

**What will count**, written down before it was built. The same hours and gauges, discharge:

- Not judged before six weeks, nor before ten days on which five gauges or more at least double their flow within three days. Reported after twelve weeks in any case.
- **Better, and then shown instead**: the error over all quantiles and 72 hours at least 2 % smaller, the 90 % range above 0; no worse on the highest 5 % of flows; at 50 % not fewer right warnings and at most 20 % more for nothing. 2 % and not 7 %, since only 25 to 50 % of the net goes into the mixture.
- **Worse, and then switched off**: a larger error, the whole range on that side.

**Not known.** The gain in the mixture could not be tested: the hourly flow begins on 17 November 2026. The shipped net was fitted on a PC from copies of the same data with the functions of `river_net_fit.py`; its command does not yet read the stations, to be added if the trial succeeds.

## D-157: Kostanjevica na Krki shows the level at Podbočje and what was reported, never water in the streets (2026-12-23)

**Context.** The old town lies on an island in a bend of the Krka and is flooded again and again. The nearest gauge is Podbočje, downstream. No authority has published what happens in the town at which level; newspapers have named a few levels.

**Decision.**

- **The picture is painted by our own script**, `scripts/build_kostanjevica_scene.py`, without a photograph. True are the rivers, the bridges, the larger roads and the place, size and floors of each building (DRSV, GURS); the rest is drawn, and the page says which is which.
- **The picture does not change with the water.** Which street is under water at which level is not measured, so nothing is painted there.
- **ARSO's levels and the reports are never alike**: ARSO's stand left of the staff as lines, the reports right of it as hatched ranges, "about 380 cm", each with paper, date and link. They are no thresholds and have no colour of a warning.
- **Counting begins in 1959.** Before, the same flow stood up to 20 cm differently at the gauge; those years are shown, not ranked.
- **The peak of 2010**: the civil protection names 457 cm without naming the gauge; our 450 cm is the mean of a day. Both are said.
- **The forecast is called not tested in a flood**, since the Krka has not been high since it is made.

**Consequences.** If the municipality or the civil protection publishes what happens at which level, their figures replace those of the press.

## D-178: The rain of ICON-EU is kept as issued, on the model's own grid (2026-12-23)

**Context.** The river forecast reads the rain of ECMWF at 0.25°. ICON-EU of the German weather service has cells of about 6.5 km, but its runs stay on the server for a day only, and we know of no archive of its own at DWD. A comparison needs runs that somebody kept.

**Decision.**

- **One run a day, 00 UTC, hours 6 to 102 in steps of 6**: the river forecast reads 72 hours, up to 26 hours after the start of the run.
- **On the model's own triangles**, 1,741 cells in 45.0 to 47.25° N, 13 to 17° E, not averaged and not moved. DWD no longer gives the regular grid.
- **The identifier of the grid is checked in every file.** On another grid the same cell numbers are other places, so the job stops until somebody has looked.
- **Only whole runs lie where a forecast looks**; the steps of an unfinished one are in `files/partial/`.
- **Files, no series**: a series for each cell would be 11 million forecast values a year, and nothing reads single cells. The means of the catchments come later, with the forecast that uses them.
- **Public**, CC BY 4.0, with DWD's words "Quelle: Deutscher Wetterdienst"; what is computed from it must say so.

**Consequences.** No forecast changes. Totals are rounded in the file, so the rain of six hours can come out as -0.002 mm.

## D-161: The page of property prices shows medians beside the number of sales, and never works out more (2026-12-23)

**Context.** The user asked for a dashboard of property prices by municipality. A median is easily read as the value of one's home, and few sales as a price.

**Decision.**

- **One endpoint, `/property`,** gives what is stored for December, that is for whole calendar years. It makes no median, count or difference of its own (D-159).
- **The page says what a price is**: the median of used homes sold on the free market, not the value of anybody's home. The number of sales always stands beside it, and so does the date of GURS's database.
- **Flats and houses are never put together**: flats per m², houses as a whole, with a switch between them.
- **Under five sales there is no price**, and the number is "fewer than 5"; such a municipality is hatched, one without a sale is plain. "None sold" is said only where the number is 0; a price that is missing for any other reason has a sign and words of its own. From 5 to 9 sales the price is called rough, on the map and in the table: the median of so few moves much with one sale, and of an odd number it is the rounded price of one of them. GURS itself publishes every single sale.
- **The classes of the map are the same in every year**, so a colour means the same price when the years are played.
- **What an amount buys** is the amount divided by the median per m²; for houses it says only whether at least half of those sold cost no more.
- **The page says how it was counted and checked**: about two thirds of all recorded sales of flats, and how far our averages are from those of GURS (D-159).
- **From 2013 to 2015** the history has a band that says that GURS changed the reporting. The page also says that prices are not corrected for inflation.

## D-156: Sun, water and the price of electricity: what may be shown, and what our own sun does not explain (2026-12-23)

**Context.** The owner wants a dashboard on how much the output of sun, wind and water swings, and what goes together with it in the network and in the price. The study read what we hold and fetched nothing. The working title was "When the sun sets the price". The study does not support it for our own sun, so it is dropped.

**Faults of the data that decide what can be compared.**

- **The source counts more solar plants since 1 September 2025.** In `ec:si:public_power:solar` the highest hour goes from 374 MW in the last week of August to 835 MW on 1 September, while the installed power that ELES publishes hardly grew that month. The yearly sums (527 GWh in 2024, 783 in 2025, 1,705 in 2026 until 20 December) are therefore not growth. ENTSO-E has the same step.
- **Load has two steps.** `ec:si:public_power:load` was raised in January 2018, and at midday on 1 September 2025 by about as much as solar.
- **Load is wrong in single hours**, for example on 4 February 2026 at 17 and 18 UTC (127 MW at 18). Medians and the 10 to 90 % range are not moved by them; a maximum is. No record is shown. Since 24 December 2026 the known ones are marked and left out (D-215).
- Lignite has no value in 2,930 of the 11,400 hours since September 2025, solar shows a few MW at night in 2026, and single hours of solar before 2022 are far too high. We hold no price of gas.

**Shown.**

- **Swings, September 2025 to December 2026.** Sun gives 11 % of load, run-of-river water 21 %, wind 0.05 %. The middle daily range is 629 MW for sun, 527 for water, 651 for load.
- **More sun means less import, and this is nearly bookkeeping.** With load, water and Krško held equal, the balance of the system almost forces 100 MW less import for 100 MW more sun. That the result is 92 MW says only that the other power plants hardly adapt. The page says it so: "Sun replaces imports almost entirely, because the other power plants hardly adapt" ("Sonce skoro v celoti nadomesti uvoz, ker se druge elektrarne komaj prilagodijo"). It is no finding about trade.
- **The price falls with our sun, and falls about as much in the neighbouring countries.** The likely reason is that the sun shines on the whole region at once in one coupled market. Against the neighbours our own price moves little. Our load, sun, water, wind and Krško improve an estimate of the price only slightly on weeks that were not used for the fit. Before September 2025 no clear link is found.
- **When Krško stood still, imports rose:** in all eight outages of four weeks or more since 2015, by 340 to 860 MW for nearly 700 MW gone, against the two weeks before and after. Our price against the neighbours' moved in both directions.
- **The evening rise has grown** from 141 MW in 2018 and 178 in 2022 to 523 in 2026 (picture B).

**Decision.**

- **Title:** "Sun, water and the price of electricity".
- **Four pictures, and one day to play.** All are of hourly means; a value of a quarter of an hour is never compared with one of an hour (the price has quarters since 1 October 2025).

| | Sentence | Source, who sees it | Period | Kept or live |
|---|---|---|---|---|
| A | At noon the price is now far below the mean of the day, in the evening above it | `energy_charts`, public | April to September, 2018 to now | live by year |
| B | In summer evenings the other sources and imports must rise about three times as much as in 2018 to 2022 | `energy_charts`, public | April to September, 2018 to now | live by year |
| C | Sun replaces imports almost entirely, because the other power plants hardly adapt | `energy_charts`, public | 1 September 2025 to 19 December 2026 | fixed, with period, range and date |
| D | When it is sunnier here, the price falls about as much in the neighbouring countries | `energy_charts`, public: Slovenia, Austria, Hungary, Italy North (D-179) | as C | fixed period, calculated from the store |
| Day | Load, output by kind, border flows and price of one day | `energy_charts`, public | one day | live |

- **No value of ENTSO-E or ELES is on the page.** They served only in the study, so the page needs no grant.
- **The prices are open.** Energy-Charts gives the day-ahead prices of Slovenia, Austria, Hungary and Italy North under CC BY 4.0, from Bundesnetzagentur | SMARD.de, which the page names beside them. Its price of Croatia is for private use only, so Croatia is not in D.
- **D is absent until the store has the prices of all three neighbours** since 1 September 2025; the page is whole without it.
- **A year that is not over is marked unfinished.** For A and B that is any year until 30 September has passed; 2026 is complete.
- **The study's numbers of D are not written here:** they came from ENTSO-E's prices, whose terms are not settled. Those on the page are calculated anew from Energy-Charts.
- **No what-if for the price.** A simple rule was hardly better on unused months than "as yesterday". One for imports would only repeat the balance.

**Why the step of 1 September 2025 does not touch B.** B uses load minus sun and wind. The output of a plant that the source does not count (much of it on the roofs of households) is used behind the meter or nearby, so it was missing on both sides: from solar, and from load, which looked smaller by as much. Since 1 September 2025 it is in both. In the difference it cancels: what the other plants and imports must deliver is the same quantity before and after. This holds as far as the source adds the same amount to both, which we checked: load minus sun and wind keeps its distance to ELES's own offtake from the transmission network at midday before and after the step, and that offtake, which knows nothing of the counting, shows the same growth of the evening rise. Load alone and sun alone must not be compared over the step.

**B is largely the same sun, seen from the other side.** In the evening the other sources take over what the sun no longer gives. In 2026 the load itself rises in the middle by only 10 MW in those three hours; nearly all of the 523 MW is sun that goes. Before September 2025 the part from uncounted plants appears as a rise of load instead. B is therefore no second proof beside the sun, and it is no measure of danger: we know the rise, not the limit of the system.

**Recipe.** Series are read from the store without masked values. First the mean of each UTC hour, then the local hour, day, month and year (Europe/Ljubljana) of that hour's start.

- **A:** `ec:si:price_day_ahead`. For each year, April to September: mean by local hour, divided by the mean of the 24 hourly means, in %.
- **B:** `ec:si:public_power:load` minus `:solar` minus `:wind_onshore`. For each hour its value minus the value three hours earlier; of the hours that begin at 16 to 22 local time the largest of each day; of the days of April to September the median and the 10 and 90 % quantiles (linear). 183 days a year (182 in 2019).
- **C and D:** hours from 2025-08-31 22:00 to 2026-12-19 22:00 UTC. Inputs are `ec:si:public_power:` `solar`, `load`, `hydro_run_of_river` and `nuclear`. The outcome is, for C, `ec:si:cbpf:` `sum`, `austria`, `croatia`, `hungary`, `italy` times 1,000 (GW to MW, import is positive); for D, the prices of Slovenia, Austria, Hungary and Italy North (`NEAR` in `sun_price`). Only hours with all inputs and all outcomes of the picture. From each value the mean of its local year, month and hour is taken away. One least-squares fit without a constant on the four inputs together; the result is the coefficient of solar times 100 MW. So load, water and Krško are held equal, gas and lignite are not. **Range:** whole weeks of 7 local days from 1 September 2025 (68) are drawn with replacement, 1,000 times, and fitted again; the range is from the 2.5 to the 97.5 % quantile. The means by month and hour are not made anew. With the products X'X and X'y summed by week a draw is only a sum.
- **Cost:** on the server 1.1 s to read all 14 series and under 0.1 s for each fit with 1,000 draws. It can be calculated in a request and kept.

**To check against.**

| B, MW | 2018 | 2019 | 2020 | 2021 | 2022 | 2023 | 2024 | 2025 | 2026 |
|---|---|---|---|---|---|---|---|---|---|
| 10 % | 44 | 35 | 67 | 81 | 93 | 152 | 205 | 230 | 257 |
| median | 141 | 122 | 148 | 151 | 178 | 290 | 400 | 495 | 523 |
| 90 % | 270 | 250 | 274 | 257 | 306 | 404 | 514 | 595 | 658 |

| C, MW for 100 MW more sun | all borders | Austria | Croatia | Hungary | Italy |
|---|---|---|---|---|---|
| change of imports | −92.4 | −40.1 | −15.7 | −13.2 | −23.4 |
| range | −98.1 to −86.5 | −67.9 to −15.9 | −41.9 to 12.6 | −22.3 to −3.0 | −40.1 to −7.0 |

C has 11,389 hours. It was calculated again on 24 December 2026 without 8 hours whose load is wrong at the source (D-215); before, with 11,397 hours, the change over all borders was −92.9. B did not change. The ends of the ranges may differ by a few tenths, or by about 1 to 2 MW for a single border, with other random draws. The split by border is loose, and for Croatia even the direction is open.

**Days to play** (local days, hourly means, imports as the mean of the day):

| Day | Why | Sun, highest | Sun of load, highest | Water, mean | Imports, mean |
|---|---|---|---|---|---|
| 1 May 2026 (holiday) | much sun, little demand; price far below zero | 888 MW | 82 % | 268 MW | −277 MW |
| 12 June 2026 | much water and sun; export | 1,034 MW | 62 % | 811 MW | −493 MW |
| 5 June 2026 | a dull day in June; import | 202 MW | 11 % | 431 MW | 292 MW |
| 1 October 2025 | Krško stands still; import | 660 MW | 38 % | 351 MW | 944 MW |
| 26 July 2026 (Sunday) | steep evening, 763 MW in three hours | 836 MW | 66 % | 148 MW | 54 MW |

**Must not be claimed.** That Slovenia's sun sets or lowers the price. That solar output doubled, or any growth from its yearly sums. How much gas matters. A price for a chosen amount of sun. That the network was in danger. That the neighbours cause our price: that prices agree shows a common market, no direction.

**Not shown.** The sun of the neighbours, which we do not hold, so its share cannot be separated from ours. How much of our sun's effect spreads over the whole region through the coupled market. Which plants cover the evening rise: the parts we hold do not add up to it.

## D-179: Day-ahead prices of the neighbours from Energy-Charts, only where its licence is open (2026-12-23)

**Context.** The page on renewables compares Slovenia's price with its neighbours'. ENTSO-E's prices of them are restricted with us. Energy-Charts states the licence per bidding zone, in the description of `/price` (version 2.0 of its documentation, read as the Internet Archive's copy of 22 October 2026, since the API did not answer on 23 December):

> The data for the following bidding zones is licensed as CC BY 4.0 from Bundesnetzagentur | SMARD.de and is published without changes

for AT, BE, CH, CZ, DE-LU, DE-AT-LU, DK1, DK2, FR, HU, IT-North, NL, NO2, PL, SE4 and SI; and

> The data for the other bidding zones is for private and internal use only. The utilization of any data whether in its raw or derived form, for external or commercial purposes is expressly prohibited.

**Decision.**

- **AT, HU and IT-North, from 1 September 2025**, public like SI. That is all the page needs.
- **HR never from this source, in no form**, not in a mean or a difference either: it is not in the list.
- **Every answer is checked**: it carries its licence (`license_info`), and a price whose answer does not say CC BY 4.0 is not stored, Slovenia's too. So the words of the day decide, and nobody has to read them before the first load.
- **The credit for prices names "Bundesnetzagentur | SMARD.de"** beside Energy-Charts.
- **Each zone has a series and a place of its own**: AT and HU the country, IT-North the bidding zone `IT_NORD`, which is not all of Italy. ENTSO-E's series of the same zones stay apart and restricted; nothing sums or mixes the two.
- **Once a day, at most two requests a minute per endpoint**, which is what the documentation allows. No answer, a 403 or a 429 that does not end stops the run, and the API is not asked again for 20 hours. We do not go around a refusal by another address.

**Consequences.** Slovenia's series of this source are fetched daily, up to yesterday; until now nobody did, and they had ended on 20 December. The load of 18 December had gone over the limit (423 files in 72 minutes). Whether that has to do with the silence of 23 December is not known.

## D-180: A groundwater forecast starts from the first hours of yesterday when no more is out (2026-12-23)

ARSO publishes the day of half of the wells only around the next midnight: at 08:20 UTC, when the forecast is made, their page ends yesterday at 05 or 06 UTC. A daily mean needs 18 readings, so 60 of 108 wells were forecast without yesterday, and the code then took their level as unchanged since the day before. Asking ARSO at another hour does not help (D-121, corrected).

**The test**, by a criterion written down before it was run. 3 to 22 December 2026, 20 issue days, 101 wells, 55 of them late; the later hours hidden where the wells' own pages end; rain and ECMWF as known at 08:20; scored against whole daily means. The set-up gives the stored forecast of 23 December exactly.

| Mean error in cm, days ahead | 0 | 1 | 2 | 3 | 4 | 5 | 6 | all |
|---|---|---|---|---|---|---|---|---|
| as it was: held from the day before | 5.1 | 6.2 | 7.7 | 9.2 | 10.5 | 12.8 | 15.6 | 9.1 |
| **from the first hours** | 3.3 | 4.5 | 5.9 | 7.2 | 8.5 | 10.8 | 13.5 | 7.2 |
| if all of yesterday were known | 2.3 | 3.7 | 5.1 | 6.2 | 7.5 | 9.7 | 12.5 | 6.4 |

| Asked for beforehand | Found |
|---|---|
| at least 5 % less error, every well counting the same, the 90 % range (by weeks) above 0 | 21 % less, 15 to 26 % |
| not more error on any day | 14 to 36 % less |
| less at two thirds of the wells, clearly more at 5 % at most | less at 88 %; clearly more at one, 85040 (7.4 cm, before 5.6) |
| not more on the tenth of cases with the fastest change, before the forecast or after it | 22 % less on both |
| the same for the late wells alone | 24 % less, at 89 % of them |

With the 25 days of record that a live forecast has it is 18 %. Three weeks of one December: the range rests on three blocks.

**Decision.** `first_readings: 5` for the group `groundwater`.

- **Five readings at least**, since that is what the late wells have (17 have five, 43 six), so nothing needs fewer. The number matters little: one reading would already give 18 % less error, two 19 %, five 21 %, twelve 26 %. But one or two readings are what a sensor sends that has just come back or fails, and one wrong value would then move the whole forecast. With one to four readings all stays as it was: the forecast starts from the day before, and the page says so.
- **Marked, and never a whole day.** The run keeps from how many readings it started (`part_of_step`). The day does not count towards the 25 whole days a forecast needs. Scores and fits read the measurements themselves and still ask for 18 readings. Every run reads the days anew, so the next one has the whole day if it is out by then; a stored forecast is not changed.
- **The page says it**: from which day a daily forecast starts, when that is not the whole of yesterday; and for a series that the newest run left out, why, with its last measurement. No date is given from which there will be a forecast, since it depends on the well going on reporting.

**The band.** It was set for a start from a whole day, and holds there. Share of measured values within the 80 % band:

| | all wells | late wells |
|---|---|---|
| as it was | 61 % | 55 % |
| from the first hours | 72 % | 68 % |
| if all of yesterday were known | 82 % | 79 % |

So the wells that start from a part of a day, and only those, have it widened (`calibration_part`): by 1.52 for today and by 1.33 for the six days after. The medians and the wells with a whole day are not touched. Each week was tried with the factors of the other two, late wells only:

| Week left out | factors of the other two | within the band before | after |
|---|---|---|---|
| 3 to 9 December | 1.52 / 1.33 | 68 % | 80 % |
| 10 to 16 December | 1.59 / 1.37 | 70 % | 83 % |
| 17 to 22 December | 1.46 / 1.30 | 60 % | 74 % |
| together | | 68 % | 80 % |

One factor for all days (1.36) held 76 % on the first day; the two hold 75 to 82 % on each day. The last week, with more movement and fewer cases, stays below 80 %. It is an average over the wells: before the factors a quarter of the late wells held less than 46 %, a quarter more than 87 %.

**To be looked at again in February 2027**, with a longer record, with the trial of D-173: the gain, the factors of the band, which are then set anew, and 85040.

## D-181: A visitor's browser may keep answers, that of a known person asks each time (2026-12-23)

**Context.** Answers said how long they may be kept, but no page ever used a kept one: a reload of Slovenia now asked for all 24 again. `Vary` named `Authorization`, and Chromium then always asks. Each question counts towards the 60 a minute of a visitor, so a third quick reload was refused.

**Decision.** `cache.keeping` decides by what the request carries:

- **Neither session nor token:** `private, max-age`, as long as the answer is kept in the API itself, and no `Authorization` in `Vary`.
- **A session cookie, also one that has run out:** `private, no-cache`. The browser asks each time, as before, so a login, a logout, another person or a changed grant counts at once.
- **A token:** `private, no-store`, and `Authorization` stays in `Vary`.
- **`Vary: Cookie` stays everywhere.** With it the browser does not give a visitor's answer to somebody who has logged in.
- **Nothing is `public`,** so no proxy on the way keeps an answer.
- **Alerts are asked for each time**, by visitors too. What was never kept (`/auth/me`, `/ready`, dashboards) stays so.

**Consequences.** New values may reach a visitor's reloaded page up to 15 seconds later, as the API cannot take back what a browser holds. A script inside a browser that asks the same address first without and then with a token may get the visitor's answer until it runs out: it holds only what is open to everybody. The limit itself is unchanged.

## D-184: Building permits are counted from the ministry's weekly file, and no single act is kept (2026-12-23)

**Context.** The Spatial Information System (PIS) gives all finished acts in construction since 1 June 2015 as one file, made anew every week, for download by anybody. It names no applicant, but the point or the case number of an act leads to a plot and so to its owner.

**Decision.** Connector `pis_permits`:

- **Kept of an act:** kind, municipality, day of application, of finality and of the start of works. Its point is used in memory to find the municipality. Its identifier, number, authority and point are not written, nor is the file. Acts of inspectors are not read; the files with plot and building numbers are never fetched.
- **Counted:** new permits by the day they became final. Those for simple structures ("nezahteven objekt") have their own series: they are two in five. Changes, extensions, annulments, legalisations and permits for use are left out.
- **From 2016**, the first whole year of the register; starts of works from 2019, as they are reported since June 2018.
- **A month without an act is 0; a month after the file has no row; the month of the file and the one before are flagged `provisional`.** A calendar year is written when none of its months is flagged. Municipalities have years only, and no row for 1 to 4 permits. What a newer file takes back is taken back in the store.
- **Days to a permit:** the median from application to finality, from at least 5 permits. **Permits still waited for are not in it**, so it says nothing about those that take long now. Impossible dates are left out and counted in the log.
- **One request a week**, on a Monday; after a refusal none before the next day.
- **Restricted.** The terms (of 9 November 2026, read on 23 December) say both that public information is "dane v prosto uporabo vsem uporabnikom" when source and date are named, and that "Uporaba spletnega mesta je namenjena uporabnikovi lastni uporabi". Until this is settled the stricter sentence holds.

**Checked on the file of 20 December 2026.** Of 161,366 permits 22 lie in no municipality (they count for the country) and about 180 within some 10 m of a border. 2025: 5,025 permits in the country, 5,024 in municipalities. Left out for impossible dates: 53 days of finality, 95 of starts.

**The user confirmed on 23 December 2026 that the numbers stay limited to people with access.** Any page made from them is for those people only.

**To be looked at again in March 2027.** How late acts are entered is not known: one file cannot tell it. The country's counts of each week are kept as made (`files/counts_<date>.csv`), and will say whether two months are right.

## D-185: Assistants ask the API at `/mcp`, with the API's tokens (2026-12-23)

**Context.** The user wants Claude and similar programs to find their way in the registry, the values and the events: "capabilities to get data from the registry and then obtain time series data too, events, everything that we offer, basically", protected with something they already have.

**Decision.** `/mcp` speaks the Model Context Protocol (streamable HTTP, no sessions, POST only, JSON answers), in the process of the API (`src/soca_fm/api/assistant/`).

- **No second way to the data.** A tool asks our own `/api/v1` inside the process, through the whole application, with the caller's token and address. `Access`, queries, hidden fields, allowance, audit and log are those of any request. A list names the routes that may be asked; all of them read, and only ids and plain names go into a path.
- **Login: the API tokens (D-033), nothing new.** Without a token that is good at that moment everything is 401, also the list of tools, before anything of the body is read. A session cookie does not count. A foreign `Origin` is 403. All answers are `no-store`. A call of a tool costs as many requests of the 600 a minute as it asks routes, and one for the door. **Of all assistants together at most 3 questions run at once** in a process, which has 10 connections to the database: the pages keep the others.
- **All that the owner of the token may see** goes through, restricted and internal data too, within the scopes of the token. The user on 23 December: "data can go through these endpoints as provided by user account". **What a tool answers therefore reaches the provider of the assistant.** Every value carries its class, and the server tells the assistant what the classes mean.
- **Thirteen tools, not one per address:** overview, search, sources, place, find_series, values, latest, events, event_counts, alerts, forecast, dashboards (with the indicators), system. The state of the system is for everybody with a token; jobs, logs, the loader, archives and machines need the scope `ops`, as in the API. An answer holds at most 40,000 bytes and about 1,000 values; one that is cut says so and gives the arguments for the rest.
- **Left out:** what writes, accounts and the audit log, drawings and tiles, files in bulk, scenarios (a next step), and the studies behind single dashboards ("no dashboard studies are needed").
- **Package `mcp`, pinned to 2.3.0** (MIT, 2 October 2026): the newest that is more than two weeks old. Its project has published 12 advisories, some on this very part; all are fixed by 2.2.0. Only its low-level server is used, not its login. When it cannot be loaded, the API starts without `/mcp` and says so in its log.
- **The web site before the API** passes on only POST, up to 256 KB, and answers 405 to the rest. Under `/.well-known/` it now answers 404 for what it does not know, in place of the application's page: a client that looks for a login there would read that page as an answer. Certificate challenges are served as before.

**Consequences.** Flags of providers (provisional, estimated) are not given, as the API does not give them. A token used from changing addresses, as by an assistant on the web, writes a `token.new_ip` row into the audit log at each change; to be judged when it is seen. OAuth, which some clients want, is not built: Anthropic's documentation lets a fixed request header be entered instead, not tried yet.

## D-194: A place its register no longer has is ended, not deleted

**Date.** 2026-12-23. **Status.** accepted.

**Context.** The archives are to be kept up to date (D-135, D-188), also the registers behind places: health care (RIZDDZ, 728 places) and OpenStreetMap (1,023 fire and police stations, 840 plants and airfields). A new file lacks some of the old places. Until now the health import left them as if they existed, and the two imports of OpenStreetMap deleted them. The database refuses to delete a place that an event, an alert, a series or a scenario result points to, and then the whole import fails. The column `valid_to` was there from the beginning, but nothing set it and only two queries looked at it.

**Decision.**

- **Nothing is deleted.** A place that is gone gets `valid_to`, the date of the first file without it. When a later file has it again, the date is taken away.
- **OpenStreetMap: only after two files in a row.** Much is lost there by mistake and put back. The first file without a place leaves a note on it (`attrs.missing_since`). The health register counts at once. A place for which another entity now stands (a better source, a neighbour within the same few metres) is ended at once too.
- **Measurements go before the register.** A place with a measured value of the last 60 days is not ended, or is brought back, and the log names it.
- **A suspect file is refused** when it lacks more than a tenth of the places held (at least six), of all or of one kind: now for the health register too. By kind, because a tenth of its 728 places is more than all 31 hospitals or all 60 health centres. Then nothing is written, and the job fails and names the numbers. If the register is right, somebody has to look: no switch lets such a file through.
- **One condition, in one place:** `store.existing.existing(alias)`, beside `access.clause`. Lists, search, map, tiles, counts, places with series, relations, hazards, new scenario runs (also on closed roads), road breaks, road access, supply areas and failure chains take it, and so do `/mcp` and the search. A test reads every query of the package on `entity` and fails for one without it, unless it is in a list with a reason, or its types never end.
- **The page of the place stays**, by its number, with "No longer in the register since …". Old events, alerts and scenario results keep pointing to it.
- **Every run logs by name** what it ended, what is missing for the first time, what exists again and what stays because it measures.
- **Fuel stations end by the provider's list** (added 24 December 2026). When none of the last 14 lists has a station and 14 days with prices went by since its last one, it gets the day of its last price as its end; when a list has it again, the end is taken away. Both are counted by what came, so days without a download end nothing. A station that is closed for a time stays on the list and does not end, and the provider's "closed until" is not used, since that date moves on every day. A list that lacks more than a tenth of the stations of the lists before it ends nothing. The 60 days for places with measurements are left out: the prices come from the same list. The registry job does it (`registry.fuel`).
- **Three jobs read the registers again** (`python -m soca_fm.infra again …`): health care on the 13th and the stations of OpenStreetMap on the 15th of each month, its plants and airfields on the 17th of every third month, at 04:30. Each asks for the file, imports it if it is new, and then makes again what is computed from the places: supply areas, single roads, hazards, exposure. The list of road breaks (D-196) sees the change by itself the next day. If one of these steps fails, the next run makes it up, also without a new file. A failed run is repeated the next day at the job's own hour, not every hour (D-188), and by hand at once with `--force`. A job also fails when two runs in a row brought no newer file.

**Consequences.** The numbers in the hazard views (`exposure_static`), the road access and the supply areas are tables of their own: they change when they are next computed, which the jobs do after an import, and which has to be done by hand after an import by hand. The types that can end are listed in `ENDING`: an importer that begins to end others adds its types there, and the test then finds the queries concerned. Municipalities, rivers and the works of the cadastre are left as they are when a file lacks them, as before.

## D-187: What a closed road does: ways to hospitals and fire stations, with both carriageways closed (2026-12-23)

**Context.** Type 2 of the scenarios (plan 14 part C) was specified before the road graph existed (D-044). The graph has it all but for 0.08 % of the residents. The proposals below are used until the owner decides otherwise; each is one line or one file.

**Decision.**

- **Counted from the homes, not from one point per settlement.** We have the homes; a long valley is not one point. Told only per settlement: residents to the nearest ten, fewer than ten never as a number, the length of a way only for at least 10 residents in at least 5 homes.
- **Twelve hospitals:** the general ones and the two university centres, in `scenarios/hospitals.csv`. Health centres are left out, since the register has one address per organisation, without its branches.
- **Minutes rest on one assumed speed per class of road**, are "about", and stand beside the kilometres. The table is part of every result.
- **No thresholds.** Only how much longer the way gets.
- **Both carriageways or none.** The cadastre does not say which way a line is driven, so closing one would silently let the other carry both directions. The other is found by the name of its section; if it is not found, the closure is refused.
- **Roads are named by section, line or entity**, not by our edge numbers, which change with every import. `GET /scenario-roads` finds them by name.
- **Who had no way before is told** and not counted as cut off.
- **A hospital or fire station that the closure itself takes off the network is named.** One section past a hospital gave a very large number of residents a longer way, which says nothing about that road.

**Consequences.** Checked on the live registers, read only: 40 stored single accesses, picked at random and closed one by one with this code, cut off as many residents as `road_access` has for them. Each of the 3,180 lines of motorways and expressways, closed alone, closes its other side as well, or is refused (9 lines, all of which can be closed as whole sections), or is a slip road, rest area or the like. The first run after a start of the worker or an import reads the network and places the homes, which took about a minute and a half; the next ones take about two seconds. That is over the 30 seconds of D-122, once. The type has no page yet; the present pages show its totals, limits, closed roads by name and speeds.

## D-196: The state roads on which one break does the most, in a summer and a winter reading (2026-12-23)

**Context.** Once closures can be computed (D-187), the first question is which roads matter most. Ranking whole sections gave a wrong answer: at the top stood long sections whose side streets were cut off with them, and one that closes in a hospital.

**Decision.**

- **Single places are ranked**, from junction to junction, and each section is shown with its worst place. Two lists for hospitals and two for fire stations: residents without a way, and residents with a way at least 10 minutes longer (SCENARIOS.md §7.6).
- **Two readings.** In winter the roads marked in the road events as closed for the winter are closed already, Vršič included although it can be open with snow chains. They are closed at one place, so that whoever lives along them still gets out.
- **Each row says how firm it is**, by the residents at 9 and 11 minutes, what the same break does in the other reading, and which winter road makes the difference.
- **Computed by a job once a day, only when a register or the winter closures changed**, and stored whole (`road_break_run`, `road_break`; migration 0030).
- **Shown only to people with internal data who may also see the road events**, until the owner decides otherwise. The read-only role of the database does not see the tables.

**Consequences.** Only the homes whose quickest way leads over a place can be affected by it, so only those are looked at again; a test holds this against the full search. On the registers of 2026-12-23: 24,113 places, 94 seconds to read, 57 to compute both readings (on a development PC), below 300 MB. The planned night window and resuming were therefore left out. 16 lines of roads with two carriageways, where the other one was not found, are left out and counted.

The winter reading changes the picture: with the passes closed, a break that is a long detour in summer can leave no way at all. The places themselves are not named here, since this repository is public.

## D-186: Drinking water is kept by supply area, without the place of the tap (2026-12-23)

**Context.** The user asked for water quality, also of drinking water. The national monitoring (mpv.si) publishes a table a year since 2013, a row per sample, about 45,000 samples in all. Most are taken in homes, and the tables give their address and position.

**Decision.** Connector `drinking_water`:

- **Never stored:** address, name of the point, position, notes, number of the sample, and the tables themselves. Kept are the supply area, its number of users, the day, all parameters and their values.
- **Areas with fewer than 50 users** are not kept as areas; their samples count for the country. The programme itself is for areas of 50 and more.
- **Ten parameters have series**, a value per day of sampling, where an area has at least 5 such days: E. coli, enterococci, turbidity, nitrate, lead, arsenic, iron, manganese, trihalomethanes and the sum of pesticides. Hardness is not in the tables. The other parameters are on disk and can be added without a new request.
- **Below detection** is the limit of detection with the flag `below_detection`, never 0. Of several samples of a day the highest measured value is kept.
- **Bacteria are counted, and "<4" does not mean none.** E. coli and enterococci have "<4", "<10" or "<100" 67 times, and all 49 of them that have a verdict in the tables (since 2019) are non-compliant. They are kept as that number with the flag `fewer_than` and count as above the limit. Only "<1" would be 0; it does not occur.
- **Where most values are below detection the curve shows the laboratory, not the water:** its steps are often changes of the method. That is so in 269 of 309 areas for arsenic, 338 of 438 for lead, 306 of 309 for iron, 267 of 309 for manganese, 111 of 297 for trihalomethanes and 21 of 54 for pesticides. A page must draw these differently, not as a line of measured values.
- **Units** are written in the code. The row of units in the tables is shifted by a column in several years.
- **For the country by year:** the number of samples, and the share above the limit in force on the day of the sample. The limits are those that the monitoring's yearly reports and tables quote from annex I of the rules (Uradni list RS 19/04, then 61/23): E. coli and enterococci 0, nitrate 50 mg/l, lead 25 and since 1 November 2013 10 µg/l, arsenic 10, iron 200, manganese 50, trihalomethanes 100 and pesticides together 0.5 µg/l. Turbidity has none in numbers. The Official Gazette itself could not be opened (its certificate had expired).
- **2013 and 2014** have only names of areas: joined to the number where one area has that name.
- **A page that shows these data must say that a sample is of the past and does not tell whether the water is safe today;** for that people ask their supplier.
- **Restricted:** no terms are published on mpv.si, and NLZOH, which runs it, allows only non-commercial use of its own site.
- **One look a month** at the page; a table is fetched only when its name or size there is new.

**Checked.** The yearly reports name 3 samples above the limit for lead and 1 for iron in 2023, and highest values of 51 (2022), 21 (2023) and 16 µg/l (2025) for lead: the same as ours. For 2025 the report has one sample above the limit for lead, we have two, both of one day.

## D-189: The Ljubljana basin under an inversion: what counts as one, and what is only drawn (2026-12-23)

**Context.** The owner wants a dashboard on why dust gathers over Ljubljana in winter. ARSO measures the temperature in Bežigrad (299 m), at Topol (692 m) and on Krvavec (1742 m), and PM10 in Bežigrad.

**Decision.**

- **A day has an inversion when its mean temperature on Krvavec is above that in Bežigrad.** The rule is ours and the page says so. It is strict: the stations are 1,440 m apart, so weak inversions and those of a night alone do not count.
- **Days are those of Slovenia, from November to February**, and need 18 hours with values. The usual range of the dust is that of the daily means in these months, 8 of 10 days.
- **Like is compared with like**: dry days with hardly any wind (below 1.2 m/s, less than 1 mm) with an inversion and without. Every mean stands with its number of days, and all are counted from the data at each request; no number is written into the text.
- **The inversion is not called the cause of the dust.** It keeps in what heating and traffic give. The effect of the cold itself is not separated, and the page says that too.
- **The archive first, the live observations of the same station after it.** Hours without a value stay empty. Dust is known by the day up to 2025 and by the hour from 2026.
- **Live rain comes from the running total** (`tp_12h_acc`), not from `rr_val`: that is the rain of 10 minutes read every
  30. On 22 December 2026 from 06 to 18 UTC the total was 2.64 mm and the readings of `rr_val` added up to 0.80.
- **The height of the haze is drawn, not measured.** It follows the three thermometers; its density follows the dust and is stronger than the eye would see. No fog is shown.
- **Only the dust is forecast.** Whether the inversion can be forecast has not been studied, so no lid is drawn in the days to come, and there is no "what if there were wind".
- **The shape of the land is computed** from the Copernicus DEM (GLO-30), as with the burja (D-150). Woods, houses and fields are painted by slope, height and distance from the centre and are no map.

## D-191: The time blocks of the network charge are judged by what the grid brings in, claim by claim (2026-12-23)

**Context.** The owner asked whether the five time blocks of the network charge, in force since 1 October 2024, make economic sense or only earn money. The page "network-charge" gives an answer per claim, not one verdict. The study was made before the page.

**What is measured.** The network charge pays for lines, so an hour is loaded when the grid has to bring in much: load less sun and wind (`ec:si:public_power:load`, `solar`, `wind_onshore`). Load alone tells another story, as at noon in summer people use much and the sun covers a large part. The reader can switch between the two. Load alone may not be compared over 1 September 2025 (D-156); less sun and wind it may.

**Everything is public.** Load and price are from Energy-Charts, CC BY 4.0. Series that are not public were used only to check that the open ones give the same answers; none of their values is on the page or here. Tariffs and hours are facts from published price lists of SODO and acts of the regulator, credited with links; no text is copied, as neither site states an open licence.

**Results** (hours by the clock in Slovenia; days off by our calendar of days free of work, as the act's own list could not be read).

| Claim | Says | Why |
|---|---|---|
| Dear in winter when the grid is most loaded | holds | 91 to 98 of the 100 highest hours of each year 2019-2026 are in block 1 (without the faulty hours of D-215; 91 to 97 with them), a tenth of all hours |
| The same in summer, until the end of 2026 | does not hold | working days, 10-14 h against 0-5 h, middle values: 137 % in 2019, 118 in 2023, 85 in 2026, yet these hours are in the dearest summer block |
| The hours from 2027 are better | in part | rank correlation of block and load in 2025: 0.66 against 0.48; but only 78 to 91 of the 100 highest hours (75 to 91 with the faulty ones) |
| Dear when energy is dear | in part | block 1 is 41 to 56 % above the mean price of the year in 2023-2026; not the aim of a network charge |
| People moved their use because of it | in part: it moved, probably, and little; why is not shown | see below |
| Some pay less, others more | holds | the calculator, and the regulator's typical customers |
| The blocks brought in more money | does not hold for 2025 | 329.7 million EUR billed, 391.8 planned; in 2024 401.1 and 391.0 |
| The sum itself is justified | cannot be told | it includes a regulated return; not checked here |

**Did people move?** (Corrected on 23 December 2026, see the end of this part.) For each winter working day (November to February, without 24 December to 5 January) the logarithm of load at 17-20 h over load at 20-22 h, corrected for temperature and sunshine in Ljubljana, season and weekday, with a level for each winter. The first winter of the blocks is 1.6 % below the one before; from one earlier winter to the next it changed by 0.6 % (standard deviation). The load of ELES gives nearly the same. The daily peak in block 1, corrected in the same way, did not fall (+0.8 %, usual change 4.0 %). Block 1 was at a reduced price most of the time. The regulator's 47 MW is the difference of two winters and by its own words no proof.

*Outlying days.* One rule for all series and countries: fit by least squares, leave out the days whose residual is more than 5 robust standard deviations (1.4826 times the median absolute deviation), fit again, four rounds.

*Against the neighbours.* Hourly means of the load of Slovenia, Austria, Hungary, Croatia and northern Italy (ENTSO-E, restricted: no number that rests on the neighbours is given here or on the page), from November 2022 on. Working days in winter that are free in none of the five, without 24 December to 6 January. Measured is the logarithm of the load of one hour over the next, Slovenia less the mean of the four, with the corrections above (level and slope of each month in place of the season), the winters 2024/25 and 2025/26 against 2023/24; the errors allow for days of one week being alike. Then each neighbour was put in the place of Slovenia, against the other three. At all four hours where the block changes on a winter working day (6, 7, 20 and 22 h) Slovenia moved to the cheaper side, against the mean and against each neighbour alone, with two Slovenian series. No neighbour did so at all four. Seven pairs of hours without a change of block moved less on average, but some of them as much as the smaller of the four.

*Why it is probable and not proven.*
- Only two winters before the change, and four neighbours: chance cannot be ruled out with so few. In one of them the evening moved too, without our blocks.
- At 22 h Slovenia was already moving that way the winter before.
- Block 1 as a whole against block 2 or 3 gives no clear answer: it depends on which Slovenian series is used, as the sun behind the meter counts differently in them.
- The neighbours are corrected with the weather of Ljubljana. Whether one of them changed its own tariffs was not checked. Cars, heat pumps and batteries are not told apart.

*The mistake.* Until 23 December 2026 this decision and the page said 3.0 %, with a usual change of 0.7 %, and "cannot be told". Most of it came from one evening with faulty values in the public series, 7 November 2023 at 21 and 22 h, in the winter that served as the comparison. The other results that rest on load were counted again without faulty hours and stand: the 100 highest hours, noon in summer, the correlations of 2025 and the daily peak.

**The calculator** uses what is billed, not what a list shows: in January and February 2025 households paid the price of block 2 for the power in block 1, by law; block 1 is phased in at 50 % (November 2025 to February 2026), 70 % (November 2026 to February 2027) and 90 % (November and December 2027). Power is paid for the blocks that occur in the month. For the usual house it gives 194 EUR in 2027 against 193 published. The homes, their power and the course of a day are invented and listed on the page. Exceeding the agreed power is left out: the factor was not found. Household prices of power before 2019 jump in the source and are not used.

**What cannot be said.** The load of single transformers and local lines is not in our data. It may be the better reason for blocks, and at noon the sun can load such a line in the other direction.

## D-190: News are for people who are logged in, and are sent only on the machine itself (2026-12-23)

**Context.** The owner wants to be told on the site what is new, with a link, at the icon of the person.

**Decision.**

- **A table of its own.** `news` holds a title and one or two sentences in both languages, a link within the site and when it was sent; `news_seen` up to which message each account has read. This is not `notification`, which records mails and calls about alerts (`rules/notify.py`): news are never a warning, and nothing is mailed.
- **Sent with a command** (`python -m soca_fm.news`), as the owner of the tables. The application may read `news` and no more, so a fault in it cannot put words before everybody. There is no route for sending and no new secret.
- **Who sees it is asked at every reading**: the class and source as for data, a least role that follows from the page the link leads to, and for a dashboard whether the caller sees that dashboard now. What one may not open is neither listed nor counted. For a dashboard that shows closed data the sender must name the source.
- **Read means read up to a message.** It never goes back and never beyond the newest that the caller sees. If a person is given a right later, older messages about it appear in the list and are not counted when a newer one was read.
- **Not counted** are messages sent quietly, for what was new before there were news, and those from before the account was made.
- **Each message has a kind** (migration 0028): a dashboard, a source of data, a fix or a feature, shown by an icon with a colour and a word. News of a source lead to its page in the catalogue, take its class and grants by themselves, and go when the source is closed.
- **Text only**, at most 90 and 300 letters. The list holds the newest 30; nothing is deleted.

## D-193: The load of the neighbouring countries comes with the daily run of ENTSO-E (2026-12-23)

**Context.** The study of the network charge (D-191) has to tell the effect of the time blocks from that of the weather and the economy. Countries without such a change are the comparison, and the store had none.

**Decision.** The query `load_neighbours` asks ENTSO-E for the actual total load of Austria, Croatia, Hungary and Italy North, from 1 January 2022, stored in the time step in which it is published.

- **Inside the daily job, no job of its own**: the same token and the same pace, one request after another. 20 requests once, then 4 a day.
- **A zone that publishes nothing** does not fail the run. If ENTSO-E had nothing for the year before, this year is asked for again only every 30 days.
- **Its own row in the semantic table**, with 60,000 MW as the highest plausible value. For Slovenia it stays 5,000.
- **Restricted**, like the rest of the source.

**Consequences.** Each operator reports its load in its own way (losses, own use, small solar plants). Changes within a country can be compared, levels between countries cannot. No request had been made when this was written: whether all four zones have all the years shows at the first run.

## D-192: The means of values that come late are made at night (2026-12-23)

**Context.** The views `obs_1h` and `obs_1d` refresh themselves for the last 3 and 30 days (migration 0008). A value of an older day that is loaded later is stored, but is in no mean, and nothing said so. All of 2023 of some 240 series of `arso_meteo` was missing from every chart by hour or day, as were `eea_aq` from 1996 to 2007, `sos112` from 2005 to 2007, `calendar` before 2008, four computed series of `arso_hydro` and some weeks of `erviss`. The archives still arrive, so it would have come back.

**Decision.** A job `stale_means` (`store/stale.py`), every night at 01:30:

- **What is stale is read from TimescaleDB's own list** of stretches written to since the last refresh. It names no series, so a refresh makes the means of all series of a month again. Months without raw values stay in that list for ever and are left out.
- **The days the views refresh by themselves are left to them.**
- **The newest month first, at most 75 minutes and 25 million means a night.** A month made again in the last 7 nights waits behind the others, save this month and the one before: the archive of ARSO writes to the same hundred months every day, and the oldest would never get their turn. On 23 December 1,745 months of a view were stale, nearly all since 1954. They are done over some nights.
- **It gives way.** After three answers of the API in a row slower than 1 s the running refresh is cancelled and the night is over; the month stays in the list. It does not work beside the backup and the loader's nightly check.
- **Thinned values keep their means.** If a source has lost more than a fifth of the values that its means were made of (and over 1,000), the month is left as it is. Nothing thins raw values today.
- **A warning on Operations means that nothing gets done:** work is left and no month was finished for a week. Work that is left for the next nights is none, nor are months left as they are on purpose.
- **The list is internal to TimescaleDB** (tried with 2.32.3). When an update moves it, the job ends cleanly, does nothing and warns at once.
- **A job of the scheduler can have a fixed hour** (`Service.at`: "01:30", "Thu 03:10", "3 13:00"). A new one waits for it, where others start at once.

**What it writes.** A mean takes about 160 bytes with its indexes, so a night writes 4 GB at most into the tables of the views, and about as much into the write-ahead log, which is not archived. Old rows are cleaned up by the database and their space is used again. The backup is a dump of the contents: rewritten means do not make it larger, only those that were missing do.

## D-197: Supply areas of drinking water get an approximate place, and it says how it was found (2026-12-23)

**Context.** The owner asked where the samples of drinking water are on the map, and wants approximate places where there are no outlines. By D-186 the areas have none. No open outlines were found: the ministry has a layer of areas of public waterworks within IJSVO (125 municipalities sent one, 81 in proper form, by the operational programme for 2022 to 2027), without a public download, and those are not the supply areas of the monitoring. Our copy of the cadastre of public infrastructure holds no water supply.

**Decision.** `python -m soca_fm.infra water-places` writes the table `water_place`; `/map/water-areas` answers with it.

- **The point is that of the settlement or municipality served**, never of a tap, an address, a spring, a well field or a plant. It is not put into `entity.geom`, which maps draw as the true position. Three decimals are given.
- **By hand first** (`infra/water_places.csv`, by the number of the area, with the source and the day): the 100 largest areas, which have 82 % of the users, and 30 drawn at random. Where the source does not show it clearly, the area has no place, also when its name is that of a settlement.
- **The others by their name**, only where it is the name of a single settlement, or of several that lie together in one municipality only. Not for names of a source, a plant or a system, and not for areas of 2,000 users or more that are not named after the seat of the municipality. These are marked as not checked.
- **What stays without a place is listed**, not hidden and not guessed.
- **Counts of days, never a percentage**, and the newest value with its day: the median area has 5 days with a sample for E. coli since 2024. One value a day is kept, the highest, so days are counted and not samples. For bacteria the store does not keep whether a value that is not exact was "<4" or ">100"; the answer says `not_exact`.
- **Restricted**, for those with the grant for `drinking_water`; everybody else gets 401 or 403, not an empty list.
- **The page must say** that the place is approximate, and that a sample is of the past and does not tell whether the water is safe today.

**How well the names hold.** Of the 343 areas with the name of a single settlement 30 were drawn at random and looked up without knowing the match. For 19 the settlement could be decided: 18 were right, and for one a neighbouring village has more connections. 11 could not be decided. The municipality was right in all 23 that showed it. With so few the true share of errors may be anything up to about 1 in 4. Names that fit only in part were wrong in 3 of 7 and are not used: "BREST - 1" and "KLEČE/BREST - 1" are Ljubljana's, not of the village Brest.

**Numbers on 23 December 2026**, of 793 areas sampled since 2025: 71 with the main settlement shown by a source, 8 at the middle of the settlements served, 28 with the municipality by a source, 293 at a settlement by name, 54 at a municipality by name, 339 without a place.

**Consequences.** Several areas share a point, all of Ljubljana's among them. New areas get a place only when the command is run again. The monitoring's tables also have columns for the region and the supplier, which we drop; kept from the next new table on, they could settle many of the names that fit in several places.

## D-200: What a battery earns is worked out by a job, by today's rules and for each kWh (2026-12-23)

**Context.** The owner wants a page that tells what a battery at the grid earns by buying and selling at the day-ahead price in Slovenia. A prototype existed, with its own copy of prices, tariffs and calendar.

**Decision.** The package `battery` and a job of the same name, every evening at 20:45, after the prices of Energy-Charts:

- **One series only**, `ec:si:price_day_ahead` (CC BY 4.0, public), so the page can be public. No price of ENTSO-E, and never the one of Croatia.
- **The rules and prices of the network charge of today, for all 365 days**, also those before: the question is what a battery earns from now on. On 1 January 2027 they change by themselves. The answer says which rules, since when, and which year's prices.
- **A program finds the best plan** in quarter-hours: 88 % of the energy comes out again, at most two cycles a day. `published` plans each day after its prices are out, with an empty battery at midnight; `max` knows the whole year and is there for comparison. There is no forecast: with published prices the prototype reached 99.8 % of its maximum.
- **The agreed power is that which was best in the 365 days before**, since nobody knows the prices to come.
- **The least agreed power is a rule, not an estimate:** 15 % of the connection for block 1 above 43 kW, at least 8.6 kW, and in no block less than in the one before (act on the method for the network charge, article 12, paragraphs 4 and 7). That is until the end of 2026: 20 % in 2027 (article 56.č) and 25 % from 2028 on, by the amendment in Uradni list 753/2026. The years of a battery are reckoned each with its own share (`later` in the answer). For a later step the powers are not chosen again but only lifted to the new least: on the prices of two years this gave the same powers and the same result as choosing them again, in both cases tried. Since 8.6 kW does not scale, the page begins at 250 kWh.
- **User groups go by the place of the connection, not by size:** group 0 is a low-voltage line, group 1 a direct connection at the low-voltage busbar of a transformer station, group 2 a medium-voltage line. All three are offered, group 1 first as in the prototype. The price lists have no limit of size; what may be connected where is for the operator of the network to say.
- **Without network charge for three years** is article 56.c, for new batteries directly on medium or high voltage that give the energy back to the grid.
- **A day without all its prices is named and left out, not filled.** With more than 5 such days there is no figure for a year. Days after the newest price are still to come, not missing.
- **Never in and out at once.** With prices below zero a plain program wastes energy on purpose. Days on which it would are solved again with a switch. `max` has no switch, so it is a little too high.
- **All of it is made again each time** something is new, so a price that comes late or a new rule leaves nothing old behind. It is stored in one transaction. Without anything new the job ends at once.
- **What is an estimate says so**, with its basis: the price of the battery, connection, upkeep, fixed costs, fees, loss of capacity, lifetime, future income. No seller, no offer. The result is a range over future income, and no financial advice.

**HiGHS through `highspy`**, pinned, an extra of its own: 9 MB and only numpy, where scipy would be 107 MB. Read its advisories before another version.

**Checked.** With the inputs of the prototype the program gives its results: nine cases with published prices to within 11 EUR a year of up to 29,486 for 500 kWh (less, since it never charges and discharges at once), two cases of the maximum to the euro. A year of single days takes 0.7 s, the whole job about five minutes and 300 MB on a laptop.

**Consequences.** The reduced price of block 1 in winter ends with 2027 by the lists we have. Until there is a list for 2028 the prices of 2027 are used, which is slightly too cheap. A figure for a year says what the last 365 days would have brought, not what the next will.

## D-198: Missing data are told by station and by source, not by measurement

**Date.** 2026-12-23. **Status.** accepted.

**Context.** The rules `stale` and `gap` open an alert per series. When ARSO left ten weather stations out of its live file on 23 December, that made 91 alerts, 109 with the others, and the owner asked for them by station.

**Decision.**

- **The alerts stay as they are**, one per series, in the table, in `/alerts`, for `/mcp` and for messages. They are put together when they are read (`store.queries.alerts.missing`, `GET /alerts/missing`). So nothing had to be carried over, and a series keeps its own history.
- **A line is a station and a cause**: silent (`stale`, `stale_daily`) or many values missing (`gap`). It says "no data" only when nothing of that source has come from the station since; otherwise it names the measurements. It goes when its last alert closes, and says until then how many are back.
- **Five or more silent stations of one source and kind are one line for the source**, with the stations inside: the fault is probably there. The same holds for all stations of a source when the rules opened an alert on the source as a whole (`source:<name>`).
- **An acknowledgement is for the group** (`POST /alerts/ack`), one entry in the audit log per alert. A silent station that is acknowledged stays so when one more of its measurements is found missing. A source is open again when another station falls silent, because that is new.
- **Past alerts** of a station that opened and closed at the same times are one line on the page.

**Consequences.** Messages to subscribers are still sent per series, grouped by the limits of `rules.notify`. Unusual values (class `values`) stay by measurement: there it matters which one.
A station's measurements of one quantity go by the series' own names (`series_name`, with Slovenian in `registry.series_names`).

## D-201: Local time that a feed marks as UTC, and the values stored by it

**Date.** 2026-12-23. **Status.** accepted; the repair of the stored values waits for the owner.

**Context.** The road weather of DRSI's second network (`nap`, `weather_drsi2`) gives times such as 16:36:07Z at 15:47 UTC, under a right `publicationTime`. It is Slovenian local time with the mark of UTC. All 876 series were stored an hour late since the first poll on 18 December 2026; in summer it would be two.

**Decision.**

- **New times of this feed are read as local time** (`nap.right_times`), not moved by a fixed hour, so both changes of the clock are right.
- **A time that was in the last poll keeps what it was read as.** A feed that stands still for an hour no longer lies ahead of its poll and looks like UTC; without this rule its readings would be stored a second time.
- **The provider's repair is seen when the times of most stations step back by more than half an hour without lying ahead of the poll.** A late feed never steps back. The decision is kept in the poller's state. A repair during an interruption longer than the shift is not seen; then the feed is taken out of `LOCAL_AS_UTC` by hand.
- **The stored values are repaired from a copy of the files** (`store.nap_clock_repair`), series by series in one transaction each, and the files after them. They cannot be moved in place: often the instant an hour earlier is taken by another value.

**Consequences.** Until the repair, charts of these stations have an hour of overlap at the restart. Alerts on unusual values that were opened with the late times stay as they are.

## D-195: A new place has the class of the source that reports about it

**Date.** 2026-12-23. **Status.** accepted.

**Context.** Who may see a series follows its source, and a source that the code does not know is `restricted`. A place was `public` unless a rule said otherwise, in the code (`Place.access_class`) and as the default of the table. When the drinking water was brought to the server, a loader with older code would have made 972 places of a restricted source public. A person noticed in time.

**Decision.** For a place that the loader or the registry makes new:

- What the place itself says goes first (the areas of the drinking water: `restricted`). Of several statements the strictest holds.
- Else it is `public` when a public source has series there, or when its type is one whose names and outlines everybody knows: country, statistical region, municipality, settlement, bidding zone, administrative unit (`entities.COMMON`).
- Else it has the most open class of its sources. A source that the code does not know counts as `restricted`.
- **A place that exists keeps its class**, unless a public source comes to it, it says another itself, or only internal sources have it. A sync of the whole registry decides the last, never the loader, which sees one source at a time. The database must agree: a sync goes on when the file of a source is missing or cannot be read, and the series of that source in the database then keep the place as it was. A place that a register describes does not become internal either.
- The importers of registers write the class of what they make; a test fails for a statement that makes an entity without one.

**Consequences.** On 23 December 2026, 4,807 places were public although all their series were restricted or internal.

- 1,871 of them are stations, car parks and charging sites of NAP, public by D-108: the code states it, also for new ones.
- 52 are administrative units, or carry the data of a public register.
- Six hang on internal sources only (four wells and a counter of `atena`, a grid point of `sunseed`): the first sync after the deploy makes them internal.
- 2,878 stay as they are until the owner decides, among them 1,697 traffic counters, 602 fuel stations and 442 land patches. Until then a new fuel station is hidden from who is not logged in while the older ones are shown.

A process that still runs older code is not held back by this: after a deploy the loader has to be restarted.

## D-188: Archives are kept up to date by asking for what is new (2026-12-23)

**Context.** A download ends when its closed parts are here, and an open part (the running year or month) was then never asked for again. So the archives of the first download stood still at 17 and 18 December. How often they are refreshed was left to the owner in D-135.

**Decision, for `eea_aq`, `cmems`, `gee` and `eo_sites`, and in a second step for `nasa_power`, `open_meteo`, `cdse_stats` and the points of `copernicus_cds`.**

- **A job of its own for the open parts** (`eea_aq_recent`, `cmems_recent`, `gee_recent`, `eo_sites_recent`). The download queue fetches a part whole, once, after it has closed, and leaves the open ones of `cmems`, `gee` and `eo_sites` to the jobs.
- **Asked first whether anything changed.** The EEA by the ETag of each file (the first time by the date of ours); Copernicus Marine by the date of the last update in its catalogue. Earth Engine offers nothing of the kind for a computation.
- **Only new days**, with those before our newest value that may still change: 10 days for `gee` and the daily sea temperature, 31 for the reanalyses of the sea, 10 for `eo_sites` (30 for Landsat). The EEA has whole files only.
- **A corrected value replaces ours, one that is gone is taken back**, within the days asked for. Corrections further back come when the part closes.
- **An answer that lacks more than a tenth of our values of its days (and more than 24) is not believed**: ours stay, and the job fails.
- **Unverified never replaces verified.** Days that E1a has are left out of E2a. When a file of the EEA begins later than before, as may happen in January, the older values stay in a file of their own (`E2a_<file>_to_<year>`).
- **When the quota of Earth Engine is used up, nothing more is asked until the 2nd of the next month**, by neither connector, and the run counts as good with a note in the log. The quota is known by the words of the refusal, which we have never seen; another refusal ends the run as a failure.
- **After a failure the provider is asked again the next day**, not every hour.
- **Silence shows.** A job fails when a product has had no newer value for longer than usual: 13 days for the EEA and the daily sea temperature, 21 to 45 for most of `gee`, 62 for `eo_sites`, 120 for the reanalyses, 430 for the yearly evaporation of MODIS. These are first guesses.
- **Each has a fixed hour** (`Product.at`, local time; D-192). These four are apart from each other and from the backup, the loader's nightly check and the forecasts.

**The second step, once a month** (`nasa_power_recent`, `open_meteo_recent`, `cdse_stats_recent`, `copernicus_points_recent`):

- **A file with a whole history stays as it is.** Its new days go to a file for each year (`<history>_new<year>`), so that the lake, which holds these sources, reads one small new file on top of what it has, not gigabytes that changed. Where two files give the same hour the lake takes the newer. When a year is over it is fetched whole once more, and the first days of the new one wait for the run in February. For `nasa_power` and the Copernicus points; the others have yearly files.
- **100 days before our newest value are asked for again** where ERA5 or MERRA-2 is behind it, since their first values are replaced after some months; 10 for air quality, 30 for the vegetation index, whose ten days keep the grid that begins on 1 January. Older corrections of a running year come with the whole year.
- **What failed is asked for the next day, not before the hour at which the job began**, and only that; so is what was left when a run was stopped at its time limit. Without the hour the scheduler's tries would begin just after midnight and run into the backup and the jobs of the night. This holds for the first four as well. There is no last try: what has come is kept, so each day has less left to fetch, but a source that never answers in time is asked every day until somebody looks. The jobs page shows the failed runs at once, and Operations warns when a monthly job has had no good run for 35 days, a weekly one for 9. No run of these four reaches 19:35, when the evening's forecasts begin. A used-up quota of CDSE waits for the next month, one of Open-Meteo for the next day.

**Their means.** The new days are older than the 3 days for which the hourly means refresh themselves; the nightly job of D-192 makes them.

**Not covered.** The reanalyses of the sea for the end of a year come in March, when the year is fetched whole. MODIS evaporation (`mod16a2`) is published once a year. Ten windows of 2026 were marked as empty for good before it could be there. Such a marker no longer counts as the last word: the windows are asked for once more in May 2027.

## D-199: Values that are not measured exactly have flags of their own (2026-12-23)

**Context.** "<2" is stored as 2 and ">100" as 100, each with a remark. The files keep the remark; the store turned every remark outside its short list into 9, "other". So a chart could not tell a limit of detection from a measured value, nor "<4" bacteria (some were found) from ">100".

**Decision.** Three flags more: 6 `below_detection`, 7 `fewer_than` (counted, some were found), 8 `above_range`. None hides a value, so the means stay as they are. For now only `drinking_water` uses them; its 25,400 values were 9 until now (25,142, 67 and 191).

- **No code groups flags by number.** What hides a value is asked by `flag.masks` or `flags.MASKING`, still 4 alone; checked in the code before the numbers were chosen.
- **Old values are flagged again from the file, without a download:** `python -m soca_fm.store.loader flags --file raw/drinking_water/samples.parquet`. A loaded file is never loaded twice, so a new flag would not reach them otherwise. It changes flags only, and none where the store holds another value than the file. It can be repeated. Until it has run, the loader leaves such a 9 alone where the value is the same: a newer table holds all years, and would name them all in one transaction (tried: 298 months of means to make again, for 20 new values).
- **A transaction for every day.** TimescaleDB notes the first and the last instant that a transaction writes, and the means of all series between them are made again at night (D-192). Tried with all values of the source beside 3 million others, all compressed: 9.5 s for 2,073 days, then 23 s to make the means again. One transaction for all took 4 s, but 78 s for the means.
- **Readers are told in words**, `remarks` in `/series/{id}/data`, `/data/query` and `/series/{id}/chart` (the positions by word, only for values as stored, only where there are any), `remark` beside the latest value and in a CSV, the word itself in `/map/water-areas`, and in the tools `values`, `place` and `latest` of `/mcp`. The endpoint `/latest` has none. Flag 9 gets no word there, as nobody can vouch for one: such a value reads as before, and among bacteria on the water areas as `not_exact`. So the page is right before, during and after the command below.
- **A limit is not drawn as a measurement**: an open triangle at the limit, pointing to where the value lies, off the curve; the axis begins at 0. The lowest and highest are those of the measured values. In the catalogue no mean, spread or typical year is worked out of a last year with such values.
- **Means of an hour or a day still have the limits mixed in**, and so has a chart that needs them; samples of drinking water are too few for that.
- **The Parquet file of the catalogue holds the number alone, without the word.** A column more would change the file for everybody; that is a decision of its own.

**Consequences.** After the command some 290 months of the views are in the list of stale means again; the nights work them off.

## D-182: The quality of rivers comes from a published collection until the EEA's own service answers (2026-12-23)

**Context.** The user asked for water quality. Slovenia reports it to the European Environment Agency (Waterbase), whose service answered 503 on 23 December. GRQA 1.4 (Zenodo, CC BY 4.0) holds a copy of a part of Waterbase.

**Decision.** A source of its own, `river_quality`: seven quantities at 24 stations, 162 series, 17,557 samples from 1995 to 2021. Public, with credit to GRQA and to the EEA.

- **In the database, not in the lake.** First it was a data set of `published`, a source of the lake; there the page of a station has "No data" in place of a last value.

- **Read in parts.** The zip has 1.8 GB. Only its list of files and seven tables are asked for, 10 seconds apart as Zenodo's robots.txt wants, and only the rows for Slovenia are kept. The checksum of each table is verified, and noted with that of our part of it. Asked again (`--force`), a table is fetched only when the list or our file differs from the note. The zip's address and size are fixed in the code, so the record itself is not asked: the robots.txt of Zenodo closes that part of its API.
- **As Slovenia reported them:** nitrate as NO3 and ammonium as NH4, not as nitrogen, as GRQA converts them. So nitrate has the unit of the limit for drinking water.
- **Below detection** is the limit of detection with the flag 6, `below_detection` (D-199), from the start: 2,812 of the values, about a quarter for phosphorus, BOD5, ammonium and suspended solids. The limit changed over the years, so a step in a low curve can be the laboratory.
- **Nitrite and COD are left out:** they begin only in 2020.
- **Stations are places of their own**, kind `water_quality`, not merged with the gauges of ARSO. Names are written with č, š and ž by hand.

**Consequences.** These are single samples of the past, 2 to 26 a year, the newest of December 2021. A page gives the day of the sample and its age ("last sample"), never the value as the state of now; on the general map a place with nothing but samples is a hollow circle. `/latest` says of a value that it is a limit (`remark`), as `/series` does. No rule watches these series: the rules of silence name their sources, the others look at values of the last day. When the EEA answers, its table replaces this one or continues it, after a check on the same samples.

## D-203: An assistant assesses problems when asked; what leaves the server is a short list (2026-12-23)

**Context.** The owner wants more intelligence in the alarms: a language model, reached through OpenRouter, that says what probably went wrong, learns from the past, and is started by a click and, later, by the mails that go out by themselves.

**Decision.**
- **It advises and does nothing else.** It closes, hides, silences and restarts nothing, and no alert or mail waits for it. A command it suggests is one of our own list, chosen by name; text of the model is never a command. The answer has a fixed form and is checked by us, since providers do not promise to keep to it.
- **What may leave**, by the owner's consent of 2026-12-23: names of jobs and sources, times, counts, states, cleaned error texts, and the operators' notes "it really was ...", to OpenRouter and to the provider of the chosen model there. Of a source that is not public only name, times, counts and the kind of an error ("HTTPError 502"). Its feeds are counted, not named, and a note about it leaves without digits. No values, people, addresses, paths, machines or secrets. A source for admins only is left out whole, and its old cases are deleted. Anything more needs a new consent.
- **One module makes that text** (`assist/bundle.py`), field by field from a list, and looks at the finished text once more; if something is found there, nothing is sent. Texts of our own jobs leave without digits, since they could be values of any source, and not at all if they name a source that is not public. An operator can read exactly what left.
- **Error texts and notes are data, not orders.** They stand in marked blocks they cannot close, and the rules say so. What a text could still talk the model into is a wrong word of advice.
- **Only providers that keep nothing**: `zdr`, `data_collection: deny`, `require_parameters` and a highest price in every request; where no provider meets them OpenRouter refuses. `zdr` still lets in providers that keep prompts to look for abuse, so the account is set to "ZDR only" as well.
- **Money**: 0.50 USD a day and 5 USD a month, as settings. Mails may use half, the replay a fifth, so that clicks always have a part. The most a call can cost is written down before it leaves; a cost that is not told counts as that. One call at a time.
- **Learning is a store of cases, not training.** Closed problems, failed runs and closed alerts come in by themselves, with how long they lasted. The most similar ones, of the same kind, job, source or words, go along with a question. Lessons are picked by hand (`assist/lessons.json`, 48 at the start); at most three go along with a question, so that they do not crowd out what really happened. The record does not say why a problem ended, so a case says "unknown" there unless a lesson knows it.
- **Measured against a simple rule.** Past problems are asked about as if they had just begun, with only what was before them. Compared is whether they were over within 6 hours, against what was most often so before. Under 30 cases the page gives no share. At 30 the replay stops and then takes only newly closed ones, one a day; a setting switches it off.
- **Better facts, not a dearer model** (24 Dec). In the first trial two models named a cause only where the error text held it; the dearer one said "unknown" to all. So the kinds of the errors are now counted, and what else went on at the time goes along. The model is told to follow the counts, so its yes or no about "over within 6 hours" is from now on close to the simple rule: whether it helps is to be judged by the cause and the next step, which an operator marks right or wrong.
- **A mail never waits for it longer than about 30 seconds.** The supervisor starts a program of its own that asks, goes on with its work, and sends the mail when the text is there or the time is up; the mail then says why there is none. When the wait began is stored with the problem, so a restart does not begin it again. One request for each mail; one that nobody took up in time is refused by the worker itself, so it is not paid for after the mail. The text says which problem it is about, and is dropped when that one is over before the mail goes. The supervisor does not use the key.
- **Mails that atena sends itself go without an assessment**, and so does a mail when the database is down.
- **Alerts of the rules** (24 Dec): one, or all of a line of the page as one question, of the classes system, data and values. The consent does not hold names of stations and values, so neither leaves, also of public sources; what remains (rule, source, how many, since when, whether its jobs run and its series have values) says enough of a silent or faulty sensor. Of a hazard it says nothing, so hazards have no button. An assessment about alerts is read only by who may see all of them.
- **Mails to the team about alerts** (24 Dec) carry it at their end, after what the alert itself says. One question for a storm: the same rule and source within half an hour, also when the answer was that a limit is reached. The message is put aside while others go on, so a hazard never waits behind it. It counts among the mails, which may use half of the money. Only mails to the team: people outside get no words of a model.

**Consequences.** The past is thin: on 23 December 21 closed problems of the scheduler, 46 failed runs and 962 closed alerts, about a week, and no operator had ever written a note. The first answers rest mostly on the lessons, and every answer says on how many earlier problems it rests. Kept: who asked and judged 90 days, assessments a year, cases two years (DATA-PROTECTION.md §2).

## D-202: The power cuts of Elektro Celje are collected for admins only, before the company has given permission (2026-12-23)

**Context.** Two of the five distributors were missing (D-145). Elektro Celje allows non-commercial use only, and copying or passing on only with its written permission. Elektro Ljubljana forbids spreading, and its robots.txt closes both addresses of its cuts to programs (`Disallow: /DesktopModules/`).

**Decision.**

- **The user's decision of 23 December 2026, knowing the notice:** the cuts of Elektro Celje are collected now, and only admins see them. Both companies were sent a letter that asks for permission. This repository is public, so everybody can read here that there is no permission yet.
- **Elektro Ljubljana is left out** until it answers. We do not go around its robots.txt.
- **A list in the code, `soca_fm/admins_only.py`, says which sources are for admins only.** The class `internal` alone was not enough, as a grant opens it. For these sources no grant is given, and one written past that rule opens nothing. An admin has to be logged in: no token shows them, an admin's neither, since what a token reads goes to programs and language models elsewhere.
- **Nobody else is to learn of a cut from a number or a gap:** the source is in no total and no count per day, has no series and no places, and is not counted among the hidden feeds. Operators do not find its job, log or problems on their pages; a mail of the scheduler says only that a source for admins only has a problem.
- **Kept of a notice:** its number, unit, office, area, begin, expected end, and the usual reason. The names of the stations are dropped before anything is stored, because many are called after a farm or a family.
- **One request an hour** for the company's RSS, which holds all four units. It gives no ETag; a file is written only when the list changed. An empty list, which would end every announced cut, counts only when the next answer is empty too.
- **If the company says no**, the job is paused and `python -m soca_fm.registry remove celje_cuts` shows what there is and, with `--yes`, deletes files, events, grants and the source. The files are never copied to the backup.

**Consequences.** The dumps of the database hold the events up to 14 days on sentinel and four weeks on atena after a removal, since a dump leaves out whole tables only. If the disk of sentinel is lost, the history of this source is lost. Unplanned cuts are not in it: they stand on another page, which was empty on 23 December. Everybody else goes on reading that the two areas are missing.

## D-204: What is due follows from what a series usually brings, and missing data are counted by it (2026-12-23)

**Context.** The owner wants to see at a glance which data are missing. The period of a series cannot say it: the traffic counters state 5 minutes and are fetched every 15, so by it two thirds would be missing for ever. Many series state none.

**Decision.** One definition, in `soca_fm.completeness`, without a database in it.

- **Due** on a day is the upper quarter of the values of the 28 days before that had any, at most what the period allows. An outage of some days so does not become normal. A slower series is due again after one and a half of its usual steps, once per step.
- **Nothing is due** before the first value, after the end of a place (D-194), in a season in which the series was silent in both years before, or while the feed's usual delay has not passed.
- **The delay is learned** from days the hourly job saw from their beginning. Until there are seven of them it is a long guess: how late the values are now, the interval of our own job and an hour. A day inside it waits; it is not missing. A delay the provider publishes can be written into `feeds.csv`.
- **Slow and quick series of one source are feeds of their own** (25 December 2026), told apart in `feeds.csv` by how their keys begin (`keys`). How late a feed is by the hour follows from its newest value, so one quick series made all that come once a day look missing: the wells beside Lake Cerknica, the evening run of ENTSO-E beside its hourly one, the report of 112 beside the live list. The river pages of `arso_hydro` and the outages of ENTSO-E are judged up to their last value only: `arso_live` brings the hours of the rivers, and outages are events.
- **The long guess counts only series with a value in the last 90 days.** Archives in the same feed had made it years, and then no gap could show.
- **An archive read once is judged up to its last value** (`once` in `feeds.csv`, so far `arso_meteo`). It asks an open year once per station, so the stations end on different days, and nobody asked for what is newer. A calendar year without any value waits as well: its file is not here yet, or the provider has none. So a station that ends for good is not told there.
- **After 90 silent days** a series is no longer due, but what it once brought stays in `once`, so that a feed that lost its stations for good does not look whole.
- **Under 2 % missing counts as complete.**
- **Not judged by time**, by the list in `feeds.csv`: earthquakes, permits, samples of water, sales, accidents, counts of road events. The travel times of NAP, whose sections come and go, and its charging points, whose status is written only where it is above 0, are judged by the hours in which any came.
- **History** is counted by month, with what was usual within a year of it. A hole inside a series is missing; whether the provider ever had those values cannot be told from them.
- **Counts by feed, day and class of access.** A public source can hold restricted series; their state must not show in the public sum. Per series only the days with something missing are kept, days for 400 days, months for good. Larger units are sums.
- **An operator sees it by source, place and time** on a page in Operations: live sources before archives, the largest share missing first. Its unit follows the span shown. Sources for admins only (D-202) are in no row, sum or log line of it.
- **Read from raw values**, since older means may be missing (D-192).
- **The history of a source is counted in parts that stay**, and the source tried longest ago comes first, so that neither a long one nor one that fails stands in the way of the others. Nothing is shown of a source until all its parts are done.
- **It gives way** as the refresh of old means does (D-192): not beside the backup, the loader's check or that refresh, and no longer once the API gets slow. Every query has a time limit in the database, and the hourly run does nothing while the night's is at work.
- **A series whose class of access changes takes the counts of its whole source with it.** They are sums, and nothing can be taken out of them; the next runs count the last 62 days and the months again, older days stay empty.

- **A reason is told only when our records prove it.** Two facts are kept for a gap of a day: how many of its values are in the files we received, and how often our download was planned, ran and failed while they were due. Jobs that never end are not in the journal, so of their sources only the files speak. The files are those on disk, also what the loader has refused or not read yet. While one of them cannot be read, the page says so and does not blame the provider. Older than 14 days: not known.

- **Silent stations have a list of their own** (24 December 2026). The counts need days to learn what is usual, and the alerts give a series up after seven days, so a station that fell silent on its first day with us was told by neither for long. `api/silent.py` lists every official live station without a value for more than a day (or for longer than it may be silent), however long ago; a feed of which no station reports is one line, and a place that has ended is left out. That a station is missing in the provider's files is said only for ARSO's weather and rivers, and only when at least 12 files of the last day are here. No alert comes of it.

**Consequences.** The alerts keep their own rules for now; bringing them to this definition is a step of its own, with a before and after. A slow decay lowers what is due, and only `once` tells it. In the first weeks most delays are guesses, so real gaps of the last days of slow feeds show late rather than early.

## D-205: A helper on the pages: the model chooses, our server computes (2026-12-24)

**Context.** The owner wants a chat bot, as an icon on every page but the situation board, that helps to find things on the site, explores the data, does small analyses and shows the results.

**Decision.**
- **Seven tools and no query.** The model chooses among: find, series of a place or source or around a place, newest values, one of eight fixed analyses, how one quantity follows another at two places (our server finds the two series), where a quantity is highest or lowest now, counts of events. "Usual" is always the same days of the other years. No SQL and no code of the model runs. Every tool works with the rights of the person who asks, by the same `Access` as every page.
- **The model never writes a number.** It writes a place holder such as `{r1.max}`, and our server puts the value in with its unit. Any other number must stand in the question or in a name, be a day, count or distance that a tool gave, a day that follows from today (yesterday, last month), the time of a value, or be a value of a result with its unit, rounded. If not, the words go back to the model with the reason, twice at most; then they are thrown away and our server writes the plain results. (Until the first trial on 24 December any such number threw the words away, also a true licence "4.0" or the year a series ended.)
- **What is not public is computed and drawn here and not sent.** (Changed by D-209: the model writes that answer too, with place holders.) The model learns the source, the quantity and which results there are. An answer that rests on such a result is written by our server alone, because "above" or "rose" would be a guess that reads like a result. A source for admins only is left out also for admins.
- **It only reads, and it does not warn.** Questions about safety and about what will happen are refused in fixed words of ours, with ARSO, 112 and our own pages. There is no tool for forecasts and warnings.
- **A mean is not always right.** Directions have no mean; rain of a month or a year is a sum; a month with few days is drawn but not ranked; a trend is taken from whole years where there are five, and is called clear only by a test; with a correlation always stands that it shows no cause.
- **Money**: the same limits as the assistant for problems, of which the helper may use 40 %, so that it never takes all from the problems. The most a request can cost is written down before it leaves, under one lock for both. 20 questions a day for a person, one at a time.
- **Kept 7 days**, for the person only, who can delete it at once and can read exactly what left.
- **What may leave**, by the owner's consent of 24 December 2026, as the consent of D-203 did not hold it: the question and up to three earlier ones with their answers from public data; the names of pages, public dashboards, sources and public places; results computed from public data. Of restricted data only the source's name, what is measured and which results exist, never a value. Never who asks. Anything beyond that needs a new consent. A series that is not public is called by a made-up number that counts only within one question, so that the model can choose it; its real number stays here, also in questions that follow and when the person stands on its page.
- **A switch of its own**, off until the answers to the trial have been read.

**Consequences.** A place that is not public cannot be found by name here, only through its source (until D-209). The first questions with a real model, 15 of them written down beforehand, are to show what a question costs and how often the answer is right; until then the estimate is 0.003 USD.

## D-206: ARSO's own files of river quality are shown to everybody, as they are (2026-12-24)

**Context.** The samples of D-182 end in 2021, and the service of the EEA that holds newer ones has been down for about a month. ARSO publishes the samples of its monitoring itself, one Excel file a year for 2015 to 2025. In 2021 the 147 nitrate and 117 BOD5 values that we hold by way of the EEA are the same in ARSO's file. The licence on ARSO's pages is **CC BY-ND 4.0**: sharing is free with the source named, altered versions are not.

**Decision.**

- **Public, by the user's decision of 24 December 2026**, who knew the licence and that a restricted class was proposed. Whether a database of the values is an altered version is an open question; ARSO is to be asked. If it objects, the class is changed in one line of `registry/sources.py`.
- **As near to the original as we can:** values and units as in the file, phosphorus as PO4 and not converted, "<0.02" as 0.02 marked below detection. The files themselves are stored.
- **A source of its own, `arso_river_quality`,** beside `river_quality`. The two are not joined into one series and not drawn in one chart, though the samples are the same up to 2021. At the 21 places that both have, one page shows both; of the 24 places of `river_quality`, ARSO's files have no samples at Dravograd (Drava), Rakovec (Sotla) and Trenta (Soča).
- **The pages say who and what:** ARSO, the licence with its link, that the last samples are of 2025, and that the smallest, largest and last value below a chart are picked out by us. The page of the source and the page of the licences, which needs no login, link to the files we really got, with the day; ARSO replaces files by corrected ones. No averages, classes or colours by quality are made of it.
- **17 quantities**, those measured at nearly every place. Metals, pesticides, sediment and organisms stay in the stored files.
- **A quantity of its own for the temperature of a sample,** so that no list or map of the water temperature of now takes one from the past.
- **Each file is asked for once,** through the gate that all jobs for ARSO share; the first refusal ends it. Where an address is gone (404), ARSO's page of that year is read once for the present one; a year without a file is left out and named. At most 12 requests in a run. Its robots.txt is read before that, and nothing is fetched if it forbids a file or gives no clear answer. It is run by hand, not by the queues. A file for a later year is a line in the connector and a run by hand, when ARSO has published it. No job looks for it.

**Corrected files.** ARSO has replaced the files of 2015 to 2019 by corrected ones, as its own pages of April to October 2026 show. The first run, on 24 December 2026, met the old address of 2015 and ended there. The second run on the same day got all ten years: 6,449 series, 114,894 values, 431 places, 10,961 values below detection. That is 96 values more than in the older files of the trial.

**2025** came out in July 2026. Nobody here has read it before its download; if it has another form, it is left out and the pages stay as they are until it can be read.

**Consequences.** Places are given to a few metres: the older files use the former national grid, and one shift for the whole country stands in for the exact conversion. Lakes, groundwater and the sea have such files too, on the same pages; each would be a source of its own.

## D-207: The data set for training: every measured series is judged by its values, and length sorts instead of throwing out (2026-12-24)

**Context.** The owner wants a dashboard of the series that are good enough for fine-tuning the foundation model (Chronos-2, plan 19), alone and with context, and to get exactly these out as data. The registry's counts cannot tell: a series from 1960 to 1965 and from 2010 to 2015 looks 55 years long, and the half-hourly weather of ARSO states no period.

**Decision.** One definition, `configs/corpus/v1.yaml`, for the weekly judgement, the page and the export. Every threshold stands there with its reason.

- **Judged from the hourly and daily means**, not from the registry: by the hour what is measured at least hourly, else by the day. Values outside the possible range and readings of a sensor that stands still (48 hours, 45 days) are taken out first.
- **A gap longer than a week (hourly) or a month (daily) ends a stretch;** all stretches above the floor are used. Smaller gaps stay gaps, nothing is filled in: the model takes them as such. The floor is one example, context and horizon: 13 weeks by the hour, a year by the day.
- **Length sorts.** `whole` has enough in training, validation and test; `train` ended before the validation; `short` is the rest. All three are the data set, as one model learns from all series together. The reader can ask for more years.
- **Left out**, each with its reason: too short, mostly gaps, stuck, constant, single samples, numbers of a register, directions (359 and 1 degree are neighbours), copies, licence, meters of single households and of single companies in the project data. So all of SUNSEED is out: the meters of homes, and the loads, which by its description are industrial consumers and nodes calculated along the grid. Copies are found by equal values, also between sources; the one with the open licence stays. Of the fuel prices ten stations for each fuel are taken, as they are much alike.
- **One split by date for all series**, or neighbours and context would tell the test to the training: training to 2023, validation 2024, test from 2025. This differs from plan 19 (2022, 2023, 2024), under which nothing could be trained with weather forecasts as issued, held since 18 January 2023. The price: ARSO's checked daily archive of rivers ends with 2024, so most rivers have no test until the next years are published; 193 of 1,758 daily water series have all three parts, with the split of plan 19 it would be 723. Training to 2024 would leave the rivers without validation too. The page shows all three.
- **Context by rules, not by hand.** Known up to the forecast only: gauges next upstream, other quantities at the place, weather nearby, if they share half of the target's months and are in the set themselves. Known in advance: calendar, day-ahead price, ECMWF's forecasts as issued. Never measured weather or a reanalysis in place of a forecast (D-005). With forecasts there are 11 months to train on, on the coarser grid.
- **Licences.** `open`: may be passed on; the export's default. `inside`: not stated or restricted; shown to those with the grant, exported only when asked for, and then the data and any weights that saw them stay here. Not in the file: not used. What the site keeps behind a grant is never `open`: `gie` and `sensor_community` were, as their terms are free, and stood in the export of those with the grant although the wording is still to be settled; they are `inside` until then, and a test compares the two lists. This is our reading, not legal advice.
- **Decided by the user on 24 December 2026:** the model may learn from the `inside` sources as long as the data and the weights that saw them stay in-house; SUNSEED's meters of homes stay out; its loads of what are probably single companies stay out too.
- **The export** writes what the page lists: values with the END of their hour or day as time, so that nothing is known too early; series with position, height and licence; what stands beside each target; the calendar; the forecasts with their issue time; the split; a data card; SHA-256 of every file. It is kept in `data/corpus/`, which git and the backup leave out, as it can be written again; it stops, and leaves nothing half done, when the API gets slow or less than 50 GB are free.

**Consequences.** First judgement, 24 December 2026: 5,051 series with 118 million values, 4,111 of them open with 89 million. Hourly 2,141, daily 2,910; 1,932 whole, 1,088 shorter, 2,031 for training only. Many live feeds are days old and will join in spring 2027 by themselves. The archived forecasts of Open-Meteo are files only and non-commercial, and are not used.

**A published set has its own licence** (added the same day). `published` stood as open for all its sets. The traffic in Nova Gorica is CC BY 4.0 by the licence field of its Zenodo record and CC BY-NC 4.0 by its description: the stricter one counts until its author answers. So the file names the licence by set (`published:<set>`), a set that is not named is not used, and this one is `inside`. It stays on the public pages, with credit: both licences allow that. The descriptions of the 13 other Zenodo sets were read on 24 December 2026, and none differs from its field, but for the motorway counters in `uremovic_sparse`, CC BY-SA 4.0 by the text; no series are made of that set.

**The range in the unit of the series** (added the same day). "Outside the possible range" was tested with the range of the quantity, whatever the unit of the series. A series in another unit than its quantity now has the range that its own record states, and none if it states none. Seven measured series change, two sums of the EU's liquid gas come in; they hold six days in 2018 and 2019 with several times the value of the days beside them, as the source gives them.

## D-209: The helper reaches all that the person asking may see, and says which model answers (2026-12-24)

**Context.** The owner asked, as admin, in what range the measured dew points are now, with a picture, and then to use all possible data. Both times the helper said that it could only use public data. The searches around a place, the ranking, the pairs and the events looked only as nobody would. The owner wants it to reach all data in the system, and to say which model it uses.

**Decision.**
- **Every tool searches with the rights of the person**, by the same `Access` as the pages: series of every kind (measured, readings, derived, statistic, satellite, model, metadata, and forecasts with the time of their issue), places, rankings, pairs and events. "None is open to you" is said only when that is so for this person. The helper never says that it uses only public data; words that do go back to the model.
- **The consent of D-205 stays as it is: no value that is not public leaves.** The model gets the name of the source, what is measured and which results there are. It now writes the whole answer with place holders, also for the names of places (`{r1.place}`), and our server puts them in. Before, our server threw its words away.
- **What it cannot know it may not say.** "Rose" or "above" beside a closed result is refused. A number of its own is never compared with a closed value, so that no reply of ours tells whether a guess was right.
- **One closed value closes the result.** In a ranking or distribution with one closed place the model learns neither the values, the names, the order nor how many there are; the numbers of series in it are new ones. The person sees all of it.
- **A closed place has a made-up number.** If the words of a search fit its name, the model learns that there is such a place and what is measured there, not its name. What lies around it is closed too, and no distance is told, as both would tell where it is. Where such a place is within 25 km of a public one, a search in a smaller circle is made for 25 km, and the answer says so. Of a river the model learns that closed series are on it or within 25 km of it; of events in a municipality it gets the closed types of the whole country, also those with none there. So it gets no name, position or distance of a closed place; roughly the area can become known.
- **A distribution** of the newest values of all places, or of those at a chosen time: range, quarters, number, histogram, in one call.
- **The model is named** in the panel and in the answer to who answers, from the setting and never typed in.

**Consequences.** An answer that holds closed values is not repeated to the model with the next question, as before. A source for admins only stays left out for admins too (D-202). Still to come: alerts, missing data and its reasons, registers of objects, results of scenarios, the accuracy of our forecasts, jobs, and dashboards that are not public.

## D-210: Impossible temperatures and dead humidity sensors of road weather stations (2026-12-24)

**Context.** Some road weather stations of NAP send an air temperature or a dew point that cannot be, and some a relative humidity of 0 % and nothing else. The feed does not mark such readings. They stood on the pages as the newest value, with an open alert beside them.

**Decision.**

- **Two rules, kept apart**, by the owner's decision of 24 December 2026: 0 % for a while can happen and is not to be hidden.
- **Impossible:** an air temperature outside -50 to 50 °C, a dew point outside -60 to 35 °C, the ranges the alerts use. Each reading is judged by itself.
- **Dead humidity:** exactly 0 % at every reading for seven days. Stations that had other readings before and after have been at 0 % for some days, so a week keeps clear of them. The first other reading is valid at once and the count begins again. A silence of more than a day, of the station or of us, does not count and does not end the spell.
- **Marked `invalid` in the raw tables, never dropped or changed.** A mark set only in the database would be lost when the table of the day is loaded again.
- The poller marks from the day the week is full. The command `python -m soca_fm.ingest._nap_checks` marks the whole spell in the stored tables, from its first reading.

**Alternatives.** Marking single values by hand; hiding every 0 %; a limit just above 0 %, which would hide true dry spells.

**Consequences.** A sensor that dies is seen after a week, not at once. A station that goes back and forth between 0 % and other readings is not judged. A dew point that a station works out from a wrong humidity stays, as long as it lies within its range.

## D-208: EIMV's stations, live, with a login only (2026-12-24)

**Context.** The Elektroinštitut Milan Vidmar (EIMV) measures the air for power plants, cities and factories and shows the hourly values at okolje.info: ten stations round the Šoštanj power plant, two in Ljubljana, and one each in Celje, Medvode, Kidričevo and near Brestanica. At fifteen of them there is weather too. The Paka at Šoštanj has temperature, level, turbidity and pH. We have none of these live from another source.

**The terms**, at https://www.okolje.info/index.php/o-nas/ostalo/pravno-pojasnilo, read on 24 December 2026: the documents "se lahko uporabljajo izključno v nekomercialne namene" (may be used for non-commercial purposes only). They are not to be changed, copied or passed on for commercial purposes without written permission, and copies keep the notice of copyright. Nothing in them forbids reading by a program or a copy of the database, and robots.txt leaves the address open.

**Decision.**

- **Restricted**, places too: with a login only. EIMV has not been asked yet; a letter is ready for the owner to send. If it says no, the job is stopped and the source removed.
- **As few requests as the site allows:** one table of one station and day for each. Air and water every hour, weather every three hours, the day before once more in the morning: about 540 a day, a second apart, after minute 27. There is no ETag.
- **A refusal stops the job for 24 hours**, also over a restart. There is no other way round.
- **Raw values**, not validated. No alert rests on them: the rules for hazards take official sources only.
- **An hour is counted by its row, and ends at that hour of UTC+1**, in summer too. Compared with the same stations in `eea_aq` in 2010, 2012 and 2026, also on the days when the clocks change.
- **The Paka is the river**, though the page speaks of cooling water: over 117 hours the level goes with ARSO's gauge at Šoštanj (0.98) and so does the temperature (0.96). The level has a zero point of its own, so the two are not joined. Turbidity is in %, a quantity of its own, as it cannot be turned into NTU.
- **Seven new quantities**: nitrogen monoxide, PM1, toluene, two xylenes, ethylbenzene and turbidity in %.

**The same twice?** ARSO's stations, which the site shows as well, are not taken. None of EIMV's stations is live in `arso_live` or `eea_aq`. Older values of some are in `eea_aq` (Zavodnje, Velenje), so whoever counts stations over the years must not count these twice.

**History, a plan only.** The site answers for days back to 2010 at least. One table a day and station makes about 90,000 requests for air and water and 80,000 for weather, some 0.2 GB compressed. At one in two seconds that is two and four days without a break; it would go slowly, from sentinel only, and after EIMV has answered.

**A closed station stays beside the public one** (added the same day). EIMV's Velenje and the EEA's station there have one name and one spot, so the registry made them one place and closed it for visitors. Places that differ in the class they state are now never merged by a rule; only a row in `overrides.csv` can do it.

**Consequences.** Places come from EIMV's own reports, to a metre. Medvode, Kidričevo and the Paka have none yet and are not on the map.

## D-211: Noise and dust in the port of Koper, live, with a login only (2026-12-24)

**Context.** Luka Koper shows the last values of its instruments at zivetispristaniscem.si: noise at three meters, dust, and the sea. We had no live noise at all. On 24 December 2026 the noise moved in each of three looks (04:15, 04:41 and 06:10 local time), the dust from 4:14 to 5:15 and 6:17.

**The terms.** None were found on the site on that day, only "© 2026 Luka Koper d.d."; robots.txt closes only the administration.

**Decision.**

- **Restricted**, places too: with a login only. The port has not been asked yet; a letter is ready for the owner to send. If it says no, the job is stopped and the source removed.
- **One page every 15 minutes**, 96 requests and about 2.4 MB a day. After a refusal nothing is asked for 24 hours, also over a restart; EIMV's job now shares that code.
- **The sea is kept raw only.** In looks some minutes apart the current changed while its block kept the same time. Until it is clear which moment a value belongs to, no series is made of it. The raw answers have it from the first day, with the time of the fetch.
- **Each value has the time of its own block.** So an old value never looks new; read twice, it is one value, and the last reading counts.
- **Noise is not compared with limit values and raises no alert.** The meters stand inside the port, and the page says that the values are informative and do not show the noise at the first houses. The averaging time is not stated.
- **Dust is a quantity of its own, not PM10**, as the page does not say which particles are meant. No alert rests on it: the value changes abruptly, and why is not known.
- **No positions**: none are published, so the instruments are not on the map.

**Consequences.** There is no history: our archive starts with the job. A unit that is not known is an error in the log, and the value is left out.

**Added on 28 December 2026: less than the instrument can tell.** In clean air the page says "<" and a number. Until now that was left out as text, so the clean hours were missing and the means came out too high. It is stored as D-199 says: the number with the flag `below_detection`, never 0, and drawn as a limit. The means of an hour or a day have the limit mixed in, so they are still a little too high. Any other text is left out and logged as before. What was left out since 26 December is filled in once from the kept pages (`_port_koper_limits`), without a request.

## D-212: Traffic in Nova Gorica by the hour, to 20 December 2026, with a login only (2026-12-24)

**Context.** We hold the counts of 26 Telraam counters in Nova Gorica by 15 minutes, May 2025 to 1 April 2026, from Zenodo. The page of the same project (EnCLOD) gives the hours of 24 of them to 20 December 2026. On that day GitHub switched off the job that renews the page, as nothing had changed in its repository for 60 days.

**Decision.**

- **A source of its own, `nova_gorica_traffic`, restricted.** The page says "Open data" and names no licence. The author is to be asked; a letter is ready for the owner to send.
- **All hours are taken, also those we hold by the quarter.** The two are not joined: one counts by the quarter and is public, the other by the hour and is not.
- **Checked against each other** on 24 December 2026, over our public API: five counters, four kinds, 19 October to 1 November 2025, with the change of the clock in it. Each of the 6,648 hourly counts that have all four quarters is their sum (to 0.6 of a count, for rounding). A shift of one hour or a label at the end fits 60 % at best. So the hours are UTC and named by their beginning.
- **In the dark there are no kinds.** The camera counts whatever passes as one number, and cars, bicycles and people are then too low, often 0. That number is a series of its own, and the other counts of such an hour have the flag `dark`.
- **One place for a counter.** It stays public, as the published set has it; the hourly series at it need a login. The one counter that only the new source has is closed.
- **Only the street is kept**, not the house number that the page gives: a counter may hang in the window of somebody's home.
- **Read once, by hand.** No job: nothing new comes. If the page is renewed again, a job can be added.

**Consequences.** The training data may use the source in-house. There the months that both have stand twice, in sums of an hour and in means of its quarters; the rule for copies does not see it, as it compares equal values.

## D-213: Air in Maribor, NLZOH's stations Tezno and Pohorje, live, with a login only (2026-12-24)

**Context.** The city of Maribor shows the hourly air of five stations on its map "Maribor - okolje in zdravje". Three are ARSO's, which we have. Tezno (PM10, PM2.5, PM1, ozone, nitrogen dioxide and oxides, temperature) and Pohorje (ozone) are of the National Laboratory of Health, Environment and Food (NLZOH), and we had neither. The map's data service answers without a key. Between two looks on 24 December 2026, at 07:54 and 08:12 UTC, all eight series advanced by an hour.

**Decision.**

- **Restricted**, places too. The page of the legal notice is empty, the map says only that the values are informative and not finally confirmed. A letter is ready for the owner to send; if the answer is no, the job is stopped and the source removed.
- **The time is local time, end of the hour**, though the service writes it as UTC. Ozone at Vrbanski plato, ARSO's station on the same map, equals `eea_aq` in every hour of two weeks in July and two in December 2025, moved by two hours and by one. For Tezno it is shown by its correlation with that station only.
- **One hour a year is left out:** in October the service has one value for the two hours named 2:00.
- **Every value is preliminary**, those of past years too.
- **Requests:** two an hour, eight more once a day for what came late. A refusal stops everything for 24 hours.
- **History once**, about 110 requests, ten seconds apart, from sentinel, after the live part has run for some hours. The main quantities come first. It stops at a refusal, a fault or a slow answer, and goes on later without asking for anything twice. The raw answers are kept and backed up.
- **ARSO's weather station "Maribor - Tezno"**, whose series end in 1962, is another place 2.6 km away; the two are not joined.

**Not taken:** the map's noise (computed, by district), groundwater and soil (samples), and the wells for drinking water.

## D-214: A source that is not public never changes what a public place shows (2026-12-24)

**Context.** The hourly counts of Nova Gorica (D-212) have the counters of the published set, by the same code. Of two descriptions of one code the registry took the one with the better position or name, whoever gave it. So three public counters got the words of a source that needs a login: "Solkanska obvoznica" became "Vojkova cesta", and two names were spelled in another way.

**Decision.** Of a place that everybody sees, the name, position, height and attributes are those of public sources, whichever came first.

- **What only a closed source knows of such a place is not taken**, not even a position where the public one has none. Its series stand at the place with their own class.
- **A public place that only closed sources describe** follows them as before, so that a fuel station can still get its new name. That holds only for a run of the registry with all sources, and not where the database knows a public source or a register. On 24 December 2026 there are 2,883 such places, mostly traffic counters and fuel stations.
- **A place that begins with a closed source** is closed. When a public source comes, the place becomes public with the public words alone.
- **Joined by hand** to a public place, a closed one is listed there by its code, without its name.
- What everybody knows (countries, regions, municipalities, settlements) is not affected, nor are places that state their class themselves (D-195), nor the outlines and names of registers.

**What it changes:** of 11,367 public places three get another name, and none loses a position, a height or an attribute (counted on 24 December 2026, before the deploy). If a source ever brings many positions that only it knows, they can be kept in a table of their own for those with the right.

**What was wrong before is restored by the next run of the registry**, with the titles of alerts, where a public source describes the place. The two pages disagree about the street of counter 9000009352; the public one stands, and the author is to be asked.

## D-215: Wrong hours in the load of Energy-Charts are marked, not changed, and two pages leave them out (2026-12-24)

**Context.** `ec:si:public_power:load` is wrong in single hours. One such evening had led to a wrong sentence on the page of the network charge (D-191). The store holds exactly what the source sent.

**Decision.**

- **A list of 39 hours** from 2015 to 2026 (`ODD_HOURS` in `ingest/energy_charts.py`), found by comparison with other sources, each looked at by a person. The connector marks load, residual load and the renewables' share of load in these hours `suspect`.
- **Marked, not `invalid`.** The pages of the series show what the source says, and the means keep the values.
- **Whoever calculates with load asks for the mark.** The pages "network-charge" and "sun-price" leave the hours out and say how many. Loads below 450 MW are still left out too, for an error that nobody has marked yet.
- **Not in the list:** 1 and 2 December 2019 at 22 h, where the sources do not agree with each other, and the first days of September 2025, when the source began to count more solar plants (D-156): a step, no error.
- **No automatic mark.** A rule on the series alone found fewer than half of these hours, as some errors last several hours. The comparison is repeated once a month by hand, and new hours come into the list after a look.

**What it changed.** Network charge, of the 100 highest hours of what the grid brings in, those in block 1 (rules of 2024): 2019 from 92 to 96, 2020 and 2023 from 97 to 98, the other years as before. Sun price: 92 MW less import for 100 MW more sun, before 93; the evening rise is the same.

**Consequences.** Files on disk get the mark with `mark_stored`, without a request, and are then loaded again; no value changes.

## D-216: The newest quarter of an hour of ELES is judged, and used, only when the next one is there (2026-12-24)

**Context.** In its first two days the rule `jump_load` (D-130) opened 146 warnings and `jump_power_source` 9 alarms. ELES publishes the newest quarter of an hour before it is complete and corrects it with a later one, too low or too high at first. An alert keeps the value it fired on: 137 of the 146 warnings did, and in all 137 the value stored now differs from it by more than half of the step. The four years on which the rule was tried hold the corrected values only, so the trial could not show it.

**Decision.**

- **A setting of the rule, not of the source:** `later`, a new column of `rules.csv` (a key of `rule.params`, no migration). A jump is judged when so many later values of the series are there. It is 1 for both jump rules and empty for all others.
- **The alert says when it was.** It opens at the time of the value, as before, but is seen a quarter of an hour later or more; so the text names the time.
- **"value corrected".** When the value an alert opened at shows no jump any more, the alert ends with this as `closed_reason` in its evidence, not with "cleared". So one can count how often a source corrects itself. Alerts that ended before stay as they are.
- **The forecasts leave the newest quarter out too** (`unfinished` in `forecast/targets.yaml`), in live runs; in back-tests the publication lag of three hours does it. An hour needs three of its quarters, so the unfinished one was in a run only when it was the third or fourth.

**What it does to a forecast.** Of the 16 live runs of the group `power` kept since 21 December, 6 used an hour with the newest quarter in it; in 5 of them the hour was right within 1 %, in one it was wrong by 11 % of the mean load. Made again, that forecast is wrong by 5.6 % of the mean load over the first six hours, by 1.9 % without the quarter. Over the five runs that can be compared, leaving it out was no worse than knowing the right value. This is few; it shows that nothing is lost, not how much is won.

**Tried on the past.** On the values as they are now, neither the old nor the new form of the rules opens anything in those two days: no jump was real. In the files of the 23 series since January 2023 both forms find the same 59 jumps, 9 of them in the consumption series that `jump_load` watches, the rest in production. The replay cannot show how many false alerts go, as the store keeps only the corrected values. The alerts tell: 116 of the 146 warnings and 7 of the 9 alarms ended at the very value they had opened at.

**Not touched.** The page of the power grid leaves the newest quarter out already (D-176). The page of missing data counts whether a value is there, not which. The situation board shows no electricity. The page of a series shows what the source says, the newest value included.

**Price.** A true jump is told a quarter of an hour later, or with the next delivery. When a source sends wrong values for several quarters in a row, the alarm still comes, as it should.

## D-217: Weather reports of four airports every half hour, at the places of ARSO's stations (2026-12-24)

**Context.** The owner wants more measurements of sensors in Slovenia. The airports Ljubljana, Maribor, Portorož and Cerklje report their weather every half hour (METAR). Two US sites pass the reports on without a key. New for us are the cover and the base of clouds; the rest is a second reading beside ARSO's.

**Decision.**

- **Live** from the Aviation Weather Center of the US weather service: one request for the four airports, twice an hour, for the hours since the last good answer. **Past years** from the Iowa Environmental Mesonet: one request a year, once, by hand: 54 from 1973 on. The 21 years before are decided later, as samples of 1955 and 1965 had almost nothing. A refusal stops both for 24 hours.
- **With a login only, for now.** Both sites say that what they show is in the public domain, but neither says anything of reports that come from other countries. Making it public is one word in `registry/sources.py`.
- **The reports belong to the place of ARSO's live station at the same airport**, by its code. No new points on the map, and no name or position changes.
- **Limits stay limits:** "9999" and CAVOK are kept as 10 km with the flag `above_range`.
- **Cloud cover** takes the middle of the step of the thickest layer: FEW 19 %, SCT 44 %, BKN 75 %, OVC 100 %, SKC and CLR 0 %. CAVOK, NSC and NCD give no value, as they do not say how much cloud there is.
- **Base of clouds** is a new quantity, `cloud_base_height`, in metres above the airport. No cloud, no value.
- **Weather codes** (fog, rain, snow) stay in the raw files: the pages show numbers only.

**Price.** Clear hours are often missing in the cloud cover, and foggy ones too: in fog a report gives the vertical visibility (VV) and no layer, and no 100 % is made of it. So its mean is not reliable; the source's text says so. Temperatures are whole degrees. Reports from before about 2000 were written by Iowa from climate archives, with pressure and wind rounded once more. **Their visibility** is in whole miles, so 10 km comes as 6 miles, like 9 km: from 6 miles on it is stored as "10 km or more", where the original reports end too (corrected on 2026-12-25).

**Pressure (checked on 48 hours of reports).** The airports report QNH: the pressure at the station brought down to sea level for a standard atmosphere, in whole hPa. ARSO's `msl` uses the measured temperature. QNH worked out from ARSO's pressure at the station gives the whole number of the report in 86 to 95 % of the cases at all four airports, rounded down and with a height within 3 m of the one that ARSO's own values imply. In cold weather QNH is below ARSO's (0.2 to 2 hPa on average on these days, more the higher the airport), in hot weather above it. The four series say so in a sentence and are left out of comparisons of places (`registry/doubtful.py`): there they would stand beside ARSO's pressure at the height of the station, which has the same quantity.

## D-218: Tezno's temperature and dust get a sentence, its wrong nitrogen oxides a mark (2026-12-24)

**Context.** Tezno in Maribor (`maribor_air`, D-213) showed summer temperatures that no other station had. Its hours since October 2020 were compared with ARSO's stations at Vrbanski plato, at the airport and at Titova.

**Found.**

- **Temperature.** Until January 2026 right by night, and at midday in summer about 4 to 5 °C too warm on sunny days. From 29 January 2026 also too warm by night, by several degrees, and more from October on. The cause is not known.
- **PM10.** Since 29 January 2026 higher than before in comparison with both stations. By how much is open: of ARSO's hours, only ten days of the time before are in the store.
- **Nitrogen dioxide and oxides.** From 6 September to 4 October 2022 two to four times the street with the most traffic, from 27 May to 19 August 2024 near zero.
- **Ozone** has no step on that day; nothing is done.

**Decision.**

- **A sentence at the series** of the temperature and of PM10, on their pages and below the answers of the helper. No value is changed or marked: no stretch of the temperature is good enough to be told from the rest hour by hour.
- **The temperature is not compared with other places** (`registry/doubtful.py`): it is not in the map and list of newest values, nor in the helper's rankings and distributions. The temperature field and the rules on neighbours never used it.
- **All four series are out of the training data** (`doubtful_keys`). For nitrogen dioxide and oxides that also loses their good years: twelve weeks near zero would teach something worse.
- **The two spans of nitrogen dioxide and oxides are `suspect`**, in the connector and in the files, as in D-215. The web does not show the mark, so a sentence at both series names the periods. Three of their four ends are gaps of several days in the data. The fourth, in May 2024, is a gap of a day and a half; the values had been sinking for two weeks before it.

**Consequences.** The hourly and daily means still hold the marked hours of nitrogen dioxide and oxides, as with D-215.

## D-219: Series from satellites in the training data: by the week, marked, and exported only when asked for (2026-12-24)

**Context.** The owner missed the satellites in the data set of D-207: there are long series, from 1982 and 1984 on. D-207 judged measured series only, and by the day most satellites would fail, as clouds hide the ground for weeks.

**Decision.** The same judgement, split and licences as in D-207, with these differences. All numbers stand in `configs/corpus/v1.yaml` with their reasons.

- **By the week, Monday to Sunday:** the mean of the passes with a clear view. A stretch needs 156 weeks (two yearly cycles to learn from and one to forecast) and a value in every third week: the pictures of MODIS that sum up 16 days give 0.44 at best, Landsat 0.37. A gap ends a stretch after 13 weeks, a cloudy winter. With 8 weeks and half of the weeks filled, 266 of the 442 patches of Landsat would stay, now 422 do. Nothing is filled in.
- **A value that sums up several days counts in the week in which they end.** The sources name the first day; taken by it, a value would tell of days that are still to come. When the producer published it is not in the data.
- **Their own mark.** `origin` is `satellite` or `measured`. The page never adds the two up, and no file holds a satellite unless it is asked for. What stands beside a series of a satellite is another one at the same place, never beside a measured series.
- **Left out by its kind:** evaporation and growth of plants (ET, PET, GPP), as a model computes them with the weather of a reanalysis; this rests on general knowledge of the products until NASA's text has been read. Counts of pixels. Spread and percentiles beside a mean. The radar of `gee`, where one series mixes orbits. NDWI, which is NDVI upside down (-0.96 at the same patch).
- **Left out as much alike.** Radar: one orbit for each patch and polarisation, the fullest, or 4,567 series would drown the rest. Series of places that move together once the season is taken out: 4 of 78 points at sea (0.98), 2 of 12 regions for ozone (0.99), 3 for aerosol (0.95), 3 for CO (0.92). The limits are a judgement.
- **Radar below -35 dB** is the edge of a scene, not the ground: hardly a value lies between -35 and -45, thousands below, over forest as over water. No series falls out for it.
- **All are `inside`.** `eo_sites` and `gee` came through a non-commercial project of Earth Engine. For `cdse_stats` the Sentinel data are free, but the portal's terms do not say whether numbers it computes are its "other content", which is for non-commercial use. `cmems` allows any use with credit, but whoever uses it must keep records of the use and pass that duty on; four series are not worth that. `modis_ornl` holds one series, and only a filler number in it.

**Consequences.** Read-only run on 24 December 2026, about two minutes: 3,760 of 8,251 series with 1.85 million values. By source: `eo_sites` 3,496, `gee` 248, `cdse_stats` 12, `cmems` 4. 3,681 have enough in training, validation and test.

**Known limits.** The series of Landsat join four satellites. The temperature of the sea is an analysis in which the producer filled cloudy days. SO2 has no value for about 15 weeks each winter and is out.

**Also here:** cloud cover and base of clouds of `airport_reports` are out of the set as `doubtful`. A clear hour has no value there, and often one in fog neither (D-217), so what is missing is not missing by chance.

## D-220: Stations of twelve towns and places, live, with a login only (2026-12-24)

**Context.** Thirteen customers of the company Alfa Proxima, most of them municipalities, have small stations on lamp posts and houses. The platform SensWare shows them to any visitor: dust, weather and noise as hourly, 15-minute or daily values. We had no dust measurements in most of these places and hardly any noise. Between two looks on 24 December 2026, at 12:19 and 13:12 UTC, the newest hour went from 12:00 to 13:00 local time.

**Decision.**

- **Restricted**, places too. Neither the platform nor the company's site states terms, and the company sells access to its data. Only what the page shows to any visitor is read; no login, no other periods. A letter is ready for the owner to send; if the answer is no, the job is stopped and the source removed.
- **Indicative, and the note says so:** low-cost sensors, not the official network.
- **What is shown rests on a first look, not on a settled result.** Two days in December 2026 were compared with ARSO's nearest stations. Dust went well with a station of ARSO close by, but was far too low at the bus station of Škofja Loka. Nitrogen dioxide and ozone did not go with ARSO at all. Temperature went well at twelve stations in Kranj, and was too warm at others or had nothing near to compare with.
- **Shown:** dust, noise, wind, precipitation rate, pressure; temperature and humidity at those twelve. **Raw files only:** nitrogen dioxide, ozone, the other temperatures and humidities, dust at that bus station. The platform's own index of air quality is not shown, as it rests on those gases.
- **The time is the beginning of the hour, in local time.** Seen in winter only. The hour that comes twice in October is left out, and the one that does not exist in March too.
- **Requests:** one for each of 43 stations every three hours, 20 seconds apart. A refusal stops everything for 24 hours.
- **Stopped stations** stay in the list: Mojstrana and Dovje went silent on 23 and 24 December, and their last values are stored. No rule raises an alert for silence of this source.

**Not taken:** the station Jezerska cesta in Kranj, which counts single vehicles with their speeds and showed no values, and a demonstration station in Ljubljana.

**Known limits.** The comparison should be made again after some weeks. After 28 March 2027 it has to be seen whether the platform's clock changes to summer time. Dust of these stations also counts as a neighbour in the rule `neighbour_pm`, and is judged by it.

**Added on 26 December 2026:** temperature and humidity of Idrija are shown too. ARSO's station is 1 km away. In both looks, of 24 and 26 December, about two days each, the mean temperature differed from ARSO's by about 0.1 °C and the humidity by less than 1 %, and both went along with it. Other stations wait for a look in January 2027: their nearest station of ARSO is farther away.

## D-221: Amateur stations of the Soča valley, live, with a login only (2026-12-24)

**Context.** The owners of twelve amateur weather stations in the Soča valley and Goriška show them together as "Vreme v Posočju". We compared their places with our own live stations. Nine add something: we had no weather station within 8 km of Veternik, no wind near Kobarid and Dolenja Trebuša, and no soil or dust measurements near Tolmin. Between two looks on 24 December 2026, at 18:09 and 18:14 UTC, the time of every station moved on.

**Decision.**

- **Restricted**, places too. www.vremetolmin.si allows further use when it is named as the source, which holds for Tolmin and Veternik. The other stations are of other owners or on another host, and their pages say only that the data are unofficial. The overview is on tolmin.zevs.si, but it is signed by vremetolmin.si; the society ZEVS, whose forum refuses Claude, is named as a supporter only, and we ask nothing of its other hosts. robots.txt of www.vremetolmin.si closes some folders, which we do not read; the two other sites have none.
- **Three addresses:** the overview of all stations every 10 minutes, and two texts of Tolmin once an hour. A refusal stops everything for 24 hours.
- **What is shown rests on a first look, not on a settled result:** one or two days in December 2026 beside ARSO's nearest stations. Temperature and humidity went along with them as far as heights allow. Air pressure went well with ARSO's at Bovec, but Dolenja Trebuša was about 5 hPa too low: raw files only.
- **Air pressure in two variables,** as some stations reduce it to sea level and others do not.
- **Rain as what fell between two readings,** since the site gives the sum since midnight. So the amounts can be added up. What falls between the last reading of a day and midnight is lost.
- **Wind of Tolmin** from the tower of the fire station, as the owner calls the place of the other wind meter not representative.
- **Soil moisture as a share** of the sensor's own scale (soil wetness), as it is no share of the volume.

**Not taken:** Bovec, Solkan and Nova Gorica, where ARSO measures close by; radioactivity, lightning, indoor values.

**Known limits.** The comparison should be made again after some weeks. After 28 March 2027 it has to be seen whether all clocks change to summer time. The dust of Tolmin has no station near to compare with.

**Added the same day: Tolmin by day since February 2015.** The site keeps a monthly report of the station with a line for each day, in a folder that robots.txt leaves open. We take the mean, highest and lowest temperature and the rain, as series of their own: they are values of a day, not of 10 minutes. The day is the local calendar day, as a comparison with the half-hourly rain of ARSO at Tolmin-Volče showed (July 2023, November 2026). Months of 2016 and 2020 were compared with ARSO's daily values around. January 2015 is left out, because the station then showed heavy rain on a day that was dry at seven stations of ARSO around. The wind of the reports is not used, for the reason above. About 140 reports are asked for once, at least 20 seconds apart, and then one a month.

**Added on 28 December 2026: the owner's answer.**

- **Allowed:** the use of the data of Tolmin, Veternik, Dolenja Trebuša and Vodil vrh. For Kobarid, Srpenica, Čadrg and Šentviška Gora there is no answer yet; collecting goes on. Whether anything may be shown in public was not answered, so all stay restricted.
- **We leave Ponikve out of analyses.** This is our own choice: we do not know how it is set up, and its rain sensor is of a kind whose sums can differ from those of a usual rain gauge. All seven series are out of the maps and lists of newest values, of the helper's comparisons (`registry/doubtful.py`) and of the training data. Its pages say why; the values stay, and nothing is deleted.
- **ARSO before the amateur station:** in the training data `posocje` stands beside a target only after all other sources within reach (`beside_last`), however near it is. The daily rain of Tolmin was chosen for seven series of ARSO by distance alone.

**Rain that falls back.** When the sum since midnight falls within the day and comes back, it adds nothing. A lower sum is taken as a new beginning only after half an hour.

## D-222: Amateur stations of the Slovenia Weather Network, live, with a login only (2026-12-24)

**Context.** Owners of amateur weather stations across Slovenia show them together at sloveniaweather.net. We compared their places with our own live stations. Twelve add something, mostly wind and air pressure where ARSO measures neither near by, and weather at Rakitna, Morsko and Senovo, where our nearest weather station is 10 km away or more. In looks on 24 December 2026 in the morning and at 19:13 and 19:20 UTC, the time of every one of the eleven that were there in the morning moved on, and so did that of Krčevina between the two evening looks.

**Decision.**

- **Restricted**, places too. The network states no terms of use. Its pages were read to the end, and robots.txt leaves the page open.
- **One address:** the home page with the table of all stations, every 10 minutes. The site renews it every 5. A refusal stops everything for 24 hours.
- **What is shown rests on a first look, not on a settled result:** two moments of one day beside ARSO's nearest stations. Air pressure is shown at eight stations that were within 2 hPa. At Loka pri Mengšu, Stanežiče and Okroglo it was 3 to 5 hPa off, and at Dobrava about 2: raw files only.
- **The time of day comes without a date.** A reading gets the last such moment, is dropped when older than two hours, and keeps its first time as long as it stays on the page.
- **Frozen values are not stored** beyond three hours. The page showed the same values of Vojsko in the morning and in the evening, each time with a new time.
- **Rain as what fell between two readings,** by the same rule as in D-221. A sum that midnight does not change adds nothing.
- **Žiri stands in the middle of the town,** as the network's map puts the station on a mountain 13 km away.

**Not taken:** Tolmin (D-221 has it), Vojsko, Bezina pri Konjicah (1.6 km from ARSO's station, near Dobrava), the fire index. Slatina, Planina pri Cerknem and Cven were silent; they can be added when they come back.

**Known limits.** The comparison should be made again after some weeks. That the sum of rain is counted since midnight has to be seen on the first wet days. After 28 March 2027 it has to be seen whether the clocks change to summer time. There is no history: the network keeps none.

## D-223: Weather across the Italian border, from the source of the rivers (2026-12-24)

**Context.** `pc_fvg` reads the river and sea gauges of Friuli Venezia Giulia's civil protection. The same service has rain, temperature, wind, radiation, snow and soil at about a hundred stations within 20 km of our border, on the Soča, the Nadiža, the Karst and round Tarvisio. The weather there reaches our rivers, and we have no public measurements of soil moisture near.

**Decision.**

- **Same source, a feed of its own** (`weather`), public under CC BY 4.0. A station that is a river's gauge too stays one place.
- **97 stations within 20 km,** each quantity only where no public station of ours has it within 3 km. The list is fixed in the code, as of 24 December 2026; 479 series. A mobile experimental station is left out: it has no lasting place, and gave 270 W/m² of sun at night.
- **Once an hour, two hours back,** 14 requests at least 6 seconds apart. The terms forbid bulk downloads and ask automatic tools to avoid extremely frequent access. So there is no history. The requests for the rivers stay as they were.
- **Rain is the sensor "P",** which the provider shows on a station's page. "RR" is hidden there, has no description, and the provider's hourly sum follows it. On 20 December it was 7 to 10 % higher at six of the seven stations with much rain, and 7 % lower at one. A value is what fell in the 15 minutes before its time: the provider's hourly sums end the same way.
- **Wind is "Vv",** the speed as the provider shows it, not the vector mean.
- **Air pressure at the station's height,** as the provider gives it.
- **Soil moisture as a fraction of the volume.** The sensor at 40 cm of Tribil inferiore is left out: 0 to 1 % between 14 % above and 29 % below.

**First look at quality,** one wet day beside ARSO's nearest stations. At Fusine (2 km from Rateče) the day's rain was within 10 %, and temperature 0.5 °C lower. At Muggia temperature was 0.5 °C lower than at Koper. At other stations ARSO's day in our archive was too thin to judge.

**Known limits.** Values are not validated. The provider does not say how a value of temperature or humidity is made; at part of the stations it is a mean of fifteen readings. Some altitudes are given as 0 and left out. The comparison should be made again after some weeks.

## D-225: Soil moisture and temperature at Vasszentmihály, Hungary, live, with a login only (2026-12-25)

**Context.** Near the Slovenian border in the north-east we have no live measurements in the soil. The drought network of the Hungarian water directorate (OVF, aszalymonitoring.vizugy.hu) measures soil moisture and soil temperature at six depths. Of its 137 stations one, Vasszentmihály, is within 20 km of Slovenia (14 km). The next are about 25 and 30 km away.

**The terms say two things.** The page of the terms (https://aszalymonitoring.vizugy.hu/index.php?view=usercond), read to the end on 25 December 2026:

- For: "A honlapon elérhető és onnan letöltött meteorológiai mérési adatok, illetve számított értékek korlátozás nélkül, a forrás […] feltüntetése mellett szabadon, ingyenesen felhasználhatók" (the measurements may be used freely, without restriction and free of charge, with the source named), and "A Weboldalon és az Alkalmazásban közzétett mérési adatok regisztráció nélkül felhasználhatóak" (the published measurements may be used without registration). The description of the API (makings/api.docx) says that the data are available to anyone free of charge and without any restriction.
- Against: "A Weboldalt és az Alkalmazást kizárólag nem kereskedelmi, nem kizárólagos, korlátozott személyes használatra biztosítja a Főigazgatóság, és a Főigazgatóság előzetes írásbeli hozzájárulása nélkül semmilyen más célra nem használható" (the site and the app are for non-commercial, limited personal use only, and for no other purpose without prior written consent), and "Ön nem jogosult az Alkalmazásból származó tartalom felhasználására, kivéve, ha arra engedélyt kapott a Főigazgatóságtól" (content from the app may not be used without permission).

**Decision.**

- **We read it so** that the first group holds for the measurements, as the more special one, and the second for the site and the app. This is our reading; OVF has not confirmed it. A letter to OVF is prepared. If OVF objects, the job stops and the source goes.
- **Restricted**, the place too, until OVF answers. Not for sale, source named.
- **Twelve quantities at one station:** moisture and temperature at 10, 20, 30, 45, 60 and 75 cm. Air temperature, humidity and rain are left out, as GeoSphere's station of Güssing has them 12 km away, and so are computed values (drought index, water deficit).
- **Slowly:** the API gives one quantity at a time. At most one request in 15 minutes, so a round takes three hours, and one round every 6 hours, as the station was seen to renew. Only from the day of the newest value that we have. A refusal stops everything for 24 hours. The 15 minutes are what OVF asks for its data service data.vizugy.hu; for this API nothing is stated.
- **Moisture as a fraction of the volume.** The API gives the unit "V/V %".

**Live:** a look at 12:10 UTC on 25 December ended at 07:00 local time, looks from 13:25 UTC on at 13:00. Moisture at 10 cm was asked at both ends, at 12:10 and 15:58 UTC, and had moved on by those six hours.

**First look at quality,** one week of hourly values: no gap, no value out of range. The deeper the sensor, the smoother its temperature. Moisture at 10 cm rose in the hours after rain at Güssing on 25 December; below it hardly changed. Whether it follows a drought has to be seen later.

**Time.** Local time with summer time, as the API's description says. Air temperature of the station went along with that of Güssing one hour after UTC in winter and two in summer, in the days round both clock changes of 2026. The hour that does not exist in March is missing. The one that comes twice in October is there once, without saying which of the two it is: left out. Whether a value is of the moment or the mean of the hour is not stated, and the comparison does not settle it.

**Known limits.** Part of the values is unprocessed, by the provider's own words. No other soil station is near enough to compare with. No history yet: the API has values of March 2026 and none of 2015 to 2018; where between them the station begins is not known. OVF should first answer how much may be asked for.

## D-224: Weather at ten places across the Croatian border, live (2026-12-25)

**Context.** We have the weather across the Italian and the Austrian border, and none in Croatia. The Croatian weather service DHMZ gives the state of its stations, hour by hour, in one open file (vrijeme.hr/hrvatska_n.xml). It names the file on its page "XML za korisnike", under the Open Licence of the Republic of Croatia.

**Decision.**

- **Public.** The licence allows any use. It asks for the source as DHMZ gives it ("Izvor: DHMZ"), the date of the last update, a link to the data set, and that changes are said. The date is that of the values shown. Neither vrijeme.hr nor meteo.hr has a robots.txt. The special terms of DHMZ for hydrological data are about hidro.dhz.hr, which we do not ask.
- **Ten stations within about 20 km of the border:** Parg, Crni Lug, Bosiljevo, Ogulin, Karlovac, Krapina, Varaždin, Štrigova, Rijeka and Opatija. None of our stations with these quantities stands within 3 km. The airport of Rijeka on Krk is left out.
- **Every half hour, with the ETag.** DHMZ writes the file of an hour several times: at one look it held 63 stations, less than an hour later 73. The same value is stored once; a corrected one replaces it.
- **Local time with summer time.** Old public copies of the file in the Internet Archive say so: the hour 20 was last written at 18:36 UTC on 13 September 2026, and the hour 18 at 16:09 UTC on 26 September 2023; in winter the hour 20 at 19:46 UTC. The hour 2 that comes twice in October is left out.
- **What stands for no value is left out:** `-`, and humidity 0, which Bosiljevo gives all the time. Air pressure with a `*` is that at the station (Parg), as its value says too: 918 hPa when the others had about 1020.
- **Wind direction in degrees,** from the eight directions of the file; none in a calm.

**Live:** on 24 December the file went from the hour 20 to 21 and the values moved; on 25 December it held the hour 20 of that day, written at 19:46 UTC.

**Known limits.** DHMZ does not say whether a value is of the moment or a mean. Positions are given to three decimals, about 100 m. Not yet seen: what the file says as date and hour at midnight. A file that would be more than six hours old is not stored and reported as an error, so a wrong date there cannot give wrong values.

## D-229: Shared bikes of GORENJSKA.BIKE, live, with a login only (2026-12-25)

**Context.** The bikes of Ljubljana, Maribor and the systems of Nomago are here (D-139), those of Gorenjska and Domžale are not. Ten municipalities run one system, GORENJSKA.BIKE, among them Škofja Loka (eKOLOka). It has no open feed that we know of; its public page of stations holds the counts of all stations in one list.

**Decision.**

- **Restricted.** The general terms (22 April 2025), read to the end in Slovenian and English, are about hiring a bike and say nothing on the use of the data. The imprint reserves all rights. The places are closed too. The robots.txt of the site leaves the page open. The operator's own site and app are not used.
- **Counts of stations only.** The page also lists the single bikes at each station. They are dropped before anything is saved, and the page is not kept.
- **All stations of the page but one:** "Za servis CTM" is a workshop.
- **The time is that of our look,** every 15 minutes, as the page gives none. When all counts have been the same for a day, nothing is stored until one changes: a page that stands still would otherwise look like a quiet system.
- **Stations out of order are marked as suspect.** With the status MALFUNCTION most show no bikes and all docks free, which is no count.
- **The same type of place and the same two quantities as the other systems,** so they are seen on the map, on the page of the station and in the catalogue without new code for the web.

**Live:** counts moved at three stations between 20:09 and 20:28 UTC on 25 December 2026.

**Known limits.** No history. In the cold months the operators may take bikes away or close the system. A new station is taken over without a change here.

## D-226: Groundwater of 21 wells across the border Mura, live (2026-12-25)

**Context.** Between Ceršak and Gornja Radgona the Mura is the border, and the gravel plain with its groundwater lies on both sides. We have ARSO's wells on ours. The Hydrographic Service of Styria gives the levels of its wells by the hour through an open interface.

**Decision.**

- **Public.** CC BY 4.0 is stated for the interface and in every record. The attribution is the one the records ask for.
- **21 wells, those within about 5 km of the border Mura.** Of the 80 with values up to about 20 km from Slovenia, the other 59 are left out: they are not beside the border river, so they say less of the groundwater on our side.
- **The whole file every three hours, and only what is new or changed is stored.** The file has the last 36 hours. Many wells bring only every third hour at first, and the hours between about a day later, so asking for the newest value would lose them.
- **Completeness is judged after 36 hours, for each well by itself.** Before that, missing hours are normal.
- **Heights are Austrian** (metres above the Adriatic). They are not brought to one scale with ARSO's, and the note says so.
- **Raw data:** marked as not checked, as with the other two sources of that kind.

**Live:** looks on 25 December at 17:15, 18:23 and 20:44 UTC. By the third, 95 wells of the network had newer values, 14 of our 21 among them, and no value had changed. Six of ours send less often. Untervogau, Bl 38353, had nothing since the morning of 24 December and is kept in case it comes back.

**Open.**

- **Time zone:** the interface names none. The times are read as UTC+1 all year, as Austrian hydrographic services have it, and winter cannot show whether that is right. To be checked after 28 March 2027. Were it summer time, the newest values would lie ahead of us; such are left out and reported.
- **Water temperatures** of the wells and of the Mura are in other files of the interface. Not taken yet: not shown live.
- **History:** none is taken.

## D-230: A battery with solar panels goes by the ratio of the two, and each step is told apart (2026-12-25)

**Context.** The owner wants the page of the battery (D-200) also with a solar plant: 200 kW of panels, 1,500 kWh of battery, 130 EUR/kWh, "to see what works". Nobody mentioned own consumption, so all is sold.

**Decision.** A second job of the package `battery` (`--solar`), a part of its own in `battery_result`, and `GET /battery/solar`. The figures without panels come from the same program as before and did not change by a digit.

- **Only the ratio counts,** kW of panels for each kWh of battery. Eight ratios from 0 to 4 for each duration and connection, 96 cases; between them the straight line. Above 4 the further panels only sell by themselves. One ratio in between (0.35) is reckoned directly each time, and the answer has both numbers (`proof`): 80.72 against 80.41 EUR, 0.4 %.
- **The output of the panels is made from measured radiation,** ARSO's half-hourly archive at the airport of Ljubljana (CC BY 4.0), whole and from the sky. The direct part is turned to a roof of 25 degrees to the south, and 84 % of what an ideal panel gives is kept: our assumptions. It gives 1,250 kWh for a kW. By the same way Maribor has 1,240, Novo mesto 1,258, Murska Sobota 1,319, Bilje 1,381 and Portorož 1,470.
- **The 365 days end with the last that has both prices and radiation.** The archive ends some days back. The live values cannot go on from there: single ten minutes with gaps, and nothing of the sky. The battery alone is reckoned again for the same days, so its figures differ a little from those of `/battery`. A day without one of them is named and left out on all sides.
- **Four steps apart:** panels alone (`panels`), battery alone (ratio 0), both on their own connections (the sum of these), both on one (the case). So what sharing brings is not mixed with having two things.
- **What goes from the panels into the battery pays no network charge** (act on the method for the network charge, article 6, paragraphs 3 and 4). The connection is as large as the larger of the two; the panels stand still below zero.
- **Open, and said so on the page** (`open`): which connection counts for the least agreed power, whether excise and contributions are due on energy from the own panels (not checked), whether article 56.c also holds with a solar plant behind the same connection, and the small cost of the plant's own use.
- **Once in 28 days, and when a rule or the year of the tariffs changes,** at 22:30 with low priority. It takes half an hour, nearly all of it for the agreed power. A run that fails leaves the last results.
- **The least agreed power has its year** (`SMALLEST_FROM`), so that a change of the act is one figure: 15 % in 2026, 20 % in 2027, 25 % from 2028 on (D-200). The cases of the later steps are in `later`, as in `/battery`.

**The money is worked out in the browser, by these rules:**

- The years are those of the panels (25). A battery that ends before is bought again at the same price per kWh, without the connection. What is left of its life at the end is counted at its share of the price.
- In each year the battery holds less (from new again after a replacement) and the panels give less, so the ratio changes with them.
- Income of the panels alone, `solar` × `panels.sold`, goes with `solar_future_income`; the rest of sold less bought with `future_income`.
- Fixed costs are paid once on one connection and twice on two.
- Both measures are shown, the payback and what is left after all years, because they point to different mixes.

**What comes out** with the starting values, 2 hours, directly at the transformer station, rules of 2026:

| | Investment | Payback | Left after 25 years | Rate |
|---|---|---|---|---|
| Panels alone | 170,000 EUR | 11.6 years | 182,000 EUR | 6.8 % |
| Battery alone | 219,000 EUR | 5.8 years | 517,000 EUR | 14.6 % |
| Both, two connections | 389,000 EUR | 7.5 years | 699,000 EUR | 11.1 % |
| Both, one connection | 389,000 EUR | 6.6 years | 851,000 EUR | 13.1 % |

The battery alone pays back soonest; every kW of panels adds to what is left and makes the payback longer. Sharing brings about 5,200 EUR in the first year, and the fixed costs of the second connection.

**Consequences.** One year at one station stands behind it. The panels sold at 96 EUR/MWh on average when the mean price was 151, and 12 % of their energy fell in hours below zero. With more panels in the country noon may become cheaper still: if the panels earn only half of today's income, they do not pay themselves back alone. The price of 850 EUR/kW is an assumption after one undated example.

## D-231: A dust sensor stands apart for 24 hours before the rule on neighbours warns (2026-12-29)

**Context.** `neighbour_pm` (D-069) is meant to find faulty sensors: it warned when one that is not official stood far from the stations near it for three hours in a row. Since 24 December dust is judged at 29 more places (D-220), and warnings came every day. Most began in the evening or at night (54 of 76 in December) and ended by themselves, which fits smoke or traffic near the sensor better than a fault. That is likely, not proven.

**Decision.** 24 hours in a row. A fault stays through the day; smoke and traffic seldom do. The distance (4 robust deviations and 20 µg/m³) and the neighbours are as before.

- **An hour without a value is passed over:** it does not count, and it does not end the row. The same holds for an hour in which fewer than three neighbours have a value. One hour back among the others ends the row.
- **The rule looks back 24 hours and two days more.** So the 24 hours must lie within three days, and values that come up to two days late are still judged.

**The replay** went over all values in the database: one source since October 2020, the others since 1 December 2026, 29 December being the last day.

| Hours in a row | 3 (before) | 6 | 12 | 18 | 24 (now) |
|---|---|---|---|---|---|
| Warnings, source since 2020 | 30 | 9 | 0 | 0 | 0 |
| Warnings, all others in December | 76 | 24 | 9 | 2 | 2 |

- **The known fault is still found.** The sensor of D-119 read about a thousand for weeks, in fog. Its values are marked invalid by now, so neither version sees them any more. With the marks taken away it stood apart in all 571 hours that could be judged, and the rule warns with the 24th.
- **What is lost.** Rows of 12 to 23 hours give no warning any more. There were seven in December, from six sensors; all ended by themselves, and none is a known fault. A sensor that fails for half a day at a time is not found by this rule.
- A fault is told about a day later than before.

## D-232: Oxygen, temperature, pH and redox potential of the Poljanska Sora from local sensors, with a login only (2026-12-30)

**Context.** Of the Poljanska Sora we have ARSO's level, flow and temperature, and some samples a year of its quality. Two local probes at Zminec measure the quality all the time, and a page of their operator shows it.

**Decision.**

- **Restricted.** No licence is stated, and cooperation is in preparation. The page is a trial and is not announced, so its address is a setting of the installation. The repository, the logs of the job and the public pages do not have it.
- **The last 24 hours, every 15 minutes.** The probes measure every 10 minutes, so the newest value alone would lose about a third. The answer of 24 hours has 36 kB, and a missed round loses nothing.
- **History once:** at the start, and after more than 23 hours without a round, the last 30 days, the longest that the page offers for these series. It begins on 10 December 2026. Days are missing: 11 to 14, 15 to 21 and 23 to 30 December. The page counts many more stored values than it gives; only the operator can say what they are.
- **Beside ARSO's gauge, not with it.** The sensors get a place of their own with the position of the gauge Zminec, marked approximate, as their exact place is assumed. ARSO's values, which the page shows too, are not taken from it.
- **Unchecked.** The operator calls them no official assessment. Oxygen and redox potential come in whole numbers, so small changes do not show. How the probes are calibrated, and against which electrode the redox potential is given, is not said.

**Live:** on 30 December the newest reading of both probes moved on by 10 minutes between two looks 8 minutes apart.

**Open.** Licence, exact place, depth and calibration of the probes, and the values missing on the page: questions for the operator. Whether temperature agrees with ARSO's gauge is to be looked at after some weeks.

## D-233: A portal for an organisation is defined in the database, and only its members know of it (2026-12-30)

**Context.** The user asked for an internal portal under `/org/<slug>`: what happens in one municipality and next to it, its forecasts, dashboards, sensors, maps and what-ifs. The code is public, so it says nothing about who has a portal.

**Decision.** The code is general. The title, the municipality and its neighbours, the dashboards, the pages and the emblem are in the table `org`. An admin command writes them from a file outside the repository (`python -m soca_fm.auth org set FILE.json`); the file is the whole definition.

- **Who may open it:** admins and the members of the portal's user group. Everybody else gets the answer of a portal that does not exist, also an operator of ours. A token needs the scope `read:restricted`. Without a group only admins are left.
- **It grants nothing.** Being a member opens the portal, not a source: rights on sources come only from the group's grants, given one by one. A dashboard that the caller may not open is left out of the list, so that its name is not told.
- **`municipality=` on the other endpoints, not `org=`.** Events, alerts, entities, series, latest values, sites of the map, exposure and forecasts take up to 30 municipalities by their ids. These are public, so the answers can be kept in the shared cache, and nothing in them shows that a portal exists. Answers under `/org` are never put in it.
- **What lies in a municipality:** a point in it; an area that reaches more than about 250 m into it, so that a neighbour that only shares the border is left out; an event without a position when it names the municipality or a place in it. An event that had no position gets none.
- **The sensors** (`/org/{slug}/sensors`) are judged by how often each series usually comes and by the usual delay of its feed, both from the counts of the page of missing data. A station is `works`, `partly`, `late`, `silent` or `off`; `off` is what is not expected now: out of season, ended, or read now and then.
- **Alerts of the rules on data:** a member sees those of the own municipality there, because the page is about the issues of the sensors, and only for series the member may see. Those of the neighbours, and all of them elsewhere (`/alerts`), stay with the operators (scope `ops`); `alerts_shown` is false when some are left out.
- **Water sources, treatment plants and reservoirs** are left out of every answer cut to a municipality, for all but admins: such a list would show where a town's water comes from. The other rights on them are as before.
- **The emblem** is an SVG or a PNG up to 256 KB. An SVG with a script, an event attribute, a link to elsewhere, an animation or a document type is refused when it is set. It is served as an image, with a policy that lets nothing run or load.

**Consequences.** A second portal needs a file and no code. The municipality's name must be in the registry, once.

## D-234: Early models start with the temperature of a river, and forecast its change (2026-12-30)

**Context.** Forecasts are wanted for young sensors with a few days to weeks of values. A model learned from those alone would be made up. The question was what can be told honestly.

**Decision.** The daily mean of the water temperature, for today and the next three days, at ARSO's gauges Zminec, Vešter and Suha I. One linear equation for each day ahead says how far the temperature moves from the last known daily mean (`forecast/water_temp.py`).

- **The change, not the temperature.** What moves a river of this size is the air, and that was learned on long records nearby. A young sensor at the same river can then start from its own last two daily means. That has not been tried on such a sensor yet; it joins the group only after it has been.
- **Inputs:** ECMWF's air temperature of yesterday and of the days ahead, the change since the day before, the season. Flow and rain were tried and gained nothing.
- **Learned** on 711 days of 2023 and 2024 with ECMWF's forecasts as they were issued. Not again each week: ARSO's daily archive grows once a year, and a few weeks of one winter would teach it that winter.
- **Forecasts of a restricted series** are seen by those who may see the series, as with every other group.

**How good it is.** Mean error of the daily mean in °C, against "no change since yesterday":

| Day | 1 (today) | 2 | 3 | 4 |
|---|---|---|---|---|
| Months not learned from, 2023 and 2024 | 0.39 / 0.56 | 0.53 / 0.90 | 0.61 / 1.09 | 0.71 / 1.24 |
| 19 November to 30 December 2026 | 0.46 / 0.57 | 0.70 / 0.91 | 0.82 / 1.13 | 0.80 / 1.21 |

**Limits.** In the winter of 2026 the water was 0.1 to 0.4 °C warmer than forecast on average. The band meant to hold 80 % held 67 and 63 % on days 2 and 3, so it is widened by factors found on those same days; whether they are right only later days can show. Six weeks of one winter are a short test.

**Not forecast:** dust at stations with eight days of values, pH and redox. Oxygen from the forecast temperature and today's saturation was tried on the few days there are and was no better than "no change", even with the temperature that came. A model that does not beat "no change" is not shown.

## D-235: How long high water takes from gauge to gauge on the Sora rivers (2026-12-30)

**Context.** People below a gauge ask when the water will reach them. ARSO's long archive has daily means, too coarse for rivers this short. Values of an hour or finer exist from 23 May to 15 September 2020 and since 17 November 2026.

**Decision.** For each flood wave at the lower gauge the flow at the upper one is shifted by half an hour at a time until the two courses fit best (`infra/travel_times.py`). Counted anew each week, so that every new wave adds to it; given by `GET /rivers/travel-times`.

| From | To | Waves | Median, hours | Middle half |
|---|---|---|---|---|
| Žiri III | Zminec | 17 | 3.5 | 2.0 to 3.5 |
| Železniki | Vešter | 17 | 1.5 | 1.0 to 2.0 |
| Suha I | Medvode II | 14 | 1.0 | 1.0 to 1.4 |
| Zminec | Suha I | 16 | less than an hour | |
| Vešter | Suha I | 19 | less than an hour | |

- **Below an hour nothing finer is told:** the values are half an hour apart. With fewer than eight waves nothing is told but their number.
- **No promise of warning time.** In 3 of 17 waves the water at Zminec did not rise later than at Žiri: rain had fallen lower down too.
- **Whether large waves travel faster** cannot be said from so few, so it is left out.
- **The values of 2020** are the copy of ARSO's pages in `atena`. That source is `internal` because of its other products; ARSO's own values are free to use with credit (`LICENCES.md`). Only counts and hours leave the table, credited to ARSO, and only to those who may see the flow at both gauges.

## D-236: A portal opens sources in its own area only (2026-12-30)

**Context.** The user decided that members of a portal (D-233) may see chosen sources that are not public, in their municipality and the neighbouring ones. A grant on a source (`source_grant`) opens it for the whole country, so it cannot be used for that.

**Decision.** The definition of a portal has a list `grants`. A source on it is open to the members of that portal at the places and events of its area, on every page and endpoint, and nowhere else.

- **The right stays in one place, `Access.clause`.** A query says where the row's place stands (`clause("s.access_class", "s.source_id", "s.entity_id")`, or `event="e"`). A query that does not say it shows a member no more than somebody without the portal: a mistake hides rows and does not leak them. A test finds queries of series and events that do not say it.
- **What lies in the area:** a point in it; a line with at least some 20 m in it, so that a road that crosses the border counts and one that only touches it does not; an area with more than half of it inside, so that the region around the municipality does not count. An event goes by its own geometry, and without one by the place it names. A row with neither is not shown.
- **A place that is itself not public** opens when a granted source has series there and no other closed source knows it, neither by a series nor by a register.
- **Never opened:** rows of the class `internal`; sources for admins only, also when they become so later; water sources, treatment and reservoirs; bulk download; anything for the chat.
- **Two portals do not mix.** Each source holds in the area of the portal that grants it, also for a member of both.
- **The lists are kept by the database.** `org_place` and `org_event` say what lies in the area, and triggers on places, events and portals keep them within the same transaction. The border is kept in small pieces (`org_part`).
- **The shared cache** tells callers apart by portal, its sources and the time of its last change. When a place or an event moves out of the area, an answer already kept lives until it runs out, as for everybody: seconds for latest values, five minutes for lists, at most an hour for past values.
- **Members see the alerts on data** of the neighbours too on the page of the sensors.

**What the triggers cost**, measured on a PC with two portals of 7,000 border points each: 100,000 new points spread over the country take 1.9 s instead of 1.1 s, all of them inside both areas 6.6 s instead of 1.1 s. Without a portal there is nothing to do. Changes that move nothing cost next to nothing.

**Consequences.** Who is a member sees more on the public pages too, not only under `/org`. The grants are written to the audit log with the municipalities. Taking a source off the list closes it at once.

## D-237: A portal has dashboards of its own, made in the code for any municipality (2026-12-30)

**Context.** The user found the dashboards of a portal too general: they should be made for the municipality. The code is public and the next portal must work from its definition alone.

**Decision.** Dashboards for portals are pages in the code (`web/src/org/boards/<name>`), and the definition of a portal names those it shows, in the order (`boards`; the names are in `BOARDS` of `soca_fm/auth/orgs.py`). The general dashboards appear only where the definition names them (`dashboards`).

- **By the municipality, not by its name.** A dashboard asks for data by the numbers of the municipality and its neighbours. Nothing in it knows whose portal it is in.
- **Only where its data are.** Each says first, in a sentence, how it is now in the municipality; the same sentence stands on its card. Without such data there is no card.
- **Neighbours on demand:** the switch of the frame adds them to what stands below the sentence.
- **Rights as everywhere:** a dashboard shows what the reader may see (D-236), and says nothing of what is left out for want of a right.
- **Address:** `/org/<slug>/dashboards/<name>`, the same as for the general ones, so a definition may not name one of each with the same name.

**Consequences.** A new dashboard is a folder, a line in the list and its name in `BOARDS`. Migration 0045 adds the column `boards`.

## D-238: A sensor beside a gauge is forecast from its own values, and the gauge fills its holes (2026-12-31)

**Context.** People want forecasts for their own sensors and not only for ARSO's gauges. The first such sensor measures the temperature of a river, is three weeks old and often silent for days. The equations of D-234 need two whole days behind them.

**Decision.** The sensor joins the group of D-234. `beside` in `targets.yaml` says which gauge it stands beside (`forecast/beside.py`).

- **Its own values lead.** Every hour that it measured is its own. An hour that it did not send is that of the gauge plus the mean difference of the two over the hours that both have of the last three days.
- **With fewer than six shared hours** the difference is not known: nothing is added, and the band is widened by 0.3 °C.
- **The band** takes in the spread of the difference, by the share of hours that were filled.
- **Judged by its own values alone:** a day counts in the scores when the sensor itself measured three quarters of it.
- **Said on every page:** how many of the 48 hours came from the gauge.
- **Rights:** a forecast is seen by those who may see the series.

**Tried before it was shown** on the days from 10 to 30 December 2026 as it would have been issued. Starting from the sensor or from the gauge with the difference made almost no difference, and both were nearer than "no change" on average. That is seven days, some of them measured in part, with 19 pairs of a forecast and a day: too few to judge by, so the pages call it an early trial.

**Not forecast.** Oxygen was tried once more, by the hour, from the forecast temperature of the water and the saturation of today: it was clearly worse than "no change" and than the same hour of the day before. The sensor sends whole numbers, which hide small changes. pH and redox were not tried.

## D-239: Water level of the stream Hrastnica from files handed over; a place without a position belongs to its municipality (2026-12-31)

**Context.** Three gauges stand on the stream Hrastnica. The platform that shows them forbids programs in its terms, so nothing is fetched from it. The owner handed over files. Neither positions nor zero points are known.

**Decision.**

- **Files in a folder, one for each place.** `python -m soca_fm.ingest hrastnica` reads all of them each time. Nothing is downloaded, and there is no address.
- **Restricted.** No licence is stated, and cooperation is in preparation. Names of the places, marks and the municipality are in a private file beside the data. The repository has the numbers 1 to 3.
- **The time is the beginning of a step.** The files were made some hours before their last step would have ended, and that step has the mean of about 11 readings where a whole one has 29. This last step of a file is left out.
- **One series, the finer file leads.** The platform thins a long period to about 1,000 means: six months come in steps of 6 h 26 min, a month in 26 to 44 minutes, a week in about 10. The files of single months cover the whole time, so the long ones are not loaded. A long step that begins inside a shorter one is taken back: it stays without a value, with the flag `replaced`.
- **A repeated value is no measurement.** Where a gauge was silent the platform repeats its last value, once for 23 days. Two rules tell such steps, and they are stored without a value, with the flag `filled`; the first step of the run stays. A whole number that stands for more than 60 hours: the longest run taken for a calm had 51 hours, while a second gauge stood still for a day and a half as well; the next longer one had 74 (71 in the coarse file). A mean with a fraction that comes six times in a row or more, over more than six hours: by chance it came up to five times, the next longer run had eleven. A shorter silence at a whole number cannot be told from a calm stream and stays, and so does one that has only begun when a file ends. When such a silence is known from elsewhere, its start and end are written into the private file and its steps are `filled` too.
- **Without a position, but with a municipality.** No point is guessed: it would stand on maps as if it were known. The private file names the municipality, and the registry makes it the parent of the station (`entity.parent_id`). Such a station is among the sensors of a portal and on its board of the rivers, and the right of a portal (D-236) reaches it. It is on no map and in nothing that is reckoned from positions. When the position comes, it is written into the private file and the geometry decides.
- **Marks of the owner are lines, not alerts.** What the owner calls a raised level is drawn in the chart and told beside the value, "as marked by the municipality". The values are means and come by hand, so an alert would be late and could miss a short peak.

**Consequences.** Migration 0046 adds triggers that keep `org_place` right for such stations. The board tells a gauge that sent something in the last 30 days, so without a new file the three leave it at the end of January 2027; among the sensors they stay for two years, as an archive.

**Open.** Licence, positions and zero points; an official way to read new values.

## D-240: Alerts for measured wind gusts, with limits of the project's own (2027-01-02)

**Context.** ARSO warns of wind by region and a day ahead, and publishes no limits for it by region. Gusts were measured and shown, but no alert said that one was strong. Limits of other services: Hungary warns at 70, 90 and 110 km/h, Austria's yellow begins above 70, Germany calls gusts from 90 severe.

**Decision.**

- **Limits, warning and alarm, in km/h.** Inland below 900 m 70 and 90. South-west and coast below 900 m 80 and 100. Podnanos 100 and 130. From 900 m up the station's own: what it reached on about 2 days a year and about once in 2 years since December 2016, never below the limits inland. Kanin has no history and no limit. The numbers stand in `rules/gusts.csv`, one row for each station. Every text says that they are the project's own and not ARSO's.
- **Only ARSO's live stations, only the gust.** Gusts and the mean wind are one quantity, so a rule can now name the `variable`.
- **A false value opens nothing.** A gust counts when it is at most six times the mean wind of the same reading (`against`); without a mean it cannot be checked and does not count. 34.1 m/s at Portorož - letališče is a value that the station sends in error, also in calm air.
- **An alert ends after three hours** below 90 % of the limit (`clear`). Gusts come and go: with half an hour the same storm would open many.
- **km/h on the pages and in messages**, m/s in the data and the API.

**What the past says.** Replay of set and guard over ten years of ARSO's archive at 55 of the 57 stations, one value each half hour as the live feed comes: about 88 warnings and 9 alarms a year over all stations; at most 9 warnings and 3 alarms at once; the windiest day (26 March 2026) had warnings at 15 stations. Most often Podnanos (12 warnings a year), Trojane (11) and Bovec (7).

**Price.** The guard was checked on values that were looked at one by one: of 76 false ones at these stations none passes, and of 21 real ones none is lost. The false ones were mostly found by the same ratio, so this does not prove it. 57 more at these stations could not be judged, most of them at Rudno polje; the guard stops them all, and some may have been gusts of thunderstorms. 

**The live weather is read every ten minutes.** ARSO makes the file anew every ten minutes, with the strongest gust of those ten minutes only, and says in it that it is meant to be fetched so. Read every half hour, two of three gusts were lost. Now it is asked for 13 minutes after the time of the values (`AT_MIN` in `ingest/arso_live.py`). The first choice, 8 minutes, was wrong: the file fills slowly, and a station that is not in it yet is lost. Of 662 files that we kept, those fetched after 7 to 10 minutes often lacked stations, those after 12 to 16 never; the other feeds stay at their times. atena still steps in only after 45 minutes without values. With every ten minutes the same replay gives about 126 warnings and 16 alarms a year, at most 14 warnings and 5 alarms at once; the limits stay. No file that we read has the strongest gust of an hour.

## D-241: Emissions of the Šoštanj power plant, at the plant and with a login only (2027-01-02)

**Context.** The plant shows on its page what the chimneys of units 5 and 6 give off: CO, NOx, SO2 and dust, a mean for each of the last 7 days, with the limit value and marks for faults and start-ups. No other source here has emissions; EIMV and ARSO measure the air round the plant.

**Decision.**

- **Only the emissions.** The electricity of the same page is left out: ENTSO-E has it for both units.
- **At the plant that is here already.** A key holds the EIC code of the unit, and the series finds its plant by it, as the generation of ENTSO-E does (D-175). No second place is made, and the plant itself stays public.
- **Quantities of their own** (`stack_co`, `stack_nox`, `stack_so2`, `stack_dust`; setting "flue gas"). Under the quantities of the air they would stand in its maps, comparisons and alerts.
- **The limit is a line, not an alert.** It comes from the page with every round (`legal_limits` in the metadata, rule `stack_limit` of level info). A limit for a daily mean has exceptions in the permit, for start-ups among others, which we do not know.
- **Zero stays zero.** The page writes 0 for a unit that stands still. A day without a number has no value, and today is left out.
- **One request a day,** in the evening, for the last 7 days. What is silent for longer than a week is lost: the page has no history.
- **With a login only:** no licence is stated.

**Not known.** What the marks look like (all were empty), the reference conditions of the values, and whether they are validated.

**Also.** A rule that only draws a line is now found for quantities that no other rule names (`rules.engine.catalogue`).
