"""Traffic now (D-098): which directions are slow, against the usual speed of the same lanes."""

import datetime as dt
import json

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("psycopg")

from test_api import INSIDER, V1, app, client, ok, twin  # noqa: E402, F401  (fixtures)

from soca_fm.api import deps, models  # noqa: E402
from soca_fm.api.routers.maps import _pace  # noqa: E402


@pytest.mark.parametrize(
    ("speed", "flow", "occupancy", "pace"),
    [
        (95, 600, 5, "free"),
        (80, 600, 5, "slower"),
        (60, 600, 20, "slow"),
        (20, 900, 45, "standing"),
        (20, 24, 1, "unknown"),  # one tractor
        (5, 24, 60, "standing"),  # few get through because all stand
        (None, 0, 0, "unknown"),
        (20, 24, None, "unknown"),
    ],
)
def test_the_pace(speed, flow, occupancy, pace):
    assert _pace({"speed": speed, "usual": 100, "flow": flow, "occupancy": occupancy}) == pace


def counter(conn, now, lane, direction, speed, flow, *, age=dt.timedelta(minutes=5), hours=20, usual=100.0):
    """A lane of the counter 'Bridge' with ``hours`` hours of ``usual`` speed, some of them without vehicles."""
    place = conn.execute("SELECT entity_id FROM entity WHERE name = 'Bridge'").fetchone()
    if place is None:
        place = conn.execute(
            "INSERT INTO entity (type, name, geom, access_class) VALUES "
            "('station', 'Bridge', ST_SetSRID(ST_MakePoint(14.5, 46.05), 4326), 'public') RETURNING entity_id"
        ).fetchone()
    raw = json.dumps({"raw": {"direction": direction, "road": "A1", "lon": 14.51, "lat": 46.06}})
    for variable, value in (("speed_kmh", speed), ("veh_per_h", flow), ("occupancy_x10", 100)):
        s = conn.execute(
            "INSERT INTO series (key, source_id, entity_id, variable, kind, access_class, meta) "
            "SELECT %s, source_id, %s, %s, 'measured', 'restricted', %s FROM source WHERE name = 'traffic' RETURNING series_id",
            [f"nap:counter:{lane}:{variable}", place[0], variable, raw],
        ).fetchone()[0]
        conn.execute("INSERT INTO series_latest (series_id, ts, value) VALUES (%s, %s, %s)", [s, now - age, value])
        if variable == "speed_kmh":
            for h in range(hours + 5):
                at = now - dt.timedelta(hours=h + 3)
                conn.execute(
                    "INSERT INTO obs (series_id, ts, value, flag) VALUES (%s, %s, %s, 0)",
                    [s, at, usual if h < hours else 0.0],  # nobody passed: 0 km/h, not a speed
                )


def test_directions_are_judged_by_their_own_lanes_and_only_for_those_who_may_see(twin, client, monkeypatch):  # noqa: F811
    now = dt.datetime.now(dt.UTC)
    with twin.connect() as conn:
        conn.execute("SELECT setval(pg_get_serial_sequence('entity', 'entity_id'), 5000)")
        source = conn.execute(
            "INSERT INTO source (name, title, domain, access_class) VALUES ('traffic', 'Traffic', 'mobility', 'restricted') RETURNING source_id"
        ).fetchone()[0]
        conn.execute(
            "INSERT INTO event_type (code, name_en) VALUES ('congestion', 'Congestion') ON CONFLICT DO NOTHING"
        )
        for lane, direction, speed, flow in (
            ("1-11", "north", 30, 900),
            ("1-12", "north", 60, 300),
            ("1-21", "south", 98, 600),
        ):
            counter(conn, now, lane, direction, speed, flow)
        counter(conn, now, "1-31", "old", 10, 900, age=dt.timedelta(hours=3))
        counter(conn, now, "1-41", "new", 10, 900, hours=5)
        for ext_id, attrs in (("a", {"open": True, "text_sl": "zastoj", "road": "A1"}), ("b", {"open": False})):
            conn.execute(
                "INSERT INTO event (type, source_id, ext_id, t_start, geom, access_class, attrs) VALUES "
                "('congestion', %s, %s, %s, ST_SetSRID(ST_MakePoint(14.5, 46.05), 4326), 'restricted', %s)",
                [source, ext_id, now, json.dumps(attrs)],
            )
    nobody = ok(client.get(f"{V1}/map/traffic"), models.MapTraffic)
    assert nobody["counters"] == [] and nobody["jams"] == [] and nobody["attribution"] == []

    import dataclasses

    seer = dataclasses.replace(INSIDER, restricted_sources=frozenset({source}))
    monkeypatch.setattr(deps, "resolve", lambda *a, **k: seer)
    body = ok(client.get(f"{V1}/map/traffic", headers={"Authorization": "Bearer good"}), models.MapTraffic)
    by = {c["direction"]: c for c in body["counters"]}
    assert set(by) == {"north", "south", "new"}  # what was counted three hours ago is not now
    north = by["north"]
    assert north["speed"] == pytest.approx((900 * 30 + 300 * 60) / 1200) and north["usual"] == pytest.approx(100)
    assert (north["pace"], north["lanes"], north["flow"], north["lon"]) == ("standing", 2, 1200, pytest.approx(14.51))
    assert by["south"]["pace"] == "free"
    assert by["new"]["pace"] == "unknown" and by["new"]["speed"] is None  # no usual speed yet
    assert [j["text_sl"] for j in body["jams"]] == ["zastoj"]
    assert {c["source"] for c in body["attribution"]} == {"traffic"}
