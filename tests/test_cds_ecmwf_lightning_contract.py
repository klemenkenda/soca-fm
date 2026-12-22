"""Behaviour of the migrated copernicus_cds, ecmwf_opendata and lightning beyond tests/test_contract.py."""
import datetime as dt
import json
import os
import time

import pandas as pd
import pytest

from soca_fm.ingest import cli, common, copernicus_cds as C, ecmwf_opendata as E, lightning as L
from soca_fm.ingest.contract import default_options
from soca_fm.ingest.geo import Point

TODAY = dt.date(2026, 12, 20)


@pytest.fixture
def raw(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "RAW_DIR", tmp_path)
    monkeypatch.setattr(common, "HAS_PARQUET", True)
    return tmp_path / "copernicus_cds"


def _opts(argv):
    products, opts = cli.parse_command(C, argv)
    opts.today = TODAY
    return products, opts


def test_cds_open_point_chunk_is_named_by_its_start():
    products, opts = _opts(["--product", "era5_ts", "--points", "ljubljana,SI041"])
    assert products == ["era5_ts"]
    ch = C.plan("era5_ts", opts)
    assert [(c.name, c.open, c.end) for c in ch] == [
        ("era5_ts_ljubljana_19400101", True, dt.date(2026, 12, 12)), ("era5_ts_SI041_19400101", True, dt.date(2026, 12, 12))]
    assert ch[0].supersedes == ("era5_ts_ljubljana_19400101_????????",)
    _, opts = _opts(["--product", "era5_ts", "--points", "ljubljana", "--end", "2026-12-10"])
    (c,) = C.plan("era5_ts", opts)
    assert (c.name, c.open) == ("era5_ts_ljubljana_19400101_20261210", False)


def test_cds_gridded_names_and_regions_offline():
    _, opts = _opts(["--product", "efas_historical", "--start", "2024-03-01", "--end", "2025-02-01"])
    assert [c.name for c in C.plan("efas_historical", opts)] == [
        "efas_historical_2024q1", "efas_historical_2024q2", "efas_historical_2024q3", "efas_historical_2024q4",
        "efas_historical_2025q1"]
    _, opts = _opts(["--product", "cams_eu_forecast", "--start", "2024-01-01", "--end", "2024-01-10"])
    assert [c.name for c in C.plan("cams_eu_forecast", opts)] == ["cams_eu_forecast_20240101", "cams_eu_forecast_20240109"]
    assert len(C._point_ids("towns,regions")) == len(set(C._point_ids("towns,regions"))) > 12


def test_efas_is_asked_in_parts_the_provider_accepts_and_has_released():
    _, opts = _opts(["--product", "efas_historical"])
    quarters = C.plan("efas_historical", opts)
    assert (quarters[0].name, quarters[-1].name) == ("efas_historical_1992q1", "efas_historical_2026q3")
    assert len(quarters) == 34 * 4 + 3
    r = C.request_for("efas_historical", **quarters[-1].item)
    assert (r["hyear"], r["hmonth"]) == (["2026"], ["07", "08", "09"])
    # the provider's cost: 1500 is the limit
    assert len(r["variable"]) * len(r["hmonth"]) * len(r["hday"]) * len(r["time"]) == 1116
    opts.today = dt.date(2027, 1, 7)
    assert C.plan("efas_historical", opts)[-1].name == "efas_historical_2026q3"
    opts.today = dt.date(2027, 1, 8)
    assert C.plan("efas_historical", opts)[-1].name == "efas_historical_2026q4"

    _, opts = _opts(["--product", "efas_forecast"])
    months = C.plan("efas_forecast", opts)
    assert (months[0].name, months[-1].name) == ("efas_forecast_201810", "efas_forecast_202610")
    opts.today = dt.date(2026, 12, 31)
    assert C.plan("efas_forecast", opts)[-1].name == "efas_forecast_202610"
    opts.today = dt.date(2027, 1, 1)
    assert C.plan("efas_forecast", opts)[-1].name == "efas_forecast_202611"
    # an end inside a month that is not released does not let the month in
    _, opts = _opts(["--product", "efas_forecast", "--start", "2026-10-01", "--end", "2026-11-10"])
    assert [c.name for c in C.plan("efas_forecast", opts)] == ["efas_forecast_202610"]


def test_cds_old_file_is_adopted_then_replaced(raw, monkeypatch):
    raw.mkdir(parents=True)
    old = raw / "era5_ts_ljubljana_19400101_20261210.parquet"
    old.touch()
    _, opts = _opts(["--product", "era5_ts", "--points", "ljubljana", "--dry-run"])
    assert C.run("era5_ts", opts) == []                                  # fresh: not fetched again
    os.utime(old, (time.time() - 40 * 86400,) * 2)
    assert C.run("era5_ts", opts) == ["era5_ts_ljubljana_19400101"]      # a month old: due
    pt = Point("ljubljana", "Ljubljana", 46.05, 14.5)
    asked = []

    class Client:
        def retrieve(self, dataset, req, target):
            asked.append((dataset, req["date"]))
            open(target, "wb").write(b"x")

    monkeypatch.setattr(C, "client", lambda store: Client())
    monkeypatch.setattr(C, "resolve_points", lambda spec: [pt])
    monkeypatch.setattr(C, "parse_point_csv", lambda b, product, p: pd.DataFrame({
        "series_id": f"cds:{product}:{p.id}:t2m", "timestamp": pd.to_datetime(["2026-01-01"], utc=True), "value": [1.0]}))
    opts.dry_run = False
    assert C.run("era5_ts", opts) == ["era5_ts_ljubljana_19400101"]
    assert asked == [("reanalysis-era5-single-levels-timeseries", ["1940-01-01/2026-12-12"])]
    assert (raw / "era5_ts_ljubljana_19400101.parquet").exists() and not old.exists()
    meta = (raw / "series.jsonl").read_text(encoding="utf-8")
    assert '"point_id": "ljubljana"' in meta and '"freq": "1h"' in meta and '"station_id": "ljubljana"' in meta
    assert C.run("era5_ts", opts) == []                                  # and now it is fresh


def test_cds_old_spellings():
    products, opts = cli.parse_command(C, ["--product", "glofas_historical", "--start", "2000-01-01", "--force"])
    assert products == ["glofas_historical"] and opts.force and opts.points == "towns,regions"


def test_ecmwf_plan_and_arguments():
    products, opts = cli.parse_command(E, ["--hours", "0", "--params", "2t,tp", "--steps", "0,6", "--start",
                                           "2026-12-18", "--keep-grib", "--workers", "2"])
    opts.today = TODAY
    assert products == ["runs"] and opts.keep_grib and opts.workers == 2
    ch = E.plan("runs", opts)
    # to today: the run of this morning is asked as soon as it may be there
    assert [c.name for c in ch] == ["run_2026121800", "run_2026121900", "run_2026122000"]
    assert not any(c.open for c in ch)
    # the 12 UTC run only for today and the two days before: no archive of it is built
    _, opts = cli.parse_command(E, ["--hours", "0", "--recent-hours", "12", "--start", "2026-12-10"])
    opts.today = dt.date(2026, 12, 14)
    assert [c.name[4:] for c in E.plan("runs", opts)] == [
        "2026121000", "2026121100", "2026121200", "2026121212", "2026121300", "2026121312", "2026121400", "2026121412"]
    assert "--recent-hours 12" in E.SPEC.products[0].args and E.SPEC.products[0].every == dt.timedelta(minutes=30)


def test_ecmwf_run_not_in_the_bucket_is_not_marked_empty(raw, monkeypatch):
    monkeypatch.setattr(E, "detect_model_path", lambda *a: None)
    _, opts = cli.parse_command(E, ["--start", "2026-12-19", "--end", "2026-12-19", "--hours", "0"])
    opts.today = dt.date(2026, 12, 20)                       # yesterday's run may still come
    assert E.run("runs", opts) == []
    empty = common.source_dir(E.NAME) / "_empty"
    assert not empty.exists() or not list(empty.iterdir())
    opts.today = dt.date(2027, 1, 15)                        # weeks later it does not come any more
    assert E.run("runs", opts) == []
    assert [x.name for x in empty.iterdir()] == ["run_2026121900"]
    assert E.run("runs", cli.parse_command(E, ["--start", "2026-12-19", "--end", "2026-12-19", "--hours", "0",
                                               "--dry-run"])[1]) == []       # not asked again


def test_lightning_arguments_and_plan():
    products, opts = cli.parse_command(L, ["--start", "2026-10-15", "--workers", "2"])
    opts.today = TODAY
    ch = L.plan("flashes", opts)
    assert products == ["flashes"] and opts.workers == 2
    assert [(c.name, c.open) for c in ch] == [("lfl_2026-10", False), ("lfl_2026-11", True), ("lfl_2026-12", True)]


def test_ecmwf_partial_file_goes_when_the_run_is_complete(raw, monkeypatch):
    """A run with failed steps is stored as ``_partial`` and asked again; the complete file replaces it."""
    _, opts = cli.parse_command(E, ["--start", "2026-12-19", "--end", "2026-12-19", "--hours", "0",
                                     "--params", "2t", "--steps", "0,3", "--workers", "1"])
    monkeypatch.setattr(E, "_session", lambda: None)
    monkeypatch.setattr(E, "detect_model_path", lambda *a: "ifs/0p25")
    index = type("R", (), {"status_code": 200, "text": "", "raise_for_status": lambda self: None})()
    monkeypatch.setattr(E, "get", lambda *a: index)
    monkeypatch.setattr(E, "parse_index", lambda text: [{"param": "2t"}])
    part = pd.DataFrame({"timestamp": [pd.Timestamp("2026-12-19", tz="UTC")], "value": [1.0],
                         "issue_time": [pd.Timestamp("2026-12-19", tz="UTC")], "lat": [46.0], "lon": [14.5],
                         "param": ["2t"], "units": ["K"]})
    monkeypatch.setattr(E, "crop_grib", lambda blob: part)
    bad = {"n": 1}

    def fields(*a):
        if bad["n"]:
            bad["n"] -= 1
            raise RuntimeError("dropped")
        return b""
    monkeypatch.setattr(E, "fetch_fields", fields)
    with pytest.raises(RuntimeError, match="nothing was written"):     # one step failed
        E.run("runs", opts)
    partial = common.out_path(E.NAME, "run_2026121900_partial")
    assert partial.exists() and not common.already_done(E.NAME, "run_2026121900")
    assert E.run("runs", opts) == ["run_2026121900"]
    assert common.already_done(E.NAME, "run_2026121900") and not partial.exists()
    recs = [json.loads(x) for x in (common.source_dir(E.NAME) / "series.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [(r["series_id"], r["variable"], r["unit"], r["lat"], r["lon"]) for r in recs] == [
        ("ecmwf:46.00_14.50:2t", "2t", "K", 46.0, 14.5)]


def test_cds_gridded_files_on_disk_count_as_done(raw):
    """The gridded files lie in files/<product>/ as delivered, not as <name>.parquet: the plan must see
    them, or the scheduler queues a finished download for ever."""
    from soca_fm.ingest import chunks
    command = "copernicus_cds --product efas_forecast --start 2026-08-01 --end 2026-11-30"
    _, opts = cli.parse_command(C, command.split()[1:])
    plan = C.plan("efas_forecast", opts)
    assert plan and all(c.path == f"files/efas_forecast/{c.name}.nc" for c in plan)
    assert cli.progress_of(command) == (0, len(plan), 0)
    d = raw / "files" / "efas_forecast"
    d.mkdir(parents=True)
    for c in plan[:-1]:
        (d / f"{c.name}.nc").write_bytes(b"x")
    assert cli.progress_of(command) == (len(plan) - 1, len(plan), 0)
    assert [c.name for c in chunks.todo("copernicus_cds", plan)] == [plan[-1].name]
    (raw / "_empty").mkdir()
    (raw / "_empty" / plan[-1].name).write_text("", encoding="utf-8")      # nothing at the provider: done as well
    assert cli.progress_of(command) == (len(plan), len(plan), 0)
    assert C.plan("cams_eu_forecast", opts)[0].path.endswith(".zip")
    # a file of that name in the source folder itself is not the chunk
    (raw / f"{plan[0].name}.nc").write_bytes(b"x")
    (d / f"{plan[0].name}.nc").unlink()
    assert cli.progress_of(command)[0] == len(plan) - 1


def test_cds_gridded_file_cut_short_is_fetched_once_more_and_the_old_one_stays_until_then(raw, monkeypatch):
    """D-135: the last eight days of CAMS were asked for while they were still growing."""
    import os

    from soca_fm.ingest import chunks
    fail, asked = [True], []

    class Client:
        def retrieve(self, dataset, req, target):
            asked.append(target)
            open(target, "wb").write(b"half")
            if fail[0]:
                raise RuntimeError("the queue is full")
            open(target, "wb").write(b"new")
    monkeypatch.setattr(C, "client", lambda store: Client())

    def opts(day):
        return cli.parse_command(C, ["--product", "cams_eu_forecast", "--start", "2026-12-01"])[1], day
    o, day = opts(dt.date(2026, 12, 21))
    o.today = day
    last = C.plan("cams_eu_forecast", o)[-1]
    assert last.end == dt.date(2026, 12, 13) and last.start == dt.date(2026, 12, 9)       # five of its eight days
    for c in C.plan("cams_eu_forecast", o):
        f = raw / c.path
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"old")
        t = dt.datetime(2026, 12, 21, 12).timestamp()
        os.utime(f, (t, t))
    f = raw / last.path
    left = {}
    for day in (dt.date(2026, 12, 22), dt.date(2026, 12, 24), dt.date(2026, 12, 25)):
        o.today = day
        plan = [c for c in C.plan("cams_eu_forecast", o) if (raw / c.path).exists()]
        left[day.day] = [c.name for c in chunks.todo(C.NAME, plan, today=day)]
    assert left == {22: [], 24: [], 25: [last.name]}                                       # 16 December + 8 days
    monkeypatch.setattr(C, "plan", lambda *a, real=C.plan: [c for c in real(*a) if c.name == last.name])
    with pytest.raises(RuntimeError):
        C.run("cams_eu_forecast", o)
    assert f.read_bytes() == b"old"
    fail[0] = False
    assert C.run("cams_eu_forecast", o) == [last.name] and f.read_bytes() == b"new"
    t = dt.datetime(2026, 12, 25, 12).timestamp()
    os.utime(f, (t, t))
    assert C.run("cams_eu_forecast", o) == [] and len(asked) == 2


def test_ecmwf_run_is_whole_on_its_own_day(raw):
    opts = default_options(E.SPEC, today=dt.date(2026, 12, 22))
    assert {c.end for c in E.plan("runs", opts)} == {None}
