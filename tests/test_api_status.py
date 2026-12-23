"""GET /status: the parts of the system in one answer, and what a visitor is not told."""

import time

import pytest

from soca_fm.api import models, status
from soca_fm.api.access import Access
from soca_fm.jobs import report, services
from test_api import V1, app, client, insider, ok, twin  # noqa: F401  (fixtures)


def snapshot(**changes):
    now = time.time()
    service = {"kind": "loop", "every": 1, "group": "system", "critical": True, "command": "x"}
    live = {"kind": "every", "every": 30, "group": "live", "critical": True}
    names = [j for _, jobs in status.COMPONENTS.values() for j in jobs]
    snap = {
        "age_s": 5.0,
        "services": {n: service for n in names}
        | {
            "arso_live": {**live, "title": "ARSO now", "command": "arso_live --loop"},
            "meters": {**live, "title": "Smart meters", "command": "sunseed --live"},
        },
        "jobs": {n: {"health": "ok", "feeds": {"heartbeat": now - 20}} for n in names}
        | {"arso_live": {"health": "ok", "last_ok": now - 60}, "meters": {"health": "ok", "last_ok": now - 60}},
        "downloads": {"eea_aq --all": {"state": "running"}, "sunseed --all": {"state": "running"}},
        "alerts": {"open": []},
    }
    return {**snap, **changes}


@pytest.fixture
def said(monkeypatch):
    """What the scheduler has written down; change it before asking."""
    box = {"snapshot": snapshot()}
    monkeypatch.setattr(report, "snapshot", lambda: box["snapshot"])
    return box


@pytest.fixture
def reader(insider):  # noqa: F811
    """Somebody who is logged in, without any grant."""
    insider.headers["Authorization"] = "Bearer reader"
    return insider


def test_a_visitor_is_sent_to_log_in(client, said):  # noqa: F811
    assert client.get(f"{V1}/status").status_code == 401
    assert client.get(f"{V1}/catalogue").status_code == 401


def test_every_job_of_the_system_has_its_place():
    placed = {j for _, jobs in status.COMPONENTS.values() for j in jobs}
    assert placed | set(status.ON_TRIAL) == {s.name for s in services.SYSTEM}
    assert not placed & set(status.ON_TRIAL)  # only the operators' page of jobs names those


def test_all_is_well(reader, said):  # noqa: F811
    body = ok(reader.get(f"{V1}/status"), models.Status)
    states = {c["id"]: c["state"] for c in body["components"]}
    assert {k for k, v in states.items() if v != "ok"} <= {
        "averages",
        "compression",
    }  # its timers have not run in a new database
    assert [p["id"] for c in body["components"] if c["id"] == "loader" for p in c["parts"]] == ["loader", "lag"]
    assert "other" not in states


def test_a_reader_is_told_the_state_but_not_the_words(reader, said):  # noqa: F811
    s = said["snapshot"]
    s["jobs"]["backup"]["health"] = "critical"
    s["alerts"]["open"] = [
        {"key": "late:backup", "job": "backup", "level": "critical", "title": "backup: no run", "text": "SECRET path"},
        {"key": "download:eea_aq --all", "job": "dl", "level": "warning", "title": "eea_aq", "text": "SECRET token"},
        {"key": "download:sunseed --all", "job": "dl2", "level": "warning", "title": "sunseed", "text": "SECRET"},
        {"key": "disk", "level": "critical", "title": "Disk almost full", "text": "SECRET disk"},
    ]
    answer = reader.get(f"{V1}/status")
    body = ok(answer, models.Status)
    by = {c["id"]: c for c in body["components"]}
    assert by["backup"]["state"] == "critical" and by["backup"]["parts"][0]["reason"] == "late"
    assert by["server"]["state"] == "critical" and by["loader"]["state"] == "ok"
    assert [p["id"] for p in by["downloads"]["parts"]] == ["eea_aq"] and by["downloads"]["count"] == 1
    assert next(x for x in body["sources"] if x["name"] == "eea_aq")["state"] == "warning"
    # nothing of the source that is not public, not even its name, and no words of the scheduler
    assert "SECRET" not in answer.text and "sunseed" not in answer.text and "Smart meters" not in answer.text
    assert body["feeds_hidden"] == 1 and [f["id"] for f in body["feeds"]] == ["arso_live"]
    assert all(p["detail"] is None for c in body["components"] for p in c["parts"])

    told = reader.get(f"{V1}/status", headers={"Authorization": "Bearer ops"})
    assert "SECRET disk" in told.text  # an operator who is logged in
    granted = ok(
        reader.get(f"{V1}/status", headers={"Authorization": "Bearer good"}), models.Status
    )  # sees the source, is not told the words
    assert granted["feeds_hidden"] == 0 and {f["id"] for f in granted["feeds"]} == {"arso_live", "meters"}


def test_a_silent_scheduler_is_red_and_its_jobs_are_not_green(reader, said):  # noqa: F811
    said["snapshot"] = snapshot(age_s=900.0)
    by = {c["id"]: c for c in ok(reader.get(f"{V1}/status"), models.Status)["components"]}
    assert by["scheduler"]["state"] == "critical" and by["scheduler"]["parts"][0]["reason"] == "silent"
    assert by["rules"]["state"] == "unknown" and by["database"]["parts"][0]["state"] == "ok"


def test_a_database_that_is_down_is_told_not_thrown(said):
    """Of the answer itself: to know who is logged in the API needs the database too."""

    def none():
        raise RuntimeError("no database")

    body = status.build(none, Access.anonymous())
    by = {c["id"]: c["state"] for c in body["components"]}
    assert by["database"] == "critical" and by["averages"] == "unknown" and body["sources"] == []


def test_means_that_are_not_made_show_with_the_averages(reader, said):  # noqa: F811
    problem = {"key": "stale_means", "job": "stale_means", "level": "warning", "title": "t", "text": "x"}
    said["snapshot"] = snapshot(alerts={"open": [problem]})
    parts = {c["id"]: c for c in ok(reader.get(f"{V1}/status"), models.Status)["components"]}["averages"]["parts"]
    states = {p["id"]: p["state"] for p in parts}
    assert states["late_values"] == "warning" and states["stale_means"] == "ok"  # the job itself ran well


def test_the_averages_are_judged_by_their_own_timer():
    import datetime as dt

    now = dt.datetime(2026, 12, 21, 12, tzinfo=dt.UTC)

    def state(minutes, run="Success"):
        last = None if minutes is None else now - dt.timedelta(minutes=minutes)
        return status._kept([{"name": "obs_1h", "every_s": 900.0, "last_ok": last, "status": run}], now)[0]["state"]

    assert [state(10), state(70), state(200), state(10, "Failed"), state(None), state(None, "Failed")] == [
        "ok",
        "warning",
        "critical",
        "warning",
        "unknown",
        "critical",
    ]
