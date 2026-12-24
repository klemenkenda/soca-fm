# 20 Hardening: the long tests and the deliberate faults

**Runs before the system is called production**, as one block, not beside each plan. Depends on the plans whose checks it holds; an item can be done as soon as its own plan is deployed.

**Suggested model:** Sonnet for running the measurements and writing down the numbers. Opus where a test stops or restarts something on the collection machine. The owner present for every deliberate outage.

**This is the backlog of the checks that need days, or people who use the system for days.** What was put off for other reasons is in `PLAN.md` §7a. Both are shown under the graph of the progress page.

**State, 2026-12-24:** begun; about a quarter by our estimate: 4 of the 17 tests of A and B are done (the latency of polls over a day, the reboot, the replay of August 2023, the back-test). No deliberate outage has been made.

## Why this plan exists

Owner's decision, 2026-12-20: this is not production yet, and tests that take a day or a week, or that stop a live service on purpose, must not hold up development. Each plan is therefore closed on a **brief check** (minutes, with numbers written beside the tick), and the long version of the same check is collected here.

What does not belong here: reviews by people, letters, the edge and the host before outside users are admitted. Those are plan 18 part G.

## Rules

- An item is moved here only together with a brief check that passed, or with a note of why none is possible. The brief result stays in the plan it came from; this file links to it.
- Moving an item does not tick it. It is ticked here, with numbers and a date, when the long version has run.
- A deliberate outage needs the owner's yes on the day, a fresh database dump checked to be readable, and a word to the other sessions before it starts. Live collection must not stop (plan 00).
- When a later plan is closed and one of its checks is of this kind, move it here in the same pull request.

## A. Moved here by the owner's decision

From plan 06 (loader), 2026-12-20:

- [x] **Latency of polls over a whole day.** A poll written at T is visible in `series_latest` before T + 60 s; report the 99th percentile of `loaded_at − mtime` of the staged polls in `ingest_file` over 24 hours, leaving out any time the database was stopped on purpose. *Brief check passed: 186 polls over 2.5 hours, 99th percentile about 5 s, longest 5.1 s (plan 06).* **Done, 2026-12-24:** the whole of 23 December (local day), 3,662 polls: 50 % within 2.5 s, 99 % within 5.3 s, longest 275 s; 8 polls took over 60 s, at least 6 of them at one moment at 22:35. No stop was left out.
- [ ] **PostgreSQL stopped for 10 minutes on purpose.** Stop only the database container, cleanly. Pollers keep writing, notices accumulate, everything loads after the restart, no alert except `database` and `loader`. Record: polls of `nap`, `traffic_nap` and `arso_live` during the stop, files in the outbox, alerts raised, the time until the outbox is empty, and that every file of the gap is in the ledger; note what the job `api` does. *Known without it: the test `test_without_the_database_the_notices_wait`, and a real absence of six minutes on 2026-12-20 that the loader came through without an error; the alerts were not recorded.*

From plan 11 (rules and alerts), 2026-12-21:

- [ ] **A value to an open alert in under 2 minutes at the 99th percentile over a week.** First make the engine log the wall-clock time at which an alert opens (`alert` keeps only the time of the data), then compare it with the `mtime` of the file that brought the value, over seven days. *Brief check passed: from its parts, typically under 10 s and at worst about 72 s (plan 11).*
- [ ] **SMS as a channel of notifications** (moved here by the owner, 2026-12-21: no provider now). `rules/notify.py` has the interface and a stub that sends nothing. Needs a provider and a contract, then a test message to the team and the rate limits of D-061 checked for SMS. *Nothing to check briefly: mail and signed webhooks are the channels, both tested (plan 11).*
- [ ] **Database stopped for 10 minutes, seen from the alerts:** the scheduler's own mail still reports a dead feed, and the alerts that were open are still open afterwards. To be done in the same stop as the item of plan 06 above. *Known without it: the scheduler finds and mails its problems without the database; the copy into `alert` is only added (plan 11, step 4).*

From plans 13, 16 and 18, 2026-12-22 (the owner: what needs people to use the system for days does not belong in a plan's checks):

- [ ] **A forecast of every enabled target at 24 scheduled issue times in a row** (plan 13). Reached on 2026-12-27 when none fails. *Brief check passed: three in a row, 2026-12-21 (plan 13).* *(2026-12-24: 13 in a row, from 2026-12-21 08:20 UTC on, none failed.)*
- [ ] **Each dashboard used for a week by a person from its audience** (plan 16); their remarks recorded and the mark "draft" removed or kept. *No brief form without such a person: until then every dashboard says that it is a draft.*
- **Dropped: the daily report on five days in a row** (plan 16). The owner, 2026-12-22: the report is sent on request only, so there is no schedule to test. One was made and delivered on request.
- [ ] **30 days of probe data meet the availability target** (plan 18). *Brief form, in plan 18: the probe runs and its first day is read.*
- [ ] **The old site retired two weeks after the cut-over** (plan 18): a waiting time, not a test.

From the operation, 2026-12-22 (the owner):

- [ ] **The numbers of sources, quantities and forecast models from 16 to 32 bits** (`source.source_id`, `quantity.quantity_id`, `model.model_id`). `smallint` ends at 32,767. On 2026-12-22 the quantities were about three days from it, the sources about ten and the models some two weeks, because every sync and every run spent numbers for nothing.
  - *Columns that refer to them:* `series.source_id` and `quantity_id`, `event.source_id`, `ingest_file.source_id`, `source_grant.source_id`, `forecast_run.model_id`, `forecast_score.model_id`. The observations and the forecast values hold none of the three, so no compressed chunk should be concerned. The largest tables are `event` (1.6 GB with its indexes), `series` (345 MB) and `forecast_score` (167 MB), measured on 2026-12-22.
  - *How:* the migration rewrites these tables and locks them meanwhile. First list them anew with their size, compressed chunks and dependent views, functions and constraints; rehearse on a copy and write down the time; then in a quiet hour with a fresh dump, the owner present.
  - *What stays `smallint`:* flags, quantiles, classes, levels and years. They have few values, and in the observations every byte counts.
  - *Brief form, done: numbers are only spent on what is new (#282); a check warns at 70 % (#297). On 2026-12-22 the highest numbers were 16,653 for quantities, 6,329 for sources and 1,628 for models, with 134, 59 and 10 rows.*

## B. Checks of the same kind in other plans

Found by reading every plan's acceptance checks on 2026-12-20. They are listed here so that they are in one place; **each stays in its own plan until that plan's session or the owner moves it** under the rules above. The plans not yet started (11 to 16, 18, 19) should be written to close on the brief form from the start.

Reboots and deliberate faults:

- [x] **Reboot of sentinel** (plan 01, repeated in plan 04): all services back without a login, time to recovery recorded. *(2026-12-21, by an unplanned reboot: services after 54 s, database after 2 min 37 s; plan 01.)*
- [ ] **Killing the rules engine** (plan 18): the dead-man alert within 5 minutes.
- [ ] **Reboot of the twin's host** (plan 18): everything back within 5 minutes without a login; the outside probe records the gap.

Measurements over days or weeks:

- [ ] **48 hours of each migrated poller beside atena on the old code** (plan 09): day files of both machines compared. Running since 2026-12-20, ends about 2026-12-22 17:00; the pollers must not be restarted before. Brief form for later pollers: one day file compared. *(2026-12-24: the time is over, no result is written down.)*

Measurements that are short but need a quiet or a special moment on the live machine:

- [ ] **API latency during a NAP poll, warm and cold** (plan 08): short by itself; here only if it keeps being pushed back by other work on the machine.
- [x] **Replay of 2023-08-04** for the forecasts (plan 13): done there on 2026-12-21 (D-104).
- [x] **30-day back-test table** and **GPU peak memory over a full cycle** (plan 13): done there on 2026-12-21 (D-082).

## C. What "hardened" adds beyond the items above

To be filled when the block is started, not before:

- A restore of the whole database from the newest dump into a scratch database, with `verify` against the files afterwards and the time it took (plan 04 rehearsed a restore on the nearly empty database; it now holds 300 million rows).
- A full disk on the database's drive, simulated in a scratch setup: what the loader, the scheduler and the alerts do.
- The loader and the pollers through a restart of Docker Desktop and through a Windows update with a reboot.
- A week of `jobs status` with no `late` service and no unexplained alert.
- The cost of sources that write a whole year again at every run (`sos112/archive_<year>`, 267,000 rows an hour) into compressed chunks: time per load, how much of the chunks stays uncompressed between two runs of the compression policy, and whether such a table should be loaded only when its content for old days has changed. On 2026-12-20 one such file stopped the loader's queue for 14 minutes (D-031).
- **What the read-only role of the database may read.** It reads every table that is not in `PRIVATE` (`store/grants.py`). `road_access` (residents behind a single road) and `scenario_result` (saved closures) say much the same as `road_break`, which is private (D-196). Decide for them and look through the rest. Who uses the role: in the repository only the setup and the tests of CI; it is meant for Grafana and analysts, and Grafana is not set up. Whether anybody has its password is to be asked.

## Acceptance checks

- [ ] Every item of A and every item moved from B is ticked with numbers and a date, or dropped in writing by the owner.
- [ ] Every deliberate outage has a line in `docs/CHANGELOG.md` with its start, its end and what was seen.
- [ ] What a test found is fixed or recorded as a decision in `docs/DECISIONS.md`.

## Pitfalls

- Several outage tests in one evening hide each other's effects. One at a time, and wait until the outbox is empty and the alerts are closed before the next.
- A measurement over a day that includes a deployment or a deliberate stop measures the stop. Say which hours were left out.
- The comparison of pollers with atena (plan 09) is itself a long test that forbids restarts; check for such a hold before planning an outage.

## Out of scope

Plan 18 part G (people, letters, edge, host). Load tests with outside users. Security testing by outsiders.
