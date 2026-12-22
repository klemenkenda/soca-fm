"""Offline unit tests: parsers, calendar, period codes, geography helpers."""
import datetime as dt

import pandas as pd
import pytest

from soca_fm.ingest import arso_meteo, calendar_si, cli, entsoe, energy_charts
from soca_fm.ingest.common import chunk_dates, jsonstat_frame, parse_period, tidy


def test_all_sources_register():
    mods = cli.discover()
    for name, m in mods.items():
        for attr in ("NAME", "DOMAIN", "DESCRIPTION", "AUTH", "run"):
            assert hasattr(m, attr), f"{name} lacks {attr}"
        assert hasattr(m, "SPEC") or hasattr(m, "add_arguments"), f"{name}: neither SPEC nor add_arguments"
    assert {"arso_meteo", "arso_hydro", "eea_aq", "open_meteo", "calendar"} <= set(mods)


@pytest.mark.parametrize("code,expected", [
    ("2000M01", "2000-01-01"), ("2026-W40", "2026-09-28"), ("2025Q3", "2025-07-01"),
    ("2024-07", "2024-07-01"), ("2019", "2019-01-01"), ("2001M02 (provisional data)", "2001-02-01"),
])
def test_parse_period(code, expected):
    assert str(parse_period(code).date()) == expected


def test_chunk_dates_cover_range():
    chunks = list(chunk_dates(dt.date(2024, 1, 1), dt.date(2024, 3, 5), 31))
    assert chunks[0][0] == dt.date(2024, 1, 1) and chunks[-1][1] == dt.date(2024, 3, 5)
    assert all((b - a).days < 31 for a, b in chunks)


def test_easter_and_holidays():
    assert calendar_si.easter(2024) == dt.date(2024, 3, 31)
    assert calendar_si.easter(2025) == dt.date(2025, 4, 20)
    wf = {d for d, _, w in calendar_si.holidays(2015) if w}
    assert dt.date(2015, 1, 2) not in wf          # not work-free 2013–2016
    assert dt.date(2017, 1, 2) in {d for d, _, w in calendar_si.holidays(2017) if w}


def test_calendar_dst():
    df = calendar_si.build(dt.date(2024, 3, 30), dt.date(2024, 4, 1))
    dst = df[df.series_id == "cal:si:dst"].value.tolist()
    assert dst == [0.0, 1.0, 1.0]


def test_webmet_js_literal_and_time():
    payload = ('<pujs><![CDATA[AcademaPUJS.set( { gen:"x(\'yyyy-MM-dd HH:mm\')", '
               'params:{p0:{ pid:"2", name:"t2m", unit:"°C"}}, '
               'points:{_1828:{_117812160:{p0:"11.9"}, _117812170:{p0:"12.0"}}}})]]></pujs>')
    obj = arso_meteo.js_literal_to_obj(payload)
    df = arso_meteo.parse_data(obj, "halfhourly")
    # 117812160 min after 1800-01-01 = 2024-01-01 00:00 CET = 2023-12-31 23:00 UTC
    assert df.timestamp.iloc[0] == pd.Timestamp("2023-12-31 23:00", tz="UTC")
    assert set(df.series_id) == {"arso:meteo:halfhourly:1828:t2m"}


def test_jsonstat_day_dimension():
    js = {"id": ["MESEC", "DAN V MESECU"], "size": [1, 3], "role": {"time": ["MESEC"]},
          "dimension": {"MESEC": {"category": {"index": {"2024M02": 0}}},
                        "DAN V MESECU": {"category": {"index": {"0": 0, "1": 1, "30": 2}}}},
          "value": [100, 5, 7]}
    df, _ = jsonstat_frame(js, "sistat:X", day_dim="DAN V MESECU")
    assert df.timestamp.tolist() == [pd.Timestamp("2024-02-01")]   # total & 30 Feb dropped


def test_entsoe_xml():
    xml = """<?xml version="1.0"?><GL_MarketDocument xmlns="urn:iec62325.351:tc57wg16:451-6:generationloaddocument:3:0">
    <TimeSeries><MktPSRType><psrType>B16</psrType></MktPSRType><Period>
    <timeInterval><start>2024-01-01T00:00Z</start><end>2024-01-01T02:00Z</end></timeInterval>
    <resolution>PT60M</resolution><Point><position>1</position><quantity>5</quantity></Point>
    <Point><position>2</position><quantity>7</quantity></Point></Period></TimeSeries></GL_MarketDocument>"""
    df = entsoe.parse_xml(xml, "generation")
    assert df.series_id.unique().tolist() == ["entsoe:si:generation:solar"]
    assert df.timestamp.iloc[1] == pd.Timestamp("2024-01-01 01:00", tz="UTC")


def test_energy_charts_parse():
    js = {"unix_seconds": [0, 3600], "production_types": [{"name": "Hydro Run-of-River", "data": [1, 2]}]}
    df = energy_charts.parse("public_power", js)
    assert df.series_id.iloc[0] == "ec:si:public_power:hydro_run_of_river"


def test_tidy():
    w = pd.DataFrame({"st": ["a", "a"], "t": ["2024-01-01", "2024-01-02"], "x": [1, 2], "y": [3, 4]})
    out = tidy(w, "st", "t", ["x", "y"], "p")
    assert set(out.series_id) == {"p:a:x", "p:a:y"} and len(out) == 4


def test_arso_aq_daily_parser():
    from xml.etree import ElementTree as ET
    from soca_fm.ingest import arso_live
    xml = """<arsopodatki><postaja sifra="E403" wgs84_dolzina="14.51" wgs84_sirina="46.07">
    <merilno_mesto>LJ Bežigrad</merilno_mesto><datum>2026-12-17</datum><pm10_dnevna>15</pm10_dnevna>
    <pm2.5_dnevna>13</pm2.5_dnevna><o3_max_8urna>66</o3_max_8urna><no2_max_urna></no2_max_urna></postaja></arsopodatki>"""
    df, meta = arso_live.parse_aq_daily(ET.fromstring(xml))
    got = dict(zip(df.series_id, df.value))
    assert got == {"arso:aq:E403:pm10:1d_mean": 15.0, "arso:aq:E403:pm25:1d_mean": 13.0,
                   "arso:aq:E403:o3:1d_max8h": 66.0}
    assert str(df.timestamp.iloc[0]) == "2026-12-17 00:00:00+00:00"


def test_cams_radiation_csv():
    from types import SimpleNamespace
    from soca_fm.ingest.copernicus_cds import parse_point_csv
    raw = ("# Coding: utf-8\n# File format version: 2\n#\n"
           "# Observation period;TOA;Clear sky GHI;GHI;Reliability\n"
           "2004-02-01T00:00:00.0/2004-02-01T01:00:00.0;0.0000;0.0000;0.0000;1.0000\n"
           "2004-02-01T10:00:00.0/2004-02-01T11:00:00.0;512.3;400.1;250.5;1.0000\n").encode()
    df = parse_point_csv(raw, "cams_solar_ts", SimpleNamespace(id="ljubljana"))
    assert set(df["series_id"]) == {f"cds:cams_solar_ts:ljubljana:{c}" for c in ("TOA", "Clear_sky_GHI", "GHI", "Reliability")}
    ghi = df[df["series_id"].str.endswith(":GHI")].sort_values("timestamp")
    assert ghi["value"].tolist() == [0.0, 250.5]
    assert str(ghi["timestamp"].iloc[1]) == "2004-02-01 10:00:00+00:00"


def test_arso_hydro_wfs_coords():
    import json as _json
    from types import SimpleNamespace
    import pandas as pd
    from soca_fm.ingest import arso_hydro as ah
    caps = (b'<wfs:WFS_Capabilities xmlns:wfs="http://www.opengis.net/wfs/2.0"><wfs:FeatureTypeList>'
            b'<wfs:FeatureType><wfs:Name>arso:MM_HID_POVR_VOD_MV</wfs:Name></wfs:FeatureType>'
            b'<wfs:FeatureType><wfs:Name>arso:CESTE</wfs:Name></wfs:FeatureType></wfs:FeatureTypeList></wfs:WFS_Capabilities>')
    feats = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "geometry": {"type": "Point", "coordinates": [13.9, 46.2]}, "properties": {"SIFRA": f"{s}.0", "IME": n}}
        for s, n in [(8492, "Grahovo"), (8500, "Bača pri Modreju"), (1111, "X"), (2222, "Y"), (3333, "Z"), (4444, "W")]]}

    class Sess:
        def get(self, url, params=None, timeout=None):
            if params["request"] == "GetCapabilities":
                return SimpleNamespace(status_code=200, content=caps, raise_for_status=lambda: None, headers={})
            assert params["typeNames"] == "arso:MM_HID_POVR_VOD_MV"
            return SimpleNamespace(status_code=200, headers={"content-type": "application/json;charset=UTF-8"},
                                   json=lambda: feats)

    st = pd.DataFrame({"sifra": ["8492", "8500", "9999", "1111", "2222", "3333", "4444"],
                       "station_name": ["Grahovo", "Bača pri Modreju", "Q", "X", "Y", "Z", "W"],
                       "lat": [46.0, 46.15559, None, None, None, None, None],
                       "lon": [14.0, 13.77555, None, None, None, None, None],
                       "coord_source": ["approximate (settlement)", "hidro_podatki_zadnji", None, None, None, None, None]})
    out = ah.wfs_coords(Sess(), st).set_index("sifra")
    assert out.loc["8492", "lat"] == 46.2 and out.loc["8492", "coord_source"] == "wfs:arso:MM_HID_POVR_VOD_MV"
    assert out.loc["8500", "lat"] == 46.15559 and out.loc["8500", "coord_source"] == "hidro_podatki_zadnji"
    assert pd.isna(out.loc["9999", "lat"])
    assert out.loc["1111", "lon"] == 13.9


def test_gurs_tiles_area_and_layers():
    from soca_fm.dashboard import tiles
    assert tiles.in_slovenia(9, 276, 181)          # Ljubljana area
    assert not tiles.in_slovenia(9, 10, 10)         # far away: not proxied
    assert tiles.layer_for("gurs-topo", 8).endswith("DPK2500")
    assert tiles.layer_for("gurs-topo", 9).endswith("DPK1000")
    assert tiles.layer_for("gurs-topo", 14).endswith("DTK50")
    assert tiles.layer_for("other", 10) is None
    w, s, e, n = tiles._tile_bounds(0, 0, 0)
    assert round(e) == 20037508 and round(n) == 20037508


def test_cmems_to_tidy(tmp_path):
    import numpy as np
    import pytest
    xr = pytest.importorskip("xarray")
    pytest.importorskip("netCDF4")
    from soca_fm.ingest import cmems
    t = np.array(["2020-01-01T00", "2020-01-01T01"], dtype="datetime64[ns]")
    v = np.array([[[0.1, np.nan], [0.3, 0.4]], [[0.2, np.nan], [0.5, 0.6]]])   # one land cell
    ds = xr.Dataset({"zos": (("time", "latitude", "longitude"), v, {"units": "m", "long_name": "Sea surface height"})},
                    coords={"time": t, "latitude": [45.5, 45.55], "longitude": [13.5, 13.55]})
    p = tmp_path / "x.nc"
    ds.to_netcdf(p)
    df, meta = cmems.to_tidy(p, "ssh_my")
    assert len(df) == 6 and df["series_id"].nunique() == 3
    assert "cmems:ssh_my:45.5_13.5:zos" in set(df["series_id"])
    m = {x["series_id"]: x for x in meta}["cmems:ssh_my:45.5_13.5:zos"]
    assert m["unit"] == "m" and m["lat"] == 45.5 and m["freq"] == "1h"


def test_nib_buoy_parse_local_time_and_flags():
    import io as _io
    pytest.importorskip("openpyxl")
    from soca_fm.ingest import nib_buoy
    t = pd.to_datetime(["2024-01-15 12:00", "2024-07-15 12:00", "2024-07-15 12:30"])
    wide = pd.DataFrame({"Date and time": t, "Mean Wind Speed": [3.0, 4.0, 5.0],
                         "Mean Wind Direction": [10.0, 20.0, None],
                         "Waves mean height": [0.2, 0.3, 0.4], "Waves mean direction": [200.0, 655.35, 210.0],
                         "CurrentE (2 m)": [1.5, -2.0, None], "CurrentN (12 m)": [0.1, 0.2, 0.3]})
    buf = _io.BytesIO()
    wide.to_excel(buf, index=False)
    df, meta = nib_buoy.parse(buf.getvalue(), "vector")
    ids = set(df["series_id"])
    assert "nib:buoy:vida:current_e_2m_cms:30min" in ids and "nib:buoy:vida:current_n_12m_cms:30min" in ids
    assert not any("wind_speed" in i or "wave_height" in i for i in ids)   # duplicates of scalar groups
    wd = df[df["series_id"] == "nib:buoy:vida:wave_dir_mean_deg:30min"].set_index("timestamp")
    # local time -> UTC: CET in January (-1 h), CEST in July (-2 h)
    assert wd.index[0] == pd.Timestamp("2024-01-15 11:00", tz="UTC")
    assert wd.index[1] == pd.Timestamp("2024-07-15 10:00", tz="UTC")
    assert wd["quality_flag"].tolist() == [None, "suspect", None]   # 655.35 sentinel
    assert {m.unit for m in meta if m.variable.startswith("current")} == {"cm/s"}


def test_nib_buoy_drops_ambiguous_autumn_hour():
    import io as _io
    pytest.importorskip("openpyxl")
    from soca_fm.ingest import nib_buoy
    wide = pd.DataFrame({"Date and time": pd.to_datetime(["2024-10-27 01:30", "2024-10-27 02:30", "2024-10-27 03:30"]),
                         "Sea Temperature (3m)": [18.0, 18.1, 18.2]})
    buf = _io.BytesIO()
    wide.to_excel(buf, index=False)
    df, _ = nib_buoy.parse(buf.getvalue(), "sea")
    assert len(df) == 2 and df["timestamp"].is_monotonic_increasing


def test_arso_hydro_sea_columns():
    from soca_fm.ingest import arso_hydro as ah
    assert ah._var("Gladina morja [cm]") == "water_level_cm"         # same name as the archive's vodostaj
    assert ah._var("Temperatura morja [°C]") == "water_temp_c"
    assert ah._var("Višina valov [m]") == "wave_height_m"
    assert ah._var("Perioda valovanja [s]") == "wave_period_s"
    assert ah._var("Hitrost morskega toka 2m pod glad. [cm/s]") == "current_speed_2m_cms"
    assert ah._var("Hitrost morskega toka 10m pod glad. [cm/s]") == "current_speed_10m_cms"
    assert {b["sifra"] for b in ah.SEA_BUOYS} == {"9400", "9410"}


def test_outline_bands(monkeypatch):
    import pytest
    pytest.importorskip("shapely")
    from shapely.geometry import Point, shape
    from soca_fm.ingest import geo
    square = {"type": "Polygon", "coordinates": [[[14.0, 46.0], [15.0, 46.0], [15.0, 46.5], [14.0, 46.5], [14.0, 46.0]]]}
    monkeypatch.setattr(geo, "country_outline", lambda: square)
    out = geo.outline_bands((10, 20))
    b10, b20 = (shape(b["geometry"]) for b in out["bands"])
    assert b10.contains(Point(15.12, 46.25)) and not b10.contains(Point(15.15, 46.25))   # ~9 km vs ~11.6 km east
    assert b20.contains(b10)
    assert not b10.contains(Point(15.1, 46.6))   # corner is rounded: (7.7 km, 11 km) -> 13.5 km away


def test_semantics_table_and_lookup():
    import csv
    from soca_fm import semantics as s
    rows = list(csv.DictReader(s.TABLE.open(encoding="utf-8", newline="")))
    keys = [(r["source"], r["variable"]) for r in rows]
    assert len(keys) == len(set(keys)), "duplicate (source, variable) rows"
    for r in rows:
        assert r["outdoor"] in ("yes", "no", ""), r
        assert r["kind"] in ("", "measured", "model", "forecast", "satellite", "derived", "statistic", "metadata"), r
        if r["valid_min"] and r["valid_max"]:
            assert float(r["valid_min"]) < float(r["valid_max"]), r
    assert keys[-1] == ("*", "*")   # catch-all last
    t = s.lookup("arso_meteo", {"series_id": "arso:meteo:1:t2m", "variable": "t2m"})
    assert t["long_name"].startswith("Air temperature") and t["outdoor"] == "yes" and t["matched"]
    assert not s.check(-60, t) and not s.check(60, t) and s.check(-20, t) and s.check(float("nan"), t)
    w = s.lookup("arso_hydro", {"series_id": "arso_hydro:1:water_temp_c", "kind": "ground"})
    assert w["setting"] == "ground water" and "ground" in w["long_name"]
    p = s.lookup("goriva", {"series_id": "goriva:x:price_dizel"})
    assert p["outdoor"] == "" and p["valid_min"] == 0.3 and "price_dizel" in p["long_name"]
    st = s.lookup("sistat", {"series_id": "sistat:T:0/1", "table_title": "Deaths", "dims": {"SEX": "Males"}})
    assert st["long_name"] == "Deaths: Males" and st["kind"] == "statistic"
    u = s.lookup("nowhere", {"series_id": "nowhere:x:foo", "unit": "kg"})
    assert not u["matched"] and u["long_name"] == "foo" and u["unit"] == "kg"


def test_arso_meteo_failed_chunk_not_saved_or_marked_empty(tmp_path, monkeypatch):
    import argparse
    from soca_fm.ingest import arso_meteo as am, common
    monkeypatch.setattr(common, "RAW_DIR", tmp_path)
    monkeypatch.setattr(common, "HAS_PARQUET", False)
    monkeypatch.setattr(am, "stations", lambda *a, **k: pd.DataFrame([{"id": "1", "name": "X", "type": "4"}]))

    def fake_fetch(sess, lim, dataset, vars_, sid, a, b):
        if a.year == 2019 and a.month == 3:
            raise TimeoutError("502")
        df = pd.DataFrame({"series_id": ["arso:meteo:halfhourly:1:t"], "timestamp": [pd.Timestamp(a, tz="UTC")],
                           "value": [1.0]})
        return {"params": {}}, df
    monkeypatch.setattr(am, "fetch", fake_fetch)
    (product,), opts = cli.parse_command(am, ["--dataset", "halfhourly", "--start", "2019-01-01", "--end",
                                              "2020-12-31", "--pause", "0"])
    assert am.run(product, opts) == ["halfhourly_1_2020"]
    assert not common.already_done("arso_meteo", "halfhourly_1_2019")     # failed chunk: retried next run
    assert common.already_done("arso_meteo", "halfhourly_1_2020")
    assert not (tmp_path / "arso_meteo" / "_empty" / "halfhourly_1_2019").exists()


def test_arso_meteo_pacer_pauses_after_outage(monkeypatch):
    from soca_fm.ingest import arso_meteo as am
    slept = []
    monkeypatch.setattr(am.time, "sleep", lambda s: slept.append(s))
    pacer = am.Pacer(pause=3)
    for _ in range(am.OUTAGE_AFTER):
        try:
            with pacer:
                raise TimeoutError("502")
        except TimeoutError:
            pass
    assert slept == [3] * am.OUTAGE_AFTER
    with pacer:   # next request first waits out the outage
        pass
    assert slept[-2:] == [am.OUTAGE_PAUSE_MIN * 60, 3] and pacer.fails == 0


def test_arso_meteo_outage_pause_doubles_then_resets(monkeypatch):
    from soca_fm.ingest import arso_meteo as am
    slept = []
    monkeypatch.setattr(am.time, "sleep", lambda s: slept.append(s))
    pacer = am.Pacer(pause=0)
    for _ in range(am.OUTAGE_AFTER + 6):
        try:
            with pacer:
                raise TimeoutError("502")
        except TimeoutError:
            pass
    assert [s / 60 for s in slept if s] == [15, 30, 60, 120, 240, 240]
    with pacer:
        pass
    assert pacer.fails == 0 and pacer.outage_min == am.OUTAGE_PAUSE_MIN


def test_arso_hydro_stops_when_refused(tmp_path, monkeypatch):
    import argparse
    from soca_fm.ingest import arso_hydro as ah, common
    monkeypatch.setattr(common, "RAW_DIR", tmp_path)
    calls = []

    def refused(*a):
        calls.append(a)
        raise ConnectionError("dropped")
    st = pd.DataFrame([{"sifra": str(i), "kind": "surface"} for i in range(20)])
    monkeypatch.setattr(ah, "_station_table", lambda *a, **k: st)
    monkeypatch.setattr(ah, "fetch_archive", refused)
    monkeypatch.setattr(ah, "arso_session", lambda **k: None)
    (product,), opts = cli.parse_command(ah, [])
    assert product == "archive"
    with pytest.raises(RuntimeError):            # nothing written: the scheduler sees a failed run
        ah.run(product, opts)
    assert len(calls) == ah.MAX_FAILS


def test_write_series_meta_is_quiet_atomic_and_shared(tmp_path, monkeypatch):
    import json
    import os
    import threading
    import time
    from soca_fm.ingest import common as C
    monkeypatch.setattr(C, "RAW_DIR", tmp_path)
    p = C.write_series_meta("s", [{"series_id": "a", "lat": float("nan"), "unit": "m"}, {"series_id": "b"}])
    recs = [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines()]     # strict JSON: no NaN
    assert recs == [{"source": "s", "series_id": "a", "lat": None, "unit": "m"}, {"source": "s", "series_id": "b"}]
    os.utime(p, (1e9, 1e9))
    C.write_series_meta("s", [{"series_id": "b"}, {"series_id": "a", "unit": "m"}])
    assert p.stat().st_mtime == 1e9                                   # nothing new: the file is left alone
    C.write_series_meta("s", [{"series_id": "a", "unit": "cm"}])
    assert p.stat().st_mtime != 1e9 and json.loads(p.read_text(encoding="utf-8").splitlines()[0])["unit"] == "cm"
    assert not list(tmp_path.glob("s/*.part")) and not (tmp_path / "s" / "series.jsonl.lock").exists()

    # writers in parallel lose nothing, and a reader never sees half a file
    stop, bad = threading.Event(), []

    def read():
        while not stop.is_set():
            try:
                for line in p.read_text(encoding="utf-8").splitlines():
                    json.loads(line)
            except ValueError as e:
                bad.append(e)
            except OSError:
                pass
            time.sleep(0.002)
    r = threading.Thread(target=read)
    r.start()
    ws = [threading.Thread(target=lambda k=k: [C.write_series_meta("s", [{"series_id": f"w{k}_{i}", "pad": "x" * 200}])
                                               for i in range(25)]) for k in range(4)]
    [w.start() for w in ws]
    [w.join() for w in ws]
    stop.set()
    r.join()
    ids = {json.loads(line)["series_id"] for line in p.read_text(encoding="utf-8").splitlines()}
    assert not bad and len(ids) == 2 + 100

    lock = tmp_path / "s" / "series.jsonl.lock"                        # left behind by a killed process
    lock.touch()
    os.utime(lock, (1e9, 1e9))
    C.write_series_meta("s", [{"series_id": "after"}])
    assert "after" in p.read_text(encoding="utf-8") and not lock.exists()


def test_web_site_basics(tmp_path, monkeypatch):
    """Kept connections, compression, "not modified", errors without their text, what the machines ask."""
    import gzip
    import http.client
    import io as _io
    import json
    import logging
    import socket
    import threading
    import time
    from soca_fm.dashboard import server
    from soca_fm.jobs import report
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<html>" + "x" * 5000 + "</html>", encoding="utf-8")
    (dist / "assets" / "index-abc.js").write_text("var a = 1;" * 300, encoding="utf-8")
    srv = server.Server(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        # a visitor that hangs up mid-request leaves no traceback in the log
        seen = _io.StringIO()
        h = logging.StreamHandler(seen)
        logging.getLogger("soca_fm.dashboard").addHandler(h)
        monkeypatch.setattr(server.Handler, "handle", lambda self: (_ for _ in ()).throw(ConnectionResetError()))
        s = socket.create_connection(("127.0.0.1", srv.server_address[1]))
        s.close()
        time.sleep(0.3)
        monkeypatch.undo()
        logging.getLogger("soca_fm.dashboard").removeHandler(h)
        assert "Traceback" not in seen.getvalue()

        monkeypatch.setattr(server.Handler, "dist", dist)
        monkeypatch.setattr(server.State, "https_port", 0)
        monkeypatch.setattr(report, "alerts", lambda: {"open": [{"level": "warning", "title": "SECRET"}, {"level": "critical"}],
                                                       "mail_error": "SECRET"})
        monkeypatch.setattr(report, "snapshot", lambda: {"age_s": 3, "now": 9, "jobs": {"nap": "SECRET"}})
        c = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=10)

        def get(path, method="GET", **headers):
            c.request(method, path, headers=headers)
            r = c.getresponse()
            return r, r.read()
        r, body = get("/", **{"Accept-Encoding": "gzip"})
        assert r.status == 200 and r.version == 11 and r.getheader("Content-Encoding") == "gzip"
        assert gzip.decompress(body).startswith(b"<html>") and r.getheader("Cache-Control") == "no-cache"
        sock = c.sock
        r2, body = get("/", **{"If-None-Match": r.getheader("ETag")})
        assert r2.status == 304 and body == b"" and c.sock is sock          # the same connection
        r, body = get("/assets/index-abc.js")
        assert r.status == 200 and "immutable" in r.getheader("Cache-Control") and body.startswith(b"var a")
        assert get("/../../pyproject.toml")[0].status == 404

        # what the machines ask: alerts as a number, jobs only as "alive", nothing of their texts
        for p in ("/api/alerts", "/api/jobs"):
            r, body = get(p)
            assert r.status == 200 and b"SECRET" not in body, p
            assert b"SECRET" not in get(p, **{"X-Ops-Token": "anything"})[1], p   # the old token opens nothing
        assert json.loads(get("/api/alerts")[1]) == {"restricted": True, "count": 2, "worst": "critical"}
        assert json.loads(get("/api/jobs")[1])["age_s"] == 3                # atena's watchdog reads this
        # the old site's own endpoints are gone; an old page's address is the application's to answer
        for p in ("/api/status", "/api/progress", "/api/sensors/sites", "/api/catalogue/sources", "/api/rescan"):
            assert get(p)[0].status == 404, p
        for p in ("/sensors/", "/jobs/", "/catalogue/sources/arso_hydro"):
            assert get(p)[1].startswith(b"<html>"), p
        assert get("/api/rescan", "POST")[0].status == 404 and get("/other", "POST")[0].status == 404
        c.close()
        c = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=10)

        monkeypatch.setattr(report, "alerts", lambda: 1 / 0)
        r, body = get("/api/alerts")
        err = json.loads(body)
        assert r.status == 500 and err["error"] == "internal error" and "division" not in body.decode() and err["ref"]

        r, _ = get("/")
        assert r.getheader("Referrer-Policy") == "same-origin" and r.getheader("X-Content-Type-Options") == "nosniff"
        assert "frame-ancestors 'none'" in r.getheader("Content-Security-Policy")
        assert r.getheader("Strict-Transport-Security") is None              # not over plain HTTP

        # with HTTPS on, HTTP redirects to it, but not for the machine itself or certificate challenges
        monkeypatch.setattr(server.State, "https_port", 443)
        assert get("/api/jobs")[0].status == 200
        monkeypatch.setattr(server, "is_loopback", lambda ip: False)
        r, _ = get("/catalogue?q=1", Host="example.org:80")
        assert r.status == 301 and r.getheader("Location") == "https://example.org/catalogue?q=1"
        assert get("/api/v1/auth/logout", "POST", Host="example.org")[0].status == 308
        c.close()
        c = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=10)
        assert get("/", Host="evil/x")[0].status == 400
        assert get("/.well-known/acme-challenge/none")[0].status == 404
        monkeypatch.undo()

        (dist / "index.html").unlink()                                       # not built: said so, not a blank page
        monkeypatch.setattr(server.Handler, "dist", dist)
        monkeypatch.setattr(server.State, "https_port", 0)
        r, body = get("/")
        assert r.status == 503 and b"not built" in body
    finally:
        srv.shutdown()
        srv.server_close()
    assert server.is_loopback("127.0.0.1") and server.is_loopback("::1") and server.is_loopback("::ffff:127.0.0.1")
    assert not server.is_loopback("10.1.2.3") and not server.is_loopback("junk")


def test_tile_cache_trim(tmp_path, monkeypatch):
    import os
    from soca_fm.dashboard import tiles
    monkeypatch.setattr(tiles, "CACHE", tmp_path)
    for i, z in enumerate((10, 14, 15, 16)):
        f = tmp_path / "gurs-topo" / str(z) / "1" / "1.jpg"
        f.parent.mkdir(parents=True)
        f.write_bytes(b"x" * 1000)
        os.utime(f, (1e9 + i, 1e9 + i))
    assert tiles.trim(max_mb=0.0025) == 2                    # 4 kB -> under 2.5 kB: the two oldest detailed tiles go
    assert sorted(int(p.parent.parent.name) for p in tmp_path.rglob("*.jpg")) == [10, 16]
    assert tiles.trim(max_mb=0) == 1 and (tmp_path / "gurs-topo" / "10" / "1" / "1.jpg").exists()   # the country stays


def test_arso_hydro_hourly_groundwater_is_relative_to_the_surface():
    """The recent page of a well gives cm relative to the surface, not metres above sea level."""
    from soca_fm.ingest import arso_hydro as ah
    t = pd.DataFrame({"Datum": ["20.12.2026 10:00"], "Nivo [cm]": ["-512"], "Temperatura vode [°C]": ["11,4"]})
    df = ah.recent_frame(t, "ground", "0270")
    assert set(df["series_id"]) == {"arso:hydro:ground:0270:gw_level_rel_surface_cm:hourly",
                                    "arso:hydro:ground:0270:water_temp_c:hourly"}
    assert ah.UNITS["gw_level_rel_surface_cm"] == "cm"
    assert df["timestamp"].iloc[0] == pd.Timestamp("2026-12-20 09:00", tz="UTC")
    assert ah._var("Nivo [m n.v.]") == "gw_level_m_asl"          # the archive keeps its name


def test_arso_wells_asks_only_wells_with_a_page_and_does_not_queue_behind_archives(tmp_path, monkeypatch):
    import contextlib
    from soca_fm.ingest import arso_hydro as ah, cli, common
    monkeypatch.setattr(common, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(common, "CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(common, "PROVENANCE_DIR", tmp_path / "_prov")
    monkeypatch.setattr(ah, "arso_session", lambda **k: None)
    monkeypatch.setattr(ah, "turn", lambda *a, **k: contextlib.nullcontext())

    def never(*a, **k):
        raise AssertionError("a live service waits for no archive")
    monkeypatch.setattr(ah, "backfill", never)
    _, opts = cli.parse_command(ah, ["--mode", "wells"])
    with pytest.raises(RuntimeError):                                 # nothing known yet: said, not passed over
        ah.run("wells", opts)
    (tmp_path / "raw" / "arso_hydro").mkdir(parents=True, exist_ok=True)
    for name in ("recent_ground_90040_20261218", "recent_surface_3850_20261218", "archive_ground_10001"):
        (tmp_path / "raw" / "arso_hydro" / f"{name}.parquet").touch()
    asked = []

    def page(sess, kind, sifra):
        asked.append((kind, sifra))
        return pd.DataFrame({"series_id": f"arso:hydro:ground:{sifra}:gw_level_rel_surface_cm:hourly",
                             "timestamp": pd.date_range("2026-12-20", periods=3, freq="h", tz="UTC"), "value": [-1.0, -2.0, -3.0]})
    monkeypatch.setattr(ah, "fetch_recent", page)
    assert ah.run("wells", opts) == [f"recent_ground_90040_{opts.today:%Y%m%d}"] and asked == [("ground", "90040")]


def test_arso_rivers_asks_for_what_the_live_feed_lacks(tmp_path, monkeypatch):
    import contextlib
    from soca_fm.ingest import arso_hydro as ah, cli, common
    monkeypatch.setattr(common, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(common, "CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(common, "PROVENANCE_DIR", tmp_path / "_prov")
    monkeypatch.setattr(ah, "arso_session", lambda **k: None)
    monkeypatch.setattr(ah, "turn", lambda *a, **k: contextlib.nullcontext())

    def never(*a, **k):
        raise AssertionError("a live service waits for no archive")
    monkeypatch.setattr(ah, "backfill", never)
    hydro, live = tmp_path / "raw" / "arso_hydro", tmp_path / "raw" / "arso_live"
    hydro.mkdir(parents=True)
    live.mkdir()

    def feed(day, *stations):
        t = pd.Timestamp(day, tz="UTC") + pd.Timedelta("12h")
        pd.DataFrame({"series_id": [f"arso:hydro:surface:{s}:water_level_cm:live" for s in stations],
                      "timestamp": t, "value": 1.0}).to_parquet(live / f"hydro_{day.replace('-', '')}.parquet")

    asked, broken = [], set()

    def page(sess, kind, sifra):
        asked.append(sifra)
        if sifra in broken:
            raise OSError("no answer")
        t = pd.date_range(end=pd.Timestamp(today, tz="UTC"), periods=720, freq="h")
        return pd.DataFrame({"series_id": f"arso:hydro:{kind}:{sifra}:water_level_cm:hourly", "timestamp": t, "value": 1.0})
    monkeypatch.setattr(ah, "fetch_recent", page)

    def run(day):
        nonlocal today
        today = day
        asked.clear()
        _, opts = cli.parse_command(ah, ["--mode", "rivers"])
        opts.today = dt.date.fromisoformat(day)
        with contextlib.suppress(RuntimeError):
            ah.run("rivers", opts)
        return sorted(asked)

    utc = dt.timezone.utc
    assert [ah._after_wells(dt.datetime(2026, 12, 23, h, m, tzinfo=utc)) for h, m in ((6, 29), (6, 30), (8, 19), (8, 20))] \
        == [0, 6600, 60, 0]
    waits, slept = iter([6600.0, 0.0]), []                            # the first page comes in the time of the wells
    monkeypatch.setattr(ah, "_after_wells", lambda now: next(waits, 0.0))
    monkeypatch.setattr(ah, "long_sleep", lambda s, why: slept.append((s, len(asked))))
    today = ""
    _, opts = cli.parse_command(ah, ["--mode", "rivers"])
    with pytest.raises(RuntimeError, match="no gauge"):               # nothing known yet: said, not passed over
        ah.run("rivers", opts)
    for name in ("recent_surface_1000_20261218", "recent_surface_2000_20261218", "recent_ground_90040_20261218", "archive_surface_3000"):
        (hydro / f"{name}.parquet").touch()
    for d in pd.date_range("2026-12-18", "2027-01-08"):               # 2000 is not in the feed; 1000 leaves it on 9 January
        feed(f"{d:%Y-%m-%d}", "1000")
    for d in pd.date_range("2027-01-09", "2027-01-20"):
        feed(f"{d:%Y-%m-%d}", "4000")
    assert run("2026-12-23") == ["1000", "2000"]                      # once all that have a page
    assert slept == [(6600.0, 0)]                                     # slept once, before the page was asked
    assert run("2026-12-23") == [] == run("2026-12-29")
    broken.add("2000")
    assert run("2026-12-30") == ["2000"] == run("2026-12-31")         # a page that failed is asked again the next day
    broken.clear()
    assert run("2027-01-07") == ["2000"]                              # a week was lost; the page still holds it
    got = pd.concat([pd.read_parquet(f) for f in hydro.glob("recent_surface_2000_*.parquet") if f.stat().st_size])
    t = got["timestamp"].sort_values()
    assert t.is_unique and t.diff().max() == pd.Timedelta("1h")
    assert run("2027-01-10") == []                                    # the day that 1000 lacks may still be on its way
    assert run("2027-01-11") == ["1000"]


def test_arso_hydro_recent_stores_only_new_rows(tmp_path, monkeypatch):
    """The page holds 30 days; a run stores the rows newer than those of the runs before it."""
    import contextlib
    import datetime as dt
    from soca_fm.ingest import arso_hydro as ah, cli, common
    monkeypatch.setattr(common, "RAW_DIR", tmp_path)
    monkeypatch.setattr(common, "PROVENANCE_DIR", tmp_path / "_prov")
    monkeypatch.setattr(ah, "arso_session", lambda **k: None)
    monkeypatch.setattr(ah, "turn", lambda *a, **k: contextlib.nullcontext())
    monkeypatch.setattr(ah, "backfill", lambda *a, **k: contextlib.nullcontext())
    monkeypatch.setattr(ah, "_station_table", lambda *a, **k: pd.DataFrame([{"sifra": "3850", "kind": "surface"}]))
    sid = "arso:hydro:surface:3850:water_level_cm:hourly"
    asked = []

    def page(hours):
        t = pd.date_range("2026-12-18 00:00", periods=hours, freq="h", tz="UTC")
        return pd.DataFrame({"series_id": sid, "timestamp": t, "value": range(hours)})

    def run(day, hours):
        monkeypatch.setattr(ah, "fetch_recent", lambda *a: (asked.append(day), page(hours))[1])
        _, opts = cli.parse_command(ah, ["--mode", "recent"])
        opts.today = dt.date.fromisoformat(day)
        return ah.run("recent", opts)

    assert run("2026-12-19", 30) == ["recent_surface_3850_20261219"]
    assert len(pd.read_parquet(common.out_path("arso_hydro", "recent_surface_3850_20261219"))) == 30
    assert run("2026-12-20", 54) == ["recent_surface_3850_20261220"]            # 24 hours later: 24 new rows
    new = pd.read_parquet(common.out_path("arso_hydro", "recent_surface_3850_20261220"))
    assert len(new) == 24 and new["timestamp"].min() == pd.Timestamp("2026-12-19 06:00", tz="UTC")
    assert run("2026-12-20", 54) == [] and len(asked) == 2                      # the same day again: not asked
    assert run("2026-12-21", 54) == [] and len(asked) == 3                      # nothing new: marked, no file
    assert (tmp_path / "arso_hydro" / "_empty" / "recent_surface_3850_20261221").exists()
    (tmp_path / "arso_hydro" / "_recent_seen.json").write_text("{broken", encoding="utf-8")
    assert ah.load_seen() == {}                                                 # damaged: as if new
