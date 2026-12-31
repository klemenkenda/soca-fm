"""The fuel price snapshot on the poller base (offline)."""
import gzip
import json

import pandas as pd
import pytest

from soca_fm.api import shape
from soca_fm.ingest import cli, common, goriva_si as G
from soca_fm.registry.normalise import normalise
from soca_fm.registry.series_names import PETROL, fuel_rank, slovenian
from soca_fm.rules import notify

STATION = {"pk": 7, "name": "Petrol Kranj", "address": "Cesta 1", "zip_code": "4000", "lat": 46.24, "lng": 14.36,
           "franchise": 1, "prices": {"95": 1.5, "dizel": None}}


class Site:
    def get(self, url, **kw):
        js = [{"pk": 1, "name": "Petrol"}] if "franchise" in url else {"results": [STATION], "next": None}
        return type("R", (), {"json": lambda s: js, "raise_for_status": lambda s: None})()


@pytest.fixture
def raw(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "RAW_DIR", tmp_path)
    monkeypatch.setattr(common, "PROVENANCE_DIR", tmp_path / "_prov")
    monkeypatch.delenv("SOCA_FM_NO_COMPACT", raising=False)
    return tmp_path / "goriva"


def poller(when):
    p = G.Snapshot(Site())
    p.now = lambda: pd.Timestamp(when, tz="UTC")
    return p


def test_snapshot_is_staged_then_one_table_per_day(raw):
    assert poller("2026-12-19 15:10").run(once=True) == {"snapshot": 1}
    assert [p.name for p in (raw / "_polls" / "20261219").glob("*")] == ["snapshot_151000.parquet"]
    kept = raw / "files" / "snapshot" / "20261219" / "search_20261219T1510.json.gz"         # the name as before
    assert json.loads(gzip.decompress(kept.read_bytes()))["results"][0]["pk"] == 7
    meta = [json.loads(x) for x in (raw / "series.jsonl").read_text(encoding="utf-8").splitlines()]
    assert meta[0]["series_id"] == "goriva:7:95:snapshot" and meta[0]["time_source"] == "fetch"
    assert meta[0]["franchise"] == "Petrol" and meta[0]["daily_series"] == "goriva:7:95"

    poller("2026-12-20 15:10").run(once=True)
    day = pd.read_parquet(common.out_path("goriva", "snapshot_20261219"))
    assert list(day["series_id"]) == ["goriva:7:95:snapshot"] and day["value"].iloc[0] == 1.5
    assert day["timestamp"].iloc[0] == day["fetched"].iloc[0] == pd.Timestamp("2026-12-19 15:10", tz="UTC")
    assert day["quality_flag"].isna().all()


def test_the_scheduled_command_still_names_the_three_products():
    products, opts = cli.parse_command(G, ["--what", "history,wob,snapshot"])
    assert products == ["history", "wob", "snapshot"]
    assert G.run("snapshot", cli.parse_command(G, ["snapshot", "--dry-run"])[1]) == []


NAMES = {  # key, variable: the name in English and in Slovenian
    ("goriva:7:95", "price_95"): ("Fuel price, 95, by day", "Cena goriva 95, po dnevih"),
    ("goriva:7:95:snapshot", "price_95"): ("Fuel price, 95", "Cena goriva 95"),
    ("goriva:7:98", "price_98"): ("Fuel price, 98, by day", "Cena goriva 98, po dnevih"),
    ("goriva:7:100", "price_100"): ("Fuel price, 100, by day", "Cena goriva 100, po dnevih"),
    ("goriva:7:dizel", "price_dizel"): ("Fuel price, diesel, by day", "Cena goriva dizel, po dnevih"),
    ("goriva:7:dizel-premium", "price_dizel-premium"): ("Fuel price, diesel premium, by day", "Cena goriva dizel premium, po dnevih"),
    ("goriva:7:hvo", "price_hvo"): ("Fuel price, HVO, by day", "Cena goriva HVO, po dnevih"),
    ("goriva:7:KOEL", "price_KOEL"): ("Fuel price, heating oil, by day", "Cena kurilnega olja, po dnevih"),
    ("goriva:7:avtoplin-lpg", "price_avtoplin-lpg"): ("Fuel price, LPG, by day", "Cena avtoplina (LPG), po dnevih"),
    ("goriva:7:cng", "price_cng"): ("Fuel price, CNG, by day", "Cena stisnjenega zemeljskega plina (CNG), po dnevih"),
    ("goriva:7:lng", "price_lng"): ("Fuel price, LNG, by day", "Cena utekočinjenega zemeljskega plina (LNG), po dnevih"),
    ("goriva:7:e85", "price_e85"): ("Fuel price, e85, by day", "Cena goriva e85, po dnevih"),  # a code nobody knows yet
    ("goriva:si:median:dizel", "price_dizel"): ("Median fuel price in Slovenia, diesel", "Cena goriva dizel, mediana v Sloveniji"),
    ("goriva:si:n_stations:KOEL", "n_stations_KOEL"): ("Petrol stations with a price, heating oil", "Število črpalk s ceno, kurilno olje"),
    ("wob:si:95:with_tax", "price_with_tax"): ("Fuel price, 95, with taxes (EU Oil Bulletin)", "Cena goriva 95 z davki (naftni bilten EU)"),
    ("wob:si:KOEL:wo_tax", "price_wo_tax"): ("Fuel price, heating oil, without taxes (EU Oil Bulletin)", "Cena kurilnega olja brez davkov (naftni bilten EU)"),
}


@pytest.mark.parametrize("key, variable", NAMES)
def test_the_name_of_a_series_says_the_fuel(key, variable):
    name = normalise("goriva", {"series_id": key, "variable": variable, "unit": "EUR/L"}).meta["name"]
    assert (name, slovenian(name)) == NAMES[key, variable]


def test_every_fuel_of_the_connector_has_words():
    assert {*G.WOB_FUELS.values(), *G.PER_KG} <= PETROL.keys()


def test_a_variable_with_series_of_several_names_is_still_told():
    row = {"variable": "price_with_tax", "quantity": "fuel_price", "name": None}
    assert shape.variable(row)["name_sl"] == "Cena goriva z davki (naftni bilten EU)"
    assert shape.variable({**row, "variable": "price_dizel"})["name_sl"] == "Cena goriva dizel"
    assert shape.variable({**row, "variable": "price_day_ahead", "quantity": "electricity_price"})["name"] is None


def test_the_fuels_of_a_station_are_in_the_order_people_look_for():
    codes = ["price_new", "price_KOEL", "price_dizel-premium", "price_100", "price_dizel", "price_95", "price_98"]
    assert sorted(codes, key=fuel_rank) == [f"price_{c}" for c in ("95", "98", "100", "dizel", "dizel-premium", "KOEL", "new")]


def test_an_alert_says_which_fuel():
    a = {"place": "Pumps", "quantity": "fuel_price", "quantity_en": "Fuel price", "quantity_sl": "Cena goriva", "label_sl": "ni novih vrednosti",
         "series_name": "Fuel price, diesel", "title": "Pumps: Fuel price: no new values"}
    assert notify.title(a, "sl") == "Pumps: Cena goriva dizel: ni novih vrednosti"
    assert notify.title(a, "en") == "Pumps: Fuel price, diesel: no new values"
    assert notify.title({**a, "series_name": None}, "sl") == "Pumps: Cena goriva: ni novih vrednosti"
