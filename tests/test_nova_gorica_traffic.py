"""Hourly counts of the Telraam counters in Nova Gorica (``ingest/nova_gorica_traffic.py``). All values are made up."""

import csv
import dataclasses
import zipfile

import pandas as pd
import pytest

from soca_fm import semantics
from soca_fm.ingest import common, contract, published
from soca_fm.ingest import nova_gorica_traffic as ng
from soca_fm.jobs import backup
from soca_fm.registry import entities, normalise
from soca_fm.registry.sources import ACCESS
from soca_fm.store.flags import INVALID, OTHER, SUSPECT, flag_of

SEGMENT = "9000008736"
HEAD = "\ufeffinstance_id,segment_id,date,interval,uptime,heavy,car,bike,pedestrian,night,direction,timezone,v85"


def file(*rows, segment=SEGMENT, interval="hourly"):
    lines = [f"-1,{segment},{t},{interval},{up},{h},{c},{b},{p},{n},1,Europe/Ljubljana,{v}" for t, up, h, c, b, p, n, v in rows]
    return "\n".join([HEAD, *lines]).encode()


DAY = ("2025-10-26T09:00:00.000Z", 0.99, 1.0, 11.0, 2.0, 3.0, 0.0, 41.5)
NIGHT = ("2025-10-26T23:00:00.000Z", 0.99, 0.0, 0.0, 0.0, 0.0, 7.0, "")
HALF = ("2025-10-27T10:00:00.000Z", 0.3, 0.0, 5.0, 0.0, 0.0, 0.0, 30.0)
TOO_MANY = ("2025-10-27T11:00:00.000Z", 0.99, 0.0, 99999.0, 1.0, 0.0, 0.0, 30.0)


def value(df, variable, hour):
    row = df[(df["series_id"] == f"{ng.NAME}:{SEGMENT}:{variable}") & (df["timestamp"] == pd.Timestamp(hour, tz="UTC"))]
    return tuple(row[["value", "quality_flag"]].iloc[0]) if len(row) else None


def test_hours_are_utc_and_each_doubtful_one_says_why():
    df = ng.parse(file(DAY, NIGHT, HALF, TOO_MANY), SEGMENT)
    assert value(df, "car", "2025-10-26 09:00") == (11.0, "") and value(df, "large_vehicle", "2025-10-26 09:00") == (1.0, "")
    assert value(df, "speed_v85_kmh", "2025-10-26 09:00") == (41.5, "")
    # no cars in the dark is no empty road; what was counted then is good
    assert value(df, "car", "2025-10-26 23:00") == (0.0, "dark") and value(df, "night", "2025-10-26 23:00") == (7.0, "")
    assert value(df, "speed_v85_kmh", "2025-10-26 23:00") is None
    assert value(df, "car", "2025-10-27 10:00") == (5.0, "suspect")
    assert value(df, "car", "2025-10-27 11:00") == (99999.0, "invalid") and value(df, "bike", "2025-10-27 11:00") == (1.0, "")
    assert [flag_of(ng.NAME, f) for f in ("dark", "suspect", "invalid")] == [(OTHER, True), (SUSPECT, True), (INVALID, True)]


@pytest.mark.parametrize("bad", [
    file(DAY, segment="1"), file(DAY, interval="quarterly"), file(DAY, DAY), file(("2025-10-26T09:15:00.000Z", *DAY[1:])),
])  # fmt: skip
def test_a_file_that_is_something_else_is_refused(bad):
    with pytest.raises(ValueError, match=ng.NAME):
        ng.parse(bad, SEGMENT)


def test_a_file_on_disk_is_never_asked_for_again(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(common, "PROVENANCE_DIR", tmp_path / "provenance")
    asked = []

    class Answer:
        content = file(DAY, segment="9000008737")

        def raise_for_status(self):
            pass

    monkeypatch.setattr(ng, "fetch", lambda sess, url, **kw: asked.append(url) or Answer())
    monkeypatch.setattr(ng, "PAUSE", 0)
    put = tmp_path / "raw" / ng.NAME / "files" / f"{SEGMENT}.csv"
    put.parent.mkdir(parents=True)
    put.write_bytes(file(DAY))
    opts = contract.default_options(ng.SPEC, only=[SEGMENT, "9000008737"])
    assert set(ng.run("hours", opts)) == {SEGMENT, "9000008737"}
    assert asked == [f"{ng.BASE}/9000008737.csv"]
    again = contract.default_options(ng.SPEC, only=[SEGMENT, "9000008737"], force=True)
    assert len(ng.run("hours", again)) == 2 and len(asked) == 1


def test_closed_values_at_the_public_place_of_the_same_counter():
    assert ACCESS[ng.NAME][0] == "restricted" and not set(ng.NO_FILE) & set(ng.STREETS) and len(ng.STREETS) == 24
    assert not [s for s in ng.STREETS.values() if s.split(",")[0].split()[-1].isdigit()]  # no house numbers
    old = {"source": "published", "series_id": f"published:telraam_nova_gorica:{SEGMENT}:car", "domain": "mobility", "variable": "car",
           "dataset": "telraam_nova_gorica", "segment": SEGMENT, "street": "Cankarjeva Cesta", "city": "Nova Gorica"}  # fmt: skip
    ours = [{"source": ng.NAME, **m.record()} for m in ng.metas(SEGMENT)]
    found = [normalise.normalise(m["source"], m) for m in (old, *ours)]
    places = [dataclasses.replace(r.place, source=r.source) for r in found]
    both, alone = entities.clusters(places), entities.clusters(places[1:])
    assert [c.access() for c in both] == ["public"] and [c.access() for c in alone] == ["restricted"]
    car = found[1]
    assert (car.quantity_code, car.statistic, car.period, car.time_label) == ("traffic_flow", "sum", "1 hour", "period_start")


def test_every_series_has_its_meaning_and_its_name():
    with semantics.TABLE.open(encoding="utf-8", newline="") as f:
        rows = {r["variable"]: r for r in csv.DictReader(f) if r["source"] == ng.NAME}
    assert set(rows) == set(ng.COLUMNS.values())
    assert float(rows["car"]["valid_max"]) == ng.MOST_CARS
    assert set(ng.COLUMNS.values()) == set(published._TELRAAM_COLS.values())


def test_the_backup_takes_single_files_by_a_pattern(tmp_path):
    folder = tmp_path / "raw" / "pis_permits" / "files"
    folder.mkdir(parents=True)
    for name in ("counts_20260701.csv", "counts_20260708.csv.part", "acts.csv.gz"):
        (folder / name).write_text("x")
    got = [rel for sub in backup.PRECIOUS for rel, _, _ in backup.walk(tmp_path, sub)]
    assert got == ["raw/pis_permits/files/counts_20260701.csv"]


def test_the_published_set_has_what_passed_in_the_dark(tmp_path):
    csv_ = (
        "Segment ID,Street,City,Date and Time (Local),Pedestrian Total,Bike Total,Car Total,Large vehicle Total,Night Total,Uptime\n"
        f"{SEGMENT},Cankarjeva Cesta,Nova Gorica,2025-12-01 23:00,0,0,0,0,7,Good uptime - 0.99\n"
        f"{SEGMENT},Cankarjeva Cesta,Nova Gorica,2025-12-02 12:00,3,2,40,1,0,Good uptime - 0.99\n"
    )
    with zipfile.ZipFile(tmp_path / "set.zip", "w") as z:
        z.writestr("a.csv", csv_)
    values, meta = published.conv_telraam_nova_gorica(tmp_path)
    night = values[values["series_id"] == f"published:telraam_nova_gorica:{SEGMENT}:night"]
    assert list(night["value"]) == [7, 0]
    assert str(night["timestamp"].iloc[0]) == "2025-12-01 22:00:00+00:00"
    (m,) = (m for m in meta if m.variable == "night")
    said = semantics.lookup("published", dataclasses.asdict(m) | m.extra)
    assert said["quantity"] == "traffic volume" and "not told apart" in said["long_name"]
