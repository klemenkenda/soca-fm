# 21 Anomaly detection: expected bands, unusual values, suspect sensors

**Phase 3.** Depends on 04–06 (store and aggregates) and on 11 (the engine that owns alerts). The detector that reads forecasts needs 13; the neighbour step is better with the relations of 12; model scores come later from 19. Parts A, B and E need only the store and can be built before 11 is finished.

**Suggested model:** Opus for the rule kind inside the engine and the attribution pass: they share plan 11's state and a wrong `data` alert must never hide a hazard. **Fable** for the evaluation design (part E) before any anomaly rule is enabled: there are no labels, and a detector tuned on its own alerts looks good while it is not. Sonnet for the baseline job, the migration, the endpoints and the chart band.

*Draft of 2026-12-20, written at the owner's request (D-049); the choices marked "to decide" are not confirmed.*

**State, 2026-12-22:** begun with the owner's first case, the ELES report that fell to zero (D-130). Written: the rule kind `jump` (`evaluate.jump`, `jumps_together`), with a warning per consumption series and one alarm for the source. It needs no band and is measured on four years of history. Next: part A, the band `week` for national load, which finds what `jump` cannot (small and slow changes); then attribution against an independent source, and masking of values under an open alert. The first set, the budgets and the level of *unusual* are still the owner's to decide.

**State, 2026-12-24:** about a fifth by our estimate, much of it outside the steps below. Done: jumps, tried on four years and judged one value later (D-130, D-216); values that look wrong as a class of their own (D-132); neighbours for particles (D-069); failed citizen sensors, road stations with impossible temperatures or dead humidity, wrong hours of a source (D-138, D-210, D-215); an assistant whose answers are judged right or wrong (D-203); what a series usually brings (D-204). What is usual is shown on single dashboards, each worked out for itself. Missing: the bands of part A, the kind `unexpected`, attribution for all quantities, injected faults, the band in charts and on the map. No acceptance check is met in full. Resting: the owner decided on 2026-12-24 that only new sensor sources are added.

## Goal

For chosen quantities the twin knows what is **usual** for each series at this hour and season, and says so when a value is not. It then tells apart two things a threshold cannot: **the sensor looks wrong** and **the world is unusual**. Both become alerts through the one engine of plan 11, with the same life cycle, replay and delivery.

The relation to plan 11 is the one plan 13 has: plan 13 delivers probabilities and plan 11 evaluates `forecast_exceedance`; this plan delivers expected bands and plan 11 evaluates `unexpected`. No second engine, no second alert table, no page that computes its own verdict (PLAN.md principle 2).

What plan 11 already covers and stays there: `stale`, `range`, `flatline`, `spike`, `gap`, `neighbour` (and `jump`, added by this plan, D-130). Those need no model of what is usual. This plan starts where they end: a value that is valid, fresh and smooth, and still not what this place shows on a Tuesday at 08:00 in December.

## Read first

- Plan 11, all of it; above all part B (evaluation, state transitions, step 7 on suppression, step 9 on the area roll-up) and part D (replay)
- Plan 13 parts B, D and F (availability at issue time, scoring, `off_forecast`)
- Plan 04 `rule`, `alert`, `obs_1h`, `obs_1d`, `series_latest`; plan 05 `quantity` valid ranges and `flag.masks`
- `src/soca_fm/dashboard/grids.py` `drop_outliers` (the neighbour test the heat maps use today)
- `docs/DECISIONS.md` D-004 (period labels), D-005 (forecasts as issued), D-049

## Vocabulary (added to plan 11's, nothing renamed)

| Word | Meaning |
|---|---|
| **Expected band** | Quantiles of what a series usually shows in a slot: 1, 5, 25, 50, 75, 95, 99 % |
| **Slot** | The part of the calendar a value is compared within (step 2) |
| **Score** | How far outside the band: 0 at the median, 1 at the 5 or 95 % edge, signed |
| **Suspect** | Outside the band while its neighbours are inside: class `values` (D-132; `data` below is the class of before) |
| **Unusual** | Outside the band together with its neighbours, or explained by an event: class `hazard`, level `info` |

"Anomaly" is the name of the plan and the package; alerts and pages say *suspect* or *unusual*, never "anomaly", because the two mean different things to the reader.

## A. Expected bands (`src/soca_fm/anomaly/baseline.py`)

1. A table `baseline (series_id, slot_kind, slot, q01, q05, q25, q50, q75, q95, q99, n, window_start, window_end, computed_at)`, primary key `(series_id, slot_kind, slot)`, in a migration. Plain table, no hypertable: it is rewritten, not appended.
2. Slot kinds, chosen per quantity in `rules.csv` (step 6):

   | `slot_kind` | Slot | For | History used |
   |---|---|---|---|
   | `week` | weekday × hour (168) | what people drive: traffic, parking, load, border waits | trailing 8 weeks, so that it follows a trend |
   | `season` | week of year × hour (53 × 24), pooled over ± 2 weeks | what weather drives: temperature, river level and discharge, sea level, PM | all years in the store |
   | `season_day` | week of year (53), pooled over ± 2 weeks | daily series, event counts per municipality | all years |

   Public holidays count as Sunday for `week` (one calendar helper, shared with plan 13's calendar covariates).
3. Computed from `obs_1h` and `obs_1d`, never from `obs`: one `percentile_cont` query per quantity and slot kind, written with `COPY` and `ON CONFLICT` (plan 00). Excluded from the history: masked flags, values outside the valid range, and every stretch covered by a `data` alert of that series once plan 11 records them. A slot with fewer than `n_min` values (default 20) has no band and gives the verdict `unknown`.
4. `python -m soca_fm.anomaly baselines [--quantity …] [--asof T]` as a nightly scheduler job. `--asof` builds the band from data before `T` only, into a scratch schema: the back-test (part E) uses nothing a detector could not have known, the same rule as plan 13 step 3.
5. Size before building: series selected × slots. A `season` band for 5,000 series is 6.4 M rows; `week` for all 105k NAP series is 17.6 M. Start with the first set of step 6 and measure.

## B. Where the expectation comes from

6. One rule kind, `unexpected`, with the source of the band as a parameter. Rows in `rules.csv` (plan 11 step 1), so enabling a quantity is a reviewed line, not code:

   | `expect_from` | Band | Needs |
   |---|---|---|
   | `baseline:week`, `baseline:season`, `baseline:season_day` | part A | store |
   | `forecast` | the 1–99 % interval of the newest short-lead run of the preferred model (`forecast_value`, D-005) | plan 13 |
   | `model:<name>` | a score a model gives directly | plan 19, later |

   Other parameters: `outside` (which quantiles bound the band, default 1 and 99), `persist` (consecutive steps, default 3), `direction` (`both`, `high`, `low`), `min_neighbours`, `radius_km`.
7. First set, to decide with the owner: river level and discharge, air temperature, PM10, sea level at Koper (`season`); motorway counter flow and national load (`week`); 112 interventions and road accidents per municipality and day (`season_day`, on the derived counts of plan 12 step 16).
8. **`off_forecast` of plan 13 part F is this rule kind with `expect_from = forecast`.** It is built here, once, and plan 13 keeps only the pointer. A forecast band is used only for a group whose model beats seasonal naive on the rolling window (plan 13 step 14); otherwise the rule falls back to its baseline.

## C. Verdicts and alerts (in `src/soca_fm/rules/`, by plan 11's rules)

9. The engine evaluates `unexpected` like any other kind (plan 11 step 5): for the series updated since the last pass, one query joins the new values with their band; a series is `firing` when `persist` consecutive values lie outside, `clear` when inside, `unknown` without a band or fresh data. `anomaly` imports `store` only; the engine calls it, not the reverse.
10. **Attribution**, a second pass over the firing series of one quantity, before any alert is opened:
    - neighbours = same quantity within `radius_km`, or one step along `upstream_of` for gauges once plan 12 has it;
    - at least `min_neighbours` (default 3) and half of them outside the band in the same direction → **unusual**: one `hazard` alert of level `info` per area through the roll-up of plan 11 step 9, not one per station;
    - neighbours present and inside → **suspect**: a `data` alert on the series, shown as a badge on the sensor;
    - too few neighbours → `data`, level `info`, `evidence.attribution = "alone"`: said plainly, not guessed;
    - an event of plan 10 at the place and time (roadworks or an accident at a counter, an official warning in force) → unusual, with `evidence.explained_by`.
11. Evidence on every such alert: value, band, score, slot, source of the band, neighbours counted and how many agreed.
12. **An `unexpected` verdict never suppresses a hazard alert.** Plan 11 step 7 lets `range`, `flatline` and `spike` block a threshold alert because a broken sensor must not announce a flood. A flood is also the most unusual value a gauge ever shows: a lone gauge rising above its band must still open its high-water alert.
13. Level and delivery: `data` alerts of this kind go to the team as one daily digest, not a mail each. `unusual` stays at `info`, which opens no notification (plan 11); whether it may ever be raised to `warning` is the owner's decision after part E, never a default.
14. A table `anomaly_latest (series_id, rule_id, ts, value, q50, lo, hi, score, verdict, updated_at)`, one row per series and rule, kept by the engine: the map layer and the chart read it. **No history of scores is stored**: alerts keep the history of what fired, and any past score can be recomputed with `--asof`. To revisit if plan 19 needs scores as training input.

## D. Serving and display

15. API (plan 08): `/series/{id}/expected?from=&to=` returns the band for a range; `/unusual?quantity=&bbox=` returns `anomaly_latest` for a map; alerts come through `/alerts` as they are.
16. Web (plans 15, 16): a chart can draw the band as a grey area behind the line ("usual for this hour and season"); a map layer "unusual now" coloured by score on a diverging ramp (plan 15 step 15); the suspect badge is plan 11's.
17. Acknowledging such an alert takes one of three words into `evidence.verdict`: `fault`, `real`, `false`. This is the only source of labels the system will ever have; it feeds the review of step 21 and the masking list of plan 19.

## E. Evaluation, before anything is enabled

18. **Injected faults.** Take months of history with no known problem, add faults of known kind and size (level shift, slow drift, a stuck stretch that still varies a little, added noise, a scaled unit), run the detector with `--asof` bands and report per quantity: share found by kind and size, and the time to detection. Plan 11's `flatline` and `spike` are run on the same set, so the table shows what this plan adds to them.
19. **Alert load on real history**, with plan 11's replay (step 14) over one year: suspect alerts per series-year and unusual incidents per week. Budgets to decide with the owner; start with at most 6 suspect alerts per series-year and at most 2 unusual incidents per quantity and week. `outside` and `persist` are chosen from this table and recorded in `docs/DECISIONS.md`, as plan 13 step 19 does for `p`.
20. **Known days.** 2023-08-04: the gauges that flooded are *unusual*, none is *suspect*. A public holiday on a working weekday: motorway counters are not unusual. A day with a known flat line or sensor fault (the same one plan 11 replays): suspect.
21. A rule whose acknowledged alerts are more than half `false` over 30 days is listed for review on the operations page. It is not switched off by itself: too few alerts are acknowledged for that to be safe.

## Acceptance checks

Brief form from the start (plan 20); the long versions are named where they exist.

- [ ] The back-test builds every band from data before its date: a unit test with a value planted after `--asof` shows it in no band.
- [ ] Injected-fault table exists for the first set, with plan 11's kinds beside it (step 18).
- [ ] One-year replay for the first set is inside the agreed budgets, and the chosen `outside` and `persist` are in the decision log.
- [ ] Replay of 2023-08-04: flooded gauges unusual, none suspect, and every high-water alert of plan 11's own replay still opens (step 12).
- [ ] A holiday fixture raises nothing on traffic; a fixture with one drifting station among steady neighbours raises one suspect alert and no unusual one.
- [ ] `off_forecast` runs from stored forecasts for one group and falls back to the baseline when the model is flagged as worse than naive.
- [ ] The nightly baseline job and one engine pass with the first set enabled are timed on sentinel; the engine pass stays inside plan 11's two minutes from value to alert, measured over an hour of live polls. *(Over a week: plan 20.)*
- [ ] A chart shows the band and the map shows "unusual now" from the API; no page computes a band or a score itself.

## Pitfalls

- The band learns from history that holds faults. Exclude what is flagged and what a `data` alert covered, and use quantiles, not mean and standard deviation: one stuck month must not become "usual".
- A new series, a moved station or a changed unit has no usable history. `unknown` is the right verdict; do not borrow a neighbour's band silently.
- Daily values carry the local-day label at 00:00 UTC (D-004), and ARSO hourly air quality is labelled by the end of the hour: slot a value by the period it covers, in Europe/Ljubljana, or every band is shifted by an hour twice a year.
- Skewed quantities (PM, discharge, counts) have a long upper tail: that is why the band is quantiles. Do not turn it into a z-score for convenience.
- Counts near zero: a municipality with one intervention a month is "unusual" at two. Require a minimum expected count before a count rule applies, and say so in the rule's note.
- NAP has 105k series: never one alert per counter when a whole feed shifts (a provider recalibration). The roll-up of step 10 and plan 11's feed-level suppression must both hold.
- A long event becomes usual in a `week` band after a few weeks. For roadworks that is right; the alert closes with reason `new normal` when the band has moved, and the evidence says so.
- ECMWF's grid changed in 2024 (D-016) and the hydrology archive has a gap (D-007): a `season` band across them needs the same care as plan 13's back-tests.
- Smart-meter and 112 positions are deliberately coarse (D-022, D-025): attribution by distance must not be used to refine them, and personal-scale series are not in the first set.

## Out of scope

Training a detector (plan 19 may deliver scores; this plan only consumes them). Root-cause analysis beyond "an event was there". Gap filling. Anomalies in gridded fields and satellite images. Sending `unusual` to anyone outside the team (PLAN.md O-5).
