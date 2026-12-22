# Lake Cerknica: can its area be had from the gauge? (feasibility, 2026-12-22)

**Yes.** The daily level at Dolenje Jezero (ARSO 5680) gives the area of the lake, and an outline, on any day.
Satellites calibrate and check it. Nothing is built yet.

![Area by level, the level at which each place floods, and the forecast errors](cerknica.png)

## Data

- Level at Dolenje Jezero: daily 1954 to 2024 (25,754 days; gaps in 1992 and May to October 2015), then only from
  17 November 2026. 2025 and most of 2026 are not held.
- Sentinel-2: 100 dates of 2017 to 2024, 97 of them clear over the lake, levels 21 to 473 cm. Read from the open copy
  of Microsoft Planetary Computer: no login, no Earth Engine quota.
- Water is a pixel dark in the infrared (B11 < 0.08 and B08 < 0.12) inside the largest extent seen (1,724 ha). The usual
  water indices (NDWI, MNDWI) fail here: the clearest water is so dark that they are undefined.

## Results

| Question | Answer (years not used for the fit) |
|---|---|
| Area by level, October to April (50 dates) | R² 0.97, mean error 69 ha, median 52 ha, 9 of 10 under 155 ha |
| The same, lake above 200 cm (36 dates) | R² 0.95, mean error 87 ha |
| May to September, above 200 cm (20 dates) | Satellites see 186 ha less than the curve: probably plants over the water, not proven |
| December 2026, live gauge (4 dates) | 29 to 249 ha more seen than the curve gives, mean 139 |
| Rising or falling water | Rising 104 ha above the curve, falling 16 below; only 6 rising dates, so not settled |
| Outline above 250 cm (28 dates) | Overlap with the seen outline 0.85 (median), 0.73 for the worst tenth |
| Outline at 100 to 250 cm | Overlap 0.49: poor, small separate waters |
| Radar (Sentinel-1, 41 days) | Full lake: median 1,497 ha against about 1,680. Below that misleading: smooth dry ground looks like water |

Curve: 200 cm 104 ha, 250 cm 395 ha, 300 cm 906 ha, 350 cm 1,468 ha, 400 cm 1,662 ha.

Forecast of the level turned into area, mean error in ha, trained to 2012, tested on 2016 to 2024:

| Days ahead | 1 | 3 | 5 | 7 | 10 |
|---|---|---|---|---|---|
| As today | 38 | 109 | 172 | 227 | 296 |
| Model, rain ahead unknown | 11 | 50 | 103 | 158 | 232 |
| Model, true rain ahead (best case) | 11 | 38 | 65 | 90 | 120 |

A real rain forecast would lie between the last two rows. These errors are against the curve, so the curve's own error
comes on top. Rain is that of E-OBS (non-commercial licence); its day may reach some hours into the next one.

## Limits

- Whether the zero of the gauge was the same since 1954 is not checked. Until it is, use the history from 2017.
- The area in summer is what the level implies; no satellite here confirms it.
- The threshold for water was chosen among six on the same dates; the mean error was 68 to 86 ha with any of them.
- The terrain model held (Copernicus, 30 m) was not tried; the outlines come from the satellite scenes.

## Proposal

1. Settle the gap: levels of 2025 and 2026, and the history of the gauge's zero (ask ARSO). Then fit again with 2025 and 2026.
2. A derived series: area today from the live level, marked as an estimate with its error, and marked less certain in summer.
3. Today's outline on the map from the level at which each pixel floods; below 250 cm only as "scattered water".
4. A check on every clear Sentinel-2 pass, one or two scenes a month in winter; a warning if curve and scene part.
5. A forecast to 5 days with ECMWF's rain, first run beside "as today"; shown only if it wins with real forecasts.
