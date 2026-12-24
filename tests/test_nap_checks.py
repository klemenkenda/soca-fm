"""Road weather readings that cannot be right: impossible temperatures, and a humidity that stays at 0 % (offline;
all numbers are made up)."""
import json

import pandas as pd
import pytest

from soca_fm.ingest import _nap_checks as checks
from soca_fm.ingest import common, nap

T0 = pd.Timestamp("2026-03-01", tz="UTC")
KEY = "nap:weather_drsi2:{}:{}"


def frame(rows):
    return pd.DataFrame([(KEY.format(s, v), T0 + pd.Timedelta(hours=h), x) for s, v, h, x in rows], columns=["series_id", "timestamp", "value"])


def humidity(station, spells, step=6):
    """[(from hour, to hour, value)] -> rows."""
    return [(station, "relativeHumidity", h, x) for a, b, x in spells for h in range(a, b, step)]


@pytest.fixture
def raw(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "RAW_DIR", tmp_path)
    monkeypatch.setattr(common, "PROVENANCE_DIR", tmp_path / "_prov")
    return tmp_path / "nap"


def polled(df, zeros=None):
    """The frame marked poll by poll, as the poller does it; the state goes through JSON as in its file."""
    zeros, out = zeros or {}, []
    for _, part in df.groupby("timestamp"):
        out.append(checks.mark(part, zeros))
        zeros = json.loads(json.dumps(zeros))
    return pd.concat(out).sort_index(), zeros


def test_impossible_temperatures_are_invalid_and_keep_their_value():
    df = frame([("1", "airTemperature", 0, -51), ("1", "airTemperature", 1, -50), ("1", "airTemperature", 2, 50), ("1", "airTemperature", 3, 50.1),
                ("1", "dewPointTemperature", 0, -61), ("1", "dewPointTemperature", 1, -59), ("1", "dewPointTemperature", 2, 36),
                ("1", "roadSurfaceTemperature", 0, 60), ("1", "windSpeed", 0, 90), ("1", "airTemperature", 4, float("nan"))])
    got = checks.mark(df, {})
    assert got["quality_flag"].eq("invalid").tolist() == [True, False, False, True, True, False, True, False, False, False]
    pd.testing.assert_series_equal(got["value"], df["value"])
    assert checks.mark(df.iloc[:0], {}).empty


def test_humidity_at_zero_for_days_is_valid_and_for_a_week_is_not():
    df = frame(humidity("1", [(0, 162, 0), (162, 174, 40), (174, 336, 0), (336, 342, 40)]) + humidity("2", [(0, 342, 0)]) + humidity("3", [(0, 342, 1)]))
    got, zeros = polled(df)
    bad = got[got["quality_flag"].eq("invalid")]
    assert set(bad["series_id"]) == {KEY.format("2", "relativeHumidity")}
    assert bad["timestamp"].min() == T0 + checks.DEAD                      # valid until the week is full
    assert list(zeros) == [KEY.format("2", "relativeHumidity")]
    stored = df[checks.dead_humidity(df)]                                  # in what is stored, the whole spell
    assert set(stored["series_id"]) == set(bad["series_id"]) and len(stored) == 342 / 6


def test_the_first_other_reading_is_valid_and_the_count_begins_again():
    df = frame(humidity("1", [(0, 240, 0), (240, 246, 55), (246, 300, 0)]))
    got, _ = polled(df)
    assert got.loc[got["timestamp"] >= T0 + pd.Timedelta(hours=240), "quality_flag"].isna().all()
    assert got.loc[got["timestamp"] == T0 + pd.Timedelta(hours=234), "quality_flag"].eq("invalid").all()


def test_a_long_silence_neither_counts_nor_ends_a_spell():
    quiet = frame(humidity("1", [(0, 24, 0), (400, 424, 0)]))              # 0 on two days far apart is no week
    assert polled(quiet)[0]["quality_flag"].isna().all() and not checks.dead_humidity(quiet).any()
    dead = frame(humidity("1", [(0, 240, 0), (400, 424, 0)]))              # dead before our outage, and after it
    assert polled(dead)[0]["quality_flag"].eq("invalid").iloc[-4:].all() and checks.dead_humidity(dead).all()


def test_the_same_reading_in_many_polls_counts_once():
    one, zeros = frame([("1", "relativeHumidity", 0, 0)]), {}
    for _ in range(2000):
        got = checks.mark(one, zeros)
    assert got["quality_flag"].isna().all() and next(iter(zeros.values()))[1] == 0


def test_state_from_what_is_stored_is_that_of_the_polls(raw):
    df = frame(humidity("1", [(0, 200, 0)]) + humidity("2", [(0, 100, 30), (100, 200, 0)]) + humidity("3", [(0, 200, 30)]))
    for day, part in df.groupby(df["timestamp"].dt.strftime("%Y%m%d")):
        common.save_frame(part, "nap", f"weather_drsi2_{day}")
    now = T0 + pd.Timedelta(hours=200)
    (raw / "_polls" / "20260309").mkdir(parents=True)
    (raw / "_polls" / "20260309" / "weather_drsi2_080000.parquet").write_bytes(b"broken")
    assert checks.history("weather_drsi2", now) == polled(df)[1]
    assert checks.history("weather_drsi1", now) == {}


def test_stored_tables_are_marked_once_and_others_are_not_touched(raw):
    df = frame(humidity("1", [(0, 200, 0)]) + humidity("2", [(0, 200, 30)]) + [("2", "airTemperature", 200, -70)])
    for day, part in df.groupby(df["timestamp"].dt.strftime("%Y%m%d")):
        common.save_frame(part, "nap", f"weather_drsi2_{day}")
    common.save_frame(frame(humidity("9", [(0, 24, 20)])), "nap", "weather_drsi1_20260301")
    other = common.out_path("nap", "weather_drsi1_20260301")
    before = {p: p.read_bytes() for p in raw.glob("*.parquet")}
    want = {KEY.format("1", "relativeHumidity"): 34, KEY.format("2", "airTemperature"): 1}
    assert checks.mark_stored(dry=True) == want and {p: p.read_bytes() for p in before} == before
    assert checks.mark_stored() == want and other.read_bytes() == before[other]
    after = pd.concat(pd.read_parquet(p) for p in raw.glob("weather_drsi2_*.parquet"))
    assert after["quality_flag"].eq("invalid").sum() == 35 and len(after) == len(df) and after["value"].sum() == df["value"].sum()
    assert checks.mark_stored() == {}


def test_the_poller_marks_and_keeps_its_count_over_a_restart(raw, monkeypatch):
    def parse(feed, payload, fetched, meta):
        return pd.DataFrame({"series_id": [KEY.format("1", "relativeHumidity").replace("drsi2", "drsi1")], "timestamp": [fetched], "value": [float(payload)]})

    monkeypatch.setattr(nap, "parse", parse)

    def poll(hour, value):
        p = nap.Nap()
        p.now = lambda: T0 + pd.Timedelta(hours=hour)
        p.fetch = lambda feed: str(value).encode()
        assert p.run(["weather_drsi1"], once=True) == {"weather_drsi1": 1}
        path = next((raw / "_polls").glob(f"*/weather_drsi1_{p.now():%H%M%S}.parquet"))
        return pd.read_parquet(path)["quality_flag"].iloc[0]

    flags = {h: poll(h, 0) for h in range(0, 181, 12)}                     # a new process each time
    assert [h for h, f in flags.items() if f == "invalid"] == [168, 180]
    (raw / "_polls" / "state.json").unlink()                               # the state is lost: read from the tables
    assert poll(192, 0) == "invalid" and poll(204, 50) is None and poll(216, 0) is None
