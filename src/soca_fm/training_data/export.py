"""Writes the data set for training: exactly the series the dashboard lists (D-207).

    python -m soca_fm.training_data export --out DIR [--split b] [--min-h YEARS] [--min-d YEARS] [--domain air] [--inside]
                                          [--satellite | --origin satellite]

    DIR/data/<field>_<step>.parquet   key, time, value. ``time`` is the END of the hour, day or week, UTC: the value is known then
                                      at the earliest. A gap has no row; nothing is filled in
    DIR/series.parquet                one row per series: names, unit, place, licence, group, stretches, share, and what
                                      does not change (position, height)
    DIR/beside.parquet                target, beside (a key, or calendar | tp | 2t | wind), known (past | ahead), why, km
    DIR/calendar.parquet              a row per local day: weekday, holidays, school holidays (from 2019), summer time
    DIR/weather_issued.parquet        ECMWF's forecasts as issued at the grid points of the targets: point, issue_time,
                                      valid_time, variable, value. A run is public about 8 hours after its issue_time
    DIR/weather_points.parquet        target, issued_from, issued_to, point: the grid changed in February 2024
    DIR/split.json, README.md         the borders in time; the data card
    DIR/manifest.json                 rows, bytes and SHA-256 of every file

Without ``--inside`` only series whose licence lets them be passed on, and nothing else beside them either. With it the
set must stay here, and so must weights that saw it. ``--no-weather`` leaves the forecasts out. Series from satellites are
added only with ``--satellite``, and alone with ``--origin satellite``; ``origin`` in series.parquet tells them from those measured on the ground (D-219).
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import logging
import shutil
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import psycopg
import pyarrow as pa
import pyarrow.parquet as pq

from soca_fm.auth import Access
from soca_fm.store import db, stale

from . import count, view
from .context import WEATHER_FROM
from .judge import judge
from .sets import LEFT, SATELLITE, config

log = logging.getLogger("soca_fm.training_data.export")
Conn = psycopg.Connection[Any]
SCHEMA = pa.schema([("key", pa.string()), ("time", pa.timestamp("s", tz="UTC")), ("value", pa.float32())])
VARIABLES = {"tp": ["tp"], "2t": ["2t"], "wind": ["10u", "10v"]}
RUNS = 40  # of the weather forecast in one query
FREE = 50e9  # bytes that must stay free on the disk


class DiskFull(Exception):
    """Less than ``FREE`` would stay free."""


def room(path: Path) -> None:
    if (free := shutil.disk_usage(path).free) < FREE:
        raise DiskFull(f"only {free / 1e9:.0f} GB are free")


def ends(row: count.Row, first: int, n: int, period_end: bool) -> Any:
    """The end of each step. A mean of an hour that is labelled by its end already names it."""
    if row.s.step == "1w":
        return (count.first_day("1w", first + np.arange(n, dtype="int64")) + 7) * 86400
    seconds = view.SECONDS[row.s.step]
    shift = 0 if period_end else 1
    return (first + shift + np.arange(n, dtype="int64")) * seconds


def values(row: count.Row, stretches: Sequence[tuple[dt.date, dt.date]], first: int, y: Any) -> Any:
    """The values as they are judged now, inside the stretches that are listed."""
    if not len(y):
        return y
    cfg = config()
    found = judge(y, cfg["steps"][row.s.step], zero_is_normal=row.s.quantity in cfg["zero_is_normal"])
    day = count.first_day(row.s.step, first + np.arange(len(y)))
    inside = np.zeros(len(y), dtype=bool)
    for a, b in stretches:
        inside |= (day >= (a - count.EPOCH).days) & (day <= (b - count.EPOCH).days)
    return np.where(inside & found.known, y, np.nan)


def _data(conn: Conn, rows: list[count.Row], listed: dict[int, view.Row], labels: set[int], path: Path) -> int:
    n = 0
    step = rows[0].s.step
    held = [r for r in rows if r.backend != "lake"]
    with pq.ParquetWriter(path, SCHEMA, compression="zstd") as writer:
        for source in (count._of_db(conn, held, step), count._of_lake([r for r in rows if r.backend == "lake"])):
            for r, first, y in source:
                room(path.parent)
                y = values(r, listed[r.s.id].s.stretches, first, y)
                ok = np.isfinite(y)
                if not ok.any():
                    continue
                time = ends(r, first, len(y), r.s.id in labels)[ok]
                key = pa.DictionaryArray.from_arrays(np.zeros(len(time), dtype="int32"), pa.array([r.key])).cast(
                    pa.string()
                )
                columns = [key, pa.array(time).cast(pa.timestamp("s", tz="UTC")), pa.array(y[ok].astype("float32"))]
                writer.write_table(pa.Table.from_arrays(columns, schema=SCHEMA))
                n += len(time)
    return n


def _series(conn: Conn, taken: list[tuple[view.Row, str]], choice: view.Choice, j: view.Judged) -> pd.DataFrame:
    where = {i: x for i, *x in conn.execute(
        "SELECT entity_id, ST_Y(ST_Centroid(geom)), ST_X(ST_Centroid(geom)), elevation_m, type FROM entity WHERE entity_id = ANY(%s)",
        [sorted({r.s.entity for r, _ in taken if r.s.entity is not None})]).fetchall()}  # fmt: skip
    credit = dict(conn.execute("SELECT source_id, coalesce(attribution, title, name) FROM source").fetchall())
    out = []
    for r, state in taken:
        row = view.as_row(r, state, None, j, Access.system(), choice, "en")
        lat, lon, height, kind = where.get(r.s.entity, (None, None, None, None))
        out.append({
            "key": r.key, "name": row["name"], "name_sl": r.name("sl"), "place": r.place, "place_type": kind, "lat": lat, "lon": lon,
            "elevation_m": height, "quantity": r.s.quantity, "variable": r.s.variable, "statistic": r.s.statistic, "unit": r.unit,
            "step_s": row["step_s"], "domain": r.domain, "source": r.s.source, "origin": r.s.origin, "licence": row["licence"],
            "attribution": credit.get(r.source_id), "state": state, "values": r.s.values, "share": row["share"],
            "usable_years": row["usable_years"], "stretches": json.dumps([[str(a), str(b)] for a, b in r.s.stretches]),
            **{f"{k}_years": v for k, v in row["parts"].items()},
        })  # fmt: skip
    return pd.DataFrame(out)


def _calendar(conn: Conn) -> pd.DataFrame:
    frame = pd.DataFrame(
        conn.execute(
            """SELECT o.ts::date, split_part(r.key, ':', 3), o.value FROM obs o JOIN series r USING (series_id) JOIN source s USING (source_id)
                WHERE s.name = 'calendar' AND r.key LIKE 'cal:si:%%' ORDER BY 1"""
        ).fetchall(),
        columns=["day", "what", "value"],
    )
    if frame.empty:
        return frame
    wide = frame.pivot(index="day", columns="what", values="value").reset_index()
    wide["weekday"] = pd.to_datetime(wide["day"]).dt.weekday
    wide.columns.name = None
    return wide


def _weather(conn: Conn, targets: pd.DataFrame, wanted: list[str], out: Path) -> dict[str, int]:
    """The runs as they were issued, at the nearest grid point of each grid. The sums of rain count from the start of the run."""
    points = pd.DataFrame(
        conn.execute(
            """SELECT r.series_id, split_part(r.key, ':', 2), r.variable FROM series r JOIN source s USING (source_id)
                WHERE s.name = 'ecmwf_opendata' AND r.variable = ANY(%s)""",
            [wanted],
        ).fetchall(),
        columns=["series_id", "point", "variable"],
    )
    runs = conn.execute(
        """SELECT r.run_id, r.issue_time, m.name FROM forecast_run r JOIN model m USING (model_id)
            WHERE m.name LIKE 'ecmwf%%' AND r.scenario_run_id IS NULL AND r.status = 'done' AND r.issue_time >= %s ORDER BY 2""",
        [WEATHER_FROM],
    ).fetchall()
    if points.empty or not runs or targets.empty:
        return {}
    schema = pa.schema([("point", pa.string()), ("issue_time", pa.timestamp("s", tz="UTC")),
                        ("valid_time", pa.timestamp("s", tz="UTC")), ("variable", pa.string()), ("value", pa.float32())])  # fmt: skip
    near, n = [], 0
    of = points.set_index("series_id")
    with pq.ParquetWriter(out / "weather_issued.parquet", schema, compression="zstd") as writer:
        for grid in sorted({m for _, _, m in runs}):
            mine = [(i, t) for i, t, m in runs if m == grid]
            ids = [i for (i,) in conn.execute("SELECT DISTINCT series_id FROM forecast_value WHERE run_id = ANY(%s)",
                                              [[mine[0][0], mine[-1][0]]]).fetchall() if i in of.index]  # fmt: skip
            here = sorted(set(of.loc[ids, "point"]))
            if not here:
                continue
            at = np.array([[float(x) for x in p.split("_")] for p in here])
            lat, lon = targets["lat"].to_numpy(float), targets["lon"].to_numpy(float)
            far = (at[:, 0] - lat[:, None]) ** 2 + ((at[:, 1] - lon[:, None]) * np.cos(np.radians(lat[:, None]))) ** 2
            best = [here[k] for k in far.argmin(axis=1)]
            near.append(
                pd.DataFrame(
                    {"target": targets["key"], "issued_from": mine[0][1], "issued_to": mine[-1][1], "point": best}
                )
            )
            some = [i for i in ids if of.at[i, "point"] in set(best)]
            for k in range(0, len(mine), RUNS):
                room(out)
                part = dict(mine[k : k + RUNS])
                got = pd.DataFrame(conn.execute(
                    "SELECT run_id, series_id, valid_ts, value FROM forecast_value WHERE run_id = ANY(%s) AND series_id = ANY(%s) "
                    "AND value IS NOT NULL ORDER BY 1, 2, 3", [list(part), some]).fetchall(),
                    columns=["run", "series_id", "valid_time", "value"])  # fmt: skip
                if got.empty:
                    continue
                frame = pd.DataFrame({"point": of["point"].reindex(got["series_id"]).to_numpy(), "issue_time": got["run"].map(part),
                                      "valid_time": got["valid_time"], "variable": of["variable"].reindex(got["series_id"]).to_numpy(),
                                      "value": got["value"].astype("float32")})  # fmt: skip
                writer.write_table(pa.Table.from_pandas(frame, preserve_index=False).cast(schema))
                n += len(frame)
    pd.concat(near).to_parquet(out / "weather_points.parquet", index=False)
    return {"weather_issued": n}


def export(conn: Conn, out: Path, choice: view.Choice, *, inside: bool = False, weather: bool = True) -> dict[str, Any]:
    """Write the set into the new or empty directory ``out`` and return its manifest. It is written beside it and gets its
    name at the end, so ``out`` is whole or not there."""
    final = Path(out)
    if final.exists() and any(final.iterdir()):
        raise FileExistsError(f"{final} is not empty")
    out = final.with_name(final.name + ".unfinished")
    (out / "data").mkdir(parents=True)  # refuses if another export is writing, or one was killed
    try:
        manifest = _write(conn, out, choice, inside=inside, weather=weather)
        if final.exists():
            final.rmdir()  # empty, see above
        out.rename(final)
    except BaseException:
        shutil.rmtree(out, ignore_errors=True)
        raise
    return manifest


def _write(conn: Conn, out: Path, choice: view.Choice, *, inside: bool, weather: bool) -> dict[str, Any]:
    room(out)
    system = Access.system()
    j = view.judged(conn)
    allowed = ("open", "inside") if inside else ("open",)
    taken = [
        (r, s)
        for r, s, _ in view.chosen(j, system, choice)
        if s != LEFT and r.s.licence in allowed and view.asked(r, choice)
    ]
    listed = {r.s.id: r for r, _ in taken}
    rows = {r.s.id: r for r in count.registry(conn, j.at) if r.s.id in listed}
    for i, r in rows.items():
        r.s.step = listed[i].s.step  # as it was judged
    labels = {i for (i,) in conn.execute(
        "SELECT series_id FROM series WHERE series_id = ANY(%s) AND time_label = 'period_end' AND period = '1 hour'",
        [list(listed)]).fetchall()}  # fmt: skip
    for domain, step in sorted({(r.domain, r.s.step) for r, _ in taken}):
        some = [rows[r.s.id] for r, _ in taken if (r.domain, r.s.step) == (domain, step) and r.s.id in rows]
        n = _data(conn, some, listed, labels, out / "data" / f"{domain}_{step}.parquet") if some else 0
        log.info("%s %s: %d series, %d values", domain, step, len(some), n)
    series = _series(conn, taken, choice, j)
    series.to_parquet(out / "series.parquet", index=False)
    beside: list[dict[str, Any]] = []
    for target, _ in taken:
        for b in target.beside:
            other = j.rows.get(b.series) if b.series is not None else None
            # what stands beside a target must be in the set itself; the day-ahead price is one of its series too
            if b.series is None or (other is not None and b.series in listed):
                beside.append(
                    {
                        "target": target.key,
                        "beside": other.key if other else b.code,
                        "known": b.known,
                        "why": b.why,
                        "km": b.km,
                    }
                )
    pd.DataFrame(beside, columns=["target", "beside", "known", "why", "km"]).to_parquet(
        out / "beside.parquet", index=False
    )
    _calendar(conn).to_parquet(out / "calendar.parquet", index=False)
    if weather:
        fields = sorted({b["beside"] for b in beside if b["why"] == "weather_issued"})
        asked = {b["target"] for b in beside if b["why"] == "weather_issued"}
        targets = series[series["key"].isin(asked) & series["lat"].notna()] if len(series) else series
        _weather(conn, targets, [v for f in fields for v in VARIABLES[f]], out)
    cfg = config()
    split = {k: str(v) for k, v in cfg["splits"][choice.split_id].items()}
    (out / "split.json").write_text(
        json.dumps({"id": choice.split_id, **split, "apart_days": cfg["apart"]}, indent=1), encoding="utf-8"
    )
    (out / "README.md").write_text(
        view.card_of(conn, taken, choice, j, "en", dt.datetime.now(dt.UTC).date()), encoding="utf-8", newline="\n"
    )
    files = {}
    for path in sorted(p for p in out.rglob("*") if p.is_file()):
        with path.open("rb") as f:
            digest = hashlib.file_digest(f, "sha256").hexdigest()
        files[path.relative_to(out).as_posix()] = {
            "bytes": path.stat().st_size, "sha256": digest,
            **({"rows": pq.read_metadata(path).num_rows} if path.suffix == ".parquet" else {}),
        }  # fmt: skip
    manifest = {"version": cfg["version"], "judged_at": j.at.isoformat(), "written_at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
                "stays_here": inside, "series": len(taken),
                "satellite": sum(r.s.origin == SATELLITE for r, _ in taken), "files": files}  # fmt: skip
    (out / "manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    return manifest


def main(argv: Sequence[str] | None = None) -> int:
    from soca_fm.jobs.common import low_priority

    ap = argparse.ArgumentParser(prog="python -m soca_fm.training_data export", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)  # fmt: skip
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--split", choices=sorted(config()["splits"]))
    ap.add_argument("--min-h", type=float)
    ap.add_argument("--min-d", type=float)
    ap.add_argument("--domain", choices=sorted(set(view.FAMILY.values())))
    ap.add_argument("--quantity")
    ap.add_argument(
        "--inside", action="store_true", help="also what may not leave: the set and weights that saw it stay here"
    )
    ap.add_argument("--min-w", type=float)
    ap.add_argument("--satellite", action="store_true", help="also the series measured from space")
    ap.add_argument("--origin", choices=view.ORIGINS, help="only the series of this origin")
    ap.add_argument("--no-weather", action="store_true")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    choice = view.Choice(split=a.split, min_h=a.min_h, min_d=a.min_d, domain=a.domain, quantity=a.quantity,
                         min_w=a.min_w, satellite=a.satellite, origin=a.origin)  # fmt: skip
    low_priority()
    if other := stale.others_running(count.OTHERS):
        log.error("nothing done: %s is running", other)
        return 1
    with db.connect() as conn, stale.brake(conn) as pulled:
        conn.execute("SET TRANSACTION READ ONLY")
        try:
            found = export(conn, a.out, choice, inside=a.inside, weather=not a.no_weather)
        except (psycopg.errors.QueryCanceled, DiskFull) as e:
            if isinstance(e, psycopg.errors.QueryCanceled) and not pulled.is_set():
                raise
            log.error("stopped, nothing is left behind: %s", e if isinstance(e, DiskFull) else "the API got slow")
            conn.rollback()
            return 1
    size = sum(f["bytes"] for f in found["files"].values())
    log.info("%d series, %.0f MB -> %s", found["series"], size / 1e6, a.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
