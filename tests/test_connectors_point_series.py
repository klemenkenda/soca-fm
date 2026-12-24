"""nasa_power, modis_ornl, eobs, open_meteo on the connector contract: names, retries, quota (no network)."""
import datetime as dt

import pandas as pd
import pytest

from soca_fm.ingest import common, http, modis_ornl, nasa_power, open_meteo
from soca_fm.ingest.contract import default_options
from soca_fm.ingest.geo import Point

PTS = [Point("a", "A", 46.0, 14.0, 100), Point("b", "B", 46.5, 15.0, 200)]
TODAY = dt.date(2026, 12, 20)


class Resp:
    def __init__(self, status=200, js=None, headers=None, text=""):
        self.status_code, self._js, self.headers, self.text = status, js, headers or {}, text

    def json(self):
        return self._js

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class Session:
    def __init__(self, *responses):
        self.responses, self.calls = list(responses), []

    def request(self, method, url, **kw):
        self.calls.append((url, kw))
        return self.responses.pop(0)

    get = lambda self, url, **kw: self.request("GET", url, **kw)    # noqa: E731


@pytest.fixture
def waits(monkeypatch, tmp_path):
    monkeypatch.setattr(common, "RAW_DIR", tmp_path)
    out = []
    monkeypatch.setitem(http.fetch.__kwdefaults__, "sleep", out.append)
    monkeypatch.setattr(common, "report_waiting", lambda *a, **k: None, raising=False)
    return out


def test_nasa_power_open_and_closed_names(monkeypatch):
    monkeypatch.setattr(nasa_power, "resolve_points", lambda spec: PTS)
    opts = default_options(nasa_power.SPEC, today=TODAY)
    c = nasa_power.plan("daily", opts)[0]
    assert (c.name, c.open, c.supersedes) == ("daily_a_19810101", True, ("daily_a_19810101_????????",))
    assert c.end == dt.date(2026, 12, 19)
    opts.end = dt.date(2026, 12, 17)
    c = nasa_power.plan("daily", opts)[0]
    assert (c.name, c.open, c.supersedes) == ("daily_a_19810101_20261217", False, ())


def test_nasa_power_run_replaces_the_old_file(monkeypatch, tmp_path):
    monkeypatch.setattr(common, "RAW_DIR", tmp_path)
    monkeypatch.setattr(nasa_power, "resolve_points", lambda spec: PTS[:1])
    old = common.out_path("nasa_power", "daily_a_19810101_20261218")
    old.parent.mkdir(parents=True, exist_ok=True)
    old.touch()
    js = {"properties": {"parameter": {"T2M": {"19810101": 1.5, "19810102": -999}}},
          "parameters": {"T2M": {"units": "C"}}}
    monkeypatch.setattr(nasa_power, "get_session", lambda: Session(Resp(js=js)))
    assert nasa_power.run("daily", default_options(nasa_power.SPEC)) == []      # the history is here (D-188)
    assert nasa_power.run("daily", default_options(nasa_power.SPEC, force=True)) == ["daily_a_19810101"]
    assert common.out_path("nasa_power", "daily_a_19810101").exists() and not old.exists()
    rec = (tmp_path / "nasa_power" / "series.jsonl").read_text(encoding="utf-8")
    assert '"point_id": "a"' in rec and '"station_id": "a"' in rec and '"freq": "1D"' in rec and '"unit": "C"' in rec


def test_modis_retries_400_only_twice(waits):
    s = Session(Resp(400), Resp(400), Resp(200, js={"x": 1}))
    assert modis_ornl._get(s, "https://x/y", {}).json() == {"x": 1}
    assert waits == [30, 60]
    s = Session(Resp(400), Resp(400), Resp(400), Resp(200))
    with pytest.raises(RuntimeError):
        modis_ornl._get(s, "https://x/y", {})
    assert len(s.calls) == 3
    s = Session(*[Resp(503)] * 6)
    with pytest.raises(RuntimeError):
        modis_ornl._get(s, "https://x/y", {})
    assert len(s.calls) == 6 and waits[4:] == [30, 60, 90, 120, 150]


def _om_js(n=1):
    return {"hourly": {"time": ["2026-01-01T00:00", "2026-01-01T01:00"], "temperature_2m": [1.0, 2.0]}}


def test_open_meteo_waits_for_the_quota_and_asks_again(waits, monkeypatch):
    monkeypatch.setattr(open_meteo, "resolve_points", lambda spec: PTS)
    monkeypatch.setattr(open_meteo, "get_secret", lambda *a, **k: None)
    s = Session(Resp(429, headers={"Retry-After": "100"}), Resp(200, js=[_om_js(), _om_js()]),
                Resp(429, headers={"Retry-After": "99999"}), Resp(200, js=[_om_js(), _om_js()]))
    monkeypatch.setattr(open_meteo, "get_session", lambda **k: s)
    opts = default_options(open_meteo.SPEC, today=TODAY, start=dt.date(2024, 1, 1), end=dt.date(2025, 12, 31))
    opts.extra["vars"] = "temperature_2m"
    assert open_meteo.run("archive", opts) == ["archive_era5_land_a-b_2024", "archive_era5_land_a-b_2025"]
    assert waits == [105, 3705]              # Retry-After + 5 s, at most an hour + 5 s
    assert len(s.calls) == 4
    assert "apikey" not in s.calls[0][1]["params"]


def test_open_meteo_no_wait_stops_at_once(waits, monkeypatch):
    monkeypatch.setattr(open_meteo, "resolve_points", lambda spec: PTS)
    monkeypatch.setattr(open_meteo, "get_secret", lambda *a, **k: None)
    s = Session(Resp(429, headers={"Retry-After": "100"}))
    monkeypatch.setattr(open_meteo, "get_session", lambda **k: s)
    opts = default_options(open_meteo.SPEC, today=TODAY, start=dt.date(2024, 1, 1), end=dt.date(2025, 12, 31))
    opts.extra["no_wait"] = True
    assert open_meteo.run("archive", opts) == [] and waits == []


def test_open_meteo_names_do_not_depend_on_today(monkeypatch):
    monkeypatch.setattr(open_meteo, "resolve_points", lambda spec: PTS)
    a = open_meteo.plan("prevruns", default_options(open_meteo.SPEC, today=dt.date(2026, 12, 20)))
    b = open_meteo.plan("prevruns", default_options(open_meteo.SPEC, today=dt.date(2026, 12, 25)))
    assert [c.name for c in a][:30] == [c.name for c in b][:30]
    assert [c.open for c in a].count(True) == 1 and a[-1].open


def test_modis_partial_file_goes_when_the_complete_one_is_written(monkeypatch, tmp_path):
    from soca_fm.ingest.chunks import Chunk
    monkeypatch.setattr(common, "RAW_DIR", tmp_path)
    monkeypatch.setattr(modis_ornl, "dates", lambda *a: [f"A20240{i:02d}" for i in range(1, 13)])
    monkeypatch.setattr(modis_ornl, "DEFAULT", {"MOD13Q1": ["ndvi"]})
    ok = {"scale": "0.0001", "units": "NDVI", "subset": [{"calendar_date": "2024-01-01", "data": [5000]}]}
    answers = [ok, RuntimeError("refused")]

    def subset(*a):
        x = answers.pop(0) if len(answers) > 1 else answers[0]
        if isinstance(x, Exception):
            raise x
        return x
    monkeypatch.setattr(modis_ornl, "subset", subset)
    monkeypatch.setattr(common, "PROVENANCE_DIR", tmp_path / "_prov")
    monkeypatch.setattr(modis_ornl, "plan", lambda product, opts: [Chunk("MOD13Q1_a", item=(PTS[0], "MOD13Q1"))])
    opts = default_options(modis_ornl.SPEC)
    with pytest.raises(RuntimeError, match="nothing was written"):     # the second block failed
        modis_ornl.run("points", opts)
    partial = common.out_path("modis_ornl", "MOD13Q1_a_partial")
    assert partial.exists() and not common.already_done("modis_ornl", "MOD13Q1_a")
    answers[:] = [ok]
    assert modis_ornl.run("points", opts) == ["MOD13Q1_a"]
    assert common.already_done("modis_ornl", "MOD13Q1_a") and not partial.exists()


@pytest.mark.parametrize("product,band,data,kept", [
    ("MOD13Q1", "250m_16_days_NDVI", [-3000, -2000, 10000], [-2000, 10000]),
    ("MOD11A2", "LST_Day_1km", [0, 7500, 14500], [7500, 14500]),
    ("MOD15A2H", "Lai_500m", [0, 100, 249, 255], [0, 100]),
    ("MOD16A2GF", "ET_500m", [-5, 32700, 32761, 32762, 32767], [-5, 32700]),
    ("MOD17A2H", "Gpp_500m", [0, 30000, 32761, 32767], [0, 30000]),
])
def test_modis_codes_for_no_value_are_not_stored(monkeypatch, product, band, data, kept):
    from soca_fm.ingest.chunks import Chunk
    monkeypatch.setattr(modis_ornl, "dates", lambda *a: ["A2024001"])
    monkeypatch.setattr(modis_ornl, "DEFAULT", {product: [band]})
    js = {"scale": "1", "units": "x", "subset": [{"calendar_date": f"2024-01-{i + 1:02d}", "data": [v]} for i, v in enumerate(data)]}
    monkeypatch.setattr(modis_ornl, "subset", lambda *a: js)
    df, _ = modis_ornl._one(Chunk(f"{product}_a", item=(PTS[0], product)), 2000, None)
    assert df["value"].tolist() == kept
    js["subset"] = [s for s in js["subset"] if s["data"][0] not in kept]
    assert modis_ornl._one(Chunk(f"{product}_a", item=(PTS[0], product)), 2000, None)[0].empty  # nothing but codes: no values


def test_every_modis_band_has_a_valid_range():
    assert {b for bands in modis_ornl.DEFAULT.values() for b in bands} == set(modis_ornl.VALID)
