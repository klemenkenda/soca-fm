"""nap on the poller base: names on disk, latest poll wins, raw copies, metadata, the repeated hour
(offline)."""
import gzip
import json
import re
from pathlib import Path

import pandas as pd
import pytest

from soca_fm.ingest import cli, common, nap
from soca_fm.jobs.services import SERVICES

LISTED = (Path(__file__).parent / "fixtures" / "raw_listing" / "nap.txt").read_text(encoding="utf-8").split()


def weather(temp, when="2026-12-19T10:11:00Z"):
    return f"""<?xml version="1.0" encoding="utf-8"?>
<ElaboratedDataPublication xmlns="http://datex2.eu/schema/3/d2Payload" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
 <physicalQuantity xsi:type="SinglePhysicalQuantity">
  <pertinentLocation><coordinatesForDisplay><latitude>46.5</latitude><longitude>14.5</longitude></coordinatesForDisplay></pertinentLocation>
  <source><sourceIdentification>101</sourceIdentification></source>
  <basicData xsi:type="TemperatureInformation">
   <measurementOrCalculationTime><timeValue>{when}</timeValue></measurementOrCalculationTime>
   <temperature><airTemperature><temperature>{temp}</temperature></airTemperature></temperature>
  </basicData>
 </physicalQuantity>
</ElaboratedDataPublication>""".encode()


class Site:
    def __init__(self, page):
        self.page, self.asked = page, []

    def post(self, url, **kw):
        return type("R", (), {"status_code": 200, "raise_for_status": lambda s: None,
                              "json": lambda s: {"access_token": "t", "expires_in": 3600}})()

    def get(self, url, **kw):
        self.asked.append(url.rsplit("/", 1)[-1])
        return type("R", (), {"status_code": 200, "content": self.page, "raise_for_status": lambda s: None})()


@pytest.fixture
def raw(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "RAW_DIR", tmp_path)
    monkeypatch.setattr(common, "PROVENANCE_DIR", tmp_path / "_prov")
    monkeypatch.delenv("SOCA_FM_NO_COMPACT", raising=False)
    monkeypatch.setenv("NAP_USERNAME", "u")
    monkeypatch.setenv("NAP_PASSWORD", "p")
    return tmp_path / "nap"


def poller(when, page):
    p = nap.Nap(Site(page))
    p.now = lambda: pd.Timestamp(when, tz="UTC")
    return p


def test_spec_is_the_service_of_today():
    products, opts = cli.parse_command(nap, ["--loop-minutes", "15"])
    assert products == ["feeds"] and opts.every == pd.Timedelta(minutes=15) and not opts.once
    assert cli.parse_command(nap, ["--datasets", "wind,fcd", "--once"])[1].only == ("wind", "fcd")
    prod, service = nap.SPEC.product("feeds"), next(s for s in SERVICES if s.name == "nap")
    assert prod.job == "nap" and prod.critical and prod.hosts == ("sentinel", "atena")
    assert {k: v.total_seconds() / 60 for k, v in prod.feeds.items()} == service.feeds
    p = nap.Nap()
    assert set(p.feeds) == set(nap.DATASETS) and all(f.keep == "last" for f in p.feeds.values())
    assert not p.feeds["vms"].parsed and p.feeds["vms"].raw_every == 4 and p.feeds["fcd"].raw_every == 0
    assert p.feeds["ev"].time == "fetch" and p.feeds["wind"].time == "feed"


def test_names_on_disk_stay_and_the_latest_poll_of_a_measurement_wins(raw):
    days = {n.split(".")[0] for n in LISTED if n.endswith(".parquet")}
    assert days and all(re.fullmatch(r"[a-z_0-9]+_\d{8}", n) for n in days)
    assert {n.rsplit("_", 1)[0] for n in days} <= set(nap.DATASETS)

    p = poller("2026-12-19 10:15:03", weather(-2.5))
    assert p.run(["weather_dars"], once=True) == {"weather_dars": 1} and p.session.asked[0] == "b2b.weather.dars.datexii33"
    assert [f.name for f in (raw / "_polls" / "20261219").glob("*")] == ["weather_dars_101503.parquet"]
    kept = raw / "files" / "20261219" / "weather_dars_20261219T101503.gz"                 # the name as before
    assert gzip.decompress(kept.read_bytes()) == weather(-2.5)
    prov = (common.PROVENANCE_DIR / "nap.jsonl").read_text(encoding="utf-8") if (common.PROVENANCE_DIR / "nap.jsonl").exists() else ""
    assert not prov or "b2b.weather.dars.datexii33" in prov

    poller("2026-12-19 10:30:04", weather(-9.9)).run(["weather_dars"], once=True)         # the same measurement again
    poller("2026-12-20 00:00:10", weather(-3.0, "2026-12-20T00:00:00Z")).run(["weather_dars"], once=True)
    day = pd.read_parquet(common.out_path("nap", "weather_dars_20261219"))
    assert "weather_dars_20261219" in days and not (raw / "_polls" / "20261219").exists()
    assert list(day["value"]) == [-9.9] and day["fetched"].iloc[0] == pd.Timestamp("2026-12-19 10:30:04", tz="UTC")


def test_raw_only_feed_keeps_every_fourth_answer(raw):
    stamps = ["10:00:00", "10:15:00", "10:30:00", "10:45:00", "11:00:00"]
    state = {"feeds": {}}
    for hms in stamps:
        poller(f"2026-12-19 {hms}", b"<vms/>").poll(["vms"], state, due_only=False)
    kept = sorted(f.name for f in (raw / "files" / "20261219").glob("vms_*"))
    assert kept == ["vms_20261219T100000.gz", "vms_20261219T110000.gz"] and not (raw / "_polls" / "20261219").exists()


def test_metadata_is_written_for_new_series_only(raw, monkeypatch):
    calls = []
    real = nap.write_series_meta
    monkeypatch.setattr(nap, "write_series_meta", lambda name, recs: (calls.append(len(recs)), real(name, recs))[1])
    p = poller("2026-12-19 10:15:03", weather(-2.5))
    p.run(["weather_dars"], once=True)
    p.now = lambda: pd.Timestamp("2026-12-19 10:30:03", tz="UTC")
    p.run(["weather_dars"], once=True)
    assert calls == [1]
    m = json.loads((raw / "series.jsonl").read_text(encoding="utf-8").splitlines()[0])
    assert m["series_id"] == "nap:weather_dars:101:airTemperature" and m["unit"] == "°C" and m["time_source"] == "feed"
    before = (raw / "series.jsonl").stat().st_mtime_ns
    poller("2026-12-19 10:45:03", weather(-2.5)).run(["weather_dars"], once=True)        # a new process
    assert (raw / "series.jsonl").stat().st_mtime_ns == before                            # nothing new: not rewritten


def test_local_time_in_the_repeated_hour_is_the_pass_we_are_in():
    f = pd.Timestamp("2026-10-25 01:20", tz="UTC")
    assert nap._ts("2026-10-25T02:15:00", f) == pd.Timestamp("2026-10-25 01:15", tz="UTC")
    assert nap._ts("2026-10-25T02:15:00", f - pd.Timedelta(hours=1)) == pd.Timestamp("2026-10-25 00:15", tz="UTC")
    assert nap._ts("2026-12-18T12:17:21", f) == pd.Timestamp("2026-12-18 11:17:21", tz="UTC")
    assert nap._ts("2026-12-18T11:11:00Z", f) == pd.Timestamp("2026-12-18 11:11", tz="UTC") and nap._ts(None, f) == f


def test_nap_records_raise_no_warning_about_their_names(raw, monkeypatch, caplog):
    import logging

    from soca_fm.ingest import meta
    monkeypatch.setattr(meta, "_warned", set())
    with caplog.at_level(logging.WARNING):
        poller("2026-12-19 10:15:03", weather(-2.5)).run(["weather_dars"], once=True)
    assert "outside the fixed set" not in caplog.text


def test_metadata_records_keep_the_old_names_and_gain_the_fixed_ones():
    """What the parsers build goes through SeriesMeta: ``station`` and ``param`` stay, the fixed names join them."""
    from soca_fm.ingest import nap

    rec = nap.series_meta({"series_id": "nap:wind:7:speed", "domain": "weather", "dataset": "wind", "station": 7,
                           "param": "speed", "unit": "m/s", "lat": 46.1, "lon": 14.5, "region": "SI"}, "feed").record()
    assert rec == {"series_id": "nap:wind:7:speed", "domain": "weather", "station_id": "7", "variable": "speed",
                   "unit": "m/s", "time_source": "feed", "lat": 46.1, "lon": 14.5, "station": "7", "param": "speed",
                   "dataset": "wind", "region": "SI"}


def test_a_wrong_position_does_not_fail_the_poll():
    from soca_fm.ingest import nap

    rec = nap.series_meta({"series_id": "nap:wind:7:speed", "station": "7", "param": "speed", "lat": 460.1,
                           "lon": 14.5}, "feed").record()
    assert "lat" not in rec and "lon" not in rec and rec["station_id"] == "7"


NAMES = """<d2LogicalModel xmlns="http://datex2.eu/schema/2/2_0"><elaboratedData><source><sourceCountry>si</sourceCountry>
<sourceIdentification>DARS;101</sourceIdentification><sourceName><values><value lang="sl">CVP - Pečica</value>
<value lang="en">CVP - Pecica</value></values></sourceName></source></elaboratedData></d2LogicalModel>""".encode()


class NamedSite(Site):
    """The poll and the table with the names; ``names`` None: the table fails."""

    names = NAMES

    def get(self, url, **kw):
        r = super().get(url, **kw)
        if url.endswith("b2b.weather.dars"):
            if self.names is None:
                raise OSError("no answer")
            r.content = self.names
        return r


def named(raw):
    return [json.loads(x).get("name") for x in (raw / "series.jsonl").read_text(encoding="utf-8").splitlines()]


def test_a_station_gets_the_providers_name_once_a_day_and_keeps_it_when_the_table_fails(raw, monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(nap.time, "monotonic", lambda: clock[0])
    site = NamedSite(weather(-2.5))
    p = nap.Nap(site)
    p.run(["weather_dars"], once=True)
    p.run(["weather_dars"], once=True)
    assert named(raw) == ["Pečica"] and site.asked.count("b2b.weather.dars") == 1       # one question a day
    site.names = NAMES.replace("Pečica".encode(), b"Lemberg")
    clock[0] += nap.NAMES_EVERY
    p.run(["weather_dars"], once=True)
    assert named(raw) == ["Lemberg"]                                                      # the provider renamed it
    broken = NamedSite(weather(-2.5))
    broken.names = None
    assert nap.Nap(broken).run(["weather_dars"], once=True) == {"weather_dars": 1}        # a new process, no table
    assert named(raw) == ["Lemberg"]


def test_the_feed_of_drsi_in_local_time_keeps_its_reading_over_a_restart(raw):
    """'11:11Z' read at 10:15 UTC is 10:11 UTC; still there two hours later, it is the same reading."""
    page = weather(-2.5, "2026-12-19T11:11:00Z")
    for when in ("2026-12-19 10:15:03", "2026-12-19 12:30:03"):
        poller(when, page).run(["weather_drsi2", "weather_drsi1"], once=True)       # a new process each time
    got = {f: pd.concat(pd.read_parquet(p) for p in (raw / "_polls" / "20261219").glob(f"{f}_*")) for f in ("weather_drsi2", "weather_drsi1")}
    assert set(got["weather_drsi2"]["timestamp"]) == {pd.Timestamp("2026-12-19 10:11", tz="UTC")}
    assert set(got["weather_drsi1"]["timestamp"]) == {pd.Timestamp("2026-12-19 11:11", tz="UTC")}  # the others as they say
