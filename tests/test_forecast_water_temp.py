"""The temperature of a river over four days (D-234): the mean of a day's air, whole days only, and the equations."""

import datetime as dt

import numpy as np
import pandas as pd
import pytest

pytest.importorskip("yaml")

from soca_fm import models  # noqa: E402
from soca_fm.forecast import beside, dataset, run, targets, water_temp, weather  # noqa: E402
from soca_fm.models.base import Context, QuantileForecast, SeriesInfo  # noqa: E402

DAY = pd.Timedelta("1D")
T0 = pd.Timestamp("2026-12-22", tz="UTC")
QUANTILES = [0.1, 0.5, 0.9]


def context(water, air, ahead):
    """``water``: the last two daily means; ``air``, ``ahead``: deg C of yesterday and of the days ahead."""
    index, future = pd.date_range(end=T0, periods=2, freq=DAY), pd.date_range(T0 + DAY, periods=4, freq=DAY)
    return Context("water_temperature", T0 + pd.Timedelta("500min"), DAY, [SeriesInfo(1, "gauge", "arso_live")], index,
                   np.array([water], float), future, {"air": np.array([[np.nan, air]], float) + 273.15},
                   {"air": np.array([ahead], float) + 273.15})  # fmt: skip


def test_the_air_of_a_day_is_the_mean_over_the_day_and_not_that_of_midnight():
    cov = targets.Covariates("nwp", (targets.Field("air", ("2t",), "mean"),))
    series = pd.DataFrame({"series_id": [1], "point": ["p"], "variable": ["2t"], "lat": [46.2], "lon": [14.3]})
    rows = pd.DataFrame({"series_id": 1, "valid_ts": pd.date_range(T0, periods=9, freq="6h"), "issue_time": T0,
                         "value": [0.0, 0, 12, 0, 0, 5, 5, 5, 5]})  # fmt: skip
    out = weather.expand(rows, series, cov, DAY)
    assert out["e"].tolist() == [T0 + DAY, T0 + 2 * DAY]
    assert out["value"].tolist() == pytest.approx([3.0, (2.5 + 5 * 3) / 4])
    noon = weather.expand(rows.iloc[2:].assign(issue_time=T0 + DAY / 2), series, cov, DAY)
    assert noon["e"].tolist() == [T0 + 2 * DAY]  # the day the run began in is not known whole


def test_the_water_follows_the_air_and_the_band_widens():
    model = models.load("water_temp")
    cold = model.predict(context([6, 6], 0, [-5, -5, -5, -5]), 4, QUANTILES).values[0]
    warm = model.predict(context([6, 6], 8, [12, 12, 12, 12]), 4, QUANTILES).values[0]
    assert (np.diff(cold, axis=1) > 0).all() and cold[3, 1] < cold[0, 1] < 6 < warm[0, 1] < warm[3, 1]
    assert cold[3, 2] - cold[3, 0] > cold[0, 2] - cold[0, 0]
    assert model.stats["learned_from_days"] > 700


def test_what_is_not_known_gives_no_forecast():
    model = models.load("water_temp")
    short = model.predict(context([6, 6], 3, [3, 3, np.nan, np.nan]), 4, QUANTILES).values[0]
    assert np.isfinite(short[:2]).all() and np.isnan(short[2:]).all()
    assert np.isnan(model.predict(context([np.nan, 6], 3, [3] * 4), 4, QUANTILES).values).all()
    bare = context([6, 6], 3, [3] * 4)
    bare.future_covariates = {}
    with pytest.raises(ValueError, match="air"):
        model.predict(bare, 4, QUANTILES)


def test_the_group_and_the_equations_agree():
    g = targets.load().group("water_temperature")
    fit = water_temp.fitted()
    assert g.enabled and g.shown == "water_temp" and g.horizon == water_temp.AHEAD
    assert fit.band.shape == (2, water_temp.AHEAD, len(fit.levels))
    x = water_temp.features(*np.ones((3, 1)), np.ones((1, 4)), np.ones(1), 1)
    assert fit.weights.shape == (water_temp.AHEAD, x.shape[1])


def test_a_day_with_a_few_readings_is_no_day():
    g = targets.load().group("water_temperature")
    info = targets._as_means(SeriesInfo(1, "gauge", "arso_live"), g)
    assert info.period == dt.timedelta(minutes=30) and info.statistic == "mean"
    hourly = targets._as_means(SeriesInfo(2, "page", "arso_hydro", period=dt.timedelta(hours=1)), g)
    assert hourly.period == dt.timedelta(hours=1)
    whole = pd.date_range(T0 + pd.Timedelta("30min"), periods=48, freq="30min")
    few = pd.date_range(T0 + DAY + pd.Timedelta("30min"), periods=20, freq="30min")
    rows = pd.DataFrame({"series_id": 1, "ts": whole.append(few), "value": 6.0})
    y = dataset.to_grid(rows, [info], DAY, pd.DatetimeIndex([T0 + DAY, T0 + 2 * DAY]))
    assert y[0, 0] == 6 and np.isnan(y[0, 1])


GAUGE = SeriesInfo(1, "gauge", "arso_live", period=dt.timedelta(minutes=30), statistic="mean")
SENSOR = SeriesInfo(2, "sensor", "young", period=dt.timedelta(minutes=10), statistic="mean", beside=GAUGE)


def values(series_id, start, periods, freq, value):
    at = pd.date_range(pd.Timestamp(start, tz="UTC"), periods=periods, freq=freq)
    return pd.DataFrame({"series_id": series_id, "ts": at, "value": [float(value(t)) for t in at]})


def test_a_sensor_starts_from_its_own_values_and_the_gauge_fills_its_holes():
    gauge = values(1, "2026-12-15 00:30", 48 * 8, "30min", lambda t: 5.0)
    own = values(2, "2026-12-21 06:10", 6 * 18, "10min", lambda t: 7.0)  # the last 18 hours of one of the two days
    rows, whole, said = beside.filled(pd.concat([gauge, own]), [GAUGE, SENSOR], T0 + DAY / 3, None, DAY)
    of = said["2"]
    assert (of["filled_hours"], of["hours"], of["shared_hours"], of["spread"]) == (30, 48, 18, 0) and "1" not in said
    index = pd.DatetimeIndex([T0 - DAY, T0])
    y = dataset.to_grid(rows, whole, DAY, index)
    assert y.tolist() == [[5, 5], [7, 7]]  # the gauge with the difference of 2, not the gauge
    # alone it has one day only, and a few hours are no day
    assert np.isnan(dataset.to_grid(own, [SENSOR], DAY, index)).tolist() == [[True, False]]


def test_of_two_that_never_met_nothing_is_added_and_the_band_is_wider():
    gauge = values(1, "2026-12-15 00:30", 48 * 8, "30min", lambda t: 5.0)
    old = values(2, "2026-12-16 00:10", 6 * 24, "10min", lambda t: 9.0)  # a difference of long ago is not of now
    rows, whole, said = beside.filled(pd.concat([gauge, old]), [SENSOR], T0, None, DAY)
    assert said["2"]["spread"] == beside.UNKNOWN and said["2"]["filled_hours"] == 48
    assert dataset.to_grid(rows, whole, DAY, pd.DatetimeIndex([T0]))[0, 0] == 5
    fc = QuantileForecast([1, 2], pd.DatetimeIndex([T0 + DAY]), QUANTILES, np.array([[[4.0, 5, 6]]] * 2))
    wide = beside.widen(fc, said).values
    assert wide[0].tolist() == [[4, 5, 6]] and wide[1, 0, 1] == 5 and wide[1, 0, 0] < 4 and wide[1, 0, 2] > 6
    assert beside.widen(fc, {"2": {**said["2"], "filled_hours": 0}}).values.tolist() == fc.values.tolist()


def test_nothing_from_after_the_issue_time_gets_in():
    gauge = values(1, "2026-12-15 00:30", 48 * 9, "30min", lambda t: 5.0)
    own = values(2, "2026-12-21 00:10", 6 * 60, "10min", lambda t: 7.0 if t <= T0 else 99.0)
    rows, _, said = beside.filled(pd.concat([gauge, own]), [SENSOR], T0, None, DAY)
    assert rows.loc[rows["series_id"] == 2, "value"].max() == 7 and said["2"]["spread"] == 0
    lags = targets.parse({"quantiles": QUANTILES, "reference": "persistence", "groups": {}, "publication_lag": {"young": "2h"}})
    late, _, _ = beside.filled(own, [SENSOR], T0, lags, DAY)
    assert late["ts"].max() == T0 - pd.Timedelta("2h")
    nothing, _, said = beside.filled(own.iloc[:0], [SENSOR], T0, None, DAY)
    assert nothing.empty and said["2"]["hours"] == 0


def test_a_forecast_of_a_sensor_with_holes_says_what_it_starts_from():
    g, t = targets.load().group("water_temperature"), targets.load()
    gauge = values(1, "2026-11-01 00:30", 48 * 52, "30min", lambda t: 5.0)
    own = values(2, "2026-12-20 00:10", 6 * 30, "10min", lambda t: 7.0)
    reader = dataset.frame_reader(pd.concat([gauge, own], ignore_index=True))
    seen = []
    for issue in ("2026-12-22 08:20", "2026-12-28 08:20"):
        (p,) = run.predict(g, [GAUGE, SENSOR], issue, reader=reader, lags=None, targets=t, only=["persistence"])
        seen.append((p.forecast.series_ids, {k: v["filled_hours"] for k, v in p.inputs["beside"].items()}, p.inputs["left_out"]))
    assert seen == [([1, 2], {"2": 18}, []), ([], {}, [1, 2])]  # and nobody measures: no forecast


def test_the_sensor_of_the_group_stands_beside_one_of_its_gauges():
    g = targets.load().group("water_temperature")
    assert g.beside and set(g.beside.values()) <= {k for s in g.select if s["source"] == "arso_live" for k in s["keys"]}
