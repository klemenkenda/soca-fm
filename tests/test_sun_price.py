"""Sun, water and the price of electricity (D-156): the hours, the summers and the fit. All values invented."""

import datetime as dt

import numpy as np
import pandas as pd
import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient
from test_api import V1, ok, twin  # noqa: F401  (fixtures)

from soca_fm import sun_price
from soca_fm.api import deps, models
from soca_fm.api.access import Access
from soca_fm.api.app import create_app

DAY = dt.date(2026, 5, 1)


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(deps, "resolve", lambda conn, session_cookie=None, bearer=None, ip=None: Access())
    return TestClient(create_app(listen=False))


@pytest.fixture
def store(twin):  # noqa: F811
    """Gives a function that makes a public series and fills it: key, values as SQL of ``t``, from, to, step."""
    with twin.connect() as conn:
        source = conn.execute(
            "INSERT INTO source (name, title, domain, access_class) VALUES ('energy_charts', 'x', 'energy', 'public') "
            "ON CONFLICT (name) DO UPDATE SET access_class = 'public' RETURNING source_id"
        ).fetchone()[0]
        place = conn.execute("SELECT entity_id FROM entity ORDER BY 1 LIMIT 1").fetchone()[0]

        def fill(key, value, first, end, step="1 hour", flag="0"):
            number = conn.execute(
                "INSERT INTO series (key, source_id, entity_id, access_class) VALUES (%s, %s, %s, 'public') "
                "ON CONFLICT (key) DO UPDATE SET access_class = 'public' RETURNING series_id",
                [key, source, place],
            ).fetchone()[0]
            conn.execute(
                f"INSERT INTO obs (series_id, ts, value, flag) SELECT %s, t, {value}, {flag} "
                "FROM generate_series(%s::timestamptz, %s::timestamptz - interval '1 second', %s::interval) t",
                [number, first, end, step],
            )
            conn.commit()

        yield fill


def test_a_day_is_of_hourly_means_and_a_kind_without_a_value_has_none(store, client):
    first, end = sun_price.bounds(DAY)
    # three quarters at 0 and one at 40: the mean of the hour is 10, whatever the step
    store(sun_price.PRICE, "CASE WHEN extract(minute FROM t) = 45 THEN 40 ELSE 0 END", first, end, "15 minutes")
    store(sun_price.LOAD, "CASE WHEN extract(hour FROM t AT TIME ZONE 'UTC') = 10 THEN 127 ELSE 1000 END", first, end)  # an error at 12:00
    store(sun_price.SOLAR, "300", first, first + dt.timedelta(hours=20))
    store(sun_price.POWER + "waste", "2", first, end)
    store(sun_price.ALL, "-0.25", first, end)
    day = ok(client.get(f"{V1}/sun-price/day?date={DAY}"), models.SunPriceDay)
    assert day["price"] == [10] * 24
    assert day["load"] == [1000] * 12 + [None] + [1000] * 11
    assert day["kinds"]["solar"] == [300] * 20 + [None] * 4
    assert day["kinds"]["other"] == [2] * 24  # its other parts have no series
    assert "coal" not in day["kinds"]
    assert day["imports"] == [-250] * 24  # GW to MW, above 0 into Slovenia
    assert {c["source"] for c in day["attribution"]} == {"energy_charts"}


def test_an_hour_whose_load_is_marked_is_left_out_and_counted(store, client):
    first, end = sun_price.bounds(DAY)
    marked = "CASE WHEN extract(hour FROM t AT TIME ZONE 'UTC') = 10 THEN 2 ELSE 0 END"
    store(sun_price.LOAD, "1000", first, end, flag=marked)
    store(sun_price.SOLAR, "300", first, end, flag=marked)  # the mark of another series says nothing of the load
    day = ok(client.get(f"{V1}/sun-price/day?date={DAY}"), models.SunPriceDay)
    assert day["load"] == [1000] * 12 + [None] + [1000] * 11 and day["left_out"] == 1
    assert day["kinds"]["solar"] == [300] * 24


def test_a_day_out_of_range_is_refused(client):
    for bad in ("2014-12-31", dt.date.today() + dt.timedelta(days=2)):
        assert client.get(f"{V1}/sun-price/day?date={bad}").status_code == 422


def test_the_clock_changes_on_a_day_of_23_and_one_of_25_hours(store, client):
    for date, hours in (("2026-03-29", 23), ("2026-10-25", 25)):
        first, end = sun_price.bounds(dt.date.fromisoformat(date))
        store(sun_price.LOAD, "1000", first, end)
        assert client.get(f"{V1}/sun-price/day?date={date}").json()["load"] == [1000] * hours


def test_the_rise_of_an_evening_and_the_price_of_an_hour_are_by_the_clock_in_slovenia():
    times = pd.date_range("2026-03-20", "2026-10-10", freq="h", tz="UTC")
    local = times.tz_convert(sun_price.ZONE)
    # it rises by 100 an hour from 17 to 20; a larger rise in the morning and one after 1 October do not count
    level = {17: 100, 18: 200, 19: 300, 20: 300, 7: 900}
    rest = pd.Series([1000.0 + level.get(h, 0) for h in local.hour], times)
    rest[local.month == 10] *= 5
    found = sun_price.rises(rest)
    assert found == {2026: {"days": 183, "low": 300, "middle": 300, "high": 300}}
    price = pd.Series(np.where(local.hour == 13, 0.0, 24.0), times)
    shape = sun_price.shapes(price)[2026]
    assert shape[13] == 0 and set(shape[:13] + shape[14:]) == {104.3}


def test_a_summer_is_shown_from_its_sixtieth_day_and_says_that_it_is_not_over(store, twin, client):  # noqa: F811
    end = dt.datetime(2026, 7, 1, tzinfo=dt.UTC)
    for key, value in ((sun_price.LOAD, "1000"), (sun_price.SOLAR, "0"), (sun_price.WIND, "0")):
        store(key, value, dt.datetime(2025, 3, 31, tzinfo=dt.UTC), end)
    with twin.connect() as conn:
        body, _ = sun_price.years(conn, Access(), dt.date(2026, 7, 1))
    assert [(y["year"], y["over"], y["price"]) for y in body["years"]] == [(2025, True, []), (2026, False, [])]
    with twin.connect() as conn:
        early, _ = sun_price.years(conn, Access(), dt.date(2026, 5, 1))
    assert [y["year"] for y in early["years"]] == [2025]
    assert body["left_out"] == 0
    with twin.connect() as conn:  # two hours of a summer and one of winter
        conn.execute(
            "UPDATE obs SET flag = 2 WHERE series_id = (SELECT series_id FROM series WHERE key = %s) AND ts = ANY(%s)",
            [sun_price.LOAD, [dt.datetime(2025, m, 20, 18, tzinfo=dt.UTC) for m in (5, 8, 11)]],
        )
        conn.commit()
        assert sun_price.years(conn, Access(), dt.date(2026, 7, 1))[0]["left_out"] == 2


def test_the_fit_finds_what_was_put_in():
    hours = pd.date_range(sun_price.FROM, periods=24 * 7 * 20, freq="h")
    draw = np.random.default_rng(7)
    x = pd.DataFrame(draw.normal(size=(len(hours), 4)) * 100 + 500, hours, list(sun_price.INPUTS))
    season = 50 * np.sin(hours.hour / 4) + 300 * hours.month  # usual for the month and the hour: it does not count
    y = pd.DataFrame({"a": -0.8 * x[sun_price.SOLAR] + 0.5 * x[sun_price.LOAD] + season + draw.normal(size=len(hours))})
    n, found = sun_price.fit(x, y)
    change, low, high = found["a"]
    assert n == len(hours) and low < change < high and change == pytest.approx(-80, abs=0.2)


def test_the_prices_of_the_neighbours_are_absent_until_the_store_has_all(store, client, twin):  # noqa: F811
    first, end = sun_price.FROM, sun_price.TO
    for n, key in enumerate(sun_price.INPUTS, 3):
        store(key, f"1000 + 100 * sin(extract(epoch FROM t) / 3600 * {n}.7)", first, end)
    price = "50 - 0.1 * (1000 + 100 * sin(extract(epoch FROM t) / 3600 * 3.7)) + sin(extract(epoch FROM t))"
    for key in (sun_price.PRICE, sun_price.NEAR["AT"], sun_price.NEAR["HU"]):
        store(key, price, first, end)
    some = ok(client.get(f"{V1}/sun-price/sun"), models.SunPriceSun)
    assert some["prices"] is None and [i["place"] for i in some["imports"]] == ["all", "AT", "HR", "HU", "IT"]
    # of the last one only a part of the time: still absent
    store(sun_price.NEAR["IT"], price, first, first + dt.timedelta(days=100))
    with twin.connect() as conn:
        assert sun_price.sun(conn, Access())[0]["prices"] is None
        store(sun_price.NEAR["IT"], price, first + dt.timedelta(days=100), end)
    with twin.connect() as conn:
        whole = sun_price.sun(conn, Access())[0]["prices"]
    assert [p["place"] for p in whole] == ["SI", "AT", "HU", "IT"]
    assert all(p["change"] == pytest.approx(-10, abs=0.2) and p["low"] <= p["change"] <= p["high"] for p in whole)


def test_the_page_uses_nothing_of_entsoe_or_eles():
    used = {k for view in ("day", "price", "evening", "imports") for k in sun_price.keys(view)}
    assert used and all(k.startswith("ec:") for k in used) and not any("ec:hr:" in k for k in used)
