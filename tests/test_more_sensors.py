import pandas as pd
import pytest

from soca_fm.ingest import common, elektro_ljubljana, eles, radioaktivnost, sensor_community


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


def test_an_impossible_flow_on_a_line_is_flagged_and_kept(monkeypatch, tmp_path):
    d = eles.parse_lines("Datum;Ura;NazivDV;Vrednost\n"
                         "29.05.2016;H18;DV 220 kV Beričevo-Kleče;166720\n"
                         "04.01.2017;H24;DV 400 kV Beričevo-Podlog;'-5000173\n"
                         "04.01.2017;H23;DV 400 kV Beričevo-Podlog;'-1272\n"
                         "04.01.2017;H23;DV 110 kV Koper-Buje;300\n")
    assert [None if pd.isna(f) else f for f in d["quality_flag"]] == ["invalid", "invalid", None, "invalid"]
    assert d["value"].tolist() == [166720, -5000173, -1272, 300]
    # the files written before the flags get them, once
    monkeypatch.setattr(common, "RAW_DIR", tmp_path)
    common.save_frame(d[["series_id", "timestamp", "value"]], "eles", "lines_hourly_2017")
    common.save_frame(d[d["value"] == -1272][["series_id", "timestamp", "value"]], "eles", "lines_hourly_2015")
    assert (eles.flag_lines(), eles.flag_lines()) == (3, 0)
    now = pd.read_parquet(tmp_path / "eles" / "lines_hourly_2017.parquet")
    assert sorted(now["value"]) == sorted(d["value"]) and (now["quality_flag"] == "invalid").sum() == 3
    assert "quality_flag" not in pd.read_parquet(tmp_path / "eles" / "lines_hourly_2015.parquet")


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


def test_radioaktivnost_latest_is_one_query_and_keeps_two_days(tmp_path, monkeypatch):
    import datetime as dt
    import json

    import pandas as pd

    from soca_fm.ingest import common
    monkeypatch.setattr(common, "RAW_DIR", tmp_path)
    d = tmp_path / "radioaktivnost"
    (d / "_polls" / "live").mkdir(parents=True)
    (d / "series.jsonl").write_text("\n".join(json.dumps({"series_id": f"radioaktivnost:{i}:{v}", "variable": v, "station_id": str(i)})
                                              for i, v in ((7, "DoseRate"), (8, "DoseRate"), (8, "PrecipSum"))), encoding="utf-8")
    now = dt.datetime(2026, 12, 19, 18, tzinfo=dt.timezone.utc)
    f = d / "_polls" / "live" / "latest.parquet"
    pd.DataFrame({"series_id": "radioaktivnost:7:DoseRate", "value": [1.0, 2.0, 3.0],
                  "timestamp": pd.to_datetime(["2026-12-16T00:00Z", "2026-12-18T20:00Z", "2026-12-19T17:30Z"])}).to_parquet(f)
    calls = []

    class Site:
        def query(self, ids, cols, a, b, by_station=False):
            calls.append((ids, cols, by_station))
            return [{"ID_MeasurementPoint": i, "DateTimeGraph": "2026-12-19T18:30:00+01:00", "MinutePart": 30, "_001_Avg_DoseRate": v}
                    for i, v in ((7, 90.0), (8, None))]
    assert radioaktivnost.poll_latest(Site(), now) == 1
    assert calls == [([7, 8], ["DoseRate"], True)]
    assert pd.read_parquet(f)["value"].tolist() == [2.0, 90.0]      # old one dropped, corrected one replaced


def test_radioaktivnost_latest_hands_its_readings_to_the_loader(tmp_path, monkeypatch):
    """The live file is not a table the loader reads. Each poll also writes one table per UTC day and
    announces it; the first poll brings in every day the live file holds."""
    import datetime as dt
    import json

    import pandas as pd

    from soca_fm.ingest import common
    monkeypatch.setattr(common, "DATA_DIR", tmp_path)
    monkeypatch.setattr(common, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(common, "PROVENANCE_DIR", tmp_path / "prov")
    monkeypatch.setattr(common, "OUTBOX_DIR", tmp_path / "outbox")
    monkeypatch.delenv("SOCA_FM_NO_OUTBOX", raising=False)
    d = tmp_path / "raw" / "radioaktivnost"
    (d / "_polls" / "live").mkdir(parents=True)
    (d / "series.jsonl").write_text(json.dumps({"series_id": "radioaktivnost:7:DoseRate", "variable": "DoseRate",
                                                "station_id": "7"}), encoding="utf-8")
    pd.DataFrame({"series_id": "radioaktivnost:7:DoseRate", "value": [1.0, 2.0],
                  "timestamp": pd.to_datetime(["2026-12-18T20:00Z", "2026-12-19T10:00Z"])}).to_parquet(
        d / "_polls" / "live" / "latest.parquet")

    class Site:
        def __init__(self, at, value):
            self.at, self.value = at, value

        def query(self, ids, cols, a, b, by_station=False):
            return [{"ID_MeasurementPoint": 7, "DateTimeGraph": self.at, "MinutePart": 30, "_001_Avg_DoseRate": self.value}]

    def notices():
        return sorted(json.loads(p.read_text(encoding="utf-8"))["path"] for p in (tmp_path / "outbox").glob("*.json"))

    now = dt.datetime(2026, 12, 19, 18, tzinfo=dt.timezone.utc)
    assert radioaktivnost.poll_latest(Site("2026-12-19T18:30:00+01:00", 90.0), now) == 1
    days = {p.parent.name: pd.read_parquet(p) for p in (d / "_polls").glob("2*/latest.parquet")}
    assert sorted(days) == ["20261218", "20261219"]                 # the day before had no table yet: it comes too
    assert days["20261218"]["value"].tolist() == [1.0] and days["20261219"]["value"].tolist() == [2.0, 90.0]
    tables = [n for n in notices() if "/live/" not in n]
    assert tables == ["raw/radioaktivnost/_polls/20261218/latest.parquet", "raw/radioaktivnost/_polls/20261219/latest.parquet"]

    # the next poll: only the day it brought readings for is written and announced again, with all of that day
    assert radioaktivnost.poll_latest(Site("2026-12-19T19:00:00+01:00", 91.0), now + dt.timedelta(minutes=30)) == 1
    assert pd.read_parquet(d / "_polls" / "20261219" / "latest.parquet")["value"].tolist() == [2.0, 90.0, 91.0]
    again = [n for n in notices() if "/live/" not in n]
    assert again.count("raw/radioaktivnost/_polls/20261219/latest.parquet") == 2
    assert again.count("raw/radioaktivnost/_polls/20261218/latest.parquet") == 1
    loader = pytest.importorskip("soca_fm.store.loader")
    # what is announced and is no table of the loader is one of the working copies it knows by name
    assert {n for n in notices() if not loader.TABLE.match(n)} == loader.WORKING
    m = loader.TABLE.match(again[-1])
    assert m and m["source"] == "radioaktivnost" and m["day"] == "20261219" and m["name"] == "latest"


def test_fuel_snapshot_has_a_key_of_its_own():
    """``goriva:<pk>:<fuel>`` is the daily history; a reading within the day must not share its key."""
    from soca_fm.ingest import goriva_si
    js = {"results": [{"pk": 7, "prices": {"95": 1.5, "dizel": None}}]}
    df = goriva_si.parse_snapshot(js, pd.Timestamp("2026-12-20 10:15", tz="UTC"))
    assert list(df["series_id"]) == ["goriva:7:95:snapshot"]
