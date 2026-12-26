"""Rain of a station that had nothing else to say is marked in the stored tables, and nothing else is."""

import gzip
import json

import pandas as pd
import pytest

from soca_fm.ingest import _posocje_rain as lonely
from soca_fm.ingest import common
from soca_fm.ingest import posocje as po

T0 = pd.Timestamp("2026-12-25T01:46Z")
EMPTY = dict(t="", dew="", speed="", gust="", way="", p="")
KEY = "posocje:{}:rain_mm"


def cells(at, t="1.5", dew="0.5", rain="0", speed="36", gust="72", way="90", p="900"):
    return ["x", "—", t, dew, rain, speed, gust, way, p, "", "", f"{at.tz_convert(po.ZONE):%Y%m%d%H%M}"]


@pytest.fixture
def raw(monkeypatch, tmp_path):
    for name in ("RAW", "PROVENANCE", "OUTBOX"):
        monkeypatch.setattr(common, f"{name}_DIR", tmp_path / name.lower())
    return common.source_dir("posocje")


def store(readings, day="20261225"):
    """Pages ten minutes apart, kept and stored as the poller did before; ``readings``: {station: [what it says]}."""
    before, frames = {}, []
    for i in range(max(map(len, readings.values()))):
        at, asked = T0 + pd.Timedelta(minutes=10 * i), T0 + pd.Timedelta(minutes=10 * i + 2, seconds=22)
        rows = {s: cells(at, **says[i]) for s, says in readings.items()}
        page = json.dumps({"rows": rows, "before": before}).encode()
        common.save_raw(gzip.compress(page), "posocje", f"{day}/overview_{asked:%Y%m%dT%H%M%S}.gz")
        got = []
        for s, c in rows.items():  # written out here: the parser itself no longer stores such rain
            got += [(f"posocje:{s}:air_temp_c", at, float(c[2]))] if c[2] else []
            got += [(KEY.format(s), pd.Timestamp(before[s][0]), 0.0)] if s in before else []
            before = {**before, s: [at.isoformat(), 0.0]}
        frames.append(pd.DataFrame(got, columns=["series_id", "timestamp", "value"]).assign(fetched=asked))
    df = pd.concat(frames, ignore_index=True)
    common.save_frame(df, "posocje", f"overview_{day}")
    return df


def marked(day="20261225"):
    df = pd.read_parquet(common.out_path("posocje", f"overview_{day}"))
    bad = df[df["quality_flag"].eq("invalid")] if "quality_flag" in df else df[:0]
    return [(s, f"{t:%H:%M}") for s, t in zip(bad["series_id"], bad["timestamp"], strict=True)]


def test_rain_alone_is_marked_at_the_time_of_the_reading_before(raw):
    df = store({"cadrg": [{}, {}, EMPTY, EMPTY, {}], "veternik": [{}] * 5})
    path = common.out_path("posocje", "overview_20261225")
    before = path.read_bytes()
    want = {KEY.format("cadrg"): 2}
    assert lonely.mark_stored(dry=True) == (want, []) and path.read_bytes() == before
    assert lonely.mark_stored() == (want, [])
    # 01:56 was a good reading: its temperature stays, the rain from it to the empty one goes; the rain up to 02:26 stays
    assert marked() == [(KEY.format("cadrg"), "01:56"), (KEY.format("cadrg"), "02:06")]
    after = pd.read_parquet(path)
    columns = ["series_id", "timestamp", "value", "fetched"]
    same = df.sort_values(["series_id", "timestamp"])[columns].reset_index(drop=True)
    pd.testing.assert_frame_equal(after[columns].reset_index(drop=True), same, check_dtype=False)

    done = path.read_bytes()
    assert lonely.mark_stored() == ({}, []) and path.read_bytes() == done  # a second run finds nothing


@pytest.mark.parametrize("left", [{"t": "1.5"}, {"dew": "0"}, {"speed": "0"}, {"gust": "3"}, {"way": "90"}, {"p": "900"}])
def test_rain_with_one_other_value_is_left_alone(raw, left):
    store({"cadrg": [{}, {**EMPTY, **left}, {**EMPTY, **left}]})
    path = common.out_path("posocje", "overview_20261225")
    before = path.read_bytes()
    assert lonely.mark_stored() == ({}, []) and path.read_bytes() == before


def test_a_reading_with_nothing_at_all_is_not_one_with_rain(raw):
    store({"cadrg": [{}, {**EMPTY, "rain": ""}]})
    assert lonely.mark_stored() == ({}, [])


def test_a_day_that_is_not_finished_is_said_and_marked_later(raw):
    store({"cadrg": [{}, EMPTY]})
    path = common.out_path("posocje", "overview_20261225")
    table = path.read_bytes()
    path.unlink()
    assert lonely.mark_stored() == ({}, ["20261225"]) and not path.exists()
    path.write_bytes(table)
    assert lonely.mark_stored() == ({KEY.format("cadrg"): 1}, [])


def test_the_mark_hides_a_value():
    from soca_fm.store.flags import MASKING, flag_of

    assert flag_of("posocje", "invalid")[0] in MASKING
