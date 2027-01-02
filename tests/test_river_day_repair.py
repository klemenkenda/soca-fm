"""The repair of the river samples that stood on the day before (D-004), on the test database. Values are made up."""

import datetime as dt

import pandas as pd
import pytest
from other_connection import notices, writes
from test_loader import data, store  # noqa: F401
from test_stale import FREE, recent, settle
from test_stale import load as load_recent

from soca_fm.ingest import common, timeutil
from soca_fm.store import loader, stale
from soca_fm.store import river_day_repair as repair

A, B = "arso_river_quality:9999:", "river_quality:SIV8010:"
# winter and summer, the first of a month and of a year, and both days on which the clocks change
DAYS = ["2015-01-01", "2016-03-27", "2019-07-02", "2019-07-03", "2020-10-25", "2024-07-01"]


def frame(keys, days, stamp):
    rows = [(k, stamp(pd.Timestamp(d)), i + n / 10, "below_detection" if i == 1 else None) for n, k in enumerate(keys) for i, d in enumerate(days)]
    return pd.DataFrame(rows, columns=["series_id", "timestamp", "value", "quality_flag"])


def tables(stamp):
    return {
        "arso_river_quality": frame([A + "nitrate", A + "ph"], DAYS, stamp),
        "river_quality": frame([B + "nitrate"], ["1995-02-21", "1995-08-08", "2001-07-02"], stamp),
    }


@pytest.fixture
def stored(store, monkeypatch):  # noqa: F811
    """Both tables as they were written until now, loaded, and the readers as they are now."""
    for source, df in tables(timeutil.local_to_utc).items():
        loader.load_file(common.save_frame(df, source, "samples"), source)
        monkeypatch.setattr(repair.SOURCES[source], "build", lambda s=source: (tables(timeutil.local_day_label)[s], []))
    return store


def rows(store):  # noqa: F811
    with store.connect() as c:
        return c.execute("SELECT s.key, o.ts, o.value, o.flag FROM obs o JOIN series s USING (series_id) ORDER BY 1, 2").fetchall()


def wanted(stamp):
    df = pd.concat(tables(stamp).values())
    flag = df["quality_flag"].notna().map({True: 6, False: 0})
    return sorted(zip(df["series_id"], df["timestamp"], df["value"], flag, strict=True))


def whole(store, stamp):  # noqa: F811
    """Every sample once, at its time, and what is kept of the series agrees with it."""
    got = rows(store)
    assert got == wanted(stamp)
    with store.connect() as c:
        kept = c.execute("SELECT s.key, first_ts, last_ts, n_obs, l.ts, l.value, l.prev_ts FROM series s JOIN series_latest l USING (series_id)").fetchall()
    assert len(kept) == 3
    for key, first, last, n, ts, value, prev in kept:
        mine = [r for r in got if r[0] == key]
        assert (first, last, n, ts, value, prev) == (mine[0][1], mine[-1][1], len(mine), mine[-1][1], mine[-1][2], mine[-2][1])
    for source, df in tables(stamp).items():
        on_disk = pd.read_parquet(common.out_path(source, "samples"))
        assert set(zip(on_disk["series_id"], on_disk["timestamp"], strict=True)) == set(zip(df["series_id"], df["timestamp"], strict=True))


def test_the_check_counts_and_writes_nothing(stored, capsys):
    before = rows(stored)
    said = repair.run("check")
    assert said["arso_river_quality"] == {"series": 2, "values": 12, "to_move": 12, "days": 6, "flags": {"0": 10, "6": 2}}
    assert said["river_quality"]["to_move"] == 3
    whole(stored, timeutil.local_to_utc)
    assert rows(stored) == before and not repair.folder().exists()
    assert repair.main(["check"]) == 0 and '"to_move": 12' in capsys.readouterr().out


def test_every_sample_moves_to_its_day_once_and_back(stored):
    done = repair.run("apply")
    assert done["arso_river_quality"]["file_written"] and done["river_quality"]["file_written"]
    whole(stored, timeutil.local_day_label)
    again = repair.run("apply")  # nothing is left to do
    assert again["arso_river_quality"]["to_move"] == 0 and not again["river_quality"]["file_written"]
    for source in repair.SOURCES:  # what the service or the night would do with the file
        with stored.connect() as c:
            c.execute("DELETE FROM ingest_file")
        loaded = loader.load_file(common.out_path(source, "samples"), source)
        assert (loaded.status, loaded.rows_loaded) == ("loaded", 0)
    whole(stored, timeutil.local_day_label)
    repair.run("back")
    whole(stored, timeutil.local_to_utc)
    repair.run("apply")
    whole(stored, timeutil.local_day_label)


@pytest.mark.parametrize("where, times", [("day", 1), ("day", 7), ("file", 1), ("file", 2)])
def test_a_run_that_was_stopped_goes_on(stored, monkeypatch, where, times):
    seen = []

    def stop(what):
        seen.append(what)
        if seen.count(where) == times:
            raise KeyboardInterrupt

    monkeypatch.setattr(repair, "fault", stop)
    with pytest.raises(KeyboardInterrupt):
        repair.run("apply")
    values = [(k, v, f) for k, _, v, f in wanted(timeutil.local_day_label)]
    assert sorted((k, v, f) for k, _, v, f in rows(stored)) == sorted(values)  # each once, at one time or the other
    monkeypatch.setattr(repair, "fault", None)
    repair.run("apply")
    whole(stored, timeutil.local_day_label)


@pytest.mark.parametrize("change", ["twice", "value", "more", "hour", "none"])
def test_it_refuses_what_it_was_not_written_for(stored, capsys, change):
    with stored.connect() as c:
        sid = c.execute("SELECT series_id FROM series WHERE key = %s", [B + "nitrate"]).fetchone()[0]
        if change == "twice":  # the new table was loaded before the repair
            c.execute("INSERT INTO obs (series_id, ts, value, flag) VALUES (%s, '1995-02-21', 0, 0)", [sid])
        elif change == "value":
            c.execute("UPDATE obs SET value = 9 WHERE series_id = %s AND ts > '2001-01-01'", [sid])
        elif change == "more":
            c.execute("INSERT INTO obs (series_id, ts, value, flag) VALUES (%s, '2002-01-01 23:00+00', 0, 0)", [sid])
        elif change == "hour":
            c.execute("INSERT INTO obs (series_id, ts, value, flag) VALUES (%s, '2002-01-01 09:30+00', 0, 0)", [sid])
        else:
            c.execute("DELETE FROM obs WHERE series_id = %s", [sid])
    before = rows(stored)
    assert repair.main(["apply"]) == 2 and "nothing was changed" in capsys.readouterr().err
    assert rows(stored) == before and not repair.folder().exists()
    assert repair.main(["back"]) == 2  # no copy yet


def test_only_the_days_of_samples_are_stale_and_the_night_makes_their_means_again(stored):
    load_recent("now", recent(), [1.0])
    with stored.connect(autocommit=True) as conn:
        for (chunk,) in conn.execute("SELECT format('%I.%I', chunk_schema, chunk_name) FROM timescaledb_information.chunks WHERE hypertable_schema = current_schema() AND hypertable_name = 'obs' AND range_end < now() - interval '1 year'").fetchall():
            conn.execute("SELECT compress_chunk(%s::regclass, if_not_compressed => true)", [chunk])  # as on sentinel
        settle(conn)
        assert stale.stale_months(conn) == []
        days = "SELECT DISTINCT (ts AT TIME ZONE 'UTC')::date::text FROM obs_1d WHERE ts < '2025-01-01' ORDER BY 1"
        assert conn.execute(days).fetchall()[0] == ("1995-02-20",)
        before = stale.stretches(conn)  # years without any value stay in the list
        repair.run("apply")
        new = {s for view, spans in stale.stretches(conn).items() for s in spans if s not in before[view]}
        # the hours around each day (each day is committed by itself, also two in a row), not the thirty years in between
        assert len(new) == 9 and max(b - a for a, b in new) <= 26 * 3600 * 1_000_000
        after = stale.stretches(conn)
        conn.execute("DELETE FROM ingest_file")  # the same file once more, as the service takes it
        for source in repair.SOURCES:
            loader.load_file(common.out_path(source, "samples"), source)
        assert stale.stretches(conn) == after
        # the first of a month was in the month before: both are made again
        assert {m for v, m in stale.stale_months(conn) if v == "obs_1d"} >= {dt.date(2024, 7, 1), dt.date(2024, 6, 1)}
        assert stale.night(conn, **FREE)["why"] == "all done"
        want = sorted({"1995-02-21", "1995-08-08", "2001-07-02", *DAYS})
        assert [d for (d,) in conn.execute(days).fetchall()] == want
        hours = conn.execute("SELECT DISTINCT (ts AT TIME ZONE 'UTC')::time::text FROM obs_1h WHERE ts < '2025-01-01'").fetchall()
        assert hours == [("00:00:00",)]


def test_every_day_is_kept_by_itself_and_the_loader_goes_on_meanwhile(stored, monkeypatch):
    """One transaction for all held its locks to the end, and the live loader waited for the whole run."""
    before = rows(stored)
    said, flagged = notices(stored, monkeypatch), []

    def other(what):
        assert writes(stored) == len(rows(stored))
        if what == "day":
            flagged.append(len(set(rows(stored)) - set(before)))

    monkeypatch.setattr(repair, "fault", other)
    repair.run("apply")
    assert flagged == [2, 4, 6, 8, 10, 12, 13, 14, 15]
    assert len(said) == 2 and all(known for _, known in said)
    assert loader.drain()[1] == 0  # the notices: nothing is left to load
