"""The temperature of a river over four days (D-234): the mean of a day's air, whole days only, and the equations."""

import datetime as dt

import numpy as np
import pandas as pd
import pytest

pytest.importorskip("yaml")

from soca_fm import models  # noqa: E402
from soca_fm.forecast import dataset, targets, water_temp, weather  # noqa: E402
from soca_fm.models.base import Context, SeriesInfo  # noqa: E402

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
