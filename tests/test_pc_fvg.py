"""Rivers and sea across the Italian border (``ingest/pc_fvg.py``). The fixture is cut from answers of the API."""

import json
from pathlib import Path

import pandas as pd
import pytest

from soca_fm import semantics
from soca_fm.ingest import cli, common, pc_fvg
from soca_fm.ingest.contract import default_options
from soca_fm.registry import normalise

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "pc_fvg" / "answers.json").read_text("utf-8"))
STATIONS = {s["id"]: s for s in FIXTURE["stations"]}


def read(measures=None):
    df, metas = pc_fvg.parse_measures(FIXTURE["measures"] if measures is None else measures, STATIONS)
    return df.set_index(["series_id", "timestamp"])["value"], {m.series_id: m.record() for m in metas}


def test_values_units_and_time():
    values, metas = read()
    at = pd.Timestamp("2026-12-22 13:15", tz="UTC")
    assert values["pc_fvg:165:discharge_m3s", at] == 55.8
    assert values["pc_fvg:165:water_level_cm", at] == 277.0  # 2.77 m
    m = metas["pc_fvg:165:discharge_m3s"]
    assert (m["station_name"], m["unit"], m["time_source"]) == ("Savogna d'Isonzo", "m3/s", "feed")
    assert (m["lat"], m["lon"], m["country"], m["kind"]) == (45.900513, 13.568542, "IT", "surface")
    assert m["river"] == "Vipacco (Vipava)"  # not the Soča, whatever the place is called


def test_a_tide_gauge_has_one_sea_level_and_a_river_its_own_temperature():
    values, metas = read()
    keys = set(values.index.get_level_values(0))
    assert "pc_fvg:502:sea_level_igm_cm" in keys and "pc_fvg:502:water_level_cm" not in keys  # the local zero
    assert "pc_fvg:192:water_temp_c" in keys and "pc_fvg:533:sea_temp_c" in keys
    assert metas["pc_fvg:502:sea_level_igm_cm"]["kind"] == "sea"
    # a tide gauge that is not in the list is known by its sensor
    new = [{**m, "station_id": 9999} for m in FIXTURE["measures"] if m["station_id"] == 502]
    assert set(read(new)[0].index.get_level_values(0)) == {"pc_fvg:9999:sea_level_igm_cm"}
    buoy = [{**m, "station_id": 9998} for m in FIXTURE["measures"] if m["sensor_id"] == 50]
    assert {m["kind"] for m in read(buoy)[1].values()} == {"sea"}


def test_missing_values_and_other_sensors_are_left_out():
    m = FIXTURE["measures"][0]
    values, metas = read([{**m, "value": None}, {**m, "sensor_id": 48}])
    assert values.empty and not metas


def test_a_gauge_carries_its_river_as_the_gauges_of_arso_do():
    record = {
        "source": "pc_fvg",
        "series_id": "pc_fvg:165:discharge_m3s",
        "variable": "discharge_m3s",
        "station_id": "165",
    }
    place = normalise.normalise("pc_fvg", {**record, "river": "Vipacco (Vipava)"}).place
    assert dict(place.attrs) == {"country": "IT", "water_body": "Vipacco (Vipava)"}
    assert dict(normalise.normalise("pc_fvg", record).place.attrs) == {"country": "IT"}  # not known: not said


def test_a_buoy_that_came_as_a_river_gauge_is_in_the_sea_and_keeps_its_key():
    """Mambo 1 off Trieste was the warmest "river"."""
    buoy = [{**m, "station_id": 639} for m in FIXTURE["measures"] if m["station_id"] == 192 and m["sensor_id"] == 22]
    values, metas = read(buoy)
    assert buoy and set(metas) == {"pc_fvg:639:water_temp_c"} and metas["pc_fvg:639:water_temp_c"]["kind"] == "sea"
    n = normalise.normalise("pc_fvg", {"source": "pc_fvg", **metas["pc_fvg:639:water_temp_c"]})
    assert (n.place.kind, n.quantity_code, n.needs_review) == ("sea", "sea_temperature", False)
    # Porto Buso is silent: its record still says surface. Its level has a zero of its own
    old = {"source": "pc_fvg", "series_id": "pc_fvg:633:water_level_cm", "variable": "water_level_cm", "unit": "cm",
           "station_id": "633", "kind": "surface"}  # fmt: skip
    n = normalise.normalise("pc_fvg", old)
    assert (n.place.kind, n.quantity_code) == ("sea", "water_level")
    assert not pc_fvg.COAST & (pc_fvg.SEA | set(pc_fvg.RIVERS))


def test_every_series_has_a_meaning_and_a_place():
    values, metas = read()
    table = semantics.rows()
    got = {}
    for key, m in metas.items():
        n = normalise.normalise("pc_fvg", {"source": "pc_fvg", **m}, table)
        assert not n.needs_review, (key, n.review)
        assert n.place.scheme == "pc_fvg" and not n.official  # not a gauge of the Slovenian network
        got[n.variable] = (n.quantity_code, n.unit, n.place.kind)
        for v in values[key]:
            assert n.meta["valid_min"] <= v <= n.meta["valid_max"]
    assert got["discharge_m3s"] == ("discharge", "m3/s", "hydro")
    assert got["sea_level_igm_cm"] == ("sea_level_igm", "cm", "sea")  # another zero than Koper's sea_level
    assert {v[0] for v in pc_fvg.VARS.values()} | {"sea_temp_c"} == {r[1] for r in table[0] if r[0] == "pc_fvg"}


class Fake(pc_fvg.Gauges):
    """Answers from the fixture; every request is noted."""

    def __init__(self, clock="2026-12-22 13:34:00"):
        super().__init__(session=object())
        self.clock, self.asked, self.broken = pd.Timestamp(clock, tz="UTC"), [], False

    def now(self):
        return self.clock

    def _get(self, path, params=None):
        self.asked.append((path, params))
        if self.broken:
            raise RuntimeError("down")
        if path == "/stations":
            return {"stations": FIXTURE["stations"]}
        sensor = int(path.split("/")[2])
        found = [m for m in FIXTURE["measures"] if m["sensor_id"] == sensor and m["dt"] >= params["from"]]
        return {"measures": found[params["offset"] : params["offset"] + params["last"]]}


@pytest.fixture
def raw(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(common, "PROVENANCE_DIR", tmp_path / "provenance")
    monkeypatch.setattr(common, "OUTBOX_DIR", tmp_path / "outbox")
    return tmp_path / "raw"


def test_a_poll_asks_only_for_what_is_new_and_near_the_border(raw):
    p = Fake()
    assert p.run(["gauges"], once=True)["gauges"] > 0
    asked = [q for path, q in p.asked if path != "/stations"]
    assert len(asked) == 4 and {q["from"] for q in asked} == {"2026-12-22 12:34:00"}
    assert all(q["min_lon"] == 13.2 and q["max_lat"] == 46.6 for q in asked)
    p.asked.clear()
    p.clock += pd.Timedelta(minutes=15)
    p.run(["gauges"], once=True)
    assert [path for path, _ in p.asked if path == "/stations"] == []  # the names: once a day
    assert {q["from"] for _, q in p.asked} == {"2026-12-22 12:34:00"}  # an hour before the last good poll


def test_after_an_outage_the_gap_is_asked_for_but_never_the_archive(raw):
    p = Fake()
    p.run(["gauges"], once=True)
    p.broken, p.clock = True, p.clock + pd.Timedelta(hours=5)
    assert p.run(["gauges"], once=True) == {"gauges": -1}
    assert p.since("gauges") == pd.Timestamp("2026-12-22 12:34", tz="UTC")  # a failed poll does not count
    p.clock += pd.Timedelta(days=30)
    assert p.since("gauges") == p.clock - pc_fvg.CATCH_UP


def test_pages_are_followed_to_the_end(raw, monkeypatch):
    monkeypatch.setattr(pc_fvg, "PAGE", 2)
    p = Fake()
    whole = [
        m
        for m in FIXTURE["measures"]
        if m["sensor_id"] in pc_fvg.SENSORS["gauges"] and m["dt"] >= "2026-12-22 12:34:00"
    ]
    assert len(json.loads(p.fetch("gauges"))) == len(whole)


def test_an_answer_that_is_not_ok_is_an_error(monkeypatch):
    class Answer:
        def raise_for_status(self): ...
        def json(self):
            return {"result": "KO"}

    monkeypatch.setattr(pc_fvg, "fetch", lambda *a, **k: Answer())
    with pytest.raises(ValueError, match="KO"):
        pc_fvg.Gauges(session=object())._get("/stations")


def test_the_job_is_a_loop_and_a_dry_run_asks_nobody(monkeypatch):
    monkeypatch.setattr(pc_fvg, "Gauges", lambda *a: pytest.fail("a dry run asks nobody"))
    assert pc_fvg.run("live", default_options(pc_fvg.SPEC, dry_run=True)) == []
    products, opts = cli.parse_command(pc_fvg, ["live", "--once"])
    assert products == ["live"] and opts.once
