# 19 Foundation-model track (SOČA-FM) inside the twin

**Runs beside plan 13 from phase 3.** Depends on 05, 07 (export), 13 (interface, scoring).

**Suggested model:** **Fable** for experiment design, the benchmark definition and reading results (research judgement, leakage and evaluation pitfalls). Opus for the training and evaluation code. Sonnet for data-card and model-card generation, export scripts and plotting. Training-loop performance work on accelerators is an area where any model should check current library documentation rather than rely on memory.

**State, 2026-12-24:** begun; about a third of the 19 steps by our estimate, all preparation, no training. Built and live: part A, the data for training (D-207), with a first export of 4,266 series and 90 million values; a clean one follows, as the first holds 107 series whose licence is unclear. Partly there from plan 13: the evaluator (step 7), Chronos-2 without fine-tuning and ETS as baselines (step 8), inference on sentinel (step 12). Missing: benchmark and leaderboard, LightGBM, access to e3black, the fine-tuning, the shadow run. No acceptance check is met in full. Training starts on the owner's word only.

## Goal

The research plan of [PROPOSAL.md](../PROPOSAL.md) continues, now fed by the twin's registry and store and delivering into the twin's forecasting slot. The twin gives the model clean, documented training data and a live proving ground; the model gives the twin better forecasts and a reason for the data to be collected well.

## Read first

- PROPOSAL.md in full (phases 0–6, §6 evaluation protocol, §7 compute)
- `docs/DECISIONS.md` D-001, D-005, D-008, D-011, D-013
- Plan 13 (the `Forecaster` interface, dataset builder, scoring), plan 07 step 10 (export)
- `DEPLOYMENT.md` §5 (e3black, Vega)

## How the two fit

| Twin gives | Model track uses it for |
|---|---|
| Registry: quantity, unit, entity, position, kind, period for every series | Static covariates; filtering by domain; no per-source parsing in training code |
| `read_series` and the export tool | The only way training code reads data (never `data/raw` directly) |
| As-issued forecasts in `forecast_value` | Known-future covariates without leakage (D-005) |
| Data-quality alerts and flags | Masking bad segments in training; a list of suspect sensors |
| Events and alerts history | Evaluation on what matters: exceedances, not only averages |
| Live scoring (`forecast_score`) | Continuous evaluation after deployment; drift detection |

| Model track gives | Twin uses it for |
|---|---|
| `SocaFMForecaster` implementing plan 13's interface, versioned | A new row in `model`; enabled per target group when it beats the incumbent on the back-test |
| Model card and data card | The "about the forecasts" page; licence check of the training data |
| Gap filling and anomaly scores (later) | The rule kind `unexpected` of [plan 21](21-anomaly-detection.md), with `expect_from = model:<name>` |

## Steps

### A. Data for training

*Steps 1 to 5 are built (D-207): `python -m soca_fm.training_data judge` and `export`, and the dashboard "training-data".*

1. **Corpus definition** `configs/corpus/v1.yaml`: quantities, kinds, minimum length, sources included and excluded with the licence reason (non-commercial sources kept in a separate, optional subset so a model trained without them can be released), time range, splits.
2. *(Changed by D-207: train to 2023, validation 2024, test from 2025; `configs/corpus/v1.yaml`.)* **Splits fixed once**, by time: train to 2022-12-31, validation 2023, test 2024-01-01 onward (adjust to the as-issued forecast availability noted in D-005; hydrology's 2025 gap, D-007, excluded from sub-daily tests). Store the split in the corpus file; every experiment references the corpus version.
3. Export with the plan 07 tool to `data/corpus/v1/` (Parquet: `series_id, ts, value`, plus `series.parquet` with registry columns and a `mask` column from flags and valid ranges). Write a manifest with row counts and SHA-256 per file. This directory is what is copied to e3black.
4. **Data card** generated from the registry and manifest (`reports/data-card-v1.md`): sources, licences, counts by domain and resolution, time coverage, known issues from the decision log.
5. Canonical resolution per quantity (PROPOSAL §4.2): the exporter resamples with the registry's statistic rule; raw resolution is kept as an option. Record the choice per quantity.

### B. Benchmark (SI-Bench)

6. Task definitions in `configs/bench/*.yaml`: target selector, step, horizon, context, covariates, metric set, rolling-origin schedule; the same schema as `targets.yaml` in plan 13 so a benchmark task can be turned on live.
7. The evaluator **is** plan 13's back-test (`forecast backtest`) pointed at the corpus and the test period. One evaluator for research and operations: numbers in papers and on the skill dashboard come from the same code.
8. Baselines from plan 13 plus tree models on lag features (`mlforecast` + LightGBM) as the strong classical baseline; zero-shot foundation models (Chronos-2 first; others from the PROPOSAL shortlist as time allows: *check each model's current release and licence when starting*).
9. Leaderboard `reports/leaderboard.md` generated from the score tables: per task, model, lead bucket; skill vs seasonal naive; coverage; event scores.

### C. Compute

10. e3black access (not working on 2026-12-19): owner adds the keys and confirms the user name, storage path and sharing rules. Then: clone, `uv` environment with current torch for its GPUs, run `scripts/gpu_check.py`, copy the corpus.
11. Rules there: one experiment per GPU; `bf16`; check `nvidia-smi` and take a free card; never download sources on e3black; results (metrics, configs, small artefacts) come back through git or `rsync`, checkpoints stay on e3black with a manifest.
12. sentinel's GPU serves inference for the twin (plan 13) and smoke tests of training code at toy size before anything goes to e3black.

### D. Fine-tuning (SOČA-FM v1)

13. Follow PROPOSAL phase 4. Order of experiments, each compared on the fixed benchmark: (1) zero-shot with covariates, (2) fine-tune on targets only, (3) with as-issued covariates, (4) with static covariates from the registry, (5) multi-domain mixing ratios. One change per experiment; configs in `configs/experiments/`; results logged to a table (`experiment(id, config_hash, corpus, code_commit, metrics jsonb, started, finished)`) or MLflow if the owner prefers a UI. Decide once; do not run both.
14. Every experiment records corpus version, code commit, seed, hardware and wall time. An experiment that cannot be re-run from its record does not count.
15. Research questions tagged **[RQ?]** in the decision log are collected into `docs/RESEARCH-QUESTIONS.md` with the experiment that answers each.

### E. Into the twin

16. Package a trained model as a `Forecaster` (`models/soca_fm.py`) loading weights from a versioned path (`data/models/soca-fm/<version>/` with a manifest and hash). Add it to `targets.yaml` for one group in **shadow mode**: it forecasts and is scored live, but rules and dashboards keep using the incumbent.
17. Promotion rule, written down before the comparison is looked at: at least 30 days in shadow; better pinball loss than the incumbent on most lead buckets; no worse event hit rate at the same false-alarm ratio; calibrated coverage. Promotion is a decision entry.
18. Model card (`reports/model-card-<version>.md`): training data and licences, intended use, evaluation, limits (extrapolation, sensors with short history, response to covariates as found in plan 14's sensitivity study), contact.
19. Retraining cadence: decide from drift on the live skill board, not from the calendar; record each retrain as a new version and keep the old one runnable for comparison.

## Acceptance checks

- [ ] Corpus v1 exported with manifest and data card; copied to e3black with matching hashes.
- [ ] Leaderboard exists for at least hydrology and air quality with naive, ETS, LightGBM and one zero-shot foundation model, produced by the same evaluator the twin uses live.
- [ ] A test asserts that no training example's inputs overlap the test period and that future covariates come only from runs issued before the forecast origin.
- [ ] One fine-tuned model runs in shadow in the twin and appears on the skill dashboard.
- [ ] Every number in the leaderboard can be traced to an experiment record.

## Pitfalls

- Reading `data/raw` directly from training code recreates the inconsistency the registry removed. Use the export.
- Reanalysis as a future covariate overstates skill (D-005). The dataset builder forbids it unless the run is labelled `oracle`; keep it that way in research code too.
- Non-commercial sources in the training mix constrain what can be done with the weights. Keep the clean subset trainable on its own.
- The benchmark's test period must not be used for model selection; keep a validation year for that.
- Checkpoints are large and e3black is shared: agree a quota and a clean-up rule before the first long run.

## Out of scope

Gridded field forecasting; training from scratch; anything in PROPOSAL §2.3 non-goals.
