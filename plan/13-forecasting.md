# 13 Forecasting: datasets, models, forecast store, skill

**Phase 3.** Depends on 04–07; forecast alerts need 11.

**Done, 2026-12-22 (the owner):** all six acceptance checks are met, and a model that does worse than naive is flagged and warns of nothing (step 14, D-124). Moved to the backlog, `PLAN.md` §7a: traffic, event scores by the hour, the catchments abroad, providers' forecasts as scored models, ECMWF's rain after day 4 and river levels for the wells. Dropped: MSTL. The 24 issue times in a row are in plan 20.

**State, 2026-12-22, groundwater:** forecast every day for seven days at the wells with an hourly page (`groundwater_mix`, D-121): an LSTM, a small network and trees of each well, better than both published models on the same wells and years. Not done: ECMWF's rain after day 4, river levels beside the wells.

**State, 2026-12-21, rain:** ICON was tried on 2024 to 2026 and is not collected (D-105). The rain the net learns from (ERA5-Land, too little on the wettest days) comes before a better forecast of it. `arso_live` stores ARSO's running total of rain, for the stations' rain as an input.

**State, 2026-12-21, floods:** the river forecast shown is `river_mix` (D-104): Chronos-2 with runoff, moved towards a net fitted on 1995 to 2024 that can go beyond the record. Linear, MLP, LSTM, graph, TFT and N-HiTS models were compared for it. Warnings of high water were replayed for 2023 and 2024 and for August 2023 (step 16 in part, step 19: the rule stays at 50 %). Five of the six acceptance checks are met. What limits floods now is the forecast of rain.

**State, 2026-12-21, rivers:** the rain, temperature and snow of each gauge's whole catchment and the gauges upstream are inputs of the river forecast (`chronos2_runoff`, D-102); tested on 2023 and 2024 with ECMWF as issued. An extreme flood is still far too low. Not done: the parts of the Drava, the Mura and the Kolpa abroad, a model trained on the archives as a whole.

**State, 2026-12-21, issue times:** the live groups are issued at 02:20, 08:20, 14:20 and 20:20 UTC, soon after ECMWF's runs arrive, and the ECMWF job asks every half hour, to today's runs (D-092).

**State, 2026-12-21, later:** weather forecasts are inputs of a forecast (step 4, `forecast/weather.py`, D-088): ECMWF as issued at the nearest grid point, the `oracle` label and the test of a deliberate leak; Chronos-2 with weather (`chronos2_nwp`) runs and is shown for air. Four of the six acceptance checks are met.

**State, 2026-12-21:** live on sentinel every six hours for power, rivers, air and sea with persistence, seasonal naive and Chronos-2 (D-082); three of the six acceptance checks are met, the fourth is a matter of six days. What follows is the state of the first part.

**State, 2026-12-20:** the first part is written and tested (`src/soca_fm/forecast/`, `src/soca_fm/models/`, `tests/test_forecast.py`, migration 0013); nothing of it runs as a service yet. Decisions, the first numbers and four questions for the owner are in D-057.

- **Written:** `targets.yaml` and its reader (part A); the context of a forecast with the grid, the publication lags, history series and its leak tests, and the read of other models' forecasts as issued (part B, steps 1 to 3); the interface, persistence and seasonal naive (steps 5, 6 in part, 9); `forecast run` storing a group once per model and issue time (step 10); `forecast_score`, the scoring and the skill against seasonal naive (steps 13, 14 in part); `forecast backtest` (step 15); the schedule through the queue `forecast` and its worker, `forecast/worker.py` (step 11, 2026-12-21: written and tested, not yet a service of the supervisor); retention, `forecast/retain.py` (step 12, by the owner's rule of 2026-12-21: whole for 90 days, then the median at seven lead times); the forecast of a series with its evaluation in the API and on the series page (part G in part: `/series/{id}/forecast`, migration 0016 for the scores of back-tests).
- **Tried on sentinel's live database, reading only** (2026-12-20): back-tests of power (53 days), rivers, air and sea (two weeks each, every six hours). The tables are in D-057.
- **Not written:** covariates in a context and the nearest ECMWF point (step 4: no provider's forecast was in the store when this was written; the ECMWF runs were loaded the same night), ETS and MSTL (step 6), Chronos-2 (step 7), provider forecasts as scored models (step 8) (step 12), the flag and the automatic switch-off (step 14), the event scores (step 16), parts E and G.
- **Different from the text below** (D-057): a provider's run counts as known only after the time the provider needs to publish it, not from its issue time; nine quantiles, with 0.01 and 0.99; a run row is a model at an issue time and names its groups in `inputs.groups`; a back-test writes files, not a scratch schema; `forecast_score` has `n_all`, `mae_ref` and `pinball_ref`, and `lead_bucket` is a number; rivers, air and sea are set to every six hours, not hourly, until it is decided what is kept of a run.

**Suggested model:** Opus for the dataset builder, the runner and the scoring. **Fable** for the evaluation design (part D) and a review of the dataset builder for leakage: mistakes there are silent and invalidate every number after. Sonnet for the baselines wrapper, the API endpoints and the Grafana panels.

## Goal

For a defined set of targets the twin produces probabilistic forecasts on a schedule, stores them as issued, scores them every day against what happened, and raises warnings from them. Models are swappable behind one interface; the first are baselines and a zero-shot foundation model; SOČA-FM (plan 19) slots in later.

## Read first

- PROPOSAL.md §2, §4.2, §4.3, §6 (targets, canonical model, leakage, evaluation protocol)
- `docs/DECISIONS.md` D-005, D-013, D-014, D-016
- `scripts/gpu_check.py` (Chronos-2 on sentinel: 64 hourly series, horizon 48, 3 quantiles in 0.67 s)
- Plan 04 `model`, `forecast_run`, `forecast_value`; plan 07 `read_series`, export

## A. Targets (first set)

| Group | Series | Step | Horizon | Known-future covariates |
|---|---|---|---|---|
| Rivers | discharge and level at ARSO gauges with high-water thresholds | 1 h | 72 h | ECMWF precipitation and temperature at catchment points; upstream gauges as past covariates |
| Air | PM10, PM2.5, NO₂, O₃ at ARSO stations | 1 h | 72 h | ECMWF wind, temperature, boundary-layer proxy; calendar |
| Power | national load, generation by type (ELES) | 1 h | 168 h | temperature, calendar |
| Traffic (in the backlog, 2026-12-22) | flow at NAP counters on motorways | 1 h | 48 h | calendar |
| Sea | level and temperature at Koper | 1 h | 72 h | – |

Keep the list in `src/soca_fm/forecast/targets.yaml` (quantity, selector, step, horizon, context length, covariates, schedule). A target group is enabled only when its series have at least the context length of recent data in the store.

## B. Dataset builder (`src/soca_fm/forecast/dataset.py`)

1. `build_context(target_group, issue_time) -> Context` with:
   - `y`: target series resampled to the step (mean for rates and concentrations, sum for precipitation and counts, last for levels: the rule comes from `series.statistic`), flags masked, **only data with `ts < issue_time` and that was available at `issue_time`**. For live use "available" is simply what is in the store now. For back-tests approximate availability by `ts + publication_lag(source)` (a small table: ARSO live 1 h, EEA verified data months; never use a verified archive value to predict the hour after it).
   - `past_covariates`: aligned frames.
   - `future_covariates`: from `forecast_value` of the **latest run that had been published at `issue_time`**: its own issue time plus the time its provider needs, which for a numerical weather model is hours (D-005, D-057). Never observations or reanalysis in place of forecasts, except in runs labelled `oracle`.
   - `static`: entity attributes (lat, lon, elevation, catchment, type).
2. Gaps: leave as NaN up to the model's tolerance; do not interpolate silently. Record the share of missing context per series in the run's `inputs`.
3. One code path for live and for back-tests; the only difference is `issue_time` and the availability table. Unit test: a context built for a past `issue_time` contains no row with `ts ≥ issue_time` and no covariate run issued after it.
4. NWP point selection: for each target entity the nearest ECMWF grid point(s); for rivers, the mean over grid points inside the upstream catchment once plan 12 has catchments (until then nearest point, labelled).

## C. Models (`src/soca_fm/models/`)

5. Interface (from PROPOSAL §8):
   ```python
   class Forecaster(Protocol):
       name: str; version: str
       def predict(self, ctx: Context, horizon: int, quantiles: list[float]) -> QuantileForecast: ...
   ```
   `QuantileForecast`: array `[series, horizon, quantile]` plus the index.
6. Baselines (CPU, always on): persistence; seasonal naive (same hour yesterday / last week); `statsforecast` AutoETS and MSTL for load and traffic. Quantiles from empirical residuals by horizon where the method gives none. Extra `models = ["statsforecast"]`. *(ETS was tried in the back-tests, D-082. MSTL is dropped by the owner, 2026-12-22.)*
7. `Chronos2Forecaster`: zero-shot, batch on the sentinel GPU in `fp16`, batch size chosen so peak allocation stays under 9 GB (check `torch.cuda.max_memory_allocated`, D-013). *Read the installed `chronos-forecasting` version's documentation for the current covariate interface before coding; do not rely on memory of the API.* CPU fallback for small batches when the GPU is busy.
8. Provider forecasts as models too: register ECMWF (already loaded), and when obtained ARSO's hydrological forecasts and CAMS, as `model` rows so they are scored on the same footing ("benchmark to beat"). *(In the backlog, 2026-12-22.)*
9. A model is added by one file and one line in `targets.yaml`; nothing else changes.

## D. Runs, storage, scoring

10. `python -m soca_fm.forecast run --group rivers [--issue T]`: build context → predict with each enabled model → write `forecast_run` (model, issue_time, `inputs` = code commit, context window, covariate run ids, missing shares) and `forecast_value` with `q ∈ {10, 50, 100, 250, 500, 750, 900, 950, 990}`. Idempotent on `(model, issue_time, group)`: the run row is one per model and issue time and names its groups in `inputs.groups` (D-057).
11. Schedule through the `job` queue, triggered by the scheduler: rivers and air hourly at :20 (after the :00 data has arrived), power every 6 h, traffic hourly. Whole cycle under 5 min; measure. *(Open, D-057: hourly runs of rivers alone are 5 million rows a day for each model. `targets.yaml` says every 6 h until the owner decides what is kept; the queue itself is confirmed there by the owner.)*
12. **Never overwrite or delete issued forecasts.** Retention: keep all quantiles for 1 year, medians and 10/90 forever (a compression policy plus a yearly prune job). *(The owner's rule of 2026-12-21, D-057, replaces this: whole for 90 days, then the median at 1, 3, 6, 12, 24, 48 and 72 h for good; a daily job thins.)*
13. Scoring job (daily): for every forecast whose valid time has passed, join with observations and write to `forecast_score(model_id, series_id, issue_date, lead_bucket, target_group, n, n_all, mae, rmse, pinball_avg, coverage_80, crps_approx, mae_ref, pinball_ref)` (migration 0013). A model is scored on the cells for which the reference gave a forecast too; `mae_ref` and `pinball_ref` are the reference on those cells (D-057). Lead buckets: 1–6 h, 7–24 h, 25–48 h, 49–72 h, beyond.
14. Skill is always shown **relative to seasonal naive** (skill score = 1 − metric / metric_naive; the ratio per series, joined by the geometric mean) per target group, model and lead bucket, on a rolling 30 and 365 days. For rivers persistence is the stronger of the two naive forecasts (D-057): a model enabled for a group must beat both. A model worse than naive on the rolling window is flagged, and its forecast-based warnings are switched off automatically for that group.
    *Done 2026-12-22 (D-124): on 30 days of live scores, all lead times together, once there are seven days of them.*
15. Back-test: `python -m soca_fm.forecast backtest --group … --start … --end … --every 24h` runs the same code for past issue times and writes files (`data/forecast/backtest/<group>/<period>/`): the forecasts, the same score table, the skill table. Nothing goes into the database (D-057). Required before a model goes live for a group. Rolling origin, no tuning on the test period (PROPOSAL §6).
16. Events matter more than averages: add an event-based score for hazard targets: for each threshold rule, hit rate, false-alarm ratio and lead time of "probability of exceedance ≥ p within the horizon", for p in a grid, over the back-test. This table is the evidence for part E. *(Done by the day, D-104; by the hour it is in the backlog.)*

## E. Forecast-based warnings

17. Rule kind `forecast_exceedance` (plan 11): fires when, in the newest run of the chosen model, P(value > threshold at some step within `lead_max`) ≥ `p`. Probability from the quantiles (interpolate the quantile function at the threshold). Parameters per rule: model preference order, `p`, `lead_max`, minimum skill.
    *Done 2026-12-21 (D-093): one rule for rivers and air, p = 0.5, not yet tested against history.*
18. Level is at most `warning`; the alert text says it is a forecast, gives the probability, the expected time and the model. It closes when a later run drops below `p × 0.7` or when the observed alert takes over (link the two in `evidence`).
19. Choose `p` from the back-test table to meet a stated false-alarm ratio (decide the target with the owner; start with at most one false alarm in three). Record the choice and the evidence in `docs/DECISIONS.md`.

## F. Anomaly detection from forecasts (moved to plan 21)

20. Built in [plan 21](21-anomaly-detection.md) (D-049): `off_forecast` is its rule kind `unexpected` with the forecast as the source of the expected band (observed value outside the 1–99 % interval of the short-lead forecast for `n` consecutive steps), beside bands from history. This plan owes it only what it stores anyway: short-lead quantiles in `forecast_value` and the flag of step 14.

## G. Serving and display

21. API: `/forecasts?series=&issue=latest|<time>&model=`, `/forecast-runs`, `/forecast-scores?group=&model=`.
22. Charts show the observed line, the median and the 10–90 % band, the issue time as a vertical line, and the model name. Grafana board "Forecast skill" from `forecast_score`.

## Acceptance checks

- [x] Leakage tests pass (step 3) *(they do, `tests/test_forecast.py`: a context is unchanged whatever is written into the time after its issue time, and a covariate run is never one published later)* and a deliberate leak (using observed weather as future covariate) is caught by a test that compares back-test skill with the `oracle` label required. *(2026-12-21, D-088: `backtest --oracle` and its label, which the code enforces; in the test the oracle is 12 to 37 % better and the same leak passed off as a forecast is caught. On the real back-tests of air and rivers the oracle, ECMWF's own shortest forecast, is only 0 to 3 % better, so there the guard on the runs read is what catches a leak, not the skill.)*
- [x] 30-day back-test table for rivers and air exists for persistence, seasonal naive, ETS and Chronos-2, with skill scores and coverage. *(2026-12-21, D-082: 120 issue times to 2026-12-20.)*
- [x] Live: a forecast of every enabled group at three scheduled issue times in a row; cycle time recorded. *(2026-12-21: power, rivers, air and sea at 08:20, 14:20 and 20:20 UTC; a run keeps its seconds in its inputs. Series whose history is too short are left out by the plan's own rule. The long form, 24 issue times in a row, is in the backlog, plan 20; it is reached on 2026-12-27.)*
- [x] Coverage of the 10–90 % band on the back-test is between 70 % and 90 %; otherwise calibrate (conformal adjustment per lead bucket) and note it. *(2026-12-21, D-082, for the models that are shown: Chronos-2 on air is calibrated and held 76 to 81 % on days it had not seen; rivers, sea and power up to three days are inside as they are. Power at four to seven days is at 69.6 %.)*
- [x] Replay of 2023-08-04 with forecast rules: lead time and false alarms in the weeks before, reported. *(2026-12-21, D-104, in days as the owner agreed: of 56 gauges that passed the first high-water level 9 had a warning by that morning at 50 %, 3 of them a day or more ahead; none for nothing in the seven weeks before. The flood would have been missed at most gauges, because ECMWF had a quarter of the rain.)*
- [x] GPU peak memory under 9 GB during a full cycle. *(2026-12-21, D-082: 0.78 GB for the largest group, all river series at once; each run keeps its own peak in its inputs.)*

## Pitfalls

- Daily series labelled by local day must not be mixed with hourly targets without converting the label to an interval.
- ECMWF resolution changed in 2024 (0.4° → 0.25°, D-016): grid points move; map by nearest point per run, not by key.
- The hydrology archive has a gap from 2025-01 to the start of our own collection (D-007): back-tests for rivers must avoid it or use daily data.
- Open-Meteo data is non-commercial (D-009): do not make a production forecast depend on it.
- A foundation model given perturbed or unusual covariates has no physical guarantee. That limit belongs in plan 14, and in the model card.
- Do not run GPU inference inside the API process.

## Out of scope

Training and fine-tuning (plan 19). Gridded forecasts. Replacing official forecasts: ours are shown beside them, never instead.
