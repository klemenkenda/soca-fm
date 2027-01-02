"""The repair of the road weather that was stored an hour late (D-201), on the test database."""

import pandas as pd
import pytest
from other_connection import notices, writes
from test_loader import data, store  # noqa: F401

from soca_fm.ingest import common, nap
from soca_fm.store import nap_clock_repair as repair
from soca_fm.store import loader

MIN = pd.Timedelta(minutes=1)
START = pd.Timestamp("2026-12-22 22:00:05", tz="UTC")
RESTART = pd.Timestamp("2026-12-23 03:00", tz="UTC")
STATIONS = 3


def poll(at, clock):
    """What the feed writes at an instant, as the reader of that time stored it. The value is the true instant."""
    rows = []
    for s in range(STATIONS):
        # station 0 takes a reading at the same minute of every hour: its wrong place is a right one an hour later
        true = (at - 8 * MIN).floor("30min" if s == 0 else "10min") + pd.Timedelta(seconds=s)
        if s == 2:
            true = pd.Timestamp("2026-11-05 16:19:47", tz="UTC")  # silent since November
        rows += [(f"nap:{repair.FEED}:{s}:{v}", true + 60 * MIN, true.timestamp() + i) for i, v in enumerate(("airTemperature", "windSpeed"))]
    df = pd.DataFrame(rows, columns=["series_id", "timestamp", "value"])
    if at >= RESTART:
        df = nap.right_times(df, at, clock)
    return df.assign(fetched=at)


@pytest.fixture
def stored(store):  # noqa: F811
    """Seven hours of polls, the last two with the new reader; the first day is merged, all is loaded."""
    p, clock = nap.Nap(session=object()), {}
    for n in range(28):
        at = START + n * 15 * MIN
        path = p._stage(repair.FEED, poll(at, clock), at)
        loader.load_file(path, "nap")
    p.compact(before=RESTART.date())
    loader.load_file(common.out_path("nap", f"{repair.FEED}_20261222"), "nap")
    other = common.save_frame(pd.DataFrame({"series_id": ["nap:weather_drsi1:1:airTemperature"], "timestamp": [START], "value": [1.0]}), "nap", "weather_drsi1_20261222")
    loader.load_file(other, "nap")
    return store


def rows(store, what="o.ts, o.value", more=""):  # noqa: F811
    with store.connect() as c:
        return c.execute(f"SELECT s.key, {what} FROM obs o JOIN series s USING (series_id) WHERE s.key LIKE 'nap:weather_drsi2:%' {more} ORDER BY 1, 2").fetchall()


def right(store):  # noqa: F811
    got = rows(store)
    assert got and all(ts.timestamp() == value - (key.endswith("windSpeed")) for key, ts, value in got)
    truth = {(k, v) for n in range(28) for k, v in poll(START + n * 15 * MIN, {})[["series_id", "value"]].itertuples(index=False)}
    assert {(k, v) for k, _ts, v in got} == truth  # nothing lost
    with store.connect() as c:
        for key, sid, first, last, n in c.execute("SELECT key, series_id, first_ts, last_ts, n_obs FROM series WHERE key LIKE 'nap:weather_drsi2:%'").fetchall():
            mine = [r for r in got if r[0] == key]
            latest = c.execute("SELECT ts, value, prev_ts FROM series_latest WHERE series_id = %s", [sid]).fetchone()
            assert (first, last, n) == (mine[0][1], mine[-1][1], len(mine))
            assert latest == (mine[-1][1], mine[-1][2], mine[-2][1] if len(mine) > 1 else None)
        assert c.execute("SELECT count(*) FROM obs o JOIN series s USING (series_id) WHERE s.key LIKE 'nap:weather_drsi1:%'").fetchone() == (1,)


def files():
    return {f: f.read_bytes() for f in repair._files()}


def test_the_check_says_what_it_would_do_and_writes_nothing(stored, tmp_path):
    copied = repair.copy(tmp_path / "copy")
    assert copied == {"files": len(files()), "new": len(files())} and repair.copy(tmp_path / "copy")["new"] == 0
    before, held = rows(stored), files()
    said = repair.run(tmp_path / "copy", RESTART, apply=False)
    assert rows(stored) == before and files() == held
    assert said["stored_before"] == len(before) and said["take_out"] > 0 and said["put_in"] > 0
    done = repair.run(tmp_path / "copy", RESTART, apply=True, means=False)
    assert done["stored_after"] == said["stored_after_expected"] == len(rows(stored))
    right(stored)
    again = repair.run(tmp_path / "copy", RESTART, apply=True, means=False)
    assert (again["take_out"], again["put_in"], again["files_to_write"]) == (0, 0, 0)


def test_the_files_say_the_same_as_the_database_and_a_new_load_changes_nothing(stored, tmp_path):
    repair.copy(tmp_path / "copy")
    repair.run(tmp_path / "copy", RESTART, apply=True, means=False)
    after = rows(stored)
    for f in repair._files():
        df = pd.read_parquet(f)
        wind = df["series_id"].str.endswith("windSpeed").astype(int)
        assert (df["timestamp"].astype("int64") // 10 ** (9 if "ns" in str(df["timestamp"].dtype) else 6) == df["value"] - wind).all()
    assert not loader.missing("nap")[0]
    loader.reconcile(only=["nap"])
    assert rows(stored) == after
    right(stored)


@pytest.mark.parametrize("where, times", [("series", 1), ("series", 4), ("file", 1), ("file", 5)])
def test_a_run_that_was_stopped_is_whole_so_far_and_goes_on(stored, tmp_path, monkeypatch, where, times):
    repair.copy(tmp_path / "copy")
    left = [times]

    def stop(step):
        if step == where:
            left[0] -= 1
            if left[0] == 0:
                raise KeyboardInterrupt

    monkeypatch.setattr(repair, "fault", stop)
    with pytest.raises(KeyboardInterrupt):
        repair.run(tmp_path / "copy", RESTART, apply=True, means=False)
    for key in {r[0] for r in rows(stored)}:  # each series wholly before or wholly after
        off = {ts.timestamp() - (value - key.endswith("windSpeed")) for k, ts, value in rows(stored) if k == key}
        assert off in ({0.0}, {0.0, 3600.0}, {3600.0})
    monkeypatch.setattr(repair, "fault", None)
    repair.run(tmp_path / "copy", RESTART, apply=True, means=False)
    right(stored)


def test_new_polls_during_the_repair_stay(stored, tmp_path):
    repair.copy(tmp_path / "copy")
    at = START + 28 * 15 * MIN
    new = pd.DataFrame([(f"nap:{repair.FEED}:1:airTemperature", at - 8 * MIN, 5.0)], columns=["series_id", "timestamp", "value"]).assign(fetched=at)
    loader.load_file(nap.Nap(session=object())._stage(repair.FEED, new, at), "nap")
    done = repair.run(tmp_path / "copy", RESTART, apply=True, means=False)
    assert done["stored_after"] == done["stored_after_expected"]
    assert (f"nap:{repair.FEED}:1:airTemperature", (at - 8 * MIN).to_pydatetime(), 5.0) in rows(stored)


def test_it_refuses_what_it_was_not_written_for(stored, tmp_path):
    folder = tmp_path / "copy"
    with pytest.raises(repair.Refused, match="run copy first"):
        repair.run(folder, RESTART, apply=True)
    repair.copy(folder)
    before, held = rows(stored), files()
    for when, why in ((RESTART - 120 * MIN, "still lie ahead"), (RESTART + 100 * MIN, "lie ahead of their time")):
        with pytest.raises(repair.Refused, match=why):
            repair.run(folder, when, apply=True)
    with stored.connect() as c:
        c.execute("INSERT INTO obs (series_id, ts, value, flag) SELECT series_id, '2026-12-01', 1, 0 FROM series WHERE key = 'nap:weather_drsi2:1:windSpeed'")
    with pytest.raises(repair.Refused, match="in no file"):
        repair.run(folder, RESTART, apply=True)
    assert files() == held and len(rows(stored)) == len(before) + 1


def test_a_day_merged_after_the_copy_needs_a_second_copy(stored, tmp_path):
    folder = tmp_path / "copy"
    repair.copy(folder)
    nap.Nap(session=object()).compact(before=(RESTART + pd.Timedelta(days=1)).date())
    with pytest.raises(repair.Refused, match="run copy again"):
        repair.run(folder, RESTART, apply=True)
    assert repair.copy(folder)["new"] == 1
    repair.run(folder, RESTART, apply=True, means=False)
    right(stored)  # also what the merge dropped, from the polls in the first copy


def test_the_words_of_the_command(stored, tmp_path, capsys):
    assert repair.main(["copy", "--to", str(tmp_path / "c")]) == 0
    assert repair.main(["check", "--to", str(tmp_path / "c"), "--before", "2026-12-23T03:00"]) == 0
    assert '"applied": false' in capsys.readouterr().out
    assert repair.main(["check", "--to", str(tmp_path / "c"), "--before", "2026-12-23T05:30"]) == 2


def test_the_means_of_the_days_that_changed_are_made_again(stored, tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(repair.maintenance, "aggregates", lambda **kw: calls.append((str(kw["first_day"]), str(kw["last_day"]))))
    repair.copy(tmp_path / "copy")
    repair.run(tmp_path / "copy", RESTART, apply=False)
    assert not calls
    repair.run(tmp_path / "copy", RESTART, apply=True)
    assert calls == [("2026-11-05", "2026-11-05"), ("2026-12-22", "2026-12-23")]


def test_a_flag_is_counted_and_never_lost(stored, tmp_path, monkeypatch):
    repair.copy(tmp_path / "copy")
    before, held = rows(stored), files()
    assert repair.run(tmp_path / "copy", RESTART, apply=False)["flags_not_0"] == 0
    one = "UPDATE obs SET flag = %s WHERE (series_id, ts) = (SELECT series_id, max(ts) FROM obs JOIN series USING (series_id) WHERE key = 'nap:weather_drsi2:1:windSpeed' GROUP BY 1)"
    with stored.connect() as c:
        c.execute(one, [2])
    assert repair.run(tmp_path / "copy", RESTART, apply=False)["flags_not_0"] == 1
    with pytest.raises(repair.Refused, match="1 values have a flag"):
        repair.run(tmp_path / "copy", RESTART, apply=True, means=False)
    assert rows(stored) == before and files() == held

    with stored.connect() as c:
        c.execute(one, [0])

    def flagged(step):  # by somebody, while the repair is under way
        with stored.connect() as c:
            c.execute(one, [2])

    monkeypatch.setattr(repair, "fault", flagged)
    with pytest.raises(RuntimeError, match="has a flag now"):
        repair.run(tmp_path / "copy", RESTART, apply=True, means=False)
    assert [r[2] for r in rows(stored, "o.ts, o.flag") if r[2]] == [2]


def test_an_open_alert_stays_one_alert_and_ends_by_a_good_value(stored, tmp_path):
    """A broken sensor whose last value, stored with the late time, is out of range."""
    from soca_fm.rules import engine, table

    key, end = f"nap:{repair.FEED}:1:airTemperature", RESTART
    with stored.connect() as c:
        table.sync(c)
        c.execute("UPDATE series SET meta = meta || '{\"valid_min\": -50, \"valid_max\": 50}' WHERE key = %s", [key])
        # the sensor stops with the old reader: nothing of it after the restart
        c.execute("DELETE FROM obs USING series s WHERE s.series_id = obs.series_id AND s.key = %s AND obs.ts > %s", [key, end + 45 * MIN])

    def alerts():
        with stored.connect() as c:
            return c.execute("SELECT a.alert_id, a.state, a.opened_at FROM alert a JOIN series s USING (series_id) JOIN rule r USING (rule_id) WHERE s.key = %s AND r.kind = 'range' ORDER BY 1", [key]).fetchall()

    def look(at):
        with stored.connect() as c:
            engine.run_pass(c, now=at, notify=False)

    look(START + 28 * 15 * MIN)
    opened = alerts()
    assert len(opened) == 1 and opened[0][1] == "open"
    repair.copy(tmp_path / "copy")
    repair.run(tmp_path / "copy", RESTART, apply=True, means=False)
    for n in (28, 29, 30):
        look(START + n * 15 * MIN)
    assert alerts() == opened

    at = START + 32 * 15 * MIN
    good = pd.DataFrame([(key, at - 8 * MIN, 5.0)], columns=["series_id", "timestamp", "value"]).assign(fetched=at)
    loader.load_file(nap.Nap(session=object())._stage(repair.FEED, good, at), "nap")
    for n in range(5):
        look(at + n * 15 * MIN)
    assert [(a[0], a[1]) for a in alerts()] == [(opened[0][0], "closed")]


@pytest.mark.parametrize("late", [16, 31])
def test_a_restart_noted_too_late_is_refused(stored, tmp_path, late):
    """One poll of the new reader before ``--before`` among hundreds of old ones: its right times must not be moved."""
    folder = tmp_path / "copy"
    for n in range(1, 60):  # so many old polls that a share of them says nothing
        at = START - n * 15 * MIN
        nap.Nap(session=object())._stage(repair.FEED, poll(at, {}), at)
    repair.copy(folder)
    with pytest.raises(repair.Refused, match="last poll before"):
        repair.work(folder, RESTART + late * MIN)
    assert len(repair.work(folder, RESTART).rows)


def test_a_silent_station_whose_late_time_is_that_of_a_poll_is_moved_all_the_same(store, tmp_path):  # noqa: F811
    """Station 205 on 23 December: silent since 15:35:47, and a poll at 16:35:47. A value without a time of its own
    has the time of the poll too, but that time is in no other poll."""
    folder, key, none = tmp_path / "copy", f"nap:{repair.FEED}:1:airTemperature", f"nap:{repair.FEED}:2:airTemperature"
    late = START + 60 * MIN
    for n in range(7):  # every quarter of an hour; the fifth poll falls on the late time to the second
        at = START + n * 15 * MIN
        rows = [(key, late, 5.0), (none, at, 1.0)] + [(f"nap:{repair.FEED}:{s}:airTemperature", at + 55 * MIN, 2.0) for s in (3, 4, 5)]
        df = pd.DataFrame(rows, columns=["series_id", "timestamp", "value"]).assign(fetched=at)
        nap.Nap(session=object())._stage(repair.FEED, df, at)
    repair.copy(folder)
    w = repair.work(folder, START + 100 * MIN)
    assert list(w.right.loc[w.right["series_id"] == key, "timestamp"]) == [START]
    assert list(w.right.loc[w.right["series_id"] == none, "timestamp"]) == [START + n * 15 * MIN for n in range(7)]
    assert w.no_time == 7


def test_every_series_is_kept_by_itself_and_the_loader_goes_on_meanwhile(stored, tmp_path, monkeypatch):
    """One transaction for all held its locks to the end, and the live loader waited for the whole run."""
    repair.copy(tmp_path / "copy")
    before = rows(stored)
    said, flagged = notices(stored, monkeypatch), []

    def other(what):
        assert writes(stored) >= len(rows(stored))  # another feed has a value too
        if what == "series":
            flagged.append(len({r[0] for r in set(rows(stored)) - set(before)}))

    monkeypatch.setattr(repair, "fault", other)
    done = repair.run(tmp_path / "copy", RESTART, apply=True, means=False)
    assert flagged == [1, 2, 3, 4, 4, 4]  # the silent station has nothing to move
    assert len(said) == done["files_written"] > 0 and all(known for _, known in said)
    assert loader.drain()[1] == 0  # the notices: nothing is left to load
