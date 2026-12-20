# Change log

What was changed on the machines and in the repository, newest first. Code changes are in the git
history; this file also records what git does not: settings, folders, installed tools, restarts.
Times are local (CET) unless marked UTC.

## 2026-12-19 and 20: Phase 0 (plans 01, 02, 03)

Live collection ran throughout. No machine was rebooted.

### In the repository

| Commit | What |
|---|---|
| `71a34b1` | Daily `backup` job (mirror, weekly copy, off-site copy); hourly clock check in the supervisor |
| `96be762` | `series.jsonl` written only when changed, through a temporary file, under a lock; sensor index without a file check per series and with linear merges; chart store rebuilt when a fifth of a source changed or daily; reads skip row groups outside the period; nanosecond times no longer fail a build; inventory reads Parquet footers |
| `8ce62e6` | Web server: kept connections (HTTP/1.1), compression, "not modified" answers, errors answered with a reference only, operator-only parts behind `SOCA_FM_OPS_TOKEN` / `SOCA_FM_OPS_NETWORKS`, machine status renewed in the background, Leaflet and uPlot served from the site, size limit for the tile cache |
| `6c93900` | `soca_fm/config.py` as the one place for settings; no address, login or personal path as a default in the code; `configs/secrets.env.example`; CI (Linux and Windows: ruff, mypy, tests, secret scan); `tests/test_repo_rules.py`; `README.md`; `CONTRIBUTING.md`; the command help no longer fails on a legacy Windows console |
| `9ccaaec` | atena's `start.sh` and `setup.sh`: Python 3.12 through `uv`, beside the system's 3.8 |
| `6c6b145` | `DEPLOYMENT.md`: backup and restore, atena's Python, the settings table |
| `99a08b4` | Sensor index and warnings kept ready by a background thread |
| `b0ee486` | Sensor index rebuilt every five minutes at most |
| `e91bb21` | `CURRENT_ARCHITECTURE.md` (without the risk list of section 9), `PLAN.md`, `plan/00` to `plan/19` |

Branches: the work is on `phase-0`; `worktree-slovenia-ts-downloaders` (the deployed branch) was
fast-forwarded to it after each tested step. `main` was not touched.

On 2026-12-20 the GitHub repository was made private and, a few hours later, public again: neither machine could pull from a private repository (see "Left open").

### On sentinel

In order:

1. Created `E:\Backup\soca-fm` and `E:\Backup\soca-fm\secrets`; the `secrets` folder is readable only by the account, SYSTEM and administrators.
2. Added `SOCA_FM_BACKUP_DIR` to `configs\secrets.env`.
3. Tried the backup from a separate worktree as a dry run (no files copied).
4. `git pull` at `71a34b1`; the supervisor reloaded itself and started the first backup at 21:10.
   - Mirror: 23,246 files, 85.3 GB, none skipped, 32 minutes.
   - Weekly copy `2026-W51`: 7,594 files, 908 MB.
   - Off-site copy to atena: 7,591 files, 908 MB. Run ended 21:46 with exit 0.
5. Checked the mirror: SHA-256 of every file in `raw\sos112`, `raw\radioaktivnost`, `raw\goriva` and `provenance\nap` equals the original (two files had changed after the backup began). Restore rehearsal: `raw\sos112` copied from the mirror to a scratch folder, 23 tables and 5.8 million rows read back; scratch copy removed.
6. Profiled the old and the new index code against the live data (read-only), and ran the new web server once on port 8099 on localhost for timing; that process was stopped afterwards.
7. Added `SOCA_FM_ATENA_HOST` and `SOCA_FM_SITE_URL` to `configs\secrets.env`, with the values that were defaults in the code until then.
8. `git pull` at `6c6b145` (supervisor reloaded at 21:47), then `99a08b4` and `b0ee486`. The job `dashboard` was restarted three times (21:48, 21:51, 21:55) with `jobs restart dashboard`. No other job was restarted.
9. `git pull` at `e91bb21` (documents only).
10. Removed the trial worktree `soca-fm-phase0` and the temporary files in the scratch folder.

Measured on the live site, from localhost:

| Request | Before | After |
|---|---|---|
| `/api/sensors/sites` | about 20 s after every change of the data | 0.1 to 1.3 s |
| `/api/sensors/warnings` | 7 to 8 s when stale | 0.05 to 0.14 s |
| `/api/status` | 1.0 s | 0.06 to 0.10 s |

Clock: the supervisor measured an offset of 0.2 s.

### On atena

In order (times in UTC):

1. Installed `uv` in the user's home (`~/.local/bin/uv`); no root.
2. Built `~/soca-fm/.venv312` with Python 3.12 and the collector's packages. In a separate worktree the tests passed there (212 passed, 18 skipped), and the new code was also imported under the old Python 3.8.
3. Added `SOCA_FM_SITE_URL` to `configs/secrets.env`.
4. `git pull` to `b0ee486` and `bash scripts/atena/setup.sh` (crontab lines unchanged; the line of the other project untouched). The supervisor reloaded itself at 20:58.
5. Stopped the old supervisor (Python 3.8); its pollers went on. Cron started the new one under Python 3.12 at 21:00.
6. `jobs restart nap` at 21:03 and `jobs restart traffic_nap` at 21:04, each right after its poll; both polled successfully afterwards. sentinel was collecting normally at the time.
7. `git pull` at `e91bb21`; removed the trial worktree.
8. `~/soca-fm-backup/` now holds sentinel's off-site copy.

### 2026-12-20, early morning

- 04:28: the three downloads still running outside the scheduler on sentinel (the ARSO weather chain, the Copernicus flood chain, the ARSO station-positions job) were stopped with their children, with the owner's yes. At 04:29 the scheduler started the same commands itself. `jobs status` shows no `by hand` line.
- Seen through this: `copernicus_cds --product efas_historical` fails at once for every year ("cost limits exceeded, request too large"). The old chain had reported exit 0 for it. Not fixed.
- The reboot test of sentinel was moved from the phase 0 gate to the phase 1 gate (owner's decision). Phase 0 is closed with that exception.

### Left open

- **The repository cannot be made private until the machines can log in to GitHub.** sentinel's credential store does not work inside an ssh session and its GitHub CLI token is invalid; atena has no credentials at all. Each needs a read-only deploy key or a token first.
- Reboot test of sentinel; Windows Update and antivirus settings (plan 01 C).
- sentinel's pollers run the old `series.jsonl` writer until they are next restarted.
- Nothing is restricted on the site until `SOCA_FM_OPS_TOKEN` or `SOCA_FM_OPS_NETWORKS` is set.
- `main` is not yet the trunk; the servers run `worktree-slovenia-ts-downloaders`.
- No daily check that both machines run the same commit.
- `scripts/sentinel/*.ps1` still hold that machine's paths and a login.
- The disabled scheduled task `SOCA-FM arso_potresi` is still there.
- `data\private` is not copied to atena; no copy of the data exists outside the building.
