"""arso_live on the poller base: the gate, the names on disk, latest wins, no second request after a
restart (offline)."""
import contextlib
import gzip
import json
import logging
import re
import time
from pathlib import Path

import pandas as pd
import pytest

from soca_fm import semantics
from soca_fm.dashboard import schedule
from soca_fm.ingest import arso_live as A, cli, common

LISTED = (Path(__file__).parent / "fixtures" / "raw_listing" / "arso_live.txt").read_text(encoding="utf-8").split()


def hydro(level, when="19.12.2026 11:00"):
    return (f'<arsopodatki><postaja sifra="3850" wgs84_sirina="46.1" wgs84_dolzina="14.5"><merilno_mesto>Medno'
            f'</merilno_mesto><reka>Sava</reka><datum_cet>{when}</datum_cet><vodostaj>{level}</vodostaj>'
            f'</postaja></arsopodatki>').encode()


class Arso:
    def __init__(self, page):
        self.page, self.asked, self.in_turn = page, [], []

    def get(self, url, **kw):
        self.asked.append(next(k for k, u in A.FEEDS.items() if u == url))
        self.in_turn.append(GATE["open"])
        return type("R", (), {"content": self.page, "status_code": 200, "headers": {}, "raise_for_status": lambda s: None})()


GATE = {"open": False}


@contextlib.contextmanager
def turn(name):
    GATE["open"] = True
    try:
        yield
    finally:
        GATE["open"] = False


@pytest.fixture
def raw(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "RAW_DIR", tmp_path)
    monkeypatch.setattr(common, "PROVENANCE_DIR", tmp_path / "_prov")
    monkeypatch.setattr(A, "turn", turn)
    monkeypatch.delenv("SOCA_FM_NO_COMPACT", raising=False)
    return tmp_path / "arso_live"


def poller(when, page):
    p = A.Live(Arso(page))
    p.now = lambda: pd.Timestamp(when, tz="UTC")
    return p


def test_the_scheduled_command_and_spec():
    products, opts = cli.parse_command(A, ["--loop"])
    assert products == ["feeds"] and not opts.once and opts.only is None
    assert cli.parse_command(A, ["--feeds", "aq,hydro", "--once"])[1].only == ("aq", "hydro")
    prod = A.SPEC.product("feeds")
    assert A.SPEC.lane == "arso" and prod.critical and prod.job == "arso_live" and prod.hosts == ("sentinel", "standby")
    assert {f: s.every.total_seconds() / 60 for f, s in A.Live.feeds.items()} == A.EVERY_MIN
    assert all(s.keep == "last" for s in A.Live.feeds.values())


def test_names_on_disk_stay_and_every_request_waits_its_turn(raw, caplog):
    days = {n.split(".")[0] for n in LISTED if re.fullmatch(r"[a-z_]+_\d{8}\.parquet", n)}
    assert days and {n.rsplit("_", 1)[0] for n in days} == set(A.FEEDS) - {"aq_latest"}   # aq_latest: new (D-117)
    caplog.set_level(logging.INFO, logger="soca_fm.ingest")
    p = poller("2026-12-19 10:30:12", hydro(120))
    assert p.run(["hydro"], once=True) == {"hydro": 1}
    assert p.session.asked == ["hydro"] and p.session.in_turn == [True]
    assert [f.name for f in (raw / "_polls" / "20261219").glob("*")] == ["hydro_20261219T1030.parquet"]   # as before
    kept = raw / "files" / "hydro" / "20261219" / "hydro_20261219T1030.xml.gz"
    assert gzip.decompress(kept.read_bytes()) == hydro(120)
    line = next(r.getMessage() for r in caplog.records if "values" in r.getMessage())
    assert schedule._FEED.search(line).group(1) == "hydro"            # the dashboard still finds the feed in the log

    poller("2026-12-19 11:00:05", hydro(125)).run(["hydro"], once=True)          # the same instant, corrected
    poller("2026-12-20 00:00:20", hydro(130, "20.12.2026 01:00")).run(["hydro"], once=True)
    day = pd.read_parquet(common.out_path("arso_live", "hydro_20261219"))
    assert "hydro_20261219" in days and not (raw / "_polls" / "20261219").exists()
    assert list(day["value"]) == [125.0]                                        # the latest snapshot wins
    assert day["timestamp"].iloc[0] == pd.Timestamp("2026-12-19 10:00", tz="UTC")           # CET all year


def test_a_restart_does_not_ask_arso_again_before_a_feed_is_due(raw, monkeypatch):
    clock = {"t": pd.Timestamp("2026-12-19 10:30:00", tz="UTC")}
    monkeypatch.setattr(time, "time", lambda: clock["t"].timestamp())

    def one_round():
        p = poller(str(clock["t"])[:19], hydro(120))
        p.poll(list(A.FEEDS), p.load_state(), due_only=True)
        return p.session.asked

    assert one_round() == ["aq_latest", "aq", "aq_daily", "meteo", "hydro"]   # aq once at the start: what was missed
    clock["t"] += pd.Timedelta(minutes=5)
    assert one_round() == []                                   # a new process five minutes later: nothing is due
    clock["t"] += pd.Timedelta(minutes=26)
    assert one_round() == ["meteo", "hydro"]                   # the 30-minute feeds; air quality waits an hour


def test_metadata(raw):
    poller("2026-12-19 10:30:12", hydro(120)).run(["hydro"], once=True)
    m = json.loads((raw / "series.jsonl").read_text(encoding="utf-8").splitlines()[0])
    assert m["series_id"] == "arso:hydro:surface:3850:water_level_cm:live" and m["domain"] == "hydro"
    assert m["lat"] == 46.1 and m["water_body"] == "Sava" and m["time_source"] == "feed"
    _, aq = A.parse_aq(__import__("xml.etree.ElementTree").etree.ElementTree.fromstring(
        '<a><postaja sifra="E403"><datum_do>2026-12-19 11:00</datum_do><pm10>15</pm10></postaja></a>'))
    r = aq[0].record()
    assert r["pollutant"] == r["variable"] == "pm10" and r["time_label"] == "period_end" and r["freq"] == "1h"


def test_rain_between_two_polls_is_in_the_running_total():
    def page(when, own, total):
        return A.xml_fromstring(
            f"<data><metData><domain_meteosiId>BREGINJ_</domain_meteosiId><valid_UTC>{when} UTC</valid_UTC>"
            f"<rr_val>{own}</rr_val><tp_12h_acc>{total}</tp_12h_acc></metData></data>".encode())

    a, _ = A.parse_meteo(page("20.12.2026 12:20", "3.26", "64.29"))
    b, meta = A.parse_meteo(page("20.12.2026 12:50", "2.37", "71.37"))
    a, b = (f.set_index("series_id")["value"] for f in (a, b))
    total = "arso:obs:BREGINJ:tp_12h_acc"
    assert round(b[total] - a[total], 2) == 7.08 and b["arso:obs:BREGINJ:rr_val"] == 2.37     # 10 of the 30 minutes
    assert total in {m.series_id for m in meta}
    found = semantics.lookup("arso_live", {"variable": "tp_12h_acc"})
    assert found["matched"] and found["unit"] == "mm" and found["quantity_code"] == "precipitation"


def aq_hour(end, no2=20):
    return (f'<arsopodatki><postaja sifra="E403" wgs84_sirina="46.06" wgs84_dolzina="14.51"><merilno_mesto>LJ Bezigrad'
            f'</merilno_mesto><datum_od>x</datum_od><datum_do>{end}</datum_do><no2>{no2}</no2></postaja></arsopodatki>').encode()


class Versions(Arso):
    """ARSO with ETags: an answer that has not changed since the version asked for is a 304."""

    def __init__(self, pages):
        super().__init__(b"")
        self.pages, self.sent = pages, []

    def get(self, url, headers=None, **kw):
        feed = next(k for k, u in A.FEEDS.items() if u == url)
        self.asked.append(feed)
        self.sent.append((headers or {}).get("If-None-Match"))
        page = self.pages[feed]
        tag = f'"{hash(page)}"'
        code = 304 if (headers or {}).get("If-None-Match") == tag else 200
        return type("R", (), {"content": page if code == 200 else b"", "status_code": code,
                              "headers": {"ETag": tag}, "raise_for_status": lambda s: None})()


def test_air_quality_asks_for_the_last_hour_and_the_seven_days_only_to_fill(raw):
    pages = {"aq_latest": aq_hour("2026-12-22 10:00"), "aq": aq_hour("2026-12-22 10:00")}
    p = A.Live(Versions(pages))
    p.now = lambda: pd.Timestamp("2026-12-22 09:05", tz="UTC")
    state = p.load_state()
    p.poll_feed("aq_latest", state), p.poll_feed("aq", state)
    assert p.session.asked == ["aq_latest", "aq"]              # at the start: the seven days once, for what was missed
    p.poll_feed("aq", state)
    assert p.session.asked == ["aq_latest", "aq"]              # then nothing: no hour is missing

    pages["aq_latest"] = aq_hour("2026-12-22 11:00")           # the next hour
    p.poll_feed("aq_latest", state), p.poll_feed("aq", state)
    assert p.session.asked[2:] == ["aq_latest"]

    pages["aq_latest"] = aq_hour("2026-12-22 13:00")           # 12:00 was skipped: filled from the seven days
    p.poll_feed("aq_latest", state), p.poll_feed("aq", state)
    assert p.session.asked[3:] == ["aq_latest", "aq"]


def test_an_answer_that_has_not_changed_is_not_downloaded_again(raw):
    p = A.Live(Versions({"aq_latest": aq_hour("2026-12-22 10:00")}))
    p.now = lambda: pd.Timestamp("2026-12-22 09:05", tz="UTC")
    state = p.load_state()
    assert p.poll_feed("aq_latest", state) == 1
    assert p.poll_feed("aq_latest", state) == 0                # 304: nothing parsed, nothing kept
    assert p.session.sent == [None, p.versions["aq_latest"]]
    assert len(list((raw / "files" / "aq_latest").rglob("*.xml.gz"))) == 1
