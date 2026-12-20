"""Runs of eurostat, calendar, police_accidents, seismic and static against a fake provider (no network)."""
import datetime as dt
import io
import json
import zipfile

import pandas as pd
import pytest

from soca_fm.ingest import calendar_si, cli, common, eurostat, police_accidents, seismic_emsc, static_layers


class Resp:
    def __init__(self, status=200, content=b"", js=None, text=""):
        self.status_code, self.content, self._js, self.text = status, content, js, text

    def json(self):
        return self._js

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def iter_content(self, n):
        yield self.content

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


@pytest.fixture
def raw(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "RAW_DIR", tmp_path)
    monkeypatch.setattr(common, "CACHE_DIR", tmp_path / "_cache")
    return tmp_path


def fake_session(monkeypatch, mod, handler):
    class S:
        def get(self, url, **kw):
            return handler(url, **kw)
    monkeypatch.setattr(mod, "get_session", lambda *a, **k: S())
    monkeypatch.setattr(mod, "RateLimiter", lambda *a: __import__("contextlib").nullcontext(), raising=False)


def run(mod, argv):
    products, opts = cli.parse_command(mod, argv)
    return [n for p in products for n in mod.run(p, opts)]


def test_eurostat_old_and_new_spellings(raw, monkeypatch):
    js = {"id": ["geo", "time"], "size": [1, 2], "role": {"time": ["time"]}, "label": "T",
          "dimension": {"geo": {"category": {"index": {"SI": 0}, "label": {"SI": "Slovenia"}}},
                        "time": {"category": {"index": {"2020": 0, "2021": 1}}}}, "value": [1.0, 2.0]}
    seen = []
    fake_session(monkeypatch, eurostat, lambda url, **kw: (seen.append(kw["params"]), Resp(js=js))[1])
    assert run(eurostat, ["--datasets", "une_rt_m,nrg_cb_em", "--since", "2000-W01"]) == ["une_rt_m", "nrg_cb_em"]
    assert ("sinceTimePeriod", "2000-W01") in seen[0]
    assert run(eurostat, ["--datasets", "une_rt_m"]) == []                 # on disk: not asked again
    assert run(eurostat, ["--datasets", "une_rt_m", "--force", "--start", "2005-03-01"]) == ["une_rt_m"]
    assert ("sinceTimePeriod", "2005") in seen[-1]
    rec = json.loads((raw / "eurostat" / "series.jsonl").read_text(encoding="utf-8").splitlines()[0])
    assert rec["dataset"] == "une_rt_m" and rec["region"] == "Slovenia" and rec["domain"] == "socio"


def test_eurostat_failed_dataset_is_an_error(raw, monkeypatch):
    fake_session(monkeypatch, eurostat, lambda url, **kw: Resp(status=500))
    with pytest.raises(RuntimeError):
        run(eurostat, ["--datasets", "une_rt_m"])


def test_calendar_builds_and_is_dry(raw, monkeypatch):
    names = run(calendar_si, ["--start", "2024-01-01", "--end", "2024-01-31"])
    assert names == ["calendar_daily"]
    df = pd.read_parquet(raw / "calendar" / "calendar_daily.parquet")
    assert set(df.series_id) == {f"cal:si:{k}" for k in ("public_holiday", "work_free", "weekend", "dst", "days_to_easter")}
    rec = {json.loads(x)["series_id"]: json.loads(x) for x in (raw / "calendar" / "series.jsonl").read_text(encoding="utf-8").splitlines()}
    assert rec["cal:si:dst"]["freq"] == "1D" and rec["cal:si:dst"]["period"] == "1 day" and rec["cal:si:dst"]["unit"] == "bool"
    products, opts = cli.parse_command(calendar_si, ["--school", "--official", "--dry-run"])
    assert calendar_si.run("daily", opts) == ["school_holidays_daily"]     # calendar_daily was built a moment ago; no network in a dry run


def test_police_year_chunks(raw, monkeypatch):
    csv = ("ZaporednaStevilkaPN;DatumPN;KlasifikacijaNesrece;UpravnaEnotaStoritve\n"
           "1;02.01.2020;S smrtnim izidom;Črnomelj\n2;03.01.2020;Z lažjo poškodbo;Šentjur  pri Celju\n")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("pn2020.csv", csv)
    asked = []
    fake_session(monkeypatch, police_accidents, lambda url, **kw: (asked.append(url), Resp(content=buf.getvalue()) if "2020" in url else Resp(status=404))[1])
    assert run(police_accidents, ["--start-year", "2019", "--end-year", "2020"]) == ["accidents_2020"]
    assert (raw / "police_accidents" / "_empty" / "accidents_2019").exists()    # closed and empty: not asked again
    assert (raw / "police_accidents" / "files" / "pn2020.zip").exists()
    assert "police:ue:crnomelj:accidents:total" in set(pd.read_parquet(raw / "police_accidents" / "accidents_2020.parquet").series_id)
    asked.clear()
    run(police_accidents, ["--start-year", "2019", "--end-year", "2020"])
    assert asked == []


def test_seismic_years(raw, monkeypatch):
    text = "#EventID|Time|Latitude|Longitude|Magnitude\nx|2025-03-01T10:00:00.0Z|46|14|2.5\ny|2025-03-01T11:00:00.0Z|46|14|3.1\n"
    fake_session(monkeypatch, seismic_emsc, lambda url, **kw: Resp(text=text))
    assert run(seismic_emsc, ["--start-year", "2025", "--end-year", "2025"]) == ["events_2025"]
    assert (raw / "seismic" / "files" / "events_2025.csv").exists()
    df = pd.read_parquet(raw / "seismic" / "events_2025.parquet")
    assert df[df.series_id == "emsc:si:event_count"].value.tolist() == [2.0]
    recs = (raw / "seismic" / "series.jsonl").read_text(encoding="utf-8")
    assert "emsc:si:max_magnitude" in recs and '"freq": "1D"' in recs


def test_static_layers_dry_run_and_download(raw, monkeypatch):
    fake_session(monkeypatch, static_layers, lambda url, **kw: Resp(content=b"x") if "LEVL_0" in url else Resp(status=404))
    _, opts = cli.parse_command(static_layers, ["--layers", "nuts", "--dry-run"])
    assert static_layers.run("layers", opts) == [f"nuts/NUTS_RG_01M_2021_4326_LEVL_{i}.geojson" for i in range(4)]
    assert not (raw / "static" / "files").exists()
    assert run(static_layers, ["--layers", "nuts"]) == ["nuts/NUTS_RG_01M_2021_4326_LEVL_0.geojson"]
    with pytest.raises(SystemExit):
        run(static_layers, ["--layers", "nope"])
