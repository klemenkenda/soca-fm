# 06 Loader and backfill: bronze files into the store

**Phase 1.** Depends on 04, 05.

**Suggested model:** Opus. The loader must be exactly-once, crash-safe and must never disturb collection; the backfill moves 400 M rows on a live machine. Sonnet can write the reconciliation report and the tests once the core exists.

## State (2026-12-20)

Parts A to E are deployed on sentinel and the history is loaded. What differs from the text below is in `docs/DECISIONS.md` D-031; how to operate it is in DEPLOYMENT.md §3.8.

- Done in code: notices (A), `store/loader.py` with `load_file`, the service, forecasts (B, C), `backfill` (D 10), the aggregates as migration 0008 (D 14), `store/maintenance.py` for compression and the aggregates' history (D 13, 14), `reconcile` and `verify` (E).
- Done on sentinel on 2026-12-20: the services `loader` and `loader_reconcile` run; the pollers `nap`, `traffic_nap` and `arso_live` write notices; the history of nine sources is in `obs`, 302.9 million rows, no failed file: `arso_meteo` 231.3 M (87 minutes at 44,000 rows a second), `radioaktivnost` 41.2 M, `arso_hydro` 15.4 M, `sos112` 5.8 M, `goriva` 4.6 M, `nap` 1.8 M, `traffic` 1.4 M, `arso_live` 0.1 M, `plants_live` 2,000. `obs` was 26 GB in 517 chunks before compression; the database's disk lost 38 GB of free space to the load.
- Still to do on sentinel: the numbers of the open acceptance checks below (compression is done; the aggregates' history was started on 2026-12-20 in the evening).
- Part F (retiring the old series store) is no longer part of this plan: it happens when the old site is retired (plan 15). With that, every acceptance check of this plan is passed.

## Goal

Every observation in the bronze files of `db`-backed sources is in `obs` exactly once, new files arrive within a minute of being written, and `series_latest` is always current. Then the series store, the inventory scan and the pickles are deleted.

## Read first

- `src/soca_fm/ingest/common.py`: `save_frame`, `record_retrieval`, `ON_WRITE`
- `src/soca_fm/jobs/child.py` (how `ON_WRITE` is used), `jobs/pull_backup.py` (files imported from atena)
- `src/soca_fm/ingest/nap.py` and `arso_live.py`: `_polls/` staging and `compact`
- `src/soca_fm/dashboard/series_store.py` `_normalise` (flag and type handling to port)
- Plan 04 schema; plan 00 §4

## Design

```
connector ── save_frame ──> data/raw/<source>/x.parquet
                 └─ notice ─> data/outbox/<utc>-<host>-<pid>-<n>.json   {"path","source","sha256","rows","kind"}
loader (one process, a scheduler service of kind "loop")
   every 5 s: take notices oldest first ─> load file ─> ingest_file row ─> move notice to outbox/done/<day>/
   every night: reconcile = list bronze files, compare with ingest_file, enqueue what is missing or changed
```

- Connectors never talk to the database. If the loader or the database is down, notices pile up and are processed later.
- Loading a file is one transaction: upsert rows, update `series_latest` and `series.first_ts/last_ts/n_obs`, insert the `ingest_file` row, `NOTIFY obs_loaded` with the affected source. A crash leaves either all or nothing; the notice is removed only after commit.
- Idempotent by `(path, sha256)`: a notice for a file already loaded with the same hash is skipped.

## Steps

### A. Notices

1. In `ingest/common.record_retrieval`, after the provenance line is written and when a `path` and `df` were given (i.e. a tidy table, not a raw payload): write the notice with a temporary name and rename it into `data/outbox/`. Wrap in `try/except OSError` like the provenance write: a notice failure must never fail a download. Standard library only.
2. `mark_empty` writes no notice. `pull_backup` (files imported from atena) writes notices for the files it copies in.
3. On atena set `SOCA_FM_NO_OUTBOX=1` in `scripts/atena/start.sh` (no loader runs there).

### B. Loading one file (`store/loader.py`)

4. `load_file(path, source) -> LoadResult`:
   1. Skip if `series.backend` for this source is `lake` (plan 07 handles those) or the path is not a top-level or `_polls/` table.
   2. Read with pyarrow. Required columns `series_id`, `timestamp`, `value`; optional `quality_flag`. Floor timestamps to microseconds, cast to UTC. Drop rows with null timestamp. Keep null values only if a flag is present.
   3. Forecast-shaped files (`issue_time` column; backend `forecast`) go to `load_forecast_file` (step 9).
   4. Map keys to ids with one query (`SELECT key, series_id FROM series WHERE key = ANY(%s)`); for unknown keys call `registry.series.ensure` and query again.
   5. Map `quality_flag` text to `flag` ids through a per-source table (`provisional`/`Provisional`→1, `suspect`→2, `gap_filled`→3, `invalid`→4, EEA validity codes, JSON-stat status, …); unknown text → 9 and the text is counted in the result for the review tool.
   6. Deduplicate inside the file on `(series_id, ts)` keeping the **last** row in file order.
   7. `COPY` into a temporary table `(series_id int, ts timestamptz, value float8, flag smallint)`; then
      `INSERT INTO obs SELECT … ON CONFLICT (series_id, ts) DO UPDATE SET value = EXCLUDED.value, flag = EXCLUDED.flag WHERE obs.value IS DISTINCT FROM EXCLUDED.value OR obs.flag <> EXCLUDED.flag`.
   8. Update `series_latest` from the temporary table: for each series take its newest row; write only if newer than the stored `ts` (move the old value to `prev_*`). Update `series.first_ts/last_ts`; maintain `n_obs` approximately (add inserted count; the nightly reconcile corrects it).
5. **"Latest wins" is the one rule for duplicates** (PLAN.md O-7). A later file with a different value for the same instant overwrites; bronze keeps both.
6. Day files that replace staged polls: the same rows arrive twice; the conditional `DO UPDATE` makes the second load nearly free. Mark the staged files' `ingest_file` rows `superseded` when the day file is loaded (match by source, feed prefix and day).
7. Batch small notices: take up to 200 notices of the same source per transaction when they are staged polls.

### C. The service

8. `python -m soca_fm.store.loader run`: loop as above; `Service("loader", "soca_fm.store.loader run", 1, kind="loop", critical=True, group="system", feeds={"heartbeat": 10})`. It writes a heartbeat through `ON_WRITE`-style reporting so the scheduler's per-feed staleness applies. Failed files get `status='failed'` with the error, the notice moves to `outbox/failed/`, an error is logged (the scheduler raises the alert) and the loop continues.
9. `load_forecast_file`: group rows by `(model, issue_time)`; upsert `model` and `forecast_run`; `COPY` + upsert into `forecast_value` with `q = -1`. ECMWF keys `ecmwf:<lat>_<lon>:<param>` map to series registered by plan 05 step 20.

### D. Backfill

10. `python -m soca_fm.store.loader backfill --source X [--workers 4]`: lists the source's files oldest first, skips those in `ingest_file`, loads the rest directly (no notices). Prefer day files over `_polls/` when both exist.
11. Order: small live sources first (`arso_live`, `nap`, `traffic`, `plants_live`, `radioaktivnost`, `sos112`, `goriva`), so the new path is useful within the first hour; then `arso_hydro`, `eea_aq`, energy sources, `nib_buoy`, `sunseed`, `sensor_community`; last `arso_meteo` (198 M rows) and the forecast sources.
12. Run the big ones at low priority outside working hours, four workers at most. Expect on the order of 100–300 k rows/s with `COPY`; measure on the first source and extrapolate before starting `arso_meteo`. Watch free space on `D:` (stop under 100 GB).
13. **After** the backfill: `SELECT add_compression_policy('obs', INTERVAL '45 days');` and compress existing chunks oldest first in a loop with a pause (`compress_chunk`). Record size before and after.
14. Continuous aggregates for charts:
    ```sql
    CREATE MATERIALIZED VIEW obs_1h WITH (timescaledb.continuous) AS
      SELECT series_id, time_bucket('1 hour', ts) AS ts, avg(value) AS mean, min(value) AS min, max(value) AS max, count(*) AS n
      FROM obs WHERE flag NOT IN (SELECT flag_id FROM flag WHERE masks) GROUP BY 1, 2 WITH NO DATA;
    ```
    (TimescaleDB does not allow the subquery: materialise the masking flags as a literal list in the view and note it beside the `flag` seed.) Same for `obs_1d`. Policies: refresh the last 3 days every 15 min (`1h`) and the last 30 days every hour (`1d`). Fill history with `refresh_continuous_aggregate` in yearly steps after compression.

### E. Reconcile and verify

15. `loader reconcile` (nightly service): for every `db` source, files on disk vs `ingest_file` → load the missing and the changed (new hash; mark the old row `superseded`). Report counts; more than a handful missing is a warning-level system alert (the notice path is broken).
16. `loader verify --sample 200`: pick random series, read all their rows from bronze with the old reading rules (`drop_duplicates(keep="last")`), compare count, first, last, sum with the database. Must be equal except for rows with null timestamps. This is the gate for deleting old code.

### F. Retire the old machinery

**Not part of this plan any more (owner, 2026-12-20).** The old pages are not moved onto the new API first: the old site is retired as a whole when the new web application (plan 15) replaces it, and its series store goes with it. Steps 17 and 18 are kept here as the list of what to remove then; the session of plan 15 has been told. Until then the old store stays (19.5 GB under `data\dashboard`, and the memory of the old server), which costs disk and memory but no correctness: the database is the store of record.

Only when the old site is retired and the owner has said yes:
17. Remove `dashboard/series_store.py`, `collect.Inventory`, `profile.py` builds, `store_keeper`/`profile_keeper`/`scanner` threads, `filecache.pkl`. Delete `data\dashboard\series_store` (19.5 GB) and the pickles on sentinel.
18. `docs/INVENTORY.md` is generated from the database (`SELECT source, count(*) series, sum(n_obs) …`).

## Acceptance checks

- [x] `verify --sample 200` reports zero differences. *2026-12-20 on sentinel, per source, 200 series each (all where a source has fewer): `arso_meteo` 0 (20.8 M rows compared), `arso_hydro` 0 (1.06 M), `radioaktivnost` 0 (all 122 series, 41.2 M), `sos112` 0 (2.26 M), `goriva` 0, `nap` 0, `traffic` 0, `arso_live` 0, `plants_live` 0 (all 24 series). `plants_live` first showed 24 differences: the check did not read polls written after their day table; fixed, D-031.*
- [x] A poll written at T is visible in `series_latest` before T + 60 s (a brief check; the measurement over a day is moved to hardening, below). *2026-12-20 on sentinel, every staged poll written in the 2.5 hours after the pollers were restarted, 186 files, time from the file's writing to the commit that loaded it: `nap` 143 files, median 2.1 s, 99th percentile 5.0 s; `plants_live` 22, 2.7 s, 5.1 s; `traffic` 11, 2.7 s, 5.0 s; `arso_live` 10, 1.2 s, 4.8 s. The longest was 5.1 s and none came near 60 s, while the backfill, the compression and the aggregates were running beside it.*
- [x] Killing the loader mid-file and restarting loads that file exactly once (test with a fault injected after `COPY`). *`tests/test_loader.py::test_a_crash_in_the_middle_leaves_nothing_and_the_file_is_loaded_once`: a fault after the copy and one after the load each leave no row, no ledger line and the notice in place; the next run loads the file once. Runs in CI against PostgreSQL with TimescaleDB.*
- [x] Loading the same file twice changes zero rows (`rows_loaded = 0` the second time). *`test_one_file_goes_in_whole_and_only_once` (second load: skipped, "loaded before", 0 rows). On sentinel the first nightly reconcile (2026-12-20 19:03) met four files written again with the same content and loaded 0 rows from them.*
- [x] `SELECT pg_size_pretty(hypertable_size('obs'))` recorded before and after compression. *2026-12-20 on sentinel, 302.9 million rows in 517 chunks: 26 GB (27,943,247,872 bytes) before, 2,823 MB (2,960,146,432 bytes) after, 9.4 times smaller; 515 chunks compressed in 17 minutes, the two newest stay open (policy: older than 45 days).*

### Moved to hardening (owner's decision, 2026-12-20)

This is not production yet and long tests must not hold up development. Not needed to call this plan done; they are now items of [plan 20](20-hardening.md), part A:

- Stopping PostgreSQL for 10 min on purpose: pollers keep writing, notices accumulate, everything loads after restart, no alert except `database` and `loader`. What is known without it: the test `test_without_the_database_the_notices_wait`, and on 2026-12-20 the database was away for six minutes while Docker was restarted; collection went on, the loader waited ("the database answers again after 330 s"), loaded what had gathered and reported no error. Which alerts were raised was not recorded.
- The same latency measured over a whole day, with the 99th percentile reported (`loaded_at − mtime` of the staged polls in `ingest_file`, leaving out any time the database was stopped on purpose).

## Pitfalls

- **Compression before backfill** makes the backfill many times slower. Order matters.
- `ON CONFLICT DO UPDATE` on rows that land in already compressed chunks works in current TimescaleDB but is slow; late corrections older than 45 days are rare (EEA re-verification, ARSO archive refresh). If a source rewrites old years often, exclude its chunks from the policy with a longer interval, or decompress, load, recompress in the backfill tool.
- `arso_hydro --mode recent` stores each value about 30 times across files. Load only the newest file per station per day, or accept the cheap no-op upserts; do not load all in parallel workers (lock contention on the same rows).
- pandas 3 gives `datetime64[ns]`; convert through pyarrow with an explicit floor (plan 00 §4).
- The notice directory can hold thousands of files after an outage: list with `os.scandir`, sort by name (names start with a UTC stamp), process in batches.
- Do not `NOTIFY` per row; once per transaction with the source name.
- `n_obs` must not be computed with `count(*)` over `obs` per load.

## Out of scope

Lake sources (07). API (08). Rule evaluation on `NOTIFY` (11).
