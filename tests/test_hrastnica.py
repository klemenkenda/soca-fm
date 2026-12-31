"""Levels from files handed over (``ingest/hrastnica.py``). All values and names are made up: the source is restricted."""

import datetime as dt
import json

import pandas as pd
import pytest

from soca_fm import semantics
from soca_fm.ingest import common, hrastnica
from soca_fm.ingest.contract import Options
from soca_fm.registry import normalise
from soca_fm.registry.series_names import slovenian
from soca_fm.registry.sources import ACCESS, describe
from soca_fm.store.flags import INVALID, flag_of

START = dt.datetime(2026, 7, 1, 10, 0, tzinfo=dt.UTC)


def written(path, step_min, values, start=START, name="Nivo"):
    """A file as the platform gives it: local time in words, an empty field where there was nothing."""
    path.parent.mkdir(parents=True, exist_ok=True)
    zone, rows = dt.timezone(dt.timedelta(hours=2)), [f"time,{name}"]
    for i, v in enumerate(values):
        t = (start + i * dt.timedelta(minutes=step_min)).astimezone(zone)
        rows.append(f"{t:%a %b %d %Y %H:%M:%S} GMT+0200 (Central European Summer Time),{'' if v is None else v}")
    path.write_text("\n".join(rows), "utf-8")


@pytest.fixture
def root(monkeypatch, tmp_path):
    for name in ("RAW", "PROVENANCE", "OUTBOX"):
        monkeypatch.setattr(common, f"{name}_DIR", tmp_path / name.lower())
    return tmp_path / "raw" / "hrastnica"


def table(root):
    hrastnica.run("files", Options())
    df = pd.read_parquet(root / "levels.parquet")
    return {k: [(f"{t:%H:%M}", None if pd.isna(v) else v, q) for t, v, q in zip(g["timestamp"], g["value"], g["quality_flag"], strict=True)]
            for k, g in df.groupby("series_id")}  # fmt: skip


def test_a_file_without_its_empty_beginning_and_its_unfinished_end(root):
    written(root / "files" / "1" / "any name.csv", 240, [None, None, 5, 6.5, 7])
    assert table(root) == {"hrastnica:1:water_level_cm": [("18:00", 5, ""), ("22:00", 6.5, "")]}


def test_the_finer_file_leads_and_what_it_replaces_is_taken_back(root):
    folder = root / "files" / "2"
    written(folder / "long.csv", 240, [1, 2, 3, 4, 0])  # 10:00, 14:00, 18:00, 22:00
    before = table(root)["hrastnica:2:water_level_cm"]
    assert [v for _, v, _ in before] == [1, 2, 3, 4]
    written(folder / "short.csv", 60, [21, 22, None, 24, 25, 0], start=START + dt.timedelta(hours=3))  # 13:00 to 17:00
    after = table(root)["hrastnica:2:water_level_cm"]
    # 10:00 began before the finer ones; at 14:00 the finer value stands; nothing of the finer file is at 18:00
    assert after == [("10:00", 1, ""), ("13:00", 21, ""), ("14:00", 22, ""), ("16:00", 24, ""), ("17:00", 25, ""), ("18:00", 3, ""), ("22:00", 4, "")]  # fmt: skip
    written(folder / "short.csv", 60, [21, 22, 23, 0], start=START + dt.timedelta(hours=3, minutes=30))
    assert ("14:00", None, "replaced") in table(root)["hrastnica:2:water_level_cm"]
    assert flag_of("hrastnica", "replaced") == (INVALID, True)


def test_what_only_repeats_the_last_value_is_left_out(root):
    hours = lambda values: hrastnica.joined([(pd.DataFrame({"timestamp": pd.date_range(START, periods=len(values), freq="h"), "value": values}), pd.Timedelta(hours=1))])[0]  # noqa: E731  # fmt: skip
    calm = hours([4.0, *[5.0] * 60, 6.0])
    assert calm["value"].notna().all()  # a stream may stand still for two days and a half
    silent = hours([4.0, *[5.0] * 61, 6.0])
    assert silent["value"].dropna().tolist() == [4, 5, 6] and (silent["quality_flag"] == "filled").sum() == 60
    means = hours([5.5] * 5 + [4.0] + [5.5] * 7 + [4.0] * 7)
    assert means["value"].notna().tolist() == [True] * 7 + [False] * 6 + [True] * 7
    assert flag_of("hrastnica", "filled") == (INVALID, True)


def test_a_silent_time_that_is_known_is_left_out(root):
    def silent(*spans):
        (root / "places.json").write_text(json.dumps({"places": {"1": {"silent": spans}}}), "utf-8")
        return [q for _, _, q in table(root)["hrastnica:1:water_level_cm"]]

    written(root / "files" / "1" / "a.csv", 60, [1, 2, 2, 2, 2, 3, 0])  # from 10:00 UTC, 12:00 here
    written(root / "files" / "2" / "a.csv", 60, [1, 2, 2, 2, 2, 3, 0])
    # it begins within the step of 11:00, which stays; the step of 15:00 begins at the end and stays too
    assert silent(["2026-07-01T13:47:09+02:00", "2026-07-01T17:00:00+02:00"]) == ["", "", *["filled"] * 3, ""]
    assert [v for _, v, _ in table(root)["hrastnica:1:water_level_cm"]] == [1, 2, None, None, None, 3]
    assert [v for _, v, _ in table(root)["hrastnica:2:water_level_cm"]] == [1, 2, 2, 2, 2, 3]  # of that place only
    assert silent() == [""] * 6
    for wrong in (["2026-07-01T13:00:00", "2026-07-01T17:00:00"], ["2026-07-01T17:00:00+02:00", "2026-07-01T13:00:00+02:00"]):
        with pytest.raises(ValueError, match="offset"):
            silent(wrong)


def test_of_two_files_alike_the_later_one_counts(root):
    written(root / "files" / "1" / "a.csv", 60, [1, 1, 1, 1])
    written(root / "files" / "1" / "b.csv", 60, [2, 2, 2, 2], start=START + dt.timedelta(hours=1))
    assert [v for _, v, _ in table(root)["hrastnica:1:water_level_cm"]] == [1, 2, 2, 2]


def test_names_marks_and_municipality_come_from_the_private_file(root):
    written(root / "files" / "1" / "a.csv", 386, [1, 2, 3, 4])
    place = {"name": "Izmišljeno", "marks": [{"name": "višje", "value": 40}], "lat": None, "lon": None}
    (root / "places.json").write_text(json.dumps({"municipality": "Example", "places": {"1": place}}), "utf-8")
    table(root)
    (record,) = map(json.loads, (root / "series.jsonl").read_text("utf-8").splitlines())
    n = normalise.normalise("hrastnica", record, semantics.rows())
    assert (n.quantity_code, n.unit, n.statistic, n.time_label, n.needs_review) == ("water_level", "cm", "mean", "period_start", False)  # fmt: skip
    assert (n.place.name, n.place.access_class, n.place.lat, dict(n.place.attrs)["municipality"]) == ("Izmišljeno", "restricted", None, "Example")  # fmt: skip
    assert n.meta["raw"]["marked_levels"] == place["marks"] and record["period"] == "386 minutes"
    assert slovenian("Water level of the stream Hrastnica").startswith("Vodostaj")
    assert ACCESS["hrastnica"][0] == "restricted" and describe("hrastnica", hrastnica)["landing_url"] is None


def test_without_the_private_file_the_places_have_numbers(root):
    written(root / "files" / "3" / "a.csv", 60, [1, 2, 3])
    table(root)
    assert '"station_name": "Hrastnica 3"' in (root / "series.jsonl").read_text("utf-8")


def test_what_is_no_such_file_is_refused(root):
    with pytest.raises(RuntimeError, match="no files"):
        hrastnica.run("files", Options())
    written(root / "files" / "1" / "a.csv", 60, [1, 2, 3])
    path = root / "files" / "1" / "a.csv"
    path.write_text(path.read_text("utf-8") + "\nWed Jul 01 2026 20:00:00 GMT+0200 (x),4", "utf-8")
    with pytest.raises(ValueError, match="evenly"):
        hrastnica.run("files", Options())
    path.write_text("a,b,c\n1,2,3", "utf-8")
    with pytest.raises(ValueError, match="not a file"):
        hrastnica.run("files", Options())
