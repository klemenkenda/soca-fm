"""Weather reports of the airports (``ingest/airport_reports.py``). The reports are made up."""

import csv
import datetime as dt
import json
from pathlib import Path

import pandas as pd
import pytest

from soca_fm import semantics
from soca_fm.ingest import airport_reports as ar
from soca_fm.ingest import common
from soca_fm.ingest.contract import Options
from soca_fm.registry import entities, normalise
from soca_fm.registry.doubtful import NOT_COMPARED
from soca_fm.registry.normalise import Place
from soca_fm.store.flags import ABOVE_RANGE, flag_of

ASKED = pd.Timestamp("2027-01-01T00:12:00Z")


def values(body):
    return {k: v for k, (v, _) in ar.read(f"METAR LJLJ 010000Z {body}").items()}


def test_a_report_becomes_numbers():
    got = values("24010G22KT 200V280 3000 1200SW R30/P2000 -RA BR SCT012 BKN030CB OVC080 M01/M03 Q1009 TEMPO 0500 FG OVC001")
    assert got == {
        "wind_speed_ms": 5.14, "wind_gust_ms": 11.32, "wind_dir_deg": 240, "visibility_km": 3.0, "cloud_cover_pct": 100,
        "cloud_base_m": 366, "air_temp_c": -1, "dew_point_c": -3, "pressure_msl_hpa": 1009,
    }  # fmt: skip


def test_what_is_not_said_has_no_value():
    calm = values("AUTO 00000KT 0700 FG VV002 M00/ Q////")
    assert calm == {"wind_speed_ms": 0, "visibility_km": 0.7, "air_temp_c": 0}
    assert "wind_dir_deg" not in values("VRB02KT 9999 NSC 01/01 Q1020")
    for clear in ("CAVOK", "9999 NSC", "9999 NCD"):  # how much cloud there is, is not said
        assert not {"cloud_cover_pct", "cloud_base_m"} & set(values(f"18009KT {clear} 07/01 Q1018"))
    assert values("18009KT 9999 BKN/// 07/01 Q1018")["cloud_cover_pct"] == 75
    assert ar.read("METAR LJLJ 010000Z NIL") == {} == ar.read("no report")


@pytest.mark.parametrize("said", ["9999", "CAVOK"])
def test_ten_kilometres_or_more_is_a_limit(said):
    value, flag = ar.read(f"LJLJ 010000Z 18009KT {said} 07/01 Q1018")["visibility_km"]
    assert value == 10 and flag_of(ar.NAME, flag) == (ABOVE_RANGE, True)
    assert ar.read("LJLJ 010000Z 18009KT 8000 07/01 Q1018")["visibility_km"] == (8.0, "")


def test_the_time_is_the_last_such_day_and_a_special_report_keeps_its_own():
    text = "METAR LJLJ 010000Z 00000KT 5000 01/01 Q1020\nSPECI LJMB 312347Z 00000KT 0400 FG 01/01 Q1020\nMETAR LOWK 312350Z 00000KT 01/01"
    df, metas = ar.parse_live(text, ASKED)
    assert set(df["timestamp"]) == {pd.Timestamp("2027-01-01T00:00Z"), pd.Timestamp("2026-12-31T23:47Z")}
    assert {m.station_id for m in metas} == {"LJLJ", "LJMB"}
    corrected, _ = ar.parse_live(text + "\nMETAR COR LJLJ 010000Z 00000KT 5000 04/01 Q1020", ASKED)
    assert corrected[corrected["series_id"] == "airport_reports:LJLJ:air_temp_c"]["value"].tolist() == [4]
    with pytest.raises(ValueError, match="no report"):
        ar.parse_live("<html>sorry</html>", ASKED)


def test_reports_written_from_an_archive():
    text = (
        "station,valid,vsby,metar\n"
        "LJLJ,1980-07-02 23:30,0.62,METAR LJLJ 022330Z AUTO 30002KT 1SM BR SCT001 09/09 A2992 RMK AO2 T00941088 IEM_GHCNH\n"
        "LJMB,1980-07-02 23:30,6.21,LJMB 022330Z AUTO 25004KT 6SM 20/10 A3000 RMK T02000100 IEM_DS3505\n"
        "LJPZ,2003-07-02 23:30,6.21,LJPZ 022330Z 12006KT 090V170 CAVOK 22/17 Q1007\n"
        "LJPZ,2003-07-03 00:00,,\n"
    )
    df, _ = ar.parse_past(text)
    got = {s.removeprefix("airport_reports:"): (v, f) for s, v, f in df[["series_id", "value", "quality_flag"]].itertuples(index=False)}
    assert got["LJLJ:visibility_km"] == (1.0, "") and got["LJPZ:visibility_km"] == (10, "above_range")
    assert got["LJMB:visibility_km"] == (10, "above_range")  # 6.21 miles
    assert got["LJLJ:air_temp_c"][0] == 9.4 and got["LJLJ:dew_point_c"][0] == -8.8  # tenths from the remarks
    assert got["LJLJ:pressure_msl_hpa"][0] == 1013.2
    with pytest.raises(ValueError, match="not the table"):
        ar.parse_past("#ERROR: too many requests")


@pytest.mark.parametrize("mark", ["IEM_GHCNH", "IEM_DS3505"])
@pytest.mark.parametrize(
    ("miles", "said"),
    [
        ("0.62", (1.0, "")),
        ("5.00", (8.05, "")),
        ("6.00", (10, "above_range")),  # 10 km, rounded to whole miles by Iowa
        ("6.21", (10, "above_range")),
        ("7.00", (10, "above_range")),
        ("31.00", (10, "above_range")),  # 50 km, from another kind of report
    ],
)
def test_visibility_in_whole_miles_ends_at_ten_kilometres(mark, miles, said):
    text = f"station,valid,vsby,metar\nLJLJ,1980-07-02 23:30,{miles},LJLJ 022330Z AUTO 30002KT 9SM 09/09 A2992 RMK {mark}\n"
    df, _ = ar.parse_past(text)
    (row,) = df[df["series_id"] == "airport_reports:LJLJ:visibility_km"].itertuples()
    assert (row.value, row.quality_flag) == said


def test_an_original_report_is_read_from_its_text():
    text = "station,valid,vsby,metar\nLJLJ,2004-07-02 23:30,5.59,LJLJ 022330Z 30002KT 9000 09/09 Q1013\n"
    df, _ = ar.parse_past(text)
    (row,) = df[df["series_id"] == "airport_reports:LJLJ:visibility_km"].itertuples()
    assert (row.value, row.quality_flag) == (9.0, "")


def test_every_series_has_its_words_and_belongs_to_the_station_that_is_there():
    with semantics.TABLE.open(encoding="utf-8", newline="") as f:
        assert {r["variable"] for r in csv.DictReader(f) if r["source"] == ar.NAME} == set(ar.UNITS)
    for code, a in ar.AIRPORTS.items():
        places = []
        for variable in ar.UNITS:
            n = normalise.normalise(ar.NAME, {"source": ar.NAME, **ar.meta(code, variable).record()}, semantics.rows())
            assert not n.needs_review, (n.key, n.review)
            places.append(n.place)
        theirs = Place("monitoring_station", "arso_live_meteo", a.arso, "ARSO's name", "meteo", 46.0, 14.0, "exact", source="arso_live")
        (one,), (before,) = entities.clusters([*places, theirs]), entities.clusters([theirs])

        def seen(c):  # what a visitor sees of a place (D-214)
            return c.head.name, c.position(), c.access(), c.attrs(), c.shown()

        assert one.access() == "public" and seen(one) == seen(before)


@pytest.fixture
def site(monkeypatch, tmp_path):
    for name in ("RAW", "PROVENANCE", "OUTBOX"):
        monkeypatch.setattr(common, f"{name}_DIR", tmp_path / name.lower())

    class Site:
        status, clock, body = 200, pd.Timestamp("2027-01-01T00:12:00Z"), None

    s = Site()
    s.asked, s.slept = [], []

    def fetch(session, url, params, **kw):
        assert kw["attempts"] == 1 and kw["allow_redirects"] is False
        s.asked.append((url, params))
        if url == ar.LIVE:
            text = f"METAR LJLJ {s.clock:%d%H}00Z 00000KT 5000 01/01 Q1020"
        else:
            year = dict(params)["year1"]
            text = f"station,valid,vsby,metar\nLJLJ,{year}-03-01 05:00,3.11,LJLJ 010500Z 00000KT 5000 01/01 Q1020\n"

        class Answer:
            status_code, content = s.status, (text if s.body is None else s.body).encode()

            def raise_for_status(self):
                if self.status_code >= 400:
                    raise OSError(self.status_code)

        return Answer()

    monkeypatch.setattr(ar, "fetch", fetch)
    monkeypatch.setattr(ar.time, "sleep", s.slept.append)
    monkeypatch.setattr(ar.Reports, "now", lambda self: s.clock)
    return s


def test_one_request_that_reaches_back_to_the_last_good_answer(site):
    reports = ar.Reports(session=object())
    assert reports.run(once=True) == {"reports": 5}
    assert site.asked[0][1] == {"ids": "LJLJ,LJMB,LJPZ,LJCE", "format": "raw", "hours": 25}
    site.clock += pd.Timedelta(minutes=30)
    reports.run(once=True)
    site.body = ""  # an empty answer is a fault and is not counted as read
    site.clock += pd.Timedelta(hours=5)
    assert reports.run(once=True) == {"reports": -1}
    site.body = None
    site.clock += pd.Timedelta(days=60)
    reports.run(once=True)
    assert [p["hours"] for _, p in site.asked[1:]] == [2, 6, 720]
    site.clock = pd.Timestamp("2027-03-05T10:33:00Z")
    assert reports.poll(["reports"], {"feeds": {}}, due_only=True) == {} and len(site.asked) == 4  # too early


@pytest.mark.parametrize("status", [302, 403, 429])
def test_a_refusal_stops_live_and_history_for_a_day(site, status):
    site.status = status
    assert ar.Reports(session=object()).run(once=True) == {"reports": -1}
    assert ar.history(Options(today=dt.date(2026, 12, 24)), ar.Reports(session=object())) == [] and len(site.asked) == 1


def test_the_history_is_one_request_a_year_and_nothing_twice(site):
    opts = Options(today=dt.date(2026, 12, 24))
    reports = ar.Reports(session=object())
    site.status = 503
    assert ar.history(opts, reports) == [] and len(site.asked) == 1
    site.status = 200
    site.asked.clear()
    assert len(ar.history(opts, reports)) == 75 == len(site.asked) and set(site.slept) == {0, ar.PAUSE_HISTORY_S}
    first, last = site.asked[0][1], site.asked[-1][1]
    assert dict(first)["year1"] == "2026" and dict(last)["year1"] == "1952" and dict(last)["year2"] == "1953"
    assert [v for k, v in first if k == "station"] == list(ar.AIRPORTS) and [v for k, v in last if k == "station"] == ["LJLJ"]
    assert ar.history(opts, reports) == [] and len(site.asked) == 75


def test_the_pressure_of_aviation_has_its_sentence_and_is_not_compared():
    pressure = {ar.meta(airport, "pressure_msl_hpa").series_id for airport in ar.AIRPORTS}
    web = Path(__file__).parent.parent / "web" / "src" / "sourceNotes.json"
    noted = {start for start, code in json.loads(web.read_text(encoding="utf-8"))["sets"] if code == "airport_pressure"}
    assert {k for k in NOT_COMPARED if k.startswith(ar.NAME)} == pressure == noted
