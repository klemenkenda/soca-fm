"""The dashboard of traffic and bicycles of a portal (D-237). Places and values are invented."""

import datetime as dt
import json

import pandas as pd
import pytest

pytest.importorskip("fastapi")
pytest.importorskip("psycopg")

from test_api import V1, app, twin  # noqa: E402, F401  (fixtures)
from test_org import SYSTEM, portal, town  # noqa: E402, F401  (fixtures)

from soca_fm import auth  # noqa: E402
from soca_fm.api import models  # noqa: E402
from soca_fm.api import roads as R  # noqa: E402

NOW = pd.Timestamp("2026-03-20 10:20", tz=R.ZONE)  # a Friday


def lane(series_id, hours, value, end=NOW):
    at = pd.date_range(end=end.floor("h"), periods=hours, freq="h")
    return pd.DataFrame({"series_id": series_id, "ts": at.tz_convert("UTC"), "value": [float(value(t)) for t in at]})


def test_lanes_are_summed_only_where_all_of_them_counted():
    both = pd.concat([lane(1, 5, lambda t: 100), lane(2, 3, lambda t: 20)])
    assert R.vehicles(both, [1, 2]).tolist() == [120] * 3
    assert len(R.vehicles(both, [1])) == 5 and R.vehicles(both, [1]).index[-1].hour == 10
    assert R.vehicles(both, [1, 3]).empty and R.vehicles(both, [4]).empty


def test_workdays_and_days_off_apart_with_their_number():
    count = lambda t: (100 if t.dayofweek < 5 else 10) + t.hour  # noqa: E731
    hours = R.vehicles(lane(1, 14 * 24, count), [1])
    usual = R.course(hours, NOW)
    assert usual["work"]["days"] == 10 and usual["work"]["means"][9] == 109
    assert usual["off"]["days"] == 4 and usual["off"]["means"][9] == 19
    last = R.last_hour(hours, usual, NOW)
    assert last["ts"].hour == 9 and (last["vehicles"], last["usual"], last["days"]) == (109, 109, 10)
    assert R.today(hours, NOW) == [100 + h for h in range(10)]
    few = R.course(R.vehicles(lane(1, 40, count), [1]), NOW)
    assert few == {"work": None, "off": None}
    assert R.last_hour(hours, few, NOW)["usual"] is None
    assert R.last_hour(hours[:-5], usual, NOW) is None  # older than what counts as now
    assert R.kind(dt.date(2026, 12, 25)) == "off" and R.kind(dt.date(2026, 12, 24)) == "work"


def test_the_speed_against_the_usual_one():
    of = lambda n, variable, series_id, value, back=5: {"lane": n, "variable": variable, "series_id": series_id, "value": value, "ts": NOW - pd.Timedelta(minutes=back)}  # fmt: skip  # noqa: E731
    lanes = [of("a", "veh_per_h", 1, 300), of("a", "speed_kmh", 2, 40), of("b", "veh_per_h", 3, 100), of("b", "speed_kmh", 4, 80)]
    hours = pd.concat([lane(2, 20, lambda t: 60), lane(4, 20, lambda t: 80)])
    hours["min"] = hours["value"]
    found = R.pace(lanes, hours, NOW)
    assert (found["speed"], found["usual_speed"]) == (50, 65)
    assert R.pace(lanes, hours[:5], NOW)["speed"] is None  # too few hours to know the usual one
    empty = [of("a", "veh_per_h", 1, 0), of("a", "speed_kmh", 2, 0)]
    assert R.pace(empty, hours, NOW)["speed"] is None
    assert R.pace([of("a", "veh_per_h", 1, 300, back=90)], hours, NOW) is None


def test_usual_free_spaces_only_from_three_weeks():
    count = lambda t: (40 if t.dayofweek < 5 else 90) + t.hour  # noqa: E731
    hours = R.vehicles(lane(1, 25 * 24, count), [1])
    since = NOW - pd.Timedelta(days=25)
    assert R.usual_free(hours, since, NOW) == (50, 18)  # Friday, 10 o'clock: workdays alone, and not today
    assert R.usual_free(hours, NOW - pd.Timedelta(days=20), NOW) == (None, 0)
    assert R.usual_free(hours[-24:], since, NOW) == (None, 0)  # too few days in which it counted
    assert R.usual_free(hours[:0], since, NOW) == (None, 0)


def test_the_dashboard_of_a_portal(portal):  # noqa: F811
    twin, who, _ = portal  # noqa: F811
    now = dt.datetime.now(dt.UTC).replace(minute=0, second=0, microsecond=0)
    with twin.connect() as conn:
        one = lambda q, *a: conn.execute(q, a).fetchone()[0]  # noqa: E731
        for code in ("traffic_flow", "bikes_available", "docks_free", "road_surface_temperature"):
            conn.execute("INSERT INTO quantity (code, unit, name_en, name_sl) VALUES (%s, '1', %s, %s) ON CONFLICT DO NOTHING", [code, code, code])  # fmt: skip
        conn.execute("INSERT INTO entity_type (code, name_en, name_sl, geom_kind) VALUES ('bike_station', 'b', 'b', 'point'), ('traffic_counter', 'c', 'c', 'point') ON CONFLICT DO NOTHING")  # fmt: skip
        sources = {
            n: one("INSERT INTO source (name, title, domain, publisher, access_class) VALUES (%s, %s, 'mobility', 'x', 'restricted') ON CONFLICT (name) DO UPDATE SET access_class = 'restricted' RETURNING source_id", n, n)
            for n in ("traffic", "wheels", "nap")
        }  # fmt: skip

        def put(source, kind, place, x, quantity, variable, rows, meta=None, attrs=None):
            e = conn.execute("SELECT entity_id FROM entity WHERE name = %s", [place]).fetchone()
            e = e[0] if e else one("INSERT INTO entity (type, name, geom, attrs) VALUES (%s, %s, ST_SetSRID(ST_MakePoint(%s, 46.2), 4326), %s) RETURNING entity_id", kind, place, x, json.dumps(attrs or {}))  # fmt: skip
            s = one(
                "INSERT INTO series (key, source_id, entity_id, quantity_id, variable, unit, statistic, kind, access_class, meta) "
                "SELECT %s, %s, %s, quantity_id, %s, unit, 'mean', 'measured', 'restricted', %s FROM quantity WHERE code = %s RETURNING series_id",
                f"r:{place}:{(meta or {}).get('raw', {}).get('lane')}:{variable}", sources[source], e, variable, json.dumps(meta or {}), quantity,
            )  # fmt: skip
            with conn.cursor() as cur:
                cur.executemany("INSERT INTO obs (series_id, ts, value, flag) VALUES (%s, %s, %s, %s)", [(s, *r) for r in rows])  # fmt: skip
            conn.execute("INSERT INTO series_latest (series_id, ts, value) VALUES (%s, %s, %s)", [s, *rows[0][:2]])

        masks = one("SELECT flag_id FROM flag WHERE masks ORDER BY 1 LIMIT 1")
        for n, vehicles in ((1, 100), (2, 50)):
            put("traffic", "traffic_counter", "Bridge", 14.45, "traffic_flow", "veh_per_h", [(now - dt.timedelta(hours=h), vehicles, 0) for h in range(15 * 24)], {"raw": {"direction": "north", "road": "R1", "lane": n}})  # fmt: skip
        put("wheels", "bike_station", "Station", 14.46, "bikes_available", "bikes", [(now, 3, 0)], attrs={"docks": 10})
        put("wheels", "bike_station", "Broken", 14.47, "bikes_available", "bikes", [(now, 0, masks)])
        put("nap", "station", "Pass", 14.1, "road_surface_temperature", "roadSurfaceTemperature", [(now, -2, 0)])
        conn.execute("UPDATE entity SET geom = ST_SetSRID(ST_MakePoint(14.1, 46.0), 4326) WHERE name = 'Pass'")

    def ask(area="own"):
        r = who["member"].get(V1 + "/org/example/boards/traffic", params={"area": area})
        assert r.status_code == 200 and "no-store" in r.headers["cache-control"], r.text
        return models.RoadsBikes.model_validate(r.json())

    closed = ask("around")  # without a grant nothing is there, and nothing says so
    assert (closed.counters, closed.bikes, closed.weather, closed.attribution) == ([], [], [], [])
    with twin.connect() as conn:
        group = conn.execute("SELECT group_id FROM user_group").fetchone()[0]
        for name in sources:
            auth.users.grant(conn, SYSTEM, name, group_id=group)
    got = ask()
    (bridge,) = got.counters
    (north,) = bridge.directions
    assert bridge.own and bridge.road == "R1" and north.name == "north" and north.now.speed is None
    assert north.hour.vehicles == 150 and north.hour.usual == 150 and north.hour.days >= 3
    assert north.usual.work.days + north.usual.off.days >= 14 and set(north.today) <= {150}
    assert [(b.name, b.values["bikes_available"].value, b.docks) for b in got.bikes] == [("Broken", None, None), ("Station", 3, 10)]  # fmt: skip
    assert got.weather == [] and {c.source for c in got.attribution} == {"traffic", "wheels"}
    (road,) = ask("around").weather
    assert not road.own and road.values["road_surface_temperature"].value == -2
    assert who["outsider"].get(V1 + "/org/example/boards/traffic").status_code == 404


def test_the_car_parks_and_bicycles_of_a_city(portal):  # noqa: F811
    twin, who, _ = portal  # noqa: F811
    now = dt.datetime.now(dt.UTC).replace(minute=0, second=0, microsecond=0)
    with twin.connect() as conn:
        one = lambda q, *a: conn.execute(q, a).fetchone()[0]  # noqa: E731
        for code in ("vacant_spaces", "bikes_available"):
            conn.execute("INSERT INTO quantity (code, unit, name_en, name_sl) VALUES (%s, '1', %s, %s) ON CONFLICT DO NOTHING", [code, code, code])  # fmt: skip
        conn.execute("INSERT INTO entity_type (code, name_en, name_sl, geom_kind) VALUES ('bike_station', 'b', 'b', 'point'), ('car_park', 'c', 'c', 'point') ON CONFLICT DO NOTHING")  # fmt: skip

        def put(source, access, kind, place, quantity, rows, capacity=None, placed=True, days=1):
            s = one("INSERT INTO source (name, title, domain, publisher, access_class) VALUES (%s, %s, 'mobility', 'x', %s) ON CONFLICT (name) DO UPDATE SET access_class = excluded.access_class RETURNING source_id", source, source, access)  # fmt: skip
            e = one("INSERT INTO entity (type, name, geom, attrs) VALUES (%s, %s, CASE WHEN %s THEN ST_SetSRID(ST_MakePoint(14.45, 46.2), 4326) END, '{}') RETURNING entity_id", kind, place, placed)  # fmt: skip
            i = one(
                "INSERT INTO series (key, source_id, entity_id, quantity_id, variable, unit, statistic, kind, access_class, meta, first_ts) "
                "SELECT %s, %s, %s, quantity_id, code, unit, 'instant', 'measured', %s, %s, %s FROM quantity WHERE code = %s RETURNING series_id",
                f"c:{place}", s, e, access, json.dumps({"raw": {"capacity": capacity}}), now - dt.timedelta(days=days), quantity,
            )  # fmt: skip
            with conn.cursor() as cur:
                cur.executemany("INSERT INTO obs (series_id, ts, value, flag) VALUES (%s, %s, %s, 0)", [(i, *r) for r in rows])  # fmt: skip
            conn.execute("INSERT INTO series_latest (series_id, ts, value) VALUES (%s, %s, %s)", [i, *rows[0]])

        long = [(now - dt.timedelta(hours=h), 30) for h in range(26 * 24)]
        put("parks", "restricted", "car_park", "Long read", "vacant_spaces", long, 80, days=26)
        put("parks", "restricted", "car_park", "New", "vacant_spaces", [(now, 0)], 50)
        put("parks", "restricted", "car_park", "More free than spaces", "vacant_spaces", [(now, 60)], 50)
        put("parks", "restricted", "car_park", "Silent", "vacant_spaces", [(now - dt.timedelta(hours=9), 5)], 50)
        put("parks", "restricted", "car_park", "Nowhere", "vacant_spaces", [(now, 5)], 50, placed=False)
        put("wheels", "public", "bike_station", "Station", "bikes_available", [(now, 0)])

    def ask():
        r = who["member"].get(V1 + "/org/example/boards/city-traffic")
        assert r.status_code == 200 and "no-store" in r.headers["cache-control"], r.text
        return models.CityTraffic.model_validate(r.json())

    closed = ask()  # the bicycles are public, of the car parks nothing is said
    assert closed.parks == [] and [b.name for b in closed.bikes] == ["Station"]
    assert {c.source for c in closed.attribution} == {"wheels"}
    with twin.connect() as conn:
        auth.users.grant(conn, SYSTEM, "parks", group_id=conn.execute("SELECT group_id FROM user_group").fetchone()[0])
    got = {p.name: p for p in ask().parks}
    assert set(got) == {"Long read", "New", "More free than spaces"}
    assert (got["Long read"].free, got["Long read"].capacity, got["Long read"].usual) == (30, 80, 30)
    assert got["Long read"].days >= 3
    assert (got["New"].free, got["New"].usual, got["New"].days) == (0, None, 0)
    assert got["More free than spaces"].capacity is None
    assert who["outsider"].get(V1 + "/org/example/boards/city-traffic").status_code == 404
