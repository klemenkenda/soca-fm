"""Job scheduler: when things run, what counts as a problem, what is mailed, which holes the backup fills."""
import json
import urllib.error
import time
import types

import pytest

from soca_fm.jobs import alerts, child, common as C, pull_backup as B, services, supervisor as S
from soca_fm.jobs.__main__ import main
from soca_fm.jobs.services import BROKEN, SERVICES, Service, lanes, service_of

H = 3600


@pytest.fixture
def jobdir(tmp_path, monkeypatch):
    for k, v in {"JOBS": tmp_path, "RUNS": tmp_path / "runs", "STATE": tmp_path / "state.json", "LOGS": tmp_path / "logs",
                 "CONTROL": tmp_path / "control", "HISTORY": tmp_path / "history.jsonl"}.items():
        monkeypatch.setattr(C, k, v)
    return tmp_path


def test_registry():
    names = [s.name for s in SERVICES]
    assert len(names) == len(set(names)) and not BROKEN
    assert all(s.feeds for s in SERVICES if s.critical)          # a lost gap must be noticed per feed
    assert service_of("eles").name == "eles" and service_of("eles --what grid,lines") is None
    assert service_of("traffic  --what nap --loop-minutes 15").name == "traffic_nap"
    one_off = [c for cmds in lanes().values() for c in cmds]
    assert "arso_meteo --dataset monthly" in one_off and not any(c.split()[0] in ("entsoe", "gie", "borzen") for c in one_off)
    assert len({S.slug(c) for c in one_off}) == len(one_off)
    assert not [c for c in one_off if service_of(c)]             # a command is a service or queued, not both


def test_the_connectors_declare_what_ran_before_plan_09():
    """Built from SPEC, the scheduler runs the services and queues it ran from services.py and bulk.py:
    same job names (records and alerts continue), same commands, periods, limits and machines."""
    import dataclasses
    import json
    from pathlib import Path
    before = json.loads((Path(__file__).parent / "fixtures" / "scheduler_before_plan09.json").read_text(encoding="utf-8"))
    now = {s.name: dataclasses.asdict(s) for s in SERVICES if s.name not in ("tes_emissions", "register_health", "register_stations", "register_plants", "stale_means", "road_breaks", "registry", "loader", "loader_reconcile", "lake", "api", "peer_status", "rules", "notify", "forecast", "event_counts", "meteoalarm", "scenarios", "arso_wells", "arso_rivers", "arso_meteo_main", "sistat_refresh", "eurostat_refresh", "sensor_community_live", "pc_fvg", "geosphere", "ehyd", "bike_share", "cerknica", "river_travel", "power_cuts", "lpt_parking", "firms", "firms_history", "erviss", "entsoe_hourly", "icon_eu", "forecast_trial", "gurs_etn", "energy_charts", "pis_permits", "drinking_water", "eea_aq_recent", "cmems_recent", "gee_recent", "eo_sites_recent", "nasa_power_recent", "open_meteo_recent", "cdse_stats_recent", "copernicus_points_recent", "battery", "battery_solar", "assist", "chat", "celje_cuts", "eimv", "maribor_air", "posocje", "siwn", "ovf_soil", "dhmz", "gorenjska_bike", "styria_hydro", "sensware", "sora_quality", "airport_reports", "port_koper", "completeness", "completeness_night", "training_data")}   # new with plans 05, 06, 07, 08, 11, 12, 13, 14 and 15
    expected = {s["name"]: s for s in before["services"]}
    # changed on purpose since (D-092): the forecasts read the newest ECMWF run, so it is asked for every
    # half hour, to today, with the 12 UTC run of the last days
    ecmwf = expected["ecmwf_opendata"]
    ecmwf.update(args=ecmwf["args"].replace("--hours 0 ", "--hours 0 --recent-hours 12 "), every=30.0, late=360.0)
    # (D-117): air quality is the last hour, every hour; the seven days only fill what it missed and are not watched
    arso = expected["arso_live"]["feeds"]
    arso["aq_latest"] = 180.0
    del arso["aq"]
    # (D-125): ELES every quarter of an hour, for the last two days
    expected["eles_slovenija"].update(every=15.0, late=360.0)
    # (D-118): groundwater
    arso["wells"] = 150.0
    expected["arso_live"]["title"] = "ARSO air quality, weather, rivers and groundwater"
    # the buoy Vida every day, in place of a download that ended on the day it was made
    buoy = now.pop("nib_buoy")
    assert (buoy["args"], buoy["every"], buoy["late"]) == ("soca_fm.ingest nib_buoy", 1440.0, 4320.0)
    assert not any(s.pop("at") for s in now.values())            # a fixed hour (D-192): none of these has one
    assert now == expected
    # daily and monthly of ARSO's archive before the long half-hourly one (24 December 2026)
    meteo = before["lanes"]["noauth:arso_meteo"]
    before["lanes"]["noauth:arso_meteo"] = [meteo[i] for i in (0, 2, 5, 4, 1, 3)]
    # Sentinel-1 and 5P come from Earth Engine (D-019)
    before["lanes"]["credentials:cdse"] = ["cdse_stats --products s2_ndvi"]
    before["lanes"]["noauth:geosphere"] = ["geosphere history"]  # new (D-131)
    before["lanes"]["noauth:arso_hydro"].remove("arso_hydro --mode recent")   # the job arso_rivers now (D-141)
    del before["lanes"]["noauth:nib_buoy"]                       # a daily job now
    before["lanes"]["noauth:stats_energy"].remove("energy_charts")   # a daily job now (D-179)
    before["lanes"]["noauth:river_quality"] = ["river_quality archive"]   # new (D-182)
    before["lanes"]["noauth:posocje"] = ["posocje days"]          # new (D-221)
    queues = lanes()
    assert {k: sorted(v) for k, v in queues.items()} == {k: sorted(v) for k, v in before["lanes"].items()}
    for key, cmds in before["lanes"].items():                    # one connector's commands keep their order
        for name in {c.split()[0] for c in cmds}:
            assert [c for c in queues[key] if c.split()[0] == name] == [c for c in cmds if c.split()[0] == name]


def test_a_download_taken_out_of_the_code_ends_its_process(jobdir, monkeypatch):
    """One that waits in a queue would otherwise start its work days after it was given up."""
    s = S.Supervisor.__new__(S.Supervisor)
    s.plan, s.procs, stopped = {"commands": {"kept": {}}}, {}, []
    s.down = {"gone --a": {"state": "running", "last_start": 5.0, "pid": 7}, "ended --b": {"state": "idle", "last_start": 5.0}}
    monkeypatch.setattr(S, "lanes", lambda: {})
    monkeypatch.setattr(s, "replan", lambda now: None)
    monkeypatch.setattr(s, "follow", lambda job, d, now: d["state"] == "running")
    monkeypatch.setattr(s, "stop", lambda job, d: stopped.append((job, d["pid"])))
    s.downloads(10.0)
    assert stopped == [(S.slug("gone --a"), 7)] and s.down == {}


@pytest.fixture
def queue(jobdir, monkeypatch):
    """A queue of three downloads, and a second one; ``look()`` is a round of the supervisor, begun anew each time."""
    lanes = {"q": ["src --a", "src --b", "src --c"], "other": ["else --d"]}
    monkeypatch.setattr(S, "lanes", lambda: lanes)
    monkeypatch.setattr(services, "lanes", lambda: lanes)
    monkeypatch.setattr(S.Supervisor, "replan", lambda self, now: None)
    monkeypatch.setattr(S.Supervisor, "look", lambda self: None)
    monkeypatch.setattr(S.Supervisor, "follow", lambda self, job, d, now: d["state"] == "running")
    monkeypatch.setattr(S.C, "kill", lambda pid: None)
    q = types.SimpleNamespace(plan={"commands": {}}, down={}, now=1000.0, started=[])
    q.plan["commands"] = {c: {"done": 0, "total": 5, "open": 0} for cmds in lanes.values() for c in cmds}
    monkeypatch.setattr(S.Supervisor, "start", lambda self, job, args: q.started.append(args.split(" ", 1)[1]))

    def look():
        s = S.Supervisor.__new__(S.Supervisor)                                   # a new process: only the files stay
        s.plan, s.procs, s.rows, s.down = q.plan, {}, [], json.loads(json.dumps(q.down))
        q.now += 60
        s.downloads(q.now)
        q.down = s.down
        return {c: d["state"] for c, d in s.down.items()}

    q.look = look
    return q


def test_a_single_download_can_be_paused_and_the_others_go_on(queue):
    assert main(["pause", "src --a"]) == 0 and main(["pause", S.slug("src --c")]) == 0    # by its command, by its job name
    assert queue.look() == {"src --a": "paused", "src --b": "running", "src --c": "paused", "else --d": "running"}
    queue.down["src --b"].update(state="idle", last_start=1.0, last_end=queue.now, last_exit=1, writes=0)  # it failed
    got = queue.look()
    assert got["src --b"] == "waiting" and got["src --a"] == got["src --c"] == "paused"   # nobody takes its place
    queue.plan["commands"]["src --b"]["done"] = 5
    assert queue.look()["src --b"] == "complete" and queue.started == ["src --b", "else --d"]
    assert main(["resume", "src --a"]) == 0 and queue.look()["src --a"] == "running"


def test_all_resumed_leaves_the_single_ones_paused_and_the_other_way_round(queue):
    main(["pause", "downloads"]), main(["pause", "src --a"])
    assert set(queue.look().values()) == {"paused"} and queue.started == []
    main(["resume", "src --a"])
    assert set(queue.look().values()) == {"paused"}                              # all are still held
    main(["pause", "src --a"]), main(["resume", "downloads"])
    assert queue.look()["src --a"] == "paused" and queue.started == ["src --b", "else --d"]


def test_a_running_download_is_ended_by_its_own_pause_only(queue):
    assert queue.look()["src --a"] == "running"
    main(["pause", "src --a"])
    queue.look()
    got = queue.look()
    assert got["src --a"] == "paused" and got["src --b"] == "running" and got["else --d"] == "running"


def test_a_pause_under_a_wrong_name_is_refused(queue, capsys):
    assert main(["pause", "src --a", "src --typo"]) == 2 and "src --typo" in capsys.readouterr().err
    assert not list(S.C.CONTROL.glob("pause-*"))                                 # nothing was done by half
    (S.C.CONTROL / "pause-gone").touch()                                         # its job is no more in the code
    assert main(["resume", "gone"]) == 0 and not list(S.C.CONTROL.glob("pause-*"))
    assert main(["resume", "typo"]) == 2


def test_the_status_says_which_download_is_paused_by_its_own_name(queue, capsys):
    main(["pause", "src --a"])
    queue.look()
    S.C.write_json(S.C.STATE, {"at": queue.now, "host": "x", "role": "sentinel", "jobs": {}, "downloads": queue.down, "alerts": {"open": {}}})
    main(["status"])
    lines = capsys.readouterr().out.splitlines()
    assert [("resume dl_src_a" in x, x.split()[0]) for x in lines if "src --a" in x or "src --b" in x] == [(True, "paused"), (False, "running")]


def test_a_connector_that_cannot_be_loaded_is_a_critical_problem(jobdir, monkeypatch):
    monkeypatch.setitem(S.BROKEN, "nap", "ImportError: no module named x")
    monkeypatch.setattr(S, "services", lambda role: [])
    monkeypatch.setattr(S.Supervisor, "live", lambda self, now: None)
    monkeypatch.setattr(S.Supervisor, "downloads", lambda self, now: None)
    monkeypatch.setattr(S.Supervisor, "surroundings", lambda self, now: {})
    monkeypatch.setattr(S.Supervisor, "save", lambda self, now: None)
    seen = {}
    sup = S.Supervisor("sentinel")
    monkeypatch.setattr(sup.alerts, "update", lambda found: seen.update(found))
    monkeypatch.setattr(sup.alerts, "mail", lambda *a, **k: None)
    sup.tick()
    assert seen["import:nap"]["level"] == "critical"


def test_due_and_retry():
    s = Service("x", "soca_fm.ingest x", every=720)
    assert S.next_due(s, {}, 100) == 100
    assert S.next_due(s, {"last_start": 1000, "last_end": 1500}, 0) == 1000 + 720 * 60
    assert S.next_due(s, {"last_start": 1000, "last_end": 1500, "fails": 1}, 0) == 1500 + 300
    assert S.next_due(s, {"last_start": 1000, "last_end": 1500, "fails": 9}, 0) == 1500 + 3600
    assert S.run_ok({"exit": 0, "errors": 2, "writes": 5}) and not S.run_ok({"exit": 0, "errors": 1, "writes": 0})


def test_problems():
    now = 1e6
    s = Service("f", "soca_fm.ingest f", every=15, kind="loop", critical=True, feeds={"a": 50, "b": 50})
    j = {"feeds": {"a": now - 60, "b": now - 2 * H}}
    p = S.problems(s, j, now, 0)["stale:f"]
    assert p["level"] == "critical" and "1 of 2" in p["title"] and p["text"].startswith("b: nothing for 120 min")
    assert S.problems(s, j, now, now - 600) == {}                # just restarted: give it time
    assert S.problems(s, {**j, "paused": True}, now, 0) == {}
    e = Service("e", "soca_fm.ingest e", every=720)
    assert S.problems(e, {"last_ok": now - 13 * H}, now, 0) == {}
    assert S.problems(e, {"last_ok": now - 20 * H}, now, 0)["late:e"]["level"] == "warning"
    assert S.problems(e, {"last_ok": now - 90 * H}, now, 0)["late:e"]["level"] == "critical"


def test_download_backoff():
    d = {"last_end": 0.0, "last_start": -5, "last_exit": 0, "writes": 0, "plan": {"done": 1, "total": 9, "open": 0}}
    S.Supervisor.judge(d)
    assert d["not_before"] == 1 * H and S.left(d) == 8
    S.Supervisor.judge(d)
    assert d["not_before"] == 6 * H
    d["writes"] = 3                                              # it got further: soon again
    S.Supervisor.judge(d)
    assert d["not_before"] == 0.5 * H
    once = {"last_end": 0.0, "last_start": -5, "last_exit": 0, "plan": None}
    S.Supervisor.judge(once)
    assert S.left(once) == 0


def test_mail_once_then_solved(jobdir, monkeypatch):
    sent = []
    monkeypatch.setattr(alerts, "send", lambda sub, body: sent.append((sub, body)) or True)
    a, p = alerts.Alerts(), {"level": "critical", "title": "nap: no new data", "text": "x"}
    a.update({"k": p, "w": {"level": "warning", "title": "late", "text": "y"}})
    a.mail("url"), a.mail("url")
    assert len(sent) == 1 and "nap" in sent[0][0] and "late" in sent[0][1]
    a = alerts.Alerts(a.dump())                                  # survives a restart
    a.update({})
    a.last_mail = 0
    a.mail("url"), a.mail("url")
    assert len(sent) == 2 and "solved" in sent[1][0] and "late" not in sent[1][1]


def test_failed_mail_is_repeated(jobdir, monkeypatch):
    def broken(*_):
        raise OSError("no route")
    monkeypatch.setattr(alerts, "send", broken)
    a = alerts.Alerts()
    a.update({"k": {"level": "critical", "title": "t", "text": "x"}})
    a.mail("url")
    assert a.mail_error and a.open["k"]["mailed"] is None


class Asked:
    """A made-up assistant: says ``answer`` once it is given."""

    def __init__(self, answer=None):
        self.answer, self.started, self.stopped = answer, [], 0

    def on(self):
        return True

    def start(self, key):
        self.started.append(key)

    def text(self):
        return self.answer

    def stop(self):
        self.stopped += 1


@pytest.fixture
def waiting(jobdir, monkeypatch):
    """Alerts with one critical problem and a clock that the test moves."""
    sent, clock = [], [1e9]
    monkeypatch.setattr(alerts, "send", lambda sub, body: sent.append((sub, body)) or True)
    monkeypatch.setattr(alerts.time, "time", lambda: clock[0])
    a = alerts.Alerts()
    a.assessor = Asked()
    a.update({"k": {"level": "critical", "title": "nap: no new data", "text": "x"}})
    return a, sent, clock


def test_a_mail_goes_with_the_assessment_when_it_is_there(waiting):
    a, sent, clock = waiting
    a.mail("url")
    assert sent == [] and a.assessor.started == ["k"]
    clock[0] += 15
    a.assessor.answer = "Assessment: wait"
    a.mail("url"), a.mail("url")
    assert len(sent) == 1 and sent[0][1].startswith("Assessment: wait\n\nNeeds attention") and len(a.assessor.started) == 1
    assert "awaited" not in a.open["k"] and a.open["k"]["mailed"]


def test_a_mail_goes_without_the_assessment_after_half_a_minute(waiting):
    a, sent, clock = waiting
    a.mail("url")
    clock[0] += 15
    a.mail("url")
    assert sent == []
    clock[0] += 15
    a.mail("url")
    assert len(sent) == 1 and "No assessment by the assistant: no answer came in time." in sent[0][1]
    assert "nap: no new data" in sent[0][1] and a.assessor.stopped


def test_a_restart_does_not_begin_the_wait_again(waiting):
    a, sent, clock = waiting
    a.mail("url")
    b = alerts.Alerts(json.loads(json.dumps(a.dump())))
    b.assessor = Asked()
    clock[0] += 30
    b.mail("url")
    assert len(sent) == 1 and b.assessor.started == []


def test_a_problem_that_ends_in_the_wait_is_still_told(waiting):
    a, sent, _ = waiting
    a.mail("url")
    a.update({})
    a.mail("url")
    assert len(sent) == 1 and "solved: nap" in sent[0][0]


def test_a_text_does_not_stand_above_another_problem(waiting, monkeypatch):
    a, sent, clock = waiting
    a.assessor.answer = "about k"
    good = alerts.send

    def broken(*_):
        raise OSError("no route")

    a.mail("url")
    monkeypatch.setattr(alerts, "send", broken)
    a.mail("url")
    assert a.mail_error and a.said == "about k"
    a.update({"other": {"level": "critical", "title": "the disk is full", "text": "x"}})
    monkeypatch.setattr(alerts, "send", good)
    clock[0] += 601
    a.mail("url")
    assert len(sent) == 1 and "the disk is full" in sent[0][1] and "about k" not in sent[0][1]
    assert "what it was asked about has changed" in sent[0][1] and "nap: no new data" in sent[0][1]


def test_the_same_key_later_is_another_problem(waiting):
    a, sent, clock = waiting
    a.mail("url")
    a.assessor.answer = "about the first"
    a.update({})
    clock[0] += 5
    a.update({"k": {"level": "critical", "title": "nap: no new data", "text": "x"}})
    a.mail("url")
    assert len(sent) == 1 and "about the first" not in sent[0][1]


def test_a_problem_that_joins_in_the_wait_does_not_begin_it_again(waiting):
    a, sent, clock = waiting
    a.mail("url")
    clock[0] += 15
    a.update({k: {"level": "critical", "title": k, "text": "x"} for k in ("k", "l")})
    a.assessor.answer = "About: k"
    a.mail("url")
    assert len(sent) == 1 and sent[0][1].startswith("About: k") and a.assessor.started == ["k"]


def test_short_problems_in_a_row_do_not_put_the_mail_off(waiting):
    a, sent, clock = waiting
    for n in range(4):
        a.mail("url")
        clock[0] += 10
        a.update({f"n{n}": {"level": "critical", "title": f"n{n}", "text": "x"}})
    a.mail("url")
    assert sent and clock[0] - 1e9 <= 40


def test_a_problem_that_falls_and_rises_is_asked_about_again(waiting):
    a, sent, clock = waiting
    a.mail("url")
    p = {"title": "nap: no new data", "text": "x"}
    a.update({"k": {**p, "level": "warning"}})
    assert "awaited" not in a.open["k"]
    clock[0] += 3600
    a.update({"k": {**p, "level": "critical"}})
    a.mail("url")
    assert sent == [] and a.assessor.started == ["k", "k"]


def test_whatever_fails_in_the_assistant_the_mail_goes(waiting):
    a, sent, _ = waiting

    def broken(key):
        raise OSError("no memory")

    a.assessor.start = broken
    a.mail("url")
    assert len(sent) == 1 and "nap: no new data" in sent[0][1]


def test_with_the_database_down_nobody_is_asked(waiting):
    a, sent, _ = waiting
    a.update({"database": {"level": "critical", "title": "The database does not answer", "text": "x"}})
    a.mail("url")
    assert len(sent) == 1 and a.assessor.started == [] and "the database does not answer" in sent[0][1]


def test_several_problems_are_one_question_and_a_failed_mail_asks_no_second(waiting, monkeypatch):
    a, sent, clock = waiting
    a.update({k: {"level": "critical", "title": k, "text": "x"} for k in ("k", "l")})
    a.mail("url")
    assert a.assessor.started == [None]
    a.assessor.answer = "said"
    good = alerts.send

    def broken(*_):
        raise OSError("no route")

    monkeypatch.setattr(alerts, "send", broken)
    a.mail("url")
    monkeypatch.setattr(alerts, "send", good)
    clock[0] += 601
    a.mail("url")
    assert len(sent) == 1 and sent[0][1].startswith("said") and len(a.assessor.started) == 1


def test_the_assessor_starts_a_program_and_reads_what_it_wrote(jobdir, monkeypatch):
    import subprocess
    import sys

    from soca_fm.jobs import assessment

    (jobdir / "logs").mkdir(exist_ok=True)
    real, seen = subprocess.Popen, []

    def popen(cmd, **kw):
        seen.append(cmd)
        return real([sys.executable, "-X", "utf8", "-c", "print('Vir molči')"], **kw)

    monkeypatch.setattr(assessment.subprocess, "Popen", popen)
    a = assessment.Assessor()
    a.start("download:x --all")
    a.proc.wait(30)
    assert a.text() == "Vir molči" and seen[0][-2:] == ["mail", "--key=download:x --all"]
    monkeypatch.setenv("SOCA_FM_ASSIST_ON", "")
    assert not a.on()


def test_child_feeds(jobdir):
    assert child.feed_of("_polls/weather_drsi1_103000") == "weather_drsi1"
    assert child.feed_of("20261219/vms_20261219T103000.gz") == "vms"
    assert child.feed_of("nap_20261219T1030") == "nap" and child.feed_of("dem_20261219") == "dem"


def test_start_follow_and_death(jobdir, monkeypatch):
    """A real child process: recorded, seen as running, noticed when it disappears, seen when it ends."""
    monkeypatch.setenv("SOCA_FM_DATA_DIR", str(jobdir / "data"))
    sup = S.Supervisor("sentinel")
    runs = jobdir / "data" / "jobs" / "runs"
    monkeypatch.setattr(C, "RUNS", runs)
    j = {"state": "running", "last_start": time.time()}

    def until(cond):
        end = time.time() + 60
        while time.time() < end and not cond():
            time.sleep(0.3)
        assert cond()
    sup.start("t1", "http.server 0 --bind 127.0.0.1")
    until(lambda: (runs / "t1.json").exists())
    assert sup.follow("t1", j, time.time()) and j["pid"]
    sup2 = S.Supervisor("sentinel")                              # a restarted supervisor adopts it
    assert sup2.follow("t1", dict(j), time.time())
    C.kill(j["pid"])
    until(lambda: not sup.follow("t1", j, time.time()))
    assert j["state"] == "idle" and j["last_start"] is None      # = start again at once
    k = {"state": "running", "last_start": time.time()}
    sup.start("t2", "platform")
    until(lambda: not sup.follow("t2", k, time.time()))
    assert k["last_exit"] == 0 and k["last_ok"]


def test_holes_filled_from_backup():
    q = 900
    assert B.missing([0, q, 2 * q], [400, 1300], q, 2 * q + 60) == []
    assert B.missing([0, 4 * q], [q + 100, 2 * q + 100], q, 5 * q) == [q + 100, 2 * q + 100]
    assert B.missing([0], [q], q, q + 60) == [] and B.missing([0], [q], q, 3 * q) == [q]
    assert B.missing([], [q], q, 9 * q) == []
    assert B.parse("nap/_polls/20261219/weather_dars_103000.parquet")[0] == "nap/_polls/weather_dars"
    k, t = B.parse("nap/files/20261219/vms_20261219T103000.gz")
    assert k == "nap/files/vms" and B.period(k) == 3600 and t == B.parse("nap/_polls/20261219/x_103000.parquet")[1]
    assert B.parse("traffic/files/nap/20261219/counters_20261219T1030.geojson.gz") == ("traffic/files/nap/counters", t)
    assert B.parse("traffic/nap_20261219T1030.parquet") == ("traffic/nap", t)
    assert B.parse("arso_live/files/aq/20261219/aq_20261219T1030.xml.gz")[0] == "arso_live/files/aq/aq"
    theirs = [f"nap/_polls/20261219/wind_{h:02d}1000.parquet" for h in range(8, 13)]
    ours = [f"nap/_polls/20261219/wind_{x}.parquet" for x in ("080000", "081500", "083000", "110000", "111500")]
    assert B.choose(theirs, ours, t + 45 * 60) == [theirs[1], theirs[2]]
    # taken once: not again, even when the merge of the day has dropped its rows for ours (22 Dec)
    assert B.choose(theirs, ours, t + 45 * 60, {theirs[1]}) == [theirs[2]]
    # ARSO's seven days only fill what the last hour missed: none of their polls is a hole of ours
    aq = [f"arso_live/_polls/20261219/aq_20261219T{h:02d}05.parquet" for h in range(6, 12)]
    gz = [f"arso_live/files/aq/20261219/aq_20261219T{h:02d}05.xml.gz" for h in range(6, 12)]
    assert B.choose(aq + gz, [aq[0], gz[0]], t + 12 * 3600) == []


def test_warnings_sentinel_missed_are_taken_in_order():
    def at(hm):
        return f"meteoalarm/files/20261222/warnings_20261222T{hm}00.json.gz"

    def t(hm):
        return B.parse(at(hm))[1]
    a, ab, c = {"a"}, {"a", "b"}, {"c"}
    # sentinel was away from 08:00 to 12:00. b came and went meanwhile: both changes are needed, or b would stay
    ours, now = {t("0700"): a}, t("1300")
    assert B.choose_warnings({at("0704"): a, at("0900"): ab, at("1000"): a}, ours, now)[0] == [at("0900"), at("1000")]
    # both machines up: atena sees the same changes a little earlier or later, nothing is taken
    both = {t("0700"): a, t("0900"): ab}
    assert B.choose_warnings({at("0704"): a, at("0856"): ab}, both, now) == ([], [at("0704"), at("0856")])
    # too fresh to tell: looked at again next time
    assert B.choose_warnings({at("1250"): c}, both, now) == ([], [])
    assert B.choose_warnings({at("0900"): c}, {}, now)[0] == []         # nothing before our first poll


def test_warnings_from_the_backup_reach_the_loader(tmp_path, monkeypatch):
    import gzip
    from soca_fm.ingest import common
    monkeypatch.setattr(common, "RAW_DIR", tmp_path)

    def blob(*ids):
        return gzip.compress(json.dumps({"warnings": [{"alert": {"identifier": i}} for i in ids]}).encode())
    names = [f"meteoalarm/files/20261222/warnings_20261222T{x}00.json.gz" for x in ("0700", "0900", "1000")]
    (tmp_path / names[0]).parent.mkdir(parents=True)
    (tmp_path / names[0]).write_bytes(blob("a"))
    there, asked, told = {names[1]: blob("a", "b"), names[2]: blob("a")}, [], []
    monkeypatch.setattr(B, "fetch", lambda paths: asked.append(paths) or [(p, there[p]) for p in paths])
    monkeypatch.setattr(common, "note_events_file", lambda source, path, content=None: told.append(path.name))
    now = B.parse(names[2])[1] + 2 * H
    n, seen = B.fill_warnings(names[1:], [], now)
    assert n == 2 and told == [n_.rsplit("/", 1)[1] for n_ in names[1:]] and (tmp_path / names[1]).exists()
    assert B.fill_warnings(names[1:], seen, now) == (0, seen) and len(asked) == 1          # nothing is fetched twice


def test_late_polls_merge_into_the_day_table(tmp_path, monkeypatch):
    import datetime as dt
    import pandas as pd
    from soca_fm.ingest import common, nap
    monkeypatch.setattr(common, "RAW_DIR", tmp_path)
    monkeypatch.delenv("SOCA_FM_NO_COMPACT", raising=False)
    t = pd.Timestamp("2026-12-18T10:00Z")

    def poll(k, stamp):
        d = nap.Nap().root / "20261218"
        d.mkdir(parents=True, exist_ok=True)
        pd.DataFrame({"series_id": ["a"], "timestamp": [t + pd.Timedelta(hours=k)], "value": [float(k)],
                      "fetched": [t + pd.Timedelta(hours=k)]}).to_parquet(d / f"wind_{stamp}.parquet")
    poll(0, "100000")
    nap.Nap().compact(dt.date(2026, 12, 19))
    poll(1, "110000")                                            # arrives after the day was merged
    nap.Nap().compact(dt.date(2026, 12, 19))
    assert len(pd.read_parquet(common.out_path("nap", "wind_20261218"))) == 2
    # an earlier poll of a measurement that is in the table (from the backup): the later one stays
    d = nap.Nap().root / "20261218"
    d.mkdir(parents=True)
    pd.DataFrame({"series_id": ["a"], "timestamp": [t + pd.Timedelta(hours=1)], "value": [-1.0],
                  "fetched": [t]}).to_parquet(d / "wind_100500.parquet")
    nap.Nap().compact(dt.date(2026, 12, 19))
    assert sorted(pd.read_parquet(common.out_path("nap", "wind_20261218"))["value"]) == [0.0, 1.0]


def test_history_files_are_not_fetched_daily(tmp_path, monkeypatch):
    import datetime as dt
    from soca_fm.ingest import common
    monkeypatch.setattr(common, "RAW_DIR", tmp_path)
    end = dt.date(2026, 12, 19)
    assert common.current_end("p", "daily_", end) == end
    for e in ("20261101", "20261210", "20261212"):
        (common.source_dir("p") / f"daily_SI1_19810101_{e}.parquet").touch()
    assert common.current_end("p", "daily_", end) == dt.date(2026, 12, 12)
    assert common.current_end("p", "daily_", dt.date(2027, 2, 1)) == dt.date(2027, 2, 1)


def test_atena_takes_over_when_sentinel_is_silent(jobdir, monkeypatch):
    def nobody(url, timeout):
        raise urllib.error.URLError("refused")
    monkeypatch.setattr(S, "SITE", "http://site.example")
    monkeypatch.setattr(S.urllib.request, "urlopen", nobody)
    sup = S.Supervisor("atena")
    arso = next(s for s in SERVICES if s.name == "arso_live")
    assert sup.waits_for_peer(arso)
    for _ in range(3):
        sup.ask_sentinel(1000.0)
    assert sup.waits_for_peer(arso)                                  # a short hiccup is no outage
    sup.ask_sentinel(1000.0)
    assert not sup.waits_for_peer(arso) and "sentinel is down" == sup.surroundings(1001.0)["peer"]["title"]


def test_atena_judges_by_the_age_of_sentinels_data():
    good = {"wells": 60, "aq_latest": 50 * 60, "aq_daily": 5 * H, "meteo": 35 * 60, "hydro": 60}
    assert S.silent_feeds({"arso_live": good}, []) == {}                # a poll that is a little late is none
    assert S.silent_feeds({"arso_live": {**good, "meteo": 20 * 60}}, []) == {}        # asked every 10 min: one without news is none
    assert S.silent_feeds({"arso_live": {**good, "meteo": 46 * 60}}, []) == {"arso_live": ["meteo"]}
    assert S.silent_feeds({"arso_live": {**good, "aq_latest": None}}, []) == {"arso_live": ["aq_latest"]}          # never got it
    assert S.silent_feeds({"arso_live": {"meteo": 60}}, []) == {"arso_live": ["aq_latest", "aq_daily", "hydro", "wells"]}
    assert S.silent_feeds({}, []) is None                               # sentinel does not say
    assert S.silent_feeds({"arso_live": {**good, "meteo": 9 * H}}, ["arso_live"]) == {} == S.silent_feeds({}, ["arso_live"])


def test_arso_paused_reads_the_gate(tmp_path, monkeypatch):
    from soca_fm.ingest import common
    from soca_fm.jobs import report
    monkeypatch.setattr(common, "CACHE_DIR", tmp_path)
    assert not report.arso_paused(1000.0)                               # no request yet
    (tmp_path / "arso_net.json").write_text(json.dumps({"paused_until": 2000.0, "reason": "HTTP 403"}))
    assert report.arso_paused(1000.0) and not report.arso_paused(2001.0)
    (tmp_path / "arso_net.json").write_text("{")
    assert report.arso_paused(1000.0)                                   # not known: leave ARSO alone


def test_sentinel_says_when_it_last_stored_values_not_when_something_answered(jobdir, tmp_path, monkeypatch):
    import pandas as pd
    from soca_fm.ingest import arso_live, common
    from soca_fm.jobs import report
    monkeypatch.setattr(common, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(report, "arso_paused", lambda now: False)
    assert report.feeds_age() == {}                                     # nothing known: atena then collects
    poller, state = arso_live.Live(), {"feeds": {}}
    monkeypatch.setattr(poller, "fetch", lambda feed: b"<data/>")
    row = {"series_id": ["arso:obs:X:t"], "timestamp": [pd.Timestamp("2026-12-22", tz="UTC")], "value": [1.0]}
    monkeypatch.setattr(poller, "parse", lambda feed, payload, at: (pd.DataFrame(row if feed == "hydro" else {}), []))
    assert poller.poll(["meteo", "hydro"], state, due_only=False) == {"meteo": 0, "hydro": 1}
    assert list((tmp_path / "raw/arso_live/files/meteo").rglob("*.gz"))         # an answer was kept, without values
    ages = report.feeds_age()["arso_live"]
    assert ages["meteo"] is None and ages["aq_latest"] is None and 0 <= ages["hydro"] < 60
    assert report.feeds_paused() == []
    (jobdir / "control").mkdir(exist_ok=True)
    (jobdir / "control" / "pause-arso_live").touch()
    assert report.feeds_paused() == ["arso_live"]                       # by a person
    (jobdir / "control" / "pause-arso_live").unlink()
    monkeypatch.setattr(report, "arso_paused", lambda now: True)        # refused by ARSO: atena must not be next
    assert report.feeds_paused() == ["arso_live"]


def test_atena_takes_over_single_feeds_and_gives_them_back(jobdir, monkeypatch):
    from soca_fm.ingest import arso_live, cli
    sup, started, stopped = S.Supervisor("atena"), [], []
    arso = next(s for s in SERVICES if s.name == "arso_live")
    monkeypatch.setattr(S, "services", lambda role: [arso])
    monkeypatch.setattr(sup, "by_hand", lambda args: None)
    monkeypatch.setattr(sup, "start", lambda job, args: started.append(args))
    monkeypatch.setattr(sup, "follow", lambda name, j, now: j.get("state") == "running")
    real_stop = sup.stop
    monkeypatch.setattr(sup, "stop", lambda name, j: (stopped.append(j.get("duty")), real_stop(name, j)))
    monkeypatch.setattr(C, "kill", lambda pid: None)

    def step(now, peer):
        sup.peer = {"ok": True, **peer}
        sup.live(now)
        return sup.jobs["arso_live"]

    assert step(1000.0, {})["standby"] and not started
    j = step(1100.0, {"silent": {"arso_live": ["meteo"], "nap": ["wind"]}})
    assert not j["standby"] and started == [arso.args + " --feeds meteo"] and j["watched_from"] == 1100.0
    step(1200.0, {"silent": {"arso_live": ["meteo"]}})
    assert len(started) == 1                                            # the same feeds: it goes on
    # the feeds it did not take are not its problem; the one it took is
    late = {"feeds": {"meteo": 0}}
    assert S.problems(sup.duty(arso), late, 1e6, 0)["stale:arso_live"]["title"].endswith("1 of 1 feeds")
    step(1300.0, {"silent": {"arso_live": ["hydro", "meteo"]}})      # one more: started again with both
    assert started[1:] == [arso.args + " --feeds meteo,hydro"] and len(stopped) == 1
    step(1400.0, {"blind": S.BLIND, "silent": {"arso_live": ["meteo"]}})   # nothing is known of sentinel: all feeds
    assert started[2:] == [arso.args] and len(stopped) == 2
    j = step(1500.0, {})
    assert j["standby"] and len(stopped) == 3 and len(started) == 3 and "duty" not in j
    assert len(j.get("restarts", [])) < S.CRASHES                       # changes of duty are no crashes
    assert step(1600.0, {"silent": {"arso_live": ["unknown"]}})["standby"]     # a feed this code does not know
    command = started[1].split("soca_fm.ingest arso_live ")[1].split()
    assert cli.parse_command(arso_live, command)[1].only == ("meteo", "hydro")
    sentinel = S.Supervisor("sentinel")
    sentinel.peer = {"ok": True, "silent": {"arso_live": ["meteo"]}}
    assert sentinel.duty(arso) is arso


def test_atena_asks_the_api_for_sentinels_sign_of_life_and_the_old_site_if_it_must(monkeypatch):
    import http.server
    import threading

    answers = {}

    class Site(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            status, body = answers.get(self.path, (404, {}))
            raw = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def log_message(self, *a):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Site)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    site = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        answers.update({"/api/v1/ready": (200, {"status": "ok", "supervisor_age_s": 12.5}), "/api/jobs": (200, {"age_s": 99})})
        assert S.sentinel_says(site) == (12.5, None)               # an API that says nothing of the feeds
        # the database is down: the API still says how the supervisor is, with status 503
        answers["/api/v1/ready"] = (503, {"status": "unavailable", "supervisor_age_s": 700})
        assert S.sentinel_says(site)[0] == 700
        answers["/api/v1/ready"] = (200, {"status": "ok", "supervisor_age_s": None})
        assert S.sentinel_says(site)[0] is None                    # the API knows of no supervisor: that is the answer
        # an API that does not say it yet, none at all, or one the site cannot reach: the old address
        for old in ((200, {"status": "ok"}), (404, {}), (502, {})):
            answers["/api/v1/ready"] = old
            assert S.sentinel_says(site) == (99, None)
        del answers["/api/jobs"]
        with pytest.raises(urllib.error.HTTPError):
            S.sentinel_says(site)
        monkeypatch.setattr(S, "SITE", site)
        answers.update({"/api/v1/ready": (200, {"supervisor_age_s": 5})})
        sup = S.Supervisor("atena")
        sup.ask_sentinel(1000.0)
        assert sup.peer["ok"] and sup.peer["why"] is None and sup.peer["seen"] == 1000.0
        answers["/api/v1/ready"] = (200, {"supervisor_age_s": 601})
        sup.ask_sentinel(1100.0)
        assert "supervisor has stopped" in sup.peer["why"] and sup.peer["fails"] == 1
        assert sup.peer["blind"] == 2                              # it said nothing of its data, twice
        good = {"wells": 60, "aq_latest": 60, "aq_daily": 60, "meteo": 60, "hydro": 60}
        # the data decides, not the supervisor: it has stopped, but its job goes on and gets three feeds
        answers["/api/v1/ready"] = (200, {"supervisor_age_s": 9999, "feeds_age_s": {"arso_live": {**good, "meteo": 9 * H}}})
        sup.ask_sentinel(1200.0)
        assert sup.peer["blind"] == 0 and sup.peer["silent"] == {"arso_live": ["meteo"]}
        answers["/api/v1/ready"] = (502, {})
        arso = next(s for s in SERVICES if s.name == "arso_live")
        for n in range(1, S.BLIND):
            sup.ask_sentinel(1200.0 + n)
            assert sup.peer["silent"] == {"arso_live": ["meteo"]} and sup.duty(arso).args.endswith("--feeds meteo")   # as it was
        sup.ask_sentinel(1300.0)
        assert sup.duty(arso) is arso                              # nothing known for ~8 minutes: all of it
        answers["/api/v1/ready"] = (200, {"supervisor_age_s": 5, "feeds_age_s": {"arso_live": good}})
        sup.ask_sentinel(1400.0)
        assert sup.duty(arso) is None and sup.peer["ok"]
    finally:
        server.shutdown()
        server.server_close()


def test_clock_problem():
    assert S.clock_problem(None) == {} and S.clock_problem(12) == {} and S.clock_problem(-29) == {}
    assert S.clock_problem(45)["clock"]["level"] == "warning" and "ahead" in S.clock_problem(45)["clock"]["title"]
    p = S.clock_problem(-600)["clock"]
    assert p["level"] == "critical" and "behind" in p["title"]
    assert S.clock_offset(urls=("http://127.0.0.1:9/",), timeout=1) is None      # nobody answers: no alert


def test_backup_mirror_and_weekly(tmp_path):
    import datetime as dt
    from soca_fm.jobs import backup as K
    src, dst = tmp_path / "data", tmp_path / "bk"
    for rel, text in {"raw/nap/a.parquet": "1", "raw/nap/_polls/x.part": "tmp", "dashboard/series_store/big": "x" * 9,
                      "_cache/c": "c", "lake/eobs/v1/part-0000.parquet": "L", "raw/eobs/huge.nc": "22", "jobs/state.json": "{}", "private/map.csv": "p"}.items():
        (src / rel).parent.mkdir(parents=True, exist_ok=True)
        (src / rel).write_text(text)
    n = K.mirror(src, dst / "data")
    got = sorted(p.relative_to(dst / "data").as_posix() for p in (dst / "data").rglob("*") if p.is_file())
    assert got == ["jobs/state.json", "private/map.csv", "raw/eobs/huge.nc", "raw/nap/a.parquet"] and n["copied"] == 4
    assert K.mirror(src, dst / "data")["copied"] == 0                    # unchanged: nothing to do
    (src / "raw/nap/a.parquet").write_text("changed")
    (src / "jobs/state.json").unlink()
    assert K.mirror(src, dst / "data")["copied"] == 1
    assert (dst / "data/jobs/state.json").exists()                       # a delete at the source is not repeated
    assert K.mirror(src, dst / "dry", dry=True)["copied"] == 3 and not (dst / "dry").exists()
    day = dt.date(2026, 12, 19)
    w = K.weekly(src, dst, day)
    wk = dst / "weekly" / "2026-W51"
    assert w["copied"] == 2 and (wk / "raw/nap/a.parquet").read_text() == "changed" and (wk / "private/map.csv").exists()
    assert not (wk / "raw/eobs").exists() and K.weekly(src, dst, day) is None      # once a week, precious parts only
    for k in range(1, 10):
        K.weekly(src, dst, day + dt.timedelta(weeks=k))
    assert len(list((dst / "weekly").iterdir())) == K.WEEKS and not wk.exists()
    assert K.remote_listing("3\t1700000000.5\t./raw/nap/a.parquet\nbad\n") == {"raw/nap/a.parquet": (3, 1700000000.5)}
    assert K.week(dt.date(2027, 1, 1)) == "2026-W53"


def test_database_dump_is_kept_for_two_weeks(tmp_path):
    import datetime as dt
    import sys
    from pathlib import Path
    from soca_fm.jobs import backup as K
    url = "postgresql://twin_owner:s3cr%40t@127.0.0.1:5432/twin"
    cmd, env, name = K.dump_command(url, "docker exec -e PGPASSWORD -i db pg_dump")
    assert cmd[:6] == ["docker", "exec", "-e", "PGPASSWORD", "-i", "db"] and cmd[-1] == name == "twin"
    assert env == {"PGPASSWORD": "s3cr@t"} and not any("s3cr" in c for c in cmd)      # never on a command line
    assert cmd[6:] == ["pg_dump", "-h", "127.0.0.1", "-p", "5432", "-U", "twin_owner", "--no-password",
                       "-Fc", "-Z", "6", "twin"]
    with pytest.raises(ValueError):
        K.dump_command("postgresql://127.0.0.1/")
    fake = f'"{Path(sys.executable).as_posix()}" -c "import os,sys; sys.stdout.write(os.environ[\'PGPASSWORD\'])"'
    day = dt.date(2026, 12, 20)
    for k in range(K.DB_KEEP + 3):
        out = K.database(url, tmp_path, day + dt.timedelta(days=k), fake)
    assert out.read_text() == "s3cr@t" and out.name == "twin-2027-01-05.dump"
    left = K.dumps(tmp_path, "twin")
    assert len(left) == K.DB_KEEP and left[0].name == "twin-2026-12-23.dump" and left[-1] == out
    (tmp_path / "db" / "other-2026-01-01.dump").write_text("not ours")              # never touched
    broken = f'"{Path(sys.executable).as_posix()}" -c "import sys; sys.exit(3)"'
    with pytest.raises(RuntimeError, match="exit 3"):
        K.database(url, tmp_path, day + dt.timedelta(days=40), broken)
    assert len(K.dumps(tmp_path, "twin")) == K.DB_KEEP and not list((tmp_path / "db").glob("*.part"))
    assert (tmp_path / "db" / "other-2026-01-01.dump").exists()


def test_database_check(jobdir, monkeypatch):
    sup = S.Supervisor("sentinel")
    monkeypatch.setattr(sup, "check_web", lambda now: {})
    monkeypatch.setattr(sup, "check_atena", lambda now: {})
    monkeypatch.setattr(S, "clock_offset", lambda *a, **k: 0.0)
    monkeypatch.setenv("SOCA_FM_DATABASE_URL", "")
    asked = []
    monkeypatch.setattr(S, "database_problem", lambda url, timeout=5: asked.append(url) or "OperationalError: refused")
    assert "database" not in sup.surroundings(1000.0) and not asked               # no database set up: no check
    monkeypatch.setenv("SOCA_FM_DATABASE_URL", "postgresql://u:p@127.0.0.1:9/x")
    assert "database" not in sup.surroundings(1000.0) and "database" not in sup.surroundings(1030.0)
    assert len(asked) == 1                                                        # asked once a minute
    assert "database" not in sup.surroundings(1100.0)
    p = sup.surroundings(1200.0)["database"]
    assert p["level"] == "critical" and "3 failed checks" in p["text"] and "127.0.0.1" not in p["text"]
    monkeypatch.setattr(S, "database_problem", lambda url, timeout=5: None)
    assert "database" not in sup.surroundings(1300.0)                             # it answers again
    monkeypatch.undo()
    why = S.database_problem("postgresql://u:p@127.0.0.1:9/x", timeout=2)         # nothing listens there
    assert why and "127.0.0.1" not in why and "p@" not in why


def test_notices_that_wait_too_long_are_a_problem(tmp_path, monkeypatch):
    """Plan 11, step 4: the loader's lag is seen without the database, from the names of the waiting notices."""
    import datetime as dt
    monkeypatch.setattr(C, "DATA_DIR", tmp_path)
    assert S.loader_lag(1000.0) == (0, 0.0)                                       # no outbox: no loader here
    box = tmp_path / "outbox"
    (box / "done").mkdir(parents=True)
    t = dt.datetime(2026, 12, 20, 12, 0, tzinfo=dt.timezone.utc)
    for minutes in (40, 3):
        (box / f"{t - dt.timedelta(minutes=minutes):%Y%m%dT%H%M%S%f}-host-1-1.json").write_text("{}")
    (box / "20261220T100000000000-host-1-2.json.part").write_text("{}")           # being written: not waiting
    assert S.loader_lag(t.timestamp()) == (2, 40 * 60.0)
    sup = S.Supervisor("sentinel")
    monkeypatch.setattr(S, "loader_lag", lambda now: (2, 40 * 60.0))
    p = sup.check_loader(1000.0)["loader_lag"]
    assert p["level"] == "warning" and p["title"] == "The loader is 40 min behind" and p["job"] == "loader"
    monkeypatch.setattr(S, "loader_lag", lambda now: (9, 61 * 60.0))
    assert "loader_lag" in sup.check_loader(1030.0) and sup.check_loader(1030.0)["loader_lag"]["level"] == "warning"   # asked once a minute
    assert sup.check_loader(1100.0)["loader_lag"]["level"] == "critical"
    monkeypatch.setattr(S, "loader_lag", lambda now: (1, 60.0))
    assert sup.check_loader(1200.0) == {}
