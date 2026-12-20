# 02 Repository, CI and configuration

**Phase 0.**

**Suggested model:** Sonnet. Well-specified and mechanical (CI file, lint configuration, settings object, tests). Let Opus do step A (merging the branches and switching both servers) and step 11 (replacing the settings readers under running pollers).

## Goal

One trunk, automatic tests on every push, one way to read settings, no personal defaults in the code.

## Read first

- `pyproject.toml`, `.gitignore`, `tests/conftest.py`
- `src/soca_fm/ingest/common.py` (top: paths, secrets), `src/soca_fm/jobs/common.py` (`setting`, `role`)
- `DEPLOYMENT.md` §6 "Git rules", §7 settings table

## Facts

- `main` and `worktree-slovenia-ts-downloaders` have diverged by one commit each (`3a556b2` PROPOSAL update on main; `2609775` DEPLOYMENT.md on the branch). Both servers run the branch.
- No CI. Tests: 24 files, about a minute.
- Settings are read in three ways: `os.environ.get` at import time (`SOCA_FM_DATA_DIR`, `SOCA_FM_ATENA_HOST`), `get_secret` (re-reads `configs/secrets.env` on every call), `jobs.common.setting`.
- Personal defaults in code: `klemenk@atena.ijs.si` (`_arso_net.py:47`, `atena.py:112`), Dropbox paths (`sunseed.py:93–95`), the site URL (`supervisor.py: SITE`).
- `common.py` refers to `configs/secrets.env.example`, which does not exist.

## Steps

### A. One trunk

1. Merge: on the branch, `git merge origin/main` (one commit, PROPOSAL only; no conflict expected), push. Then fast-forward `main` to the branch. Ask the owner before pushing to `main` (DEPLOYMENT.md currently says not to).
2. Switch both servers to `main` **with a pull, not a checkout of a different tree**: because `main` now equals the branch, `git switch main` on each server changes no file. Do it on atena first, check `jobs status`, then sentinel.
3. Update `scripts/atena/setup.sh` (default branch), DEPLOYMENT.md, and plan 00 §2. Keep the old branch name on the remote for a week, then delete it.
4. Protect `main` on GitHub: pull requests only, CI must pass. Feature branches are `plan-NN-…` or `fix-…`.

### B. Tooling

5. `pyproject.toml`:
   - `requires-python = ">=3.12"` after plan 01 step D is done (until then leave `>=3.10` and note it).
   - Add extras: `dev = ["pytest>=8", "ruff", "mypy", "pytest-cov"]`, and later plans add `db`, `api`, `models`.
   - `[tool.ruff]`: `line-length = 120`, `target-version = "py312"`, select `E,F,W,I,B,UP,SIM,RUF`; ignore `E501` for now. Per-file ignores for the big existing modules are acceptable; do **not** reformat the whole code base in this plan (it would conflict with every open session). Enable `ruff format --check` only for the new packages listed in plan 00 §3.
   - `[tool.mypy]`: strict for new packages only (`soca_fm.config`, `store`, `registry`, `rules`, `api`, …); `ignore_errors = true` for `ingest` and `dashboard`.
6. `.github/workflows/ci.yml`: on push and pull request; matrix `ubuntu-latest` and `windows-latest`, Python 3.12; `uv sync --extra dev --extra parquet --extra dashboard` (or `uv pip install -e`), `ruff check`, `mypy`, `pytest -q --cov=soca_fm`. Cache uv. Target under 5 minutes. The Windows job matters: production is Windows.
7. Add a `pre-commit` config with ruff and a secret scanner (`gitleaks`), documented as optional for humans and mandatory in CI (run gitleaks in the workflow).
8. Add `tests/test_repo_rules.py`:
   - no string matching `[\w.+-]+@[\w-]+\.ijs\.si` or `[A-Z]:\\Users\\` in `src/` outside an allow-list that shrinks to empty in step 11;
   - every module in `ingest/` that defines `NAME` also defines `DOMAIN`, `DESCRIPTION`, `AUTH`, `PROVENANCE`, `add_arguments`, `run`;
   - importing every ingest module succeeds (today an import error only logs a warning in `cli.discover`).

### C. Configuration

9. Create `src/soca_fm/config.py` with one frozen dataclass `Settings` and `get_settings()` (cached, with `reload()` for tests):

   | Field | Source | Default |
   |---|---|---|
   | `data_dir` | `SOCA_FM_DATA_DIR` | `<project>/data` |
   | `role` | `SOCA_FM_ROLE` | `sentinel` |
   | `site_url` | `SOCA_FM_SITE_URL` | none (features needing it are off) |
   | `peer_host` | `SOCA_FM_ATENA_HOST` | none |
   | `ssh_program` | `SOCA_FM_SSH` | platform default |
   | `alert_to`, `smtp_host` | secrets file | none, `mail.ijs.si` |
   | `database_url` | `SOCA_FM_DATABASE_URL` or secrets file | none |
   | `no_compact` | `SOCA_FM_NO_COMPACT` | false |

   Secrets: `settings.secret(name, required=True)` reads the environment, then the secrets file parsed **once** per process (re-read when its mtime changes).
10. Standard library only, Python 3.8-compatible until plan 01 D is done: `ingest` and `jobs` import it.
11. Replace the readers: `ingest.common.DATA_DIR/RAW_DIR/…` become thin aliases computed from settings (keep the names; dozens of modules import them). `get_secret` and `jobs.common.setting` delegate. Remove the personal defaults: atena host has no default (set `SOCA_FM_ATENA_HOST` in the servers' environment through the start scripts **before** deploying this change, or ARSO fallback silently stops); `sunseed` paths become required arguments; `SITE` comes from settings.
12. Add `configs/secrets.env.example` with every key name and a one-line comment each, no values. Fix the `config/` vs `configs/` docstring.

### D. Documentation

13. Root `README.md` (there is none): what this is, links to PLAN.md, CURRENT_ARCHITECTURE.md, DEPLOYMENT.md, DATA-CATALOGUE.md, how to run tests. Ten minutes to read.
14. Add `CONTRIBUTING.md` = plan 00 §1–§3 and §5, so the rules live outside the plan folder too.

## Status of the steps (2026-12-20)

**All steps and all acceptance checks are done.** One thing remains by date: delete the old branches `worktree-slovenia-ts-downloaders` and `phase-0` on GitHub after 2026-12-27.

🟢 done · 🟠 partly done or being worked on · ⚪ open. Details in `docs/CHANGELOG.md`.

| Step | State | Note |
|---|---|---|
| 1 Merge `main` into the branch, fast-forward `main` | 🟢 | 2026-12-20 |
| 2 Switch both servers to `main` | 🟢 | atena first, then sentinel; no file changed, no job restarted |
| 3 Scripts and documents name `main` | 🟢 | `scripts/atena/setup.sh`, DEPLOYMENT.md, plan 00 |
| 4 Protect `main` on GitHub | 🟢 | 2026-12-20: pull requests only (no approval needed, there is one maintainer), the three CI jobs must pass, administrators included, no force pushes, no deletion. A direct push was tried and refused |
| 5 `pyproject.toml`: extras, ruff, mypy | 🟢 | `dev` extra, `requires-python = ">=3.12"`. ruff with the plan's rule set (`E,F,W,I,B,UP,SIM,RUF`); existing files are exempt from the style families by name and checked for real mistakes only; new files get everything, and `ruff format --check`. mypy is strict for `soca_fm.config`. A new package is covered by not adding it to the exemptions |
| 6 CI workflow | 🟢 | Linux and Windows, Python 3.12: ruff, mypy, tests with coverage; about 1.5 minutes |
| 7 pre-commit and secret scan | 🟢 | gitleaks runs in CI; `.pre-commit-config.yaml` (ruff, gitleaks) is optional for people |
| 8 `tests/test_repo_rules.py` | 🟢 | Nothing personal in `src/`, `tests/`, `configs/`, `scripts/`; sources complete and importable |
| 9, 10 `soca_fm/config.py` | 🟢 | Standard library only |
| 11 Replace the readers, remove personal defaults | 🟢 | `ingest.common`, `_arso_net`, `atena`, `sunseed`, the supervisor's site address, and sentinel's scripts (they find the checkout from their own place and read the second machine's address from the settings). `jobs.common.setting` reads in the same order as `config.value` |
| 12 `configs/secrets.env.example` | 🟢 | A test checks that it names every setting the code reads |
| 13 `README.md` | 🟢 | |
| 14 `CONTRIBUTING.md` | 🟢 | |

## Acceptance checks

- [x] `git rev-parse main` equals the deployed commit on both servers; old branch deleted or scheduled for deletion. *(2026-12-20: `main` fast-forwarded with the owner's yes; atena, then sentinel switched to it with no file changed and all jobs `ok`. The old branch `worktree-slovenia-ts-downloaders` and `phase-0` stay on GitHub until 2026-12-27, then delete them.)*
- [x] CI runs on a pull request and fails when a test is broken on purpose (try it once on a throw-away branch). *(2026-12-20: a throw-away branch with a test broken on purpose failed on Linux and on Windows; the branch is deleted. CI is green on the real branches.)*
- [x] `grep -rn "klemenk@\|Dropbox" src/` returns nothing. *(2026-12-19; `tests/test_repo_rules.py` keeps it so.)*
- [x] After deployment: `jobs status` ok on both machines; ARSO fallback still works (`tests/test_arso_net.py` green and `SOCA_FM_ATENA_HOST` set in `scripts/atena/start.sh` = empty, in sentinel's task environment = the host). *(2026-12-19: both machines `ok`; ARSO requests went through atena all night. The host is set in sentinel's `configs\secrets.env`, not in the task's environment.)*
- [x] `python -c "from soca_fm.config import get_settings; print(get_settings())"` prints no secret values (`__repr__` masks them). *(2026-12-19; tested in `tests/test_repo_rules.py`.)*

## Pitfalls

- `ingest/common.py` computes paths at import. Tests monkeypatch `common.DATA_DIR` in places; keep those names assignable or fix the tests in the same commit.
- The scheduled task on sentinel starts `cmd /c … python -m soca_fm.jobs run`; environment variables for it must be set machine-wide (`setx /M`) or inside the task's command, not in a login profile.
- Do not enable ruff auto-fix on `ingest/` and `dashboard/` in this plan.

## Out of scope

Restructuring ingest modules (plan 09). Renaming the package (PLAN.md O-1).
