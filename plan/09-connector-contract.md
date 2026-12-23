# 09 Connector contract: fifty dialects into one

**Phase 2** (can start any time after plan 02). Independent of the database.

**Suggested model:** Opus for part A–C (the shared framework: time helpers, poller base, chunk planning) and for the three live pollers, where a mistake loses data. Sonnet for migrating the remaining modules one by one against the checklist in part D; each migration is small and test-guarded. Haiku is enough for the mechanical renames of CLI arguments once the alias table exists.

## State (2026-12-21): done

Closed by the owner on 2026-12-21. Everything is merged and runs on sentinel and atena. One item is carried as a follow-up and does not keep the plan open: `arso_meteo`'s retries through `http.fetch` (part D, case 3), to be changed after its archive download has finished.

🟢 done · 🟠 partly done or being worked on · ⚪ open. Decisions taken on the way: `docs/DECISIONS.md` D-029.

| Part | State | Note |
|---|---|---|
| A Shared helpers | 🟢 | `ingest/timeutil.py`, `textutil.py`, `http.py`, `chunks.py`, `meta.py` |
| B Contract | 🟢 | `ingest/contract.py`; the command line is built from `SPEC` (`ingest/cli.py`); `tests/test_contract.py` with a listing of `raw/<source>` from sentinel per source (`tests/fixtures/raw_listing/`, 41 sources, 18,894 names) |
| C Poller base | 🟢 | `ingest/poller.py`, `tests/test_poller.py` |
| C Poller migrations | 🟢 | In code: `plants_live`, `traffic` (NAP counters), `goriva` snapshot, `arso_live`, `nap`, one pull request each. All run on sentinel and atena since 2026-12-20; compared with atena on the evening of the change (below). `arso_hydro recent` stores only new rows (step 13). Not on the base, with reasons in D-029: `sos112 --live`, `radioaktivnost --latest` |
| D Other connectors | 🟢 | 38 connectors, one commit each; with the pollers every connector declares `SPEC`. `inventory` and `provenance` are reports, not connectors, and keep the plain form |
| E Known defects | 🟢 | each its own commit with a test; see below for the one left to the owner |
| F Scheduler from manifests | 🟢 | In code: `jobs/services.py` is built from `SPEC`; `bulk.py`, `covering()`, `COVERED_LANES`, `EXTRA_DOWNLOADS` are deleted. Runs on both machines since 2026-12-20. The same 25 services and 17 queues as before (`tests/fixtures/scheduler_before_plan09.json`) |

**Pull requests, in the order they must be merged** (each is based on the one before): #6 framework and connectors (merged) · #12 `plants_live` (merged) · #9 `traffic` · #10 `goriva` snapshot · #13 `arso_live` · #15 `nap` · #16 the scheduler.

**On the machines** (2026-12-20, times CET). The owner chose to restart the pollers on sentinel one after another on one evening instead of 48 hours apart; atena stays on the old code (commit `98c8cb5`) as the cover and the reference.

| Poller | On the new code since | First poll on it |
|---|---|---|
| `plants_live` | first run after 15:53 | (periodic job, no restart) |
| `goriva` snapshot | 16:10 | (periodic job, no restart) |
| `traffic_nap` | 16:55:49 | 6,212 rows, staged as `_polls/20261220/nap_155549.parquet` |
| `nap` | 16:57:36 | all 15 feeds, the counts of the poll before |
| `arso_live` | 17:00:02 | aq 13,275 values, aq_daily 81, meteo 680, hydro 489 |

Each was restarted with `jobs restart <name>` between two of its polls; after each, `jobs status` was ok and the loader had taken the new poll (nothing waiting, nothing failed). The 48-hour comparisons with atena end on 2026-12-22 at these times.

- `arso_live` has no copy on atena, so its comparison cannot be made as the acceptance check says. Done instead on the day: the last poll of the old code against the first of the new one. Same columns and types, the same series; for the instants both hold, all values equal (aq 12,799 of 12,799, aq_daily 81 of 81). Hydro had 5 series fewer; the raw answer of 17:00 holds no values for them (station 3060 none, 3300 only the water temperature). Whether this replaces the check is the owner's decision.
- Compared on the same evening instead of after 48 hours (owner, 2026-12-20: long tests do not hold up development); see "Compared with atena" below.
- atena updated the same evening (20:04 to 20:20 CET), on the owner's word: `defusedxml` installed, `git pull` to `22c2dfd`, the supervisor reloaded by itself, then `traffic_nap` (20:06:57) and `nap` (20:18:57) restarted, each right after its poll and while sentinel was collecting. `plants_live` took the new code at its run of 20:11. Each made a complete poll at once. Before the pull the new code was loaded on atena from a separate worktree: every connector imports, the same four services, and the listing that sentinel's `pull_backup` asks for works under atena's Python 3.8.
- The second pass and its cases deployed on 2026-12-20, on the owner's word: sentinel pulled at 21:47 CET, `traffic_nap` restarted at 21:56:32 and `nap` at 21:59:21; atena pulled at 22:15, `nap` restarted at 22:19:55 and `traffic_nap` at 22:37:25. Each restart came right after that poller's own poll, one machine after the other, and no poll was missed. The next polls wrote the new series records: 6,208 counter series described on each machine, and `station_id` and `variable` in the records of `nap`.
- The first day table of `traffic` was written on 2026-12-21 at 01:00 CET and looked at: as the acceptance check says. What is still open is `arso_meteo`'s retries (part D, case 3), after its archive download.
- `pull_backup` on sentinel reads both forms from atena (staged polls and whole tables), so the two machines may differ in code for these days.

**What a run does differently now** (all connectors on the contract):

- A chunk that fails is logged as an error and the run goes on; the run ends with a failure only if something failed and nothing was written. Before, most connectors stopped at the first failure.
- A closed chunk with no data gets an empty marker, so it is not asked again (`entsog`, `jao`, `eurostat`, `police_accidents`, `seismic`, `cdse_stats`, `eea_aq`, `copernicus_cds`, `lightning` did not mark all of these).
- A file that still grows is asked again once it is older than a set age, not at every start. The age is below the interval of the scheduled job, so every scheduled run still refreshes; a second run by hand within the hour does nothing without `--force`.
- Files with a moving end date in the name (`nasa_power`, `copernicus_cds` point series, the running window of `gee`) are now named by their start alone. The first run writes the new file, then removes the old one. `copernicus_cds` counts an old file younger than 30 days as current, so nothing is asked again at once; `nasa_power` asks its 44 points once.
- `published --convert` and `atena` skip tables that are on disk; `--force` rebuilds.
- `eurostat --start` is now the common date; the provider's `sinceTimePeriod` is `--since`. No scheduled command used it.
- New metadata carries the fixed fields (`period`, `time_label`, `time_source`, `station_id`, …) next to the old names; a fixed field without a value is left out instead of written as `null`.
- Hourly groundwater of `arso_hydro` is written as `gw_level_rel_surface_cm` (the plan said `gw_depth_cm`; the 2020 crawl of the same pages already uses this name, and the values are negative below the surface). Fuel snapshots are written as `goriva:<pk>:<fuel>:snapshot`. Files on disk keep the old keys.

**Left for the owner**

- `arso_meteo`: a year file written while the year was running is never asked again, so it stays partial (the old code did the same). A fix means more requests to ARSO, so it is not made here.
- Files on sentinel left by older runs and not touched by any code: 10 `ecmwf_opendata/run_*_partial` and `modis_ornl/MOD16A2GF_ljubljana_partial` (each goes when its run is fetched whole), 8 `gee` files of a running window with the last day in the name (each goes at the next run).
- `open_meteo` and `cdse_stats` never ask again for the running year (as before): a rhythm costs quota or processing units and is the owner's choice.
- `radioaktivnost`: the site has no rain for 38 stations since 19 December 2026, about 09:00 UTC (the field is there and empty; seen on 23 December). The daily run brings what the site fills in until 7 January 2027. If it is filled later, fetch 2026 once more by hand: `python -m soca_fm.ingest radioaktivnost --start 2026-01-01 --end 2026-12-31 --force`, about 300 requests, one at a time (the map, and per station its parameters, first date and values).
- NAP duplicates (PLAN.md O-7): decided 2026-12-20, the latest poll wins; in code with `nap`. In the 48-hour comparison of `nap`, sentinel (latest) and atena (first, old code) may differ where the provider changed a value between two polls: check those against the raw copies instead of counting them as faults.
- The acceptance checks below that need the machines: the 48-hour comparisons, `jobs status` after the scheduler is deployed.

## Goal

Every connector declares what it is and how it runs in one form, uses the same helpers for time, retries, chunking, polling and metadata, and the scheduler is driven by those declarations. Behaviour and file names of existing data do not change.

## Read first

- CURRENT_ARCHITECTURE.md §8 (the full list of variants and defects)
- `src/soca_fm/ingest/common.py`, `cli.py`, `bulk.py`
- `src/soca_fm/ingest/nap.py`, `arso_live.py`, `plants_live.py`, `radioaktivnost.py` (`poll_latest`), `sos112.py` (`run_live`)
- `src/soca_fm/jobs/services.py`, `supervisor.py` (`covering`, `lanes`), `dashboard/progress.py`
- `docs/DECISIONS.md` D-002, D-004, D-021, D-023

## Rules of this plan

- **No change to file names, series keys or values of data already on disk**, unless a step says so and names the migration.
- One connector per pull request after the framework lands. Each keeps its tests green and adds the contract test.
- The three "current data only" pollers are migrated last, one at a time, with atena still running the old code as cover; deploy to atena only after sentinel ran the new one for 48 h.
- **Before the first request to a new site, a probe too, read its `robots.txt` and its terms.** A path closed to programs is left out, even if the page opens without a login: a person downloads by hand, or asks the provider. The licence is read for each part of the data, since one API can pass on data of several owners.

## A. Shared helpers

1. `ingest/timeutil.py` (standard library + pandas):
   - `LOCAL = "Europe/Ljubljana"`, `CET = fixed UTC+1`.
   - `local_to_utc(series, ambiguous="NaT"|"first"|"second", nonexistent="shift_forward")`, `cet_to_utc(series)`, `local_day_label(dates)` (local calendar day → 00:00 UTC label, D-004).
   - The default for the repeated autumn hour is `NaT` **with the row kept and flagged** `suspect`, never replaced by the fetch time. Each connector states its choice explicitly in one line; today's twelve implementations are replaced by calls. Where the current behaviour differs from the default, keep the current behaviour by passing the argument, and list the source in a table in D-0xx.
2. `ingest/textutil.py`: one `slug`, one `to_number` (handles `,` decimals, `-`, empty, missing-value codes passed in), one `norm_name`.
3. `ingest/http.py`: `get_session` moves here (re-exported from `common`). Add `fetch(session, url, *, attempts, backoff, retry_on=(…), quota_wait=None)` so the eleven hand-written retry loops become arguments. Fix the redaction regex: redact exact parameter names from a list (`token`, `securityToken`, `apikey`, `api_key`, `key`, `password`, `client_secret`, `sig`, `signature`, …) plus anything matching `(?i)(secret|passw|token)`, not every name containing `key` or `user`.
4. `ingest/chunks.py`:
   ```python
   @dataclass(frozen=True)
   class Chunk: name: str; start: date | None; end: date | None; open: bool   # open = may still change at the provider
   def plan_years(start, end, *, open_last: int = 1) -> list[Chunk]
   def plan_months(start, end, *, open_last: int = 1) -> list[Chunk]
   def todo(source, chunks, *, force=False, refresh_open_after: timedelta) -> list[Chunk]
   ```
   `todo` owns the rule "closed chunk on disk → skip; open chunk → refetch when older than X; empty marker → skip unless open". It replaces the twelve "is this chunk open" variants. Chunk names must not contain a moving end date (today `energy_charts`, `gee`, `nasa_power`, CDS points do): open chunks are named by their start (`…_2026`), and the framework deletes a superseded open file only after the new one is written.
5. `ingest/meta.py`: `SeriesMeta` dataclass with the fixed fields of plan 05 §C (`station_id`, `station_name`, `variable`, `unit`, `period`, `statistic`, `time_label`, `time_source`, `lat`, `lon`, `coord_source`, …) plus `extra: dict`. `write_series_meta` accepts these or dicts; it validates types (numbers for coordinates, a known period spelling) and warns once per source on unknown top-level names. Old records are not rewritten; new writes use the fixed names **in addition to** the old names for one release, then the registry's alias table shrinks.

## B. The contract

6. Each module defines `SPEC`:
   ```python
   SPEC = Connector(
       name="arso_live", domain="meteo", title="…", auth=None, provenance=PROVENANCE,
       products=[
           Product("aq", mode="poll", every=timedelta(minutes=30), critical=True, feed_limit=timedelta(hours=10)),
           Product("meteo", mode="poll", every=timedelta(minutes=30), critical=True, feed_limit=timedelta(minutes=150)),
           Product("archive", mode="backfill"),                # resumable, ends when the plan is complete
           Product("recent", mode="periodic", every=timedelta(days=1)),
       ],
       hosts=("sentinel", "standby"),
   )
   def run(product: str, opts: Options) -> None
   def plan(product: str, opts: Options) -> list[Chunk]         # for backfill and periodic products
   ```
   `mode` is one of `poll` (long-running, state in the process), `periodic` (run and exit), `backfill` (run until `plan` is done), `import` (one-off).
7. `cli.py` builds the command line from `SPEC`: `python -m soca_fm.ingest <name> <product> [--start D] [--end D] [--only a,b] [--force] [--once]`. Old argument spellings remain as hidden aliases (a table per module: `--from-year`→`--start`, `--what`/`--datasets`/`--kinds`→ the product argument or `--only`, `--loop`/`--loop-minutes`→ implied by `mode=poll`) so every command in `services.py`, `bulk.py` and people's fingers keeps working during the migration. Remove the aliases at the end.
8. An import error in a connector is an **error** in `cli.discover` when that connector was asked for, and a logged error (counted by the scheduler) otherwise; never a silent disappearance.
9. `tests/test_contract.py`, parametrised over all connectors: has `SPEC`; `plan()` returns chunks with unique names; names equal what `run` would write (dry-run hook `opts.dry_run` returns the names it would save); metadata written in a dry run validates as `SeriesMeta`; no direct `open(…, "w")` under `raw/` outside `save_*` (AST check with an allow-list).

## C. Poller base

10. `ingest/poller.py`:
    ```python
    class Poller:
        source: str; feeds: dict[str, FeedSpec]       # FeedSpec(every, parse, keep="last", time="feed"|"fetch")
        def fetch(self, feed) -> bytes | None
        def parse(self, feed, payload, fetched_at) -> pd.DataFrame, list[SeriesMeta]
    ```
    The base class owns: the loop and per-feed timing; staging each poll atomically under `_polls/<day>/`; keeping the raw payload where configured; the day merge at the first poll of a new UTC day with **`keep="last"`** by default; persisting last-poll times and metadata hashes to `_polls/state.json` so a restart does not re-poll and re-write everything; writing metadata only when it changed; honouring `SOCA_FM_NO_COMPACT`.
11. `time="fetch"` feeds must set `time_source="fetch"` in metadata and add the column `fetched` (already present in NAP and ARSO). Where a feed has any time of its own, use it.
12. Migrate in this order: `plants_live` (simplest, currently read-append-rewrite), `radioaktivnost --latest`, `sos112 --live`, `traffic --what nap` (gains the day merge it lacks: one file per poll today), `goriva` snapshot, then `arso_live`, then `nap`. For NAP confirm with the owner whether "first wins" was deliberate (PLAN.md O-7) before switching to "last wins".
13. `arso_hydro --mode recent`: store only rows newer than the last stored instant per station (state file), instead of the full 30-day window per run.

## D. Migrating the other connectors (checklist per module)

- [x] `SPEC` with products; `run(product, opts)`; old flags aliased. (All 42; `tests/test_contract.py` checks each and every command the scheduler starts.)
- [x] Chunking through `chunks.plan_*` and `todo`; delete the module's own open-chunk logic and its `progress()` (the dashboard and scheduler use `plan()`). (Two accepted exceptions keep their own loop: `arso_meteo`, `atena`; cases 1 and 2 below.)
- [x] Time conversion through `timeutil`, with the DST choice stated. (No other conversion is left in `ingest/`; the choices that differ from the default are the table in D-029.)
- [x] Retries through `http.fetch`; delete the local loop. (`gee` and `cdse_stats` are accepted exceptions; `arso_meteo`, case 3 below, is a follow-up by the owner's decision of 2026-12-21.)
- [x] Metadata through `SeriesMeta`; units and period filled; coordinates numeric. (`static_layers` has no series: case 6 below.)
- [x] No swallowed exceptions; failed chunks are logged as errors and the run exits non-zero if any chunk failed and nothing was written. (Second pass: through `run_chunks` wherever it runs; `arso_meteo`, `arso_potresi`, `atena` read one by one.)
- [x] Empty answers for closed chunks are marked empty (today `cdse_stats`, `open_meteo`, `sistat`, `eurostat` ask again every run). (Second pass; `ecmwf_opendata` after 7 days, case 8 below.)

**Second pass, 2026-12-20 (evening).** The connectors the first audit named were gone through one by one.

Changed in the second pass:

| Connector | What changed |
|---|---|
| `modis_ornl` | runs through `run_chunks` (three points at a time); a point with a failed request is kept as `_partial` and counted as failed |
| `ecmwf_opendata` | runs through `run_chunks`; a run with failed steps is kept as `_partial` and counted as failed; writes one `SeriesMeta` record per grid point and parameter (it wrote none) |
| `static_layers` | one chunk per file, through `run_chunks`; a file the provider does not have (404) is marked empty instead of being asked at every run |
| `radioaktivnost` | the runner marks the empty years; a station whose first year is not known is skipped without a mark |
| `traffic` | the bicycle files run through `run_chunks`; `pldp` and `bikes` write `SeriesMeta` (old names `site`, `site_name` kept) |
| `nap` | records go through `SeriesMeta`: `station_id` and `variable` join `station` and `param`; a wrong position is left out with a warning and never fails a poll. Takes effect at the next restart of `nap`, whenever that is; none is needed for it |
| `chunks.run_chunks` | `workers=` (several chunks at a time; storing and marking stay in one thread) and the answer `SKIPPED` (not now: nothing stored, nothing marked, no failure) |

Read and found to hold, nothing changed: `arso_potresi` (declared `chunked=False`: one table rebuilt at every run; a failed request ends the run with an error), `arso_meteo` and `atena` (errors are logged and counted, a run in which everything failed ends non-zero, empty closed chunks are marked, metadata goes through `SeriesMeta`).

The eight cases that were left, as the owner decided them on 2026-12-20 (the suggestions as a whole):

| # | Box | Connector | What differs | Decision |
|---|---|---|---|---|
| 1 | Chunking | `arso_meteo` | one request covers several years of a station (a block of chunks), under the ARSO gate; it plans with `Chunk` and `todo` but has its own loop | **accepted**: `run_chunks` fetches one chunk at a time, and more requests to ARSO is what the rules forbid |
| 2 | Chunking | `atena` | an import, not a download: one extract fills many chunks and chunks overlap at their edges | **accepted**: it runs once per archive |
| 3 | Retries | `arso_meteo` | three attempts per block in its own loop | **follow-up** (owner, 2026-12-21: does not keep the plan open): to change after its archive download has finished, tested against the listing first |
| 4 | Retries | `gee` | the Earth Engine client raises its own errors; `http.fetch` does not apply | **accepted** |
| 5 | Retries | `cdse_stats` | one retry with a new token after 401 | **accepted** |
| 6 | Metadata | `static_layers` | files of other formats (borders, elevation), no series | **accepted**: there is nothing to describe |
| 7 | Metadata | `traffic` (product `nap`) | the counters' poller wrote no series records | **done**: each poll describes the counters from the feed (station, road, lane, direction, speed limit; position converted from EPSG:3912). Takes effect at the next restart of `traffic_nap` on each machine |
| 8 | Empty marked | `ecmwf_opendata` | a run that is not in the bucket was never marked, so every run asked the listing for each old missing run since 2023 | **done**: a run still missing after 7 days is marked empty; a newer one is asked again |

- [x] Contract test passes; module's existing tests pass unchanged. (Tests were changed only where they called a function the migration removed, such as `nap.compact`; what they assert is the same.)

## E. Known defects to fix on the way (each its own commit, with a test)

| Defect | Fix |
|---|---|
| Hourly ARSO groundwater labelled m a.s.l. | New variable `gw_depth_cm` for the recent pages; keys of new data change, old files stay; registry maps both (plan 05 pitfall) |
| `entsog` crashes on 29 February | `start = today - relativedelta(years=N)` or day-safe arithmetic |
| `_partial` files left behind (`ecmwf_opendata`, `modis_ornl`) | Delete when the final file is written |
| `sos112.aggregate` mutates module globals | Pass the catalogues as arguments |
| Fuel snapshots share keys with history | New key suffix `:snapshot` for intraday snapshots; registry links them |
| Personal defaults (`atena` host, SUNSEED paths) | Done in plan 02; verify |
| `modis_ornl` still in a bulk profile although the provider refuses | Remove from profiles; keep the module |

## F. Scheduler from manifests

14. `jobs/services.py` builds its list from every connector's `SPEC.products` with mode `poll` or `periodic` plus a small override table (title, `on`, timeouts) and the system services. `bulk.py` profiles, `COVERED_LANES`, `EXTRA_DOWNLOADS` and `covering()` are deleted: backfill products are queued from `SPEC` and their `plan()`.
15. Per-provider concurrency ("lanes") becomes a declared attribute: `Connector(lane="arso")`; the scheduler runs one job per lane at a time. Keep the ARSO gate in `_arso_net.py` as it is.
16. `jobs status` output and `state.json` keys keep their job names, so alert history and the jobs page continue.

## Acceptance checks

- [x] Contract test green for all connectors; CI enforces it for new ones.
- [x] `grep -rn "tz_localize\|Europe/Ljubljana" src/soca_fm/ingest` matches only `timeutil.py`.
- [x] For each migrated poller: sentinel on the new code with atena on the old; what both collected compared (same series, same instants; values equal within the duplicate rule). *A brief check on 2026-12-20 over the first three hours, single polls instead of day files; the 48 hours and the day files are moved to hardening, below.*
- [x] A restart of a poller does not rewrite `series.jsonl` and does not re-poll feeds that are not due. *In tests (`tests/test_poller.py`, `tests/test_nap_poller.py`); seeing it on sentinel is moved to hardening: the restart of 2026-12-20 was the first on the new code, with no state file yet and with new fields in the records.*
- [x] `raw/traffic` gains one day file per day instead of one file per poll; old per-poll files untouched. (Sentinel, 2026-12-21 01:00 CET: `nap_20261220` written at the first poll of the new UTC day, 204,440 rows of 33 polls, 6,208 series, no duplicate of series and time; the 213 per-poll tables of the old code unchanged since before the migration; the loader read the day table, added nothing that the polls had not brought, and marked the 33 staged polls superseded.)
- [x] `jobs status` shows the same set of services before and after step 14. (Sentinel, 2026-12-20 16:43: the 25 of before, plus the four that plans 05 to 07 added.)
- [x] `bulk.py` and `dashboard/progress.py`'s per-module knowledge are gone.

### Compared with atena (2026-12-20, polls from 17:00 to 19:55 CET)

Sentinel on the new code, atena on the old (`98c8cb5`). Read from both machines, nothing written.

| Feed | Polls atena / sentinel | Series atena / sentinel | Instants on both | Equal |
|---|---|---|---|---|
| `nap` weather_dars | 12 / 11 | 945 / 945 | 1,204 | 1,204 |
| `nap` weather_drsi1 | 12 / 11 | 190 / 190 | 1,008 | 1,008 |
| `nap` weather_drsi2 | 12 / 11 | 874 / 874 | 4,670 | 4,670 |
| `nap` wind, traveltimes, truckparking, parking, roadworks, borderdelays, events_tisa | 12 / 11 | the same sets | 1 | 1 |
| `nap` ev, events, fcd | 12 / 11 | sets that change from poll to poll | 0 | – |
| `traffic` counters | 12 / 12 | 6,208 / 6,208 | 1,400 | 1,398 |
| `plants_live` nek | day table / 18 | 14 / 14 | 618 | 618 |
| `plants_live` dem | day table / 18 | 10 / 10 | 0 (stamped with the time of the poll) | – |

- 8,901 instants are on both machines; 8,899 values are equal. The two that differ are one counter (`0861-12`, 16:15 UTC) whose values the provider changed between two polls: the duplicate rule.
- The machines poll some minutes apart, so feeds that stamp each answer anew have no instant in common. For those the distance between a value's time and its poll was compared per feed: the same on both machines within a minute, and the same number of rows per poll. No shift by an hour anywhere.
- `arso_live` has no copy on atena. Its last poll on the old code against its first on the new one is under "On the machines" above (all 12,880 common values equal); its next rounds at 17:30 and 18:00 were complete.
- The `goriva` snapshot runs on sentinel only; its run at 16:10 on the new code ended ok.
- Seen on the way, the same on both machines and so not from this plan: the times of `nap` weather_drsi2 lie 45 to 57 minutes after the poll that read them. It looks like local time marked as UTC by the provider; to be looked at with the registry's rules for time. (Done: D-201.)

### Moved to hardening (owner's decision, 2026-12-20)

This is not production yet and long tests must not hold up development. Not needed to call this plan done; to be taken up in a later hardening phase:

- The comparison over 48 hours and on the day files of both machines, including a day collected whole by the new code. It needs atena to stay on the old code that long.
- A restart of a poller seen on sentinel: `series.jsonl` keeps its modification time and no feed is asked before it is due.

## Pitfalls

- A changed chunk name makes `already_done` false and re-downloads a provider's whole archive. For every module, assert in the contract test that `plan()` names for closed chunks equal the names on disk today (fixture: a listing of `raw/<source>` from sentinel, committed as a text file).
- ARSO: any re-download caused by a naming mistake costs days of rate-limited requests. Migrate `arso_meteo` and `arso_hydro` last among the backfills and dry-run them against the listing first.
- CDS and Open-Meteo quotas: same care.
- The poller state file must be written atomically and tolerate being absent or corrupt (start as today).
- Keep `ingest` importable with the minimal install (requests, pandas, numpy, bs4): no new heavy imports at module top.

## Out of scope

New sources. Changing the bronze layout. Writing to the database from connectors (never; see PLAN.md §2).
