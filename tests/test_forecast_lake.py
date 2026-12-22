"""The level of Lake Cerknica in the next ten days (D-146): the inputs, the trees, and what is served."""

import datetime as dt

import numpy as np
import pandas as pd
import pytest

pytest.importorskip("yaml")

from soca_fm import models  # noqa: E402
from soca_fm.forecast import lake_level as lake  # noqa: E402
from soca_fm.forecast import run as run_forecast  # noqa: E402
from soca_fm.forecast import targets, weather  # noqa: E402
from soca_fm.infra import cerknica  # noqa: E402
from soca_fm.models.base import Context, SeriesInfo  # noqa: E402
from soca_fm.registry import entities, quantities  # noqa: E402

DAY = pd.Timedelta("1D")
T0 = pd.Timestamp("2026-12-22", tz="UTC")
QUANTILES = [0.05, 0.5, 0.95]


def context(level, behind=0.0, ahead=0.0, key=cerknica.DAILY, covariates=True):
    """``behind``, ``ahead``: mm a day; the store has metres."""
    index, future = pd.date_range(end=T0, periods=120, freq=DAY), pd.date_range(T0 + DAY, periods=10, freq=DAY)
    past = {"rain": np.full((1, 120), behind / 1000)}
    coming = {"rain": np.broadcast_to(np.asarray(ahead, float) / 1000, (1, 10)).copy()}
    return Context("lake_cerknica", T0 + pd.Timedelta("500min"), DAY, [SeriesInfo(1, key, "arso_hydro")], index,
                   np.asarray(level, float)[None], future, past if covariates else {}, coming if covariates else {})  # fmt: skip


def test_the_rain_of_a_day_is_the_whole_day_and_a_day_the_run_began_in_is_not_known():
    cov = targets.Covariates("nwp", (targets.Field("rain", ("tp",), "rate"),))
    series = pd.DataFrame({"series_id": [1], "point": ["p"], "variable": ["tp"], "lat": [45.75], "lon": [14.25]})
    at = pd.date_range(T0, periods=17, freq="3h")
    total = np.cumsum([0] + [5, 0, 0, 0, 0, 0, 0, 1] + [2] * 8)  # most of the first day's rain falls in its first hours
    rows = pd.DataFrame({"series_id": 1, "valid_ts": at, "value": total.astype(float), "issue_time": T0})
    assert weather.expand(rows, series, cov, DAY)["value"].tolist() == [6.0, 16.0]
    noon = rows.iloc[4:].assign(issue_time=T0 + DAY / 2)
    late = weather.expand(noon, series, cov, DAY)
    assert late["e"].tolist() == [T0 + 2 * DAY] and late["value"].tolist() == [16.0]


def test_more_rain_ahead_gives_a_higher_lake_and_a_wider_band():
    model, level = models.load("lake_level"), np.full(120, 300.0)
    dry = model.predict(context(level), 10, QUANTILES).values[0]
    wet = model.predict(context(level, 2, 25), 10, QUANTILES).values[0]
    assert (np.diff(dry, axis=1) > 0).all() and dry[9, 1] < 300 < wet[9, 1]
    assert wet[9, 2] - wet[9, 0] > dry[9, 2] - dry[9, 0] > dry[0, 2] - dry[0, 0]


def test_without_the_rain_there_is_no_forecast_and_a_shorter_run_gives_fewer_days():
    model, level = models.load("lake_level"), np.full(120, 300.0)
    with pytest.raises(ValueError, match="rain"):
        model.predict(context(level, covariates=False), 10, QUANTILES)
    short = model.predict(context(level, 1, [1] * 9 + [np.nan]), 10, QUANTILES).values[0]
    assert np.isfinite(short[:9]).all() and np.isnan(short[9]).all()
    level[-1] = np.nan
    assert np.isnan(model.predict(context(level), 10, QUANTILES).values).all()
    level[-1] = 300
    assert np.isnan(model.predict(context(level, key="arso:other"), 10, QUANTILES).values).all()


def test_the_group_and_the_file_of_the_trees_agree():
    g = targets.load().group("lake_cerknica")
    assert g.enabled and g.shown == "lake_level" and g.horizon == lake.AHEAD and g.context >= lake.BACK
    net = lake.trees()
    assert net.band.shape == (2, lake.AHEAD, len(net.levels)) and 1 < net.rain_factor < 1.2


def test_courses_of_earlier_years_start_from_a_similar_level_and_season():
    days = {dt.date(2000, 1, 1) + dt.timedelta(days=i): 200.0 for i in range(366 * 3)}
    days[dt.date(2001, 12, 20)] = 339.0
    days[dt.date(2001, 12, 21)] = 350.0
    found = cerknica.courses(days, dt.date(2026, 12, 22), 340, dt.date(2026, 12, 23))
    assert [c["year"] for c in found] == [2001]
    assert found[0]["level_cm"][:2] == [350.0, 200.0] and len(found[0]["level_cm"]) == cerknica.COURSE
    # after midnight the forecast is of the day before: its first day is today, and the like day stands for today
    night = cerknica.courses(days, dt.date(2026, 12, 22), 340, dt.date(2026, 12, 22))
    assert night[0]["level_cm"][:3] == [339.0, 350.0, 200.0]


def test_the_area_of_a_forecast_holds_the_error_of_the_curve_too():
    low, mid, high = cerknica._m2(320, 340, 360)
    at = cerknica.area([320, 340, 360]) * 1e6
    assert mid == pytest.approx(at[1][0], abs=1) and low < min(at[0][0], at[1][1]) and high > max(at[2][0], at[1][2])
    same = cerknica._m2(340, 340, 340)
    assert same == pytest.approx([at[1][1], at[1][0], at[1][2]], abs=1)
    assert cerknica._m2(470, 485, 500) == [None] * 3
    assert cerknica._m2(460, 475, 500)[2] >= cerknica.area([475])[0][2] * 1e6 - 1


@pytest.fixture
def gauge(db):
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
    for step in ("daily", "live"):
        ids[step] = db.execute(
            """INSERT INTO series (key, source_id, entity_id, variable, unit, statistic, kind, access_class)
               VALUES (%s, %s, %s, 'water_level_cm', 'cm', 'mean', 'measured', 'public') RETURNING series_id""",
            [cerknica.LEVEL + step, source, place],
        ).fetchone()[0]
    return ids


def put(db, series, ts, value):
    db.execute("INSERT INTO obs (series_id, ts, value) VALUES (%s, %s, %s)", [series, ts, value])


def test_the_days_are_those_of_the_archive_and_then_the_whole_local_days_of_the_gauge(db, gauge):
    put(db, gauge["daily"], dt.datetime(2024, 12, 31, tzinfo=dt.UTC), 218)
    start = dt.datetime(2026, 12, 19, 23, tzinfo=dt.UTC)  # midnight in Slovenia
    for h in range(24 + 24 + 10):
        put(db, gauge["live"], start + dt.timedelta(hours=h), 300 if h < 24 else 310)
    at = dt.datetime(2026, 12, 22, 8, 20, tzinfo=dt.UTC)
    assert cerknica._level(db, False, at) == 3
    query = "SELECT ts, value FROM obs JOIN series USING (series_id) WHERE key = %s ORDER BY ts"
    days = [(t.astimezone(dt.UTC).date().isoformat(), v) for t, v in db.execute(query, [cerknica.DAILY])]
    assert days == [("2024-12-31", 218), ("2026-12-20", 300), ("2026-12-21", 310)]
    cerknica._level(db, False, at)
    assert len(db.execute(query, [cerknica.DAILY]).fetchall()) == 3


def test_the_outlook_is_the_newest_forecast_from_tomorrow_on_or_says_that_there_is_none(db, gauge):
    at = dt.datetime(2026, 12, 22, 9, tzinfo=dt.UTC)
    for i in range(90):  # the winter of 2010, and yesterday
        put(db, gauge["daily"], dt.datetime(2010, 12, 1, tzinfo=dt.UTC) + dt.timedelta(days=i), 340 - i)
    put(db, gauge["daily"], dt.datetime(2026, 12, 21, tzinfo=dt.UTC), 290)  # the lake is rising
    db.execute("INSERT INTO series_latest (series_id, ts, value) VALUES (%s, %s, 320)", [gauge["live"], at])
    cerknica._level(db, True, at)
    none = cerknica.outlook(db, at)
    assert none["issued_at"] is None and none["days"] == []
    assert [c["year"] for c in none["past"]] == [2010] and none["past"][0]["level_cm"][0] == 319  # from 320, not 290
    model = db.execute(
        "INSERT INTO model (name, version, kind) VALUES ('lake_level', '1', 'statistical') RETURNING model_id"
    ).fetchone()[0]
    issued = dt.datetime(2026, 12, 22, 8, 20, tzinfo=dt.UTC)
    run = db.execute(
        """INSERT INTO forecast_run (model_id, issue_time, status, inputs) VALUES (%s, %s, 'done',
           '{"groups": {"lake_cerknica": {"covariates": {"runs_ahead": ["2026-12-22T00:00:00+00:00"]}}}}') RETURNING run_id""",
        [model, issued],
    ).fetchone()[0]
    series = db.execute("SELECT series_id FROM series WHERE key = %s", [cerknica.DAILY]).fetchone()[0]
    for day in range(3):
        for q, v in ((50, 330 - day), (500, 340 - day), (950, 350 - day)):
            db.execute("INSERT INTO forecast_value (run_id, series_id, valid_ts, q, value) VALUES (%s, %s, %s, %s, %s)",
                       [run, series, dt.datetime(2026, 12, 22 + day, tzinfo=dt.UTC), q, v])  # fmt: skip
    got = cerknica.outlook(db, at)
    assert got["issued_at"] == issued and got["rain_from"].startswith("2026-12-22T00") and got["rain_days"] == 7
    assert [d["day"].isoformat() for d in got["days"]] == ["2026-12-23", "2026-12-24"]  # from tomorrow on
    assert got["days"][0]["level_cm"] == [329, 339, 349] and len(got["days"][0]["area_m2"]) == 3
    assert got["past"][0]["level_cm"][0] == 319
    night = at + dt.timedelta(hours=15)  # past midnight, the newest forecast is still that of the 22nd
    db.execute("UPDATE series_latest SET ts = %s", [night])
    assert cerknica.outlook(db, night)["past"][0]["level_cm"][:2] == [320, 319]  # the 23rd is today
    late = cerknica.outlook(db, at + dt.timedelta(hours=55))
    assert late["days"] == [] and late["past"] == []  # too old to be a forecast, or to say where the lake is


@pytest.mark.parametrize(("mm", "low", "high"), [(0, 250, 319), (30, 380, 600)])
def test_from_the_gauge_and_the_rain_to_the_stored_forecast(db, gauge, mm, low, high):
    """The whole way, with the real group: the job's daily level, ECMWF's run, the forecast, the outlook."""
    issue = dt.datetime(2026, 12, 22, 8, 20, tzinfo=dt.UTC)
    for i in range(20 * 24):
        put(db, gauge["live"], dt.datetime(2026, 12, 21, 22, tzinfo=dt.UTC) - dt.timedelta(hours=i), 340 - i / 24)
    cerknica._level(db, True, issue)
    source = db.execute(
        "INSERT INTO source (name, title, domain) VALUES ('ecmwf_opendata', 'ECMWF', 'nwp') RETURNING source_id"
    ).fetchone()[0]
    point = db.execute(
        """INSERT INTO entity (type, name, geom, geom_quality) VALUES ('monitoring_station', 'grid point',
           ST_SetSRID(ST_MakePoint(14.25, 45.75), 4326), 'exact') RETURNING entity_id"""
    ).fetchone()[0]
    rain = db.execute(
        """INSERT INTO series (key, source_id, entity_id, variable, unit, statistic, kind, access_class)
           VALUES ('ecmwf:45.75_14.25:tp', %s, %s, 'tp', 'm', 'sum', 'forecast', 'public') RETURNING series_id""", [source, point],
    ).fetchone()[0]  # fmt: skip
    nwp = db.execute(
        "INSERT INTO model (name, version, kind) VALUES ('ifs', '1', 'nwp') RETURNING model_id"
    ).fetchone()[0]
    for back in range(100):
        start = dt.datetime(2026, 12, 22, tzinfo=dt.UTC) - dt.timedelta(days=back)
        run = db.execute("INSERT INTO forecast_run (model_id, issue_time, status, inputs) VALUES (%s, %s, 'done', '{}') RETURNING run_id",
                         [nwp, start]).fetchone()[0]  # fmt: skip
        for step in range(0, 241 if back == 0 else 25, 12):
            db.execute("INSERT INTO forecast_value (run_id, series_id, valid_ts, q, value) VALUES (%s, %s, %s, -1, %s)",
                       [run, rain, start + dt.timedelta(hours=step), step / 24 * (mm if back == 0 else 1) / 1000])  # fmt: skip
    db.commit()
    t = targets.load()
    done = run_forecast.issue(t.group("lake_cerknica"), t, issue, now=issue, conn=db)
    assert "failed" not in done["models"].values()
    got = cerknica.outlook(db, issue + dt.timedelta(minutes=5))
    assert got["issued_at"] == issue and got["rain_from"].startswith("2026-12-22T00:00")
    assert [d["day"] for d in got["days"]] == [dt.date(2026, 12, 23) + dt.timedelta(days=i) for i in range(9)]
    assert all(a < b < c for a, b, c in (d["level_cm"] for d in got["days"]))
    assert low < got["days"][-1]["level_cm"][1] < high  # the lake stood at 340 cm: metres are not taken for mm
