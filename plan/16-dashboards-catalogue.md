# 16 Dashboards by audience

**Phase 5; the first two can be built on Grafana during phase 1–2.** Depends on 15 for the app; each dashboard lists the plans its data needs.

**Suggested model:** Sonnet for writing dashboard definitions, indicator SQL and Grafana boards. Opus for defining the derived indicators (part B) so that each has an unambiguous formula. The interviews in step 1 are the owner's; Fable or Opus can prepare the interview guide and turn notes into requirements.

## State

**All six acceptance checks have passed (2026-12-22).** Live: `public`, `ops-collection`, `data-quality`, `rivers` (for 4), `air`, `energy`, `weather`, `events`, `exposure`, `daily-situation`, `/situation` and `/board`, all marked as drafts. Not built, and in the backlog (`PLAN.md` §7a): dashboards 7, 8, 10 and 11, the coverage calendar of 2, the time-to-threshold ranking of 4, the weekly and the monthly report. The daily report has no schedule: the owner wants it on request only (2026-12-22). What follows is the record of the first day.

Begun on 2026-12-21; the dashboard and the first version of the board are deployed. Built: dashboard 9 `exposure` without the saved scenarios (they need plan 14), marked as a draft, a situation board at `/board` and the dashboard behind it at `/situation`, which were not in this plan (D-090). Both show ARSO's official warnings first. Dashboards are files in `web/dashboards/`. Five examples, `rivers`, `air`, `weather`, `energy` and `events`, use the widgets there are and are drafts for the conversations of step 1; they are not yet dashboards 1 to 5 of part C, whose indicators are not built. A chart of a dashboard asks once (`GET /series/{id}/chart`) and all its numbers together (`GET /series/latest`), and a test holds the five to the 15 API calls of the acceptance check. Open: the conversations of step 1, the indicators of part B, the other dashboards, the time to load on sentinel. The daily values of the last year are filled only 30 days back for series that were loaded later (`python -m soca_fm.store.maintenance aggregates` fills them).

## Goal

Each audience opens one page and sees what it needs, in its own words, without learning the system. Every dashboard is a stored definition (plan 15 part D) over indicators with written formulas.

## Read first

- Plan 15 part D (widget types and the spec format)
- PLAN.md §1 (the five questions) and O-3 (first users)
- Plan 11 (alerts), 13 (forecasts), 14 (scenario indicators)

## A. Start from people, not from data

1. Before building dashboards 3–9, talk to at least one person per audience (PLAN.md O-3). For each: the three decisions they take, what they look at now, how often, on what device, what would make them stop trusting the page. Record as `docs/users/<audience>.md`. A dashboard without such a note is a guess; mark it "draft, not validated" in its title until someone from the audience has used it.
2. Fix terms with them. The words on the page must be theirs (the civil-protection vocabulary for levels and incident types; the legal names of thresholds), in Slovenian first.

## B. Indicators

3. An indicator is a derived series (kind `derived`) or a query with a name, a formula, a unit, an update rule and an owner, listed in `src/soca_fm/indicators/indicators.csv` and computed by `python -m soca_fm.indicators run` (scheduled; writes to `obs` through the normal loader path or directly with the same upsert). First set:

   | Code | Formula | Update |
   |---|---|---|
   | `open_alarms`, `open_warnings` by class, area | count of open alerts | on change |
   | `stations_above_threshold` by quantity, area | count of entities with an open hazard alert | on change |
   | `feed_health` | share of official live series with a value newer than 3 × period | 5 min |
   | `aq_exceedance_days` by station, year | days with daily PM10 mean above 50 µg/m³ (the legal count) | daily |
   | `river_state` by gauge | level class 0–3 from the gauge's high-water levels | on change |
   | `interventions_per_day` by type, municipality | from events | daily |
   | `intervention_cost_eur` by type, municipality, month | sum of SPIN costs (archive) | daily |
   | `accidents_per_day`, `accidents_serious` by area | from events | daily |
   | `load_vs_forecast` | national load minus day-ahead forecast | hourly |
   | `price_day_ahead`, `price_spread_neighbours` | from market series | hourly |
   | `fuel_price_median` by fuel | existing series | daily |
   | `energy_cost_index` | load × price over a period, relative to the same period last year | daily |
   | `travel_time_index` by corridor | FCD travel time ÷ free-flow | 15 min |
   | `forecast_skill` by group, model | from `forecast_score` | daily |
4. Every indicator has a test with a tiny fixture and a one-paragraph definition shown in the UI behind an "i" on any widget that uses it.
5. Money indicators appear only where the inputs have a citable basis (SPIN costs are reported costs; exposure costs need plan 12 step 13). Otherwise show counts.

## C. The dashboards

| # | Slug | Audience | Answers | Main widgets | Needs |
|---|---|---|---|---|---|
| 1 | `ops-collection` | the team | Is everything being collected and loaded? | feed health, job table, loader lag, disk, alert list (system) | 06; Grafana first |
| 2 | `data-quality` | the team, data owners | Which sensors look wrong? | data alerts by source, flat-line and gap rankings, coverage calendar per source | 11; Grafana first |
| 3 | `situation` | duty officer (crisis centre, civil protection) | What is happening now and where? | map (alerts, official warnings, events of the last 24 h), now strip, incident list, rivers and air summary by region, interventions in progress | 10, 11 |
| 4 | `hydro` | hydrologists, civil protection in flood | Which rivers are high, which will be? | map of gauges coloured by `river_state`, upstream–downstream chain charts with thresholds and forecast band, rainfall forecast, time-to-threshold ranking | 11, 12 (river graph), 13 |
| 5 | `air` | environment ministry, municipalities, public health | Where is the air bad, for how long, how often this year? | map of PM and NO₂, exceedance-days ranking against the legal limit, episodes timeline, forecast | 11, 13 |
| 6 | `energy` | energy ministry, market analysts | Load, generation, cross-border flows, prices, gas storage, what it costs | load and generation stack, line flows on a schematic map, prices and spreads, gas storage levels, `energy_cost_index`, fuel prices | energy sources; 12 for the map |
| 7 | `mobility` | infrastructure ministry, road operators, police | Where is traffic slow, where do accidents happen | travel-time index by corridor, live events and roadworks, accident heat lines, counters, border waits | 10, 12 (road graph) |
| 8 | `safety-interventions` | civil protection, municipalities | What interventions, where, how many, at what cost | interventions by type and municipality over time, cost by type and month, seasonal calendar, compare a municipality with its peers per 1,000 inhabitants | 10, 12 (population) |
| 9 | `exposure` | planners, civil protection | Who and what is at risk from which hazard | hazard selector, exposed people and critical assets by municipality, ranking, saved scenario comparisons | 12, 14 |
| 10 | `municipality` | a mayor's office | Everything above for one municipality | area filter fixed; alerts, rivers, air, interventions and costs, exposure, roads | all |
| 11 | `forecast-skill` | the team, model users | Can the forecasts be trusted | skill vs naive by group and lead, coverage, hit and false-alarm rates of forecast warnings | 13 |
| 12 | `public` | everyone | Official warnings, measurements with open licences, what the site is | reduced situation map, attribution, about | 17 (access classes) |

6. Build order: 1, 2 (Grafana, phase 1–2) → 3 → 4 and 5 (they exercise thresholds and forecasts) → 8 and 6 (the "expenses" views the data already supports) → 7 → 9, 10 → 12.
7. For each dashboard: definition JSON in `web/dashboards/<slug>.json` (loaded into the `dashboard` table by `python -m soca_fm.api.dashboards sync`), both languages, a screenshot test, and a section in `docs/users/<audience>.md` saying which decisions it serves.
8. Every dashboard shows, without scrolling: the time of the newest data, any system or data alert that affects what is displayed ("3 of 22 air stations have no data since 14:00"), and the sources' attribution.

## D. Reports

9. Scheduled reports are dashboards rendered to PDF and mailed: a daily situation summary (07:00), a weekly data-quality summary to the team, a monthly interventions-and-costs report. Implement with headless Chromium (Playwright) against the kiosk URL using a service account; store the PDF and log the send. Recipients through `subscription` (plan 11).
10. Ad-hoc export on every widget: PNG, CSV of the underlying data (with attribution and a row cap), and the API call that produced it (so analysts can script it).

## E. Grafana (internal)

11. Run Grafana (native Windows service on sentinel for now; container later) bound to localhost behind Caddy at `/grafana`, login required, data source = `twin_ro`. Dashboards 1 and 2 as provisioned JSON files in `deploy/grafana/` (in git).
12. Rule: Grafana is for the team. Anything shown to another institution is built in the app, with its access control, languages and attribution.

## Acceptance checks

- [x] Dashboards 1–5 exist, marked as drafts until somebody of their audience has used them. *(The week of use by a person from each audience is in the backlog, plan 20, 2026-12-22.)* *(2026-12-22: `ops-collection`, `data-quality`, `/situation`, `rivers` for 4 and `air`; 1 and 2 in the application, not on Grafana.)*
- [x] Every indicator on any dashboard has a definition reachable from the widget and a test. *(2026-12-22: `indicators.csv`, `tests/test_indicators.py`.)*
- [x] Each dashboard loads in under 2 s warm on sentinel's network and makes no more than 15 API calls. *(2026-12-22: all ten, second load, logged in as an administrator in Chrome: 10 to 13 calls, the last answer after 0.4 to 0.6 s, none failed.)*
- [x] No euro figure without a stated basis. *(2026-12-21: the only ones are day-ahead prices of electricity, EUR/MWh, with their source.)*
- [x] The public dashboard contains nothing from a source whose `access_class` is not `public` (automated test over its queries). *(2026-12-22: `web/dashboards/public.json`; `test_a_public_dashboard_holds_nothing_from_a_source_that_is_not_public`, and saving such a dashboard is refused.)*
- [x] A daily report is made and delivered on request. *(2026-12-22: made on sentinel, mailed at 01:56, received with its PDF.)* *(Its arrival on five days in a row was dropped with the schedule, plan 20.)*

## Pitfalls

- Twelve dashboards built without users are twelve guesses. Build 3–5 well.
- Comparing municipalities needs rates (per inhabitant, per km of road), not counts.
- Storm days distort intervention counts in both directions (D-025: incidents vs interventions); the dashboard must say which measure it shows.
- A wall display that silently stops updating is worse than none: the stale banner (plan 15 step 22) is mandatory for dashboard 3.

## Out of scope

Self-service analytics beyond the dashboard editor. Embedding third-party BI tools.
