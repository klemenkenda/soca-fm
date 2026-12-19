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

**Decision.** Import both load data sets found in the SUNSEED (EU FP7 619437) archive on sentinel with `sunseed`, plus the Dark Sky weather for Nova Gorica. Elektro Primorska owns the load data (stated by K. Kenda). All of it is public on the dashboard (approved by K. Kenda). No documentation came with the files, so the points below were derived from the data.

| | Smart meters 2016–2017 | Load 2011–2015 |
|---|---|---|
| Content | 419 meters: energy, some with reactive energy, voltage, current | 26 distinct meters (30 columns, 4 copies) |
| Period | 2016-04-06 → 2017-04-05 | 2011-02-08 → 2015-02-01 |
| Resolution | 15 min (392 meters), 1 h (27) | 15 min |
| Place | Koper 228, Kromberk / Nova Gorica 80, Razdrto 70, not given 41 | one site near Nova Gorica, exact place unknown |
| Unit | Wh per interval | kW, probable but not confirmed |
| Clock in the file | UTC, end of interval | CET all year (UTC+1), start or end unknown |
| Most likely origin | SUNSEED field trial | Elektro Primorska data from before the trial |

- **Origin (inferred).** SUNSEED ran 2014-02 → 2017-04 and the 2016–2017 data covers its last year. The project plan lists a "Feeder Meblo" with about 70 measurement points and about 900 points in all, so the 419 are probably part of the trial. The older data comes from the feature table of the "Sunseed Learning Curves" notebook (Sensors 2019 paper); the paper gives no place, owner or dates.
- **Units and clock, 2016–2017.** Energy divided by three-phase V·I is 0.25 for directly connected meters, i.e. Wh per 15 min. Solar generation is centred on 11.2 UTC. Voltage and current are kept as read at the meter (secondary side of instrument transformers where present).
- **Place, 2011–2015.** Its weather columns match ARSO Bilje (mean difference of daily extremes 0.25–0.30 °C; next station ≥ 1.4 °C). Load drops on Slovenian-only holidays but not on Italian ones.
- **Clock, 2011–2015.** Load profiles jump by one hour at every clock change while the weather columns do not, and they run 60 min ahead of similar 2016–2017 meters in UTC. Hence loads are CET without summer time and the weather columns are local time.
- **Structure and gaps, 2011–2015.** Seven meters are sums of others (one only within 0.2 %), stored in the metadata as `sum_of`; use either parents or children, not both, when adding up. Leading zeros are dropped. Zero runs of 30 days or more are flagged `suspect`; several meters share one from 2011-10-22 to 2012-01-25, which also lowers their sums. The table has no empty cells, so shorter gaps may have been filled. The total roughly triples from 2012 to 2013, partly because more meters report. Weather, lag and rolling columns are not imported.
- **No link between the two sets.** The older numbers occur in none of the 419 node names, and weekly profiles give no clear match.
- **Weather.** Dark Sky values are interpolated from stations; daily maxima are 2.6 °C below ARSO Bilje (r = 0.993), so ARSO is preferred.
- **Privacy.** Original node names contain customer names and meter serials, so series carry a neutral number, the transformer station or area, and the type of connection. The mappings stay in `data/private/` on sentinel. Positions are settlement-level and marked approximate.

**Open.** Confirm with Elektro Primorska the unit and site of the 2011–2015 data, and the terms for redistribution.

## D-023: Legacy IJS crawls on atena, 2014 and 2019–2020 (2026-12-19)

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

**Open.** The meaning of the counter status code. The ARSO code of four groundwater wells, which keep `amp-<name>` ids. Licences: goriva.si, the PIC/DRSC/DARS feeds, Bicikelj and LPT state none, so ask before redistributing.
