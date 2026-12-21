"""Plan 12 step 16: events counted per day and municipality, as series (``soca_fm.events.counts``)."""

from __future__ import annotations

import datetime as dt

import pytest

from soca_fm.events import counts
from soca_fm.events import store as event_store
from soca_fm.registry import entities, quantities, sources

D = dt.date


def test_days_in_a_gap_are_not_covered():
    days = counts.covered(D(2025, 10, 30), D(2026, 1, 2), counts.GAPS["police_accidents"]).tolist()
    assert days == [D(2025, 10, 30), D(2025, 10, 31), D(2026, 1, 1), D(2026, 1, 2)]


@pytest.fixture
def places(db):
    entities.sync_types(db)
    event_store.sync_types(db)
    quantities.sync(db)
    ids = {}
    for kind, name, scheme, code in (("country", "Slovenia", "iso3166", "SI"), ("municipality", "Breg", "gurs_obcina", "7"),
                                     ("municipality", "Log", "gurs_obcina", "8")):  # fmt: skip
        ids[name] = db.execute(
            "INSERT INTO entity (type, name) VALUES (%s, %s) RETURNING entity_id", [kind, name]
        ).fetchone()[0]
        db.execute("INSERT INTO entity_xref (entity_id, scheme, code) VALUES (%s, %s, %s)", [ids[name], scheme, code])
    return ids


def event(db, source, n, kind, start, entity=None, end=None, seen=None):
    db.execute(
        "INSERT INTO event (source_id, ext_id, type, t_start, t_end, last_seen, entity_id, access_class) "
        "VALUES (%s, %s, %s, %s, %s, coalesce(%s::timestamptz, now()), %s, 'public')",
        [sources.ensure(db, source), str(n), kind, start, end, seen, entity],
    )


def values(db, key):
    return {t.date(): v for t, v in db.execute(
        "SELECT ts AT TIME ZONE 'UTC', value FROM obs JOIN series USING (series_id) WHERE key = %s", [key])}  # fmt: skip


def test_accidents_count_on_their_local_day_and_zero_is_not_a_gap(db, places):
    event(db, "police_accidents", 1, "traffic_accident", "2025-10-30T23:30:00Z", places["Breg"])  # the 31st at home
    event(db, "police_accidents", 2, "traffic_accident", "2025-10-31T10:00:00Z")  # nobody knows where
    event(db, "police_accidents", 3, "traffic_accident", "2026-01-02T10:00:00Z", places["Breg"])
    done = counts.run(db, D(2026, 6, 1))["traffic_accident"]
    assert done["series"] == 3 and done["events"] == 3
    breg, land = (
        values(db, "events:traffic_accident:obcina:7:per_day"),
        values(db, "events:traffic_accident:SI:per_day"),
    )
    assert (breg[D(2025, 10, 30)], breg[D(2025, 10, 31)], breg[D(2026, 1, 1)], breg[D(2026, 1, 2)]) == (0, 1, 0, 1)
    assert land[D(2025, 10, 31)] == 2
    assert D(2025, 11, 15) not in breg and max(breg) == D(2026, 1, 2)  # the gap; and nothing after the last file
    assert set(values(db, "events:traffic_accident:obcina:8:per_day").values()) == {0}
    gaps = db.execute("SELECT meta->'gaps' FROM source WHERE name = 'police_accidents'").fetchone()[0]
    assert gaps[0]["from"] == "2025-11-01" and gaps[0]["to"] == "2025-12-31"
    row = db.execute(
        "SELECT entity_id, kind, time_label, access_class, n_obs FROM series WHERE key = 'events:traffic_accident:obcina:7:per_day'"
    ).fetchone()
    assert row == (places["Breg"], "derived", "local_day", "public", len(breg))


def test_a_second_run_writes_only_what_changed(db, places):
    event(db, "sos112", 1, "intervention_fire", "2026-05-01T10:00:00Z", places["Log"])
    first = counts.run(db, D(2026, 6, 1))
    assert first["intervention"]["events"] == 1
    assert all(c["written"] == 0 for c in counts.run(db, D(2026, 6, 1)).values())
    event(db, "sos112", 2, "intervention_fire", "2026-05-01T12:00:00Z", places["Log"])  # came late
    again = counts.run(db, D(2026, 6, 1))
    assert again["intervention_fire"]["written"] == 2 and again["intervention"]["written"] == 2  # the country and Log
    assert values(db, "events:intervention_fire:obcina:8:per_day")[D(2026, 5, 1)] == 2
    assert db.execute("SELECT access_class FROM series WHERE key = 'events:intervention:SI:per_day'").fetchone() == (
        "restricted",
    )
    db.execute("DELETE FROM event WHERE ext_id = '2'")
    counts.run(db, D(2026, 6, 1))
    assert values(db, "events:intervention:SI:per_day")[D(2026, 5, 1)] == 1


def test_roadworks_count_on_every_day_they_were_seen(db, places):
    event(
        db,
        "nap",
        1,
        "roadworks",
        "2026-12-10T06:00:00Z",
        places["Breg"],
        "2027-03-01T12:00:00Z",
        "2026-12-21T08:00:00Z",
    )
    event(db, "nap", 2, "roadworks", "2027-01-05T06:00:00Z", places["Breg"], None, "2026-12-21T08:00:00Z")  # planned
    event(db, "nap", 3, "closure", "2026-12-20T06:00:00Z", places["Breg"], None, "2026-12-22T08:00:00Z")
    counts.run(db, D(2026, 12, 24))
    works = values(db, "events:roadworks:obcina:7:per_day")
    assert works == {D(2026, 12, 19): 1, D(2026, 12, 20): 1, D(2026, 12, 21): 1, D(2026, 12, 22): 0, D(2026, 12, 23): 0}
    assert sum(values(db, "events:road_event:SI:per_day").values()) == 1  # on the day it began


def test_flashes_beyond_the_border_are_not_counted(db, places):
    event(db, "lightning", 1, "lightning", "2026-06-01T10:00:00Z", places["Breg"])
    event(db, "lightning", 2, "lightning", "2026-06-01T10:00:00Z")
    counts.run(db, D(2026, 6, 3))
    assert values(db, "events:lightning:SI:per_day")[D(2026, 6, 1)] == 1


def test_the_registry_keeps_the_gaps(db, places):
    event(db, "police_accidents", 1, "traffic_accident", "2025-10-30T10:00:00Z")
    counts.run(db, D(2026, 1, 1))
    from soca_fm.ingest import police_accidents

    sources.sync(db, {"police_accidents": police_accidents})
    assert sources.sync(db, {"police_accidents": police_accidents}) == 0
    assert db.execute(
        "SELECT jsonb_array_length(meta->'gaps') FROM source WHERE name = 'police_accidents'"
    ).fetchone() == (1,)


def test_without_municipalities_nothing_is_counted(db):
    with pytest.raises(ValueError, match="infra units"):
        counts.run(db)
