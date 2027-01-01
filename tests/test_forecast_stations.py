"""The rain of ARSO's stations for the catchments, and models on trial (station_rain.py, trial.py; D-173)."""

import dataclasses

import numpy as np
import pandas as pd
import pytest
from test_forecast import all_targets, db_group, seed
from test_forecast_river_net import Q, Told, context
from test_forecast_runoff import ecmwf, info, small

from soca_fm import models
from soca_fm.forecast import river_net, run, runoff, serve, station_rain, targets, trial
from soca_fm.models import river_mix_stations
from soca_fm.models.base import STATIONS, QuantileForecast

T0 = pd.Timestamp("2026-12-10 08:20", tz="UTC")
STEP = pd.Timedelta("6h")


def rows(mm):
    """{series: [mm of the steps that end at 06, 12, 18 UTC]}"""
    ends = pd.date_range("2026-12-01 06:00", periods=3, freq=STEP, tz="UTC")
    return pd.DataFrame(
        [(s, e, v) for s, vs in mm.items() for e, v in zip(ends, vs, strict=True) if v is not None],
        columns=["series_id", "step_end", "mm"],
    )


def places(*these):
    return pd.DataFrame(these, columns=["series_id", "lat", "lon", "live"])


# ------------------------------------------------------------------ over the catchment
def test_a_place_in_both_records_counts_once_and_a_station_that_is_not_live_does_not(monkeypatch):
    monkeypatch.setattr(station_rain, "LEAST", 1)
    where = places((1, 46.0, 14.5, True), (2, 46.002, 14.5, False), (3, 46.0, 14.51, False), (4, 46.3, 14.5, True))
    got = station_rain.at_points([(46.0, 14.5)], where, rows({1: [9, 9, None], 2: [3, None, None], 3: [50, 50, 50]}))
    assert got.points[0, 0] == pytest.approx(3) and got.points[0, 1] == pytest.approx(50)  # 3 is 0.8 km away
    assert got.stations.tolist() == [1, 1, 1]
    far = where.assign(lon=[14.5, 14.5, 14.6, 14.5])  # now it is another place, and not live
    got = station_rain.at_points([(46.0, 14.5)], far, rows({1: [9, 9, None], 2: [3, None, None], 3: [50, 50, 50]}))
    assert got.points[0, :2] == pytest.approx([3, 9]) and np.isnan(got.points[0, 2])


def test_the_nearest_stations_that_have_the_step_count_by_their_distance(monkeypatch):
    monkeypatch.setattr(station_rain, "LEAST", 2)
    monkeypatch.setattr(station_rain, "NEAREST", 2)
    where = places((1, 46.0, 14.5, True), (2, 46.1, 14.5, True), (3, 46.2, 14.5, True))
    got = station_rain.at_points([(46.0, 14.5)], where, rows({1: [10, None, 10], 2: [0, 4, None], 3: [99, 8, None]}))
    assert 9.8 < got.points[0, 0] < 10  # the third station is not asked
    assert 4 < got.points[0, 1] < 6 and np.isnan(got.points[0, 2])  # one station is too few
    ends = got.ends.union(got.ends + pd.Timedelta("1D"))
    over = got.over(np.array([[2.0]]), ends, pd.Timestamp("2026-12-01 06:20", tz="UTC"))
    assert np.isfinite(over[0]).tolist() == [True] + [False] * 5  # nothing of what was measured later


def test_every_gauge_has_its_ratio():
    ratio = station_rain.ratios()
    assert set(ratio) == set(runoff.gauges().codes) and all(0.7 < v < 1.6 for v in ratio.values())


def test_the_net_is_of_the_gauges_of_the_one_in_use_and_reads_the_same_inputs():
    new, now = river_mix_stations.make().fitted(), river_net.net()
    assert new.codes == now.codes and new.quantiles == now.quantiles and new.scale.shape == now.scale.shape
    assert np.allclose(new.mean, now.mean) and new.version != now.version


# ------------------------------------------------------------------ the inputs
def test_measured_rain_is_behind_the_issue_time_and_ecmwf_ahead(monkeypatch):
    monkeypatch.setattr(runoff, "SPIN", pd.Timedelta("20D"))
    monkeypatch.setattr(station_rain, "ratios", lambda: {"2000": 2.0})
    today = T0.floor("D")
    r = runoff.of_runs(small(), *ecmwf(pd.date_range(today - pd.Timedelta("30D"), today, freq="D"), storm=today))
    ends = pd.date_range(today - pd.Timedelta("25D"), today + pd.Timedelta("2D"), freq=STEP)
    fell = np.where(
        ends > today - pd.Timedelta("1D"), 24.0, 0.0
    )  # 24 mm a step since yesterday, and on after the issue
    index = pd.date_range(end=T0.floor("1h"), periods=100, freq="1h")
    future = pd.date_range(index[-1] + pd.Timedelta("1h"), periods=72, freq="1h")
    args = ([info(1, "2000")], np.full((1, 100), 5.0), index, future)
    plain, ahead, _ = runoff.on_grid(r, *args, issue=T0, cutoff=T0)
    assert not set(STATIONS) & set(plain)
    r.stations = station_rain.StationRain(ends, np.repeat(fell[None], 2, 0), np.full(len(ends), 99))
    past, coming, used = runoff.on_grid(r, *args, issue=T0, cutoff=T0)
    for k in plain:
        assert np.array_equal(plain[k], past[k], equal_nan=True)  # the models in use are given what they were
    assert used["stations"]["newest_measured"] == (today + STEP).isoformat()
    rain = past["catchment_rain_stations"][0]
    assert rain[-4] == pytest.approx(4) and rain[-1] == 0  # 24 mm in six hours; since 06 UTC only ECMWF, which is dry
    assert np.allclose(coming["catchment_rain_stations"], 2 * ahead["catchment_rain"])  # in the stations' scale
    assert past["runoff_stations"][0, -1] > 1.5 * past["runoff"][0, -1]
    _, _, used = runoff.on_grid(r, *args, issue=T0, cutoff=T0, measured=T0 - pd.Timedelta("3h"))
    assert used["stations"]["newest_measured"] == today.isoformat()  # not yet published


def test_the_mixture_reads_the_inputs_of_the_stations_and_says_when_there_are_none():
    model = river_mix_stations.RiverMixStations(weights=(0.5,) * 3, net=Told([1, 3, 3]))
    base = np.full((3, 72, 3), 10.0)
    with pytest.raises(ValueError, match="runoff_stations"):
        model.mix(context(), base, Q)
    ctx = context()
    for x in (ctx.past_covariates, ctx.future_covariates):
        x.update({k: x[k.removesuffix("_stations")] for k in STATIONS})
        x["runoff"] = np.full_like(x["runoff"], np.nan)  # not read
    out, used = model.mix(ctx, base, Q)
    assert used["net_flow"] == 1 and out[0, 48:, 1].mean() == pytest.approx(20)


# ------------------------------------------------------------------ the store
def station(db, key, lat):
    entity = db.execute(
        "INSERT INTO entity (type, name, geom) VALUES ('t_gauge', %s, ST_SetSRID(ST_MakePoint(14.5, %s), 4326)) RETURNING entity_id",
        [key, lat],
    ).fetchone()[0]
    return db.execute(
        "INSERT INTO series (key, source_id, entity_id, statistic, time_label, access_class) "
        "SELECT %s, source_id, %s, 'instant', 'instant', 'public' FROM source WHERE name = 'live' RETURNING series_id",
        [key, entity],
    ).fetchone()[0]


def test_half_hours_and_the_running_total_give_the_same_steps(db, monkeypatch):
    monkeypatch.setattr(station_rain, "LEAST", 1)
    seed(db)
    old, live = station(db, "arso:meteo:halfhourly:1:padavine", 46.0), station(db, "arso:obs:X:tp_12h_acc", 46.5)
    ts = pd.date_range("2026-12-02 18:30", "2026-12-04 06:00", freq="30min", tz="UTC")
    mm = np.arange(len(ts)) % 5 * 0.5
    run_ = (ts - pd.Timedelta("1s") - pd.Timedelta("6h")).floor("12h")  # since 06 or 18 UTC
    total = pd.Series(mm).groupby(run_).cumsum()
    with db.cursor() as cur:
        cur.executemany("INSERT INTO obs (series_id, ts, value) VALUES (%s, %s, %s)",
                        [(s, t, float(v)) for s, x in ((old, mm), (live, total)) for t, v in zip(ts, x, strict=True)])  # fmt: skip
    first, last = pd.Timestamp("2026-12-02 18:00", tz="UTC"), pd.Timestamp("2026-12-04 08:20", tz="UTC")
    got = station_rain.loaded([(46.5, 14.5)], db, first, last)
    want = pd.Series(mm).groupby((ts - pd.Timedelta("1s")).floor("6h") + STEP).sum()
    assert list(got.ends) == list(want.index)
    assert np.allclose(got.points[0], want.to_numpy(), atol=2.1)  # the first reading of all has none before it
    assert np.allclose(got.points[0, 1:], want.to_numpy()[1:])
    # a poll that was missed loses nothing of a running total: the next one holds its rain
    db.execute("DELETE FROM obs WHERE series_id = %s AND ts IN ('2026-12-03 08:30+00', '2026-12-03 09:00+00', '2026-12-03 10:30+00')", [live])
    db.execute("DELETE FROM obs WHERE series_id = %s", [old])
    again = station_rain.loaded([(46.5, 14.5)], db, first, last)
    assert np.allclose(again.points[0, 1:], want.to_numpy()[1:])

    # read every ten minutes, an hour and a half of readings is not a whole step
    db.execute("DELETE FROM obs WHERE series_id = %s AND ts > '2026-12-03 12:00+00' AND ts <= '2026-12-03 18:00+00'", [live])
    few = pd.date_range("2026-12-03 12:10", "2026-12-03 13:30", freq="10min", tz="UTC")
    with db.cursor() as cur:
        cur.executemany("INSERT INTO obs (series_id, ts, value) VALUES (%s, %s, 1)", [(live, t) for t in few])
    assert pd.Timestamp("2026-12-03 18:00", tz="UTC") not in station_rain.loaded([(46.5, 14.5)], db, first, last).ends


# ------------------------------------------------------------------ on trial
class OneMore:
    """A model on trial: what the other one said, and one more."""

    name, version, kind, on, base = "one_more", "1", "baseline", "seasonal_naive", None

    def predict(self, ctx, horizon, quantiles):
        said = self.base.predict(ctx, horizon, quantiles)
        return QuantileForecast(said.series_ids, said.index, quantiles, said.values + 1)


@pytest.fixture
def on_trial(db, monkeypatch):
    ids = seed(db)
    real = models.load
    monkeypatch.setattr(models, "load", lambda name, **kw: OneMore() if name == "one_more" else real(name, **kw))
    monkeypatch.setattr(trial.runoff_inputs, "from_store", lambda *a, **k: runoff.Runoff(None, []))
    monkeypatch.setattr(run.dataset.runoff_inputs, "on_grid", lambda *a, **k: ({}, {}, {}))
    monkeypatch.setattr(run, "check", lambda *a: None)
    g = dataclasses.replace(db_group(), every=pd.Timedelta("6h"), trial=("one_more",))
    return ids, g, all_targets(g)


def test_a_model_on_trial_runs_after_the_scheduled_run_from_what_that_one_stored(db, on_trial):
    ids, g, t = on_trial
    now = "2026-12-10 12:25"
    assert all(v.startswith("waits") for v in trial.issue(t, now, db)["done"].values())
    first = run.issue(g, t, now=now, conn=db)
    assert set(first["models"]) == {"persistence", "seasonal_naive"}  # the schedule does not make it
    report = trial.issue(t, now, db)
    assert report["failed"] == 0 and sum("values" in v for v in report["done"].values()) == 1
    more = db.execute(
        "SELECT count(*), min(a.value - b.value), max(a.value - b.value) FROM forecast_value a JOIN forecast_run ra USING (run_id) "
        "JOIN model ma USING (model_id) JOIN forecast_value b USING (series_id, valid_ts, q) JOIN forecast_run rb ON rb.run_id = b.run_id "
        "JOIN model mb ON mb.model_id = rb.model_id WHERE ma.name = 'one_more' AND mb.name = 'seasonal_naive'"
    ).fetchone()
    assert more[0] == len(t.quantiles) * g.horizon and more[1:] == pytest.approx((1, 1))
    said = db.execute(
        "SELECT inputs->'groups'->'rivers' FROM forecast_run JOIN model USING (model_id) WHERE name = 'one_more'"
    ).fetchone()[0]
    assert said["trial"] is True and said["on"] == "seasonal_naive"
    assert not any("one_more" in k and "values" in v for k, v in trial.issue(t, now, db)["done"].items())  # once


def test_a_model_on_trial_that_fails_is_told_and_leaves_nothing(db, on_trial, monkeypatch):
    _, g, t = on_trial
    run.issue(g, t, now="2026-12-10 12:25", conn=db)
    monkeypatch.setattr(OneMore, "predict", lambda *a: 1 / 0)
    assert trial.issue(t, "2026-12-10 12:25", db)["failed"] == 1
    assert db.execute("SELECT count(*) FROM model WHERE name = 'one_more'").fetchone()[0] == 0


def test_nothing_is_said_of_a_model_on_trial(db, on_trial):
    ids, g, t = on_trial
    run.issue(g, t, now="2026-12-10 12:25", conn=db)
    trial.issue(t, "2026-12-10 12:25", db)
    body = serve.of_series(db, ids["live"], "one_more", t)
    assert body["forecast"] is None and body["evaluation"] == [] and "one_more" not in body["models"]
    assert serve.of_series(db, ids["live"], None, t)["forecast"] is not None


def test_the_rivers_have_one_on_trial_and_it_is_in_no_list():
    rivers = targets.load().group("rivers")
    assert rivers.trial == ("river_mix_stations",) and not set(rivers.trial) & set(rivers.models)
    doc = {"quantiles": [0.1, 0.5, 0.9], "reference": "persistence", "groups": {"g": {
        "step": "1h", "horizon": 3, "context": 48, "min_context": 24, "max_stale": 6, "season": 24, "every": "6h",
        "models": ["persistence"], "trial": "persistence", "select": [{"source": "x"}]}}}  # fmt: skip
    with pytest.raises(ValueError, match="on trial"):
        targets.parse(doc)
