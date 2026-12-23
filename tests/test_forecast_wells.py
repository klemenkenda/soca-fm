"""Groundwater of the next seven days: the inputs, the three models and their run (plan 13, D-121)."""

from __future__ import annotations

import datetime as dt

import numpy as np
import pandas as pd
import pytest
from test_forecast import group

from soca_fm import models
from soca_fm.forecast import dataset, run, targets, wells
from soca_fm.models.base import Context, SeriesInfo

N = 4
END = pd.Timestamp("2025-12-31")
TODAY = pd.Timestamp("2026-07-01", tz="UTC")
NF_LEVEL = len(wells.LAGS) + 1 + len(wells.NEAR) + 2
NF_NET = NF_LEVEL + 24 + 3 + 28 + 4 + 7 * 28 + 14 + 1
RNG = np.random.default_rng(5)


def weights() -> dict[str, np.ndarray]:
    r = lambda *s: RNG.normal(0, 0.05, s).astype("float32")  # noqa: E731
    w = {
        "codes": np.array(["85064", "85065", "0010", "0020"]), "version": np.array("test"), "end": np.array("2025-12-31"),
        "old": np.array([True, True, True, False]), "aq": np.array(["a", "a", "b", "b"]),
        "lat": np.array([46.0, 46.1, 46.4, 45.9]), "lon": np.array([14.5, 14.6, 15.6, 15.2]),
        "sd5": np.full(N, 0.2), "clim": np.full(N, 280.0), "sdl": np.full(N, 0.5), "ground": np.array([290, np.nan, 300, 300.0]),
        "k": np.ones(N), "mos": np.array([[1.0, 0.0]] * 4), "bt": np.zeros((N, 4)), "cr": np.full((366, N), 3.0),
        "ct": np.full((366, N), 10.0), "sn": np.zeros(N), "so": np.full((N, 3), 30.0), "F": np.zeros((N, 4, 7)),
        "mu": np.zeros(NF_NET), "sd": np.ones(NF_NET),
        "miss": np.full((N, 7), 0.05), "edges": np.tile([1.0, 2.0, 3.0], (7, 1)), "quantiles": np.array([0.1, 0.5, 0.9]),
        "spread": np.tile(np.array([-1.0, 0.0, 1.0]) * np.arange(1, 5)[:, None], (7, 1, 1)),
    }  # fmt: skip
    mlp = {"e.weight": (N, 24), "g.weight": (NF_NET, 24), "g.bias": (NF_NET,), "lin.weight": (7, NF_NET), "lin.bias": (7,),
           "own.weight": (N, NF_NET * 7), "f.0.weight": (8, NF_NET + 24), "f.0.bias": (8,), "f.3.weight": (8, 8),
           "f.3.bias": (8,), "f.6.weight": (7, 8), "f.6.bias": (7,), "o.weight": (N, 7)}  # fmt: skip
    lstm = {"e.weight": (N, 16), "o.weight": (1, 6), "o.bias": (1,), "skip.weight": (7, 10), "skip.bias": (7,)}
    for layer, size in (("a", 13), ("b", 6)):
        lstm |= {f"{layer}.weight_ih_l0": (24, size + 16), f"{layer}.weight_hh_l0": (24, 6),
                 f"{layer}.bias_ih_l0": (24,), f"{layer}.bias_hh_l0": (24,)}  # fmt: skip
    w |= {f"mlp.0.{k}": r(*s) for k, s in mlp.items()} | {f"lstm.0.{k}": r(*s) for k, s in lstm.items()}
    shape = (len(wells.TREES), N, 2)
    w |= {"tree.split": np.zeros((*shape, 2), "uint8"), "tree.thr": np.full((*shape, 2), np.inf, "float32"),
          "tree.left": np.full((*shape, 2), -1, "int8"), "tree.right": np.full((*shape, 2), -1, "int8"),
          "tree.leaf": np.zeros((*shape, 3), "float32")}  # fmt: skip
    # the first tree of every well: input 0 (change since yesterday) <= 0 -> leaf 0, else split 1 on input 0 at 1
    w["tree.thr"][:, :, 0] = [0.0, 1.0]
    w["tree.right"][:, :, 0] = [1, -3]
    w["tree.left"][:, :, 0] = [-1, -2]
    w["tree.leaf"][:, :, 0] = [-1.0, 2.0, 5.0]
    return w


@pytest.fixture
def net() -> wells.Net:
    w = weights()
    return wells.Net(w, [str(c) for c in w["codes"]], "test")


def store(newest: pd.Timestamp = TODAY, stations: int = 20) -> wells.Store:
    days = pd.date_range(pd.Timestamp("2026-01-01", tz="UTC"), TODAY - wells.DAY, freq="D")
    ids = np.arange(stations)
    places = pd.DataFrame({"series_id": ids, "lat": 45.5 + ids * 0.06, "lon": 13.6 + ids * 0.13, "live": False})
    rain = pd.DataFrame({"series_id": np.repeat(ids, len(days)), "day": np.tile(days, stations), "mm": 4.0})
    where = [(la, lo) for la in (45.5, 46.0, 46.5) for lo in (13.5, 14.5, 15.5, 16.5)]
    grid = pd.DataFrame([(100 * j + i, v, la, lo) for j, v in enumerate(("tp", "2t")) for i, (la, lo) in enumerate(where)],
                        columns=["series_id", "variable", "lat", "lon"])  # fmt: skip
    runs = {}
    for name in pd.date_range(pd.Timestamp("2025-12-31", tz="UTC"), newest, freq="D"):
        hours = np.arange(0, 121, 12)
        table = np.concatenate(
            [np.repeat(hours[:, None] / 24 * 0.006, 12, 1), np.full((len(hours), 12), 285.15)], axis=1
        )
        runs[name] = pd.DataFrame(table, index=name + pd.to_timedelta(hours, "h"), columns=grid["series_id"])
    return wells.Store(places, rain, grid, runs)


def test_weather_behind_is_measured_and_ahead_is_issued(net):
    f = wells.forcing(net, store(), TODAY + pd.Timedelta("500min"))
    assert f.last == TODAY - wells.DAY and np.allclose(f.rain, 4) and np.allclose(f.temp, 12)
    assert np.allclose(f.rain_ahead[:, :4], 6) and np.allclose(f.rain_ahead[:, 4:], 3)  # then the mean of the season
    assert np.allclose(f.temp_ahead[:, :4], 12) and np.allclose(f.temp_ahead[:, 4:], 10)
    assert f.info["days_ahead_issued"] == 4 and f.info["days_without_stations"] == 0 and len(f.ground) == wells.LENGTH
    assert f.info["newest_run"] == TODAY.isoformat()


def test_too_few_stations_and_a_late_run(net):
    f = wells.forcing(net, store(TODAY - wells.DAY, stations=8), TODAY + pd.Timedelta("500min"))
    assert np.allclose(f.rain, 6) and f.info["days_without_stations"] == f.rain.shape[1]  # ECMWF's own first day
    assert np.allclose(f.rain_ahead[:, :4], 6) and f.info["newest_run"] == (TODAY - wells.DAY).isoformat()


def test_a_run_from_after_the_cutoff_is_not_read(net):
    f = wells.forcing(net, store(), TODAY + pd.Timedelta("500min"), cutoff=TODAY - pd.Timedelta("1h"))
    assert f.info["newest_run"] == (TODAY - wells.DAY).isoformat()
    with pytest.raises(ValueError, match="too late"):
        wells.forcing(net, store(), pd.Timestamp("2026-03-01 08:20", tz="UTC"))


def test_a_station_in_both_records_counts_once(net):
    s = store()
    twin = s.places.assign(series_id=s.places["series_id"] + 50, live=True)
    both = pd.concat([s.rain, s.rain.assign(series_id=s.rain["series_id"] + 50, mm=99.0)], ignore_index=True)
    s = wells.Store(pd.concat([s.places, twin], ignore_index=True), both, s.grid, s.runs)
    rain, count = wells.station_rain(net, s, pd.date_range("2026-06-29", periods=2, tz="UTC"))
    assert np.allclose(rain, 4) and list(count) == [20, 20]


def test_the_balance_keeps_its_water():
    g = wells.Ground(np.zeros(1), np.array([[40.0, 100.0, 200.0]]), np.zeros((1, 4, 7)))
    wet = g.after(np.array([20.0]), np.array([15.0]), np.zeros(1))
    assert np.allclose(wet.soil, wells.SOIL) and np.allclose(
        wet.memory[0, :, 0], 20, atol=0.01
    )  # full soils: all goes down
    cold = g.after(np.array([20.0]), np.array([-8.0]), np.zeros(1))
    assert cold.snow[0] > 19.9 and np.allclose(cold.memory[0, 1:], 0, atol=0.01) and cold.memory[0, 0, 0] == 20


def test_trees_walk_to_their_leaf(net):
    f = wells.forcing(net, store(), TODAY)
    level = np.full((N, 42), -5.0)
    level[1, -1] += 0.1  # half a unit since yesterday
    level[2, -1] += 0.4  # two units
    got = net.parts(level, f)["trees"] / 0.2
    assert np.allclose(got[0], -1) and np.allclose(got[1], 2) and np.allclose(got[2], 5)  # days 4 and 6 lie between


def test_lstm_is_that_of_torch():
    torch = pytest.importorskip("torch")
    layer = torch.nn.LSTM(5, 7, batch_first=True)
    x = torch.randn(3, 11, 5)
    want, (h, c) = layer(x)
    w = {f"a.{k}": v.detach().numpy() for k, v in layer.state_dict().items()}
    got, h2, c2 = wells._lstm(w, "a", x.numpy(), np.zeros((3, 7)), np.zeros((3, 7)))
    assert np.allclose(got, want.detach().numpy(), atol=1e-5)
    assert np.allclose(h2, h[0].detach().numpy(), atol=1e-5) and np.allclose(c2, c[0].detach().numpy(), atol=1e-5)


def test_a_level_from_long_ago_changes_nothing(net):
    f = wells.forcing(net, store(), TODAY)
    level = np.cumsum(RNG.normal(0, 0.02, (N, 42)), axis=1) - 5
    other = level.copy()
    other[:, :8] += 0.5
    assert np.allclose(net.forecast(level, f), net.forecast(other, f))


def series(code: str, i: int) -> SeriesInfo:
    return SeriesInfo(i, f"arso:hydro:ground:{code}:gw_level_rel_surface_cm:hourly", "arso_hydro", statistic="mean",
                      period=dt.timedelta(hours=1))  # fmt: skip


def test_the_model_answers_in_cm_from_the_last_level(net):
    f = wells.forcing(net, store(), TODAY)
    y = np.full((4, 42), -500.0)
    y[1] = -900.0
    y[1, -1] = np.nan  # the last day is not in: held
    index = pd.date_range(end=TODAY, periods=42, freq="D")
    ctx = Context("groundwater", TODAY, wells.DAY, [series("85064", 1), series("85065", 2), series("0020", 3), series("x", 4)],
                  index, y, pd.date_range(TODAY + wells.DAY, periods=7, freq="D"), wells=(net, f))  # fmt: skip
    model = models.load("groundwater_mix")
    v = model.predict(ctx, 7, [0.1, 0.5, 0.9]).values
    assert np.isfinite(v[:2]).all() and np.isnan(v[2:]).all()  # too short a record in the archive; not known at all
    assert (np.abs(v[0, :, 1] + 500) < 100).all() and (np.abs(v[1, :, 1] + 900) < 100).all()
    assert (np.diff(v[:2], axis=2) > 0).all() and model.stats["wells"] == 2
    ctx.wells = None
    with pytest.raises(ValueError, match="weather"):
        model.predict(ctx, 7, [0.5])


def test_the_group_as_written():
    g = targets.load().group("groundwater")
    assert g.enabled and g.wells and g.means and g.horizon == wells.AHEAD and g.shown == "groundwater_mix"
    assert g.select[0]["variable"] == "gw_level_rel_surface_cm"  # the older name of the same readings is history only
    assert g.context > wells.HELD + max(wells.LAGS)
    assert g.slot(pd.Timestamp("2026-12-22 09:00", tz="UTC")) == pd.Timestamp("2026-12-22 08:20", tz="UTC")


def test_the_pages_are_asked_before_the_forecast():
    from soca_fm.ingest import arso_hydro

    at = lambda s: dt.datetime.fromisoformat(f"2026-12-22T{s}:00+00:00")  # noqa: E731
    assert [arso_hydro._within("06:40-08:10", at(s)) for s in ("06:39", "06:40", "08:09", "08:10")] == [
        False,
        True,
        True,
        False,
    ]


# ------------------------------------------------------------------ the first hours of a day
def hourly(until, start="2026-11-20"):
    ts = pd.date_range(f"{start} 01:00", until, freq="1h", tz="UTC")
    return ts, np.where(ts > pd.Timestamp("2026-12-22", tz="UTC"), 7.0, 5.0)


def context_of(first_readings, *untils, start="2026-11-20", **kw):
    g = group(step=pd.Timedelta("1D"), horizon=7, context=42, min_context=25, max_stale=1, season=1, means=True,
              first_readings=first_readings, **kw)  # fmt: skip
    series = [
        SeriesInfo(i, f"w{i}", "arso_hydro", "groundwater", statistic="mean", period="1h") for i in range(len(untils))
    ]
    rows = pd.concat([pd.DataFrame({"series_id": i, "ts": ts, "value": v}) for i, u in enumerate(untils)
                      for ts, v in [hourly(u, start)]], ignore_index=True)  # fmt: skip
    ctx = dataset.build_context(g, series, "2026-12-23 08:20", reader=dataset.frame_reader(rows), lags=None)
    return ctx, dataset.usable(ctx, g)


def test_a_day_of_which_only_the_first_hours_are_out_is_a_start_and_is_marked():
    ends = ("2026-12-22 23:00", "2026-12-22 05:00", "2026-12-22 04:00")
    ctx, _ = context_of(0, *ends)
    assert np.isnan(ctx.y[1:, -1]).all() and "part_of_step" not in ctx.inputs  # as for every other group
    ctx, ok = context_of(5, *ends)
    assert ctx.y[:2, -1] == pytest.approx([7, 7]) and np.isnan(ctx.y[2, -1])  # four readings are too few
    assert ctx.inputs["part_of_step"] == {"1": 5}
    assert list(ctx.inputs["stale_steps"].values()) == [0, 0, 1] and ok.all()
    assert np.isnan(context_of(5, "2026-12-21 05:00")[0].y[0, -2])  # only the newest day


def test_such_a_day_does_not_count_as_a_whole_one():
    _, ok = context_of(5, "2026-12-22 23:00", "2026-12-22 05:00", start="2026-11-28")
    assert list(ok) == [True, False]  # 25 whole days, and 24 and a part


def test_the_wells_are_the_group_that_starts_so():
    t = targets.load()
    assert [g.name for g in t.groups.values() if g.first_readings] == ["groundwater"]


def test_only_the_band_of_a_well_that_starts_from_a_part_of_a_day_is_widened():
    ends = ("2026-12-22 23:00", "2026-12-22 05:00")
    series = [SeriesInfo(i, f"w{i}", "arso_hydro", "groundwater", statistic="mean", period="1h") for i in range(2)]
    ts = [hourly(u, "2026-08-20") for u in ends]  # long enough for persistence to have a band on every day
    rows = pd.concat([pd.DataFrame({"series_id": i, "ts": t, "value": v + 0.01 * np.arange(len(t)) ** 0.5})
                      for i, (t, v) in enumerate(ts)], ignore_index=True)  # fmt: skip
    t = targets.load()

    def said(**kw):
        g = group(step=pd.Timedelta("1D"), horizon=7, context=120, min_context=25, max_stale=1, season=1, means=True,
                  first_readings=5, models=("persistence", "seasonal_naive"), **kw)  # fmt: skip
        reader = dataset.frame_reader(rows)
        return run.predict(g, series, "2026-12-23 08:20", reader=reader, lags=None, targets=t, only=["persistence"])[0]

    plain, wide = said(), said(calibration_part={"persistence": {7: 1.5, 73: 1.2}})
    a, b, mid = plain.forecast.values, wide.forecast.values, list(t.quantiles).index(0.5)
    np.testing.assert_allclose(a[0], b[0])  # the well with a whole day keeps its band
    np.testing.assert_allclose(b[1, :, mid], a[1, :, mid])  # and no median moves
    by = (b[1, :, -1] - b[1, :, mid]) / (a[1, :, -1] - a[1, :, mid])
    assert by == pytest.approx([1.5, 1, 1, 1.2, 1.2, 1.2, 1.2])
    assert wide.inputs["calibration_part"] == {"7": 1.5, "73": 1.2} and "calibration_part" not in plain.inputs
