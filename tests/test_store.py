"""The access layer of plan 04: pool, COPY, frames, the job queue, the admin tool."""

import datetime as dt

import pytest

psycopg = pytest.importorskip("psycopg")

from soca_fm import config  # noqa: E402
from soca_fm.store import admin, db as store_db, jobs  # noqa: E402
from soca_fm.store.queries import system  # noqa: E402

UTC = dt.timezone.utc


def test_copy_rows_and_frames(db):
    t0 = dt.datetime(2026, 12, 20, tzinfo=UTC)
    rows = [(7, t0 + dt.timedelta(minutes=10 * i), float(i), 0) for i in range(1000)] + [(8, t0, None, 4)]
    assert store_db.copy_rows(db, "obs", ["series_id", "ts", "value", "flag"], rows) == 1001
    df = store_db.fetch_df(
        "SELECT series_id, count(*) AS n, max(value) AS top, min(ts) AS first FROM obs WHERE series_id = ANY (%s) GROUP BY 1 ORDER BY 1",
        [[7, 8]],
        conn=db,
    )
    assert list(df.columns) == ["series_id", "n", "top", "first"]
    assert df.n.tolist() == [1000, 1] and df.top[0] == 999.0 and df["first"][0] == t0
    hourly = store_db.fetch_df(
        "SELECT bucket('1 hour', ts) AS ts, avg(value) AS mean FROM obs WHERE series_id = %(s)s GROUP BY 1 ORDER BY 1 LIMIT 1",
        {"s": 7},
        conn=db,
    )
    assert hourly["mean"][0] == 2.5
    with pytest.raises(psycopg.errors.UniqueViolation):  # the same instant of a series twice
        store_db.copy_rows(db, "obs", ["series_id", "ts", "value"], [(7, t0, 1.0)])


def test_the_pool_reads_the_settings(db_schema, monkeypatch):
    monkeypatch.setenv("SOCA_FM_DATABASE_URL", db_schema.url)
    config.reload()
    try:
        with store_db.connect() as conn:
            assert conn.execute("SELECT 1").fetchone() == (1,)
        assert store_db.fetch_df("SELECT 2 AS two").two.tolist() == [2]
        assert "timescaledb" in system.extensions() and system.server_version().startswith("17")
    finally:
        store_db.close()
        monkeypatch.undo()
        config.reload()


def test_no_database_named_is_said_plainly(monkeypatch):
    monkeypatch.setenv("SOCA_FM_DATABASE_URL", "")
    config.reload()
    try:
        with pytest.raises(RuntimeError, match="SOCA_FM_DATABASE_URL"):
            store_db.pool()
    finally:
        monkeypatch.undo()
        config.reload()


def test_what_the_database_says_about_itself(db):
    assert system.revision(db) == "0023"
    tables = {t["name"]: t for t in system.tables(db)}
    assert tables["obs"]["hypertable"] and not tables["series"]["hypertable"] and "alembic_version" not in tables


def _job(conn, job_id):
    return conn.execute("SELECT status, attempts, run_after > now(), error, locked_by FROM job WHERE job_id = %s", [job_id]).fetchone()


def test_job_order_and_end(db):
    late = jobs.enqueue("q", "k", {"n": 1}, run_after=dt.datetime.now(UTC) + dt.timedelta(hours=1), conn=db)
    second = jobs.enqueue("q", "k", {"n": 2}, conn=db)
    urgent = jobs.enqueue("q", "k", {"n": 3}, priority=1, conn=db)
    job = jobs.claim("q", "w1", conn=db)
    assert job["job_id"] == urgent and job["payload"] == {"n": 3} and job["locked_by"] == "w1"
    assert jobs.finish(urgent, {"ok": True}, conn=db) and not jobs.finish(urgent, conn=db)
    assert jobs.claim("q", "w1", conn=db)["job_id"] == second
    assert jobs.claim("q", "w1", conn=db) is None, "a job that is not due yet is not handed out"
    assert _job(db, late)[0] == "queued" and db.execute("SELECT result FROM job WHERE job_id = %s", [urgent]).fetchone()[0] == {"ok": True}


def test_a_failed_job_is_tried_again_with_a_wait_then_given_up(db):
    job_id = jobs.enqueue("q", "k", {}, max_attempts=2, conn=db)
    jobs.claim("q", "w", conn=db)
    assert jobs.fail(job_id, "boom", conn=db) == "queued"
    assert _job(db, job_id) == ("queued", 1, True, "boom", None)
    assert jobs.claim("q", "w", conn=db) is None  # waits for its next attempt
    db.execute("UPDATE job SET run_after = now() WHERE job_id = %s", [job_id])
    assert jobs.claim("q", "w", conn=db)["attempts"] == 2
    assert jobs.fail(job_id, "boom again", conn=db) == "failed"
    assert _job(db, job_id)[:2] == ("failed", 2) and jobs.fail(job_id, "late", conn=db) is None


def test_jobs_of_a_silent_worker_return_to_the_queue(db):
    stale, fresh = jobs.enqueue("q", "k", {"n": 1}, conn=db), jobs.enqueue("q", "k", {"n": 2}, conn=db)
    jobs.claim("q", "gone", conn=db)
    jobs.claim("q", "alive", conn=db)
    db.execute("UPDATE job SET locked_at = now() - interval '2 hours' WHERE job_id = %s", [stale])
    assert jobs.reap_stale(30, conn=db) == 1
    assert _job(db, stale)[0] == "queued" and _job(db, fresh)[0] == "running"


def test_the_same_work_is_not_queued_twice(db):
    first = jobs.enqueue("q", "k", {}, dedupe_key="alert:7:opened", conn=db)
    assert first and jobs.enqueue("q", "k", {}, dedupe_key="alert:7:opened", conn=db) is None
    jobs.claim("q", "w", conn=db)
    assert jobs.enqueue("q", "k", {}, dedupe_key="alert:7:opened", conn=db) is None  # also while it runs
    jobs.finish(first, conn=db)
    assert jobs.enqueue("q", "k", {}, dedupe_key="alert:7:opened", conn=db)  # done: may be asked for again
    assert jobs.enqueue("q", "k", {}, conn=db) and jobs.enqueue("q", "k", {}, conn=db)  # no key, no limit


def test_database_secrets_are_made_once_and_never_shown(tmp_path, monkeypatch, caplog):
    for name in ("SOCA_FM_DB_PORT", "SOCA_FM_DATABASE_OWNER_URL", "SOCA_FM_DATABASE_URL", "SOCA_FM_DATABASE_RO_URL"):
        monkeypatch.delenv(name, raising=False)
    f = tmp_path / "secrets.env"
    f.write_text("SOCA_FM_ROLE=sentinel", encoding="utf-8")  # no line end: ours must not join it
    names = admin.write_secrets(f)
    assert names == sorted(
        ["SOCA_FM_DB_ADMIN_PASSWORD", "SOCA_FM_DATABASE_OWNER_URL", "SOCA_FM_DATABASE_URL", "SOCA_FM_DATABASE_RO_URL", "SOCA_FM_TEST_DATABASE_URL"]
    )
    got = config.parse_env(f.read_text(encoding="utf-8"))
    assert got["SOCA_FM_ROLE"] == "sentinel" and got["SOCA_FM_DATABASE_URL"].startswith("postgresql://twin_app:")
    password = lambda name: psycopg.conninfo.conninfo_to_dict(got[name])["password"]  # noqa: E731
    assert password("SOCA_FM_TEST_DATABASE_URL") == password("SOCA_FM_DATABASE_OWNER_URL") != password("SOCA_FM_DATABASE_URL")
    assert got["SOCA_FM_TEST_DATABASE_URL"].endswith("@127.0.0.1:5432/twin_test")
    assert not any(password(n) in caplog.text for n in got if n.endswith("_URL"))
    before = f.read_text(encoding="utf-8")
    assert admin.write_secrets(f) == [] and f.read_text(encoding="utf-8") == before
