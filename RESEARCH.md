# Research: what this digital twin can give to science

*Written on 24 December 2026. A working document: plans and judgements, not results of a review.*

**How to read it.** Section 0 takes two minutes, sections 0 to 3 about ten. The rest is to look things up.

**Marks for literature**

- **[read]**: the page was opened on 24 December 2026, at least the abstract. Long papers were not read to the end.
- **[excerpt]**: known only from the extract of a search. **Open it before you cite it.**
- Literature was searched for one day. "We found nobody who did it" means just that, not that nobody did.

**Marks for our own numbers**: each has its decision (D-number, in `docs/DECISIONS.md`) or its file.
The numbers of the training data are the first live judgement of 24 December 2026, 05:29;
the text of D-207 has slightly lower ones from earlier that day. They grow as live feeds get longer.

## 0. In short

1. **The twin itself is a main contribution**: a live twin of a whole country, over water, air, weather, energy, traffic and
   events, that knows what was known when, forecasts, and scores its own forecasts. We found no other that joins all of this.
   What is missing is a proper evaluation (C0, P0).
2. **The strongest single result we have is about rain and floods.** Better forecast rain did not help our river model until the
   model had learnt from rain that is right on the days that make floods (D-105, D-173). It is measured, and few seem to
   have tested it this way.
3. **The paper nearest to being finished is groundwater**: 34 models on 75 wells, tested with weather forecasts as they
   were issued (D-121).
4. **The largest potential is one model for many fields**: Chronos-2 fine-tuned on the data of a whole country. Nothing of
   it has been trained yet, so today it is a plan and not a result.
5. **Our rarest asset is not the amount of data.** It is that we know *when each thing was known*: forecasts as issued,
   the delay of each source, and, for new gaps, the reason why a value is missing.
6. **The largest weakness**: the years 2023 and 2024 were used for test after test on rivers. They are no longer a clean
   test. A paper needs data that no decision has seen.
7. **Students can start with open data.** Of the 16 tasks in section 6, 14 need open data only. First: **T1** (real gaps),
   **T2** (wrong clocks), **T3** (closed river gauges).

## 1. What we have that others do not

### 1.1 Status of each part

| Part | Status | What is measured, and what is not |
|---|---|---|
| Data of one country in one store: water, air, weather, energy, traffic, events, registers | **Exists and measured** | 67 sources, of which 36 are public (`docs/LICENCES.md`). Many live feeds began only in December 2026 |
| Forecasts of others, as issued | **Exists** | ECMWF since 18 January 2023 (D-207), ICON-EU rain since December 2026 (D-178). EFAS and CAMS forecasts are downloaded; no study has used them yet |
| Rules on what was known when | **Exists and tested** | Publication delay per source, one code path for live and back-test, a test with a deliberate leak (D-057, D-088). Limit: the store keeps the newest version of a value, so later corrections are not seen |
| Forecasts of power, rivers, air, sea | **Run live, back-tested** | Live since 21 December 2026 only. Back-tests: D-082, D-088, D-102, D-104. Live scores are too young for any claim |
| River forecast for floods | **Exists and measured, weak on extremes** | It would not have warned of August 2023 (D-104). A better version has run hidden since 23 December 2026; verdict between 3 February and 17 March 2027 (D-173) |
| Groundwater forecast, 7 days | **Exists and measured** | R² of the change 0.74 at three days, 75 wells, 2024 and 2025 (D-121) |
| Lake Cerknica, level and area | **Exists and measured** | Level for ten days (D-146). The area curve is probably too low, by an independent map (`docs/studies/cerknica.md`) |
| Alerts on faulty values | **Runs, hardly evaluated** | Fixed rules: range, flatline, spike, gap, neighbour, jump. Only `jump` was tested with injected faults (D-130) |
| Anomaly detection with expected bands (plan 21) | **Only a plan** | The package does not exist; neither do the rule `unexpected`, the attribution "sensor or world", or the table of injected faults |
| Counting of missing data, with reasons | **Exists, not evaluated** | What is due is learnt from each series (D-204). A gap is looked up while it is under 14 days old; what was found stays 400 days (`src/soca_fm/completeness`) |
| Imputation of missing data | **Only an idea** | Nothing is filled in anywhere; plan 21 puts it out of scope |
| Data set for training Chronos-2 | **Exists and runs** | 5,074 series, 118 million values; 1,960 are long enough for training, validation and test; 4,134 are open, with 89 million values (D-207) |
| Fine-tuned Chronos-2 | **Not begun** | All our Chronos-2 results are zero-shot |
| Benchmark "SI-Bench" | **Only a plan** | Described in `PROPOSAL.md` §6 and plan 19. The evaluator exists, the frozen tasks do not |
| Chat with place holders | **Runs, evaluated a little** | First trial, 17 questions: 7 right, 6 half, 4 wrong. Second, 26 questions: none wrong, by our own reading (`docs/CHANGELOG.md`). A third trial is planned with D-209 |
| Scenarios: exposure, closed roads | **Built, not validated** | Marked experimental; the validation is written down, not run (`docs/SCENARIOS.md`) |
| Scenarios: changed weather, chains of failures | **Partly** | The cascade in the graph is written (D-091). Scenario types 3 and 4 are not specified |

**Two corrections to what is said about the project**

- D-173 is the trial of the river model. Anomaly detection is plan 21 with D-049 and D-130, and only one rule of it runs.
- "Imputation" can be named as future work, not as something we do.

### 1.2 What is really rare here

1. **Time is honest.** Delay, issue time and label of the period are part of the data model, and tests guard them.
2. **Many fields with one definition.** A gauge, a well, a power series and a count of events have the same form.
3. **The reason for a gap.** We can tell "the provider sent nothing" from "our download failed", if our records prove it.
4. **Negative results are written down** (D-105, D-156, D-191), with the criterion fixed before the run in the newest ones
   (D-173, D-180).
5. **The making of the system is on record**: 201 numbered decisions and about 390 merged pull requests in seven days
   (git log, 18 to 24 December 2026).

### 1.3 What is not rare

- **Slovenian river data.** EStreams, a European catalogue, lists 117 Slovenian gauges
  ([paper](https://www.nature.com/articles/s41597-024-03706-1) [excerpt]).
- **Archived weather forecasts for rivers.** [Caravan MultiMet](https://arxiv.org/abs/2411.09459) [read] has them from 2016
  for 22,492 gauges.
- **Zero-shot tests of foundation models on rivers.** There are several, on far more basins than ours.
- **A dashboard of a country's data.** By itself this is engineering, not research.

## 2. Contributions to science

Strength is a frank guess for a good international venue: **strong**, **medium** or **weak**, as it stands today.

### C0. The twin itself: one live country, many fields, honest about time *(current; strong once it is evaluated)*

- **What it is.** One system that takes in live data on water, air, weather, energy, traffic and events for all of Slovenia,
  holds places and the links between them, raises alerts, forecasts, answers questions, and computes some what-if cases. On
  24 December 2026 at 05:18 UTC all 54 live feeds and all 6 groups of forecasts were working (status page of the twin).
- **The contribution is the design, not the amount of data.** Five rules, each built into the code:
  1. *Time of knowledge.* A forecast sees only what was published by then, live and in back-tests alike (D-057, D-088). Limit:
     later corrections of a value are not seen.
  2. *It scores itself.* Forecasts are compared with what came, beside a simple rule (D-057).
  3. *Kinds of claim.* A count, a computed value, a "could" and a statistical answer are worded differently
     (`docs/SCENARIOS.md`, `docs/DEPENDENCY-MODEL.md`).
  4. *Silence is a fact.* What is due is learnt, and a gap is counted and, if proven, explained (D-204).
  5. *Rights go with the data*: into the pages, the API and the answers of the chat (D-205, D-209).
- **Closest work.**

| Twin | Fields | Live data | Forecasts | Evaluation |
|---|---|---|---|---|
| [GAEA, Cyprus](https://arxiv.org/abs/2511.13807) [read in part] | Land, buildings, hazards, precipitation; 27 services | No: updated once a year | None | Some use by banks and owners; no formal study of users |
| [Universal Digital Twin, UK](https://www.cambridge.org/core/journals/data-centric-engineering/article/universal-digital-twin-integration-of-nationalscale-energy-systems-and-climate-data/EEBFDF0787319FC1A858BD3718F2B7A9) [read in part] | Gas network, climate, areas | Gas flow | None | Size only, in the parts read |
| [HIP, Denmark](https://doi.org/10.3390/w15010025) [read in part] | Water, with a physical model of the country | In test at the time (2023) | 5 to 10 days planned | The model is calibrated |
| Ours | Water, air, weather, energy, traffic, events | Yes | Up to ten days; rivers, power, air and sea scored live | **Parts only; no study of users yet** |

  A [review of 117 publications](https://www.mdpi.com/2673-6470/6/3/53) [read in part] on environmental and territorial twins
  places none above readiness level 6, and calls testing in practice underexplored.
- **New in ours.** We found no twin of a country that is live over so many fields *and* scores its own forecasts by what was
  known at the time. This is a finding of a short search. Do not write "first" before a proper one.
- **Where others are ahead.** Denmark has real physics under its twin. Cyprus has paying users. Both matter to a reviewer.
- **Missing.** (1) Proof that the rules matter: switch each off and measure the harm. (2) Months of operation: most feeds and
  all live scores began in December 2026. (3) People who use it for their work: there are none so far, and the paper must say so. (4) Scenarios checked against a real event.
- **The word.** By strict definitions a twin also acts back on the real thing. Ours advises people and steers nothing. Say so
  in the first paragraph.

### C1. Rain a flood model can learn from *(current, medium to strong)*

- **Finding.** On days with 100 mm at the stations, ERA5-Land has 48 % of it. A net that learnt from ERA5-Land gained
  almost nothing from better rain ahead (D-105). After learning from station rain, its error is 7.4 % smaller (90 % range
  6.0 to 8.8).
- **August 2023.** *Had the rain been known*, the new net would have warned 47 of 56 gauges a day before. The one in use
  would have missed 28 even then (D-173).
- **Closest work.**
  - [AIFL](https://arxiv.org/abs/2602.16579) [read in part] trains on ERA5-Land, then fine-tunes on operational
    forecasts. It says that the two rains can differ much, and that its two steps beat training on forecasts only and on both
    mixed. **This is another cure for the same illness, without station rain.**
  - [KNOU-Flood](https://arxiv.org/abs/2610.20640) [read in part] shows that models trained on reanalysis lose skill with
    operational forecasts, and that much of it comes from how the forecasts are fed in.
    It also scores floods by return period, so reading the result in floods is not new either.
  - [First study of the floods of August 2023](https://nhess.copernicus.org/articles/23/3885/2023/) [read]: rain and return
    periods, not forecasts by learning.
- **New in ours.** The training rain is changed from reanalysis to *stations*, and crossed with the rain it is given. In the
  parts we read, neither paper above does this, nor measures how much heavy rain ERA5-Land lacks. The claim is that *better forecasts are worth nothing until the training rain
  is right*.
- **Missing.** A comparison with the cure of AIFL; a test on data nobody has looked at; other model types (LSTM); a second region; the effect in the hourly
  mixture that runs live.
- **Not new.** That reanalysis has too little heavy rain, and that floods are underestimated. Fewer false warnings is
  *not proven* (D-173).

### C2. Groundwater with weather forecasts as issued *(current, medium to strong)*

- **Finding.** The mean of an LSTM, a small network and trees gives a mean error of 2.2, 5.8, 9.1 and 13.1 cm at 1, 3, 5
  and 7 days. "No change" gives 5.1, 13.4, 19.6 and 24.5 cm. Zero-shot Chronos-2 was far behind (D-121).
- **Closest work.**
  - [SiKDD 2024: groundwater models and contextual data](https://aile3.ijs.si/dunja/SiKDD2024/Papers/IS2024_-_SIKDD_2024_paper_6.pdf)
    [read, abstract], from our own institute: simple models with weather features beat foundation models without them.
  - [Never train a deep learning model on a single well?](https://hess.copernicus.org/articles/30/2373/2026/) [read in part]:
    2,951 wells in Germany, one week ahead. One model for all wells is *not* better in general than one for each well.
  - [Validation strategies for deep learning on groundwater](https://gmd.copernicus.org/articles/19/2657/2026/) [read in part]:
    100 wells, observed weather. A single test period at the end was the least reliable way to judge a model.
- **New in ours.** Forecasts as issued, the change since today as the measure (a level alone flatters every model), and
  what it costs when yesterday is only partly published (D-180: 21 % less error by using its first hours).
- **Missing.** 34 models were compared on the same two years, so the winner looks better than it is. It needs one untouched
  period and a test of significance over wells. Our test is also the kind that the second paper above found least reliable: add
  blocked cross-validation.
- **Not new.** Machine learning for wells, and ensembles.

### C3. One foundation model for the whole environment of a country *(potential; strong if it works)*

- **Question.** Does fine-tuning on rivers, air, weather and energy *together* beat fine-tuning on each field alone, with
  covariates that were really known at the time?
- **Closest work.**
  - [HydroFM](https://arxiv.org/abs/2612.00328) [read]: beats fine-tuned Chronos-2 on basins it has not seen, with
    *observed* future weather.
  - [Chronos-2, extended paper](https://arxiv.org/abs/2610.41956) [read in part]: a case on German rivers with fine-tuning.
  - [Zero-shot streamflow: are we there yet?](https://iopscience.iop.org/article/10.1088/3049-4753/ae4982) [read in part]:
    in zero-shot the best come near an LSTM and do not pass it.
  - [Load forecasting under covariate uncertainty](https://arxiv.org/abs/2610.07232) [read]: Chronos-2 loses its lead when
    covariates are noisy. The noise there is synthetic.
  - [Forgetting in time-series foundation models](https://arxiv.org/abs/2510.00809) [read]: fine-tuning always brings some.
- **New in ours.** Several fields of one place; real forecast errors in place of synthetic noise; a measured gain or loss
  from mixing fields.
- **Missing.** Everything that needs training, plus LightGBM with weather features as the baseline to beat
  (`PROPOSAL.md` §5).
- **Main risk.** With forecasts as issued there are only 11 months to train on (D-207). The honest result may be "no gain".
  That can be published too, if the baselines are strong.

### C4. A data set that says what was known when *(potential, medium to strong)*

- **Closest work.** Caravan MultiMet says itself that some of its forecasts are reforecasts and that the operational delay
  is ignored [read]. [EStreams](https://www.nature.com/articles/s41597-024-03706-1) [excerpt] has rivers only.
  [LamaH-CE](https://essd.copernicus.org/articles/13/4529/2021/) [read] covers a part of Slovenia but takes its runoff gauges
  from four other countries. Leakage
  through later revisions is a known topic for
  [official statistics](https://www.mdpi.com/2078-2489/17/12/1295) (errors 28 to 47 % higher when judged by the latest
  version) and [epidemics](https://arxiv.org/abs/2608.05883) (a claimed gain came from the leak) [read, abstracts].
- **New in ours.** Several fields, forecasts with issue time *and* delay, and later the reason for each gap.
- **Missing.** Frozen tasks, baselines, a data card, and a licence check of each series. Only the open part can be given
  away.
- **Not new.** Another set of Slovenian daily discharge would add little.

### C5. Why data are missing, and what that does to imputation *(potential, medium)*

- **Closest work.** [TSI-Bench](https://arxiv.org/abs/2406.12747) [read] makes gaps artificially: points, subsequences and
  blocks. [Information blackouts](https://arxiv.org/abs/2601.01480) [read] models gaps that depend on the state; the gain is
  small (4.264 to 4.177 mph).
- **New in ours.** Gaps as they really happened, over many stations at once, with a proven reason for the new ones.
- **Missing.** Time: reasons exist only for gaps since about mid-December 2026. A gap not looked up within 14 days never gets one, and
  after 400 days the record by day is deleted. Any imputation method is missing as well.

### C6. Sensor fault or real event? *(potential, medium)*

- **Closest work.** [The perils of detecting measurement faults](https://arxiv.org/abs/1902.03492) [read, abstract]: up to
  45 % of rain events were taken for faults. [Spatial corroboration on freeways](https://www.mdpi.com/2079-9292/15/24/5864)
  [read in part]: asking neighbours works for a single fault and fails when neighbours fail together.
  [ChronosAD](https://arxiv.org/abs/2606.01300) [read, abstract]: a foundation model as a detector.
- **New in ours.** The same test over several fields, with events from *other* sources (official warnings, roadworks) as the
  explanation, and with the rule that a suspected fault never silences a flood warning.
- **Missing.** The detector and labels. The idea of asking neighbours is old.

### C7. A chat in which the model never writes a number *(current; medium, and the field moves fast)*

- **What we do.** The model writes `{r1.max}` and the server puts in the value. A value that is not public never reaches the
  model (D-205). Since D-209 the model writes the whole answer with place holders for closed data too, and
  may not say "rose" or "above" of a closed value.
- **Closest work.** [Proof-Carrying Numbers](https://arxiv.org/abs/2509.06902) [read]: checks numbers after they are written,
  with no experiments. [Proof-Carrying Claims](https://arxiv.org/abs/2612.18116) [read in part], **December 2026**: slots
  filled by a program, 1,000 questions, and it also stops wrong direction words. It overlaps with much of our idea.
  It accepted none of 315 false sentences with valid numbers; checking numbers alone let 79 % through. A code of
  confidentiality decides what is shown.
  [Local data protection](https://arxiv.org/abs/2504.00299) [read]: a remote model sees changed numbers.
- **New in ours.** Rights of the *person who asks* decide what the model may see. In the parts we read, the closest paper does
  not treat this. Whether its model sees the values we could not settle: **read it in full before writing P5.**
- **Missing.** A real evaluation. 26 questions judged by ourselves are not enough. We need a few hundred questions, an attack
  test for leaks, and several models.

### C8. Smaller results that already have numbers

| Result | Where | Strength and what stands in the way |
|---|---|---|
| Did people move their use of power after the time blocks of 2024? Probably, by little | D-191 | **Medium.** We found no published before-and-after study. Two winters before the change are few; the comparison uses ENTSO-E data, whose terms of use we would check first |
| Rain and natural radiation: 12 nSv/h times the root of the rain in six hours; half of 1,405 new rains within 9 nSv/h | D-154 | **Medium.** 73 stations is a large network. A [power law in Chicago](https://arxiv.org/abs/2511.17542) [read, abstract] is close. Best done together with the owner of the network |
| Lake Cerknica: level for ten days with rain as issued | D-146 | **Medium** for a regional or karst journal. One lake |
| Roads whose break does the most, summer and winter | D-196 | **Weak to medium.** [Austria was done in 2023](https://arxiv.org/abs/2307.02250) [read, abstract]; winter closures are our addition. Security: places must not be named |
| Reading 0.25° forecasts of ECMWF: "perfect" weather gives only 0 to 3 % less error on air | D-088 | **Weak alone.** One quiet month, and our "perfect" weather is itself a forecast. Useful inside C3 |

### The open questions of the decision log

Only three entries carry the tag [RQ?]. All three belong to C3:

| Question | Where | State |
|---|---|---|
| Do series from outside the field, such as the economy, help or hurt? | D-001 | Open; the mixing test of P3 |
| How much skill comes from forecasts as issued against perfect ones? | D-005 | Partly answered: 0 to 3 % on air and rivers in one month (D-088), more for floods (D-173) |
| Does the model need weather inputs that do not depend on the grid? | D-016 | Open; T7 touches it |

### C9. Where we are not new

- **Joining sensors in one platform**, taken alone. What is new in the twin is in C0. See the
  [framework for environmental digital twins](https://zenodo.org/records/7004351) [read, record page] and the
  [Environmental Impact Hub](https://www.tandfonline.com/doi/10.1080/17538947.2026.2677925) [excerpt].
- Zero-shot forecasting with Chronos-2.
- A digital twin of a country as such: Cyprus, the United Kingdom and Denmark have theirs (C0).

## 3. Potential publications, ranked

P0 is the paper that all others can cite. The rest are ranked by strength and by how near they are. (There is no P8: it
became P0.) Effort is for one experienced person, without waiting for reviews.

### P0. *A live digital twin of a country that knows what it knew*

- **Claim.** Five rules let one small team run a twin of a whole country, over many fields, without it claiming more than it
  knows; and without them its answers are measurably wrong. The second half is still to be shown.
- **Data.** The twin and its own records: feeds, gaps, forecasts and scores, alerts, decisions. No restricted value is needed.
- **Method.** Three parts.
  1. *Switch each rule off.* Forecasts that see data before they were published; alerts without marks for faulty values; gaps
     counted as calm; a chat that writes its own numbers. Measure the error, the false alerts and the wrong answers.
  2. *Operation.* Six months: share of feeds alive, delay, gaps found and explained, work needed to keep it going.
  3. *Replay of known days.* The storm, flood or outage of a day in the past is played again: what would the twin have said,
     when, and was it right? This needs no outside users. A small test with colleagues or students, ten set tasks with the twin
     and with today's web pages, can be added.
- **One result is known already, and it is awkward.** Letting the air forecast see near-perfect weather changed its error by
  0 to 3 % only (D-088). The delay of the *measurements* may matter more; that must be tested first.
- **Ready.** The system about 80 %, the evidence about 25 %. **Effort.** 3 months of work, over half a year of operation.
- **Risk.** Medium: "a system paper without a result" if part 1 is left out. Without users the paper may claim
  that the twin is right and honest, not that it is useful.
- **Venue.** Environmental Modelling & Software; second Environmental Data Science. After a year in use, the applied track of
  KDD. A short first version for EGU or SiKDD is possible now.

### P1. *Better rain forecasts do not help until the model has learnt from the right rain*

- **Claim.** The rain used for training decides whether a better rain forecast is worth anything for flood warnings.
- **Data.** ARSO daily discharge and station rain, ERA5-Land, ECMWF as issued. All open. The ICON part came from an archive
  for non-commercial use; that is fine for research, but it must be said.
- **Method.** Two by two: training rain (reanalysis, stations) and rain ahead (forecast, as it fell). Error and warnings,
  with ranges drawn by weeks.
- **Still needed.** (1) An untouched test: ARSO's checked discharge of 2025 when it is out, or the live trial. (2) The cure
  of AIFL as an opponent: learn from ERA5-Land, then fine-tune on forecasts as issued. (3) The same with an LSTM. (4) Best of
  all, a second region, Austria for example.
- **Ready.** About 70 %. **Effort.** 7 to 9 weeks. **Risk.** Medium: fine-tuning on forecasts may do as well as station
  rain, or a second region may disagree.
- **Venue.** HESS; second NHESS.

### P2. *Seven days ahead for the groundwater of a country, with forecasts as issued*

- **Claim.** A small mixture of cheap models beats zero-shot foundation models, and the state of snow and soil matters more
  than the type of model.
- **Data.** ARSO wells, station rain, ERA5-Land, ECMWF as issued. Open.
- **Still needed.** One clean test period; blocked cross-validation; significance over wells; a fine-tuned Chronos-2 as a fair opponent; a table of
  what each input adds.
- **Ready.** About 70 %. **Effort.** 5 to 7 weeks. **Risk.** Low; the danger is "one more comparison of models".
- **Venue.** HESS; second Environmental Modelling & Software.

### P3. *One model for the environment of a country: does mixing fields help?*

- **Claim.** To be found. Written down before training: "fine-tuning on all fields beats fine-tuning on one, on stations and
  years it has not seen", with a threshold.
- **Data.** The set of D-207: the open part for a model that can be released, all of it for one that stays in-house.
- **Method.** Zero-shot, one field, all fields; with and without forecasts as issued. Baselines: LightGBM with weather, LSTM
  for rivers. Report what is forgotten, too.
- **Ready.** About 25 % (data, evaluator, zero-shot). **Effort.** 3 to 5 months. **Risk.** High: no gain, or a larger group
  is faster.
- **Venue.** ECML PKDD, applied track; second International Journal of Forecasting.

### P4. *Known when? A multi-domain benchmark with issue times, delays and gaps*

- **Claim.** Ignoring delay and issue time changes *which model wins*, not only by how much. This must be shown first; if it
  does not hold, the paper is a plain data paper.
- **Data.** The open part of D-207: 4,134 series.
- **Still needed.** That experiment, frozen tasks, a data card, a DOI, and the licence of each source confirmed with its provider.
- **Ready.** About 45 %. **Effort.** 2 to 3 months. **Risk.** Medium: agreement of the providers, and upkeep afterwards.
- **Venue.** Earth System Science Data (data only) or the KDD track for data sets and benchmarks; second Scientific Data.

### P5. *Ask about data you may not see: place holders and rights in a data assistant*

- **Claim.** An assistant can answer over restricted data without the model ever seeing a value, at little cost in quality.
- **Still needed.** 300 or more questions, three models, the comparison "model writes the number, then it is checked", and an
  attack test.
- **Ready.** The system; 15 % of the evidence. **Effort.** 2 months. **Risk.** High: a close paper appeared this month.
- **Venue.** EMNLP demo or industry track *(not checked)*; second Informatica.

### P6. *Why sensors fall silent*

- **Claim.** Real gaps are shared between stations and tied to weather, and this changes the ranking of imputation methods.
- **Ready.** 20 %. **Effort.** 2 to 3 months, after half a year of collecting. T1 and T10 are its first tests.
- **Risk.** Medium. **Venue.** Environmental Data Science; second Discovery Science.

### P7. *Did the new network tariff move the load?*

- **Claim.** A small shift to cheaper hours at all four changes of block on winter working days, which no neighbour shows.
- **Still needed.** A third winter (ends February 2027), a check of the neighbours' own tariffs, an economist as co-author.
- **Ready.** 50 %. **Effort.** 6 weeks. **Risk.** Medium to high: few winters, other causes at the same time, terms of use of ENTSO-E's data.
- **Venue.** An energy policy journal *(to be chosen, not checked)*; second ACM e-Energy.

### P9. *Rain and natural radiation at 73 stations*

- **Ready.** 60 %. **Effort.** 4 weeks. **Condition.** Done with the agreement of the network's owner, best as a joint paper.
- **Venue.** A journal on environmental radioactivity *(not checked)*.

### P10. *Lake Cerknica: level and area of a lake that comes and goes*

- **Ready.** 60 %. **Effort.** 4 weeks. The area curve must first be reconciled with the independent map.
- **Venue.** Acta hydrotechnica; second a karst journal *(not checked)*.

**For 2027: P0, P1 and P2.** P0 needs months of operation, so its records must be collected from now on. P1 and P2 are close, use open
data, and come before P3, which needs their baselines anyway.

## 4. Imagine: further research on this twin

These are ideas. None has a result. Each names the first cheap test and what would end it.

### I1. Forecasts nobody can have cheated on
We issue forecasts four times a day, before the outcome exists, and keep them. Foundation models may have seen public test
data in training; they cannot have seen next week. **Idea:** an open, living contest in which outside models forecast
Slovenia every day and are scored by one rule. **First test:** three public models for 90 days. **Ends if** the ranking after
90 days is no more stable than chance. *The best idea here: our set-up already does most of it.*

### I2. What is one sensor worth?
Take away one station and see how much worse every forecast gets, its own and those of others. The result is a map of the
value of each sensor, and of places where a new one would help most. **First test:** rain stations for the river net, which
already accepts missing ones. **Ends if** the losses are within the noise of refitting. *Useful for ARSO, and rarely
possible, since one needs forecasts of many fields.*

### I3. From weather to consequences
Follow one chain with real events: forecast rain, river, closed roads, 112 calls, power cuts. Forecast the *consequence*, not
the water. [Flood-related 112 calls in Catalonia](https://egusphere.copernicus.org/preprints/2026/egusphere-2026-1253/)
[read in part] are the closest work. **First test:** daily interventions per municipality from the forecast weather.
**Ends if** it does not beat "season and official warning". *Only by agreement with the owner of the 112 data.*

### I4. Does a foundation model understand "what if"?
A twin wants to ask: what if 50 mm more rain falls? Give Chronos-2 changed covariates and check simple laws: more rain must
not mean less water, twice the rain not less than once. **First test:** 150 gauges, rain times 0, 1, 2 and 4, share of
answers that break a law, beside the HBV model. **Ends** never: both answers are worth a paper. *Cheap and timely, and it
decides whether scenario type 4 may exist at all.*

### I5. Three suspects: sensor, model or world
When value and forecast part, one of three is wrong. With neighbours, a second model and an independent source each case can
be blamed on one of them, with a probability. The twin then repairs the right thing. **First test:** injected faults, shifted
inputs, and the known floods. **Ends if** the three cannot be told apart better than by the neighbour rule alone.

### I6. Teach the twin with data it may not show
Does a model trained with restricted data forecast *open* series better? And can the restricted data be read back out of the
weights? **First test:** the same fine-tuning with and without them (D-207 already separates the two), then a test whether a
series can be recognised as training data. **Ends if** there is no gain: then restricted data are not needed, which is good
news. *Stays in-house in any case.*

### I7. Twins that learn from each other
Austria and Friuli are already in the store as neighbours. Train on Slovenia, forecast in Carinthia, and the reverse. What
does a new twin need: a year of data, or a week? **First test:** weather and river stations across the border.
**Ends if** zero-shot is as good.

### I8. A machine that proposes findings, and rules that stop it
A language model proposes relations between fields ("wind and PM10 in Celje"). The server tests them with rules fixed in
advance and on data kept aside, and counts how many false ones get through. **First test:** plant 50 true and 50 false
relations. **Ends if** more than one in ten of those accepted is false. *The contribution is the control, not the ideas.*

### I9. Water becomes power
River forecasts, the plants on the Drava and Sava, price and load are all in one store. How much is a better river forecast
worth in EUR? **First test:** run-of-river output for three days, with and without our river forecast. **Ends if** ELES's own
day-ahead figure is already as good.

### I10. The flood of 2023 by the hour
Of August 2023 we hold only daily river values. Rebuild the hours from station rain, radar if we get it, daily means and
peaks, with honest ranges. **First test:** hide the hours of a flood in 2026 or 2027 and rebuild them. *ARSO may simply have
the hourly data: ask first.*

### I11. A twin built by people and agents in a week
201 decisions, each with context, alternatives and corrections, about 390 merged pull requests, and errors found later.
**Question:** which kinds of mistake did agents make, who found them, and how long did they live? **First test:** code 50
corrections by type. **Condition:** all persons involved agree, and somebody from outside does the coding. *Few projects have
such a record.*

### I12. When should a twin say "I do not know"?
A river, a well or a town at the edge of what the model has seen should get no forecast, or a wider band. Find the rule that
drops the fewest good forecasts for the bad ones it stops. **First test:** the 2023 floods and dammed rivers in the
back-tests. **Ends if** the band already tells it.

**My order: I4 and I1 first.** Both are cheap, both use what already runs, and both ask something general, not something
Slovenian.

## 5. Venues

All pages were read on 24 December 2026 unless it says otherwise. No date means **not announced yet**.

### 5.1 Conferences and workshops

| Venue | Fits | Length | Next deadline, from the official page |
|---|---|---|---|
| [SiKDD, in Information Society](https://aile3.ijs.si/dunja/SiKDD2026/) | Student papers, all fields | 4 pages | **2027 not announced yet.** Dates of 2026: papers 31 August, answer 20 September, final 25 September |
| [EGU General Assembly 2027 (European Geosciences Union)](https://www.egu27.eu/), Vienna, 4 to 9 April | P1, P2, P10, I10 | Abstract | **12 January 2027, 13:00 CET** |
| [KDD 2027, applied data science](https://kdd2027.kdd.org/applied-data-science-ads-track-call-for-papers/), San Jose, 1 to 5 August | P0 after a year: it asks for measured results in use | 8 pages | Abstract **18 January 2027**, paper **25 January 2027** |
| [KDD 2027, data sets and benchmarks](https://kdd2027.kdd.org/datasets-and-benchmarks-track-call-for-papers/) | P4, I1 | 8 pages | The same two dates. Too early for us; aim at the next year |
| [ECML PKDD 2027](https://ecmlpkdd.org/2027/), Eindhoven, 30 August to 3 September | P3; has an applied track | Not stated yet | Not announced yet |
| [Discovery Science](https://discovery-science.org/main-research-track/) | P6, I8 | 15 pages LNCS (rule of 2026) | 2027 not announced yet |
| [Climate Change AI workshops](https://www.climatechange.ai/events) | P1, P3, I4 | Not read | Nothing for 2027 listed |
| [ACM e-Energy 2027](https://energy.acm.org/conferences/eenergy/2027/), June | P7, I9 | Not read | The official page refused our reader. A search extract of it says abstract 8 January, paper 15 January 2027: **check it** |
| [IEEE DSAA](https://dsaa.co/dsaa-conference-guide/) | P3, P4 | 10 pages (general rule of the series) | Nothing on 2027 found on the official page |

### 5.2 More conferences: environment, water, energy, forecasting

| Venue | Fits | What to send | Deadline, from the official page |
|---|---|---|---|
| [CEMEPE and SECOTOX 2027](https://cemepe14.civil.auth.gr/), Mykonos, 30 May to 3 June. Environmental management and engineering; topics on air quality and on water resources, none on AI | P0, P2, T5 | Abstract, then paper; more than 8 pages costs extra. Selected papers may go to journals | Abstract **[10 January 2027](https://cemepe14.civil.auth.gr/deadlines/)**, 23:59 Athens time; paper 5 March. [Fee](https://cemepe14.civil.auth.gr/registration/) 530 EUR, students 430 EUR, until 10 March |
| [SDEWES 2027](https://www.dubrovnik2027.sdewes.org/), Dubrovnik, 3 to 8 October. Energy, water and environment; names digital twins, forecasting and machine learning | P0, P7, I9 | Abstract of 1,500 to 2,500 characters, then paper | [Two ways](https://www.dubrovnik2027.sdewes.org/dates): archival abstract **15 January 2027** (extended), or conference abstract **30 July 2027**, paper 15 September |
| [IAHR World Congress 2027](https://www.iahr.org/index/detail/2530), Bari, 28 June to 2 July. Water engineering | P1, P2 | Abstract | **15 January 2027** |
| [EMS Annual Meeting 2027](https://www.ems2027.eu/), Krakow and online, 5 to 10 September. Weather and climate; focus on complex terrain | P1, T6, T7 | Abstract | Opens 1 February, closes **[24 March 2027](https://www.ems2027.eu/about/timeline.html)** |
| [ITISE 2027](https://itise.ugr.es/), Gran Canaria, 14 to 16 July. Time series and forecasting | P3, T11, T14 | Abstract, or paper of 5 to 10 pages | Its own page says **15 January 2027**, its [EasyChair page](https://easychair.org/cfp/itise2027) 14 May: ask them |
| [EnviroInfo](https://www.enviroinfo.eu/). Informatics for the environment | P0, P4 | Not read | Its page did not load; nothing on 2027 found |
| [HARMO 24](https://www.harmo24.org/), France, June 2027. Models of air pollution | Air | – | Closed in November 2026 [excerpt] |
| [MIPRO 2027](https://mipro.hr/CallForPapers/tabid/176/language/en-US/Default.aspx), Opatija, 31 May to 4 June. Computing, with a part on AI | P5, T15 | – | Abstracts closed in November 2026. Good for 2028 |

### 5.3 Local: Slovenia

| Venue | Fits | What to send | Next deadline |
|---|---|---|---|
| [Mišičev vodarski dan](https://www.drustvo-vodarjev.si/), Maribor, each December. The day of Slovenia's water experts. The [call of 2026](http://www.drustvo-vodarjev.si/download/RAZPIS%20-%2037.%20MVD%202026.pdf) asked for AI in water management and named flood forecasting | **P1, P2**, T3, T4 | Title and abstract, then paper for the proceedings | 2027 not announced yet. In 2026: abstract 7 September, paper 5 October, meeting 9 December |
| [ERK 2027](https://erk.fe.uni-lj.si/), Portorož, 23 and 24 September. Electrical engineering and computing | P5, T2, T8, T11 | About 4 pages [excerpt] | Not announced yet; in earlier years in the summer [excerpt] |
| [Karstological School](https://iks.zrc-sazu.si/en/), Postojna, 14 to 18 June 2027. Theme: karst in a changing environment | **P10** | Abstract | Not announced yet; at the start of May in 2026 [excerpt] |
| [CIGRE-CIRED Slovenia](https://www.cigre-cired.si/18konf-referati/), 17 to 19 May 2027. Power engineers | P7, D-200 | – | Abstracts closed on 30 November 2026 |
| [Meeting of the Association for Geodesy and Geophysics](http://fgg-web.fgg.uni-lj.si/SUGG/), Ljubljana, each winter | P1, P9, T6 | Paper for the proceedings | Nothing on 2027 found; the last one was on 5 February 2026. **Ask now** |
| [Natural Hazards in Slovenia](https://giam.zrc-sazu.si/sl/nns), ZRC SAZU. Every three years, with a book | P1, I3 | – | The last one listed was in November 2023. **Ask when the next is** |
| Dnevi slovenske informatike, Portorož, in spring. Practitioners of computing | P0, P5 | Not read | Nothing on 2027 found |
| [Organizational Science Development](https://konferenca.fov.um.si/en/home/), Portorož, 17 to 19 March 2027 | Weak fit | Paper | 11 January 2027 |

**Slovenian journals**

| Journal | Fits | Length | Language, cost |
|---|---|---|---|
| [Ujma](https://ojs-gr.zrc-sazu.si/ujma/about/submissions), on protection against natural and other disasters. Read by civil protection | **P1 for practitioners**, D-196 without names of roads | 10 pages of 1,875 characters | Slovenian. No fee stated; authors are paid |
| [Acta geographica Slovenica](https://ojs.zrc-sazu.si/ags/about/submissions) | P10, P9 | 30,000 characters | English or Slovenian. No fee for submission |
| [Geodetski vestnik](https://www.geodetski-vestnik.com/si/navodila) | Area of Lake Cerknica from satellites | Not read | Mainly Slovenian; English possible. No fee stated. Issues close on 20 February, May, August and November |
| [Elektrotehniški vestnik](https://ev.fe.uni-lj.si/info.html) | P5, T11 | Not read | Slovenian or English. No fee stated |

### 5.4 How to choose

- **To be published well:** HESS, NHESS or Environmental Modelling & Software. The conferences of 5.2 are broad and weigh less;
  they are for contacts, for a first version, or for a student.
- **To be heard at home:** Mišičev vodarski dan and Ujma. They reach the people who might use the twin, and the
  owners of the data.
- **Do not publish the same result twice.** A full paper in proceedings can weaken a later journal paper. Send an abstract, or
  one part only, and check the journal's rule first.

### 5.5 International journals

| Journal | Fits | Length | Cost of open access |
|---|---|---|---|
| [Hydrology and Earth System Sciences](https://www.hydrology-and-earth-system-sciences.net/about/aims_and_scope.html) | P1, P2 | No limit stated; brief communication 2 to 4 pages | [1,800 EUR net](https://www.hydrology-and-earth-system-sciences.net/about/article_processing_charges.html); 900 for brief communications |
| [Natural Hazards and Earth System Sciences](https://www.natural-hazards-and-earth-system-sciences.net/about/aims_and_scope.html) | P1, I3 | 6 to 24 pages | Not read |
| [Earth System Science Data](https://www.earth-system-science-data.net/about/aims_and_scope.html) | P4 | No limit stated | [1,400 EUR net](https://www.earth-system-science-data.net/about/article_processing_charges.html) |
| [Geoscientific Model Development](https://www.geoscientific-model-development.net/about/aims_and_scope.html) | I4, model descriptions | No limit found | Not read |
| [Environmental Data Science](https://www.cambridge.org/core/journals/environmental-data-science) | P0, P6, I2 | No limit stated for application papers | [2,610 GBP or 3,655 USD](https://www.cambridge.org/core/journals/environmental-data-science/information/author-instructions/fees-and-pricing); many institutes have agreements |
| [Informatica](https://www.informatica.si/index.php/informatica), Slovenia | P5, extended SiKDD papers | [8 to 20 pages](https://www.informatica.si/index.php/informatica/about/submissions) | [No mandatory charge](https://www.informatica.si/index.php/informatica/fees) |
| [Acta hydrotechnica](https://actahydrotechnica.fgg.uni-lj.si/si/instructions), Ljubljana | P10, T3, T4 | 30,000 characters | Free for authors |
| [Scientific Data](https://www.nature.com/sdata/open-access) | P4 | Not checked | 2,390 EUR [excerpt] |
| [Environmental Modelling & Software](https://www.sciencedirect.com/journal/environmental-modelling-and-software) | P0, P2 | Not checked | About 3,600 USD [excerpt; two pages differ]; open access is a choice |
| [International Journal of Forecasting](https://www.sciencedirect.com/journal/international-journal-of-forecasting) | P3 | Not checked | Not checked |

## 6. Student tasks for SiKDD

### 6.1 The conference

- **Next edition:** the multiconference is on [11 to 15 October 2027](https://is.ijs.si/?lang=en) in Ljubljana. The day of
  SiKDD and its deadline are not announced yet. In 2025 and 2026 the deadline was 31 August.
- **Length:** ["not exceeding 4 pages"](https://aile3.ijs.si/dunja/SiKDD2026/), in English. The
  [instructions of 2026](https://is.ijs.si/wp-content/uploads/2026/08/IS2026_Author_Instructions_EN2.pdf) count references
  and appendices in the four pages.
- **Form:** PDF through EasyChair, with the conference's Word or LaTeX template. Each paper gets a DOI. The best may go to
  Informatica.
- **Cost in 2026:** [200 EUR for each paper, 100 EUR for students](https://is.ijs.si/?page_id=12596).
- **What is there already:** 38 papers in 2026 and 29 in 2025. By their titles none was about water, air quality or missing
  data. There were papers on
  [motorway traffic](https://aile3.ijs.si/dunja/SiKDD2025/Papers/IS2024_-_SIKDD_2025_paper_25.pdf),
  [bike rental](https://aile3.ijs.si/dunja/SiKDD2025/Papers/IS2024_-_SIKDD_2025_paper_7.pdf) and
  [Chronos-2 for spacecraft](https://aile3.ijs.si/dunja/SiKDD2026/Papers/IS_2026_paper__104.pdf).

### 6.2 Rules for every task

1. **One question, one figure, one table.** What does not serve the question stays out.
2. **Write the measure and the threshold down before the first run**, and date the note.
3. **Split by time**, and keep the last year closed until the end. Where stations are neighbours, also hold out whole
   stations.
4. **Always show the simple baseline**: the last value, or the same hour a day or a week ago.
5. **Give a range**, drawn by weeks or by stations, never by single hours.
6. **Getting data.** Open series need no login: `GET /api/v1/series/{id}/data?format=csv` (`docs/API.md`). Parquet for many
   series at once needs an account of the institute (D-058). For ECMWF's forecasts as issued ask the supervisor for a file.
7. **Hours of a feed are not always what they say.** Read D-140 for air and D-201 for road weather first.
8. **Credit** each source with the text in `docs/LICENCES.md`.

### 6.3 Overview

| | Task | Field | Data | Weeks | Level |
|---|---|---|---|---|---|
| **T1 ★** | Do real gaps change which imputation wins? | Missing data, air | Open | 6 to 8 | BSc |
| **T2 ★** | Finding the station whose clock is wrong | Data quality, weather | Open | 5 to 6 | BSc |
| **T3 ★** | Can a closed river gauge live on? | Rivers | Open | 6 to 8 | BSc |
| T4 | How many years does a well need? | Groundwater | Open | 6 to 8 | BSc |
| T5 | Learn from the forecast or from the reanalysis? | Air | Open | 8 to 10 | MSc |
| T6 | Repairing heavy rain of ERA5-Land | Weather | Open | 6 to 8 | BSc |
| T7 | Cold hollows that the forecast does not see | Weather | Open | 6 | BSc |
| T8 | Fault or cold pool? Asking the neighbours | Alerts | Open | 8 | MSc |
| T9 | One flood or forty? How counting changes a warning's score | Alerts, rivers | Open, plus our files | 6 | MSc |
| T10 | Do weather stations fall silent in bad weather? | Missing data | Open | 6 | BSc |
| T11 | Holidays: does a calendar help a foundation model? | Energy | Open | 5 to 6 | BSc |
| T12 | Will the price fall below zero tomorrow? | Energy | Open | 6 | BSc |
| T13 | The first wet day after a dry spell | Traffic | Open | 6 | BSc |
| T14 | From what day does a local model beat a ready one? | Mobility | Open | 6 | BSc |
| T15 | Numbers the model never sees | Chat | Open, by design | 8 to 10 | MSc |
| T16 | Storms and calls to 112 | Alerts | **Restricted: permission needed** | 8 | MSc |

★ = start with these. All three use long open archives, need no GPU, and cannot end empty-handed.

### 6.4 The tasks

#### T1 ★ Do real gaps change which imputation wins?

- **Question.** Methods are mostly tested on gaps made at random. Is the ranking the same on gaps shaped as they really are?
- **One contribution.** A ranking of simple methods under random and under real gaps, on Slovenian air data.
- **Data.** Hourly PM10, NO₂ and O₃ from the EEA (`eea_aq`), 2013 to 2025, CC BY 4.0. API.
- **How.** Copy the pattern of real gaps, their length and whether stations fail together, and lay it over complete stretches.
- **Baselines.** Straight line; same hour of the day before; regression on the neighbours. One learnt method: gradient
  boosting.
- **Measure.** Mean absolute error by length of the gap; rank correlation of the methods between the two kinds.
- **Good result.** The order changes: random gaps favour the straight line, real ones the neighbours.
- **Negative result.** The order holds: then random tests are good enough here, which is useful to know.
- **Trap.** If neighbours fail together, the neighbour method has nothing to read. Hide them together, too.
- **First steps.** (1) List the gaps of ten stations and draw their lengths. (2) Find complete stretches of four weeks.
  (3) Lay both kinds of gap over one station and run the straight line.

#### T2 ★ Finding the station whose clock is wrong

- **Question.** Can a time shift of one hour, or summer time taken for UTC, be found from the values alone?
- **One contribution.** A small, tested method, with the smallest shift and the shortest record at which it still works.
- **Data.** Half-hourly temperature and radiation of ARSO's stations (`arso_meteo`, 2015 on) and of GeoSphere Austria,
  CC BY 4.0. API.
- **Why it matters.** It happened to us in three sources (D-140, D-158, D-201).
- **Baseline.** Cross-correlation with the nearest station. Then: with several neighbours; with the sun's highest point.
- **Measure.** Share of planted shifts found, and false alarms, by days of data and by distance.
- **Good result.** Found within two weeks of data with hardly any false alarm.
- **Negative result.** It works for radiation and not for temperature, or not in mountains: a clear limit to report.
- **Trap.** Real weather moves: a front reaches the next station an hour later. Use many days, not one storm.
- **First steps.** (1) Take ten stations and plant a shift of an hour in one. (2) Find it by correlation. (3) Plant a change
  of summer time and look at March and October.

#### T3 ★ Can a closed river gauge live on?

- **Question.** Most gauges of the archive have been closed. How well can the flow at a closed one be told from those still
  open?
- **One contribution.** The error of a "virtual gauge" against the distance along the river and the years of shared record.
- **Data.** Daily discharge of ARSO (`arso_hydro`), from the 1950s to 2024 at many gauges, CC BY 4.0. API.
- **How.** Pretend that an open gauge was closed in 2010; learn from before, test on 2011 to 2024.
- **Baselines.** Flow of the nearest gauge scaled by the mean; then linear regression on the logarithm; then trees.
- **Measure.** Kling-Gupta efficiency, and the error on the highest 5 % of days.
- **Good result.** A rule such as "ten shared years and a gauge on the same river are enough".
- **Negative result.** Small streams cannot be continued: an argument for keeping their gauges.
- **Trap.** Use flow, not level: riverbeds move (D-160). ARSO works out flow from level, so flow has errors of its own.
- **First steps.** (1) Choose 30 gauges with data from 1980 to 2024. (2) Find the best neighbour for each up to 2010.
  (3) Draw truth and scaled neighbour for one of them.

#### T4 How many years does a well need?

- **Question.** From how many years of record on does a model of its own beat "no change" at a well? Does learning from all
  wells shorten this?
- **One contribution.** A learning curve: skill against years of record, own model and shared model.
- **Data.** ARSO's daily groundwater (`arso_hydro`), rain of ARSO, CC BY 4.0. API.
- **Baseline.** No change; linear regression on past levels and rain; then trees.
- **Measure.** R² of the *change* three days ahead.
- **Good result.** A number of years after which more does not help. **Negative result.** The curve keeps rising, or depends
  wholly on the type of aquifer.
- **Trap.** R² of the *level* is near 1 for any model. Do not use rain of the days ahead as if it had been known.
- **First steps.** (1) Take 20 wells with 15 years or more. (2) Fit on 1, 2, 5 and 10 years before the same test years.
  (3) Draw the curve for one well.

#### T5 Learn from the forecast or from the reanalysis?

- **Question.** An air model will be fed forecast weather. Should it learn from the short archive of forecasts or from the
  long reanalysis?
- **One contribution.** A fair comparison of three ways: forecasts only, reanalysis only, first one and then the other.
- **Data.** PM10 (`eea_aq`), ECMWF as issued since January 2023 (`ecmwf_opendata`), ERA5-Land (`copernicus_cds`), all CC BY
  4.0. API and a file from the supervisor.
- **Baseline.** Same hour of the day before; then LightGBM.
- **Measure.** Mean absolute error one to three days ahead, winter apart, *always tested with forecasts as issued*.
- **Good result.** Long reanalysis first, forecasts after, is best. **Negative result.** No difference: the simpler way will
  do.
- **Trap.** Testing with reanalysis is a leak. A forecast named 00 UTC is public some eight hours later (D-088).
- **First steps.** (1) Join one station with the nearest grid point. (2) Compare forecast and reanalysis wind there.
  (3) Fit LightGBM on the reanalysis only.

#### T6 Repairing heavy rain of ERA5-Land

- **Question.** ERA5-Land has 48 % of the stations' rain on days of 100 mm (D-173). Does a simple correction mend it at
  places without a station?
- **One contribution.** How much of the gap on wet days a correction closes, at stations left out.
- **Data.** Daily rain of ARSO (`arso_meteo`) and ERA5-Land (`copernicus_cds`), CC BY 4.0. API. Some years of the archive
  were still being downloaded in December 2026: check what is there.
- **Baseline.** One factor for the country; then quantile mapping by season; then trees with height and position.
- **Measure.** Bias and error on days above 20, 40 and 60 mm.
- **Good result.** Heavy days repaired without spoiling light ones. **Negative result.** The amount is mended but the wrong
  days are wet: then no correction can help floods.
- **Trap.** The day of rain begins at different hours in the two sources. Leave out whole stations, not days.
- **First steps.** (1) Find how the days of both sources are cut. (2) Compare quantiles at five stations. (3) Apply one
  factor and look at the wettest ten days.

#### T7 Cold hollows that the forecast does not see

- **Question.** ECMWF's grid cannot see basins. How much of its error at night is a fixed fault of the place that can be
  learnt?
- **One contribution.** The share of the error that a simple correction removes, by the shape of the land.
- **Data.** ECMWF as issued since January 2023, temperature of ARSO's stations; CC BY 4.0.
- **Baseline.** The forecast as it is; its mean error of the last 30 days; then regression on wind, cloud and height.
- **Measure.** Mean absolute error of the lowest temperature of the night, one to three days ahead.
- **Good result.** Large gains in basins, none on peaks. **Negative result.** A running mean is as good as any model.
- **Trap.** The grid changed in 2024 from 0.4° to 0.25° (D-016): do not learn on one and test on the other unnoticed.
- **First steps.** (1) Choose five basins and five slopes. (2) Draw the error by hour of the day. (3) Remove the mean error of
  the last 30 days.

#### T8 Fault or cold pool? Asking the neighbours

- **Question.** In an inversion a valley station is right although its neighbours on the hills disagree. How often does a
  neighbour rule call such a station faulty?
- **One contribution.** Faults found against true inversions wrongly reported, with and without height in the rule.
- **Data.** Temperature of ARSO's stations, CC BY 4.0. API. Faults are planted: a shift, a drift, a stuck stretch.
- **Baseline.** Difference from the median of the neighbours; then the same against what is usual at that hour; then with
  height.
- **Measure.** Share of faults found at one false alarm per station and year.
- **Good result.** Height removes most false alarms. **Negative result.** Small faults drown in real weather: give the size at
  which that begins.
- **Trap.** Do not tune on the inversions you test on. Real unknown faults sit in the data too: look at the worst cases by
  eye.
- **First steps.** (1) Mark inversion days by Krvavec against Bežigrad (D-189). (2) Run the median rule on one winter.
  (3) Plant a shift of 2 °C and see if it is found.

#### T9 One flood or forty? How counting changes a warning's score

- **Question.** A flood passes the mark at 40 gauges. Is that 40 events or one? How much do hits and false alarms change with
  the way of counting?
- **One contribution.** The same warnings scored by gauge and day, by river, and by flood, with their ranges.
- **Data.** ARSO's daily flow and high-water levels, CC BY 4.0, and our replayed warnings of 2023 and 2024 (D-104). Ask first
  whether the files of the replay were kept; if not, use a simple rule on the flow of the day before.
- **Baseline.** Counting by gauge and day.
- **Measure.** Hit rate, share of false alarms, and the width of the range for each way.
- **Good result.** The range is far wider when floods are counted, so few comparisons of models are safe. **Negative
  result.** The order of models holds in every way of counting.
- **Trap.** Very few floods in two years. That is the point of the paper: say it, do not hide it.
- **First steps.** (1) List all days above the first level. (2) Join neighbours in time and place into floods. (3) Count one
  simple rule in all three ways.

#### T10 Do weather stations fall silent in bad weather?

- **Question.** Is a value more likely to be missing in storm, frost or snow?
- **One contribution.** The odds of a gap by weather, told by the neighbours that still report.
- **Data.** Half-hourly values of ARSO's stations since 2015 (`arso_meteo`), CC BY 4.0. API.
- **Baseline.** The mean rate of gaps of the station and season; then logistic regression on the neighbours' wind, frost and
  snow.
- **Measure.** Odds ratio with a range, drawn by weeks; how well silence is foreseen on later years.
- **Good result.** Clear odds for a cause, such as wet snow. **Negative result.** Gaps are blind to the weather: then random
  gaps are a fair test (see T1).
- **Trap.** **Our own download has holes**: in December 2026 more than a third of the parts since 2015 were not here. A gap in
  our store is not a gap at ARSO. Use only parts marked as complete.
- **First steps.** (1) Get the list of complete parts from the supervisor. (2) Count gaps for ten stations by month.
  (3) Compare wind at the neighbours in gaps and outside.

#### T11 Holidays: does a calendar help a foundation model?

- **Question.** Chronos-2 does not know that tomorrow is a holiday. How much does telling it help, on the day and the day
  after?
- **One contribution.** The error on holidays and on bridge days, with and without the calendar.
- **Data.** Slovenian load from Energy-Charts (`energy_charts`), CC BY 4.0. API. Work out the holidays yourself; school
  holidays have a share-alike licence.
- **Baseline.** Same hour a week ago; the last Sunday in place of a holiday; Chronos-2 alone.
- **Measure.** Mean absolute error in percent on holidays, bridge days and usual days.
- **Good result.** The calendar halves the error on holidays. **Negative result.** The rule "a holiday is a Sunday" is as good
  as the large model.
- **Trap.** Load has two steps, in January 2018 and on 1 September 2025 (D-156), and some faulty hours (D-191). A year has few
  holidays: use many years.
- **First steps.** (1) Draw a holiday beside its usual weekday. (2) Score the two simple rules. (3) Run Chronos-2 with and
  without a holiday column.

#### T12 Will the price fall below zero tomorrow?

- **Question.** Can hours with a price below zero be foreseen a day before the auction, from open data?
- **One contribution.** A calibrated probability for each hour, and which input carries it.
- **Data.** Day-ahead price of Slovenia and three neighbours (`energy_charts`), CC BY 4.0; ECMWF as issued. No price of
  ENTSO-E.
- **Baseline.** How often this hour was below zero in the last 30 days; then logistic regression.
- **Measure.** Brier score and a reliability figure.
- **Good result.** Sun and weekend tell most of it. **Negative result.** The frequency of the last weeks is as good.
- **Trap.** The price of tomorrow is known only after the auction, so are the neighbours' prices. A quarter of an hour is not
  an hour: prices changed on 1 October 2025 (D-156). Do not say that our sun causes it.
- **First steps.** (1) Count hours below zero by year and month. (2) Fix the hour at which the forecast is made. (3) Score the
  baseline.

#### T13 The first wet day after a dry spell

- **Question.** Are there more road accidents on the first rainy day after a dry spell than on other rainy days?
- **One contribution.** One effect with its range, over 17 years and the whole country.
- **Data.** Police accidents by day and administrative unit, 2009 to June 2026 (`police_accidents`), CC BY 4.0; rain of ARSO.
- **Baseline.** The mean by weekday and month; then Poisson or negative binomial regression.
- **Measure.** Ratio of the counts with a 95 % range; the last two years as a check.
- **Good result.** A clear extra on the first day that grows with the dry spell. **Negative result.** No extra beyond rain
  itself, with a range that excludes a large one.
- **Trap.** We do not know how many people drive. Only counts by day are open; no places or persons. Leave out 2020 and 2021
  or treat them apart.
- **First steps.** (1) Make one table of day, unit, count and rain. (2) Define "dry spell" before looking. (3) Compare means by
  weekday.

#### T14 From what day does a local model beat a ready one?

- **Question.** A new bike station has no past. After how many days does a small model of its own beat zero-shot Chronos-2?
- **One contribution.** The day at which the curves cross.
- **Data.** Bikes and docks at 358 stations (`bike_share`), live since 22 December 2026; Licence Ouverte 1.0 and CC0 1.0. API.
  By summer 2027 there is half a year.
- **Baseline.** The last value; same hour of last week; then LightGBM on lags.
- **Measure.** Mean absolute error one and three hours ahead, by days of record; how often "empty" is foreseen.
- **Good result.** A clear crossing, for example after four weeks. **Negative result.** They never cross: the ready model is
  enough.
- **Trap.** A van that brings bikes is not demand. Winter to summer is a change of season, not of the age of a station.
  SiKDD 2025 had a paper on bike rental: cite it.
- **First steps.** (1) Draw a week of three stations. (2) Pretend a station opened on 1 May. (3) Score the two simple rules by
  day.

#### T15 Numbers the model never sees

- **Question.** Does a chat that writes place holders make fewer wrong statements than one that writes numbers itself, and does
  a hidden value ever come out?
- **One contribution.** Errors and leaks for three ways: writes freely; writes and is checked; writes place holders.
- **Data.** Open series only. **A third of them is *called* restricted for the test**, so no real secret is at risk.
  100 questions with known answers, half in Slovenian.
- **Model.** An open model on our own machine. Nothing is sent outside.
- **Baseline.** The free way.
- **Measure.** Share of answers with a wrong number, with a wrong *direction word* ("rose"), and with a hidden value.
- **Good result.** No wrong numbers and no leaks, at a small loss in fluent words. **Negative result.** Direction words still go
  wrong: this is what [Proof-Carrying Claims](https://arxiv.org/abs/2612.18116) warns of.
- **Trap.** A second person must judge the answers without knowing the way. "It is above 50" leaks as well.
- **First steps.** (1) Write 20 questions with their answers. (2) Run the free way. (3) Mark every wrong statement by type.

#### T16 Storms and calls to 112 — restricted data

- **Permission.** Start only when the owner of the 112 data has agreed in writing.
- **Question.** Can tomorrow's number of weather-related interventions in a region be told from the forecast?
- **One contribution.** The gain over season and official warning.
- **Data.** Daily counts by region since 2005 (`sos112`, restricted); ECMWF as issued since 2023 (open).
- **Baseline.** Mean of the month; then negative binomial regression on forecast gust and rain.
- **Measure.** Pinball loss, and the worst 5 % of days.
- **Good result.** Storm days stand out a day ahead. **Negative result.** The official warning tells as much.
- **Trap.** Very few great storms; one of them can make the whole result. Show it with and without the largest.
- **First steps.** (1) Get the permission. (2) Choose the types of intervention before looking. (3) Draw counts against gusts.

### 6.5 What feeds the larger papers

| Larger paper | Tasks |
|---|---|
| P0 The twin | T2, T8, T15 |
| P1 Rain and floods | T6, T9 |
| P2 Groundwater | T4 |
| P3 One model for many fields | T5, T11, T14 |
| P4 Benchmark | T1, T2, T5 |
| P5 Chat | T15 |
| P6 Why sensors fall silent | T1, T10 |

## 7. What to do now, because it cannot be done later

1. **Keep the reasons for gaps for good.** By day they are deleted after 400 days, and a gap not looked up within 14 days never
   gets one. Not urgent before the end of 2027, but easy to forget.
2. **Close a test period.** Declare one period, for example all of 2025 and 2026 for rivers, that nobody may look at until a
   paper's method is fixed.
3. **Keep first versions of values.** The store keeps the newest version only (D-057). For a few sources, keep what was first
   published.
4. **Keep every issued forecast of the contest I1 whole.** Today only the median at seven lead times stays after 90 days
   (D-057).
5. **Ask ARSO**, if it can share it, for hourly flow of 2020 to 2026, above all for August 2023. It would help P1, T9 and I10 more than any model.
6. **For P0: keep a monthly record of operation**: feeds alive, delays, gaps, alerts, hours of work.

## 8. What is still open

1. **Which papers first?** Proposed: P0, P1 and P2.
2. **An abstract for EGU by 12 January 2027?** P1 fits, and so does P0; what we have is enough for an abstract of either.
3. **Who writes**, and who joins from ARSO and other owners of data.
4. **Whom to talk to first** among the owners of data: for P1, P7, P9, T16 and I3.
5. **Should section 7, points 1 to 4 and 6, be done?** Each is small. Points 2 to 4 lose something every day they wait.

## 9. What was not checked

- In 5.2 and 5.3: quality and rank of the venues, most fees, and the length of papers where it says *not read*.
- The pages of Scientific Data, Environmental Modelling & Software, International Journal of Forecasting and ACM e-Energy refuse
  our reader. **Open them by hand**, and every venue marked *not checked*.
- The national twins of C0 beyond the parts read. The [CReDo](https://digitaltwinhub.co.uk/media/increasing-our-climate-resilience-through-connected-digital-twins-ndtps-credo-cop26-webinar/)
  demonstrator of the United Kingdom (floods and linked networks) and Virtual Singapore are known from extracts only [excerpt].
  **Read both before writing P0.**
- The full text of Proof-Carrying Claims, AIFL and KNOU-Flood: about the first third was read word for word, the rest as a
  summary.
- Papers marked [excerpt], and the parts of long papers beyond what [read] says.
- Whether Slovenian gauges are in Caravan MultiMet: the text we read does not say.
- Whether the files of the replays of D-104 and D-173 still exist, and on which machine.
- The number of usable stations and years for each task. The first step of each task does that. The weeks are estimates.
- Percentages under "Ready" are judgement, not measurement.
