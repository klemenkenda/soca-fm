import csv
import json
import xml.etree.ElementTree as ET

import pandas as pd

from soca_fm import thresholds as th

NOW = pd.Timestamp("2026-12-19T12:30Z")


def frame(values, end, hours):
    """values oldest first, spaced by hours, the last one at end"""
    t = [pd.Timestamp(end) - pd.Timedelta(hours=hours * i) for i in range(len(values))][::-1]
    return pd.DataFrame({"timestamp": t, "value": [float(v) for v in values]})


def ev(src, var, meta, df, now=NOW):
    r = th.evaluate(df, th.lookup(src, var, meta), now)
    return r and (r["level"], r["threshold"])


HOURLY, DAILY = {"freq": "1h"}, {"freq": "1d", "statistic": "mean"}


def test_table():
    from soca_fm import semantics
    for r in csv.DictReader(th.TABLE.open(encoding="utf-8", newline="")):
        assert r["level"] in ("limit", "warning", "alarm") and r["period"] in ("1h", "8h", "1d", "reading")
        assert r["basis"] and r["url"] and set(r["alert_sources"].split("|")) <= set(r["sources"].split("|"))
    for (src, var), rs in th.rows().items():       # same unit as the stored values
        for r in rs:
            sem = semantics.lookup(src, {"series_id": f"{src}:x:{var}", "variable": var})
            if not r["value"].startswith("meta:") and sem["matched"]:
                assert sem["unit"] == r["unit"], (src, var)


def test_one_high_hour_of_pm_is_no_warning():
    assert ev("arso_live", "pm10", HOURLY, frame([20] * 23 + [300], NOW, 1)) is None
    assert ev("arso_live", "pm2.5", HOURLY, frame([60] * 24, NOW, 1)) == ("warning", 50)
    assert ev("arso_live", "pm2.5", HOURLY, frame([60] * 10, NOW, 1)) is None            # too few hours for a mean
    assert ev("arso_live", "pm2.5", HOURLY, frame([60] * 72, NOW, 1)) == ("alarm", 50)


def test_daily_pm_alarm_needs_three_days():
    day = "2026-12-18T00:00Z"
    assert ev("arso_live", "pm2.5", DAILY, frame([40, 55, 60], day, 24)) == ("warning", 50)
    assert ev("arso_live", "pm2.5", DAILY, frame([51, 55, 60], day, 24)) == ("alarm", 50)
    assert ev("arso_live", "pm2.5", DAILY, frame([51, 55, 50], day, 24)) is None         # equal is not above
    assert ev("arso_live", "pm2.5", DAILY, frame([99, 99, 99], "2026-12-15T00:00Z", 24)) is None   # old


def test_gases():
    assert ev("arso_live", "no2", HOURLY, frame([100, 210, 220], NOW, 1)) == ("warning", 150)
    assert ev("arso_live", "no2", HOURLY, frame([205, 210, 220], NOW, 1)) == ("alarm", 200)
    gap = frame([205, 210, 220], NOW, 1)
    gap.loc[0, "timestamp"] -= pd.Timedelta(hours=3)
    assert ev("arso_live", "no2", HOURLY, gap) == ("warning", 150)                       # not consecutive
    assert ev("arso_live", "o3", HOURLY, frame([241], NOW, 1)) == ("alarm", 240)
    assert ev("arso_live", "o3", {"freq": "1d", "statistic": "max8h"}, frame([300], "2026-12-18T00:00Z", 24)) is None
    assert [t["value"] for t in th.lookup("arso_live", "o3", {"freq": "1d", "statistic": "max8h"})] == [120]
    assert ev("arso_live", "no2", {"freq": "1d", "statistic": "max1h"}, frame([300] * 3, "2026-12-18T00:00Z", 24)) == ("warning", 150)


def test_citizen_sensors_and_models_only_show_lines():
    for src, var in (("sensor_community", "pm25"), ("open_meteo", "pm2_5")):
        assert th.lookup(src, var, HOURLY)
        assert ev(src, var, HOURLY, frame([500] * 72, NOW, 1)) is None


def test_radiation():
    m = {"freq": "10-30min"}
    assert ev("radioaktivnost", "DoseRate", m, frame([90, 251], NOW, .5)) == ("warning", 250)
    assert ev("radioaktivnost", "DoseRate", m, frame([90, 501], NOW, .5)) == ("alarm", 500)
    assert ev("radioaktivnost", "DoseRate", m, frame([501, 90], NOW, .5)) is None        # over again


def test_a_corrected_value_replaces_the_first_one():
    m = {"freq": "10-30min"}
    first = frame([90] * 40 + [600], NOW, .5)
    fixed = pd.concat([first, frame([95], NOW, .5)], ignore_index=True)
    assert ev("radioaktivnost", "DoseRate", m, first) == ("alarm", 500) and ev("radioaktivnost", "DoseRate", m, fixed) is None


def test_river_thresholds_come_from_the_feed():
    from soca_fm.ingest.arso_live import parse_hydro
    x = """<a><postaja sifra="1" wgs84_dolzina="15" wgs84_sirina="46"><reka>Mura</reka><merilno_mesto>X</merilno_mesto>
    <datum_cet>2026-12-19 13:00</datum_cet><vodostaj>52</vodostaj><pretok>950</pretok><prvi_vv_pretok>600.0</prvi_vv_pretok>
    <drugi_vv_pretok>905.0</drugi_vv_pretok><tretji_vv_pretok>1180.0</tretji_vv_pretok></postaja></a>"""
    df, meta = parse_hydro(ET.fromstring(x))
    by = {m.variable: m.record() for m in meta}          # what series.jsonl holds
    assert by["discharge_m3s"]["high_water"] == [600, 905, 1180] and "high_water" not in by["water_level_cm"]
    assert ev("arso_live", "discharge_m3s", by["discharge_m3s"], df[df.series_id.str.contains("discharge")]) == ("warning", 905)
    assert th.lookup("arso_live", "water_level_cm", by["water_level_cm"]) == []


def test_explorer_warnings(tmp_path, monkeypatch):
    from soca_fm.dashboard import sensors, series_store
    monkeypatch.setattr(sensors, "RAW", tmp_path / "raw")
    monkeypatch.setattr(sensors, "_zone_coords", dict)
    monkeypatch.setattr(series_store, "STORE", tmp_path / "store")
    now = pd.Timestamp.now(tz="UTC").floor("h")
    metas = {"radioaktivnost": [{"series_id": f"radioaktivnost:{i}:DoseRate", "variable": "DoseRate", "freq": "10-30min",
                                 "station_id": str(i), "station_name": f"S{i}", "lat": 46 + i, "lon": 14.5} for i in (0, 1)],
             "arso_live": [{"series_id": "arso:hydro:surface:7:water_level_cm:live", "variable": "water_level_cm", "station_id": "7",
                            "station_name": "R", "lat": 45.9, "lon": 14, "high_water": [100, 200, 300]}],
             "arso_hydro": [{"series_id": "arso:hydro:surface:7:water_level_cm:daily", "variable": "water_level_cm", "freq": "1D",
                             "station_id": "7", "station_name": "R", "lat": 45.9, "lon": 14}]}
    vals = {"radioaktivnost": [90, 300], "arso_live": [310], "arso_hydro": [10]}
    cache = {}
    for src, ms in metas.items():
        d = tmp_path / "raw" / src
        d.mkdir(parents=True)
        (d / "series.jsonl").write_text("\n".join(json.dumps(m) for m in ms), encoding="utf-8")
        f = d / "x.parquet"
        pd.DataFrame({"series_id": [m["series_id"] for m in ms], "timestamp": now, "value": [float(v) for v in vals[src]]}).to_parquet(f)
        cache[str(f)] = (f.stat().st_size, f.stat().st_mtime, len(ms), now.isoformat(), now.isoformat(), {m["series_id"] for m in ms})
    idx = sensors.SensorIndex(type("Inv", (), {"cache": cache})())
    w = idx.warnings()
    assert {k: v["level"] for k, v in w["sites"].items()} == {"radioaktivnost:1": "warning", "arso_hydro:7": "alarm"}
    assert w["series"] == 3 and w["fresh"] == 3
    json.dumps(w)
    # the station's archive series shows the same lines, but raises nothing
    ths = idx.series["arso:hydro:surface:7:water_level_cm:daily"]["thresholds"]
    assert [t["value"] for t in ths] == [100, 200, 300] and not any(t["alerts"] for t in ths)
    assert idx.readings("radioaktivnost:1:DoseRate")["series"]["thresholds"][0]["value"] == 250


def test_stored_and_fresh_readings_join(tmp_path, monkeypatch):
    """Store build + newer poll file: the chart and the warnings need one datetime column."""
    from soca_fm.dashboard import sensors, series_store
    raw = tmp_path / "raw"
    monkeypatch.setattr(sensors, "RAW", raw)
    monkeypatch.setattr(series_store, "RAW", raw)
    monkeypatch.setattr(series_store, "STORE", tmp_path / "store")
    monkeypatch.setattr(sensors, "_zone_coords", dict)
    d = raw / "arso_live"
    (d / "_polls" / "x").mkdir(parents=True)
    sid = "arso:aq:E1:pm25:1h"
    (d / "series.jsonl").write_text(json.dumps({"series_id": sid, "pollutant": "pm2.5", "freq": "1h", "station_id": "E1",
                                                "station_name": "A", "lat": 46, "lon": 14, "domain": "aq"}), encoding="utf-8")
    now = pd.Timestamp.now(tz="UTC").floor("h")
    old, new = d / "a.parquet", d / "_polls" / "x" / "b.parquet"
    frame([60] * 20, now - pd.Timedelta(hours=10), 1).assign(series_id=sid).to_parquet(old)
    series_store.build("arso_live")
    frame([70] * 10, now, 1).assign(series_id=sid).to_parquet(new)
    cache = {str(f): (f.stat().st_size, f.stat().st_mtime, 1, None, None, {sid}) for f in (old, new)}
    idx = sensors.SensorIndex(type("Inv", (), {"cache": cache})())
    r = idx.readings(sid)
    assert r["n"] == 30 and r["v"][-1] == 70 and r["t"][-1] == int(now.timestamp())
    assert idx.warnings()["sites"]["arso_live:E1"]["items"][0]["threshold"] == 50
