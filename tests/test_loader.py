"""The loader (plan 06): notices, one file exactly once, the service, backfill, reconcile, verify.

The tests with ``store`` need a database (see conftest); the first few need nothing.
"""

import datetime as dt
import json
import os
import re
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import pytest
from alembic import command

from soca_fm.ingest import common
from soca_fm.ingest.poller import FeedSpec, Poller
from soca_fm.store import flags

UTC = dt.timezone.utc
T0 = pd.Timestamp("2026-12-20 10:00", tz="UTC")
ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def data(tmp_path, monkeypatch):
    """An empty data directory of its own."""
    for name, sub in (("DATA_DIR", ""), ("RAW_DIR", "raw"), ("PROVENANCE_DIR", "provenance"), ("OUTBOX_DIR", "outbox")):
        monkeypatch.setattr(common, name, tmp_path / sub if sub else tmp_path)
    monkeypatch.delenv("SOCA_FM_NO_OUTBOX", raising=False)
    monkeypatch.delenv("SOCA_FM_NO_COMPACT", raising=False)
    return tmp_path


def frame(rows, **extra):
    """rows: (key, minutes after T0, value[, flag])."""
    d = {"series_id": [r[0] for r in rows], "timestamp": [T0 + pd.Timedelta(minutes=r[1]) for r in rows],
         "value": [r[2] for r in rows]}
    if any(len(r) > 3 for r in rows):
        d["quality_flag"] = [r[3] if len(r) > 3 else None for r in rows]
    return pd.DataFrame({**d, **extra})


def write(source, name, df):
    """A table written past save_frame (which sorts and cleans): exactly these rows, no notice."""
    path = common.RAW_DIR / source / f"{name}.parquet"
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(path, index=False)
    return path


def notices(data):
    return [json.loads(f.read_text(encoding="utf-8")) for f in sorted((data / "outbox").glob("*.json"))]


# ------------------------------------------------------------------ without a database
def test_flags_of_the_providers():
    f = flags.flag_of
    assert [f("goriva", x)[0] for x in (None, "", "nan", "provisional", "Provisional", "suspect", "gap_filled", "invalid")] == [0, 0, 0, 1, 1, 2, 3, 4]
    assert f("entsog", "Confirmed") == (0, True) and f("gie", "E") == (5, True) and f("gie", "C") == (0, True)
    assert [f("eea_aq", x)[0] for x in ("1/1", "2/1", "1/3", "1.0/2.0", "-1/1", "-99/3")] == [0, 0, 1, 1, 4, 4]
    # ozone by the reference of 2019: valid; preliminary only where the field for verification says so
    assert [f("eea_aq", x) for x in ("4/1", "4/2", "4/3", "5/1")] == [(0, True), (1, True), (1, True), (9, False)]
    assert f("eea_aq", "nan/nan") == (9, False) and f("arso_live", "odd") == (9, False)
    assert f("traffic", "3") == (9, True) and f("goriva", "3") == (9, False)      # undocumented codes of the counters
    assert f("borzen", "BO1") == (1, True) and f("borzen", "BO2") == (0, True)


def test_the_views_mask_the_flags_the_code_names():
    text = (ROOT / "migrations" / "versions" / "0008_aggregates.py").read_text(encoding="utf-8")
    assert re.search(r"flag NOT IN \(([\d, ]+)\)", text).group(1).replace(" ", "") == ",".join(map(str, flags.MASKING))
    seed = (ROOT / "migrations" / "versions" / "0002_observations.py").read_text(encoding="utf-8")
    assert {int(m) for m in re.findall(r"\((\d), '\w+',\s+'[^']*', true\)", seed)} == set(flags.MASKING)


def test_a_saved_table_leaves_a_notice(data):
    path = common.save_frame(frame([("x:a", 0, 1.0), ("x:a", 10, 2.0)]), "x", "a_2026")
    (n,) = notices(data)
    assert n == {"path": "raw/x/a_2026.parquet", "source": "x", "sha256": common.sha256_file(path), "rows": 2, "kind": "derived"}
    assert not list((data / "outbox").glob("*.part"))
    common.mark_empty("x", "a_2027")                              # nothing to load: no notice
    common.save_raw(b"<xml/>", "x", "files/a.xml")                # a raw answer is not a table
    assert len(notices(data)) == 1
    names = sorted(f.name for f in (data / "outbox").iterdir())
    common.save_frame(frame([("x:a", 20, 3.0)]), "x", "a_2028")
    assert sorted(f.name for f in (data / "outbox").iterdir())[0] == names[0]     # names sort by time of writing


def test_notices_of_one_tick_of_the_clock_sort_in_the_order_of_writing(data, monkeypatch):
    class Still(dt.datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 20, 10, tzinfo=tz)

    monkeypatch.setattr(common.dt, "datetime", Still)             # on Windows the clock moves about every 15 ms
    monkeypatch.setattr(common, "_notice_n", 7)
    for i in range(4):                                            # numbers 8 to 11
        common.write_notice("x", f"raw/x/{i}.parquet", None, 1, "derived")
    assert [n["path"] for n in notices(data)] == [f"raw/x/{i}.parquet" for i in range(4)]


def test_no_notice_where_no_loader_runs_and_never_an_error(data, monkeypatch, caplog):
    monkeypatch.setenv("SOCA_FM_NO_OUTBOX", "1")
    assert common.save_frame(frame([("x:a", 0, 1.0)]), "x", "a") and not (data / "outbox").exists()
    monkeypatch.delenv("SOCA_FM_NO_OUTBOX")
    (data / "outbox").write_text("in the way")                    # the outbox cannot be made: the download goes on
    assert common.save_frame(frame([("x:a", 0, 2.0)]), "x", "b").exists()
    assert "notice for the loader not written" in caplog.text


def test_a_poll_and_its_day_table_both_leave_notices(data):
    class One(Poller):
        source = "fake"
        feeds = {"a": FeedSpec(every=dt.timedelta(minutes=15))}
        clock = T0

        def now(self):
            return self.clock

        def fetch(self, feed):
            return b"x"

        def parse(self, feed, payload, fetched_at):
            return frame([("fake:a", 0, 1.0)]), []

    p = One()
    p.run(once=True)
    p.clock = T0 + pd.Timedelta(days=1)
    p.run(once=True)
    assert [n["path"] for n in notices(data)] == [
        "raw/fake/_polls/20261220/a_100000.parquet", "raw/fake/a_20261220.parquet", "raw/fake/_polls/20261221/a_100000.parquet"]


def test_the_loader_is_a_service_of_sentinel_only():
    from soca_fm.jobs.services import services

    here = {s.name: s for s in services("sentinel")}
    assert here["loader"].kind == "loop" and here["loader"].critical and here["loader"].feeds == {"heartbeat": 10}
    assert here["loader"].args == "soca_fm.store.loader run" and here["loader_reconcile"].every == 1440
    assert not [s for s in services("atena") if s.name.startswith("loader")]
    assert "SOCA_FM_NO_OUTBOX=1" in (ROOT / "scripts" / "atena" / "start.sh").read_text(encoding="utf-8")


# ------------------------------------------------------------------ with a database
@pytest.fixture
def store(db_schema, data, monkeypatch):
    """The pool of the process talks to the throw-away schema; the data directory is empty."""
    from soca_fm import config
    from soca_fm.store import db as store_db

    sep = "&" if "?" in db_schema.url else "?"
    monkeypatch.setenv("SOCA_FM_DATABASE_URL", f"{db_schema.url}{sep}options=-csearch_path%3D{db_schema.name},public")
    config.reload()
    store_db.close()
    from soca_fm.registry import entities, quantities

    with db_schema.connect() as conn:                             # what a first run of the registry leaves behind
        quantities.sync(conn)
        entities.sync_types(conn)
    try:
        yield db_schema
    finally:
        store_db.close()
        monkeypatch.undo()
        config.reload()


def q(store, query, params=None):
    with store.connect() as conn:
        return conn.execute(query, params).fetchall()


def obs(store, key=None):
    where = "WHERE s.key = %s" if key else ""
    return q(store, f"SELECT s.key, o.ts, o.value, o.flag FROM obs o JOIN series s USING (series_id) {where} ORDER BY 1, 2",
             [key] if key else None)


def at(minutes):
    return (T0 + pd.Timedelta(minutes=minutes)).to_pydatetime()


def test_one_file_goes_in_whole_and_only_once(store):
    from soca_fm.store import loader

    df = frame([("goriva:1:95", 0, 1.5), ("goriva:1:95", 10, 1.6, "suspect"), ("goriva:1:95", 20, None, "invalid"),
                ("goriva:1:95", 30, None), ("goriva:2:95", 0, 7.0), ("goriva:2:95", 0, 8.0), ("goriva:2:95", 5, float("nan"))])
    df.loc[len(df)] = ["goriva:2:95", pd.NaT, 9.0, None]
    df["timestamp"] = df["timestamp"].astype("datetime64[ns, UTC]") + pd.Timedelta(nanoseconds=999)   # finer than the store keeps
    path = write("goriva", "prices_2026", df)
    r = loader.load_file(path, "goriva")
    assert (r.status, r.rows_read, r.rows_loaded, r.rows_new, r.series_new) == ("loaded", 8, 4, 4, 2)
    assert obs(store) == [("goriva:1:95", at(0), 1.5, 0), ("goriva:1:95", at(10), 1.6, 2), ("goriva:1:95", at(20), None, 4),
                          ("goriva:2:95", at(0), 8.0, 0)]            # the last row of an instant; no time or no value: left out
    assert q(store, "SELECT key, needs_review, first_ts, last_ts, n_obs FROM series ORDER BY 1") == [
        ("goriva:1:95", True, at(0), at(20), 3), ("goriva:2:95", True, at(0), at(0), 1)]
    assert q(store, "SELECT s.key, l.ts, l.value, l.flag, l.prev_ts, l.prev_value FROM series_latest l JOIN series s USING (series_id) ORDER BY 1") == [
        ("goriva:1:95", at(10), 1.6, 2, at(0), 1.5), ("goriva:2:95", at(0), 8.0, 0, None, None)]   # the newest row with a value
    (led,) = q(store, "SELECT path, sha256, bytes, rows_read, rows_loaded, series_new, first_ts, last_ts, status FROM ingest_file")
    assert led == ("raw/goriva/prices_2026.parquet", r.sha256, path.stat().st_size, 8, 4, 2, at(0), at(20), "loaded")
    again = loader.load_file(path, "goriva")
    assert (again.status, again.reason, again.rows_loaded) == ("skipped", "loaded before", 0)
    assert len(q(store, "SELECT 1 FROM ingest_file")) == 1 and len(obs(store)) == 4


def test_a_new_version_of_a_file_changes_only_what_differs(store):
    from soca_fm.store import loader

    path = write("goriva", "p", frame([("goriva:1:95", 0, 1.0), ("goriva:1:95", 10, 2.0)]))
    loader.load_file(path, "goriva")
    stamp = q(store, "SELECT updated_at FROM series_latest")
    path = write("goriva", "p", frame([("goriva:1:95", 0, 1.0), ("goriva:1:95", 10, 2.5, "provisional"), ("goriva:1:95", 20, 3.0)]))
    r = loader.load_file(path, "goriva")
    assert (r.rows_read, r.rows_loaded, r.rows_new, r.series_new) == (3, 2, 1, 0)
    assert [(v, f) for _, _, v, f in obs(store)] == [(1.0, 0), (2.5, 1), (3.0, 0)]
    assert q(store, "SELECT status FROM ingest_file ORDER BY loaded_at") == [("superseded",), ("loaded",)]
    assert q(store, "SELECT ts, value, prev_ts, prev_value FROM series_latest") == [(at(20), 3.0, at(10), 2.5)]
    assert q(store, "SELECT n_obs, last_ts FROM series") == [(2, at(10))]      # the series row may lag an hour ...
    assert q(store, "SELECT updated_at FROM series_latest") != stamp
    # ... until the nightly reconcile, or a look at series_latest, which is always exact
    assert loader.exact_counts("goriva") == 1 and q(store, "SELECT n_obs, last_ts FROM series") == [(3, at(20))]


def test_a_value_taken_back_is_gone_also_as_the_newest(store):
    from soca_fm.store import loader

    def load(*rows):
        loader.load_file(write("goriva", "p", frame([("goriva:1:95", *r) for r in rows])), "goriva")
        return q(store, "SELECT ts, value, prev_ts, prev_value FROM series_latest")

    assert load((0, 1.0), (10, 2.0), (20, 3.0), (30, 4.0)) == [(at(30), 4.0, at(20), 3.0)]
    assert load((0, 1.0), (10, 2.0), (20, 3.0), (30, None, "invalid")) == [(at(20), 3.0, at(10), 2.0)]
    assert [v for _, _, v, _ in obs(store)] == [1.0, 2.0, 3.0, None]
    assert load((0, 1.0), (10, None, "invalid"), (20, 3.0), (30, None, "invalid")) == [(at(20), 3.0, at(0), 1.0)]
    assert load(*((m, None, "invalid") for m in (0, 10, 20, 30))) == []
    assert load((0, 1.0), (10, None, "invalid")) == [(at(0), 1.0, None, None)]


def test_a_hidden_value_is_not_the_one_before_the_newest(store):
    from soca_fm.store import loader

    key, latest = "goriva:1:95", "SELECT ts, value, flag, prev_ts, prev_value FROM series_latest"

    def load(name, *rows):
        loader.load_file(write("goriva", name, frame([(key, *r) for r in rows])), "goriva")
        return q(store, latest)[0]

    assert load("a", (0, 1.0), (10, 2.0), (20, 60.0)) == (at(20), 60.0, 0, at(10), 2.0)
    # the sensor goes on failing, and what it said is flagged afterwards, the newest and the ones before it
    assert load("b", (30, 65.0), (40, 62.0)) == (at(40), 62.0, 0, at(30), 65.0)
    assert load("b", (20, 60.0, "invalid"), (30, 65.0, "invalid"), (40, 62.0, "invalid")) == (at(40), 62.0, 4, at(10), 2.0)
    assert load("c", (50, 61.0, "invalid")) == (at(50), 61.0, 4, at(10), 2.0)
    assert load("d", (60, 3.0)) == (at(60), 3.0, 0, at(10), 2.0)                      # repaired
    assert load("e", (70, 4.0)) == (at(70), 4.0, 0, at(60), 3.0)
    # two values of one file, the older one hidden; and a series that never had a good one
    assert load("f", (80, 99.0, "invalid"), (90, 5.0)) == (at(90), 5.0, 0, at(70), 4.0)
    key = "goriva:2:95"
    latest += " JOIN series USING (series_id) WHERE key = 'goriva:2:95'"
    assert load("g", (0, 98.0, "invalid"), (10, 99.0, "invalid")) == (at(10), 99.0, 4, None, None)


def test_the_latest_file_wins_and_a_file_found_late_only_fills(store):
    from soca_fm.store import loader

    old = write("arso_hydro", "h_1", frame([("arso:hydro:1:level", 0, 10.0), ("arso:hydro:1:level", 10, 11.0)]))
    os.utime(old, (old.stat().st_atime, old.stat().st_mtime - 3600))
    new = write("arso_hydro", "h_2", frame([("arso:hydro:1:level", 10, 99.0), ("arso:hydro:1:level", 20, 12.0)]))
    loader.load_file(new, "arso_hydro")                          # the notice of the new file came first
    r = loader.load_file(old, "arso_hydro", overwrite=None)      # the old one is found by the backfill
    assert (r.rows_loaded, r.rows_new) == (1, 1)
    assert [v for _, _, v, _ in obs(store)] == [10.0, 99.0, 12.0]
    assert q(store, "SELECT ts, value, prev_ts, prev_value FROM series_latest") == [(at(20), 12.0, at(10), 99.0)]
    newer = write("arso_hydro", "h_3", frame([("arso:hydro:1:level", 10, 11.5)]))
    os.utime(newer, (newer.stat().st_atime, newer.stat().st_mtime + 60))
    loader.load_file(newer, "arso_hydro", overwrite=None)        # younger than all that is loaded: it wins
    assert [v for _, _, v, _ in obs(store)] == [10.0, 11.5, 12.0]


def test_a_crash_in_the_middle_leaves_nothing_and_the_file_is_loaded_once(store, data, monkeypatch):
    from soca_fm.store import loader

    common.save_frame(frame([("goriva:1:95", 0, 1.0), ("goriva:1:95", 10, 2.0)]), "goriva", "p")

    class Killed(BaseException):                                  # not an error of the file: the process dies
        pass

    def die(step):
        if step == "copied":
            raise Killed

    monkeypatch.setattr(loader, "fault", die)
    with pytest.raises(Killed):
        loader.drain()
    assert obs(store) == [] and q(store, "SELECT 1 FROM ingest_file") == [] and len(notices(data)) == 1
    assert q(store, "SELECT 1 FROM series_latest") == []
    monkeypatch.setattr(loader, "fault", lambda step: (_ for _ in ()).throw(Killed) if step == "loaded" else None)
    with pytest.raises(Killed):                                   # dies after all the work, before the commit
        loader.drain()
    assert obs(store) == [] and len(notices(data)) == 1
    monkeypatch.setattr(loader, "fault", None)
    assert loader.drain() == (1, 2)
    assert len(obs(store)) == 2 and q(store, "SELECT rows_loaded, status FROM ingest_file") == [(2, "loaded")]
    assert notices(data) == [] and len(list((data / "outbox" / "done").glob("*/*.json"))) == 1
    # the commit happened but the notice was not put away (a crash between the two): nothing is loaded twice
    done = next((data / "outbox" / "done").glob("*/*.json"))
    os.replace(done, data / "outbox" / done.name)
    assert loader.drain() == (0, 0) and notices(data) == []
    assert q(store, "SELECT rows_loaded, status FROM ingest_file") == [(2, "loaded")] and q(store, "SELECT n_obs FROM series") == [(2,)]


def test_polls_go_in_together_and_a_bad_file_fails_alone(store, data, caplog):
    from soca_fm.store import loader

    for i in range(3):
        df = frame([("nap:fcd:71:speed", 15 * i, 50.0 + i), ("nap:fcd:72:speed", 15 * i, 60.0 + i)])
        path = common.RAW_DIR / "nap" / "_polls" / "20261220" / f"fcd_10{15 * i:02d}00.parquet"
        path.parent.mkdir(parents=True, exist_ok=True)
        if i == 1:
            path.write_bytes(b"this is no parquet")
        else:
            df.to_parquet(path, index=False)
        common.record_retrieval("nap", path, chunk=f"_polls/{path.stem}", df=df)
    common.record_retrieval("nap", common.RAW_DIR / "nap" / "_polls" / "20261220" / "fcd_gone.parquet", df=frame([("a", 0, 1.0)]))
    common.save_frame(frame([("eobs:x", 0, 1.0)]), "eobs", "grid")       # a source of the lake: not for the database
    assert [[n.path.rsplit("/", 1)[-1] for n in b] for b in loader.batches(loader.pending())] == [
        ["fcd_100000.parquet", "fcd_101500.parquet", "fcd_103000.parquet"], ["grid.parquet"]]
    assert loader.drain() == (2, 4)
    assert [v for _, _, v, _ in obs(store, "nap:fcd:71:speed")] == [50.0, 52.0]
    assert q(store, "SELECT path, status, error LIKE 'LoadError: not readable as parquet%%' FROM ingest_file WHERE status <> 'loaded'") == [
        ("raw/nap/_polls/20261220/fcd_101500.parquet", "failed", True)]
    assert len(list((data / "outbox" / "failed").iterdir())) == 1
    assert notices(data) == [] and "fcd_101500.parquet not loaded" in caplog.text
    assert q(store, "SELECT count(*) FROM series WHERE key LIKE 'eobs%%'") == [(0,)]
    assert q(store, "SELECT ts, value, prev_value FROM series_latest l JOIN series s USING (series_id) WHERE key = 'nap:fcd:72:speed'") == [
        (at(30), 62.0, 60.0)]


def test_the_day_table_replaces_its_polls(store, data):
    from soca_fm.store import loader

    class Two(Poller):
        source = "plants_live"
        feeds = {"nek": FeedSpec(every=dt.timedelta(minutes=15)), "nek_x": FeedSpec(every=dt.timedelta(minutes=15))}
        clock, n = T0, 0

        def now(self):
            return self.clock

        def fetch(self, feed):
            return b"x"

        def parse(self, feed, payload, fetched_at):
            return frame([(f"plants:{feed}:power", self.n, 700.0 + self.n)]), []

    p = Two()
    for i in range(2):
        p.n, p.clock = 15 * i, T0 + pd.Timedelta(minutes=15 * i)
        p.run(once=True)
    assert loader.drain() == (4, 4)
    p.clock = T0 + pd.Timedelta(days=1)
    p.compact()
    assert loader.drain() == (2, 0)                               # the same rows again: nothing changes
    assert q(store, "SELECT regexp_replace(path, '.*/', ''), status, rows_loaded FROM ingest_file ORDER BY path LIKE '%%polls%%', path") == [
        ("nek_20261220.parquet", "loaded", 0), ("nek_x_20261220.parquet", "loaded", 0),
        ("nek_100000.parquet", "superseded", 1), ("nek_101500.parquet", "superseded", 1),
        ("nek_x_100000.parquet", "superseded", 1), ("nek_x_101500.parquet", "superseded", 1)]
    assert len(obs(store)) == 4 and loader.missing("plants_live") == ([], set())


def test_a_poll_younger_than_its_day_table_still_counts(store, data):
    """A day may be merged before it is over: the polls that follow are in no table yet."""
    from soca_fm.store import loader

    day = write("plants_live", "nek_20261220", frame([("plants:nek:power", 0, 700.0), ("plants:nek:power", 15, 701.0)]))
    old = write("plants_live", "_polls/20261220/nek_101500", frame([("plants:nek:power", 15, 701.0)]))
    new = write("plants_live", "_polls/20261220/nek_103000", frame([("plants:nek:power", 30, 702.0)]))
    t = day.stat().st_mtime
    os.utime(old, (t - 60, t - 60))
    os.utime(new, (t + 60, t + 60))
    assert [f.path for f in loader.bronze_files("plants_live")] == [
        "raw/plants_live/nek_20261220.parquet", "raw/plants_live/_polls/20261220/nek_103000.parquet"]
    loader.load_file("raw/plants_live/_polls/20261220/nek_101500.parquet", "plants_live")
    loader.load_file("raw/plants_live/_polls/20261220/nek_103000.parquet", "plants_live")
    assert loader.backfill("plants_live")["loaded"] == 1          # the table; the younger poll is in already
    assert q(store, "SELECT regexp_replace(path, '.*/', ''), status FROM ingest_file ORDER BY path") == [
        ("nek_101500.parquet", "superseded"), ("nek_103000.parquet", "loaded"), ("nek_20261220.parquet", "loaded")]
    assert len(obs(store)) == 3 and loader.missing("plants_live") == ([], set())
    assert loader.verify(only=["plants_live"])["differences"] == []


def test_a_notice_of_a_source_newer_than_the_loader_waits_for_its_next_start(store, data, monkeypatch):
    from soca_fm.events import files as event_files
    from soca_fm.store import loader

    path = data / "raw" / "newfeed" / "files" / "20261222" / "a.json"
    path.parent.mkdir(parents=True)
    path.write_text("[]", encoding="utf-8")
    note = json.dumps({"path": "raw/newfeed/files/20261222/a.json", "source": "newfeed"})
    outbox = data / "outbox"
    outbox.mkdir(exist_ok=True)
    (outbox / "20261222T210000_a.json").write_text(note, encoding="utf-8")
    waiting = lambda: sorted(p.parent.name for p in outbox.rglob("*_a.json"))  # noqa: E731
    assert loader.run(once=True) == 0 and waiting() == ["unknown"]
    assert loader.run(once=True) == 0 and waiting() == ["unknown"]          # tried again, still not known
    real = event_files.kind_of
    monkeypatch.setattr(event_files, "kind_of", lambda p: "new" if "newfeed" in p else real(p))
    read = []
    monkeypatch.setattr(event_files, "load_file",
                        lambda p, source, **kw: read.append(p) or loader.LoadResult(p, source, "loaded"))
    assert loader.run(once=True) == 0 and len(read) == 1 and waiting() == ["20261222"]


def test_the_notice_of_a_working_copy_is_ticked_off_and_one_set_aside_clears_itself(store, data, caplog):
    from soca_fm.store import loader

    live = frame([("radiation:krsko:dose", 0, 90.0)])
    path = data / "raw" / "radioaktivnost" / "_polls" / "live" / "latest.parquet"
    path.parent.mkdir(parents=True)
    live.to_parquet(path, index=False)
    outbox = data / "outbox"
    note = json.dumps({"path": "raw/radioaktivnost/_polls/live/latest.parquet", "source": "radioaktivnost"})
    other = json.dumps({"path": "raw/newfeed/_polls/live/latest.parquet", "source": "newfeed"})
    for folder, name, text in (("unknown", "1_old.json", note), (".", "2_new.json", note), (".", "3_other.json", other)):
        (outbox / folder).mkdir(parents=True, exist_ok=True)
        (outbox / folder / name).write_text(text, encoding="utf-8")
    assert loader.run(once=True) == 0
    # the one an older loader set aside and the new one are done; the same place of a source not named still waits
    assert [p.name for p in sorted((outbox / "unknown").glob("*.json"))] == ["3_other.json"]
    assert {p.name for p in (outbox / "done").rglob("*.json")} == {"1_old.json", "2_new.json"}
    assert "radioaktivnost" not in "".join(r.getMessage() for r in caplog.records if r.levelname == "WARNING")
    assert obs(store) == []  # not read: its readings come with the tables of the days


def test_without_the_database_the_notices_wait(store, data, monkeypatch, caplog):
    from soca_fm import config
    from soca_fm.store import db as store_db
    from soca_fm.store import loader

    beats = []
    good = os.environ["SOCA_FM_DATABASE_URL"]
    monkeypatch.setenv("SOCA_FM_DATABASE_URL", "postgresql://nobody:x@127.0.0.1:1/none?connect_timeout=1")
    config.reload()
    store_db.close()
    monkeypatch.setattr(store_db, "pool", lambda: (_ for _ in ()).throw(loader.psycopg_pool.PoolTimeout("no connection")))
    common.save_frame(frame([("goriva:1:95", 0, 1.0)]), "goriva", "p")      # the connector does not notice
    monkeypatch.setattr(common, "ON_WRITE", [lambda *a: beats.append(a)])
    assert loader.run(once=True) == 1 and len(notices(data)) == 1 and beats == []
    assert "the database does not answer" in caplog.text and not [r for r in caplog.records if r.levelname == "ERROR"]
    monkeypatch.undo()                                            # the database is back
    monkeypatch.setattr(common, "ON_WRITE", [lambda *a: beats.append(a)])
    for name, sub in (("DATA_DIR", ""), ("RAW_DIR", "raw"), ("PROVENANCE_DIR", "provenance"), ("OUTBOX_DIR", "outbox")):
        monkeypatch.setattr(common, name, data / sub if sub else data)
    monkeypatch.setenv("SOCA_FM_DATABASE_URL", good)
    config.reload()
    assert loader.run(once=True) == 0 and notices(data) == [] and len(obs(store)) == 1
    assert beats == [("loader", "heartbeat", "load", 1)]


def test_forecasts_are_stored_as_issued(store):
    from soca_fm.store import loader

    runs = [pd.Timestamp("2026-12-20 00:00", tz="UTC"), pd.Timestamp("2026-12-20 12:00", tz="UTC")]
    rows = [("ecmwf:46.00_14.50:2t", 720, 1.0), ("ecmwf:46.00_14.50:2t", 780, 2.0)]
    for i, issue in enumerate(runs):
        df = frame([(k, m, v + i) for k, m, v in rows], issue_time=issue, model="ifs", lat=46.0, lon=14.5)
        r = loader.load_file(write("ecmwf_opendata", f"ifs_{issue:%Y%m%d%H}", df), "ecmwf_opendata")
        assert (r.status, r.rows_loaded, r.series_new) == ("loaded", 2, 1 - i)
    assert q(store, "SELECT name, version, kind FROM model") == [("ecmwf_opendata:ifs", "provider", "nwp")]
    got = q(store, """SELECT r.issue_time, v.valid_ts, v.q, v.value FROM forecast_value v JOIN forecast_run r USING (run_id)
                      JOIN series s USING (series_id) WHERE s.backend = 'forecast' ORDER BY 1, 2""")
    assert got == [(runs[0], at(720), -1, 1.0), (runs[0], at(780), -1, 2.0), (runs[1], at(720), -1, 2.0), (runs[1], at(780), -1, 3.0)]
    assert obs(store) == [] and q(store, "SELECT 1 FROM series_latest") == []


def test_values_loaded_before_get_the_flags_that_are_known_today(store, monkeypatch):
    from soca_fm.store import loader, maintenance, stale

    t = [pd.Timestamp(d, tz="UTC") for d in ("2025-03-01", "2025-03-01", "2025-05-01", "2025-05-02", "2025-05-03", "2025-05-04")]
    key = ["drinking_water:1:lead", *["drinking_water:1:ecoli"] * 5]
    df = pd.DataFrame({"series_id": key, "timestamp": t, "value": [2.0, 4.0, 100.0, 7.0, 1.0, 80.0],
                       "quality_flag": ["below_detection", "fewer_than", "above_range", "above_range", None, "above_range"]})
    now = flags._BY_SOURCE["drinking_water"]
    path = write("drinking_water", "samples", df)
    with pytest.raises(SystemExit, match="the loader comes first"):
        loader.set_flags(path)
    monkeypatch.setitem(flags._BY_SOURCE, "drinking_water", dict.fromkeys(now, flags.OTHER))   # as before D-199
    loader.load_file(path, "drinking_water")
    monkeypatch.setitem(flags._BY_SOURCE, "drinking_water", now)
    assert loader.load_file(path, "drinking_water").reason == "loaded before"
    with store.connect(autocommit=True) as conn:
        assert maintenance.compress(pause_s=0, conn=conn)["compressed_now"] == 2
        maintenance.aggregates(pause_s=0, conn=conn)
        conn.execute("UPDATE obs SET value = 8 WHERE value = 7")                 # the store holds something else: left alone
        maintenance.aggregates(pause_s=0, conn=conn)
        means = conn.execute("SELECT * FROM obs_1d ORDER BY 1, 2").fetchall()
        old = set(stale.stale_months(conn))                                      # of 2024: no values, no means
        res = loader.set_flags(path)
        assert (res["values"], res["instants"], res["latest"]) == (4, 3, 2)
        assert [(v, f) for _, _, v, f in obs(store)] == [(4, 7), (100, 8), (8, 9), (1, 0), (80, 8), (2, 6)]
        assert conn.execute("SELECT value, flag FROM series_latest ORDER BY 1").fetchall() == [(2, 6), (80, 8)]
        # only the days written to are stale, not all from the first to the last
        assert {m for _, m in set(stale.stale_months(conn)) - old} == {dt.date(2025, 3, 1), dt.date(2025, 5, 1)}
        assert (again := loader.set_flags(path))["values"] == 0 and again["latest"] == 0
        maintenance.aggregates(pause_s=0, conn=conn)
        assert conn.execute("SELECT * FROM obs_1d ORDER BY 1, 2").fetchall() == means
    command.downgrade(store.alembic, "0030")                                     # and back
    assert [(v, f) for _, _, v, f in obs(store)] == [(4, 9), (100, 9), (8, 9), (1, 0), (80, 9), (2, 9)]
    assert q(store, "SELECT DISTINCT flag FROM series_latest") == [(9,)]


def test_a_newer_table_leaves_the_old_flags_to_the_command(store, monkeypatch):
    from soca_fm.store import loader, maintenance, stale

    t = [pd.Timestamp(d, tz="UTC") for d in ("2025-03-01", "2025-05-01", "2025-06-01")]
    df = pd.DataFrame({"series_id": "drinking_water:1:lead", "timestamp": t, "value": [2.0, 5.0, 3.0],
                       "quality_flag": ["below_detection", None, "below_detection"]})
    now = flags._BY_SOURCE["drinking_water"]
    monkeypatch.setitem(flags._BY_SOURCE, "drinking_water", dict.fromkeys(now, flags.OTHER))   # as before D-199
    loader.load_file(write("drinking_water", "samples", df[:2]), "drinking_water")
    monkeypatch.setitem(flags._BY_SOURCE, "drinking_water", now)
    with store.connect(autocommit=True) as conn:
        maintenance.aggregates(pause_s=0, conn=conn)
        old = set(stale.stale_months(conn))
        path = write("drinking_water", "samples", df)
        assert loader.load_file(path, "drinking_water").rows_loaded == 1
        assert [(v, f) for _, _, v, f in obs(store)] == [(2, 9), (5, 0), (3, 6)]
        assert {m for _, m in set(stale.stale_months(conn)) - old} == {dt.date(2025, 6, 1)}      # not all from March on
    assert loader.set_flags(path)["values"] == 1 and [f for *_, f in obs(store)] == [6, 0, 6]


def test_the_table_of_flags_and_the_code_agree(store):
    known = {"ok": 0, "provisional": 1, "suspect": 2, "gap_filled": 3, "invalid": 4, "estimated": 5, "below_detection": 6,
             "fewer_than": 7, "above_range": 8, "other": 9}
    assert dict(q(store, "SELECT code, flag_id FROM flag")) == known == {c: getattr(flags, c.upper()) for c in known}
    assert [f for (f,) in q(store, "SELECT flag_id FROM flag WHERE masks")] == list(flags.MASKING)


def test_what_is_not_a_table_is_left_alone(store, data):
    from soca_fm.store import loader

    assert loader.load_file(data / "raw" / "goriva" / "files" / "x.parquet", "goriva").reason == "not a table of the raw layout"
    assert loader.load_file(data / "raw" / "eobs" / "x.parquet", "eobs").reason == "a source of the lake"
    assert loader.load_file(data / "raw" / "goriva" / "x.parquet", "goriva").status == "gone"
    with pytest.raises(loader.LoadError, match="no column value"):
        loader.load_file(write("goriva", "odd", pd.DataFrame({"series_id": ["a"], "timestamp": [T0]})), "goriva")
    assert q(store, "SELECT 1 FROM ingest_file") == []
    r = loader.load_file(write("goriva", "empty", frame([("goriva:1:95", 0, None)])), "goriva")
    assert (r.status, r.reason) == ("skipped", "no rows for this store")
    assert q(store, "SELECT status, error FROM ingest_file") == [("skipped", "no rows for this store")]


def test_backfill_reconcile_and_verify(store, data, monkeypatch):
    from soca_fm.store import loader

    monkeypatch.setattr(loader, "COPY_ROWS", 10)                  # so that the test's tables count as large
    keys = [f"arso:hydro:{i}:level" for i in range(8)]
    for n in range(3):                                            # overlapping files, as "recent" downloads are
        df = frame([(k, 10 * (n + j), float(100 * n + j + i)) for i, k in enumerate(keys) for j in range(4)])
        path = write("arso_hydro", f"recent_{n}", df)
        os.utime(path, (path.stat().st_atime, path.stat().st_mtime - 3600 + 60 * n))
    res = loader.backfill("arso_hydro", workers=3)
    assert (res["files"], res["loaded"], res["failed"], res["rows_read"]) == (3, 3, 0, 96)
    assert len(obs(store)) == 8 * 6 and loader.backfill("arso_hydro")["files"] == 0
    assert [v for _, _, v, _ in obs(store, keys[0])] == [0.0, 100.0, 200.0, 201.0, 202.0, 203.0]
    ver = loader.verify(sample=5, seed=1)
    assert (ver["series"], ver["sources"], ver["differences"]) == (5, 1, []) and ver["rows"] == 30
    assert loader.exact_counts("arso_hydro") == 8 and loader.exact_counts("arso_hydro") == 0
    with store.connect() as conn:                                 # a value changed behind the loader's back
        conn.execute("UPDATE obs SET value = 0 WHERE series_id = (SELECT series_id FROM series WHERE key = %s) AND ts = %s", [keys[3], at(0)])
    (diff,) = loader.verify(sample=8, seed=2)["differences"]
    assert diff["key"] == keys[3] and diff["files"][0] == diff["store"][0] == 6 and diff["files"][3] - diff["store"][3] == 3.0
    # a file whose notice was lost, a file that changed, and a count that drifted
    lost = write("arso_hydro", "recent_3", frame([(keys[0], 90, 5.0)]))
    os.utime(lost, (lost.stat().st_atime, lost.stat().st_mtime - 1800))
    df.loc[(df.series_id == keys[1]) & (df.timestamp == at(50)), "value"] = -1.0
    write("arso_hydro", "recent_2", df)
    with store.connect() as conn:
        conn.execute("UPDATE series SET n_obs = 1 WHERE key = %s", [keys[2]])
    rec = loader.reconcile(min_free_gb=0)
    assert rec["sources"]["arso_hydro"] == {"missing": 2, "lost": 1, "loaded": 2, "failed": 0, "rows": 2, "series_corrected": 2}
    assert q(store, "SELECT n_obs FROM series WHERE key = ANY(%s) ORDER BY key", [keys[:3]]) == [(7,), (6,), (6,)]
    assert obs(store, keys[1])[-1][2] == -1.0
    assert q(store, "SELECT status, count(*) FROM ingest_file GROUP BY 1 ORDER BY 1") == [("loaded", 4), ("superseded", 1)]
    assert loader.reconcile(min_free_gb=0)["sources"]["arso_hydro"]["missing"] == 0
    assert loader.main(["verify", "--sample", "8"]) == 1          # the value changed by hand is still found
    st = loader.status()
    assert st["waiting"] == 0 and {(x["status"], x["files"]) for x in st["ledger"]} == {("loaded", 4), ("superseded", 1)}


def test_a_file_written_again_with_the_same_content_is_not_missing(store, data):
    from soca_fm.store import loader

    path = write("goriva", "prices", frame([("goriva:a:nmb95", 0, 1.5)]))
    assert loader.backfill("goriva")["loaded"] == 1
    t = path.stat().st_mtime + 3600
    os.utime(path, (t, t))
    assert len(loader.missing("goriva")[0]) == 1
    res = loader.reconcile(min_free_gb=0)["sources"]["goriva"]
    assert (res["missing"], res["loaded"], res["failed"]) == (1, 0, 0)
    assert loader.missing("goriva") == ([], set())                # the ledger knows the new time
    assert q(store, "SELECT status, rows_loaded FROM ingest_file") == [("loaded", 1)] and len(obs(store)) == 1


def test_a_notice_of_the_same_content_tells_the_ledger_the_new_time_of_the_file(store, data):
    from soca_fm.store import loader

    def again(df, later):
        path = write("goriva", "prices", df)
        t = path.stat().st_mtime + later
        os.utime(path, (t, t))
        return path

    first = frame([("goriva:a:nmb95", 0, 1.5)])
    path = again(first, -7200)
    sha = common.sha256_file(path)
    assert loader.backfill("goriva")["loaded"] == 1
    again(first, -3600)
    common.write_notice("goriva", "raw/goriva/prices.parquet", sha, 1, "table")
    assert loader.run(once=True) == 0 and notices(data) == []
    assert loader.missing("goriva") == ([], set())                # nothing is left for the night
    # another content came in between and its own notice was lost: the night must still find it
    again(frame([("goriva:a:nmb95", 0, 2.5)]), -1800)
    common.write_notice("goriva", "raw/goriva/prices.parquet", sha, 1, "table")
    assert loader.run(once=True) == 0 and [v for _, _, v, _ in obs(store)] == [1.5]
    res = loader.reconcile(min_free_gb=0)["sources"]["goriva"]
    assert (res["missing"], res["lost"], res["loaded"]) == (1, 1, 1) and [v for _, _, v, _ in obs(store)] == [2.5]


def test_the_night_leaves_a_source_alone_until_its_history_is_loaded(store, data, monkeypatch):
    """The service loads new files of every source from the first day. That must not make the
    nightly reconcile load the history (arso_meteo: two hundred million rows) by itself."""
    from soca_fm.registry import sources
    from soca_fm.store import loader

    old = write("arso_meteo", "halfhourly_1991", frame([("arso:meteo:1:t", -100000, 1.0)]))
    os.utime(old, (old.stat().st_atime, old.stat().st_mtime - 86400))
    old = write("arso_meteo", "halfhourly_1990", frame([("arso:meteo:1:t", -200000, 0.5)]))
    os.utime(old, (old.stat().st_atime, old.stat().st_mtime - 90000))
    common.save_frame(frame([("arso:meteo:1:t", 0, 2.0)]), "arso_meteo", "halfhourly_2026")
    assert loader.drain() == (1, 1) and loader.backfilled_sources() == []
    assert loader.reconcile(min_free_gb=0)["sources"] == {} and len(obs(store)) == 1
    assert loader.verify()["series"] == 0
    assert loader.backfill("arso_meteo", limit=1)["loaded"] == 1 and loader.backfilled_sources() == []   # not finished
    assert loader.backfill("arso_meteo")["loaded"] == 1 and loader.backfilled_sources() == ["arso_meteo"]
    with store.connect() as conn:                                 # the registry's own run keeps the mark
        sources.sync(conn, {"arso_meteo": __import__("soca_fm.ingest.arso_meteo", fromlist=["x"])})
        sources.sync(conn, {"arso_meteo": __import__("soca_fm.ingest.arso_meteo", fromlist=["x"])})
    assert loader.backfilled_sources() == ["arso_meteo"]
    late = write("arso_meteo", "halfhourly_1992", frame([("arso:meteo:1:t", -50000, 3.0)]))
    os.utime(late, (late.stat().st_atime, late.stat().st_mtime - 3600))
    monkeypatch.setattr(loader.shutil, "disk_usage", lambda path: type("U", (), {"free": 50e9})())
    with pytest.raises(SystemExit, match="less than 100 GB free"):            # the night keeps the disk limit
        loader.reconcile()
    monkeypatch.undo()
    for name, sub in (("DATA_DIR", ""), ("RAW_DIR", "raw"), ("PROVENANCE_DIR", "provenance"), ("OUTBOX_DIR", "outbox")):
        monkeypatch.setattr(common, name, data / sub if sub else data)
    monkeypatch.setenv("SOCA_FM_DATABASE_URL", f"{store.url}{'&' if '?' in store.url else '?'}options=-csearch_path%3D{store.name},public")
    assert loader.reconcile(min_free_gb=0)["sources"]["arso_meteo"]["loaded"] == 1 and len(obs(store)) == 4


def test_the_means_of_a_new_year_wait_for_its_first_whole_bucket(store):
    """2 January 2027, a little after midnight UTC: TimescaleDB refused a window of nine minutes, and all stopped."""
    from soca_fm.store import loader, maintenance

    start = pd.Timestamp("2026-12-29", tz="UTC")
    df = pd.DataFrame({"series_id": "goriva:1:95", "timestamp": [start + pd.Timedelta(hours=i) for i in range(6 * 24)], "value": 1.0})
    loader.load_file(write("goriva", "turn", df), "goriva")
    at = lambda *t: dt.datetime(*t, tzinfo=dt.UTC)  # noqa: E731
    with store.connect(autocommit=True) as conn:
        def run(*t):
            made = maintenance.aggregates(pause_s=0, conn=conn, now=at(*t))
            last = []
            for view in ("obs_1h", "obs_1d"):   # what is stored, without what the view adds from obs when it is read
                conn.execute(f"ALTER MATERIALIZED VIEW {view} SET (timescaledb.materialized_only = true)")
                last.append(conn.execute(f"SELECT max(ts) FROM {view}").fetchone()[0])
            return made["obs_1h"], made["obs_1d"], *last
        assert run(2027, 1, 1, 0, 9) == (1, 1, at(2026, 12, 30, 23), at(2026, 12, 30))
        assert run(2027, 1, 2, 0, 9) == (1, 1, at(2026, 12, 31, 23), at(2026, 12, 31))       # the old year whole, nothing of the new
        assert run(2027, 1, 2, 1, 0) == (2, 1, at(2027, 1, 1, 0), at(2026, 12, 31))          # exactly one hour
        assert run(2027, 1, 2, 23, 59) == (2, 1, at(2027, 1, 1, 22), at(2026, 12, 31))
        assert run(2027, 1, 3, 0, 0) == (2, 2, at(2027, 1, 1, 23), at(2027, 1, 1))           # exactly one day
        assert conn.execute("SELECT count(*), sum(n) FROM obs_1d").fetchone() == (4, 96)


def test_a_window_is_refreshed_only_if_a_whole_bucket_lies_in_it():
    from soca_fm.store.maintenance import holds_a_bucket

    at = lambda *t: dt.datetime(*t, tzinfo=dt.UTC)  # noqa: E731
    hour, day = dt.timedelta(hours=1), dt.timedelta(days=1)
    assert holds_a_bucket(at(2027, 1, 1), at(2027, 1, 1, 1), hour) and not holds_a_bucket(at(2027, 1, 1), at(2027, 1, 1, 0, 59), hour)
    assert not holds_a_bucket(at(2027, 1, 1, 0, 30), at(2027, 1, 1, 1, 45), hour)            # longer than an hour, no whole one
    assert not holds_a_bucket(at(2027, 1, 1, 12), at(2027, 1, 2, 18), day) and holds_a_bucket(at(2027, 1, 1, 12), at(2027, 1, 3), day)
    assert not holds_a_bucket(at(2027, 1, 2), at(2027, 1, 1), day) and not holds_a_bucket(at(2027, 1, 1), at(2027, 1, 1), hour)
    assert holds_a_bucket(at(1961, 1, 1), at(1961, 1, 2), day) and not holds_a_bucket(at(1961, 1, 1, 1), at(1961, 1, 2, 1), day)
    # the days are of UTC: where summer time begins (23 h in Slovenia) or ends (25 h), a day is as long as any other
    zone = ZoneInfo("Europe/Ljubljana")
    for d in (dt.date(2026, 3, 29), dt.date(2026, 10, 25)):
        assert holds_a_bucket(at(d.year, d.month, d.day), at(d.year, d.month, d.day + 1), day)
        local = [dt.datetime.combine(d + dt.timedelta(days=i), dt.time(), zone) for i in (0, 1)]
        assert not holds_a_bucket(*local, day) and holds_a_bucket(*local, hour)              # a local day holds no whole day of UTC


def test_compression_and_aggregates_after_the_backfill(store):
    from soca_fm.store import loader, maintenance

    old = pd.Timestamp("2025-03-01", tz="UTC")
    df = pd.DataFrame({"series_id": "goriva:1:95", "timestamp": [old + pd.Timedelta(minutes=20 * i) for i in range(6)],
                       "value": [1.0, 2.0, 3.0, 4.0, 5.0, 60.0], "quality_flag": [None] * 5 + ["invalid"]})
    loader.load_file(write("goriva", "old", df), "goriva")
    with store.connect(autocommit=True) as conn:
        assert maintenance.size(conn=conn)["compressed"] == 0
        res = maintenance.compress(pause_s=0, conn=conn)
        assert res["compressed_now"] == 1 and res["after"]["compressed"] == 1
        assert maintenance.compress(pause_s=0, conn=conn)["compressed_now"] == 0          # nothing left: safe to repeat
        now = dt.datetime(2026, 12, 30, 12, tzinfo=dt.UTC)
        assert maintenance.aggregates(pause_s=0, conn=conn, now=now) == {"obs_1h": 2, "obs_1d": 2}
        assert conn.execute("SELECT ts, mean, min, max, n FROM obs_1h ORDER BY ts").fetchall() == [
            (old.to_pydatetime(), 2.0, 1.0, 3.0, 3), ((old + pd.Timedelta(hours=1)).to_pydatetime(), 4.5, 4.0, 5.0, 2)]
        assert conn.execute("SELECT mean, n FROM obs_1d").fetchall() == [(3.0, 5)]          # the invalid value is left out
        assert maintenance.aggregates(pause_s=0, conn=conn, first_day=dt.date(2026, 1, 5), now=now) == {"obs_1h": 1, "obs_1d": 1}
        span = {"first_day": dt.date(2025, 2, 28), "last_day": dt.date(2025, 3, 2)}
        assert maintenance.aggregates(pause_s=0, conn=conn, now=now, **span) == {"obs_1h": 1, "obs_1d": 1}   # one year, not two
    # a late correction into a compressed chunk still works
    df.loc[0, "value"] = 1.5
    r = loader.load_file(write("goriva", "old", df), "goriva")
    assert (r.rows_loaded, r.rows_new) == (1, 0) and obs(store)[0][2] == 1.5
    # also when the session's limit on decompressed tuples is lower than the file needs (a yearly archive written again)
    df.loc[1, "value"] = 2.5
    with store.connect() as conn:
        conn.execute("SET timescaledb.max_tuples_decompressed_per_dml_transaction = 1")
        r = loader.load_file(write("goriva", "old", df), "goriva", conn=conn)
    assert (r.rows_loaded, r.rows_new) == (1, 0) and obs(store)[1][2] == 2.5


def test_a_limit_of_the_configuration_fails_the_file_and_not_the_queue():
    import psycopg

    from soca_fm.store import loader

    assert loader._transient(psycopg.OperationalError("connection refused"))
    assert not loader._transient(psycopg.errors.ConfigurationLimitExceeded("tuple decompression limit exceeded by operation"))
