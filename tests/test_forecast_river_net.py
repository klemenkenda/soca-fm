"""The net for floods and its mixture with Chronos-2 (forecast/river_net.py, models/river_mix.py; D-104)."""

import dataclasses

import numpy as np
import pandas as pd
import pytest

from soca_fm.forecast import river_net, river_net_fit, runoff, targets
from soca_fm.models import river_mix
from soca_fm.models.base import CATCHMENT, Context, SeriesInfo

T0 = pd.Timestamp("2026-12-10 08:20", tz="UTC")
H = pd.Timedelta("1h")
Q = [0.1, 0.5, 0.9]


def state(gauges=2, days=60, seed=0):
    r = np.random.default_rng(seed)
    y, sim, rain = (r.exponential(1, (gauges, days)) for _ in range(3))
    above, basin = river_net.upstream(y, np.ones(gauges), [str(i) for i in range(gauges)], {"1": ["0"]})
    return river_net.State(y, sim, above, basin, 10 * rain, r.normal(8, 4, (gauges, days)), r.exponential(20, (gauges, days)))  # fmt: skip


def cut(s, a, b):
    return river_net.State(*(getattr(s, f.name)[:, a:b] for f in dataclasses.fields(s)))


# ------------------------------------------------------------------ what the net is given
def test_the_inputs_of_a_day_know_nothing_of_the_days_after_it():
    s = state()
    other = cut(s, 0, 60)
    for f in dataclasses.fields(other):
        a = getattr(other, f.name).copy()
        a[:, 40:] = 99.0
        setattr(other, f.name, a)
    assert np.array_equal(river_net.features(s)[:, :40], river_net.features(other)[:, :40])


def test_four_weeks_give_the_same_inputs_as_thirty_years():
    s = state()  # the fit sees every day of the archive, a forecast the context of 28 days
    assert np.allclose(
        river_net.features(s)[:, -1], river_net.features(cut(s, 60 - river_net.DAYS, 60))[:, -1], atol=1e-5
    )


def test_upstream_is_the_next_gauge_and_the_basin_is_every_gauge_above():
    y = np.array([[1.0], [4.0], [2.0], [7.0]])
    above, basin = river_net.upstream(y, np.array([1.0, 1, 2, 5]), list("abcd"), {"b": ["a"], "c": ["b"], "d": ["x"]})
    assert above[:, 0].tolist() == [1, 1, 4, 7]  # itself where nothing is above, or nothing that is known
    assert basin[2, 0].tolist() == [2.5, 4, 2.5]


def test_a_gap_is_held_for_five_days_and_then_simulated():
    y = np.array([[3.0] + [np.nan] * 8])
    assert river_net.filled(y, np.full((1, 9), 0.5))[0].tolist() == [3.0] * 6 + [0.5] * 3


# ------------------------------------------------------------------ the fit
@pytest.fixture(scope="module")
def fitted():
    """A river that rises by a fifth of the rain (cm) of the coming day; nothing above 40 mm in the years it learns from."""
    pytest.importorskip("torch")
    r = np.random.default_rng(3)
    n = 20000
    s = state(1, n)
    s.rain = r.uniform(0, 40, (1, n))
    s.y = 1 + np.concatenate([[[0.0]], s.rain[:, 1:]], 1) / 20
    s.above, s.basin = s.y, np.stack([s.y] * 3, -1)
    s.sim = np.ones((1, n))
    x, d, last, gauge = river_net_fit.examples(s, s.y, np.arange(n) >= river_net.DAYS)
    with pytest.MonkeyPatch.context() as m:
        m.setattr(river_net_fit, "BATCH", 128)  # few examples: smaller steps, more of them
        scale, members = river_net_fit.train(x, d, last, gauge, Q, 1, seeds=1)
    empty = np.full((1, len(river_net_fit.FLOWS)), np.nan)
    return s, x, river_net.Net(["1000"], np.ones(1), Q, scale, members, empty, river_net_fit.FLOWS, "t")


def test_the_net_goes_beyond_the_highest_flow_it_was_fitted_on(fitted):
    s, _, net = fitted
    x = river_net.features(s)[:, -1]
    now = cut(s, s.y.shape[1] - 28, s.y.shape[1])

    def day(mm):
        rain = np.zeros((1, 28, 3))
        rain[..., 0] = mm
        coming = river_net.ahead(now, np.ones((1, 28, 3)), rain, np.full((1, 28, 3), 8.0))[:, -1]
        return net.forecast(x, coming, s.y[:, -1], np.array([0]))[0, 0, 1]

    assert day(30) == pytest.approx(2.5, abs=0.5)
    assert day(120) > 1.3 * s.y.max()  # three times the rain it ever saw


def test_an_example_is_a_day_whose_three_days_after_were_measured():
    s = state(1, 50)
    y = s.y.copy()
    y[0, 45:] = np.nan
    x, d, last, gauge = river_net_fit.examples(s, y, np.arange(50) >= 30)
    assert len(x) == 12 and set(gauge.tolist()) == {0}  # days 30 to 41
    assert d[0].tolist() == pytest.approx((y[0, 31:34] - y[0, 30]).tolist()) and last[0] == y[0, 30]


def test_the_file_gives_back_what_was_saved(fitted, tmp_path):
    s, x, net = fitted
    river_net.save(tmp_path / "n.npz", net)
    again = river_net.load(tmp_path / "n.npz")
    n = river_net.features(s).shape[-1]
    args = (x[:50, :n], x[:50, n:], np.ones(50), np.zeros(50, int))
    assert np.allclose(net.forecast(*args), again.forecast(*args), atol=0.02)


def test_a_rating_curve_never_falls_and_goes_on_above_its_top():
    flow = np.repeat(river_net_fit.FLOWS[:12], 5)
    level = 100 + 50 * np.sqrt(flow)
    level[0:5] = 400.0  # a day with the gauge out of order
    curve = river_net_fit.rating(flow, level)
    assert (np.diff(curve[:12]) >= 0).all() and np.isnan(curve[12:]).all()
    curve = river_net_fit.rating(flow[5:], level[5:])
    net = river_net.Net(["1"], np.ones(1), Q, np.ones(1), [], curve[None], river_net_fit.FLOWS, "t")
    assert net.level(0, np.array([1.0]))[0] == pytest.approx(150)
    assert net.level(0, np.array([20.0]))[0] > curve[11]


# ------------------------------------------------------------------ the mixture
class Told:
    """A net that says the same for every gauge."""

    version = "told"
    quantiles = Q

    def __init__(self, days):
        self.days, self.row, self.mean = np.array(days, float), {"2000": 0}, np.array([10.0])

    def forecast(self, x, coming, last, rows):
        assert np.isfinite(x).all() and np.isfinite(coming[river_mix.CHECK]).all()
        out = np.repeat(np.repeat(last[:, None, None], 3, 1), len(Q), 2)  # right on every day behind
        out[river_mix.CHECK :: river_mix.CHECK + 1] = self.days[None, :, None]
        return out

    def level(self, row, flow):
        return 100 * np.asarray(flow)


def context(gap=1):
    index = pd.date_range(end=T0.floor(H), periods=672, freq=H)
    future = pd.date_range(index[-1] + H, periods=72, freq=H)
    series = [SeriesInfo(1, "arso:hydro:surface:2000:q:live", "arso_live", "discharge"),
              SeriesInfo(2, "arso:hydro:surface:2000:l:live", "arso_live", "water_level"),
              SeriesInfo(3, "arso:hydro:surface:9999:q:live", "arso_live", "discharge")]  # fmt: skip
    y = np.full((3, 672), 10.0)
    if gap:
        y[:, -gap:] = np.nan
    names = ("runoff", "upstream", *CATCHMENT)
    past = {k: np.ones((3, 672)) for k in names}
    coming = {k: np.ones((3, 72)) for k in names if k != "upstream"}
    return Context("rivers", T0, H, series, index, y, future, past_covariates=past, future_covariates=coming)


def test_the_mean_of_a_day_comes_its_share_of_the_way_to_that_of_the_net():
    base = np.full((3, 72, 3), 10.0)  # the mean flow of the gauge
    out, used = river_mix.RiverMix(weights=(0.5,) * 3, net=Told([1, 3, 3])).mix(context(), base, Q)
    assert used["net_flow"] == 1 and used["net_level"] == 1
    assert out[0, 0, 1] == pytest.approx(10) and out[0, 48:, 1].mean() == pytest.approx(20)  # halfway from 10 to 30
    assert (np.diff(out[0, :, 1]) >= -1e-9).all()
    assert out[1, 60, 1] == pytest.approx(10 + 100)  # half of the 200 cm its rating curve gives the rise
    assert np.array_equal(out[2], base[2])  # a gauge the net does not know


def test_what_the_net_always_misses_by_is_taken_off_and_a_flood_it_missed_is_not():
    r = np.random.default_rng(0)
    y = 1 + 0.01 * r.normal(size=(2, 14))
    y[1, 6:8] = 9.0
    said = np.full((2, 14, 3, 3), 1.25)  # a quarter of the mean flow too much, every day
    out = river_mix.RiverMix.habit(said, y, Q)
    assert out == pytest.approx(np.full((2, 3), -0.25), abs=0.02)
    said = 1.0 + 0.3 * r.normal(size=(1, 14, 3, 1)) + np.zeros((1, 14, 3, 3))  # now too much, now too little
    assert (river_mix.RiverMix.habit(said, np.ones((1, 14)), Q) == 0).all()


def test_no_weight_no_change_and_no_flow_below_nothing():
    base = np.full((3, 72, 3), 10.0)
    out, _ = river_mix.RiverMix(weights=(0, 0, 0), net=Told([5, 5, 5])).mix(context(), base, Q)
    assert np.array_equal(out, base)
    out, _ = river_mix.RiverMix(weights=(2, 2, 2), net=Told([0, 0, 0])).mix(context(), base, Q)
    assert out[0].min() == 0


def test_only_the_series_whose_catchment_was_run_are_moved():
    ctx = context()
    ctx.future_covariates["runoff"][:] = np.nan
    base = np.full((3, 72, 3), 10.0)
    out, used = river_mix.RiverMix(net=Told([5, 5, 5])).mix(ctx, base, Q)
    assert used["net_flow"] == 0 and np.array_equal(out, base)


def test_a_day_is_a_mean_of_what_is_known_of_it():
    x = np.r_[np.full(24, 1.0), np.full(13, 2.0), np.full(11, np.nan)]
    assert river_mix.days(x, 12).tolist() == [1.0, 2.0]
    assert np.isnan(river_mix.days(np.r_[x[:-13], np.full(13, np.nan)], 12)[1])


def test_the_file_of_the_net_is_sound():
    net = river_net.net()
    assert net.codes == runoff.gauges().codes and net.version.startswith(runoff.gauges().version)
    assert net.quantiles == list(targets.load().quantiles) and (net.mean > 0).all()
    assert np.isfinite(net.scale).all() and all(np.isfinite(v).all() for m in net.members for v in m.values())
    s = state(len(net.codes), river_net.DAYS)
    coming = river_net.ahead(s, *(np.repeat(a[..., None], 3, 2) for a in (s.sim, s.rain, s.temp)))
    out = net.forecast(river_net.features(s)[:, -1], coming[:, -1], s.y[:, -1], np.arange(len(net.codes)))
    assert out.shape == (len(net.codes), 3, len(net.quantiles)) and np.isfinite(out).all() and (out >= 0).all()
