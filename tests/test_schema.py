"""The schema of plan 04: the migrations and the guarantees the later plans lean on.

Needs a PostgreSQL with TimescaleDB and PostGIS: set SOCA_FM_TEST_DATABASE_URL (deploy/compose.dev.yml
gives one). Without it these tests are skipped.
"""

import threading

import pytest

psycopg = pytest.importorskip("psycopg")
pytest.importorskip("alembic")

from alembic import command  # noqa: E402

from soca_fm.store import grants, jobs  # noqa: E402

TABLES = {
    "source", "quantity", "entity_type", "entity", "entity_xref", "relation", "series",
    "flag", "obs", "series_latest", "ingest_file",
    "model", "forecast_run", "forecast_value", "forecast_score",
    "event_type", "event",
    "river_edge", "register_import", "road_edge", "hazard_zone", "pop_grid", "building", "exposure_static", "hazard_at",
    "supply_area", "supply_cell", "road_access", "road_break_run", "road_break",
    "rule", "alert", "notification", "subscription",
    "scenario", "scenario_run", "scenario_result", "job", "app_user", "api_token", "audit_log", "dashboard", "dashboard_version",
    "user_identity", "invitation", "user_session", "login_state", "source_grant",
    "user_group", "user_group_member", "org", "org_grant", "org_area", "org_part", "org_place", "org_event", "news", "news_seen", "water_place", "battery_result", "river_travel",
    "assessment", "problem_case", "assistant_replay", "chat_turn", "chat_use",
    "training_run", "training_series", "training_beside",
    "completeness", "completeness_gap", "completeness_series", "completeness_feed",
    "completeness_history", "completeness_part", "completeness_check", "completeness_runs",
    "completeness_hour", "completeness_hour_gap", "completeness_behind",
}  # fmt: skip


def _tables(conn):
    rows = conn.execute(
        "SELECT tablename FROM pg_tables WHERE schemaname = current_schema() AND tablename <> 'alembic_version'"
    ).fetchall()
    return {r[0] for r in rows}


def _hypertables(conn):
    rows = conn.execute(
        "SELECT hypertable_name FROM timescaledb_information.hypertables WHERE hypertable_schema = current_schema()"
    ).fetchall()
    return {r[0] for r in rows}


def test_migrations_build_the_schema_from_nothing(db):
    assert _tables(db) == TABLES
    assert _hypertables(db) == {"obs", "forecast_value"}
    assert db.execute("SELECT version_num FROM alembic_version").fetchone()[0] == "0044"
    assert db.execute("SELECT array_agg(flag_id ORDER BY flag_id) FROM flag WHERE masks").fetchone()[0] == [4]
    have = {r[0] for r in db.execute("SELECT extname FROM pg_extension").fetchall()}
    assert {"timescaledb", "postgis", "pg_trgm", "btree_gist"} <= have
    # nothing of ours leaked into "public"
    leaked = db.execute(
        "SELECT count(*) FROM pg_tables WHERE schemaname = 'public' AND tablename = ANY (%s)", [list(TABLES)]
    )
    assert db.execute("SELECT current_schema()").fetchone()[0] != "public" and leaked.fetchone()[0] in (0, len(TABLES))


def test_downgrade_to_nothing_and_up_again(db_schema):
    command.downgrade(db_schema.alembic, "base")
    with db_schema.connect() as conn:
        assert _tables(conn) == set()
        assert conn.execute("SELECT to_regprocedure('bucket(interval, timestamptz)')").fetchone()[0] is None
    command.upgrade(db_schema.alembic, "head")
    with db_schema.connect() as conn:
        assert _tables(conn) == TABLES and _hypertables(conn) == {"obs", "forecast_value"}


def test_upgrade_twice_changes_nothing(db_schema):
    command.upgrade(db_schema.alembic, "head")
    with db_schema.connect() as conn:
        assert conn.execute("SELECT count(*) FROM flag").fetchone()[0] == 10


def _rule(conn, code="pm10_daily"):
    return conn.execute(
        "INSERT INTO rule (code, class, kind, level, selector, params) "
        "VALUES (%s, 'hazard', 'threshold', 'warning', '{}', '{}') RETURNING rule_id",
        [code],
    ).fetchone()[0]


def _alert(conn, rule_id, subject, state="open"):
    return conn.execute(
        "INSERT INTO alert (rule_id, class, level, subject, state, opened_at, title) "
        "VALUES (%s, 'hazard', 'warning', %s, %s, now(), 'x') RETURNING alert_id",
        [rule_id, subject, state],
    ).fetchone()[0]


def test_one_open_alert_per_rule_and_subject(db):
    rule = _rule(db)
    first = _alert(db, rule, "series:1")
    db.commit()
    with pytest.raises(psycopg.errors.UniqueViolation):
        _alert(db, rule, "series:1")
    db.rollback()
    with pytest.raises(psycopg.errors.UniqueViolation):  # acknowledged is still open
        db.execute("UPDATE alert SET state = 'acknowledged' WHERE alert_id = %s", [first])
        _alert(db, rule, "series:1")
    db.rollback()
    _alert(db, rule, "series:2")  # another subject
    _alert(db, _rule(db, "pm10_hourly"), "series:1")  # another rule
    db.execute("UPDATE alert SET state = 'closed', closed_at = now() WHERE alert_id = %s", [first])
    _alert(db, rule, "series:1")  # after it closed, a new one may open
    db.commit()


def test_a_notification_goes_out_once_per_change_but_reminders_repeat(db):
    alert = _alert(db, _rule(db), "series:1")
    add = "INSERT INTO notification (alert_id, channel, recipient, what) VALUES (%s, 'mail', 'duty', %s)"
    db.execute(add, [alert, "opened"])
    db.execute(add, [alert, "reminder"])
    db.execute(add, [alert, "reminder"])
    db.commit()
    with pytest.raises(psycopg.errors.UniqueViolation):
        db.execute(add, [alert, "opened"])


def test_a_job_goes_to_exactly_one_of_two_claimers(db_schema):
    with db_schema.connect() as a, db_schema.connect() as b:
        ids = [jobs.enqueue("q", "k", {"n": n}, conn=a) for n in range(40)]
        jobs.enqueue("other", "k", {}, conn=a)
        a.commit()
        # A holds its claim in an open transaction: B must get the next job, not wait and not the same one
        one, two = jobs.claim("q", "a", conn=a), jobs.claim("q", "b", conn=b)
        assert (one["job_id"], two["job_id"]) == (ids[0], ids[1]) and one["attempts"] == 1
        a.commit()
        b.commit()

    got = {"a": [], "b": []}
    start = threading.Barrier(2)

    def work(name):
        with db_schema.connect(autocommit=True) as conn:
            start.wait()
            while job := jobs.claim("q", name, conn=conn):
                got[name].append(job["job_id"])

    threads = [threading.Thread(target=work, args=(n,)) for n in got]
    [t.start() for t in threads]
    [t.join(60) for t in threads]
    assert sorted(got["a"] + got["b"]) == ids[2:], "every job claimed once, none twice"
    assert got["a"] and got["b"]


def test_one_forecast_run_per_model_and_issue_time(db):
    model = db.execute(
        "INSERT INTO model (name, version, kind) VALUES ('m', '1', 'baseline') RETURNING model_id"
    ).fetchone()[0]
    add = "INSERT INTO forecast_run (model_id, issue_time, scenario_run_id) VALUES (%s, '2026-01-01T00:00Z', %s)"
    db.execute(add, [model, None])
    db.commit()
    with pytest.raises(psycopg.errors.UniqueViolation):  # NULL scenario runs are not distinct
        db.execute(add, [model, None])
    db.rollback()
    scenario = db.execute(
        "INSERT INTO scenario (type, title, spec, owner) VALUES ('t', 't', '{}', 'o') RETURNING scenario_id"
    ).fetchone()[0]
    run = db.execute(
        "INSERT INTO scenario_run (scenario_id, base_time) VALUES (%s, now()) RETURNING scenario_run_id", [scenario]
    ).fetchone()[0]
    db.execute(add, [model, run])  # the same issue time inside a scenario is another run
    db.execute("DELETE FROM scenario WHERE scenario_id = %s", [scenario])
    assert db.execute("SELECT count(*) FROM forecast_run").fetchone()[0] == 1  # it went with its scenario
    with pytest.raises(psycopg.errors.CheckViolation):
        db.execute("INSERT INTO forecast_value (run_id, series_id, valid_ts, q, value) VALUES (1, 1, now(), 1000, 0)")


def test_an_event_is_imported_once(db):
    source = db.execute(
        "INSERT INTO source (name, title, domain) VALUES ('s', 's', 'safety') RETURNING source_id"
    ).fetchone()[0]
    db.execute("INSERT INTO event_type (code, name_en) VALUES ('earthquake', 'Earthquake')")
    add = (
        "INSERT INTO event (type, source_id, ext_id, t_start, geom, magnitude) "
        "VALUES ('earthquake', %s, 'e1', now(), ST_SetSRID(ST_MakePoint(14.5, 46.05), 4326), %s) "
        "ON CONFLICT (source_id, ext_id) DO UPDATE SET magnitude = EXCLUDED.magnitude, last_seen = now()"
    )
    db.execute(add, [source, 2.1])
    db.execute(add, [source, 2.3])
    assert db.execute("SELECT count(*), max(magnitude) FROM event").fetchone() == (1, 2.3)
    near = "SELECT count(*) FROM event WHERE geom && ST_MakeEnvelope(13, 45, 17, 47, 4326)"
    assert db.execute(near).fetchone()[0] == 1


def test_buckets_of_time(db):
    row = db.execute(
        "SELECT bucket('1 hour', '2026-12-20T10:47:00Z'), bucket('1 day', '2026-12-20T10:47:00Z')"
    ).fetchone()
    assert [t.isoformat() for t in row] == ["2026-12-20T10:00:00+00:00", "2026-12-20T00:00:00+00:00"]


def test_rights_of_the_application_and_the_read_only_role(db):
    roles = {
        r[0]
        for r in db.execute(
            "SELECT rolname FROM pg_roles WHERE rolname = ANY (%s)", [[grants.APP_ROLE, grants.RO_ROLE]]
        )
    }
    if roles != {grants.APP_ROLE, grants.RO_ROLE}:
        pytest.skip("the roles of an installation do not exist here (python -m soca_fm.store.admin bootstrap)")
    rows = db.execute(
        # several rights in one call are true when ANY of them is held, so what must all be held is asked one by one
        """SELECT c.relname, (SELECT bool_and(has_table_privilege(%s, c.oid, r))
                              FROM unnest(ARRAY['SELECT', 'INSERT', 'UPDATE', 'DELETE']) r),
                  has_table_privilege(%s, c.oid, 'SELECT'), has_table_privilege(%s, c.oid, 'INSERT, UPDATE, DELETE, TRUNCATE')
           FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
           WHERE n.nspname = current_schema() AND c.relkind = 'r' AND c.relname <> 'alembic_version'""",
        [grants.APP_ROLE, grants.RO_ROLE, grants.RO_ROLE],
    ).fetchall()
    assert {r[0] for r in rows} == TABLES
    reads_only = {name for name, app, _, _ in rows if not app}
    assert reads_only == set(grants.OWNERS), "the application reads and writes every other table"
    for name in reads_only:
        may = [
            db.execute("SELECT has_table_privilege(%s, %s, %s)", [grants.APP_ROLE, name, right]).fetchone()[0]
            for right in ("SELECT", "INSERT, UPDATE, DELETE, TRUNCATE")
        ]
        assert may == [True, False]
    assert {name for name, _, ro, _ in rows if not ro} == set(grants.PRIVATE)
    assert not any(ro_writes for _, _, _, ro_writes in rows)
    temp = [
        db.execute("SELECT has_database_privilege(%s, current_database(), 'TEMPORARY')", [r]).fetchone()[0]
        for r in (grants.APP_ROLE, grants.RO_ROLE)
    ]
    assert temp == [True, False], "the application stages rows in temporary tables (admin bootstrap grants it)"
    for role in (grants.APP_ROLE, grants.RO_ROLE):  # no DDL, and the migration ledger is the owner's
        assert not db.execute("SELECT has_schema_privilege(%s, current_schema(), 'CREATE')", [role]).fetchone()[0]
        assert not db.execute("SELECT has_table_privilege(%s, 'alembic_version', 'INSERT')", [role]).fetchone()[0]
