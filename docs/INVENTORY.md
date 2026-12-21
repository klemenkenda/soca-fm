# Data inventory

*What the store holds, written on 2026-12-21 by `python -m soca_fm.registry inventory`. Do not edit by hand.*

`public`, `restricted` and `internal` say who may see the data of a source (`docs/LICENCES.md`). Series may end
in the future: forecasts and calendars; the values of forecast runs are not counted. A source without series or events gives other tables, such as the registers.

| Source | Access | Series | Values | First | Last | Events | Files read | Their size |
|---|---|---:|---:|---|---|---:|---:|---:|
| arso_hydro | public | 3,249 | 15,425,177 | 1900-01-01 | 2026-12-17 | 0 | 1,538 | 108 MB |
| arso_live | public | 1,371 | 118,348 | 2026-12-11 | 2026-12-21 | 0 | 31 | 495 kB |
| arso_meteo | public | 2,016 | 231,289,960 | 1948-01-01 | 2026-12-19 | 0 | 1,861 | 876 MB |
| arso_potresi | restricted | 3 | 0 |  |  | 41 | 1 | 9 kB |
| atena | internal | 808 | 5,999,025 | 2014-04-06 | 2020-09-15 | 0 | 4 | 16 MB |
| borzen | restricted | 9 | 390,060 | 2024-12-31 | 2026-12-21 | 0 | 4 | 3 MB |
| calendar | restricted | 8 | 82,184 | 1990-01-01 | 2028-12-31 | 0 | 2 | 259 kB |
| cdse_stats | public | 84 | 28,336 | 2017-04-01 | 2026-12-07 | 0 | 0 | 0 B |
| census_grid | public | 0 | 0 |  |  | 0 | 0 | 0 B |
| cmems | public | 333 | 65,077,400 | 1982-01-01 | 2026-12-17 | 0 | 0 | 0 B |
| copernicus_cds | public | 992 | 539,798,170 | 1940-01-01 | 2026-12-11 | 0 | 0 | 0 B |
| drsv_hidro | public | 0 | 0 |  |  | 0 | 0 | 0 B |
| ecmwf_opendata | public | 1,878 | 0 |  |  | 0 | 1,436 | 191 MB |
| eea_aq | public | 182 | 11,761,908 | 1996-01-01 | 2026-12-18 | 0 | 274 | 122 MB |
| elektro_ljubljana | restricted | 12 | 421,634 | 2023-12-31 | 2024-12-31 | 0 | 2 | 4 MB |
| eles | restricted | 34 | 1,215,449 | 2014-12-30 | 2026-12-20 | 0 | 17 | 4 MB |
| eles_slovenija | restricted | 71 | 239,268 | 2022-12-31 | 2026-12-21 | 0 | 9 | 2 MB |
| energy_charts | public | 23 | 3,485,259 | 2015-01-01 | 2026-12-20 | 0 | 429 | 15 MB |
| entsoe | restricted | 235 | 14,478,141 | 2014-12-28 | 2026-12-31 | 1,960 | 615 | 89 MB |
| entsog | restricted | 7 | 5,024 | 2025-01-01 | 2026-12-19 | 0 | 2 | 34 kB |
| eo_sites | restricted | 7,661 | 3,772,995 | 1984-04-15 | 2026-12-17 | 0 | 0 | 0 B |
| eobs | restricted | 568 | 14,974,183 | 1950-01-01 | 2026-06-30 | 0 | 0 | 0 B |
| eurostat | public | 3,288 | 862,383 | 1980-01-01 | 2026-11-01 | 0 | 0 | 0 B |
| gee | restricted | 440 | 1,001,500 | 2000-01-01 | 2026-12-17 | 0 | 0 | 0 B |
| gie | restricted | 47 | 248,321 | 2011-01-01 | 2026-12-20 | 0 | 114 | 2 MB |
| goriva | restricted | 4,405 | 4,567,259 | 2005-01-03 | 2026-12-20 | 0 | 13 | 2 MB |
| gurs_kgi | public | 0 | 0 |  |  | 0 | 0 | 0 B |
| gurs_rn | public | 0 | 0 |  |  | 0 | 0 | 0 B |
| gurs_rpe | public | 0 | 0 |  |  | 0 | 0 | 0 B |
| jao | restricted | 42 | 1,958,310 | 2022-06-08 | 2026-12-20 | 0 | 385 | 10 MB |
| lightning | public | 13 | 37,349 | 2026-12-01 | 2026-12-21 | 1,106,555 | 31 | 87 MB |
| modis_ornl | public | 1 | 830 | 2000-01-01 | 2018-01-09 | 0 | 0 | 0 B |
| nap | restricted | 114,927 | 1,915,978 | 2026-11-05 | 2026-12-21 | 426 | 1,036 | 51 MB |
| nasa_power | public | 384 | 6,373,570 | 1981-01-01 | 2026-12-16 | 0 | 0 | 0 B |
| nib_buoy | restricted | 56 | 15,498,124 | 2008-05-17 | 2026-12-18 | 0 | 111 | 76 MB |
| open_meteo | restricted | 1,184 | 69,617,017 | 2000-01-01 | 2026-12-17 | 0 | 0 | 0 B |
| plants_live | restricted | 24 | 2,508 | 2026-12-19 | 2026-12-21 | 0 | 36 | 129 kB |
| police_accidents | public | 64 | 0 |  |  | 333,355 | 18 | 24 MB |
| published | public | 1,102 | 26,625,522 | 1950-01-01 | 2071-01-01 | 0 | 0 | 0 B |
| radioaktivnost | restricted | 122 | 41,218,398 | 2004-02-04 | 2026-12-20 | 0 | 1,204 | 308 MB |
| seismic | public | 2 | 476 | 2026-01-04 | 2026-12-20 | 11,533 | 30 | 1 MB |
| sensor_community | restricted | 43 | 65,874 | 2026-12-01 | 2026-12-19 | 0 | 18 | 593 kB |
| sistat | public | 24,498 | 1,983,178 | 2000-01-01 | 2026-11-01 | 0 | 0 | 0 B |
| soca_rules | public | 0 | 0 |  |  | 19 | 0 | 0 B |
| sos112 | restricted | 488 | 5,805,713 | 2004-12-31 | 2026-12-21 | 389,752 | 46 | 25 MB |
| static | restricted | 0 | 0 |  |  | 0 | 0 | 0 B |
| sunseed | internal | 1,118 | 37,479,375 | 2011-02-07 | 2017-10-02 | 0 | 13 | 128 MB |
| traffic | restricted | 16,234 | 1,513,947 | 2018-01-01 | 2026-12-21 | 0 | 232 | 11 MB |
| zzzs_rizddz | restricted | 0 | 0 |  |  | 0 | 0 | 0 B |
| **49 sources** | | **188,026** | **1,125,338,153** | | | **1,843,641** | **9,512** | **2 GB** |
