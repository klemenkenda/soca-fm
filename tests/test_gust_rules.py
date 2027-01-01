"""Alerts for measured wind gusts (D-240): whose limits hold, and that a false spike opens nothing. Made-up values."""

import csv

import pandas as pd
import pytest

from soca_fm.rules import cap, evaluate, gusts, notify, table
from test_rules import MIN, T0, Store

RULES = {r.code: r for r in table.read() if r.code.startswith(gusts.RULES)}


def station(key, **more):
    return evaluate.Series(
        **{"series_id": 1, "key": f"arso:obs:{key}:ffmax_val", "source": "arso_live", "quantity": "wind_speed",
           "variable": "ffmax_val", "quantity_name": "Wind speed", "unit": "m/s", "quantity_unit": "m/s",
           "official": True, "statistic": "instant", "period": None, "time_label": "instant", **more}
    )  # fmt: skip


def limits(key, **more):
    s = station(key, **more)
    return {
        c: round(x * 3.6, 6)
        for c, r in RULES.items()
        if evaluate.applies(r, s) and (x := evaluate.threshold_of(r, s)) is not None
    }


def test_the_limits_are_those_that_were_agreed():
    area, own = (
        lambda w, a: {"gust_area_warning": w, "gust_area_alarm": a},
        lambda w, a: {"gust_own_warning": w, "gust_own_alarm": a},
    )
    assert limits("BOVEC") == area(70, 90)
    assert limits("PORTOROZ_SECOVLJE") == area(80, 100)
    assert limits("PODNANOS") == own(100, 130)
    assert limits("KREDA-ICA") == own(155, 165)
    assert limits("KANIN") == {} and limits("NOWHERE") == {}  # no history; a station nobody put into the table
    assert limits("BOVEC", variable="ffavg_val") == {}  # the mean wind is not held to the limits of gusts
    for place, x in gusts.read().items():  # a station's own limits never lie below those inland
        assert x.kmh["warning"] >= 70 and x.kmh["alarm"] >= 90, place


def test_a_gust_out_of_proportion_to_the_mean_wind_is_no_gust():
    at = pd.date_range("2026-12-19T10:00Z", periods=4, freq="30min")
    gust = pd.DataFrame({"ts": at, "value": [24.0, 25.0, 26.0, 27.0]})
    mean = pd.DataFrame({"ts": at[:3], "value": [4.0, 4.1, 9.0]})
    assert list(evaluate.supported(gust, mean, 6)["value"]) == [24.0, 26.0]  # 25 is over 6 x 4.1; the last has no mean
    mean["value"] = [3.9, 0.0, 9.0]
    assert list(evaluate.supported(gust, mean, 6)["value"]) == [26.0]


@pytest.mark.parametrize(
    "row, word",
    [
        ("X,X,coast,,,", "not above"),
        ("X,X,inland,80,,", "both or none"),
        ("X,X,inland,120,100,", "do not rise"),
        ("inland,X,,70,90,", "twice"),
    ],
)
def test_a_wrong_row_of_the_limits_is_named(tmp_path, row, word):
    path = tmp_path / "gusts.csv"
    path.write_text(f"{','.join(gusts.COLUMNS)}\ninland,Inland,,70,90,\n{row}\n", encoding="utf-8")
    with pytest.raises(ValueError, match=word):
        gusts.read(path)


def test_the_new_columns_are_checked(tmp_path):
    rows = list(csv.DictReader(table.TABLE.open(encoding="utf-8", newline="")))
    gust = next(r for r in rows if r["code"] == "gust_area_warning")
    for change, word in (({"against": "ffavg_val"}, "against"), ({"clear": "a while"}, "time span"), ({"value_from": "gusts:mine.warning"}, "value_from")):  # fmt: skip
        path = tmp_path / "rules.csv"
        with path.open("w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, table.COLUMNS)
            w.writeheader()
            w.writerow({**gust, **change})
        with pytest.raises(ValueError, match=word):
            table.read(path)


@pytest.fixture
def store(db_schema):
    s = Store(db_schema)
    try:
        yield s
    finally:
        s.conn.close()


def wind(store, code):
    """The gusts and the mean wind of a station."""
    keys = [f"arso:obs:{code}:{v}" for v in ("ffmax_val", "ffavg_val")]
    store.series(keys[0], "arso_live", "wind_speed")
    store.series(keys[1], "arso_live", "wind_speed", at=keys[0])
    store.conn.execute("UPDATE series SET variable = split_part(key, ':', 4) WHERE key = ANY(%s)", [keys])
    return keys


def test_a_gust_opens_an_alert_that_ends_after_three_calm_hours(store):
    gust, mean = wind(store, "BOVEC")
    store.put(mean, [(m, 9) for m in range(0, 301, 30)])
    store.put(gust, [(0, 15), (30, 20)])  # 72 km/h
    store.run(31)
    (a,) = store.alerts()
    assert (a["rule"], a["state"], a["opened_at"]) == ("gust_area_warning", "open", T0 + 30 * MIN)
    assert ": Wind gust above the project's own limit" in a["title"] and a["text"].startswith("Above 70 km/h.")
    store.put(gust, [(60, 10), (90, 12), (120, 11), (150, 12), (180, 10)])
    store.run(181)
    assert store.alerts()[0]["state"] == "open"  # two hours below are not yet the end
    store.put(gust, [(210, 9), (240, 9)])
    store.run(241)
    (a,) = store.alerts()
    assert a["state"] == "closed" and a["closed_at"] == T0 + 60 * MIN


def test_the_mean_wind_alone_a_spike_and_a_known_fault_open_nothing(store):
    (gust, mean), (sea, sea_mean) = wind(store, "BOVEC"), wind(store, "PORTOROZ_SECOVLJE")
    store.put(mean, [(0, 30), (30, 3)])
    store.put(gust, [(30, 40)])  # 144 km/h in a mean wind of 11
    store.put(sea_mean, [(0, 10), (30, 10)])
    store.put(sea, [(0, 34.1), (30, 34.1)])  # what this station sends in error, whatever the mean says
    store.run(31)
    assert store.alerts() == []
    store.put(sea, [(60, 34.2)])
    store.put(sea_mean, [(60, 10)])
    store.run(61)
    assert {a["rule"] for a in store.alerts()} >= {"gust_area_alarm"}


def test_a_message_says_the_gust_in_kmh_and_whose_limit_it_is():
    at = T0.to_pydatetime()
    a = {"alert_id": 7, "class": "hazard", "level": "warning", "state": "open", "rule": "gust_area_warning",
         "title": "Example: Wind gust above the project's own limit for a strong gust in this area", "text": "",
         "place": "Example", "quantity": "wind_speed", "quantity_en": "Wind speed", "quantity_sl": "Hitrost vetra",
         "unit": "m/s", "label_en": RULES["gust_area_warning"].label_en, "label_sl": RULES["gust_area_warning"].label_sl,
         "opened_at": at, "closed_at": None, "last_ts": at, "peak_ts": at, "last_value": 15.0, "peak_value": 25.0,
         "evidence": {"threshold": 70 / 3.6}, "basis": RULES["gust_area_warning"].basis, "basis_url": None}  # fmt: skip
    subject, body = notify.render(a, "opened", "sl")
    assert "Example: Sunek vetra: lastna meja projekta" in subject
    assert "90 km/h" in body and "Meja: 70 km/h" in body and "m/s" not in body
    assert gusts.in_words(gusts.in_words(a)) == gusts.in_words(a) and a["unit"] == "m/s"
    said = cap.message({**a, "lon": 14.5, "lat": 46.0, "escalated_from_at": None}, {k: notify.render(a, "opened", k) for k in ("sl", "en")}).decode()  # fmt: skip
    assert "<value>70 km/h</value>" in said.replace("cap:", "").replace("ns0:", "")
    for r in RULES.values():
        assert "not limits of ARSO" in r.basis and "project" in r.label_en
