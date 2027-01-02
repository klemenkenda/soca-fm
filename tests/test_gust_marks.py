"""Gusts of 999 m/s and of the times in which a station's gusts are false are marked, in new tables and in those that are
there. Values are made up."""

import pandas as pd
import pytest
from other_connection import notices, writes
from test_loader import data, store  # noqa: F401

from soca_fm.ingest import arso_meteo, common
from soca_fm.store import gust_marks as marks
from soca_fm.store import loader

HOUR = [f"2021-03-04 10:{m}0" for m in range(6)]


def table(station, gusts, means, times=HOUR):
    rows = [(f"arso:meteo:halfhourly:{station}:{v}", t, x) for v, xs in (("veter_max_hitrost", gusts), ("veter_hitrost", means)) for t, x in zip(times, xs, strict=True) if x is not None]
    df = pd.DataFrame(rows, columns=["series_id", "timestamp", "value"])
    return df.assign(timestamp=pd.to_datetime(df["timestamp"], utc=True))


def wrong(df):
    """(variable, minute) of the marked ones."""
    got = arso_meteo.mark_wind(df)
    assert got["value"].tolist() == df["value"].tolist()
    return [(s.split("_")[1], t.minute) for s, t, f in zip(got["series_id"], got["timestamp"], got.get("quality_flag", [None] * len(got)), strict=True) if f == "invalid"]


@pytest.mark.parametrize("means, spoilt", [
    ([2.0, 999.0, 640.5, 2.1, 1.9, 2.0], [10, 20]),
    ([2.0, 14.0, 82.2, 2.1, 1.9, 2.0], [10, 20]),  # one reading of many was 999
    ([2.0, 2.4, 1.8, 2.1, 1.9, 2.0], []),  # only the gust is missing: the mean is right
    ([0.1, 0.6, 2.9, 0.2, 0.1, 0.1], []),  # a breath in calm air is no fault
    ([2.0, None, None, 2.1, 1.9, 2.0], []),  # no mean at all
])
def test_the_mean_beside_a_999_is_marked_only_where_it_is_spoilt(means, spoilt):
    assert wrong(table("00001", [3.0, 999.0, 999.0, 3.1, 2.8, 3.0], means)) == [("max", 10), ("max", 20)] + [("hitrost", m) for m in spoilt]


def test_without_a_sound_mean_near_it_only_an_impossible_one_is_marked():
    assert wrong(table("00001", [999.0] * 6, [999.0, 700.0, 61.0, 20.0, 5.0, 1.0])) == [("max", m) for m in range(0, 60, 10)] + [("hitrost", m) for m in (0, 10, 20)]


def test_a_station_does_not_mark_another_and_other_kinds_are_left():
    a, b = table("00001", [3, 999, 3, 3, 3, 3], [2, 2, 2, 2, 2, 2]), table("00002", [3, 30, 3, 3, 3, 3], [2, 700, 2, 2, 2, 2])
    assert wrong(pd.concat([a, b], ignore_index=True)) == [("max", 10)]
    daily = a.assign(series_id=a["series_id"].str.replace("halfhourly", "daily"))
    assert arso_meteo.mark_wind(daily) is daily


@pytest.mark.parametrize("station, a, b, why", arso_meteo.BAD_GUSTS)
def test_a_bad_time_takes_all_gusts_and_no_mean(station, a, b, why):
    a, b = pd.Timestamp(a), pd.Timestamp(b)
    times = [a - pd.Timedelta("30min"), a, b, b + pd.Timedelta("30min")]
    df = table(station, [3.0, 2.0, 45.0, 3.0], [1.0, 1.0, 1.0, 1.0], times)
    got = arso_meteo.mark_wind(df)
    assert got["quality_flag"].eq("invalid").tolist() == [False, True, True, False] + [False] * 4 and why
    assert arso_meteo.mark_wind(df.assign(series_id=df["series_id"].str.replace(station, "00001")))["value"].size == 8
    assert "quality_flag" not in arso_meteo.mark_wind(df.assign(series_id=df["series_id"].str.replace(station, "00001")))


def test_of_a_dead_sensor_only_the_zeros_of_that_time_are_marked():
    times = ["2016-05-16 12:00", "2016-05-20 12:00", "2016-05-26 08:00", "2016-05-26 08:30"]
    got = arso_meteo.mark_wind(table("2299", [0.0, 1.2, 0.0, 0.0], [0.0, 0.4, 0.0, 0.0], times))
    assert got["quality_flag"].eq("invalid").tolist() == [True, False, True, False] * 2
    assert "quality_flag" not in arso_meteo.mark_wind(table("00001", [0.0] * 4, [0.0] * 4, times))  # a calm elsewhere


def test_the_list_of_single_gusts_is_sound():
    t = arso_meteo.single_gusts()
    assert len(t) == 83 and not t.duplicated(["station", "time"]).any()
    assert t["value"].between(20, 50).all() and t["reason"].str.startswith(("mean wind", "the same 34.1")).all()


def test_a_listed_gust_is_marked_by_station_time_and_value_and_nothing_else():
    times = ["2016-01-02 04:00", "2016-01-02 04:30", "2016-01-02 05:00"]
    gusts, means = [1.0, 49.4, 1.2], [0.8, 0.8, 0.9]
    assert wrong(table("2250", gusts, means, times)) == [("max", 30)]
    assert wrong(table("2250", [1.0, 9.4, 1.2], means, times)) == []  # ARSO has corrected it
    assert wrong(table("2250", [49.4, 1.0, 1.2], means, times)) == []
    assert wrong(table("2251", gusts, means, times)) == []


FILES = {
    "halfhourly_00001_2021": table("00001", [3.0, 999.0, 999.0, 3.1, 2.8, 3.0], [2.0, 999.0, 2.2, 2.1, 1.9, 2.0]),
    "halfhourly_1859_2019": table("1859", [44.0, 2.0], [1.0, 1.0], ["2019-06-01 10:00", "2019-06-02 10:00"]),
    "halfhourly_2250_2016": table("2250", [1.0, 49.4], [0.8, 0.8], ["2016-01-02 04:00", "2016-01-02 04:30"]),
    "halfhourly_00003_2021": table("00003", [3.0] * 6, [2.0] * 6),
}


def rows(store):  # noqa: F811
    with store.connect() as c:
        return c.execute("SELECT s.key, o.ts, o.value, o.flag FROM obs o JOIN series s USING (series_id) ORDER BY 1, 2").fetchall()


@pytest.fixture
def stored(store):  # noqa: F811
    """As the tables were written until now."""
    for name, df in FILES.items():
        loader.load_file(common.save_frame(df, arso_meteo.NAME, name), arso_meteo.NAME)
    (common.source_dir(arso_meteo.NAME) / "halfhourly_00009_2021.parquet").touch()  # "there is nothing"
    return store


def right(store, before):  # noqa: F811
    got = rows(store)
    assert [r[:3] for r in got] == [r[:3] for r in before]  # no value changed, none gone
    assert sorted(r[2] for r in got if r[3] == 4) == [2.0, 44.0, 49.4, 999.0, 999.0, 999.0] and {r[3] for r in got} == {0, 4}


def test_the_stored_ones_are_marked(stored):
    before = rows(stored)
    said = marks.run()
    listed = said.pop("listed")
    assert said == {"applied": False, "values": 6, "by_station": {"00001:veter_hitrost": 1, "00001:veter_max_hitrost": 2, "1859:veter_max_hitrost": 2, "2250:veter_max_hitrost": 1},
                    "to_mark": 6, "days": 4, "months": 3, "files": 3}
    assert (listed["values"], listed["to_mark"], len(listed["not_found"])) == (83, 1, 82) and "2250 2016-01-02 04:30" not in listed["not_found"]
    assert rows(stored) == before and marks.run() == said | {"listed": listed}  # nothing written
    done = marks.run(apply=True)
    assert (done["to_mark"], done["written_by_loader"], done["left"]) == (6, 0, 0)
    right(stored, before)
    again = marks.run()
    assert (again["values"], again["to_mark"], again["files"], again["listed"]["to_mark"]) == (6, 0, 0, 0)
    assert [f for f in loader.missing(arso_meteo.NAME)[0] if f.bytes] == []  # the loader has nothing to do


@pytest.mark.parametrize("step, nth", [("day", 2), ("file", 1)])
def test_a_run_that_was_stopped_goes_on(stored, monkeypatch, step, nth):
    before, seen = rows(stored), []

    def stop(what):
        seen.append(what)
        if seen.count(step) == nth:
            raise KeyboardInterrupt

    monkeypatch.setattr(marks, "fault", stop)
    with pytest.raises(KeyboardInterrupt):
        marks.run(apply=True)
    monkeypatch.setattr(marks, "fault", None)
    assert marks.run(apply=True)["left"] == 0
    right(stored, before)


def test_another_value_in_the_store_is_refused(stored, capsys):
    with stored.connect() as c:
        c.execute("UPDATE obs SET value = 9 WHERE value = 44")
    before = rows(stored)
    assert marks.main(["--apply"]) == 2 and "1 of 6" in capsys.readouterr().err
    assert rows(stored) == before


def test_every_day_is_kept_by_itself_and_the_loader_goes_on_meanwhile(stored, monkeypatch):
    """One transaction for all held its locks to the end, and the live loader waited for the whole run."""
    said, flagged = notices(stored, monkeypatch), []

    def other(what):
        assert writes(stored) == len(rows(stored))
        if what == "day":
            flagged.append(sum(r[3] == 4 for r in rows(stored)))

    monkeypatch.setattr(marks, "fault", other)
    assert marks.run(apply=True)["left"] == 0
    assert flagged == [1, 2, 3, 6]
    assert len(said) == 3 and all(known for _, known in said)
    assert loader.drain()[1] == 0  # the notices: nothing is left to load
