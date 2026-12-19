# Proposal: SOČA-FM, a Foundation Time-Series Forecasting Model for the Slovenian Environmental Digital Twin

*Draft v0.1, 2026-12-18*

---

## 1. Summary

**Recommendation:** do **not** pretrain a time-series foundation model (TSFM) from scratch. Start from an open, covariate-aware pretrained TSFM. Benchmark it zero-shot against strong classical and ML baselines on a curated Slovenian environmental corpus. Then adapt it in stages: in-context covariates first, then parameter-efficient fine-tuning, then optional continued pretraining on all Slovenian data. The result is **SOČA-FM** (**S**lovenian **O**pen **C**ontext-**A**ware **F**oundation **M**odel; package `soca-fm`), named after the Soča river: one model family with one evaluation harness and one serving API, which every digital-twin (DT) module can call to forecast any monitored variable with its context.

Why this route:

- Public TSFMs (Chronos-2, TimesFM-3, Timestral, t0, Moirai 2, TiRex-2 and others) were pretrained on 10¹¹+ observations. Slovenia's environmental archive is several orders of magnitude smaller, so it cannot support pretraining that competes with them. It is large enough to **specialise** one.
- The newest TSFMs accept **covariates** natively: past-only, known-future and static. This was the main weakness of the first generation, and it is what "contextual data" requires.
- Gradient-boosted models with good features often beat TSFMs on covariate-heavy local problems. The plan therefore treats "must beat LightGBM + NWP features" as a hard gate. Claims of superiority are not assumed.

---

## 2. Scope and objectives

### 2.1 Target variables (to be confirmed, see §11)

| Domain | Example targets | Typical resolution | Horizons of interest |
|---|---|---|---|
| Hydrology | river discharge, water level, groundwater level | 10 min – 1 h | 1 h – 10 d (floods), 1–6 months (drought) |
| Air quality | PM10, PM2.5, NO₂, O₃ | 1 h | 1 – 72 h |
| Meteorology (local post-processing) | air temperature, precipitation, wind, snow depth | 10 min – 1 h | 1 h – 10 d |
| Energy and environment coupling (optional) | electricity load, PV/hydro generation | 15 min – 1 h | 1 h – 7 d |
| Marine / lakes (optional) | sea level (Koper), water temperature | 10 min – 1 h | 1 – 7 d |

### 2.2 Objectives

1. **O1, one model with many targets.** A single model family serves all the variables above, so no per-station model zoo is needed.
2. **O2, context-aware.** Forecasts use weather forecasts, upstream stations, calendar, land use, catchment and station metadata.
3. **O3, probabilistic.** Every forecast has calibrated quantiles, because the DT needs uncertainty for scenarios and warnings.
4. **O4, robust to gaps.** Sensor gaps, irregular sampling and short histories are handled, including cold-start for new stations.
5. **O5, operational.** The model is served through an API, retrains on a schedule, and drift and accuracy are monitored per station.
6. **O6, measurably better.** On a fixed Slovenian benchmark (§6) it beats the best non-foundation baseline.

### 2.3 Non-goals (for phase 1)

- Replacing physical models such as ALADIN-SI NWP or hydrodynamic models. SOČA-FM **complements** them by post-processing them, filling gaps and producing fast surrogate forecasts.
- Full gridded spatio-temporal field forecasting. The target is station and point time series. Gridded outputs are a later extension (§5, Phase 6).

---

## 3. Choosing a base model

### 3.1 Candidates (landscape checked 2026-12-18)

fev-bench skill scores are mostly **self-reported by model authors** and differ by only 1–3 points: Timestral 50.4, t0-gamma 49.4, TimesFM-3 49.0, Chronos-2 47.3. Treat them as a tie at the top. SI-Bench (§6) decides.

| Model | Org (release) | Parameters | Covariates | Multivariate | License (verify on model card) | Fit for an operational DT |
|---|---|---|---|---|---|---|
| **Chronos-2** | Amazon (Oct 2025) | 120M | **Native**: past, known-future, categorical | Yes (group attention) | Apache-2.0 | ✅ most mature tooling (AutoGluon-TS); independently confirmed SOTA with covariates |
| **t0 (alpha/beta/gamma)** | The Forecasting Company (2026) | alpha 102M; beta 256M; gamma 256M | Native, "forecasting with multivariate context" | Yes | alpha/beta Apache-2.0; **gamma not confirmed** | ✅ if gamma is Apache-2.0 |
| **Timestral 1.0** | Mistral (Oct 2026) | 5M; 28M; 123M; 209M | to verify | to verify | **Modified MIT** (commercial terms disputed) | ⚠️ license review needed |
| **TimesFM-3** | Google (Aug 2026) | 330M | Native: past and past-future ("lookahead") | Yes | **Non-commercial, non-production** weights | ❌ for production; ✅ as research comparator |
| **TiRex-2** | NX-AI (Jul 2026) | 38.4M univariate; 82.5M with multivariate path | Covariates and multivariate (new in v2) | Yes | custom, check | ⚠️ check license |
| **Moirai 2.0** | Salesforce (Nov 2025) | small 11.4M (released); base 87.1M and large 305M (ablations only) | Native | Yes | some weights CC-BY-NC | ⚠️ research only unless license allows |
| **CITRAS-FM** | academic (Jun 2026) | 7.2M | Native, covariate-focused | – | check | edge / CPU option |
| **Granite TTM-R3** | IBM (2026) | 1–35M (several expert sizes) | Exogenous via fine-tuning | Yes | Apache-2.0 | ✅ cheap fallback, fine-tunable |
| TimesFM 2.5, TiRex v1, Chronos-Bolt | – | 200M; 35M; 9M / 21M / 48M / 205M | univariate only in official configs | – | Apache / custom | baselines only |

Notes:
- Several models (Chronos-2, TTM-R3) were pretrained on parts of the GIFT-Eval training data, so public zero-shot comparisons are not fully clean. This is another reason to rely on SI-Bench.
- An independent load-forecasting study ([arXiv 2610.07232](https://arxiv.org/abs/2610.07232)) found Chronos-2 best when future covariates are accurate, but less robust when they are noisy. This is directly relevant here, because NWP forecasts are noisy covariates. Evaluate with **archived NWP as issued**, not observed weather (§4.3).
- New benchmarks for contextual forecasting (GIFT-Eval-CTX) are emerging; consider adding SI-Bench tasks in the same format.

### 3.2 Recommended shortlist

1. **Chronos-2 (primary).** It is within 1–3 points of the self-reported leaders, has the best tooling, an Apache-2.0 license, independent evidence with covariates, and full fine-tuning on one GPU is trivial.
2. **t0-gamma (challenger, if its license is confirmed as Apache-2.0).** It is the strongest self-reported model under a permissive license and is designed for context.
3. **Timestral 209M (challenger, pending license review).** It is the self-reported fev-bench leader. Include it in SI-Bench; deploy it only if Mistral's license terms fit the DT's use.
4. **TimesFM-3 (research comparator only).** Its weights forbid production use, so it serves only as a reference point on SI-Bench.
5. **Granite TTM-R3 / CITRAS-FM (low-cost fallback).** Tiny models that run on CPU; use them if latency or edge deployment matters.

> Decision rule: pick the backbone with the best **mean skill score vs. seasonal-naive across all SI-Bench tasks** after Phase 3 (§5), with ties broken by license, latency and ease of fine-tuning.

---

## 4. Data: the Slovenian environmental corpus

### 4.1 Sources

| Source | Content | Role |
|---|---|---|
| **ARSO**: meteorology | automatic station network (T, RH, precipitation, wind, radiation, pressure, snow), long climatological archive | targets and past covariates |
| **ARSO**: hydrology | discharge, water levels, water temperature, groundwater, sea level | targets and past covariates (upstream → downstream) |
| **ARSO**: air quality | PM10, PM2.5, NO₂, O₃, SO₂, CO, benzene | targets and past covariates |
| **ARSO ALADIN-SI** (NWP) forecasts, **archived as issued** | forecast T, precipitation, wind, BLH and others | **known-future covariates** (critical, see 4.3) |
| **ECMWF**: IFS / ENS forecasts, ERA5 / ERA5-Land | global NWP and reanalysis | covariates; long training history; ERA5 also as a pretraining corpus |
| **Copernicus CAMS** | regional air-quality forecasts and reanalysis | covariates for air quality; benchmark to beat |
| **Copernicus EFAS / GloFAS** | hydrological forecasts | covariates for hydrology; benchmark to beat |
| **ELES / ENTSO-E Transparency** | load, generation | optional energy targets |
| **DRSI traffic counters** | hourly traffic counts | covariates for NO₂/PM |
| **GURS / ARSO GIS** | DEM, catchments, land cover (CORINE), river network | **static covariates** and graph structure |
| Calendar | Slovenian public holidays, school holidays, DST | known-future covariates |
| **podatki.gov.si (OPSI)** | national open-data catalogue | discovery of further datasets |

### 4.2 Canonical data model

Store every series in one schema, as Parquet (or Zarr) partitioned by domain and station:

```
series_id | timestamp (UTC) | target | quality_flag
static:   series_id → {domain, variable, unit, lat, lon, elevation, catchment_id,
                       land_cover, station_type (urban/rural/traffic), upstream_ids, ...}
past_cov: series_id | timestamp | {cov_1 ... cov_k}        # observed only up to t0
future_cov: series_id | issue_time | valid_time | {nwp_1 ... nwp_m, calendar_*}
```

- All times are UTC and DST is handled explicitly. Resampling to canonical frequencies (10 min, 1 h, 1 d) is done by one documented aggregation per variable: sum for precipitation, mean for temperature, max for gusts.
- Quality flags are kept and never silently dropped. The model sees gaps as missing values, with the masks that Chronos-2 and Moirai support.
- Data versioning uses DVC or LakeFS. Every benchmark result points to a dataset hash.

### 4.3 Avoiding leakage

- **Known-future covariates must be what was known at issue time.** During training, use **archived NWP forecasts as issued** (ALADIN-SI / IFS archive), not ERA5 or the observed weather. Training on observed future weather produces excellent-looking results that do not hold up in operation. The tool *does* allow an "oracle" ablation that uses observed future weather, as an upper bound.
- If the NWP archive is shorter than the observation history, train in two stages: a long history with reanalysis-perturbed covariates, then fine-tuning on the period with real archived forecasts.
- Splits are temporal only. Spatial hold-out stations are used to test cold-start (§6).

---

## 5. Phased work plan

| Phase | Duration (indicative) | Output |
|---|---|---|
| 0. Scoping | 2–3 wk | targets, horizons, users, KPIs fixed; data access agreements |
| 1. Data foundation | 6–8 wk | ingestion pipelines, canonical store, QC, data card |
| 2. Benchmark and baselines | 3–4 wk | **SI-Bench** v1 and baseline leaderboard |
| 3. Zero-shot TSFMs with context | 3 wk | backbone decision |
| 4. Fine-tuning | 6–8 wk | SOČA-FM v1 checkpoints |
| 5. Integration in the DT | 4–6 wk | forecasting service, monitoring |
| 6. Extensions (optional) | ongoing | continued pretraining, spatial/graph, gridded, scenarios |

### Phase 0: Scoping

- With the DT stakeholders, fix **3–5 flagship use cases**, for example flood early warning on the Savinja/Sava, PM10 episodes in the Ljubljana basin during winter inversions, and groundwater for water supply.
- For each, define the target, frequency, horizon, lead-time requirements, required quantiles and acceptable latency.
- Clarify data licenses (ARSO and ECMWF terms), especially access to the **ALADIN-SI forecast archive**.

### Phase 1: Data foundation

- Build idempotent ingestion jobs for each source, covering both historical backfill and an incremental feed.
- Run automatic QC: range checks, flatline and spike detection, and cross-station consistency.
- Build static metadata, including the river network graph (station → upstream stations, with travel-time estimates) and the air-quality station neighbourhood graph.
- Write a data card covering coverage maps, gap statistics and history length per series.

### Phase 2: SI-Bench and baselines

Build a benchmark that represents the DT's real needs and freeze it. See §6 for the protocol. The baselines are:

- **Naive:** seasonal-naive and persistence.
- **Statistical:** AutoETS, AutoARIMA and AutoTheta from `statsforecast`.
- **Tree-based global model:** LightGBM via `mlforecast` with lags, rolling features, calendar and **NWP covariates**. This is the strongest practical baseline and the one to beat.
- **Deep global models:** TFT, N-HiTS / TiDE, and PatchTST via `neuralforecast`. TFT and TiDE handle covariates.
- **Operational physics products where available:** raw ALADIN-SI for meteorological targets, CAMS for air quality, EFAS for discharge.

### Phase 3: Zero-shot TSFMs with context

Run each shortlisted backbone in four configurations:

1. Univariate zero-shot, with history only.
2. Plus **past-only covariates**: upstream gauges, co-located pollutants, observed meteorology.
3. Plus **known-future covariates**: NWP forecasts and calendar.
4. Plus **multivariate grouping**: related stations forecast jointly, such as a whole catchment or all Ljubljana air-quality stations.

This shows how much each layer of context adds, and which backbone uses it best. **Gate:** if zero-shot plus covariates already beats LightGBM on most tasks, fine-tuning is an optimisation. If it does not, fine-tuning is required and Phase 4 becomes critical.

### Phase 4: Fine-tuning (SOČA-FM v1)

Try strategies in order of cost:

| Strategy | What changes | When to use |
|---|---|---|
| A. In-context only | nothing; pick context length and covariate set | baseline from Phase 3 |
| B. **Full fine-tune on all Slovenian data** (one multi-domain model) | all weights; small LR (1e-5 – 1e-4), short schedule, early stopping on a validation period | **default for Chronos-2 / TTM**, which are small enough |
| C. LoRA / adapters per domain | low-rank adapters; shared frozen backbone | when per-domain specialisation helps and one backbone should be served for all |
| D. Per-station or catchment fine-tune | full or LoRA | only for high-value flagship stations; watch for overfitting |
| E. Residual stacking | TSFM forecast + LightGBM/linear correction on covariates | cheap and robust fallback; often a strong final ensemble |

Practical details:

- **Training data mix:** sample across domains and stations with temperature-scaled weighting, so large networks such as meteorology do not dominate. Mix in about 10–20% of the original pretraining-style data (public GIFT-Eval-pretrain / Chronos corpus) to limit **catastrophic forgetting**.
- **Loss:** quantile/pinball loss, which is native to Chronos-2. Add extra weight on upper quantiles and high values if extremes matter (floods, pollution episodes).
- **Context length:** tune per frequency. Hydrology usually benefits from long contexts, with seasonal snowmelt patterns.
- **Augmentation:** random masking (simulated sensor gaps), random covariate dropout (robustness when NWP is missing), and time-series mixup across stations.
- **Hyperparameter search:** small Optuna sweeps on the validation period only.
- **Tooling:** AutoGluon-TimeSeries supports Chronos-2 fine-tuning and covariates directly, so it is the quickest route. Use the native repos or HF + PyTorch Lightning when more control is needed.

### Phase 5: Integration in the digital twin

- **Serving:** a FastAPI or BentoML service with the endpoint `POST /forecast {series_ids, horizon, quantiles, scenario_covariates?}`. Batch inference runs on a schedule, for example after each NWP run, and results go into the DT store. An on-demand endpoint serves what-if scenarios.
- **Scenarios:** because future covariates are inputs, the DT can pass **alternative covariate trajectories**, such as ensemble NWP members, emission-reduction scenarios or upstream reservoir releases, and get conditional forecasts. This is a central feature for a digital twin.
- **MLOps:** MLflow for the model registry and experiments, and scheduled retraining or re-fine-tuning, for example monthly. Monitoring covers per-station rolling CRPS/MASE, calibration, input drift and data freshness, with alerting.
- **Explainability:** report covariate ablations (forecast with vs. without NWP) and attention or sensitivity summaries to domain experts.

### Phase 6: Extensions (optional, research-oriented)

- **Continued pretraining** of the backbone on the full Slovenian plus neighbouring-region corpus (ERA5-Land point extractions, Austrian/Croatian/Italian open station data), followed by task fine-tuning. Do this only if Phase 4 shows that domain shift is the bottleneck.
- **Spatial coupling:** a GNN or cross-series attention over the river network and station graph, for example a graph adapter on top of frozen TSFM embeddings, to improve ungauged and cold-start prediction.
- **Gridded outputs:** combine station forecasts with spatial interpolation (kriging with TSFM residuals) or move to weather-ML architectures for fields.
- **Ensemble and conformal calibration:** combine TSFM, LightGBM and the physical model, then apply conformal prediction for guaranteed interval coverage per station.

---

## 6. Evaluation protocol (SI-Bench)

- **Tasks:** one task per (domain, frequency, horizon), for example `hydro_1h_72h`, `aq_1h_48h`, `meteo_1h_240h`, `groundwater_1d_90d`.
- **Splits:** a train period, a validation period, and a test period of at least the most recent 1–2 years, covering all seasons. Use **rolling-origin evaluation** with many forecast origins inside the test period.
- **Hold-out stations:** about 10–15% of stations are never seen during fine-tuning, to measure generalisation and cold-start.
- **Point-forecast metrics:** MASE and RMSE. Report them as a **skill score relative to seasonal-naive**, aggregated with the geometric mean.
- **Probabilistic metrics:** WQL/CRPS, plus interval coverage and width for the 80% and 95% intervals.
- **Event-based metrics,** which are critical for the DT: hit rate, false-alarm rate and CSI for threshold exceedances (flood warning levels, the PM10 daily limit of 50 µg/m³), and timing error of peaks.
- **Operational:** inference latency and cost per 1,000 series.
- **Statistical significance:** Diebold–Mariano or bootstrap confidence intervals over origins. Do not declare wins from one test window.
- **Reporting:** a leaderboard in the repo, regenerated automatically, with each result tied to model and data versions.

---

## 7. Compute and infrastructure

- **Available hardware:**
  - **e3black:** 6× NVIDIA RTX PRO 6000 Blackwell, 96 GB each (576 GB total). This covers all phases, including continued pretraining. Run one experiment per GPU (sweeps, backbone comparisons). Use DDP only for continued pretraining; there is no NVLink, so GPUs communicate over PCIe. Requires CUDA ≥ 12.8 and PyTorch ≥ 2.7; train in `bf16`.
  - **Workstation:** an 11 GB GeForce RTX card (exact model to confirm). Use it for development, zero-shot inference and small fine-tuning runs, in `fp16` or `fp32` (no `bf16` on Turing).
- **Optional external capacity:** **EuroHPC Vega** (Maribor) or SLING. Needed only if continued pretraining on large ERA5-scale data outgrows e3black.
- **Serving:** CPU is often enough for TTM. Chronos-2 / TimesFM batch inference for thousands of series runs in minutes on one GPU.
- **Storage:** the station data is small (GBs). NWP archives and ERA5 extracts can reach TBs, so extract point and catchment values early rather than storing full grids.

---

## 8. Proposed repository structure

```
foundation-ts/
├── PROPOSAL.md
├── data/                  # DVC-tracked; raw/ interim/ canonical/
├── src/soca_fm/
│   ├── ingest/            # arso_meteo.py, arso_hydro.py, arso_aq.py, aladin.py, era5.py, ...
│   ├── qc/                # quality control and gap handling
│   ├── dataset/           # canonical schema, loaders, covariate alignment (issue-time aware)
│   ├── bench/             # SI-Bench task definitions, rolling-origin evaluator, metrics
│   ├── baselines/         # statsforecast, mlforecast, neuralforecast wrappers
│   ├── models/            # chronos2.py, timesfm.py, ttm.py adapters with one predict() API
│   ├── finetune/          # training loops, LoRA, data mixing
│   └── serve/             # FastAPI service, scenario endpoint
├── configs/               # Hydra configs per experiment
├── notebooks/             # EDA only
└── reports/               # leaderboard, data card, model cards
```

One shared interface keeps backbones swappable:

```python
class Forecaster(Protocol):
    def fit(self, train: TSDataset, val: TSDataset | None = None) -> None: ...
    def predict(self, context: TSDataset, horizon: int,
                future_covariates: pd.DataFrame | None,
                quantiles: list[float]) -> QuantileForecast: ...
```

---

## 9. Risks and mitigations

| Risk | Impact | Mitigation |
|---|---|---|
| No archived NWP forecasts available as issued | Known-future covariates leak or cannot be used | Secure the ALADIN-SI / ECMWF archive in Phase 0. Fall back to ECMWF open data. Train with noise added to reanalysis to mimic forecast error |
| TSFM fails to beat LightGBM + NWP | Weak case for a foundation model | Gate in Phase 3. Residual stacking (strategy E). Report honestly: a TSFM can still win on cold-start, multi-domain coverage and maintenance cost |
| Extremes underpredicted (floods, episodes) | Missed warnings in the DT | Event-based metrics, upper-quantile weighting, oversampling extreme periods, conformal calibration per station |
| Catastrophic forgetting during fine-tuning | Worse generalisation and cold-start | Replay of general data, small LR, held-out-station evaluation, LoRA |
| Data licensing (ECMWF, ARSO, CC-BY-NC weights) | Blocked deployment | License review in Phase 0. Prefer Apache-2.0 backbones |
| Rapidly changing TSFM landscape | Backbone choice becomes outdated | Backbone-agnostic `Forecaster` interface and SI-Bench. Re-run the bench whenever a new model is released |
| Sensor drift, station relocation, regime change | Silent degradation | QC pipeline, per-station monitoring, scheduled re-fine-tuning |

---

## 10. Team and milestones

**Minimal team:** 1 ML lead, 1 data engineer, 1–2 domain experts (hydrology and air quality, ideally liaising with ARSO), and 0.5 FTE of MLOps.

| Milestone | Month | Success criterion |
|---|---|---|
| M1: Data foundation + SI-Bench v1 | 3 | ≥ 3 domains ingested, QC done, baselines on the leaderboard |
| M2: Backbone selected | 4 | zero-shot + covariate results; decision memo |
| M3: SOČA-FM v1 | 6 | beats the best baseline on ≥ 70% of SI-Bench tasks (CRPS skill), with no regression on held-out stations |
| M4: In the DT | 8 | operational forecasts for flagship use cases with monitoring and a scenario API |
| M5: Extensions | 9+ | continued pretraining or spatial adapter, if justified |

---

## 11. Open questions to settle in Phase 0

1. Which **3–5 flagship variables and use cases** does the DT need first? Who uses the forecasts, and what lead time do they need?
2. Is the **ALADIN-SI forecast archive** (as issued) accessible, and for which years? What are the ECMWF access terms?
3. Is the target **point/station** forecasting, or do we need **gridded** fields from the start?
4. What are the deployment constraints: on-premises vs. cloud, latency, and whether a GPU is available in production?
5. Do any licensing constraints rule out non-commercial weights such as Moirai?
6. Is there an existing DT data platform (data lake, API, schema) that SOČA-FM must plug into?

---

## 12. Immediate next steps (first 2 weeks)

1. Run a stakeholder workshop and fix the flagship use cases and KPIs (§11 Q1).
2. Write ingestion prototypes for ARSO hydrology and air quality for 10–20 stations, plus ERA5-Land point extraction at the same sites.
3. Run a quick spike: **Chronos-2 zero-shot, with and without covariates, vs. LightGBM**, on one hydrology and one air-quality task. This gives an early signal on whether the plan's core assumption holds.
4. Set up the environment on e3black (CUDA 12.8+, PyTorch 2.7+, AutoGluon-TS, Chronos-2) and start the NWP-archive access request.
5. Set up the repository skeleton (§8) with CI, DVC and MLflow.
