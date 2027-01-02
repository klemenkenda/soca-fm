"""The values of series over time, as columns. Whatever backend holds a series, ``read_series`` reads it."""

from __future__ import annotations

import datetime as dt
import hashlib
from collections.abc import Iterator
from typing import Annotated, Any

import numpy as np
import pandas as pd
from fastapi import APIRouter, Query, Request
from starlette.responses import Response, StreamingResponse

from soca_fm.store import read
from soca_fm.store.flags import NOT_EXACT
from soca_fm.store.queries import registry

from .. import cache, models
from ..deps import Caller, Database, Db, credits, utc
from ..errors import Problem, not_found
from ..models.common import ERRORS, NOT_FOUND
from ..models.data import Resolution

router = APIRouter(tags=["data"], responses=ERRORS)

DEFAULT_SPAN = dt.timedelta(days=7)
MAX_ROWS = 1_000_000  # values in one answer
_US = dt.timedelta(microseconds=1)
_CSV_ROWS = 50_000  # rows per piece of a CSV answer


def _window(start: dt.datetime | None, end: dt.datetime | None) -> tuple[dt.datetime, dt.datetime, bool]:
    """The range asked for, and whether it is open: reaches the present, so new values will change it."""
    now = dt.datetime.now(dt.UTC)
    hi = utc(end) or now
    lo = utc(start) or hi - DEFAULT_SPAN
    if lo >= hi:
        raise Problem(422, "start must be before end.")
    return lo, hi, hi >= now


def _expected_rows(row: dict[str, Any], lo: dt.datetime, hi: dt.datetime) -> float:
    """About how many stored values a series has in a range, from what the registry knows of it."""
    first, last, n = row["first_ts"], row["last_ts"], row["n_obs"] or 0
    if not n or first is None or last is None:
        return 0.0
    overlap = (min(hi, last) - max(lo, first)).total_seconds()
    if overlap < 0:
        return 0.0
    spacing = row["period"].total_seconds() if row["period"] else (last - first).total_seconds() / max(n - 1, 1)
    return min(float(n), overlap / spacing + 1) if spacing > 0 else float(n)


def _read(
    db: Db, access: Any, ids: list[int], lo: dt.datetime, hi: dt.datetime, resolution: Resolution, max_points: int
) -> tuple[list[dict[str, Any]], pd.DataFrame, str]:
    """The values of the series the caller may read, and the resolution that was used. An id that
    is unknown and one that is not the caller's to see are the same: not found."""
    visible = registry.visible_series(db.conn, access, ids)
    if len(visible) != len(set(ids)):
        raise not_found("series")
    last = hi - _US  # the store reads start <= ts <= end; here the end is exclusive
    used = (
        read.resolution_for(ids, lo, last, max_points, access=access, conn=db.conn)
        if resolution == "auto"
        else resolution
    )
    used = None if used == "raw" else used
    if used is None and sum(_expected_rows(r, lo, hi) for r in visible) > MAX_ROWS:
        raise Problem(422, f"More than {MAX_ROWS} values: ask for a shorter range or for resolution 1h or 1d.")
    frame = read.read_series(ids, lo, last, access=access, resolution=used, flags=used is None, conn=db.conn)
    return visible, frame, used or "raw"


def _columns(frame: pd.DataFrame, bucketed: bool) -> dict[str, Any]:
    out = {"ts": frame["ts"].dt.tz_localize(None).to_numpy(), "value": frame["value"].to_numpy()}
    if bucketed:
        out["min"], out["max"] = frame["min"].to_numpy(), frame["max"].to_numpy()
    elif remarks := _remarks(frame):
        out["remarks"] = remarks
    return out


def _remarks(frame: pd.DataFrame) -> dict[str, list[int]]:
    """{word: positions} of the values that are a limit and no measurement (D-199); empty for nearly every series."""
    flags = frame["flag"].to_numpy()
    if not np.isin(flags, list(NOT_EXACT)).any():
        return {}
    there = frame["value"].notna().to_numpy()
    return {word: at.tolist() for f, word in NOT_EXACT.items() if len(at := np.flatnonzero((flags == f) & there))}


def _csv(frame: pd.DataFrame, bucketed: bool) -> Iterator[bytes]:
    columns = ["ts", "value", "min", "max"] if bucketed else ["ts", "value"]
    if not bucketed and _remarks(frame):
        frame = frame.assign(remark=frame["flag"].map(NOT_EXACT).where(frame["value"].notna()))
        columns.append("remark")
    yield (",".join(columns) + "\n").encode()
    for at in range(0, len(frame), _CSV_ROWS):
        piece = frame.iloc[at : at + _CSV_ROWS][columns]
        yield piece.to_csv(index=False, header=False, date_format="%Y-%m-%dT%H:%M:%SZ", lineterminator="\n").encode()


def values(
    request: Request,
    db: Db,
    access: Any,
    series_id: int,
    lo: dt.datetime,
    hi: dt.datetime,
    resolution: Resolution,
    max_points: int,
) -> tuple[dict[str, Any], list[int]]:
    """The values of one series as the API gives them, and the source they are from."""
    visible, frame, used = _read(db, access, [series_id], lo, hi, resolution, max_points)
    sources = [visible[0]["source_id"]]
    body = {
        "series_id": series_id,
        "unit": visible[0]["unit"],
        "start": lo,
        "end": hi,
        "resolution": used,
        **_columns(frame, used != "raw"),
        "attribution": credits(request, db, sources),
    }
    return body, sources


@router.get(
    "/series/{series_id}/data",
    response_model=models.SeriesData,
    summary="The values of a series",
    responses={**NOT_FOUND, 200: {"content": {"text/csv": {"schema": {"type": "string"}}}}},
)
def series_data(
    series_id: int,
    request: Request,
    db: Database,
    access: Caller,
    start: Annotated[dt.datetime | None, Query(description="Inclusive. Default: seven days before `end`.")] = None,
    end: Annotated[dt.datetime | None, Query(description="Exclusive. Default: now.")] = None,
    max_points: Annotated[int, Query(ge=10, le=100_000, description="For `resolution=auto`.")] = 2000,
    resolution: Annotated[
        Resolution, Query(description="`auto`: the finest that stays under `max_points`; `raw`: as stored.")
    ] = "auto",
    format: Annotated[
        str,
        Query(pattern="^(json|csv)$", description="`csv`: lines of `ts,value`, and `remark` where a value has one."),
    ] = "json",
) -> Response:
    """Values between `start` and `end` as arrays of equal length. With a resolution of `1h` or `1d`
    each value is the mean of its bucket, beside the bucket's `min` and `max`. Values flagged as
    invalid are null, and are left out of the buckets. Values as stored that are a limit and no measurement
    are named in `remarks`; a mean has them mixed in. At most a million values per answer."""
    lo, hi, is_open = _window(start, end)
    if format == "csv":
        visible, frame, used = _read(db, access, [series_id], lo, hi, resolution, max_points)
        # the pages show the wind in km/h; the file has it as stored, and its name says so
        stored = "-m-per-s" if visible[0]["unit"] == "m/s" else ""
        name = f"series-{series_id}{stored}.csv"
        headers = {"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"}
        return StreamingResponse(_csv(frame, used != "raw"), media_type="text/csv; charset=utf-8", headers=headers)

    def build() -> tuple[Any, list[int]]:
        return values(request, db, access, series_id, lo, hi, resolution, max_points)

    ttl = cache.TTL_DATA_OPEN if is_open else cache.TTL_DATA_PAST
    return cache.respond(request, access, ttl=ttl, live=is_open, build=build)


@router.post(
    "/data/query",
    response_model=models.QueryData,
    summary="The values of several series in one call",
    responses=NOT_FOUND,
)
def data_query(query: models.DataQuery, request: Request, db: Database, access: Caller) -> Response:
    """For a chart with many lines: up to 50 series over one range at one resolution. With `auto`
    the resolution is the finest that keeps every series under `max_points`. Not found if any of
    the series does not exist or is not the caller's to see."""
    lo, hi, is_open = _window(query.start, query.end)
    ids = sorted(set(query.series))

    def build() -> tuple[Any, set[int]]:
        visible, frame, used = _read(db, access, ids, lo, hi, query.resolution, query.max_points)
        units = {r["series_id"]: r["unit"] for r in visible}
        parts = {int(i): part for i, part in frame.groupby("series_id", sort=True)}
        empty = frame.iloc[0:0]
        sources = {r["source_id"] for r in visible}
        body = {
            "start": lo,
            "end": hi,
            "resolution": used,
            "series": [{"series_id": i, "unit": units[i], **_columns(parts.get(i, empty), used != "raw")} for i in ids],
            "attribution": credits(request, db, sources),
        }
        return body, sources

    asked = hashlib.blake2b(query.model_dump_json().encode(), digest_size=12).hexdigest()
    ttl = cache.TTL_DATA_OPEN if is_open else cache.TTL_DATA_PAST
    return cache.respond(request, access, ttl=ttl, live=is_open, build=build, extra=(asked,))
