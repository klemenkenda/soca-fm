"""Hot spots seen by satellites (NASA FIRMS, D-169); the fixtures are rows of NASA's files."""

import dataclasses
import datetime as dt
from pathlib import Path

import pandas as pd
import pytest

from soca_fm.events import hotspots
from soca_fm.ingest import cli, common, firms

FILES = Path(__file__).parent / "fixtures" / "firms"
LIVE, YEAR = ((FILES / f"{n}.csv").read_text(encoding="utf-8") for n in ("live", "year"))
NOW = pd.Timestamp("2026-12-16 03:00", tz="UTC")
BOX = {"type": "Polygon", "coordinates": [[[13.4, 45.4], [16.6, 45.4], [16.6, 46.9], [13.4, 46.9], [13.4, 45.4]]]}


class Nasa:
    def __init__(self):
        self.files = {"J1": LIVE, "J2": LIVE.replace(",N20,", ",N21,")}
        self.written, self.asked, self.years = "Wed, 16 Dec 2026 02:41:28 GMT", [], {}

    def get(self, url, headers=None, **kw):
        name = url.rsplit("/", 1)[-1]
        r = type("R", (), {"status_code": 200, "raise_for_status": lambda s: None})()
        if "/country/" in url:
            self.asked.append(name)
            r.status_code = 200 if name in self.years else 404
            r.content = self.years.get(name, "").encode()
            return r
        text = self.files[name[:2]]
        tag = f'"{hash(text)}"'
        r.status_code = 304 if (headers or {}).get("If-None-Match") == tag else 200
        self.asked.append((name.split("_")[-1][:-4], r.status_code))
        r.headers, r.content = {"ETag": tag, "Last-Modified": self.written}, text.encode()
        return r


@pytest.fixture
def nasa(tmp_path, monkeypatch):
    for name in ("RAW", "CACHE", "PROVENANCE", "OUTBOX", "DATA"):
        monkeypatch.setattr(common, f"{name}_DIR", tmp_path / name.lower() if name != "DATA" else tmp_path)
    monkeypatch.setattr(firms, "country_outline", lambda: BOX)
    monkeypatch.setattr(firms, "RateLimiter", lambda n: common.RateLimiter(0))
    s = Nasa()
    monkeypatch.setattr(firms, "get_session", lambda: s)
    return s


def held(name="hotspots.csv"):
    return pd.read_csv(common.source_dir("firms") / "files" / name)


def test_only_slovenia_is_kept_and_an_unchanged_file_is_not_sent_again(nasa):
    assert firms.run_live(nasa, NOW) == ["live"] and nasa.asked == [("7d", 200)] * 2      # the first time a week back
    assert len(held()) == 6 and set(held()["satellite"]) == {"N20", "N21"}
    assert held()["time"].iloc[0] == "2026-12-15T00:49Z"
    nasa.asked.clear()
    assert firms.run_live(nasa, NOW + pd.Timedelta(minutes=30)) == []                     # the file of 24 hours, the same rows
    assert firms.run_live(nasa, NOW + pd.Timedelta(hours=1)) == [] and nasa.asked == [("24h", 200)] * 2 + [("24h", 304)] * 2
    nasa.asked.clear()
    firms.run_live(nasa, NOW + pd.Timedelta(hours=22))                                    # after a break a week again
    assert nasa.asked == [("7d", 200)] * 2


def test_a_corrected_pass_replaces_the_first_version_and_older_rows_stay(nasa):
    firms.run_live(nasa, NOW)
    lines = LIVE.splitlines()
    nasa.files["J1"] = "\n".join([lines[0], lines[4], lines[2].replace("46.0704", "46.0711")]) + "\n"
    firms.run_live(nasa, NOW + pd.Timedelta(hours=1))
    mine = held()[held()["satellite"] == "N20"]
    assert list(mine["latitude"]) == [46.06975, 46.0711]


def test_a_file_that_stands_still_or_is_no_table_is_an_error_and_the_other_is_stored(nasa):
    nasa.files["J1"] = "<html>maintenance</html>"
    with pytest.raises(RuntimeError, match="J1"):
        firms.run_live(nasa, NOW)
    assert len(held()) == 3
    with pytest.raises(RuntimeError, match="J1, J2"):
        firms.run_live(nasa, NOW + pd.Timedelta(days=2))
    assert len(held()) == 3


def test_a_yearly_file_takes_the_place_of_the_live_rows(nasa):
    firms.run_live(nasa, NOW)
    opts = dataclasses.replace(cli.parse_command(firms, ["history"])[1], today=dt.date(2026, 12, 20), start=dt.date(2025, 1, 1))
    assert firms.run("history", opts) == [] and nasa.asked[-2:] == ["viirs-snpp_2025_Slovenia.csv", "viirs-jpss1_2025_Slovenia.csv"]
    nasa.years["viirs-jpss1_2026_Slovenia.csv"] = YEAR.replace(",N,VIIRS", ",N20,VIIRS").replace("2022-", "2026-")
    opts = dataclasses.replace(opts, today=dt.date(2027, 3, 1), start=dt.date(2026, 1, 1))
    assert firms.run("history", opts) == ["viirs-jpss1_2026"]
    now = held()
    assert (now["satellite"] == "N20").sum() == 8 and (now["satellite"] == "N21").sum() == 3
    assert set(now["confidence"]) <= {"low", "nominal", "high"}
    nasa.asked.clear()
    assert firms.run("history", opts) == [] and nasa.asked == []                           # here, or asked a moment ago


def test_known_sources_of_heat_are_no_hot_spots(nasa):
    nasa.years["viirs-snpp_2022_Slovenia.csv"] = YEAR
    opts = dataclasses.replace(cli.parse_command(firms, ["history"])[1], start=dt.date(2022, 1, 1), end=dt.date(2022, 12, 31))
    firms.run("history", opts)
    firms.run_live(nasa, NOW)
    p = hotspots.parse(common.source_dir("firms") / "files" / "hotspots.csv")
    r = p.rows
    assert p.whole and r["ext_id"].is_unique
    karst, works = r[r["type"] == "satellite_hotspot"], r[r["type"] == "satellite_heat_known"]
    assert len(karst) == 6 and set(karst["t_start"].dt.date) == {dt.date(2022, 7, 21)}     # the great fire on the Karst
    assert {a["heat"] for a in works["attrs"]} == {"cement_works", "steelworks"}
    assert karst["attrs"].iloc[0] == {"satellite": "Suomi NPP", "confidence": "nominal"}


def test_the_words_never_call_a_hot_spot_a_fire():
    import csv

    from soca_fm.events import store

    with store.TYPES.open(encoding="utf-8", newline="") as f:
        names = [r["name_sl"] + r["name_en"] for r in csv.DictReader(f) if r["code"].startswith("satellite_")]
    assert len(names) == 2 and not [n for n in names if "požar" in n.lower() or "fire" in n.lower()]
