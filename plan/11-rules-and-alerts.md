# 11 Rules engine, alerts and data-quality watchdogs

**Phase 2.** Depends on 04–06; forecast rules need 13; rules on what is unusual need 21.

**State, 2026-12-21:** parts A to E are written, tested and deployed; step 20 removed the old threshold code. The engine (`rules`) and the notifier (`notify`) are jobs of the scheduler; the rules were written into sentinel's database on 2026-12-21 (`rules sync`); the engine runs **quiet**, so nobody is told: switching notifications on (taking `--quiet` away, subscribing, outbound) is item 31 of plan 18 part G, by the owner's decision of 2026-12-21. The API serves `/alerts`, `/alerts/{id}`, `POST /alerts/{id}/ack`, `/series/{id}/rules` and `/cap/{id}` (D-063), deployed 2026-12-21. Since D-069: the data rules `spike`, `gap` and `neighbour`, hazard alerts as `threshold_exceedance` events, and the range of a quantity only for series in its unit. Decisions in D-051, D-056, D-061, D-063 and D-069.

- **Written:** `rules.csv` (the 19 old thresholds, the data rules `range`, `flatline`, `stale`, and the system rules `scheduler_alarm`, `scheduler_warning` that copy the scheduler's problems), `rules sync`, the evaluation ported from `thresholds.py` with its tests, the life of an alert (`evaluate.step`), the transitions under a lock per rule and subject, the pass over what the loader brought, the service loop (`rules run`), `rules check` (one pass over everything inside a transaction that is taken back) and `rules replay` (the rules over a stretch of the past, into temporary tables). Since D-069: the data rules `spike`, `gap`, `neighbour` (columns `near`, `least`), hazard alerts as `threshold_exceedance` events of the source `soca_rules`, a quantity's range only for series in its unit. Since D-061: the conditions `hold` and `together`; the scheduler's problems as system alerts and its check `loader_lag` (notices that wait for the loader longer than 15 minutes); the notifier (`rules notify`, `subscribe`, `subscriptions`, `unsubscribe`, `ack`) with mail, signed webhooks, one message per change and recipient, 10 an hour then a digest, daily reminders of open alarms, quiet hours, hazard alerts to the team only until `SOCA_FM_RULES_OUTBOUND`.
- **Replays on sentinel's live database, 2026-12-20** (nothing written to the real tables):

  | Stretch | Rules | Result |
  |---|---|---|
  | 2023-07-28 to 2023-08-20, daily means (`--daily-means`: the database holds no finer river values before November 2026) | high water | 69 gauges above their first level, 29 above the second, 11 above the third (among them Sava at Čatež and Hrastnik, Mura at Gornja Radgona and Petanjci, Drava at Borl and Zavrč); **one alert per gauge and level**, none before 4 August. Beginning and end are whole days |
  | 2026-12-11 to 2026-12-20, every 30 minutes | all thresholds and flatline | PM2.5 information threshold: 9 alerts at 9 stations in two episodes (15 to 17 December), 5 to 37 hours each; high water on 20 December: 12 gauges above the first level, 3 above the second, each traced to its half hour; no PM10, gas or radiation alert |
  | the same ten days | flatline, first version | 26 alerts on ozone at night and on SO2 at background sites: values resting at the detection limit. With a floor per quantity (10 µg/m³, 1 mg/m³ for CO): **0** |

  | the year 2025, every 3 hours (28 minutes) | dose rate, `flatline_dose` | **80 warnings and 37 alarms at 46 of 70 meters, none of them a hazard.** All 37 alarms are 20 to 30 minutes at 520 to 745 nSv/h, between 04 and 09 UTC, one meter after another on the same morning (Celje, Levec, Velenje, Šoštanj on 20 May): the yearly check of each probe with a test source. Of the warnings that are not these, most stay under 400 nSv/h for one to four hours, many meters on the same afternoon (10 September): radon washed down by rain. Two flat lines of half an hour |

  | 2026-12-12 to 2026-12-21, every 30 minutes (2026-12-21) | `spike_temperature`, `spike_pressure`, `gap`, `neighbour_pm` | first spike rule (any jump beyond k deviations): 6 alerts in one day, on integer-degree road-weather sensors whose usual step is zero. As one value away and back again: **6 in ten days** (a reading of 22 °C between two of 15 at night, and the like), pressure none, **gap none**. Neighbours over all PM stations: 57 alerts, nearly all official stations near a street (Kranj, Celje, Ptuj, Maribor); judging only citizens' sensors: **4 alerts on three sensors**, one to two hours each |

  **Tuned after this** (D-061): the warning holds for an hour, the alarm needs three meters together. The same year replayed again: **5 warnings, no alarm**, all five on 10 and 12 September, rain lifting a meter to 280 to 350 nSv/h for one and a half to two hours. A PM10 winter is still to replay: the database holds no air-quality history before 11 December 2026 (the EEA archive is in the lake, not in `obs`).
- **What the dry run and the replays taught:** `flatline` on rivers is wrong (a calm river is flat for hours; rivers are out of the rule), and on air only above a floor; the source `radioaktivnost` has series read once a day (their own rule `stale_daily`); `range` finds 282 values that are faults of the semantic table, not of sensors: 247 "wind sensor height" of the road-weather stations, 30 fuel prices of 0.001 (a placeholder of the provider), 3 counts of charging points, 4 gas stocks. The wind sensor height is the sensor's altitude above sea level, not its height above the ground (the owner, 2026-12-21): its range is now 0 to 3000 m, in both tables. The gas stocks are series kept in GWh held to a range given in TWh: since D-069 a quantity's range holds only for series in its unit. The fuel prices and the charging points belong to the registry (plan 05); until they are settled there they stand in `alert` as open data alerts and end by themselves when the range is right.
- **Nothing is left to write here** (D-095). Step 9: open hazard alerts are grouped by quantity and region or municipality (`GET /alerts/areas`, one line on the alerts page from three places on). Step 19: a CAP message has the outline of the municipality. Step 18 is dropped: the site lists official warnings first from the events (D-094). Moved: the area filter of a subscription and one mail per area to plan 18 item 31, SMS to plan 20; the SensorThings facade is dropped (D-074).
- **Different from the text below** (D-051, D-056): the three high-water levels come from the series' own metadata (`series_meta:high_water.N`) and hold for the gauge's other series of the same quantity; every step of a family keeps its own alert, the lower one is not closed into the higher; a threshold of level `info` opens no alert at all; `flatline` and `stale` are narrower than "all series"; the replay writes into temporary tables, not into a scratch schema; a reading is compared with readings only.

**Suggested model:** Opus. Alert life cycles, deduplication, hysteresis and replay need careful state reasoning, and a wrong alert sent to people costs trust. Sonnet for the notification channels, the CAP export and the rule-table import. Ask Fable to review the evaluation semantics (part B) once before the first rule goes live for outside recipients.

## Goal

Rules are evaluated when data arrives, not when somebody opens a page. An alert has a beginning, an end, a peak, evidence and an owner; it is sent to the people subscribed to it, exactly once per transition; it can be acknowledged; its history can be queried. Collection problems, suspect sensors and real-world hazards are the same mechanism with three classes.

## Read first

- `src/soca_fm/thresholds.py`, `thresholds.csv`, `tests/test_thresholds.py` (the evaluation logic to keep: periods, persistence, minimum coverage, maximum age)
- `src/soca_fm/jobs/alerts.py`, `supervisor.py` (`problems`, `surroundings`), `tests/test_jobs.py`
- `src/soca_fm/dashboard/sensors.py` `warnings`
- `docs/DECISIONS.md`: "Warning and alarm thresholds", D-023
- Plan 04 `rule`, `alert`, `notification`, `subscription`

## Vocabulary (fixed)

| Class | About | Examples | Default audience |
|---|---|---|---|
| `system` | Collection and the platform | feed silent, job failing, disk, database, loader lag, clock | the team |
| `data` | A series does not come, or not whole | silence, gap | the team |
| `values` | What comes looks wrong (D-132; one class with `data` until 2026-12-22, and in the text below) | flat line, spike, jump, out of range, drift against neighbours | the team; shown as a badge on the sensor |
| `hazard` | The world | threshold exceeded, forecast to be exceeded, official warning in force | operators, subscribers |

Levels: `info`, `warning`, `alarm`. The words "critical", "limit" and "alert_sources" disappear from code and data (limits become rules of level `info` that draw a line and open no notification).

## A. Rules as data

1. Convert `thresholds.csv` to `rules.csv` (same flat-file idea, reviewable, with legal basis and link). Columns: `code, class, kind, level, quantity, official_only, sources, statistic, period, value, value_from (constant | entity_attr:<name>), persist, max_age, min_coverage, hysteresis, label_en, label_sl, basis, basis_url, note`.
   - Selection is by **quantity** and `official`, not by lists of source names and variable aliases (`pm10|PM10`, `pm2.5|PM2.5|pm25|pm2_5` go away; the registry already maps them).
   - Station-specific values (`meta:0..2` high-water levels) become `value_from = entity_attr:high_water_1|2|3`; plan 05 puts them on the entity.
2. `python -m soca_fm.rules sync` upserts `rule` from the CSV (disable rules that vanished; never delete, alerts reference them).
3. Data-quality rule kinds, with defaults per quantity in the same CSV:

   | Kind | Fires when | Parameters |
   |---|---|---|
   | `stale` | no value for longer than `k ×` the series' period (or a fixed time) | `k`, `min` |
   | `range` | value outside the quantity's valid range (or the series override) | – |
   | `flatline` | identical value for `n` consecutive samples where the quantity normally varies | `n`, exempt quantities (precipitation, counts) |
   | `spike` | jump larger than `k` robust standard deviations of first differences over a trailing window | `k`, `window` |
   | `gap` | share of missing samples in the last day above `p` | `p` |
   | `neighbour` | deviation from the median of same-quantity stations within `r` km beyond `k` MAD for `n` samples | `r`, `k`, `n`; only temperature, pressure, PM at first |

   Start with `stale`, `range`, `flatline`; add the others after looking at what the first three raise. A value that passes all of these and is still not what the series usually shows is the kind `unexpected` of [plan 21](21-anomaly-detection.md): this engine evaluates it, that plan delivers the expected bands.
4. System rules replace `supervisor.problems()` output: the scheduler keeps computing them (it must work without the database) and **also** writes them into `alert` through one function when the database is reachable. Its own e-mail path stays as the fallback when the database or the rules service is down. Add `loader_lag` and `database` checks.

## B. Evaluation (`src/soca_fm/rules/engine.py`)

5. A service `python -m soca_fm.rules run` (scheduler `kind="loop"`):
   - `LISTEN obs_loaded`; on a notification (and at least every 60 s) take the series updated since the last pass from `series_latest.updated_at`.
   - For each rule whose selector matches some of them, load the needed window in **one** query per (rule, batch) (`WHERE series_id = ANY(…) AND ts > now() − window`), evaluate vectorised in pandas, and produce a verdict per series: `firing | clear | unknown` with value, time and evidence.
   - `stale` rules are evaluated on the timer for all selected series from `series_latest` alone (one query).
6. Port `thresholds.evaluate` unchanged in meaning: compare a value only with thresholds of its own averaging period; rolling means need the minimum coverage (18 of 24 hours for daily PM); `persist` consecutive periods; values older than `max_age` raise nothing. Its tests move with it.
7. Values with masking flags or outside the valid range do not take part in hazard rules; they raise `data` alerts instead. A series with an open `data` alert of kind `range`, `flatline` or `spike` cannot open a `hazard` alert until it clears (a broken sensor must not announce a flood); record the suppression in the alert evidence of the data alert.
8. **State transitions** (`rules/alerts.py`), one transaction per series and rule:
   - `firing` and no open alert → insert (`opened_at` = time of the first value in the firing run, not now), write a `threshold_exceedance` event start, enqueue notifications `opened`.
   - `firing` and open → update `last_*`, `peak_*`; if a higher-level rule of the same family now fires, escalate: close the lower one silently into the higher (`evidence.escalated_from`), notify `escalated`.
   - `clear` and open → close only after the value stayed below `value − hysteresis` (default 5 % or the rule's own) for `clear_after` (default one period, at least 30 min); notify `closed`; write the event's end.
   - `unknown` (no fresh data) and open → keep open, mark `evidence.stale_since`; close automatically after `max_age × 4` with reason `no data`.
   The partial unique index `alert_one_open (rule_id, subject)` is the guard against duplicates from concurrent evaluators.
9. Area roll-up: a second pass groups open hazard alerts of one quantity by municipality or region (through `located_in`) into one **incident view** (not a table: a query) so that 40 stations in a storm are one line with a count. Notifications are sent per incident: one mail listing the stations, not 40 mails.

## C. Notifications (`rules/notify.py`)

10. Worker on the `job` queue (`queue='notify'`): for each pending notification find matching `subscription` rows (class, minimum level, area polygon, quantities, quiet hours), render (Slovenian and English templates, plain text; include value, threshold, station, time in local time, link to the alert page, legal basis), send.
11. Channels: `mail` (reuse `jobs.alerts.send`), `webhook` (POST JSON, signed with HMAC of a per-subscription secret, 3 retries). `sms` is a stub with an interface; it needs a provider and a decision.
12. Guards: at most one notification per alert transition per recipient; a global rate limit per recipient (10 per hour, then one digest); reminders once a day for open alarms; **hazard alerts go only to team recipients until `rules.outbound_enabled` is set** (PLAN.md O-5).
13. Acknowledge: `POST /alerts/{id}/ack` with a note; stops reminders, does not close.

## D. Replay and back-testing

14. `python -m soca_fm.rules replay --start A --end B [--rules …] --out report.md`: runs the engine over history with a simulated clock, into a scratch schema, without notifications. Output per rule: alerts opened, median duration, alerts per station-year, and the list.
15. Use it to tune before enabling: a rule that would have opened more than a handful of alerts per station per year, or thousands at once, is not ready. Required replays: PM10 winter episodes (January 2017 or a recent December), the 2023-08-04 floods on river levels, a known radiation-sensor fault if one exists, and a day with a known sensor flat line.
16. The same tool regenerates alert history after a rule change, into the scratch schema, for comparison; production history is never rewritten.

## E. Presentation and exchange

17. API (plan 08): `/alerts` with filters and the incident roll-up; `/series/{id}` lists the rules that apply with their values (replaces the threshold lines' data in `thresholds.js`; the drawing code stays in the front end, but texts such as "mean of the last 24 h" come from the API in both languages).
18. *(Dropped by the owner, 2026-12-21, D-095: the site shows them from the events.)* Official warnings (plan 12 step 14) appear in `/alerts` as class `hazard`, `evidence.official = true`, and are listed first.
19. **CAP 1.2** export for hazard alerts of level warning and above (`/cap/…`): `identifier`, `sender`, `sent`, `status` (`Test` until outbound is approved), `msgType` (`Alert`/`Update`/`Cancel` from the transitions), `info` in both languages with `event`, `urgency`, `severity`, `certainty`, `area` polygon from the entity or its municipality. Validate against the CAP schema in tests.

    *The read-only OGC SensorThings facade, moved here from plan 08 step 16 (D-053), is dropped: the owner decided on 2026-12-21 not to build it (D-074).*
20. Remove `SensorIndex.warnings`, `thresholds.evaluate` callers in the dashboard, and the banner's separate `/api/alerts` once the pages read `/api/v1/alerts`.

## Acceptance checks

- [x] From a value arriving in a bronze file to an open alert: under 2 min (a brief check; the week at the 99th percentile is moved to hardening, below). *2026-12-21 on sentinel, from its parts, since `alert` keeps no wall-clock time: file to database for the 64 files loaded in 40 minutes at most 4.7 s, one file 67 s (plan 06: 99th percentile 5.0 s over 2.5 hours); the engine waits 2 s after the loader's notice, and its passes took 0.6 to 2.8 s (2.8 s the first one after a start, which judges everything); without a notice it passes every 60 s. Typically under 10 s, at worst about 72 s.*
- [x] Replay of 2023-08-04 opens high-water alerts on the gauges that exceeded their levels and exactly one alert per gauge and level, with correct start and end. *2026-12-20: on daily means, the finest the database holds for 2023: 69, 29 and 11 gauges, one alert per gauge and level, start and end to the day. To the half hour it is shown by the replay of 20 December 2026 and by a test.*
- [x] A fixture with a value oscillating around a threshold opens one alert, not one per crossing (hysteresis test). *Test in `tests/test_rules.py`.*
- [x] Two engine processes run against the same data produce no duplicate open alerts and no duplicate notifications. *Test in `tests/test_rules.py`.*
- [x] A flat-lined sensor above a threshold raises a `data` alert and no `hazard` alert. *Test in `tests/test_rules.py`.*
- [x] CAP files validate; the test-status flag is on. *2026-12-21: `tests/test_api_alerts.py` validates every message against CAP-v1.2.xsd; `status` is Test until `SOCA_FM_RULES_OUTBOUND`.*
- [x] No page computes a threshold verdict any more (`grep` for `evaluate(` outside `rules/`). *2026-12-21 (step 20): `thresholds.py`, `thresholds.csv`, `test_thresholds.py` and the export `thresholds.parquet` are removed; nothing outside `rules/` calls an `evaluate(`. The new site draws its lines from `/series/{id}/rules` (D-065) and lists alerts from `/api/v1/alerts` (D-068); the old site had no warnings endpoint left. The old site's `/api/alerts` stays: it is the scheduler's problem count, which the supervisor asks of its own site, not a threshold verdict.*
- [x] `GET /api/v1/alerts?state=open` answers in under 50 ms on sentinel from localhost, warm and cold alike (`scripts/api_latency.py`, which gets this fifth question when the endpoint exists). *Moved here from plan 08, which could not measure an endpoint this plan builds (D-052). 2026-12-21 on sentinel, anonymous, 12 open hazard alerts, 10 runs (`api_latency.py --only "open alerts"`): cold median 10.7 ms, slowest 28.7 ms; warm median 4.2 ms, slowest 23.7 ms. An operator's answer (with the 300 data alerts) is never cached and was not measured: no operator token on the machine.*

### Moved to hardening (owner's decision, 2026-12-21)

Long tests must not hold up development. Not needed to call this plan done; they are items of [plan 20](20-hardening.md), part A:

- From a value in a bronze file to an open alert, at the 99th percentile **over a week**. The brief check above passed. The week needs the wall-clock time at which an alert opened, which `alert` does not keep: log it (the engine's log line of the pass, or `evidence.seen_at`) before the measurement.
- **Stopping the database for 10 minutes:** the scheduler's own mail still reports a dead feed. Known without it: the scheduler finds and mails its problems without the database (step 4 keeps that path; the copy into `alert` is only added). To be done in the same stop as plan 06's.

- **Messages about missing data by station.** The pages tell them by station and by source (D-198); mails and webhooks still go per series, within the limits of `rules/notify.py`. To be grouped the same way.

## Pitfalls

- `opened_at` from data time, not wall time; otherwise replays and late data give wrong durations.
- Daily values are labelled by local day at 00:00 UTC; "older than max_age" must use the end of the period, not the label.
- ARSO hourly air quality is labelled by the end of the hour (D-004); rolling 24 h means must align accordingly. The existing tests encode this: keep them.
- NAP has 105k series; `stale` over all of them every minute is one query on `series_latest`, but must not create 100k alerts when a feed dies: for feeds, the system alert "feed silent" suppresses per-series stale alerts of that source.
- Never send from a replay. The replay code path must not import the sender.
- Quiet hours and digests are per recipient time zone: Europe/Ljubljana.

## Out of scope

Forecast-exceedance rules' statistics (plan 13 delivers probabilities; this plan evaluates `kind='forecast_exceedance'` once they exist). Expected bands and the split into suspect and unusual (plan 21 delivers them; this plan evaluates `kind='unexpected'`, and such a verdict never suppresses a hazard alert). A rule editor UI (the CSV is the interface until users ask).
