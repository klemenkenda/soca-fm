"""What a battery earns (D-200): the program, the rules it uses, the job and the answer. All prices are invented."""

import datetime as dt

import numpy as np
import pandas as pd
import pytest

pytest.importorskip("fastapi")
pytest.importorskip("highspy")
from fastapi.testclient import TestClient
from test_api import V1, ok, twin  # noqa: F401  (fixtures)

from soca_fm import battery
from soca_fm import network_charge as charge
from soca_fm.api import deps, models
from soca_fm.api.access import Access
from soca_fm.api.app import create_app
from soca_fm.battery import plan
from soca_fm.battery.defaults import DEFAULTS
from soca_fm.store.queries import battery as store

NEW_YEAR = dt.date(2027, 1, 1)


def rows(first, last, price=lambda t: 40 + 60 * (t.hour >= 17), step="15min"):
    """Prices by the clock in Slovenia, as the store gives them."""
    times = pd.date_range(battery.bounds(first)[0], battery.bounds(last)[1], freq=step, inclusive="left")
    return pd.DataFrame({"ts": times, "value": [float(price(t)) for t in times.tz_convert(battery.ZONE)]})


# ------------------------------------------------------------------ rules and prices
def test_the_rules_and_the_prices_change_on_the_first_of_january():
    assert charge.rules_on(dt.date(2026, 12, 31)) == "2024" and charge.rules_on(NEW_YEAR) == "2027"
    assert charge.rules_on(dt.date(2024, 9, 30)) == "before"
    assert charge.direct(1, 2026, 12)[0] == (3.43287, 0.01432) and charge.direct(1, 2027, 1)[0] == (2.83251, 0.01407)
    assert charge.direct(2, 2026, 1)[0] == (1.87985, 0.01282) and charge.direct(2, 2027, 12)[0] == (2.94295, 0.01224)
    assert all(
        charge.direct(0, y, m) == charge.billed(y, m) for y in (2026, 2027) for m in range(1, 13)
    )  # a household's
    assert charge.direct(1, 2028, 1) == charge.direct(1, 2027, 1)  # until there is a list for it
    times = pd.date_range("2026-07-01", periods=96, freq="15min", tz=battery.ZONE)  # a Wednesday before the change
    old, new = battery.network(times, 1, dt.date(2026, 12, 31)), battery.network(times, 1, NEW_YEAR)
    assert (old.block[13 * 4], new.block[13 * 4]) == (1, 3)  # one o'clock: block 2, then 4
    assert set(charge.RULES["2027"]["summer_work"]) == {"3", "4", "5"}  # so blocks 1 and 2 are paid in four months only
    assert new.power[0] == pytest.approx(2 * 2.83251 + 2 * 3.64180) and new.power[1] == pytest.approx(4 * 2.56402)
    assert new.power[2] == pytest.approx(12 * 0.65238) and old.power[1] > 8 * 1.29


# ------------------------------------------------------------------ the program
def one_day(price, **kw):
    return plan.by_day(np.asarray(price, float) / 1000, np.zeros(96, np.int64), 50.0, 0.0, None, None, **kw)


def test_it_buys_where_the_price_is_low_and_sells_where_it_is_high():
    made = one_day([40] * 48 + [100] * 48)
    assert made.given[:48].max() == 0 and made.taken[48:].max() == 0
    assert made.given.sum() * plan.STEP == pytest.approx(plan.KWH * plan.WAY)  # full once: only one dear stretch
    assert made.taken.sum() * plan.STEP * plan.ROUND_TRIP == pytest.approx(made.given.sum() * plan.STEP)
    assert one_day([50] * 96).taken.max() == 0  # nothing to be had where all hours cost the same


def test_it_is_never_filled_and_emptied_at_once_not_even_when_power_is_paid_for():
    price = np.r_[np.full(48, -100.0), np.full(48, 20.0)]
    plain = plan.solve(price / 1000, np.zeros(96, np.int64), 50.0, 0.0)
    assert ((plain.taken > 1) & (plain.given > 1)).any()  # wasting energy would pay
    made = one_day(price)
    assert not ((made.taken > plan.TINY) & (made.given > plan.TINY)).any()


def test_no_more_than_two_cycles_a_day_and_no_more_power_than_agreed():
    made = one_day(np.tile([0] * 8 + [200] * 8, 6))
    assert made.given.sum() * plan.STEP == pytest.approx(2 * plan.KWH * plan.WAY)
    net = plan.Charge(np.repeat([0, 1], 48), np.zeros(96), np.zeros(5))
    limits = np.array([10.0, 20, 50, 50, 50])
    made = plan.by_day(np.tile([0.0] * 8 + [0.2] * 8, 6), np.zeros(96, np.int64), 50.0, 0.0, net, limits)
    assert made.taken[:48].max() == pytest.approx(10) and made.taken[48:].max() == pytest.approx(20)


def test_the_limits_it_chooses_keep_the_act():
    """At least the share of the year in block 1, and never less in a block than in the one before."""
    by = {y: battery.smallest(dt.date(y, 12, 31)) for y in (2025, 2026, 2027, 2028, 2031)}
    assert by == {2025: 0.15, 2026: 0.15, 2027: 0.20, 2028: 0.25, 2031: 0.25} and battery.smallest(NEW_YEAR) == 0.20
    assert battery.later(dt.date(2026, 12, 31)) == {2027: 0.20, 2028: 0.25} and battery.later(NEW_YEAR) == {2028: 0.25}
    assert battery.later(dt.date(2028, 1, 1)) == {}
    assert battery.raised(np.array([10.0, 12, 40, 50, 50]), 0.25, 50.0).tolist() == [12.5, 12.5, 40, 50, 50]
    days = rows(dt.date(2026, 1, 5), dt.date(2026, 1, 11))
    prices, _ = battery.whole_days(days, dt.date(2026, 1, 5), dt.date(2026, 1, 11))
    share = battery.agreed(prices, 2, 1, dt.date(2026, 12, 23)) * 2 / plan.KWH
    assert share[0] == pytest.approx(battery.smallest(dt.date(2026, 12, 23))) and (np.diff(share) >= 0).all() and share[-1] <= 1


# ------------------------------------------------------------------ days
def test_a_day_with_a_hole_is_named_and_not_filled_and_hourly_prices_count():
    first, last = dt.date(2026, 3, 27), dt.date(2026, 3, 30)  # the 29th has 23 hours
    of = rows(first, last)
    prices, missing = battery.whole_days(of.drop(index=of.index[100]), first, last)
    assert missing == [dt.date(2026, 3, 28)] and len(prices) == 96 + 92 + 96
    hourly, none = battery.whole_days(rows(first, last, step="1h"), first, last)
    assert none == [] and len(hourly) == 96 * 3 + 92 and hourly.iloc[17 * 4 + 3] == 100
    of = rows(first, last, step="1h")
    assert battery.whole_days(of.drop(index=of.index[30]), first, last)[1] == [dt.date(2026, 3, 28)]


# ------------------------------------------------------------------ the job and the answer
@pytest.fixture
def short(monkeypatch):
    """Years of ten days: the job is the same."""
    monkeypatch.setattr(battery, "DAYS", 10)
    monkeypatch.setattr(battery, "MISSING", 1)


def test_the_sums_are_those_of_the_days_and_a_gap_is_told(short):
    last = dt.date(2026, 12, 22)
    of = rows(last - dt.timedelta(days=19), last)
    gap = battery.bounds(dt.date(2026, 12, 18))[0]
    parts = battery.compute(of[of["ts"] != gap], last, dt.date(2026, 12, 23))
    about = parts["about"]
    assert (about["days"], about["missing"], about["whole_year"]) == (9, ["2026-12-18"], True)
    assert (about["rules"], about["rules_since"], about["prices_of"]) == ("2024", "2024-10-01", 2026)
    assert len(about["cases"]) == 24
    by = {(c["hours"], c["grid"], c["strategy"]): c for c in about["cases"]}
    for (hours, grid, strategy), c in by.items():
        assert (c["limits"] is None) == (c["network_power"] == 0) == (grid == "mv_free")
        profit = lambda c: (
            c["sold"] - c["bought"] - c["network_energy"] - c["network_power"] - c["charged_kwh"] * battery.FEE / 1000
        )  # noqa: E731
        if strategy == "published":
            assert profit(c) <= profit(by[hours, grid, "max"]) + 0.001
            days = parts[f"days:{grid}:{hours}"]
            assert len(days) == 9
            assert sum(d["income"] for d in days) == pytest.approx(c["sold"] - c["bought"], abs=0.002)
    after = battery.compute(of, last, NEW_YEAR)["about"]
    assert (after["rules"], after["rules_since"], after["prices_of"]) == ("2027", "2027-01-01", 2027)
    assert (about["first_year"], [s["year"] for s in about["later"]]) == (2026, [2027, 2028])
    assert (after["first_year"], [s["year"] for s in after["later"]]) == (2027, [2028])
    for step in about["later"]:  # each with the powers of its year, where there are any
        assert {c["strategy"] for c in step["cases"]} == {"published"} and len(step["cases"]) == 9
        assert {c["limits"][0] for c in step["cases"]} == {step["smallest_power"]}
        assert all(c["network_power"] >= by[c["hours"], c["grid"], "published"]["network_power"] for c in step["cases"])


def test_too_many_days_without_a_price_give_no_figure(short):
    last = dt.date(2026, 12, 22)
    parts = battery.compute(rows(last - dt.timedelta(days=5), last), last, dt.date(2026, 12, 23))
    assert parts["about"]["whole_year"] is False and parts["about"]["cases"] == [] and list(parts) == ["about"]


def test_the_job_stores_and_the_page_reads(short, twin, monkeypatch):  # noqa: F811
    monkeypatch.setattr(deps, "resolve", lambda conn, session_cookie=None, bearer=None, ip=None: Access())
    today = dt.date(2026, 12, 23)
    with twin.connect() as conn:
        source = conn.execute(
            "INSERT INTO source (name, title, domain, access_class) VALUES ('energy_charts', 'x', 'energy', 'public') "
            "ON CONFLICT (name) DO UPDATE SET access_class = 'public' RETURNING source_id"
        ).fetchone()[0]
        place = conn.execute("SELECT entity_id FROM entity ORDER BY 1 LIMIT 1").fetchone()[0]
        number = conn.execute(
            "INSERT INTO series (key, source_id, entity_id, access_class) VALUES (%s, %s, %s, 'public') "
            "ON CONFLICT (key) DO UPDATE SET access_class = 'public' RETURNING series_id",
            [battery.PRICE, source, place],
        ).fetchone()[0]

        def fill(of):
            with conn.cursor() as cur:
                cur.executemany(
                    "INSERT INTO obs (series_id, ts, value) VALUES (%s, %s, %s)",
                    [(number, t.to_pydatetime(), v) for t, v in zip(of["ts"], of["value"], strict=True)],
                )
            conn.commit()

        fill(rows(dt.date(2026, 11, 28), dt.date(2026, 12, 20)))
        client = TestClient(create_app(listen=False))
        assert client.get(f"{V1}/battery").status_code == 404
        said = battery.refresh(conn, Access.system(), today)
        conn.commit()
        assert said.startswith(
            "10 days to 2026-12-20, rules of 2024-10-01"
        )  # the source is behind: these days are to come
        assert battery.refresh(conn, Access.system(), today) == "nothing new since 2026-12-20"
        client = TestClient(create_app(listen=False))
        body = ok(client.get(f"{V1}/battery"), models.Battery)
        assert body["last_day"] == "2026-12-20" and body["missing"] == [] and len(body["cases"]) == 24
        assert body["first_year"] == 2026 and [s["smallest_power"] for s in body["later"]] == [0.20, 0.25]
        days = ok(client.get(f"{V1}/battery/days?hours=4&grid=mv"), models.BatteryDays)["days"]
        assert len(days) == 10 and days[0]["price"][17] == 100 and min(days[0]["power"]) < 0 < max(days[0]["power"])
        fill(rows(dt.date(2026, 12, 21), dt.date(2026, 12, 22)))
        assert "to 2026-12-22" in battery.refresh(conn, Access.system(), today)  # all days that were missing, at once
        assert "rules of 2027-01-01" in battery.refresh(conn, Access.system(), NEW_YEAR)
        conn.execute("UPDATE series SET access_class = 'restricted' WHERE series_id = %s", [number])
        conn.commit()
        assert TestClient(create_app(listen=False)).get(f"{V1}/battery").status_code == 404


@pytest.mark.parametrize("autocommit", [False, True])
def test_a_write_that_stops_half_way_changes_nothing(db_schema, autocommit):
    with db_schema.connect(autocommit=autocommit) as conn, db_schema.connect(autocommit=True) as reader:
        store.replace(conn, {"about": {"n": 1}, "days:lv:1": [1], "days:lv:2": [1]})
        conn.commit()
        seen = lambda: [
            store.part(reader, p) and store.part(reader, p)["body"] for p in ("about", "days:lv:1", "days:lv:2")
        ]  # noqa: E731

        class Watch(dict):
            def items(self):
                yield "about", {"n": 2}
                assert seen() == [{"n": 1}, [1], [1]]  # written, but nobody else sees it, nor that a part is gone
                yield "days:lv:1", object()  # cannot be stored

        with pytest.raises(TypeError):
            store.replace(conn, Watch.fromkeys(["about", "days:lv:1"]))
        conn.commit()
        assert seen() == [{"n": 1}, [1], [1]]


def test_the_defaults_say_what_is_an_estimate():
    by = {d["code"]: d for d in DEFAULTS}
    assert by["size"]["value"] == 500 and by["battery_price"]["value"] == 174
    assert {c for c, d in by.items() if not d["estimate"]} == {"size", "subsidy"}
    assert all(d["low"] <= d["value"] <= d["high"] and d["basis_en"] and d["basis_sl"] for d in DEFAULTS)
    assert "VAT" in by["battery_price"]["basis_en"] and "DDV" in by["battery_price"]["basis_sl"]
