"""Stations of towns on the platform SensWare (``ingest/sensware.py``). All values are made up: the source is restricted."""

import csv
import json
from pathlib import Path

import pandas as pd
import pytest

from soca_fm import semantics
from soca_fm.ingest import common
from soca_fm.ingest import sensware as sw
from soca_fm.jobs import backup
from soca_fm.registry import entities, normalise
from soca_fm.registry.series_names import slovenian
from soca_fm.registry.sources import ACCESS

ASKED = pd.Timestamp("2026-12-24T12:20:00Z")  # 13:20 at home
UNITS = {code: q.theirs for (code, _), q in sw.QUANTITIES.items()}


def series(station, code, values, step=sw.HOUR, kind=1, **more):
    return {
        "locationId": sw.STATIONS[station].location, "quantityCode": code, "unit": UNITS.get(code, "μg/m3"), "dataClass": kind,
        "displayInterval": step, "sensorData": [{"dateTimeFrom": t, "value": v, "barColor": "#fff"} for t, v in values], **more,
    }  # fmt: skip


def read(station, *items, asked=ASKED):
    df, metas = sw.parse({station: sw.slim(json.dumps(items).encode(), station)}, asked)
    return {(r.series_id.split(":")[2], f"{r.timestamp:%m-%d %H:%M}"): r.value for r in df.itertuples()}, metas


def utc(*said, step=sw.HOUR, asked=ASKED):
    return [None if pd.isna(t) else f"{t:%m-%d %H:%M}" for t in sw.times(list(said), step, asked)]


def test_the_time_is_the_local_beginning_of_the_hour():
    assert utc("2026-12-24T11:00:00", "2026-07-01T11:00:00") == ["12-24 10:00", "07-01 09:00"]
    # summer time begins: 2:00 does not exist
    assert utc("2026-03-29T01:00:00", "2026-03-29T02:00:00", "2026-03-29T03:00:00") == ["03-29 00:00", None, "03-29 01:00"]
    # it ends: 2:00 comes twice, once or twice in the answer, and nothing says which it is
    assert utc("2026-10-25T01:00:00", "2026-10-25T02:00:00", "2026-10-25T02:00:00", "2026-10-25T03:00:00") == ["10-24 23:00", None, None, "10-25 02:00"]  # fmt: skip


def test_what_has_not_ended_waits():
    assert utc("2026-12-24T12:00:00", "2026-12-24T13:00:00") == ["12-24 11:00", None]
    assert utc("2026-12-24T13:00:00", "2026-12-24T13:15:00", step=sw.QUARTER) == ["12-24 12:00", None]
    assert utc("2026-12-23T00:00:00", "2026-12-24T00:00:00", step=sw.DAY) == ["12-23 00:00", None]
    late = pd.Timestamp("2026-12-24T23:30:00Z")  # the next day has begun at home
    assert utc("2026-12-24T00:00:00", step=sw.DAY, asked=late) == ["12-24 00:00"]


def test_only_what_went_well_with_the_official_stations_is_shown(caplog):
    at = [("2026-12-24T10:00:00", 5.0)]
    all_ = ["PM10", "T", "RH", "NO2", "O3", "EAQI-PM10", "BAT"]
    assert {v for v, _ in read("kranj_planina", *[series("kranj_planina", c, at) for c in all_])[0]} == {"pm10", "air_temp_c", "humidity_pct"}
    assert {v for v, _ in read("idrija", *[series("idrija", c, at) for c in all_])[0]} == {"pm10", "air_temp_c", "humidity_pct"}
    assert {v for v, _ in read("krsko_os", *[series("krsko_os", c, at) for c in all_])[0]} == {"pm10"}
    assert read("skofja_loka_avtobusna", *[series("skofja_loka_avtobusna", c, at) for c in all_])[0] == {}
    assert sum(s.temperature for s in sw.STATIONS.values()) == 13 and not caplog.text
    # but it is in the raw file
    kept = sw.slim(json.dumps([series("krsko_os", "NO2", at)]).encode(), "krsko_os")
    assert kept == [{"code": "NO2", "unit": "μg/m3", "step": sw.HOUR, "values": [["2026-12-24T10:00:00", 5.0]]}]


def test_vehicles_and_other_stations_are_never_stored():
    at = [("2026-12-24T10:00:00", 5.0)]
    assert sw.slim(json.dumps([series("krsko_os", "VehSpeed", at, kind=sw.VEHICLES)]).encode(), "krsko_os") == []
    with pytest.raises(ValueError, match="asked for krsko_os"):
        sw.slim(json.dumps([series("senovo", "PM10", at)]).encode(), "krsko_os")


def test_a_calm_hour_has_no_direction_and_a_strange_unit_no_value(caplog):
    hours = ["2026-12-24T09:00:00", "2026-12-24T10:00:00"]
    wind = [series("krsko_os", "WsAvg", zip(hours, [0, 2], strict=True)), series("krsko_os", "WdVct", zip(hours, [0, 90], strict=True))]
    got, _ = read("krsko_os", *wind, series("krsko_os", "PM10", [(hours[0], 7)], unit="ppb"), series("krsko_os", "P", [(hours[0], None)]))
    assert got == {("wind_speed_ms", "12-24 08:00"): 0, ("wind_speed_ms", "12-24 09:00"): 2, ("wind_dir_deg", "12-24 09:00"): 90}
    assert "ppb" in caplog.text


def test_noise_of_a_quarter_of_an_hour_and_of_a_day():
    s = "portoroz_cacao"
    got, metas = read(
        s,
        series(s, "Leq", [("2026-12-24T10:15:00", 50.0)], step=sw.QUARTER),
        series(s, "Leq", [("2026-12-23T00:00:00", 51.0)], step=sw.DAY),  # the mean of the day is not taken
        series(s, "Leq-Ldvn", [("2026-12-23T00:00:00", 52.0)], step=sw.DAY),
    )
    assert got == {("noise", "12-24 09:15"): 50, ("noise_den", "12-23 00:00"): 52}
    assert [(m.period, m.time_label) for m in metas] == [("15 minutes", "period_start"), ("1 day", "local_day")]


def test_every_series_has_its_words_and_every_place_is_closed():
    with semantics.TABLE.open(encoding="utf-8", newline="") as f:
        known = {r["variable"] for r in csv.DictReader(f) if r["source"] == sw.NAME}
    assert known == {q.variable for q in sw.QUANTITIES.values()}
    assert ACCESS[sw.NAME][0] == "restricted" and f"raw/{sw.NAME}" in backup.PRECIOUS
    places = []
    for station in sw.STATIONS:
        for (_, step), q in sw.QUANTITIES.items():
            n = normalise.normalise(sw.NAME, {"source": sw.NAME, **sw.meta(station, q, step).record()}, semantics.rows())
            assert not n.needs_review, (n.key, n.review)
            assert n.statistic == q.statistic
            places.append(n.place)
    got = entities.clusters(places)
    assert len(got) == len(sw.STATIONS) == 43 and {c.access() for c in got} == {"restricted"}


@pytest.fixture
def site(monkeypatch, tmp_path):
    for name in ("RAW", "PROVENANCE", "OUTBOX"):
        monkeypatch.setattr(common, f"{name}_DIR", tmp_path / name.lower())

    class Site:
        status: dict = {}  # noqa: RUF012
        asked: list = []  # noqa: RUF012
        slept: list = []  # noqa: RUF012

    s = Site()
    s.status, s.asked, s.slept = {}, [], []
    q = sw.QUANTITIES["P", sw.HOUR]
    common.write_series_meta(sw.NAME, [sw.meta(k, q, sw.HOUR) for k in sw.STATIONS])  # described in an earlier round
    names = {x.location: k for k, x in sw.STATIONS.items()}

    def fetch(session, url, params, **kw):
        assert url == sw.URL and kw["attempts"] == 1 and kw["allow_redirects"] is False
        station = names[params["locationId"]]
        s.asked.append(station)

        class Answer:
            status_code = s.status.get(station, s.status.get("all", 200))
            content = json.dumps([series(station, "P", [("2026-12-24T10:00:00", 1000.0)])]).encode()

            def raise_for_status(self):
                if self.status_code >= 400:
                    raise OSError(self.status_code)

        return Answer()

    monkeypatch.setattr(sw, "fetch", fetch)
    monkeypatch.setattr(sw.time, "sleep", s.slept.append)
    monkeypatch.setattr(sw.Towns, "now", lambda self: ASKED)
    return s


def test_one_request_for_each_station(site):
    assert sw.Towns(session=object()).run(once=True) == {"stations": 43}
    assert site.asked == list(sw.STATIONS) and site.slept == [0] + [sw.PAUSE_S] * 42


def test_a_new_series_is_described_first_and_has_its_values_in_the_next_round(site):
    path = common.source_dir(sw.NAME) / "series.jsonl"
    path.write_text("".join(x + "\n" for x in path.read_text("utf-8").splitlines() if ":senovo:" not in x), "utf-8")
    assert sw.Towns(session=object()).run(once=True) == {"stations": 42}
    assert "sensware:senovo:pressure_hpa" in sw.described()
    assert sw.Towns(session=object()).run(once=True) == {"stations": 43}
    path.unlink()  # a first round of all
    assert sw.Towns(session=object()).run(once=True) == {"stations": 0} and len(sw.described()) == 43
    assert sw.Towns(session=object()).run(once=True) == {"stations": 43}


@pytest.mark.parametrize("status", [302, 401, 403, 429])
def test_a_refusal_ends_the_round_and_a_day_of_asking(site, status):
    site.status = {"krsko_ob_potoku": status}  # the third
    assert sw.Towns(session=object()).run(once=True) == {"stations": 2} and len(site.asked) == 3  # what came is kept
    assert sw.Towns(session=object()).run(once=True) == {} and len(site.asked) == 3  # also after a restart


def test_a_station_that_is_gone_is_passed_over_and_faults_end_the_round(site):
    site.status = {"senovo": 404, "drnovo": 500}
    assert sw.Towns(session=object()).run(once=True) == {"stations": 41} and len(site.asked) == 43
    site.status, site.asked[:] = {"all": 503}, []
    towns = sw.Towns(session=object())
    assert towns.run(once=True) == {"stations": -1} and len(site.asked) == sw.FAULTS and not towns.rests()


def test_the_names_tell_series_and_stations_apart():
    names = [s.name for s in sw.STATIONS.values()]
    assert len(set(names)) == len(names)
    with (Path(sw.__file__).parents[1] / "semantics.csv").open(encoding="utf-8") as f:
        said = {r["variable"]: slovenian(r["long_name"]) for r in csv.DictReader(f) if r["source"] == sw.NAME}
    alike = [said[v] for v in ("noise", "noise_night", "noise_den", "wind_speed_ms", "wind_gust_ms")]
    assert None not in alike and len(set(alike)) == 5
