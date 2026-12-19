import base64
import gzip
import zipfile

import numpy as np
import pandas as pd
import pytest

from soca_fm.dashboard.road_net import RoadNet
from soca_fm.dashboard import grids as G, heatmap_sources as S, heatmaps as H, road_segments
from soca_fm.ingest import seismic_emsc

BOX = (45.2, 13.0, 47.1, 16.9)


def cells(g):
    return np.frombuffer(base64.b64decode(g["values"]), np.uint8).reshape(g["ny"], g["nx"])


def test_peak_is_at_the_event():
    g = H.density_grid([46.05], [14.5], BOX)
    row, col = np.unravel_index(cells(g).argmax(), (g["ny"], g["nx"]))
    (s, w), (n, e) = g["bounds"]
    assert w + (col + .5) / g["nx"] * (e - w) == pytest.approx(14.5, abs=0.02)
    y0, y1 = H._merc(s), H._merc(n)
    assert H._unmerc(y1 - (row + .5) / g["ny"] * (y1 - y0)) == pytest.approx(46.05, abs=0.02)


def test_density_is_per_100_km2():
    one = H.density_grid([46.05], [14.5], BOX, sigma_km=5)
    assert one["max"] == pytest.approx(100 / (2 * np.pi * 25), rel=0.03)
    assert H.density_grid([46.05] * 4, [14.5] * 4, BOX)["max"] == pytest.approx(4 * one["max"])


def test_no_events_is_transparent():
    g = H.density_grid([], [], BOX)
    assert g["max"] == 0 and not cells(g).any()


def test_field_encoding_keeps_no_data_apart_from_the_minimum():
    b = np.frombuffer(base64.b64decode(H.encode(np.array([np.nan, -5.0, 0, 5]), 5, vmin=-5)), np.uint8)
    assert list(b) == [0, 1, 128, 255]


@pytest.fixture
def quakes(tmp_path, monkeypatch):
    d = tmp_path / "seismic" / "files"
    d.mkdir(parents=True)
    for year, rows in {2025: ["2025-12-30T10:00:00Z,46,14.5,1.0,SLOVENIA"],
                       2026: ["2026-01-02T10:00:00.5Z,46,14.5,,SLOVENIA", "2026-01-03T10:00:00Z,45.9,15.2,2.4,SLOVENIA"],
                       2020: ["2020-12-29T11:19:54Z,45.42,16.26,6.4,CROATIA"]}.items():
        (d / f"events_{year}.csv").write_text("\n".join(["Time,Latitude,Longitude,Magnitude,EventLocationName", *rows]))
    monkeypatch.setattr(H, "RAW", tmp_path)
    H._cache.clear()


def test_periods_cross_the_new_year(quakes):
    now = pd.Timestamp("2026-01-04", tz="UTC")
    n = {p: H.earthquakes(p, now)["n"] for p in ("week", "month", "year", "all")}
    assert n == {"week": 3, "month": 3, "year": 3, "all": 4}
    assert H.earthquakes("week", now)["summary"] == "3 earthquakes, strongest M2.4 on 3 Jan 2026"
    assert "since 2020, strongest M6.4" in H.earthquakes("all", now)["summary"]


def test_api(quakes):
    for m in H.listing():
        assert m["default"] in [p["id"] for p in m["periods"]] and m["kind"] in ("density", "field", "lines")
    assert H.grid("earthquakes")["period"] == "month"
    assert H.grid("earthquakes", "decade") is None and H.grid("nope") is None


def test_last_year_is_fetched_again_in_january(monkeypatch):
    import datetime as dt

    class Jan(dt.date):
        @classmethod
        def today(cls):
            return cls(2027, 1, 5)
    monkeypatch.setattr(seismic_emsc.dt, "date", Jan)
    assert seismic_emsc.settled(2025) and not seismic_emsc.settled(2026) and not seismic_emsc.settled(2027)


def test_lightning(tmp_path, monkeypatch):
    d = tmp_path / "lightning" / "files"
    d.mkdir(parents=True)
    (d / "flashes_2026-07.csv").write_text("slot,time,lat,lon\n2026-07-01T10:00Z,2026-07-01T10:00:01.5Z,46,14.5\n"
                                           "2026-07-02T10:00Z,2026-07-02T10:00:01.0Z,46,14.5\n"
                                           "2026-07-02T10:00Z,2026-07-02T10:00:02.0Z,46.1,14.5\n")
    monkeypatch.setattr(H, "RAW", tmp_path)
    g = H.lightning("all", pd.Timestamp("2026-12-19", tz="UTC"))
    assert g["n"] == 3 and g["summary"] == "3 flashes in and around Slovenia since Jul 2026, most on 2 Jul 2026 (2)"
    assert H.lightning("week", pd.Timestamp("2026-12-19", tz="UTC"))["n"] == 0


# ------------------------------------------------------------------ sources
def test_both_national_grids():
    lat, lon = S.grid_to_wgs84([102722], [467134], old=True)     # NAP counter 1001-11, published in both systems
    assert lat[0] == pytest.approx(46.06786, abs=1e-5) and lon[0] == pytest.approx(14.570367, abs=1e-5)
    lat2, lon2 = S.grid_to_wgs84([102722 + 485], [467134 - 370], old=False)   # the new grid is shifted by about this much
    assert lat2[0] == pytest.approx(lat[0], abs=2e-4) and lon2[0] == pytest.approx(lon[0], abs=2e-4)


def test_interpolation_stays_near_stations_and_in_range():
    lat, lon = np.linspace(46.5, 45.5, 50), np.linspace(14, 15, 50)
    v = S.interpolate([46.0, 46.0], [14.3, 14.7], [10, 20], lat, lon, reach_km=10)
    assert np.nanmin(v) >= 10 and np.nanmax(v) <= 20 and np.isnan(v[0, 0])
    assert not np.isnan(S.interpolate([46.0], [14.3], [10], lat, lon)).any()


def test_field_rows_start_in_the_north():
    lat, lon = np.linspace(47, 45, 21), np.linspace(13, 14, 5)
    g = G.field_grid(np.repeat(lat[:, None], 5, 1), lat, lon, 45, 47)
    b = cells(g)
    assert b[0, 0] == 255 and b[-1, 0] == 1 and (np.diff(b[:, 0].astype(int)) <= 0).all()


def test_outliers():
    v = [5, 5.5, 6, 5, 5.2, 4.8, 5.1, 30]
    assert list(S.drop_outliers(np.linspace(46, 46.1, 8), [14] * 8, v, 7)) == [True] * 7 + [False]


@pytest.fixture
def roads(tmp_path, monkeypatch):
    xml = "".join(f'<predefinedLocationReference xsi:type="PredefinedLocation" id="{i}" version="1"><openlrFunctionalRoadClass>frc7'
                  f'</openlrFunctionalRoadClass><posList>46.0 14.{i} 46.0005 14.{i}</posList></predefinedLocationReference>' for i in (30, 12))
    (tmp_path / "loc.gz").write_bytes(gzip.compress(gzip.compress(xml.encode())))
    assert road_segments.build(tmp_path / "loc.gz", tmp_path / "cache" / "road_segments.npz") == 2
    d = tmp_path / "raw" / "nap" / "_polls" / "20261219"
    d.mkdir(parents=True)
    for hh, ids in (("10", [12, 30]), ("11", [12, 99])):       # 99: not in the segment table
        pd.DataFrame({"series_id": [f"nap:fcd:{i}:travelTime" for i in ids], "value": 10.0,
                      "fetched": pd.Timestamp(f"2026-12-19T{hh}:00Z")}).to_parquet(d / f"fcd_{hh}0000.parquet")
    monkeypatch.setattr(S, "RAW", tmp_path / "raw")
    monkeypatch.setattr(S, "CACHE", tmp_path / "cache")


def test_jams(roads):
    now = pd.Timestamp("2026-12-19T11:05Z")
    g = S.jams("now", now)
    assert g["n"] == 1 and g["lines"][0][1:] == [4600000, 1412000, 4600050, 1412000]
    assert 1 + g["lines"][0][0] / 255 * 60 == pytest.approx(20, abs=2)      # 55.6 m in 10 s
    day = S.jams("day", now)
    assert day["n"] == 2 and day["max"] == 100 and day["lines"][-1][0] == 255
    assert S.jams("now", now + pd.Timedelta(days=3))["lines"] == []


def net():
    """A street of four 100 m stretches running north (the second stored in both directions), and one far away."""
    p = [(46.0 + .0009 * i, 14.5) for i in range(5)]
    segs = [[p[0], p[1]], [p[1], p[2]], [p[2], p[1]], [p[2], p[3]], [p[3], p[4]], [(46.1, 14.5), (46.1009, 14.5)]]
    return RoadNet(np.arange(0, 13, 2), np.array(segs).reshape(-1, 2), np.full(6, 100.0))


def test_road_net():
    n = net()
    assert len(n) == 5                                           # two directions of a road are one stretch
    east = 14.5 + 20 / 77200
    assert list(n.nearest(np.array([46.0004, 46.0013, 46.05, np.nan]), np.array([east, east, 14.5, 14.5]), 50)) == [0, 1, -1, -1]
    v = n.spread([8, 0, 0, 0, 0], 200)
    assert v.sum() / 10 == pytest.approx(8) and v[0] > v[1] > v[3] > 0 and v[4] == 0     # nothing jumps to the other road
    lines = n.lines(np.array([1, 1, 1, 2, -1]))
    assert [g for g, _ in lines] == [1, 2] and len(lines[0][1]) == 8
    assert lines[0][1][0::2] == [4600000, 4600090, 4600180, 4600270]


def test_accidents_are_on_the_road(roads, tmp_path):
    d = tmp_path / "raw" / "police_accidents" / "files"
    d.mkdir(parents=True)
    head = "ZaporednaStevilkaPN;KlasifikacijaNesrece;DatumPN;GeoKoordinataX;GeoKoordinataY;Starost"
    rows = ["1;S SMRTNIM IZIDOM;05.01.2026;{0};30", "1;S SMRTNIM IZIDOM;05.01.2026;{0};50", "2;Z MATERIALNO ŠKODO;07.03.2026;{0};40",
            "3;Z MATERIALNO ŠKODO;07.03.2026;0;0;40", "4;Z MATERIALNO ŠKODO;07.03.2026;102722;467134;40"]
    n, e = 95842.6, 445784.2                                     # 46.00025 N, 14.3 E in the new grid
    with zipfile.ZipFile(d / "pn2026.zip", "w") as z:
        z.writestr("pn2026.csv", "\n".join([head, *rows]).format(f"{n};{e}").encode("cp1250"))
    lat, lon = S.grid_to_wgs84([n], [e], old=False)
    assert abs(lat[0] - 46.00025) < 3e-4 and abs(lon[0] - 14.3) < 3e-4
    g = S.accidents("all", None)
    assert g["n"] == 2 and "Not shown: 2 " in g["summary"] and "Feb 2026" in g["summary"]
    assert len(g["lines"]) == 1 and g["lines"][0][2] == 1430000
    assert S.accidents_serious("years3", None)["n"] == 1
    assert set(pd.read_parquet(tmp_path / "cache" / "accidents_roads.parquet")) == {"day", "serious", "lat", "lon", "road"}


def test_recent_accidents_come_from_the_road_operators(roads, tmp_path):
    rec = ('<situationRecord xsi:type="{}" id="{}"><v><overallStartTime>{}</overallStartTime></v>'
           '<p><latitude>{}</latitude><longitude>{}</longitude></p></situationRecord>')
    acc = [rec.format("Accident", "a", "2026-12-19T10:00:00.001Z", 46.00025, 14.3),
           rec.format("Accident", "b", "2026-12-17T10:00:00Z", 45.5, 15.0),       # no road near: drawn where it is
           rec.format("MaintenanceWorks", "c", "2026-12-19T10:00:00Z", 46.0, 14.3)]
    for stamp, rs in {"20261217T101500": acc[1:2], "20261219T101500": acc, "20261219T103000": acc[:1]}.items():
        d = tmp_path / "raw" / "nap" / "files" / stamp[:8]
        d.mkdir(parents=True, exist_ok=True)
        (d / f"events_{stamp}.gz").write_bytes(gzip.compress(
            ('<S xmlns="http://datex2.eu/schema/3/situation" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
             + "".join(rs) + "</S>").encode()))
    now = pd.Timestamp("2026-12-19T16:00", tz="UTC")
    day, week = S.accidents("day", now), S.accidents("week", now)
    assert day["n"] == 1 and day["lines"][0][0] == pytest.approx(64.5, abs=1) and day["lines"][0][2] == 1430000
    assert week["n"] == 2 and week["lines"][0][1:3] == [4550000, 1500000] and "since 17 Dec 2026" in week["summary"]
    assert week["updated"] == pd.Timestamp("2026-12-19T10:30", tz="UTC").timestamp()
    assert S.accidents("day", now + pd.Timedelta(days=30))["lines"] == []
    old, new = week["events"]                                     # same order as the lines
    assert (old["lat"], old["open"]) == (45.5, False) and old["last_report"].startswith("2026-12-19T10:15")
    assert new["open"] and new["start"].startswith("2026-12-19T10:00") and new["rescue"] == []


def test_details_of_an_accident(tmp_path, monkeypatch):
    from xml.etree import ElementTree
    r = ElementTree.fromstring(
        '<r xmlns="u" id="DARS;1;x"><severity>unknown</severity><validity><overallEndTime>2026-12-19T21:00:00Z</overallEndTime></validity>'
        '<impact><capacityRemaining>50</capacityRemaining></impact><generalPublicComment><value lang="sl">nesreča</value>'
        '<value lang="en">traffic accident</value></generalPublicComment><locationDescription><value>A1</value></locationDescription>'
        '<trafficConstrictionType>roadPartiallyObstructed</trafficConstrictionType><accidentType>accident</accidentType></r>')
    assert S._report(r) == {"road": "A1", "text": "traffic accident", "text_sl": "nesreča", "effect": "road partially obstructed",
                            "capacity": "50", "until": "2026-12-19T21:00:00Z", "reporter": "DARS"}
    d = tmp_path / "sos112" / "files"
    d.mkdir(parents=True)
    t = pd.to_datetime(["2026-12-19T10:20Z", "2026-12-19T14:00Z", "2026-12-19T10:20Z"])
    pd.DataFrame({"start": t, "type": ["Prometna nesreča"] * 3, "municipality": ["near", "late", "far"],
                  "lat": [46.01, 46.01, 46.5], "lon": [14.5] * 3}).to_parquet(d / "live_events.parquet")
    monkeypatch.setattr(S, "RAW", tmp_path)
    assert [x["municipality"] for x in S._rescue_near([(pd.Timestamp("2026-12-19T10:00Z"), 46.0, 14.5)])[0]] == ["near"]


def test_interventions(tmp_path, monkeypatch):
    d = tmp_path / "sos112" / "files"
    d.mkdir(parents=True)
    t = pd.to_datetime(["2026-12-18T05:00Z", "2026-12-19T09:00Z", "2026-12-19T10:00Z"])
    pd.DataFrame({"start": t, "type": ["Požar, eksplozija", "Prometna nesreča", "Tehnična in druga pomoč"],
                  "lat": [46.05, 46.1, np.nan], "lon": [14.5, 14.6, np.nan]}).to_parquet(d / "live_events.parquet")
    monkeypatch.setattr(H, "RAW", tmp_path)
    now = pd.Timestamp("2026-12-19T12:00Z")
    day, week = H.interventions("day", now), H.interventions("week", now)
    assert day["n"] == 1 and "transport accidents 1" in day["summary"] and "Without a place: 1" in day["summary"]
    assert week["n"] == 2 and "Since 18 Dec 2026" in week["summary"] and "Since" not in day["summary"]
    assert H.interventions("day", now + pd.Timedelta(days=9))["n"] == 0


def test_layers_that_can_be_combined_differ_in_colour():
    ramps = [h.ramp for h in H.HEATMAPS.values() if h.kind != "field"]
    assert len(set(ramps)) == len(ramps)
