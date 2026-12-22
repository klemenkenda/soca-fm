"""Small identity columns end at 32,767: writing again what is there must not use up a number."""

from __future__ import annotations

import threading
from types import SimpleNamespace

import pytest

from soca_fm.forecast import run
from soca_fm.registry import quantities, rows, sources
from soca_fm.store import loader


def counter(conn, table, column):
    name = conn.execute("SELECT pg_get_serial_sequence(%s, %s)", [table, column]).fetchone()[0]
    return conn.execute(f"SELECT last_value, is_called FROM {name}").fetchone()


def test_a_second_sync_writes_nothing_and_leaves_the_counters(db):
    mods = sources.modules()
    assert sources.sync(db, mods) == len(mods)
    assert quantities.sync(db) == len(quantities.read())
    before = counter(db, "source", "source_id"), counter(db, "quantity", "quantity_id")
    assert before[0][0] == len(mods)
    for _ in range(2):
        assert sources.sync(db, mods) == 0
        assert quantities.sync(db) == 0
    assert (counter(db, "source", "source_id"), counter(db, "quantity", "quantity_id")) == before


def module(title, watch=()):
    prov = {
        "publisher": title,
        "landing": "https://example.org",
        "licence": "x",
        "licence_url": "",
        "watch": list(watch),
    }
    return SimpleNamespace(DESCRIPTION=title, DOMAIN="meteo", PROVENANCE=prov)


def test_a_change_is_written_and_what_others_keep_in_meta_stays(db):
    sources.sync(db, {"arso_meteo": module("one", ["to settle"])})
    db.execute(
        """UPDATE source SET meta = meta || '{"loader": {"a": 1}, "gaps": [1], "old": 1}' WHERE name = 'arso_meteo'"""
    )
    ident = db.execute("SELECT source_id FROM source WHERE name = 'arso_meteo'").fetchone()
    before = counter(db, "source", "source_id")
    assert sources.sync(db, {"arso_meteo": module("two")}) == 1
    got = db.execute("SELECT source_id, publisher, watch, meta FROM source WHERE name = 'arso_meteo'").fetchone()
    assert got[0] == ident[0] and got[1] == "two" and not got[2]
    assert got[3]["loader"] == {"a": 1} and got[3]["gaps"] == [1] and "old" not in got[3] and "registry" not in got[3]
    assert sources.sync(db, {"arso_meteo": module("two")}) == 0
    assert counter(db, "source", "source_id") == before


def test_the_model_of_a_forecast_keeps_its_number(db):
    first = db.execute(run._MODEL, ["m", "1", "statistical"]).fetchone()
    before = counter(db, "model", "model_id")
    assert db.execute(run._MODEL, ["m", "1", "ml"]).fetchall() == [first]
    assert db.execute("SELECT kind FROM model WHERE name = 'm'").fetchall() == [("ml",)]
    assert counter(db, "model", "model_id") == before


def test_loading_a_provider_forecast_again_keeps_the_number_of_its_model(db):
    db.execute("CREATE TEMP TABLE _fc (model text)")
    db.execute("INSERT INTO _fc VALUES ('a'), ('a'), ('b')")
    assert db.execute(loader._FC_MODELS).rowcount == 2
    before = counter(db, "model", "model_id")
    assert db.execute(loader._FC_MODELS).rowcount == 0
    assert counter(db, "model", "model_id") == before


ROW = {"code": "q", "name_en": "a", "name_sl": "a", "unit": "1", "setting": None, "valid_min": 0.5, "valid_max": None}


@pytest.mark.parametrize("what", ["quantity", "model"])
def test_two_at_once_make_one_row(db_schema, what):
    """The second waits for the first and then finds its row."""

    def write(conn, text):
        if what == "quantity":
            return rows.write(conn, "quantity", "code", {**ROW, "name_en": text, "meta": {}})
        return conn.execute(run._MODEL, ["m", "1", text]).fetchone()[0]

    got = []
    with db_schema.connect() as one, db_schema.connect() as two:
        first = write(one, "ml")
        t = threading.Thread(target=lambda: (got.append(write(two, "ml")), two.commit()))
        t.start()
        t.join(0.5)
        assert t.is_alive() and not got  # it waits
        one.commit()
        t.join(10)
        assert got == [0 if what == "quantity" else first]
        assert one.execute(f"SELECT count(*) FROM {what}").fetchone()[0] == 1
