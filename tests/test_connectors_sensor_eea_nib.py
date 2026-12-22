"""Offline tests of the contract form of sensor_community, eea_aq and nib_buoy (plan 09 D)."""
import contextlib
import datetime as dt
import json
import os

import pandas as pd
import pytest

from soca_fm.forecast import dataset
from soca_fm.forecast.targets import SeriesInfo
from soca_fm.ingest import cli, common, eea_aq, nib_buoy, sensor_community
from soca_fm.ingest.chunks import Chunk
from soca_fm.ingest.contract import default_options
from soca_fm.registry import normalise

TODAY = dt.date(2026, 12, 20)


@pytest.fixture
def raw(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "RAW_DIR", tmp_path)
    return tmp_path


# ------------------------------------------------------------------ sensor_community
SENSOR = {"type": "SDS011", "lat": 46.05, "lon": 14.5, "elevation": "300", "location": 4950}


def test_sensor_plan_from_the_cache(raw):
    opts = default_options(sensor_community.SPEC, today=TODAY)
    assert sensor_community.plan("archive", opts) == []                      # no cache, no sensors
    (raw / "sensor_community").mkdir(exist_ok=True)
    (raw / "sensor_community" / "sensors.json").write_text(json.dumps({"7": SENSOR}), "utf-8")
    chunks = sensor_community.plan("archive", opts)
    assert chunks[0].name == "7_2026-12" and chunks[-1].name == "7_2015-10"     # newest first
    assert [c.name for c in chunks if c.open] == ["7_2026-12"]
    assert chunks[0].end == dt.date(2026, 12, 19)
    # the first days of a month: the month before is still open (three days of grace)
    opts = default_options(sensor_community.SPEC, today=dt.date(2026, 12, 2))
    assert [c.name for c in sensor_community.plan("archive", opts) if c.open] == ["7_2026-12", "7_2026-11"]


def test_sensor_run_gap_marks_old_months_empty_and_writes_meta(raw, monkeypatch):
    (raw / "sensor_community").mkdir(exist_ok=True)
    (raw / "sensor_community" / "sensors.json").write_text(json.dumps({"7": SENSOR}), "utf-8")
    asked = []

    class Arc:
        def __init__(self, today):
            pass

        def sensors(self):
            return sensor_community.known_sensors()

        def month(self, sid, kind, days, probe):
            asked.append((days[0].strftime("%Y-%m"), probe))
            if days[0] >= dt.date(2026, 11, 1):
                return pd.DataFrame({"series_id": f"sensor_community:{sid}:pm10",
                                     "timestamp": pd.to_datetime(["2026-11-05T00:00Z"]), "value": [3.0]})
            return pd.DataFrame()

    monkeypatch.setattr(sensor_community, "Archive", Arc)
    opts = default_options(sensor_community.SPEC, today=TODAY)
    names = sensor_community.run("archive", opts)
    assert names == ["7_2026-12", "7_2026-11"]
    assert asked[2] == ("2026-10", False) and asked[3] == ("2026-09", True)      # probe after the first empty month
    assert len([a for a in asked if a[0] < "2026-11"]) == 12                       # then the sensor "did not exist"
    empty = {p.name for p in (raw / "sensor_community" / "_empty").iterdir()}
    assert "7_2026-10" in empty and "7_2015-10" in empty and "7_2026-11" not in empty
    rec = [json.loads(line) for line in (raw / "sensor_community" / "series.jsonl").read_text("utf-8").splitlines()]
    r = next(x for x in rec if x["series_id"] == "sensor_community:7:pm10")
    assert (r["station_id"], r["freq"], r["period"], r["statistic"], r["lat"]) == ("4950", "15min", "15 minutes", "mean", 46.05)
    assert r["station_name"].startswith("Ljubljana") and r["covariate_type"] == "past"
    # the second run asks only for what is open
    asked.clear()
    assert sensor_community.run("archive", opts) == []
    opts.dry_run = True
    assert sensor_community.run("archive", opts) == []        # a fresh file is not asked for again (20 h)


def test_sensor_dry_run_fetches_nothing(raw, monkeypatch):
    (raw / "sensor_community").mkdir(exist_ok=True)
    (raw / "sensor_community" / "sensors.json").write_text(json.dumps({"7": SENSOR}), "utf-8")
    monkeypatch.setattr(sensor_community, "Archive", lambda *a: pytest.fail("a dry run asks nobody"))
    opts = default_options(sensor_community.SPEC, today=TODAY, dry_run=True)
    names = sensor_community.run("archive", opts)
    assert names[0] == "7_2026-12" and len(names) == 135


# ------------------------------------------------------------------ eea_aq
def test_eea_old_spellings():
    m = eea_aq
    assert cli.parse_command(m, [])[0] == ["airbase", "e1a", "e2a"]
    assert cli.parse_command(m, ["--datasets", "1,2,3"])[0] == ["e2a", "e1a", "airbase"]
    assert cli.parse_command(m, ["--datasets", "1"])[0] == ["e2a"]
    products, opts = cli.parse_command(m, ["--stations-only"])
    assert products == ["stations"]
    products, opts = cli.parse_command(m, ["--datasets", "2", "--agg", "day", "--pollutants", "NO2", "--force"])
    assert products == ["e1a"] and opts.agg == "day" and opts.pollutants == "NO2" and opts.force


def test_eea_plan_and_run(raw, monkeypatch):
    urls = {2: ["https://x/a/SPO-SI0001A_00001_100.parquet"], 1: ["https://x/a/SPO-SI0002A_00008_100.parquet"]}
    seen = []
    monkeypatch.setattr(eea_aq, "parquet_urls", lambda sess, ds, pols, agg, year: (seen.append((ds, agg, year)), urls[ds])[1])
    monkeypatch.setattr(eea_aq, "station_metadata", lambda sess: None)
    monkeypatch.setattr(eea_aq, "HAS_PARQUET", True)
    opts = default_options(eea_aq.SPEC, today=TODAY)
    chunks = eea_aq.plan("e1a", opts, sess=object())
    assert [c.name for c in chunks] == ["E1a_SPO-SI0001A_00001_100"] and not chunks[0].open
    assert {(a, y) for ds, a, y in seen} == {(a, y) for a in ("hour", "day") for y in range(2013, 2027)}
    assert [c.open for c in eea_aq.plan("e2a", opts, sess=object())] == [True]

    class Sess:
        def get(self, url, timeout=None):
            return type("R", (), {"status_code": 200, "content": b"PAR1"})()

    monkeypatch.setattr(eea_aq, "get_session", lambda: Sess())
    monkeypatch.setattr(eea_aq, "to_tidy", lambda path: pd.DataFrame({
        "series_id": ["eea:aq:SPO-SI0001A_00001_100:NO2:hour"], "timestamp": pd.to_datetime(["2020-01-01T00:00Z"]),
        "value": [1.0], "quality_flag": ["1/1"]}))
    assert eea_aq.run("e1a", opts) == ["E1a_SPO-SI0001A_00001_100"]
    assert (raw / "eea_aq" / "files" / "E1a" / "SPO-SI0001A_00001_100.parquet").read_bytes() == b"PAR1"
    rec = json.loads((raw / "eea_aq" / "series.jsonl").read_text("utf-8").splitlines()[0])
    assert (rec["station_code"], rec["station_id"], rec["pollutant"], rec["freq"], rec["period"], rec["unit"],
            rec["dataset"], rec["sampling_point"]) == ("SI0001A", "SI0001A", "NO2", "1h", "1 hour", "µg/m3", "E1a",
                                                        "SPO-SI0001A_00001_100")
    assert rec["time_label"] == "period_end"
    # a series written before the label was known gets it at the next run, though its file is not fetched again
    path = raw / "eea_aq" / "series.jsonl"
    day = {"series_id": "eea:aq:SPO-SI0001A_00005_100:PM10:day", "period": "1 day"}
    path.write_text("".join(json.dumps(r) + "\n" for r in ({k: v for k, v in rec.items() if k != "time_label"}, day)),
                    encoding="utf-8")
    assert eea_aq.run("e1a", opts) == []                           # on disk: not asked again
    hour, day_now = [json.loads(x) for x in path.read_text("utf-8").splitlines()]
    assert hour == rec and "time_label" not in day_now
    before = path.stat().st_mtime_ns
    eea_aq.label_series()
    assert path.stat().st_mtime_ns == before                       # nothing to say: not written


def test_an_hour_of_eea_is_the_same_hour_as_in_arsos_own_feed(tmp_path):
    """PM10 of one station on 2026-12-22 as both publishers gave it: ARSO rounds and stamps the end of the
    hour in UTC, EEA's Start is in UTC+1. The forecast fills gaps of the one with the other."""
    f = tmp_path / "SPO-SI0001A_00005_101.parquet"
    start = pd.date_range("2026-12-22 12:00", periods=6, freq="h")
    pd.DataFrame({
        "Samplingpoint": "SI/SPO-SI0001A_00005_101", "Pollutant": 5, "Start": start, "End": start + pd.Timedelta("1h"),
        "Value": [12.52, 11.88, 12.54, 11.78, 13.45, 18.51], "AggType": "hour", "Validity": 1, "Verification": 3,
    }).to_parquet(f)
    arso_ts = pd.date_range("2026-12-22T12:00Z", periods=6, freq="h")
    feeds = [
        ("eea_aq", eea_aq.to_tidy(f), eea_aq.meta_of("eea:aq:SPO-SI0001A_00005_101:PM10:hour", "E2a").record()),
        ("arso_live", pd.DataFrame({"timestamp": arso_ts, "value": [13, 12, 13, 12, 13, 19]}),
         {"series_id": "arso:aq:E411:pm10:1h", "domain": "aq", "variable": "pm10", "period": "1 hour",
          "time_label": "period_end"}),
    ]
    infos, rows = [], []
    for i, (source, df, meta) in enumerate(feeds):
        r = normalise.normalise(source, meta)
        infos.append(SeriesInfo(i, r.key, source, statistic=r.statistic, period=pd.Timedelta(r.period).to_pytimedelta(),
                                time_label=r.time_label))
        rows.append(pd.DataFrame({"series_id": i, "ts": df["timestamp"], "value": df["value"].astype(float)}))
    assert [s.time_label for s in infos] == ["period_end", "period_end"]
    eea, arso = dataset.to_grid(pd.concat(rows), infos, pd.Timedelta("1h"), arso_ts)
    assert eea.round().tolist() == [13, 12, 13, 12, 13, 19] == arso.tolist()


# ------------------------------------------------------------------ nib_buoy
def test_nib_old_spellings_and_plan():
    products, opts = cli.parse_command(nib_buoy, ["--start-year", "2026"])
    opts.today = TODAY
    assert products == ["archive"]
    assert [c.name for c in nib_buoy.plan("archive", opts)] == [f"{g}_2026" for g in nib_buoy.GROUPS]
    products, opts = cli.parse_command(nib_buoy, ["--groups", "sea,wind", "--start-year", "2024", "--end-year", "2025"])
    opts.today = TODAY
    chunks = nib_buoy.plan("archive", opts)
    assert [c.name for c in chunks] == ["sea_2024", "sea_2025", "wind_2024", "wind_2025"] and not any(c.open for c in chunks)
    opts = default_options(nib_buoy.SPEC, today=TODAY)
    chunks = nib_buoy.plan("archive", opts)
    assert len(chunks) == 6 * 19 and [c.name for c in chunks if c.open] == [f"{g}_2026" for g in nib_buoy.GROUPS]
    with pytest.raises(SystemExit):
        nib_buoy.plan("archive", default_options(nib_buoy.SPEC, today=TODAY, only=("nosuch",)))


def test_nib_run_marks_closed_empty_and_keeps_going(raw, monkeypatch):
    monkeypatch.setattr(nib_buoy, "_session", lambda: object())
    calls = []

    def fake_fetch(sess, group, start, end, depths=None):
        calls.append((group, start[:4]))
        if start.startswith("2024"):
            raise ValueError("not an Excel file")
        return b"PK"

    monkeypatch.setattr(nib_buoy, "fetch", fake_fetch)
    monkeypatch.setattr(nib_buoy, "parse", lambda content, group: (pd.DataFrame(columns=["series_id", "timestamp", "value", "quality_flag"]), []))
    _, opts = cli.parse_command(nib_buoy, ["--groups", "sea", "--start-year", "2024", "--end-year", "2026"])
    opts.today = TODAY
    with pytest.raises(RuntimeError):        # one chunk failed and nothing was written: the exit code says so
        nib_buoy.run("archive", opts)
    assert [c[1] for c in calls] == ["2024", "2025", "2026"]
    assert {p.name for p in (raw / "nib_buoy" / "_empty").iterdir()} == {"sea_2025"}      # 2024 failed, 2026 is open


def test_citizen_pm_in_humid_air_and_at_the_top_of_the_range_is_invalid(raw, monkeypatch):
    csv = ("sensor_id;sensor_type;location;lat;lon;timestamp;P1;durP1;ratioP1;P2\n"
           "7;SDS011;4950;46.05;14.5;2026-12-18T00:01:00;1045.4;;;700.1\n"
           "7;SDS011;4950;46.05;14.5;2026-12-18T00:16:00;999.9;;;640.0\n"
           "7;SDS011;4950;46.05;14.5;2026-12-18T00:31:00;12.0;;;8.0\n")
    pm = sensor_community.parse_day(csv, 7)
    flags = dict(zip(pm["series_id"] + "@" + pm["timestamp"].dt.strftime("%H%M"), pm["quality_flag"]))
    assert flags["sensor_community:7:pm10@0000"] == flags["sensor_community:7:pm10@0015"] == "invalid"   # the top
    assert flags["sensor_community:7:pm25@0000"] == "" and flags["sensor_community:7:pm10@0030"] == ""

    (raw / "sensor_community").mkdir(exist_ok=True)
    dht = {**SENSOR, "type": "DHT22"}
    (raw / "sensor_community" / "sensors.json").write_text(json.dumps({"7": SENSOR, "8": dht}), "utf-8")
    opts = default_options(sensor_community.SPEC, today=TODAY)
    assert [c.name for c in sensor_community.plan("archive", opts)][:1] == ["8_2026-12"]   # humidity first
    t = pd.to_datetime(["2026-12-18T00:00Z", "2026-12-18T00:30Z"])
    written = {}

    class Arc:
        def __init__(self, today):
            pass

        def sensors(self):
            return sensor_community.known_sensors()

        def month(self, sid, kind, days, probe):
            if days[0] != dt.date(2026, 12, 1):
                return pd.DataFrame()
            if sid == 8:
                return pd.DataFrame({"series_id": "sensor_community:8:humidity", "timestamp": t, "value": [100.0, 80.0],
                                     "quality_flag": ""})
            return pd.DataFrame({"series_id": "sensor_community:7:pm25", "timestamp": t, "value": [600.0, 9.0],
                                 "quality_flag": ""})

    monkeypatch.setattr(sensor_community, "Archive", Arc)
    real = sensor_community.run_chunks

    def keep(name, chunks, fetch_one, opts, **kw):
        def spy(c):
            df = fetch_one(c)
            if df is not None:
                written[c.name] = df
            return df
        return real(name, chunks, spy, opts, **kw)

    monkeypatch.setattr(sensor_community, "run_chunks", keep)
    sensor_community.run("archive", default_options(sensor_community.SPEC, today=TODAY, end=dt.date(2026, 12, 19),
                                                    start=dt.date(2026, 12, 1)))
    assert list(written["7_2026-12"]["quality_flag"]) == ["invalid", ""]       # wet at 00:00, dry at 00:30


def _rec(sid, loc, t, kind, values, lat="46.038", lon="14.612"):
    return {"location": {"id": loc, "latitude": lat, "longitude": lon, "indoor": 0, "altitude": "282.0",
                         "country": "SI"}, "timestamp": t, "sensor": {"id": sid, "sensor_type": {"name": kind}},
            "sensordatavalues": [{"value_type": k, "value": str(v)} for k, v in values.items()]}


def test_live_readings_become_quarter_hour_means_of_every_poll_in_them(raw):
    live = sensor_community.Live()
    t0 = pd.Timestamp("2026-12-22T01:05Z")
    poll1 = [_rec(21901, 11115, "2026-12-22 01:02:00", "SDS011", {"P1": 10, "P2": 5}),
             _rec(21902, 11115, "2026-12-22 01:02:30", "BME280", {"humidity": 80, "pressure": 96700, "temperature": 7}),
             _rec(99, 5, "2026-12-22 01:03:00", "SDS011", {"P1": 1}, lat="48.2")]          # outside Slovenia
    df, metas = live.parse("live", json.dumps(poll1).encode(), t0)
    got = dict(zip(df["series_id"], df["value"]))
    assert got == {"sensor_community:21901:pm10": 10.0, "sensor_community:21901:pm25": 5.0,
                   "sensor_community:21902:humidity": 80.0, "sensor_community:21902:pressure": 967.0,
                   "sensor_community:21902:temperature": 7.0}
    assert set(df["timestamp"]) == {pd.Timestamp("2026-12-22T01:00Z")}
    assert {m.series_id for m in metas} == set(got)
    assert next(m for m in metas if m.series_id.endswith("pm10")).station_name.startswith("Ljubljana – Sostro")
    # five minutes later, in the same quarter hour: the mean of both polls; the humidity at 100 % hides the PM
    poll2 = [_rec(21901, 11115, "2026-12-22 01:07:00", "SDS011", {"P1": 20, "P2": 7}),
             _rec(21902, 11115, "2026-12-22 01:07:30", "BME280", {"humidity": 100})]
    df, _ = live.parse("live", json.dumps(poll2).encode(), t0 + pd.Timedelta(minutes=5))
    row = df.set_index("series_id")
    assert row.loc["sensor_community:21901:pm10", "value"] == 15.0
    assert row.loc["sensor_community:21902:humidity", "value"] == 90.0
    assert row.loc["sensor_community:21901:pm10", "quality_flag"] == ""                  # 90 % on the mean
    poll3 = [_rec(21901, 11115, "2026-12-22 01:16:00", "SDS011", {"P1": 1200, "P2": 7}),
             _rec(21902, 11115, "2026-12-22 01:16:30", "BME280", {"humidity": 99})]
    df, _ = live.parse("live", json.dumps(poll3).encode(), t0 + pd.Timedelta(minutes=12))
    flags = dict(zip(df["series_id"], df["quality_flag"]))
    assert set(df["timestamp"]) == {pd.Timestamp("2026-12-22T01:15Z")}                  # a new quarter hour alone
    assert flags["sensor_community:21901:pm10"] == flags["sensor_community:21901:pm25"] == "invalid"


def test_live_is_a_loop_of_its_own_and_the_archive_stays_the_default():
    from soca_fm.jobs import services

    spec = sensor_community.SPEC
    assert spec.default_products == ("archive",)
    svc = {s.name: s for s in services.SERVICES}
    assert svc["sensor_community_live"].kind == "loop" and svc["sensor_community_live"].args.endswith("sensor_community live")
    assert svc["sensor_community"].args.endswith("soca_fm.ingest sensor_community")


def test_a_failed_weather_chip_is_invalid_as_a_whole_and_judges_no_pm(raw):
    """Deskle and Stepanjsko naselje, December 2026: -149 degC, 650 hPa and 0 or 100 % humidity."""
    csv = ("sensor_id;sensor_type;location;lat;lon;timestamp;pressure;altitude;pressure_sealevel;temperature;humidity\n"
           "8;BME280;51963;46.052;14.544;2026-12-21T00:01:00;97099.22;;;7.37;100.00\n"      # it works, in fog
           "8;BME280;51963;46.052;14.544;2026-12-21T00:16:00;97099.22;;;7.30;90.00\n"       # it fails in this quarter
           "8;BME280;51963;46.052;14.544;2026-12-21T00:18:00;63232.84;;;-147.21;100.00\n"
           "8;BME280;51963;46.052;14.544;2026-12-21T00:31:00;63232.84;;;-147.21;100.00\n"
           "8;BME280;51963;46.052;14.544;2026-12-21T00:46:00;65060.53;;;19.37;0.00\n")      # the pressure alone tells
    df = sensor_community.parse_day(csv, 8)
    by = {(s.rsplit(":", 1)[1], f"{t:%H%M}"): q for s, t, q in zip(df["series_id"], df["timestamp"], df["quality_flag"])}
    for var in ("temperature", "pressure", "humidity"):
        assert [by[var, t] for t in ("0000", "0015", "0030", "0045")] == ["", "invalid", "invalid", "invalid"]
    rh = sensor_community.humidity_of(df)
    assert list(rh.index) == [pd.Timestamp("2026-12-21T00:00Z")]
    pm = pd.DataFrame({"series_id": "sensor_community:7:pm10", "value": 13.0, "quality_flag": "",
                       "timestamp": pd.to_datetime(["2026-12-21T00:00Z", "2026-12-21T00:30Z"])})
    assert list(sensor_community.mask_humid(pm, rh)["quality_flag"]) == ["invalid", ""]     # the fog counts, the fault does not


def test_live_a_failed_weather_chip_does_not_hide_the_pm_beside_it(raw):
    live = sensor_community.Live()
    poll = [_rec(56181, 51963, "2026-12-22 01:02:00", "SDS011", {"P1": 13, "P2": 8}),
            _rec(56182, 51963, "2026-12-22 01:02:30", "BME280", {"humidity": 100, "pressure": 63232.84, "temperature": -147.21}),
            _rec(9822, 4950, "2026-12-22 01:02:30", "BME280", {"humidity": 80, "pressure": 97000, "temperature": 3})]
    df, _ = live.parse("live", json.dumps(poll).encode(), pd.Timestamp("2026-12-22T01:05Z"))
    flags = {k.split(":", 1)[1]: q for k, q in zip(df["series_id"], df["quality_flag"])}
    assert {k for k, q in flags.items() if q == "invalid"} == {"56182:humidity", "56182:pressure", "56182:temperature"}
    assert len(flags) == 8 and flags["56181:pm10"] == flags["56181:pm25"] == ""


def _nib(rows):
    return pd.DataFrame([(f"nib:buoy:vida:{v}:30min", pd.Timestamp(t, tz="UTC"), x, None) for v, t, x in rows],
                        columns=["series_id", "timestamp", "value", "quality_flag"])


def test_nib_broken_air_sensor_hides_both_its_values_and_nothing_else():
    df = nib_buoy.mask_broken_air(_nib([
        ("air_temp_c", "2026-11-12 04:00", 13.6), ("rh_pct", "2026-11-12 04:00", 87.0),
        ("air_temp_c", "2026-11-12 18:00", 8.8), ("rh_pct", "2026-11-12 18:00", 135.2),      # 8.8 alone looks right
        ("air_temp_c", "2026-11-12 19:00", 9.0), ("rh_pct", "2026-11-12 19:00", 101.0),      # fog is no failure
        ("wind_speed_ms", "2026-11-12 18:00", 3.0)]))
    assert list(df["quality_flag"].fillna("")) == ["", "", "invalid", "invalid", "", "", ""]


def test_nib_daily_run_asks_only_for_the_days_since_and_loses_nothing(raw, monkeypatch):
    monkeypatch.setattr(common, "PROVENANCE_DIR", raw / "prov")
    monkeypatch.setattr(nib_buoy, "_session", lambda: object())
    monkeypatch.setattr(nib_buoy, "RateLimiter", lambda s: contextlib.nullcontext())
    asked, answer = [], {}
    monkeypatch.setattr(nib_buoy, "fetch", lambda sess, g, a, b, depths=None: asked.append(a) or b"PK")
    monkeypatch.setattr(nib_buoy, "parse", lambda content, g: (answer["df"], []))
    old = _nib([("air_temp_c", "2026-01-05 12:00", 5.0), ("air_temp_c", "2026-11-19 00:00", 42.7),
                ("rh_pct", "2026-11-19 00:00", 407.1), ("air_temp_c", "2026-12-17 23:30", 1.0)])
    common.save_frame(old, "nib_buoy", "air_2026")
    path = common.out_path("nib_buoy", "air_2026")

    def run(**kw):
        os.utime(path, (1, 1))
        opts = default_options(nib_buoy.SPEC, today=dt.date.today(), only=("air",), start=dt.date(2026, 1, 1), **kw)
        monkeypatch.setattr(nib_buoy, "plan", lambda *a: [Chunk("air_2026", dt.date(2026, 1, 1), dt.date(2026, 12, 21),
                                                              True, "air")])
        nib_buoy.run("archive", opts)
        return pd.read_parquet(path)
    monkeypatch.setattr(nib_buoy, "_span", lambda y, now, since=None, real=nib_buoy._span:
                        real(y, dt.datetime(2026, 12, 22, 9), since))
    answer["df"] = _nib([("air_temp_c", "2026-12-17 23:30", 1.5), ("air_temp_c", "2026-12-22 07:00", 3.0)])
    df = run()
    assert asked == ["2026-12-11T00:00:00"]                          # 18 December 00:30 local, less seven days
    v = df[df["series_id"].str.contains("air_temp")]
    assert list(v["value"]) == [5.0, 42.7, 1.5, 3.0]                 # corrected and new; the old ones stay
    assert list(v["quality_flag"].fillna("")) == ["", "invalid", "", ""]      # an old file gets the flag as well
    answer["df"] = _nib([])
    assert len(run()) == len(df)                                     # nothing new: the file stays
    answer["df"] = _nib([("air_temp_c", "2026-01-05 12:00", 5.0)])
    assert len(run(force=True)) == 1 and asked[-1] == "2026-01-01T00:00:00"
