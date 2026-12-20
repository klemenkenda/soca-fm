"""The lake (plan 07): build, rebuild rule, delta, the one read function, the training export."""

import datetime as dt
import json
import os

import pandas as pd
import pytest

duckdb = pytest.importorskip("duckdb")
pa = pytest.importorskip("pyarrow")
import pyarrow.parquet as pq  # noqa: E402

from soca_fm import config  # noqa: E402
from soca_fm.store import flags, lake  # noqa: E402

UTC = dt.timezone.utc
T0 = dt.datetime(2020, 1, 1, tzinfo=UTC)
HOUR = dt.timedelta(hours=1)


@pytest.fixture
def data(tmp_path, monkeypatch):
    """An empty data directory of its own; readers forget everything between tests."""
    monkeypatch.setenv("SOCA_FM_DATA_DIR", str(tmp_path))
    for name in ("SOCA_FM_LAKE_DIR", "SOCA_FM_LAKE_TEMP"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("SOCA_FM_LAKE_MEMORY", "1GB")
    monkeypatch.setattr(lake, "DELTA_TTL_S", 0.0)
    config.reload()
    lake.close()
    try:
        yield tmp_path
    finally:
        lake.close()
        monkeypatch.undo()
        config.reload()


_clock = [1_700_000_000]


def bronze(data, source, name, rows, *, flag=False, unit="us", value_type=None, extra=None):
    """Write raw/<source>/<name>: rows of (key, time, value[, flag text]). Each file is newer than the last."""
    cols = {
        "series_id": pa.array([r[0] for r in rows], pa.large_string()),
        "timestamp": pa.array([r[1] for r in rows], pa.timestamp(unit, tz="UTC")),
        "value": pa.array([r[2] for r in rows], value_type or pa.float64()),
    }
    if flag == "null":
        cols["quality_flag"] = pa.nulls(len(rows))
    elif flag:
        cols["quality_flag"] = pa.array([r[3] if len(r) > 3 else None for r in rows], pa.string())
    cols.update(extra or {})
    path = data / "raw" / source / name
    path.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.table(cols), path)
    _clock[0] += 10
    os.utime(path, (_clock[0], _clock[0]))
    return path


def hourly(key, n, start=T0, value=lambda i: float(i)):
    return [(key, start + i * HOUR, value(i)) for i in range(n)]


def resolver(ids):
    return lambda keys: {k: ids[k] for k in keys if k in ids}


def rows_of(source, keys, start=None, end=None):
    """What ``select`` gives, as tuples sorted by (series, time)."""
    found = lake.select(source, keys, start, end)
    if found is None:
        return []
    cur = lake.cursor()
    try:
        return sorted(cur.execute(*found).fetchall())
    finally:
        cur.close()


IDS = {"eobs:A:tg": 11, "eobs:B:tg": 12, "eobs:C:tg": 40}
KEYS = {v: k for k, v in IDS.items()}


# ------------------------------------------------------------------ build
def test_build_sorts_dedupes_and_types(data):
    bronze(data, "eobs", "old.parquet", hourly("eobs:B:tg", 5) + hourly("eobs:A:tg", 3) + hourly("eobs:Z:other", 4))
    bronze(
        data,
        "eobs",
        "new.parquet",
        [
            ("eobs:B:tg", T0 + 1 * HOUR, 100.0),  # the newer file wins over old.parquet
            ("eobs:B:tg", T0 + 9 * HOUR, 1.0),
            ("eobs:B:tg", T0 + 9 * HOUR, 2.0),  # inside a file the last row wins
            ("eobs:C:tg", None, 5.0),  # no time: dropped
            ("eobs:C:tg", T0, None),  # no value and no flag: dropped
            ("eobs:C:tg", T0 + HOUR, 7.0),
        ],
        unit="ns",
    )
    bronze(data, "eobs", "ints.parquet", [("eobs:C:tg", T0 + 2 * HOUR, 3)], flag="null", value_type=pa.int64())
    bronze(
        data,
        "eobs",
        "wide.parquet",
        [("eobs:A:tg", T0, 1.0)],
        extra={"issue_time": pa.array([T0], pa.timestamp("us", tz="UTC"))},
    )
    (data / "raw" / "eobs" / "notes.parquet").write_bytes(b"not parquet at all")
    (data / "raw" / "eobs" / "files").mkdir()
    bronze(data, "eobs/files", "grid.parquet", hourly("eobs:A:tg", 50))  # raw payloads are not listed

    man = lake.build("eobs", resolve=resolver(IDS))

    version = lake.current("eobs")
    assert version.name == man["version"] and json.loads((data / "lake" / "eobs" / "current.json").read_text()) == {
        "version": man["version"]
    }
    assert sorted(man["files"]) == ["ints.parquet", "new.parquet", "old.parquet"]
    assert len(man["files"]["old.parquet"]["sha256"]) == 64
    assert (
        "issue_time" in man["skipped"]["wide.parquet"]["why"] and "unreadable" in man["skipped"]["notes.parquet"]["why"]
    )
    assert man["rows"] == 11 and man["series"] == 3 and man["rows_read"] == 19
    t = pq.read_table(version.parts()[0])
    assert t.schema.names == ["series_id", "ts", "value", "flag"]
    assert [str(f.type) for f in t.schema] == ["int32", "timestamp[us, tz=UTC]", "double", "int16"]
    got = [(r["series_id"], r["ts"], r["value"]) for r in t.to_pylist()]
    assert got == sorted(got), "sorted by (series_id, ts)"
    assert got == (
        [(11, T0 + i * HOUR, float(i)) for i in range(3)]
        + [(12, T0, 0.0), (12, T0 + HOUR, 100.0)]
        + [(12, T0 + i * HOUR, float(i)) for i in (2, 3, 4)]
        + [(12, T0 + 9 * HOUR, 2.0), (40, T0 + HOUR, 7.0), (40, T0 + 2 * HOUR, 3.0)]
    )
    assert version.keys() == {k: v for k, v in IDS.items()}
    assert lake.verify("eobs")["equal"] and lake.verify("eobs")["bronze_rows"] == 11
    assert not list((data / "_cache" / "duckdb").glob("*")), "the scratch space is cleaned"
    assert sorted(p.name for p in (data / "raw" / "eobs").glob("*.parquet")) == [
        "ints.parquet",
        "new.parquet",
        "notes.parquet",
        "old.parquet",
        "wide.parquet",
    ]


def test_flags_are_kept_as_ids_and_rows_without_value_only_with_a_flag(data):
    bronze(
        data,
        "eurostat",
        "t.parquet",
        [
            ("k", T0, 1.0, None),
            ("k", T0 + HOUR, 2.0, "p"),
            ("k", T0 + 2 * HOUR, 3.0, " Invalid "),
            ("k", T0 + 3 * HOUR, None, "b"),  # no value, but the provider says why: the row stays
            ("k", T0 + 4 * HOUR, None, ""),
            ("k", T0 + 5 * HOUR, 6.0, "0.73"),
        ],
        flag=True,
    )
    lake.build("eurostat", resolve=resolver({"k": 5}))
    got = [(ts, value, flag) for _, ts, value, flag in rows_of("eurostat", {5: "k"})]
    assert got == [
        (T0, 1.0, 0),
        (T0 + HOUR, 2.0, 1),
        (T0 + 2 * HOUR, 3.0, 4),
        (T0 + 3 * HOUR, None, 9),
        (T0 + 5 * HOUR, 6.0, 9),
    ]
    assert flags.flag_of("eurostat", " P ") == (1, True) and flags.flag_of("eurostat", "0.73") == (9, False)


def test_parts_hold_ranges_of_series_and_a_read_opens_only_its_part(data, monkeypatch):
    monkeypatch.setattr(lake, "PART_ROWS", 250)
    ids = {f"s{i}": 100 + i for i in range(10)}
    for key in ids:
        bronze(data, "cmems", f"{key}.parquet", hourly(key, 100))
    man = lake.build("cmems", resolve=resolver(ids))
    assert [(p["series_min"], p["series_max"], p["rows"]) for p in man["parts"]] == [
        (100, 102, 300),
        (103, 105, 300),
        (106, 108, 300),
        (109, 109, 100),
    ]
    version = lake.current("cmems")
    seen = set()
    for path in version.parts():
        here = set(pq.read_table(path, columns=["series_id"]).column(0).to_pylist())
        assert not here & seen, "a series is in one part"
        seen |= here
    assert [p.name for p in version.parts([104])] == ["part-0001.parquet"]
    sql, _ = lake.select("cmems", {104: "s4"}, T0 + 10 * HOUR, T0 + 12 * HOUR)
    assert "part-0001" in sql and "part-0000" not in sql
    assert [r[1:3] for r in rows_of("cmems", {104: "s4"}, T0 + 10 * HOUR, T0 + 12 * HOUR)] == [
        (T0 + i * HOUR, float(i)) for i in (10, 11, 12)
    ]
    many = {104: "s4", 109: "s9"} | {5000 + i: f"none{i}" for i in range(1500)}  # more ids than a statement lists
    assert len(rows_of("cmems", many, T0 + 10 * HOUR, T0 + 12 * HOUR)) == 6
    assert lake.views() == ["lake_cmems"] and lake.cursor().execute(
        "SELECT count(*), count(DISTINCT series_id) FROM lake_cmems"
    ).fetchone() == (1000, 10)


def test_ranges():
    assert lake._ranges([(1, 5), (2, 5), (3, 5), (7, 1)], 10) == [(1, 2), (3, 7)]
    assert lake._ranges([(1, 50)], 10) == [(1, 1)] and lake._ranges([], 10) == []


# ------------------------------------------------------------------ rebuild rule, delta, versions
def test_new_files_are_read_on_top_and_rebuilt_only_when_it_is_worth_it(data):
    assert lake.build_reason("eobs") is None and lake.build("eobs", resolve=resolver(IDS)) is None  # no files at all
    first = bronze(data, "eobs", "a.parquet", hourly("eobs:A:tg", 2000))
    assert lake.build_reason("eobs") == "never built"
    assert [r[1:3] for r in rows_of("eobs", KEYS, T0, T0 + HOUR)] == [(T0, 0.0), (T0 + HOUR, 1.0)], (
        "read from bronze before the first build"
    )
    man = lake.build("eobs", resolve=resolver(IDS))
    assert lake.build_reason("eobs") is None and lake.delta("eobs", lake.current("eobs")) == []

    os.utime(first, (2e9, 2e9))  # touched, same bytes
    assert lake.build_reason("eobs") is None

    bronze(
        data,
        "eobs",
        "b.parquet",
        [("eobs:A:tg", T0 + HOUR, -1.0), ("eobs:B:tg", T0, 5.0), ("eobs:A:tg", T0 + 5000 * HOUR, 9.0)],
    )
    os.utime(first, (1.6e9, 1.6e9))  # ... and b is the newer file again
    assert lake.build_reason("eobs") is None, "a small new file waits"
    assert [b.name for b, _ in lake.delta("eobs", lake.current("eobs"))] == [
        "a.parquet",
        "b.parquet",
    ]  # a: by its time only
    got = rows_of("eobs", KEYS, T0, T0 + 2 * HOUR)
    assert [r[:3] for r in got] == [(11, T0, 0.0), (11, T0 + HOUR, -1.0), (11, T0 + 2 * HOUR, 2.0), (12, T0, 5.0)], (
        "the delta wins"
    )
    assert len(rows_of("eobs", {11: "eobs:A:tg"})) == 2001
    built = dt.datetime.fromisoformat(man["built_at"]).timestamp()
    assert "older than 7 days" in lake.build_reason("eobs", now=built + 8 * 86400)

    bronze(data, "eobs", "c.parquet", hourly("eobs:C:tg", 3000))
    assert "of the bytes changed" in lake.build_reason("eobs")
    again = lake.build("eobs", resolve=resolver(IDS))
    assert again["version"] != man["version"] and again["rows"] == 2001 + 1 + 3000
    assert lake.delta("eobs", lake.current("eobs")) == [] and lake.build_reason("eobs") is None
    assert [r[:3] for r in rows_of("eobs", KEYS, T0, T0 + HOUR)] == [
        (11, T0, 0.0),
        (11, T0 + HOUR, -1.0),
        (12, T0, 5.0),
        (40, T0, 0.0),
        (40, T0 + HOUR, 1.0),
    ]

    (data / "raw" / "eobs" / "c.parquet").unlink()
    assert "of the bytes changed" in lake.build_reason("eobs"), "a file that is gone counts as changed"


def test_old_versions_go_after_the_grace_time_and_one_build_runs_at_a_time(data, monkeypatch):
    bronze(data, "gee", "a.parquet", hourly("g", 10))
    one = lake.build("gee", resolve=resolver({"g": 1}))["version"]
    two = lake.build("gee", resolve=resolver({"g": 1}))["version"]
    home = data / "lake" / "gee"
    assert {one, two} <= {p.name for p in home.iterdir()}, "a reader may still hold the old version"
    monkeypatch.setattr(lake, "GRACE_S", -1.0)
    three = lake.build("gee", resolve=resolver({"g": 1}))["version"]
    assert sorted(p.name for p in home.iterdir()) == ["current.json", three]

    (home / ".building").write_text(f"pid {os.getpid()}")
    with pytest.raises(RuntimeError, match="is running"):
        lake.build("gee", resolve=resolver({"g": 1}))
    assert lake.current("gee").name == three
    (home / ".building").write_text("pid 999999999")  # a build that died: its lock does not block the next
    assert lake.build("gee", resolve=resolver({"g": 1}))["rows"] == 10 and not (home / ".building").exists()
    assert [r["source"] for r in lake.status() if r.get("version")] == ["gee"]


def test_the_command_line(data, capsys):
    bronze(data, "modis_ornl", "a.parquet", hourly("m", 10))
    lake.build("modis_ornl", resolve=resolver({"m": 3}))
    assert lake.main(["verify", "--source", "modis_ornl"]) == 0 and lake.main(["status"]) == 0
    out = capsys.readouterr().out
    assert "modis_ornl" in out and "True" in out and "never built" not in out.split("modis_ornl")[2].splitlines()[0]
    with pytest.raises(ValueError):
        lake.bronze_files("../etc")


# ------------------------------------------------------------------ the read function
def test_resolution_choice():
    from soca_fm.store.read import choose_resolution

    year = (T0, T0 + dt.timedelta(days=365))
    assert choose_resolution(T0, T0 + dt.timedelta(hours=30), 2000) is None  # 1800 minutes
    assert choose_resolution(T0, T0 + dt.timedelta(days=30), 2000) == "1h"
    assert choose_resolution(*year, 2000) == "1d"
    assert choose_resolution(*year, 2000, dt.timedelta(minutes=30)) == "1d"
    assert choose_resolution(*year, 10000, dt.timedelta(minutes=30)) == "1h"
    assert choose_resolution(*year, 2000, dt.timedelta(days=1)) is None, "daily values need no buckets"
    assert choose_resolution(T0, T0 + dt.timedelta(days=3650), 2000, dt.timedelta(hours=1)) == "1d"
    assert choose_resolution(T0, T0 + dt.timedelta(days=36500), 2000, dt.timedelta(days=1)) is None  # nothing coarser
    assert choose_resolution(T0, T0 + dt.timedelta(days=36500), 2000) == "1d"  # the coarsest when nothing fits
    with pytest.raises(ValueError):
        choose_resolution(T0, None, 10)


def _source(db, name):
    return db.execute(
        "INSERT INTO source (name, title, domain) VALUES (%s, %s, 'meteo') RETURNING source_id", [name, name]
    ).fetchone()[0]


def _series(db, source_id, key, backend, period="1 hour"):
    return db.execute(
        "INSERT INTO series (key, source_id, backend, period, unit, kind) VALUES (%s, %s, %s, %s::interval, 'Cel', 'measured') RETURNING series_id",
        [key, source_id, backend, period],
    ).fetchone()[0]


def _sample():
    """Ten days of 10-minute values, exact in binary, with gaps, a masked value and an empty one."""
    rows = []
    for i in range(10 * 144):
        ts = T0 + dt.timedelta(minutes=10 * i + 3)
        if i % 37 == 5:
            continue
        flag = "invalid" if i % 101 == 7 else ("provisional" if i % 13 == 0 else None)
        value = None if i % 211 == 9 and flag else (i % 50) * 0.25 - 3
        rows.append((ts, value, flag))
    return rows


def test_read_series_is_the_same_from_the_database_and_from_the_lake(data, db, db_schema, monkeypatch):
    from soca_fm.registry import entities
    from soca_fm.store import db as store_db
    import functools

    from soca_fm.auth import Access
    from soca_fm.store import read

    read_series = functools.partial(read.read_series, access=Access.system())
    resolution_for = functools.partial(read.resolution_for, access=Access.system())

    sample = _sample()
    in_db = _series(db, _source(db, "arso_meteo"), "arso:1:t", "db")
    lake_source = _source(db, "eobs")
    in_lake = _series(db, lake_source, "eobs:A:tg", "lake")
    store_db.copy_rows(
        db,
        "obs",
        ["series_id", "ts", "value", "flag"],
        [(in_db, ts, v, flags.flag_of("arso_meteo", f)[0]) for ts, v, f in sample],
    )
    bronze(data, "eobs", "a.parquet", [("eobs:A:tg", ts, v, f) for ts, v, f in sample], flag=True)
    bronze(data, "eobs", "b.parquet", [("eobs:NEW:tg", T0, 1.5, None)], flag=True)  # a key nobody described
    entities.sync_types(db)  # the registry's own tables are there before the first build (the job ``registry``)
    man = lake.build("eobs", conn=db)

    assert man["series"] == 2 and man["rows"] == len(sample) + 1
    new_id, backend, review = db.execute(
        "SELECT series_id, backend, needs_review FROM series WHERE key = 'eobs:NEW:tg'"
    ).fetchone()
    assert backend == "lake" and review, "registered from the data, for a person to look at"
    assert db.execute("SELECT first_ts, last_ts, n_obs FROM series WHERE series_id = %s", [in_lake]).fetchone() == (
        sample[0][0],
        sample[-1][0],
        len(sample),
    )
    assert db.execute("SELECT n_obs FROM series WHERE series_id = %s", [in_db]).fetchone() == (None,), (
        "db series are the loader's"
    )
    assert lake.build_reason("eobs", conn=db, registry=True) is None

    span = (T0 + dt.timedelta(days=2, hours=5, minutes=20), T0 + dt.timedelta(days=6, minutes=1))
    cases = [dict(), dict(start=span[0], end=span[1]), dict(start=span[0]), dict(end="2020-01-03 12:00")]
    for case in list(cases):
        cases += [
            dict(case, resolution="1h"),
            dict(case, resolution="1d"),
            dict(case, mask_flags=False),
            dict(case, resolution="1h", mask_flags=False),
        ]
    for case in cases:
        a = read_series([in_db], conn=db, **case)
        b = read_series([in_lake], conn=db, **case)
        assert len(a) >= 3 and a.series_id.eq(in_db).all() and b.series_id.eq(in_lake).all()
        pd.testing.assert_frame_equal(
            a.drop(columns="series_id"), b.drop(columns="series_id"), check_exact=True, obj=str(case)
        )
        assert list(a.columns) == (
            ["series_id", "ts", "value", "min", "max", "n"] if "resolution" in case else ["series_id", "ts", "value"]
        )
        assert (
            str(a.ts.dtype) == "datetime64[us, UTC]"
            and str(a.value.dtype) == "float64"
            and a.ts.is_monotonic_increasing
        )

    raw = read_series(
        [in_db, in_lake, new_id, 10**9], conn=db
    )  # both backends in one call; an unknown id gives nothing
    assert raw.series_id.value_counts().to_dict() == {in_db: len(sample), in_lake: len(sample), new_id: 1}
    assert raw.equals(raw.sort_values(["series_id", "ts"], ignore_index=True))
    masked = sum(1 for _, v, f in sample if f == "invalid" or v is None)
    assert raw[raw.series_id == in_lake].value.isna().sum() == masked
    assert read_series([in_lake], conn=db, mask_flags=False).value.isna().sum() == sum(
        1 for _, v, _ in sample if v is None
    )
    day = read_series([in_lake], T0, T0, resolution="1d", conn=db)
    whole = [v for ts, v, f in sample if ts < T0 + dt.timedelta(days=1) and f != "invalid"]
    assert day.ts.tolist() == [pd.Timestamp(T0)] and day.n[0] == len(whole), "a bucket is whole, whatever the bounds"
    assert day["max"][0] == max(v for v in whole if v is not None)
    assert read_series([], conn=db).empty and list(read_series([10**9], resolution="1h", conn=db).columns)[-1] == "n"
    with pytest.raises(ValueError):
        read_series([in_db], resolution="5min", conn=db)

    # the delta: a newer file corrects a value; the reader sees it without a rebuild
    bronze(data, "eobs", "c.parquet", [("eobs:A:tg", sample[0][0], 42.0, None)], flag=True)
    assert read_series([in_lake], conn=db).value[0] == 42.0

    assert resolution_for([in_db], T0, T0 + dt.timedelta(days=30), 1000, conn=db) is None  # hourly, says the registry
    assert resolution_for([in_db, in_lake], T0, T0 + dt.timedelta(days=30), 500, conn=db) == "1d"
    db.execute("UPDATE series SET period = NULL WHERE series_id = %s", [in_lake])  # irregular: n_obs tells the spacing
    assert resolution_for([in_lake], T0, T0 + dt.timedelta(days=30), 1000, conn=db) == "1h"

    # the job, from the command line
    monkeypatch.setenv(
        "SOCA_FM_DATABASE_URL", db_schema.url + "?options=-csearch_path%3D" + db_schema.name + "%2Cpublic"
    )
    config.reload()
    db.commit()
    try:
        assert lake.main(["build", "--if-needed", "--source", "eobs"]) == 0
        assert lake.current("eobs").name == man["version"], "one small new file: read on top, not rebuilt"
        assert lake.main(["build", "--force", "--source", "eobs"]) == 0
        forced = lake.current("eobs")
        assert (
            forced.name != man["version"]
            and forced.manifest["rows"] == man["rows"]
            and "c.parquet" in forced.manifest["files"]
        )
        assert read_series([in_lake], conn=db).value[0] == 42.0
    finally:
        store_db.close()

    # a registry that was made anew gives other ids: the lake must not go on answering with the old ones
    db.execute("UPDATE series SET key = key || ':renamed' WHERE series_id = %s", [new_id])
    assert "other ids" in lake.build_reason("eobs", conn=db, registry=True)


def test_buckets_from_the_continuous_aggregates_equal_buckets_from_obs(db):
    """With masking the buckets of a ``db`` series come from obs_1h and obs_1d (plan 06), without it from obs."""
    from soca_fm.store import db as store_db
    import functools

    from soca_fm.auth import Access
    from soca_fm.store import read

    read_series = functools.partial(read.read_series, access=Access.system())

    sid = _series(db, _source(db, "arso_meteo"), "arso:1:t", "db")
    rows = [(sid, T0 + dt.timedelta(minutes=10 * i), (i % 7) * 0.5, 1 if i % 5 == 0 else 0) for i in range(600)]
    store_db.copy_rows(db, "obs", ["series_id", "ts", "value", "flag"], rows)  # nothing here masks
    for resolution in ("1h", "1d"):
        got = read_series([sid], T0 + 3 * HOUR, T0 + 50 * HOUR, resolution=resolution, conn=db)
        assert len(got) == (48 if resolution == "1h" else 3) and got.n.sum() == (288 if resolution == "1h" else 432)
        pd.testing.assert_frame_equal(
            got, read_series([sid], T0 + 3 * HOUR, T0 + 50 * HOUR, resolution=resolution, mask_flags=False, conn=db)
        )


def test_read_series_gives_the_latest_forecast_run_or_the_named_one(db):
    import functools

    from soca_fm.auth import Access
    from soca_fm.store import read

    read_series = functools.partial(read.read_series, access=Access.system())

    sid = _series(db, _source(db, "ecmwf_opendata"), "ecmwf:46.00_14.50:2t", "forecast")
    other = _series(db, db.execute("SELECT source_id FROM source").fetchone()[0], "ecmwf:46.00_14.50:tp", "forecast")
    model = db.execute(
        "INSERT INTO model (name, version, kind) VALUES ('ifs', '0p25', 'nwp') RETURNING model_id"
    ).fetchone()[0]
    runs = [
        db.execute(
            "INSERT INTO forecast_run (model_id, issue_time) VALUES (%s, %s) RETURNING run_id",
            [model, T0 + i * 12 * HOUR],
        ).fetchone()[0]
        for i in range(3)
    ]
    for n, run in enumerate(runs[:2]):  # the third run has no value of ``sid``
        for h in range(6):
            db.execute(
                "INSERT INTO forecast_value VALUES (%s, %s, %s, -1, %s)",
                [run, sid, T0 + (n * 12 + h * 3) * HOUR, 10.0 * n + h],
            )
    db.execute(
        "INSERT INTO forecast_value VALUES (%s, %s, %s, 500, 7.0), (%s, %s, %s, 900, 9.0)",
        [runs[2], other, T0, runs[2], other, T0],
    )
    latest = read_series([sid, other], conn=db)
    assert latest[latest.series_id == sid].value.tolist() == [10.0, 11.0, 12.0, 13.0, 14.0, 15.0]
    assert latest[latest.series_id == other].value.tolist() == [7.0], "the median stands for a run of quantiles"
    assert read_series([sid], run_id=runs[0], conn=db).value.tolist() == [0.0, 1.0, 2.0, 3.0, 4.0, 5.0]
    assert read_series([sid], T0 + 12 * HOUR, T0 + 15 * HOUR, conn=db).ts.tolist() == [
        pd.Timestamp(T0 + 12 * HOUR),
        pd.Timestamp(T0 + 15 * HOUR),
    ]
    daily = read_series([sid], resolution="1d", conn=db)
    assert daily.n.tolist() == [4, 2] and daily.value.tolist() == [11.5, 14.5]


# ------------------------------------------------------------------ the training export
def test_export_writes_both_backends_with_the_registry_columns(data, db, tmp_path_factory):
    from soca_fm.store import db as store_db, export

    quantity = db.execute(
        "INSERT INTO quantity (code, name_en, unit) VALUES ('air_temperature', 'Air temperature', 'Cel') RETURNING quantity_id"
    ).fetchone()[0]
    db.execute(
        "INSERT INTO entity_type (code, name_en, geom_kind) VALUES ('station', 'Station', 'point') ON CONFLICT DO NOTHING"
    )
    entity = db.execute(
        "INSERT INTO entity (type, name, geom) VALUES ('station', 'Bovec', public.ST_SetSRID(public.ST_MakePoint(13.55, 46.33), 4326)) RETURNING entity_id"
    ).fetchone()[0]
    in_db = _series(db, _source(db, "arso_meteo"), "arso:1:t", "db")
    in_lake = _series(db, _source(db, "eobs"), "eobs:A:tg", "lake", period="1 day")
    skipped = _series(
        db, db.execute("SELECT source_id FROM source WHERE name = 'eobs'").fetchone()[0], "eobs:A:rr", "lake"
    )
    db.execute(
        "UPDATE series SET quantity_id = %s, entity_id = %s WHERE series_id IN (%s, %s)",
        [quantity, entity, in_db, in_lake],
    )
    store_db.copy_rows(
        db,
        "obs",
        ["series_id", "ts", "value", "flag"],
        [(in_db, T0 + i * HOUR, float(i), 4 if i == 2 else 0) for i in range(48)],
    )
    bronze(data, "eobs", "a.parquet", hourly("eobs:A:tg", 48) + hourly("eobs:A:rr", 48))
    lake.build("eobs", conn=db)

    out = tmp_path_factory.mktemp("export")
    report = export.export(out, quantities=["air_temperature"], start=T0 + HOUR, end=T0 + 24 * HOUR, conn=db)

    assert report["rows"] == {"arso_meteo": 24, "eobs": 24} and report["series"] == 2 and skipped
    assert json.loads((out / "export.json").read_text())["quantities"] == ["air_temperature"]
    series = pd.read_parquet(out / "series.parquet")
    assert series.series_id.tolist() == ["arso:1:t", "eobs:A:tg"] and series.series_no.tolist() == [in_db, in_lake]
    assert series.period_s.tolist() == [3600.0, 86400.0] and series.backend.tolist() == ["db", "lake"]
    frames = {name: pq.read_table(out / "data" / f"{name}.parquet") for name in ("arso_meteo", "eobs")}
    assert frames["arso_meteo"].schema.names == frames["eobs"].schema.names == export.SCHEMA.names
    for name, key in (("arso_meteo", "arso:1:t"), ("eobs", "eobs:A:tg")):
        df = frames[name].to_pandas()
        assert df.series_id.unique().tolist() == [key] and df.timestamp.tolist() == [
            pd.Timestamp(T0 + i * HOUR) for i in range(1, 25)
        ]
        assert df.quantity.unique().tolist() == ["air_temperature"] and df.unit.unique().tolist() == ["Cel"]
        assert df.entity_id.unique().tolist() == [entity] and df.kind.unique().tolist() == ["measured"]
        assert df.lat.round(2).unique().tolist() == [46.33] and df.lon.round(2).unique().tolist() == [13.55]
        assert str(frames[name].schema.field("timestamp").type) == "timestamp[us, tz=UTC]"
    assert frames["arso_meteo"].to_pandas().value.isna().tolist() == [False, True] + [False] * 22, (
        "the masking flag hides the value"
    )
    assert frames["eobs"].to_pandas().value.tolist() == [float(i) for i in range(1, 25)]
    with pytest.raises(ValueError):
        export.export(out, conn=db)
    by_source = export.export(out, sources=["eobs"], mask_flags=False, conn=db)
    assert by_source["rows"] == {"eobs": 96} and by_source["series"] == 2
