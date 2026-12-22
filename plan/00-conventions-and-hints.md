# 00 Conventions and implementation hints

Read this before any other plan. It applies to all of them.

Every plan names a **suggested model** under its title. The rule behind the suggestions is in §6.

## 1. Rules that keep the live system safe

1. **Live collection must not stop.** `nap`, `traffic_nap`, `plants_live` and `arso_live` publish only current data; a missed poll is lost for good. Never restart them without need, never restart two machines' pollers at once, and after any change check `jobs status` on both.
2. **Never start a loop by hand** on sentinel or atena. Everything runs under `python -m soca_fm.jobs`; add or change services in `src/soca_fm/jobs/services.py`.
3. **Never switch the branch of the live checkout** (`D:\Users\Klemen\soca-fm`). Try unmerged code from a separate git worktree with `PYTHONPATH=<worktree>\src` and `SOCA_FM_DATA_DIR` pointing at the live data (see DEPLOYMENT.md §3.7). Code that only reads is safe this way; code that writes must write somewhere else until reviewed.
4. **Never modify or delete anything under `data/raw/`.** New layouts are written beside it. Deleting a derived directory (`data/dashboard/series_store` and the like) needs the owner's explicit yes in that session.
5. **ARSO blocks frequent callers.** Do not raise rates in `ingest/_arso_net.py`, do not add ARSO requests outside its gate, do not test against ARSO in a loop.
6. **Several agent sessions share the repository.** Stage files by name (`git add path`), never `git add -A` or `git commit -a`. Pull with `--rebase` before pushing.
7. **The repository is public.** No passwords, tokens, e-mail addresses, personal paths or private host details in code, tests, plans or commit messages. Secrets live only in `configs/secrets.env` on the machines.
8. **Ask before anything irreversible or outward-facing**: dropping tables that hold loaded data, deleting files, sending mail to anyone outside the team, changing firewall rules, opening a port.

## 2. How to work on a plan

1. Read the plan, the files it lists under "Read first", and the decisions it cites in `docs/DECISIONS.md`.
2. Branch from `main` (the trunk since 2026-12-20; both servers run it): `git switch -c plan-NN-short-name`.
3. Do the steps in order. Write the tests the plan names before or with the code.
4. Run `pytest -q` (about a minute, no credentials needed). All green before every commit.
5. Verify on sentinel through a separate worktree. Paste the output of the plan's acceptance checks into the pull request.
6. Add a decision entry (`D-0xx`) to `docs/DECISIONS.md` for every choice the plan left open or that you changed.
7. Update `DEPLOYMENT.md` when the way to operate the system changes.

Access: sentinel is Windows, reached with the Windows OpenSSH client (`ssh klemen@sentinel.ijs.si` from PowerShell; Git Bash's ssh has no key). Remote commands run in `cmd`; send anything with quotes or pipes as `powershell -EncodedCommand <base64 UTF-16>`. atena is Linux (`ssh klemenk@atena.ijs.si`), no root.

## 3. Code conventions

- **Python**: 3.12 on sentinel and in CI. Type hints on public functions. `ruff` for lint and format (configured in plan 02). No new dependency without a line in `pyproject.toml` under the right extra.
- **Layout** (target, built up by the plans):

  ```
  src/soca_fm/
    config.py        settings object (plan 02)
    ingest/          connectors (existing; contract in plan 09)
    jobs/            scheduler (existing)
    store/           database access: engine, queries, loader, lake reader (plans 04–07)
    registry/        importers and matching rules for sources, series, entities (plan 05)
    events/          event importers (plan 10)
    rules/           rule evaluation, alerts, notifications (plan 11)
    infra/           entity importers, graph, hazard layers (plan 12)
    models/          Forecaster implementations (plan 13)
    forecast/        dataset building, runs, scoring (plan 13)
    scenarios/       scenario types and worker (plan 14)
    anomaly/         expected bands and their back-test (plan 21)
    api/             FastAPI application (plan 08)
    dashboard/       the old site; shrinks and is finally removed (plans 03, 08, 15)
  web/               the new front end (plan 15)
  migrations/        Alembic (plan 04)
  deploy/            compose files, Caddyfile, service scripts (plan 18)
  ```
- **Dependency direction**: `ingest` imports nothing from the other packages (it must run on atena with a minimal install). `store` and `registry` import no `api`. `api` holds no business logic: it validates, calls `store` / `rules` / `forecast` / `scenarios` functions and serialises.
- **Naming**: one word per concept. *Alert* (classes `system`, `data`, `hazard`; levels `info`, `warning`, `alarm`). *Series key* = the old string id. *Entity* = a thing with identity and place. Do not introduce synonyms.
- **Time**: every stored instant is UTC with a time zone (`timestamptz`, pandas `datetime64[us, UTC]`). Convert local times only with the helpers of plan 09 (`soca_fm.ingest.timeutil`). Prefer the feed's own time stamp; when only the machine time exists, say so in the metadata (`time_source: "fetch"`).
- **Units**: stored values are in the unit named by the series. Conversions happen once, in the connector, and are written in the semantic table.
- **Numbers of rows**: a generated id is at least `integer`, `bigint` where rows come by the million; never `smallint`. `INSERT … ON CONFLICT` takes a new number even when nothing changes: update what is there and insert only what is missing (`registry/rows.py`).
- **Logging**: module logger, no `print`. `log.error` means "a human should look" (the scheduler counts errors). Expected conditions such as quota waits are `info` or `warning`.
- **Errors**: no bare `except`, no `except Exception: pass`. Catch what you expect; let the rest fail the run so the scheduler sees it.
- **Tests**: no network, no credentials, no dependency on `data/`. Database tests use the fixture of plan 04 (a throw-away schema). Keep recorded provider payloads small and under `tests/fixtures/`.

## 4. Implementation hints learned so far

Environment:
- **Windows file replacement**: `os.replace` fails with `PermissionError` while a reader has the file open. Use the retry helper (`jobs/common.write_json` shows the pattern) for every file another process reads.
- **Processes on Windows** started from an ssh session die with it. Long jobs belong in the scheduler.
- **pandas 3 / pyarrow 26** on sentinel: timestamps default to nanoseconds; casting to microseconds raises when data would be lost (this already broke a series-store build). Floor to microseconds explicitly: `ts.dt.floor("us")`, then cast.
- **Docker Desktop and WSL on sentinel stop when nobody is logged in.** Anything that must survive a reboot runs as a Windows service or under the scheduler until the Linux host exists.
- **atena has no root; its system Python is 3.8.** Since 2026-12-19 the collector there runs on its own Python 3.12 (`.venv312`, installed with `uv`), so `ingest/` and `jobs/` may use Python 3.12 syntax. Still nothing may need root or a system package there.
- **Clocks**: both machines had clock errors on 2026-12-19. Measure before assuming (`w32tm /query /status`, `timedatectl`); never design anything that needs the two clocks to agree to better than a minute.
- **GPU on sentinel** (RTX 2080 Ti, 11 GB): use `fp16`, not `bf16`. The driver spills into main memory silently when the card is full (D-013); watch peak allocation.

Data:
- **Provider time zones are documented per source in `docs/DECISIONS.md`** (D-004, D-020, D-022, D-026). ARSO pages are CET all year. Do not "fix" a time zone without reading the decision.
- **Daily values keep their local-day label** stored as 00:00 UTC (D-004). Do not shift them. The registry records this as `period = '1 day'`, `time_label = 'local_day'`.
- **Quality flags are kept, never used to drop rows at ingest.** Masking happens at read time, from the semantic valid range and the flag vocabulary of plan 05.
- **Forecasts must be stored as issued** (D-005): issue time and valid time both, never overwritten by later runs.
- **Positions marked approximate stay marked** (`coord_source`). Smart-meter and 112 positions are deliberately coarse (D-022, D-025): never refine them.
- **Site merging has rules that took effort** (`dashboard/sensors.py`: ARSO live onto ARSO archive stations, the 500 m merge, DARS and DRSI stations kept apart). Port the rules; do not reinvent them.

Database (plans 04–06):
- Bulk-load with `COPY` into a temporary table, then `INSERT … ON CONFLICT`. Never row-by-row inserts.
- **Backfill before turning on compression.** Writing into compressed TimescaleDB chunks is slow.
- Every loader step must be idempotent: loading the same file twice changes nothing.
- Keep every TimescaleDB-specific statement in migrations marked `-- timescale`, so the schema can fall back to plain partitioning if the extension is unavailable.
- Never build SQL by string formatting with values from a request. Parameters only.

Performance:
- Measure first (`curl -w "%{time_total}"` from sentinel's localhost, as in CURRENT_ARCHITECTURE §5) and write the before and after numbers into the pull request.
- Anything a page needs on every view must be one indexed query or a value kept up to date by the loader, not a computation over raw data.

## 5. Definition of done, for every plan

- [ ] Acceptance checks of the plan pass on sentinel; output is in the pull request.
- [ ] `pytest -q` green; new code has tests; CI green.
- [ ] No secrets or personal paths added (`git diff` read once for this alone).
- [ ] `jobs status` on sentinel and atena shows every service `ok` after deployment.
- [ ] Decisions logged; DEPLOYMENT.md and the plan file updated if reality differed.
- [ ] Old code the plan replaces is deleted in the same or the next pull request, not left beside the new.

## 6. Which model for which work

Each plan names its own suggestion. The rule behind them:

| Model | Use for | Examples in this plan |
|---|---|---|
| **Fable** | Design decisions that are expensive to reverse, research judgement, and reviews where a plausible but wrong answer does harm | Dependency model (12 D), scenario specifications and their validation (14), evaluation and leakage review (13, 19), evaluation of anomaly detection without labels (21), threat model and access-control review (17), schema review (04) |
| **Opus** | Implementation that touches live machines or concurrent, stateful code; migrations of data; anything where a mistake loses data or sends a wrong alert | Operations (01, 18), loader and backfill (06), rules engine (11), live pollers (09 C), entity matching (05), strangler switch of the old pages (08 D) |
| **Sonnet** | Well-specified building with tests to lean on | Migrations and access layer (04), lake (07), API endpoints (08), event importers (10), front-end components (15), dashboards and indicators (16), per-connector migrations (09 D) |
| **Haiku** | Mechanical edits at volume once a table or pattern exists | Argument aliases (09), translations scaffolding, fixture generation |

- When a plan says "review by", give the reviewer the code and the plan, not the author's summary.
- A cheaper model that gets stuck twice on the same step should stop and hand over with what it tried, rather than widen the change.
- Whatever the model: the acceptance checks decide, and the rules in §1 apply.
