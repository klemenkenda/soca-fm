"""The dashboard of a portal about the water under a city (D-237). Places and values are invented."""

import datetime as dt
import json

import numpy as np
import pandas as pd
import pytest

pytest.importorskip("fastapi")
pytest.importorskip("psycopg")

from test_api import V1, app, twin  # noqa: E402, F401  (fixtures)
from test_org import portal, town  # noqa: E402, F401  (fixtures)

from soca_fm.api import city_water as W  # noqa: E402
from soca_fm.api import models  # noqa: E402


def archive(first, last, value, freq="D"):
    at = pd.date_range(f"{first}-01-01", f"{last}-12-31", freq=freq)
    return pd.Series([float(value(t)) for t in at], index=at.date)


def test_a_winter_is_one_year_and_not_two():
    level = archive(2010, 2012, lambda t: t.year if t.month < 7 else t.year + 1)  # changes in July, not at New Year
    years = W.Years(level)
    assert years.around(1) == {2011: 2011, 2012: 2012}  # 1 January 2010 has nothing before it
    assert years.around(363) == {2010: 2011, 2011: 2012}  # and the end of 2012 nothing after it
    assert set(years.around(100)) == {2010, 2011, 2012}
    gap = level[[d.month != 4 or d.year != 2011 for d in level.index]]
    assert set(W.Years(gap).around(105)) == {2010, 2012}


def test_every_year_counts_the_same_and_too_few_give_nothing():
    today = dt.date(2026, 3, 1)
    # eleven years a metre apart, the oldest read once a week
    level = pd.concat([archive(2000, 2000, lambda t: 90, "7D"), archive(2001, 2010, lambda t: 90 + t.year - 2000)])
    found = W.usual(level, 110.0, -1450.0, today)
    assert (found["years"], found["lower"], found["first"], found["last"]) == (11, 6, 2000, 2010)
    assert found["levels"] == [-1900, -1750, -1500, -1250, -1100]
    assert [c["day"] for c in found["course"]][:2] == [1, 6] and len(found["course"]) == 73
    assert W.usual(level[level > 91.5], 110.0, -1450.0, today) is None  # nine years
    zeros = pd.concat([level, archive(2011, 2020, lambda t: 0)])
    assert W.usual(zeros, 110.0, -1450.0, today)["years"] == 11  # a zero is no level
    assert W.usual(level[:0], 110.0, -1450.0, today) is None


def test_of_the_same_day_in_two_series_the_fuller_one():
    day = pd.Timestamp("2026-01-05", tz="UTC")
    rows = pd.DataFrame({"series_id": [1, 2, 2], "ts": [day, day, day + pd.Timedelta(days=1)], "value": [1.0, 3.0, 4.0], "n": [2, 24, 24]})  # fmt: skip
    assert W.daily(rows, [1, 2]).tolist() == [3, 4] and W.daily(rows, [1]).tolist() == [1]


def test_the_heights_are_those_of_the_forecast(tmp_path, monkeypatch):
    file = tmp_path / "wells.npz"
    monkeypatch.setattr(W.wells, "path", lambda: file)
    assert W.heights() == {}
    np.savez(file, codes=np.array(["1", "2"]), ground=np.array([300.5, np.nan]))
    assert W.heights() == {"1": 300.5}


def test_the_dashboard_of_a_portal(portal, monkeypatch):  # noqa: F811
    twin, who, _ = portal  # noqa: F811
    today = dt.datetime.now(dt.UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    monkeypatch.setattr(W, "heights", lambda: {"1": 300.0})
    with twin.connect() as conn:
        one = lambda q, *a: conn.execute(q, a).fetchone()[0]  # noqa: E731
        for code, unit in (("groundwater_level", "m"), ("groundwater_level_rel_surface", "cm"), ("discharge", "m3/s"), ("precipitation", "mm")):  # fmt: skip
            conn.execute("INSERT INTO quantity (code, unit, name_en, name_sl) VALUES (%s, %s, %s, %s) ON CONFLICT DO NOTHING", [code, unit, code, code])  # fmt: skip
        conn.execute("INSERT INTO entity_type (code, name_en, name_sl, geom_kind) VALUES ('monitoring_station', 'm', 'm', 'point') ON CONFLICT DO NOTHING")  # fmt: skip
        source = one("INSERT INTO source (name, title, domain, publisher, access_class) VALUES ('waters', 'w', 'hydro', 'x', 'public') RETURNING source_id")  # fmt: skip

        def put(place, code, quantity, rows, period="1 day", statistic="mean"):
            found = conn.execute("SELECT entity_id FROM entity WHERE name = %s", [place]).fetchone()
            e = found[0] if found else one("INSERT INTO entity (type, name, geom, attrs) VALUES ('monitoring_station', %s, ST_SetSRID(ST_MakePoint(14.45, 46.2), 4326), %s) RETURNING entity_id", place, json.dumps({"origin": f"arso_hydro:{code}", "water_body": "The plain"}))  # fmt: skip
            s = one(
                "INSERT INTO series (key, source_id, entity_id, quantity_id, variable, unit, statistic, kind, access_class, period, official) "
                "SELECT %s, %s, %s, quantity_id, code, unit, %s, 'measured', 'public', %s::interval, true FROM quantity WHERE code = %s RETURNING series_id",
                f"w:{place}:{quantity}", source, e, statistic, period, quantity,
            )  # fmt: skip
            with conn.cursor() as cur:
                cur.executemany("INSERT INTO obs (series_id, ts, value, flag) VALUES (%s, %s, %s, 0)", [(s, *r) for r in rows])  # fmt: skip
            conn.execute("INSERT INTO series_latest (series_id, ts, value) VALUES (%s, %s, %s)", [s, *rows[0]])

        years = [(today - dt.timedelta(days=365 * y + d), 290 + y % 2) for y in range(1, 13) for d in range(-9, 10)]  # fmt: skip
        level = [(today - dt.timedelta(days=d), -950) for d in range(5)]
        put("Known", "1", "groundwater_level", years)
        put("Known", "1", "groundwater_level_rel_surface", level, "1 hour")
        put("No height", "2", "groundwater_level", years)
        put("No height", "2", "groundwater_level_rel_surface", level, "1 hour")
        put("Old", "3", "groundwater_level_rel_surface", [(today - dt.timedelta(days=9), -950)], "1 hour")
        put("Bridge", "4", "discharge", [(today, 2.345)], "1 hour")
        put("Gauge of rain", "5", "precipitation", [(today, 7.5)], statistic="sum")
    r = who["member"].get(V1 + "/org/example/boards/city-water")
    assert r.status_code == 200 and "no-store" in r.headers["cache-control"], r.text
    got = models.CityWater.model_validate(r.json())
    known, bare = got.wells
    assert (known.name, known.water, known.value, known.surface_known) == ("Known", "The plain", -950, True)
    assert (known.usual.years, known.usual.lower) == (12, 6) and known.usual.levels[2] == -950
    assert len(known.days) == 5
    assert (bare.name, bare.surface_known, bare.usual) == ("No height", False, None)
    assert [(p.name, p.days[0].value) for p in (*got.rivers, *got.rain)] == [("Bridge", 2.35), ("Gauge of rain", 7.5)]
    assert who["outsider"].get(V1 + "/org/example/boards/city-water").status_code == 404
