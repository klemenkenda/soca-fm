# Dependency model

*Written on 2026-12-20 for [plan 12](../plan/12-entities-and-infrastructure.md) part D, step 8. **Reviewed by the owner on 2026-12-21** (D-089); the decisions are in §11.*

This document says what the twin may claim about one piece of infrastructure depending on another, what each claim rests on, how a failure is followed through those dependencies, and how the result is worded. Scenario type 3 ([plan 14](../plan/14-scenarios.md) part D, [SCENARIOS.md](SCENARIOS.md)) and `infra/graph.py` are built on it.

## 1. What the model is for, and what it is not

It answers one question: **if these assets are out of service from time T for D hours, what else could lose a supply or its road access, and how many people live there?**

It is a list of stated links between things, followed mechanically. It is not a simulation:

- It does not compute power flows, voltages, overloads or protection trips. An outage that spreads because other lines overload is outside it.
- It does not model switching. Operators restore most customers after a substation fault by feeding them from a neighbour; the model does not know those options.
- It does not model repair or restoration. Everything given as failed stays failed for the stated duration and returns at its end.

So its answer is an **upper outline of who could be touched**, not a forecast of who will be. Every rule below is chosen so that this stays visible to the reader.

## 2. Words

| Word | Meaning |
|---|---|
| **Failed** | Out of service by assumption: the user named it, or an earlier scenario step did (a flood footprint, a road closure). The model never decides by itself that something fails first |
| **Resource** | What a link carries: `power`, `road`, `water`. Nothing else in this version |
| **Effect** | What the model concludes about another entity. One of the four in §5 |
| **Confidence** | How the link is known: `declared`, `derived` or `assumed` (§3) |
| **Supply area** | A polygon said to be fed by one supplier. An entity of type `supply_area` |

## 3. Three kinds of knowledge

Every `relation` row of type `supplies`, `depends_on` or `connects` carries `attrs.confidence`:

| Label | Meaning | Example | May be shown as |
|---|---|---|---|
| `declared` | The operator of the asset, or an official register, states the link | A distribution company's list of which substation feeds which settlement | a fact of the stated date |
| `derived` | Computed by a stated method from data that describe the thing itself | A village reachable over one bridge only, from the road graph | a result of a computation, with the method and the data's completeness |
| `assumed` | A rule of thumb where no data exist | The nearest substation feeds this area | an assumption, never a fact |

Rules:

1. A relation without a label is not loaded. `relation.source` names where it came from (`declared:<register or operator>`, `derived:<method>`, `assumed:<rule>`), and `attrs.origin_date` the date of the data.
2. A conclusion is only as good as its weakest link. When a conclusion rests on several links, its confidence is the weakest of them. When it can be reached in several ways, the strongest way counts.
3. When declared data arrive for a link that was assumed, the assumed row is replaced, not kept beside it.
4. `derived` is not "certain". It inherits the gaps of its data. Each derived relation type names the completeness of its source in §4, and results repeat it.

## 4. The links

Direction as stored: `supplies` goes from the supplier to what it feeds; `depends_on` from the dependant to what it needs; `connects` from a line to each of its two ends.

| # | Relation | From → to | Resource | How obtained | Confidence | Completeness, stated with every result |
|---|---|---|---|---|---|---|
| L1 | `connects` | power line → substation or plant | power | Lines within 200 m of a substation, both from the GURS cadastre of public infrastructure; ELES line names matched where they exist | `derived` | Transmission (110 kV and above) only; lines missing from the open data make the grid look weaker than it is |
| L2 | `supplies` | substation → supply area | power | **Not public.** Rule in §4.1 | `assumed` | Each area is a geometric guess |
| L2d | `supplies` | substation → supply area | power | Feeder or supply-area data given by a distribution company | `declared` | As stated by the company, with its date |
| L3 | `depends_on` | asset → substation | power | The asset lies in the substation's supply area | that of the `supplies` link | As L2 or L2d |
| L4 | `depends_on` | settlement or asset → road edge | road | Road graph: every edge whose removal alone cuts the place off from the main network (§4.2) | `derived` | Only as complete as the road graph; forest and field tracks are not in it |
| L5 | `supplies` | water source or plant → water supply area | water | Only from an official register of supply zones or from the utility | `declared` | – |
| L6 | `depends_on` | water or wastewater asset → substation | power | From the utility (which pumps, which have generators) | `declared` | – |
| L7 | `upstream_of` | river reach → river reach | – | Hydrography (plan 12 step 4) | `derived` | Not followed by the cascade (§5.4) |

There is **no assumed link for water, gas, heat or telecommunications.** Water flows by gravity, pressure zones and reservoirs; "the nearest source" is wrong too often to be worth showing. Without declared data these resources are absent, and results say so (§8).

### 4.1 The assumed supply area (L2)

Public data do not say which substation feeds which customer. The rule:

1. Suppliers are the substations with a side at 110 kV or above that feed a distribution network (in the GURS cadastre of public infrastructure: stations with an object run by one of the five distribution companies, without the switchyards of power plants). Smaller transformer stations are not used: which one hangs on which is not known either.
2. The country is cut by the territories of the five distribution companies (who runs the poles, cabinets and transformer stations of a settlement, from the same cadastre). Inside a territory every point belongs to the nearest supplier of that company, by straight line. The resulting polygon is the supplier's `supply_area`, `geom_quality = 'approximate'`, `access_class = 'internal'`.
3. Part of each area is **contested**: the points where the second nearest supplier is less than 1.25 times as far as the nearest. There the rule is close to a coin toss. The rest is the **core**.
4. People of an assumed area are always given as a range: *low*, those for whom this supplier alone comes into question (the core); *drawn*, those of the area as drawn; *high*, everybody for whom it is among the nearly nearest. Residents are counted from the homes. For several suppliers out at once, *low* are those whose every possible supplier is out, *high* those with at least one.

The factor 1.25 is a choice, not a measurement. It is checked, and changed if needed, against the first declared supply areas (§9).

What the rule ignores, and results must say: real feeders follow roads and valleys, not straight lines; towns are fed from several substations; boundaries between companies are not sharp at their edges; the cadastre may lack a substation.

### 4.2 Road access (L4)

Stored relations cover only the simple case: a place whose connection to the main road network runs over one edge, or over a chain of such edges (a valley road, a bridge). Each such edge gets a `depends_on` link from the settlement and from every critical asset behind it.

What several closures together do is not stored. Scenario type 2 computes it on the graph; **the cascade does not call it yet**, so of several closed roads it finds only what each does alone. As built (`infra/road_access.py`): a settlement counts as behind an edge when 90 % of its residents are; consecutive edges with the same places behind them are one `road_segment`; a road that ends within 5 m of another counts as joined, because a missed single access is better than an invented one; a road that ends at the national border goes on in the neighbouring country (D-095); a bridge or tunnel on such a road is linked like the road itself; `minor_road` says that a forest or uncategorised road, or a public path across the border, may lead round. Checked against OpenStreetMap on 2026-12-21: of the places without that mark 9 % have another road there.

"Main network" means the largest connected part of the road graph. A place that is not connected to it in the unharmed graph is a gap in the data, not an isolated place. It is listed as "not on the graph" and left out of every count.

### 4.3 Backup

A dependant may ride through a loss for some time. `attrs.backup_hours` on its `depends_on` link says how long, per resource. It has its own `attrs.backup_confidence`, `declared` or `assumed`:

- `declared`: stated by the operator of the asset.
- `assumed`: a default for the asset type, **only** from a cited rule or standard (`attrs.backup_basis` with the citation). No default is invented. Without a basis the value is empty.

An empty value does not mean "no backup". It means the model stops at "loses mains supply" and says that backup is unknown (§5.2).

## 5. How a failure is followed

### 5.1 Effects

The model does not say "fails" about anything the user did not name. It says one of:

| Effect | Meaning | Reached when |
|---|---|---|
| `cut_off` | A substation or plant has no remaining connection to the rest of the transmission graph | Every line that `connects` it has failed, or leads only to stations that are themselves failed or cut off |
| `supply_lost` | The entity's normal supply of a resource is gone | Its supplier is failed or cut off. For an area: its `supplies` link. For an asset: its `depends_on` link |
| `out_of_service` | The entity can no longer work | `supply_lost`, a known `backup_hours`, and the loss lasts longer than that |
| `no_road_access` | The place cannot be reached by road from the main network | An edge it `depends_on` for road has failed, or type 2's computation finds no path |

### 5.2 Rules

1. **A failed line has no effect of its own.** Effects start when a substation is failed or `cut_off`. Most stations have more than one line, so one line down usually changes nothing; a station on a single line is `cut_off` with it. The grid as known is in pieces even unharmed (one of 92 stations, one of 13, one of 3, six single ones): a station is compared with its own piece, and pieces of fewer than three stations are never called cut off. **Many lines have no name in the cadastre, and those that touch are one entity**: such an entity at more than two stations is not followed, and the answer says so (`not_followed`). Parallel circuits are not seen, so `cut_off` is found more often than it is true.
2. **A failed power plant causes no supply loss.** Whether the country has enough generation is a question of the whole system and its imports, not of this graph. The plant is listed; nothing follows from it.
3. **Timing.** `cut_off`, `supply_lost` and `no_road_access` begin at the moment their cause begins. `out_of_service` begins `backup_hours` later. If the stated duration ends first, `out_of_service` is not reached, and the result says the backup would have lasted.
4. **Unknown backup.** The chain stops at `supply_lost`, marked `backup: unknown`. It is not continued as if there were none.
5. **Alternatives.** Links of one dependant for one resource that share `attrs.alt_group` are alternatives: the supply is lost only when all of them are. Links without a group are each needed.
6. **Every entity once.** An entity gets each effect at most once, at the earliest time any path gives. Loops (a plant that needs the grid to start, a substation fed by that plant) end there. Ties are broken by `entity_id`, so the same input gives the same output.
7. **Nothing returns early.** At `T + D` everything named as failed returns and every effect ends. Partial restoration is not modelled.
8. **No probabilities.** There are no data from which to estimate the chance that a link carries a failure. A number would read as knowledge. The uncertainty is carried by the confidence label, by the ranges of §4.1 and by showing two answers (§5.3). `attrs.p` is not used until someone has an estimate with a source.

### 5.3 Two answers

Every cascade is computed twice: over `declared` and `derived` links only, and over all links. Both are stored and shown side by side. The first is short and firm; the second is longer and partly guessed. A consequence that appears only in the second is marked `assumed` wherever it is shown.

With today's data the first answer holds: the stations cut off in the transmission graph, the places that lose road access, and anything utilities have declared. Supply areas, and with them almost all figures about people without electricity, are in the second.

### 5.4 What the cascade does not follow

- `upstream_of`. Water moving downstream is a hazard, not a dependency. It belongs to scenario types 1 and 4.
- Containment. That a hospital lies in a flooded municipality is an exposure result of type 1; its output may be the failed set here.
- People. "Served by" is not a dependency. People are counted on the areas that lose supply or access (§6).

### 5.5 Function

`infra.graph.cascade(failed, at, duration, include_assumed) -> rows`:

| Column | Content |
|---|---|
| `entity_id` | the entity affected |
| `effect` | one of §5.1 |
| `resource` | `power`, `road`, `water` |
| `starts_at`, `ends_at` | when the effect holds |
| `via` | the chain of entity ids from a failed entity to this one |
| `confidence` | weakest link of `via` |
| `backup` | `none stated`, `unknown`, or hours with its own confidence |

This replaces the columns `entity_id, fails_at, via, confidence` of plan 12 step 10: one time and the word "fails" cannot carry the difference between losing mains supply and going out of service.

## 6. People

- People are counted on areas, once: residents (`pop_grid`) of the union of all areas with `supply_lost`, and of the union of all places with `no_road_access`. A person in two affected areas counts once.
- Counts per failed asset ("people behind this substation") are a different figure. They may overlap and are never added up.
- The catchment of a hospital or health centre (who would normally go there) is not part of this model. Type 2 computes it as travel time; a hospital that is `out_of_service` here is passed to type 2 as a closed facility.
- Megawatts are not given. Load is known per distribution company, not per substation; spreading it by population would be a second guess on top of the first.

## 7. Wording

The words are part of the model. The interface, exports and the API's text fields use these patterns and no stronger ones. The owner read the Slovenian and found it correct.

| Case | English | Slovenian |
|---|---|---|
| Heading of any cascade result | What could be affected | Kaj bi lahko bilo prizadeto |
| `cut_off`, derived | Would have no remaining connection in the transmission network as known from open data | V prenosnem omrežju, kot ga poznamo iz odprtih podatkov, ne bi imel več nobene povezave |
| `supply_lost`, declared | Would lose its normal electricity supply (source: *operator*, *date*) | Ostal bi brez redne oskrbe z elektriko (vir: *upravljavec*, *datum*) |
| `supply_lost`, assumed | Could lose its normal electricity supply. Assumed: this area is taken to be fed by the nearest substation; the real feeder is not known to the system | Lahko bi ostal brez redne oskrbe z elektriko. Predpostavka: območje naj bi napajala najbližja razdelilna transformatorska postaja; dejanski napajalni vod sistemu ni znan |
| backup unknown | Whether and how long it has backup power is not known to the system | Ali ima rezervno napajanje in za koliko časa, sistemu ni znano |
| backup lasts | Stated backup of *h* hours would cover the outage | Navedeno rezervno napajanje (*h* ur) bi izpad premostilo |
| `out_of_service` | Stated backup of *h* hours would run out at *time* | Navedeno rezervno napajanje (*h* ur) bi se izteklo ob *času* |
| `no_road_access`, derived | Could not be reached by road on the road network as known to the system | Po cestnem omrežju, kot ga pozna sistem, ne bi bil dostopen |
| people, assumed | Between *low* and *high* residents live in the area assumed to be fed from here | Na območju, ki naj bi se napajalo od tu, živi med *low* in *high* prebivalcev |

Never used: "will fail", "fails", "blackout of", "bo izpadel", a single figure of people for an assumed area without its range, a map that draws assumed supply areas with the same line as municipal borders.

On maps, assumed areas are hatched and their borders dashed; the contested part is lighter. The legend names the rule.

## 8. What is left out, and what the reader is told

Shown with every cascade result, in plain language:

1. Only electricity and road access are followed, and water where a utility has declared it. Telecommunications, gas, heat, fuel delivery for generators, control systems and staff are not.
2. No switching or re-supply from neighbours, so real outages are usually smaller and shorter than this outline.
3. No overload or protection effects, so an outage that spreads through the network itself is not found.
4. Supply areas are assumptions unless marked otherwise.
5. Missing lines or roads in the data make places look cut off that are not.
6. One cause striking many assets at once (a storm, a flood) is not found by the cascade. It enters as the failed set, from the user or from an exposure scenario.

## 9. How the model is checked

Before type 3 loses the label *experimental*:

| Check | Against | Passes when |
|---|---|---|
| The assumed areas tile each company's territory | Geometry | No gaps, no overlaps; every critical asset lies in exactly one area. *2026-12-21: 96 areas, 20,273 km², as much as the municipalities; 859 assets, each with one supplier; 2.11 million residents, 77 % of them in the cores* |
| The transmission graph is plausible | ELES line list (names already collected) | Every ELES line has a matching `power_line`, or the reason is known (*19 of 27 on 2026-12-21*); no substation is `cut_off` in the unharmed graph (*holds, 2026-12-21*) |
| Single-access places are real | Ten places picked at random, by hand on a map | At least nine have indeed one road in. ***Not done yet**: on 2026-12-21 the public servers of OpenStreetMap did not answer* |
| The assumed areas resemble reality | The first declared supply areas from any distribution company; failing that, published notices of planned cuts if they name substation and settlements (*to verify that such notices exist in usable form*) | Reported: the share of residents whose assumed supplier equals the real one, in the core and in the contested part separately. No pass mark is set before the first comparison; the figure is published with the model, and the factor of §4.1 revisited |
| A past outage is reproduced | The ice storm of February 2014 around Postojna and Pivka (reported: on the order of 120,000 to 150,000 households without electricity at the peak, *figures from news reports, to replace with the official report*), with a domain expert | The expert's reading of what the model gets right and wrong is written into `docs/validation/` |

The synthetic test of plan 12 step 10 (ten nodes, expected rows computed by hand) covers the mechanics: timing, backup, alternatives, loops, the two answers.

## 10. Access

- `relation` rows of type `supplies` and `depends_on`, `supply_area` entities and every cascade result are `internal` (plan 12 pitfalls, plan 17). `connects` between entities of the public cadastre may be `public`.
- Declared data from an operator take the class the operator sets, never below `internal`.
- A list of what depends on what is more sensitive than its parts. Exports of cascade results are written to `audit_log`.

## 11. What the owner decided (2026-12-21)

| # | Question | Decision |
|---|---|---|
| Q1 | May assumed supply areas be shown at all, before any distribution company has given data? | Yes, to roles `analyst` and above, always with range, hatching and the sentence of §7. **Agreed** |
| Q2 | No probabilities (§5.2 rule 8) | **Agreed**: none as long as there are no data |
| Q3 | No megawatts (§6) | **Agreed**: nothing is guessed |
| Q4 | Default backup hours per asset type | None. Backup is `unknown` until the operator or a cited rule says otherwise |
| Q5 | Water without declared data is absent, not approximated | **Agreed** |
| Q6 | Slovenian wording of §7 | **Read and correct as written** |

## 12. What is built (D-091)

- `infra/supply.py`: territories, assumed supply areas (entities `supply_area`, table `supply_area` with the core and the range, table `supply_cell` with the residents by possible suppliers), `depends_on` from assets to substations.
- `infra/road_access.py`: single accesses (entities `road_segment`, table `road_access`).
- `infra/graph.py`: `cascade` with the columns of §5.5, `people` for §6, `both` for the two answers of §5.3.
- `relation.attrs` keys: `confidence`, `origin_date`, `resource`, `contested`, `distance_km`; read but not yet written, as nobody has declared any: `alt_group`, `backup_hours`, `backup_confidence`, `backup_basis`.
- Not built: an interface or an API route. Scenario type 3 (plan 14) brings them, with the words of §7.
