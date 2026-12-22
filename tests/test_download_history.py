"""How the downloads of history go: the parts by year, and what a download does now."""

import datetime as dt
import json
import os
import time

import pytest

from soca_fm.ingest import chunks, common
from soca_fm.ingest.chunks import Chunk
from soca_fm.jobs import common as C
from soca_fm.jobs import downloads
from soca_fm.jobs.services import lanes, slug

NOW = 1_800_000_000.0
METEO = "arso_meteo --dataset halfhourly --start 2015-01-01"
MONTHLY = "arso_meteo --dataset monthly"
HYDRO = "arso_hydro --mode archive"
STATIONS = "arso_hydro --mode stations --wait-wfs 12"


def year(name, y, y2=None, **kw):
    return Chunk(name, dt.date(y, 1, 1), dt.date(y2 or y, 12, 31), **kw)


@pytest.fixture
def raw(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "RAW_DIR", tmp_path)
    return tmp_path


def write(source, name, hours_ago=0.0):
    p = common.out_path(source, name)
    p.write_bytes(b"")
    t = time.time() - hours_ago * 3600 - 60
    os.utime(p, (t, t))


def test_parts_by_year(raw):
    write("x", "a_2020", hours_ago=50)
    write("x", "b_2020", hours_ago=2)
    common.mark_empty("x", "a_2021")
    d = chunks.detail(
        "x",
        [year("a_2020", 2020), year("b_2020", 2020), year("a_2021", 2021), year("b_2021", 2021), year("a_2022", 2022, open=True)],
    )
    assert d["years"] == [[2020, 2, 2, 0, 0], [2021, 2, 0, 1, 0], [2022, 1, 0, 0, 1]]  # year, parts, here, empty, open
    assert (d["total"], d["here"], d["empty"], d["open"], d["missing"], d["undated"]) == (5, 2, 1, 1, 1, 0)
    assert d["hours"][0] == 1 and d["hours"][2] == 1 and sum(d["hours"]) == 2  # the empty answer is progress too


def test_what_is_missing_is_what_the_supervisor_counts(raw):
    write("x", "a_2020")
    parts = [year("a_2020", 2020), year("a_2021", 2021), year("a_2022", 2022, open=True)]
    done, total, still_open = chunks.progress("x", parts)
    assert chunks.detail("x", parts)["missing"] == total - done - still_open == 1


def test_a_closed_part_without_its_last_days_is_missing_here_and_for_the_supervisor(raw):
    """D-135: files of 18 December, seen in January, and one that cannot be had whole yet."""
    dec18, jan3 = dt.datetime(2026, 12, 18, 12).timestamp(), dt.date(2027, 1, 3)
    late = dt.timedelta(days=60)
    parts = [
        year("cut", 2026),
        year("whole", 2026),
        year("later", 2026, settle=late),
        year("not_yet", 2026, settle=late),
        year("old", 2025),
        year("now", 2027, open=True),
    ]
    for name in ("cut", "later", "old"):
        write("x", name)
        os.utime(common.out_path("x", name), (dec18, dec18))
    write("x", "whole")
    t = dt.datetime(2027, 1, 2, 12).timestamp()
    os.utime(common.out_path("x", "whole"), (t, t))
    d = chunks.detail("x", parts, today=jan3)
    done, total, still_open = chunks.progress("x", parts, today=jan3)
    assert (d["here"], d["open"], d["missing"]) == (3, 2, 1) == (done, still_open, total - done - still_open)
    assert d["years"] == [[2025, 1, 1, 0, 0], [2026, 4, 2, 0, 1], [2027, 1, 0, 0, 1]]
    assert [c.name for c in chunks.todo("x", parts, today=jan3) if c.name == "cut"] == ["cut"]


def test_a_part_of_several_years_and_one_without_dates(raw):
    write("x", "all")
    d = chunks.detail("x", [year("all", 2019, 2021), Chunk("station_7")])
    assert [y[:3] for y in d["years"]] == [[2019, 1, 1], [2020, 1, 1], [2021, 1, 1]]
    assert d["total"] == 2 and d["undated"] == 1 and d["missing"] == 1


def test_an_open_part_under_the_older_name_is_here_and_says_of_when(raw):
    write("x", "p1_19500102_20261210", hours_ago=72)
    write("x", "p1_19500102_20261211", hours_ago=48)
    write("x", "p10_19500102_20261211", hours_ago=1)  # another point: not taken for the first
    now_open = year("p1_19500102", 1950, 1951, open=True, supersedes=("p1_19500102_????????",))
    d = chunks.detail("x", [now_open])
    assert (d["here"], d["open"], d["missing"], d["open_here"]) == (1, 0, 0, 1)
    assert time.time() - d["as_of"] == pytest.approx(48 * 3600 + 60, abs=30)
    assert sum(d["hours"]) == 0
    closed = Chunk("p1_19500102", now_open.start, now_open.end, False, supersedes=now_open.supersedes)
    assert chunks.detail("x", [closed])["missing"] == 1  # the older file does not hold all of a closed part


# ------------------------------------------------------------------ what a download does now
def parts(total=10, here=4, open=0, empty=0, hours=(), years=()):
    return {
        "total": total,
        "here": here,
        "empty": empty,
        "open": open,
        "missing": total - here - open - empty,
        "undated": 0,
        "open_here": 0,
        "as_of": None,
        "last": NOW - 600,
        "hours": [*hours, *[0] * (24 - len(hours))],
        "years": [list(y) for y in years],
    }


@pytest.fixture
def written(tmp_path, monkeypatch):
    """Writes the records of the scheduler and gives the answer, by command."""
    monkeypatch.setattr(C, "JOBS", tmp_path)
    monkeypatch.setattr(C, "STATE", tmp_path / "state.json")
    monkeypatch.setattr(common, "CACHE_DIR", tmp_path / "cache")
    (tmp_path / "cache" / "job_status").mkdir(parents=True)

    def write_all(down, detail=None, commands=None, notes=()):
        known = {c: {"total": p["total"]} for c, p in (detail or {}).items()} | (commands or {})
        C.STATE.write_text(json.dumps({"at": NOW - 5, "downloads": down}), encoding="utf-8")
        (tmp_path / "plan.json").write_text(
            json.dumps({"at": NOW, "commands": known, "detail": detail or {}}), encoding="utf-8"
        )
        for n in notes:
            (tmp_path / "cache" / "job_status" / f"{n['pids'][0]}.json").write_text(json.dumps(n), encoding="utf-8")
        answer = downloads.history(NOW)
        assert answer["age_s"] == 5 and answer["planned_at"] == NOW
        return {d["command"]: d for d in answer["downloads"]}

    return write_all


def running(pid, hours=30.0, **kw):
    return {"state": "running", "pid": pid, "last_start": NOW - hours * 3600, "last_write": NOW - 300, **kw}


def test_a_process_that_only_waits_is_not_called_working(written):
    turn = {"pids": [2, 20], "state": "queued", "why": "queued behind another ARSO backfill", "since": NOW - 90000, "until": None}
    down = {"pids": [3, 30], "state": "waiting", "why": "GIS server is down", "since": NOW - 3600, "until": NOW + 3600}
    got = written(
        {METEO: running(1), MONTHLY: {"state": "queued"}, HYDRO: running(2), STATIONS: running(3)},
        {METEO: parts(hours=(5, 4)), MONTHLY: parts(here=0), HYDRO: parts()},
        {STATIONS: None},
        [turn, down],
    )
    assert got[METEO]["activity"] == "working"
    assert (got[MONTHLY]["activity"], got[MONTHLY]["behind"]) == ("queued", slug(METEO))
    assert (got[HYDRO]["activity"], got[HYDRO]["behind"], got[HYDRO]["since"]) == ("turn", slug(METEO), NOW - 90000)
    s = got[STATIONS]
    assert (s["group"], s["activity"], s["until"], s["why"]) == ("unfinished", "provider", NOW + 3600, "GIS server is down")
    assert s["parts"] is None and s["years"] == []


def test_a_short_wait_for_the_turn_and_a_note_of_another_process_do_not_count(written):
    short = {"pids": [1], "state": "queued", "why": "queued, another ARSO job is working", "since": NOW - 60, "until": None}
    old = {"pids": [2], "state": "queued", "why": "queued", "since": NOW - 90 * 3600, "until": None}  # before this run
    got = written({METEO: running(1), HYDRO: running(2)}, {METEO: parts(), HYDRO: parts()}, notes=[short, old])
    assert got[METEO]["activity"] == got[HYDRO]["activity"] == "working"


def test_the_end_is_a_span_between_the_speed_of_the_day_and_of_now(written):
    d = written({METEO: running(1)}, {METEO: parts(total=100, here=20, hours=(6, 6, 6, 0, 6))})[METEO]
    assert (d["per_hour_day"], d["per_hour_lately"]) == (1.0, 6.0)
    assert d["ends_from"] == pytest.approx(NOW + 80 / 6 * 3600) and d["ends_to"] == pytest.approx(NOW + 80 * 3600)
    few = written({METEO: running(1)}, {METEO: parts(hours=(1, 1))})[METEO]  # two parts are no speed
    assert few["per_hour_day"] is None and few["ends_from"] is None and few["ends_to"] is None
    young = written({METEO: running(1, hours=0.5)}, {METEO: parts(hours=(9,))})[METEO]
    assert young["per_hour_day"] is None  # what came before this run is not its speed


def test_only_the_one_that_works_has_an_end(written):
    d = written({METEO: {"state": "queued", "last_start": NOW - 9e4}}, {METEO: parts(hours=(9, 9, 9))})[METEO]
    assert d["activity"] == "queued" and d["ends_from"] is None and d["per_hour_day"] is None


def test_stuck_and_silent(written):
    got = written(
        {
            METEO: {"state": "waiting", "next": NOW + 60, "stalls": 3, "last_exit": 1, "last_error": "quota"},
            HYDRO: running(2, last_write=NOW - 3 * 3600),
            MONTHLY: {"state": "waiting", "next": NOW + 60, "stalls": 1},
        },
        {METEO: parts(), HYDRO: parts(), MONTHLY: parts()},
    )
    m = got[METEO]
    assert (m["activity"], m["stuck"], m["until"], m["last_error"], m["failed"]) == ("retry", True, NOW + 60, "quota", True)
    assert (got[HYDRO]["activity"], got[HYDRO]["stuck"]) == ("silent", True)
    assert got[MONTHLY]["stuck"] is False


def test_finished_is_judged_by_the_parts(written):
    got = written(
        {
            METEO: {"state": "complete", "last_exit": 1, "last_error": "2 chunk(s) failed"},
            MONTHLY: {"state": "complete"},
            HYDRO: {"state": "complete"},
        },
        {METEO: parts(here=7, open=2, empty=1), MONTHLY: parts(here=9)},
        {HYDRO: None},
    )
    assert (got[METEO]["group"], got[METEO]["failed"], got[METEO]["activity"]) == ("finished", True, None)
    assert got[MONTHLY]["group"] == "unfinished"  # whatever the supervisor calls it
    assert got[HYDRO]["group"] == "unknown"  # no plan: not called finished


def test_a_plan_with_an_error_is_shown(written):
    d = written({METEO: {"state": "complete"}}, {}, {METEO: {"error": "KeyError: 'id'"}})[METEO]
    assert d["group"] == "unfinished" and d["plan_error"] == "KeyError: 'id'" and d["parts"] is None


def test_without_any_record_every_download_is_listed(tmp_path, monkeypatch):
    monkeypatch.setattr(C, "JOBS", tmp_path)
    monkeypatch.setattr(C, "STATE", tmp_path / "state.json")
    monkeypatch.setattr(common, "CACHE_DIR", tmp_path / "cache")
    answer = downloads.history(NOW)
    assert answer["age_s"] is None and answer["planned_at"] is None
    assert [d["command"] for d in answer["downloads"]] == [c for commands in lanes().values() for c in commands]


def test_every_download_and_its_source_have_a_name_in_both_languages():
    for lang in ("en", "sl"):
        file = common.PROJECT_ROOT / "web" / "src" / "i18n" / "locales" / f"{lang}.json"
        names = json.loads(file.read_text(encoding="utf-8"))["ops"]["history"]
        for command in (c for commands in lanes().values() for c in commands):
            assert names["what"].get(slug(command)), f"{lang}: ops.history.what.{slug(command)}"
            assert names["source"].get(command.split()[0]), f"{lang}: ops.history.source.{command.split()[0]}"
