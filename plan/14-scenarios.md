# 14 Scenarios: what-if

**Phase 4.** Depends on 08, 12; type D also on 13.

**Suggested model:** **Fable** for the design work in this plan: the specification of each scenario type, what it may claim, and the validation against past events. These are the places where a plausible-looking but wrong design does real harm. Opus for implementing the worker and the four types once specified. Sonnet for the API endpoints, result tables and export.

## State (2026-12-22)

Begun; four of the six acceptance checks are met. The other two wait for types 2 to 4 and for the validation of type 1. Built in `src/soca_fm/scenarios/` (D-098): the framework of part A (types, worker, indicators, results, API) and **type 1** (part B, steps 8 to 11). It is shown as *experimental*: its validation (step 12) is not done.

- **Type 2** (part C) is built since 2026-12-23, without a page (D-187, `scenarios/closure.py`), and *experimental*: neither case of its validation is done.
- **Which roads matter most** (D-196, `scenarios/breaks.py`): computed and served since 2026-12-23, with the page `/scenarios/roads`.
- **Not built:** types 3 and 4, chaining (F), costs (no `unit_cost` table), PDF (with the page, plan 15). For type 3 the dependency model is agreed (D-089) and the cascade runs in memory (D-091); a scenario type around it is not written. For type 4 forecasts take weather since D-088; its gate (step 26) is not passed.
- The design is `docs/SCENARIOS.md` (D-044), still to be reviewed by the owner. Where it differs from the steps below, it holds: indicators are named by what was counted, not "affected" or "isolated"; `load_unserved_mw` is dropped; each indicator says whether its rows may be added up; both cascade answers (with and without assumed links) are always computed.

### The page of D-196, planned 2026-12-23

"Katere ceste so najpomembnejše" / "Which roads matter most", under the scenarios, on `GET /scenario-breaks`. With plan 15, after its cards. Place names and numbers from the lists stay out of the repository, also in tests and pictures: invented ones there.

1. **Three switches:** summer or winter; hospital or fire station; without a way or at least 10 minutes longer. They stand in the address, so that a view can be passed on. It opens on the reading of the season (winter from November to March).
2. **Map and list beside each other:** the places numbered on the map, the same numbers in the list with a bar and the residents. Ten rows, then all twenty. A choice in one is a choice in the other.
3. **The chosen place under the map:** summer and winter beside each other with the winter road that makes the difference (`because`), the settlements, whether there may be a way abroad or over forest roads, the facilities left without a connection. In the lists of longer ways the residents at 9, 10 and 11 minutes, and a mark "uncertain" where the row is `shaky`.
4. **Always visible, not folded:** what the list does not say; the winter roads and those open with chains; the winter closures that fit no road; the date of the computation and the speeds.
5. **Words:** "brez poti po javnih cestah v Sloveniji", never "odrezani".
6. **Who sees it:** the link appears only for whom the endpoint answers; others get "not found".
7. **States:** nothing computed yet; no winter closures, so no winter reading.

Checks: both languages, 390 px, dark, by keyboard; every number on the map has its row in the list. Later, not in this step: "compute this closure" from a row, which needs the scenario form for closed roads.

## Goal

A user states assumptions ("the Sava reaches its 100-year flood extent", "this bridge is closed", "this substation is out for 12 hours", "it rains twice the forecast amount"), the system computes consequences with the models it has, and stores assumptions, method, results and limits together, so that two scenarios can be compared and any result can be explained.

## What this is and is not

- It **is** overlay, network and propagation analysis on real registers and live state, plus statistical forecasts under changed inputs.
- It is **not** a hydraulic, power-flow or traffic-assignment simulator. Where such a model exists elsewhere (ARSO's hydrological models, ELES's network models), the twin should consume its outputs as a scenario input rather than imitate it.
- Every result carries: the assumptions, the data vintage (`base_time`), the method version, and a list of limits written for a non-specialist. No scenario result is shown without them.

## Read first

- Plan 04 `scenario`, `scenario_run`, `scenario_result`, `job`; plan 12 parts C–E and `docs/DEPENDENCY-MODEL.md`; plan 13 parts B–D
- PLAN.md §2 principle 8

## A. Framework (`src/soca_fm/scenarios/`)

1. A scenario type is a class:
   ```python
   class ScenarioType(Protocol):
       code: str; version: str
       spec_model: type[BaseModel]                 # Pydantic schema of the assumptions
       def run(self, spec, base_time, ctx: RunContext) -> None   # writes scenario_result rows through ctx
       def limits(self, spec) -> list[str]         # plain-language limits, both languages
   ```
   Registered in a dict; `scenario.type` names it; `scenario.spec` validates against `spec_model` on creation.
2. Worker: `python -m soca_fm.scenarios worker` claims `job(queue='scenario')`, sets `scenario_run.status`, runs with a time limit (default 10 min), stores `summary` (headline indicators) and `code_commit`. Failures store the error and never a partial result (one transaction per run, or delete on failure).
3. Indicators are a controlled list (`scenarios/indicators.csv`: code, name_en, name_sl, unit, description): `people_affected`, `people_65_plus_affected`, `buildings_affected`, `building_area_m2`, `critical_assets_affected` (by type), `road_km_closed`, `detour_minutes` (per origin–destination pair), `settlements_isolated`, `load_unserved_mw`, `assets_failed_cascade`, `cost_eur` (only with unit costs that have a basis, plan 12 step 13), `time_to_threshold_h`, `peak_value`.
4. Results are rows (`indicator`, optional `entity_id`, `ts`, `value`, `geom`, `attrs.confidence`). Totals are computed from rows, not stored twice.
5. Reproducibility: a run records the ids of the hazard layers, register versions (`attrs.origin` dates) and forecast runs it used. Re-running a scenario creates a new run; old runs stay.
6. API (plan 08): create, list, run, poll status, results as JSON/GeoJSON/CSV, and `GET /scenario-runs/compare?a=&b=` returning indicator differences.
7. Access: scenarios are `internal` by default; owner and roles `analyst`+ may create; results inherit the most restrictive class of the data they used.

## B. Type 1: hazard footprint → exposure

8. Spec: `{hazard_source: {"zone": {hazard, scenario, min_level}} | {"polygon": GeoJSON} | {"buffer": {entity_id, metres}}, "area": municipality ids or bbox (optional), "asset_types": […]}`.
9. Method: intersect the footprint with point entities, `pop_grid` (area-weighted cell shares), `building`, road edges (length inside). For standard zones read `exposure_static`; for ad-hoc polygons compute (limit footprint area to keep it under the time limit).
10. Outputs: counts by type and municipality, people (total, 65+), road km by class, list and geometry of critical assets inside, optional `cost_eur`.
11. Limits text: footprint is static (no depth or duration unless the layer has classes); population is residential night-time population of year X; OSM-derived assets may be incomplete.
12. Validation: the August 2023 flood. Compare exposed municipalities and road closures with what was reported (NAP events exist only from 2026-12; use the official damage reports and SPIN interventions per municipality from the archive). Write the comparison into `docs/validation/flood-2023.md`.

## C. Type 2: road closure → accessibility

13. Spec: `{closed: [edge ids | entity ids of bridges/tunnels | polygon], "pairs": "hospitals" | "fire_stations" | explicit origin–destination list, "use_live_speeds": bool}`.
14. Method: remove edges; recompute shortest travel times (free-flow or live FCD times at `base_time`) from every settlement centroid to its nearest open hospital, fire station and health centre; compare with the base network.
15. Outputs: `detour_minutes` per settlement (population-weighted summary), `settlements_isolated`, people whose time to the nearest hospital exceeds a threshold (e.g. 30 min), the new nearest facility per settlement.
16. Limits: no congestion effect of rerouted traffic; local roads as complete as the graph; travel times are free-flow unless live speeds are used.
17. Validation: a real long closure with known detour (pick one from NAP events once a few weeks exist, or a documented historical one) and compare detour times with a routing service by hand for five pairs.

## D. Type 3: asset outage → dependency cascade

18. Spec: `{failed: [entity ids], duration_h, "consider": ["power","road","water"], "include_assumed_links": bool}`.
19. Method: `infra.graph.cascade` (plan 12 step 10) with backup durations; for each consequentially failed asset add the people it serves where known (hospital catchment by nearest-facility assignment from type 2's machinery; substation service area).
20. Outputs: `assets_failed_cascade` with `fails_at`, `via` and confidence; people affected per hour; a timeline.
21. Limits: links marked `assumed` are approximations of supply areas and are listed separately; no load transfer or switching is modelled; results show what *could* be affected, not what would be.
22. `include_assumed_links=false` must give a useful (smaller) answer; the UI shows both side by side.
23. Validation: with a domain expert (ELES or a distribution company, civil protection) on one past outage. Until then the type is labelled *experimental* in the UI.

## E. Type 4: changed weather or demand → forecast difference

24. Spec: `{target_group, "changes": [{"covariate": "precipitation", "op": "scale", "value": 2.0, "from": t0, "to": t1, "area": …}, {"op": "shift", "covariate": "temperature", "value": -5}], "model": …}`.
25. Method: build the context as in plan 13, apply the changes to the **future covariates**, run the model for base and changed inputs with the same seed, store both as forecast runs with `scenario_run_id`, and report differences: peak, time to threshold, probability of exceedance.
26. **Gate before this type is enabled for any target group**: a sensitivity study. For past events in the back-test period, feed the model the *observed* rainfall instead of the forecast and check that its response moves in the right direction and by a plausible amount compared with what happened; also check monotonicity (more rain never gives less discharge on average) over a grid of scalings. A zero-shot foundation model may ignore covariates or respond unphysically; if the study fails for a group, the type stays off for it and the reason is recorded. Fine-tuned SOČA-FM (plan 19) and simple fitted rainfall–runoff or regression models registered as `Forecaster`s are alternatives that may pass where zero-shot does not.
27. Limits: statistical response learned from history; extrapolation beyond observed extremes is unreliable and flagged when changed inputs exceed the historical 99.9th percentile; no hydraulics.

## F. Chaining (after the four types work alone)

28. A composite spec lists steps whose outputs feed the next: changed rain → river forecast → gauges above the third high-water level → the matching flood zones (a table mapping gauge and level to `hazard_zone.scenario`, where the flood maps provide it) → exposure → road closures inside the footprint → accessibility. Implement as an ordered list executed by the worker, each step a normal type with inputs resolved from earlier results. No general workflow engine.

## G. Presentation

29. The scenario page (plan 15): a form generated from the spec schema, a map with footprint and affected assets, indicator tiles with base vs scenario, a timeline for cascades, the limits box always visible, export to PDF and CSV with assumptions on the first page.
30. Saved scenarios can be pinned to dashboards (plan 16) as a comparison widget.

## Acceptance checks

- [ ] Each type: unit tests on a synthetic mini-world (ten entities, a small graph, a square hazard polygon) with hand-computed expected indicators.
- [ ] Types 1 and 2 validated against a past event with a written comparison; type 3 reviewed by a domain expert or labelled experimental; type 4 enabled only for groups that passed the sensitivity study (study report committed).
- [x] A run for one municipality completes in under 30 s, for the whole country in under 2 minutes. *(2026-12-22 on sentinel, 100-year flood zone: Celje 2.3 s, the whole country 85 s. Until then the country was to take under 5 s, from `exposure_static`; changed by the owner, D-122.)*
- [x] Every result endpoint returns `assumptions`, `base_time`, `method_version`, `limits`; a test fails if a type omits `limits`. *(The version is `method.version` in the summary. The worker refuses a result without limits: `test_nothing_is_kept_of_a_result_that_breaks_a_rule` in `tests/test_scenarios.py`.)*
- [x] Re-running a scenario with unchanged data gives identical results (determinism test). *(`test_the_same_question_gives_the_same_answer`; on sentinel two runs of Celje, 2026-12-22, had the same rows.)*
- [x] No scenario endpoint is reachable without a login. *(`test_who_may_do_what`, and `tests/test_access_rules.py` over all endpoints.)*

## Pitfalls

- Presenting an overlay as a prediction. Wording in the UI and exports is part of the deliverable; have the owner read it.
- Double counting people when footprints overlap or a person is counted for several failed assets: indicators about people are computed on the union.
- Long-running spatial joins in the API process: all runs go through the queue.
- Scenario results about critical infrastructure are sensitive in aggregate; exports are logged in `audit_log`.

## Out of scope

Optimisation ("where to place sandbags"), agent-based evacuation, real-time control. Economic models beyond unit costs.
