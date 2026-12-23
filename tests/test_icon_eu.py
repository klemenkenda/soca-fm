"""The rain of ICON-EU (D-178). The GRIB files are made up: a small grid of five cells, written as JSON."""

import json

import numpy as np
import pandas as pd
import pytest

from soca_fm.ingest import common, icon_eu as I

LAT, LON = [44.0, 45.5, 46.0, 47.0, 46.0], [14.0, 14.0, 15.0, 13.5, 19.0]     # the first and the last lie outside
DAY = pd.Timestamp("2026-12-23", tz="UTC")
at = lambda text: pd.Timestamp(text, tz="UTC")


class Dwd:
    def __init__(self):
        self.runs = {"2026-12-23T00:00": list(I.STEPS)}
        self.asked, self.change, self.broken = [], {}, set()

    def request(self, method, url, **kw):
        var, run, step = url.split("/p/")[1].split("/")[0], url.split("/r/")[1][:16], int(url.split("/PT")[1][:3])
        self.asked.append((var, run[8:10], step))
        r = type("R", (), {"status_code": 200, "text": "", "headers": {}, "raise_for_status": lambda s: None})()
        if run not in self.runs or (var == "TOT_PREC" and step not in self.runs[run]):
            r.status_code = 404
            return r
        name, units, values = {"CLAT": ("tlat", "Degree N", LAT), "CLON": ("tlon", "Degree E", LON),
                               "TOT_PREC": ("tp", "kg m**-2", [9, step, step / 2, 0, 9])}[var]
        head = {"shortName": name, "units": units, "dataDate": int(run[:10].replace("-", "")), "dataTime": 0,
                "stepRange": f"0-{step}" if var == "TOT_PREC" else "0", "numberOfMissing": 0, **I.GRID, **self.change}
        r.content = b"<html>" if step in self.broken else json.dumps([head, values]).encode()
        return r


@pytest.fixture
def dwd(tmp_path, monkeypatch):
    for name in ("RAW", "CACHE", "PROVENANCE", "OUTBOX", "DATA"):
        monkeypatch.setattr(common, f"{name}_DIR", tmp_path / name.lower() if name != "DATA" else tmp_path)
    monkeypatch.setattr(I, "GRID", {**I.GRID, "numberOfDataPoints": 5})
    monkeypatch.setattr(I, "RateLimiter", lambda n: common.RateLimiter(0))
    monkeypatch.setattr(I, "decode", lambda b: (lambda h, v: (h, np.array(v, float)))(*json.loads(b)))
    return Dwd()


def files():
    d = common.source_dir("icon_eu") / "files"
    return sorted(p.relative_to(d).as_posix() for p in d.rglob("*.parquet"))


def test_a_run_is_kept_for_the_cells_of_the_box_and_asked_for_once(dwd):
    assert I.run_rain(dwd, at("2026-12-23 02:30")) == [] and ("CLAT", "23", 0) not in dwd.asked     # too early to look
    assert I.run_rain(dwd, at("2026-12-23 04:00")) == ["run_2026122300"]
    d = pd.read_parquet(common.source_dir("icon_eu") / "files" / "run_2026122300.parquet")
    assert len(d) == 17 * 3 and set(d["cell"]) == {1, 2, 3} and list(d["step_h"].unique()) == list(I.STEPS)
    last = d[(d["step_h"] == 102) & (d["cell"] == 2)].iloc[0]
    assert (last["tp_mm"], last["run"], last["valid"]) == (51.0, DAY, at("2026-12-27 06:00"))
    c = pd.read_parquet(common.source_dir("icon_eu") / "files" / "cells.parquet")
    assert c.to_dict("list") == {"cell": [1, 2, 3], "lat": LAT[1:4], "lon": LON[1:4]}
    dwd.asked.clear()
    assert I.run_rain(dwd, at("2026-12-23 05:00")) == [] and ("TOT_PREC", "23", 6) not in dwd.asked
    # the coordinates are fetched once
    dwd.runs["2026-12-24T00:00"] = list(I.STEPS)
    assert I.run_rain(dwd, at("2026-12-24 04:00")) == ["run_2026122400"] and not [a for a in dwd.asked if a[0] != "TOT_PREC"]


def test_only_the_missing_steps_are_asked_for_again_and_half_a_run_is_kept_apart(dwd):
    dwd.runs["2026-12-23T00:00"] = [s for s in I.STEPS if s < 96]
    dwd.broken = {12}
    assert I.run_rain(dwd, at("2026-12-23 04:00")) == [] and files() == ["cells.parquet", "partial/run_2026122300.parquet"]
    dwd.asked.clear()
    dwd.broken = set()
    with pytest.raises(RuntimeError, match="2026-12-23 00 UTC lacks 2 of 17 steps"):    # from 06 UTC on it is an error
        I.run_rain(dwd, at("2026-12-23 06:10"))
    assert [a for a in dwd.asked if a[1] == "23"] == [("TOT_PREC", "23", s) for s in (12, 96, 102)]
    dwd.runs["2026-12-23T00:00"] = list(I.STEPS)
    assert I.run_rain(dwd, at("2026-12-23 07:10")) == ["run_2026122300"] and files() == ["cells.parquet", "run_2026122300.parquet"]


def test_a_run_that_never_came_is_an_error_but_not_the_day_before_the_first(dwd):
    I.run_rain(dwd, at("2026-12-23 04:00"))
    dwd.asked.clear()
    assert I.run_rain(dwd, at("2026-12-24 04:00")) == [] and dwd.asked == [("TOT_PREC", "24", 6)]     # not there: one request
    with pytest.raises(RuntimeError, match="2026-12-24 00 UTC lacks 17"):
        I.run_rain(dwd, at("2026-12-24 06:00"))
    dwd.runs["2026-12-25T00:00"] = list(I.STEPS)
    with pytest.raises(RuntimeError, match="2026-12-24"):                               # today's is stored all the same
        I.run_rain(dwd, at("2026-12-25 04:00"))
    assert files() == ["cells.parquet", "run_2026122300.parquet", "run_2026122500.parquet"]


def test_another_grid_stops_the_job_and_nothing_is_stored(dwd):
    I.run_rain(dwd, at("2026-12-23 04:00"))
    dwd.runs["2026-12-24T00:00"] = list(I.STEPS)
    dwd.change = {"uuidOfHGrid": "ff"}
    with pytest.raises(I.OtherGrid, match="uuidOfHGrid"):
        I.run_rain(dwd, at("2026-12-24 04:00"))
    assert files() == ["cells.parquet", "run_2026122300.parquet"]


@pytest.mark.parametrize("change", [{"shortName": "tg"}, {"units": "m"}, {"dataDate": 20261222}, {"stepRange": "0-7"}, {"numberOfMissing": 3}])
def test_a_file_that_is_not_what_was_asked_for_is_not_taken(dwd, change):
    I.run_rain(dwd, at("2026-12-23 04:00"))
    dwd.runs["2026-12-24T00:00"] = list(I.STEPS)
    dwd.change = change
    assert I.run_rain(dwd, at("2026-12-24 04:00")) == [] and files() == ["cells.parquet", "run_2026122300.parquet"]


def test_without_the_decoder_the_job_stops_at_once(dwd, monkeypatch):
    def none(blob):
        raise ModuleNotFoundError("No module named 'eccodes'")

    monkeypatch.setattr(I, "decode", none)
    with pytest.raises(ModuleNotFoundError):
        I.run_rain(dwd, at("2026-12-23 04:00"))
    assert [a for a in dwd.asked if a[1] == "23"] == [("CLAT", "23", 0)]
