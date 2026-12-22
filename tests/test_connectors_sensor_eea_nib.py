"""Offline tests of the contract form of sensor_community, eea_aq and nib_buoy (plan 09 D)."""
import datetime as dt
import json

import pandas as pd
import pytest

from soca_fm.ingest import cli, common, eea_aq, nib_buoy, sensor_community
from soca_fm.ingest.contract import default_options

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
    assert eea_aq.run("e1a", opts) == []                           # on disk: not asked again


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
