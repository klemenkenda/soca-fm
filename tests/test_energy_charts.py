"""Energy-Charts (D-179): prices of the neighbours, the licence in every answer, and leaving the API alone. Values are made up."""

import datetime as dt
import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlsplit

import pandas as pd
import pytest
import requests

from soca_fm.ingest import common, energy_charts, http
from soca_fm.ingest.contract import default_options
from soca_fm.jobs import services, supervisor
from soca_fm.registry import normalise

OPEN = "CC BY 4.0 (creativecommons.org/licenses/by/4.0) from Bundesnetzagentur | SMARD.de"
CLOSED = "The data provided herein is for private and internal use only."


class Answer:
    def __init__(self, status=200, licence=OPEN, headers=None):
        self.status_code, self.headers, self.text = status, headers or {}, ""
        self.js = {"license_info": licence, "unix_seconds": [1756677600, 1756681200], "price": [10.0, 11.0]}

    def json(self):
        return self.js

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code))


@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "RAW_DIR", tmp_path)
    monkeypatch.setattr(energy_charts, "PACE", 0.0)
    monkeypatch.setattr(http.time, "sleep", lambda s: None)
    asked, answers = [], []

    def request(self, method, url, params=None, **kw):
        asked.append((url.rsplit("/", 1)[1], params["bzn"] if "bzn" in params else params["country"], params["start"]))
        a = answers.pop(0) if len(answers) > 1 else answers[0]
        if isinstance(a, Exception):
            raise a
        return a

    monkeypatch.setattr(requests.Session, "request", request)

    def go(*replies, only=("price_at",), today=dt.date(2025, 9, 11), force=False):
        answers[:], asked[:] = replies, []
        opts = default_options(energy_charts.SPEC, only=only, today=today, force=force)
        return energy_charts.run("archive", opts)

    go.asked, go.dir = asked, tmp_path / "energy_charts"
    return go


def test_neighbours_begin_in_september_2025_and_slovenia_keeps_its_names():
    opts = default_options(energy_charts.SPEC, today=dt.date(2025, 10, 20))
    names = [c.name for c in energy_charts.plan("archive", opts)]
    assert [n for n in names if n.startswith("price_at")] == ["price_at_20250901_20251001", "price_at_20251002"]
    assert "price_20150101_20150131" in names
    early = default_options(energy_charts.SPEC, today=dt.date(2025, 10, 20), start=dt.date(2024, 1, 1), only=("price_hu",))
    assert energy_charts.plan("archive", early)[0].start == dt.date(2025, 9, 1)


def test_prices_reach_the_end_of_tomorrow_and_the_rest_ends_with_yesterday():
    for today in (dt.date(2026, 12, 23), dt.date(2026, 12, 31), dt.date(2027, 3, 27), dt.date(2027, 3, 28), dt.date(2026, 10, 24)):
        plan = energy_charts.plan("archive", default_options(energy_charts.SPEC, today=today))
        ends = {c.item: c.end for c in plan}  # local dates, as the API takes them: a change of the clock moves nothing
        assert {k for k, end in ends.items() if end == today + dt.timedelta(days=1)} == {k for k in ends if k.startswith("price")}
        assert {ends["public_power"], ends["cbpf"]} == {today - dt.timedelta(days=1)}
    named = default_options(energy_charts.SPEC, today=today, end=dt.date(2026, 10, 1))
    assert {c.end for c in energy_charts.plan("archive", named) if c.open or c.end > dt.date(2026, 9, 25)} == {dt.date(2026, 10, 1)}


def test_a_day_costs_one_request_and_a_new_file_one_more(api, monkeypatch):
    """Two months, a run a day: no request more than when the prices ended with yesterday."""
    monkeypatch.setattr(energy_charts, "REFRESH_OPEN", dt.timedelta(0))
    first = dt.date(2026, 12, 20)
    api(Answer(), today=first)
    asked = []
    for n in range(1, 63):
        today = first + dt.timedelta(days=n)
        written = api(Answer(), today=today)
        asked.append(len(api.asked))
        noon = time.mktime((today.year, today.month, today.day, 15, 0, 0, 0, 0, -1))
        for name in written:  # as if it had been written on that day
            os.utime(common.out_path("energy_charts", name), (noon, noon))
    assert set(asked) == {1, 2} and asked.count(2) == 2


def test_only_zones_named_as_open_are_asked_for():
    zones = {p["bzn"] for path, p, _ in energy_charts.ENDPOINTS.values() if path == "price"}
    assert zones == {"SI", "AT", "HU", "IT-North"}  # never HR: private and internal use only


@pytest.mark.parametrize(("kind", "key", "place"), [
    ("price", "ec:si:price_day_ahead", ("country", "SI")),
    ("price_at", "ec:at:price_day_ahead", ("country", "AT")),
    ("price_hu", "ec:hu:price_day_ahead", ("country", "HU")),
    ("price_it_north", "ec:it_north:price_day_ahead", ("bidding_zone", "IT_NORD")),
])
def test_each_zone_has_its_own_series_and_place(api, kind, key, place):
    api(Answer(), only=(kind,), today=dt.date(2015, 1, 5) if kind == "price" else dt.date(2025, 9, 11))
    (line,) = [json.loads(x) for x in (api.dir / "series.jsonl").read_text("utf-8").splitlines()]
    assert line["series_id"] == key and line["unit"] == "EUR/MWh"
    p, problem = normalise.place_of("energy_charts", line)
    assert (p.type, p.code) == place and problem is None


def test_a_price_under_another_licence_is_not_stored(api):
    with pytest.raises(RuntimeError):
        api(Answer(licence=CLOSED))
    assert not list(api.dir.glob("price_at*"))


def test_no_answer_means_one_try_a_day(api, monkeypatch):
    kinds = ("public_power", "price_at", "price_hu")
    for _ in range(2):  # the scheduler starts a failed job again within minutes
        with pytest.raises(RuntimeError):
            api(requests.ConnectionError(), only=kinds, today=dt.date(2025, 9, 11))
    assert api.asked == []
    monkeypatch.setattr(energy_charts, "LEAVE_ALONE", dt.timedelta(0))
    with pytest.raises(RuntimeError):
        api(requests.ConnectionError(), only=kinds)
    assert len(api.asked) == 1
    assert api(Answer()) == ["price_at_20250901"]


@pytest.fixture
def server(tmp_path, monkeypatch):
    """A server of our own in place of the API: it answers with ``codes`` in turn, the last one for good."""
    asked, codes = [], [200]

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            q = parse_qs(urlsplit(self.path).query)
            asked.append((q["bzn"][0], q["start"][0], q["end"][0]))
            code = codes.pop(0) if len(codes) > 1 else codes[0]
            at = int(pd.Timestamp(q["start"][0], tz="UTC").timestamp())
            body = json.dumps({"license_info": OPEN, "unix_seconds": [at], "price": [10.0]}).encode() if code == 200 else b"busy"
            self.send_response(code)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    monkeypatch.setattr(common, "RAW_DIR", tmp_path)
    monkeypatch.setattr(energy_charts, "PACE", 0.0)
    with HTTPServer(("127.0.0.1", 0), Handler) as srv:
        monkeypatch.setattr(energy_charts, "BASE", f"http://127.0.0.1:{srv.server_port}")
        threading.Thread(target=srv.serve_forever, daemon=True).start()

        def go(*replies, today):
            codes[:], asked[:] = replies, []
            return energy_charts.run("archive", default_options(energy_charts.SPEC, only=("price_at", "price_hu"), today=today))

        go.asked, go.dir = asked, tmp_path / "energy_charts"
        yield go
        srv.shutdown()


@pytest.mark.parametrize("code", [500, 503])
def test_a_server_error_ends_the_run_and_the_next_good_one_brings_what_is_missing(server, monkeypatch, code):
    files = lambda: {p.stem for p in server.dir.glob("price_*.parquet")}  # noqa: E731
    assert server(200, today=dt.date(2025, 9, 20)) == ["price_at_20250901", "price_hu_20250901"]
    later = dt.date(2025, 10, 3)  # the first 31 days are full, the next have begun
    assert server(200, code, today=later) == ["price_at_20250901_20251001"]
    assert [a[:2] for a in server.asked] == [("AT", "2025-09-01"), ("AT", "2025-10-02")]  # HU is not asked any more
    assert files() == {"price_at_20250901_20251001", "price_hu_20250901"}  # what was there stays
    with pytest.raises(RuntimeError):
        server(200, today=later)
    assert server.asked == []
    monkeypatch.setattr(energy_charts, "LEAVE_ALONE", dt.timedelta(0))
    server(200, today=later)
    assert server.asked == [
        ("AT", "2025-10-02", "2025-10-04"), ("HU", "2025-09-01", "2025-10-01"), ("HU", "2025-10-02", "2025-10-04"),
    ]  # fmt: skip
    assert files() == {f"price_{z}_{d}" for z in ("at", "hu") for d in ("20250901_20251001", "20251002")}


def test_it_waits_as_long_as_it_is_told(api, monkeypatch):
    waits = []
    monkeypatch.setattr(http, "fetch", lambda *a, _f=http.fetch, **k: _f(*a, sleep=waits.append, **k))
    assert api(Answer(429, headers={"Retry-After": "45"}), Answer(429), Answer()) == ["price_at_20250901"]
    assert waits == [45.0, 60.0]
    with pytest.raises(RuntimeError):
        api(Answer(429), force=True)
    assert len(api.asked) == 6
    with pytest.raises(RuntimeError):
        api(Answer(), only=("price_hu",))
    assert api.asked == []


def test_the_try_of_the_day_stays_after_noon_also_after_days_without_an_answer():
    job = next(s for s in services.services("sentinel") if s.name == "energy_charts")
    assert job.at == "15:00"
    # the last run of before had no fixed hour: the next is at 15:00 of the day after
    evening = dt.datetime(2026, 12, 23, 18, 5).timestamp()
    now = supervisor.next_due(job, {"last_start": evening, "last_end": evening + 300}, evening)
    assert dt.datetime.fromtimestamp(now) == dt.datetime(2026, 12, 24, 15, 0)
    asked, fails = [], 0
    while len(asked) < 7:  # a week without an answer; the scheduler starts the job again within minutes, then hourly
        if not asked or now - asked[-1] >= energy_charts.LEAVE_ALONE.total_seconds():
            asked.append(now)
        fails += 1
        now = supervisor.next_due(job, {"last_start": now, "last_end": now + 20, "fails": fails}, now)
    times = [dt.datetime.fromtimestamp(t) for t in asked]
    assert len({t.date() for t in times}) == 7 and all(15 <= t.hour < 17 for t in times)
    good = {"last_start": asked[-1], "last_end": asked[-1] + 300}
    assert dt.datetime.fromtimestamp(supervisor.next_due(job, good, asked[-1])).hour == 15


def test_two_requests_a_minute_at_most():
    assert energy_charts.PACE >= 30


def power(first, hours=3):
    at = int(first.timestamp())
    kinds = [{"name": n, "data": [1000.0] * hours} for n in ("Load", "Residual load", "Renewable share of load", "Solar")]
    return {"unix_seconds": [at + 3600 * i for i in range(hours)], "production_types": kinds}


def test_the_known_wrong_hours_of_load_are_marked_and_keep_their_value():
    odd = energy_charts.ODD_HOURS
    assert len(set(odd)) == len(odd) == 39 and odd.is_monotonic_increasing
    df = energy_charts.parse("public_power", power(pd.Timestamp("2020-03-04 19:00", tz="UTC")))  # 20 UTC is one of them
    hit = df[df["quality_flag"].eq("suspect")]
    assert set(hit["series_id"]) == set(energy_charts.OF_LOAD) <= set(df["series_id"]) and len(hit) == 3
    assert set(hit["timestamp"]) == {pd.Timestamp("2020-03-04 20:00", tz="UTC")} and (df["value"] == 1000).all()
    assert "quality_flag" not in energy_charts.parse("public_power", power(pd.Timestamp("2020-03-05", tz="UTC")))


def test_files_on_disk_get_the_mark_once_and_only_where_it_is_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "RAW_DIR", tmp_path)
    for name, day in (("public_power_20200304_20200403", "2020-03-04 19:00"), ("public_power_20200504_20200603", "2020-05-05")):
        df = energy_charts.parse("public_power", power(pd.Timestamp(day, tz="UTC"))).drop(columns="quality_flag", errors="ignore")
        common.save_frame(df, "energy_charts", name)
    assert energy_charts.mark_stored() == ["public_power_20200304_20200403"]
    new = pd.read_parquet(tmp_path / "energy_charts" / "public_power_20200304_20200403.parquet")
    assert new["quality_flag"].eq("suspect").sum() == 3 and len(new) == 12 and (new["value"] == 1000).all()
    assert energy_charts.mark_stored() == []
