"""The listed values of ARSO's archive are marked in the stored tables, and nothing else is."""

import datetime as dt
import json
import os

import pandas as pd
import pytest

from soca_fm.ingest import _arso_wrong as wrong
from soca_fm.ingest import chunks, common
from soca_fm.ingest.arso_meteo import SETTLE

COLUMNS = ["series_id", "timestamp", "value"]


@pytest.fixture
def raw(monkeypatch, tmp_path):
    """A table for each listed value, in which its neighbours in time and another variable stand too."""
    for name in ("RAW", "PROVENANCE", "OUTBOX"):
        monkeypatch.setattr(common, f"{name}_DIR", tmp_path / name.lower())
    rows: dict[str, list] = {}
    for dataset, station, var, day, value in wrong.WRONG:
        key, at = f"arso:meteo:{dataset}:{station}", pd.Timestamp(day, tz="UTC")
        rows.setdefault(f"{dataset}_{station}_{day[:4]}", []).extend(
            [(f"{key}:{var}", at, value), (f"{key}:{var}", at + pd.Timedelta(days=3), value), (f"{key}:tmin", at, value)]
        )
    for name, of_file in rows.items():
        common.save_frame(pd.DataFrame(of_file, columns=COLUMNS), "arso_meteo", name)
    return common.source_dir("arso_meteo")


def tables(raw):
    return {p.name: p.read_bytes() for p in raw.glob("*.parquet")}


def test_the_listed_values_are_marked_and_nothing_else(raw):
    before = {p.name: pd.read_parquet(p) for p in raw.glob("*.parquet")}
    files = tables(raw)
    found, missing = wrong.mark_stored(dry=True)
    assert len(found) == 10 and missing == [] and tables(raw) == files and not (raw / "_written").exists()
    assert wrong.mark_stored() == (found, [])
    marked = []
    for name, old in before.items():
        new = pd.read_parquet(raw / name)
        pd.testing.assert_frame_equal(new[COLUMNS], old[COLUMNS])
        bad = new[new["quality_flag"].eq("invalid")]
        marked += [f"{k} {t:%Y-%m-%d}" for k, t in zip(bad["series_id"], bad["timestamp"], strict=True)]
    assert sorted(marked) == sorted(found)

    files = tables(raw)
    assert wrong.mark_stored() == ([], []) and tables(raw) == files  # a second run finds nothing


def test_a_value_that_arso_corrected_or_that_is_not_there_is_said(raw):
    path = raw / "daily_1735_2026.parquet"
    df = pd.read_parquet(path)
    df["value"] = 67.0
    common.save_frame(df, "arso_meteo", "daily_1735_2026")
    (raw / "daily_2214_2021.parquet").unlink()
    kept = path.read_bytes()
    found, missing = wrong.mark_stored()
    assert len(found) == 8 and path.read_bytes() == kept
    assert sorted(missing) == ["arso:meteo:daily:1735:oblacnost 2026-02-21", "arso:meteo:daily:2214:oblacnost 2021-07-29"]


def test_a_year_that_was_open_is_still_completed_later(raw):
    chunk = chunks.Chunk("daily_1735_2026", end=dt.date(2026, 12, 31), settle=SETTLE)
    path, fetched = raw / "daily_1735_2026.parquet", dt.datetime(2026, 12, 24, 12)
    os.utime(path, (fetched.timestamp(), fetched.timestamp()))
    wrong.mark_stored()
    late = dt.datetime(2027, 3, 1, 12).timestamp()  # marked long after the year: the file's own time would say "whole"
    os.utime(path, (late, late))
    assert not chunks.Archive("arso_meteo", dt.date(2027, 3, 2)).fetched_whole(chunk, late)


def test_the_command_says_what_it_did(raw, capsys):
    assert wrong.main(["--dry"]) == 0
    said = json.loads(capsys.readouterr().out)
    assert said["written"] is False and said["values"] == len(said["marked"]) == 10 and said["not_found"] == []


def test_the_mark_hides_a_value():
    from soca_fm.store.flags import MASKING, flag_of

    assert flag_of("arso_meteo", "invalid")[0] in MASKING
