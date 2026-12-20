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


def test_series_store_roundtrip(tmp_path, monkeypatch):
    import pandas as pd
    from soca_fm.dashboard import series_store as ss
    raw = tmp_path / "raw" / "src"
    raw.mkdir(parents=True)
    monkeypatch.setattr(ss, "RAW", tmp_path / "raw")
    monkeypatch.setattr(ss, "STORE", tmp_path / "store")
    monkeypatch.setattr(ss, "ROW_GROUP", 4)
    monkeypatch.setattr(ss, "BUCKET_ROWS", 10)   # force several buckets
    ts = pd.date_range("2020-01-01", periods=12, freq="D", tz="UTC")
    for i in range(3):   # series spread over files
        pd.DataFrame({"series_id": [f"s{j}" for j in range(4) for _ in range(4)],
                      "timestamp": list(ts[i * 4:(i + 1) * 4]) * 4,
                      "value": [float(j * 100 + i * 4 + k) for j in range(4) for k in range(4)]}
                     ).to_parquet(raw / f"part{i}.parquet")
    man = ss.build("src")
    assert man["rows"] == 48 and len(man["series"]) == 4
    st = ss.Store()
    df = st.read("src", "s2")
    assert len(df) == 12 and df["value"].is_monotonic_increasing and set(df["series_id"]) == {"s2"}
    tmin, tmax, lt, lv, n = st.info("src", "s3")
    assert n == 12 and lv == 311.0 and tmax == ts[-1]
    assert not ss.needs_build("src", st)
    files = [(str(p), (p.stat().st_size, p.stat().st_mtime)) for p in raw.glob("*.parquet")]
    assert st.delta("src", files) == []
    # a period is answered from the row groups that hold it, whatever kind of time is asked with
    assert list(st.read("src", "s2", start=ts[8])["timestamp"]) == list(ts[8:])
    assert list(st.read("src", "s1", start=ts[5], end=ts[6].to_pydatetime())["value"]) == [105.0, 106.0]
    assert len(st.read("src", "s0", end=ts[0])) == 1 and len(st.read("src", "s3", start=ts[11] + pd.Timedelta("1s"))) == 0
    # one small new file does not rewrite the source; a fifth of it does, and so does a day
    pd.DataFrame({"series_id": ["s0"], "timestamp": [ts[-1] + pd.Timedelta("1D")], "value": [1.0]}).to_parquet(raw / "new.parquet")
    assert not ss.needs_build("src", st, max_share=0.9) and ss.needs_build("src", st, max_share=0.01)
    assert ss.needs_build("src", st, max_share=0.9, max_age_h=0)
    # times finer than microseconds are cut off, not refused
    pd.DataFrame({"series_id": ["n"], "timestamp": pd.to_datetime(["2021-01-01T00:00:00.123456789Z"]).astype("datetime64[ns, UTC]"),
                  "value": [1.0]}).to_parquet(raw / "nano.parquet")
    assert "n" in ss.build("src")["series"]


def test_inventory_reads_footers(tmp_path):
    import pandas as pd
    from soca_fm.dashboard.collect import Inventory
    ts = pd.date_range("2020-01-01", periods=6, freq="h", tz="UTC")
    f = tmp_path / "a.parquet"
    pd.DataFrame({"series_id": ["x", "x", "y", "y", "y", None], "timestamp": ts, "value": 1.0}).to_parquet(f, row_group_size=2)
    rows, a, b, ids = Inventory._read(f)
    assert rows == 6 and a == ts[0] and b == ts[-1] and ids == {"x", "y"} and a.tzinfo is not None
    g = tmp_path / "text.parquet"                       # times stored as text: read the old way
    pd.DataFrame({"series_id": ["x"], "timestamp": ["2020-01-01T00:00:00Z"], "value": [1.0]}).to_parquet(g)
    rows, a, b, ids = Inventory._read(g)
    assert rows == 1 and a == ts[0] and ids == {"x"}


def test_series_store_invalid_flags(tmp_path, monkeypatch):
    import pandas as pd
    from soca_fm.dashboard import series_store as ss
    raw = tmp_path / "raw" / "eea"
    raw.mkdir(parents=True)
    monkeypatch.setattr(ss, "RAW", tmp_path / "raw")
    monkeypatch.setattr(ss, "STORE", tmp_path / "store")
    ts = pd.date_range("2024-01-01", periods=4, freq="h", tz="UTC")
    pd.DataFrame({"series_id": ["a"] * 4, "timestamp": ts, "value": [1.0, -999.0, 3.0, -999.0],
                  "quality_flag": ["1/1", "-1/1", "2/3", "-99/1"]}).to_parquet(raw / "x.parquet")
    ss.build("eea")
    df = ss.Store().read("eea", "a")
    assert df["value"].isna().tolist() == [False, True, False, True]
    assert ss.Store().info("eea", "a")[3] == 3.0   # latest valid value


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


def test_catalogue_browse(tmp_path, monkeypatch):
    import json
    from soca_fm import semantics
    from soca_fm.dashboard import catalogue as c
    monkeypatch.setattr(c, "RAW", tmp_path / "raw")
    monkeypatch.setattr(c, "PROFILES", tmp_path / "profiles")
    monkeypatch.setattr(c, "_cache", {})
    monkeypatch.setattr(c, "_all", {"sig": None, "df": None, "groups": None, "busy": False})
    table = tmp_path / "semantics.csv"
    table.write_text(semantics.TABLE.read_text(encoding="utf-8"), encoding="utf-8")
    monkeypatch.setattr(semantics, "TABLE", table)
    data = {
        "arso_meteo": [{"series_id": "arso:meteo:1:t2m", "variable": "t2m", "station_id": "1", "station_name": "Ljubljana Bežigrad"},
                       {"series_id": "arso:meteo:2:p", "variable": "p", "station_id": "2", "station_name": "Koper"}],
        "sistat": [{"series_id": "sistat:T:0/1", "table": "T", "table_title": "Deaths", "dims": {"SEX": "Males"}},
                   {"series_id": "sistat:T:0/2", "table": "T", "table_title": "Deaths", "dims": {"SEX": "Females"}}],
        "newsource": [{"series_id": "new:x:foo"}]}
    for src, ms in data.items():
        (tmp_path / "raw" / src).mkdir(parents=True)
        (tmp_path / "raw" / src / "series.jsonl").write_text("\n".join(json.dumps(m) for m in ms), encoding="utf-8")
    r = c.browse()
    assert r["total"] == 5 and {g["source"] for g in r["groups"]} == set(data)
    deaths = [g for g in r["groups"] if g["source"] == "sistat"]
    assert len(deaths) == 1 and deaths[0]["n"] == 2 and deaths[0]["label"] == "Deaths"   # one item per table
    r = c.browse("bezigrad temperature")   # no diacritics; words from name and meaning
    assert [x["series_id"] for x in r["rows"]] == ["arso:meteo:1:t2m"] and r["rows"][0]["source"] == "arso_meteo"
    r = c.browse("", {"theme": "Weather", "item": "arso_meteo:p"})
    assert r["total"] == 1 and len(r["groups"]) == 4   # a selection filters the rows, not the graph's groups
    assert c.browse("no such thing")["rows"] == []
    # an edited range shows without a restart
    import os
    table.write_text(table.read_text(encoding="utf-8").replace("air temperature,air_temperature,°C,air,yes,measured,-50,50", "air temperature,air_temperature,°C,air,yes,measured,-44,50"), encoding="utf-8")
    os.utime(table, (2e9, 2e9))
    assert c.series("arso_meteo", "t2m")["rows"][0]["valid_min"] == -44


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


def test_dashboard_server_basics(tmp_path, monkeypatch):
    """Kept connections, compression, "not modified", errors without their text, operators' parts."""
    import gzip
    import http.client
    import json
    import threading
    import time
    from soca_fm.dashboard import server
    from soca_fm.jobs import common as jc
    static = tmp_path / "static"
    (static / "vendor").mkdir(parents=True)
    (static / "index.html").write_text("<html>" + "x" * 5000 + "</html>", encoding="utf-8")
    (static / "vendor" / "lib.js").write_text("var a = 1;" * 300, encoding="utf-8")
    monkeypatch.setattr(server, "STATIC", static)
    settings = {}
    monkeypatch.setattr(jc, "setting", lambda name, default="": settings.get(name, default))
    monkeypatch.setattr(server.State, "live", {"processes": [{"pid": 1}], "logs": ["l"], "credentials": ["c"],
                                               "disk": {"free_bytes": 1, "path": "D:/x"}, "version": "v", "pollers": []})
    monkeypatch.setattr(server.State, "live_at", 9e12)
    monkeypatch.setattr(server.State, "inventory", None)
    monkeypatch.setattr(server.State, "planner", None)
    srv = server.Server(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        c = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=10)
        # a visitor that hangs up mid-request leaves no traceback in the log
        import io as _io
        import logging
        import socket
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
        monkeypatch.setattr(server, "STATIC", static)
        monkeypatch.setattr(jc, "setting", lambda name, default="": settings.get(name, default))
        monkeypatch.setattr(server.State, "live", {"processes": [{"pid": 1}], "logs": ["l"], "credentials": ["c"],
                                                   "disk": {"free_bytes": 1, "path": "D:/x"}, "version": "v", "pollers": []})
        monkeypatch.setattr(server.State, "live_at", 9e12)
        monkeypatch.setattr(server.State, "inventory", None)
        monkeypatch.setattr(server.State, "planner", None)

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
        r, body = get("/vendor/lib.js")
        assert r.status == 200 and "immutable" in r.getheader("Cache-Control") and body.startswith(b"var a")
        r, body = get("/../../pyproject.toml")
        assert r.status == 404

        monkeypatch.setattr(server, "live_status", lambda: 1 / 0)
        r, body = get("/api/status")
        err = json.loads(body)
        assert r.status == 500 and err["error"] == "internal error" and "division" not in body.decode() and err["ref"]
        monkeypatch.undo()                                                # live_status back (and the rest)
        monkeypatch.setattr(server, "STATIC", static)
        monkeypatch.setattr(jc, "setting", lambda name, default="": settings.get(name, default))
        monkeypatch.setattr(server.State, "live", {"processes": [{"pid": 1}], "logs": ["l"], "credentials": ["c"],
                                                   "disk": {"free_bytes": 1, "path": "D:/x"}, "version": "v", "pollers": []})
        monkeypatch.setattr(server.State, "live_at", 9e12)
        monkeypatch.setattr(server.State, "inventory", None)
        monkeypatch.setattr(server.State, "planner", None)

        r, body = get("/api/status")                                      # nothing set: as before
        assert json.loads(body)["live"]["processes"] == [{"pid": 1}]
        settings["SOCA_FM_OPS_TOKEN"] = "s3cret"
        r, body = get("/api/status")
        live = json.loads(body)["live"]
        assert live["restricted"] and live["processes"] == [] and live["disk"] == {"free_bytes": 1} and live["version"] == "v"
        assert get("/api/rescan", "POST")[0].status == 403 and get("/api/jobs/log?job=nap")[0].status == 403
        assert get("/api/rescan", "POST", **{"X-Ops-Token": "wrong"})[0].status == 403
        assert get("/api/rescan")[0].status == 405 and get("/other", "POST")[0].status == 404
        assert get("/ops-login?token=wrong")[0].status == 403
        r, body = get("/ops-login?token=s3cret")
        assert r.status == 302 and r.getheader("Location") == "/jobs/" and "ops=s3cret" in r.getheader("Set-Cookie")
        r, body = get("/api/status?token=s3cret")
        assert json.loads(body)["live"]["processes"] and "ops=s3cret" in r.getheader("Set-Cookie")
        assert get("/api/rescan", "POST", Cookie="a=b; ops=s3cret")[0].status == 200

        # outsiders: the plan without logs, processes and error texts; alerts as a number; jobs only as "alive"
        class Plan:
            def refresh_schedules(self):
                lim = {"kind": "quota", "reason": "used up", "message": "SECRET", "at": 1, "resume_at": None, "log": "SECRET.log"}
                return {"generated": "g", "done": 1, "total": 2, "seconds": 3, "limits": {"a": lim}, "items": [
                    {"command": "a --x", "source": "a", "state": "limited", "done": 1, "total": 2, "pid": 4711, "limit": lim,
                     "wait": {"state": "queued", "why": "SECRET", "until": 5}, "recent": ["SECRET"], "log": "SECRET.log",
                     "error": "SECRET", "running_command": "SECRET"}]}
        monkeypatch.setattr(server.State, "planner", Plan())
        from soca_fm.dashboard import jobs as dj
        monkeypatch.setattr(dj, "alerts", lambda: {"open": [{"level": "warning", "title": "SECRET"}, {"level": "critical"}],
                                                   "mail_error": "SECRET"})
        monkeypatch.setattr(dj, "snapshot", lambda: {"age_s": 3, "now": 9, "jobs": {"nap": "SECRET"}})
        for p in ("/api/status", "/api/progress", "/api/alerts", "/api/jobs"):
            r, body = get(p)
            assert r.status == 200 and b"SECRET" not in body and b"4711" not in body, p
            assert b"SECRET" in get(p, **{"X-Ops-Token": "s3cret"})[1], p
        assert json.loads(get("/api/alerts")[1]) == {"restricted": True, "count": 2, "worst": "critical"}
        assert json.loads(get("/api/jobs")[1])["age_s"] == 3                # atena's watchdog reads this
        assert json.loads(get("/api/progress")[1])["items"][0]["pid"] is True

        r, _ = get("/")
        assert r.getheader("Referrer-Policy") == "same-origin" and r.getheader("X-Content-Type-Options") == "nosniff"
        assert r.getheader("Strict-Transport-Security") is None              # not over plain HTTP

        # with HTTPS on, HTTP redirects to it, but not for the machine itself or certificate challenges
        monkeypatch.setattr(server.State, "https_port", 443)
        assert get("/api/alerts")[0].status == 200
        real = server.is_loopback
        monkeypatch.setattr(server, "is_loopback", lambda ip: False)
        r, _ = get("/sensors/?a=1", Host="example.org:80")
        assert r.status == 301 and r.getheader("Location") == "https://example.org/sensors/?a=1"
        assert get("/api/rescan", "POST", Host="example.org")[0].status == 308
        assert get("/", Host="evil/x")[0].status == 400
        assert get("/.well-known/acme-challenge/none")[0].status == 404
        monkeypatch.setattr(server.State, "https_port", 0)
        monkeypatch.setattr(server, "is_loopback", real)

        settings["SOCA_FM_OPS_NETWORKS"] = "127.0.0.0/8, nonsense"
        assert get("/api/rescan", "POST")[0].status == 200
    finally:
        srv.shutdown()
        srv.server_close()
    assert server.is_loopback("127.0.0.1") and server.is_loopback("::1") and server.is_loopback("::ffff:127.0.0.1")
    assert not server.is_loopback("10.1.2.3") and not server.is_loopback("junk")
    assert server.ops_allowed("10.1.2.3", "", "", "") and not server.ops_allowed("10.1.2.3", "", "t", "")
    assert server.ops_allowed("::ffff:10.1.2.3", "", "", "10.0.0.0/8") and not server.ops_allowed("11.1.2.3", "", "", "10.0.0.0/8")
    assert server.ops_allowed("2001:db8::1", "", "", "10.0.0.0/8; 2001:db8::/32") and not server.ops_allowed("junk", "x", "t", "10.0.0.0/8")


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
