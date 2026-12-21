# Scenarios: what a result may claim, and how each type is checked

*Draft of 2026-12-20, §6 rewritten on 2026-12-21 when type 1 was built, for [plan 14](../plan/14-scenarios.md): the design work the plan asks for before the worker and the types are built. **Not yet reviewed by the owner** (§10).*

When this was first written, plans 12 and 13 were not started, so it fixed only what did not depend on data nobody had seen:

| Part | State | Waits for |
|---|---|---|
| §1–§5 What a result is, what it may claim, indicators, limits | **Fixed** by this document | – |
| §6 Type 1, hazard footprint → exposure | **Built** (`src/soca_fm/scenarios/exposure.py`, D-098), *experimental*; validation protocol fixed, not yet run | The flood extent of August 2023 and the damage assessment (§6.5) |
| §7 Type 2, road closure → accessibility | Specification **provisional**; validation protocol fixed | The road graph and how complete it is (plan 12 step 5) |
| §8 Type 3, asset outage → cascade | Rules are in [DEPENDENCY-MODEL.md](DEPENDENCY-MODEL.md); specification **not written** | Nothing: the model is reviewed and `infra/graph.py` is written (D-091) |
| §9 Type 4, changed weather → forecast difference | **Not written**; only what must be decided before its study | Forecasters and a back-test (plan 13) |

"Provisional" means: the builder may start from it, and must come back to this document, not improvise, when the real data differ from what it supposes. Each supposition is marked **S**.

## 1. Four kinds of claim

A scenario result is one of four kinds of statement. They differ in what stands behind them, so they differ in the words allowed. Every indicator row has exactly one kind (`attrs.claim`).

| Kind | What it is | Stands on | Verbs allowed | Never |
|---|---|---|---|---|
| `count` | Things of a register that lie inside a stated shape | Registers and geometry | "lie inside", "are in", "live in" | "are flooded", "are damaged" |
| `computed` | A quantity worked out on a network under stated rules | A graph and a rule (shortest time) | "would take", "would be reachable over" | "will take", any figure without "on the network as known" |
| `could` | A consequence that follows over stated links | The dependency model | "could lose", "would have no connection" | "fails", "will fail" |
| `statistical` | How a fitted model answers changed inputs | A model and its history | "the model gives", "in the model's response" | "the river will reach" |

A `count` is a fact about the registers, not about the event. "4,200 people live inside the 100-year flood extent" is true whatever happens. "4,200 people would be flooded" is a claim nobody can support with an overlay: the map has no depth, the people may live on the third floor, the water may not come. The interface writes the first sentence and never the second (plan 14 pitfall 1).

Type 1 gives `count`. Type 2 gives `computed`. Type 3 gives `could` (and `count` for the people on the areas reached). Type 4 gives `statistical`. A chain (plan 14 part F) gives a result of the weakest kind in it, in the order `count`, `computed`, `could`, `statistical`.

## 2. What every result carries

No result is stored, returned or printed without these. `scenario_run.summary` holds them, written by the worker at run time and never rebuilt later (code and registers change; the run must go on saying what it said).

| Key in `summary` | Content |
|---|---|
| `assumptions` | The validated `scenario.spec`, and every default the type filled in |
| `base_time` | Also the column; repeated so that an export is complete by itself |
| `method` | `{type, version, code_commit}` |
| `inputs` | What was read: the sources, to credit them; for each register the file it was imported from and its row count (`register_import`); for forecasts the run ids; for relations the count per confidence label |
| `experimental` | True until the type's validation file is merged (§5) |
| `limits` | List of `{code, en, sl}` (§4), as produced by the type for this spec |
| `claim` | The kind of §1 for the run as a whole |
| `headline` | Up to six indicator totals for the tile row, each with its unit, kind and, where it has one, range |
| `excluded` | What was left out and why: entities with unknown position, settlements not on the graph, cells without population data |

The API returns these with every result, in every format. In CSV they are the commented first lines; in PDF the first page; in GeoJSON a top-level member. A test asks every registered type for a result and fails when any key is missing or `limits` is empty.

Other rules:

1. **All or nothing.** A run that fails stores its error and no result rows.
2. **Same in, same out.** Nothing in a run depends on the clock, on row order or on a random seed that is not in `assumptions`. Running again over unchanged data gives equal rows.
3. **`base_time` is honest.** Registers have no history: a run with a `base_time` in the past still reads today's hospitals. `inputs` shows the real dates, and a limit (`L-REG-NOW`) says so whenever `base_time` is more than 30 days before the run.
4. **Access.** A result takes the most restrictive class of anything in `inputs`. Scenarios are `internal` at least.

## 3. Indicators

`src/soca_fm/scenarios/indicators.csv` is the one list of what is built; the rows below for types 2 to 4 are the plan for theirs. A type may write only indicators listed for it.

| Code | Unit | Kind | Rows may be added up | Meaning | Types |
|---|---|---|---|---|---|
| `people_in_area` | persons | count | yes, rows are per municipality and disjoint | Residents, estimated per building (D-080), in the union of the shapes concerned | 1, 3 |
| `people_65_plus_in_area` | persons | count | yes | The same, aged 65 and over | 1, 3 |
| `people_behind_asset` | persons | count | **no** | Residents in the area tied to one asset. Overlaps with other assets | 3 |
| `buildings_in_area` | buildings | count | yes | Buildings whose point lies in the shape, by use | 1 |
| `building_area_m2` | m² | count | yes | Floor area of those buildings (whole building) | 1 |
| `assets_in_area` | assets | count | yes, per type | Point entities of the asked types inside the shape; each also as a row with `entity_id` | 1 |
| `road_km_in_area` | km | count | yes, per class | Length of categorised public roads inside the shape | 1 |
| `footprint_km2` | km² | count | yes | Area of a drawn outline; its geometry is the row's | 1 |
| `road_km_closed` | km | count | yes | Length of the edges removed | 2 |
| `travel_time_min` | minutes | computed | **no** | Time from a settlement to its nearest open facility of a kind, base and scenario, in `attrs` | 2 |
| `detour_min` | minutes | computed | **no** | Scenario time minus base time, per settlement and facility kind | 2 |
| `people_beyond_threshold` | persons | computed | yes | Residents of settlements whose time to the nearest open facility exceeds the stated threshold in the scenario and did not in the base | 2 |
| `settlements_no_access` | settlements | computed | yes | Settlements with a path in the base network and none in the scenario | 2 |
| `people_no_access` | persons | computed | yes | Their residents | 2 |
| `assets_affected` | assets | could | yes, per effect | Entities with an effect of the dependency model; each also as a row with effect, times, `via`, confidence | 3 |
| `peak_value` | the series' unit | statistical | **no** | Highest median in the horizon, base and scenario | 4 |
| `time_to_threshold_h` | hours | statistical | **no** | Hours until the median first exceeds a stated threshold | 4 |
| `p_exceed` | probability | statistical | **no** | Share of the forecast distribution above the threshold at its worst hour | 4 |
| `cost_eur` | EUR | count | yes | *Not built: there is no table `unit_cost`.* Only where `unit_cost` has a row with a basis (plan 12 step 13). Kind `count` × a published rate; its limit names the rate | 1 |

Changes against the list in plan 14 step 3, and why:

- `people_affected`, `buildings_affected`, `critical_assets_affected` become `…_in_area`. "Affected" is the claim the overlay cannot make (§1).
- `settlements_isolated` becomes `settlements_no_access`, with `people_no_access` beside it. "Isolated" survives as a word in running text only for places with no road at all.
- `load_unserved_mw` is dropped: there is no load per substation (dependency model §6).
- `assets_failed_cascade` becomes `assets_affected` with the effect in each row: most of them have not "failed".
- A column says whether rows may be added. Totals are computed from rows (plan 14 step 4) only for indicators where that is allowed; for the others the interface shows a distribution or a list, never a sum.

Three rules for figures about people:

1. **Union first.** Overlapping shapes are merged before people are counted, then the merged shape is cut by municipality. A person is counted once per run.
2. **Small numbers.** A count of residents below 10 for a shape drawn by the user is given as "fewer than 10" everywhere. The number itself is not stored: the row has no value and `attrs.below = 10`. (A small shape can otherwise single out a household.)
3. **No false precision.** The interface rounds people to two significant figures; exports carry the stored value and the rule.

Where a figure has a range (assumed supply areas), `value` is the figure as drawn and `attrs.low`, `attrs.high` the range. A tile shows the range.

## 4. Limits

A limit is a sentence for a reader who is not a specialist, in both languages, with a stable code. Types return the ones that apply to the spec at hand, not a fixed block. The box that shows them is never collapsed.

Common to all types:

| Code | When | English | Slovenian |
|---|---|---|---|
| `L-NOT-FORECAST` | always | This is a what-if computation on stated assumptions. It does not say that the event will happen or how it would unfold | To je izračun »kaj če« ob navedenih predpostavkah. Ne pove, ali se bo dogodek zgodil in kako bi potekal |
| `L-POP-NIGHT` | any people indicator | People are counted where they are registered as living, as of *year*. Workplaces, schools, tourists and the time of day are not taken into account | Prebivalci so šteti po prijavljenem prebivališču, stanje *leto*. Delovna mesta, šole, turisti in ura dneva niso upoštevani |
| `L-POP-GRID` | any people indicator | People are counted on a grid of *size* m cells and spread evenly inside each cell | Prebivalci so šteti po mreži s celicami *size* m in znotraj celice enakomerno porazdeljeni |
| `L-OSM` | a type of facility asked for has entities whose `attrs.origin` begins with `osm:`, also when none lies inside | Some facilities come from OpenStreetMap and may be missing, out of date or slightly misplaced | Del objektov je iz OpenStreetMap; lahko manjkajo, so zastareli ali nekoliko zamaknjeni |
| `L-REG-NOW` | `base_time` more than 30 days before the run | Registers of buildings, roads and facilities are those of today, not of the chosen date | Registri stavb, cest in objektov so današnji, ne z izbranega datuma |
| `L-EXCLUDED` | `excluded` not empty | *n* items could not be placed and are left out; they are listed | *n* elementov ni bilo mogoče umestiti in so izpuščeni; navedeni so v seznamu |

The limits of types 1 and 2 are in §6.4 and §7.4; those of type 3 are §8 of the dependency model, with codes `L-DEP-1` to `L-DEP-6`.

## 5. Checking a type, in general

Three different things can be wrong, and one test does not cover another:

| Level | Question | How |
|---|---|---|
| A. Arithmetic | Does the code compute what the specification says? | The synthetic small world of plan 14 (ten entities, a small graph, a square hazard) with results worked out by hand. In CI |
| B. Data | Do the registers and layers describe the country well enough for the answer to be useful? | One past event, compared with what was recorded then. Written up in `docs/validation/` |
| C. Meaning | Is the hazard layer or the model a good guide to what happens? | Not ours to prove for an official flood map. Reported beside B where the event allows, without a pass mark |

For level B the comparison, its measures and what counts as failing are written **before** the type is run on the event (§6.5, §7.5). A threshold chosen after seeing the result proves nothing. Each validation file has the same sections: what was compared, the sources of the reference with dates, the pre-stated measures, the results, every known reason for disagreement, and what was changed because of it.

A type is shown as *experimental* until its level B file is merged.

## 6. Type 1: hazard footprint → exposure

Built on the layers of plan 12 as they turned out to be. What the draft supposed and found otherwise is in D-098.

### 6.1 Assumptions (`spec`)

| Field | Content | Rule |
|---|---|---|
| `footprint` | one of: `{"kind": "zone", "hazard": "flood", "scenario": "Q10" \| "Q100" \| "Q500"}`, `{"kind": "polygon", "polygon": GeoJSON Polygon}`, `{"kind": "buffer", "entity_id", "metres"}` | Polygon: at most 5,000 points, repaired by `ST_MakeValid`. Buffer: 10 to 25,000 m around an entity. Both at most 2,000 km² |
| `area` | municipality ids, or none for the whole country | – |
| `asset_types` | entity types to list; default: every type with `critical = true` | – |

The flood map has no classes of depth, so none can be chosen. Landslides and wildfire are kept as a grade per building and facility, not as areas (D-083, D-086); they are not offered here, `GET /exposure` answers for them.

### 6.2 Method

Buildings and residents are counted as in `exposure_static`, so that a zone gives the same numbers here and on the map (a test compares them).

1. The footprint is one shape. Pieces that lie on each other count once.
2. Buildings: a building counts when its **point** lies inside, with its whole floor area.
3. People: the sum of the buildings' estimated residents (census cells of 1 km spread over residential area). Those of 65 and over: the building's residents times the share of that age in its cell. Where the census withholds the ages, they are missing from that number and a limit says how many.
4. Roads: the length inside of categorised public roads, by class.
5. Assets: entities that touch the shape, each once, with the municipalities in which its part inside lies. All classes are counted, since scenarios are `internal`: hospitals, health centres and care homes are `restricted`, and leaving them out would look as if there were none. `exposure_static` is for everybody and holds public ones only. One without an exact position that lies up to 100 m outside is listed with `inside = false` and value 0.
6. Everything per municipality. Buildings without one, and assets without a position, are in `excluded`.

### 6.3 What it returns

`people_in_area`, `people_65_plus_in_area`, `buildings_in_area` and `building_area_m2` (by `use`), `road_km_in_area` (by `class`), `assets_in_area` (a row per facility with its geometry), and for a drawn footprint `footprint_km2` with the outline. The zones themselves are not copied into the results: the map has them as a layer.

### 6.4 Limits

The sentences are in the code (`scenarios/base.py`, `scenarios/exposure.py`), in both languages:

| Code | When | Says |
|---|---|---|
| `L-EXP-STATIC` | always | What lies inside, not how deep, how fast, how long or what would be damaged |
| `L-EXP-MAP` | zone | Which official map; a real event does not follow it exactly |
| `L-EXP-UNMAPPED` | zone | The map does not cover the country; how many buildings and residents of the chosen area it says nothing about |
| `L-EXP-DRAWN` | drawn or buffer | The outline is the user's, not a hazard map |
| `L-POP-ESTIMATE` | always | Residents are an estimate from the census, by registered residence; not who is present. Takes the place of `L-POP-NIGHT` and `L-POP-GRID` |
| `L-POP-AGE` | ages withheld | How many residents are missing from those of 65 and over |
| `L-EXP-POINT` | always | A building counts by its point; one whose edge alone is inside is missed |
| `L-EXP-ROADS` | always | Public roads only; a bridge above the area counts as inside |

### 6.5 Validation: the flood of August 2023

Fixed before any run.

**What is tested.** Whether, given the outline of where water was, the registers return something close to what was recorded (level B). Separately, and only reported, how the official 100-year and 500-year maps compare with where water was (level C).

**Footprint of the event.** The flood delineations of the Copernicus Emergency Management Service, activation EMSR680 (requested 2023-08-04; over ten areas of interest, among them Kranj, Dravograd and Žalec; *the product list, formats and licence are to verify before download, and it enters through a connector like any other source*). They are satellite snapshots of standing water in chosen areas at chosen hours. They miss water under cloud, in narrow valleys and in built-up streets, and whatever had drained before the image.

**Reference.**

| Reference | Source | State |
|---|---|---|
| Flood interventions per municipality and day, 2023-08-03 to 2023-08-13 | 112 interventions (SPIN), in the archive since 2005 | Have |
| Damage per municipality: buildings and infrastructure reported damaged | The official damage assessment after the event | *To obtain; cite the report* |
| Roads closed | Reports of the road operators from those days | *To obtain; NAP events exist only from 2026-12* |

**Measures, stated in advance.** Over the municipalities that lie at least partly inside an area of interest:

| # | Measure | Reason to look for a fault |
|---|---|---|
| M1 | Rank correlation (Spearman) between `people_in_area` and the number of flood interventions | Below 0.5 |
| M2 | Of the quarter of municipalities with the most flood interventions, the share with any building in the footprint | Below 80 % |
| M3 | Of the municipalities with buildings in the footprint, the share with at least one flood intervention | Below 80 % |
| M4 | Where the damage assessment gives numbers of buildings: the ratio of `buildings_in_area` to buildings reported damaged, per municipality | Median outside 0.5 to 2 |
| M5 | Of the state-road sections reported closed by water, the share with any length in the footprint | Reported only (closures also came from landslides and washed-out roadbeds) |
| M6 | For the same municipalities, M2 and M3 with the 100-year and the 500-year map in place of the satellite footprint | Reported only (level C) |

These marks are not the gate. A measure beyond its mark means: find the reason and write it down. The type leaves *experimental* when the file is merged and each miss is explained by a named cause, not when numbers look good.

**Known reasons for disagreement, to be checked in this order.** Much of the damage of that event came from torrents and landslides, which no flood-plain outline shows. Interventions count call-outs (a pumped cellar is one), not flooded buildings. The satellite saw only part of the water. Buildings in the register are those of today.

**Output.** `docs/validation/flood-2023.md`, with the sections of §5.

## 7. Type 2: road closure → accessibility (provisional)

### 7.1 Assumptions (`spec`)

| Field | Content | Rule |
|---|---|---|
| `closed` | list of: road edge ids, entity ids of bridges and tunnels, or a polygon (every edge that crosses it) | At least one edge after resolving |
| `facilities` | kinds to reach; default `hospital`, `health_centre`, `fire_station` | Facilities inside a closing polygon stay open unless listed in `closed_facilities` |
| `closed_facilities` | entity ids of facilities taken as shut | This is how a type 3 result enters |
| `speeds` | `free_flow` (default) or `live` | `live`: measured times at `base_time` on the edges that have them, free flow elsewhere |
| `threshold_min` | per facility kind; default 30 for hospitals, 15 for the others | The defaults are proposals (§10) |

### 7.2 Method

1. Each settlement is its centroid, tied to the nearest graph node within 500 m. Settlements without one are `excluded` as "not on the graph".
2. Base: the shortest travel time from every settlement to the nearest open facility of each kind, on the whole graph.
3. Scenario: the same after removing the closed edges and facilities.
4. A settlement with a time in the base and none in the scenario has no access. One without a time in the base is a gap in the data: `excluded`, never counted as cut off.
5. Changes under one minute are not reported.

**S2.** The graph holds state roads and municipal roads down to the class that reaches every settlement. If more than 2 % of residents live in settlements "not on the graph", the type is not offered until the graph is better.

**S3.** Free-flow times come from the speed limit or a table per road class. The table is part of `assumptions`.

### 7.3 What it returns

Per settlement and facility kind: `travel_time_min` (base, scenario, nearest facility in each), `detour_min`. In total: `road_km_closed`, `settlements_no_access`, `people_no_access`, `people_beyond_threshold`. The headline for `detour_min` is the median and the 90th percentile weighted by residents, never a sum.

### 7.4 Limits

| Code | When | English | Slovenian |
|---|---|---|---|
| `L-ACC-NETWORK` | always | Times are computed on the road network as known to the system. Tracks and roads missing from it are not used | Časi so izračunani po cestnem omrežju, kot ga pozna sistem. Poti in ceste, ki jih v njem ni, niso upoštevane |
| `L-ACC-FREEFLOW` | `speeds = free_flow` | Times assume an empty road at the permitted speed. Emergency vehicles, queues and weather are not taken into account | Časi veljajo za prazno cesto pri dovoljeni hitrosti. Intervencijska vozila, zastoji in vreme niso upoštevani |
| `L-ACC-LIVE` | `speeds = live` | Measured speeds of *time* are used where available (*share* of the route length); they will change once traffic is diverted | Kjer so na voljo, so uporabljene izmerjene hitrosti ob *času* (*delež* dolžine poti); po preusmeritvi prometa se bodo spremenile |
| `L-ACC-NO-REROUTE` | always | Diverted traffic is not modelled; real detours through small roads are slower than shown | Preusmerjeni promet ni modeliran; dejanski obvozi po manjših cestah so počasnejši od prikazanih |
| `L-ACC-CENTROID` | always | Each settlement is one point. Houses far from it may fare differently | Vsako naselje je ena točka. Za oddaljene hiše lahko velja drugače |
| `L-ACC-NEAREST` | always | The nearest facility by road is used. Which hospital actually takes a patient depends on its departments and capacity | Upoštevan je po cesti najbližji objekt. Katera bolnišnica bolnika dejansko sprejme, je odvisno od oddelkov in zmogljivosti |

### 7.5 Validation

Fixed before any run. Two cases, because they test different things.

**Case A, detour times.** One real closure of at least a week on a state road with a signed detour (*to choose: from NAP events once a few weeks exist, or a documented earlier one; name the source of the closure and of the detour*). Five settlement–facility pairs chosen before running: two whose shortest route used the closed section, two near it whose route did not, one far away.

| # | Measure | Reason to look for a fault |
|---|---|---|
| A1 | Base time of each pair against a public routing service without traffic, read by hand, service and date noted | Any pair off by more than 15 % and more than 3 minutes |
| A2 | Scenario time of the two affected pairs against the same service with the closure avoided | Off by more than 20 % and more than 5 minutes |
| A3 | The three other pairs | Any change of a minute or more |
| A4 | The route the model takes for the two affected pairs against the signed detour | Reported; a shorter route over smaller roads than the signed one is expected and is what `L-ACC-NO-REROUTE` is for |

**Case B, loss of access.** The flood of August 2023 in the upper Meža valley: Črna na Koroškem was reported unreachable by road from 4 August, with a provisional track from the Šoštanj side on 6 August (*news reports; replace with the road operator's or civil protection's record of which sections were closed when*). Closing those sections must give Črna and the settlements behind it as `settlements_no_access`, and no settlement outside the valley.

| # | Measure | Reason to look for a fault |
|---|---|---|
| B1 | Settlements reported cut off that the model gives as without access | Any missing: the graph holds a road that was not passable or does not exist |
| B2 | Settlements the model gives as without access that were not reported so | Any: the graph lacks a road |

**Output.** `docs/validation/closure-<name>.md` and `docs/validation/access-2023-meza.md`.

## 8. Type 3: asset outage → cascade

The rules, effects, wording, limits and checks are in [DEPENDENCY-MODEL.md](DEPENDENCY-MODEL.md) and are not repeated. After its review, this section gets the `spec` (failed entities, start, duration, resources) and the mapping of the cascade's rows to `assets_affected`, `people_in_area` and `people_behind_asset`. Already fixed here:

- Both answers of the dependency model (§5.3 there) are computed in one run and stored with `attrs.answer = 'firm' | 'with_assumed'`. A run has no switch that hides one of them.
- A facility that goes `out_of_service` may be handed to type 2 as `closed_facilities`. This is a chain (plan 14 part F) and its claim is `could`.
- The type is *experimental* until an expert has read one reproduced outage (dependency model §9).

## 9. Type 4: changed weather or demand → forecast difference

Nothing is specified until plan 13 has forecasters and a back-test. The gate of plan 14 step 26 stands. Fixed here, because it must be decided before anybody looks at results:

1. The sensitivity study is written down first: which target groups, which past events, which scalings, and for each group the numbers that mean "pass". The file is committed before the study runs, and the study's report cites its commit.
2. At least: the direction of the response (more rain, more discharge) at every gauge of the group; monotone response over the scalings on average over events; the size of the response to observed in place of forecast rainfall against what the river did, for events the model was not fitted on.
3. A group that fails stays off, with the reason shown where the type would be offered. No per-gauge exceptions inside a failed group.
4. A changed input beyond the 99.9th percentile of its history gets the limit and a mark on every figure; beyond the largest value ever observed the run is refused.

## 10. For the owner to decide

| # | Question | Proposal in this draft |
|---|---|---|
| Q1 | The renaming of indicators away from "affected" and "isolated" (§3) | As proposed |
| Q2 | Residents below 10 shown as "fewer than 10" for drawn shapes | As proposed |
| Q3 | Time thresholds: 30 minutes to a hospital, 15 to a health centre or fire station | Placeholders. If there are official target times, they replace these with their source |
| Q4 | The marks of §6.5 and §7.5 | As proposed; they trigger a search for the cause, they are not the gate |
| Q5 | Slovenian wording of the limits (§4, §6.4, §7.4) | To be read and corrected by the owner (plan 14, pitfall 1) |
| Q6 | A type stays *experimental* until its validation file is merged | As proposed |
