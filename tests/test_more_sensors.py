import pandas as pd

from soca_fm.ingest import elektro_ljubljana, eles, radioaktivnost, sensor_community


def test_elektro_ljubljana_interval_end_and_groups():
    df, meta = elektro_ljubljana.parse("datumcas_meritve;a_pos;a_neg;klas\n2023-12-31 23:15:00;50,5;8,5;A1 - brez\n")
    assert df["timestamp"].iloc[0] == pd.Timestamp("2023-12-31 23:00", tz="UTC")   # local midnight
    assert dict(zip(df["series_id"], df["value"])) == {"elektro_ljubljana:group_consumption:A1": 50.5,
                                                       "elektro_ljubljana:group_feed_in:A1": 8.5}
    assert len(meta) == 2


def test_eles_lines():
    d = eles.parse_lines("Datum;Ura;NazivDV;Vrednost\nDV 400 kV Cirkovce-Krško\n"
                         "01.06.2015;H01;DV 220 kV Beričevo-Kleče;'-4\n")
    assert d["series_id"].tolist() == ["eles:line_flow:220_kv_bericevo_klece"] and d["value"].tolist() == [-4]
    assert d["timestamp"].iloc[0] == pd.Timestamp("2015-05-31 22:00", tz="UTC")


def test_radioaktivnost_offsets_and_nulls():
    rows = [{"DateTimeGraph": "2024-03-31T03:00:00.0000000+02:00", "_001_Avg_DoseRate": 85.68,
             "_001_SumIgnoreNull_PrecipSum": None}]
    d = radioaktivnost.parse(rows, {"id": 73, "cols": ["DoseRate", "PrecipSum"]})
    assert d["series_id"].tolist() == ["radioaktivnost:73:DoseRate"]
    assert d["timestamp"].iloc[0] == pd.Timestamp("2024-03-31 01:00", tz="UTC")
    assert radioaktivnost.parse([], {"id": 73, "cols": ["DoseRate"]}).empty


def test_sensor_community_means_inside_slovenia():
    d = sensor_community.parse_day("sensor_id;sensor_type;location;lat;lon;timestamp;P1;P2\n"
                                   "7;SDS011;1;46.5;14.9;2026-12-17T00:02:08;1;3\n"
                                   "7;SDS011;1;46.5;14.9;2026-12-17T00:04:49;3;\n"
                                   "7;SDS011;1;48.7;9.1;2026-12-17T00:05:00;99;99\n", 7)
    assert dict(zip(d["series_id"], d["value"])) == {"sensor_community:7:pm10": 2.0, "sensor_community:7:pm25": 3.0}


def test_sensor_community_place_names():
    assert sensor_community.place_name(4950, 46.042, 14.472) == "Ljubljana – Vič (citizen sensor 4950)"
    assert sensor_community.place_name(1, 46.55, 15.65) == "near Maribor (citizen sensor 1)"
