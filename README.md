# SOČA-FM

Time series about Slovenia, collected continuously, and the beginnings of a digital twin of the
country built on them: weather, rivers, air, traffic, energy, markets, statistics, satellites;
more than 170,000 series, some from 1950, some renewed every few minutes.

Two things grow from the same data:

- a **digital twin** for people who watch over the country (civil protection, crisis coordination,
  ministries): what is happening now, what is unusual, what is likely next, what would happen if;
- a **foundation model** for Slovenian time series (see [PROPOSAL.md](PROPOSAL.md)).

## Where to read

| Document | What it tells |
|---|---|
| [CURRENT_ARCHITECTURE.md](CURRENT_ARCHITECTURE.md) | What exists today, how it runs, measured behaviour, known weaknesses |
| [PLAN.md](PLAN.md) and [plan/](plan/) | The target architecture and the work towards it, one file per component |
| [DEPLOYMENT.md](DEPLOYMENT.md) | The machines, how to deploy, how to operate |
| [DATA-CATALOGUE.md](DATA-CATALOGUE.md) | The sources and what each one provides |
| [docs/DECISIONS.md](docs/DECISIONS.md) | Decisions and their reasons |
| [CONTRIBUTING.md](CONTRIBUTING.md) | Rules for working in this repository; read before the first change |

## What is in the code

```
src/soca_fm/
  config.py     settings of an installation (environment, then configs/secrets.env)
  ingest/       one module per source:  python -m soca_fm.ingest <source> --help
  jobs/         the scheduler that runs everything:  python -m soca_fm.jobs status
  dashboard/    the web site (map, catalogue, jobs, alerts):  python -m soca_fm.dashboard
  semantics.csv                    what the variables mean
  rules/        the rules engine: when a value is a warning or an alarm (rules.csv), alerts, notifications
tests/          no network, no credentials, about a minute
```

Every source writes tidy tables `series_id | timestamp (UTC) | value [| quality_flag]` under
`data/raw/<source>/`, a `series.jsonl` with one line of metadata per series, and a record of every
retrieval under `data/provenance/`.

## Try it

```
uv venv --python 3.12
uv pip install -e ".[dev,parquet,dashboard]"
uv run pytest -q
uv run python -m soca_fm.ingest list
uv run python -m soca_fm.ingest arso_potresi        # a small source that needs no credentials
uv run python -m soca_fm.dashboard --port 8080 --https-port 0
```

Credentials and the settings of a machine go into `configs/secrets.env`; the names are in
[configs/secrets.env.example](configs/secrets.env.example). Nothing in the code names a person, a
machine or a private path, and a test keeps it that way.
