"""Energy-Charts (D-179): prices of the neighbours, the licence in every answer, and leaving the API alone. Values are made up."""

import datetime as dt
import json

import pytest
import requests

from soca_fm.ingest import common, energy_charts, http
from soca_fm.ingest.contract import default_options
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


def test_two_requests_a_minute_at_most():
    assert energy_charts.PACE >= 30
