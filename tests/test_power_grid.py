"""The electricity of one day (D-176): who sees it, its signs, its gaps and the change of the clock. All values invented."""

import datetime as dt

import pandas as pd
import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient
from test_api import V1, ok, twin  # noqa: F401  (fixtures)

from soca_fm import power_grid
from soca_fm.api import deps, models
from soca_fm.api.access import Access
from soca_fm.api.app import create_app

DAY, OLD = dt.date(2026, 11, 10), dt.date(2015, 7, 1)
SOSTANJ, LINE, INNER, COUNTRY = 700_001, 700_002, 700_003, 700_004


def as_(monkeypatch, access):
    monkeypatch.setattr(deps, "resolve", lambda conn, session_cookie=None, bearer=None, ip=None: access)
    return TestClient(create_app(listen=False), headers={"Authorization": "Bearer x"})


@pytest.fixture
def market(twin):  # noqa: F811
    """One day of ELES and ENTSO-E, and one of the old line flows. Gives the ids of the three sources."""
    with twin.connect() as conn:
        source = {
            name: conn.execute(
                "INSERT INTO source (name, title, domain, access_class) VALUES (%s, %s, 'energy', 'restricted') "
                "ON CONFLICT (name) DO UPDATE SET access_class = 'restricted' RETURNING source_id",
                [name, name],
            ).fetchone()[0]
            for name in ("eles_slovenija", "entsoe", "eles")
        }
        for kind, geom in (("power_plant", "point"), ("power_line", "line"), ("country", "polygon")):
            conn.execute(
                "INSERT INTO entity_type (code, name_en, name_sl, geom_kind) VALUES (%s, 'x', 'x', %s) ON CONFLICT DO NOTHING",
                [kind, geom],
            )
        for entity, kind in (
            (SOSTANJ, "power_plant"),
            (LINE, "power_line"),
            (INNER, "power_line"),
            (COUNTRY, "country"),
        ):
            conn.execute(
                "INSERT INTO entity (entity_id, type, name) OVERRIDING SYSTEM VALUE VALUES (%s, %s, %s)",
                [entity, kind, str(entity)],
            )
        conn.execute(
            "INSERT INTO entity_xref (entity_id, scheme, code) VALUES (%s, 'eic', '28W-G-000000080M')", [SOSTANJ]
        )

        def fill(key, name, value, day, hours=24, step="15 minutes", entity=COUNTRY):
            number = conn.execute(
                "INSERT INTO series (key, source_id, entity_id, access_class) VALUES (%s, %s, %s, 'restricted') RETURNING series_id",
                [key, source[name], entity],
            ).fetchone()[0]
            first = power_grid.bounds(day)[0]
            conn.execute(
                "INSERT INTO obs (series_id, ts, value) SELECT %s, t, %s FROM generate_series(%s::timestamptz, %s, %s::interval) t",
                [number, value, first, first + dt.timedelta(hours=hours) - dt.timedelta(minutes=1), step],
            )
            return number

        fill("eles_slovenija:production_hydro", "eles_slovenija", 500, DAY, hours=24.25)  # and the first quarter of the next day
        fill(power_grid.USE, "eles_slovenija", 450, DAY, hours=20)
        fill("entsoe:si:flow_si_to_AT", "entsoe", 0, DAY)
        fill("entsoe:si:flow_AT_to_si", "entsoe", 120, DAY)
        fill("entsoe:si:flow_si_to_HR", "entsoe", 80, DAY, hours=10)
        fill("entsoe:si:flow_HR_to_si", "entsoe", 30, DAY, hours=10)
        fill(power_grid.UNIT + "28W-G-000000055L", "entsoe", 200, DAY)
        fill(power_grid.UNIT + "28W-G-000000121Y", "entsoe", 300, DAY, hours=12)
        # two circuits of a line to Austria, a line within the country with its sign, and one that is tied to no line
        a = fill(power_grid.LINE + "400_kv_maribor_kainachtal_473", "eles", -100, OLD, step="1 hour", entity=LINE)
        fill(power_grid.LINE + "400_kv_maribor_kainachtal_474", "eles", -90, OLD, step="1 hour", entity=LINE)
        fill(power_grid.LINE + "400_kv_bericevo_podlog", "eles", -400, OLD, step="1 hour", entity=INNER)
        fill(power_grid.LINE + "110_kv_koper_buje", "eles", 7, OLD, step="1 hour")
        conn.execute(
            "UPDATE obs SET value = -5000000 WHERE series_id = %s AND ts = %s",
            [a, power_grid.bounds(OLD)[0] + dt.timedelta(hours=3)],
        )
        conn.commit()
    return source


def granted(*sources):
    return Access(user_id=2, role="operator", via="session", restricted_sources=frozenset(sources))


def test_who_has_no_grant_sees_no_number(market, monkeypatch):
    for access in (Access(), granted(), granted(max(market.values()) + 1)):
        client = as_(monkeypatch, access)
        day = ok(client.get(f"{V1}/power-grid/day?date={DAY}"), models.PowerDay)
        assert day["allowed"] is False and day.pop("step_s")
        assert not any(v for k, v in day.items() if k != "until") and not any(day["until"].values())
        lines = ok(client.get(f"{V1}/power-grid/lines?date={OLD}"), models.PowerLines)
        assert (lines["allowed"], lines["lines"], lines["borders"], lines["attribution"]) == (False, [], {}, [])


def test_one_day_with_its_signs_and_ends(market, monkeypatch):
    client = as_(monkeypatch, granted(*market.values()))
    day = ok(client.get(f"{V1}/power-grid/day?date={DAY}"), models.PowerDay)
    assert (day["allowed"], day["first"], len(day["use"])) == (True, "2026-11-09T23:00:00Z", 96)
    # the newest quarter of a series is not finished; hydro goes on into the next day, so all of this one is
    assert day["kinds"] == {"hydro": [500.0] * 96}
    # out of Slovenia is above 0; a border counts only where both directions have a value
    assert day["borders"]["AT"] == [-120.0] * 95 + [None]
    assert day["borders"]["HR"] == [50.0] * 39 + [None] * 57
    assert set(day["borders"]) == {"AT", "HR"}
    assert day["until"] == {"production": "2026-11-10T18:30:00Z", "borders": "2026-11-10T08:30:00Z"}
    # a plant is the sum of its units, and says nothing where one of them is missing
    (plant,) = day["plants"]
    assert (plant["entity_id"], plant["kind"], plant["mw"]) == (SOSTANJ, "coal", [500.0] * 47 + [None] * 49)


def test_it_opens_on_today_once_there_is_an_hour_of_it(market, twin):  # noqa: F811
    at = dt.datetime(2026, 11, 10, 20, tzinfo=dt.UTC)
    access = granted(*market.values())
    with twin.connect() as conn:
        today, _ = power_grid.day(conn, access, None, at)
        assert (today["date"], today["today"]) == (DAY, DAY)
        # the values end at 19:30 by the clock: when they get old, the page falls back to the day before
        stopped, _ = power_grid.day(conn, access, None, at + dt.timedelta(hours=2, minutes=40))
        assert (stopped["date"], stopped["today"]) == (DAY - dt.timedelta(days=1), DAY)
        # of the next day there is one quarter only, and that one is not finished
        early, _ = power_grid.day(conn, access, None, at + dt.timedelta(hours=4))
        assert (early["date"], early["today"]) == (DAY, DAY + dt.timedelta(days=1))
        assert early["kinds"]["hydro"] == [500.0] * 96
        chosen, _ = power_grid.day(conn, access, DAY + dt.timedelta(days=1), at + dt.timedelta(hours=4))
        assert chosen["kinds"]["hydro"] == [None] * 96


def test_a_zero_that_the_balance_contradicts_is_a_gap():
    # by quarters: a true flow, a true 0, a 0 where 400 MW are missing, and the same where the balance is not known
    frame = pd.DataFrame({power_grid.PRODUCTION + k: [0.0] * 4 for k in power_grid.KINDS})
    for z in power_grid.BORDERS.values():
        frame[f"{power_grid.FLOW}si_to_{z}"] = frame[f"{power_grid.FLOW}{z}_to_si"] = [0.0] * 4
    frame[power_grid.PRODUCTION + "hydro"] = [1500.0, 1100.0, 1500.0, 1500.0]
    frame[power_grid.USE], frame[power_grid.PUMPING] = [900.0, 900.0, 900.0, None], 100.0
    frame[power_grid.FLOW + "si_to_IT_NORD"] = [400.0, 0.0, 0.0, 0.0]
    frame[power_grid.FLOW + "si_to_HR"] = 100.0
    found = {c: power_grid._list(v) for c, v in power_grid._borders(frame, []).items()}
    assert found["IT"] == [400.0, 0.0, None, 0.0]
    assert found["HR"] == [100.0] * 4  # a border with a flow keeps it
    # the mark of the store counts only where the balance cannot say: not at the true 0, and never against a flow
    marks = [(power_grid.FLOW + f"{way}", at) for way in ("si_to_IT_NORD", "si_to_HR") for at in range(4)]
    found = {c: power_grid._list(v) for c, v in power_grid._borders(frame, marks).items()}
    assert found["IT"] == [400.0, 0.0, None, None]
    assert found["HR"] == [100.0] * 4


def test_the_mark_of_the_store_is_read(market, monkeypatch, twin):  # noqa: F811
    at = power_grid.bounds(DAY)[0] + dt.timedelta(hours=3)
    with twin.connect() as conn:
        flag = conn.execute("SELECT flag_id FROM flag WHERE code = 'suspect'").fetchone()[0]
        conn.execute(
            "UPDATE obs o SET value = 0, flag = %s FROM series s WHERE o.series_id = s.series_id AND s.key = ANY(%s) AND o.ts = %s",
            [flag, ["entsoe:si:flow_si_to_AT", "entsoe:si:flow_AT_to_si"], at],
        )
        conn.commit()
    client = as_(monkeypatch, granted(*market.values()))
    day = ok(client.get(f"{V1}/power-grid/day?date={DAY}"), models.PowerDay)
    assert day["borders"]["AT"] == [-120.0] * 12 + [None] + [-120.0] * 82 + [None]


def test_with_one_grant_only_that_part_comes(market, monkeypatch):
    client = as_(monkeypatch, granted(market["eles_slovenija"]))
    day = ok(client.get(f"{V1}/power-grid/day?date={DAY}"), models.PowerDay)
    assert day["allowed"] and day["kinds"] and not day["borders"] and not day["plants"]


def test_a_line_has_a_direction_only_where_it_is_known(market, monkeypatch):
    client = as_(monkeypatch, granted(*market.values()))
    body = ok(client.get(f"{V1}/power-grid/lines?date={OLD}"), models.PowerLines)
    to_austria, inner = body["lines"]
    assert (to_austria["entity_id"], to_austria["out"]) == (LINE, "AT")
    assert to_austria["mw"] == [-190.0] * 3 + [None] + [-190.0] * 20  # the impossible value is left out
    assert (inner["entity_id"], inner["out"], inner["mw"]) == (INNER, None, [400.0] * 24)
    assert client.get(f"{V1}/power-grid/lines?date=2018-01-01").status_code == 422


def test_a_day_has_as_many_hours_as_the_clock_gives_it():
    hours = [
        (b - a) / power_grid.HOUR for a, b in map(power_grid.bounds, (dt.date(2026, 3, 29), DAY, dt.date(2026, 10, 25)))
    ]
    assert hours == [23, 24, 25]
    assert not set(power_grid.OUT) & set(power_grid.OTHERS) and len(power_grid.OUT) == 11
