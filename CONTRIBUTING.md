# Working in this repository

The system collects live data that cannot be fetched again. Most of these rules exist because of
that. The longer version, with hints for each component, is in
[plan/00-conventions-and-hints.md](plan/00-conventions-and-hints.md).

## Rules that keep the live system safe

1. **Live collection must not stop.** `nap`, `traffic_nap`, `plants_live` and `arso_live` publish
   only current data; a missed poll is lost. Do not restart them without need, never on both
   machines at once, and check `python -m soca_fm.jobs status` after every deployment.
2. **Never start a loop by hand** on a server. Everything runs under `python -m soca_fm.jobs`;
   services are listed in `src/soca_fm/jobs/services.py`.
3. **Never switch the branch of a live checkout.** Try unmerged code from a separate git worktree
   that points at the live data (DEPLOYMENT.md).
4. **Never change or delete anything under `data/raw/`.** New layouts are written beside it.
5. **Be gentle with the providers.** ARSO blocks frequent callers: do not raise the rates in
   `ingest/_arso_net.py`, do not call ARSO outside its gate, do not test against it in a loop.
6. **Several people and agents share the repository.** Stage files by name (`git add <path>`),
   never `git add -A` or `git commit -a`. Pull with `--rebase` before pushing.
7. **The repository is public.** No passwords, tokens, e-mail addresses, personal paths or private
   host details in code, tests, documents or commit messages. They live in `configs/secrets.env`
   on the machines. `tests/test_repo_rules.py` and the secret scan in CI check this.
8. **Ask the owner before anything that cannot be undone or that others will see:** deleting
   files, dropping loaded tables, sending mail outside the team, opening a port, rebooting a server.

## How to make a change

1. Branch from the trunk: `git switch -c plan-NN-short-name` or `fix-short-name`.
2. Write the test with the code. `uv run pytest -q` must pass before every commit (a minute, no
   network, no credentials). CI runs the same on Linux and Windows, with `ruff check` and `mypy`.
3. Try it on the server from a separate worktree when it touches collection or the site.
4. Record a decision (`D-0xx` in `docs/DECISIONS.md`) for every choice a plan left open.
5. Update `DEPLOYMENT.md` when the way to operate the system changes.

## Code

- Python 3.12. Type hints on public functions. No new dependency without a line under the right
  extra in `pyproject.toml`.
- Settings are read through `soca_fm.config` (or `jobs.common.setting`), never from a constant in
  the code. A new setting gets a line in `configs/secrets.env.example`.
- `ingest` imports nothing from the other packages: it must run on a machine with a minimal install.
- Every stored instant is UTC with a time zone. Prefer the provider's own time stamp to the clock
  of the collecting machine.
- Values are stored in the unit their series names; a conversion happens once, in the source's
  module, and is written in `semantics.csv`.
- Module logger, no `print`. `log.error` means that a person should look (the scheduler counts them).
- Catch the errors you expect and let the rest fail the run, so that the scheduler sees it.
- One word per concept: *alert* (classes system, data, hazard; levels info, warning, alarm),
  *series key*, *entity*.

## Tests

No network, no credentials, nothing from `data/`. Recorded provider answers are small and live
under `tests/fixtures/`. Tests that need the network are marked `network` and run only with
`pytest --network`.

Tests that need the database take the fixture `db` (a connection into a fresh schema with all
migrations applied, dropped afterwards). They are skipped where `SOCA_FM_TEST_DATABASE_URL` is not
set and run in CI's `database` job.
Do not run `test_api.py` beside the loader's tests on one database: the signal that new values were loaded
reaches every schema, and `test_the_listener_hears_the_loader` then fails.

## Web application

`web/` (plan 15). Node 24.

```
cd web
npm ci
npm run dev          # passes /api on to the API on this machine; SOCA_DT_API=<address> names another
npm run lint && npm test && npm run build
npm run gen:api      # after docs/openapi.json changed: the client's types
```

A page is a line in `src/pages.tsx`; what it asks of the API is a hook in `src/api/queries.ts`. The chart (`components/TimeChart.tsx`) is loaded only where one is shown; tests replace it, since there is no canvas in them.

```
```

Every text a person reads goes into `src/i18n/locales/sl.json` and `en.json`; the lint refuses words in the markup. Numbers are shown through `Value`, with unit and time.

## Database

- SQL that reads for somebody else is a function in `src/soca_fm/store/queries/`; values are
  parameters, never formatted into the statement.
- A change of the schema is a new Alembic revision in `migrations/versions/`, plain SQL, with a
  `downgrade`. It names no schema, marks TimescaleDB statements with `-- timescale`, and ends with
  `grants.apply(op.get_bind())` when it creates a table. Never edit a revision that has been applied.
- Migrations run by hand as a step of a deployment (`alembic upgrade head`), never when a program starts.
