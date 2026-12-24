"""Air, weather and the Paka at EIMV's stations (``ingest/eimv.py``). All values are made up: the source is restricted."""

import csv
import datetime as dt
import http.server
import json
import threading

import pandas as pd
import pytest

from soca_fm import semantics
from soca_fm.ingest import common, eimv
from soca_fm.registry import normalise
from soca_fm.registry.sources import ACCESS

ASKED = pd.Timestamp("2026-07-01T10:30:00Z")
DAY = dt.date(2026, 7, 1)


def table(columns, hours=None, labels=None):
    """A page: ``columns`` {(name, unit): value of every hour}, as the site writes it."""
    labels = labels or [str(h) for h in range(1, 25)]
    hours = len(labels) if hours is None else hours
    rows = [["", *(n for n, _ in columns)], ["", *(u for _, u in columns)]]
    rows += [
        [f"{h}:00", *(str(v) if i < hours else "" for v in columns.values())] for i, h in enumerate(labels)
    ]  # fmt: skip
    rows += [["Povpr.", *("999" for _ in columns)], ["Legenda"]]
    return "<h3>Izmišljeno</h3><table>" + "".join(
        "<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows
    ) + "</table>"  # fmt: skip


SO2 = {("SO<sub>2</sub>", "µg/m3"): 3}


@pytest.fixture
def site(monkeypatch, tmp_path):
    for name in ("RAW", "PROVENANCE", "OUTBOX"):
        monkeypatch.setattr(common, f"{name}_DIR", tmp_path / name.lower())

    class Site:
        asked, status, clock, body = [], 200, ASKED, table(SO2, 11).encode()

    def fetch(session, url, **kw):
        assert kw["attempts"] == 1 and kw["allow_redirects"] is False
        s.asked.append((kw["params"]["requestId"], kw["params"]["fromDate"]))

        class Answer:
            status_code, content = s.status, s.body

            def raise_for_status(self):
                if self.status_code >= 400:
                    raise OSError(self.status_code)

        return Answer()

    s = Site()
    s.asked = []
    monkeypatch.setattr(eimv, "fetch", fetch)
    monkeypatch.setattr(eimv.Eimv, "now", lambda self: s.clock)
    monkeypatch.setattr(eimv.Eimv, "pause_s", 0)
    return s


def test_a_row_is_the_hour_that_ends_then_in_utc_plus_1_all_year():
    got = eimv.read(table(SO2, 2), DAY)
    assert got == [
        ("SO2", pd.Timestamp("2026-07-01T00:00Z"), 3.0),
        ("SO2", pd.Timestamp("2026-07-01T01:00Z"), 3.0),
    ]
    # summer time begins: 25 rows, the last is the next day's first; it ends: 23 rows
    spring = eimv.read(table(SO2, labels=[1, 3, 3, *range(4, 25), 1]), dt.date(2026, 3, 29))
    autumn = eimv.read(table(SO2, labels=list(range(1, 24))), dt.date(2026, 10, 25))
    assert [t for _, t, _ in spring] == list(pd.date_range("2026-03-29T00:00Z", periods=24, freq="h"))
    assert [t for _, t, _ in autumn] == list(pd.date_range("2026-10-25T00:00Z", periods=23, freq="h"))


def test_what_is_not_known_is_left_out_or_an_error(caplog):
    page = table({("SO2", "ppb"): 3, ("Radon", "Bq/m3"): 4, ("NO2", "µg/m3"): "-", ("O3", "µg/m3"): "5,5"})
    assert {(n, v) for n, _, v in eimv.read(page, DAY)} == {("O3", 5.5)}
    assert "SO2 [ppb]" in caplog.text and "Radon" in caplog.text
    assert eimv.read("<html>Ni podatkov</html>", DAY) == []
    for labels in (range(1, 13), [1, 2, 4, 3, *range(5, 25)], range(0, 24)):
        with pytest.raises(ValueError, match="2026-07-01"):
            eimv.read(table(SO2, labels=list(labels)), DAY)


def answer(station, page, tab=""):
    return {"station": station, "table": tab, "day": "2026-07-01", "page": page}


def test_units_and_places_and_one_bad_table_among_good_ones(caplog):
    paka = table({("NIVO GLADINE_HYD", "m"): 1.5, ("Motnost", "%"): 12, ("PH_HYD", ""): 8,
                  ("TEMPERATURA HLADILNE VODE_HYD_IZSTOP", "°C"): 7})  # fmt: skip
    bad = answer("YB", table(SO2, labels=[1, 2]))
    df, metas = eimv.parse([answer("YY", paka, "-hidro"), bad, answer("YA", table(SO2))], ASKED)
    last = df.groupby("series_id").value.last().to_dict()
    assert last == {"eimv:YY:water_level_cm": 150, "eimv:YY:turbidity_pct": 12, "eimv:YY:ph": 8,
                    "eimv:YY:water_temp_c": 7, "eimv:YA:so2": 3}  # fmt: skip
    assert df.timestamp.max() <= ASKED and "YB cannot be read" in caplog.text
    with pytest.raises(ValueError, match="no table"):
        eimv.parse([bad], ASKED)
    for m in metas:
        n = normalise.normalise("eimv", {"source": "eimv", **m.record()}, semantics.rows())
        assert not n.needs_review, (m.series_id, n.review)
        assert n.place.access_class == "restricted" and n.place.scheme == "eimv"
        assert n.place.kind == ("hydro" if m.station_id == "YY" else "air_quality")
    assert ACCESS["eimv"][0] == "restricted"


def test_every_column_has_its_words():
    with semantics.TABLE.open(encoding="utf-8", newline="") as f:
        known = {r["variable"] for r in csv.DictReader(f) if r["source"] == "eimv"}
    assert {c.variable for c in eimv.COLUMNS.values()} == known
    near = [s for s in eimv.STATIONS.values() if s.lat]
    assert len(near) == 13 and all(45.9 < s.lat < 46.5 and 14.4 < s.lon < 15.6 for s in near)


def test_the_day_before_is_asked_for_once_more_and_the_last_hour_after_midnight(site):
    p = eimv.Eimv(session=object())
    air = sum(t in eimv.FEEDS["air"] for s in eimv.STATIONS.values() for t in s.tables)
    assert p.run(once=True)["air"] > 0
    assert (
        air == 16
        and [d for r, d in site.asked if not r.endswith("-meteo")] == ["01.07.2026"] * 16 + ["30.06.2026"] * 16
    )
    site.asked = []
    p.fetch("air")
    assert {d for _, d in site.asked} == {"01.07.2026"}  # not again
    site.asked, site.clock = [], pd.Timestamp("2026-07-01T23:30Z")  # 0:30 on 2 July in UTC+1
    p.fetch("air")
    assert {d for _, d in site.asked} == {"01.07.2026"}


@pytest.mark.parametrize("status", [302, 401, 403, 404, 429])
def test_a_refusal_stops_everything_for_a_day(site, status):
    site.status = status
    p = eimv.Eimv(session=object())
    assert p.run(once=True) == {"air": -1, "weather": 0} and len(site.asked) == 1
    site.clock += pd.Timedelta(hours=23)
    again = eimv.Eimv(session=object())  # a restart does not shorten it
    assert again.poll(list(again.feeds), {"feeds": {}}, due_only=True) == {} and len(site.asked) == 1
    site.clock, site.status = site.clock + pd.Timedelta(hours=2), 200
    assert again.poll(["air"], {"feeds": {}}, due_only=True)["air"] > 0


def test_a_fault_of_the_site_does_not_rest_and_early_minutes_wait(site):
    site.status = 503
    p = eimv.Eimv(session=object())
    assert p.run(once=True) == {"air": -1, "weather": -1} and not p.rests()
    assert len(site.asked) == 2  # one table of each feed, not all 31
    site.status, site.clock, site.asked = 200, pd.Timestamp("2026-07-01T11:05Z"), []
    assert p.poll(list(p.feeds), {"feeds": {}}, due_only=True) == {} and site.asked == []
    assert p._pause(list(p.feeds), {"feeds": {}}) == p.tick


@pytest.mark.parametrize("status", [429, 503])
def test_the_real_session_does_not_repeat_a_request(status, monkeypatch, tmp_path):
    asked = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            asked.append(self.path)
            self.send_response(status)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *a):
            pass

    monkeypatch.setattr(common, "RAW_DIR", tmp_path)
    with http.server.HTTPServer(("127.0.0.1", 0), Handler) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        monkeypatch.setattr(eimv, "URL", f"http://127.0.0.1:{server.server_port}/")
        with pytest.raises((RuntimeError, OSError)):
            eimv.Eimv().fetch("air")
        server.shutdown()
    assert len(asked) == 1


def test_a_page_with_a_title_in_another_encoding_is_read(site):
    site.body = "<h3>Kidričevo</h3>".encode("cp1250") + table({("O3", "µg/m3"): 4}, 3).encode()
    p = eimv.Eimv(session=object())
    df, _ = p.parse("air", p.fetch("air"), ASKED)
    assert set(df.value) == {4.0} and json.dumps(sorted(set(df.series_id)))
