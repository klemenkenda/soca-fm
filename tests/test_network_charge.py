"""The time blocks of the network charge (D-191): hours, tariffs, the usual day. Load and price are invented."""

import datetime as dt

import numpy as np
import pandas as pd
import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient
from test_api import V1, ok, twin  # noqa: F401  (fixtures)

from soca_fm import network_charge as charge
from soca_fm.api import deps, models
from soca_fm.api.access import Access
from soca_fm.api.app import create_app


def test_every_kind_of_day_has_a_block_for_each_hour():
    for code, kinds in charge.RULES.items():
        assert set(kinds) == set(charge.KINDS)
        for hours in kinds.values():
            assert len(hours) == 24 and set(hours) <= set("12" if code == "before" else "12345")
    first = charge.RULES["2024"]
    assert [h for h in range(24) if first["winter_work"][h] == "1"] == [*range(7, 14), *range(16, 20)]
    # until 2026 a day off, and the low season, is each one block cheaper
    for kind, step in (("winter_off", 1), ("summer_work", 1), ("summer_off", 2)):
        assert [int(b) - step for b in first[kind]] == [int(b) for b in first["winter_work"]]
    then = charge.RULES["2027"]
    assert [h for h in range(24) if then["winter_work"][h] == "1"] == [*range(6, 12), *range(17, 20)]
    assert "2" not in then["summer_work"] and all(len(set(then[k])) == 2 for k in ("winter_off", "summer_off"))


def test_what_is_billed_is_not_always_what_the_list_shows():
    power = {(y, m): charge.billed(y, m)[0][0] for y in charge.BILLED for m in range(1, 13)}
    assert power[2025, 1] == power[2025, 2] == charge.billed(2025, 1)[1][0] == 0.91224  # by law
    assert power[2025, 3] == 3.4225 and power[2025, 12] == 1.71126  # half of it
    assert power[2026, 1] == 1.71126 and power[2026, 11] == 2.67611
    assert power[2027, 1] == 2.26759 and power[2027, 12] == 2.91547
    assert charge.billed(2025, 1)[0][1] == 0.01998  # the law did not change the price of a kWh


def test_the_calendar_knows_the_days_free_of_work():
    assert charge.kind_of(dt.date(2026, 12, 25)) == "winter_off" and charge.kind_of(dt.date(2026, 4, 6)) == "summer_off"
    assert (
        charge.kind_of(dt.date(2026, 12, 23)) == "winter_work" and charge.kind_of(dt.date(2026, 3, 2)) == "summer_work"
    )
    for of in charge.tariff()["billed"]:
        assert sum(m["work"] + m["off"] for m in of["months"]) == 365


@pytest.fixture
def frame():
    times = pd.date_range("2024-12-31 23:00", "2025-12-31 22:00", freq="h", tz="UTC")
    hour = times.tz_convert(charge.ZONE).hour
    use = pd.Series(1000.0, times).where(hour != 12, 1400)
    sun = pd.Series(0.0, times).where(hour != 12, 700)
    use.iloc[5] = 127  # an error of the source
    return pd.DataFrame({charge.USE: use, charge.SOLAR: sun, charge.WIND: np.nan, charge.PRICE: 50.0})


def test_what_the_grid_brings_in_is_use_less_sun_and_the_highest_hours_are_counted_by_block(frame):
    frame.loc[frame.index[(frame[charge.USE] == 1400)][:100], charge.USE] = 5000  # noon in January to April
    (year,) = charge.usual(frame)
    assert year["year"] == 2025 and [d["kind"] for d in year["days"]] == list(charge.KINDS)
    summer = next(d for d in year["days"] if d["kind"] == "summer_work")
    assert (summer["use"][12], summer["grid"][12], summer["grid"][3]) == (1400, 700, 1000)
    days = [d.date() for d in pd.date_range("2025-01-01", periods=100)]
    working = sum(charge.kind_of(d) == "winter_work" for d in days)
    assert year["hits"]["grid"] == {"2024": working, "2027": 0}  # 12 to 13 h is in block 1 only until 2026


def test_hours_marked_at_the_source_are_left_out_of_the_load(frame, monkeypatch):
    odd = frame.index[1000]
    frame.loc[odd, charge.USE] = 9000
    found = {k: {"series_id": i, "source_id": 1} for i, k in enumerate(charge.KEYS)}
    monkeypatch.setattr(charge.registry, "series_of_keys", lambda conn, access, keys: found)
    monkeypatch.setattr(charge.registry, "newest", lambda conn, access, key: None)
    monkeypatch.setattr(charge, "_hours", lambda *a: frame.copy())
    seen = []
    monkeypatch.setattr(charge, "usual", lambda f: seen.append(f) or [])
    for marks in ([], [(charge.USE, odd.to_pydatetime())]):
        monkeypatch.setattr(charge.registry, "marked", lambda conn, access, keys, flag, first, end, m=marks: m)
        body, _ = charge.years(None, None, dt.date(2026, 1, 1))
        assert body["left_out"] == len(marks)
    assert seen[0].loc[odd, charge.USE] == 9000 and pd.isna(seen[1].loc[odd, charge.USE])
    assert seen[1].loc[odd, charge.SOLAR] == frame.loc[odd, charge.SOLAR]


def test_a_year_that_has_just_begun_is_not_shown(frame):
    assert charge.usual(frame.iloc[: 24 * 200]) == []


def test_the_answer_without_load_still_has_the_tariffs(twin, monkeypatch):  # noqa: F811
    monkeypatch.setattr(deps, "resolve", lambda conn, session_cookie=None, bearer=None, ip=None: Access())
    body = ok(TestClient(create_app(listen=False)).get(f"{V1}/network-charge"), models.NetworkCharge)
    assert body["years"] == [] and [r["code"] for r in body["rules"]] == ["before", "2024", "2027"]
    assert [b["rules"] for b in body["billed"]] == ["2024", "2024", "2027"]


def test_the_page_uses_nothing_that_is_closed():
    assert all(k.startswith("ec:si:") for k in charge.KEYS)
