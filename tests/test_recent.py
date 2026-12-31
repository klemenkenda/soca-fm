"""D-188: weekly and monthly jobs ask only for what is new, and say when a provider has gone silent."""

import datetime as dt
import os
import time
import types

import pandas as pd
import pytest

from soca_fm.ingest import chunks, cmems, common, eea_aq, eo_sites, gee, recent
from soca_fm.ingest.contract import default_options
from soca_fm.jobs import supervisor
from soca_fm.jobs.services import SERVICES

TODAY = dt.date(2026, 12, 24)


@pytest.fixture
def raw(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "RAW_DIR", tmp_path)
    return tmp_path


def table(values: dict, sid="a", **more) -> pd.DataFrame:
    t = pd.to_datetime(list(values), utc=True)
    return pd.DataFrame({"series_id": sid, "timestamp": t, "value": [float(v) for v in values.values()], **more})


def read(source, name):
    df = pd.read_parquet(common.out_path(source, name))
    return {f"{t:%m-%d}": v for t, v in zip(df["timestamp"], df["value"], strict=True)}


# ------------------------------------------------------------------ joining
def test_corrected_values_replace_and_missing_ones_are_taken_back():
    have = table({"2026-12-01": 1, "2026-12-10": 2, "2026-12-11": 3})
    out = recent.joined(have, table({"2026-12-10": 5, "2026-12-12": 6}), dt.date(2026, 12, 10))
    got = out.set_index(out["timestamp"].dt.day)
    assert got["value"].dropna().to_dict() == {1: 1, 10: 5, 12: 6}
    assert got.loc[11, "quality_flag"] == "invalid" and pd.isna(got.loc[11, "value"])
    # the next answer without it says nothing new
    assert recent.joined(out, table({"2026-12-10": 5, "2026-12-12": 6}), dt.date(2026, 12, 10)) is recent.SKIPPED


def test_an_answer_that_lacks_most_of_ours_changes_nothing():
    days = pd.date_range("2026-10-01", periods=60, tz="UTC")
    have = table({d: 1 for d in days})
    with pytest.raises(RuntimeError, match="lacks 59 of our 60"):
        recent.joined(have, table({days[0]: 1}), days[0])
    assert len(recent.joined(have, table({days[0]: 1}), days[0], careful=False)) == 60


# ------------------------------------------------------------------ silence and failures
def test_silence_is_reported_and_a_failed_job_does_not_ask_again(raw):
    asked = []
    newest = {"x": pd.Timestamp("2026-12-18", tz="UTC")}

    def go(day, work=lambda: asked.append(1) or ["f"]):
        opts = default_options(gee.SPEC, today=day)
        return recent.watched("gee", "j", opts, work, latest=lambda: newest, quiet={"x": 13}, again=7)

    d = dt.timedelta(days=1)
    assert go(TODAY) == ["f"] and go(TODAY + 13 * d) == ["f"]
    with pytest.raises(RuntimeError, match=r"x .newest 2026-12-18, the same since 2026-12-24"):
        go(TODAY + 14 * d)
    n = len(asked)
    for k in (14, 20):  # the scheduler's hourly tries: the same error, no request
        with pytest.raises(RuntimeError, match="longer than usual"):
            go(TODAY + k * d)
    assert len(asked) == n
    newest["x"] += 10 * d
    assert go(TODAY + 21 * d) == ["f"]

    def broken():
        asked.append(1)
        raise RuntimeError("down")

    n = len(asked)
    for k in (28, 28, 29):
        with pytest.raises(RuntimeError, match="down"):
            go(TODAY + k * d, broken)
    assert len(asked) == n + 2  # once a day


def test_a_job_that_failed_or_was_stopped_waits_for_its_hour_of_the_next_day(raw, monkeypatch):
    asked, clock = [], ["13:00"]
    monkeypatch.setattr(recent, "_clock", lambda: clock[0])

    def go(day, hour, work):
        clock[0] = hour
        opts = default_options(gee.SPEC, today=TODAY + dt.timedelta(days=day))
        return recent.watched("gee", "j", opts, work, latest=lambda: {}, quiet={}, again=28)

    def broken():
        asked.append("broken")
        raise RuntimeError("down")

    def stopped():  # the scheduler ends the process: nothing after this line is run
        asked.append("stopped")
        raise SystemExit

    def good():
        asked.append("good")
        return ["f"]

    with pytest.raises(RuntimeError, match="down"):
        go(0, "13:00", broken)
    for day, hour in ((0, "13:05"), (0, "19:40"), (1, "00:10"), (1, "03:10"), (1, "12:59")):
        with pytest.raises(RuntimeError, match="down"):
            go(day, hour, good)
    assert asked == ["broken"]
    with pytest.raises(SystemExit):
        go(1, "13:40", stopped)
    for day, hour in ((1, "18:45"), (2, "00:10"), (2, "13:39")):
        with pytest.raises(RuntimeError, match="stopped before its end"):
            go(day, hour, good)
    assert go(2, "13:40", good) == ["f"] and go(2, "13:45", good) == ["f"]
    assert asked == ["broken", "stopped", "good", "good"]


# ------------------------------------------------------------------ hours
def test_the_jobs_run_at_different_hours():
    hours = {s.name: s.at for s in SERVICES if s.at}
    monthly = {"eo_sites_recent", "nasa_power_recent", "open_meteo_recent", "cdse_stats_recent", "copernicus_points_recent"}
    assert monthly | {"eea_aq_recent", "gee_recent", "cmems_recent"} < set(hours)
    for s in SERVICES:
        if s.name in monthly:  # from 13:00, or up to an hour later when tried again, and over before 19:35
            assert s.at.endswith(" 13:00") and 14 * 60 + s.timeout <= 19 * 60 + 35, s.name
    slots = list(hours.values())
    assert len(slots) == len(set(slots))
    assert all(supervisor.next_slot(a, 1.8e9) for a in slots)


# ------------------------------------------------------------------ eea_aq
class Files:
    def __init__(self):
        self.tag, self.asked, self.urls, self.frame = "v1", [], [], None

    def get(self, url, headers=None, timeout=None):
        self.asked.append(headers)
        self.urls.append(url)
        same = (headers or {}).get("If-None-Match") == self.tag
        return types.SimpleNamespace(status_code=304 if same else 200, content=b"PAR1", headers={"ETag": self.tag})


@pytest.fixture
def eea(raw, monkeypatch):
    site = Files()
    monkeypatch.setattr(eea_aq, "get_session", lambda: site)
    monkeypatch.setattr(eea_aq, "RateLimiter", lambda s: recent_lock())
    monkeypatch.setattr(eea_aq, "parquet_urls", lambda *a: ["https://x/a/S_100.parquet"])
    monkeypatch.setattr(eea_aq, "to_tidy", lambda src: site.frame)
    return site


def recent_lock():
    import contextlib

    return contextlib.nullcontext()


SID = "eea:aq:SPO-SI0001A_1_100:NO2:day"


def test_eea_asks_whether_a_file_changed(eea):
    opts = default_options(eea_aq.SPEC, today=TODAY)
    eea.frame = table({"2026-12-17": 1, "2026-12-18": 2}, SID, quality_flag="1/3")
    assert eea_aq.run("e2a", opts) == ["E2a_S_100"]
    assert eea_aq.run("e2a", opts) == [] and eea.asked[-1] == {"If-None-Match": "v1"}
    eea.tag, eea.frame = "v2", table({"2026-12-18": 3, "2026-12-19": 4}, SID, quality_flag="1/3")
    assert eea_aq.run("e2a", opts) == ["E2a_S_100"]
    assert read("eea_aq", "E2a_S_100") == {"12-18": 3, "12-19": 4}
    assert read("eea_aq", "E2a_S_100_to_2026") == {"12-17": 1}  # began later: ours is not lost


@pytest.mark.parametrize("product", ["airbase", "e1a", "e2a"])
def test_eea_is_asked_for_its_list_of_stations_only_by_hand(eea, raw, product):
    eea.frame = table({"2026-12-18": 2}, SID, quality_flag="1/3")
    eea_aq.run(product, default_options(eea_aq.SPEC, today=TODAY))
    assert eea.urls == ["https://x/a/S_100.parquet"]  # the file, and nothing else
    assert "stations" not in eea_aq.SPEC.default
    assert [p.name for p in eea_aq.SPEC.products if p.job] == ["e2a"]


def test_eea_uses_the_time_of_our_file_before_it_knows_etags(eea, raw):
    opts = default_options(eea_aq.SPEC, today=TODAY)
    eea.frame = table({"2026-12-18": 2}, SID, quality_flag="1/3")
    eea_aq.run("e2a", opts)
    (raw / "eea_aq" / "_asked" / "versions.json").unlink()
    eea_aq.run("e2a", opts)
    assert list(eea.asked[-1]) == ["If-Modified-Since"] and eea.asked[-1]["If-Modified-Since"].endswith("GMT")


def test_eea_never_puts_unverified_values_over_verified_ones(eea):
    common.save_frame(table({"2026-12-17": 9}, SID, quality_flag="1/1"), "eea_aq", "E1a_S_100")
    eea.frame = table({"2026-12-17": 1, "2026-12-18": 2}, SID, quality_flag="1/3")
    eea_aq.run("e2a", default_options(eea_aq.SPEC, today=TODAY))
    assert read("eea_aq", "E2a_S_100") == {"12-18": 2}


# ------------------------------------------------------------------ Earth Engine
@pytest.fixture
def engine(raw, monkeypatch):
    asked = []
    for m in (gee, eo_sites):
        monkeypatch.setattr(m, "init_ee_lazily", lambda state: object())
        monkeypatch.setattr(m, "chunk_frame", lambda ee, key, a, b, fc: asked.append((key, a, b)) or engine_.answer(a))
    monkeypatch.setattr(gee, "zones", lambda *a: None)
    monkeypatch.setattr(gee, "series_meta", lambda key: [])
    monkeypatch.setattr(eo_sites, "_fc", lambda ee: None)
    monkeypatch.setattr(eo_sites, "series_meta", lambda key, sids: [])
    monkeypatch.setattr(gee.time, "sleep", lambda s: None)
    engine_ = types.SimpleNamespace(asked=asked, answer=lambda a: table({a: 1}))
    return engine_


def ee_opts(m, day, *only, **kw):
    return default_options(m.SPEC, today=day, start=dt.date(2026, 11, 20), only=only, **kw)


def test_gee_asks_only_for_the_new_days(engine, raw):
    opts = {"start": dt.date(2026, 12, 1), "only": ("s5p_no2",)}  # a window of 31 days: still running
    engine.answer = lambda a: table({"2026-12-02": 1, "2026-12-20": 2, "2026-12-22": 3})
    assert gee.run("recent", default_options(gee.SPEC, today=TODAY, **opts)) == ["s5p_no2_20261201"]
    assert gee.run("recent", default_options(gee.SPEC, today=TODAY, **opts)) == []  # once a day at most
    path = raw / "gee" / "s5p_no2_20261201.parquet"
    os.utime(path, (time.time() - 9e5,) * 2)
    engine.answer = lambda a: table({"2026-12-20": 2, "2026-12-22": 7, "2026-12-28": 8})
    gee.run("recent", default_options(gee.SPEC, today=TODAY + dt.timedelta(days=5), **opts))
    assert [(str(a), str(b)) for _, a, b in engine.asked] == [("2026-12-01", "2026-12-23"), ("2026-12-12", "2026-12-28")]
    assert read("gee", "s5p_no2_20261201") == {"12-02": 1, "12-20": 2, "12-22": 7, "12-28": 8}


def test_a_used_up_quota_stops_both_until_the_next_month(engine, raw, monkeypatch):
    def refuse(ee, key, a, b, fc):
        engine.asked.append(key)
        raise RuntimeError("Monthly EECU-time quota exceeded for this project")

    monkeypatch.setattr(gee, "chunk_frame", refuse)
    monkeypatch.setattr(gee, "quota_used_up", lambda why, q=gee.quota_used_up: q(why, TODAY))
    assert gee.run("recent", ee_opts(gee, TODAY, "s5p_no2", "s1")) == []  # a good run, and one request only
    assert engine.asked == ["s5p_no2"]
    for day in (TODAY, dt.date(2027, 1, 1)):
        assert gee.run("zonal", ee_opts(gee, day, "s1")) == []
        assert eo_sites.run("recent", ee_opts(eo_sites, day, "s2")) == []
    assert len(engine.asked) == 1
    assert eo_sites.run("recent", ee_opts(eo_sites, dt.date(2027, 1, 3), "s2"))


@pytest.mark.parametrize("text,month", [
    ("Too many concurrent aggregations.", False),
    ("429: Quota exceeded for quota metric 'Requests' and limit 'Requests per minute'", False),
    ("Earth Engine compute quota exhausted: EECU-hours of the month", True),
    ("Computation timed out.", False),
])
def test_which_refusals_last_a_month(text, month):
    assert gee.is_quota(RuntimeError(text)) is month


def test_the_download_queue_leaves_open_parts_to_the_jobs(engine, raw):
    gee.run("recent", ee_opts(gee, TODAY, "s5p_no2"))
    for p in (raw / "gee").glob("s5p_no2_*"):
        os.utime(p, (1.75e9,) * 2)
    engine.asked.clear()
    gee.run("zonal", ee_opts(gee, TODAY, "s5p_no2"))
    assert all(b < dt.date(2026, 12, 20) for _, _, b in engine.asked)


# ------------------------------------------------------------------ cmems
@pytest.fixture
def sea(raw, monkeypatch):
    import sys

    s = types.SimpleNamespace(date="2026-12-20", asked=[], last="2026-12-23")

    def describe(dataset_id, disable_progress_bar):
        part = types.SimpleNamespace(arco_updated_date=s.date)
        ds = types.SimpleNamespace(dataset_id=dataset_id, versions=[types.SimpleNamespace(parts=[part])])
        return types.SimpleNamespace(products=[types.SimpleNamespace(datasets=[ds])])

    def subset(**kw):
        s.asked.append((kw["start_datetime"][:10], kw["output_filename"]))
        open(kw["output_directory"] + "/" + kw["output_filename"], "wb").close()

    monkeypatch.setitem(sys.modules, "copernicusmarine", types.SimpleNamespace(describe=describe, subset=subset))
    monkeypatch.setattr(cmems, "get_secret", lambda *a, **k: None)
    monkeypatch.setattr(cmems, "coverage", lambda *a: (pd.Timestamp("2008-01-01"), pd.Timestamp(s.last)))
    monkeypatch.setattr(cmems, "tidy", lambda p, prod: (table({d: 1 for d in pd.date_range(s.asked[-1][0], s.last)}), []))
    monkeypatch.setattr(cmems, "REFRESH_OPEN", dt.timedelta(0))
    return s


def test_cmems_asks_for_new_days_of_an_updated_dataset_only(sea):
    def go(day):
        return cmems.run("recent", default_options(cmems.SPEC, today=day, start=dt.date(2026, 1, 1), only=("sst_nrt",)))

    assert go(TODAY) == ["sst_nrt_2026"] and sea.asked == [("2026-01-01", "sst_nrt_2026.nc")]
    assert go(TODAY + dt.timedelta(days=4)) == [] and len(sea.asked) == 1  # not updated: no data asked
    sea.date, sea.last = "2026-12-27", "2026-12-27"
    assert go(TODAY + dt.timedelta(days=5)) == ["sst_nrt_2026"]
    assert sea.asked[-1] == ("2026-12-13", "sst_nrt_2026_since.nc")
    got = read("cmems", "sst_nrt_2026")
    assert len(got) == 361 and got["12-27"] == 1


def test_an_open_part_on_disk_is_never_due_for_the_queue(raw):
    c = chunks.Chunk("s1_20261201", dt.date(2026, 12, 1), dt.date(2026, 12, 23), True)
    common.save_frame(table({"2026-12-02": 1}), "gee", c.name)
    assert chunks.todo("gee", [c], refresh_open_after=chunks.NEVER) == []


def test_a_year_of_evaporation_marked_empty_too_early_is_asked_for_once_more(raw):
    """MOD16A2GF of 2026 comes in 2027: the marker of 2026 is not the last word, and nobody has to delete it."""
    name = "mod16a2_20260121_20260220"
    common.mark_empty("gee", name)
    marker = raw / "gee" / "_empty" / name
    made = dt.datetime(2026, 12, 19).timestamp()
    os.utime(marker, (made, made))

    def due(day):
        plan = gee.plan("zonal", default_options(gee.SPEC, today=day, only=("mod16a2",)))
        return name in [c.name for c in chunks.todo("gee", plan, today=day, refresh_open_after=chunks.NEVER)]

    assert name in [c.name for c in gee.plan("zonal", default_options(gee.SPEC, today=TODAY, only=("mod16a2",)))]
    assert not due(TODAY) and not due(dt.date(2027, 4, 30))
    assert due(dt.date(2027, 5, 2))
    then = dt.datetime(2027, 5, 2).timestamp()
    os.utime(marker, (then, then))
    assert not due(dt.date(2027, 6, 1))  # still nothing: now for good
