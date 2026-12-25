"""A battery with solar panels behind the same connection (D-230). All prices and all radiation are invented."""

import datetime as dt

import numpy as np
import pandas as pd
import pytest

pytest.importorskip("fastapi")
pytest.importorskip("highspy")
from fastapi.testclient import TestClient
from test_api import V1, ok, twin  # noqa: F401  (fixtures)
from test_battery import rows, short  # noqa: F401  (fixture)

from soca_fm import battery
from soca_fm.api import deps, models
from soca_fm.api.access import Access
from soca_fm.api.app import create_app
from soca_fm.battery import plan, solar
from soca_fm.battery.defaults import DEFAULTS, OPEN, SOLAR_DEFAULTS
from soca_fm.store.queries import battery as store

TODAY = dt.date(2026, 6, 23)
LAST = dt.date(2026, 6, 20)
NOON = 11 * 4  # in UTC


def price(t):
    """Cheap at noon, dear in the evening, and a little different each day."""
    return 20 + 5 * (t.day % 3) + 70 * (t.hour >= 18) + 40 * (t.hour < 7)


def sky(first, last):
    """Half-hourly radiation of clear days: on the flat ground, and the part from the whole sky."""
    ends = pd.date_range(battery.bounds(first)[0], battery.bounds(last)[1], freq="30min").tz_convert("UTC")
    up, _ = solar.sun(ends - pd.Timedelta(minutes=15), solar.STATION.lat, solar.STATION.lon)
    whole = pd.Series(np.maximum(950 * up, 0), index=ends)
    return whole, whole * 0.2


# ------------------------------------------------------------------ the sun and the panels
def test_the_sun_stands_where_it_should():
    day = pd.date_range("2026-06-21", periods=24 * 60, freq="1min", tz="UTC")
    up, south = solar.sun(day, solar.STATION.lat, solar.STATION.lon)
    top = int(np.argmax(up))
    assert np.degrees(np.arcsin(up[top])) == pytest.approx(90 - solar.STATION.lat + 23.44, abs=0.05)
    assert day[top].hour * 60 + day[top].minute == pytest.approx(12 * 60 + 2 - solar.STATION.lon * 4, abs=2)
    assert south[top] > 0  # in the south at noon
    winter, _ = solar.sun(day - pd.Timedelta(days=182), solar.STATION.lat, solar.STATION.lon)
    assert np.degrees(np.arcsin(winter.max())) == pytest.approx(90 - solar.STATION.lat - 23.44, abs=0.05)


def test_a_roof_to_the_south_gives_more_than_flat_ground_in_winter_and_nothing_at_night():
    for month, least, most in ((12, 1.4, 2.6), (6, 0.9, 1.1)):
        day = dt.date(2026, month, 21)
        whole, of_sky = sky(day, day)
        quarters = pd.date_range(f"{day}", periods=96, freq="15min", tz="UTC")[4:84]
        out = solar.power(whole, of_sky, quarters)
        flat = whole.reindex((quarters + pd.Timedelta(seconds=1)).ceil("30min")).to_numpy() / 1000 * solar.KEPT
        assert least < out.sum() / flat.sum() < most and out.iloc[0] == 0 and out.max() <= 1


def test_what_is_missing_by_day_is_missing_and_by_night_it_is_nothing():
    whole, of_sky = sky(LAST, LAST)
    quarters = pd.date_range(battery.bounds(LAST)[0], battery.bounds(LAST)[1], freq="15min", inclusive="left")
    quarters = quarters.tz_convert("UTC")
    dark = whole.index[whole.index.hour == 0]
    assert solar.power(whole.drop(dark), of_sky, quarters).notna().all()
    noon = whole.index[(whole.index.hour == 11) & (whole.index.minute == 0)]
    assert solar.power(whole.drop(noon), of_sky, quarters).isna().sum() == 2
    assert solar.power(whole, of_sky.drop(noon), quarters).isna().sum() == 2


# ------------------------------------------------------------------ the program
def day_plan(price, sun, way_out=50.0, limits=None, net=None):
    of = plan.Sun(np.asarray(sun, float), way_out)
    return plan.by_day(np.asarray(price, float) / 1000, np.zeros(96, np.int64), 50.0, 0.0, net, limits, of)


def test_without_panels_the_plan_is_the_one_of_before():
    rng = np.random.default_rng(1)
    price = rng.uniform(-20, 200, 96)
    old = plan.by_day(price / 1000, np.zeros(96, np.int64), 50.0, 0.01, None, None)
    new = plan.by_day(price / 1000, np.zeros(96, np.int64), 50.0, 0.01, None, None, plan.Sun(np.zeros(96), 50.0))
    worth = lambda p: float(((p.given - p.taken) * price / 1000 - p.taken * 0.01).sum())  # noqa: E731
    assert old.stored is None and old.direct is None
    assert worth(new) == pytest.approx(worth(old)) and new.stored.max() == 0 and new.direct.max() == 0


def test_what_comes_from_the_panels_pays_no_network_charge():
    price = [50.0] * 48 + [80.0] * 48
    net = plan.Charge(np.zeros(96, np.int64), np.full(96, 0.04), np.zeros(5))
    limits = np.full(5, 50.0)
    sun = np.r_[np.full(48, 10.0), np.zeros(48)]
    assert day_plan(price, sun * 0, limits=limits, net=net).given.max() == 0  # the charge eats the difference
    made = day_plan(price, sun, limits=limits, net=net)
    assert made.taken.max() == 0 and made.stored.sum() * plan.STEP == pytest.approx(plan.KWH / plan.WAY)
    assert (made.stored + made.direct <= sun + 1e-6).all()


def test_the_connection_is_shared_and_nothing_is_sold_below_zero():
    price = np.r_[np.full(32, -30.0), np.full(32, 20.0), np.full(32, 100.0)]
    made = day_plan(price, np.full(96, 45.0), way_out=50.0)
    out = made.given + made.direct
    assert out.max() <= 50 + 1e-6 and made.direct[:32].max() == pytest.approx(0, abs=1e-6)
    assert out[64:].min() == pytest.approx(50) and made.given[64:].max() == pytest.approx(5)
    assert not ((made.taken + made.stored > plan.TINY) & (made.given > plan.TINY)).any()


# ------------------------------------------------------------------ the year
@pytest.fixture
def few(short, monkeypatch):  # noqa: F811
    monkeypatch.setattr(battery, "HOURS", (2,))
    monkeypatch.setattr(battery, "GRIDS", {"lv": 1, "mv_free": None})


def test_each_step_apart_and_the_battery_alone_is_that_of_the_page_without_panels(few):
    first = LAST - dt.timedelta(days=19)
    of = rows(first, LAST, price)
    body = solar.compute(of, *sky(first, LAST), LAST, TODAY)
    assert (body["days"], body["missing"], body["rules"]) == (10, [], "2024")
    assert [c["solar"] for c in body["cases"]] == [round(r, 4) for r in solar.RATIOS] * 2
    without = {c["grid"]: c for c in battery.compute(of, LAST, TODAY)["about"]["cases"] if c["strategy"] == "published"}
    panels = body["panels"]
    assert sum(m["income"] for m in panels["months"]) == pytest.approx(panels["sold"], abs=0.01)
    for grid in battery.GRIDS:
        mine = [c for c in body["cases"] if c["grid"] == grid]
        assert solar.left(mine[0]) == pytest.approx(solar.left(without[grid]), abs=0.001)
        assert mine[0]["stored_kwh"] == mine[0]["direct_kwh"] == 0
        more = [solar.left(c) - solar.left(mine[0]) - c["solar"] * panels["sold"] for c in mine]
        assert min(more) >= -0.002  # sharing never costs, as long as the connection is as large as the larger
        assert more[3] > 0.01 if grid == "lv" else True
        for c in mine:
            given = c["solar"] * panels["yield_kwh"]
            assert c["stored_kwh"] + c["direct_kwh"] <= given * 1.001 + 0.05


def test_the_straight_line_between_two_ratios_is_near_the_direct_reckoning(few):
    first = LAST - dt.timedelta(days=19)
    proof = solar.compute(rows(first, LAST, price), *sky(first, LAST), LAST, TODAY)["proof"]
    assert proof["solar"] not in solar.RATIOS
    assert proof["between"] == pytest.approx(proof["direct"], rel=0.02)
    assert proof["between"] <= proof["direct"] + 0.02  # more panels are worth less and less: the line lies below


def test_a_day_without_radiation_or_price_is_left_out_on_all_sides(few, monkeypatch):
    monkeypatch.setattr(battery, "MISSING", 2)
    monkeypatch.setattr(solar, "RATIOS", (0.0, 1.0))
    first = LAST - dt.timedelta(days=19)
    of, (whole, of_sky) = rows(first, LAST, price), sky(first, LAST)
    of = of[of["ts"] != battery.bounds(dt.date(2026, 6, 15))[0]]
    whole = whole[whole.index != pd.Timestamp("2026-06-17T10:00Z")]
    body = solar.compute(of, whole, of_sky, LAST, TODAY)
    assert body["missing"] == ["2026-06-15", "2026-06-17"] and body["days"] == 8
    monkeypatch.setattr(battery, "MISSING", 1)
    assert "cases" not in solar.compute(of, whole, of_sky, LAST, TODAY)


# ------------------------------------------------------------------ the job and the answer
def test_the_job_rests_and_a_run_that_fails_leaves_the_last_results(few, twin, monkeypatch):  # noqa: F811
    monkeypatch.setattr(solar, "RATIOS", (0.0, 2 / 15, 1.0))
    monkeypatch.setattr(deps, "resolve", lambda conn, session_cookie=None, bearer=None, ip=None: Access())
    today = dt.datetime.now(battery.ZONE).date()
    last = today - dt.timedelta(days=4)
    first = last - dt.timedelta(days=22)
    with twin.connect() as conn:
        place = conn.execute("SELECT entity_id FROM entity ORDER BY 1 LIMIT 1").fetchone()[0]
        number = {}
        for key, name in (
            (battery.PRICE, "energy_charts"),
            (solar.STATION.whole, "arso_meteo"),
            (solar.STATION.sky, "arso_meteo"),
        ):
            source = conn.execute(
                "INSERT INTO source (name, title, domain, access_class) VALUES (%s, 'x', 'energy', 'public') "
                "ON CONFLICT (name) DO UPDATE SET access_class = 'public' RETURNING source_id",
                [name],
            ).fetchone()[0]  # fmt: skip
            number[key] = conn.execute(
                "INSERT INTO series (key, source_id, entity_id, access_class) VALUES (%s, %s, %s, 'public') "
                "ON CONFLICT (key) DO UPDATE SET access_class = 'public' RETURNING series_id",
                [key, source, place],
            ).fetchone()[0]

        def fill(key, times, values):
            with conn.cursor() as cur:
                cur.executemany(
                    "INSERT INTO obs (series_id, ts, value) VALUES (%s, %s, %s)",
                    [(number[key], t.to_pydatetime(), float(v)) for t, v in zip(times, values, strict=True)],
                )

        of = rows(first, today - dt.timedelta(days=1), price)  # the prices go on for longer than the archive
        whole, of_sky = sky(first, last)
        fill(battery.PRICE, of["ts"], of["value"])
        fill(solar.STATION.whole, whole.index, whole)
        fill(solar.STATION.sky, of_sky.index, of_sky)
        store.replace(conn, {"about": {"key": "x"}})
        conn.commit()
        assert TestClient(create_app(listen=False)).get(f"{V1}/battery/solar").status_code == 404
        assert solar.refresh(conn, Access.system(), today).startswith(f"solar: 10 days to {last}, rules of ")
        conn.commit()
        body = ok(TestClient(create_app(listen=False)).get(f"{V1}/battery/solar"), models.BatterySolar)
        assert body["last_day"] == last.isoformat() and len(body["cases"]) == 6
        assert {"size", "solar_price", "lifetime"} <= {d["code"] for d in body["defaults"]}
        assert [d["value"] for d in body["defaults"] if d["code"] in ("size", "battery_price")] == [1500, 130]
        assert {o["code"] for o in body["open"]} == {"least_power", "levies", "free_years", "own_use"}
        assert solar.refresh(conn, Access.system(), today) == "solar: reckoned 0 days ago, again after 28"
        store.replace(conn, {"about": {"key": "y"}})  # the job of the battery alone leaves it where it is
        assert store.part(conn, "solar") and store.part(conn, "about")["body"] == {"key": "y"}
        conn.execute("UPDATE battery_result SET computed_at = now() - interval '40 days' WHERE part = 'solar'")
        assert solar.refresh(conn, Access.system(), today) == f"solar: nothing new since {last}"
        conn.execute(
            "DELETE FROM obs WHERE series_id = %s AND ts BETWEEN %s AND %s",
            [number[solar.STATION.whole], battery.bounds(last - dt.timedelta(days=6))[0], battery.bounds(last - dt.timedelta(days=3))[0]],
        )  # fmt: skip
        with pytest.raises(RuntimeError, match="the last results stay"):
            solar.refresh(conn, Access.system(), today, force=True)
        assert store.part(conn, "solar")["body"]["days"] == 10 and store.part(conn, "about")
        conn.execute("UPDATE series SET access_class = 'restricted' WHERE key = %s", [solar.STATION.sky])
        conn.commit()
        assert TestClient(create_app(listen=False)).get(f"{V1}/battery/solar").status_code == 404


def test_the_starting_values_say_what_they_stand_on():
    of = {d["code"]: d for d in SOLAR_DEFAULTS}
    assert (of["solar_size"]["value"], of["size"]["value"], of["battery_price"]["value"]) == (200, 1500, 130)
    assert (
        of["solar_price"]["value"] == 850
        and of["solar_price"]["estimate"]
        and "undated" in of["solar_price"]["basis_en"]
    )
    assert all(d["low"] <= d["value"] <= d["high"] and d["basis_en"] and d["basis_sl"] for d in SOLAR_DEFAULTS)
    assert {d["code"]: d["value"] for d in DEFAULTS}["size"] == 500  # the page without panels stays as it is
    assert of["size"]["value"] and round(200 / 1500, 4) in [round(r, 4) for r in solar.RATIOS]
    assert all(o["en"] and o["sl"] for o in OPEN)
