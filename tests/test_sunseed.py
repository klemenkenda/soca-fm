"""SUNSEED importer: neutral ids, units, time stamps (offline, synthetic records)."""
import json

from soca_fm.ingest import sunseed


def test_classify_hides_names():
    c = sunseed.classify("172497 MT831 Priimek Ime Koper 35722988")
    assert c["station_id"] == "koper_single" and c["connection"] == "consumer"
    assert "Priimek" not in json.dumps(c) and "35722988" not in json.dumps(c)
    a, b = sunseed.classify("TP Razdrto vas (748)_4C47"), sunseed.classify("TP Razdrto vas 80_1509")
    assert a["station_id"] == b["station_id"] == "tp_razdrto_vas" and a["coord_source"].startswith("approximate")
    assert sunseed.classify("TP Koper 3_12775690")["station_name"] == "TP Koper 3"
    assert sunseed.classify("174556 SE Alupla Meblo 35747740")["connection"] == "solar plant"
    assert sunseed.classify("19944_MHE Mohor_35591825")["connection"] == "small hydro plant"
    assert "lat" not in sunseed.classify("31009252")


def test_parse_meter():
    r = [{"node_id": "TP Koper 3_1", "stamp": 1459900800 + 900 * i, "stamp_db": 0, "pc": 10 * i, "pg": 0} for i in range(4)]
    df, meta = sunseed.parse_meter(r + [r[-1]], 7)
    assert len(df) == 8 and {m["freq"] for m in meta} == {"15min"}
    assert str(df["timestamp"].iloc[0]) == "2016-04-06 00:00:00+00:00"
    assert "TP Koper 3_1" not in json.dumps(meta)


def test_parse_weather_units():
    h = {"time": 1388530800, "temperature": 50, "windSpeed": 10, "humidity": .5}
    line = json.dumps({"hourly": {"data": [h]}, "flags": {"units": "us"}})
    df, _ = sunseed.parse_weather([line])
    v = {s.rsplit(":", 1)[1]: x for s, x in zip(df.series_id, df.value)}
    assert v == {"air_temp_c": 10, "wind_speed_ms": 4.4704, "rh_pct": 50}


def test_parse_history_clock_copies_zeros():
    import pandas as pd
    n = sunseed.LONG_ZERO + 200
    t = pd.date_range("2013-07-01", periods=n, freq="15min").strftime("%Y-%m-%d %H:%M:%S")
    d = {"Unnamed: 0": t, **{f"id{100 + k}": 1.0 for k in range(1, 31)}}
    df = pd.DataFrame(d)
    df.loc[:9, "id101"] = 0.0                     # not yet reporting
    df.loc[50:50 + sunseed.LONG_ZERO, "id102"] = 0.0   # long outage
    df.loc[5:20, "id103"] = 0.0                   # short zeros stay as they are
    out, meta = sunseed.parse_history(df)
    assert len(meta) == 26 and out.series_id.nunique() == 26
    g = {m: x for m, x in out.groupby("series_id")}
    assert len(g["sunseed:history:1:active_power_kw"]) == n - 10
    assert str(g["sunseed:history:4:active_power_kw"].timestamp.iloc[0]) == "2013-06-30 23:00:00+00:00"   # CET in July
    assert (g["sunseed:history:2:active_power_kw"].quality_flag == "suspect").sum() == sunseed.LONG_ZERO + 1
    assert g["sunseed:history:3:active_power_kw"].quality_flag.isna().all()
    assert "id101" not in json.dumps(meta)
