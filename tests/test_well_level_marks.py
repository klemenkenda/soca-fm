"""Levels of wells at 0 m above the sea and below are marked, in new tables and in those that are there. Values are made up."""

import datetime as dt

import pandas as pd
import pytest
from other_connection import notices, writes
from test_loader import data, store  # noqa: F401
from test_stale import FREE, recent, settle
from test_stale import load as load_recent

from soca_fm.ingest import arso_hydro, common
from soca_fm.store import loader, stale
from soca_fm.store import well_level_marks as marks

DAYS = ["1969-07-10", "1969-07-20", "1983-12-31", "2003-10-01"]
WELLS = {  # sifra: levels; which of them cannot be
    "00001": ([280.4, 0.0, 279.9, 281.0], [1]),
    "00002": ([0.0, 45.1, 44.8, 0.0], [0, 3]),  # its newest value too
    "00003": ([2.1, 0.0, -0.2, 1.9], []),  # by the coast
    "00004": ([-7.9, -3.2, 0.0, -5.0], [0, 1, 2, 3]),  # nothing above 0
    "00005": ([300.0, 301.0, 302.0, 303.0], []),
}


def table(sifra):
    level, temp = (f"arso:hydro:ground:{sifra}:{v}:daily" for v in ("gw_level_m_asl", "water_temp_c"))
    rows = [(level, d, v) for d, v in zip(DAYS, WELLS[sifra][0], strict=True)] + [(temp, d, 0.0) for d in DAYS]
    df = pd.DataFrame(rows, columns=["series_id", "timestamp", "value"])
    return df.assign(timestamp=pd.to_datetime(df["timestamp"], utc=True))


def wrong(sifra):
    return [i for i, f in enumerate(arso_hydro.mark_levels(table(sifra)).get("quality_flag", [])) if f == "invalid"]


@pytest.mark.parametrize("sifra", WELLS)
def test_only_levels_that_cannot_be_are_marked(sifra):
    assert wrong(sifra) == WELLS[sifra][1]
    assert arso_hydro.mark_levels(table(sifra))["value"].tolist() == table(sifra)["value"].tolist()


def test_a_fetched_table_is_marked_and_an_empty_cell_is_no_zero():
    class Session:
        @staticmethod
        def get(*a, **k):
            class R:
                content = "Datum;nivo (m)\n01.01.1970;280,5\n02.01.1970;0\n03.01.1970;\n04.01.1970;281\n".encode()
                raise_for_status = staticmethod(lambda: None)

            return R

    d = arso_hydro.fetch_archive(Session, "ground", "00001", 1970, 1970)
    assert d["value"].tolist() == [280.5, 0.0, 281.0] and d["quality_flag"].eq("invalid").tolist() == [False, True, False]
    assert "quality_flag" not in arso_hydro.fetch_archive(Session, "surface", "00001", 1970, 1970)  # rivers: not by this rule


def rows(store):  # noqa: F811
    with store.connect() as c:
        return c.execute("SELECT s.key, o.ts, o.value, o.flag FROM obs o JOIN series s USING (series_id) ORDER BY 1, 2").fetchall()


@pytest.fixture
def stored(store):  # noqa: F811
    """As the tables were written until now."""
    for sifra in WELLS:
        loader.load_file(common.save_frame(table(sifra), arso_hydro.NAME, f"archive_ground_{sifra}"), arso_hydro.NAME)
    return store


def right(store, before):  # noqa: F811
    got = rows(store)
    assert [r[:3] for r in got] == [r[:3] for r in before]  # no value changed, none gone
    marked = {(r[0].split(":")[3], r[1].strftime("%Y-%m-%d")) for r in got if r[3] == 4}
    assert marked == {(s, DAYS[i]) for s, (_, bad) in WELLS.items() for i in bad}
    assert {r[3] for r in got} == {0, 4}
    with store.connect() as c:
        flag, prev = c.execute("SELECT flag, prev_value FROM series_latest JOIN series USING (series_id) WHERE key LIKE '%:00002:gw%'").fetchone()
    assert flag == 4 and prev == 44.8


def test_the_stored_ones_are_marked_day_by_day(stored):
    before = rows(stored)
    said = marks.run()
    assert said == {"applied": False, "values": 7, "wells": 3, "to_mark": 7, "days": 4, "months": 3, "files": 3}
    assert rows(stored) == before and marks.run() == said  # nothing written
    done = marks.run(apply=True)
    assert (done["to_mark"], done["written_by_loader"], done["left"]) == (7, 0, 0)
    right(stored, before)
    again = marks.run()
    assert (again["values"], again["to_mark"], again["files"]) == (7, 0, 0)
    assert loader.missing(arso_hydro.NAME)[0] == []  # the loader has nothing to do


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
        c.execute("UPDATE obs SET value = 279.5 WHERE value = 0 AND series_id = (SELECT series_id FROM series WHERE key LIKE '%:00001:gw%')")
    before = rows(stored)
    assert marks.main(["--apply"]) == 2 and "1 of 7" in capsys.readouterr().err
    assert rows(stored) == before


def test_only_the_days_that_were_marked_are_stale_and_their_means_forget_the_zeros(stored):
    """Not all the years between them: their means would be made again for every series."""
    load_recent("now", recent(), [1.0])
    with stored.connect(autocommit=True) as conn:
        for (chunk,) in conn.execute("SELECT format('%I.%I', chunk_schema, chunk_name) FROM timescaledb_information.chunks WHERE hypertable_schema = current_schema() AND hypertable_name = 'obs' AND range_end < now() - interval '1 year'").fetchall():
            conn.execute("SELECT compress_chunk(%s::regclass, if_not_compressed => true)", [chunk])  # as on sentinel
        settle(conn)
        assert stale.stale_months(conn) == []
        zeros = "SELECT count(*) FROM obs_1d JOIN series USING (series_id) WHERE key LIKE '%:gw_level_m_asl:daily' AND mean <= 0 AND n > 0"
        assert conn.execute(zeros).fetchone() == (9,)
        before = stale.stretches(conn)
        marks.run(apply=True)
        new = {s for view, spans in stale.stretches(conn).items() for s in spans if s not in before[view]}
        assert new and max(b - a for a, b in new) <= 11 * 86400 * 1_000_000  # days close together are one stretch
        assert {m for v, m in stale.stale_months(conn) if v == "obs_1d"} == {dt.date.fromisoformat(d).replace(day=1) for d in DAYS}
        assert stale.night(conn, **FREE)["why"] == "all done"
        assert conn.execute(zeros).fetchone() == (2,)  # the well by the coast


def test_every_day_is_kept_by_itself_and_the_loader_goes_on_meanwhile(stored, monkeypatch):
    """One transaction for all held its locks to the end, and the live loader waited for the whole run."""
    said, flagged = notices(stored, monkeypatch), []

    def other(what):
        assert writes(stored) == len(rows(stored))
        if what == "day":
            flagged.append(sum(r[3] == 4 for r in rows(stored)))

    monkeypatch.setattr(marks, "fault", other)
    assert marks.run(apply=True)["left"] == 0
    assert flagged == [2, 4, 5, 7]
    assert len(said) == 3 and all(known for _, known in said)
    assert loader.drain()[1] == 0  # the notices: nothing is left to load
