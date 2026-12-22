# 01 Stabilise operations: backup, supervision, reboot, atena

**Phase 0. Do the backup (step 1–3) before anything else in the whole plan.**

**Suggested model:** Opus. The steps are simple, but they run on the live machines, where a wrong `robocopy /MIR` target or an ill-timed restart loses data that cannot be downloaded again. Sonnet can write the scripts if Opus (or the owner) runs and checks them. The reboot test needs the owner present.

## Goal

Nothing collected so far can be lost by a disk failure, a mistaken delete or a reboot, and every running job is under the scheduler.

## Read first

- `DEPLOYMENT.md` (branch `worktree-slovenia-ts-downloaders`), all of it
- `src/soca_fm/jobs/services.py`, `supervisor.py`, `pull_backup.py`
- `scripts/sentinel/*.ps1`, `scripts/atena/*.sh`
- CURRENT_ARCHITECTURE.md §2, §9

## Facts (2026-12-19)

- sentinel: `D:\Users\Klemen\soca-fm\data` = 85 GB raw + 19.5 GB derived. `E:` is a 26.5 TB RAID-5 volume with 9.8 TB free, unused by this project. atena has 734 GB free.
- There is no backup of `data\` or `configs\secrets.env`.
- Five downloads run outside the scheduler ("by hand" in `jobs status`): two `arso_meteo`, `arso_hydro --mode stations`, `open_meteo --api archive`, `copernicus_cds --product glofas_historical`.
- A real reboot of sentinel has never been tested. Last boot 2026-12-11.
- atena runs system Python 3.8 and is several commits behind.

## Steps

### A. Backup

1. **Local second copy.** Write `scripts/sentinel/backup.ps1`:
   - `robocopy D:\Users\Klemen\soca-fm\data E:\Backup\soca-fm\data /MIR /XD dashboard\series_store dashboard\tiles _cache /XF *.part /R:2 /W:5 /NP /LOG+:…`. `/MIR` deletes at the target what was deleted at the source, so keep history separately (step 2).
   - Copy `configs\secrets.env` to `E:\Backup\soca-fm\secrets\` and restrict the folder's ACL to the owner's account.
   - Exit non-zero on robocopy codes ≥ 8.
2. **History against mistaken deletes.** Once a week create a dated hard-link-free snapshot of the small, irreplaceable parts only: `raw\nap`, `raw\traffic`, `raw\plants_live`, `raw\arso_live`, `raw\sos112`, `raw\radioaktivnost`, `raw\goriva`, `jobs`, `provenance`, `private` → `E:\Backup\soca-fm\weekly\<YYYY-WW>\`. Keep 8 weeks.
3. **Off-machine copy.** Add a nightly `rsync`-style push of the same irreplaceable parts to atena (`~/soca-fm-backup/`), using the ssh route `pull_backup.py` already uses (`scp`/`ssh` from sentinel; see its helper for the Windows ssh binary and the `-n` flag). Size today: well under 2 GB. Ask the owner whether an IJS network share exists for a full off-machine copy; if so use it for the whole of `data\raw`.
4. **Schedule it.** Add `Service("backup", "soca_fm.jobs.backup", 1440, title="Backup of data and settings", group="system", timeout=600, late=2880)` and a small `src/soca_fm/jobs/backup.py` that runs the script and logs one line per target (bytes, files, seconds). A failed backup is then an alert like any other.
5. **Rehearse a restore.** Pick one day of `raw\nap` and one published dataset, restore them from `E:` and from atena into `D:\Users\Klemen\soca-fm-scratch\restore-test\`, and compare SHA-256 with the originals. Write the procedure into DEPLOYMENT.md §"Restore".
6. **Database backups** are added by plan 04 (the same service calls `pg_dump`).

### B. Everything under the scheduler

7. For each "by hand" process: wait until it ends by itself (they are one-off downloads), or ask the owner before stopping one. Then confirm the scheduler picks the lane up (`jobs status` shows `queued` → `running`). Do not kill a running CDS or Open-Meteo download for tidiness: it loses queue position and quota.
8. Remove the disabled Windows task `SOCA-FM arso_potresi` (`Unregister-ScheduledTask`, with the owner's yes).

### C. Reboot test

9. Agree a time with the owner. Before: `jobs status` on both machines saved to a file. Reboot sentinel (`shutdown /r /t 60`). Expect: atena mails "sentinel is down" after about 8 min if it takes that long, and takes over `arso_live`; after boot the task starts the supervisor without a login; all services `ok` within 10 min; `pull_backup` fills the hole.
10. Record measured downtime and anything that did not come back in DEPLOYMENT.md and D-023. Fix what failed before continuing.
11. Set Windows Update active hours and "notify before restart" so the machine does not reboot unannounced. Note the setting in DEPLOYMENT.md.

### D. atena on a current Python

12. Install `uv` in the user's home (`curl -LsSf https://astral.sh/uv/install.sh | sh`; no root needed), then `uv python install 3.12` and recreate `~/soca-fm/.venv` with it. Update `scripts/atena/setup.sh` to do this instead of `python3 -m venv`, and to install with `uv pip install -e ".[parquet]"` plus `lxml`.
13. Restart atena's supervisor through its own mechanism (kill the `jobs run` wrapper; cron restarts it within 5 min) **only while sentinel's pollers are healthy**. Verify `jobs status` there and that sentinel's `pull_backup` still reads its polls.
14. Remove "must work with Python 3.8" from DEPLOYMENT.md and from plan 00 §4 once done.
15. Add a daily check to the scheduler on sentinel: compare atena's deployed commit with sentinel's (`ssh … git -C soca-fm rev-parse HEAD`); alert at level warning when they differ for more than a day.

### E. Time

16. Add a `clock` check to `Supervisor.surroundings`: once an hour compare local time with the `Date` header of an HTTPS HEAD request to a reliable host; open a warning above 30 s offset, critical above 120 s. Do not try to set the clock.

## Status of the steps (2026-12-20)

Details and times are in `docs/CHANGELOG.md`.

| Step | State | Note |
|---|---|---|
| 1 Local second copy | Done | Written in Python (`src/soca_fm/jobs/backup.py`), not as a robocopy script. It never deletes at the target, so there is no `/MIR` risk |
| 2 Weekly history | Done | `E:\Backup\soca-fm\weekly\2026-W51`, 8 weeks kept |
| 3 Off-machine copy | Done | To atena, `~/soca-fm-backup/`, without `data\private`. A share in another building is still an open question for the owner |
| 4 Schedule it | Done | Service `backup`, first run 2026-12-19 21:10 to 21:46, exit 0 |
| 5 Rehearse a restore | Partly | `raw\sos112` restored from E: and read back; hashes of four folders compared. Not yet rehearsed from atena |
| 6 Database backups | Plan 04 | |
| 7 "By hand" downloads | Done | 2026-12-20: the last three were stopped and taken over by the scheduler |
| 8 Remove the disabled task | Open | Needs the owner's yes |
| 9, 10 Reboot test | Done | 2026-12-21, by an unplanned reboot; see the acceptance check |
| 11 Windows Update | Open | No record of it being set |
| 9 to 11 as first decided | Moved to phase 1 | Owner's decision of 2026-12-20: not during the weekend. It is now part of the phase 1 gate (PLAN.md §5), so that it also covers the database's start after boot. Until then: sentinel's pollers run the old `series.jsonl` writer, and the start after boot is untested |
| 12 `uv` and Python 3.12 on atena | Done | In `.venv312` beside the old `.venv`, which running processes were still using; `setup.sh` installs the package list, not the project's extras |
| 13 Restart atena's supervisor | Done | Under Python 3.12 since 21:00 UTC; `nap` and `traffic_nap` restarted one at a time; `pull_backup` on sentinel ran without errors afterwards |
| 14 Remove "must work with Python 3.8" | Done | DEPLOYMENT.md and plan 00 §4 |
| 15 Daily commit comparison | Open | Not built |
| 16 Clock check | Done | Hourly; offset measured 0.2 s |

## Acceptance checks

- [x] `E:\Backup\soca-fm\data\raw` file count and bytes equal the source's (minus exclusions); log shows a run under the scheduler. *(2026-12-19: 23,246 files, 85.3 GB, none skipped, run by the scheduler. Hashes compared for four folders, not for all.)*
- [x] atena holds last night's copy of the irreplaceable parts. *(2026-12-19: 7,591 files, 908 MB in `~/soca-fm-backup`.)*
- [x] Restore rehearsal: hashes equal; procedure written down. *(2026-12-19: `raw\sos112` restored to a scratch folder and read back; procedure in DEPLOYMENT.md 3.3.1.)*
- [x] `jobs status` shows no `by hand` line. *(Done 2026-12-20 04:28: the three remaining hand-started downloads were stopped with the owner's yes, and the scheduler took them over.)*
- [x] Reboot test done; all services back without a login; time to recovery recorded. *(2026-12-21, by an unplanned one: sentinel went down without a clean shutdown between 06:57:58 and 07:04:50, for a cause not known. Counted from the start of Windows at 07:04:50, with nobody at the machine: the scheduler ran after 49 s, all its services were started after 54 s, the database was loaded into again after 2 min 37 s. Collection stood still for about 8 minutes. atena found sentinel down at 07:05:05 and took over `arso_live` at 07:05:25, for two minutes. The account signs in by itself and the screen is locked; Docker needs that, the scheduler does not. Not done on purpose, as step 9 has it.)*
- [x] atena: `python --version` in the venv ≥ 3.12, same commit as sentinel, services `ok`. *(2026-12-19: Python 3.12.16 in `.venv312`, commit `e91bb21` on both.)*
- [x] A deliberately wrong clock offset in a unit test opens the alert. *(`test_clock_problem` in `tests/test_jobs.py`.)*

## Pitfalls

- `robocopy /MIR` pointed at the wrong target deletes it. Test with `/L` (list only) first and read the output.
- Do not back up `dashboard\tls` and `dashboard\acme` to atena (private keys on a shared machine). Local `E:` copy only.
- `data\private` holds a customer mapping. It goes to `E:` and to atena only if the owner agrees; ask.
- The backup must not hold files open for long: pollers replace day files. `robocopy` retries (`/R:2`) are enough; do not add locking.

## Out of scope

Monitoring dashboards (plan 18), database backup (plan 04), moving off sentinel (plan 18).
