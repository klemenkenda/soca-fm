# SOČA-FM data catalogue

*Living document: last updated 2026-12-18 by the ingest work on branch `worktree-slovenia-ts-downloaders`.*

This catalogue lists every time-series source considered for SOČA-FM. For each it gives what the source contains, how far back it goes, whether credentials are needed, and the **script command that downloads it**. Data is only ever obtained through these scripts: `python -m soca_fm.ingest <source> …`. Raw files land in `data/raw/<source>/`. The target machine is **sentinel** (`D:\Users\Klemen\soca-fm`, data in `D:\Users\Klemen\soca-fm\data`).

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
| *next* | Search for published SI datasets (Koprivec/Kenda EO dataset and others) → set up on sentinel (tests, GPU check) → bulk downloads |

---

## 2. Hydrology (targets: discharge, water level, groundwater, sea level)

| Source | Script | Content | Resolution / coverage | Auth | Role | Status |
|---|---|---|---|---|---|---|
| **ARSO hidarhiv**, validated archive | `arso_hydro --mode archive` | ~650 river/sea gauges: water level (cm), discharge (m³/s), water temperature; ~580 groundwater wells (m a.s.l.) | **daily**; from 1900s (e.g. Sava Čatež 1976→, Koper sea level 1961→) **to 2024-12-31** (validated data lags ~1 year) | – | T/P | ✅ |
| **ARSO AMP pages**, recent | `arso_hydro --mode recent` | same variables, last 30 days | **hourly** | – | T/P | ✅ run weekly to bridge 2025→now and build a sub-daily archive |
| **ARSO hydro XML**, live | `arso_live --feeds hydro` | 193 gauges, latest value plus flood thresholds | 30 min, snapshot only | – | T/P | ✅ schedule every 30 min |
| **EFAS historical** (CEMS) | `copernicus_cds --product efas_historical` | modelled 6-h discharge, snow water equivalent, soil wetness; 1.5 km grid over SI | 6 h, 1991→ | CDSAPI_KEY | P/B | 🧪 |
| **EFAS forecasts as issued** | `copernicus_cds --product efas_forecast` | ECMWF-driven EFAS forecasts, 6–240 h | 2018→ | CDSAPI_KEY | F/B | 🧪 |
| **GloFAS historical** | `copernicus_cds --product glofas_historical` | daily discharge reanalysis | 1979→ | CDSAPI_KEY | P | 🧪 |

*Known gap:* there is no machine-readable ARSO hydro data between 2025-01 and "last 30 days". It must be filled by running the `recent` mode regularly from now on, or by a data request to ARSO.

## 3. Air quality (targets: PM10, PM2.5, NO₂, O₃, …)

| Source | Script | Content | Resolution / coverage | Auth | Role | Status |
|---|---|---|---|---|---|---|
| **EEA Air Quality Download Service** (ARSO-reported) | `eea_aq` | all SI sampling points: PM10, PM2.5, NO₂, O₃, SO₂, CO, NOx, benzene; validity/verification flags kept | hourly or daily. Airbase 2002–2012, E1a verified 2013→2025, E2a current year | – | T/P | ✅ (the service only answers per-year queries; handled) |
| **ARSO AQ XML** (7-day window) | `arso_live --feeds aq` | 24 stations, hourly, with coordinates and station names | hourly, rolling 7 days | – | T/P | ✅ schedule daily |
| **Open-Meteo CAMS Europe** | `open_meteo --api aq` | ~0.1° CAMS: PM, NO₂, O₃, SO₂, CO, NH₃, dust, AOD, **pollen** (alder, birch, grass, ragweed) | hourly, 2013-06→ | – (non-commercial) | P | ✅ |
| **CAMS Europe forecasts as issued** (ADS) | `copernicus_cds --product cams_eu_forecast` | ensemble AQ forecasts 0–96 h over SI | 2023-12-12→ | CDSAPI_KEY | F/B | 🧪 |
| **CAMS Europe reanalysis** (ADS) | `copernicus_cds --product cams_eu_reanalysis` | validated reanalysis, Europe-wide monthly files (large) | 2013–2025 | CDSAPI_KEY | P | 🧪 |
| **Sentinel-5P NO₂ / CO** (CDSE) | `cdse_stats --products s5p_no2,s5p_co` | daily tropospheric columns aggregated per statistical region | daily, 2018→ | CDSE_CLIENT_ID/SECRET | P | 🧪 |

## 4. Meteorology

| Source | Script | Content | Resolution / coverage | Auth | Role | Status |
|---|---|---|---|---|---|---|
| **ARSO automatic stations** (WebMet archive) | `arso_meteo --dataset halfhourly` | ~124 stations: pressure, T (instantaneous/mean/min/max), RH, precipitation, wind (mean/direction/gust), global and diffuse radiation | **10-min from 2021, 30-min before**; ~1990s→, ~1-day lag | – | T/P | ✅ (≤1 month per request; backend times out at ~15 s) |
| **ARSO climatological network** | `arso_meteo --dataset daily` | ~1,100 stations (main, climatological, precipitation): Tmean/max/min, precipitation, snow depth / new snow, sunshine, cloud, RH, pressure, wind | **daily, 1948→** | – | T/P | ✅ |
| ARSO monthly climate | `arso_meteo --dataset monthly` | monthly aggregates | 1948→ | – | P | ✅ |
| **ARSO live observations** | `arso_live --feeds meteo` | ~92 stations, latest observation | 30 min snapshot | – | T/P | ✅ |
| **ERA5-Land** (Open-Meteo) | `open_meteo --api archive --models era5_land` | T, RH, dew point, precipitation, snow, pressure, cloud, wind, radiation, ET₀, soil temperature and moisture | hourly, 1950→, ~5-day lag, ~0.1° | – (non-commercial) | P, pretraining corpus | ✅ |
| **ERA5** (Open-Meteo) | `open_meteo --api archive --models era5` | as above at 0.25°, 1940→ | hourly | – | P | ✅ |
| **ERA5 / ERA5-Land timeseries** (CDS) | `copernicus_cds --product era5land_ts / era5_ts` | official point time series (incl. boundary-layer height) | hourly, 1940/1950→ | CDSAPI_KEY | P | 🧪 (licence-clean alternative to Open-Meteo) |
| **NASA POWER** | `nasa_power` | MERRA-2 + CERES: T, precipitation, RH, wind, pressure, all-sky/clear-sky radiation, soil wetness | daily, 1981→, ~0.5° | – | P | ✅ |
| CAMS solar radiation | `copernicus_cds --product cams_solar_ts` | point irradiance (GHI, DNI, …) | 1 h, 2004→ | CDSAPI_KEY | P | 🧪 |
| E-OBS 0.1° gridded observations | 📝 (direct S3 NetCDF, ~4.7 GB/variable) | Tmean/min/max, precipitation, pressure, RH, wind, radiation | daily, 1950→ | – | P | 📝 |

## 5. Weather forecasts as issued (known-future covariates; PROPOSAL §4.3)

| Source | Script | Content | Coverage | Auth | Status |
|---|---|---|---|---|---|
| **Open-Meteo Previous Runs** | `open_meteo --api prevruns` | `<var>_previous_dayN`: the value as forecast N = 1..7 days earlier. ECMWF IFS 0.25°, ICON-EU, ICON-D2 (≤2 days), GFS | IFS/ICON from **2024**; GFS earlier with gaps | – (non-commercial) | ✅ |
| **ECMWF open data** (AWS bucket) | `ecmwf_opendata` | IFS 0.25° (and AIFS) GRIB2 as issued, 00/12 UTC runs, steps 0–240 h, selected surface fields via byte ranges | **2023-01-18→** | – | ✅ endpoint; bulk run planned |
| Open-Meteo Historical Forecast | `open_meteo --api histfc` | stitched short-lead forecasts (≈ analysis, *not* fixed-lead) | 2022→ (model dependent) | – | ✅ (use only as a proxy) |
| **ALADIN-SI archive** (ARSO) | 📝 | operational ARSO NWP as issued | needs a data agreement with ARSO (PROPOSAL §11 Q2) | agreement | 📝 |
| EFAS / CAMS issued forecasts | see §2/§3 | | | CDSAPI_KEY | 🧪 |

## 6. Energy (optional targets / covariates)

| Source | Script | Content | Coverage | Auth | Status |
|---|---|---|---|---|---|
| **energy-charts.info** (Fraunhofer ISE) | `energy_charts` | SI load, residual load, generation per type (nuclear, hydro run-of-river, pumped storage, lignite, gas, solar, wind, biomass, …), day-ahead price, cross-border flows AT/HR/HU/IT | hourly 2015→ (price 15-min since 2025-10) | – | ✅ |
| **ENTSO-E Transparency** | `entsoe` | actual load **plus day-ahead load forecast (as issued)**, generation per type, wind/solar forecasts, prices, flows, weekly hydro reservoir filling | 2015→ | ENTSOE_TOKEN (free; request by e-mail) | 🧪 |
| SiStat electricity / fuels | `sistat --tables 1817601S,1818001S,1817607S` | monthly electricity balance, consumption by municipality | 2000s→ | – | ✅ |

## 7. Mobility, socio-economic and calendar covariates

| Source | Script | Content | Coverage | Auth | Status |
|---|---|---|---|---|---|
| **Calendar** (computed) | `calendar` | public holiday, work-free day, weekend, DST, days to Easter | 1990 → +2 years | – | ✅ verified against the OPSI official list |
| School holidays | `calendar --school` | school holidays, with the east/west winter-break split | 2019→ | – | ✅ |
| **DRSI traffic: PLDP** | `traffic --what pldp` | annual average daily traffic per counting site × 9 vehicle classes (~980 sites) | annual, CSV 2018→ (xls 1997–2017 stored raw) | – | ✅ |
| DRSI bicycle counters | `traffic --what bikes` | daily cyclists at ~36 sites | daily, 2025 | – | ✅ |
| **NAP real-time traffic counters** | `traffic --what nap --loop-minutes 15` | vehicles/h, speed, gap, occupancy per lane, all DARS/DRSI counters | 5-min live only: **we build the archive** | NAP_USERNAME/PASSWORD (free registration at nap.si) | 🧪 |
| SiStat motorway traffic | `sistat --tables 2284803S,2284804S` | monthly vehicles per motorway counting place | 2022→ | – | ✅ |
| SiStat mortality / natality | `sistat --tables 05L1018S,05J1031S` | **daily** deaths and births | 2000→ | – | ✅ |
| SiStat tourism, industry, CPI, employment, retail, construction | `sistat` (default table set) | monthly, national / regional / municipal | 2000s→ | – | ✅ |
| Eurostat | `eurostat` | weekly deaths, monthly heating/cooling degree days (**incl. all 12 NUTS3**, 1980→), electricity and gas supply, STS indices, unemployment, sentiment, HICP | weekly / monthly | – | ✅ |
| Hourly DRSI counts, historical | 📝 | not public; request from DRSI (gp.drsi@gov.si) | | request | 📝 |

## 8. Satellite / Earth observation and static layers

| Source | Script | Content | Coverage | Auth | Status |
|---|---|---|---|---|---|
| **MODIS / VIIRS** (ORNL DAAC) | `modis_ornl` | NDVI/EVI (250 m, 16-day), LST day/night (1 km, 8-day), LAI/FPAR, ET, GPP at points | 2000→ | – | ✅ |
| **Sentinel-2 NDVI, Sentinel-1 backscatter** (CDSE Statistical API) | `cdse_stats --products s2_ndvi,s1_vv` | per statistical region: mean, std and percentiles; cloud-masked | P10D / P6D, 2015/2017→ | CDSE_CLIENT_ID/SECRET | 🧪 |
| CLMS Global Land (NDVI 300 m, LAI, SWI, snow, lake water temperature), HR-VPP | 📝 via openEO `aggregate_spatial` | | 2014→ | CDSE account | 📝 |
| **Copernicus Marine** (Adriatic near Koper) | `cmems` | SST L4, sea-surface height, waves (reanalysis + NRT) | 1982/1987/1993→ | CMEMS account | 🧪 |
| **EMSC earthquakes** | `seismic` | event list for the SI box, plus daily counts and max magnitude | 1998→ | – | ✅ |
| **Static** | `static` | NUTS 0–3 and LAU (212 municipalities) boundaries, Copernicus DEM 30 m tiles, HydroBASINS, HydroRIVERS, E-OBS elevation | – | – | ✅ |
| CORINE land cover, EU-Hydro | 📝 | CLMS download needs a service key | | CLMS key | 📝 |
| Published SI research datasets (EO dataset by Koprivec, Kenda et al., and others) | *being researched* | | | | 📝 |

---

## 9. Inventory: downloaded data on sentinel

*To be filled by `python -m soca_fm.ingest inventory` after bulk downloads (series count, rows, time span and size per source).*

## 10. Credentials needed (put in `configs/secrets.env` on sentinel)

| Variable | Where to get it | Unlocks |
|---|---|---|
| `ENTSOE_TOKEN` | transparency.entsoe.eu account, then e-mail transparency@entsoe.eu "Restful API access" | ENTSO-E load forecasts, reservoirs, … |
| `CDSAPI_KEY` | ECMWF account → personal access token (same for CDS/ADS/EWDS); accept each dataset's licence | ERA5 timeseries, EFAS/GloFAS, CAMS forecasts and reanalysis |
| `CDSE_CLIENT_ID` / `CDSE_CLIENT_SECRET` | dataspace.copernicus.eu → Sentinel Hub dashboard → OAuth client | Sentinel-2/1/5P regional statistics |
| `COPERNICUSMARINE_SERVICE_USERNAME` / `_PASSWORD` | marine.copernicus.eu registration | CMEMS SST / sea level / waves |
| `NAP_USERNAME` / `NAP_PASSWORD` | nap.si B2B registration | live traffic counters |
| `OPEN_METEO_API_KEY` (optional) | open-meteo.com paid plan | commercial use of Open-Meteo |

## 11. Licences (summary)

- **"Vir: ARSO"** attribution for ARSO data.
- **CC BY 4.0** for EEA, Eurostat, SiStat/OPSI, Copernicus, ECMWF open data and energy-charts prices.
- **Open-Meteo**: data CC BY 4.0, but the free API is **non-commercial**. For a licence-clean pipeline, prefer CDS ERA5 for production.
- **ENTSO-E**: attribution.
- **EMSC, NASA**: attribution.
