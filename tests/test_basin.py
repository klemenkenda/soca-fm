"""The Ljubljana basin under an inversion (D-189): days, winters and one winter by the hour. All values invented."""

import datetime as dt

import pandas as pd
import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient
from test_api import V1, ok, twin  # noqa: F401  (fixtures)

from soca_fm import basin
from soca_fm.api import models
from soca_fm.api.app import create_app

HOUR = dt.timedelta(hours=1)
T0 = dt.datetime(2023, 11, 1, 23, tzinfo=dt.UTC)  # midnight of 2 November in Slovenia


def test_a_winter_begins_in_november_and_the_first_one_in_january():
    assert basin.span(2023) == (dt.date(2023, 11, 1), dt.date(2024, 3, 1))
    assert basin.span(2022) == (dt.date(2023, 1, 1), dt.date(2023, 3, 1))
    assert [basin.winter_of(dt.date(2024, m, 1)) for m in (2, 10, 11)] == [2023, 2023, 2024]


def test_a_day_is_the_day_in_slovenia_and_needs_eighteen_hours():
    index = pd.date_range(T0, periods=48, freq="h")
    hours = pd.DataFrame({"city": [1.0] * 24 + [3.0] * 17 + [None] * 7, "rain": [0.5] * 48}, index=index)
    days = basin.by_day(hours)
    assert list(days.index) == [dt.date(2023, 11, 2), dt.date(2023, 11, 3)]
    assert days["city"].iloc[0] == 1 and pd.isna(days["city"].iloc[1])
    assert list(days["rain"]) == [12, 12]  # a sum, not a mean


def test_the_rain_of_an_hour_comes_from_the_running_total():
    def read(**at):
        return basin.amounts(pd.Series({pd.Timestamp(f"2023-11-02 {k[1:3]}:{k[3:]}Z"): v for k, v in at.items()}))

    # the reading at 18:00 still belongs to the 12 hours before; at 18:30 the total has begun anew
    got = read(_1650=1.0, _1720=1.5, _1800=2.0, _1830=0.25, _1900=0.25)
    assert pd.isna(got.iloc[0]) and list(got.iloc[1:]) == [0.5, 0.75, 0]
    # a gap within the 12 hours keeps its rain, one across their end does not make any up
    assert list(read(_0700=1.0, _1100=4.0).iloc[1:]) == [3]
    assert read(_1700=1.0, _2100=4.0).isna().all()


@pytest.fixture
def stations(twin):  # noqa: F811
    """Three days of November 2023, with 0.25 mm in every half hour; on the second it is warmer on the mountain. The third has live values only."""
    with twin.connect() as conn:
        ids = {}
        for name in ("arso_meteo", "arso_obs", "eea_aq"):
            ids[name] = conn.execute(
                "INSERT INTO source (name, title, domain, access_class) VALUES (%s, 'x', 'environment', 'public') "
                "ON CONFLICT (name) DO UPDATE SET access_class = 'public' RETURNING source_id",
                [name],
            ).fetchone()[0]

        def series(key, source):
            return conn.execute(
                "INSERT INTO series (key, source_id, variable, access_class) VALUES (%s, %s, 'x', 'public') RETURNING series_id",
                [key, ids[source]],
            ).fetchone()[0]

        value = {"city": lambda d: 2, "hill": lambda d: 1, "mountain": lambda d: 6 if d == 1 else -4,
                 "wind": lambda d: 1, "rain": lambda d: 0.25}  # fmt: skip

        def running(ts):  # what fell since 06 or 18 UTC, which close the 12 hours before them
            return 0.5 * ((ts - dt.datetime(2023, 11, 1, 6, tzinfo=dt.UTC)) / HOUR % 12 or 12)

        for name, of in value.items():
            archive, live = (series(basin.SERIES[name][0], "arso_meteo"), series(basin.SERIES[name][1], "arso_obs"))
            for n in range(72 * 2):
                conn.execute(
                    "INSERT INTO obs (series_id, ts, value) VALUES (%s, %s, %s)",
                    [archive, T0 + n * HOUR / 2, of(n // 48)]
                    if n < 96
                    else [live, T0 + n * HOUR / 2, running(T0 + n * HOUR / 2) if name == "rain" else of(2)],
                )
        dust = series(basin.PM10_DAY, "eea_aq")
        for d, v in ((dt.datetime(2023, 11, 2), 20), (dt.datetime(2023, 11, 3), 60), (dt.datetime(2023, 7, 1), 900)):
            conn.execute(
                "INSERT INTO obs (series_id, ts, value) VALUES (%s, %s, %s)", [dust, v and d.replace(tzinfo=dt.UTC), v]
            )
        hourly = series(basin.SERIES["pm10"][1], "arso_obs")
        for n in range(48, 72):
            conn.execute("INSERT INTO obs (series_id, ts, value) VALUES (%s, %s, 33)", [hourly, T0 + n * HOUR])
        conn.commit()
    return hourly


def test_the_winters_day_by_day(stations):
    body = ok(TestClient(create_app(listen=False)).get(f"{V1}/basin/winters"), models.BasinWinters)
    one = next(w for w in body["winters"] if w["year"] == 2023)
    assert one["first"] == "2023-11-01" and len(one["city"]) == 121
    assert one["city"][:5] == [None, 2, 2, 2, None]
    assert one["mountain"][1:4] == [-4, 6, -4]
    assert one["rain"][1:4] == [12, 12, 11.8]  # 48 half hours; nothing is known of the first live one
    assert one["pm10"][1:4] == [20, 60, 33]  # the third day from its hours
    # the usual range knows winter days only: July is not in it
    assert body["usual"] == {"low": 24, "middle": 40, "high": 56, "first": 2023, "last": 2024}


def test_one_winter_by_the_hour(stations):
    client = TestClient(create_app(listen=False))
    body = ok(client.get(f"{V1}/basin/winter", params={"year": 2023}), models.BasinWinter)
    assert body["first"] == "2023-10-31T23:00:00Z" and len(body["city"]) == 121 * 24
    assert body["mountain"][23:26] == [None, -4, -4] and body["rain"][24] == 0.5
    assert body["pm10"][24] is None and body["pm10"][72] == 33
    assert body["forecast_of"] is None  # it is over
    now = basin.winter_of(dt.datetime.now(basin.ZONE).date())
    assert client.get(f"{V1}/basin/winter", params={"year": now}).json()["forecast_of"] == stations
    for year in (2021, now + 1):
        assert client.get(f"{V1}/basin/winter", params={"year": year}).status_code == 404


def test_without_the_series_there_is_no_value(twin):  # noqa: F811
    body = ok(TestClient(create_app(listen=False)).get(f"{V1}/basin/winters"), models.BasinWinters)
    assert body["usual"] is None and all(v is None for w in body["winters"] for v in w["city"])
