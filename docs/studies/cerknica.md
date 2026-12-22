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

- The zero of the gauge: see the addition below. A move of both gauges at once would not show there.
- The area in summer is what the level implies; no satellite here confirms it.
- The threshold for water was chosen among six on the same dates; the mean error was 68 to 86 ha with any of them.
- The terrain model held (Copernicus, 30 m) was not tried; the outlines come from the satellite scenes.

## Proposal

1. Settle the gap: levels of 2025 and 2026, and the history of the gauge's zero (ask ARSO). Then fit again with 2025 and 2026.
2. A derived series: area today from the live level, marked as an estimate with its error, and marked less certain in summer.
3. Today's outline on the map from the level at which each pixel floods; below 250 cm only as "scattered water".
4. A check on every clear Sentinel-2 pass, one or two scenes a month in winter; a warning if curve and scene part.
5. A forecast to 5 days with ECMWF's rain, first run beside "as today"; shown only if it wins with real forecasts.

## Addition of the same day: newer levels, the zero, a new fit

- **Levels of 2025 to 16 November 2026 are not public.** ARSO's validated archive ended at 2024-12-31 when read on
  18 December 2026, and its recent pages reach back 30 days. The gap stays.
- **The gauge has not moved, as far as two gauges can show.** At high water Dolenje and Gorenje Jezero (5670) stand in one
  lake. Their readings differ by 162 to 169 cm in every five years since 1950 (level 340 to 430 cm) and by 165 cm in
  November and December 2026. The zeros ARSO publishes (545.556 and 547.25 m) differ by 169 cm.
- **The new fit is still too low for December 2026.** With the four scenes of that month in the fit, each left out in turn,
  the satellites see 29, 132, 227 and 144 ha more than the curve. It would take a level 15 cm higher; in other years 7 at most.
- **Not the cause:** the threshold for water (five tried, all too low) and ground left wet by a falling lake (in earlier years
  a falling lake lay below the curve, not above). The cause is not known. All four scenes are of one emptying.
- **An honest range:** between 230 and 400 cm, 9 of 10 errors on unseen years lie between -237 and +181 ha. Three of the
  four December scenes are inside it, that of 10 December (+249 by the first fit) is not.

## Addition: an independent map, and our curve is probably too low

M. Blatnik (ZRC SAZU, Karst Research Institute, January 2026, report T.7.4.i of LIFE TRŠCA, on the pages of Notranjski
regijski park) drew the lake by hand for every 20 cm of the gauge, from a terrain model photographed in 2025 when the lake
was dry, 13 gauges, and Planet images of 258 days. Area in ha, against our curve and its range:

| Level, cm | 140 | 200 | 260 | 300 | 340 | 380 | 420 | 480 |
|---|---|---|---|---|---|---|---|---|
| ZRC SAZU | 193 | 335 | 689 | 1,177 | 1,558 | 1,790 | 1,910 | 2,135 |
| Ours | 39 | 123 | 477 | 954 | 1,374 | 1,640 | 1,673 | 1,703 |
| Our range, high end | 103 | 198 | 638 | 1,130 | 1,514 | 1,717 | 1,717 | 1,717 |

- After this comparison the upper end of our range was raised to theirs; the table shows it as it was.
- Theirs is higher at every level, and from 120 cm on above our range everywhere but at 280 and 320 cm. It may be water under plants, which our images do not show; not proven.
- The four scenes of December 2026, all above our curve, lie nearer to theirs (1,646, 1,514, 1,178 and 1,038 ha seen at 371, 342,
  305 and 296 cm). So those scenes may not have been the odd ones.
- In the PDF's text the columns of the table are out of step. The rows were matched by its share of time above each level,
  which agrees with ARSO's daily levels only in this order.
- **ARSO's laser scan is of no use for the lake bed**: the report says it was flown in winter and early spring with the lake
  partly full. The dates of the flight were not found.
- The water is not level below some 320 cm: the gauges differ by 10 cm and more, so one level cannot give the whole outline.
