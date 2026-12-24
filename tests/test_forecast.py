"""Forecasting (plan 13): the context leaks nothing, the baselines are the textbook ones, runs are
stored once and as issued, scores compare like with like."""

import dataclasses
import datetime as dt

import numpy as np
import pandas as pd
import pytest

pytest.importorskip("yaml")

from soca_fm import models  # noqa: E402
from soca_fm.forecast import backtest, dataset, retain, run, score, targets, weather, worker  # noqa: E402
from soca_fm.models.base import Context, SeriesInfo  # noqa: E402

H = pd.Timedelta("1h")
T0 = pd.Timestamp("2026-11-01", tz="UTC")


def group(**kw):
    base = dict(name="g", title="g", enabled=True, step=H, horizon=6, context=96, min_context=48, max_stale=3,
                season=24, every=pd.Timedelta("6h"), offset=pd.Timedelta("20min"),
                models=("persistence", "seasonal_naive"), select=({"source": "src"},), history=())  # fmt: skip
    return targets.Group(**{**base, **kw})


class Lag:
    def __init__(self, **lags):
        self.lags = lags

    def lag(self, source):
        return pd.Timedelta(self.lags.get(source, "0h"))


def rows(series_id, times, values):
    return pd.DataFrame(
        {"series_id": series_id, "ts": pd.DatetimeIndex(times), "value": np.asarray(values, dtype=float)}
    )


def instants(series_id=1, start=T0, n=24 * 10 * 2, every="30min"):
    """A series whose every value is its own time in hours since T0: what is in a cell says when it is from."""
    ts = pd.date_range(start, periods=n, freq=every)
    return rows(series_id, ts, (ts - T0) / H)


# ------------------------------------------------------------------ the grid
def test_an_instant_belongs_to_the_step_that_ends_at_or_after_it():
    s = SeriesInfo(1, "a", "src")
    ends = pd.date_range(T0 + H, periods=3, freq=H)
    r = rows(1, [T0 + pd.Timedelta("30min"), T0 + H, T0 + pd.Timedelta("90min"), T0 + pd.Timedelta("3h")], [1, 2, 3, 4])
    assert dataset.to_grid(r, [s], H, ends).tolist() == [[2.0, 3.0, 4.0]]  # the last value of each step


def test_means_are_placed_by_the_end_of_their_period_whichever_end_labels_them():
    start = SeriesInfo(1, "a", "src", statistic="mean", period=dt.timedelta(minutes=15), time_label="period_start")
    end = SeriesInfo(2, "b", "src", statistic="mean", period=dt.timedelta(hours=1), time_label="period_end")
    quarter = pd.date_range(T0, periods=8, freq="15min")  # two hours of quarters, labelled by their start
    r = pd.concat([rows(1, quarter, [1, 2, 3, 4, 10, 20, 30, 40]), rows(2, [T0 + H, T0 + 2 * H], [5, 6])])
    ends = pd.date_range(T0 + H, periods=2, freq=H)
    grid = dataset.to_grid(r, [start, end], H, ends)
    assert grid.tolist() == [[2.5, 25.0], [5.0, 6.0]]
    assert dataset.label_offset(start, H) == H and dataset.label_offset(end, H) == pd.Timedelta(0)


def test_a_step_with_too_few_values_is_missing_and_values_out_of_range_do_not_count():
    s = SeriesInfo(
        1, "a", "src", statistic="mean", period=dt.timedelta(minutes=15), time_label="period_start", valid_min=0
    )
    quarter = pd.date_range(T0, periods=8, freq="15min")
    r = rows(1, quarter, [1, 2, np.nan, np.nan, 10, 20, 30, -5])  # hour 1: two of four; hour 2: three of four
    ends = pd.date_range(T0 + H, periods=2, freq=H)
    grid = dataset.to_grid(r, [s], H, ends)
    assert np.isnan(grid[0, 0]) and grid[0, 1] == 20.0
    summed = dataclasses.replace(s, statistic="sum")
    assert np.isnan(dataset.to_grid(r, [summed], H, ends)).all()  # a sum of three quarters is not the hour's sum


def test_a_local_day_is_known_from_the_next_midnight_and_stands_on_its_own_date():
    D = pd.Timedelta("1D")
    s = SeriesInfo(1, "a", "src", statistic="mean", period=dt.timedelta(days=1), time_label="local_day")
    assert targets.check(s, D) is None and dataset.label_offset(s, D) == D
    days = pd.date_range(T0, periods=30, freq=D)  # the value of a day is its number
    data = rows(1, days, np.arange(30.0))
    g = group(step=D, context=20, min_context=5, horizon=3, season=7, every=D, offset=pd.Timedelta("6h"))
    ctx = dataset.build_context(g, [s], T0 + pd.Timedelta("25D 6h"), reader=dataset.frame_reader(data), lags=None)
    assert ctx.index[-1] == T0 + 25 * D and ctx.y[0, -1] == 24.0  # day 24 ended at midnight; day 25 is still running
    assert ctx.future_index[0] == T0 + 26 * D  # the step that ends there is day 25: stored under its own date
    assert ctx.future_index[0] - dataset.label_offset(s, D) == T0 + 25 * D


def test_daily_series_are_refused_for_an_hourly_grid():
    assert "local day" in targets.check(
        SeriesInfo(1, "a", "src", time_label="local_day", period=dt.timedelta(days=1)), H
    )
    assert "longer" in targets.check(SeriesInfo(1, "a", "src", period=dt.timedelta(days=1)), H)
    assert targets.check(SeriesInfo(1, "a", "src", period=dt.timedelta(minutes=15)), H) is None


# ------------------------------------------------------------------ leakage
@pytest.mark.parametrize("label,period", [("instant", None), ("period_start", "30min"), ("period_end", "30min")])
@pytest.mark.parametrize("lag", ["0h", "1h", "150min"])
def test_a_context_holds_nothing_from_after_its_issue_time(label, period, lag):
    info = SeriesInfo(1, "a", "src", statistic="instant" if label == "instant" else "mean",
                      period=pd.Timedelta(period).to_pytimedelta() if period else None, time_label=label)  # fmt: skip
    data = instants()
    issue = T0 + pd.Timedelta("7D 13h 20min")
    g = group()
    ctx = dataset.build_context(g, [info], issue, reader=dataset.frame_reader(data), lags=Lag(src=lag))
    assert ctx.index[-1] == issue.floor(H) and ctx.future_index[0] == ctx.index[-1] + H and len(ctx.future_index) == 6
    # every cell is made of values whose time ended inside its step: nothing later than the step's end
    shift = pd.Timedelta(period) if label == "period_start" else pd.Timedelta(0)
    stamped = (ctx.index - T0) / H  # what an instant at the step's end would hold
    known = np.isfinite(ctx.y[0])
    assert known.any() and (ctx.y[0][known] <= stamped[known] - shift / H + 1e-9).all()
    # ... and none that was published after the issue time
    newest = T0 + pd.Timedelta(hours=float(np.nanmax(ctx.y[0]))) + shift
    assert newest + pd.Timedelta(lag) <= issue
    # poison: whatever is written into the time after the issue time, the context stays the same
    poisoned = data.copy()
    late = poisoned["ts"] + shift + pd.Timedelta(lag) > issue
    assert late.any()
    poisoned.loc[late, "value"] = 1e9
    again = dataset.build_context(g, [info], issue, reader=dataset.frame_reader(poisoned), lags=Lag(src=lag))
    np.testing.assert_array_equal(ctx.y, again.y)


def test_a_live_run_leaves_out_the_newest_value_of_a_source_that_gives_it_unfinished():
    at = pd.date_range("2026-12-01", periods=8, freq="15min", tz="UTC")
    rows = pd.concat(pd.DataFrame({"series_id": i, "ts": at, "value": np.arange(8.0)}) for i in (1, 2, 3))
    rows.loc[(rows["series_id"] == 3) & (rows["ts"] == at[-1]), "value"] = np.nan  # no value is no newest value
    source = {1: "early", 2: "whole", 3: "early"}
    some = [SeriesInfo(i, f"s:{i}", source[i]) for i in source]
    read = dataset.finished(dataset.frame_reader(rows), some, {"early": 1})
    left = read([1, 2, 3], at[0], at[-1]).dropna().groupby("series_id")["ts"].max()
    assert list(left) == [at[-2], at[-1], at[-3]]
    assert targets.load().unfinished == {"eles_slovenija": 1}


def test_live_and_past_differ_only_by_the_publication_lag():
    info = SeriesInfo(1, "a", "src")
    data = instants()
    issue = T0 + pd.Timedelta("6D 10h 20min")
    live = dataset.build_context(group(), [info], issue, reader=dataset.frame_reader(data), lags=None)
    past = dataset.build_context(group(), [info], issue, reader=dataset.frame_reader(data), lags=Lag(src="2h"))
    assert live.inputs["availability"] == "store" and past.inputs["availability"] == "lagged"
    assert np.isfinite(live.y[0, -1]) and np.isnan(past.y[0, -2:]).all() and np.isfinite(past.y[0, -3])
    np.testing.assert_array_equal(live.y[0, :-2], past.y[0, :-2])
    assert past.inputs["stale_steps"] == {"1": 2} and live.inputs["missing_share"] == {"1": 0.0}


def test_history_fills_only_where_the_target_has_nothing():
    old = SeriesInfo(2, "old", "archive", period=dt.timedelta(hours=1))
    info = SeriesInfo(1, "a", "src", history=(old,))
    data = pd.concat(
        [instants(1, start=T0 + pd.Timedelta("5D")), rows(2, pd.date_range(T0, periods=24 * 6, freq=H), -1.0)]
    )
    ctx = dataset.build_context(
        group(context=24 * 7), [info], T0 + pd.Timedelta("7D"), reader=dataset.frame_reader(data), lags=None
    )
    y = ctx.y[0]
    assert (y[ctx.index < T0 + pd.Timedelta("5D")][1:] == -1).all() and (
        y[ctx.index >= T0 + pd.Timedelta("5D")] >= 0
    ).all()
    assert ctx.inputs["from_history"] == {"1": int((y == -1).sum())}


# ------------------------------------------------------------------ the baselines
def context(y, season=24, horizon=6):
    y = np.atleast_2d(np.asarray(y, dtype=float))
    index = pd.date_range(end=T0, periods=y.shape[1], freq=H)
    future = pd.date_range(T0 + H, periods=horizon, freq=H)
    series = [SeriesInfo(i + 1, f"s{i}", "src") for i in range(len(y))]
    return Context("g", T0, H, series, index, y, future, season=season)


Q = [0.1, 0.5, 0.9]


def test_persistence_repeats_the_newest_known_value_and_widens_with_the_distance():
    rng = np.random.default_rng(1)
    walk = np.cumsum(rng.normal(size=400))
    late = walk.copy()
    late[-3:] = np.nan  # the last three hours are not yet published
    fc = models.load("persistence").predict(context([walk, late]), 6, Q)
    assert fc.values.shape == (2, 6, 3)
    np.testing.assert_allclose(fc.values[0, :, 1], walk[-1])
    np.testing.assert_allclose(fc.values[1, :, 1], walk[-4])
    width = fc.values[:, :, 2] - fc.values[:, :, 0]
    assert (np.diff(width[0]) > 0).sum() >= 4 and width[1, 0] > width[0, 0]  # three hours further from its value


def test_seasonal_naive_takes_the_same_hour_a_cycle_earlier_and_falls_back_a_cycle_when_it_is_missing():
    t = np.arange(24 * 20, dtype=float)
    y = 10 + 5 * np.sin(2 * np.pi * t / 24) + np.random.default_rng(2).normal(scale=0.1, size=len(t))
    fc = models.load("seasonal_naive").predict(context(y, horizon=30), 30, Q)
    np.testing.assert_allclose(fc.values[0, :24, 1], y[-24:])
    np.testing.assert_allclose(fc.values[0, 24:, 1], y[-24:-18])  # beyond one cycle: the same values again
    assert (fc.values[0, :, 0] < fc.values[0, :, 1]).all() and (fc.values[0, :, 1] < fc.values[0, :, 2]).all()
    gap = y.copy()
    gap[-24] = np.nan
    fc2 = models.load("seasonal_naive").predict(context(gap), 6, Q)
    assert fc2.values[0, 0, 1] == y[-48] and fc2.values[0, 1, 1] == y[-23]


def test_a_model_gives_nothing_rather_than_quantiles_from_a_handful_of_values():
    short = np.full(400, np.nan)
    short[-10:] = 1.0
    for name in ("persistence", "seasonal_naive"):
        assert np.isnan(models.load(name).predict(context(short), 6, Q).values).all()
    with pytest.raises(ValueError, match="no such model"):
        models.load("crystal_ball")


def test_ets_follows_the_daily_cycle_from_the_newest_known_value_and_reads_over_gaps():
    pytest.importorskip("statsmodels")
    rng = np.random.default_rng(2)
    t = np.arange(240)
    wave = 10 + 5 * np.sin(2 * np.pi * t / 24) + rng.normal(scale=0.3, size=240)
    holes, late, empty = wave.copy(), wave.copy(), np.full(240, np.nan)
    holes[100:110] = np.nan
    late[-3:] = np.nan  # the forecast starts three hours after the newest value
    model = models.load("ets")
    fc = model.predict(context([wave, holes, late, empty]), 6, [0.01, 0.1, 0.5, 0.9, 0.99])
    truth = 10 + 5 * np.sin(2 * np.pi * (240 + np.arange(6)) / 24)
    for row in range(3):
        assert np.abs(fc.values[row, :, 2] - truth).max() < 1.0
        assert (np.diff(fc.values[row], axis=1) > 0).all()  # the quantiles are in order
    assert np.isnan(fc.values[3]).all()
    assert model.stats["series"] == 3 and model.stats["failed"] == 0


def test_chronos_is_given_each_series_up_to_its_newest_value_and_asked_that_much_further(monkeypatch):
    """The model itself is not run here: a stand-in answers with the position of each step."""
    import contextlib
    import sys
    import types

    from soca_fm.models import chronos2

    class Tensor:
        def __init__(self, a):
            self.a = a

        def float(self):
            return self

        def cpu(self):
            return self

        def numpy(self):
            return self.a

    class Pipe:
        def predict_quantiles(self, inputs, prediction_length, quantile_levels, batch_size):
            if isinstance(inputs[0], dict):
                self.tasks.append((prediction_length, inputs))
            else:
                self.lengths = [len(x) for x in inputs]
                self.asked = prediction_length
            steps = np.arange(1, prediction_length + 1, dtype=float)
            # a step's value is how far it is from the series' newest value; the quantiles come crossed
            crossed = np.array(quantile_levels)[::-1]
            return [Tensor((steps[:, None] + crossed[None, :])[None]) for _ in inputs], None

    torch = types.SimpleNamespace(
        cuda=types.SimpleNamespace(is_available=lambda: False),
        inference_mode=contextlib.nullcontext,
        autocast=lambda *a, **k: contextlib.nullcontext(),
        float16="float16",
    )
    monkeypatch.setitem(sys.modules, "torch", torch)
    pipe = Pipe()
    pipe.tasks = []
    monkeypatch.setattr(chronos2, "_pipeline", lambda weights, device: pipe)
    full = np.arange(100, dtype=float)
    late, short = full.copy(), np.full(100, np.nan)
    late[-4:] = np.nan
    short[-10:] = 1.0  # too few values to forecast from
    model = models.load("chronos2")
    fc = model.predict(context([full, late, short]), 6, Q)
    assert pipe.lengths == [100, 96] and pipe.asked == 10
    np.testing.assert_allclose(fc.values[0, :, 1], np.arange(1, 7) + 0.5)
    np.testing.assert_allclose(fc.values[1, :, 1], np.arange(5, 11) + 0.5)  # four steps further from its value
    assert (np.diff(fc.values[:2], axis=2) > 0).all()  # put in order
    assert np.isnan(fc.values[2]).all()
    assert model.stats["device"] == "cpu" and model.stats["series"] == 2

    # with weather: series whose newest value is equally old are asked together, the fields cut where the target ends
    ctx = context([full, late, full, short])
    steps = np.arange(106, dtype=float)
    ctx.past_covariates = {"rain": np.tile(steps[:100], (4, 1))}
    ctx.future_covariates = {"rain": np.tile(steps[100:], (4, 1))}
    ctx.future_covariates["rain"][2] = np.nan  # no weather ahead for this one: forecast as before
    ctx.past_covariates["rain"][0, 10:20] = np.nan  # a hole in the past is read over
    with_weather = models.load("chronos2_nwp")
    assert with_weather.name == "chronos2_nwp" and models.load("chronos2").name == "chronos2"
    fc = with_weather.predict(ctx, 6, Q)
    assert [(ahead, len(tasks)) for ahead, tasks in pipe.tasks] == [(6, 1), (10, 1)] and pipe.lengths == [100]
    whole, cut = pipe.tasks[0][1][0], pipe.tasks[1][1][0]
    np.testing.assert_allclose(whole["past_covariates"]["rain"], steps[:100])
    np.testing.assert_allclose(whole["future_covariates"]["rain"], steps[100:])
    assert len(cut["target"]) == 96 and len(cut["past_covariates"]["rain"]) == 96
    np.testing.assert_allclose(cut["future_covariates"]["rain"], steps[96:])  # the four steps not yet measured too
    np.testing.assert_allclose(fc.values[1, :, 1], np.arange(5, 11) + 0.5)
    assert np.isfinite(fc.values[:3]).all() and np.isnan(fc.values[3]).all()
    assert with_weather.stats["with_covariates"] == 2 and with_weather.stats["covariates"] == ["rain"]
    with pytest.raises(ValueError, match="has none"):
        with_weather.predict(context([full]), 6, Q)


# ------------------------------------------------------------------ weather inputs
COV = targets.Covariates(
    "nwp",
    (
        targets.Field("rain", ("tp",), "rate"),
        targets.Field("temperature", ("2t",), "level"),
        targets.Field("wind", ("10u", "10v"), "speed"),
    ),
)
PLACES = ((46.0, 14.5), (46.5, 15.5))


def nwp_series(variables=("tp", "2t", "10u", "10v"), places=PLACES):
    keys = [(f"nwp:{lat:.2f}_{lon:.2f}:{v}", v) for lat, lon in places for v in variables]
    frame = pd.DataFrame({"series_id": range(100, 100 + len(keys)), "key": [k for k, _ in keys],
                          "variable": [v for _, v in keys], "lat": np.nan, "lon": np.nan})  # fmt: skip
    return weather.located(frame)


def nwp_run(series, issue, hours, value):
    """One run: ``value(variable, place, lead in hours)`` at the lead times ``hours``."""
    issue = dataset.utc(issue)
    out = []
    for s in series.itertuples():
        place = PLACES.index((s.lat, s.lon))
        out.append(pd.DataFrame({"series_id": s.series_id, "valid_ts": [issue + h * H for h in hours],
                                 "value": [float(value(s.variable, place, h)) for h in hours], "issue_time": issue}))  # fmt: skip
    return pd.concat(out, ignore_index=True)


def test_a_run_is_put_on_the_steps_by_what_each_field_is():
    series = nwp_series()
    total = {0: 0.0, 6: 6.0, 12: 6.0, 24: 30.0}  # a sum counted from the start of the run
    value = {"tp": lambda p, h: total[h], "2t": lambda p, h: h + 100 * p, "10u": lambda p, h: 3, "10v": lambda p, h: 4}
    rows_ = nwp_run(series, T0, [0, 6, 12, 24], lambda v, p, h: value[v](p, h))
    fields = weather.expand(rows_, series, COV, H)
    first = fields[fields["point"] == "46.000_14.500"].assign(h=lambda f: (f["e"] - T0) / H)
    rain = first[first["field"] == "rain"].set_index("h")["value"]
    assert list(rain.index) == list(range(1, 25))  # nothing fell "by" the start of the run: no step ends there
    assert (rain.loc[1:6] == 1).all() and (rain.loc[7:12] == 0).all() and (rain.loc[13:24] == 2).all()
    assert rain.sum() == 30  # what the run says fell, no more and no less
    temperature = first[first["field"] == "temperature"].set_index("h")["value"]
    np.testing.assert_allclose(temperature.loc[[0, 3, 18, 24]], [0, 3, 18, 24])  # along a straight line
    assert (first[first["field"] == "wind"]["value"] == 5).all()
    other = fields[(fields["point"] == "46.500_15.500") & (fields["field"] == "temperature")]
    assert other["value"].min() == 100


def daily_runs(series, days=6):
    """Runs named at midnight of each day, ten days long; every value is the day of its run (and 100 at the second point)."""
    start = pd.Timestamp("2026-12-01", tz="UTC")
    hours = list(range(0, 241, 6))
    return pd.concat(
        [
            nwp_run(series, start + d * pd.Timedelta("1D"), hours, lambda v, p, h, d=d: d + 1 + 100 * p)
            for d in range(days)
        ],
        ignore_index=True,
    )


def weather_group(**kw):
    cov = targets.Covariates("nwp", (targets.Field("temperature", ("2t",), "level"),))
    return group(covariates=cov, horizon=48, context=96, **kw)


def placed(series_id, lat, lon):
    return SeriesInfo(series_id, f"s{series_id}", "src", lat=lat, lon=lon)


def test_weather_is_the_run_that_was_out_at_the_issue_time_at_the_nearest_point(monkeypatch):
    nwp = nwp_series(("2t",))
    g = weather_group()
    w = weather.from_rows(g.covariates, H, nwp, daily_runs(nwp))
    obs = pd.concat([instants(1, n=24 * 80), instants(2, n=24 * 80), instants(3, n=24 * 80)])
    series = [placed(1, 46.05, 14.4), placed(2, 46.4, 15.6), SeriesInfo(3, "nowhere", "src")]
    lags = Lag(nwp="9h")

    def ctx(issue, **kw):
        return dataset.build_context(g, series, issue, reader=dataset.frame_reader(obs), lags=lags, weather=w, **kw)

    early, late = ctx("2026-12-03 06:20"), ctx("2026-12-03 09:20")
    # at 06:20 the run of that midnight was not out yet (nine hours): the future is the run of the day before
    assert set(early.future_covariates["temperature"][0]) == {2.0}
    assert set(late.future_covariates["temperature"][0]) == {3.0}
    assert set(late.future_covariates["temperature"][1]) == {103.0}  # the other gauge, the other grid point
    assert np.isnan(late.future_covariates["temperature"][2]).all()  # a series without a place has no weather
    assert late.past_covariates["temperature"].shape == (3, 96) and late.future_covariates["temperature"].shape == (
        3,
        48,
    )
    # the past is each day's own run, never a later one: the step of 1 December 12:00 is from the run of 1 December
    at = list(late.index).index(pd.Timestamp("2026-12-01 12:00", tz="UTC"))
    assert late.past_covariates["temperature"][0, at] == 1.0
    used = late.inputs["covariates"]
    assert (used["label"], used["newest_run"], late.inputs["covariate_runs"]) == (
        "as_issued", "2026-12-03T00:00:00+00:00", ["2026-12-03T00:00:00+00:00"])  # fmt: skip
    assert used["without_point"] == 1 and used["farthest_point_km"] < 20
    # a live run reads what the store holds
    live = dataset.build_context(g, series, "2026-12-03 06:20", reader=dataset.frame_reader(obs), lags=None, weather=w)
    assert set(live.future_covariates["temperature"][0]) == {3.0}

    # the oracle reads the runs that came after and says so
    oracle = ctx("2026-12-03 09:20", oracle=True)
    assert oracle.inputs["covariates"]["label"] == "oracle" and oracle.inputs["covariates"]["cutoff"] is None
    assert set(oracle.future_covariates["temperature"][0]) == {3.0, 4.0, 5.0}
    run.check(oracle.inputs, oracle.issue_time)  # labelled: allowed, though never stored
    p = run.Prediction(models.load("persistence"), None, oracle.inputs, 0.0)
    with pytest.raises(weather.Leak, match="never issued"):
        run.store(None, g, series, oracle.issue_time, p)

    # a deliberate leak: later runs read, and the context not labelled an oracle
    def too_new(fields, cutoff):
        return fields.sort_values("issue_time", kind="stable").drop_duplicates(["field", "point", "e"], keep="last")

    monkeypatch.setattr(weather, "newest", too_new)
    with pytest.raises(weather.Leak):
        ctx("2026-12-03 09:20")
    # ... and one made by some other builder, that only reports what it read
    forged = {**late.inputs, "covariate_runs": ["2026-12-04T00:00:00+00:00"]}
    with pytest.raises(weather.Leak):
        run.check(forged, late.issue_time)


class Weatherman:
    """A stand-in for a model that reads weather: the target as a straight line of one field, fitted on the context."""

    name, version, kind = "weatherman", "1", "test"
    covariates = True

    def predict(self, ctx, horizon, quantiles):
        out = np.full((len(ctx.series), horizon, len(quantiles)), np.nan)
        for i in range(len(ctx.series)):
            x, y, ahead = ctx.past_covariates["temperature"][i], ctx.y[i], ctx.future_covariates["temperature"][i]
            ok = np.isfinite(x) & np.isfinite(y)
            b, a = np.polyfit(x[ok], y[ok], 1)
            spread = np.quantile(y[ok] - (a + b * x[ok]), quantiles)
            out[i] = (a + b * ahead[:horizon])[:, None] + spread[None, :]
        return models.QuantileForecast(
            [s.series_id for s in ctx.series], ctx.future_index[:horizon], list(quantiles), out
        )


def weather_backtest(monkeypatch, *, oracle, label=None):
    """Twelve days of a target that follows the weather, and daily runs that know it less well the further ahead."""
    rng = np.random.default_rng(7)
    start = pd.Timestamp("2026-12-01", tz="UTC")
    hours = pd.date_range(start, periods=24 * 30, freq=H)
    truth = pd.Series(np.cumsum(rng.normal(0, 1, len(hours))), index=hours)
    nwp = nwp_series(("2t",), places=PLACES[:1])
    leads = list(range(0, 241, 6))
    runs_ = []
    for d in range(26):
        issue = start + d * pd.Timedelta("1D")
        error = np.cumsum(rng.normal(0, 1.5, len(leads)))  # zero at the start of the run, wandering off after
        known = truth.reindex([issue + h * H for h in leads]).to_numpy() + error - error[0]
        runs_.append(pd.DataFrame({"series_id": int(nwp["series_id"][0]), "valid_ts": [issue + h * H for h in leads],
                                   "value": known, "issue_time": issue}).dropna())  # fmt: skip
    g = weather_group(models=("seasonal_naive", "weatherman"), min_context=48)
    w = weather.from_rows(g.covariates, H, nwp, pd.concat(runs_, ignore_index=True))
    y = 10 + 3 * truth + rng.normal(0, 0.2, len(truth))
    obs = rows(1, hours, y.to_numpy())
    series = [placed(1, 46.0, 14.5)]
    t = dataclasses.replace(targets.load(), lags={"default": pd.Timedelta("1h"), "nwp": pd.Timedelta("9h")})
    real = models.load
    monkeypatch.setattr(models, "load", lambda name: Weatherman() if name == "weatherman" else real(name))
    seen = score.truth(dataset.frame_reader(obs), series, H, hours[0], hours[-1])
    scored = []
    for at in pd.date_range("2026-12-08 00:20", "2026-12-20 00:20", freq="12h", tz="UTC"):
        predictions = run.predict(
            g, series, at, reader=dataset.frame_reader(obs), lags=t, targets=t, weather=w, oracle=oracle
        )
        issued = pd.concat([run.long_frame(p.model.name, at, p.forecast) for p in predictions], ignore_index=True)
        scored.append(score.cells(issued, seen, H))
    table = score.aggregate(pd.concat(scored, ignore_index=True), "seasonal_naive")
    summary = {"covariates": {"label": label or ("oracle" if oracle else "as_issued")}}
    return backtest.Result("g", summary, pd.DataFrame(), table, score.skill(table))


def test_a_deliberate_leak_shows_in_the_skill_and_must_be_labelled_an_oracle(monkeypatch):
    honest = weather_backtest(monkeypatch, oracle=False)
    oracle = weather_backtest(monkeypatch, oracle=True)
    table = backtest.against_oracle(honest, oracle, ["weatherman"]).set_index("lead_bucket")
    # knowing the weather that came is worth a lot, and more the further ahead
    assert (table.loc[[7, 25], "ratio"] > 1.08).all() and table.loc[25, "ratio"] > table.loc[7, "ratio"]
    assert not table["suspect"].any()
    # the same leak passed off as a forecast: as good as the oracle, which no forecast is
    passed_off = weather_backtest(monkeypatch, oracle=True, label="as_issued")
    caught = backtest.against_oracle(passed_off, oracle, ["weatherman"]).set_index("lead_bucket")
    assert caught.loc[[7, 25], "suspect"].all()
    with pytest.raises(ValueError, match="must be the oracle"):
        backtest.against_oracle(honest, honest, ["weatherman"])
    with pytest.raises(weather.Leak, match="not kept"):
        backtest.keep_scores(None, oracle)


def test_covariates_of_the_targets_file_name_their_source_and_its_lag():
    t = targets.load()
    rivers = t.group("rivers").covariates
    assert rivers.source == "ecmwf_opendata" and t.lag("ecmwf_opendata") >= pd.Timedelta("8h")
    assert {f.name: f.how for f in t.group("air").covariates.fields}["wind"] == "speed"
    doc = {"quantiles": [0.1, 0.5, 0.9], "reference": "seasonal_naive", "groups": {"g": {
        "step": "1h", "horizon": 6, "context": 96, "min_context": 48, "max_stale": 3, "season": 24, "every": "6h",
        "models": ["seasonal_naive"], "select": [{"source": "src"}],
        "covariates": {"source": "nwp", "fields": {"rain": {"variable": "tp", "how": "rate"}}}}}}  # fmt: skip
    with pytest.raises(ValueError, match="publication_lag must name 'nwp'"):
        targets.parse(doc)
    assert targets.parse({**doc, "publication_lag": {"nwp": "9h"}}).group("g").covariates.fields[0].how == "rate"


def test_a_band_is_widened_by_the_factor_a_backtest_gives_and_then_holds_what_it_says():
    from soca_fm.forecast import calibrate
    from soca_fm.models.base import QuantileForecast

    rng = np.random.default_rng(3)
    n = 4000
    y = rng.normal(size=n)
    issue = pd.Timestamp("2026-11-01 00:20", tz="UTC")
    e = issue.floor("1h") + pd.to_timedelta(rng.integers(1, 25, size=n), unit="h")
    # a model whose band is half as wide as it should be: 10 and 90 % of a normal lie 1.28 from the middle
    frames = [
        pd.DataFrame({"model": "m", "series_id": np.arange(n), "issue_time": issue, "e": e, "q": q, "value": v})
        for q, v in ((100, -0.64), (500, 0.0), (900, 0.64))
    ]
    truth = pd.DataFrame({"series_id": np.arange(n), "e": e, "y": y})
    cells = score.cells(pd.concat(frames), truth, H)
    assert 0.4 < cells["in_80"].mean() < 0.55
    by = calibrate.factors(cells)["m"]
    assert set(by) == {1, 7} and all(1.8 < k < 2.2 for k in by.values())
    fc = QuantileForecast(
        [1], pd.date_range(T0 + H, periods=8, freq=H), [0.1, 0.5, 0.9], np.tile([-0.64, 0.0, 0.64], (1, 8, 1))
    )
    wide = calibrate.widen(fc, {1: 2.0}, H)
    np.testing.assert_allclose(wide.values[0, 0], [-1.28, 0.0, 1.28])
    np.testing.assert_allclose(wide.values[0, 7], [-0.64, 0.0, 0.64])  # beyond six hours no factor was given
    assert np.array_equal(calibrate.widen(fc, {1: 2.0}, H, only={2}).values, fc.values)  # of another series
    assert np.array_equal(calibrate.widen(fc, {1: 2.0}, H, only={1}).values, wide.values)
    with pytest.raises(ValueError, match="calibration"):
        targets.parse({"quantiles": [0.1, 0.5, 0.9], "reference": "seasonal_naive", "groups": {"g": {
            "step": "1h", "horizon": 6, "context": 96, "min_context": 48, "max_stale": 3, "season": 24, "every": "6h",
            "models": ["seasonal_naive"], "select": [{"source": "src"}], "calibration": {"seasonal_naive": {2: 1.5}}}}})  # fmt: skip


def test_a_model_that_fails_does_not_take_the_others_with_it_where_that_is_allowed(monkeypatch):
    class Broken:
        name, version, kind = "broken", "1", "tsfm"

        def predict(self, ctx, horizon, quantiles):
            raise RuntimeError("the GPU is busy")

    real = models.load
    monkeypatch.setattr(models, "load", lambda name: Broken() if name == "broken" else real(name))
    g = group(models=("seasonal_naive", "broken"))
    reader = dataset.frame_reader(instants())
    t = dataclasses.replace(targets.load(), quantiles=(0.1, 0.5, 0.9))
    info = [SeriesInfo(1, "a", "src")]
    at = T0 + pd.Timedelta("9D")
    got = run.predict(g, info, at, reader=reader, lags=None, targets=t, spare=["broken"])
    assert [p.model.name for p in got] == ["seasonal_naive"]
    with pytest.raises(RuntimeError, match="busy"):  # a back-test hides nothing
        run.predict(g, info, at, reader=reader, lags=None, targets=t)


def test_every_model_of_the_targets_file_exists_and_the_file_is_sound():
    t = targets.load()
    assert t.reference == "seasonal_naive" and {0.01, 0.1, 0.5, 0.9, 0.99} <= set(t.quantiles)
    for g in t.groups.values():
        for name in g.models:
            assert models.load(name).name == name
        assert g.slot(pd.Timestamp("2026-12-20 21:35", tz="UTC")) <= pd.Timestamp("2026-12-20 21:35", tz="UTC")
        for sel in g.select:
            assert "open_meteo" not in sel["source"]  # non-commercial data: not in a production forecast (D-009)
    # 02:20, 08:20, 14:20, 20:20 UTC: soon after ECMWF's runs are in the store (D-092)
    assert t.group("power").slot(pd.Timestamp("2026-12-20 21:35", tz="UTC")) == pd.Timestamp(
        "2026-12-20 20:20", tz="UTC"
    )
    assert t.group("air").slot(pd.Timestamp("2026-12-20 08:19", tz="UTC")) == pd.Timestamp("2026-12-20 02:20", tz="UTC")
    with pytest.raises(ValueError, match="no such target group"):
        t.group("weather")


def test_tidy_keeps_forecasts_inside_the_valid_range_and_whole():
    fc = models.QuantileForecast(
        [1], pd.date_range(T0, periods=2, freq=H), Q, np.array([[[-2.0, 1.0, 0.5], [np.nan, 1.0, 2.0]]])
    )
    out = run.tidy(fc, [SeriesInfo(1, "a", "src", valid_min=0.0)])
    assert out.values[0, 0].tolist() == [0.0, 0.5, 1.0] and np.isnan(out.values[0, 1]).all()


# ------------------------------------------------------------------ the scores
def forecast_rows(model, series_id, issue, e, q10, q50, q90):
    return pd.DataFrame({"model": model, "series_id": series_id, "issue_time": issue, "e": e,
                         "q": [100, 500, 900], "value": [q10, q50, q90]})  # fmt: skip


def test_scores_by_hand():
    issue = T0 + pd.Timedelta("20min")
    fc = pd.concat([
        forecast_rows("m", 1, issue, T0 + 1 * H, 8, 10, 12),
        forecast_rows("m", 1, issue, T0 + 7 * H, 8, 10, 12),
        forecast_rows("ref", 1, issue, T0 + 1 * H, 4, 6, 8),
        forecast_rows("m", 1, issue, T0 + 2 * H, 0, 1, 2),  # never observed
    ])  # fmt: skip
    seen = pd.DataFrame({"series_id": 1, "e": [T0 + 1 * H, T0 + 7 * H], "y": [11.0, 20.0]})
    cell = score.cells(fc, seen, H)
    assert len(cell) == 3 and sorted(cell["lead_bucket"]) == [1, 1, 7]
    one = cell[(cell["model"] == "m") & (cell["lead_h"] == 1)].iloc[0]
    assert one["abs_err"] == 1 and one["in_80"] == 1
    assert one["pinball"] == pytest.approx((0.1 * 3 + 0.5 * 1 + 0.1 * 1) / 3)
    assert one["crps"] == pytest.approx(2 * (0.25 * 0.3 + 0.4 * 0.5 + 0.25 * 0.1))
    table = score.aggregate(cell, "ref")
    m1 = table[(table["model"] == "m") & (table["lead_bucket"] == 1)].iloc[0]
    assert (m1["n"], m1["n_all"], m1["mae"], m1["mae_ref"]) == (1, 1, 1.0, 5.0)
    assert (m1["y_mean"], m1["y_var"]) == (11.0, 0.0)  # what was measured in the cells compared
    m7 = table[(table["model"] == "m") & (table["lead_bucket"] == 7)].iloc[0]
    assert (m7["n"], m7["n_all"]) == (0, 1) and np.isnan(m7["mae"])  # the reference said nothing there: not compared
    s = score.skill(table).set_index(["model", "lead_bucket"])
    assert s.loc[("m", 1), "skill_mae"] == pytest.approx(0.8) and s.loc[("ref", 1), "skill_mae"] == pytest.approx(0.0)
    assert ("m", 7) not in s.index


def test_skill_is_a_geometric_mean_over_series_so_a_big_river_does_not_decide_it():
    rows_ = []
    for series_id, (mae, ref) in {
        1: (1000.0, 500.0),
        2: (0.5, 1.0),
    }.items():  # twice as bad on one, twice as good on the other
        for model, v in (("m", mae), ("ref", ref)):
            rows_.append({"model": model, "series_id": series_id, "issue_date": dt.date(2026, 11, 1), "lead_bucket": 1,
                          "n": 10, "n_all": 10, "mae": v, "rmse": v, "pinball_avg": v, "crps_approx": v,
                          "coverage_80": 0.8, "mae_ref": ref, "pinball_ref": ref})  # fmt: skip
    s = score.skill(pd.DataFrame(rows_)).set_index("model")
    assert s.loc["m", "skill_mae"] == pytest.approx(0.0) and s.loc["m", "series_in_skill"] == 2


def test_lead_buckets():
    assert score.lead_bucket(np.array([24, 72, 96, 168, 192, 720, 744, 2160])).tolist() == [
        7,
        49,
        73,
        73,
        169,
        169,
        721,
        721,
    ]
    assert set(score.LEAD_LABEL) == set(score.LEAD_BUCKETS)
    assert score.lead_bucket(np.array([1, 6, 7, 24, 25, 48, 49, 72, 73, 168])).tolist() == [
        1,
        1,
        7,
        7,
        25,
        25,
        49,
        49,
        73,
        73,
    ]


def test_issue_times_of_a_backtest():
    times = backtest.issue_times(group(), "2026-11-01", "2026-11-03", "24h")
    assert [str(t) for t in times] == ["2026-11-01 00:20:00+00:00", "2026-11-02 00:20:00+00:00"]


# ------------------------------------------------------------------ with the database
def seed(db, *, live_from="2026-12-01", until="2026-12-10 12:00", history=True):
    """One gauge with a young live series (instants every 30 min) and an older hourly one; one load series
    of quarter-hour means labelled by their start."""
    db.execute(
        "INSERT INTO source (name, title, domain) VALUES ('live', 'Live', 'hydro'), ('pages', 'Pages', 'hydro'), ('grid', 'Grid', 'energy')"
    )
    db.execute(
        "INSERT INTO quantity (code, name_en, unit, valid_min) VALUES ('discharge', 'Discharge', 'm3/s', 0), ('electric_load', 'Load', 'MW', 0)"
    )
    db.execute(
        "INSERT INTO entity_type (code, name_en, geom_kind) VALUES ('t_gauge', 'Gauge', 'point') ON CONFLICT DO NOTHING"
    )
    entity = db.execute(
        "INSERT INTO entity (type, name, geom) VALUES ('t_gauge', 'Gauge', ST_SetSRID(ST_MakePoint(14.5, 46.05), 4326)) RETURNING entity_id"
    ).fetchone()[0]

    def series(key, source, quantity, statistic="instant", period=None, label="instant", entity_id=None):
        return db.execute(
            "INSERT INTO series (key, source_id, quantity_id, entity_id, statistic, period, time_label, access_class) "
            "SELECT %s, s.source_id, q.quantity_id, %s, %s, %s::interval, %s, 'public' FROM source s, quantity q "
            "WHERE s.name = %s AND q.code = %s RETURNING series_id",
            [key, entity_id, statistic, period, label, source, quantity],
        ).fetchone()[0]

    live = series("gauge:live", "live", "discharge", entity_id=entity)
    pages = series("gauge:hourly", "pages", "discharge", period="1 hour", entity_id=entity) if history else None
    load = series("load", "grid", "electric_load", "mean", "15 minutes", "period_start")

    def wave(ts):
        hours = np.asarray((ts - pd.Timestamp("2026-11-01", tz="UTC")) / H, dtype=float)
        return 50 + 10 * np.sin(2 * np.pi * hours / 24) + 0.01 * hours

    obs = []
    ts = pd.date_range(live_from, until, freq="30min", tz="UTC")
    obs += list(zip([live] * len(ts), ts.to_pydatetime(), wave(ts).tolist(), strict=True))
    if history:
        ts = pd.date_range("2026-11-01", live_from, freq="1h", tz="UTC")[:-1]
        obs += list(zip([pages] * len(ts), ts.to_pydatetime(), wave(ts).tolist(), strict=True))
    ts = pd.date_range("2026-11-01", until, freq="15min", tz="UTC")
    obs += list(zip([load] * len(ts), ts.to_pydatetime(), (10 * wave(ts)).tolist(), strict=True))
    from soca_fm.store import db as store_db

    store_db.copy_rows(db, "obs", ["series_id", "ts", "value"], obs)
    db.commit()
    return {"live": live, "pages": pages, "load": load}


def db_group(name="rivers", **kw):
    base = dict(name=name, horizon=12, context=24 * 14, min_context=24 * 7, max_stale=6, every=pd.Timedelta("1h"),
                select=({"source": "live", "quantity": ["discharge"]},), history=("pages",))  # fmt: skip
    return group(**{**base, **kw})


def all_targets(*groups):
    t = targets.load()
    return dataclasses.replace(t, lags={"default": pd.Timedelta("1h")}, groups={g.name: g for g in groups})


def test_resolve_finds_the_series_and_their_history(db):
    ids = seed(db)
    (info,) = targets.resolve(db_group(), db)
    assert (info.series_id, info.source, info.quantity, info.valid_min) == (ids["live"], "live", "discharge", 0.0)
    assert [h.series_id for h in info.history] == [ids["pages"]] and info.lat == pytest.approx(46.05)
    assert targets.resolve(db_group(history=()), db)[0].history == ()
    assert targets.resolve(db_group(select=({"source": "live", "keys": ["nothing"]},)), db) == []
    # the series' own lowest value holds where it is higher than that of the quantity (D-175)
    for own, floor in ((5, 5.0), (-5, 0.0)):
        db.execute(
            "UPDATE series SET meta = jsonb_build_object('valid_min', %s::float8) WHERE series_id = %s",
            [own, ids["live"]],
        )
        assert targets.resolve(db_group(), db)[0].valid_min == floor


def test_of_several_histories_the_one_that_reaches_the_target_is_used(db):
    ids = seed(db)
    again = db.execute(
        "INSERT INTO series (key, source_id, quantity_id, entity_id, statistic, period, time_label, access_class) "
        "SELECT 'gauge:hourly:old', source_id, quantity_id, entity_id, statistic, period, time_label, access_class "
        "FROM series WHERE series_id = %s RETURNING series_id",
        [ids["pages"]],
    ).fetchone()[0]

    def history(**last):
        db.execute("UPDATE series SET first_ts = '2026-12-01' WHERE series_id = %s", [ids["live"]])
        for series_id, ts in ((ids["pages"], last["pages"]), (again, last["again"])):
            db.execute("UPDATE series SET last_ts = %s WHERE series_id = %s", [ts, series_id])
        return [h.series_id for h in targets.resolve(db_group(), db)[0].history]

    assert history(pages="2026-12-05", again="2008-12-31") == [ids["pages"]]
    assert history(pages="2026-12-05", again="2026-12-05") == []  # which of them is the same thing?
    assert history(pages="2009-12-31", again="2008-12-31") == []
    assert history(pages=None, again=None) == []


def test_a_run_is_stored_once_and_as_issued(db):
    ids = seed(db)
    rivers = db_group()
    power = db_group("power", select=({"source": "grid", "keys": ["load"]},), history=())
    t = all_targets(rivers, power)
    now = "2026-12-10 12:25"
    first = run.issue(rivers, t, now=now, conn=db)
    assert first["issue_time"] == "2026-12-10T12:20:00+00:00" and first["forecast"] == 1
    n = len(t.quantiles) * rivers.horizon
    assert {k: v["rows"] for k, v in first["models"].items()} == {"persistence": n, "seasonal_naive": n}
    stored = db.execute(
        "SELECT run_id, series_id, valid_ts, q, value FROM forecast_value ORDER BY 1, 2, 3, 4"
    ).fetchall()
    assert len(stored) == 2 * n and {r[1] for r in stored} == {ids["live"]}
    assert min(r[2] for r in stored) == dt.datetime(2026, 12, 10, 13, tzinfo=dt.UTC)  # instants: the end of the step
    # the context reached back into the hourly pages, and says so
    inputs = db.execute("SELECT inputs FROM forecast_run ORDER BY run_id LIMIT 1").fetchone()[0]["groups"]["rivers"]
    assert inputs["availability"] == "store" and inputs["from_history"][str(ids["live"])] > 0 and inputs["rows"] == n
    assert set(inputs["code"]) <= {"commit", "dirty"} and inputs["left_out"] == []

    # again, and after new data arrived: nothing changes
    db.execute("INSERT INTO obs (series_id, ts, value) VALUES (%s, '2026-12-10 12:10+00', 999)", [ids["live"]])
    again = run.issue(rivers, t, now="2026-12-10 12:40", conn=db)
    assert set(again["models"].values()) == {"issued before"}
    assert (
        db.execute("SELECT run_id, series_id, valid_ts, q, value FROM forecast_value ORDER BY 1, 2, 3, 4").fetchall()
        == stored
    )

    # another group at the same issue time shares the runs; its values lie on its own labels (period start)
    second = run.issue(power, t, "2026-12-10 12:20", now=now, conn=db)
    assert second["models"]["seasonal_naive"]["run_id"] == first["models"]["seasonal_naive"]["run_id"]
    assert db.execute("SELECT count(*) FROM forecast_run").fetchone()[0] == 2
    assert db.execute("SELECT min(valid_ts) FROM forecast_value WHERE series_id = %s", [ids["load"]]).fetchone()[
        0
    ] == dt.datetime(2026, 12, 10, 12, tzinfo=dt.UTC)
    groups = db.execute("SELECT inputs->'groups' FROM forecast_run ORDER BY run_id LIMIT 1").fetchone()[0]
    assert set(groups) == {"rivers", "power"}
    assert db.execute("SELECT name, version, kind FROM model ORDER BY 1").fetchall() == [
        ("persistence", "1", "baseline"),
        ("seasonal_naive", "1", "baseline"),
    ]


def test_a_late_run_knows_only_what_was_published_then_and_a_future_one_is_refused(db):
    ids = seed(db)
    g = db_group()
    t = all_targets(g)
    report = run.issue(g, t, "2026-12-05 06:20", now="2026-12-10 12:25", conn=db)
    inputs = db.execute(
        "SELECT inputs FROM forecast_run WHERE run_id = %s", [report["models"]["persistence"]["run_id"]]
    ).fetchone()[0]
    assert inputs["groups"]["rivers"]["availability"] == "lagged"
    assert inputs["groups"]["rivers"]["stale_steps"] == {str(ids["live"]): 1}  # the lag of an hour
    with pytest.raises(ValueError, match="future"):
        run.issue(g, t, "2026-12-11", now="2026-12-10 12:25", conn=db)


def test_a_series_without_enough_context_is_left_out_for_every_model(db):
    seed(db, live_from="2026-12-08", history=False)
    g = db_group(history=())
    report = run.issue(g, all_targets(g), now="2026-12-10 12:25", conn=db)
    assert report["forecast"] == 0 and db.execute("SELECT count(*) FROM forecast_value").fetchone()[0] == 0
    assert db.execute("SELECT count(*) FROM forecast_run").fetchone()[0] == 2  # issued, and empty: not tried again


def test_stored_forecasts_are_scored_against_what_happened(db):
    ids = seed(db)
    power = db_group("power", select=({"source": "grid", "keys": ["load"]},), history=())
    t = all_targets(power)
    for at in ("2026-12-08 00:20", "2026-12-08 06:20", "2026-12-09 00:20"):
        run.issue(power, t, at, now="2026-12-10 12:25", conn=db)
    table = score.stored(power, t, "2026-12-08", "2026-12-10", db)
    assert set(table["model"]) == {"persistence", "seasonal_naive"} and set(table["lead_bucket"]) == {1, 7}
    naive = table[table["model"] == "seasonal_naive"]
    assert (naive["n"] == naive["n_all"]).all() and naive["n"].sum() == 3 * 12
    assert (naive["mae"] < 3).all()  # a daily wave with a slow drift: the same hour yesterday is close
    np.testing.assert_allclose(naive["mae"], naive["mae_ref"])
    kept = db.execute(
        "SELECT m.name, s.issue_date, s.lead_bucket, s.n, s.mae, s.target_group FROM forecast_score s JOIN model m USING (model_id) ORDER BY 1, 2, 3"
    ).fetchall()
    assert len(kept) == len(table) == 8 and {r[5] for r in kept} == {"power"} and {r[2] for r in kept} == {1, 7}
    score.stored(power, t, "2026-12-08", "2026-12-10", db)  # again: the same rows
    assert db.execute("SELECT count(*) FROM forecast_score").fetchone()[0] == 8
    # scores from before the measured values were kept beside them: filled from the store, once
    exact = dict(db.execute("SELECT lead_bucket, avg(y_var) FROM forecast_score GROUP BY 1").fetchall())
    db.execute("UPDATE forecast_score SET y_mean = NULL, y_var = NULL")
    assert score.measured(power, db) == 8 and score.measured(power, db) == 0
    filled = dict(db.execute("SELECT lead_bucket, avg(y_var) FROM forecast_score GROUP BY 1").fetchall())
    # another stretch of days or group on the same connection
    db.execute("UPDATE forecast_score SET y_mean = NULL, y_var = NULL WHERE lead_bucket = 7")
    assert score.measured(power, db) == 4
    # of all the hours the day's forecasts could reach, not of the compared cells alone: near, not equal
    assert exact[7] / 2 < filled[7] < exact[7] * 2
    worse = score.skill(table).set_index(["model", "lead_bucket"])
    assert worse.loc[("persistence", 7), "skill_mae"] < 0  # persistence against a daily wave
    assert ids["load"] in set(table["series_id"])


def test_the_queue_asks_once_for_each_issue_time_and_a_worker_makes_the_run(db):
    seed(db)
    rivers = db_group()
    off = db_group("air", enabled=False)
    t = all_targets(rivers, off)
    now = "2026-12-10 01:25"  # before two o'clock: no scoring is asked for yet
    assert worker.due(t, db, now) == ["forecast:run:rivers:2026-12-10T01:20Z"]
    assert worker.due(t, db, now) == []  # asked for already
    job = db.execute("SELECT kind, payload, status FROM job WHERE queue = 'forecast'").fetchall()
    assert job == [("run", {"group": "rivers", "issue_time": "2026-12-10T01:20:00+00:00"}, "queued")]

    assert worker.work(db, "w1", t, now) == 1
    done = db.execute("SELECT status, result FROM job WHERE queue = 'forecast'").fetchone()
    assert done[0] == "done" and set(done[1]["models"]) == {"persistence", "seasonal_naive"}
    n = len(t.quantiles) * rivers.horizon
    assert db.execute("SELECT count(*) FROM forecast_value").fetchone()[0] == 2 * n
    assert worker.due(t, db, now) == [] and worker.work(db, "w1", t, now) == 0  # done is done

    # the next hour is another issue time; from two o'clock the day's scoring is asked for too, once
    later = "2026-12-10 02:25"
    assert worker.due(t, db, later) == [
        "forecast:run:rivers:2026-12-10T02:20Z",
        "forecast:score:2026-12-10",
        "forecast:thin:2026-12-10",
    ]
    assert worker.work(db, "w1", t, later) == 3
    scored = db.execute("SELECT result FROM job WHERE queue = 'forecast' AND kind = 'score'").fetchone()[0]
    assert scored["until"].startswith("2026-12-10") and set(scored["rows"]) == {"rivers"}
    assert worker.due(t, db, "2026-12-10 02:50") == []

    # a run made by hand is not asked for again
    run.issue(rivers, t, "2026-12-10 03:20", now="2026-12-10 03:25", conn=db)
    assert worker.due(t, db, "2026-12-10 03:25") == []


def test_an_old_run_keeps_only_the_forecast_at_the_named_lead_times(db):
    ids = seed(db)
    rivers = db_group()  # instants, 12 hourly steps
    power = db_group("power", select=({"source": "grid", "keys": ["load"]},), history=())  # labelled by period start
    keep = targets.Retention(pd.Timedelta("90D"), (0.5,), tuple(pd.Timedelta(h, "h") for h in (1, 3, 6, 12, 24)))
    t = dataclasses.replace(all_targets(rivers, power), retention=keep)
    for g in (rivers, power):
        run.issue(g, t, "2026-12-10 01:20", now="2026-12-10 01:25", conn=db)
        run.issue(g, t, "2026-12-10 02:20", now="2026-12-10 02:25", conn=db)
    whole = db.execute("SELECT count(*) FROM forecast_value").fetchone()[0]
    assert whole == 2 * 2 * 2 * 12 * len(t.quantiles)  # issue times, groups, models, steps, quantiles
    before = dict(db.execute("SELECT (run_id, series_id, valid_ts, q)::text, value FROM forecast_value").fetchall())

    assert retain.thin(db, t, "2027-03-01")["runs"] == 0  # 81 days: still whole
    at = "2027-03-10 02:00"  # the run of 01:20 is 90 days old, that of 02:20 not yet
    would = retain.thin(db, t, at, dry=True)
    assert would["runs"] == 2 and db.execute("SELECT count(*) FROM forecast_value").fetchone()[0] == whole
    done = retain.thin(db, t, at)
    assert (
        done["rows"] == would["rows"] == whole // 2 - 2 * 2 * 4
    )  # of each model and group the 4 leads within 12 h stay
    kept = db.execute(
        "SELECT v.series_id, v.valid_ts, v.q FROM forecast_value v JOIN forecast_run r USING (run_id) "
        "WHERE r.issue_time = '2026-12-10 01:20+00' ORDER BY 1, 2"
    ).fetchall()
    assert {r[2] for r in kept} == {500} and len(kept) == 2 * 2 * 4
    hours = lambda sid: sorted({r[1].hour for r in kept if r[0] == sid})  # noqa: E731
    assert hours(ids["live"]) == [
        2,
        4,
        7,
        13,
    ]  # instants at the end of the step: issued in the hour 01, leads 1, 3, 6, 12
    assert hours(ids["load"]) == [1, 3, 6, 12]  # the same steps, labelled by their start
    after = dict(db.execute("SELECT (run_id, series_id, valid_ts, q)::text, value FROM forecast_value").fetchall())
    assert all(before[k] == v for k, v in after.items())  # what stays is what was issued
    said = db.execute("SELECT inputs->'thinned' FROM forecast_run WHERE issue_time = '2026-12-10 01:20+00'").fetchall()
    assert all(s[0]["quantiles"] == [0.5] for s in said)
    assert retain.thin(db, t, at) == {"runs": 0, "rows": 0, "unknown_groups": [], "dry": False}  # once

    # a thinned run is not scored again: the scores made while it was whole stay
    assert set(score.stored(power, t, "2026-12-10", "2026-12-10", db)["issue_date"].astype(str)) == {"2026-12-10"}
    assert len(db.execute("SELECT DISTINCT scored_at FROM forecast_score").fetchall()) == 1

    # a group that left the file keeps its rows; without a retention nothing is thinned
    gone = retain.thin(db, dataclasses.replace(t, groups={"rivers": rivers}), "2027-03-10 03:00")
    assert gone["unknown_groups"] == ["power"] and gone["runs"] == 2
    left = db.execute(
        "SELECT count(*) FROM forecast_value v JOIN forecast_run r USING (run_id) WHERE r.issue_time = '2026-12-10 02:20+00' AND v.series_id = %s",
        [ids["load"]],
    ).fetchone()[0]
    assert left == 2 * 12 * len(t.quantiles)
    assert retain.thin(db, dataclasses.replace(t, retention=None), "2028-01-01")["runs"] == 0

    # the worker asks for it once a day
    assert "forecast:thin:2027-03-10" in worker.due(t, db, "2027-03-10 02:30")


def test_the_retention_of_the_targets_file():
    keep = targets.load().retention
    assert keep.full == pd.Timedelta("90D") and keep.quantiles == (0.5,)
    assert [x / pd.Timedelta("1h") for x in keep.leads] == [1, 3, 6, 12, 24, 48, 72]


def test_a_job_that_fails_stores_nothing_and_is_tried_again_by_the_queue_alone(db):
    seed(db)
    rivers = db_group(models=("persistence", "no_such_model"))
    t = all_targets(rivers)
    now = "2026-12-10 01:25"
    assert len(worker.due(t, db, now)) == 1
    assert worker.work(db, "w1", t, now) == 0
    status, attempts, error = db.execute("SELECT status, attempts, error FROM job WHERE queue = 'forecast'").fetchone()
    assert (status, attempts) == ("queued", 1) and "no_such_model" in error  # waits for its second attempt
    assert db.execute("SELECT count(*) FROM forecast_value").fetchone()[0] == 0  # persistence was not kept alone
    assert worker.due(t, db, now) == []  # the schedule does not ask a second time
    with pytest.raises(ValueError, match="unknown kind"):
        worker.handle(db, {"kind": "other", "payload": {}}, t)


def test_a_backtest_reads_only_and_scores_like_the_live_path(db, tmp_path):
    seed(db)
    g = db_group()
    t = all_targets(g)
    result = backtest.run_backtest(g, t, "2026-12-01", "2026-12-08", every="12h", conn=db)
    assert db.execute(
        "SELECT (SELECT count(*) FROM forecast_run), (SELECT count(*) FROM forecast_value), (SELECT count(*) FROM model)"
    ).fetchone() == (0, 0, 0)
    s = result.summary
    assert (s["issue_times"], s["series_forecast_min"], s["with_history"], s["publication_lag"]) == (
        14,
        1,
        1,
        {"live": "0 days 01:00:00", "pages": "0 days 01:00:00"},
    )
    assert set(result.skill["model"]) == {"persistence", "seasonal_naive"}
    naive = result.skill[result.skill["model"] == "seasonal_naive"]
    assert naive["skill_mae"].abs().max() < 1e-9 and (naive["n"] == naive["n_all"]).all()
    # no forecast used a value from after its issue time: the newest value a context could hold is older
    assert (result.forecasts["e"] > result.forecasts["issue_time"]).all()
    lean = backtest.run_backtest(g, t, "2026-12-01", "2026-12-08", every="12h", conn=db, keep_forecasts=False)
    assert lean.forecasts.empty
    pd.testing.assert_frame_equal(lean.scores, result.scores)  # scored issue by issue: the same table
    out = backtest.save(result, tmp_path / "bt")
    assert {p.name for p in out.iterdir()} == {
        "forecasts.parquet",
        "scores.parquet",
        "skill.csv",
        "skill.md",
        "summary.json",
    }
    assert "| seasonal_naive | 1-6 h |" in (out / "skill.md").read_text(encoding="utf-8")

    # its scores may be kept, as scores of a back-test; its forecasts never are
    n = backtest.keep_scores(db, result)
    assert n == len(result.scores) and backtest.keep_scores(db, result) == n  # again: the same rows
    kept = db.execute("SELECT origin, count(*) FROM forecast_score GROUP BY 1").fetchall()
    assert kept == [("backtest", n)] and db.execute("SELECT count(*) FROM forecast_value").fetchone()[0] == 0
    assert db.execute("SELECT count(*) FROM model").fetchone()[0] == 2
    # live scores of the same days stand beside them
    run.issue(g, t, "2026-12-07 00:20", now="2026-12-10 12:25", conn=db)
    live = score.stored(g, t, "2026-12-07", "2026-12-07", db)
    both = dict(db.execute("SELECT origin, count(*) FROM forecast_score GROUP BY 1").fetchall())
    assert both == {"backtest": n, "live": len(live)} and len(live) > 0


def test_covariates_are_the_run_that_was_published_not_a_later_one(db):
    seed(db)
    sid = db.execute("SELECT series_id FROM series WHERE key = 'load'").fetchone()[0]
    model = db.execute(
        "INSERT INTO model (name, version, kind) VALUES ('nwp', 'provider', 'nwp') RETURNING model_id"
    ).fetchone()[0]
    for day, value in ((1, 10.0), (2, 20.0), (3, 30.0)):
        run_id = db.execute("INSERT INTO forecast_run (model_id, issue_time) VALUES (%s, %s) RETURNING run_id",
                            [model, dt.datetime(2026, 12, day, tzinfo=dt.UTC)]).fetchone()[0]  # fmt: skip
        for h in range(1, 97):
            db.execute("INSERT INTO forecast_value (run_id, series_id, valid_ts, q, value) VALUES (%s, %s, %s, -1, %s)",
                       [run_id, sid, dt.datetime(2026, 12, day, tzinfo=dt.UTC) + dt.timedelta(hours=h), value])  # fmt: skip
    seven = pd.Timedelta("7h")
    hi = "2026-12-03 00:00"
    # 2 December 06:20: the run of midnight exists but was not published yet (seven hours)
    early = dataset.as_issued([sid], "2026-12-02 06:20", hi, available_after=seven, conn=db)
    assert set(early["value"]) == {10.0} and early["issue_time"].max() == pd.Timestamp("2026-12-01", tz="UTC")
    late = dataset.as_issued([sid], "2026-12-02 07:20", hi, available_after=seven, conn=db)
    assert set(late["value"]) == {20.0} and late["valid_ts"].min() > pd.Timestamp("2026-12-02 07:20", tz="UTC")
    assert (late["issue_time"] + seven <= pd.Timestamp("2026-12-02 07:20", tz="UTC")).all()  # never a run from after
    assert dataset.as_issued([sid], "2026-11-30", hi, available_after=seven, conn=db).empty


def test_weather_from_the_store_goes_into_runs_as_issued_and_into_backtests_with_its_label(db, monkeypatch):
    seed(db)
    db.execute("INSERT INTO source (name, title, domain) VALUES ('nwp', 'NWP', 'nwp')")
    ids = [
        db.execute(
            "INSERT INTO series (key, source_id, variable, statistic, time_label, access_class, kind) "
            "SELECT %s, source_id, '2t', 'instant', 'instant', 'public', 'forecast' FROM source WHERE name = 'nwp' RETURNING series_id",
            [f"nwp:{lat:.2f}_{lon:.2f}:2t"],
        ).fetchone()[0]
        for lat, lon in PLACES
    ]
    model = db.execute(
        "INSERT INTO model (name, version, kind) VALUES ('nwp:test', 'provider', 'nwp') RETURNING model_id"
    ).fetchone()[0]
    values = []
    for day in range(1, 12):
        issue = dt.datetime(2026, 12, day, tzinfo=dt.UTC)
        run_id = db.execute("INSERT INTO forecast_run (model_id, issue_time) VALUES (%s, %s) RETURNING run_id",
                            [model, issue]).fetchone()[0]  # fmt: skip
        # every 6 hours for three days, then once a day, as the provider's runs are
        values += [
            (run_id, sid, issue + dt.timedelta(hours=h), -1, float(day))
            for sid in ids
            for h in [*range(0, 73, 6), 96, 120, 144]
        ]
    from soca_fm.store import db as store_db

    store_db.copy_rows(db, "forecast_value", ["run_id", "series_id", "valid_ts", "q", "value"], values)
    db.commit()
    cov = targets.Covariates("nwp", (targets.Field("temperature", ("2t",), "level"),))
    # 80 hours ahead: past the run's six-hourly part, where a step lies between values a day apart
    g = db_group(covariates=cov, models=("persistence", "seasonal_naive", "weatherman"), horizon=80)
    real = models.load
    monkeypatch.setattr(models, "load", lambda name: Weatherman() if name == "weatherman" else real(name))
    t = dataclasses.replace(all_targets(g), lags={"default": pd.Timedelta("1h"), "nwp": pd.Timedelta("9h")})
    found = weather.series_of(cov, db)
    assert sorted(found["point"]) == ["46.000_14.500", "46.500_15.500"] and set(found["series_id"]) == set(ids)

    # live: stored with what was read; the runs named after the issue time are not there to be read
    report = run.issue(g, t, "2026-12-10 12:20", now="2026-12-10 12:25", conn=db)
    used = db.execute(
        "SELECT inputs->'groups'->'rivers'->'covariates' FROM forecast_run WHERE run_id = %s",
        [report["models"]["persistence"]["run_id"]],
    ).fetchone()[0]
    assert (used["label"], used["newest_run"], used["source"]) == ("as_issued", "2026-12-10T00:00:00+00:00", "nwp")
    assert used["missing_ahead"] == {"temperature": 0.0} and used["farthest_point_km"] < 10

    honest = backtest.run_backtest(g, t, "2026-12-05", "2026-12-08", every="12h", conn=db)
    oracle = backtest.run_backtest(g, t, "2026-12-05", "2026-12-08", every="12h", conn=db, oracle=True)
    assert honest.summary["covariates"] == {
        "source": "nwp", "label": "as_issued", "fields": ["temperature"], "publication_lag": "0 days 09:00:00"}  # fmt: skip
    assert oracle.summary["covariates"]["label"] == "oracle"
    assert "**Oracle:**" in backtest.markdown(oracle) and "Oracle" not in backtest.markdown(honest)
    with pytest.raises(weather.Leak):
        backtest.keep_scores(db, oracle)
    assert backtest.keep_scores(db, honest) == len(honest.scores)
    # models that read no weather are not given any: nothing is fetched for them
    plain = backtest.run_backtest(g, t, "2026-12-05", "2026-12-06", every="12h", conn=db, models=["seasonal_naive"])
    assert plain.summary["covariates"] is None
    with pytest.raises(ValueError, match="nothing to be an oracle of"):
        backtest.run_backtest(db_group(), t, "2026-12-05", "2026-12-08", every="12h", conn=db, oracle=True)
