"""Migrations 0039 and 0040 remove what was listed, or nothing at all (made-up incidents)."""

import importlib.util
from pathlib import Path

import pytest

command = pytest.importorskip("alembic.command")
_file = Path(__file__).resolve().parents[1] / "migrations/versions/0039_live_incidents_once.py"
_spec = importlib.util.spec_from_file_location("m0039", _file)
m0039 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(m0039)

KEY = "modis:MOD16A2GF:ljubljana:ET_500m"
PLACE = "ST_SetSRID(ST_MakePoint(14.5, 46.1), 4326)"


def _source(conn, name):
    return conn.execute(
        "INSERT INTO source (name, title, domain) VALUES (%s, %s, %s) ON CONFLICT (name) DO UPDATE SET name = EXCLUDED.name RETURNING source_id",
        [name, name, "test"],
    ).fetchone()[0]


def _event(conn, source_id, minute, name, event_id=None, type_="intervention_fire", place=True):
    new = conn.execute("SELECT coalesce(max(event_id), 0) + 10000000 FROM event").fetchone()[0]
    conn.execute(
        f"""INSERT INTO event (event_id, type, source_id, ext_id, t_start, geom, geom_quality, attrs) OVERRIDING SYSTEM VALUE
            VALUES (%s, %s, %s, 'live:' || md5(random()::text), '2001-01-01Z'::timestamptz + %s * interval '1 minute',
                    {PLACE if place else "NULL"}, 'approximate', jsonb_build_object('municipality', 'X', 'subtype_name', %s::text))""",
        [event_id or new, type_, source_id, minute, name],
    )


@pytest.fixture
def listed(db_schema):
    """The database as it was before 0039: all listed rows with their twins, and two rows that must stay."""
    command.downgrade(db_schema.alembic, "0038")
    with db_schema.connect() as conn:
        for t in ("intervention_fire", "intervention_medical"):
            conn.execute("INSERT INTO event_type (code, name_en, name_sl) VALUES (%s, %s, %s) ON CONFLICT DO NOTHING", [t, t, t])
        s = _source(conn, "sos112")
        for i, event_id in enumerate(m0039.DOUBLED):
            _event(conn, s, i, None, event_id)
            _event(conn, s, i, "Fire")
        for i, event_id in enumerate(m0039.PLACED, 1000):
            _event(conn, s, i, "Fire", event_id)
            _event(conn, s, i, "Help", type_="intervention_medical", place=False)
        _event(conn, s, 2000, None)  # doubled too, but not listed
        _event(conn, s, 2000, "Fire")
    return db_schema


def _state(schema):
    with schema.connect() as conn:
        return conn.execute("""SELECT count(*), count(*) FILTER (WHERE attrs->>'subtype_name' IS NULL), count(geom),
                                      (SELECT version_num FROM alembic_version) FROM event""").fetchone()


def test_the_list_has_71_and_2_rows():
    assert len(set(m0039.DOUBLED)) == 71 and len(set(m0039.PLACED)) == 2
    assert not set(m0039.DOUBLED) & set(m0039.PLACED)


def test_the_listed_rows_go_and_no_other(listed):
    assert _state(listed) == (148, 72, 146, "0038")
    command.upgrade(listed.alembic, "0039")
    assert _state(listed) == (77, 1, 73, "0039")
    with listed.connect() as conn:
        left = conn.execute("SELECT geom, geom_quality FROM event WHERE event_id = ANY (%s)", [list(m0039.PLACED)]).fetchall()
    assert left == [(None, "unknown")] * 2


@pytest.mark.parametrize("change", [
    "DELETE FROM event WHERE event_id = {doubled}",                                     # one is gone
    "UPDATE event SET attrs = attrs || '{{\"subtype_name\": \"Fire\"}}' WHERE event_id = {doubled}",  # it has a name by now
    "DELETE FROM event WHERE attrs->>'subtype_name' = 'Fire' AND t_start = (SELECT t_start FROM event WHERE event_id = {doubled})",
    "UPDATE event SET geom = ST_SetSRID(ST_MakePoint(15, 46), 4326) WHERE event_id = {doubled}",       # its twin is elsewhere
    "DELETE FROM event WHERE event_id = {placed}",
    "DELETE FROM event WHERE type = 'intervention_medical'",
])  # fmt: skip
def test_any_other_count_changes_nothing(listed, change):
    with listed.connect() as conn:
        conn.execute(change.format(doubled=m0039.DOUBLED[3], placed=m0039.PLACED[0]))
    before = _state(listed)
    with pytest.raises(Exception, match="nothing changed"):
        command.upgrade(listed.alembic, "0039")
    assert _state(listed) == before and before[3] == "0038"


def test_a_place_the_importer_took_away_before_is_no_reason_to_stop(listed):
    with listed.connect() as conn:
        conn.execute("UPDATE event SET geom = NULL, geom_quality = 'unknown' WHERE event_id = ANY (%s)", [list(m0039.PLACED)])
    command.upgrade(listed.alembic, "0039")
    assert _state(listed) == (77, 1, 73, "0039")


def _series(conn, source_id, key):
    return conn.execute(
        "INSERT INTO series (key, source_id, backend) VALUES (%s, %s, 'lake') RETURNING series_id", [key, source_id]
    ).fetchone()[0]


@pytest.mark.parametrize("values", [False, True])
def test_the_empty_evaporation_series_goes_unless_it_has_values(db_schema, values):
    command.downgrade(db_schema.alembic, "0039")
    with db_schema.connect() as conn:
        s = _source(conn, "modis_ornl")
        gone, _other = _series(conn, s, KEY), _series(conn, s, "modis:MOD13Q1:ljubljana:ndvi")
        if values:
            conn.execute("INSERT INTO obs (series_id, ts, value) VALUES (%s, '2001-01-01Z', 1)", [gone])
    if values:
        with pytest.raises(Exception, match="nothing changed"):
            command.upgrade(db_schema.alembic, "0040")
    else:
        command.upgrade(db_schema.alembic, "0040")
    with db_schema.connect() as conn:
        left = [k for (k,) in conn.execute("SELECT key FROM series ORDER BY key").fetchall()]
        assert set(left) == {"modis:MOD13Q1:ljubljana:ndvi"} | ({KEY} if values else set())
        assert conn.execute("SELECT count(*) FROM source WHERE name = 'modis_ornl'").fetchone() == (1,)
