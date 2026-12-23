"""D-192: means of values that came late are made at night, within limits, and standing still is said."""

import datetime as dt
import http.server
import threading
import time

import pandas as pd
import pytest

from soca_fm.jobs import supervisor as S
from soca_fm.jobs.services import SERVICES, Service
from soca_fm.store import stale
from test_loader import data, store, write  # noqa: F401  (fixtures)

UTC = dt.UTC
FREE = {"busy": lambda: None, "pause_s": 0}


def load(name, start, values, key="goriva:1:95", source="goriva"):
    from soca_fm.store import loader

    t = pd.Timestamp(start, tz="UTC")
    df = pd.DataFrame({"series_id": key, "timestamp": [t + pd.Timedelta(minutes=20 * i) for i in range(len(values))],
                       "value": values})  # fmt: skip
    loader.load_file(write(source, name, df), source)


def settle(conn):
    """As on sentinel: the views know everything up to now, and only their own window is refreshed by itself."""
    for view in stale.OWN:
        conn.execute("CALL refresh_continuous_aggregate(%s::regclass, NULL, now() - interval '1 day')", [view])


def recent():
    return dt.datetime.now(UTC).replace(tzinfo=None) - dt.timedelta(days=2)


def test_late_values_of_an_old_month_appear_in_both_means(store):  # noqa: F811
    load("now", recent(), [1.0])
    load("a", "2023-05-03", [1.0, 2.0, 3.0])
    with store.connect(autocommit=True) as conn:
        settle(conn)
        assert stale.stale_months(conn) == []
        load("late", "2023-05-20", [4.0, 6.0])
        means = "SELECT mean, n FROM {} WHERE ts >= '2023-05-20' AND ts < '2023-05-21'"
        assert conn.execute(means.format("obs_1h")).fetchall() == []  # stored, but no mean knows it
        policy = "CALL refresh_continuous_aggregate('obs_1h', now() - interval '3 days', now() - interval '1 hour')"
        conn.execute(policy)  # the view's own refresh does not reach it
        assert conn.execute(means.format("obs_1h")).fetchall() == []
        may = dt.date(2023, 5, 1)
        assert stale.stale_months(conn) == [("obs_1h", may), ("obs_1d", may)]
        r = stale.night(conn, **FREE)
        assert (r["done"], r["left"], r["why"]) == (2, 0, "all done")
        for view in stale.OWN:
            assert conn.execute(means.format(view)).fetchall() == [(5.0, 2)]
        assert stale.night(conn, **FREE)["done"] == 0  # nothing is done twice


def test_newest_first_and_only_so_much_a_night(store):  # noqa: F811
    load("now", recent(), [1.0])
    with store.connect(autocommit=True) as conn:
        settle(conn)
        for m in ("2021-03", "2023-05", "2022-07"):
            load(m, f"{m}-10", [1.0, 2.0])
        months = [m for _, m in stale.stale_months(conn)]
        assert months[0] == dt.date(2023, 5, 1) and months[-1] == dt.date(2021, 3, 1)
        assert stale.night(conn, busy=lambda: "backup", pause_s=0)["why"] == "backup is running"
        assert stale.night(conn, minutes=-1, **FREE)["done"] == 0
        pulled = threading.Event()
        pulled.set()
        assert stale.night(conn, pulled=pulled, **FREE)["why"] == "the API got slow"
        conn.execute("CALL refresh_continuous_aggregate('obs_1h', '2023-05-01', '2023-06-01')")
        assert len(stale.stale_months(conn)) == 5  # what was refreshed by hand is off the list
        r = stale.night(conn, rows=1, **FREE)
        assert (r["done"], r["left"]) == (1, 4)
        assert stale.night(conn, **FREE)["left"] == 0 == len(stale.stale_months(conn))


def test_the_days_the_views_refresh_themselves_are_left_to_them(store):  # noqa: F811
    now = dt.datetime.now(UTC)
    load("old", "2023-05-03", [1.0])
    load("now", recent(), [1.0])
    with store.connect(autocommit=True) as conn:
        settle(conn)
        load("yesterday", (now - dt.timedelta(days=2)).replace(tzinfo=None), [1.0])
        assert stale.stale_months(conn) == []
        load("last week", (now - dt.timedelta(days=12)).replace(tzinfo=None), [1.0])
        assert {v for v, _ in stale.stale_months(conn)} == {"obs_1h"}


def test_thinned_months_keep_their_means(store, monkeypatch):  # noqa: F811
    monkeypatch.setattr(stale, "FEW", 5)
    load("now", recent(), [1.0])
    load("a", "2023-05-03", [float(i) for i in range(60)])
    with store.connect(autocommit=True) as conn:
        settle(conn)
        before = conn.execute("SELECT ts, mean, n FROM obs_1h WHERE ts < '2024-01-01' ORDER BY ts").fetchall()
        conn.execute("DELETE FROM obs WHERE ts < '2024-01-01' AND extract(minute FROM ts) <> 0")
        r = stale.night(conn, **FREE)
        assert (r["done"], r["kept"], r["left"]) == (0, 2, 0)
        assert conn.execute("SELECT ts, mean, n FROM obs_1h WHERE ts < '2024-01-01' ORDER BY ts").fetchall() == before


def test_a_list_that_moved_ends_the_job_cleanly(store, tmp_path, monkeypatch, caplog):  # noqa: F811
    import psycopg

    monkeypatch.setattr(stale.jobs, "JOBS", tmp_path)
    monkeypatch.setattr(stale.maintenance, "_connect", lambda url: store.connect(autocommit=True))
    monkeypatch.setattr(stale, "brake", lambda conn: __import__("contextlib").nullcontext(threading.Event()))
    load("now", recent(), [1.0])

    def gone(conn):
        try:
            conn.execute("SELECT * FROM _timescaledb_catalog.not_there")
        except psycopg.errors.UndefinedTable as e:
            raise stale.ListChanged("gone") from e

    monkeypatch.setattr(stale, "stretches", gone)
    assert stale.main([]) == 0 and "tried with 2.32.3" in caplog.text
    monkeypatch.setattr(S.C, "JOBS", tmp_path)
    assert "keeps its list" in S.means_problem(time.time())["stale_means"]["text"]


def test_the_brake_cancels_what_runs():
    class Slow(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_error(503)

        def log_message(self, *a):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Slow)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    cancelled = threading.Event()
    conn = type("C", (), {"cancel": lambda self: cancelled.set()})()
    try:
        with stale.brake(conn, f"http://127.0.0.1:{server.server_port}/", every_s=0.01) as pulled:
            assert cancelled.wait(10) and pulled.is_set()
    finally:
        server.shutdown()


def test_work_that_is_left_is_no_problem_but_standing_still_is(tmp_path, monkeypatch):
    monkeypatch.setattr(S.C, "JOBS", tmp_path)
    day = 86400.0
    assert S.means_problem(0) == {}
    for d in range(12):  # many nights with work left
        stale.note({"done": 5, "left": 300, "kept": 0, "why": "75 minutes are over"}, 1e9 + d * day)
        assert S.means_problem(1e9 + d * day) == {}
    for d in range(12, 20):
        stale.note({"done": 0, "left": 300, "kept": 0, "why": "the API got slow"}, 1e9 + d * day)
    assert S.means_problem(1e9 + 17 * day) == {}
    p = S.means_problem(1e9 + 19 * day)["stale_means"]
    assert p["level"] == "warning" and "the API got slow" in p["text"]
    stale.note({"done": 0, "left": 0, "why": "all done"}, 1e9 + 20 * day)
    assert S.means_problem(1e9 + 40 * day) == {}


def test_months_left_on_purpose_never_warn(tmp_path, monkeypatch):
    monkeypatch.setattr(S.C, "JOBS", tmp_path)
    for d in range(9):  # only thinned months are left, night after night
        stale.note({"done": 0, "left": 0, "kept": 4, "why": "all done"}, 1e9 + d * 86400)
    assert S.means_problem(1e9 + 8 * 86400) == {} == S.means_problem(1e9 + 30 * 86400)


def test_a_month_made_again_lately_waits_behind_the_others():
    now = dt.datetime(2027, 1, 20, 1, 30, tzinfo=UTC)

    def month(text):
        return ("obs_1h", dt.date.fromisoformat(text + "-01"))

    todo = [month(m) for m in ("2027-01", "2026-12", "2023-05", "2023-04", "1960-01")]
    made = {"obs_1h 2026-12": "2027-01-19", "obs_1h 2023-05": "2027-01-19", "obs_1h 2023-04": "2027-01-10"}
    got = [f"{d:%Y-%m}" for _, d in stale.in_turn(todo, made, now)]
    assert got == ["2027-01", "2026-12", "2023-04", "1960-01", "2023-05"]


def test_every_month_gets_its_turn_while_an_archive_writes_to_the_same_ones(tmp_path, monkeypatch):
    monkeypatch.setattr(stale.jobs, "JOBS", tmp_path)
    busy = [("obs_1h", dt.date(y, m, 1)) for y in (2023, 2022) for m in range(12, 0, -1)]  # stale again every day
    old, made, day = [("obs_1h", dt.date(1960, m, 1)) for m in range(12, 0, -1)], {}, 0
    while old and day < 30:
        now = dt.datetime(2027, 1, 20, tzinfo=UTC) + dt.timedelta(days=day)
        tonight = stale.in_turn(sorted(busy + old, key=lambda m: m[1], reverse=True), made, now)[:10]
        old = [m for m in old if m not in tonight]
        result = {"done": 10, "left": 9, "why": "", "made": {**made, **{stale._name(m): str(now.date()) for m in tonight}}}
        made, day = stale.note(result, now.timestamp())["made"], day + 1
    assert day == 4  # 36 months, 10 a night


def test_jobs_with_an_hour_of_their_own():
    def at(*a):
        return dt.datetime(*a).timestamp()

    wed = at(2026, 12, 23, 15)
    day = Service("d", "x", 1440, at="01:30", late=2880)
    assert S.next_due(day, {"known": wed}, wed + 9e4) == at(2026, 12, 24, 1, 30)
    assert S.next_due(day, {"last_start": at(2026, 12, 24, 1, 30)}, 0) == at(2026, 12, 25, 1, 30)
    assert S.next_due(day, {"last_start": None}, wed) == wed  # interrupted, or asked for: at once
    assert not S.problems(day, {"known": wed}, wed + 86400, 0.0)  # new: not late before its time
    assert S.problems(day, {"known": wed}, wed + 3 * 86400, 0.0)
    week = Service("a", "x", 7 * 1440, at="Thu 03:10")
    assert S.next_due(week, {"known": wed}, wed) == at(2026, 12, 24, 3, 10)
    assert S.next_due(week, {"last_start": wed}, 0) == at(2026, 12, 31, 3, 10)  # by hand the day before
    month = Service("b", "x", 30 * 1440, at="3 13:00")
    assert S.next_due(month, {"last_start": at(2027, 1, 3, 13)}, 0) == at(2027, 2, 3, 13)
    assert S.next_due(month, {"last_start": at(2027, 2, 3, 13)}, 0) == at(2027, 3, 3, 13)
    with pytest.raises(ValueError):
        S.next_slot("Thursday 03:10", wed)
    assert all(S.next_slot(s.at, wed) > wed for s in SERVICES if s.at)
