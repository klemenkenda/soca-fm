"""Lake Cerknica: its area from the level of the gauge (``soca_fm.infra.cerknica``, D-143)."""

from __future__ import annotations

import datetime as dt
import math

import pytest

from soca_fm.infra import cerknica
from soca_fm.registry import entities, quantities

DAY = dt.datetime(2024, 3, 1, tzinfo=dt.UTC)
LIVE = dt.datetime(2026, 12, 22, 17, 30, tzinfo=dt.UTC)


def test_the_curve_rises_and_lies_in_its_range():
    rows = cerknica.calibration()["curve"]
    assert [r[0] for r in rows] == list(range(0, cerknica.calibration()["top_cm"] + 1, 10))
    for column in range(1, 4):
        values = [r[column] for r in rows]
        assert values == sorted(values)
    most = cerknica.calibration()["extent_ha"]  # seen from space; the upper end follows a map with more water
    assert all(low <= area <= high and area <= most for _, area, low, high in rows)


def test_the_area_between_the_steps_and_none_above_what_was_seen():
    a, b = (cerknica.calibration()["curve"][i][1] for i in (30, 31))
    got = cerknica.area([305, 480, 480.5, float("nan")])
    assert got[0][0] == pytest.approx((a + b) / 200)
    assert math.isfinite(got[1][0]) and all(math.isnan(v) for row in got[2:] for v in row)


def test_a_scene_of_december_2026_is_in_the_range():
    for level, seen in ((371, 16.46), (342, 15.14), (305, 11.78), (296, 10.38)):
        _, low, high = cerknica.area([level])[0]
        assert low <= seen <= high


def test_an_outline_for_every_step_above_the_uncertain():
    c = cerknica.calibration()
    assert set(cerknica.outlines()) == {None, *range(c["certain_from_cm"], c["top_cm"] + 1, 10)}
    assert all(g["type"] == "MultiPolygon" and g["coordinates"] for g in cerknica.outlines().values())


@pytest.fixture
def gauge(db):
    """The gauge at Dolenje Jezero with two days of the archive and a live value."""
    entities.sync_types(db)
    quantities.sync(db)
    source = db.execute(
        "INSERT INTO source (name, title, domain) VALUES ('arso_hydro', 'ARSO', 'hydro') RETURNING source_id"
    ).fetchone()[0]
    place = db.execute(
        """INSERT INTO entity (type, name, geom, geom_quality, attrs) VALUES ('monitoring_station', 'Dolenje Jezero',
           ST_SetSRID(ST_MakePoint(14.3613, 45.7656), 4326), 'exact', '{"origin": "arso_hydro:5680"}') RETURNING entity_id"""
    ).fetchone()[0]
    ids = {}
    for step in ("daily", "hourly", "live"):
        ids[step] = db.execute(
            """INSERT INTO series (key, source_id, entity_id, variable, unit, statistic, kind, access_class)
               VALUES (%s, %s, %s, 'water_level_cm', 'cm', 'mean', 'measured', 'public') RETURNING series_id""",
            [cerknica.LEVEL + step, source, place],
        ).fetchone()[0]
    level(db, ids["daily"], DAY, 300)
    level(db, ids["daily"], DAY + dt.timedelta(days=1), 520)  # higher than any scene
    level(db, ids["live"], LIVE, 342)
    return place, ids


def level(db, series, ts, value):
    db.execute("INSERT INTO obs (series_id, ts, value) VALUES (%s, %s, %s)", [series, ts, value])


def values(db, step, variable="area"):
    return db.execute(
        "SELECT ts, value FROM obs JOIN series USING (series_id) WHERE key = %s ORDER BY ts",
        [f"soca:cerknica:{variable}:{step}"],
    ).fetchall()


def test_the_lake_its_gauge_and_its_area(db, gauge):
    place, _ = gauge
    done = cerknica.run(db)
    assert done["daily"] == {"levels": 2, "too_high": 1} and done["live"] == {"levels": 1, "too_high": 0}
    lake = db.execute("SELECT entity_id, name, type, attrs FROM entity WHERE type = 'water_body'").fetchall()
    assert len(lake) == 1 and lake[0][1] == "Cerkniško jezero" and lake[0][3]["water_today"] is True
    km2 = db.execute("SELECT ST_Area(geom::geography) / 1e6 FROM entity WHERE type = 'water_body'").fetchone()[0]
    assert km2 == pytest.approx(cerknica.calibration()["extent_ha"] / 100, rel=0.02)
    assert db.execute("SELECT src_id, dst_id, type FROM relation").fetchall() == [(place, lake[0][0], "measures")]
    assert values(db, "daily") == [(DAY, pytest.approx(cerknica.area([300])[0][0]))]
    low, now, high = (values(db, "live", v)[0][1] for v in ("area_low", "area", "area_high"))
    assert low < now < high
    kinds = "SELECT DISTINCT kind, unit, access_class FROM series WHERE key LIKE 'soca:cerknica:area%%'"
    assert db.execute(kinds).fetchall() == [("derived", "km2", "public")]


def test_again_changes_nothing_and_new_levels_are_added(db, gauge):
    _, ids = gauge
    first = cerknica.run(db)
    before = values(db, "daily"), values(db, "live")
    assert cerknica.run(db)["entity_id"] == first["entity_id"]
    assert (values(db, "daily"), values(db, "live")) == before
    level(db, ids["live"], LIVE + dt.timedelta(minutes=30), 345)
    level(db, ids["daily"], DAY - dt.timedelta(days=400), 200)  # ARSO's archive has grown
    cerknica.run(db)
    assert len(values(db, "live")) == 2 and len(values(db, "daily")) == 1
    cerknica.run(db, again=True)
    assert len(values(db, "daily")) == 2


def test_without_an_area_it_says_why():
    at = LIVE + dt.timedelta(hours=1)
    good = cerknica.now(342.0, LIVE, at)
    assert good["why_not"] is None and good["low_m2"] < good["area_m2"] < good["high_m2"]
    assert good["images"]["last"] == "2026-12-12" and good["images"]["n"] == 54
    assert cerknica.now(None, None, at)["why_not"] == "no_level"
    assert cerknica.now(342.0, LIVE, at + dt.timedelta(hours=6))["why_not"] == "old"
    high = cerknica.now(481.0, LIVE, at)
    assert high["why_not"] == "too_high" and high["area_m2"] is None and high["level_cm"] == 481


def test_the_outline_is_that_of_the_level_and_none_where_it_is_uncertain():
    at = LIVE + dt.timedelta(hours=1)
    assert cerknica.now(342.0, LIVE, at)["outline"] == cerknica.outlines()[340]
    assert cerknica.now(480.0, LIVE, at)["outline"] == cerknica.outlines()[480]
    low = cerknica.now(249.0, LIVE, at)
    assert low["outline"] is None and low["area_m2"] > 0 and low["outline_from_cm"] == 250


def test_the_range_reaches_to_the_independent_map():
    zrc = {200: 335, 260: 689, 300: 1177, 340: 1558, 400: 1843, 480: 2135}
    for level, ha in zrc.items():
        assert cerknica.area([level])[0][2] * 100 >= ha - 0.01
