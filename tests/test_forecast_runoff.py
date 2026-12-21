"""The simulated flow of a catchment and the gauges upstream as inputs of a river forecast (forecast/runoff.py)."""

import dataclasses

import numpy as np
import pandas as pd
import pytest

from soca_fm import models
from soca_fm.forecast import _hbv, run, runoff, runoff_fit, targets, weather
from soca_fm.models import chronos2, chronos2_runoff
from soca_fm.models.base import Context, SeriesInfo

T0 = pd.Timestamp("2026-12-10 08:20", tz="UTC")
H = pd.Timedelta("1h")


def params(**kw):
    mid = _hbv.scaled(np, np.full((1, len(_hbv.BOUNDS)), 0.5))
    p = {k: np.array([float(kw.get(k, mid[k][0]))]) for k in _hbv.BOUNDS}
    return {**p, "tiers": _hbv.tiers(np, p["spread"])}


def simulate(p, rain, temp, state=None):
    n = len(rain)
    evap = np.zeros((1, n))
    return _hbv.simulate(np, p, np.array([rain], float), np.array([temp], float), evap, state)


# ------------------------------------------------------------------ the model of a catchment
def test_water_is_neither_made_nor_lost():
    p = params(wetter=1.0)
    rng = np.random.default_rng(1)
    rain, temp = rng.exponential(3, 800) * (rng.random(800) < 0.3), 5 + 8 * np.sin(np.arange(800) / 90)
    flow, end, _ = simulate(p, rain, temp)
    held = end["snow"].mean(-1) + sum(end[k] for k in ("soil", "fast", "slow", "r1", "r2"))
    start = 0.6 * p["field"] + 10
    assert flow.sum() + held[0] - start[0] == pytest.approx(rain.sum())
    assert (flow >= 0).all()


def test_snow_lies_while_it_is_cold_and_comes_down_the_river_when_it_thaws():
    p = params(warmer=0, spread=1, wetter=1)
    cold, thaw = np.full(80, -10.0), np.full(80, 8.0)
    rain = np.r_[np.full(80, 2.0), np.zeros(80)]
    flow, _, snow = simulate(p, rain, np.r_[cold, thaw])
    assert snow[0, 79] == pytest.approx(160, rel=0.01) and snow[0, -1] < 1
    dry, _, _ = simulate(p, np.zeros(160), np.r_[cold, thaw])
    assert np.allclose(flow[0, :80], dry[0, :80], atol=0.01)  # nothing of it reaches the river while it freezes
    assert flow[0, 80:].max() > 5 * dry[0, 80:].max()


def test_a_simulation_in_two_parts_is_the_same_as_in_one():
    p = params()
    rng = np.random.default_rng(2)
    rain, temp = rng.exponential(2, 60), rng.normal(2, 5, 60)
    whole, _, _ = simulate(p, rain, temp)
    a, state, _ = simulate(p, rain[:25], temp[:25])
    b, _, _ = simulate(p, rain[25:], temp[25:], state)
    assert np.allclose(np.hstack([a, b]), whole)


# ------------------------------------------------------------------ the catchment
def test_a_catchment_is_every_stream_above_the_gauge_and_the_gauges_next_above_it():
    # 1 -> 2 -> 3 -> 4 is the river, 5 joins it at the start of 3; 6 is another valley
    edges = pd.DataFrame(
        [(1, 10, 11, 100.0), (2, 11, 12, 100.0), (3, 12, 13, 100.0), (4, 13, 14, 100.0), (5, 20, 12, 50.0), (6, 30, 31, 9.0)],
        columns=["edge_id", "src_node", "dst_node", "length_m"],
    ).assign(lat=46.0, lon=14.5)  # fmt: skip
    placed = {100: (1, 0.5), 200: (2, 0.5), 300: (5, 0.5), 400: (4, 0.5), 401: (4, 0.2), 600: (6, 0.5)}
    streams, above = runoff_fit.catchments(edges, placed)
    assert streams[400][:, 2].sum() == 450 and streams[600][:, 2].sum() == 9
    assert above[100] == [] and above[200] == [100]
    assert above[400] == [401] and sorted(above[401]) == [200, 300]  # 100 is above 200 and so not next


def test_weather_points_count_by_the_streams_near_them():
    w = runoff_fit.shares(np.array([[46.0, 14.0, 900.0], [46.5, 15.0, 100.0]]), np.array([46.0, 46.5, 46.0, 46.5, 45.0]), np.array([14.0, 15.0, 15.0, 14.0, 13.0]))  # fmt: skip
    assert w.sum() == pytest.approx(1) and w.argmax() == 0 and w[4] < 0.01


# ------------------------------------------------------------------ the inputs
def small(above=None):
    one = {k: float(v[0]) for k, v in params().items() if k != "tiers"}
    row = {"params": one, "scale": 10.0, "rain": 1.0, "temp": 0.0, "points": {"46_14.5": 0.75, "46.25_14.5": 0.25}}
    return runoff.parse({"version": "t", "gauges": {"1000": {**row, "above": []}, "2000": {**row, "above": ["1000"]}}})


def info(i, code, quantity="discharge"):
    return SeriesInfo(i, f"arso:hydro:surface:{code}:x:live", "arso_live", quantity)


def ecmwf(days, storm=None):
    """Daily runs from 00 UTC, dry and mild; from the run ``storm`` on, 60 mm on the second day of each."""
    series = pd.DataFrame(
        [(i, f"ecmwf:{la}_14.5:{v}", v) for i, (la, v) in enumerate([(46.0, "tp"), (46.25, "tp"), (46.0, "2t"), (46.25, "2t")])],
        columns=["series_id", "key", "variable"],
    )  # fmt: skip
    out = []
    for name in days:
        for h in range(0, 109, 6):
            wet = storm is not None and name >= storm
            fallen = 0.060 * min(max((h - 24) / 24, 0), 1) if wet else 0.0
            out += [(name, name + h * H, i, fallen if i < 2 else 280.0) for i in range(4)]
    return pd.DataFrame(out, columns=["issue_time", "valid_ts", "series_id", "value"]), series


@pytest.fixture
def quick(monkeypatch):
    monkeypatch.setattr(runoff, "SPIN", pd.Timedelta("20D"))


def inputs(r, *, cutoff, series=None, y=None):
    index = pd.date_range(end=T0.floor(H), periods=100, freq=H)
    future = pd.date_range(index[-1] + H, periods=72, freq=H)
    series = series or [info(1, "2000"), info(2, "9999")]
    y = np.full((len(series), 100), 5.0) if y is None else y
    return runoff.on_grid(r, series, y, index, future, issue=T0, cutoff=cutoff)


def test_rain_that_is_forecast_raises_the_flow_ahead_and_only_from_runs_that_were_out(quick):
    today = T0.floor("D")
    rows, series = ecmwf(pd.date_range(today - pd.Timedelta("30D"), today + pd.Timedelta("2D"), freq="D"), storm=today)
    r = runoff.of_runs(small(), rows, series)
    past, ahead, used = inputs(r, cutoff=T0 - 8 * H)  # the run of today is out: its storm is tomorrow
    assert used["newest_run"] == today.isoformat() and used["label"] == "as_issued"
    assert ahead["runoff"][0].max() > 3 * past["runoff"][0, -1]
    assert np.isnan(ahead["runoff"][1]).all() and used["with_runoff"] == 1  # a gauge that was not fitted
    _, before, used = inputs(r, cutoff=T0 - 9 * H)  # not out yet: yesterday's run knows no storm
    assert used["newest_run"] == (today - pd.Timedelta("1D")).isoformat()
    assert before["runoff"][0].max() <= 1.01 * past["runoff"][0].max()
    _, _, used = inputs(r, cutoff=None)
    assert used["label"] == "oracle" and used["newest_run"] == (today + pd.Timedelta("2D")).isoformat()


def test_a_run_from_after_the_issue_time_is_a_leak(quick):
    today = T0.floor("D")
    rows, series = ecmwf(pd.date_range(today - pd.Timedelta("30D"), today + pd.Timedelta("2D"), freq="D"))
    r = runoff.of_runs(small(), rows, series)
    with pytest.raises(weather.Leak):
        inputs(r, cutoff=T0 + pd.Timedelta("1D"))
    said = {"label": "as_issued", "cutoff": T0.isoformat(), "newest_run": (T0 + H).isoformat()}
    with pytest.raises(weather.Leak):
        run.check({"runoff": said}, T0)
    run.check({"runoff": {**said, "newest_run": T0.isoformat()}}, T0)
    run.check({"runoff": {**said, "label": "oracle"}}, T0)


def test_when_ecmwf_falls_silent_there_is_no_simulated_flow(quick):
    today = T0.floor("D")
    rows, series = ecmwf(pd.date_range(today - pd.Timedelta("30D"), today - pd.Timedelta("6D"), freq="D"))
    with pytest.raises(ValueError, match="no ECMWF runs"):
        inputs(runoff.of_runs(small(), rows, series), cutoff=T0)


def test_the_catchments_are_run_from_the_first_run_there_is_and_not_from_a_drought_before_it(quick):
    today = T0.floor("D")
    rows, series = ecmwf(pd.date_range(today - pd.Timedelta("10D"), today, freq="D"))
    _, _, used = inputs(runoff.of_runs(small(), rows, series), cutoff=T0)  # SPIN asks for more than there is
    assert used["steps_without_run"] == 0
    rows, series = ecmwf([today])  # nothing for the context itself
    with pytest.raises(ValueError, match="no ECMWF runs"):
        inputs(runoff.of_runs(small(), rows, series), cutoff=T0)


def test_runs_on_another_grid_are_left_out():
    rows, series = ecmwf([T0.floor("D")])
    series["key"] = series["key"].str.replace("46.0_", "46.4_")  # three quarters of the catchment are gone
    assert runoff.of_runs(small(), rows, series).runs == []


def test_upstream_is_the_discharge_next_above_against_its_mean():
    y = np.stack([np.r_[np.full(50, 1.0), np.full(50, 3.0)], np.full(100, 7.0), np.full(100, 9.0)])
    series = [info(1, "1000"), info(2, "2000"), info(3, "2000", "water_level")]
    out = runoff.upstream(small(), series, y)
    assert np.isnan(out[0]).all()  # nothing above it
    assert np.allclose(out[1], y[0] / 2) and np.allclose(out[2], y[0] / 2)


# ------------------------------------------------------------------ the forecast
def test_the_model_is_the_mean_of_three_that_are_given_more_and_more(monkeypatch):
    import contextlib
    import sys
    import types

    class Tensor:
        def __init__(self, a):
            self.a = a

        def float(self):
            return self

        cpu = float

        def numpy(self):
            return self.a

    given = []

    class Pipe:
        def predict_quantiles(self, items, prediction_length, quantile_levels, batch_size):
            kinds = [sorted(i["past_covariates"]) if isinstance(i, dict) else [] for i in items]
            assert len({str(k) for k in kinds}) == 1  # one call, one set of inputs
            for i in items:
                if isinstance(i, dict):
                    assert list(i["future_covariates"]) == ["runoff"]
                    assert all(len(v) == len(i["target"]) for v in i["past_covariates"].values())
                    assert all(np.isfinite(v).all() for v in i["past_covariates"].values())
            given.extend(kinds)
            level = float(len(kinds[0]))
            return [Tensor(np.full((1, prediction_length, len(quantile_levels)), level)) for _ in items], None

    torch = types.SimpleNamespace(cuda=types.SimpleNamespace(is_available=lambda: False), inference_mode=contextlib.nullcontext,
                                  autocast=lambda *a, **k: contextlib.nullcontext(), float16="float16")  # fmt: skip
    monkeypatch.setitem(sys.modules, "torch", torch)
    monkeypatch.setattr(chronos2, "_pipeline", lambda weights, device: Pipe())
    index = pd.date_range(end=T0.floor(H), periods=100, freq=H)
    future = pd.date_range(index[-1] + H, periods=6, freq=H)
    full, none = np.ones(100), np.full(100, np.nan)
    ctx = Context("rivers", T0, H, [info(1, "2000"), info(2, "1000"), info(3, "9999")], index, np.ones((3, 100)), future,
                  past_covariates={"rain": np.ones((3, 100)), "runoff": np.stack([full, full, none]), "upstream": np.stack([full, none, none])},
                  future_covariates={"rain": np.ones((3, 6)), "runoff": np.stack([full[:6], full[:6], none[:6]])})  # fmt: skip
    model = models.load("chronos2_runoff")
    out = model.predict(ctx, 6, [0.1, 0.5, 0.9]).values[:, 0, 1]
    assert out == pytest.approx([(0 + 1 + 2) / 3, (0 + 1 + 1) / 3, 0])
    assert "rain" not in {k for g in given for k in g}
    assert model.stats["with_covariates"] == 2 and model.stats["with_past_only"] == 1
    bare = dataclasses.replace(ctx, past_covariates={}, future_covariates={})
    with pytest.raises(ValueError, match="simulated flow"):
        chronos2_runoff.make().predict(bare, 6, [0.5])


def test_the_file_of_the_gauges_is_sound():
    g = runoff.gauges()
    assert len(g.codes) > 100 and np.allclose(g.weights.sum(axis=1), 1, atol=0.05)
    for name, (lo, hi, _log) in _hbv.BOUNDS.items():
        assert (g.params[name] >= lo * 0.999 - 1e-6).all() or lo < 0
        assert (g.params[name] <= hi * 1.001).all()
    assert (g.scale > 0).all() and ((g.rain > 0.5) & (g.rain < 2)).all() and (np.abs(g.temp) < 6).all()
    rivers = targets.load().group("rivers")
    assert rivers.runoff and "chronos2_runoff" in rivers.models and rivers.shown == "river_mix"
