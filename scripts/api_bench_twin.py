"""A country-sized invented twin, to measure the API where there is no real data (plan 08).

    python scripts/api_bench_twin.py make            # schema "api_bench" in the TEST database, filled
    python scripts/api_bench_twin.py url             # the SOCA_FM_DATABASE_URL that points at it
    python scripts/api_bench_twin.py drop

It only ever touches the database named by SOCA_FM_TEST_DATABASE_URL (the one the tests may make
and drop schemas in), never the one the system runs on. Everything in it is made up: 5 sources,
5000 stations scattered over the country's bounding box, three series each, the last seven days of
2000 of them every ten minutes, and thirty years of hourly values for five.

The numbers it gives say whether a query is sound, not how fast sentinel is: the acceptance check
of plan 08 is measured there, on the real data (scripts/api_latency.py against the real API).
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = "api_bench"

FILL = """
SELECT setseed(0.42);
INSERT INTO source (name, title, domain, publisher, licence, attribution, access_class)
SELECT 'bench_' || i, 'Invented source ' || i, 'meteo', 'Nobody', 'CC0', 'Invented data', 'public' FROM generate_series(1, 5) i;
INSERT INTO quantity (code, name_en, name_sl, unit) VALUES
  ('air_temperature', 'Air temperature', 'Temperatura zraka', 'Cel'), ('discharge', 'Discharge', 'Pretok', 'm3/s'),
  ('pm10', 'PM10', NULL, 'ug/m3');
INSERT INTO entity_type (code, name_en, geom_kind) VALUES ('station', 'Station', 'point');
INSERT INTO entity (type, name, geom, elevation_m)
SELECT 'station', 'Station ' || i, ST_SetSRID(ST_MakePoint(13.4 + 3.2 * random(), 45.4 + 1.5 * random()), 4326), 200 + 1500 * random()
FROM generate_series(1, %(entities)s) i;
INSERT INTO relation (src_id, dst_id, type) SELECT i, i + 1, 'upstream_of' FROM generate_series(1, %(entities)s - 1) i;
INSERT INTO series (key, source_id, entity_id, quantity_id, variable, unit, statistic, period, kind, official, access_class)
SELECT 'bench_' || (1 + e.entity_id %% 5) || ':' || e.entity_id || ':' || q.code, 1 + e.entity_id %% 5, e.entity_id, q.quantity_id,
       q.code, q.unit, 'instant', CASE WHEN e.entity_id <= 5 AND q.quantity_id = 1 THEN '1 hour' ELSE '10 minutes' END::interval,
       'measured', q.quantity_id < 3, 'public'
FROM entity e CROSS JOIN quantity q ORDER BY e.entity_id, q.quantity_id;
"""
# the last seven days, every ten minutes, for the series of the first `live` stations
RECENT = """
INSERT INTO obs (series_id, ts, value)
SELECT s.series_id, t.ts, 10 + 5 * sin(EXTRACT(epoch FROM t.ts) / 43200.0) + (s.series_id %% 7)
FROM series s, generate_series(date_trunc('hour', now()) - interval '7 days', now(), '10 minutes') t(ts)
WHERE s.period = '10 minutes' AND s.entity_id <= %(live)s;
"""
# thirty years of hours for five series
HISTORY = """
INSERT INTO obs (series_id, ts, value)
SELECT s.series_id, t.ts, 10 + 10 * sin(EXTRACT(epoch FROM t.ts) / 5022000.0) + (s.series_id %% 3)
FROM series s, generate_series(date_trunc('hour', now()) - %(years)s * interval '1 year', now(), '1 hour') t(ts)
WHERE s.period = '1 hour';
"""
AFTER = """
UPDATE series s SET first_ts = o.first_ts, last_ts = o.last_ts, n_obs = o.n
FROM (SELECT series_id, min(ts) AS first_ts, max(ts) AS last_ts, count(*) AS n FROM obs GROUP BY 1) o
WHERE o.series_id = s.series_id;
-- every series has a latest value, as after a day of the loader; those without history get one now
INSERT INTO series_latest (series_id, ts, value, prev_ts, prev_value)
SELECT s.series_id, coalesce(s.last_ts, now()), 10 + (s.series_id %% 7), coalesce(s.last_ts, now()) - s.period, 10
FROM series s;
INSERT INTO ingest_file (path, source_id, status, rows_read, rows_loaded) VALUES ('raw/bench_1/tables/x.parquet', 1, 'loaded', 1, 1);
ANALYZE;
"""


def test_url() -> str:
    sys.path.insert(0, str(ROOT / "src"))
    from soca_fm import config

    url = config.value("SOCA_FM_TEST_DATABASE_URL")
    if not url:
        raise SystemExit("SOCA_FM_TEST_DATABASE_URL is not set: there is no database this script may write to.")
    if url == config.value("SOCA_FM_DATABASE_URL"):
        raise SystemExit("SOCA_FM_TEST_DATABASE_URL is the database the system runs on: refusing.")
    return url


def schema_url(url: str) -> str:
    return f"{url}{'&' if '?' in url else '?'}options=-csearch_path%3D{SCHEMA},public"


def make(args) -> None:
    import psycopg
    from alembic import command
    from alembic.config import Config

    url = test_url()
    with psycopg.connect(url, autocommit=True) as conn:
        if conn.execute("SELECT 1 FROM information_schema.schemata WHERE schema_name = %s", [SCHEMA]).fetchone():
            raise SystemExit(f'the schema "{SCHEMA}" exists: drop it first')
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    cfg.attributes.update(url=url, schema=SCHEMA)
    command.upgrade(cfg, "head")
    params = {"entities": args.entities, "live": args.live, "years": args.years}
    with psycopg.connect(url, options=f"-c search_path={SCHEMA},public", autocommit=True) as conn:
        for name, statement in (("registry", FILL), ("seven days", RECENT), ("thirty years", HISTORY), ("after", AFTER)):
            t0 = time.perf_counter()
            for part in statement.split(";\n"):
                if part.strip():
                    conn.execute(part, params)
            print(f"{name}: {time.perf_counter() - t0:.1f} s")
        for view in ("obs_1h", "obs_1d"):               # as after the maintenance run of plan 06
            t0 = time.perf_counter()
            conn.execute(f"CALL public.refresh_continuous_aggregate('{SCHEMA}.{view}', NULL, NULL)")
            print(f"{view}: {time.perf_counter() - t0:.1f} s")
        counts = conn.execute("SELECT (SELECT count(*) FROM entity), (SELECT count(*) FROM series), (SELECT count(*) FROM obs)").fetchone()
    print("entities, series, observations:", *counts)


def drop(args) -> None:
    import psycopg

    with psycopg.connect(test_url(), autocommit=True) as conn:
        conn.execute(f'DROP SCHEMA IF EXISTS "{SCHEMA}" CASCADE')
    print("dropped")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("command", choices=["make", "url", "drop"])
    parser.add_argument("--entities", type=int, default=5000)
    parser.add_argument("--live", type=int, default=667, help="stations whose series have seven days of values")
    parser.add_argument("--years", type=int, default=30)
    args = parser.parse_args()
    if args.command == "url":
        print(schema_url(test_url()))
    else:
        {"make": make, "drop": drop}[args.command](args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
