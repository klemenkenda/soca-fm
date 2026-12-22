"""Small identity columns end at 32,767: writing again what is there must not use up a number."""

from __future__ import annotations

import threading
from types import SimpleNamespace

import pytest

from soca_fm.forecast import run
from soca_fm.jobs import supervisor
from soca_fm.registry import quantities, rows, sources
from soca_fm.store import grants, loader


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


def test_a_counter_that_runs_out_is_a_problem_in_time():
    assert supervisor.counter_problem([("a.id", 0, 32767), ("b.id", 22_000, 32767)]) == {}
    p = supervisor.counter_problem([("a.id", 23_000, 32767), ("b.id", 5, 32767)])["counters"]
    assert p["level"] == "warning" and "a.id" in p["title"] and "23,000 of 32,767 (70%)" in p["text"]
    p = supervisor.counter_problem([("a.id", 23_000, 32767), ("b.id", 30_000, 32767)])["counters"]
    assert p["level"] == "critical" and "b.id" in p["title"] and "a.id" in p["text"]
    p = supervisor.counter_problem([("a.id", None, 32767), ("b.id", 5, 32767)])["counters"]
    assert p["level"] == "warning" and "cannot be read" in p["title"] and "1 of 2" in p["text"]


def test_the_counters_are_read_against_the_room_of_their_columns(db_schema):
    with db_schema.connect() as conn:
        conn.execute("ALTER TABLE quantity ALTER quantity_id RESTART WITH 32000")
        conn.execute("INSERT INTO quantity (code, name_en, name_sl, unit) VALUES ('q', 'a', 'a', '1')")
    url = f"{db_schema.url}?options=-csearch_path%3D{db_schema.name}%2Cpublic"
    found = {name: (last, top) for name, last, top in supervisor.counters(url)}
    assert found["quantity.quantity_id"] == (32000, 32767) and found["source.source_id"] == (0, 32767)
    assert found["series.series_id"][1] == 2**31 - 1 and found["entity.entity_id"][1] == 2**63 - 1
    assert supervisor.counter_problem([(k, *v) for k, v in found.items()])["counters"]["level"] == "critical"


def test_the_counters_are_asked_once_an_hour_and_an_answer_stands(monkeypatch):
    answers = [[("a.id", 30_000, 32767)], None, [("a.id", 5, 32767)]]
    monkeypatch.setattr(supervisor, "counters", lambda url: answers.pop(0))
    monkeypatch.setenv("SOCA_FM_DATABASE_URL", "postgresql://u@127.0.0.1:9/x")
    sup = SimpleNamespace(count_at=0.0, counts={})
    check = supervisor.Supervisor.check_counters
    assert "counters" in check(sup, 10_000.0) and "counters" in check(sup, 10_100.0) and len(answers) == 2
    assert "counters" in check(sup, 14_000.0) and len(answers) == 1  # no answer: what was found stands
    assert check(sup, 18_000.0) == {} and not answers
    monkeypatch.setenv("SOCA_FM_DATABASE_URL", "")
    assert check(sup, 30_000.0) == {}  # no database here


def test_the_application_may_read_the_counters_and_not_move_them(db):
    name = grants.APP_ROLE
    if not db.execute("SELECT FROM pg_roles WHERE rolname = %s", [name]).fetchone():
        db.execute(f"CREATE ROLE {name}")  # goes with the transaction
    db.execute(grants.statement().replace("%%", "%").encode())
    rights = db.execute(
        "SELECT has_sequence_privilege(%s, c.oid, 'SELECT'), has_sequence_privilege(%s, c.oid, 'USAGE, UPDATE') "
        "FROM pg_class c WHERE c.relkind = 'S' AND c.relnamespace = current_schema()::regnamespace",
        [name, name],
    ).fetchall()
    assert rights and set(rights) == {(True, False)}
    db.rollback()
