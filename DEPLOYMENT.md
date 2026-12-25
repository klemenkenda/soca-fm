# Deployment

Where SOČA-FM runs, how to change it, and what to do when something breaks.

*Checked against the machines on 2026-12-19 (the database, §3.8: 2026-12-20), except e3black (see §5).* This repository is **public**: never put passwords, tokens, the alert address or other people's accounts in this file.

Related: [DATA-CATALOGUE.md](DATA-CATALOGUE.md) (sources, credentials in §10), [docs/DECISIONS.md](docs/DECISIONS.md) (why; D-011, D-013 and D-023 cover infrastructure), [PROPOSAL.md](PROPOSAL.md) §7 (compute plan).

## 1. Overview

| Machine | Role | Login | Code |
|---|---|---|---|
| **sentinel** (`sentinel.ijs.si`) | All downloads, all data, the website | `klemen` | `D:\Users\Klemen\soca-fm` |
| **atena** (`atena.ijs.si`) | Backup poller, way round ARSO blocks, sentinel watchdog | `klemenk` | `~/soca-fm` |
| **e3black** (`e3black.ijs.si`) | Planned: model training | `klemenk` in sentinel's ssh config | nothing deployed |
| **Vega** (`login.vega.izum.si`) | Optional: training that outgrows e3black | ssh alias `vega` | nothing deployed |
| **Laptop** | Writing and testing code | – | see §6 |

```
laptop ── git push ──> GitHub ── git pull ──> sentinel ── https ──> website
                          └────── git pull ──> atena ── missed polls ──> sentinel
```

- Repository: `github.com/klemenkenda/soca-fm`. Both servers run **`main`** (since 2026-12-20).
- Data never goes through git. All data processing happens on sentinel.

## 2. Deploy a change

1. On the laptop: run the tests, commit, then `git pull --rebase` and `git push`.
2. Pull on sentinel:
   ```powershell
   ssh klemen@sentinel.ijs.si "cd /d D:\Users\Klemen\soca-fm && git pull"
   ```
3. Make it take effect:

   | Changed | What to do |
   |---|---|
   | `src/soca_fm/jobs/*.py`, or any `src/soca_fm/ingest/*.py` (the connectors declare what runs) | Nothing: the supervisor reloads itself; jobs keep running |
   | `src/soca_fm/dashboard/` | `jobs restart dashboard` |
   | `web/` | build it, see §3.13; no restart |
   | A source that runs periodically | Nothing: the next run uses the new code |
   | A source that stays running (a product with `mode="poll"`: `nap`, `traffic_nap`, `arso_live`) | `jobs restart <name>`, right after one of its polls, one job at a time |
   | `pyproject.toml` | Install the packages, see §3.6, **before** anything is restarted, on sentinel and on atena. `defusedxml` (since plan 17 part 2) is needed by the connectors that read XML; without it they go on with the standard parser and log a warning at every start |
| `migrations/` | `alembic upgrade head` on sentinel, see §3.8. Never part of a start |
| `src/soca_fm/store/loader.py`, `flags.py` | `jobs restart loader` (a file it was loading is rolled back and loaded again; the notices wait meanwhile) |
| `src/soca_fm/registry/`, `semantics.csv` | Nothing: the job `registry` sees that the rules changed and writes what differs, within 30 minutes (§3.8) |
| `deploy/compose*.yml` | `python -m soca_fm.store.admin compose up -d` (recreates the container; the data stays in its volume) |

4. If the change touches `jobs/` or a source that atena polls, update atena as well (§4).
5. Check `jobs status` and the website.

In this document `jobs …` is short for this, run in `D:\Users\Klemen\soca-fm`:

```powershell
.venv\Scripts\python.exe -X utf8 -m soca_fm.jobs …
```

`scripts\sentinel\restart_dashboard.ps1` pulls and restarts the dashboard in one go.

## 3. sentinel

### 3.1 Machine

- Windows 11 Pro; Xeon W-2145 (8 cores, 16 threads); 256 GB RAM.
- GeForce RTX 2080 Ti, 11 GB. Use `fp16`, not `bf16`. The driver silently spills into main memory when the card is full, which distorts speed measurements (D-013).
- Disk `D:` had about 660 GB free on 2026-12-19.
- Python 3.12 in `.venv`, created with `uv`; torch 2.11 for CUDA 12.8; `chronos-forecasting` 3.0.

### 3.2 Logging in

```powershell
ssh klemen@sentinel.ijs.si
```

- Use the **Windows** OpenSSH client. The key is in the Windows ssh agent, so the `ssh` that comes with Git Bash answers "Permission denied". From Git Bash call `C:/Windows/System32/OpenSSH/ssh.exe` and `scp.exe`.
- Remote commands run in **cmd**, not PowerShell. For anything with pipes or quotes, copy a `.ps1` to `D:\Users\Klemen\soca-fm-scratch\` and run it:
  ```powershell
  ssh klemen@sentinel.ijs.si "pwsh -NoProfile -ExecutionPolicy Bypass -File D:\Users\Klemen\soca-fm-scratch\x.ps1"
  ```
- An `ssh` started inside an ssh session (for example sentinel → atena) can hang waiting for input. Use `ssh -n`. A connector that calls ssh itself and pipes a script into it (`atena`) cannot: started from an ssh session it waits for ever, with nothing in its log. Start it detached (`Invoke-CimMethod -ClassName Win32_Process -MethodName Create`, output to a file under `data\logs`), or let the supervisor run it.
- Programs started from an ssh session end with it. Long jobs belong in the supervisor. For a rare one-off, start it with `Invoke-CimMethod Win32_Process -MethodName Create`.

### 3.3 Folders

| Path in `soca-fm` | Contents |
|---|---|
| `configs\secrets.env` | All credentials; not in git |
| `data\raw\<source>\` | Downloaded series and `series.jsonl` with their metadata |
| `data\provenance\` | When and how each file was fetched |
| `data\outbox\` | Notices for the loader: one small file per table written, until it is loaded (§3.8). `done\<day>\` keeps a week of loaded ones, `failed\` those of files that could not be loaded |
| `data\jobs\` | Supervisor state, history and alerts |
| `data\logs\` | One log per job, plus `supervisor.log` |
| `data\dashboard\` | Map tile cache, TLS certificate (`tls\`), Let's Encrypt account (`acme\`) |
| `data\private\` | Files that must not be published (Sunseed names and meters, EUMETSAT token) |
| `data\lake\<source>\` | The research corpora as sorted Parquet (§3.9); built from `data\raw`, can be built again |
| `data\_cache\` | Scratch and shared state, such as the ARSO request gate; `_cache\duckdb` is the scratch space of the lake builds |

`D:\Users\Klemen\soca-fm-scratch\` is for temporary scripts and samples.

### 3.3.1 Backup

The job `backup` runs once a day under the supervisor (`python -m soca_fm.jobs.backup`) and makes three copies:

| Copy | Where | What | Kept |
|---|---|---|---|
| Mirror | `E:\Backup\soca-fm\data\` (the RAID disk) | All of `data\` except what can be built again (`dashboard\series_store`, `dashboard\tiles`, `lake`, `_cache`) | Latest state. New and changed files are copied; nothing is ever deleted there |
| Weekly | `E:\Backup\soca-fm\weekly\<year>-W<week>\` | What cannot be downloaded again (live feeds, job history, retrieval records) and `data\private` | 8 weeks |
| Off-site | atena, `~/soca-fm-backup/data/` | The same without `data\private` and without keys | Latest state |
| Database | `E:\Backup\soca-fm\db\twin-<date>.dump` | `pg_dump` of the store (§3.8) | 14 days; one a week also on atena (`~/soca-fm-backup/db/`), 4 kept |

`configs\secrets.env` is copied to `E:\Backup\soca-fm\secrets\`, a folder only the account, SYSTEM and administrators can read. It never leaves the machine.

- The target is the setting `SOCA_FM_BACKUP_DIR`. Without it the job fails, and the failure shows as an alert.
- The result of the last run is in `data\jobs\backup_run.json` and in `data\logs\backup.log`.
- Try it without copying: `python -m soca_fm.jobs.backup --dry-run --no-offsite`.

**Restore.** Stop nothing that is collecting. Copy the missing folder back from the mirror, for example `robocopy E:\Backup\soca-fm\data\raw\nap D:\Users\Klemen\soca-fm\data\raw\nap /E /XO` (`/XO` leaves newer files alone). For a file damaged some time ago take it from the right `weekly\` folder. The site notices the restored files at its next scan and rebuilds its own copies. A rehearsal is: copy one source from the mirror to a scratch folder and compare the SHA-256 of its files with the originals.

Still open: a disk in another building. E: is in the same machine as D:, and atena holds only the part that cannot be downloaded again.

### 3.4 Jobs

One supervisor runs every live source, the unfinished one-off downloads and the website. **Never start a loop by hand**: it would run twice and not survive a restart.

| Command | Effect |
|---|---|
| `jobs status` | All jobs, last good run, next run, open problems |
| `jobs restart JOB` | Run or restart now |
| `jobs pause JOB` / `jobs resume JOB` | Stop and continue; the job name `downloads` means all one-off downloads |
| `jobs pause "arso_meteo --dataset monthly"` / `jobs resume …` | The same for a single download, by its command as `jobs status` shows it or by its job name (`dl_…`). It stays stopped, also after a restart and when all downloads are resumed, until it is resumed itself |
| `python -m soca_fm.ingest._arso_calm` | How much ARSO's weather archive is asked for at once, and whether it rests or is stopped |
| `python -m soca_fm.ingest._arso_calm resume` | Lets that archive ask again after ARSO refused it. **Only a person decides this**, after a look at the reason on /ops; no program and no assistant runs it without their word |
| `jobs reload` | Reload the supervisor |
| `jobs test-mail` | Send a test alert |

- **What runs and how often** is declared by each connector in its `SPEC` (`src/soca_fm/ingest/<name>.py`): a product with a `job` is a service, `downloads` are the commands of the download queue. `src/soca_fm/jobs/services.py` builds the list from them and adds the five services of the system (`dashboard`, `pull_backup`, `registry`, `lake`, `backup`). A connector that cannot be imported raises a critical alert.
- **Start:** the Windows task `SOCA-FM supervisor` starts at boot without a login, and checks every 5 minutes. Install or repair it with `scripts\sentinel\install_supervisor.ps1`. The older task `SOCA-FM arso_potresi` is disabled and no longer needed.
- **Tested:** after killing all processes, everything was back in 133 s. After the reboot of 2026-12-21 (not a planned one) all services were started 54 s after Windows, and the database was in use after 2 min 37 s.
- **Alerts** go by e-mail (`mail.ijs.si`, STARTTLS) to `SOCA_FM_ALERT_TO`, and are listed on the application's page Operations.
- **The machine record** (`data\jobs\machine.json`, D-054): every 30 s the supervisor writes, from a thread of its own, the hardware, the use of processor, memory and every fixed disk (C:, D:, E: on sentinel), the processes of its jobs, Python processes of the project it did not start, and the eight processes holding the most memory (that ranking every 5 minutes: on Windows asking every process takes seconds). A point every 5 minutes is kept for a day. It needs `psutil`; without it only the disks are recorded.
- **atena on the same page:** the job `peer_status` asks atena over ssh every 5 minutes (`python -m soca_fm.jobs.machine` there) and keeps the answer in `data\jobs\peer_machine.json`, with the reason when atena does not answer.

### 3.5 Website

- <https://sentinel.ijs.si> is the web application of plan 15 (§3.13). The old pages (data collection, sensors, catalogue, jobs) were removed on 2026-12-20 (D-050).
- It is the supervisor's job `dashboard`: one Python process on ports 80 and 443, both open in the Windows firewall ("SOCA-FM dashboard" rules).
- The certificate is from Let's Encrypt and renews itself when less than 30 days are left. This needs port 80 reachable from the internet. To request it by hand (`--staging` makes a trial run):
  ```powershell
  .venv\Scripts\python.exe -X utf8 -m soca_fm.dashboard.acme_cert --domain sentinel.ijs.si
  ```
- HTTP only redirects to HTTPS, except for certificate challenges and requests from sentinel itself (the supervisor asks `http://127.0.0.1`). Browsers that have visited the site insist on HTTPS for a year, so the certificate must stay valid.
- Besides the application the process answers `/api/v1` and POST `/mcp` (passed on to the API, §3.11), `/tiles/` (the background map, kept in `data\dashboard\tiles`), and two small answers for the machines: `/api/jobs` (how old the supervisor's record is; atena's watchdog reads it) and `/api/alerts` (number of open problems and the worst level; the supervisor asks it of its own site). Any other address under `/api/` is 404. Since D-053 atena asks `/api/v1/ready` first (`supervisor_age_s`, given also with status 503) and `/api/jobs` only when the API does not say it.
- Operators' data (jobs, logs, loader) is behind the login, on the application's page Operations. The token of the old site (`SOCA_FM_OPS_TOKEN`, `SOCA_FM_OPS_NETWORKS`) is read by nothing any more; the two lines may be removed from `configs\secrets.env`.

### 3.6 Install from scratch

Not tested as a whole; put together from how the machine is set up now.

```powershell
cd D:\Users\Klemen
git clone https://github.com/klemenkenda/soca-fm.git
cd soca-fm
uv venv --python 3.12 .venv
uv pip install --python .venv\Scripts\python.exe -e ".[all,dashboard,db,lake,test]"
# only for GPU work:
uv pip install --python .venv\Scripts\python.exe torch --index-url https://download.pytorch.org/whl/cu128
uv pip install --python .venv\Scripts\python.exe chronos-forecasting
mkdir data\logs, configs          # then create configs\secrets.env, see §7
.\scripts\sentinel\install_supervisor.ps1
```

Then the database, §3.8. Also needed: the two firewall rules, an Earth Engine login in `~\.config\earthengine`, and an ssh key accepted by atena. The `.venv` has no `pip`; use `uv pip` as above.

### 3.7 Trying unmerged code

Don't switch the branch of `D:\Users\Klemen\soca-fm`: live jobs run from it. Add a separate worktree and use the main Python and data:

```powershell
git worktree add D:\Users\Klemen\soca-fm-test <branch>
cd D:\Users\Klemen\soca-fm-test
$env:PYTHONPATH = 'D:\Users\Klemen\soca-fm-test\src'
$env:SOCA_FM_DATA_DIR = 'D:\Users\Klemen\soca-fm\data'
D:\Users\Klemen\soca-fm\.venv\Scripts\python.exe -X utf8 -m soca_fm.ingest …
```

This writes to the real data. Credentials are read from the worktree's own `configs\secrets.env`.

### 3.8 Database

PostgreSQL 17 with TimescaleDB and PostGIS, in one Docker container (D-027). Nothing collects through it: when it is down, files are still written and only loading waits.

| | |
|---|---|
| Container | `soca-fm-twin-db-1`, image `timescale/timescaledb-ha:pg17`, restart policy `unless-stopped` |
| Address | `127.0.0.1:5432`, this machine only; not in the firewall |
| Data | Docker volume `soca-fm-twin_pgdata` (inside Docker's disk image, on C:) |
| Databases | `twin` (the store), `twin_test` (the tests make and drop schemas in it) |
| Roles | `twin_owner` (tables, migrations, dump), `twin_app` (reads and writes data), `twin_ro` (reads what is not private); `postgres` is the superuser |
| Settings | `deploy/compose.dev.yml` and `deploy/compose.sentinel.yml`; addresses and passwords in `configs\secrets.env` (§7) |
| Schema | `migrations/`, one Alembic revision per group of tables, plain SQL |

In `D:\Users\Klemen\soca-fm`, with `python` short for `.venv\Scripts\python.exe -X utf8`:

| To | Run |
|---|---|
| See what is there | `python -m soca_fm.store.admin check` |
| Start, stop, recreate the container | `python -m soca_fm.store.admin compose up -d` (also `… compose ps`, `… compose stop`, `… compose logs --tail 50`) |
| Bring the schema up to date | `python -m alembic upgrade head` |
| Open a prompt | `docker exec -it soca-fm-twin-db-1 psql -U postgres -d twin` |
| Run the database tests | set `SOCA_FM_TEST_DATABASE_URL` from `configs\secrets.env`, then `python -m pytest tests/test_schema.py tests/test_store.py tests/test_registry.py tests/test_loader.py` |
| Bring the registry in line with the files | `python -m soca_fm.registry sync` (the job `registry` does this every 30 minutes; `--dry-run` rolls back, `--source X` limits the series, `--force` also writes sources whose file did not change) |
| See what in the registry needs a person | `python -m soca_fm.registry review` |
| See what the loader has done, what waits and what failed | `python -m soca_fm.store.loader status` |
| Load the files of a source that are not in the database | `python -m soca_fm.store.loader backfill --source X` (may be stopped and started again) |
| Compare the database with the files | `python -m soca_fm.store.loader verify --sample 200` (`--source X` for one source) |
| Compare files and ledger now, make the counts exact | `python -m soca_fm.store.loader reconcile` (the job `loader_reconcile` does this every night) |

**The registry** (plan 05, D-030) is the tables `source`, `quantity`, `entity_type`, `entity`, `entity_xref`, `series`. It is filled from the connectors' descriptions, `semantics.csv` and `data\raw\<source>\series.jsonl`, and from nothing else: to change what a series is, change the semantic table or the flat files in `src/soca_fm/registry/` (`overrides.csv` merges or splits stations), not the rows. A row edited by hand is overwritten by the next run unless it is locked (`python -m soca_fm.registry lock KEY`). A run never deletes. The job needs the right to create temporary tables, which `store.admin bootstrap` gives the application role; without it the job fails and says so.

**The loader** (plan 06, D-031) brings the tables under `data\raw` into `obs`. Every table a connector saves leaves a notice in `data\outbox`; the job `loader` takes the notices oldest first, loads each file in one transaction together with its line in the ledger `ingest_file`, and then moves the notice to `outbox\done`. The connectors never touch the database: when it is down, or the loader is, the notices wait and everything is loaded afterwards. A file is known by its path and the SHA-256 of its content, so loading it again changes nothing. The job reports a `heartbeat` while the database answers; ten minutes without one is the critical problem "loader: no new data". Sources of the lake (plan 07) are not loaded.

- **A file that cannot be loaded** (not a table, damaged) is logged as an error, gets a ledger line with `status = 'failed'` and the reason, and its notice goes to `outbox\failed`; the others go on. `loader status` lists the last twenty. The nightly `loader_reconcile` tries such a file again.
- **`loader_reconcile`** (every night) compares the files of every source that is being loaded with the ledger, loads what is missing or has changed, and makes `series.first_ts`, `last_ts` and `n_obs` exact (during the day they may lag by an hour; `series_latest` is always exact). More than ten files that no notice announced make it end with an error: then the notices are being lost, look at `data\logs\loader.log` and at who writes into `data\outbox`.
- **The night looks after a source only once a `backfill` of it has run to the end** (the mark is `source.meta.loader.backfilled`; the registry's run keeps it). The service loads new files of every source from the first day; that alone does not count, so the night never starts a load of 200 million rows by itself. `loader_reconcile` also stops when the data disk has less than 100 GB free. As first deployed on 2026-12-20 it had neither guard, and **`loader_reconcile` is paused on sentinel since then** (`jobs pause loader_reconcile`): resume it once the code with the guards is deployed there.
- **Values of quality flags** are in `src/soca_fm/store/flags.py`. A remark without a rule is stored as `other` and named in the loader's log line ("flags without a rule").

**Moving the history into the database** (plan 06 D, not yet done). Order matters: compression before the backfill would make it many times slower.

```powershell
python -m soca_fm.store.maintenance size
# small live sources first; one command may name several sources
python -m soca_fm.store.loader backfill --source arso_live --source nap --source traffic --source plants_live --source radioaktivnost --source sos112 --source goriva
python -m soca_fm.store.loader verify --sample 200            # must report 0 differences
# then the larger ones, outside working hours; read the rows/s of the log before starting arso_meteo
python -m soca_fm.store.loader backfill --source arso_hydro
python -m soca_fm.store.loader backfill --source arso_meteo --workers 4
# when everything is in and verified, as the owner of the tables:
python -m soca_fm.store.maintenance compress                  # the policy (45 days), then the old chunks one by one
python -m soca_fm.store.maintenance aggregates                # history of obs_1h and obs_1d, a year at a time
python -m soca_fm.store.maintenance size
```

A backfill takes more than an ssh session lives: start it as a one-off job of the scheduler or from the owner's own session, never as a loop by hand. It stops by itself when the data disk has less than 100 GB free (`--min-free-gb`). `--workers` writes one large table through several connections, split by series; with it a crash can leave part of a file loaded without a ledger line, and the next run loads that file again (nothing is counted twice).

**Setting it up from nothing** (done on 2026-12-20):

```powershell
python -m soca_fm.store.admin secrets          # passwords, written to configs\secrets.env, never shown
# add by hand:  SOCA_FM_DB_PROFILE=sentinel
#               SOCA_FM_PG_DUMP=docker exec -e PGPASSWORD -i soca-fm-twin-db-1 pg_dump
python -m soca_fm.store.admin compose up -d    # the container
python -m soca_fm.store.admin bootstrap        # roles, databases, extensions; safe to repeat
python -m alembic upgrade head                 # the schema
python -m soca_fm.store.admin check
```

**After a reboot the database comes back by itself**, seen on 2026-12-21: the account signs in automatically, the screen is locked, Docker Desktop starts with the session and the container with it (`unless-stopped`). It depends on that sign-in: if it fails, the database is down until somebody logs in and Docker Desktop runs. The scheduler asks the database once a minute and opens the critical problem "The database does not answer" after three silent minutes. Starting Docker also starts containers of other projects that open ports to the network; stop those that are not needed.

**Over ssh** `docker pull` fails ("A specified logon session does not exist"): Docker's credential store needs the owner's session. For public images point `DOCKER_CONFIG` at a folder whose `config.json` holds one made-up entry under `auths`, which keeps Docker away from the store; `D:\Users\Klemen\soca-fm-scratch\docker-anon` is such a folder. Starting and stopping containers works without it.

**Backup and restore.** The daily `backup` job writes `E:\Backup\soca-fm\db\twin-<date>.dump` (§3.3.1). The observations can also be loaded again from the files; alerts, scenarios, users and hand-made registry edits cannot. To restore into a new database (rehearsed on 2026-12-20: 2 million rows back in 8 s, identical):

```powershell
$c = 'soca-fm-twin-db-1'
docker exec $c createdb -U postgres -O twin_owner twin_restored
docker exec $c psql -U postgres -d twin_restored -c "CREATE EXTENSION IF NOT EXISTS timescaledb; SELECT timescaledb_pre_restore()"
cmd /c "docker exec -i $c pg_restore -U postgres -d twin_restored < E:\Backup\soca-fm\db\twin-<date>.dump"
docker exec $c psql -U postgres -d twin_restored -c "SELECT timescaledb_post_restore()"
```

Compare a few counts with the original, then either point the three addresses in `configs\secrets.env` at the new database or rename it into place (`ALTER DATABASE … RENAME`, with nothing connected). If the whole container was lost, set it up from nothing first; `bootstrap` gives the roles the passwords of `configs\secrets.env`, which is itself in the backup.

**Single rows back from a dump,** e.g. the 112 rows that migration 0039 deleted. Restore the last dump from before the migration into `twin_restored` as above (14 nights are kept here, one a week for four weeks on the backup machine), then copy the rows by their numbers, which are in the migration:

```powershell
cmd /c "docker exec $c psql -U postgres -d twin_restored -c ""COPY (SELECT * FROM event WHERE event_id IN (<numbers>)) TO STDOUT"" | docker exec -i $c psql -U postgres -d twin -c ""COPY event FROM STDIN"""
```

This works while the table `event` has the same columns in both. Rows that are still in `twin`, such as the two that only lost their place, are refused as doubled; leave them out. Drop `twin_restored` afterwards.

### 3.9 Lake

The large research sources (`copernicus_cds`, `open_meteo`, `cmems`, `published`, `eobs`, `nasa_power`, `eo_sites`, `sistat`, `gee`, `eurostat`, `cdse_stats`, `modis_ornl`: about a billion rows) are not loaded into the database. The job `lake` rewrites each into a few Parquet files sorted by series and time under `data\lake\<source>\` (plan 07, D-032), and `soca_fm.store.read.read_series` reads them through DuckDB. Nothing under `data\raw` is changed.

| To | Run |
|---|---|
| See what is built and what waits | `python -m soca_fm.store.lake status` |
| Build what changed enough (the job does this every 6 hours) | `python -m soca_fm.store.lake build --if-needed` |
| Build a source now, e.g. after a download campaign has finished | `python -m soca_fm.store.lake build --source copernicus_cds --force` |
| After a converter gives a source of the lake new series (e.g. `published`) | first the job `registry`, then `python -m soca_fm.store.lake build --source published --force`, then `python -m soca_fm.store.lake verify --source published`. The values are served at once without it, but the new series have no first and last time and no count until the build: the 6-hourly job builds only when over 10 % of the bytes changed or the build is over 7 days old |
| Check a source against its raw files | `python -m soca_fm.store.lake verify --source eobs` (counts the deduplicated rows of the raw files on its own) |
| Write a data set for the training machines | `python -m soca_fm.store.export --quantities air_temperature --start 2015-01-01 --out D:\somewhere` (`--help` for the rest) |

- **When a source is rebuilt.** Never built; or its files differ from the last build and either more than a tenth of its bytes changed or the build is older than a week. Files that are new since the build are read on top of it at once, so a download in progress costs reads a little and does not rebuild 820 M rows every day.
- **The lake belongs to the registry of this database**: its files hold the numeric ids of `series`. If the registry is ever made anew (another database, a restore into an empty one followed by a fresh `registry sync`), the next run of the job sees that the ids differ and builds everything again. Do not copy `data\lake` to a machine with another database; send an export instead.
- **A build** stages the rows in a DuckDB file under `data\_cache\duckdb` (removed afterwards), at most 16 GB of memory and 4 threads, below normal priority. On sentinel the largest source (820 M rows in 128 files) took 4 minutes and 4.8 GB of memory; all twelve together under 7 minutes; the lake is 4.8 GB. A new version replaces the old one in one step; the old one is deleted 15 minutes later.
- **Settings** (`configs\secrets.env`, all optional): `SOCA_FM_LAKE_DIR`, `SOCA_FM_LAKE_TEMP`, `SOCA_FM_LAKE_MEMORY`, `SOCA_FM_LAKE_READ_MEMORY`, `SOCA_FM_LAKE_THREADS`.
- The lake is not in the backup: it is built from `data\raw`, which is.

### 3.10 Accounts and login

People log in with GitHub, Google or a password of our own, by invitation only (D-033, D-097, plan 17). Logging in works once the API runs behind the public address (§3.11): accounts can be prepared before, nobody can log in until then. An admin manages people and groups in the portal: the menu of the person, *People and groups*. The commands below do the same where nobody can log in yet.

Once per installation:

1. `alembic upgrade head` (revision 0009: identities, invitations, sessions, grants; 0011: the second factor; 0022: passwords and groups).
2. Register an OAuth client at each provider that is wanted (GitHub only for now; Google is off until it has a client). The address to return to is `<SOCA_FM_SITE_URL>/api/v1/auth/callback/google` and `.../github`, exactly. Put the four values into `configs\secrets.env` (§7). A provider without both values is off and its button is not shown.
3. `python -m soca_fm.auth bootstrap-admin --github <user name>`: writes the first admin by GitHub's permanent number for that name. It refuses when an admin exists.

| To | Run |
|---|---|
| Make an account for a named person | `python -m soca_fm.auth user add <login> --name "..." --org "..." [--role viewer]` |
| Give that person the one-time link (7 days, shown once) | `python -m soca_fm.auth invite <login>`; send the link to the person directly. With it they choose a password or link GitHub |
| A forgotten password | a new link, as above; the old password is replaced when the link is used |
| Set a password at the machine itself | `python -m soca_fm.auth passwd <login>`, in a terminal: it asks for the password and does not show it |
| See all accounts, how they log in, when they last did | `python -m soca_fm.auth user list` |
| Change a role, the ceiling for things without a source, the institution, or switch an account off | `python -m soca_fm.auth user set <login> [--role R] [--data-class C] [--org "..."] [--disable]` |
| Let a person download Parquet in the catalogue | their institution is `IJS` (`--org IJS` when made, or `user set <login> --org IJS`); admins may always (D-058) |
| Let a person or an institution see a source that is not public | `python -m soca_fm.auth grant <source> (--user <login> \| --org "...") [--internal]` |
| Take that back | `python -m soca_fm.auth revoke <source> (--user <login> \| --org "...")` |
| A lost phone: let the person set the second factor up again | `python -m soca_fm.auth user set <login> --reset-second-factor` |
| Tell people who are logged in what is new (D-190) | `python -m soca_fm.news add --sl-title "..." --sl "..." --en-title "..." --en "..." --link /dashboards/<name> --kind dashboard\|source\|fix\|feature`: shows the message and how many accounts see it; with `--yes` it is sent. Several at once: `add --file news.json`, all or none. News of a source lead to `/catalogue/sources/<name>` and are seen only by those who may see it |
| See or take back what was sent | `python -m soca_fm.news list`, `python -m soca_fm.news withdraw <number>` |
| Every six months: accounts nobody used for 90 days | `python -m soca_fm.auth review [--days 90]` |
| Once a week: what was unusual (refusals, tokens from new addresses, changes) | `python -m soca_fm.auth digest [--days 7]` |
| Read the audit log | `python -m soca_fm.auth audit [--action login.] [-n 50]`; as an admin also `GET /api/v1/auth/audit`, with `format=csv` for a spreadsheet |
| **Incident: cut all access now** | `python -m soca_fm.auth logout-all` (ends every session, revokes every API token). The whole procedure: `docs/INCIDENT.md` |

- A role says what one may do; a grant says what one may see. A new account sees what the public sees.
- **`operator` and `admin` can set up a second factor** (D-115): an authenticator app on the phone (any that does TOTP), from the page My account, with a QR code. Every login of that person then asks for the six-digit code at `/login/code`. `SOCA_FM_REQUIRE_SECOND_FACTOR=1` makes it a must for both roles, at once and also for sessions that are open. Until the code is given the session is that of an `analyst`. The machine's clock must be right to within half a minute, or codes are refused.
- Switching an account off ends its sessions and stops its tokens at once. The last admin cannot be switched off.
- If the admin's provider account is lost: switch the account off in the database as the owner role (`UPDATE app_user SET enabled = false WHERE role = 'admin'`), then run `bootstrap-admin` again.
- Everything above is written to `audit_log`. The read-only role cannot read accounts, identities, sessions, invitations, tokens or grants.

### 3.11 API

The HTTP interface `/api/v1` (plan 08, D-034; `docs/API.md` for callers). It is the supervisor's job `api`, listening on `127.0.0.1:8001`. Until Caddy stands in front (plan 18), the web site of §3.5 passes `https://<site>/api/v1/...` on to it when `SOCA_FM_API_UPSTREAM=127.0.0.1:8001` is set in `configs\secrets.env`, and says whose request it is; without that setting the site answers 404 there and the API is reachable from the machine itself only.

| To | Run |
|---|---|
| Install what it needs | `uv pip install --python .venv\Scripts\python.exe -e ".[api,db,lake]"` |
| Serve on this machine only | `python -m soca_fm.api --port 8001` (one worker process on Windows, two elsewhere; `--workers N` for another number). `/api/v1/ready` says whether the database answers; its `schema_revision` is null on sentinel, where the API's role may not read it, and a 503 leaves its reason in the job's log. On sentinel the job `api` does this: `jobs restart api` after a change of `src/soca_fm/api/`, `auth/` or `store/queries/` |
| Open or close it to the internet | set or empty `SOCA_FM_API_UPSTREAM` in `configs\secrets.env`, no restart is needed: the site reads the setting when the file changes |
| See that `/mcp` for assistants is on (D-185) | `curl -i -X POST https://<site>/mcp` gives 401; 404 means that the package `mcp` cannot be loaded, and the job's log says why |
| See that it is up, and how far behind the loader is | `curl http://127.0.0.1:8001/api/v1/health`, `.../api/v1/ready` |
| Read the reference | `http://127.0.0.1:8001/api/v1/docs` |
| Regenerate the committed OpenAPI document after a change | `python -m soca_fm.api openapi --write` |
| Measure it against the budgets of plan 08 | `python scripts\api_latency.py http://127.0.0.1:8001` (asks each question cold and warm; exit code 1 when a budget is missed). Run it once more while a NAP poll is being loaded. |
| Try it without real data | `python scripts\api_bench_twin.py make`, then serve with the address `... url` prints as `SOCA_FM_DATABASE_URL`; `... drop` afterwards. It writes only to the test database. |

- It reads `SOCA_FM_DATABASE_URL` (the application role) and nothing else. It listens on `127.0.0.1`; it is not meant to face the network without Caddy, which adds TLS and says whose request it is (`X-Forwarded-For` is believed from `127.0.0.1` only).
- Each worker keeps its own cache of answers (at most 256 MB) and its own count of requests per caller, and holds one extra database connection that listens for the loader's `obs_loaded`.
- One log line per request: method, path template, status, milliseconds, user, bytes. A request of more than a second is a warning.
- Requests per minute per caller are 60 without logging in and 600 with; `SOCA_FM_API_RATE_ANONYMOUS` and `SOCA_FM_API_RATE_AUTHENTICATED` change that (for a measurement, or when somebody floods the site).
- Operators read the scheduler and the loader at `/api/v1/ops/jobs`, `/ops/jobs/<name>/log` and `/ops/ingest`: the role operator when logged in, or a token made with the scope `ops`.

### 3.12 Events

Accidents, interventions, earthquakes, lightning, road events and grid outages as rows of `event` (plan 10, D-036). Deployed on 2026-12-20; the history of all six kinds was read the same day (1.84 million events).

| To | Run |
|---|---|
| Write the event types into the database | `python -m soca_fm.events types` (the first import does it too) |
| Read the history of one kind | `python -m soca_fm.events backfill --kind accidents` (`earthquakes`, `interventions`, `lightning`, `outages`, `road`, `warnings`, or `all`) |
| Read every file of a kind again after a change of its importer | `python -m soca_fm.events backfill --kind road --again` |
| See what is in | `python -m soca_fm.events status` |
| Link old events to their municipality and road (D-073; done on sentinel on 2026-12-21, 04:13-04:22) | `python -m soca_fm.events link` (all sources, about 10 minutes; `--source nap` for one). New events are linked as the loader writes them, so `jobs restart loader` first |

- New files come through the loader: a connector that saves a raw file of events leaves a notice in `data\outbox`, like for a table. A poller writes such notices only after it was restarted with this code; until then the nightly `loader_reconcile` finds the files, for the kinds a backfill has already reached.
- `alembic upgrade head` before the loader gets this code. Without `0010` an event file fails, its notice moves to `outbox\failed` and the scheduler shows an error; after the migration `python -m soca_fm.events backfill --kind …` reads it.
- A **new source of events**: the supervisor starts its job right after the pull, while the loader still runs the old code. The old loader does not know the file; it puts the notice into `outbox\unknown`, and the next start of the loader takes it up. So `jobs restart loader` is part of the steps. A loader from before 2026-12-23 ticked such a notice off: there `python -m soca_fm.events backfill --kind …` reads the files.
- Official warnings (D-094): the job `meteoalarm` asks MeteoAlarm every 10 minutes and keeps a file only when a message came or went, so a quiet day without new files is normal. The job is late after an hour without a good run. While it does not run, warnings that were withdrawn still show until their end.
- 112 interventions, NAP road events, ARSO's earthquake list and ENTSO-E outages are `restricted`: a caller sees them only with a grant on the source (§3.10).
- Reading a file again changes nothing, so every command here may be repeated. `--again` of a polled feed (`road`) reads all its polls in their order, which takes as long as the first time.

### 3.12a Rules and alerts (plan 11)

The rules are the file `src/soca_fm/rules/rules.csv`; the table `rule` is its copy. The job `rules` of the scheduler judges what the loader brought, after every load and at least once a minute, and writes `alert`. It runs with `--quiet`: nobody is told about an alert until notifications exist (plan 11, part C).

| To | Run |
|---|---|
| Write the file into the database (a rule that left the file is switched off, never deleted) | `python -m soca_fm.rules sync` (no restart: every pass reads the table) |
| See what a pass over everything would open, **without keeping anything** | `python -m soca_fm.rules check` (`--now 2026-12-16T12:00` judges as of that time; `--examples 20` prints more) |
| Run the rules of the file over a stretch of the past, **without touching the real tables** | `python -m soca_fm.rules replay --start 2026-12-11 --end 2026-12-20 --out report.md` (`--rules a,b`, `--step 3h`, `--daily-means` for years with daily river values only) |
| See the open alerts per rule | `python -m soca_fm.rules status` |
| Add a recipient of notifications | `python -m soca_fm.rules subscribe --to ADDRESS --team` (`--classes hazard,system`, `--min-level alarm`, `--quantities pm10,dose_rate`, `--lang en`, `--quiet 22:00-07:00`; `--channel webhook --to URL` prints the secret its messages are signed with, once) |
| List them, switch one off | `python -m soca_fm.rules subscriptions`, `python -m soca_fm.rules unsubscribe ID` |
| Say that somebody has seen an alert (its daily reminders stop; it stays open) | `python -m soca_fm.rules ack ID --by NAME --note TEXT` |

- **First deployment:** `python -m soca_fm.rules sync` once, before or after the supervisor has started the job; without rules in the table a pass does nothing. No migration is needed (the tables are of plan 04).
- **Changing `rules.csv`:** replay the change first, read the report, then deploy and `rules sync`. Alerts that are open under a changed rule go on under the new numbers.
- `check` and `replay` read the file, not the table. Both work from a separate worktree (§3.7) with `SOCA_FM_DATABASE_URL` in the environment. A replay takes about a second per pass; a step of 3 hours loses no value for rules on readings (they look 6 hours back).
- **Notifications** (the job `notify`): the engine queues a job for every alert that opens, rises a level or ends; the worker sends it to the subscriptions that want it, one message per change and recipient, at most 10 an hour to one recipient and then one digest, a reminder once a day for an alarm nobody acknowledged. Quiet hours let only alarms through. Recipients' addresses live only in the table `subscription`, never in the repository.
- **Hazard alerts go to subscriptions marked `--team` only**, until `SOCA_FM_RULES_OUTBOUND=1` is set in `configs\secrets.env` (PLAN.md O-5). System and data alerts go to whoever subscribed to them. The scheduler's own problems stand in the alert table as system alerts, but the worker does not mail them: the scheduler does that itself.
- **A change of the engine's code** (`src/soca_fm/rules/`): `jobs restart rules` after the pull; the job reads its code only when it starts. The data rules `spike`, `gap`, `neighbour` and the `threshold_exceedance` events (D-069) need `rules sync` and `jobs restart rules`: `rules sync` also makes the engine's own source `soca_rules`, which its events belong to; without it, or without the event type of plan 10, no event is written and the alerts go on as before.
- **The API of alerts** (D-063) needs nothing on deployment beyond `jobs restart api`, as every change of `src/soca_fm/api/` does: `/api/v1/alerts` (hazards for everybody, system and data alerts for operators), `POST /api/v1/alerts/{id}/ack`, `/api/v1/series/{id}/rules`, `/api/v1/cap/{id}` (CAP 1.2, status Test until `SOCA_FM_RULES_OUTBOUND=1`; its `sender` and links use `SOCA_FM_SITE_URL`).
- **Nothing is told while the job `rules` runs with `--quiet`** (as in `services.py` now): the worker then has nothing to send. To switch telling on, remove `--quiet` from the job `rules` in `services.py` and deploy.
- The job reports a `heartbeat` after every pass; the scheduler warns when there was none for 10 minutes. With the database away the job waits and tries again; the first pass after that judges everything.

### 3.13 Web application (plan 15)

The application under `web/` is the site: the job `dashboard` serves its built files on ports 443 and 80 (D-050). It shows what the API gives the visitor: public data to anybody, the rest after a login.

| To | Do |
|---|---|
| Put a new build into use (after a pull that changed `web/`) | `cd web` and `npm ci` when `package-lock.json` changed; then, in the main folder, `python scripts/web_deploy.py` |
| Serve a new build | nothing: files are read at each request |
| Take a change of `src/soca_fm/dashboard/` into use | `python -m soca_fm.jobs restart dashboard` |

- **Dashboards kept in files** (`web/dashboards/*.json`, D-090): `python -m soca_fm.api.dashboards sync` after a pull that changed one, after `jobs restart api`. It leaves a dashboard that somebody saved in the editor; `--force` overwrites it. A file may name a series by its key; a dashboard whose series is not in the database is left out and named in the output. No migration.
- **A screen in a situation room:** open `/board` and log in; it renews itself. A session ends after 7 days at the latest; a red line at the top then says that somebody has to log in.
- **Do not run `npm run build` on the live folder:** it empties `web/dist` first, so for some seconds the site is broken, and pages that are open lose the files they still load. `scripts/web_deploy.py` checks the types, builds in `web/dist-new`, copies the files and exchanges `index.html` last. If the check or the build fails, the site stays as it was. It deletes assets that no build of the last 14 days had; which files each build had is kept in `web/dist-builds`. `--dry` builds and only says what would change.
- Node 24 is installed on sentinel. `web/dist` is not in git; without a build the site answers 503 "the web application is not built". **Build before the restart** that first brings this code.
- A file of `web/dist` is sent as it is; every other address that is not listed in §3.5 gets the application's page, which reads the address itself.
- Logging in starts in the application, goes to the provider and returns to the page the visitor came from.
- atena does not run the job `dashboard`, so nothing of this exists there.
- Dashboards (D-078) are rows of the table `dashboard`, made in the application under Dashboards by an `analyst` or `admin`; one for everybody only by an `admin`. They are in the database's backup.
- Maps over the whole country (D-081) need the climate averages: `python -m soca_fm.fields.climate`, once. It reads `data/raw/published/files/sloclim_v2` and writes `data/fields/climate.npz`; needs `h5py`. Without the file the map does not offer them. The API sees a new file at once.
- `docs/INVENTORY.md` is written from the database: `python -m soca_fm.registry inventory --out <file>`, then commit it from a working copy that is not the live one.
- Not shown any more: the table "still to download" with rates and limits, the growth chart, slow traffic from NAP's vehicle data. See plan 15, acceptance checks.

### 3.14 Registers (plan 12)

Outlines and official codes of municipalities, administrative units and settlements, from the GURS register of spatial units (D-048). Deployed on 2026-12-20.

| To | Run |
|---|---|
| Download the register (four layers, 19 MB, half a minute) | `python -m soca_fm.ingest gurs_rpe` (by hand: it is not in the scheduler's download queue) |
| Download it anew after GURS changed outlines | `python -m soca_fm.ingest gurs_rpe --force` |
| Write the units into the database | `python -m soca_fm.infra units` (half a minute; a second run changes nothing) |
| See the numbers of the acceptance check | `python -m soca_fm.infra check` |
| Give the stored 112 interventions their municipality | `python -m soca_fm.events backfill --kind interventions --again` |

- Order at the first deployment: `registry sync` (it writes the new entity types and the source `gurs_rpe`), the download, `infra units`, then the interventions again. No migration is needed.
- Run `infra units` after a `--force` download. An entity that the new download no longer has is left as it is and counted as `missing` in the output.

**River network** (D-055; deployed on 2026-12-20): the watercourses of the DRSV hydrography as a graph, and the river gauges on it.

| To | Run |
|---|---|
| Download the lines of the register (170 MB, a few minutes) | `python -m soca_fm.ingest drsv_hidro --layers lines` (by hand; a file is kept under the date the server gives, a version on disk is not fetched again) |
| Write the network, the watercourses and the gauges' relations | `python -m soca_fm.infra rivers` (about two minutes the first time; the file the table holds is skipped, the gauges are placed anew every time) |
| List the gauges that could not be placed | `python -m soca_fm.infra rivers --open` |
| See the gauges below a gauge, in order, with river kilometres | `python -m soca_fm.infra downstream "Radovljica I"` |

- Order at the first deployment: `alembic upgrade head` (revision 0012: the tables `river_edge` and `register_import`), the download, `infra rivers`. The command writes the entity type `watercourse` itself.
- Run `infra rivers` again when the gauges' positions change in the registry (277 gauges carry only their settlement's position until ARSO's map service answers), and after a newer download.
- `river_edge` takes about 290 MB in the database.

**Road network** (D-059; deployed on 2026-12-21): the public roads of the GURS cadastre of public infrastructure as a graph, and the bridges and tunnels on them.

| To | Run |
|---|---|
| Download the cadastre's roads (100 MB, a minute) | `python -m soca_fm.ingest gurs_kgi` (by hand; GURS prepares the file about weekly, a version on disk is not fetched again) |
| Write the network, the bridges and the tunnels | `python -m soca_fm.infra roads` (under a minute; the file the table holds is skipped) |
| The shortest way between two points on the public roads | `python -m soca_fm.infra route 14.506 46.051 15.646 46.558` (longitude, latitude of each) |
| See the numbers of the acceptance checks | `python -m soca_fm.infra check` |

- Order at the first deployment: `alembic upgrade head` (revision 0014: the table `road_edge`), the download, `infra roads`.
- Bridges and tunnels are entities; a later file that lacks one leaves its entity and counts it as `missing`.

**Health and care** (D-064; deployed on 2026-12-21): hospitals, health centres, pharmacies and care homes of RIZDDZ, placed with GURS's register of addresses.

| To | Run |
|---|---|
| Download the register of providers (0.5 MB) | `python -m soca_fm.ingest zzzs_rizddz` (by hand; ZZZS publishes it nightly, a date on disk is not fetched again) |
| Download the register of addresses (110 MB, a minute) | `python -m soca_fm.ingest gurs_rn` (by hand; GURS prepares it about weekly) |
| Write the entities | `python -m soca_fm.infra health` (about 30 s; the pair of files the database holds is skipped) |
| See the numbers of the acceptance checks | `python -m soca_fm.infra check` |

- Needs the municipalities of register B1 (the entities' parents); no migration.
- The entities are `restricted` while the licence of the register's publication is not stated (D-064).

**Fire and police stations** (D-101): of OpenStreetMap, under the ODbL.

- `python -m soca_fm.ingest osm` (5 MB, seconds; by hand, Geofabrik makes the extract nightly), then `python -m soca_fm.infra stations` (seconds). A file that lacks more than a tenth of the places held is refused.
- After it: `infra dependencies`, `infra landslides`, `infra wildfire`, `infra exposure`, because these are critical places.

**Flood zones** (D-067; deployed on sentinel on 2026-12-21, 02:07-02:22, migration 0015): the integral flood hazard map of DRSV in `hazard_zone`, and the critical entities in it.

| To | Run |
|---|---|
| Download the four layers (250 MB) | `python -m soca_fm.ingest drsv_hidro --layers flood_q10,flood_q100,flood_q500,flood_valid` (by hand; a file of a date on disk is not fetched again) |
| Write the zones | `python -m soca_fm.infra floods` (about 8 minutes; `--layers` for some, `--again` to repeat a file) |
| The critical entities in a municipality's flood zones | `python -m soca_fm.infra exposed Celje` (`--scenario Q10`, `Q100` or `Q500`) |
| See the numbers of the acceptance checks | `python -m soca_fm.infra check` |

- Order at the first deployment: `alembic upgrade head` (revision 0015: the table `hazard_zone`), the download, `infra floods`.
- `hazard_zone` takes about 700 MB in the database (430 thousand pieces); `--again` leaves the old rows to vacuum.
- `python -m soca_fm.ingest drsv_hidro` without `--layers` now fetches the flood layers too.

**Population** (D-075; deployed on sentinel on 2026-12-21, 04:23): Census 2021 grid of 1 km in `pop_grid`.

- To deploy: pull, `alembic upgrade head` (0017), `python -m soca_fm.ingest census_grid` (reads 566 MB, keeps 1.3 MB), `python -m soca_fm.infra population` (seconds).
- `python -m soca_fm.infra check` compares the sums with SURS.

**Power, gas, wastewater, airports** (D-077; deployed on sentinel on 2026-12-21, 04:45): entities from the GURS cadastre of public infrastructure.

- To deploy: pull, `python -m soca_fm.ingest gurs_kgi --layers power,gas,sewage,airports` (430 MB), `python -m soca_fm.infra utilities` (about a minute). No migration. A layer whose file is imported already is skipped; `--again` repeats it, `--layers power` takes one.
- `python -m soca_fm.infra check` counts them, with the kilometres of lines by voltage.
- `python -m soca_fm.ingest gurs_kgi` without `--layers` now fetches these layers too.

**Buildings and exposure** (D-080; deployed on sentinel on 2026-12-21, 05:04): the table `building` (1.17 million rows, about 250 MB) and `exposure_static`, the sums per municipality behind `GET /api/v1/exposure`.

- To deploy: pull, `alembic upgrade head` (0019), `python -m soca_fm.ingest gurs_kn` (reads 694 MB into a temporary file, keeps about 100 MB without the owners' tables), `python -m soca_fm.infra buildings` (2 minutes), `python -m soca_fm.infra exposure` (2-3 minutes), `python -m soca_fm.jobs restart api`.
- After an import of flood zones, buildings, the population grid or critical entities: `infra exposure` again. After a new population grid: `infra buildings --again` first.
- **Never store GURS's building archive as published**: it names the owners. Always fetch it with the connector.

**Landslides and catchments** (D-083; deployed on sentinel on 2026-12-21, 05:32): the grade of the 1:25,000 landslide map at every building and critical entity (`hazard_at`), and the hydrographic areas as entities of type `catchment`.

- To deploy: pull, `alembic upgrade head` (0020), `python -m soca_fm.ingest drsv_hidro --layers landslide,catchments_1,catchments_2,catchments_3,catchments_4` (63 MB), `python -m soca_fm.infra catchments` (seconds), `python -m soca_fm.infra landslides` (a minute), `python -m soca_fm.infra exposure` (3 minutes), `python -m soca_fm.jobs restart api`.
- After an import of buildings or critical entities: `infra landslides`, then `infra exposure`.

**Events counted per day** (D-084; deployed on sentinel on 2026-12-21, 05:43): the job `event_counts` (`python -m soca_fm.events counts`, once a day) writes `events:<type>:SI:per_day` and `events:<type>:obcina:<number>:per_day`.

- To deploy: pull. The supervisor reloads itself and starts the job at once; the first run took 6 minutes (13.5 million values). The table `obs` grew by 1.2 GB until the compression job packed the new rows.
- Later runs write only what changed (about 20 seconds). A new gap in a source goes into `GAPS` in `src/soca_fm/events/counts.py`.

**Reservoirs and dams** (D-085; deployed on sentinel on 2026-12-21, 05:51): entities of type `reservoir` and `dam` from the state water cadastre; and the registry gives ELES's flow series to the power line they are measured on.

- To deploy: pull, `python -m soca_fm.ingest drsv_hidro --layers areas,area_objects` (48 MB), `python -m soca_fm.infra reservoirs` (seconds), `python -m soca_fm.infra landslides` and `python -m soca_fm.infra exposure` (dams are critical entities), `python -m soca_fm.jobs restart api`. The job `registry` links the series by itself within half an hour.

**Wildfire and outages** (D-086; deployed on sentinel on 2026-12-21, 06:27): the fire risk of the forest within 100 m of every building and critical entity (`hazard_at`), and ENTSO-E's outages linked to their plant or line.

- To deploy: pull, `python -m soca_fm.ingest zgs --layers fire_risk` (90 MB), `python -m soca_fm.infra wildfire` (2 minutes), `python -m soca_fm.infra eic`, `python -m soca_fm.events backfill --kind outages --again` (names), `python -m soca_fm.events link --source entsoe`, `python -m soca_fm.infra exposure`, `python -m soca_fm.jobs restart api`.
- After an import of buildings or critical entities: `infra landslides`, `infra wildfire`, then `infra exposure`. A new unit or line in Slovenia: a row in `src/soca_fm/events/eic.csv`.

**Dependencies** (D-091; deployed on sentinel on 2026-12-21, 14:48): assumed supply areas of the substations, places with a single road in (corrected at 16:55, D-096), and the cascade over them (docs/DEPENDENCY-MODEL.md). Everything is of class `internal`. Comes with the substations of D-089.

- To deploy: pull, `alembic upgrade head` (0021), `python -m soca_fm.infra utilities --layers power --again` (114 substations), `python -m soca_fm.infra dependencies` (3 minutes), then `infra landslides`, `infra wildfire`, `infra exposure` (new critical entities), `python -m soca_fm.jobs restart api`.
- After an import of roads, utilities, buildings or health: `infra dependencies` again. It rebuilds the links; the areas and roads keep their entities.
- To ask: `python -m soca_fm.infra cascade ID [ID ...] --hours 24` prints both answers, without and with the assumed links.

**Vector tiles** (D-071; deployed on sentinel on 2026-12-21, 02:36): `GET /api/v1/tiles/{layer}/{z}/{x}/{y}.mvt` with the layers `roads`, `rivers`, `entities`, `floods` and `events`.

- To deploy: pull, `python -m soca_fm.jobs restart api`. No migration.
- `python -m soca_fm.infra check` measures the tiles of zoom 7 (acceptance check 7); it takes a few seconds.
### 3.15 Forecasts (plan 13)

The target groups are the file `src/soca_fm/forecast/targets.yaml`; a model is a file in `src/soca_fm/models/`. The job `forecast` runs it since 2026-12-21 (the owner's go): power, rivers, air and sea every six hours, at 02:20, 08:20, 14:20 and 20:20 UTC (D-092: soon after ECMWF's runs are in the store), persistence, seasonal naive and Chronos-2 (D-082). Migration 0013 (`forecast_score`) is applied on sentinel since 2026-12-21, with the road network's 0014; the table stays empty until a run or `forecast score` is started.

| To | Run |
|---|---|
| See the groups and how many series each selects now | `python -m soca_fm.forecast targets` |
| Forecast a group for its newest issue time **without storing anything** | `python -m soca_fm.forecast run --group power --dry` |
| Forecast and store (once per model and issue time; a second run changes nothing) | `python -m soca_fm.forecast run --group power`, or `--due` for every enabled group |
| See what the service would ask the queue for now (nothing is queued) | `python -m soca_fm.forecast due` |
| The service of the queue `forecast`: asks for what is due, does it, sleeps a minute | `python -m soca_fm.forecast worker` (`--once`: one pass); it is the supervisor's job `forecast`. After a change of `src/soca_fm/forecast/`, `src/soca_fm/models/` or `targets.yaml`: `jobs restart forecast` |
| See how many rows the retention would delete from old runs, deleting nothing | `python -m soca_fm.forecast thin --dry` (without `--dry` it thins; the service asks for it once a day) |
| Score the stored forecasts of the last days against what happened | `python -m soca_fm.forecast score` (`--days 10`; needs migration 0013) |
| Keep the scores of a back-test (never its forecasts) so that the pages show how the model did on history | add `--keep-scores` to `backtest`: rows of `forecast_score` with origin `backtest` (migration 0016) |
| Forecast past issue times and score them, **into files only** | `python -m soca_fm.forecast backtest --group rivers --start 2026-12-02 --end 2026-12-16 --every 6h` (`--out <folder>`; default `data\forecast\backtest\<group>\<period>`) |
| See what a perfect weather forecast would be worth to a model that reads weather (**never** a forecast: labelled `oracle`, cannot be stored or kept) | add `--oracle` to `backtest`, with the same period and `--every` as the back-test it is compared with |

- Needs the extras `db` and `forecast` (PyYAML, pyarrow); both libraries are in sentinel's environment already.
- **Chronos-2** needs the extra `tsfm` (`torch`, `chronos-forecasting`; in sentinel's environment since D-013) and its weights in the user's Hugging Face cache, where they are; it runs on the GPU in half precision, 0.8 GB at most. If it fails the other models of the run are stored and `data\logs\forecast.log` has the error. **ETS** needs the extra `models` (`statsmodels`, installed on sentinel 2026-12-21 with `uv pip install`, which added seven packages and changed none). Do not install `statsforecast` there: it takes pandas back to 2.
- **Rivers** (`runoff: true` in `targets.yaml`, D-102): `chronos2_runoff` reads two years of ECMWF's runs from `forecast_value`, simulates snow and flow of 151 catchments and adds the gauges upstream. The catchments and their parameters are in `src/soca_fm/forecast/runoff.json`. To fit them again (new gauges, a new register of waters, newer years), on a machine with the database, the lake and a GPU: `python -m soca_fm.forecast.runoff_fit --out runoff.json` (reads only, a few minutes), then a pull request with the file and a back-test. What a run used is in `forecast_run.inputs.groups.rivers.runoff` (newest ECMWF run, steps without one, snow in mm per gauge).
- **The net for floods** (`river_mix`, D-104, the river forecast that is shown): `chronos2_runoff` moved towards a small net whose weights are in `src/soca_fm/forecast/river_net.npz`. It runs without a GPU. After every new `runoff.json`, and when a new year of ARSO's daily archive has been loaded (then raise the last day in `river_net_fit.py` too): `python -m soca_fm.forecast.river_net_fit --out river_net.npz` (reads only; a minute with a GPU), then a pull request with the file. To test a change, fit one with `--until 2018-12-31` and look at the years after. What it moved is in `forecast_run.inputs.groups.rivers.model` (`net`, `net_flow`, `net_level`).
- **Groundwater** (`wells: true` in `targets.yaml`, D-121): `groundwater_mix` reads the rain of ARSO's stations and ECMWF's runs since the end of the archive, runs a snow and soil balance at 127 wells and evaluates three models with numpy (some seconds, no GPU). The weights are **not in the repository**: `data\forecast\groundwater_mix.npz`. Without the file only the two baselines are stored and `data\logs\forecast.log` says so. To fit again, once a year when ARSO's daily archive of the past year is loaded: `scripts/groundwater/README.md`. What a run read is in `forecast_run.inputs.groups.groundwater.wells` (newest ECMWF run, stations with rain on the last day, days without stations). It needs the day's readings by 08:20 UTC, so `arso_wells` asks the pages between 06:40 and 08:10 UTC.
- **Weather inputs** (`covariates` of a group in `targets.yaml`, D-088): the runs of ECMWF that the job `ecmwf_opendata` loads into `forecast_value`, at each target's nearest grid point. They are read only when a model of the run reads them (`chronos2_nwp`, which runs for air). A live run reads the runs the store holds; a back-test, and a run made late, only those named at least `publication_lag.ecmwf_opendata` (9 h) before the issue time. If the weather cannot be read, the models that need none are stored and the one that does is reported as failed. Each run keeps what it read in `forecast_run.inputs.groups.<group>.covariates` (the newest run, the farthest grid point, the share missing).
- **Band factors** (`calibration` of a group in `targets.yaml`, D-082): every back-test prints `band_factor`, by what each model's band would have had to be multiplied to hold 80 %. Take them from one period, write them into the file, and judge them by a back-test of a later period before they go live.
- `backtest`, `targets` and `run --dry` only read the database, so they may be run from a separate worktree (§3.7, with `SOCA_FM_DATABASE_URL` in the environment and `--out` outside `data`). A back-test of rivers over two weeks, every six hours, took 3.5 minutes; of power over 53 days, 11 seconds.
- **The queue** (D-057): for every enabled group whose issue time has come the service puts one job `run` into the queue `forecast` (key `forecast:run:<group>:<issue time>`), and from 02:00 UTC one job `score` a day, which scores the last ten issue days again, and one job `thin`. A job is done in one transaction. One that fails is tried again by the queue (three attempts, 30 s and 60 s apart); the schedule never asks twice for the same issue time, so a run that failed for good is made by hand with `run --group G --issue T`. What was asked and what came of it: `SELECT kind, payload, status, attempts, error, result FROM job WHERE queue = 'forecast' ORDER BY job_id DESC`.
- **What a page shows** (`GET /api/v1/series/{id}/forecast`, the section Forecast of a series' page): the newest run of one model, the one its group names as `shown` in `targets.yaml`, with the band from the 10th to the 90th percentile; below it that model's evaluation on the series by lead time, history (origin `backtest`) and issued forecasts (origin `live`) apart. After a change of `targets.yaml`: `jobs restart forecast` and `jobs restart api`.
- **A group that does worse than naive** over the last 30 days of live scores (at least seven days of them) opens no forecast warnings, its open ones end, and the page Operations marks it with the reason `worse` (D-124). Nothing is to be done to switch it on again: it follows the scores.
- **What is kept** (the owner, 2026-12-21, D-057; `retention` in `targets.yaml`): a run stays whole for 90 days. After that only its median at the lead times 1, 3, 6, 12, 24, 48 and 72 h stays, for good, and the run says so in `forecast_run.inputs.thinned`. Nothing else ever changes or deletes a stored forecast (D-005), and a thinned run is not scored again: its rows in `forecast_score` stay. Providers' forecasts and scenario runs are not thinned.
- A run made for an issue time older than one period of the group's schedule knows only what had been published by then (the publication lags of `targets.yaml`), and says so in `forecast_run.inputs`.

### 3.16 Scenarios (plan 14)

What-if runs (D-098). The API puts a run into the queue `scenario`, the supervisor's job `scenarios` computes it.

| To | Run |
|---|---|
| The service: looks into the queue every two seconds | `python -m soca_fm.scenarios worker` (`--once`: one pass). After a change of `src/soca_fm/scenarios/`: `jobs restart scenarios` and `jobs restart api` |

- A run that stays `queued` means that the job `scenarios` does not run. A run that failed says why in `scenario_run.error`; `data\logs\scenarios.log` has the trace. It is not tried again by itself: ask for a new run.
- A run whose worker was stopped is taken up again at the next start, three starts at most.
- The numbers follow the registers: after an import of zones, buildings or facilities (§3.14) old runs keep their results and name the files they were made from; new runs see the new ones.

### 3.17 Assistant for problems (D-203)

Job `assist` (`python -m soca_fm.assist worker`). Without the settings it only collects past cases. To turn it on, in `configs\secrets.env`:

| Setting | |
|---|---|
| `SOCA_FM_OPENROUTER_KEY` | a key of openrouter.ai made only for this, with a limit of its own; put there by its owner |
| `SOCA_FM_ASSIST_MODEL` | the name in OpenRouter's list (`maker/model`), one that has "ZDR" and structured outputs; no `:online` or other suffix |
| `SOCA_FM_ASSIST_ON` | `1` |
| `SOCA_FM_ASSIST_DAY_USD`, `SOCA_FM_ASSIST_MONTH_USD` | limits; default 0.5 and 5 |
| `SOCA_FM_ASSIST_REPLAY` | `0`: it is not tried on past cases by itself |

In the account at OpenRouter: "ZDR only" on, logging of prompts and use by OpenRouter off. Then `jobs restart assist` and `jobs restart api`. `python -m soca_fm.assist key` shows the limit and use of the key and sends nothing of ours. `python -m soca_fm.assist measure` counts how often the simple rule was right, without a model; `compare --models ... --most-usd 0.5` asks models about the same past cases (it needs the key, not the switch), and with `--dry` only shows the text and the highest cost. Each answer is added to `data/jobs/assist_compare.jsonl` as it comes, so a broken connection loses none.

To turn it off: empty `SOCA_FM_ASSIST_ON`, restart both. Answers stay readable.

### 3.18 Helper on the pages (D-205)

Job `chat` (`python -m soca_fm.chat worker`). It uses the key and the limits of §3.17 and may use 40 % of them. In `configs\secrets.env`: `SOCA_FM_CHAT_ON=1`, **only after the owner's yes to what leaves the server** (docs/DATA-PROTECTION.md §4); `SOCA_FM_CHAT_MODEL` for a model of its own (one with "ZDR", tools and tool choice), empty for that of the assistant; `SOCA_FM_CHAT_EFFORT=high` if it chooses badly, which is slower (empty: `low`). Then `jobs restart chat` and `jobs restart api`. To turn it off: empty `SOCA_FM_CHAT_ON`, restart both; what is kept can still be read and deleted, and goes after 7 days.

The trial: `python -m soca_fm.chat trial` lists its questions and sends nothing; with `--send` it asks them, for at most 0.10 USD, also while the chat is switched off. `--only 5,7` asks some, `--file more.json` adds others (a list of `no`, `question`, `lang`, `wanted`, `page`). `python -m soca_fm.chat tool find '{"text": "Solkan"}'` shows what a tool answers and how long it takes, without the model. **`--send` too only after the owner's yes.** It uses no account. Answers, cost and what was sent go to `data/jobs/chat_trial.jsonl`; of a source that is not public no value is written there. The last line says whether a closed value was found in what was sent; that must be 0, and no line may say NOT TESTED.

## 4. atena

Ubuntu 20.04, 16 cores, 125 GB RAM, no NVIDIA driver, clock in UTC. We have no root there, and the system's Python is 3.8. The collector therefore runs on its own **Python 3.12** in `~/soca-fm/.venv312`, installed by `uv` in the user's home (`~/.local/bin/uv`); the same version as on sentinel. `.venv` (Python 3.8) is the old environment, used only if `.venv312` is missing.

What it does:

- **Parallel polling** of `nap`, `traffic_nap`, `plants_live` and `meteoalarm` (the official warnings, D-116). Every 30 minutes sentinel's job `pull_backup` fetches only the polls sentinel missed.
- **Standby** for `arso_live`, by feed: atena asks `/api/v1/ready` every 2 minutes how long ago sentinel last stored **values** of each feed (`feeds_age_s`), and collects a feed itself when that is more than 1.5 of its periods (weather, rivers and wells 45 minutes), until sentinel gets it again. Whether sentinel or its supervisor is up does not matter for this. When atena cannot learn the ages for about 8 minutes, it collects all four feeds. `pull_backup` fills the hole. Services in `feeds_paused` are left alone: ARSO refuses sentinel (`data\_cache\arso_net.json`, `paused_until`), or a person paused the job.
- **Not collected on atena**, because it can all be downloaded later: `sos112_live`, `radioaktivnost_live`, `lightning`, `ecmwf_opendata` and the sources with a period of six hours or more.
- **Alert** by e-mail when sentinel is down.
- **Way round ARSO blocks:** when ARSO does not answer sentinel, requests go through an ssh tunnel over atena. Nothing is installed there for this.
- It also holds the old IJS crawls read by the `atena` source (D-026). Treat them as read-only.

| Task | Command on atena, in `~/soca-fm` |
|---|---|
| Update the code | `git pull` (the supervisor reloads itself) |
| Packages after a change of `pyproject.toml` or `setup.sh` | `bash scripts/atena/setup.sh`; `psutil` (D-054) only takes effect in a newly started supervisor, see below |
| Install or repair, including packages and cron | `bash scripts/atena/setup.sh` |
| Status | `SOCA_FM_ROLE=atena .venv312/bin/python -m soca_fm.jobs status` |
| Tests | `.venv312/bin/python -m pytest -q` |

- It starts from the user's crontab, at boot and every 5 minutes, through `scripts/atena/start.sh`. That crontab also has a job of another project: leave it alone.
- A new environment is used only by a newly started supervisor. Stop the old one (its jobs go on) and cron starts it again within five minutes; then restart the jobs one at a time, and only while sentinel is collecting. Never reboot the machine for this: other projects run on it.
- It also receives sentinel's off-site backup in `~/soca-fm-backup/` (see 3.3.1).
- `configs/secrets.env` there holds only `SOCA_FM_ALERT_TO`, `SOCA_FM_SITE_URL`, `NAP_USERNAME` and `NAP_PASSWORD`. The owner of the NAP login copies it from sentinel with `scripts\sentinel\nap_login_to_atena.ps1`.
- Time comes from `time.ijs.si` (`/etc/systemd/timesyncd.conf.d/ijs.conf`); outside time servers do not answer from there.

## 5. Training machines

### e3black

**Not verified.** On 2026-12-19 it refused the ssh keys of both the laptop and sentinel, so what follows comes from PROPOSAL §7 and earlier notes.

- Ubuntu server of the department; 6 × NVIDIA RTX PRO 6000 Blackwell, 96 GB each. The GPUs have no NVLink.
- Needs CUDA 12.8 or newer and PyTorch 2.7 or newer. Train in `bf16`.
- Run one experiment per GPU. Use several GPUs for one run only for continued pretraining.
- It is shared: check `nvidia-smi` and pick a free card with `CUDA_VISIBLE_DEVICES`.

Still to do before the first training run:

1. Add the public key of the laptop, and of sentinel if it should copy data directly, to `~/.ssh/authorized_keys`. Confirm the user name.
2. Find out the disk space, the folder for large data and the rules for sharing GPUs.
3. Clone the repository, create a `uv` environment with torch and `chronos-forecasting`, and run `python scripts/gpu_check.py --chronos`.
4. Copy a prepared training set from sentinel. Do not download sources on e3black.

### Vega

EuroHPC Vega has ssh aliases on the laptop: `vega`, `vega-cpu`, `vega-gpu`. This project has not used it yet.

## 6. Local development

The laptop runs Windows 11 and Python 3.13.

```powershell
git clone https://github.com/klemenkenda/soca-fm.git
cd soca-fm
uv venv --python 3.13 .venv
uv pip install --python .venv\Scripts\python.exe -e ".[all,dashboard,lake,test]"
.venv\Scripts\python.exe -m pytest -q
```

- The tests need no credentials or downloaded data; some are skipped without them. The run takes about a minute.
- The database tests are skipped without a database. With Docker on the laptop: put `SOCA_FM_DB_ADMIN_PASSWORD=<anything>` in `configs\secrets.env` (and `SOCA_FM_DB_PORT` if 5432 is taken), add `db` (and `forecast` for the forecasting tests) to the extras above, then `python -m soca_fm.store.admin compose up -d`, and set `SOCA_FM_TEST_DATABASE_URL=postgresql://postgres:<the password>@127.0.0.1:<port>/postgres`. Write `127.0.0.1`, not `localhost`: on Windows every connection to `localhost` waits two seconds first. CI runs these tests in its own job (`database`).
- To see the website with whatever data is in `data\`:
  ```powershell
  .venv\Scripts\python.exe -X utf8 -m soca_fm.dashboard --port 8080 --https-port 0
  ```
- Use local data only for small samples. Bulk downloads belong on sentinel.
- `docs/PROVENANCE.md` is generated. Run `python -m soca_fm.ingest provenance --report` on sentinel, copy the file back and commit it from the laptop. Then run `git checkout -- docs/PROVENANCE.md` on sentinel, or the next pull may fail.

**Git rules**

- `main` is the trunk and what the servers run. It is protected: nobody pushes to it, administrators included. Work on a branch from it (`plan-NN-…`, `fix-…`), open a pull request (`gh pr create`), wait for CI (about five minutes; about one if only `.md` files change, because then only the secret scan and the tests that read documents run) and merge (`gh pr merge --merge --delete-branch`); no approval is needed. Then `git pull` on the servers. In an emergency the owner can lift the protection in the repository's settings.
- Several Claude sessions use the same worktree (`.claude\worktrees\slovenia-ts-downloaders`). Add files **by name**, never `git add -A`, and pull with `--rebase` before pushing.

**Adding a source**

1. Write the module in `src/soca_fm/ingest/`.
2. Add its variables to `src/soca_fm/semantics.csv` and a row to DATA-CATALOGUE.md.
3. Declare `SPEC` (`ingest/contract.py`); give a product a `job` if the scheduler should run it, and list archive commands under `downloads`. `tests/test_contract.py` checks the rest.
4. Prefer the feed's own time stamps over the machine's clock.

## 7. Credentials and settings

Credentials are only in `configs/secrets.env` on sentinel, with the small subset on atena. The file is ignored by git. Where each one comes from is in DATA-CATALOGUE §10.

| Setting | Meaning |
|---|---|
| `SOCA_FM_ALERT_TO` | Address for alerts; empty means no mail |
| `SOCA_FM_BROWSER` | The browser that prints reports (`soca_fm.reports`); empty: Edge or Chrome where they are usually installed |
| `SOCA_FM_RULES_OUTBOUND` | `1`: hazard alerts may go to subscriptions outside the team (plan 11). Empty: to the team only |
| `SOCA_FM_SMTP` | Mail server, default `mail.ijs.si` |
| `SOCA_FM_ROLE` | `sentinel` (default) or `atena` |
| `SOCA_FM_DATA_DIR` | Data folder, default `data` in the repository |
| `SOCA_FM_ATENA_HOST` | `user@host` of the second machine, for the ARSO tunnel, the pull of missed polls and the off-site backup. No default: empty or unset turns all three off |
| `SOCA_FM_ATENA_KEY` | A key without passphrase, used only for ssh to the second machine (`-i`, no agent). Empty: ssh's own keys. A key with a passphrase in the agent fails now and then on Windows: ssh waits at a prompt nobody sees (D-123) |
| `SOCA_FM_SITE_URL` | Address of the public site. No default: without it atena does not watch sentinel and mails carry no link |
| `SOCA_FM_REQUIRE_SECOND_FACTOR` | `1`: an `operator` or `admin` is an `analyst` until a second factor is set up and given (§3.10). Empty: only those who set one up are asked |
| `SOCA_FM_BACKUP_DIR` | Target of the daily backup (3.3.1) |
| `SOCA_FM_DATABASE_URL`, `SOCA_FM_DATABASE_OWNER_URL`, `SOCA_FM_DATABASE_RO_URL` | Addresses of the store for the application, the owner of the tables (migrations, dump) and the read-only role (§3.8). All empty: no database, files only. With the first one set, the scheduler watches the database |
| `SOCA_FM_GOOGLE_CLIENT_ID`, `SOCA_FM_GOOGLE_CLIENT_SECRET`, `SOCA_FM_GITHUB_CLIENT_ID`, `SOCA_FM_GITHUB_CLIENT_SECRET` | The OAuth clients for login (§3.10). A provider without both of its values is off |
| `SOCA_FM_TEST_DATABASE_URL` | A database in which the tests may make and drop schemas; empty: those tests are skipped |
| `SOCA_FM_DB_ADMIN_PASSWORD`, `SOCA_FM_DB_PORT`, `SOCA_FM_DB_PROFILE`, `SOCA_FM_DB_DATA` | For the container: the superuser's password, the port (default 5432), the machine's file of settings (`sentinel`), a data folder instead of the Docker volume (not on Windows, D-027) |
| `SOCA_FM_DATABASE_ADMIN_URL` | The superuser's address where it is not `postgres` on this machine (CI) |
| `SOCA_FM_PG_DUMP` | How the backup calls `pg_dump`; on sentinel through `docker exec` |
| `SOCA_FM_TILE_CACHE_MB` | Size limit of the map tile cache, default 4000 |
| `SOCA_FM_SSH` | ssh program to use |
| `SOCA_FM_NO_COMPACT` | Set on atena: keeps single polls |
| `SOCA_FM_NO_OUTBOX` | Set on atena, and on any machine without a loader (a laptop): no notices are written to `data/outbox`, where nothing would take them away |

All of them are read by `soca_fm.config`: the environment first, then `configs/secrets.env`. Every name is listed in `configs/secrets.env.example`. `SOCA_FM_DATA_DIR` works only as an environment variable. The code holds no address, login or path of its own; a test (`tests/test_repo_rules.py`) keeps it so.

Pasting into an editor over ssh crashes it. Set a credential like this in PowerShell on sentinel, replacing `NAME` in all three places:

```powershell
$f='D:\Users\Klemen\soca-fm\configs\secrets.env'; $v=Read-Host 'NAME'
(@(Get-Content $f | ? {$_ -notmatch '^NAME='}) + "NAME=$v") | Set-Content $f -Encoding ASCII
```

## 8. When something is wrong

| Symptom | What to do |
|---|---|
| Website does not answer | `jobs status`; `jobs restart dashboard`; then read `data\logs\dashboard.log` |
| `supervisor SILENT` | It should return within 5 minutes. Otherwise run `Start-ScheduledTask 'SOCA-FM supervisor'` and read `data\logs\supervisor.log` |
| Alert "The database does not answer" | `python -m soca_fm.store.admin compose ps`. No answer from Docker: start Docker Desktop in the owner's session (§3.8). Container stopped: `… compose up -d`, then `… compose logs --tail 50`. Collection is not affected |
| Alert "loader: no new data in 1 of 1 feeds" | The loader has not reached the database for ten minutes. With the database alert open too: see above, the notices wait in `data\outbox` and are loaded afterwards. Alone: `jobs status`, `data\logs\loader.log`, `jobs restart loader` |
| The loader logs "… not loaded" | One file could not be read: `python -m soca_fm.store.loader status` shows it with the reason. Fix or replace the file; the night's `loader_reconcile` tries again |
| One source fails | Read `data\logs\<job>.log`. Failed runs repeat after 5, 15 and then 60 minutes |
| "ARSO's weather archive is stopped" | ARSO refused a request (403, 429, a redirect, a page in place of data) or dropped two connections in a row. Nothing is asked until a person decides: see `_arso_calm resume` above. First find out why, and ask ARSO if it is not clear; do not go another way |
| ARSO does not answer | Usually nothing: requests go through atena. ARSO blocks frequent callers, so do not raise the rates in `ingest/_arso_net.py`. After an outage, `scripts\sentinel\resume_arso.ps1` skips the wait |
| A download stops on a quota (Copernicus, Open-Meteo) | Nothing: it retries after 1 to 72 hours |
| `git pull` refuses on sentinel | Look at `git status`; usually it is the generated `docs/PROVENANCE.md` (§6) |
| Times look shifted | Compare the clock: `w32tm /query /status` on sentinel, `timedatectl` on atena |
| Mail says sentinel is down | atena keeps polling the critical feeds. Bring sentinel back; the gaps fill themselves, up to 14 days back |

**Known clock errors on 2026-12-19:** sentinel was about 10 minutes fast earlier that day, and atena 4.4 minutes fast until 19:28 local time. Values stamped with the machine's clock before then are off by that much.
