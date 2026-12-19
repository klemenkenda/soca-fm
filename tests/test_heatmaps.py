import base64

import numpy as np
import pandas as pd
import pytest

from soca_fm.dashboard import heatmaps as H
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
    n = {p: H.earthquakes(p, now)["n"] for p in H.PERIODS}
    assert n == {"week": 3, "month": 3, "year": 3, "all": 4}
    assert H.earthquakes("week", now)["summary"] == "3 earthquakes, strongest M2.4 on 3 Jan 2026"
    assert "since 2020, strongest M6.4" in H.earthquakes("all", now)["summary"]


def test_api(quakes):
    for m in H.listing():
        assert m["default"] in [p["id"] for p in m["periods"]] and m["kind"] in ("density", "field")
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
