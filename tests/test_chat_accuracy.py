"""The helper on how good our forecasts are (D-209): the numbers of the page, and nothing of closed series to the model."""

import json

import pytest

pytest.importorskip("psycopg")
pytest.importorskip("yaml")

from test_api_forecast import DOC, PM10  # noqa: E402
from test_chat_tools import ADMIN, desk, twin  # noqa: E402, F401  (fixture)

from soca_fm.chat import words  # noqa: E402
from soca_fm.forecast import serve, targets  # noqa: E402


@pytest.fixture
def tried(twin, monkeypatch):  # noqa: F811
    t = targets.parse(DOC)
    monkeypatch.setattr(serve, "load", lambda: t)
    monkeypatch.setattr(serve, "_groups", (0.0, {}))
    (model,) = twin.execute(
        "INSERT INTO model (name, version, kind) VALUES ('persistence', '1', 'baseline') RETURNING model_id"
    ).fetchone()
    for bucket, mae, ref in ((1, 3.0, 4.0), (7, 6.0, 3.0)):
        twin.execute(
            "INSERT INTO forecast_score (model_id, series_id, issue_date, lead_bucket, origin, target_group, n, n_all, mae, mae_ref, "
            "coverage_80, rmse) VALUES (%s, %s, '2025-11-01', %s, 'backtest', 'air', 10, 10, %s, %s, 0.8, 7.5)",
            [model, PM10, bucket, mae, ref],
        )
    return twin


def values(d):
    return {k: (v.x, v.unit) for k, v in d.results["r1"].values.items()}


def test_the_numbers_of_the_page(tried):
    d = desk(tried)
    got = d.run("accuracy", {"about": "air"})
    v = values(d)
    assert v["better_1_6h"] == (pytest.approx(25), "%") and v["better_7_24h"] == (pytest.approx(-100), "%")
    assert v["error_1_6h_pm10"] == (7.5, "µg/m³") and not d.results["r1"].hidden
    assert got["path"] == "/forecasts" and len(d.blocks[0]["rows"]) == 4
    d = desk(tried, lang="sl")
    d.run("accuracy", {})  # the overview: the first hours
    assert d.results["r1"].title == "Kakovost zraka" and set(values(d)) == {
        "better_1_6h",
        "better_7_24h",
    }  # and the farthest
    assert words.fill(
        "1–6 ur vnaprej {r1.better_1_6h}, 7–24 ur {r1.better_7_24h}.", d.results, "?", d.names, "sl", d.days, d.counts
    )  # noqa: RUF001
    assert "there are" in desk(tried).run("accuracy", {"about": "volcano"})["error"]


def test_of_closed_series_the_model_gets_no_value_and_others_nothing(tried):
    tried.execute("UPDATE series SET access_class = 'restricted' WHERE series_id = %s", [PM10])
    d = desk(tried, ADMIN)
    got = d.run("accuracy", {"about": "air"})
    assert d.results["r1"].hidden and "better_1_6h" in got["results"][0]["values_not_shown_to_you"]
    assert "7.5" not in json.dumps(got) and "25" not in json.dumps(got["results"])
    d = desk(tried)
    assert "nothing" in d.run("accuracy", {"about": "air"}) and d.none_open and not d.blocks
