"""The API of forecasts (plan 13, part G): one model's newest run for a series, and its evaluation."""

from __future__ import annotations

import json
import datetime as dt

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("psycopg")
pytest.importorskip("yaml")

from fastapi.testclient import TestClient  # noqa: E402
from test_api import V1, app, insider, ok, twin  # noqa: E402, F401  (fixtures)

from soca_fm.api import models  # noqa: E402
from soca_fm.api.errors import Problem  # noqa: E402
from soca_fm.api.routers import forecasts as routes  # noqa: E402
from soca_fm.auth import Access  # noqa: E402
from soca_fm.forecast import serve, targets  # noqa: E402
from soca_fm.store import db as store_db  # noqa: E402
from soca_fm.store.queries import forecasts as by_group  # noqa: E402

PM10 = 13  # eea_aq:S1:pm10, public
INTERNAL = 25  # a smart meter

DOC = {
    "quantiles": [0.1, 0.5, 0.9],
    "reference": "seasonal_naive",
    "groups": {
        "air": {
            "enabled": True, "step": "1h", "horizon": 3, "context": 48, "min_context": 24, "max_stale": 6, "season": 24,
            "every": "6h", "models": ["persistence", "seasonal_naive"], "shown": "persistence",
            "select": [{"source": "eea_aq", "keys": ["eea_aq:S1:pm10"]}],
        }
    },
}  # fmt: skip


@pytest.fixture
def forecasts(twin, monkeypatch):  # noqa: F811
    """Two runs of two models for one public series, scores of a back-test and of live runs."""
    t = targets.parse(DOC)
    monkeypatch.setattr(serve, "load", lambda: t)
    monkeypatch.setattr(serve, "_groups", (0.0, {}))
    with twin.connect() as conn:
        ids = {}
        for name in ("persistence", "seasonal_naive"):
            ids[name] = conn.execute(
                "INSERT INTO model (name, version, kind) VALUES (%s, '1', 'baseline') RETURNING model_id", [name]
            ).fetchone()[0]
        for name, level in (("persistence", 20.0), ("seasonal_naive", 30.0)):
            for issue, add in (("2026-12-16T00:20Z", 0.0), ("2026-12-16T06:20Z", 1.0)):
                run = conn.execute(
                    'INSERT INTO forecast_run (model_id, issue_time, inputs) VALUES (%s, %s, \'{"groups": {"air": {}}}\') '
                    "RETURNING run_id",
                    [ids[name], issue],
                ).fetchone()[0]
                for h in (1, 2, 3):
                    for q, d in ((100, -5.0), (500, 0.0), (900, 5.0)):
                        conn.execute(
                            "INSERT INTO forecast_value (run_id, series_id, valid_ts, q, value) VALUES "
                            "(%s, %s, %s::timestamptz + make_interval(hours => %s), %s, %s)",
                            [run, PM10, issue[:14] + "00Z", h, q, level + add + d],
                        )
        rows = [
            # origin, model, day, bucket, n, mae, mae_ref, coverage
            ("backtest", "persistence", "2026-11-01", 1, 10, 2.0, 4.0, 0.8),
            ("backtest", "persistence", "2026-11-02", 1, 30, 4.0, 4.0, 0.6),
            ("backtest", "persistence", "2026-11-01", 7, 20, 6.0, 3.0, 0.7),
            ("live", "persistence", "2026-12-15", 1, 6, 1.0, 2.0, 1.0),
            ("backtest", "seasonal_naive", "2026-11-01", 1, 10, 4.0, 4.0, 0.9),
        ]
        for origin, name, day, bucket, n, mae, ref, cover in rows:
            conn.execute(
                "INSERT INTO forecast_score (model_id, series_id, issue_date, lead_bucket, origin, target_group, n, n_all, "
                "mae, mae_ref, coverage_80, rmse, y_mean, y_var) VALUES (%s, %s, %s, %s, %s, 'air', %s, %s, %s, %s, %s, %s, %s, %s)",
                [
                    ids[name],
                    PM10,
                    day,
                    bucket,
                    origin,
                    n,
                    n,
                    mae,
                    ref,
                    cover,
                    1.5 * mae,
                    20.0 if n < 30 else 28.0,
                    64.0,
                ],
            )
    return ids


def test_a_series_shows_the_newest_run_of_one_model_and_its_evaluation(app, forecasts):  # noqa: F811
    anybody = TestClient(app)
    body = ok(anybody.get(V1 + f"/series/{PM10}/forecast"), models.SeriesForecast)
    assert (body["group"], body["model"], body["reference"]) == ("air", "persistence", "seasonal_naive")
    assert body["models"] == ["persistence", "seasonal_naive"]
    run = body["forecast"]
    assert run["issue_time"].startswith("2026-12-16T06:20") and run["kind"] == "baseline"  # the newer of the two
    assert [(v["p10"], v["p50"], v["p90"]) for v in run["values"]] == [(16.0, 21.0, 26.0)] * 3
    assert [v["ts"][11:13] for v in run["values"]] == ["07", "08", "09"]

    back, live = body["evaluation"]
    assert (back["origin"], back["first"], back["last"], back["days"]) == ("backtest", "2026-11-01", "2026-11-02", 2)
    first, second = back["leads"]
    assert (first["lead"], first["n"]) == ("1-6 h", 40)
    assert first["mae"] == pytest.approx(3.5) and first["mae_reference"] == pytest.approx(4.0)  # weighted by n
    assert first["skill"] == pytest.approx(0.125) and first["coverage_80"] == pytest.approx(0.65)
    # squared errors 9 and 36 over 10 and 30 values, against a spread of 64 around the two days' own means
    assert first["rmse"] == pytest.approx((29.25) ** 0.5) and first["r2"] == pytest.approx(1 - 29.25 / (64 + 12))
    assert second["lead"] == "7-24 h" and second["skill"] == pytest.approx(-1.0)  # worse than the reference
    assert live["origin"] == "live" and live["leads"][0]["skill"] == pytest.approx(
        0.5
    )  # never mixed with the back-test


def test_a_chart_carries_the_newest_run_unless_it_is_of_a_year(app, forecasts, monkeypatch):  # noqa: F811
    anybody = TestClient(app)
    url = V1 + f"/series/{PM10}"
    near = ok(anybody.get(url + "/chart", params={"days": 31}), models.SeriesChart)
    assert near["forecast"] == ok(anybody.get(url + "/forecast"))["forecast"] and near["forecast"]["values"]
    assert ok(anybody.get(url + "/chart", params={"days": 32}))["forecast"] is None

    def missing():
        raise Problem(503, "Forecasts are not available on this server.")

    monkeypatch.setattr(routes, "serving", missing)
    without = ok(anybody.get(url + "/chart", params={"days": 30}), models.SeriesChart)
    assert without["forecast"] is None and without["data"]["ts"] == near["data"]["ts"]


def test_a_station_we_do_not_forecast_has_the_weather_of_the_nearest_grid_point(app, forecasts):  # noqa: F811
    with store_db.connect() as conn:
        quantity = "(SELECT quantity_id FROM quantity WHERE code = 'air_temperature')"
        station, lon, lat = conn.execute(
            f"SELECT s.series_id, ST_X(e.geom), ST_Y(e.geom) FROM series s JOIN entity e USING (entity_id) WHERE s.unit = 'Cel' "
            f"AND s.kind = 'measured' AND s.access_class = 'public' AND s.quantity_id = {quantity} ORDER BY 1 LIMIT 1"
        ).fetchone()
        source = conn.execute(
            "INSERT INTO source (name, title, domain, access_class) VALUES ('ecmwf_opendata', 'ECMWF', 'nwp', 'public') RETURNING source_id"
        ).fetchone()[0]
        model = conn.execute(
            "INSERT INTO model (name, version, kind) VALUES ('ecmwf_opendata:ifs/0p25', 'provider', 'nwp') RETURNING model_id"
        ).fetchone()[0]
        run = conn.execute(
            "INSERT INTO forecast_run (model_id, issue_time) VALUES (%s, '2026-12-16T00:00Z') RETURNING run_id", [model]
        ).fetchone()[0]
        for north, kelvin in ((0.1, 280.15), (0.2, 290.15)):  # the nearer one counts
            point = conn.execute(
                "INSERT INTO series (key, source_id, variable, unit, kind, access_class) VALUES (%s, %s, '2t', 'K', 'forecast', 'public') "
                "RETURNING series_id",
                [f"ecmwf:{lat + north:.2f}_{lon:.2f}:2t", source],
            ).fetchone()[0]
            for h in (0, 12, 24, 240):
                conn.execute(
                    "INSERT INTO forecast_value (run_id, series_id, valid_ts, q, value) VALUES "
                    "(%s, %s, '2026-12-16T00:00Z'::timestamptz + make_interval(hours => %s), -1, %s)",
                    [run, point, h, kelvin],
                )
    anybody = TestClient(app)
    chart = ok(anybody.get(V1 + f"/series/{station}/chart"), models.SeriesChart)
    assert chart["weather_km"] == pytest.approx(11.1, abs=0.7) and chart["forecast"]["kind"] == "nwp"
    assert [v["p50"] for v in chart["forecast"]["values"]] == [
        pytest.approx(7.0)
    ] * 3  # Celsius; ten days on is too far
    assert "ecmwf_opendata" in [c["source"] for c in chart["data"]["attribution"]]  # its licence asks for it
    kinds = ("statistic = 'max'", "statistic = 'mean', period = '1 day'", "statistic = 'mean', period = '15 min'")
    for days, (kind, has) in enumerate(zip(kinds, (False, False, True), strict=True), 8):  # new days: not cached
        with store_db.connect() as conn:
            conn.execute(f"UPDATE series SET {kind} WHERE series_id = %s", [station])
        other = ok(anybody.get(V1 + f"/series/{station}/chart", params={"days": days}))
        assert (other["weather_km"] is not None, other["forecast"] is not None) == (has, has)
    ours = ok(anybody.get(V1 + f"/series/{PM10}/chart"))
    assert ours["weather_km"] is None and ours["forecast"]["kind"] == "baseline"


def test_another_model_may_be_asked_for_and_what_is_not_forecast_says_so(app, forecasts, insider, twin):  # noqa: F811
    anybody = TestClient(app)
    other = ok(anybody.get(V1 + f"/series/{PM10}/forecast", params={"model": "seasonal_naive"}), models.SeriesForecast)
    assert other["model"] == "seasonal_naive" and other["forecast"]["values"][0]["p50"] == 31.0
    assert other["evaluation"][0]["leads"][0]["skill"] == pytest.approx(0.0)
    assert anybody.get(V1 + f"/series/{PM10}/forecast", params={"model": "nothing"}).status_code == 404

    none = ok(anybody.get(V1 + "/series/14/forecast"), models.SeriesForecast)  # a series no group forecasts
    assert none["group"] is None and none["forecast"] is None and none["evaluation"] == [] and none["models"] == []
    assert anybody.get(V1 + f"/series/{INTERNAL}/forecast").status_code == 404  # hidden series: as if it were not there
    assert anybody.get(V1 + "/series/999999/forecast").status_code == 404
    assert insider.get(V1 + f"/series/{INTERNAL}/forecast").status_code == 200

    # the same quantity at the same place is forecast: the answer leads there, unless the reader may not see it
    assert none["beside"] is None
    with twin.connect() as conn:
        conn.execute("UPDATE series s SET entity_id = o.entity_id, quantity_id = o.quantity_id FROM series o "
                     "WHERE s.series_id = 14 AND o.series_id = %s", [PM10])  # fmt: skip
    app.state.cache.clear()
    assert ok(anybody.get(V1 + "/series/14/forecast"), models.SeriesForecast)["beside"] == PM10
    with twin.connect() as conn:
        conn.execute("UPDATE series SET access_class = 'internal' WHERE series_id = %s", [PM10])
    app.state.cache.clear()
    assert ok(anybody.get(V1 + "/series/14/forecast"))["beside"] is None


def test_the_groups_are_listed_with_their_state_and_what_they_say(app, forecasts, twin):  # noqa: F811
    anybody = TestClient(app)
    (air,) = ok(anybody.get(V1 + "/forecasts"), models.ForecastGroups)["items"]
    assert (air["id"], air["n_series"], air["model"], air["state"]) == ("air", 1, "persistence", "critical")  # old runs
    assert air["last"].startswith("2026-12-16T06:20") and air["reason"] == "late"
    # 1 - 3.5/4 in the first six hours, twice as bad as the reference after them; live scores are left out
    assert [(x["lead_bucket"], round(x["skill"], 3)) for x in air["skill"]] == [(1, 0.125), (7, -1.0)]
    # in the unit of what is measured, by lead time: the root of (10 * 3² + 30 * 6²) / 40, and 9
    assert [x["lead_bucket"] for x in air["errors"]] == [1, 7]
    assert [x["rmse"] for x in air["errors"]] == pytest.approx([29.25**0.5, 9.0])
    assert air["step_s"] == 3600
    said = ok(anybody.get(V1 + "/forecasts/air/series"), models.ForecastSeriesList)
    with twin.connect() as conn:
        conn.execute(
            "UPDATE series SET meta = jsonb_build_object('name', 'River discharge') WHERE series_id = %s", [PM10]
        )
    app.state.cache.clear()
    names = [
        ok(anybody.get(V1 + "/forecasts/air/series", params={"lang": x}))["items"][0]["name"] for x in ("sl", "en")
    ]
    assert names == ["Pretok reke", "River discharge"]  # each language is kept apart
    (row,) = said["items"]
    assert row["series_id"] == PM10 and row["in_6h"] is None  # it reaches three hours
    # what is past is not to be expected any more; the hour under way still counts
    with store_db.connect() as conn:
        for at, said in ((6, (21.0, 7)), (8, (21.0, 8)), (12, (None, None))):
            now = dt.datetime(2026, 12, 16, at, 20, tzinfo=dt.UTC)
            (r,) = by_group.series(conn, Access.system(), "air", "persistence", [PM10], now)[1]
            assert (r["highest"], r["highest_at"] and r["highest_at"].astimezone(dt.UTC).hour) == said
            assert (r["last"], r["last_at"] and r["last_at"].astimezone(dt.UTC).hour) == (
                (21.0, 9) if at < 12 else (None, None)
            )
    good = row["accuracy"]
    assert (good["n"], good["first"], good["last"]) == (
        60,
        "2026-11-01",
        "2026-11-02",
    )  # the first 24 hours, back-tests only
    mse, mean = (10 * 9 + 30 * 36 + 20 * 81) / 60, (10 * 20 + 30 * 28 + 20 * 20) / 60
    assert good["rmse"] == pytest.approx(mse**0.5) and good["r2"] == pytest.approx(1 - mse / (64 + 16))
    assert good["share"] == pytest.approx((10 * 2 + 30 * 4 + 20 * 6) / 60 / mean)
    assert anybody.get(V1 + "/forecasts/nothing/series").status_code == 404
    assert anybody.get(V1 + "/forecasts/nothing/curves").status_code == 404

    small = ok(anybody.get(V1 + "/forecasts/air/curves"), models.ForecastCurves)
    (curve,) = small["items"]
    assert small["start"].startswith("2026-12-09T06:00") and {len(curve[k]) for k in ("past", "p10", "p50")} == {112}
    # 07, 08 and 09 h: two of them in the first three hours after the issue, one in the next
    assert curve["p50"][55:59] == [None, 21.0, 21.0, None] and curve["p90"][56] == 26.0

    # the mean of a day is labelled by its end and drawn in its middle: 09 h of the 16th lies on 21 h of the 15th
    with store_db.connect() as conn:
        (day,) = by_group.curves(conn, Access.system(), "air", "persistence", [PM10], dt.timedelta(days=1))[1]
    assert day["p50"][51:54] == [None, 21.0, 21.0]

    with twin.connect() as conn:
        conn.execute("UPDATE series SET access_class = 'internal' WHERE series_id = %s", [PM10])
    app.state.cache.clear()
    assert ok(anybody.get(V1 + "/forecasts"))["items"] == []
    assert anybody.get(V1 + "/forecasts/air/series").status_code == 404
    assert anybody.get(V1 + "/forecasts/air/curves").status_code == 404


def test_a_model_has_a_page_with_its_accuracy_beside_the_others(app, forecasts, twin):  # noqa: F811
    anybody = TestClient(app)
    body = ok(anybody.get(V1 + "/forecasts/models/persistence"), models.ForecastModel)
    assert (body["version"], body["kind"], body["reference"]) == ("1", "baseline", "seasonal_naive")
    (air,) = body["groups"]
    assert air["shown"] is True and air["context_s"] == 48 * 3600 and air["weather"] == []
    assert [(m["model"], m["lead_bucket"]) for m in air["models"]] == [
        ("persistence", 1), ("seasonal_naive", 1)]  # fmt: skip
    # beside each other only on the day that both were tried; by quantity on all days
    assert air["models"][0]["skill"] == pytest.approx(0.5) and [m["n"] for m in air["models"]] == [10, 10]
    assert [(q["lead_bucket"], q["n"]) for q in air["quantities"]] == [(1, 40), (7, 20)]
    assert air["quantities"][0]["skill"] == pytest.approx(0.125)
    assert {q["model"] for q in air["quantities"]} == {"persistence"}
    first = air["quantities"][0]
    assert first["quantity"] == "pm10" and first["mae"] == pytest.approx(3.5) and first["n_series"] == 1
    assert [r["issue_time"][:16] for r in air["runs"]] == ["2026-12-16T06:20", "2026-12-16T00:20"]
    other = ok(anybody.get(V1 + "/forecasts/models/seasonal_naive"), models.ForecastModel)
    assert other["groups"][0]["shown"] is False
    assert anybody.get(V1 + "/forecasts/models/nothing").status_code == 404
    with twin.connect() as conn:  # a series that does not move: no spread to explain, so no R2
        conn.execute("UPDATE forecast_score SET y_mean = 0.1, y_var = 1e-19")
    app.state.cache.clear()
    still = ok(anybody.get(V1 + "/forecasts/models/persistence"), models.ForecastModel)["groups"][0]
    assert {x["r2"] for x in still["models"] + still["quantities"]} == {None}
    assert anybody.get(V1 + f"/series/{PM10}/forecast").json()["evaluation"][0]["leads"][0]["r2"] is None
    with twin.connect() as conn:
        conn.execute("UPDATE series SET access_class = 'internal' WHERE series_id = %s", [PM10])
    app.state.cache.clear()
    assert anybody.get(V1 + "/forecasts/models/persistence").status_code == 404


def test_it_says_from_when_a_forecast_starts_and_why_there_is_none(app, forecasts, twin):  # noqa: F811
    url = V1 + f"/series/{PM10}/forecast"

    def said(**inputs):
        with twin.connect() as conn:
            conn.execute("UPDATE forecast_run SET inputs = %s WHERE issue_time = '2026-12-16T06:20Z'",
                         [json.dumps({"groups": {"air": inputs}})])  # fmt: skip
        app.state.cache.clear()
        return ok(TestClient(app).get(url), models.SeriesForecast)

    body = said()  # a run from before this was kept
    assert body["forecast"]["start"] is None and body["left_out"] is None
    known = {"context": ["2026-12-14T06:00:00+00:00", "2026-12-16T06:00:00+00:00"], "stale_steps": {str(PM10): 2}}
    start = said(**known)["forecast"]["start"]
    assert (start["ts"], start["behind"], start["readings"]) == ("2026-12-16T03:00:00Z", 2, None)
    assert said(**known, part_of_step={str(PM10): 5})["forecast"]["start"]["readings"] == 5

    beside = {"gauge": PM10, "filled_hours": 30, "hours": 48, "shared_hours": 18, "spread": 0.2}
    body = said(**known, beside={str(PM10): beside})
    assert body["forecast"]["beside"]["filled_hours"] == 30 and body["forecast"]["beside"]["gauge"]
    assert "spread" not in body["forecast"]["beside"]
    listed = ok(TestClient(app).get(V1 + "/forecasts/air/series"), models.ForecastSeriesList)["items"]
    assert [x["local"] for x in listed] == [True]
    hidden = said(**known, beside={str(PM10): {**beside, "gauge": INTERNAL}})
    assert hidden["forecast"]["beside"]["gauge"] is None  # a gauge that not everybody may see is not named

    out = said(left_out=[PM10], left_out_known={str(PM10): 20})["left_out"]
    assert (out["known"], out["needed"], out["issue_time"]) == (20, 24, "2026-12-16T06:20:00Z")
    out = said(left_out=[PM10], left_out_known={str(PM10): 40})["left_out"]  # long enough: too old
    assert out["known"] is None and out["needed"] is None
    assert said(left_out=[PM10 + 1])["left_out"] is None
