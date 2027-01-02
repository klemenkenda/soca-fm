# SOČA-FM data catalogue

*Living document: last updated 2026-12-19 by the ingest work on branch `worktree-slovenia-ts-downloaders`.*

This catalogue lists every time-series source considered for SOČA-FM. For each it gives what the source contains, how far back it goes, whether credentials are needed, and the **script command that downloads it**. Data is only ever obtained through these scripts: `python -m soca_fm.ingest <source> …`. Raw files land in `data/raw/<source>/`. The target machine is **sentinel** (`D:\Users\Klemen\soca-fm`, data in `D:\Users\Klemen\soca-fm\data`).

**Provenance** (D-021): publisher, landing page, endpoints, licence, attribution, citations/DOIs and retrieval dates for every source are in **[docs/PROVENANCE.md](docs/PROVENANCE.md)**, generated from the `PROVENANCE` dict in each source module and from the retrieval records in `data/provenance/`. A new source is not done until its `PROVENANCE` is filled in.

**Status legend**

| Mark | Meaning |
|---|---|
| ✅ | Script written and tested against the live API |
| 🧪 | Script written; endpoint verified; full run needs credentials |
| 📝 | Planned / documented only |
| ⬇️ | Bulk download done on sentinel (see §9 Inventory) |

**Role** (PROPOSAL §4.2):
- **T**: target
- **P**: past covariate
- **F**: known-future covariate (must be *as issued*)
- **S**: static
- **B**: benchmark / physics baseline

---

## 1. Progress log

| Time (CET) | What |
|---|---|
| 12-18 01:40 | Package skeleton, shared HTTP/storage helpers, Slovenia geography (12 NUTS3 regions, town list, 0.25° grid) |
| 12-18 01:45 | calendar, energy_charts, entsoe, sistat, eurostat, traffic modules written and tested |
| 12-18 01:55 | ARSO meteo archive, ARSO hydro archive and recent data, ARSO live-feed poller, EEA air quality |
| 12-18 02:00 | Renamed package to `soca_fm` (per PROPOSAL); worktree branch `worktree-slovenia-ts-downloaders` |
| 12-18 02:05 | Open-Meteo (ERA5 / CAMS / archived forecasts), Copernicus CDS/ADS/EWDS, ECMWF open data, CDSE Sentinel statistics, CMEMS, MODIS, NASA POWER, EMSC seismic, static layers |
| 12-18 02:07 | Official holiday cross-check passes (416 work-free days 2000–2027 identical to the OPSI list); school holidays added |
| 12-18 02:10 | Test suite (offline + `--network` smoke tests); this catalogue |
| 12-18 02:15 | Published SI datasets found (Zenodo/PANGAEA, see §8b); `published` downloader with md5 checks |
| 12-18 02:20 | sentinel set up (`D:\Users\Klemen\soca-fm`, Python 3.12 venv, torch cu128). 27/27 tests pass. GPU: RTX 2080 Ti, FP16 43.6 TFLOPS, Chronos-2 smoke test 0.67 s. ⚠ CUDA sysmem fallback is ON, so oversize models spill to RAM silently |
| 12-18 02:23 | **Bulk downloads started on sentinel** (`bulk --profile noauth`, 8 parallel lanes) |
| 12-18 02:35 | Fixes from the first run: ECMWF bucket layout changes (`0p4-beta` → `ifs/0p25`) with S3 SlowDown backoff; MODIS 503 backoff; race-safe cache; ARSO hydro empty columns |
| 12-18 02:40 | ECMWF fields are now **cropped to SI at download** (16×9 points, ~40 kB/run instead of ~100 MB) in the issue-time schema |
| 12-18 02:43 | Published datasets converted to the tidy schema (groundwater, building energy, transformers, household, Telraam ×2, hydro inflows) |
| 12-18 02:45 | Open-Meteo hit the free hourly quota; requests slimmed (D-014) and the downloader now waits for quota reset |
| 12-18 02:47 | New sources: **police traffic accidents** (daily, 2009→) and **E-OBS** 0.1° gridded observations |
| 12-18 03:00 | ECMWF parallelised (8 workers, ~3.5 h for 2023→now); MODIS parallelised; SLOCLIM extracted (792 series, 21.7 M rows) |
| 12-18 03:16 | **First inventory: 6,927 series, 81.8 M rows, 48 GB** (§9, `docs/INVENTORY.md`) |
| 12-18 03:30 | E-OBS complete (8 variables). ECMWF at 2023-06 (~3.4 runs/min). Open-Meteo prevruns at 53 monthly chunks (quota-paced). ARSO 30/10-min station archive running. MODIS relaunched with 3 workers: ORNL caps a host at **10 concurrent requests** and answers 400 above that |
| 12-18 11:45 | CDS key and new CDSE OAuth client added and tested; lanes `cds_points`, `cds_floods`, `cds_cams`, `cdse` launched (GloFAS field names and CAMS 8-day chunks fixed) |
| 12-18 12:00 | NAP account registered; permission requested for 34 datasets; OAuth2 login works; 15-min poller waits for approval |
| 12-18 12:13 | **Second inventory: 44,457 series, 415.8 M rows, 64 GB.** ECMWF complete (2023-01 → today). Problems: MODIS refused by ORNL; Open-Meteo lane stalled (§9) |
| 12-18 12:20 | CDSE free account **out of processing units** after all 120 Sentinel-2 NDVI files; Sentinel-1 and 5P requests now return 403 |
| 12-18 12:24 | **NAP approved all 34 datasets** (granted until 2029-12-18). First live counter snapshot archived (6,212 readings); poller continues every 15 min. Dataset access codes collected from nap.si metadata (§7b) |
| 12-18 12:30 | Google Earth Engine login found on sentinel (from 2026-06); `earthengine-api` installed. Blocked on a registered Cloud project ID (`EE_PROJECT`). Would replace ORNL for MODIS and CDSE for S1/S5P |
| 12-18 12:31 | `ENTSOE_TOKEN` added and tested (6/6 query types return data); **ENTSO-E lane running** 2015→ (~170 year-long requests, ~16 s each, ~45 min). API limit is 400 requests/min per user (temporary ban above that), no daily quota; we stay far below |
| 12-18 12:38 | **NAP poller for 15 live feeds running** (`nap --loop-minutes 15`): road weather ×3, wind, travel times, FCD (9,716 segments), parking, truck parking, EV charging, events ×2, roadworks, border delays, VMS/TMP raw. First poll ≈ 16,000 values in 6–11 s (D-018) |
| 12-18 12:50 | **Earth Engine lanes running** (project from wheat-detector): MODIS ×6 products for regions + towns (~1 h), Sentinel-1 VV/VH and Sentinel-5P ×6 for regions (~2.5 h). One-month test: all 13 products return data (D-019) |
| 12-18 12:57 | **ARSO live loop running** (`arso_live --loop`): hourly AQ (7-day feed) and new daily AQ statistics every 6 h, meteo and hydro every 30 min; snapshots merged per day |
| 12-18 15:58 | **Copernicus Marine account added and tested; `cmems` download running.** Five Adriatic products near Koper (box 13.3–13.8 E, 45.4–45.7 N), one chunk per product and year, each sea grid cell a tidy series with coordinates (on the Sensors map under Models & reanalysis). First years: SST reprocessed 49 cells, SST NRT 29 cells, ≈3 s per year |
| 12-18 16:40 | **Marine in-situ sensors added (D-020).** New `nib_buoy`: NIB buoy Vida off Piran, 30-min 2008→ (sea temperature 3 m/bottom, salinity, waves, currents 2–22 m, O₂, PAR, wind, air). `arso_hydro --mode recent` now also fetches buoys 9400 (Vida) and 9410 (Debeli Rtič) and maps sea columns to the archive names; `arso_live` keeps wave height/direction. Tested on 2024–2026: 56 series, 2.5 M values, no duplicate stamps |
| 12-18 17:36 | **`nib_buoy` backfill complete on sentinel**: 56 series, 15.5 M values, 2008-05-17 → today, 111 yearly chunks (oxygen 2008–2010 empty), 0 errors; marine-sensors merged, dashboard restarted; daily refresh in the `daily` profile |
| 12-18 18:10 | **ARSO WebMet down since ~11:00** (every `meteo.arso.gov.si/webmet` request 502 after 15 s, station list included, from two unrelated networks; static ARSO pages fine). `arso_meteo` now paces 1 request + 3 s pause, pauses 15 min after 5 failures and never saves or marks empty a year with failed chunks; 68 affected half-hourly station-years (20 partial files, 41 false empty markers) moved to `raw/arso_meteo/_quarantine` for refetch; lane restarted and waiting for WebMet. `arso_hydro` 3 s between requests |
| 12-19 11:40 | **ARSO earthquakes (`arso_potresi`).** ARSO's feed holds only the last ~30 days, so we keep our own archive from now on: `daily` profile, raw JSON kept per run, revisions replace older values, withdrawn events flagged. Compared with EMSC over 11-20 → 12-19: ARSO 40 events vs EMSC 23 in the same box. Only 6 matched (time within 1 s, location within 4 km); EMSC magnitudes are ~0.3 higher for small events. EMSC misses most events below ~M1.5 outside western Slovenia (where OGS covers it) and lists midday Anhovo events (probably quarry blasts). So the EMSC daily count mostly shows network coverage, not Slovenian seismicity |
| 12-19 12:20 | **ARSO downloads paused on sentinel.** Since 12-18 ~22:00 sentinel gets no answer from ARSO's server 193.2.208.24 (meteo.arso.gov.si, potresi.arso.gov.si); www.arso.gov.si and other networks reach it fine, so ARSO appears to be dropping sentinel's address, possibly after the `arso_meteo` backfill. Stopped `arso_live --loop` (meteo snapshots missing since 12-18 22:28), the `arso_meteo` bulk lane (was at `halfhourly --start 2015-01-01`) and `arso_hydro --mode stations --wait-wfs 3`; scheduled task *SOCA-FM arso_potresi* disabled. Its archive is seeded with the 12-19 feed (events 11-20 → 12-19), so resume within ~4 weeks to avoid a gap: `scripts\sentinel\resume_arso.ps1` checks ARSO answers, then restarts all of them |
| 12-19 | **SUNSEED smart meters found on sentinel and imported (D-022)**, with Dark Sky weather for Nova Gorica. An older file (30 meters, 2011–2015, Nova Gorica area, owner unknown) is documented but not imported |
| 12-19 | **Elektro Primorska load 2011–2015 imported (D-022)**: 26 meters, 15 min, one site near Nova Gorica. Elektro Primorska confirmed as owner of both load sets; the 419 meters are most likely the SUNSEED field trial |
| 12-19 | **Site and unit of the 2011–2015 load found (D-022)**: Kromberk test field, kW, from a 2017 paper draft whose statistics match our data |
| 12-19 12:30 | **Provenance for every source and file (D-021).** Every source module has a `PROVENANCE` entry (publisher, links, licence and where it is stated, attribution, DOIs, licence conditions to watch; all checked today), enforced by a test. New downloads write retrieval records automatically, with secrets redacted, to `data/provenance/`. Backfill on sentinel: 16,979 existing files (74.1 GB) recorded with creation/modification times, 12,673 with SHA-256 and MD5. Published datasets: 15 repository records with DOI, version and citation; 14 match the repository MD5 for every file (PANGAEA publishes none). Links: 115/119 answer. Report: [docs/PROVENANCE.md](docs/PROVENANCE.md). §8b now cites DOIs; §11 licences corrected. Deployed to sentinel the same day: new downloads record automatically; long-running loops pick it up at their next restart |
| 12-19 14:00 | **ARSO downloads go through one shared gate, with atena as fallback.** Sentinel still gets no answer from 193.2.208.24 (meteo, potresi, vode/hidarhiv, gis); the laptop and atena do, so the block is specific to sentinel. New `ingest/_arso_net.py`, used by all `arso_*` modules: one request at a time over all jobs, 20 s apart, backfills at most 1,500 requests a day; direct first, and only if the connection fails through an ssh tunnel sentinel opens to atena (nothing installed there). HTTP 403/429 pauses all ARSO traffic for 24 h, two dropped connections in a row through atena for 6 h. Only one ARSO job works at a time, the rest queue: backfills run one after another, the small feeds (live, potresi) get their turn between station-years. Provenance records mark such requests `via: atena.ijs.si`. Needs PySocks (`requests[socks]`). Restart with `scripts\sentinel\resume_arso.ps1` |
| 12-19 14:45 | **`arso_meteo` backfill: newest years first, fewer requests.** Daily data now 5 years and monthly 35 years per request (files stay one per year). Measured on WebMet: 5.7 s and 4.0 s, against 6.7 s for one month of 10-min data and a ~15 s limit. Roughly 250,000 requests become 55,000. Order: 10/30-min 2015→, daily 2015→, 10/30-min 1991–2014, daily before 2015, monthly |
| 12-19 19:00 | **All live sources and downloads run under one scheduler** (`python -m soca_fm.jobs`, list in `src/soca_fm/jobs/services.py`), started at boot; alerts by e-mail and on the web; job monitor at https://sentinel.ijs.si/jobs/; backup poller on atena (D-023). `--loop-minutes` / `--repeat-minutes` in the tables below are no longer used by hand |
| 12-19 | **Legacy IJS crawls on atena (D-026)**. **Live: Miren street lamps 2014 and the Kromberk road counter (2014-10 → 2014-11), 132 series; since 12-21 also ARSO rivers and groundwater 2020 (676 series, 3.26 M values, attached to ARSO's gauges and wells).** The rest is built and checked in a scratch folder on sentinel, not yet in the live corpus: road counters 2014 and 2020, bora wind, Bicikelj and LPT car parks 2014 (5,888 series, ~250 M rows with the live part). With them, fuel prices per station will start in 2019-01 instead of 2020-10. One feed needed repair: a second Bicikelj crawler used list positions as station numbers and, in autumn, times 2 h early |
| 12-19 20:10 | **112 emergency interventions imported (`sos112`, D-025)** from the public SPIN reports: hourly and daily from 2005, plus an hourly poll of the live list. No licence is stated: confirm with URSZR before redistributing |
| *next* | restart Open-Meteo; ARSO hydro station coordinates once the ARSO GIS portal is back |

---

## 2. Hydrology and the sea (targets: discharge, water level, groundwater, sea level, sea temperature)

| Source | Script | Content | Resolution / coverage | Auth | Role | Status |
|---|---|---|---|---|---|---|
| **ARSO hidarhiv**, validated archive | `arso_hydro --mode archive` | ~650 river/sea gauges: water level (cm), discharge (m³/s), water temperature; ~580 groundwater wells (m a.s.l.) | **daily**; from 1900s (e.g. Sava Čatež 1976→, Koper sea level 1961→) **to 2024-12-31** (validated data lags ~1 year) | – | T/P | ✅ |
| **ARSO AMP pages**, recent | `arso_hydro --mode recent` | same variables, last 30 days | **hourly** | – | T/P | ✅ run weekly to bridge 2025→now and build a sub-daily archive |
| **ARSO wells, live** (D-118) | `arso_live` (feed `wells`), `arso_hydro --mode wells` | groundwater: depth relative to the surface (cm, negative = below), temperature; ~70 wells live, 127 with an hourly record | 30 min (half of the wells; others daily) / hourly | 2026-11-17 → live |  |  |
| **ARSO AMP pages, summer 2020** (IJS crawl) | `atena --what arso2020` | rivers and sea buoys: level, discharge, water temperature, waves; groundwater: depth relative to the surface (cm), temperature. Unchecked live values; daily means agree with the archive (median r ≥ 0.998) | 30 min / 1 h, 2020-05-23 → 2020-09-15 | ssh to atena | P | ✅ live since 12-21 (D-026) |
| **ARSO hydro XML**, live | `arso_live --feeds hydro` | 193 gauges, latest value plus flood thresholds; for buoy 9400 also wave height and wave direction (direction only here) | 30 min, snapshot only | – | T/P | ✅ schedule every 30 min |
| **ARSO sea stations** | `arso_hydro` (archive / recent) | **9350 Koper – kapitanija** tide gauge: sea level (cm), sea temperature at 1 m. **9400 OB Piran (NIB)** = buoy Vida and **9410 Debeli Rtič** buoy: sea temperature, wave height and period, current speed at 2 m and 10 m | Koper daily 1957→2024 (validated) + hourly recent; buoys hourly, last 30 days only (9410 silent since 2026-06) | – | T/P | ✅ buoys added to recent mode 12-18 |
| **NIB buoy Vida** (Gulf of Trieste, 2 NM off Piran) | `nib_buoy` | sea temperature 3 m and bottom, salinity 3 m, mean/max wave height, wave period and direction, ADCP currents E/N at 2–22 m (1 m steps), dissolved oxygen, PAR, wind speed/gust/direction, air temperature, humidity; 56 series | **30 min**, 2008-05→now (waves 2009→); NIB local time converted to UTC | – (NIB MBP, research use, cite) | T/P | ✅ complete 12-18 (15.5 M values); current year grows on re-run |
| **Rivers and sea across the Italian border** (Protezione Civile FVG, D-128) | `pc_fvg` | ~50 river gauges in Friuli Venezia Giulia east of 13.2° E: level, at six also discharge (**Soča at Gorizia** and Vipava at Savogna d'Isonzo, just below the border; Natisone/Nadiža, Slizza at Tarvisio), at two water temperature (Turriaco, Foce Isonzo); sea level at 5 tide gauges: **Trieste**, Muggia, Monfalcone, Grado, Porto Nogaro (above the Italian datum IGM, not comparable with Koper); sea temperature at Trieste, Grado and the buoy Mambo 1; waves at 3 buoys off Grado (Largo di Grado, Isola Sant'Andrea, Bocca di Primero). Not validated | **15 min**, minutes behind (waves: half-hourly at best with holes of hours, 2 h behind when tested); our archive starts when the job does. The site keeps ~14 months, but its terms forbid bulk downloads: older series on request from the publisher | – (public API, CC BY 4.0) | P | ✅ gauges seen live 2026-12-22; waves: a new reading not yet seen to arrive |
| **Weather across the Italian border** (Protezione Civile FVG, D-223) | `pc_fvg` (feed `weather`) | 97 stations within 20 km of the border, from Tarvisio over the Nadiža valley and Gorizia to Trieste: rain (89), air temperature (86), humidity (81), wind and gusts (37), global radiation (27), air pressure at station height (25), snow depth (15), soil temperature (10), **soil moisture at 5 to 50 cm (4: Prosecco, Subit, Tribil inferiore, Nimis)**. Left out where a public station of ours has the quantity within 3 km. Not validated | **15 min**, asked once an hour; no history (bulk downloads are forbidden) | – (public API, CC BY 4.0) | P | ✅ seen live 2026-12-24 |
| **Rivers in southern Austria** (eHYD, D-133) | `ehyd` | 56 gauges in the basins of the Drava and Mura: discharge at 49 river gauges (Drava at Lavamünd a few km above the border, Mura at Mureck, Gail, Gailitz/Ziljica, Gurk, Lavant, Sulm), level of 7 lakes in Carinthia; raw data | newest reading only; about one an hour, 45 to 90 minutes old | – (CC BY 4.0) | T/P | ✅ seen live 2026-12-22 (82 of 83 gauges in the box moved on between 16:00 and 16:43 UTC) |
| **Groundwater across the border Mura** (Styria, Austria; D-226) | `styria_hydro` | level of 21 wells within about 5 km of the Mura where it is the border, from Untervogau and Straß to Radkersburg, Sicheldorf and Laafeld; Austrian heights; raw data | by the hour, asked every **3 h**; many wells bring every third hour at first and the rest about a day later; the file has 36 hours, no older history taken | – (CC BY 4.0) | P | ✅ seen live 2026-12-25 (14 of the 21 moved on between 17:15 and 20:44 UTC) |
| **Weather across the Croatian border** (DHMZ, D-224) | `dhmz` | 10 stations within about 20 km of the border: Parg, Crni Lug, Bosiljevo, Ogulin, Karlovac, Krapina, Varaždin, Štrigova, Rijeka, Opatija: air temperature, humidity, air pressure (at Parg at the station's height, else at sea level), wind speed and direction (one of eight). Štrigova has no wind, Bosiljevo no working humidity | **hourly**, asked every half hour with the ETag; no history (the file holds one hour) | – (Open Licence - The Republic of Croatia) | P | ✅ seen live 2026-12-24 (hour 20 → 21) and again 2026-12-25 |
| **EFAS historical** (CEMS) | `copernicus_cds --product efas_historical` | modelled 6-h discharge, snow water equivalent, soil wetness; 1.5 km grid over SI | 6 h, 1991→ | CDSAPI_KEY | P/B | 🧪 |
| **EFAS forecasts as issued** | `copernicus_cds --product efas_forecast` | ECMWF-driven EFAS forecasts, 6–240 h | 2018→ | CDSAPI_KEY | F/B | 🧪 |
| **GloFAS historical** | `copernicus_cds --product glofas_historical` | daily discharge reanalysis | 1979→ | CDSAPI_KEY | P | 🧪 |

*Known gap:* there is no machine-readable ARSO hydro data between 2025-01 and "last 30 days". It must be filled by running the `recent` mode regularly from now on, or by a data request to ARSO.

## 3. Air quality (targets: PM10, PM2.5, NO₂, O₃, …)

| Source | Script | Content | Resolution / coverage | Auth | Role | Status |
|---|---|---|---|---|---|---|
| **EEA Air Quality Download Service** (ARSO-reported) | `eea_aq` | all SI sampling points: PM10, PM2.5, NO₂, O₃, SO₂, CO, NOx, benzene; validity/verification flags kept | hourly or daily. Airbase 2002–2012, E1a verified 2013→2025, E2a current year | – | T/P | ✅ (the service only answers per-year queries; handled). The EEA's list of stations was refused twice (403): no job asks for it, and the product `stations` is not run by hand either until the owner says so |
| **ARSO AQ XML** (last hour; 7-day window to fill) | `arso_live --feeds aq_latest` every hour (7.5 kB, unchanged answers not downloaded again); `--feeds aq` (1.2 MB) only for hours it missed (D-117) | 24 stations, hourly PM10, PM2.5, NO₂, NOx, O₃, SO₂, CO, benzene, with coordinates and station names | hourly, rolling 7 days; **archived continuously since 12-18** | – | T/P | ✅ looping |
| **ARSO AQ daily statistics XML** | `arso_live --feeds aq_daily` (in `--loop`: every 6 h) | ARSO's official daily values per station: PM10/PM2.5/SO₂ daily mean, max hourly NO₂/O₃/SO₂, max 8-h O₃/CO (series `arso:aq:<station>:<pollutant>:1d_mean|1d_max1h|1d_max8h`) | daily, previous day only; archived since 12-18 | – | T/P | ✅ looping |
| ARSO AQ archive and forecasts | – | monthly PM10/PM2.5, metals, PAH, ions, VOC reports and the PM10 model forecast are published as PDF/images only | | | | ✖ not machine-readable; the hourly history comes from `eea_aq` (ARSO-reported) |
| **Open-Meteo CAMS Europe** | `open_meteo --api aq` | ~0.1° CAMS: PM, NO₂, O₃, SO₂, CO, NH₃, dust, AOD, **pollen** (alder, birch, grass, ragweed) | hourly, 2013-06→ | – (non-commercial) | P | ✅ |
| **CAMS Europe forecasts as issued** (ADS) | `copernicus_cds --product cams_eu_forecast` | ensemble AQ forecasts 0–96 h over SI | 2023-12-12→ | CDSAPI_KEY | F/B | 🧪 |
| **CAMS Europe reanalysis** (ADS) | `copernicus_cds --product cams_eu_reanalysis` | validated reanalysis, Europe-wide monthly files (large) | 2013–2025 | CDSAPI_KEY | P | 🧪 |
| **Sentinel-5P NO₂ / CO** (CDSE) | `cdse_stats --products s5p_no2,s5p_co` | daily tropospheric columns aggregated per statistical region | daily, 2018→ | CDSE_CLIENT_ID/SECRET | P | 🔄 via Earth Engine (`gee`, NO₂, CO, O₃, SO₂, HCHO, aerosol index), downloading |

## 4. Meteorology

| Source | Script | Content | Resolution / coverage | Auth | Role | Status |
|---|---|---|---|---|---|---|
| **ARSO automatic stations** (WebMet archive) | `arso_meteo --dataset halfhourly` | ~124 stations: pressure, T (instantaneous/mean/min/max), RH, precipitation, wind (mean/direction/gust), global and diffuse radiation | **10-min from 2021, 30-min before**; ~1990s→, ~1-day lag | – | T/P | ✅ (≤1 month per request; backend times out at ~15 s) |
| **ARSO climatological network** | `arso_meteo --dataset daily` | ~1,100 stations (main, climatological, precipitation): Tmean/max/min, precipitation, snow depth / new snow, sunshine, cloud, RH, pressure, wind | **daily, 1948→** | – | T/P | ✅ |
| ARSO monthly climate | `arso_meteo --dataset monthly` | monthly aggregates | 1948→ | – | P | ✅ |
| **ARSO live observations** | `arso_live --feeds meteo` | ~92 stations, latest observation; rain both of the station's own interval (`rr_val`) and as a running total since 06 or 18 UTC (`tp_12h_acc`, the one to use for amounts) | 30 min snapshot | – | T/P | ✅ |
| **Weather stations in southern Austria** (GeoSphere Austria, D-131) | `geosphere` (live), `geosphere history` | 51 automatic stations south of 47.1° N (upper Drava and Mura, Gail, Karawanks), among them Klagenfurt, Villach, Villacher Alpe, Ferlach, Loibl Tunnel, Bad Eisenkappel, Feistritz ob Bleiburg, Völkermarkt, Hermagor, Kötschach-Mauthen, Leibnitz, Bad Radkersburg, Bad Gleichenberg, Graz: temperature, precipitation, humidity, pressure, mean wind, gust, global radiation, snow depth; ~374 series, live and past values in the same series | **10 min**, a few minutes behind. Archive checked by the provider, 1992→ (most stations from 1993–2006); by default taken from 2021, `--start 1992-06-01` for all of it | – (CC BY 4.0) | T/P | ✅ seen live 2026-12-22; one archive month downloaded as a test |
| **DARS bora wind 2014** (IJS crawl) | `atena --what bundle2014` | wind speed at 6 bora stations on the H4/A1 (km/h); raw: 40,453 ARSO radar images, every 10 min | ~5 min, 2014-01 → 2014-10 | ssh to atena | P | 🧪 D-026 |
| **ERA5-Land** (Open-Meteo) | `open_meteo --api archive --models era5_land` | T, RH, dew point, precipitation, snow, pressure, cloud, wind, radiation, ET₀, soil temperature and moisture | hourly, 1950→, ~5-day lag, ~0.1° | – (non-commercial) | P, pretraining corpus | ✅ |
| **ERA5** (Open-Meteo) | `open_meteo --api archive --models era5` | as above at 0.25°, 1940→ | hourly | – | P | ✅ |
| **ERA5 / ERA5-Land timeseries** (CDS) | `copernicus_cds --product era5land_ts / era5_ts` | official point time series (incl. boundary-layer height) | hourly, 1940/1950→ | CDSAPI_KEY | P | 🧪 (licence-clean alternative to Open-Meteo) |
| **NASA POWER** | `nasa_power` | MERRA-2 + CERES: T, precipitation, RH, wind, pressure, all-sky/clear-sky radiation, soil wetness | daily, 1981→, ~0.5° | – | P | ✅ |
| CAMS solar radiation | `copernicus_cds --product cams_solar_ts` | point irradiance (GHI, DNI, …) | 1 h, 2004→ | CDSAPI_KEY | P | 🧪 |
| **E-OBS v34** 0.1° gridded observations | `eobs` | Tmean/min/max, precipitation, pressure, RH, wind, radiation at towns + regions + 0.25° grid | daily, 1950→2025 | – (research / non-commercial) | P | ✅ (~12 GB NetCDF per variable, kept in `raw/eobs/files`) |
| **SLOCLIM v2** (published, see §8b) | `published --datasets sloclim_v2` then `--convert` | 500 m daily P, Tmax, Tmin over SI, extracted at the standard point sets | daily, 1950→2024 | – | P, pretraining | ⬇️ |

## 5. Weather forecasts as issued (known-future covariates; PROPOSAL §4.3)

| Source | Script | Content | Coverage | Auth | Status |
|---|---|---|---|---|---|
| **Open-Meteo Previous Runs** | `open_meteo --api prevruns` | `<var>_previous_dayN`: the value as forecast N days earlier. Default ECMWF IFS 0.25°, T2m/precipitation/wind/SW radiation, leads 1,2,3,5,7 (D-014) | IFS/ICON from **2024** | – (non-commercial) | ✅ ⬇️ quota-limited (several days) |
| **ECMWF open data** (AWS bucket) | `ecmwf_opendata` | IFS as issued (0.4° until 2024-01, then 0.25°), 00 UTC runs, steps 0–240 h. 2t, tp, 10u/10v, msl, sp, 2d, ssrd are fetched via byte ranges and **cropped to SI ±0.5°** → `series_id, timestamp (valid), value, issue_time` | **2023-01-18→** | – | ✅ ⬇️ in progress (~25 s/run) |
| **ICON-EU rain** (DWD open data; D-178) | `icon_eu` | forecast rain as issued: total since the start of the run at 1,741 cells of the model's own grid (about 6.5 km) around Slovenia, 00 UTC run, 6 to 102 h in steps of 6; files only | **daily**, from the first run on (DWD keeps a run for about a day) | – (CC BY 4.0) | ✅ tried 2026-12-23 |
| Open-Meteo Historical Forecast | `open_meteo --api histfc` | stitched short-lead forecasts (≈ analysis, *not* fixed-lead) | 2022→ (model dependent) | – | ✅ (use only as a proxy) |
| **ALADIN-SI archive** (ARSO) | 📝 | operational ARSO NWP as issued | needs a data agreement with ARSO (PROPOSAL §11 Q2) | agreement | 📝 |
| EFAS / CAMS issued forecasts | see §2/§3 | | | CDSAPI_KEY | 🧪 |

## 6. Energy (optional targets / covariates)

| Source | Script | Content | Coverage | Auth | Status |
|---|---|---|---|---|---|
| **energy-charts.info** (Fraunhofer ISE) | `energy_charts` | SI load, residual load, generation per type (nuclear, hydro run-of-river, pumped storage, lignite, gas, solar, wind, biomass, …), day-ahead price, cross-border flows AT/HR/HU/IT; day-ahead price of AT, HU and Italy North (D-179) | hourly 2015→ (price 15-min since 2025-10), once a day up to yesterday; neighbours from 2025-09 | – | ✅ SI to 2026-12-20; the daily job and the neighbours wait until the API answers again |
| **ENTSO-E Transparency** | `entsoe` | actual load **plus day-ahead load forecast (as issued)**, generation per type, wind/solar forecasts, prices, flows, weekly hydro reservoir filling; `entsoe hourly`: load, generation, flows and outages of today, every hour | 2015→ | ENTSOE_TOKEN (free; request by e-mail) | 🔄 downloading since 12-18 12:31 |
| **ELES** (Slovenian TSO) | `eles` | transmission-grid production and offtake, actual **plus ELES day-ahead forecast** (next day included), production of NEK, thermal and hydro plants | hourly 2015→ | – (CSV export of eles.si/prevzem-in-proizvodnja) | ✅ written 12-18 |
| **ELES Podatki Slovenija** | `eles_slovenija` | **net offtake of each of the 5 distribution companies** from the transmission grid, large customers, national net and gross consumption; production by source including estimated solar and small hydro; monthly installed power per scheme | 15-min 2023→ | – (public queries of the Power BI report on eles.si/podatki-slovenija; undocumented, no licence stated) | ✅ 12-19, then every 6 h |
| **ELES power lines** | `eles --what lines` | flow on single 110–400 kV lines | hourly, 2015-01 → 2017-01-16 (closed archive) | – (CSV export of eles.si/obratovanje-prenosnega-omrezja) | ✅ 12-19 |
| **Elektro Ljubljana** (distribution company) | `elektro_ljubljana` | load by customer group (no plant, own plant, self-supply, direct generators) and total supply from the transmission grid | 15-min, 2024 | – (podatki.gov.si) | ✅ 12-19 |
| **Radiation early-warning network** (URSJV) | `radioaktivnost` | gamma dose rate at ~75 stations, precipitation at some | 10–30 min, first stations 2004→ | – (public chart queries of radioaktivnost.si; undocumented) | ✅ 12-19, then daily |
| **Sensor.Community** (citizen sensors) | `sensor_community` | PM10, PM2.5, temperature, humidity, pressure at ~11 places; uncalibrated | 15-min means, from each sensor's start; live every 5 min, the archive's day replaces them the day after | – (public archive and live API, DbCL) | ✅ 12-19, then daily |
| **EIMV's stations** (okolje.info; D-208) | `eimv` | SO2, NO, NO2, NOx, O3, PM10, PM2.5, PM1, benzene, toluene, xylenes, ethylbenzene, each where measured, and temperature, humidity and wind, at 15 stations: ten round the Šoštanj power plant, Ljubljana 2, Celje, Medvode, Kidričevo, near Brestanica; the river Paka at Šoštanj: temperature, level, turbidity, pH | **hourly means**, about 20 min after the hour (weather asked every 3 h); raw; the site has days back to 2010, not loaded | – (non-commercial: with a login only) | ✅ seen live 2026-12-24 |
| **Water of the Poljanska Sora at Zminec, local sensors** (D-232) | `sora_quality` | oxygen (mg/L and % of saturation), water temperature, pH, redox potential, from two probes in the river; not ARSO's gauge, whose place they are given: assumed. ARSO's level, flow and temperature there are in `arso_live` | readings **every 10 min**, asked every 15 min for the last 24 h; unchecked; oxygen and redox in whole numbers; UTC (the page gives local time; the hour that comes twice in October is left out); from 10 December 2026, with days missing; the address is a setting | – (no licence stated: with a login only) | ✅ seen live 2026-12-30 |
| **Water level of the stream Hrastnica, local gauges** (D-239) | `hrastnica` | water level at three places, in cm above a zero point of each gauge, not known; the positions are not known either | **means over steps of 26 to 44 min, as in the files handed over** (a coarser file only fills what a finer one does not have); the time is the beginning of the step, UTC; from 15 August 2026, with gaps of up to weeks where a gauge was silent; unchecked | – (no licence stated: with a login only) | 📁 files handed over, not live |
| **Emissions of the Šoštanj power plant** (te-sostanj.si; D-241) | `tes_emissions` | CO, NOx, SO2 and dust in the flue gas of units 5 and 6, in mg/m3, the plant's own values; the limit beside them in the metadata; marks for faults and start-ups as flags. Not the air outside (that is `eimv`, `arso_live`) and not the electricity (`entsoe`) | **one mean for each local calendar day**; the page shows the last 7 days and is asked once a day in the evening; 0 as the page writes it for a unit that stands still; from 26 December 2026, no older values on the page | – (no licence stated: with a login only) | 🧪 built 2027-01-02, page read by hand that day |
| **Weather reports of the airports** (METAR; aviationweather.gov of the US weather service, past years from the Iowa Environmental Mesonet; D-217) | `airport_reports` | Ljubljana, Maribor, Portorož, Cerklje: temperature, dew point, wind, gusts, pressure, visibility, cloud cover (steps), base of clouds; weather codes in the raw files only | **every 30 min**, UTC, and special reports between; past years by hand: from 1952 (Ljubljana, with few or no reports in the samples of 1955 and 1965), 1996, 1997 and 2006, 75 requests | – (with a login only) | ✅ seen live 2026-12-24 |
| **Air in Maribor** (NLZOH's stations, on the city's map okolje.maribor.si, no licence stated; D-213) | `maribor_air` | Tezno: PM10, PM2.5, PM1, O3, NO2, NOx, temperature; Pohorje: O3 | **hourly means**, about an hour after their end; "informative, not finally confirmed"; UTC, end of the hour (the service writes local time and calls it UTC; the hour that comes twice in October is left out); history by hours from October 2020 (Tezno) and from 2019 or before (Pohorje), about 110 requests, to be run once | – (with a login only) | ✅ seen live 2026-12-24 |
| **Amateur stations of the Slovenia Weather Network** (sloveniaweather.net; D-222) | `siwn` | Loka pri Mengšu, Rakitna, Stanežiče, Krčevina pri Vurbergu, Deskle, Morsko, Okroglo (Goriška), Vipava, Senovo, Dobrava pri Konjicah, Daljni Vrh, Žiri: air temperature, dew point, humidity, wind, gusts, rain (not Krčevina), air pressure reduced to sea level (not Loka, Stanežiče, Okroglo, Dobrava). Not taken: Tolmin (`posocje` has it), Vojsko (frozen values), Bezina (ARSO close by), and three that were silent | readings every 5 to 10 min, asked every 10 min; indicative, hobby instruments; UTC (the site gives a local time of day without a date); no history, the network keeps no archive | – (licence not stated: with a login only) | ✅ seen live 2026-12-24 |
| **Amateur stations of the Soča valley** (Vreme v Posočju: tolmin.zevs.si, www.vremetolmin.si; D-221) | `posocje` | Kobarid, Srpenica, Dolenja Trebuša, Šentviška Gora, Ponikve, Čadrg, Vodil vrh, Veternik: air temperature, dew point, wind, gusts, rain, air pressure (not Dolenja Trebuša). Tolmin: these with humidity, soil temperature at 5 and 30 cm, soil moisture, PM2.5, PM10. Not taken: Bovec, Solkan, Nova Gorica, where ARSO measures close by | readings about every 10 min; Tolmin 10-min means, asked once an hour; indicative, hobby instruments; UTC (the site gives local time); Tolmin also by local day since February 2015 (mean, highest and lowest temperature, rain), from its monthly reports, a month at a time | – (Tolmin and Veternik: reuse allowed, source named; others not stated: with a login only) | ✅ seen live 2026-12-24 |
| **Soil at Vasszentmihály, Hungary** (drought network of the water directorate OVF, aszalymonitoring.vizugy.hu; D-225) | `ovf_soil` | soil moisture (fraction of the volume) and soil temperature at 10, 20, 30, 45, 60 and 75 cm, 14 km from Slovenia. Not taken: air temperature, humidity and rain (`geosphere` has them at Güssing), the drought index | hourly values, renewed about every 6 h; one request in 15 min at most; partly unprocessed; UTC (the API gives local time; the hour that comes twice in October is left out); no history loaded | – (terms can be read in two ways: with a login only) | ✅ seen live 2026-12-25 |
| **Stations of twelve towns and places** (SensWare platform of Alfa Proxima, iot.sensware.si; D-220) | `sensware` | 43 stations of Kranj, Škofja Loka, Krško, Portorož, Kranjska Gora, Žalec, Litija, Domžale, Šenčur, Poljane, Idrija, Zreče and Plavje: PM10, PM2.5, PM1, wind, precipitation rate, air pressure, noise; temperature and humidity at twelve stations in Kranj and in Idrija. Raw only, as they did not agree with ARSO: NO2, ozone, other temperatures, dust at the bus station of Škofja Loka | **hourly means**, asked every 3 h; noise every 15 min (Portorož) or once a day; indicative, low-cost sensors; UTC, beginning of the hour (the platform gives local time; the hour that comes twice in October is left out); no history shown but the last 48 h, of noise about a month | – (no licence stated: with a login only) | ✅ seen live 2026-12-24 |
| **Port of Koper** (zivetispristaniscem.si; D-211) | `port_koper` | noise in dB(A) at three meters inside the port (Ankaran, Koper, Bertoki); dust at Koper, which particles is not stated. The sea (surface current; temperature, turbidity, pH, salinity and oxygen are shown empty now) is kept raw only, as the time of its values is not clear | the last value only, looked at every 15 min; raw; no positions and no history published | – (no licence stated: with a login only) | ✅ seen live 2026-12-24 |
| **Elektro Primorska smart meters** (SUNSEED, EU FP7) | `sunseed` (local archive on sentinel) | 419 meters: Koper 228, Kromberk / Nova Gorica 80, Razdrto 70, place not given 41: active energy consumed/generated, for some also reactive energy, phase voltage and current; neutral ids, settlement-level positions. Plus **Dark Sky weather for Nova Gorica** (temperature, humidity, pressure, wind, cloud, precipitation) | 15 min (27 meters hourly), 2016-04-06 → 2017-04-05; weather hourly 2014→2017 | – (no licence text; D-022) | T/P | ✅ |
| **Elektro Primorska load 2011–2015** (SUNSEED archive) | `sunseed --what history` (local archive on sentinel) | 26 nodes of the Kromberk test field (industrial zone, Nova Gorica), seven of them sums of others (`sum_of`); kW; long zero runs flagged | 15 min, 2011-02-08 → 2015-02-01 | – (no licence text; D-022) | T/P | ✅ |
| **Miren street lamps** (NRG4CAST) | `atena --what miren` | 18 lamps: power, dimming level, current | 6 min, 2014-04-07 → 2014-11-16 | ssh to atena | ✅ 12-19, D-026 |
| **Borzen** (market operator) | `borzen` | imbalance prices (final + basic, positive/negative, settlement BO1-3), SIPX; balancing platform index (price, quantity); **D+1 production/consumption forecast** of the balance scheme | 15-min (hourly 2020); imbalance 2020-09→, forecast 2020→ incl. tomorrow | – (JSON services behind ot.borzen.si/Domov/Podatki-trga) | ✅ written 12-18 |
| **ENTSOG Transparency** (Plinovodi) | `entsog` | daily natural-gas physical flows at Ceršak (AT), Rogatec (HR), Šempeter (IT), entry and exit, and the **exit to distribution (≈ daily Slovenian gas consumption)** | daily (gas day), last 5 years (live API window; kept locally from then on) | – | ✅ written 12-18 |
| **GIE AGSI / ALSI** | `gie` | gas storage in AT, HR, HU, IT and the EU (level, % full, injection, withdrawal, capacities); LNG terminals in HR (Krk), IT and the EU (inventory, send-out) | daily (gas day), storage 2011→ | GIE_API_KEY (free) | ✅ 12-19, then daily |
| Eurostat retail energy prices | `eurostat --datasets nrg_pc_204,nrg_pc_204_c,nrg_pc_202,nrg_pc_205,nrg_pc_203` | household and non-household **electricity and gas prices** by consumption band, with/without taxes (EUR, PPS, national currency); `nrg_pc_204_c`: the household electricity price split into **energy, network and levies** | half-yearly 1992→; the split by year 2017→ | – | ✅ written 12-18 |
| ENTSO-E extras | `entsoe --queries imbalance_price,imbalance_volume,installed_capacity,exchanges,prices_neighbours,load_neighbours` / `--queries gen_units` | imbalance price and volume, installed capacity per type, day-ahead scheduled exchanges, **day-ahead prices AT/HR/HU/IT-North**, their **total load** from 2022 (D-193; not fetched yet on 23 December 2026), generation per unit (NEK, TEŠ 5/6, Brestanica, ČHE Avče) | 15-min / hourly 2015→ | ENTSOE_TOKEN | 🔄 backfilling since 12-18 17:13 |
| **ENTSO-E market extras** | `entsoe --queries generation_forecast_da,wind_solar_forecast_id,wind_solar_forecast_current,net_position_da,ntc,outages,balancing,reserves` (or `all`) | day-ahead generation forecast, later solar/wind forecast versions, net position, SI–IT transfer capacity, **outages** per unit (MW) and line (0/1), aFRR/mFRR balancing prices, contracted reserves | 15-min / hourly 2015→; reserves 2020→; aFRR price 1-min 2026→ | ENTSOE_TOKEN | 🔄 backfill started 12-19, then daily |
| **JAO** (Core flow-based coupling) | `jao` | limits of the Slovenian net position and exchanges, long-term capacity, D-2 forecast, net position, scheduled exchanges, congestion income | hourly / 15-min, 2022-06→ | – | 🔄 backfill started 12-19 |
| **Power plants, live pages** (DEM, NEK) | `plants_live --repeat-minutes 15` | Drava flow at 8 hydropower plants + 2 dams; NEK operating state, output counter, Sava flow / temperature / warming, weather | 15 min (NEK hourly), from 2026-12-19 (no history exists) | – | 🔄 polling since 12-19 |
| SiStat electricity / fuels | `sistat --tables 1817601S,1818001S,1817607S` | monthly electricity balance, consumption by municipality | 2000s→ | – | ✅ |

## 7. Mobility, socio-economic and calendar covariates

| Source | Script | Content | Coverage | Auth | Status |
|---|---|---|---|---|---|
| **Calendar** (computed) | `calendar` | public holiday, work-free day, weekend, DST, days to Easter | 1990 → +2 years | – | ✅ verified against the OPSI official list |
| School holidays | `calendar --school` | school holidays, with the east/west winter-break split | 2019→ | – | ✅ |
| **DRSI traffic: PLDP** | `traffic --what pldp` | annual average daily traffic per counting site × 9 vehicle classes (~980 sites) | annual, CSV 2018→ (xls 1997–2017 stored raw) | – | ✅ |
| DRSI bicycle counters | `traffic --what bikes` | daily cyclists at ~36 sites | daily, 2025 | – | ✅ |
| **NAP real-time traffic counters** | `traffic --what nap --loop-minutes 15` | vehicles/h, speed, gap, occupancy per lane, all DARS/DRSI counters | 5-min live only: **we build the archive** | NAP account (nap.si/en/registration) + per-dataset permission; OAuth2 bearer token | ✅ archiving every 15 min since 12-18 12:24 |
| **Road counters 2014 and 2020** (IJS crawls) | `atena --what counters2020,bundle2014,miren` | vehicles/h, speed, gap per lane (2014 also occupancy); lane ids as in the NAP feed (`nap_series_id`) | 5 min, 2014-01 → 2014-10 and 2020-06-22 → 2020-08-21 | ssh to atena | 🧪 D-026 |
| **Shared bikes** (BicikeLJ, MBajk, Nomago Bikes; D-139) | `bike_share` | bikes and free docks at 358 stations of 8 systems: BicikeLJ Ljubljana 88, MBajk Maribor 41, Kolesce (Celje and around) 101, Bicikel (Ljubljana and around) 82, Go2Go Nova Gorica 25 and Gorizia 3, Korobajk (Koroška) 11, Zanaprej (Zagorje) 7 | **10 min**; present state only, our archive starts when the job does; Ljubljana also 2014-01 → 2014-10 from `atena` (36 stations, linked by number and place) | – (Licence Ouverte 1.0; CC0 1.0) | T/P | ✅ seen live 2026-12-22 |
| **Shared bikes of GORENJSKA.BIKE** (D-229) | `gorenjska_bike` | free bikes and free docks at 72 stations: Kranj and around 36, Domžale 15, Škofja Loka 10, Radovljica 5, Naklo 3, Cerklje 2, Preddvor 1 | **15 min**; present state only, our archive starts when the job does; the page gives no time, a value has that of our look | – (page) | R: licence not stated | ✅ seen live 2026-12-25: counts moved at three stations between 20:09 and 20:28 UTC |
| **Car parks of Ljubljana** (LPT; D-152) | `lpt_parking` | free spaces for visitors at the 24 of 51 car parks that give a number | **10 min** (renewed every 5), 3 MB a day; present state only, our archive starts when the job does; 2014-01 → 2014-10 for 16 car parks is in the bundle of `atena`, not loaded yet | licence not stated: with a login only | T/P | ✅ seen live 2026-12-22 |
| **Ljubljana mobility 2014** (IJS crawl) | `atena --what bundle2014` | Bicikelj bikes and free docks (36 stations), LPT free car-park spaces (16 car parks); raw: 18,014 DRSC traffic events | 2–5 min, 2014-01 → 2014-10 | ssh to atena | 🧪 D-026 |
| **Fuel prices 2019–2020** (IJS crawl) | `atena --what goriva`, merged by `goriva` | price per station and fuel, extends `goriva:<station>:<fuel>` back | daily, 2019-01-29 → 2020-09-16 | ssh to atena | 🧪 D-026 |
| SiStat motorway traffic | `sistat --tables 2284803S,2284804S` | monthly vehicles per motorway counting place | 2022→ | – | ✅ |
| **Hot spots seen by satellites** (NASA FIRMS, VIIRS 375 m; D-169) | `firms live`, `firms history` | place, time of the pass, radiated power and confidence of every hot pixel in Slovenia; factories and probable reflections marked; no report of a fire | **a few passes a day**, 2 to 3 h late; 2012 → 2025 (Suomi NPP), 2018 → 2025 (NOAA-20), live from the first run | – (NASA open data) | ✅ seen live 2026-12-23 |
| **Respiratory infections** (ECDC ERVISS; D-171) | `erviss` | flu-like illness and acute respiratory infection per 100,000 people by age; samples tested and positive for influenza (with types), RSV, SARS-CoV-2; Slovenia | **weekly**, 2022-06 →; about 4 days after the week | – (CC BY 4.0) | ✅ weeks 48, 49 and 50 seen to come |
| SiStat mortality / natality | `sistat --tables 05L1018S,05J1031S` | **daily** deaths and births | 2000→ | – | ✅ |
| SiStat tourism, industry, CPI, employment, retail, construction | `sistat` (default table set) | monthly, national / regional / municipal | 2000s→ | – | ✅ |
| Eurostat | `eurostat` | weekly deaths, monthly heating/cooling degree days (**incl. all 12 NUTS3**, 1980→), electricity and gas supply, STS indices, unemployment, sentiment, HICP | weekly / monthly | – | ✅ |
| **Police traffic accidents** (policija.si) | `police_accidents` | every recorded accident, aggregated to daily counts: national total, per severity class, and per administrative unit (58 UEs) | daily, 2009→ (updated ~yearly) | – | ✅ ⬇️ |
| **Property sales** (GURS, Evidenca trga nepremičnin; D-159) | `gurs_etn` | used flats and houses sold on the free market, per municipality (212) and the country: number in the calendar year (1 to 4 only as "fewer than 5"), median price per m² of flats and median price of houses in the calendar year; for the country also over the last 12 months, and flats by month; no single deals | monthly, 2010→; a month is written about 4 months after its end | – | 🟢 running since 23 December 2026; not proven live: the files are said to be weekly, on 23 December they were of 21 November |
| **Building permits** (PIS, Ministry of Natural Resources and Spatial Planning; D-184) | `pis_permits` | building permits that became final, those for simple structures apart, permits whose works started, and median days from application to finality; per month for the country, per calendar year for it and 212 municipalities (1 to 4 permits: no number); counts only, no single act; permits, not buildings, without size or use | weekly file; 2016→, starts 2019→; the last two months are incomplete | – | ✅ running since 2026-12-23; needs `gurs_rpe` on disk; with a login only |
| **Drinking water at the tap** (national monitoring, mpv.si; D-186) | `drinking_water` | single samples of tap water by supply area: E. coli, enterococci, turbidity, nitrate, lead, arsenic, iron, manganese, trihalomethanes, sum of pesticides (4,943 series, 118,136 values); for the country by year the number of samples and the share above the limit. Past samples: not whether the water is safe today. No positions of samples; 454 of 793 areas have an approximate place, that of the settlement or municipality served (D-197) | 2013 → August 2026; a table a year, the current one renewed now and then; looked at once a month | – | 🧪 built 2026-12-23, not running yet; with a login only |
| **Water quality of rivers** (GRQA 1.4 on Zenodo, CC BY 4.0, from the EEA's Waterbase, as reported by Slovenia; D-182) | `river_quality` | nitrate (as NO3), ammonium (as NH4), total nitrogen, total phosphorus, BOD5, organic carbon, suspended solids at **24 river stations** (162 series, 17,557 samples) | single samples, 2 to 26 a year, 1995→2021 (suspended solids to 2019, ammonium and total nitrogen to 2018, organic carbon to 2014); history only, not live | – | 🧪 built 2026-12-23, not loaded yet |
| **Water quality of rivers, ARSO's own files** (arso.gov.si, CC BY-ND 4.0; D-206) | `arso_river_quality` | 17 quantities: temperature, pH, conductivity, oxygen, nitrogen and phosphorus in their forms, BOD5, COD, organic carbon, sulfate, chloride, suspended solids at **431 places on rivers** (6,449 series, 114,894 values, without 2025). Values and units as in the files, phosphorus as PO4. The files also hold metals, pesticides, sediment and organisms, which are stored but not read | single samples, some times a year, 2015→2025, one file a year; history only, not live | – | ✅ 2026-12-24, 2025 after its download |
| **112 emergency interventions** (SPIN, URSZR) | `sos112` (archive), `sos112 --live` | fires, storms, floods, traffic, rescue, false alarms (36 types in 9 groups): incidents, units sent, people, injured rescuers, cost; national, 13 regional centres, 212 municipalities | hourly (national) and daily, **2005→**; live list hourly | – | ✅ |
| **Traffic in Nova Gorica by the hour** (EnCLOD, enclod-nova-gorica.github.io, no licence stated; D-212) | `nova_gorica_traffic` | cars, large vehicles, bikes, pedestrians, V85 speed, and in the dark a count of all kinds together; sums of an hour, UTC, equal to the sums of the published quarters | 24 counters, 2025-05-15 → 2026-12-20; NOT live: the job of the page stopped on 20 December 2026 | – | restricted |
| Telraam citizen traffic counters (published) | see §8b | hourly / 15-min pedestrians, bikes, cars, heavy vehicles, V85 speed. **Counts in the dark are too low, often 0**: the camera cannot tell kinds apart then | Ljubljana 2020–21, Nova Gorica 2025–26 | – | ⬇️ |
| Hourly DRSI counts, historical | 📝 | not public; request from DRSI (gp.drsi@gov.si) | | request | 📝 |

### 7b. NAP datasets granted (B2B codes for `https://b2b.nap.si/data/<code>`)

Granted 12-18 until 2029-12-18. Codes come from the "Access URL" on each dataset's nap.si metadata page. **Bold** = changes over time; archived every 15 min by `python -m soca_fm.ingest nap --loop-minutes 15` (counters: `traffic --what nap`); the rest are reference tables, fetched once.

Access test 12-18 12:40: **33/34 return data** (one sample of each kept in `soca-fm-scratch/nap_samples/` on sentinel). SIRI answers 403 on `/data/`: it is a separate API (`b2b.siri.api.en.pdf`). Snapshot sizes: counters DATEX v3.3 ≈ 32 MB, travel times ≈ 9 MB, EV charging status ≈ 2.3 MB, road weather ≈ 0.3–2.2 MB, others < 1 MB. Big reference files: FCD locations ≈ 109 MB, road network ≈ 130 MB (fetch once). A 15-min poll of all dynamic sets is ≈ 50 MB raw (≈ 5 GB/day before compression), so the archive stores parsed tidy values plus gzip raw for the small feeds only.

| Group | Datasets → code |
|---|---|
| Traffic counters | **slovene GeoJSON** `b2b.counters.geojson.sl_SI` (archived), **english GeoJSON** `b2b.counters.geojson.en_US`, **XML** `b2b.counters`, **DATEX v3.3** `b2b.counters.datexii33`, locations `b2b.counters.datexii33.locations` |
| Floating car data | **status** `b2b.fcd.datexii33.status`, locations `b2b.fcd.datexii33.locations`, **TPEG-TFP** `b2b.fcd.tpeg.tfp` |
| Travel times | **motorways** `b2b.traveltimes.promet.datexii33` |
| Events / roadworks | **events v3.3** `b2b.events.datexii33`, **TISA events** `b2b.srti.datexii33`, **roadworks v3.3** `b2b.roadworks.datexii33` |
| Road weather | **DARS v3.3** `b2b.weather.dars.datexii33`, **DARS v2.3** `b2b.weather.dars`, **DRSI 1/2 v3.3** `b2b.weather.drsi1.datexii33` / `b2b.weather.drsi2.datexii33`, stations 1/2 `b2b.weather.drsi1` / `b2b.weather.drsi2` |
| Wind | **v3.3** `b2b.wind.datexii33`, **v2.3** `b2b.wind` |
| Parking | **public, dynamic** `b2b.sipark.datexii33.status`, public static `b2b.sipark.datexii33.table`, **truck, dynamic** `b2b.truckparking.datexii3.status`, truck table `b2b.truckparking.datexii3.table` |
| EV charging (Prometej IDACS) | **status** `b2b.prometej.energyInfrastructureStatusPublication`, table `b2b.prometej.energyInfrastructureTablePublication` |
| Border delays | **GeoJSON** `b2b.borderdelays.geojson`, **JSON** `b2b.borderdelays.json` |
| DARS operations | **VMS status** `b2b.dars.vms.datexii3.status`, **TMP active strategies** `b2b.dars.tmp.datexii3.operations` |
| Public transport | SIRI dynamic API `b2b.siri.api` (separate API, see `b2b.siri.api.en.pdf`); local journey planner `b2b.ojp.openapi` |
| Reference | AlertC location table `b2b.alertc-ltef`, road network `b2b.road-network.gdb`, number of lanes `b2b.dars.road-lanes.geojson` |

## 8. Satellite / Earth observation and static layers

| Source | Script | Content | Coverage | Auth | Status |
|---|---|---|---|---|---|
| **MODIS / VIIRS** (ORNL DAAC) | `modis_ornl` | NDVI/EVI (250 m, 16-day), LST day/night (1 km, 8-day), LAI/FPAR, ET, GPP at points | 2000→ | – | 🔄 via Google Earth Engine (`gee`), since ORNL refuses bulk requests |
| **Sentinel-2 NDVI, Sentinel-1 backscatter** (CDSE Statistical API) | `cdse_stats --products s2_ndvi,s1_vv` | per statistical region: mean, std and percentiles; cloud-masked | P10D / P6D, 2015/2017→ | CDSE_CLIENT_ID/SECRET | ⬇️ S2 NDVI complete; S1 now via Earth Engine (`gee --products s1`, downloading) |
| **Land-use patches: Sentinel-2, Sentinel-1, Landsat** (Earth Engine) | `eo_sites --products s2,s1,landsat` | 442 real land-use outlines (RABA map, 0.4–12.6 ha) in 51 named areas, 22 cover types, with karst, landscape type, elevation, slope: NDVI/EVI/NDMI/NDWI/NDSI, VV/VH per orbit, NDVI + surface temperature | every clear overpass; S2 2017→, S1 2014→, Landsat 1984→ | EE login + EE_PROJECT | 🔄 backfill started 12-18; sites built by `scripts/build_eo_sites.py` |
| CLMS Global Land (NDVI 300 m, LAI, SWI, snow, lake water temperature), HR-VPP | 📝 via openEO `aggregate_spatial` | | 2014→ | CDSE account | 📝 |
| Copernicus Lake Water Quality, 100 m (turbidity, trophic state, reflectance) | ❌ nothing for Slovenia | made for 225 chosen Sentinel-2 tiles in Europe and Africa only, none of them over Slovenia (product manual I1.02 of 24 July 2024); asked once on 2 January 2027: Bled, Bohinj, Cerknica and Ptuj have no value | | | ❌ |
| **Copernicus Marine** (Adriatic near Koper) | `cmems` | SST L4 reprocessed (1982→) and NRT (2008→), sea-surface height (hourly, 1987→), sea temperature top layer (daily, 1987→), waves Hs/direction/period (hourly, 1993→); one series per sea grid cell | 1982/1987/1993→ | CMEMS account | ✅ complete 12-18 (173 yearly chunks, 0 errors); current year grows on re-run |
| **ARSO earthquakes** (potresi.arso.gov.si) | `arso_potresi` | events located by the Slovenian network, M ≥ ~0.2 (time, location, depth, local magnitude, stations, felt reports, EMS intensity, revision); daily event count, felt count, max magnitude. The feed holds only the last ~30 days, so this archive starts 2026-11-22 and grows only while the `daily` profile runs | 2026-11→ (own archive) | – | ✅ in `daily` |
| **Lightning** (EUMETSAT MTG Lightning Imager, EO:EUM:DAT:0691) | `lightning` | flashes per 10 min for Slovenia and 12 regions, plus a list of single flashes (time, position, duration, size); in-cloud and cloud-to-ground together, ~7 km pixels | 2024-07-04 → | EUMETSAT login (`_eumetsat_auth`) | ⏳ 12-19, then hourly |
| **Official warnings** (feeds.meteoalarm.org) | `meteoalarm` | ARSO's warnings for weather, avalanches, the coast and floods, by region or river area: colour, beginning, end, text, outline. Events, no series. The feed keeps about four days, so the archive starts 2026-12-17 and grows only while the job runs | 2026-12→ (own archive) | – | ✅ |
| **Power cuts** (elektro-maribor.si, elektro-gorenjska.si, elektro-primorska.si) | `power_cuts` | planned and unplanned cuts by transformer station or street: beginning, expected end, reason. Events, no series; house numbers are not kept. Elektro Ljubljana is missing: its robots.txt closes the addresses to programs, and its terms forbid passing the data on. Elektro Celje is a source of its own, `celje_cuts`. Non-commercial use, so with a login only. Nobody keeps an archive: it starts with the job | 2026-12→ (own archive) | – | ⏳ from the next deployment |
| **Power cuts of Elektro Celje** (elektro-celje.si) | `celje_cuts` | announced cuts by area: beginning, expected end, office. Events, no series; no names of stations, no house numbers. **Seen by admins only** (D-202): the company allows copying only with written permission, which is asked for and not given yet. No unplanned cuts | 2026-12→ (own archive) | – | ⏳ from the next deployment |
| **EMSC earthquakes** | `seismic` | event list for the SI box, plus daily counts and max magnitude. Outside western Slovenia, misses most events below ~M1.5; includes some quarry blasts (see 12-19 log) | 1998→ | – | ✅ |
| **OpenStreetMap** (Geofabrik's extract) | `osm` | places, no series: fire and police stations (912 and 111); as product `power` also small power plants (804: 712 solar, 70 hydro, 16 wind, 6 other) and airfields (36). ODbL, share-alike. By hand, no feed | snapshots 2026-12-20 and 2026-12-22 | – | ✅ |
| **Power plants of their owners** (seng.si, sel.si) | `infra/places.csv` | a table kept by hand: name, kind, power and position of 33 plants of Soške and Savske elektrarne; no licence stated, facts only. With it two airports and the positions of three thermal plants (Wikidata, CC0) | read 2026-12-22 | – | ✅ |
| **Static** | `static` | NUTS 0–3 and LAU (212 municipalities) boundaries, Copernicus DEM 30 m tiles, HydroBASINS, HydroRIVERS, E-OBS elevation | – | – | ✅ |
| CORINE land cover, EU-Hydro | 📝 | CLMS download needs a service key | | CLMS key | 📝 |
| Published SI research datasets | `published` | see §8b | | – | ⬇️ |

### 8b. Published Slovenian research datasets (`published`)

Downloaded from Zenodo / PANGAEA with checksum verification, then converted with `published --convert`. Series IDs are `published:<dataset>:…`. All Zenodo records below are CC BY 4.0. Full citations, record versions, file checksums (local vs repository) and retrieval dates: [docs/PROVENANCE.md → Published datasets](docs/PROVENANCE.md#published-datasets); one JSON record per dataset in `data/provenance/published/records/`.

| Key | Record | Content | Coverage | Tidy result | Role |
|---|---|---|---|---|---|
| `land_patch_samples` | **Šircelj, Kenda, Koprivec (2020)**, *Land Patch Samples*, PANGAEA, [doi:10.1594/PANGAEA.914271](https://doi.org/10.1594/PANGAEA.914271) | Sentinel-2 temporal **features** (FASTENER) per land patch with LULC labels, SI 2017 | 1.4 GB ARFF | kept raw; features, not raw sequences, so usable as an EO evaluation set | eval |
| `eolearn_si2019_sample` (optional) | eo-learn Slovenia 2019 EOPatches (S3) | full S2 time stacks per patch | ~375 GB total; not downloaded | – | optional |
| `gw_ljubljana` | Bračič Železnik et al. (2026), [10.5281/zenodo.21789430](https://doi.org/10.5281/zenodo.21789430) | groundwater level at **53 piezometers** (Ljubljansko polje / barje) | daily 2015→2026 | 182,719 rows / 53 series | **T** (hydro) |
| `sloclim_v2` | Serrano-Notivoli et al. (2026), SLOCLIM v2.0, [10.5281/zenodo.20661640](https://doi.org/10.5281/zenodo.20661640) | SLOCLIM 500 m gridded P/Tmax/Tmin | daily 1950→2024 (16 GB) | extracted at towns, regions, 0.1° grid | P / pretraining |
| `energy_ljubljana` | Damjan & Bregar (2023), [10.5281/zenodo.7624644](https://doi.org/10.5281/zenodo.7624644) | 3 buildings (waterpark, logistics, office): electricity, heat, water sub-meters; 900 kW PV plant | hourly 2011→2022 | 417,922 rows / 44 series | T (energy) |
| `stream_transformers` | Golja (2026), [10.5281/zenodo.20927130](https://doi.org/10.5281/zenodo.20927130) + parameters [10.5281/zenodo.20927801](https://doi.org/10.5281/zenodo.20927801) | 12 MV/LV transformers, active and reactive power, anonymised parameters | 15-min, 2025 | 838,368 rows / 24 series | T (energy) |
| `household_load` | Fatima & Bernard (2026), [10.5281/zenodo.19183126](https://doi.org/10.5281/zenodo.19183126) | one household, A+ energy | 15-min, 2024–2025 | 67,200 rows | T (energy) |
| `telraam_ljubljana` | Berčič (2026), [10.5281/zenodo.20276042](https://doi.org/10.5281/zenodo.20276042) | Telraam counter, Gruberjevo nabrežje | hourly, 2020-11→2021-08 | 85,552 rows / 20 series | P (mobility) |
| `telraam_nova_gorica` | Berčič (2026), [10.5281/zenodo.21977130](https://doi.org/10.5281/zenodo.21977130) | 26 Telraam segments, Nova Gorica (CC BY-NC 4.0) | 15 min, 2025-05→2026-04 | 3.2 M rows / 130 series | P (mobility) |
| `hydro_inflows` | Kavvadias & Govorukha (2025), [10.5281/zenodo.15853524](https://doi.org/10.5281/zenodo.15853524) | ML run-of-river inflow **projections** (RCP2.6/4.5/8.5 × 9 GCM/RCM) | daily 2020→2071 | 26 SI series | scenario, *not* observation |
| `s5p_grid_si` | Sangawa Hmeljak (2025), [10.5281/zenodo.15207219](https://doi.org/10.5281/zenodo.15207219) | Sentinel-5P air quality on a 1 km SI grid + LULC | **annual** means per 1 km cell, 2019–2024, plus LULC shares, roads, population | raw only (static/annual covariate, D-017) | S |
| `uremovic_sparse` | Uremovic (2025), [10.5281/zenodo.17091212](https://doi.org/10.5281/zenodo.17091212) | sparse sensor dataset (7z, ~1 GB) | – | raw (converter TODO) | ? |
| optional | grassland mowing, Potočnik Buhvald et al. (2026) [10.5281/zenodo.23801219](https://doi.org/10.5281/zenodo.23801219); GREEN.DAT.AI water (2025) [10.5281/zenodo.17650117](https://doi.org/10.5281/zenodo.17650117); PM exposure Ljubljana, Novak et al. (2023) [10.5281/zenodo.10401258](https://doi.org/10.5281/zenodo.10401258) | | | raw | P |
| excluded | Ashcroft et al. (2018) rescued observations, [doi:10.1594/PANGAEA.887091](https://doi.org/10.1594/PANGAEA.887091) | **CC BY-NC**, excluded from the core corpus | | | |

---

## 9. Inventory: downloaded data on sentinel

*Full table: `docs/INVENTORY.md` (regenerate with `python -m soca_fm.registry inventory` on sentinel). Live view: the "SOČA-FM data download status" dashboard (claude.ai artifact).*

Snapshot **12-18 12:13**:

| Source | Series | Rows | Span | Size | State |
|---|---:|---:|---|---:|---|
| arso_meteo | 988 | 191.2 M | 1948 → 2026-12-17 | 753 MB | 🔄 running: Daily network done; 30/10-min automatic-station archive in progress |
| copernicus_cds | 156 | 105.2 M | 1950 → 2026-12-10 | 1.8 GB | 🔄 running: ERA5-Land/ERA5 points, GloFAS → EFAS, CAMS forecasts in 8-day chunks |
| ecmwf_opendata | 1,878 | 33.6 M | 2023 → 2026-12-27 | 199 MB | ✅: 2023-01-18 → today, 00 UTC runs, 21 lead steps; valid times run 10 days ahead |
| published | 1,090 | 27.0 M | 1950 → 2071-01-01 | 27.0 GB | ✅: Includes hydropower inflow projections to 2071 (scenarios, not observations) |
| arso_hydro | 3,248 | 15.5 M | 1900 → 2026-12-17 | 114 MB | ✅ |
| eobs | 563 | 15.0 M | 1950 → 2026-06-30 | 37.8 GB | ✅ |
| eea_aq | 182 | 11.8 M | 1996 → 2026-12-18 | 319 MB | ✅ |
| nasa_power | 384 | 6.4 M | 1981 → 2026-12-17 | 27 MB | ✅ |
| open_meteo | 200 | 3.9 M | 2024 → 2026-12-17 | 5 MB | ⚠ stalled: Process alive but silent ~9 h: sleeping on the hourly quota (old code). Restart with the fixed downloader |
| energy_charts | 23 | 3.5 M | 2015 → 2026-12-17 | 16 MB | ✅ |
| sistat | 24,498 | 2.0 M | 2000 → 2026-11-01 | 12 MB | ✅ |
| police_accidents | 64 | 399 k | 2009 → 2026-06-30 | 26 MB | ✅ |
| eurostat | 428 | 126 k | 1980 → 2026-11-01 | 1 MB | ✅ |
| traffic | 10,026 | 88 k | 2018 → 2025-12-31 | 13 MB | ⏳ waiting: PLDP + bicycles done; NAP live poller waiting for dataset approval |
| calendar | 8 | 82 k | 1990 → 2028-12-31 | 0 MB | ✅ |
| cdse_stats | 77 | 26 k | 2017 → 2026-12-07 | 0 MB | 🔄 running: S2 NDVI, S1 VV, S5P NO2/CO per NUTS3 region |
| arso_live | 641 | 14 k | 2026 → 2026-12-18 | 2 MB | ✅ |
| seismic | 2 | 8 k | 1998 → 2026-12-17 | 1 MB | ✅ |
| modis_ornl | 1 | 830 | 2000 → 2018-01-09 | 0 MB | ❌ failed: ORNL caps 10 concurrent requests per host; relaunch also refused (400). Needs a slower retry or AppEEARS |
| static | 0 | 0 | — | 963 MB | ✅: Boundary, DEM and river layers: files only, no time series |
| **total** | **44,457** | **415.8 M** | | **69.1 GB** | |

Disk: 747 GB free on D:. Growth since 03:16: series 6,927 → 44,457, rows 81.8 M → 415.8 M (ARSO 30/10-min stations, ERA5-Land points via CDS, ECMWF complete, SiStat tables).

Needs attention:
- **MODIS**: ORNL refused bulk requests; replaced by Earth Engine (`gee`, D-019), downloading since 12:50.
- **Open-Meteo**: the lane started 02:45 has been silent for ~9 h. It runs the old code that slept on the hourly quota; restart it with the fixed downloader.
- **NAP**: approved 12-18 12:24. Counters archived by `traffic --what nap`; the other 15 live feeds by `nap --loop-minutes 15` since 12:38 (§7b, D-018).

## 10. Credentials (in `configs/secrets.env` on sentinel, gitignored)

State checked **12-18 12:35** (key names only; values are never printed or committed):

| Variable | State | Unlocks | Where it comes from |
|---|---|---|---|
| `CDSAPI_KEY` | ✅ imported, tested on all 8 CDS/ADS/EWDS datasets | ERA5(-Land) timeseries, GloFAS/EFAS, CAMS forecasts and reanalysis; lanes `cds_points`, `cds_floods`, `cds_cams` running | ECMWF account → personal access token (same for CDS/ADS/EWDS); accept each dataset's licence |
| `CDSE_CLIENT_ID` / `CDSE_CLIENT_SECRET` | ✅ imported, tested; ⚠ **free-tier processing units used up** 12-18 12:13 (S2 NDVI done, S1/S5P blocked) | Sentinel-2 NDVI, Sentinel-1 VV, Sentinel-5P NO₂/CO per NUTS3 region; `cdse` lane running | dataspace.copernicus.eu → Sentinel Hub dashboard → OAuth client |
| `NAP_USERNAME` / `NAP_PASSWORD` | ✅ imported, login works; **all 34 dataset permissions granted** (until 2029-12-18) | live traffic counters, FCD, travel times, events, roadworks, road weather, wind, parking, truck parking, EV charging, border delays, VMS, …; counter poller archiving every 15 min (`data/logs/nap_poller.log`) | nap.si B2B registration + per-dataset permission in the NAP profile |
| `EARTHDATA_USERNAME` / `EARTHDATA_TOKEN` | ✅ imported, not yet used | planned: MODIS via NASA AppEEARS (replacement for the ORNL service that refuses our requests) | urs.earthdata.nasa.gov → generate token |
| `EE_PROJECT` (+ Earth Engine login in `~/.config/earthengine`) | ✅ set 12-18 (same project as wheat-detector), tested; `gee` lanes running | MODIS (MOD13Q1, MOD11A1, MCD15A3H, MOD16A2, MOD17A2H), Sentinel-1 GRD and Sentinel-5P L3 statistics without ORNL limits or the CDSE quota | code.earthengine.google.com (project name, top right) or register a noncommercial project at developers.google.com/earth-engine/guides/access |
| `ENTSOE_TOKEN` | ✅ imported and tested 12-18; `entsoe` lane running | ENTSO-E load and day-ahead load forecast, generation per type, wind/solar forecasts, prices, cross-border flows, hydro reservoirs | transparency.entsoe.eu account, then e-mail transparency@entsoe.eu "Restful API access" |
| `GIE_API_KEY` | ✅ set and tested 12-19 | AGSI gas storage and ALSI LNG data | free registration at agsi.gie.eu/account (access to all platforms) |
| `COPERNICUSMARINE_SERVICE_USERNAME` / `_PASSWORD` | ✅ imported 12-18, login verified; full archive downloaded | CMEMS SST, sea level, sea temperature, waves | data.marine.copernicus.eu/register (free) |
| `OPEN_METEO_API_KEY` | optional, not set | commercial use of Open-Meteo; removes the quota bottleneck | open-meteo.com paid plan |

Notes:
- The CAMS EU forecast requests are split into 8-day chunks, because ADS limits a request to 5,000 fields (days × variables × lead hours).
- GloFAS uses the renamed EWDS fields (`year/month/day`, `timespan`, `average_river_discharge_in_the_last_24_hours`).
- Over SSH, pasting into `edit`/`nano` crashes them. To add a secret, run this at a plain PowerShell prompt (replace `NAME`):
  `$f='D:\Users\Klemen\soca-fm\configs\secrets.env'; $v=Read-Host 'NAME'; (@(Get-Content $f | ? {$_ -notmatch '^NAME='}) + "NAME=$v") | Set-Content $f -Encoding ASCII`

## 11. Licences (summary)

Checked 2026-12-19 against the page that states each licence. The source of truth is `PROVENANCE` in each module, rendered with links in [docs/PROVENANCE.md](docs/PROVENANCE.md) (D-021).

- **Licence Ouverte 1.0** (name and date of the last update): BicikeLJ and MBajk (`bike_share`), "JCDecaux". **CC0 1.0**: Nomago Bikes (`bike_share`), nextbike.
- **Open Licence - The Republic of Croatia** (source, date of the last update, link to the data set, changes said): DHMZ (`dhmz`), "Izvor: DHMZ, https://vrijeme.hr/hrvatska_n.xml".
- **CC BY 4.0**:
  - ARSO: monitoring data listed on OPSI as "Priznanje avtorstva", attribution "Vir: ARSO". The ARSO pages themselves state no licence.
  - GeoSphere Austria (`geosphere`), "Datenquelle: GeoSphere Austria - https://data.hub.geosphere.at".
  - eHYD, Austrian rivers (`ehyd`), "Datenquelle: BMLUK, eHYD - https://ehyd.gv.at".
  - Land Steiermark, groundwater (`styria_hydro`), "CC-BY-4.0: Land Steiermark - data.gv.at".
  - Protezione Civile FVG (`pc_fvg`), "Fonte: Protezione Civile della Regione Friuli Venezia Giulia"; its terms forbid bulk downloads.
  - SURS/SiStat, police accidents ("Vir: Policija RS"), DRSI traffic counts and the holiday list, all on OPSI.
  - EEA air quality, Eurostat, the EU Weekly Oil Bulletin.
  - ERA5 / ERA5-Land and CAMS (Copernicus CDS/ADS), ECMWF open data (plus the ECMWF terms of use).
  - energy-charts (unless a series says otherwise), EMSC, TOAR-II station metadata.
  - All Zenodo datasets in §8b and PANGAEA *Land Patch Samples*.
- **Own free licences, attribution required**:
  - Copernicus Marine (CMEMS service licence).
  - EFAS / GloFAS (CEMS-FLOODS licence).
  - Copernicus Sentinel data (Sentinel legal notice), Copernicus DEM.
  - NASA MODIS / POWER (open, no restrictions).
  - Landsat (USGS, public domain).
  - HydroSHEDS (scientific, educational and commercial use).
  - GISCO boundaries ("© EuroGeographics for the administrative boundaries").
- **Non-commercial only**:
  - **E-OBS** (ECA&D data policy: strictly non-commercial research and education).
  - The **free Open-Meteo API** (its data are CC BY 4.0). Prefer CDS ERA5 for a licence-clean production pipeline.
  - Earth Engine downloads ran under a noncommercial Earth Engine project; the data themselves are open.
- **Share-alike**: OpenHolidays (ODbL 1.0), used only to cross-check the computed calendar.
- **Permission needed to redistribute**:
  - ENTSO-E: data on its free re-use list may be re-used without asking; other data need the TSO's permission.
  - JAO: "Legitimate Use" covers research, and reproduction rights are reserved.
  - ENTSOG: own terms of use.
- **No licence stated**: ELES, Borzen, LPT (`lpt_parking`), NIB buoy Vida, DEM live pages, goriva.si and the goriva-data repository, and the crawled PIC/DRSC/DARS, Bicikelj and LPT feeds in `atena`. NEK's legal notice forbids commercial redistribution. NAP feeds come under the B2B registration terms, with no public licence. We use these for research with attribution; ask the publisher before redistributing.
- **Excluded**:
  - Ashcroft et al. rescued observations (CC BY-NC).
  - eo-learn EOPatches (no explicit licence).
