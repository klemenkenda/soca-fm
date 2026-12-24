# Plan: from a data collection to a production digital twin of Slovenia

*Written 2026-12-19. Starting point: [CURRENT_ARCHITECTURE.md](CURRENT_ARCHITECTURE.md). Component plans: [plan/](plan/). This repository is public: no addresses, passwords or tokens in these files.*

## 1. What we are building

**Name.** The portal is **SOCA-DT**, the digital twin (decision O-1 in §8, 2026-12-20). The foundation model comes later and is a track beside it ([plan/19](plan/19-foundation-model-track.md)), not what the portal is called. The Python package, the repository and the folders on the machines keep the name `soca_fm` for now: renaming them is a deployment step of its own, not part of any plan yet.

A system that a duty officer at the national crisis management centre, a civil-protection commander or an analyst at a ministry can open and get answers to five kinds of question:

| Question | Needs | Have today |
|---|---|---|
| **What is happening now?** | Live data, one picture, alerts that reach people | Live data and a map; alerts only while a page is open |
| **What happened?** | History, events, reports, costs | History; events only as counts |
| **What will happen?** | Forecasts with uncertainty, forecast-based warnings | Nothing |
| **What if?** | Scenarios over models of rivers, roads, the grid and the things that depend on them | Nothing |
| **What does it cost and whom does it affect?** | Infrastructure and population registers, exposure and cost indicators | Nothing |

The foundation model (SOČA-FM, [PROPOSAL.md](PROPOSAL.md)) stays in the plan. It becomes one component, the forecasting engine, and the twin becomes its first user and its source of training data ([plan/19](plan/19-foundation-model-track.md)).

## 2. Principles

1. **Raw files stay as they are.** The archive under `data/raw/` is the immutable landing zone ("bronze"). Connectors keep writing it exactly as now. Everything new is built beside it and can be rebuilt from it.
2. **One truth per fact.** One registry says what a series is, where it is measured and what its unit is. One store answers "latest" and "from A to B". One engine decides what is an alert. Pages and models ask them; none computes its own version.
3. **Collection never depends on anything downstream.** A database outage must not lose a poll of a feed that publishes only current data.
4. **Replace piece by piece.** The current site keeps working while its data source is swapped under it. Nothing is switched off before its replacement has run beside it and the two were compared.
5. **Things, not only series.** A river gauge, a road segment, a substation and a hospital are entities with a place, relations and properties. Series, events, alerts, forecasts and scenarios hang on entities.
6. **Every number can be traced.** Provenance per file exists; it is extended to derived values: which model, which run, which inputs, which rule.
7. **Boring technology, few moving parts.** One database product, one API process type, one scheduler, one web app. No message broker, no workflow server, no cluster until measurements demand one.
8. **Honest uncertainty.** Forecasts carry quantiles, scenarios state their assumptions, approximate positions and inferred units stay labelled as they are now.

## 3. Target architecture

```
 providers                                                             people
 (ARSO, NAP, ELES, Copernicus, registers …)              duty officer · analyst · public · other systems
      │                                                                   ▲
      ▼                                                                   │
┌──────────────┐   files +    ┌──────────────┐                 ┌──────────────────────┐
│ CONNECTORS   │──notices────>│ LOADER       │                 │ WEB APP (one SPA)    │  Grafana
│ ingest/*.py  │              │ bronze→store │                 │ picture · dashboards │  (internal)
│ one contract │              └──────┬───────┘                 │ scenarios · catalogue│     ▲
└──────┬───────┘                     │                         └──────────▲───────────┘     │
       │ scheduled by                ▼                                    │ /api/v1         │ SQL
┌──────┴───────┐   ┌─────────────────────────────────────────┐   ┌───────┴────────┐         │
│ SCHEDULER    │   │ STORE  PostgreSQL + TimescaleDB + PostGIS│<──│ API  (FastAPI) │<────────┘
│ jobs/ (kept) │   │  registry: source, quantity, entity,     │   │ auth, roles,   │──> other systems
└──────────────┘   │            relation, series              │   │ cache, OpenAPI │    (CAP)
                   │  obs (hypertable) + series_latest        │   └────────────────┘
 data/raw (bronze) │  event · forecast_run/value              │
 data/lake (corpus)│  rule · alert · notification             │<── RULES ENGINE: thresholds, data quality,
   Parquet, read   │  scenario · scenario_run · result        │      forecast exceedance → alerts → mail/SMS/webhook
   through DuckDB  │  job queue · users · audit               │<── FORECAST WORKER: baselines, Chronos-2, SOČA-FM
                   └─────────────────────────────────────────┘<── SCENARIO WORKER: exposure, road graph,
                                                                    dependency cascade, weather perturbation
                                                              ANOMALY BASELINES: what is usual per series and
                                                                    slot → rule kind `unexpected` in the rules engine
```

### 3.1 Components

| # | Component | What it is | Replaces |
|---|---|---|---|
| A | **Connectors** | The existing ingest modules under one stricter contract ([plan/09](plan/09-connector-contract.md)) | The fifty dialects |
| B | **Scheduler** | The existing supervisor, driven by connector manifests | `bulk.py` profiles, `covering()`, jobs "by hand" |
| C | **Loader** | A service that turns each new bronze file into rows in the store, exactly once ([plan/06](plan/06-loader-and-backfill.md)) | Inventory scan, series store, `filecache.pkl` |
| D | **Store** | PostgreSQL with TimescaleDB and PostGIS ([plan/04](plan/04-database.md)) | All pickles, manifests, ad-hoc caches |
| E | **Registry** | Tables for sources, quantities, entities, relations and series ([plan/05](plan/05-registry.md)) | Five parsers of `series.jsonl`, three variable lists, site merging in the web server |
| F | **Lake** | Research corpora (reanalysis, satellite, statistics) as partitioned Parquet read through DuckDB, registered in the same registry ([plan/07](plan/07-lake.md)) | The second copy in `series_store` |
| G | **Events** | Accidents, interventions, earthquakes, lightning, roadworks, outages, official warnings as rows with time, place and type ([plan/10](plan/10-events.md)) | Side files only the heatmap code can read |
| H | **Rules engine** | Evaluates thresholds, data-quality checks and forecast exceedance as data arrives; alerts have a life cycle and reach people ([plan/11](plan/11-rules-and-alerts.md)) | Warnings computed per page view; three meanings of "alert" |
| I | **Entities and infrastructure** | Register of assets and their dependencies; hazard and population layers ([plan/12](plan/12-entities-and-infrastructure.md)) | – (new) |
| J | **Forecasting** | Canonical datasets, one `Forecaster` interface, forecast store, live skill monitoring ([plan/13](plan/13-forecasting.md)) | – (new) |
| O | **Anomaly detection** | Expected bands per series from history and from forecasts; the rules engine turns a value outside its band into a *suspect* sensor or an *unusual* situation ([plan/21](plan/21-anomaly-detection.md)) | – (new) |
| K | **Scenarios** | What-if runs: stored assumptions, queued execution, comparable results ([plan/14](plan/14-scenarios.md)) | – (new) |
| L | **API** | One versioned, documented, authenticated HTTP API ([plan/08](plan/08-api.md)) | `dashboard/server.py` |
| M | **Web app** | One application with configurable dashboards, Slovenian and English ([plan/15](plan/15-frontend.md), [plan/16](plan/16-dashboards-catalogue.md)) | Four hand-written pages |
| N | **Operations** | Backups, CI, monitoring, security, deployment on a server ([plan/01](plan/01-stabilise-ops.md), [02](plan/02-repo-ci-config.md), [17](plan/17-security-governance.md), [18](plan/18-deployment-target.md)) | Hope |

### 3.2 Main decisions and why

| Decision | Choice | Why | Alternatives rejected |
|---|---|---|---|
| Operational store | **PostgreSQL + TimescaleDB + PostGIS** | One product covers time series (compression, time-partitioned, continuous aggregates), geometry (entities, exposure, tiles), relations (registry, alerts, scenarios, users) and a job queue. Runs as a Windows service on sentinel now and in a container later. Grafana and every GIS tool speak to it | ClickHouse (faster scans, but weak geometry and transactions, a second database would still be needed); DuckDB/Parquet only (no concurrent writers, no live "latest", no alert state); InfluxDB (no relations or geometry) |
| What goes into the database | Measured and operational series with full history, as-issued forecasts, events (about 400–500 M rows now). Research corpora stay in Parquet | The twin needs sensors, not 820 M rows of reanalysis at grid points. Each series lives in exactly one backend, named in the registry; one read function serves both | Everything in the database (triples its size for data the twin rarely reads); hot/cold split by age (a series would span two stores) |
| Connector → store hand-over | **File notices**: after a bronze file is written, a small JSON notice lands in `data/outbox/`; the loader consumes them. A nightly reconciliation compares bronze with what was loaded | Connectors stay free of database code, keep working when the database is down, and keep running on atena | Connectors write to the database (a database outage loses polls); a broker such as Kafka or Redis (one more service for about 100 files an hour) |
| Scheduler | Keep `soca_fm.jobs` | It works, is tested, survives restarts and knows feed staleness. Workflow servers bring a server and a database for the same 25 jobs (D-023) | Airflow, Prefect, Dagster |
| Background work (forecasts, scenarios, exports) | A job table in PostgreSQL, claimed with `FOR UPDATE SKIP LOCKED` | No extra service; jobs are transactional with their results | Celery + Redis |
| API | **FastAPI** behind **Caddy** | Typed models give the OpenAPI document for free; Caddy does TLS, HTTP/2, compression and caching, replacing 170 lines of home-made ACME and TLS | Keep `http.server`; Django (heavier than needed) |
| Web app | **React + TypeScript + Vite, MapLibre GL, uPlot**; dashboards are stored definitions, not code | Many dashboards for many audiences means dashboards must be data. MapLibre draws 100k features from vector tiles; Leaflet with GeoJSON does not | More plain-JS pages; Grafana for everything (no scenario UI, weak maps, awkward for public pages) |
| Internal dashboards | **Grafana** on the same database, for operations, data health and quick analysis | Zero front-end code; useful from the first day the database has data | Building these into the app first |
| Interchange | **CAP** for alerts, beside our own JSON API. No OGC SensorThings facade (the owner, 2026-12-21, D-074) | What other state systems expect for warnings | A SensorThings read facade |
| Host | A Linux server (or VM) with Docker Compose is the production target; sentinel stays the collector, the batch and GPU machine and the interim host | A Windows workstation that reboots for updates cannot carry a system for crisis management | Staying on sentinel for good |
| Names | Keep the package `soca_fm` while restructuring; choose the product name separately (§8, O-1) | A rename touches every import and both servers; do it once, mechanically, when the structure is stable | Rename first |

### 3.3 The data model in one page

Full DDL is in [plan/04](plan/04-database.md).

```
source ──< series >── quantity            entity ──< entity_xref   (ARSO code, NAP id, EEA id …)
             │ entity_id ───────────────>   │  ╲──< relation >──╱  (upstream_of, located_in, supplies, depends_on)
             │                              │
   obs (series_id, ts, value, flag)         ├──< event      (type, start, end, geometry, severity, attrs)
   series_latest (series_id → ts, value)    ├──< alert      (rule, class, level, state, opened, closed, evidence)
   forecast_value (run, series, valid_ts,   └──< scenario_result (run, indicator, value)
                   quantile, value)
   forecast_run (model, issue_time, …)      rule ──< alert ──< notification
   scenario ──< scenario_run ──< scenario_result          job (queue)   app_user, api_token, audit_log
```

- **series**: a numeric id for joins and the old string id as `key`, so nothing already downloaded needs renaming. It names its entity, quantity, unit, statistic, period, kind, access class and backend.
- **entity**: anything with identity and place: monitoring station, road segment, counter, car park, power plant, substation, line, border crossing, municipality, region, catchment, river reach, hospital, school, fire station, bridge, dam. One river gauge is one entity, however many sources report it.
- **alert**: one word, three classes: `system` (collection is broken), `data` (a sensor looks wrong), `hazard` (the world crossed a threshold or is forecast to). Levels `info`, `warning`, `alarm`.
- **Derived indicators are series** of kind `derived`, so dashboards, rules and forecasts treat them like any other.

## 4. What is missing

Each row names the plan that closes it.

### 4.1 Foundations

| Gap | Plan |
|---|---|
| No backup of data or secrets; reboot of sentinel untested (seen to work on 2026-12-21); five downloads outside supervision | [01](plan/01-stabilise-ops.md) |
| Two diverged branches, no CI, no lint or typing, no configuration object, hard-coded personal defaults | [02](plan/02-repo-ci-config.md) |
| 20 s page loads, hourly 15 GB rebuilds, public operational detail | [03](plan/03-quick-wins.md) |
| No database, no registry, no common series identity, no entity identity | [04](plan/04-database.md), [05](plan/05-registry.md), [06](plan/06-loader-and-backfill.md) |
| Fifty connector dialects; machine-time stamps; opposite duplicate rules | [09](plan/09-connector-contract.md) |
| No documented API, no versions, no authentication | [17](plan/17-security-governance.md) part 1, [08](plan/08-api.md), then 17 part 2 |

### 4.2 Twin functions

| Gap | Plan |
|---|---|
| Events are not first-class | [10](plan/10-events.md) |
| Alerts are not recorded, not sent, have no start or end, cannot be acknowledged | [11](plan/11-rules-and-alerts.md) |
| Data watchdogs judge files, not values: no flat-line, spike, gap, range or drift checks | [11](plan/11-rules-and-alerts.md) |
| No register of infrastructure, no dependencies, no hazard or population layers | [12](plan/12-entities-and-infrastructure.md) |
| No canonical datasets, forecasts, forecast store or skill monitoring | [13](plan/13-forecasting.md), [19](plan/19-foundation-model-track.md) |
| Nothing says a value is unusual for its hour and season unless it crosses a legal threshold; a drifting sensor passes every check | [21](plan/21-anomaly-detection.md) |
| No scenarios | [14](plan/14-scenarios.md) |
| No dashboards by audience, no Slovenian interface, no reports or exports | [15](plan/15-frontend.md), [16](plan/16-dashboards-catalogue.md) |

### 4.3 Data still to obtain

Marked *to verify*: availability, format and licence were not checked for this plan.

| Data | Why | Likely holder (*to verify*) |
|---|---|---|
| Official weather and hydrological warnings as issued | The twin must show the state's own warnings beside its own | ARSO (CAP feed), Meteoalarm |
| ALADIN-SI forecasts as issued; ARSO hydrological forecasts | Best local known-future covariates; benchmark to beat (PROPOSAL §4.1) | ARSO, by request |
| Hourly river and groundwater data for 2025 to now | Closes the archive gap (D-007) | ARSO, by request |
| Flood hazard maps (extent per return period, hazard classes) | Exposure scenarios | DRSV / eVode |
| Seismic hazard, landslide susceptibility, wildfire risk | Exposure scenarios | ARSO, GeoZS, Forest Service |
| Buildings with use and size; addresses; administrative units | Exposure, population, cost | GURS (building cadastre, register of spatial units) |
| Public infrastructure networks | Critical infrastructure | GURS consolidated cadastre of public infrastructure |
| Hospitals, health centres, schools, care homes, fire stations, shelters | Critical and vulnerable sites | Ministries' registers; OpenStreetMap as a start |
| Population on a grid, by age | People affected | SURS grid statistics |
| Transmission grid topology; substations; distribution outages | Grid scenarios, power-cut picture | ELES, the five distribution companies, ENTSO-E outages (already collected) |
| Full road graph with classes; railway network and disruptions | Accessibility scenarios | DRSI, DARS, OpenStreetMap, SŽ |
| Dams and reservoirs: level, inflow, release | Flood and energy scenarios | Hydropower companies (Drava plants already polled) |
| Damage and intervention cost records | The expenses dashboards | URSZR (damage assessment application; SPIN costs already collected) |
| Drinking-water and wastewater systems | Critical infrastructure | Municipal utilities, by agreement |
| Mobile network and public-warning coverage | Who can be reached | AKOS, operators |

Before any of this is redistributed or shown to third parties, the licence list in D-021 must be settled ([plan/17](plan/17-security-governance.md)).

## 5. Phases

Durations are rough and assume one maintainer with coding agents; phases 2 and 3 overlap.

**State, 2026-12-20:** 🟢 done · 🟠 being worked on · ⚪ not started. Phase 0 is closed except for the reboot test, which moved to the phase 1 gate; plans 02 and 03 are done. Phase 1 has begun: plan 04 is done (the database runs on sentinel in Docker, its data in a Docker volume, its dumps on E:; it came back by itself after the reboot of 2026-12-21). Plan 05 is done: the job `registry` filled the live database on 2026-12-20 (170,431 series) and its checks passed there. Plan 06 is written and tested against a local database; its checks on sentinel and the backfill are still to come. Plan 07 is done: deployed, and the job `lake` has built the twelve sources against the live registry. What was done on which day is in [docs/CHANGELOG.md](docs/CHANGELOG.md).

| Phase | Outcome | Plans | Rough size | Gate to pass |
|---|---|---|---|---|
| 🟢 **0 Stabilise** | Nothing can be lost; the worst waits are gone; the code has one branch and CI | 00, 01, 02, 03 | 1–2 weeks | Restore from backup rehearsed; cold sensor page under 2 s; CI green. *(Passed 2026-12-20. The reboot test was moved to the phase 1 gate by the owner's decision.)* |
| 🟠 **1 Backbone** | Database, registry and loader run beside the old site; an API serves from them; the old pages read the API | 04, 05, 06, 07, 08 | 4–6 weeks | sentinel rebooted on purpose and everything came back, the database included if it runs there (moved from phase 0; *met on 2026-12-21 by an unplanned reboot, database included*); for 200 sampled series the API returns the same values as the raw files; latest value within 1 min of the file being written; series store, inventory scan and pickles deleted |
| ⚪ **2 Twin core** | Events, alerts with a life cycle and delivery, data-quality checks, entities; connectors under one contract | 09, 10, 11, 12 (register part) | 5–7 weeks | A replayed flood day (2023-08-04) and a replayed sensor fault raise the expected alerts once each; every station is one entity |
| 🟠 **3 Forecasts** | Forecasts for rivers, air quality, load and traffic, stored with quantiles, scored every day; forecast-based warnings; unusual values and suspect sensors told apart | 13, 19, 21 | 5–8 weeks, overlapping phase 2 | Baselines and Chronos-2 scored on a rolling window; forecast warnings back-tested on past exceedances with stated hit and false-alarm rates |
| ⚪ **4 Infrastructure and what-if** | Hazard and population layers, dependency graph, four scenario types | 12 (layers and graph), 14 | 6–10 weeks | Each scenario type reproduced on a known past event and reviewed by a domain expert |
| ⚪ **5 Product** | New web app with audience dashboards in Slovenian and English, logins and roles, production host, written operating procedures | 15, 16, 17, 18 | 6–10 weeks, started in phase 2 | External security review passed; availability target met for 30 days; two real users from two institutions have used it for a week |

Order inside phase 0 matters: **backup first**, then the rest.

## 6. Order of work

An arrow means "is needed by". 🟢 done · 🟠 being worked on · ⚪ not started (state of 2026-12-20; the table in §7 says the same, plan by plan).

```mermaid
flowchart LR
  classDef done  fill:#d8f3e1,stroke:#2f9e5e,stroke-width:2px,color:#0f3d22
  classDef doing fill:#ffe8c7,stroke:#e58a17,stroke-width:2px,color:#4d2c03
  classDef todo  fill:#f3f4f6,stroke:#a3acb9,stroke-width:1px,color:#374151
  classDef gate  fill:#374151,stroke:#374151,color:#ffffff

  p01["🟢 <b>01</b> Backup and operations<br/><i>phase 0</i>"]:::done
  p02["🟢 <b>02</b> Repository, CI, settings<br/><i>phase 0</i>"]:::done
  p03["🟢 <b>03</b> Quick wins<br/><i>phase 0</i>"]:::done
  p04["🟢 <b>04</b> Database<br/><i>phase 1</i>"]:::done
  p05["🟢 <b>05</b> Registry<br/><i>phase 1</i>"]:::done
  p06["🟠 <b>06</b> Loader and backfill<br/><i>phase 1</i>"]:::doing
  p07["🟢 <b>07</b> Lake<br/><i>phase 1</i>"]:::done
  p09["🟢 <b>09</b> Connector contract<br/><i>phase 2, any time after 02</i>"]:::done
  ready(["series in one place,<br/>read one way"]):::gate
  p08["⚪ <b>08</b> API<br/><i>phase 1</i>"]:::todo
  p10["🟢 <b>10</b> Events<br/><i>phase 2</i>"]:::done
  p12["🟠 <b>12</b> Entities and infrastructure<br/><i>phases 2 and 4</i>"]:::doing
  p11["⚪ <b>11</b> Rules and alerts<br/><i>phase 2</i>"]:::todo
  p13["🟢 <b>13</b> Forecasting<br/><i>phase 3</i>"]:::done
  p19["⚪ <b>19</b> Foundation-model track<br/><i>phase 3, beside 13</i>"]:::todo
  p21["🟠 <b>21</b> Anomaly detection<br/><i>phase 3, after 11</i>"]:::doing
  p14["🟠 <b>14</b> Scenarios<br/><i>phase 4</i>"]:::doing
  p15["🟠 <b>15</b> Web application<br/><i>phase 5</i>"]:::doing
  p16["🟢 <b>16</b> Dashboards<br/><i>phase 5</i>"]:::done
  p17a["🟢 <b>17</b> part 1: login, sessions,<br/>tokens, access classes<br/><i>before 08</i>"]:::done
  p17["🟢 <b>17</b> part 2: security<br/>and governance<br/><i>what concerns production: 18 G</i>"]:::done
  p18["⚪ <b>18</b> Deployment target<br/><i>host decided in phase 0, move in phase 5</i>"]:::todo

  p01 --> p02
  p02 --> p03
  p02 --> p04 --> p05
  p05 --> p06 --> ready
  p05 --> p07 --> ready
  p02 --> p09 --> ready
  ready --> p08
  p04 --> p17a --> p08
  ready --> p10 --> p11
  ready --> p12 --> p11
  ready --> p13
  p08 --> p15 --> p16
  p08 --> p17
  p11 --> p14
  p13 --> p14
  p11 --> p21
  p13 -.- p21
  p13 -.- p19
  p17 -.- p18
```

- A solid arrow is a dependency; a dotted line joins plans that run side by side.
- **09** can be done at any time after 02; the plans after it need its contract only for the connectors they touch.
- **17** is done in two parts (D-033): part 1 is a library that needs only the database and is merged before 08 starts; part 2 follows 08.
- **18**: the host is decided in phase 0 and moved to in phase 5, with 17. **19** runs beside 13 and shares its data sets and scoring.
- **21** hands its expected bands to the rules engine of 11, as 13 hands it probabilities: 11 decides what is an alert. Its bands from history need only the store; the detector that reads forecasts needs 13.

## 7. How to use the component plans

- Each file in [plan/](plan/) is written so that a smaller model (Sonnet or Opus) can carry it out in one or a few sessions: goal, what to read first, deliverables, numbered steps, acceptance checks, pitfalls.
- **Read [plan/00](plan/00-conventions-and-hints.md) before any of them.** It holds the rules that keep the live system safe and the implementation hints that apply everywhere.
- One plan = one branch = one pull request. A plan is done when its acceptance checks pass on sentinel, not when the code is written.
- When a plan turns out to be wrong, change the plan in the same pull request and add a decision to `docs/DECISIONS.md`.

### Suggested model per plan

The reasoning is in [plan/00 §6](plan/00-conventions-and-hints.md): Fable for decisions that are expensive to reverse and for reviews, Opus for work on live machines and stateful code, Sonnet for well-specified building, Haiku for mechanical edits.

| Plan | State | Build with | Design or review with | Why |
|---|---|---|---|---|
| 01 Stabilise operations | 🟢 | Opus | owner present for the reboot | Live machines; a wrong backup target or restart loses data for good |
| 02 Repository, CI, configuration | 🟢 | Sonnet | Opus for the branch merge and the settings switch under running pollers | Mechanical, test-guarded |
| 03 Quick wins | 🟢 | Opus | – | Concurrent code in a live public server |
| 04 Database | 🟢 | Sonnet (migrations, access layer); Opus (installation, backup rehearsal) | Fable or Opus: one schema review before first use | DDL is given; the schema is costly to change later |
| 05 Registry | 🟢 | Opus | Fable: entity-matching rules before the first full run | Judgement on messy metadata |
| 06 Loader and backfill | 🟢 | Opus | – | Exactly-once loading of 400 M rows beside live collection |
| 07 Lake | 🟢 | Sonnet | Opus if the read function leaks backend details | Well specified |
| 08 API | ⚪ | Sonnet | Opus for caching and for moving the old pages over | Regular endpoints; the switch is the risky part |
| 09 Connector contract | 🟢 | Opus (framework, live pollers); Sonnet (other connectors, one by one); Haiku (argument aliases) | – | A naming mistake re-downloads an archive; a poller mistake loses data |
| 10 Events | 🟢 | Sonnet | Opus for the 112 privacy review | Contained parsers |
| 11 Rules and alerts | ⚪ | Opus | Fable: evaluation semantics before alerts go to outside recipients | State machines; a wrong alert costs trust |
| 12 Entities and infrastructure | 🟠 | Opus; Sonnet for simple registers and tiles | **Fable: the dependency model** | What may honestly be inferred from public data |
| 13 Forecasting | 🟢 | Opus; Sonnet for baselines, endpoints, panels | **Fable: evaluation design and leakage review** | Silent errors invalidate every number after |
| 14 Scenarios | 🟠 | Opus; Sonnet for endpoints and exports | **Fable: specification of each type and its validation** | A plausible but wrong design does real harm |
| 15 Web application | 🟠 | Sonnet | Opus for the skeleton, map architecture and dashboard engine | Bulk of components is routine |
| 16 Dashboards | 🟢 | Sonnet | Opus for indicator definitions | Definitions and SQL |
| 17 Security and governance | 🟢 | Opus; Sonnet for registers and plumbing | **Fable: threat model and access-control review; an external human review before the phase 5 gate** | |
| 18 Deployment target | ⚪ | Opus; Sonnet for compose and runbook text | owner present for the cut-over | Live migration |
| 19 Foundation-model track | 🟠 | Opus (code); Sonnet (cards, exports, plots) | **Fable: experiment design and reading results** | Research judgement |
| 21 Anomaly detection | 🟠 | Opus (rule kind, attribution); Sonnet (baseline job, endpoints, chart band) | **Fable: evaluation design before any rule is enabled** | No labels exist; a detector tuned on its own alerts looks good while it is not ([plan/21](plan/21-anomaly-detection.md)) |
| 20 Hardening | 🟠 | Sonnet (measurements); Opus (anything that stops a service) | owner present for every deliberate outage | The long tests and deliberate faults, collected so that they do not hold up development ([plan/20](plan/20-hardening.md)) |

## 7a. Backlog: left to do, not in a plan's checks

Things put off on purpose. An item leaves the list when it is done or dropped by the owner. Checks that need days, or people who use the system for days, are the other half of the backlog: [plan/20](plan/20-hardening.md).

| Item | What it needs | From |
|---|---|---|
| **Slow traffic on whole road stretches**, as on the old map: speed on every stretch that takes twice the usual time or more, now, over 24 hours and over a week | NAP's table with the shapes of about 107,000 stretches (about 3 GB), fetched once and reduced to the shapes; the travel times are collected already | Plan 15; D-099, owner 2026-12-21 |
| **The readings of road sections in a table of their own**, out of `series` and `obs` (156,504 rows of `series` on 2026-12-22, at most 781,496) | The slow traffic above, which says what the table has to answer; sooner if the rows slow the database down | D-126, owner 2026-12-22 |
| **The earthquake hazard** on the map and in the exposure | ARSO's map server, which answers 503 | Plan 12 |
| **An official list of fire and police stations** in place of OpenStreetMap's | A list from the services themselves | Plan 12; D-101 |
| **Retries of `arso_meteo` through the shared helper** | The end of its archive download | Plan 09 |
| **How long the pollers keep the raw answers** (gzipped copy of every poll, `raw_every`): none, the last 30 days, or all. All are kept for now; about 0.3 GB on 2026-12-22, growing by 1 to 2 GB a year, mostly NAP. Downloaded archives (E-OBS, published datasets, CDS, registers) are the data itself and not part of this | The owner's choice; then `raw_every` or a pruning step in `poller.py`. Existing copies are deleted only on the owner's word (`data/raw/`) | Owner 2026-12-22 |
| **Four more dashboards**: `mobility`, `safety-interventions`, `municipality`, `forecast-skill` | Indicators for the first two; the accuracy of forecasts is on the Forecasts page already | Plan 16, part C |
| **A weekly report on data quality, a monthly one on interventions and costs** | The owner's word on whether they are wanted and who receives them. The daily report is sent on request only (owner, 2026-12-22) | Plan 16, part D |
| **Calendar of data coverage per source** on `data-quality` | An indicator of coverage per day | Plan 16, part C |
| **Time until a river reaches a high-water level**, as a ranking on `rivers` | An indicator worked out from the forecast band | Plan 16, part C |
| **Forecasts of traffic** at the motorway counters | More history (the counters are stored since 2026-12-18) and a choice of counters: all of them every hour would be about 16 million rows a day for each model | Plan 13, part A |
| **Event scores by the hour** for rivers and air: hits, false alarms and lead time for several probabilities. The rule stays at 50 % until then | Back-tests by the hour over past high water and polluted days; by the day it is done (D-104) | Plan 13, step 16 |
| **The catchments of the Drava, Mura and Kolpa abroad** as inputs of the river forecast | Outlines, rain and flows from the neighbouring countries | Plan 13; D-102 |
| **Providers' forecasts scored like our models**: ECMWF's, later ARSO's hydrological forecast and CAMS | ECMWF's is in the store; the others have to be obtained | Plan 13, step 8 |
| **Gust forecasts of ARSO's model ALADIN-SI** (GRIB files, 72 hours ahead), for the dashboard of the burja first | ARSO's help page on the files (`NumericniRezultatiGRIB.html`) read once through the ARSO gate, when the wells, the rivers and the archive leave room: whether gusts are among the fields, how many runs a day, how long they stay, the terms | Plan 13; D-150 |
| **Groundwater: ECMWF's rain after day 4, river levels beside the wells** | A new fit and test of the models | Plan 13; D-121 |
| **Older series of the gauges in Friuli Venezia Giulia** (`pc_fvg`: Soča below the border, Vipava, Nadiža, sea level), into the same series as the live values | The owner sends the [request to the publisher](docs/requests/pc-fvg-history.md) (drafted in Italian): its terms forbid bulk downloads and give older series on request | Plan 09; D-128, owner 2026-12-22 |
| **Older series of the gauges in southern Austria** (eHYD, daily values, beside the live `ehyd`): not downloaded | A stated licence: the history has none, and nobody was asked (owner, 2026-12-22) | Plan 09; D-133 |
| **Expected ranges for all chosen series**, and a warning when a value is unusual | The first set of quantities and the acceptable number of alerts; resting (owner, 2026-12-24: only new sensor sources are added) | Plan 21 |
| **Silent stations that no rule finds**: the radiation network, stations that lost their main quantity, wells that repeat an old reading | A rule for each; resting, as above | Plans 11, 21 |
| **The dew point of road stations whose humidity is stuck at 0 %** | The owner's yes to marking it invalid | Plan 09; D-210 |
| **Mails about warnings on rivers, wind and other dangers** | The owner's word; the engine runs with `--quiet` on purpose | Plan 11 |
| **Weather such as fog or snow in words** on the standard pages | A way to show codes in words; the airport reports keep them in their raw files | Plan 15; D-217 |
| **Small blemishes in the wording of the chat** | The owner's trial of it first, then all in one go | Plan 15; D-209 |
| **Daily values of ARSO before 2015 and its half-hourly archive** | The owner's word; both downloads are paused | Plan 09 |
| **Letters to owners of sensors** (stream levels, groundwater, karst springs, weather stations, particles) | The owner sends them | Plan 09 |

## 8. Decisions that are yours

None of these blocks phase 0 or the start of phase 1.

| # | Decision | My recommendation |
|---|---|---|
| O-1 | Product name, and whether the package is renamed. **Decided 2026-12-20: the portal is SOCA-DT** (digital twin); the foundation model comes later, as its own track. Whether and when the package `soca_fm` is renamed is still open | Name the twin separately from SOČA-FM (the model). Rename the package once, after phase 1 |
| O-2 | Production host: IJS server or VM, a state cloud, or stay on sentinel. **Decided 2026-12-20 for now:** the database runs on sentinel in Docker; its data is in a Docker volume because a folder on E: proved about 80 times slower (D-027), its dumps are on E:; the production host is still to be chosen | Ask for a Linux VM at IJS now (8 cores, 64 GB, 1 TB SSD is enough for years); sentinel remains collector and GPU machine |
| O-3 | Who are the first two real users, and what do they need first | Pick one from civil protection and one analyst; let their first three questions order phase 5 |
| O-4 | What is public, what needs a login | Public: open-licence measurements and official warnings. Login: operations pages, smart meters, 112 detail, scenarios, anything with an unsettled licence |
| O-5 | Who receives hazard alerts, and may the system send them outside the team at all | Team only until phase 3 back-tests exist; the state's official warnings always shown first |
| O-6 | Is the repository to stay public | Yes for code; move deployment detail and the risk list (§9 of the architecture file) to a private place before the next push, or fix them first |
| O-7 | Is NAP's "first value wins" on duplicates deliberate | **Decided 2026-12-20: latest wins.** In code with the `nap` poller of plan 09; day tables written before keep the first value |
