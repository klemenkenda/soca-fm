"""D-188: the monthly jobs of nasa_power, open_meteo, cdse_stats and the points of copernicus_cds."""

import datetime as dt
import json
import os
import time
from pathlib import Path

import pandas as pd
import pytest

from soca_fm.ingest import cdse_stats, common, copernicus_cds, nasa_power, open_meteo, recent
from soca_fm.ingest.chunks import Chunk
from soca_fm.ingest.contract import default_options
from soca_fm.ingest.geo import Point

TODAY = dt.date(2026, 12, 24)
PLACE = Point("a", "A", 46.0, 14.0, 100)


@pytest.fixture
def raw(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "RAW_DIR", tmp_path)
    for m in (nasa_power, open_meteo, copernicus_cds):
        monkeypatch.setattr(m, "resolve_points", lambda spec: [PLACE])
    return tmp_path


def days(a, b, sid="s", value=1.0):
    t = pd.date_range(a, b, tz="UTC")
    return pd.DataFrame({"series_id": sid, "timestamp": t, "value": value})


def values(source, name):
    df = pd.read_parquet(common.out_path(source, name)).dropna(subset=["value"])
    return {f"{t:%Y-%m-%d}": v for t, v in zip(df["timestamp"], df["value"], strict=True)}


def age(source, days_old):
    for p in (common.RAW_DIR / source).glob("*.parquet"):
        os.utime(p, (time.time() - days_old * 86400,) * 2)


class Answer:
    def __init__(self, js=None, status=200, text=""):
        self.js, self.status_code, self.text, self.headers = js, status, text, {}

    def json(self):
        return self.js

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


# ------------------------------------------------------------------ nasa_power
@pytest.fixture
def power(raw, monkeypatch):
    class Site:
        asked, value, down = [], 1.0, False

        def get(self, url, params, timeout):
            self.asked.append((params["start"], params["end"]))
            if self.down:
                return Answer(status=503)
            t = {f"{d:%Y%m%d}": self.value for d in pd.date_range(params["start"], params["end"])}
            return Answer({"properties": {"parameter": {"T2M": t}}, "parameters": {}})

    site = Site()
    site.asked = []
    monkeypatch.setattr(nasa_power, "get_session", lambda: site)
    monkeypatch.setattr(nasa_power, "RateLimiter", lambda s: __import__("contextlib").nullcontext())
    common.save_frame(days("2026-01-01", "2026-12-16", "power:a:T2M"), "nasa_power", "daily_a_19810101_20261218")
    return site


def power_opts(day):
    return default_options(nasa_power.SPEC, today=day)


def test_new_days_go_to_a_file_of_their_own(power, raw):
    history = common.out_path("nasa_power", "daily_a_19810101_20261218")
    before = history.read_bytes()
    power.value = 2.0
    assert nasa_power.run("recent", power_opts(TODAY)) == ["daily_a_19810101_new2026"]
    assert power.asked == [("20260907", "20261223")]  # 100 days before the end of ours
    assert history.read_bytes() == before  # the lake does not read forty years again
    assert nasa_power.run("recent", power_opts(TODAY)) == [] and len(power.asked) == 1


def test_a_year_that_is_over_is_fetched_whole_once(power):
    nasa_power.run("recent", power_opts(TODAY))
    age("nasa_power", 30)
    power.value = 3.0
    assert nasa_power.run("recent", power_opts(dt.date(2027, 2, 5))) == [
        "daily_a_19810101_new2026", "daily_a_19810101_new2027"]  # fmt: skip
    assert power.asked[1:] == [("20260101", "20261231"), ("20270101", "20270204")]
    assert values("nasa_power", "daily_a_19810101_new2026")["2026-01-01"] == 3.0
    age("nasa_power", 30)
    then = dt.datetime(2027, 2, 5).timestamp()  # the time of the file, beside the record of its day
    os.utime(common.out_path("nasa_power", "daily_a_19810101_new2026"), (then, then))
    nasa_power.run("recent", power_opts(dt.date(2027, 3, 5)))
    assert power.asked[3:] == [("20270101", "20270304")]  # the old year no more


def test_what_failed_is_asked_for_the_next_day_and_only_that(power):
    power.down = True
    for _ in range(3):  # the scheduler's tries within the day
        with pytest.raises(RuntimeError):
            nasa_power.run("recent", power_opts(TODAY))
    assert len(power.asked) == 1
    power.down = False
    assert nasa_power.run("recent", power_opts(TODAY + dt.timedelta(days=1)))
    assert len(power.asked) == 2


def test_without_a_history_there_is_nothing_to_go_on_from(power, raw):
    common.out_path("nasa_power", "daily_a_19810101_20261218").unlink()
    assert nasa_power.run("recent", power_opts(TODAY)) == [] and power.asked == []


# ------------------------------------------------------------------ open_meteo
def test_open_meteo_asks_from_our_newest_value_on(raw, monkeypatch):
    asked = []

    def fetch(sess, host, params, **kw):
        asked.append((host.split("/")[2].split("-api")[0], params["start_date"], params["end_date"]))
        t = [str(d) for d in pd.date_range(params["start_date"], params["end_date"])]
        return Answer({"hourly": {"time": t, "x": [5.0] * len(t)}})

    monkeypatch.setattr(open_meteo, "fetch", fetch)
    monkeypatch.setattr(open_meteo, "RECENT", (("archive", "towns"), ("aq", "towns")))
    names = ["archive_era5_land_a_2026", "aq_cams_europe_a_2026"]
    for n, end in zip(names, ("2026-12-13", "2026-12-17"), strict=True):
        common.save_frame(days("2026-01-01", end, f"om:{n.split('_')[0]}:a:x"), "open_meteo", n)
    age("open_meteo", 25)
    assert open_meteo.run("recent", default_options(open_meteo.SPEC, today=TODAY)) == names
    assert asked == [("archive", "2026-09-04", "2026-12-18"), ("air-quality", "2026-12-07", "2026-12-23")]
    got = values("open_meteo", names[0])
    assert (got["2026-09-03"], got["2026-09-04"], len(got)) == (1.0, 5.0, 352)


def test_open_meteo_goes_on_the_next_day_when_the_quota_of_the_day_is_used_up(raw, monkeypatch):
    monkeypatch.setattr(open_meteo, "fetch", lambda *a, **kw: Answer(status=429, text="Daily limit exceeded"))
    monkeypatch.setattr(open_meteo, "RECENT", (("aq", "towns"),))
    with pytest.raises(RuntimeError, match="quota exhausted"):
        open_meteo.run("recent", default_options(open_meteo.SPEC, today=TODAY))


# ------------------------------------------------------------------ cdse_stats
@pytest.fixture
def hub(raw, monkeypatch):
    class Site:
        asked, refuse = [], None

        def post(self, url, json, headers, timeout):
            r = json["aggregation"]["timeRange"]
            self.asked.append(r["from"][:10])
            if self.refuse:
                return Answer(status=403, text=self.refuse)
            stats = {"mean": 2.0, "stDev": 0, "sampleCount": 1, "noDataCount": 0}
            t = pd.date_range(r["from"][:10], r["to"][:10], freq="10D")[:-1]
            return Answer({"data": [{"interval": {"from": f"{d:%Y-%m-%d}T00:00:00Z"},
                                     "outputs": {"ndvi": {"bands": {"B0": {"stats": stats}}}}} for d in t]})  # fmt: skip

    site = Site()
    site.asked = []
    monkeypatch.setattr(cdse_stats, "get_session", lambda: site)
    monkeypatch.setattr(cdse_stats, "RateLimiter", lambda s: __import__("contextlib").nullcontext())
    monkeypatch.setattr(cdse_stats, "token", lambda sess: "t")
    monkeypatch.setattr(cdse_stats, "region_geojson", lambda r: {})
    monkeypatch.setattr(cdse_stats, "nuts3_regions", lambda: {})
    t = pd.date_range("2026-01-01", "2026-12-07", freq="10D", tz="UTC")
    common.save_frame(pd.DataFrame({"series_id": "cdse:s2_ndvi:SI031:ndvi:mean", "timestamp": t, "value": 1.0}),
                      "cdse_stats", "s2_ndvi_SI031_2026")  # fmt: skip
    age("cdse_stats", 25)
    return site


def cdse_opts(day=TODAY):
    opts = default_options(cdse_stats.SPEC, today=day)
    opts.extra["regions"] = "SI031"
    return opts


def test_cdse_keeps_the_ten_days_of_the_year(hub):
    assert cdse_stats.run("recent", cdse_opts()) == ["s2_ndvi_SI031_2026"]
    assert hub.asked == ["2026-11-07"]  # 30 days before, on the grid that begins on 1 January
    got = pd.read_parquet(common.out_path("cdse_stats", "s2_ndvi_SI031_2026"))
    mean = got[got["series_id"].str.endswith(":mean")].dropna(subset=["value"])
    assert sorted(set(mean["timestamp"].diff().dropna())) == [pd.Timedelta("10D")]


def test_cdse_stops_until_the_next_month_when_its_units_are_used_up(hub):
    hub.refuse = json.dumps({"error": {"code": "ACCESS_INSUFFICIENT_PROCESSING_UNITS"}})
    assert cdse_stats.run("recent", cdse_opts()) == [] and len(hub.asked) == 1
    for product, day in (("recent", TODAY), ("zonal", TODAY), ("recent", dt.date(2027, 1, 1))):
        cdse_stats.run(product, cdse_opts(day))
    assert len(hub.asked) == 1
    assert recent.quota_wait("cdse_stats", "CDSE", dt.date(2027, 1, 2)) is None


# ------------------------------------------------------------------ copernicus_cds
def test_copernicus_points_ask_for_the_days_after_the_history(raw, monkeypatch):
    asked = []

    class Client:
        def retrieve(self, dataset, req, target):
            asked.append((dataset.split("-")[1], req["date"][0]))
            if dataset.startswith("cams") and len(asked) < 4:
                raise OSError("the queue is full")
            Path(target).write_bytes(req["date"][0].encode())

    monkeypatch.setattr(copernicus_cds, "client", lambda store: Client())
    monkeypatch.setattr(copernicus_cds, "parse_point_csv", lambda b, product, pt: days(*b.decode().split("/"), product))
    for p, start in (("era5land_ts", "19500102"), ("era5_ts", "19400101"), ("cams_solar_ts", "20040101")):
        common.save_frame(days("2026-06-01", "2026-12-11", p), "copernicus_cds", f"{p}_a_{start}_20261211")
    opts = default_options(copernicus_cds.SPEC, today=TODAY)
    opts.extra["points"] = "a"
    with pytest.raises(RuntimeError, match=r"1 part.s. failed, 2 written; cams_solar_ts_a_20040101_new2026"):
        copernicus_cds.run("recent", opts)
    assert [d for _, d in asked] == ["2026-09-02/2026-12-16"] * 3
    opts.today = TODAY + dt.timedelta(days=1)
    assert copernicus_cds.run("recent", opts) == ["cams_solar_ts_a_20040101_new2026"]  # only what is missing
    assert len(asked) == 4
    assert copernicus_cds.run("era5_ts", opts) == []  # the history itself is not fetched again


def test_a_new_year_has_a_part_of_its_own_only_when_there_are_some_weeks_of_it(raw):
    """In January 96 requests to Copernicus for three days each, beside the 96 for the year that ended."""
    path = common.out_path("nasa_power", "h")
    days("2026-12-01", "2026-12-16").to_parquet(path)
    whole = Chunk("h", dt.date(1981, 1, 1), dt.date(2027, 1, 3), True, PLACE)

    def parts(y, m, d):
        return [(c.name, c.open) for c in recent.tails("nasa_power", [whole], dt.date(y, m, d), dt.timedelta(days=8))[0]]

    assert parts(2026, 12, 20) == [("h_new2026", True)]
    assert parts(2027, 1, 3) == parts(2027, 1, 20) == [("h_new2026", False)]
    assert parts(2027, 1, 21) == parts(2027, 12, 31) == [("h_new2026", False), ("h_new2027", True)]
    assert parts(2028, 1, 3) == [("h_new2026", False), ("h_new2027", False)]
    # a history that itself ends in the new year is followed at once
    days("2026-12-01", "2027-01-02").to_parquet(path)
    assert parts(2027, 1, 5) == [("h_new2027", True)]
