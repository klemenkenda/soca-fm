"""Training export: series of chosen quantities or sources as Parquet, with what the registry knows.

    python -m soca_fm.store.export --quantities air_temperature,discharge --start 2015-01-01 --end 2025-12-31 --out DIR
    python -m soca_fm.store.export --sources eobs,arso_meteo --out DIR [--kinds measured,model] [--access public]

    DIR/data/<source>.parquet   series_id (the key), timestamp (UTC), value, flag, and joined to every row:
                                quantity, unit, entity_id, lat, lon, kind, period_s
    DIR/series.parquet          one row per exported series: the same columns and series_no (the
                                registry's number), source, entity, statistic, time_label, backend, access_class
    DIR/export.json             what was asked, when, how many rows per source

This is the hand-over format to the training machines (plans 13 and 19): model code reads an
export, never ``data/raw``. It is the tidy schema of the raw files (D-003) with the registry's
columns; rows are sorted by (series_id, timestamp) per series. Series of the backends ``db`` and
``lake`` are written; forecasts as issued have their own shape and are not part of it.
Values with a masking flag are empty unless ``--no-mask``. ``period_s`` is the period in seconds
(a month counts 30 days); empty for irregular series. ``lat`` and ``lon`` are those of the entity
(the centre of a line or an area).
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pandas as pd
import psycopg
import pyarrow as pa
import pyarrow.parquet as pq

from . import db, read

log = logging.getLogger(__name__)

JOINED = ["quantity", "unit", "entity_id", "lat", "lon", "kind", "period_s"]
SCHEMA = pa.schema(
    [
        ("series_id", pa.string()),
        ("timestamp", pa.timestamp("us", tz="UTC")),
        ("value", pa.float64()),
        ("flag", pa.int16()),
        ("quantity", pa.string()),
        ("unit", pa.string()),
        ("entity_id", pa.int64()),
        ("lat", pa.float64()),
        ("lon", pa.float64()),
        ("kind", pa.string()),
        ("period_s", pa.float64()),
    ]
)
_SERIES = """
SELECT r.series_id AS series_no, r.key AS series_id, s.name AS source, q.code AS quantity, r.unit, r.entity_id,
       e.name AS entity, public.ST_Y(public.ST_Centroid(e.geom)) AS lat, public.ST_X(public.ST_Centroid(e.geom)) AS lon,
       r.kind, EXTRACT(epoch FROM r.period)::float8 AS period_s, r.statistic, r.time_label, r.backend, r.access_class
  FROM series r
  JOIN source s USING (source_id)
  LEFT JOIN quantity q USING (quantity_id)
  LEFT JOIN entity e USING (entity_id)
 WHERE r.backend IN ('db', 'lake') AND r.kind <> 'metadata'
   AND (%(quantities)s::text[] IS NULL OR q.code = ANY(%(quantities)s))
   AND (%(sources)s::text[] IS NULL OR s.name = ANY(%(sources)s))
   AND (%(kinds)s::text[] IS NULL OR r.kind = ANY(%(kinds)s))
   AND (%(access)s::text[] IS NULL OR r.access_class = ANY(%(access)s))
 ORDER BY s.name, r.series_id
"""
DB_SERIES_PER_QUERY = 200


def series(
    conn: psycopg.Connection[Any] | None,
    quantities: Sequence[str] | None = None,
    sources: Sequence[str] | None = None,
    kinds: Sequence[str] | None = None,
    access: Sequence[str] | None = None,
) -> pd.DataFrame:
    """The series an export holds, with the registry's columns."""
    if not quantities and not sources:
        raise ValueError("name quantities or sources: an export of everything is not what anybody wants")
    params = {
        "quantities": list(quantities) if quantities else None,
        "sources": list(sources) if sources else None,
        "kinds": list(kinds) if kinds else None,
        "access": list(access) if access else None,
    }
    df = db.fetch_df(_SERIES, params, conn=conn)
    for c in ("lat", "lon", "period_s"):
        df[c] = pd.to_numeric(df[c]).astype("float64")
    df["entity_id"] = df["entity_id"].astype("Int64")
    return df


def _export_lake(
    source: str, sel: pd.DataFrame, lo: dt.datetime | None, hi: dt.datetime | None, masked: list[int], out: Path
) -> int:
    from . import lake

    keys = dict(zip(sel["series_no"].astype(int), sel["series_id"], strict=True))
    found = lake.select(source, keys, lo, hi)
    if found is None:
        return 0
    rows, params = found
    value = (
        f"CASE WHEN l.flag IN ({', '.join(str(int(f)) for f in masked)}) THEN NULL ELSE l.value END"
        if masked
        else "l.value"
    )
    joined = ", ".join(f"s.{c}" for c in JOINED)
    with lake._stage_db(source, "export") as con:  # a file-backed DuckDB: an export may be larger than memory
        con.register("sel", pa.Table.from_pandas(sel[["series_no", "series_id", *JOINED]], preserve_index=False))
        con.execute(
            f"""
            COPY (SELECT s.series_id, l.ts AS "timestamp", {value} AS value, l.flag, {joined}
                    FROM ({rows}) l JOIN sel s ON s.series_no = l.series_id
                   ORDER BY l.series_id, l.ts)
            TO {lake._lit(out.as_posix())} (FORMAT parquet, COMPRESSION zstd, ROW_GROUP_SIZE {lake.ROW_GROUP})
            """,
            params,
        )
    return int(pq.read_metadata(out).num_rows)


def _export_db(
    conn: psycopg.Connection[Any] | None,
    sel: pd.DataFrame,
    lo: dt.datetime | None,
    hi: dt.datetime | None,
    masked: list[int],
    out: Path,
) -> int:
    """From ``obs``, a couple of hundred series at a time, so that neither side holds the whole export."""
    ids = sel["series_no"].astype(int).tolist()
    info = sel.set_index("series_no")
    n = 0
    with pq.ParquetWriter(out, SCHEMA, compression="zstd") as writer:
        for i in range(0, len(ids), DB_SERIES_PER_QUERY):
            params: dict[str, Any] = {"ids": ids[i : i + DB_SERIES_PER_QUERY], "masked": masked}
            query = (
                "SELECT series_id AS series_no, ts, CASE WHEN flag = ANY(%(masked)s) THEN NULL ELSE value END AS value, "
                "flag FROM obs WHERE series_id = ANY(%(ids)s)" + read._window("ts", lo, hi, params) + " ORDER BY 1, 2"
            )
            df = db.fetch_df(query, params, conn=conn)
            if df.empty:
                continue
            cols: dict[str, Any] = {
                "series_id": info["series_id"].reindex(df["series_no"]).to_numpy(),
                "timestamp": pd.to_datetime(df["ts"], utc=True).astype("datetime64[us, UTC]"),
                "value": pd.to_numeric(df["value"]).astype("float64"),
                "flag": df["flag"].astype("int16"),
            }
            for c in JOINED:
                cols[c] = info[c].reindex(df["series_no"]).to_numpy()
            writer.write_table(pa.Table.from_pandas(pd.DataFrame(cols), schema=SCHEMA, preserve_index=False))
            n += len(df)
    if not n:
        out.unlink()
    return n


def export(
    out: Path,
    *,
    quantities: Sequence[str] | None = None,
    sources: Sequence[str] | None = None,
    kinds: Sequence[str] | None = None,
    access: Sequence[str] | None = None,
    start: read.When = None,
    end: read.When = None,
    mask_flags: bool = True,
    conn: psycopg.Connection[Any] | None = None,
) -> dict[str, Any]:
    """Write the export into ``out`` (made if missing; its files are replaced) and return ``export.json``."""
    lo, hi = read._utc(start), read._utc(end)
    out = Path(out)
    (out / "data").mkdir(parents=True, exist_ok=True)
    with db.use(conn) as c:
        sel = series(c, quantities, sources, kinds, access)
        masked = [int(f) for (f,) in c.execute("SELECT flag_id FROM flag WHERE masks ORDER BY 1")] if mask_flags else []
        rows: dict[str, int] = {}
        for source, part in sel.groupby("source", sort=True):
            target = out / "data" / f"{source}.parquet"
            lake_part, db_part = part[part["backend"] == "lake"], part[part["backend"] == "db"]
            if len(lake_part):
                rows[str(source)] = _export_lake(str(source), lake_part, lo, hi, masked, target)
            elif len(db_part):
                rows[str(source)] = _export_db(c, db_part, lo, hi, masked, target)
            log.info("[%s] %s rows of %d series", source, f"{rows.get(str(source), 0):,}", len(part))
    sel = sel[sel["source"].map(lambda s: rows.get(s, 0) > 0)].reset_index(drop=True)
    sel.to_parquet(out / "series.parquet", index=False)
    report = {
        "written_at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "quantities": list(quantities or []),
        "sources": list(sources or []),
        "kinds": list(kinds or []),
        "access": list(access or []),
        "start": lo.isoformat() if lo else None,
        "end": hi.isoformat() if hi else None,
        "masked_flags": masked,
        "series": len(sel),
        "rows": rows,
        "columns": SCHEMA.names,
    }
    (out / "export.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    return report


def _list(text: str | None) -> list[str] | None:
    return [t.strip() for t in text.split(",") if t.strip()] if text else None


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m soca_fm.store.export", description=(__doc__ or "").split("\n")[0])
    ap.add_argument("--quantities", help="comma list of quantity codes (registry/quantities.csv)")
    ap.add_argument("--sources", help="comma list of sources; alone, or to narrow the quantities")
    ap.add_argument("--kinds", help="comma list: measured, model, satellite, statistic, ...")
    ap.add_argument("--access", help="comma list of access classes to include; default: all")
    ap.add_argument("--start")
    ap.add_argument("--end")
    ap.add_argument("--no-mask", action="store_true", help="keep values whose flag masks")
    ap.add_argument("--out", required=True, type=Path)
    a = ap.parse_args(argv)
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)-7s %(name)s: %(message)s", datefmt="%H:%M:%S"
    )
    report = export(
        a.out,
        quantities=_list(a.quantities),
        sources=_list(a.sources),
        kinds=_list(a.kinds),
        access=_list(a.access),
        start=a.start,
        end=a.end,
        mask_flags=not a.no_mask,
    )
    log.info("%d series, %s rows -> %s", report["series"], f"{sum(report['rows'].values()):,}", a.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
