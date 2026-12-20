"""atena legacy crawls: clocks, station matching, chunk overlaps, goriva merge (offline, synthetic)."""
import io
import json
import zipfile

import numpy as np
import pandas as pd

from soca_fm import semantics
from soca_fm.ingest import atena, cli, common, goriva_si


def _args(*argv):
    return cli.parse_command(atena, ["--offline", *argv])[1]


def _extract(tmp, name, data, meta=()):
    """A chunk as atena_extract.py writes it."""
    p = tmp / "atena" / "files" / "extract" / f"{name}.zip"
    p.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("data.csv", pd.DataFrame(data).to_csv(index=False))
        z.writestr("meta.jsonl", "\n".join(json.dumps(m) for m in meta))
        z.writestr("stats.json", json.dumps({"source_files": []}))


def _capture(monkeypatch, tmp):
    """Point the module at tmp; collect what it would save."""
    frames, meta = {}, []
    monkeypatch.setattr(common, "RAW_DIR", tmp)          # what is "on disk" for the skip rule of the chunks
    monkeypatch.setattr(atena, "source_dir", lambda s: tmp / s)
    monkeypatch.setattr(atena, "save_frame", lambda df, src, name, **k: frames.__setitem__(name, df))
    monkeypatch.setattr(atena, "write_series_meta",
                        lambda src, rows, **k: meta.extend(r.record() if hasattr(r, "record") else r for r in rows))
    return frames, meta


def _described(meta):
    return all(semantics.lookup("atena", m)["matched"] for m in meta)


def test_drop_seen_removes_chunk_overlap():
    t = pd.to_datetime(["2014-01-01 00:00", "2014-01-01 00:05", "2014-01-01 00:10"], utc=True)
    seen = {}
    a = atena._drop_seen(pd.DataFrame({"k": "x", "timestamp": t[:2]}), "k", seen)
    b = atena._drop_seen(pd.DataFrame({"k": ["x", "x", "y"], "timestamp": t[[1, 2, 0]]}), "k", seen)
    assert len(a) == 2
    assert list(b["k"]) == ["x", "y"] and seen["x"] == t[2]


def test_legacy_events_price_at_three():
    raw = pd.DataFrame({
        "last_id": [1, 2, 3], "fuel": "95", "price": [1.1, 1.2, 1.3], "place_name": "BS A",
        "place_address": "Cesta 1", "address": "1000 Ljubljana",
        "active_from_local": ["2019-05-01T00:00:00", "2019-05-02T06:00:00", "2019-05-02T09:00:00"]})
    keys = raw[["place_name", "place_address", "address"]].drop_duplicates().assign(station_pk="7")
    ev = atena.legacy_events(raw, keys)
    # a change after 03:00 counts from the next day, and the last one of the day wins
    assert dict(zip(ev["date"].dt.strftime("%m-%d"), ev["price"])) == {"05-01": 1.1, "05-03": 1.3}


def test_match_stations():
    st = pd.DataFrame({
        "pk": [1, 2, 3], "name": ["MOL Laško", "Petrol Celje", "Shell nov"],
        "address": ["Celjska cesta 1", "Mariborska cesta 5", "Nova ulica 9"],
        "zip_code": ["3270", "3000", "3000"],
        "first_seen": ["2020-10-01", "2020-10-01", "2024-05-01"]})
    leg = pd.DataFrame({
        "place_name": ["BS OMV LAŠKO", "BS PETROL CELJE", "BS STARA"],
        "place_address": ["CELJSKA C. 1", "Mariborska cesta 5", "Nova ulica 9"],
        "address": ["3270 Laško", "3000 Celje", "3000 Celje"], "franchise": ["OMV", "Petrol", "X"]})
    k = atena.match_stations(leg, st).set_index("place_name")["station_pk"]
    assert k["BS OMV LAŠKO"] == "1" and k["BS PETROL CELJE"] == "2"
    assert k["BS STARA"].startswith("legacy-")   # the station at its address opened only in 2024


def test_merge_legacy_gap_and_start():
    d = pd.Timestamp
    events = pd.DataFrame({"date": [d("2020-10-01")], "station_pk": ["1"], "fuel": ["95"], "price": [1.0]})
    legacy = pd.DataFrame({
        "date": [d("2017-03-01"), d("2020-09-10"), d("2019-06-01"), d("2019-06-01")],
        "station_pk": ["1", "1", "1", "legacy-a"], "fuel": ["95", "95", "98", "95"],
        "price": [0.9, 0.95, 1.2, 1.1]})
    ev, end, start = goriva_si.merge_legacy(events, pd.Series({"1": d("2020-10-03")}), legacy,
                                            d("2019-01-29"), d("2020-09-16"))
    daily = goriva_si.expand_daily(ev, end)
    g = {k: x.set_index("date")["price"] for k, x in daily.groupby(["station_pk", "fuel"])}
    assert start == d("2020-10-01")
    a = g[("1", "95")]
    assert a.index.min() == d("2019-01-29") and a[d("2019-01-29")] == 0.9   # not before the crawl
    assert a[d("2020-09-25")] == 0.95 and a[d("2020-10-01")] == 1.0
    assert g[("1", "98")].dropna().index.max() == d("2020-09-16")          # gone in the gap
    assert g[("legacy-a", "95")].index.max() == d("2020-09-16")


def test_arso2020_clock_and_codes(monkeypatch, tmp_path):
    lut = atena.amp_stations()
    assert lut["station_key"].notna().all() and not lut.duplicated(["kind", "file_stem"]).any()
    assert (lut["sifra"].isna() == lut["station_key"].str.startswith("amp-")).all()
    frames, meta = _capture(monkeypatch, tmp_path)
    row = lut[(lut["kind"] == "surface") & (lut["sifra"] == "8500")].iloc[0]
    _extract(tmp_path, "arso2020_surface", {
        "station_file": row["file_stem"], "ts_raw": ["2020-07-01T12:00:00+00:00", "2020-07-01T12:30:00+00:00"],
        "Vodostaj [cm]": [50, ""], "Pretok [m3/s]": [3.5, 3.6]})
    atena.run_arso2020(_args())
    out = frames["arso_amp2020_surface"]
    assert len(out) == 3
    assert str(out["timestamp"].min()) == "2020-07-01 11:00:00+00:00"   # CET label -> UTC
    assert {m["series_id"] for m in meta} == set(out["series_id"]) and _described(meta)
    assert meta[0]["arso_sifra"] == "8500"


def test_miren_clocks(monkeypatch, tmp_path):
    frames, meta = _capture(monkeypatch, tmp_path)
    lane = "miren-traffic-kromberk-0209-11-circulation"
    _extract(tmp_path, "miren_2014", {
        "sensor_id": ["miren-lamp-5.1-MeasuredConsumption", "miren-lamp-5.1-DimLevelCh1", lane, lane],
        "timestamp_raw": ["2014-07-01T22:00:00", "0032-07-01T22:00:00", "2014-11-01T12:00:00",
                          "2014-07-01T12:00:00"],
        "value": [46, 40, 120, 60]},
        meta=[{"sensor_id": "miren-lamp-5.1-MeasuredConsumption", "lat": 45.9666, "lon": 13.6393, "uom": "kWh"}])
    atena.run_miren(_args())
    lamp = frames["miren_lamps_2014"]
    assert len(lamp) == 1 and str(lamp["timestamp"].iloc[0]) == "2014-07-01 20:00:00+00:00"
    m = next(x for x in meta if x["series_id"] == "atena:miren_lamp:5.1:power_measured_w")
    assert (m["lat"], m["lon"]) == atena.MIREN_LAT_LON and m["coord_source"].startswith("approximate")
    assert (m["source_lat"], m["source_lon"]) == (45.9666, 13.6393)   # the platform's (wrong) position is kept
    k = frames["miren2014_kromberk_counters"]   # local time; July is in the 2014 bundle already
    assert list(k["series_id"]) == ["atena:counter:0209-11:veh_per_h"]
    assert str(k["timestamp"].iloc[0]) == "2014-11-01 11:00:00+00:00"
    assert _described(meta)


def test_counter_tables():
    df = pd.DataFrame({"lane_id": ["0209-11", "0209-11"], "stat": [1, np.nan],
                       "timestamp": pd.to_datetime(["2020-07-01", "2020-07-02"], utc=True),
                       "veh_per_h": [120, 240], "speed_kmh": [80.0, np.nan], "gap_s": [3.0, 4.0]})
    out = atena._counter_tidy(df)
    assert len(out) == 5 and out["quality_flag"].iloc[0] == "1"
    meta = atena._counter_meta({"0209-11": {"lat": 45.9, "lon": 13.7}}, list(atena.COUNTER_VARS), "2020")
    assert _described(meta) and meta[0]["nap_series_id"] == "nap:counter:0209-11:veh_per_h"


def test_every_variable_has_semantics():
    for v in [x for x, _ in atena.AMP_VARS.values()] + [x for x, _ in atena.LAMP_VARS.values()]:
        assert semantics.lookup("atena", {"variable": v, "series_id": v})["matched"], v


def test_extractor_is_stdlib_only():
    import ast
    import sys
    tree = ast.parse(io.open(atena.REMOTE_SCRIPT, encoding="utf-8").read(), feature_version=(3, 8))
    mods = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    mods |= {n.module.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert mods <= set(sys.stdlib_module_names)


def _extractor():
    import importlib.util
    spec = importlib.util.spec_from_file_location("atena_extract", atena.REMOTE_SCRIPT)
    x = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(x)
    return x


def test_drsc_2014_epochs_had_the_offset_subtracted_twice():
    shift = _extractor()._drsc_shift   # stamps of real snapshots
    assert shift({"id": "10.01.2014 01:01:13", "updated": "1389308473"}) == 3600
    assert shift({"id": "10.07.2014 02:01:28", "updated": "1404943288"}) == 7200
    assert shift({"id": "30.03.2014 00:56:20", "updated": "1396133780"}) == 3600
    assert shift({"id": "x", "updated": "1"}) is None and shift({}) is None


def test_bicikelj_second_crawler(monkeypatch):
    """The second 2014 crawler wrote list positions as 'number' and, in autumn, times 2 h early:
    identify stations by name, trust the Z timestamp, and only fill gaps of the main crawler."""
    x = _extractor()

    def rec(number, name, bikes, **kw):
        return {"number": number, "name": name, "open": "1", "station_valid": True,
                "station": {"available": bikes, "free": "1", "total": "20"}, **kw}
    z = {"timestamp": "2014-10-01T10:00:00.5Z", "updated": 1412150400}   # 'updated' is 08:00
    docs = [{"updated": 1412150400, "markers": {"0": rec(0, "Trg A", "7", **z), "1": rec(1, "Trg B", "9", **z),
                                                "2": rec(2, "Trg C", "3", **z)}},
            {"updated": 1412157660.0, "markers": {"1": rec("1", "Trg A", "6")}},     # 10:01
            {"updated": 1412164800.0, "markers": {"2": rec("2", "Trg B", "8")}}]     # 12:00
    out = {}

    class Out:
        def csv(self, name, header, rows):
            out["rows"] = [r[:3] for r in rows]
            return len(out["rows"])

        def jsonl(self, name, rows):
            out["meta"] = list(rows)

        def close(self, stats):
            out["stats"] = stats
    monkeypatch.setattr(x, "Out", Out)
    monkeypatch.setattr(x, "rar_members", lambda *a: ["m"])
    monkeypatch.setattr(x, "file_info", lambda p: [])
    monkeypatch.setattr(x, "rar_stream", lambda *a: [json.dumps(d).encode() for d in docs])
    x.cmd_bundle2014("2014-01", "bicikelj")
    assert sorted(out["rows"]) == [["1", 1412157660, "6"], ["2", 1412157600, "9"], ["2", 1412164800, "8"]]
    assert {m["station_id"] for m in out["meta"]} == {"1", "2"}
    assert out["stats"]["unknown_names"] == ["Trg C"]
