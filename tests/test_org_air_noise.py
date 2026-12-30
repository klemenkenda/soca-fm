"""The dashboard of air and noise of a portal (D-237). Places and values are invented."""

import datetime as dt

import pandas as pd
import pytest

pytest.importorskip("fastapi")
pytest.importorskip("psycopg")

from test_api import V1, app, twin  # noqa: E402, F401  (fixtures)
from test_org import OWN, SYSTEM, portal, town  # noqa: E402, F401  (fixtures)

from soca_fm import auth  # noqa: E402
from soca_fm.api import air_noise as A  # noqa: E402
from soca_fm.api import models  # noqa: E402

NOW = pd.Timestamp("2026-03-20 10:20", tz=A.ZONE)


def course(hours, value=lambda t: 10.0, end=NOW):
    at = pd.date_range(end=end.floor("h"), periods=hours, freq="h")
    return pd.Series([float(value(t)) for t in at], index=at)


def test_hours_by_their_start_and_days_with_enough_of_them():
    rows = pd.DataFrame({"series_id": [1, 1, 2, 2], "ts": pd.to_datetime(["2026-03-01T23:00Z", "2026-03-02T00:00Z"] * 2), "value": [4, 6, 4, 6]})  # fmt: skip
    hours = A.hourly(rows, ends={2})
    assert [t.hour for t in hours[1].index] == [0, 1] and [t.hour for t in hours[2].index] == [23, 0]
    days = A.daily(course(24 + 10 + 17, lambda t: t.day))  # of the first of three days only 17 hours are there
    assert [d.day for d in days.index] == [19] and days.iloc[0] == 19
    assert A.last_day(course(24), NOW) == 10 and A.last_day(course(17), NOW) is None
    assert A.last_day(course(24, end=NOW - pd.Timedelta(days=2)), NOW) is None  # yesterday's are not of now


def test_the_hours_of_the_day_come_with_the_number_of_days():
    assert A.by_hour(course(3 * 24), NOW) is None
    found = A.by_hour(course(9 * 24, lambda t: t.hour), NOW)
    assert found["days"] == 10 and found["means"] == [float(h) for h in range(24)]


def test_dust_in_calm_air_and_in_an_inversion():
    dust = course(100, lambda t: 30 if t.hour < 8 else 10)
    calm = course(100, lambda t: t.hour < 8).astype(bool)
    found = A.compared(dust, calm)
    assert (found["mean"], found["mean_else"]) == (30, 10) and found["hours"] + found["hours_else"] == 100
    assert A.compared(dust, course(100, lambda t: True).astype(bool)) is None  # nothing to compare with
    low, warm, cold = course(5), course(5, lambda t: 12), course(5, lambda t: 5)
    assert A.inversion([(400, low), (700, warm), (900, warm), (1000, cold)]).all()
    assert not A.inversion([(400, low), (700, cold)]).any()
    assert A.inversion([(400, low), (450, warm), (1900, warm)]).empty  # none at the height that counts
    assert A.inversion([]).empty


def test_a_gas_by_the_hour_and_by_the_year():
    old, new = course(500, lambda t: 7, end=NOW - pd.Timedelta(days=5)), course(200, lambda t: 9)
    both = A.joined([old, new])
    assert both.iloc[-1] == 9 and both.iloc[0] == 7 and both.index.is_unique and A.joined([]).empty
    assert (both[both.index >= new.index[0]] == 9).all()  # where both are, the one that goes on longest
    busy = A.gas(course(28 * 24, lambda t: 60 if t.day_of_week < 5 and t.hour == 7 else 10), NOW)
    assert busy["by_hour"]["work"]["means"][7] == 60 and busy["by_hour"]["off"]["means"][7] == 10
    few = A.gas(course(6 * 24, end=NOW - pd.Timedelta(hours=8)), NOW)
    assert few["value"] is None and few["by_hour"]["off"] is None  # too old, and two days off are too few
    noon = lambda t: 150 if 11 <= t.hour < 19 else 20  # noqa: E731
    assert A.eight_hours(course(40, noon), NOW) == 150 and A.eight_hours(course(5, noon), NOW) is None
    days = pd.Series(4.0, index=[d.date() for d in pd.date_range("2025-01-01", periods=320)])
    assert A.year_mean(days, 2025) == 4 and A.year_mean(days[:300], 2025) is None and A.year_mean(days, 2026) is None


def test_weekdays_and_seasons_only_when_there_is_enough():
    days = lambda n: pd.Series(  # noqa: E731
        [20.0 if d.month in A.COLD else 8.0 for d in pd.date_range(end="2026-09-30", periods=n)],
        index=[d.date() for d in pd.date_range(end="2026-09-30", periods=n)],
    )
    few, month, year = A.patterns(days(9)), A.patterns(days(28)), A.patterns(days(365))
    assert few["weekdays"] is None and few["seasons"] is None and few["last"] == dt.date(2026, 9, 30)
    assert month["weekdays"] == [8.0] * 7 and month["seasons"] is None
    assert [s["mean"] for s in year["seasons"]] == [20, 8] and sum(s["days"] for s in year["seasons"]) == 365
    assert A.patterns(pd.Series(dtype=float))["first"] is None


def test_the_dashboard_of_a_portal(portal):  # noqa: F811
    twin, who, _ = portal  # noqa: F811
    now = dt.datetime.now(dt.UTC).replace(minute=0, second=0, microsecond=0)
    with twin.connect() as conn:
        conn.execute("DELETE FROM series_latest")
        one = lambda q, *a: conn.execute(q, a).fetchone()[0]  # noqa: E731
        for code, unit in (("pm10", "ug/m3"), ("pm2_5", "ug/m3"), ("wind_speed", "m/s"), ("noise_level", "dB{A}"), ("no2", "ug/m3"), ("o3", "ug/m3")):
            conn.execute("INSERT INTO quantity (code, unit, name_en, name_sl) VALUES (%s, %s, %s, %s) ON CONFLICT DO NOTHING", [code, unit, code, code])  # fmt: skip
        sources = {
            n: one("INSERT INTO source (name, title, domain, publisher, access_class) VALUES (%s, %s, 'weather', 'x', %s) RETURNING source_id", n, n, c)
            for n, c in (("small", "restricted"), ("state", "public"))
        }  # fmt: skip
        places = {
            n: one("INSERT INTO entity (type, name, geom, elevation_m) VALUES ('station', %s, ST_SetSRID(ST_MakePoint(%s, %s), 4326), %s) RETURNING entity_id", n, x, y, h)
            for n, x, y, h in (("Here", 14.45, 46.2, None), ("Beside", 14.1, 46.0, None), ("State", 14.12, 46.01, None), ("Low", 14.46, 46.21, 400), ("High", 14.47, 46.22, 800))
        }  # fmt: skip

        def put(source, place, quantity, variable, step, count, value, official=False, label="period_start"):
            end = now if step < dt.timedelta(days=1) else now.replace(hour=0)
            s = one(
                "INSERT INTO series (key, source_id, entity_id, quantity_id, variable, unit, statistic, period, kind, official, access_class, time_label) "
                "SELECT %s, %s, %s, quantity_id, %s, unit, %s, %s, 'measured', %s, %s, %s FROM quantity WHERE code = %s RETURNING series_id",
                f"t:{place}:{variable}", sources[source], places[place], variable, "instant" if quantity == "air_temperature" else "mean", step, official,
                "restricted" if source == "small" else "public", label, quantity,
            )  # fmt: skip
            rows = [(s, end - i * step, value(end - i * step)) for i in range(count)]
            with conn.cursor() as cur:
                cur.executemany("INSERT INTO obs (series_id, ts, value) VALUES (%s, %s, %s)", rows)
            conn.execute("INSERT INTO series_latest (series_id, ts, value) VALUES (%s, %s, 1)", [s, end])

        hour, day = dt.timedelta(hours=1), dt.timedelta(days=1)
        put("small", "Here", "pm2_5", "pm2_5", hour, 9 * 24, lambda t: 40 if t.hour < 8 else 10)
        put("small", "Here", "wind_speed", "wind", hour, 9 * 24, lambda t: 0.2 if t.hour < 8 else 3)
        put("small", "Here", "noise_level", "noise_den", day, 3, lambda t: 55)
        put("small", "Here", "noise_level", "noise_night", day, 3, lambda t: 45)
        put("small", "Beside", "pm10", "pm10", hour, 48, lambda t: 5)
        put("state", "State", "pm10", "pm10_day", day, 400, lambda t: 30 if t.month in A.COLD else 12, official=True)
        put("state", "State", "pm10", "pm10", hour, 48, lambda t: 20, official=True)
        put("state", "State", "o3", "o3", hour, 48, lambda t: 30, official=True)  # a neighbour's
        for place, warm in (("Low", 0), ("High", 5)):  # an inversion in the first eight hours of each day
            put("state", place, "air_temperature", "t", hour, 9 * 24, lambda t, w=warm: w if t.hour < 8 else -w, official=True)  # fmt: skip

    def ask(name, area="own"):
        r = who[name].get(V1 + "/org/example/boards/air-noise", params={"area": area})
        assert r.status_code == 200 and "no-store" in r.headers["cache-control"], r.text
        return models.AirNoise.model_validate(r.json()), r.text

    closed, text = ask("member")  # without a grant the small sensors are not there, and nothing says so
    assert closed.places == [] == closed.noise and "small" not in text and closed.official.name == "State"
    with twin.connect() as conn:
        group = conn.execute("SELECT group_id FROM user_group").fetchone()[0]
        auth.users.grant(conn, SYSTEM, "small", group_id=group)
    got, _ = ask("member")
    (here,) = got.places
    dust = here.pm2_5
    assert here.own and not here.official and here.pm10 is None and dust.last_24h == 20
    assert dust.calm.mean == 40 and dust.calm.mean_else == 10 and dust.inversion.mean == 40
    assert len(dust.days) == 14 and dust.days[0].value is None and dust.days[-1].value == 20
    assert dust.by_hour.days >= 9 and dust.weekdays is None and dust.seasons is None
    assert got.heights == [400, 800] and got.inversion_now is (now.hour < 8)
    assert [d.value for d in got.noise[0].night] == [45] * 3 and got.noise[0].all_day[0].value == 55
    assert got.official.official and got.official.pm10.seasons[0].mean == 30 and len(got.official.pm10.weekdays) == 7
    assert {c.source for c in got.attribution} == {"small", "state"}
    around, _ = ask("member", "around")
    assert [(p.name, p.own) for p in around.places] == [("Here", True), ("Beside", False), ("State", False)]
    assert closed.gases is None and got.gases is None and around.gases is None  # none in the municipality itself
    with twin.connect() as conn:
        put("state", "Low", "no2", "no2", hour, 48, lambda t: 44 if t == now else 20, official=True, label="period_end")
        put("state", "Low", "no2", "NO2", hour, 9 * 24, lambda t: 20, official=True, label="period_end")
        put("small", "Here", "no2", "no2", hour, 48, lambda t: 30)
    got, _ = ask("member", "around")
    assert [(p.name, p.closed, p.official) for p in got.gases.no2] == [("Here", True, False), ("Low", False, True)]
    low = got.gases.no2[1]
    assert low.value == 44 and low.last_24h == 21 and low.ts == now - hour  # the hour that ended then
    assert low.by_hour.work.days >= 5 and low.year_mean is None
    assert [(p.name, p.own) for p in got.gases.o3] == [("State", False)]
    assert [x.value for x in got.gases.limits["no2"] if x.from_year is None] == [25, 200, 40]
    assert "Low" not in [p.name for p in got.places]  # no dust there
    with twin.connect() as conn:
        conn.execute("DELETE FROM source_grant")
    without, text = ask("member")
    assert [p.name for p in without.gases.no2] == ["Low"] and "small" not in text
    assert who["outsider"].get(V1 + "/org/example/boards/air-noise").status_code == 404
