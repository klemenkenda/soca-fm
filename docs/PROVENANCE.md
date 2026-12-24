# SOČA-FM data provenance

*Generated 2026-12-19 18:57 UTC by `python -m soca_fm.ingest provenance --report` from `D:\Users\Klemen\soca-fm\data` on sentinel. Do not edit by hand: change the `PROVENANCE` dict in the source module (see D-021) and regenerate.*

**How to read the retrieval columns.** Times are UTC. *recorded*: from retrieval records written while downloading (request times, code commit, SHA-256). *reconstructed*: the files were written by code that predates retrieval records (D-021); first/last are the earliest creation and latest modification time of the source's files on the download host, and each file has a SHA-256 and MD5 in `data/provenance/<source>/backfill-<host>.jsonl`. Exact requests for those files follow from the module code at the time and the logs in `data/logs`.

## Summary

| Source | Publisher | Licence | First retrieved | Last retrieved | Files | Basis | Watch |
|---|---|---|---|---|---:|---|---|
| [arso_hydro](#arso_hydro) | Agencija Republike Slovenije za okolje | [CC BY 4.0](https://podatki.gov.si/dataset/hidroloski-monitoring-podzemnih-voda-meritve-gladine-podzemne-vode) | 2026-12-18 01:24 | 2026-12-18 16:09 | 1,550 | reconstructed |  |
| [arso_live](#arso_live) | Agencija Republike Slovenije za okolje | [CC BY 4.0](https://podatki.gov.si/dataset/podatki-o-meritvah-na-samodejnih-meteoroloskih-postajah) | 2026-12-18 01:48 | 2026-12-19 18:51 | 168 | reconstructed + recorded |  |
| [arso_meteo](#arso_meteo) | Agencija Republike Slovenije za okolje | [CC BY 4.0](https://podatki.gov.si/dataset/podatki-o-meritvah-na-samodejnih-meteoroloskih-postajah) | 2026-12-18 01:23 | 2026-12-19 18:51 | 5,712 | reconstructed + recorded |  |
| [arso_potresi](#arso_potresi) | Agencija Republike Slovenije za okolje | [not stated (feed); ARSO data on OPSI: CC BY 4.0](https://podatki.gov.si/dataset/drzavna-mreza-potresnih-opazovalnic) | 2026-12-19 11:04 | 2026-12-19 13:00 | 9 | reconstructed + recorded | ⚠ [see below](#licence-conditions-to-watch) |
| [borzen](#borzen) | Borzen, d.o.o. | [not stated by the publisher](https://ot.borzen.si/Domov/Podatki-trga) | 2026-12-18 16:20 | 2026-12-19 04:20 | 22 | reconstructed | ⚠ [see below](#licence-conditions-to-watch) |
| [calendar](#calendar) | Ministrstvo za javno upravo | [CC BY 4.0](https://podatki.gov.si/dataset/seznam-praznikov-in-dela-prostih-dni-v-republiki-sloveniji) | 2026-12-18 01:23 | 2026-12-18 01:23 | 4 | reconstructed | ⚠ [see below](#licence-conditions-to-watch) |
| [cdse_stats](#cdse_stats) | Copernicus Data Space Ecosystem | [Copernicus Sentinel terms](https://sentinels.copernicus.eu/documents/247904/690755/Sentinel_Data_Legal_Notice) | 2026-12-18 10:52 | 2026-12-18 11:13 | 121 | reconstructed |  |
| [cmems](#cmems) | Copernicus Marine Service | [Copernicus Marine licence](https://marine.copernicus.eu/user-corner/service-commitments-and-licence) | 2026-12-18 14:58 | 2026-12-18 15:11 | 357 | reconstructed |  |
| [copernicus_cds](#copernicus_cds) | Copernicus Climate Change Service | [CC BY 4.0; CEMS-FLOODS licence](https://cds.climate.copernicus.eu/datasets/reanalysis-era5-land-timeseries) | 2026-12-18 10:46 | 2026-12-19 18:55 | 382 | reconstructed + recorded |  |
| [ecmwf_opendata](#ecmwf_opendata) | European Centre for Medium-Range Weather Forecasts | [CC BY 4.0](https://www.ecmwf.int/en/terms-use) | 2026-12-18 01:24 | 2026-12-19 05:05 | 1,439 | reconstructed |  |
| [eea_aq](#eea_aq) | European Environment Agency | [CC BY 4.0](https://www.eea.europa.eu/en/legal-notice) | 2026-12-18 01:24 | 2026-12-18 13:57 | 550 | reconstructed |  |
| [elektro_ljubljana](#elektro_ljubljana) | Elektro Ljubljana, d.d. | [published as open data on podatki.gov.si](https://podatki.gov.si/dataset/a5618ff9-429b-44c8-8a31-b439437ca7b4) | 2026-12-19 13:24 | 2026-12-19 13:24 | 2 | recorded | ⚠ [see below](#licence-conditions-to-watch) |
| [eles](#eles) | ELES, d.o.o. | [not stated by the publisher](https://www.eles.si/prevzem-in-proizvodnja) | 2026-12-18 16:01 | 2026-12-19 13:24 | 20 | reconstructed + recorded | ⚠ [see below](#licence-conditions-to-watch) |
| [eles_slovenija](#eles_slovenija) | ELES, d.o.o. | [not stated by the publisher](https://www.eles.si/podatki-slovenija) | 2026-12-19 12:54 | 2026-12-19 13:01 | 97 | recorded | ⚠ [see below](#licence-conditions-to-watch) |
| [energy_charts](#energy_charts) | Fraunhofer Institute for Solar Energy Systems ISE | [CC BY 4.0](https://api.energy-charts.info/) | 2026-12-18 01:23 | 2026-12-18 02:35 | 424 | reconstructed |  |
| [entsoe](#entsoe) | ENTSO-E | [ENTSO-E Transparency Platform terms](https://www.entsoe.eu/news/2019/02/01/tsos-increase-number-of-open-data-available-through-entso-e-s-transparency-platform/) | 2026-12-18 11:31 | 2026-12-19 18:55 | 629 | reconstructed + recorded | ⚠ [see below](#licence-conditions-to-watch) |
| [entsog](#entsog) | ENTSOG | [ENTSOG terms of use](https://transparency.entsog.eu/pdf/Terms_and_Conditions_of_Use.pdf) | 2026-12-18 16:32 | 2026-12-18 16:32 | 7 | reconstructed | ⚠ [see below](#licence-conditions-to-watch) |
| [eo_sites](#eo_sites) | Google Earth Engine | [Copernicus Sentinel terms; USGS public domain; CC BY 4.0](https://earthengine.google.com/terms/) | 2026-12-18 22:38 | 2026-12-19 04:41 | 430 | reconstructed | ⚠ [see below](#licence-conditions-to-watch) |
| [eobs](#eobs) | Copernicus Climate Change Service | [ECA&D policy, non-commercial](https://www.ecad.eu/download/ensembles/download.php) | 2026-12-18 01:50 | 2026-12-18 02:25 | 17 | reconstructed | ⚠ [see below](#licence-conditions-to-watch) |
| [eurostat](#eurostat) | Eurostat | [CC BY 4.0](https://ec.europa.eu/eurostat/help/copyright-notice) | 2026-12-18 02:35 | 2026-12-18 16:32 | 14 | reconstructed |  |
| [gee](#gee) | Google Earth Engine | [NASA open data; Copernicus Sentinel terms](https://earthengine.google.com/terms/) | 2026-12-18 11:49 | 2026-12-18 14:28 | 2,601 | reconstructed | ⚠ [see below](#licence-conditions-to-watch) |
| [gie](#gie) | Gas Infrastructure Europe | [GIE API data usage: data can be used or repackaged in any way, naming GIE as the source is mandatory](https://agsi.gie.eu/account) | 2026-12-19 11:47 | 2026-12-19 11:49 | 16 | recorded | ⚠ [see below](#licence-conditions-to-watch) |
| [goriva](#goriva) | goriva.si | [not stated (prices); CC BY 4.0 (Oil Bulletin)](https://commission.europa.eu/legal-notice_en) | 2026-12-18 15:03 | 2026-12-18 15:20 | 14 | reconstructed | ⚠ [see below](#licence-conditions-to-watch) |
| [jao](#jao) | JAO, Joint Allocation Office S.A. | [JAO terms of use](https://www.jao.eu/terms-conditions) | 2026-12-19 11:11 | 2026-12-19 11:25 | 52 | reconstructed | ⚠ [see below](#licence-conditions-to-watch) |
| [lightning](#lightning) | EUMETSAT | [CC BY 4.0](https://user.eumetsat.int/resources/user-guides/data-registration-and-licensing) | 2026-12-19 18:22 | 2026-12-19 18:52 | 6 | recorded |  |
| [modis_ornl](#modis_ornl) | ORNL DAAC | [NASA open data](https://www.earthdata.nasa.gov/engage/open-data-services-software-policies/data-use-guidance) | 2026-12-18 02:03 | 2026-12-18 02:03 | 1 | reconstructed |  |
| [nap](#nap) | NAP, Nacionalna točka dostopa | [NAP B2B terms](https://www.nap.si/en) | 2026-12-18 11:37 | 2026-12-19 18:45 | 1,851 | reconstructed + recorded | ⚠ [see below](#licence-conditions-to-watch) |
| [nasa_power](#nasa_power) | NASA Langley Research Center, POWER project | [NASA open data](https://power.larc.nasa.gov/docs/referencing/) | 2026-12-18 01:27 | 2026-12-19 17:46 | 65 | reconstructed + recorded |  |
| [nib_buoy](#nib_buoy) | Nacionalni inštitut za biologijo | [not stated by the publisher](https://www.nib.si/mbp/en/oceanographic-data-and-measurements/buoy-2) | 2026-12-18 15:53 | 2026-12-18 16:08 | 226 | reconstructed | ⚠ [see below](#licence-conditions-to-watch) |
| [open_meteo](#open_meteo) | Open-Meteo | [CC BY 4.0 data; free API non-commercial](https://open-meteo.com/en/terms) | 2026-12-18 02:10 | 2026-12-19 08:17 | 373 | reconstructed | ⚠ [see below](#licence-conditions-to-watch) |
| [plants_live](#plants_live) | Dravske elektrarne Maribor d.o.o. | [not stated (DEM); NEK legal notice](https://www.nek.si/pravna-obvestila) | 2026-12-19 11:11 | 2026-12-19 18:45 | 3 | reconstructed + recorded | ⚠ [see below](#licence-conditions-to-watch) |
| [police_accidents](#police_accidents) | Policija | [CC BY 4.0](https://podatki.gov.si/dataset/mnzpprometne-nesrece-od-leta-2009-dalje) | 2026-12-18 01:47 | 2026-12-18 01:47 | 37 | reconstructed |  |
| [published](#published) | Various authors | [CC BY 4.0, Nova Gorica traffic CC BY-NC 4.0 (per dataset)](https://zenodo.org/) | 2026-12-18 01:27 | 2026-12-18 17:07 | 57 | reconstructed |  |
| [radioaktivnost](#radioaktivnost) | Uprava Republike Slovenije za jedrsko varnost | [not stated by the publisher](https://www.radioaktivnost.si/rvo_public/RVO/BasicInformation) | 2026-12-19 13:24 | 2026-12-19 18:37 | 1,205 | recorded | ⚠ [see below](#licence-conditions-to-watch) |
| [seismic](#seismic) | EMSC | [CC BY 4.0](https://www.seismicportal.eu/fdsn-wsevent.html) | 2026-12-18 02:36 | 2026-12-19 17:56 | 59 | reconstructed + recorded |  |
| [sensor_community](#sensor_community) | Sensor.Community and its contributors | [Database Contents License](https://opendatacommons.org/licenses/dbcl/1-0/) | 2026-12-19 13:24 | 2026-12-19 18:57 | 981 | recorded | ⚠ [see below](#licence-conditions-to-watch) |
| [sistat](#sistat) | Statistični urad Republike Slovenije | [CC BY 4.0](https://podatki.gov.si/dataset/surs1817601s) | 2026-12-18 02:35 | 2026-12-18 02:35 | 15 | reconstructed |  |
| [sos112](#sos112) | Uprava RS za zaščito in reševanje | [not stated](https://spin3.sos112.si/javno/porocilo) | 2026-12-19 18:51 | 2026-12-19 18:57 | 45 | recorded |  |
| [static](#static) | Eurostat GISCO | [per layer (GISCO, Copernicus DEM, HydroSHEDS, E-OBS)](https://ec.europa.eu/eurostat/web/gisco/geodata/administrative-units) | 2026-12-18 02:36 | 2026-12-18 02:37 | 16 | reconstructed | ⚠ [see below](#licence-conditions-to-watch) |
| [sunseed](#sunseed) | Elektro Primorska d.d. | [no licence text with the data](https://cordis.europa.eu/project/id/619437) | 2026-12-19 11:21 | 2026-12-19 11:22 | 14 | reconstructed + recorded | ⚠ [see below](#licence-conditions-to-watch) |
| [traffic](#traffic) | Direkcija RS za infrastrukturo | [CC BY 4.0](https://podatki.gov.si/dataset/pldp-karte-prometnih-obremenitev) | 2026-12-18 02:35 | 2026-12-19 18:45 | 247 | reconstructed + recorded | ⚠ [see below](#licence-conditions-to-watch) |

## Licence conditions to watch

Before publishing the corpus, a model trained on it, or a commercial use, settle these (from `PROVENANCE['watch']`):

- **arso_potresi**: no licence stated for the earthquake feed: research use with 'Vir: ARSO'; confirm with ARSO before redistributing
- **borzen**: no licence stated: research use with attribution; ask Borzen before redistributing
- **calendar**: share-alike: OpenHolidays data is ODbL 1.0
- **elektro_ljubljana**: no specific licence named: credit Elektro Ljubljana and podatki.gov.si
- **eles**: no licence stated: research use with attribution; ask ELES before redistributing
- **eles_slovenija**: no licence stated: research use with attribution; ask ELES before redistributing
- **eles_slovenija**: undocumented interface: can break when ELES changes the report
- **entsoe**: re-use without permission only for data on ENTSO-E's free re-use list
- **entsog**: ENTSOG terms of use: check before redistributing
- **eo_sites**: fetched under a noncommercial Earth Engine project (platform terms; the data is open)
- **eobs**: non-commercial only (ECA&D data policy)
- **gee**: fetched under a noncommercial Earth Engine project (platform terms; the data is open)
- **gie**: naming GIE as the data source is mandatory
- **goriva**: no licence stated for goriva.si prices or the goriva-data repository
- **jao**: JAO terms: research use allowed, reproduction rights reserved; ask before redistributing
- **nap**: NAP B2B registration terms; no public licence
- **nib_buoy**: no licence stated: research use with attribution; ask NIB before redistributing
- **open_meteo**: non-commercial only: free Open-Meteo API (data itself CC BY 4.0)
- **plants_live**: no licence stated (DEM); NEK: no redistribution for commercial purposes
- **radioaktivnost**: no licence stated: credit URSJV, ask before redistributing
- **radioaktivnost**: undocumented interface: can change
- **sensor_community**: uncalibrated low-cost sensors: not comparable with reference stations
- **static**: non-commercial only for the E-OBS elevation layer (ECA&D data policy)
- **sunseed**: no licence stated: clear with Elektro Primorska before redistributing the load data
- **sunseed**: Dark Sky terms restricted redistribution of API data: check before redistributing the weather series
- **traffic**: NAP live counters under NAP B2B registration terms

## Sources

### arso_hydro

ARSO rivers/sea/groundwater: validated daily archive (1900s→2024) + hourly recent pages

- **Publisher:** Agencija Republike Slovenije za okolje (ARSO, Slovenian Environment Agency)
- **Landing page:** https://vode.arso.gov.si/hidarhiv/
- **Endpoints used by the downloader:** `https://vode.arso.gov.si/hidarhiv`, `https://www.arso.gov.si/vode/podatki/`, `https://www.arso.gov.si/xml/vode/hidro_podatki_zadnji.xml`, `https://gis.arso.gov.si/geoserver/ows`, `https://gis.arso.gov.si/related/atom/inspire/data/SI.ARSO.HIDR_MER_POV_VOD.zip`, `https://gis.arso.gov.si/related/atom/inspire/data/SI.ARSO.HID_MON_PODZ_VOD.zip`, `https://download.geonames.org/export/dump/SI.zip`
- **Licence:** CC BY 4.0 (ARSO lists its monitoring data on OPSI as 'Priznanje avtorstva (CC BY 4.0)', no restrictions, cite the source); the ARSO pages themselves state no licence (https://podatki.gov.si/dataset/hidroloski-monitoring-podzemnih-voda-meritve-gladine-podzemne-vode)
- **Attribution:** Vir: ARSO. Approximate station positions: GeoNames (CC BY 4.0), https://www.geonames.org
- **Notes:** Validated archive (hidarhiv) lags about one year; the AMP pages ('recent') hold the last 30 days only, so the sub-daily archive is built from our own repeated retrievals (see provenance records).
- **Retrieved:** 2026-12-18 01:24 → 2026-12-18 16:09 UTC, 1,550 files (reconstructed; records: backfill 1,549, metadata 1)
- **Links and licence checked:** 2026-12-19

### arso_live

Snapshot ARSO rolling feeds (7-day hourly AQ, latest meteo obs, latest hydro) into an archive

- **Publisher:** Agencija Republike Slovenije za okolje (ARSO, Slovenian Environment Agency)
- **Landing page:** https://meteo.arso.gov.si/met/sl/weather/observ/surface/
- **Documentation:** https://www.arso.gov.si/zrak/kakovost%20zraka/podatki/
- **Endpoints used by the downloader:** `https://www.arso.gov.si/xml/zrak/ones_zrak_urni_podatki_zadnji.xml`, `https://www.arso.gov.si/xml/zrak/ones_zrak_urni_podatki_7dni.xml`, `https://www.arso.gov.si/xml/zrak/ones_zrak_dnevni_podatki_zadnji.xml`, `https://meteo.arso.gov.si/uploads/probase/www/observ/surface/text/sl/observationAms_si_latest.xml`, `https://www.arso.gov.si/xml/vode/hidro_podatki_zadnji.xml`
- **Licence:** CC BY 4.0 (ARSO lists its monitoring data on OPSI as 'Priznanje avtorstva (CC BY 4.0)', no restrictions, cite the source); the ARSO pages themselves state no licence (https://podatki.gov.si/dataset/podatki-o-meritvah-na-samodejnih-meteoroloskih-postajah)
- **Attribution:** Vir: ARSO
- **Notes:** Rolling feeds (latest value, 7-day AQ window): the archive exists only through our own polling, so the provenance records are the only evidence of when each value was seen.
- **Retrieved:** 2026-12-18 01:48 → 2026-12-19 18:51 UTC, 168 files (reconstructed + recorded; records: backfill 101, derived 33, download 33, metadata 1); code 50a053c, 6ffff84, 74722bb, 7ac565a
- **Links and licence checked:** 2026-12-19

### arso_meteo

ARSO station archive: 10/30-min automatic stations (1990s→), daily/monthly climate (1948→)

- **Publisher:** Agencija Republike Slovenije za okolje (ARSO, Slovenian Environment Agency)
- **Landing page:** https://meteo.arso.gov.si/met/sl/archive/
- **Endpoints used by the downloader:** `https://meteo.arso.gov.si/webmet/archive`
- **Licence:** CC BY 4.0 (ARSO lists its monitoring data on OPSI as 'Priznanje avtorstva (CC BY 4.0)', no restrictions, cite the source); the ARSO pages themselves state no licence (https://podatki.gov.si/dataset/podatki-o-meritvah-na-samodejnih-meteoroloskih-postajah)
- **Attribution:** Vir: ARSO
- **Retrieved:** 2026-12-18 01:23 → 2026-12-19 18:51 UTC, 5,712 files (reconstructed + recorded; records: backfill 1,695, download 47, empty 3,969, metadata 1); code db9bda0
- **Links and licence checked:** 2026-12-19

### arso_potresi

ARSO earthquake feed (last ~30 days) → event archive + daily count / max magnitude

- **Publisher:** Agencija Republike Slovenije za okolje (ARSO), Urad za seizmologijo
- **Landing page:** https://www.arso.gov.si/potresi/
- **Documentation:** https://potresi.arso.gov.si/
- **Endpoints used by the downloader:** `https://potresi.arso.gov.si/sc/potresi/public`
- **Licence:** not stated for the event feed. ARSO lists its seismic station network on OPSI as CC BY 4.0 ('Priznanje avtorstva'), as it does its other monitoring data, but that listing covers station locations only (https://podatki.gov.si/dataset/drzavna-mreza-potresnih-opazovalnic)
- **Attribution:** Vir: ARSO, Urad za seizmologijo (https://potresi.arso.gov.si)
- **Notes:** Rolling ~30-day feed without history: the archive exists only through our daily runs, and the raw JSON of every run is kept in files/feed/. Earlier years: `seismic` (EMSC).
- **Retrieved:** 2026-12-19 11:04 → 2026-12-19 13:00 UTC, 9 files (reconstructed + recorded; records: backfill 4, derived 9, download 3, metadata 1); code 7ac565a, cd5ca67
- **Links and licence checked:** 2026-12-19

### borzen

Borzen market operator: imbalance prices (2020->), balancing platform index, D+1 production/consumption forecast

- **Publisher:** Borzen, d.o.o. (Slovenian electricity market operator)
- **Landing page:** https://ot.borzen.si/Domov/Podatki-trga
- **Endpoints used by the downloader:** `https://ot.borzen.si/DesktopModules/Borzen/WebService/MarketData/MarketDataService.asmx/`
- **Licence:** not stated by the publisher (https://ot.borzen.si/Domov/Podatki-trga)
- **Attribution:** Vir: Borzen, d.o.o., https://www.borzen.si
- **Notes:** No licence or re-use terms found on borzen.si. Treated as research use with attribution; ask Borzen before redistributing the data.
- **Retrieved:** 2026-12-18 16:20 → 2026-12-19 04:20 UTC, 22 files (reconstructed; records: backfill 21, metadata 1)
- **Links and licence checked:** 2026-12-19

### calendar

Slovenian public holidays, work-free days, weekends, DST (computed locally)

- **Publisher:** Ministrstvo za javno upravo (official holiday list, via OPSI); OpenHolidays API (school holidays)
- **Landing page:** https://podatki.gov.si/dataset/seznam-praznikov-in-dela-prostih-dni-v-republiki-sloveniji
- **Endpoints used by the downloader:** `https://podatki.gov.si/dataset/ada88e06-14a2-49c4-8748-3311822e3585/resource/`, `https://openholidaysapi.org/SchoolHolidays`
- **Licence:** CC BY 4.0 (holiday list, OPSI); ODbL 1.0 (OpenHolidays data, share-alike for databases) (https://podatki.gov.si/dataset/seznam-praznikov-in-dela-prostih-dni-v-republiki-sloveniji)
- **Attribution:** Seznam praznikov in dela prostih dni v Republiki Sloveniji, OPSI (CC BY 4.0); school holidays: OpenHolidays API, https://www.openholidaysapi.org (ODbL 1.0, https://github.com/openpotato/openholidaysapi.data)
- **Notes:** Public holidays are computed locally and only validated against the OPSI list. A redistributed database containing the OpenHolidays school-holiday data must stay under ODbL.
- **Retrieved:** 2026-12-18 01:23 → 2026-12-18 01:23 UTC, 4 files (reconstructed; records: backfill 3, metadata 1)
- **Links and licence checked:** 2026-12-19

### cdse_stats

CDSE Sentinel Hub Statistical API: S2 NDVI, S1 backscatter, S5P NO2/CO per statistical region

- **Publisher:** Copernicus Data Space Ecosystem (European Commission / ESA), Sentinel Hub Statistical API
- **Landing page:** https://dataspace.copernicus.eu/
- **Endpoints used by the downloader:** `https://sh.dataspace.copernicus.eu/api/v1/statistics`, `https://identity.dataspace.copernicus.eu/auth/realms/CDSE/protocol/openid-connect/token`
- **Licence:** Copernicus Sentinel data terms (free, full and open); CDSE terms and conditions (https://sentinels.copernicus.eu/documents/247904/690755/Sentinel_Data_Legal_Notice)
- **Attribution:** Contains modified Copernicus Sentinel data [year], processed with the CDSE Sentinel Hub Statistical API
- **Notes:** CDSE terms: https://dataspace.copernicus.eu/terms-and-conditions
- **Retrieved:** 2026-12-18 10:52 → 2026-12-18 11:13 UTC, 121 files (reconstructed; records: backfill 120, metadata 1)
- **Links and licence checked:** 2026-12-19

### cmems

Copernicus Marine Adriatic subsets near Koper: SST, sea level, sea temperature, waves (reanalysis + NRT)

- **Publisher:** Copernicus Marine Service (Mercator Ocean International)
- **Landing page:** https://data.marine.copernicus.eu/products
- **Endpoints used by the downloader:** `copernicusmarine toolbox: subset() against the Copernicus Marine Data Store`
- **Licence:** Copernicus Marine Service licence (free; attribution required) (https://marine.copernicus.eu/user-corner/service-commitments-and-licence)
- **Attribution:** This study has been conducted using E.U. Copernicus Marine Service Information; product DOIs below (guidance: https://help.marine.copernicus.eu/en/articles/4444611-how-to-cite-or-reference-copernicus-marine-products-and-services)
- **Product `cmems_SST_MED_SST_L4_REP_OBSERVATIONS_010_021`:** E.U. Copernicus Marine Service (2015). Mediterranean Sea - High Resolution L4 Sea Surface Temperature Reprocessed. Mercator Ocean International. https://doi.org/10.48670/moi-00173
- **Product `cmems_obs-sst_med_phy_nrt_l4-0.063deg_P1D-m`:** E.U. Copernicus Marine Service (2015). Mediterranean Sea High Resolution and Ultra High Resolution Sea Surface Temperature Analysis (SST_MED_PHY_L4_NRT_010_004). Mercator Ocean International. https://doi.org/10.48670/moi-00172
- **Product `cmems_mod_med_phy-ssh_my_4.2km_PT1H-m, cmems_mod_med_phy-temp_my_4.2km_P1D-m`:** E.U. Copernicus Marine Service (2025). Mediterranean Sea Physics Reanalysis (MEDSEA_MULTIYEAR_PHY_006_004). Mercator Ocean International. https://doi.org/10.48670/mds-00375
- **Product `cmems_mod_med_wav_my_4.2km_PT1H-i`:** E.U. Copernicus Marine Service (2025). Mediterranean Sea Waves Reanalysis (MEDSEA_MULTIYEAR_WAV_006_012). Mercator Ocean International. https://doi.org/10.48670/mds-00376
- **Product `cmems_mod_med_phy-ssh_anfc_4.2km_PT15M-i`:** E.U. Copernicus Marine Service (2025). Mediterranean Sea Physics Analysis and Forecast (MEDSEA_ANALYSISFORECAST_PHY_006_013). Mercator Ocean International. https://doi.org/10.48670/mds-00359
- **Notes:** Dataset-to-product mapping and DOIs from the Copernicus Marine STAC catalogue; cite the product version actually used (the dataset id is part of every retrieval record).
- **Retrieved:** 2026-12-18 14:58 → 2026-12-18 15:11 UTC, 357 files (reconstructed; records: backfill 356, metadata 1)
- **Links and licence checked:** 2026-12-19

### copernicus_cds

CDS/ADS/EWDS: ERA5(-Land) point series, EFAS/GloFAS discharge (hist + issued fc), CAMS AQ issued forecasts

- **Publisher:** Copernicus Climate Change Service (C3S), Atmosphere Monitoring Service (CAMS) and Emergency Management Service (CEMS), implemented by ECMWF
- **Landing page:** https://cds.climate.copernicus.eu/
- **Endpoints used by the downloader:** `https://cds.climate.copernicus.eu/api`, `https://ads.atmosphere.copernicus.eu/api`, `https://ewds.climate.copernicus.eu/api`
- **Licence:** CC BY 4.0 (ERA5 and CAMS datasets); CEMS-FLOODS datasets licence (EFAS, GloFAS) (https://cds.climate.copernicus.eu/datasets/reanalysis-era5-land-timeseries)
- **Attribution:** Cite each dataset by its DOI (products below); licence per dataset from the CDS/ADS/EWDS catalogue
- **Product `reanalysis-era5-land-timeseries`:** C3S (2025). ERA5 Land hourly time-series data from 1950 to present. ECMWF. https://doi.org/10.24381/ee82e357 (CC BY 4.0)
- **Product `reanalysis-era5-single-levels-timeseries`:** C3S (2025). ERA5 hourly time-series data on single levels from 1940 to present. ECMWF. https://doi.org/10.24381/1cf1ad76 (CC BY 4.0)
- **Product `cams-solar-radiation-timeseries`:** Copernicus Atmosphere Monitoring Service (2020). CAMS solar radiation time-series. ECMWF. https://doi.org/10.24381/5cab0912 (CC BY 4.0)
- **Product `cams-europe-air-quality-forecasts`:** Copernicus Atmosphere Monitoring Service (2020). CAMS European air quality forecasts. ECMWF. https://doi.org/10.24381/a4005cee (CC BY 4.0)
- **Product `cams-europe-air-quality-reanalyses`:** Copernicus Atmosphere Monitoring Service (2021). CAMS European air quality reanalyses. ECMWF. https://doi.org/10.24381/7cc0465a (CC BY 4.0)
- **Product `efas-historical`:** Wetterhall, F. (2019). River discharge and related historical data from the European Flood Awareness System. ECMWF. https://doi.org/10.24381/cds.e3458969 (CEMS-FLOODS datasets licence)
- **Product `efas-forecast`:** Wetterhall, F. (2019). River discharge and related forecasted data by the European Flood Awareness System. ECMWF. https://doi.org/10.24381/cds.9f696a7a (CEMS-FLOODS datasets licence)
- **Product `cems-glofas-historical`:** Zsoter, E. (2019). River discharge historical data from the Global Flood Awareness System. ECMWF. https://doi.org/10.24381/cds.a4fdd6b9 (CEMS-FLOODS datasets licence)
- **Notes:** Licences, DOIs and titles from the CDS/ADS/EWDS catalogue API (api/catalogue/v1/collections/<id>).
- **Retrieved:** 2026-12-18 10:46 → 2026-12-19 18:55 UTC, 382 files (reconstructed + recorded; records: backfill 350, download 31, metadata 1); code 67590f5
- **Links and licence checked:** 2026-12-19

### ecmwf_opendata

ECMWF IFS/AIFS open-data forecasts as issued (2023-01→), selected surface fields via byte ranges

- **Publisher:** European Centre for Medium-Range Weather Forecasts (ECMWF)
- **Landing page:** https://www.ecmwf.int/en/forecasts/datasets/open-data
- **Endpoints used by the downloader:** `https://ecmwf-forecasts.s3.eu-central-1.amazonaws.com`
- **Licence:** CC BY 4.0 and the ECMWF Terms of Use (https://www.ecmwf.int/en/terms-use)
- **Attribution:** Source: ECMWF open data, https://www.ecmwf.int (CC BY 4.0); fields cropped to Slovenia and converted to time series
- **Retrieved:** 2026-12-18 01:24 → 2026-12-19 05:05 UTC, 1,439 files (reconstructed; records: backfill 1,439)
- **Links and licence checked:** 2026-12-19

### eea_aq

EEA air quality (ARSO-reported) for all SI sampling points: PM10, PM2.5, NO2, O3, SO2, CO, benzene (2002→)

- **Publisher:** European Environment Agency (EEA); Slovenian data reported by ARSO under the Ambient Air Quality Directives
- **Landing page:** https://eeadmz1-downloads-webapp.azurewebsites.net/
- **Endpoints used by the downloader:** `https://eeadmz1-downloads-api-appservice.azurewebsites.net/ParquetFile/urls`, `https://discomap.eea.europa.eu/map/fme/metadata/PanEuropean_metadata.csv`, `https://toar-data.fz-juelich.de/api/v2/stationmeta/`
- **Licence:** CC BY 4.0 (EEA); station coordinates from TOAR-II also CC BY 4.0 (https://www.eea.europa.eu/en/legal-notice)
- **Attribution:** European Environment Agency, Air Quality Download Service (data reported by ARSO). Station coordinates where EEA has none: TOAR-II database, https://toar-data.fz-juelich.de (terms: https://toar-data.fz-juelich.de/footer/terms-of-use.html)
- **Retrieved:** 2026-12-18 01:24 → 2026-12-18 13:57 UTC, 550 files (reconstructed; records: backfill 549, metadata 1)
- **Links and licence checked:** 2026-12-19

### elektro_ljubljana

Elektro Ljubljana: 15-min network load by customer group and supply from the transmission grid (2024)

- **Publisher:** Elektro Ljubljana, d.d.
- **Landing page:** https://podatki.gov.si/dataset/a5618ff9-429b-44c8-8a31-b439437ca7b4
- **Endpoints used by the downloader:** `https://podatki.gov.si/api/3/action/package_search`
- **Licence:** published as open data on podatki.gov.si; no specific licence given (https://podatki.gov.si/dataset/a5618ff9-429b-44c8-8a31-b439437ca7b4)
- **Attribution:** Vir: Elektro Ljubljana, d.d., podatki.gov.si
- **Notes:** Published for the research community. The publisher takes no responsibility for accuracy; loads of places without a smart meter are estimated.
- **Retrieved:** 2026-12-19 13:24 → 2026-12-19 13:24 UTC, 2 files (recorded; records: download 2); code aa6e156
- **Links and licence checked:** 2026-12-19

### eles

ELES transmission grid: hourly production/offtake (actual + day-ahead forecast), NEK/thermal/hydro since 2015

- **Publisher:** ELES, d.o.o. (Slovenian electricity transmission system operator)
- **Landing page:** https://www.eles.si/prevzem-in-proizvodnja
- **Endpoints used by the downloader:** `https://www.eles.si/prevzem-in-proizvodnja`, `https://www.eles.si/obratovanje-prenosnega-omrezja`
- **Licence:** not stated by the publisher (https://www.eles.si/prevzem-in-proizvodnja)
- **Attribution:** Vir: ELES, d.o.o., https://www.eles.si
- **Notes:** No licence or re-use terms found on eles.si. Treated as research use with attribution; ask ELES before redistributing the data.
- **Retrieved:** 2026-12-18 16:01 → 2026-12-19 13:24 UTC, 20 files (reconstructed + recorded; records: backfill 14, derived 4, download 1, metadata 1); code aa6e156
- **Links and licence checked:** 2026-12-19

### eles_slovenija

ELES Podatki Slovenija: 15-min offtake per distribution company and production by source, since 2023

- **Publisher:** ELES, d.o.o. (Slovenian electricity transmission system operator)
- **Landing page:** https://www.eles.si/podatki-slovenija
- **Endpoints used by the downloader:** `https://www.eles.si/podatki-slovenija`, `https://wabi-north-europe-o-primary-api.analysis.windows.net/public/reports/querydata`
- **Licence:** not stated by the publisher (https://www.eles.si/podatki-slovenija)
- **Attribution:** Vir: ELES, d.o.o., https://www.eles.si/podatki-slovenija
- **Notes:** Read through the public queries of the embedded Power BI report; this is not a documented API and can change without notice. No licence or re-use terms found. Treated as research use with attribution; ask ELES before redistributing the data.
- **Retrieved:** 2026-12-19 12:54 → 2026-12-19 13:01 UTC, 97 files (recorded; records: download 97); code 369e475
- **Links and licence checked:** 2026-12-19

### energy_charts

Slovenian electricity load, generation per type, cross-border flows, day-ahead price also of AT, HU and IT-North (energy-charts.info)

- **Publisher:** Fraunhofer Institute for Solar Energy Systems ISE (Energy-Charts)
- **Landing page:** https://www.energy-charts.info/
- **Documentation:** https://api.energy-charts.info/
- **Endpoints used by the downloader:** `https://api.energy-charts.info`
- **Licence:** CC BY 4.0 unless stated otherwise for a series (https://api.energy-charts.info/)
- **Attribution:** Energy-Charts.info, Fraunhofer ISE (CC BY 4.0); prices: Bundesnetzagentur | SMARD.de (CC BY 4.0)
- **Retrieved:** 2026-12-18 01:23 → 2026-12-18 02:35 UTC, 424 files (reconstructed; records: backfill 423, metadata 1)
- **Links and licence checked:** 2026-12-19

### entsoe

ENTSO-E Transparency: SI load (+day-ahead forecast), generation per type and per unit, prices (SI + neighbours), imbalance, flows, exchanges, reservoirs

- **Publisher:** ENTSO-E (European Network of Transmission System Operators for Electricity); data owned by the TSOs (ELES for Slovenia) and other primary owners
- **Landing page:** https://transparency.entsoe.eu/
- **Endpoints used by the downloader:** `https://web-api.tp.entsoe.eu/api`
- **Licence:** Transparency Platform terms. Since 2019 TSO-owned data may be re-used without asking permission; data not on ENTSO-E's 'List of data available for free re-use' needs the owner's permission (https://www.entsoe.eu/news/2019/02/01/tsos-increase-number-of-open-data-available-through-entso-e-s-transparency-platform/)
- **Attribution:** ENTSO-E Transparency Platform, https://transparency.entsoe.eu
- **Notes:** Day-ahead prices come from power exchanges, not TSOs, and may not be on the free re-use list: check the list (Transparency Platform knowledge base) before redistributing derived price data. The platform's static terms pages were not reachable by script on 2026-12-19 (HTTP 400).
- **Retrieved:** 2026-12-18 11:31 → 2026-12-19 18:55 UTC, 629 files (reconstructed + recorded; records: backfill 436, download 227, empty 95, metadata 1); code 9e6ab55, c65604c
- **Links and licence checked:** 2026-12-19

### entsog

ENTSOG: daily gas flows of Plinovodi (SI) at the AT/HR/IT borders and the exit to distribution

- **Publisher:** ENTSOG (European Network of Transmission System Operators for Gas); Slovenian points operated by Plinovodi d.o.o.
- **Landing page:** https://transparency.entsog.eu/
- **Endpoints used by the downloader:** `https://transparency.entsog.eu/api/v1/operationaldatas`
- **Licence:** ENTSOG Transparency Platform Terms and Conditions of Use (https://transparency.entsog.eu/pdf/Terms_and_Conditions_of_Use.pdf)
- **Attribution:** ENTSOG Transparency Platform, https://transparency.entsog.eu
- **Notes:** Terms document located but not yet read in full: check re-use conditions before redistribution.
- **Retrieved:** 2026-12-18 16:32 → 2026-12-18 16:32 UTC, 7 files (reconstructed; records: backfill 6, metadata 1)
- **Links and licence checked:** 2026-12-19

### eo_sites

Satellite series for fixed single-land-cover sites across Slovenia: Sentinel-2, Sentinel-1, Landsat (Earth Engine)

- **Publisher:** Google Earth Engine (processing platform); data: ESA/Copernicus (Sentinel-1, Sentinel-2), USGS (Landsat), Google (Cloud Score+); site outlines from MKGP RABA
- **Landing page:** https://developers.google.com/earth-engine/datasets/catalog
- **Endpoints used by the downloader:** `https://earthengine-highvolume.googleapis.com`
- **Licence:** Sentinel: Copernicus Sentinel data terms. Landsat: USGS, public domain. Cloud Score+: CC BY 4.0. Platform: Earth Engine terms of service (https://earthengine.google.com/terms/)
- **Attribution:** Contains modified Copernicus Sentinel data [year]; Landsat courtesy of the U.S. Geological Survey; processed in Google Earth Engine
- **Cite:** RABA, dejanska raba kmetijskih in gozdnih zemljišč, MKGP, https://rkg.gov.si/arhiv/RABA/ (map of 2026-11-30; licence not checked)
- **Cite:** Perko, D., Ciglič, R. (2024). Landscape typology of Slovenia. PANGAEA. https://doi.org/10.1594/PANGAEA.969025 (CC BY-SA 4.0)
- **Cite:** Gostinčar, P., Stepišnik, U. (2024). Extent and spatial distribution of karst in Slovenia. PANGAEA. https://doi.org/10.1594/PANGAEA.965529 (CC BY 4.0)
- **Cite:** Gorelick, N. et al. (2017). Google Earth Engine. Remote Sens. Environ. https://doi.org/10.1016/j.rse.2017.06.031
- **Product `COPERNICUS/S2_SR_HARMONIZED`:** Copernicus Sentinel-2 L2A; terms: https://sentinels.copernicus.eu/documents/247904/690755/Sentinel_Data_Legal_Notice
- **Product `GOOGLE/CLOUD_SCORE_PLUS/V1/S2_HARMONIZED`:** Pasquarella, V. J., Brown, C. F., Czerwinski, W., Rucklidge, W. J. (2023). Comprehensive Quality Assessment of Optical Satellite Imagery Using Weakly Supervised Video Learning. CC BY 4.0, https://developers.google.com/earth-engine/datasets/catalog/GOOGLE_CLOUD_SCORE_PLUS_V1_S2_HARMONIZED
- **Product `COPERNICUS/S1_GRD`:** Copernicus Sentinel-1 GRD; terms: https://sentinels.copernicus.eu/documents/247904/690755/Sentinel_Data_Legal_Notice
- **Product `LANDSAT/LC08, LC09/C02/T1_L2`:** Earth Resources Observation and Science (EROS) Center (2013). Landsat 8-9 OLI/TIRS Level-2, Collection 2. USGS. https://doi.org/10.5066/P9OGBGM6
- **Product `LANDSAT/LT05, LE07/C02/T1_L2`:** Landsat 5 TM and 7 ETM+ Level-2, Collection 2, USGS (public domain); credit per https://www.usgs.gov/information-policies-and-instructions/acknowledging-or-crediting-usgs
- **Notes:** Site building (scripts/build_eo_sites.py) also uses CORINE Land Cover and JRC Global Surface Water.
- **Retrieved:** 2026-12-18 22:38 → 2026-12-19 04:41 UTC, 430 files (reconstructed; records: backfill 429, metadata 1)
- **Links and licence checked:** 2026-12-19

### eobs

E-OBS v34 0.1° daily gridded obs (T, P, pressure, RH, wind, radiation) at SI points, 1950→

- **Publisher:** Copernicus Climate Change Service (C3S) and ECA&D (KNMI)
- **Landing page:** https://surfobs.climate.copernicus.eu/dataaccess/access_eobs.php
- **Endpoints used by the downloader:** `https://knmi-ecad-assets-prd.s3.amazonaws.com/ensembles/data/Grid_0.1deg_reg_ensemble/`
- **Licence:** ECA&D data policy: strictly non-commercial research and non-commercial education only (https://www.ecad.eu/download/ensembles/download.php)
- **Attribution:** We acknowledge the E-OBS dataset from the EU-FP6 project UERRA (https://www.uerra.eu) and the Copernicus Climate Change Service, and the data providers in the ECA&D project (https://www.ecad.eu)
- **Cite:** Cornes, R. C., van der Schrier, G., van den Besselaar, E. J. M., Jones, P. D. (2018). An Ensemble Version of the E-OBS Temperature and Precipitation Data Sets. J. Geophys. Res. Atmos. https://doi.org/10.1029/2017JD028200
- **Notes:** Version v34.0e. Non-commercial only: a model trained on E-OBS cannot be used commercially without dropping it.
- **Retrieved:** 2026-12-18 01:50 → 2026-12-18 02:25 UTC, 17 files (reconstructed; records: backfill 16, metadata 1)
- **Links and licence checked:** 2026-12-19

### eurostat

Eurostat datasets for SI / SI NUTS3 (weekly deaths, degree days, energy incl. retail prices, STS, labour)

- **Publisher:** Eurostat (European Commission)
- **Landing page:** https://ec.europa.eu/eurostat/data/database
- **Endpoints used by the downloader:** `https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data`
- **Licence:** CC BY 4.0 (https://ec.europa.eu/eurostat/help/copyright-notice)
- **Attribution:** Source: Eurostat, dataset <code> (codes in series.jsonl)
- **Retrieved:** 2026-12-18 02:35 → 2026-12-18 16:32 UTC, 14 files (reconstructed; records: backfill 13, metadata 1)
- **Links and licence checked:** 2026-12-19

### gee

Google Earth Engine zonal stats: MODIS (NDVI, LST, LAI, ET, GPP, snow), Sentinel-1, Sentinel-5P

- **Publisher:** Google Earth Engine (processing platform); data: NASA LP DAAC and NSIDC (MODIS), ESA/Copernicus (Sentinel-1, Sentinel-5P)
- **Landing page:** https://developers.google.com/earth-engine/datasets/catalog
- **Endpoints used by the downloader:** `https://earthengine-highvolume.googleapis.com`
- **Licence:** MODIS: NASA open data, no restrictions. Sentinel: Copernicus Sentinel data terms (free, full and open). Platform: Earth Engine terms of service (noncommercial project) (https://earthengine.google.com/terms/)
- **Attribution:** Contains modified Copernicus Sentinel data [year] processed in Google Earth Engine. MODIS: cite the product DOIs below.
- **Cite:** Gorelick, N. et al. (2017). Google Earth Engine: Planetary-scale geospatial analysis for everyone. Remote Sens. Environ. https://doi.org/10.1016/j.rse.2017.06.031
- **Product `MODIS/061/MOD13Q1`:** Didan, K. (2021). MODIS/Terra Vegetation Indices 16-Day L3 Global 250m SIN Grid V061. NASA EOSDIS LP DAAC. https://doi.org/10.5067/MODIS/MOD13Q1.061
- **Product `MODIS/061/MOD11A1`:** Wan, Z., Hook, S., Hulley, G. (2021). MODIS/Terra Land Surface Temperature/Emissivity Daily L3 Global 1km SIN Grid V061. NASA EOSDIS LP DAAC. https://doi.org/10.5067/MODIS/MOD11A1.061
- **Product `MODIS/061/MCD15A3H`:** Myneni, R., Knyazikhin, Y., Park, T. (2021). MODIS/Terra+Aqua Leaf Area Index/FPAR 4-Day L4 Global 500m SIN Grid V061. NASA EOSDIS LP DAAC. https://doi.org/10.5067/MODIS/MCD15A3H.061
- **Product `MODIS/061/MOD16A2GF`:** Running, S., Mu, Q., Zhao, M. et al. (2021). MODIS/Terra Net Evapotranspiration Gap-Filled 8-Day L4 Global 500m SIN Grid V061. NASA EOSDIS LP DAAC. https://doi.org/10.5067/MODIS/MOD16A2GF.061
- **Product `MODIS/061/MOD17A2H`:** Running, S., Mu, Q., Zhao, M. (2021). MODIS/Terra Gross Primary Productivity 8-Day L4 Global 500m SIN Grid V061. NASA EOSDIS LP DAAC. https://doi.org/10.5067/MODIS/MOD17A2H.061
- **Product `MODIS/061/MOD10A1`:** Hall, D. K., Riggs, G. A. (2021). MODIS/Terra Snow Cover Daily L3 Global 500m SIN Grid, Version 61. NASA NSIDC DAAC. https://doi.org/10.5067/MODIS/MOD10A1.061
- **Product `COPERNICUS/S1_GRD`:** Contains modified Copernicus Sentinel-1 data; terms: https://sentinels.copernicus.eu/documents/247904/690755/Sentinel_Data_Legal_Notice
- **Product `COPERNICUS/S5P/OFFL/L3_*`:** Contains modified Copernicus Sentinel-5P data (NO2, CO, O3, SO2, HCHO, AER_AI); terms: https://sentinels.copernicus.eu/documents/247904/690755/Sentinel_Data_Legal_Notice
- **Retrieved:** 2026-12-18 11:49 → 2026-12-18 14:28 UTC, 2,601 files (reconstructed; records: backfill 2,328, empty 272, metadata 1)
- **Links and licence checked:** 2026-12-19

### gie

GIE AGSI/ALSI: daily gas storage (AT, HR, HU, IT, EU) and LNG terminals (HR = Krk, IT, EU)

- **Publisher:** Gas Infrastructure Europe (GIE), AGSI and ALSI transparency platforms
- **Landing page:** https://agsi.gie.eu/
- **Documentation:** https://agsi.gie.eu/account
- **Endpoints used by the downloader:** `https://agsi.gie.eu/api`, `https://alsi.gie.eu/api`
- **Licence:** GIE API data usage: data can be used or repackaged in any way, naming GIE as the source is mandatory (https://agsi.gie.eu/account)
- **Attribution:** Source: GIE (Gas Infrastructure Europe), AGSI / ALSI, https://agsi.gie.eu, https://alsi.gie.eu
- **Notes:** GIE can deactivate the API key if the source is not credited.
- **Retrieved:** 2026-12-19 11:47 → 2026-12-19 11:49 UTC, 16 files (recorded; records: download 16); code 2bb76f0
- **Links and licence checked:** 2026-12-19

### goriva

Fuel prices: goriva.si per-station daily history since 2020 (via git-scraper), live snapshots, EU Oil Bulletin SI weekly since 2005

- **Publisher:** goriva.si (Slovenian fuel price portal; the goriva-data README credits the Ministry for economic development); price history via the goriva-data git scraper (GitHub stefanb); EU Weekly Oil Bulletin (European Commission, DG ENER)
- **Landing page:** https://goriva.si/
- **Endpoints used by the downloader:** `https://goriva.si/api/v1/`, `https://raw.githubusercontent.com/stefanb/goriva-data/master/history`, `https://energy.ec.europa.eu/document/download/906e60ca-8b6a-44e7-8589-652854d2fd3f_en`
- **Licence:** goriva.si: not stated; goriva-data repository: no licence file; Weekly Oil Bulletin: CC BY 4.0 (Commission re-use policy) (https://commission.europa.eu/legal-notice_en)
- **Attribution:** Cene naftnih derivatov, goriva.si; history: https://github.com/stefanb/goriva-data; Weekly Oil Bulletin, European Commission, https://energy.ec.europa.eu/data-and-analysis/weekly-oil-bulletin_en (CC BY 4.0)
- **Notes:** The per-station history is a third-party scrape of goriva.si (repository has no licence file): research use with attribution; the scraper's commit is not pinned (master branch).
- **Retrieved:** 2026-12-18 15:03 → 2026-12-18 15:20 UTC, 14 files (reconstructed; records: backfill 13, metadata 1)
- **Links and licence checked:** 2026-12-19

### jao

JAO Core flow-based coupling: limits, net positions and exchanges of the Slovenian hub (2022-06→)

- **Publisher:** JAO, Joint Allocation Office S.A. (Luxembourg), Core flow-based market coupling
- **Landing page:** https://publicationtool.jao.eu/core/
- **Documentation:** https://publicationtool.jao.eu/core/
- **Endpoints used by the downloader:** `https://publicationtool.jao.eu/core/api/data/`
- **Licence:** JAO General Terms and Conditions for the use of the information systems: 'Legitimate Use' includes educational, academic or research purposes; all rights of reproduction are reserved to JAO (https://www.jao.eu/terms-conditions)
- **Attribution:** Source: JAO Publication Tool (Core), https://publicationtool.jao.eu/core/
- **Notes:** Research use is permitted; redistribution of the data needs JAO's permission (reproduction rights reserved). Check the terms before publishing derived datasets.
- **Retrieved:** 2026-12-19 11:11 → 2026-12-19 11:25 UTC, 52 files (reconstructed; records: backfill 51, metadata 1)
- **Links and licence checked:** 2026-12-19

### lightning

EUMETSAT MTG Lightning Imager: flashes over Slovenia, per 10 minutes and region (2024-07 →)

- **Publisher:** EUMETSAT
- **Landing page:** https://data.eumetsat.int/data/map/EO:EUM:DAT:0691
- **Documentation:** https://user.eumetsat.int/resources/user-guides/mtg-li-level-2-data-guide
- **Endpoints used by the downloader:** `https://api.eumetsat.int/data/search-products/2.0.0/os`, `https://api.eumetsat.int/data/download/2.0.0/collections/EO:EUM:DAT:0691`
- **Licence:** CC BY 4.0 (EUMETSAT core data) (https://user.eumetsat.int/resources/user-guides/data-registration-and-licensing)
- **Attribution:** Contains modified EUMETSAT Meteosat data
- **Retrieved:** 2026-12-19 18:22 → 2026-12-19 18:52 UTC, 6 files (recorded; records: derived 3, download 3); code a6164d1
- **Links and licence checked:** 2026-12-19

### modis_ornl

MODIS/VIIRS point series (NDVI, EVI, LST, LAI, ET, GPP) via ORNL DAAC web service (2000→)

- **Publisher:** ORNL DAAC (NASA), MODIS/VIIRS subsetting web service
- **Landing page:** https://modis.ornl.gov/
- **Endpoints used by the downloader:** `https://modis.ornl.gov/rst/api/v1`
- **Licence:** NASA open data, no use restrictions; cite the products (https://www.earthdata.nasa.gov/engage/open-data-services-software-policies/data-use-guidance)
- **Attribution:** ORNL DAAC TESViS Global Subsets Tool; cite the MODIS product DOIs (see gee.PROVENANCE)
- **Cite:** ORNL DAAC (2018). Terrestrial Ecology Subsetting & Visualization Services (TESViS) Global Subsets Tool. ORNL DAAC, Oak Ridge, Tennessee, USA. https://doi.org/10.3334/ORNLDAAC/1379
- **Notes:** ORNL refused bulk requests on 2026-12-18; replaced by gee (D-019). One partial file is kept.
- **Retrieved:** 2026-12-18 02:03 → 2026-12-18 02:03 UTC, 1 files (reconstructed; records: backfill 1)
- **Links and licence checked:** 2026-12-19

### nap

NAP live road data poller: road weather, wind, travel times, FCD, parking, EV charging, events

- **Publisher:** NAP, Nacionalna točka dostopa (Slovenian National Access Point for road traffic data); data from DARS, DRSI and others
- **Landing page:** https://www.nap.si/en
- **Endpoints used by the downloader:** `https://b2b.nap.si/data/`, `https://b2b.nap.si/uc/user/token`
- **Licence:** terms accepted at NAP B2B registration; no public licence page found (https://www.nap.si/en)
- **Attribution:** NAP, Nacionalna točka dostopa, https://www.nap.si (data owners: DARS, DRSI and others)
- **Notes:** Access granted per dataset on 2026-12-18 until 2029-12-18. Keep a copy of the accepted terms with the project records. Dataset codes: DATA-CATALOGUE.md section 7b.
- **Retrieved:** 2026-12-18 11:37 → 2026-12-19 18:45 UTC, 1,851 files (reconstructed + recorded; records: backfill 1,703, derived 60, download 87, metadata 1); code 6ffff84, fd716cf
- **Links and licence checked:** 2026-12-19

### nasa_power

NASA POWER daily point meteorology & solar radiation (1981→)

- **Publisher:** NASA Langley Research Center, POWER project
- **Landing page:** https://power.larc.nasa.gov/
- **Documentation:** https://power.larc.nasa.gov/docs/
- **Endpoints used by the downloader:** `https://power.larc.nasa.gov/api/temporal/daily/point`
- **Licence:** NASA open data, no use restrictions; acknowledge NASA (https://power.larc.nasa.gov/docs/referencing/)
- **Attribution:** The data was obtained from the National Aeronautics and Space Administration (NASA) Langley Research Center's Prediction Of Worldwide Energy Resources (POWER) project funded through the NASA Earth Science Division. Data reference: 'The data was obtained from the POWER Project's Daily <version> version on <YYYY/MM/DD>' (access dates: provenance records).
- **Retrieved:** 2026-12-18 01:27 → 2026-12-19 17:46 UTC, 65 files (reconstructed + recorded; records: backfill 32, download 32, metadata 1); code 6ffff84
- **Links and licence checked:** 2026-12-19

### nib_buoy

NIB buoy Vida off Piran: sea temp/salinity, waves, currents 2–22 m, O2, PAR, wind (30-min, 2008→)

- **Publisher:** Nacionalni inštitut za biologijo (NIB), Morska biološka postaja Piran (Marine Biology Station Piran)
- **Landing page:** https://www.nib.si/mbp/en/oceanographic-data-and-measurements/buoy-2
- **Documentation:** https://www.nib.si/mbp/en/oceanographic-data-and-measurements/buoy-2/documentation-2
- **Endpoints used by the downloader:** `https://www.nib.si/mbp/static/buoy.web/gui/scalar2excel`, `https://www.nib.si/mbp/static/buoy.web/gui/vector2excel`
- **Licence:** not stated by the publisher (buoy pages and documentation checked) (https://www.nib.si/mbp/en/oceanographic-data-and-measurements/buoy-2)
- **Attribution:** Oceanographic buoy Vida, Marine Biology Station Piran, National Institute of Biology (NIB)
- **Notes:** Published openly without a licence (D-020): research use with attribution; ask NIB before redistributing. The server omits its intermediate TLS certificate (handled in code).
- **Retrieved:** 2026-12-18 15:53 → 2026-12-18 16:08 UTC, 226 files (reconstructed; records: backfill 222, empty 3, metadata 1)
- **Links and licence checked:** 2026-12-19

### open_meteo

Open-Meteo: ERA5/ERA5-Land point reanalysis, CAMS Europe AQ, archived NWP forecasts (previous runs)

- **Publisher:** Open-Meteo (P. Zippenfenig); models: ECMWF ERA5/ERA5-Land (Copernicus C3S), CAMS Europe, ECMWF IFS, DWD ICON
- **Landing page:** https://open-meteo.com/
- **Documentation:** https://open-meteo.com/en/docs
- **Endpoints used by the downloader:** `https://archive-api.open-meteo.com/v1/archive`, `https://air-quality-api.open-meteo.com/v1/air-quality`, `https://previous-runs-api.open-meteo.com/v1/forecast`, `https://historical-forecast-api.open-meteo.com/v1/forecast`
- **Licence:** data CC BY 4.0; the free API is for non-commercial use only (D-009) (https://open-meteo.com/en/terms)
- **Attribution:** Weather data by Open-Meteo.com (CC BY 4.0)
- **Cite:** Zippenfenig, P. (2024). Open-Meteo.com Weather API. Zenodo. https://doi.org/10.5281/zenodo.7970649
- **Cite:** Hersbach, H. et al. (2020). The ERA5 global reanalysis. Q. J. R. Meteorol. Soc. https://doi.org/10.1002/qj.3803
- **Cite:** Muñoz-Sabater, J. et al. (2021). ERA5-Land: a state-of-the-art global reanalysis dataset for land applications. Earth Syst. Sci. Data. https://doi.org/10.5194/essd-13-4349-2021
- **Retrieved:** 2026-12-18 02:10 → 2026-12-19 08:17 UTC, 373 files (reconstructed; records: backfill 372, metadata 1)
- **Links and licence checked:** 2026-12-19

### plants_live

Live values of DEM hydropower plants (Drava flow) and the Krško nuclear plant (Sava, weather, output)

- **Publisher:** Dravske elektrarne Maribor d.o.o. (DEM) and Nuklearna elektrarna Krško d.o.o. (NEK)
- **Landing page:** https://www.nek.si/aktualni-podatki
- **Endpoints used by the downloader:** `https://www.dem.si/sl/pretoki/`, `https://www.nek.si/aktualni-podatki`
- **Licence:** DEM: not stated (site copyright notice only); NEK legal notice: no copying or redistribution for commercial purposes, use for public information and education with the source named (https://www.nek.si/pravna-obvestila)
- **Attribution:** Vir: Dravske elektrarne Maribor, https://www.dem.si/sl/pretoki/; Nuklearna elektrarna Krško, https://www.nek.si/aktualni-podatki
- **Notes:** Live pages without history: the archive exists only through our own polling. No data licence: research use with attribution; ask DEM/NEK before redistributing.
- **Retrieved:** 2026-12-19 11:11 → 2026-12-19 18:45 UTC, 3 files (reconstructed + recorded; records: backfill 2, download 10, metadata 1); code 6ffff84, 7019f42, 8971d77, a6164d1, fd716cf
- **Links and licence checked:** 2026-12-19

### police_accidents

Police traffic accidents 2009→ → daily counts by severity (national) and per administrative unit

- **Publisher:** Policija (Ministrstvo za notranje zadeve, Slovenian Police)
- **Landing page:** https://podatki.gov.si/dataset/mnzpprometne-nesrece-od-leta-2009-dalje
- **Endpoints used by the downloader:** `https://www.policija.si/baza/pn<YYYY>.zip`
- **Licence:** CC BY 4.0 (OPSI: 'Priznanje avtorstva', no restrictions, cite the source) (https://podatki.gov.si/dataset/mnzpprometne-nesrece-od-leta-2009-dalje)
- **Attribution:** Vir: Policija RS, Prometne nesreče od leta 2009 dalje (OPSI, CC BY 4.0)
- **Retrieved:** 2026-12-18 01:47 → 2026-12-18 01:47 UTC, 37 files (reconstructed; records: backfill 36, metadata 1)
- **Links and licence checked:** 2026-12-19

### published

Published SI datasets: groundwater Ljubljana, SLOCLIM, energy, transformers, Telraam, Land Patch Samples, …

- **Publisher:** Various authors; repositories Zenodo (CERN) and PANGAEA
- **Landing page:** https://zenodo.org/
- **Endpoints used by the downloader:** `https://zenodo.org/api/records/<id>`, `https://doi.pangaea.de/10.1594/PANGAEA.<id>`
- **Licence:** stated per dataset in its repository record: CC BY 4.0 for the core datasets, but CC BY-NC 4.0 for the traffic in Nova Gorica (its description says so; its licence field says CC BY 4.0; the stricter one counts until the author answers) (https://zenodo.org/)
- **Attribution:** Cite every dataset used; the citations are listed with the datasets
- **Retrieved:** 2026-12-18 01:27 → 2026-12-18 17:07 UTC, 57 files (reconstructed; records: backfill 55, metadata 2)
- **Links and licence checked:** 2026-12-19

### radioaktivnost

URSJV early-warning network: gamma dose rate (and precipitation) at ~75 stations, 10-30 min, since 2004

- **Publisher:** Uprava Republike Slovenije za jedrsko varnost (URSJV, Slovenian Nuclear Safety Administration)
- **Landing page:** https://www.radioaktivnost.si/rvo_public/RVO/Map
- **Endpoints used by the downloader:** `https://www.radioaktivnost.si/rvo_public/RVO/Map/GetAllMarkers`, `https://www.radioaktivnost.si/rvo_public/RVO/Map/GetParameters`, `https://www.radioaktivnost.si/rvo_public/Reports/GetReportData`
- **Licence:** not stated by the publisher; listed as a public record on podatki.gov.si (https://www.radioaktivnost.si/rvo_public/RVO/BasicInformation)
- **Attribution:** Vir: Uprava RS za jedrsko varnost, https://www.radioaktivnost.si
- **Notes:** Read through the public queries of the site's station charts, not a documented API. Automatic measurements.
- **Retrieved:** 2026-12-19 13:24 → 2026-12-19 18:37 UTC, 1,205 files (recorded; records: download 1,205, empty 11); code aa6e156, c65604c
- **Links and licence checked:** 2026-12-19

### seismic

EMSC FDSN earthquake catalogue around Slovenia → daily event counts / max magnitude

- **Publisher:** EMSC (Euro-Mediterranean Seismological Centre)
- **Landing page:** https://www.seismicportal.eu/
- **Documentation:** https://www.seismicportal.eu/fdsn-wsevent.html
- **Endpoints used by the downloader:** `https://www.seismicportal.eu/fdsnws/event/1/query`
- **Licence:** CC BY 4.0 (https://www.seismicportal.eu/fdsn-wsevent.html)
- **Attribution:** EMSC, Euro-Mediterranean Seismological Centre, https://www.seismicportal.eu (CC BY 4.0)
- **Retrieved:** 2026-12-18 02:36 → 2026-12-19 17:56 UTC, 59 files (reconstructed + recorded; records: backfill 58, derived 1, download 1, metadata 1); code fd716cf
- **Links and licence checked:** 2026-12-19

### sensor_community

Sensor.Community citizen sensors in Slovenia: PM10, PM2.5, temperature, humidity, pressure (15-min means)

- **Publisher:** Sensor.Community and its contributors
- **Landing page:** https://sensor.community/
- **Endpoints used by the downloader:** `https://data.sensor.community/airrohr/v1/filter/country=SI`, `https://archive.sensor.community`
- **Licence:** Database Contents License (DbCL) 1.0 (https://opendatacommons.org/licenses/dbcl/1-0/)
- **Attribution:** Data: Sensor.Community contributors, https://sensor.community
- **Notes:** Uncalibrated low-cost sensors run by volunteers.
- **Retrieved:** 2026-12-19 13:24 → 2026-12-19 18:57 UTC, 981 files (recorded; records: download 992, empty 1,323); code 40b8f7f, aa6e156
- **Links and licence checked:** 2026-12-19

### sistat

SURS SiStat tables (traffic counts, tourism, energy, daily deaths/births, macro)

- **Publisher:** Statistični urad Republike Slovenije (SURS, Statistical Office of the Republic of Slovenia)
- **Landing page:** https://pxweb.stat.si/SiStat/en
- **Endpoints used by the downloader:** `https://pxweb.stat.si/SiStatData/api/v1/en/Data`
- **Licence:** CC BY 4.0 (SURS tables on OPSI: 'Priznanje avtorstva', no restrictions, cite the source) (https://podatki.gov.si/dataset/surs1817601s)
- **Attribution:** Vir: SURS, SiStat table <code> (each table is also listed at https://podatki.gov.si/dataset/surs<code>)
- **Retrieved:** 2026-12-18 02:35 → 2026-12-18 02:35 UTC, 15 files (reconstructed; records: backfill 14, metadata 1)
- **Links and licence checked:** 2026-12-19

### sos112

112 / SPIN emergency interventions 2005→ (fires, storms, floods, traffic, rescue): hourly and daily counts

- **Publisher:** Uprava RS za zaščito in reševanje (URSZR), Ministrstvo za obrambo
- **Landing page:** https://spin3.sos112.si/javno/zemljevid
- **Endpoints used by the downloader:** `https://spin3.sos112.si/javno/PorociloApi/SteviloIntervencijPoDogodkih`, `https://spin3.sos112.si/javno/assets/data/lokacija.json`
- **Licence:** not stated (public reports of a state authority; no terms of use on the site, not listed on OPSI) (https://spin3.sos112.si/javno/porocilo)
- **Attribution:** Vir: URSZR, sistem SPIN (spin3.sos112.si)
- **Retrieved:** 2026-12-19 18:51 → 2026-12-19 18:57 UTC, 45 files (recorded; records: derived 24, download 26); code 48e111a, 5d21c8a, 88bdf84
- **Links and licence checked:** 2026-12-19

### static

Static layers: NUTS/LAU boundaries, Copernicus DEM 30 m, HydroBASINS/HydroRIVERS, E-OBS elevation

- **Publisher:** Eurostat GISCO (NUTS, LAU); Copernicus DEM GLO-30 (via AWS Open Data); HydroSHEDS; E-OBS elevation (C3S, ECA&D)
- **Landing page:** https://ec.europa.eu/eurostat/web/gisco/geodata/statistical-units/territorial-units-statistics
- **Endpoints used by the downloader:** `https://gisco-services.ec.europa.eu/distribution/v2`, `https://copernicus-dem-30m.s3.amazonaws.com`, `https://data.hydrosheds.org/file/HydroBASINS/standard/hybas_eu_lev01-12_v1c.zip`, `https://data.hydrosheds.org/file/HydroRIVERS/HydroRIVERS_v10_eu_shp.zip`, `https://knmi-ecad-assets-prd.s3.amazonaws.com/ensembles/data/Grid_0.1deg_reg_ensemble/elev_ens_0.1deg_reg_v34.0e.nc`
- **Licence:** per layer: GISCO (EC re-use policy; EuroGeographics notice for administrative boundaries); Copernicus DEM licence (free); HydroSHEDS licence (scientific, educational and commercial use); E-OBS: ECA&D non-commercial policy (https://ec.europa.eu/eurostat/web/gisco/geodata/administrative-units)
- **Attribution:** © EuroGeographics for the administrative boundaries; Copernicus DEM GLO-30 (https://doi.org/10.5270/ESA-c5d3d65); HydroSHEDS (Lehner & Grill 2013); E-OBS (see eobs)
- **Product `dem`:** Copernicus DEM (2022). ESA. https://doi.org/10.5270/ESA-c5d3d65; licence: https://spacedata.copernicus.eu/en/web/guest/collections/copernicus-digital-elevation-model/#Licencing
- **Product `hydrobasins, hydrorivers`:** Lehner, B., Grill, G. (2013). Global river hydrography and network routing. Hydrol. Process. https://doi.org/10.1002/hyp.9740; terms: https://www.hydrosheds.org/terms-of-use
- **Retrieved:** 2026-12-18 02:36 → 2026-12-18 02:37 UTC, 16 files (reconstructed; records: backfill 16)
- **Links and licence checked:** 2026-12-19

### sunseed

Elektro Primorska load (SUNSEED): 419 smart meters 2016-17, 26 meters 2011-15; weather Nova Gorica

- **Publisher:** Elektro Primorska d.d. (load data), via the SUNSEED project (EU FP7 grant 619437); weather: Dark Sky (Apple), API closed in 2023
- **Landing page:** https://cordis.europa.eu/project/id/619437
- **Endpoints used by the downloader:** `local copy on sentinel (project archive, not public)`
- **Licence:** no licence text with the data; publication on the dashboard approved by K. Kenda (2026-12-19) (https://cordis.europa.eu/project/id/619437)
- **Attribution:** Elektro Primorska and the SUNSEED project (EU FP7 619437); weather powered by Dark Sky
- **Notes:** Owner stated by K. Kenda. Meters 2016-17: most likely the SUNSEED field trial (inferred from dates, places and the project plan). Load 2011-15: Kromberk test field, kW (from an unpublished paper draft of 2017). Customer names and meter serials are kept out of the series. Details: D-022.
- **Retrieved:** 2026-12-19 11:21 → 2026-12-19 11:22 UTC, 14 files (reconstructed + recorded; records: backfill 12, derived 2, metadata 1); code 0380ed1, 50a053c
- **Links and licence checked:** 2026-12-19

### traffic

DRSI/DARS traffic: annual PLDP per site, daily bicycle counts, real-time NAP counter poller

- **Publisher:** Direkcija RS za infrastrukturo (DRSI); live counters via NAP, the Slovenian National Access Point for road traffic data
- **Landing page:** https://podatki.gov.si/dataset/pldp-karte-prometnih-obremenitev
- **Endpoints used by the downloader:** `https://podatki.gov.si/api/3/action/package_show`, `https://b2b.nap.si/uc/user/token`, `https://b2b.nap.si/data/b2b.counters.geojson.sl_SI`
- **Licence:** CC BY 4.0 (PLDP and bicycle counts, OPSI); NAP live counters: terms accepted at NAP B2B registration (https://podatki.gov.si/dataset/pldp-karte-prometnih-obremenitev)
- **Attribution:** Vir: DRSI, Prometne obremenitve / Štetje kolesarjev (OPSI, CC BY 4.0); live counters: NAP, https://www.nap.si
- **Notes:** Bicycle counts: https://podatki.gov.si/dataset/pldp-stevna-mesta-kolesarji. See nap.PROVENANCE for NAP.
- **Retrieved:** 2026-12-18 02:35 → 2026-12-19 18:45 UTC, 247 files (reconstructed + recorded; records: backfill 234, derived 7, download 7, metadata 1); code 6ffff84, fd716cf
- **Links and licence checked:** 2026-12-19

## Published datasets

Repository metadata as listed at `listed_at`; the local copy is compared with the repository's MD5 per file. Records: `data/provenance/published/records/<key>.json`.

| Key | Citation | Version / published | Licence | Files (local/listed) | MD5 vs repository | Retrieved | Newer version |
|---|---|---|---|---:|---|---|---|
| energy_ljubljana | Tomaz Damjan; Matej Bregar (2023). Energy consumption data from an office building, waterpark and warehouse in Slovenia and energy production data from a PV Plan (900KW) [dataset]. Zenodo. https://doi.org/10.5281/zenodo.7624644 | 2023-02-09 | cc-by-4.0 | 2/2 | 2/2 match | 2026-12-18 01:27 | no |
| grassland_mowing | Potočnik Buhvald, Ana; Flogie, Neja; Veljanovski, Tatjana; Oštir, Krištof (2026). National Sentinel-2 Grassland Mowing Products for Slovenia (2017–2025) with Copernicus GRAME Comparison Layers (2017–2024) (version 1.0.0) [dataset]. Zenodo. https://doi.org/10.5281/zenodo.23801219 | 1.0.0 / 2026-10-30 | cc-by-4.0 | 10/10 | 10/10 match | 2026-12-18 01:41 | no |
| greendatai_water | WABOOST; Brumen, Matej (2025). GREEN.DAT.AI_DT5_UC4_ Agri-food - Smart Water Management (version 0.1) [dataset]. Zenodo. https://doi.org/10.5281/zenodo.17650117 | 0.1 / 2025-11-19 | cc-by-4.0 | 2/2 | 2/2 match | 2026-12-18 01:43 | no |
| gw_ljubljana | Bracic Zeleznik, Branka; Čenčur Curk, Barbara; Torkar, Anja (2026). Groundwater-Level Monitoring Data from the Ljubljansko Barje and Ljubljansko Polje Piezometer Networks, Slovenia (2015–2026) [dataset]. Zenodo. https://doi.org/10.5281/zenodo.21789430 | 2026-08-04 | cc-by-4.0 | 3/3 | 3/3 match | 2026-12-18 01:27 | no |
| household_load | Fatima, Aziz; Bernard, Ženko (2026). Household Electricity Energy Comsumption [dataset]. Zenodo. https://doi.org/10.5281/zenodo.19183126 | 2026-03-23 | cc-by-4.0 | 1/1 | 1/1 match | 2026-12-18 01:29 | no |
| hydro_inflows | Kavvadias, Konstantinos; Govorukha, Kristina (2025). Hydropower Inflows at EU MS Level [dataset]. Zenodo. https://doi.org/10.5281/zenodo.15853524 | 2025-07-10 | cc-by-4.0 | 2/2 | 2/2 match | 2026-12-18 01:29 | no |
| land_patch_samples | Šircelj, Beno; Kenda, Klemen; Koprivec, Filip (2020): Land Patch Samples [dataset]. PANGAEA, https://doi.org/10.1594/PANGAEA.914271 | – | CC-BY-4.0 | 1/1 | no repository checksum | 2026-12-18 01:29 | no |
| pm_exposure_ljubljana | Novak, Rok; Robinson, Johanna Amalia; Kanduč, Tjaša; Sarigiannis, Dimosthenis; Džeroski, Sašo; Kocman, David (2023). Minute-Level Human Activity and Particulate Matter Exposure Dataset from Ljubljana, Slovenia [dataset]. Zenodo. https://doi.org/10.5281/zenodo.10401258 | 2023-12-18 | cc-by-4.0 | 1/1 | 1/1 match | 2026-12-18 01:46 | no |
| s5p_grid_si | Sangawa Hmeljak, Nina (2025). Sentinel 5 average air quality of Slovenia in the years on 1km x 1km grid [dataset]. Zenodo. https://doi.org/10.5281/zenodo.15207219 | 2025-04-13 | cc-by-4.0 | 15/15 | 15/15 match | 2026-12-18 01:29 | no |
| sloclim_v2 | Serrano-Notivoli, Roberto; Cufar, Katarina; Merela, Maks; Krapež, Daša; Pogacar, Tjasa; Crepinsek, Zalika; Žnidaršič, Zala; de Luis, Martin (2026). SLOCLIM v2.0: A high-resolution daily gridded precipitation and temperature dataset for Slovenia (1950–2024) [dataset]. Zenodo. https://doi.org/10.5281/zenodo.20661640 | 2026-06-12 | cc-by-4.0 | 3/3 | 3/3 match | 2026-12-18 01:29 | no |
| stream_transformer_params | Golja, Janez Gregor (2026). MV/LV Transformer Station Technical Parameters — Slovenian pilot site network (STREAM Project) [dataset]. Zenodo. https://doi.org/10.5281/zenodo.20927801 | 2026-06-26 | cc-by-4.0 | 1/1 | 1/1 match | 2026-12-18 01:27 | no |
| stream_transformers | Golja, Janez Gregor (2026). MV/LV Transformer Station Load Measurements — Slovenian pilot site network (STREAM Project, 2025) [dataset]. Zenodo. https://doi.org/10.5281/zenodo.20927130 | 2026-06-26 | cc-by-4.0 | 2/2 | 2/2 match | 2026-12-18 01:27 | no |
| telraam_ljubljana | Tomaž, Berčič (2026). Telraam citizen science traffic counts, Ljubljana, 2021: raw single-sensor exports from the WeCount H2020 project [dataset]. Zenodo. https://doi.org/10.5281/zenodo.20276042 | 2026-05-18 | cc-by-4.0 | 1/1 | 1/1 match | 2026-12-18 01:29 | no |
| telraam_nova_gorica | Berčič, Tomaž (2026). Citywide Traffic Sensor Network in Nova Gorica, Slovenia 2025-2026 Telraam S2 Dataset [dataset]. Zenodo. https://doi.org/10.5281/zenodo.21977130 | 2026-08-17 | CC-BY-NC-4.0 (by the description of the record; its licence field says CC BY 4.0. The stricter one counts until the author answers) | 1/1 | 1/1 match | 2026-12-18 01:29 | no |
| uremovic_sparse | Uremovic, Niko (2025). Contextualized spatio-temporal graph-based method for forecasting sparse geospatial sensor networks [dataset]. Zenodo. https://doi.org/10.5281/zenodo.17091212 | 2025-12-15 | cc-by-4.0 | 2/2 | 2/2 match | 2026-12-18 01:27 | no |

## Link check

119 links in the registries requested 2026-12-19 11:18 UTC from sentinel: 115 answered, 4 failed.

| Link | Result | Used by |
|---|---|---|
| https://meteo.arso.gov.si/met/sl/archive/ | ConnectionError | arso_meteo |
| https://meteo.arso.gov.si/met/sl/weather/observ/surface/ | ConnectionError | arso_live |
| https://spacedata.copernicus.eu/en/web/guest/collections/copernicus-digital-elevation-model/#Licencing | ConnectTimeout | static |
| https://vode.arso.gov.si/hidarhiv/ | ConnectionError | arso_hydro |

