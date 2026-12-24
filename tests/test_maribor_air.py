"""Air at NLZOH's stations in Maribor (``ingest/maribor_air.py``). All values are made up: the source is restricted."""

import csv
import datetime as dt
import json

import pandas as pd
import pytest

from soca_fm import semantics
from soca_fm.chat import notes
from soca_fm.ingest import chunks, common
from soca_fm.ingest import maribor_air as mb
from soca_fm.ingest.contract import Options
from soca_fm.jobs import backup
from soca_fm.registry import entities, normalise
from soca_fm.registry.doubtful import NOT_COMPARED
from soca_fm.registry.normalise import Place
from soca_fm.registry.sources import ACCESS
from soca_fm.store.flags import PROVISIONAL, flag_of
from soca_fm.training_data import sets

ASKED = pd.Timestamp("2026-12-24T08:20:00Z")


def item(when, value=5.0, layer="TEZNO/O3"):
    return {"_id": "x", "time": f"{when}:00.000Z", "value": value, "layer": layer}


def utc(items, asked=ASKED):
    return [f"{t:%m-%d %H}" for t in mb.hours(items, asked)["timestamp"]]


def test_what_is_called_utc_is_local_time():
    assert utc([item("2025-12-01T09:00"), item("2025-07-01T09:00")]) == ["12-01 08", "07-01 07"]
    # summer time begins: 2:00 does not exist; it ends: one value named 2:00 for two hours
    assert utc([item("2025-03-30T01:00"), item("2025-03-30T02:00"), item("2025-03-30T03:00")]) == ["03-30 00", "03-30 01"]
    assert utc([item("2025-10-26T01:00"), item("2025-10-26T02:00"), item("2025-10-26T03:00")]) == ["10-25 23", "10-26 02"]


def test_an_hour_to_come_and_one_that_is_not_whole_are_left_out(caplog):
    assert utc([item("2026-12-24T09:00"), item("2026-12-24T10:00"), item("2026-12-24T08:30")]) == ["12-24 08"]
    assert "2 values" in caplog.text and utc([]) == []


def layers(when, *names):
    return [
        {"name": n, "unit": mb.QUANTITIES[n].theirs, "description": "<p>long</p>", "value": 99,
         "data": {"time": f"{when}:00.000Z", "value": 7, "layer": f"TEZNO/{n}"}}
        for n in names
    ]  # fmt: skip


def test_the_value_of_the_hour_is_taken_not_the_mean_for_the_index(caplog):
    odd = [{"name": "PM10", "unit": "ppb", "data": {}}, {"name": "SO2", "unit": "µg/m3", "data": {}}, {**layers("x", "O3")[0], "data": None}]
    answers = mb.newest("TEZNO", [*layers("2026-12-24T09:00", "PM10", "TEMP"), *odd])
    df, metas = mb.parse(answers, ASKED)
    assert dict(zip(df["series_id"], df["value"], strict=True)) == {"maribor_air:TEZNO:pm10": 7, "maribor_air:TEZNO:air_temp_c": 7}
    assert set(df["timestamp"]) == {pd.Timestamp("2026-12-24T08:00Z")} and "SO2" in caplog.text and "ppb" in caplog.text
    assert {flag_of("maribor_air", f) for f in df["quality_flag"]} == {(PROVISIONAL, True)}
    assert [m.unit for m in metas] == ["µg/m3", "°C"]


def test_every_series_has_its_words_and_a_closed_place_of_its_own():
    with semantics.TABLE.open(encoding="utf-8", newline="") as f:
        known = {r["variable"] for r in csv.DictReader(f) if r["source"] == mb.NAME}
    assert known == {q.variable for q in mb.QUANTITIES.values()}
    assert ACCESS[mb.NAME][0] == "restricted" and "raw/maribor_air" in backup.PRECIOUS
    places = []
    for station, s in mb.STATIONS.items():
        for name in s.quantities:
            n = normalise.normalise(mb.NAME, {"source": mb.NAME, **mb.meta(station, name).record()}, semantics.rows())
            assert not n.needs_review, (n.key, n.review)
            assert (n.statistic, n.time_label) == ("mean", "period_end")
            places.append(n.place)
    # ARSO's weather station of the same district, closed in 1962, stays another place, even with the same name
    where = {"lat": mb.STATIONS["TEZNO"].lat, "lon": mb.STATIONS["TEZNO"].lon, "geom_quality": "exact"}
    old = [Place("monitoring_station", "arso_meteo", "744", places[0].name, kind, source="arso_meteo", **where) for kind in ("meteo",)]
    got = {c.origin: c.access() for c in entities.clusters([*places, *old])}
    assert got == {"arso_meteo:744": "public", "maribor_air:TEZNO": "restricted", "maribor_air:POHORJE": "restricted"}


@pytest.fixture
def site(monkeypatch, tmp_path):
    for name in ("RAW", "PROVENANCE", "OUTBOX"):
        monkeypatch.setattr(common, f"{name}_DIR", tmp_path / name.lower())

    class Site:
        asked, status, clock, slow = [], 200, ASKED, 0.0

    s = Site()
    s.asked, s.slept = [], []

    def fetch(session, url, **kw):
        assert kw["attempts"] == 1 and kw["allow_redirects"] is False
        path = url.removeprefix(mb.API + "/")
        s.asked.append(path)
        s.time += s.slow
        if path.startswith("subLayers"):
            body = layers("2026-12-24T09:00", *mb.STATIONS[path.split("/")[1]].quantities)
        else:
            _, station, name, start, _, _ = path.split("/")
            day = dt.datetime.strptime(start, "%m-%d-%Y")
            body = {"data": [item(f"{day:%Y-%m-%d}T05:00", layer=f"{station}/{name}")]}

        class Answer:
            status_code, content = s.status, json.dumps(body).encode()

            def raise_for_status(self):
                if self.status_code >= 400:
                    raise OSError(self.status_code)

        return Answer()

    s.time = 0.0
    monkeypatch.setattr(mb, "fetch", fetch)
    monkeypatch.setattr(mb.time, "sleep", lambda x: s.slept.append(x))
    monkeypatch.setattr(mb.time, "monotonic", lambda: s.time)
    monkeypatch.setattr(mb.Air, "now", lambda self: s.clock)
    return s


def test_two_requests_an_hour_and_eight_a_day(site):
    assert mb.Air(session=object()).run(once=True) == {"now": 8, "late": 8}
    assert site.asked[:3] == ["subLayers/TEZNO/null", "subLayers/POHORJE/null", "data/TEZNO/PM10/12-21-2026/12-25-2026/-4380"]
    assert len(site.asked) == 10
    site.clock = pd.Timestamp("2026-12-24T09:05:00Z")
    assert mb.Air(session=object()).poll(["now"], {"feeds": {}}, due_only=True) == {}  # too early in the hour


@pytest.mark.parametrize("status", [302, 401, 403, 404, 429])
def test_a_refusal_stops_live_and_history_for_a_day(site, status):
    site.status = status
    assert mb.Air(session=object()).run(once=True) == {"now": -1, "late": 0} and len(site.asked) == 1
    assert mb.history(Options(today=dt.date(2026, 12, 24)), mb.Air(session=object())) == [] and len(site.asked) == 1


def test_the_history_asks_for_the_main_quantities_first_and_nothing_twice(site):
    opts = Options(today=dt.date(2026, 12, 24))
    planned = mb.plan("history", opts)
    assert 100 < len(planned) < 115 and (planned[0].item, planned[-1].item) == (("TEZNO", "PM10"), ("TEZNO", "PM1"))
    assert all((c.end - c.start).days * 24 + 24 < mb.MOST for c in planned)
    site.slow = 11.0  # the first answer takes too long: it is kept, and nothing more is asked
    first = mb.history(opts, mb.Air(session=object()))
    assert first == [planned[0].name] and len(site.asked) == 1
    site.slow = 0.0
    assert len(mb.history(opts, mb.Air(session=object()))) == len(planned) - 1
    assert len(site.asked) == len(set(site.asked)) == len(planned) and set(site.slept) == {0, mb.PAUSE_HISTORY_S}
    assert mb.history(opts, mb.Air(session=object())) == [] and len(site.asked) == len(planned)
    done, total, _ = chunks.progress(mb.NAME, planned, today=opts.today)
    assert done == total


def test_a_fault_ends_the_history_and_a_full_answer_is_not_believed(site, monkeypatch):
    site.status = 503
    opts = Options(today=dt.date(2026, 12, 24))
    air = mb.Air(session=object())
    assert mb.history(opts, air) == [] and len(site.asked) == 1 and not air.rests()
    site.status = 200
    monkeypatch.setattr(mb, "MOST", 1)
    with pytest.raises(RuntimeError, match="nothing was written"):
        mb.history(opts, air)
    with pytest.raises(ValueError, match="asked for"):
        mb.items_of(json.dumps({"data": [item("2026-01-01T01:00")]}).encode(), "POHORJE", "O3")


def test_what_is_wrong_at_the_source_is_marked_and_keeps_its_value(site):
    times = pd.to_datetime(["2022-09-06T11:00Z", "2022-09-06T12:00Z", "2022-10-04T08:00Z", "2022-10-04T09:00Z", "2024-07-01T00:00Z"])
    rows = [(f"maribor_air:TEZNO:{v}", t, 5.0) for v in ("no2", "nox", "pm10") for t in times]
    df = pd.DataFrame(rows, columns=["series_id", "timestamp", "value"])
    wrong = [False, True, True, False, True]
    assert (mb._flags(df) == "suspect").tolist() == [*wrong, *wrong, *[False] * 5]
    for v in ("no2", "pm10"):
        part = df[df["series_id"].str.endswith(v)].reset_index(drop=True).assign(quality_flag="preliminary")
        common.save_frame(part, mb.NAME, f"history_tezno_{v}_20220901")
    assert mb.mark_stored() == ["history_tezno_no2_20220901"] and mb.mark_stored() == []
    new = pd.read_parquet(common.source_dir(mb.NAME) / "history_tezno_no2_20220901.parquet")
    assert (new["quality_flag"] == "suspect").tolist() == wrong and (new["value"] == 5.0).all() and site.asked == []
    read = mb.parse([{"station": "TEZNO", "quantity": "NO2", "items": [item("2024-07-01T09:00")]}], ASKED)[0]
    assert read["quality_flag"].tolist() == ["suspect"]


def test_the_lists_of_doubtful_series_name_series_that_exist():
    known = {mb.meta(station, name).series_id for station, s in mb.STATIONS.items() for name in s.quantities}
    doubtful = {k for k in sets.config()["doubtful_keys"] if k.startswith(mb.NAME)}
    apart = {k for k in NOT_COMPARED if k.startswith(mb.NAME)}
    assert apart and {*apart, *mb.ODD_SERIES, *doubtful} <= known and apart <= doubtful
    rules = json.loads((notes.WEB / "sourceNotes.json").read_text(encoding="utf-8"))
    assert {start for start, _ in rules["sets"] if start.startswith(mb.NAME)} <= doubtful
