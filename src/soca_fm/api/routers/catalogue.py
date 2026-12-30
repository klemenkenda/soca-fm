"""The catalogue: the paths from a domain through a quantity and a source to the variables, and the
download of what is selected (D-058)."""

from __future__ import annotations

import datetime as dt
import re
import tempfile
from collections.abc import Iterator
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request
from starlette.responses import Response, StreamingResponse

from soca_fm.store import read
from soca_fm.store.queries import registry

from .. import cache, models, shape
from ..deps import Caller, Database, Viewer, credits, utc
from ..errors import Problem
from ..models.common import ERRORS

router = APIRouter(tags=["catalogue"], responses=ERRORS)

MAX_SERIES = 5_000  # series in one download
MAX_VALUES = 100_000_000  # values in one download, as the registry counts them
BATCH = 200  # series read at a time
_PIECE = 1 << 20  # bytes sent at a time

Q = Annotated[
    str | None, Query(min_length=2, max_length=100, description="Words of the key, variable, quantity or place.")
]
Domain = Annotated[str | None, Query(max_length=40, description="A domain of sources.", examples=["hydro"])]
QuantityCode = Annotated[
    str | None, Query(max_length=80, description="A quantity code; `-`: no quantity.", examples=["discharge"])
]
SourceName = Annotated[str | None, Query(max_length=80, description="A source name.", examples=["arso_hydro"])]


@router.get("/catalogue", response_model=models.Catalogue, summary="What there is, by domain, quantity and source")
def catalogue(
    request: Request,
    db: Database,
    access: Viewer,
    q: Q = None,
    source: SourceName = None,
    quantity: QuantityCode = None,
) -> Response:
    """The series the caller sees counted along the catalogue's paths, and with `source` that
    source's variables with the time they cover. For everybody who is logged in."""

    def build() -> tuple[Any, list[int]]:
        body: dict[str, Any] = {"groups": registry.catalogue(db.conn, access, q=q)}
        if source is not None:
            rows = registry.variables(db.conn, access, source, quantity=quantity, q=q)
            body["n_variables"] = int(rows[0]["n_variables"]) if rows else 0
            body["variables"] = [shape.variable(r) for r in rows]
        return body, []

    return cache.respond(request, access, ttl=cache.TTL_LIST, build=build)


def _downloader(access: Caller) -> Any:
    if access.is_anonymous:
        raise Problem(401, "Log in to download.")
    if not access.may_download:
        raise Problem(403, "Downloads are for accounts of the institutions that may download.")
    return access.without_areas()  # what a portal opens is to be looked at there, not taken in bulk


Downloader = Annotated[Any, Depends(_downloader)]


def _slug(*parts: str | None) -> str:
    text = "-".join(p for p in parts if p) or "selection"
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", text)[:80]


@router.get(
    "/download",
    summary="The values of the selected series as Parquet",
    responses={
        200: {"content": {"application/vnd.apache.parquet": {"schema": {"type": "string", "format": "binary"}}}}
    },
)
def download(
    request: Request,
    db: Database,
    access: Downloader,
    q: Q = None,
    domain: Domain = None,
    source: SourceName = None,
    quantity: QuantityCode = None,
    variable: Annotated[str | None, Query(max_length=200, description="The provider's variable.")] = None,
    series: Annotated[
        list[int] | None, Query(max_length=MAX_SERIES, description="Series ids, instead of a selection.")
    ] = None,
    start: Annotated[dt.datetime | None, Query(description="Inclusive. Default: from the first value.")] = None,
    end: Annotated[dt.datetime | None, Query(description="Exclusive. Default: up to now.")] = None,
) -> Response:
    """The values as stored, one row per value: `series_id`, `key`, `ts` (UTC), `value`; flagged
    values are left out. The file's metadata holds each series' unit and how to credit the sources.
    Only for accounts that may download (`may_download` in `/auth/me`), and only the series they see.
    At most 5,000 series and 100 million values in one file."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    if series:
        rows = registry.visible_series(db.conn, access, series)
    else:
        if not any((q, domain, source, quantity, variable)):
            raise Problem(422, "Select something first: a domain, a quantity, a source or words.")
        rows = registry.series(
            db.conn,
            access,
            q=q,
            domain=domain,
            source=source,
            quantity=quantity,
            variable=variable,
            limit=MAX_SERIES + 1,
        )
    if not rows:
        raise Problem(404, "No series matches.")
    if len(rows) > MAX_SERIES:
        raise Problem(422, f"More than {MAX_SERIES} series: narrow the selection.")
    if sum(int(r.get("n_obs") or 0) for r in rows) > MAX_VALUES:
        raise Problem(422, f"More than {MAX_VALUES:,} values: narrow the selection or the time range.")
    lo, hi = utc(start), utc(end)
    last = hi - dt.timedelta(microseconds=1) if hi else None
    keys = {int(r["series_id"]): r["key"] for r in rows}
    units = {r["key"]: r.get("unit") for r in rows}
    who = credits(request, db, {r["source_id"] for r in rows})
    schema = pa.schema(
        [
            ("series_id", pa.int32()),
            ("key", pa.string()),
            ("ts", pa.timestamp("us", tz="UTC")),
            ("value", pa.float64()),
        ],
        metadata={
            "soca_dt.units": cache.dumps(units),
            "soca_dt.attribution": cache.dumps(who),
            "soca_dt.exported": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        },
    )
    spool = tempfile.SpooledTemporaryFile(max_size=64 << 20)  # noqa: SIM115 - closed by the answer
    with pq.ParquetWriter(spool, schema, compression="zstd") as writer:
        ids = sorted(keys)
        for at in range(0, len(ids), BATCH):
            frame = read.read_series(ids[at : at + BATCH], lo, last, access=access, conn=db.conn)
            frame = frame[frame["value"].notna()]
            if frame.empty:
                continue
            table = pa.table(
                {
                    "series_id": pa.array(frame["series_id"].to_numpy(), pa.int32()),
                    "key": pa.array([keys[int(i)] for i in frame["series_id"]], pa.string()),
                    "ts": pa.array(frame["ts"].dt.tz_convert("UTC"), pa.timestamp("us", tz="UTC")),
                    "value": pa.array(frame["value"].to_numpy(), pa.float64()),
                },
                schema=schema,
            )
            writer.write_table(table)
    spool.seek(0)

    def pieces() -> Iterator[bytes]:
        try:
            while chunk := spool.read(_PIECE):
                yield chunk
        finally:
            spool.close()

    name = _slug(source, domain, quantity if quantity != "-" else None, variable, q) + ".parquet"
    headers = {"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"}
    return StreamingResponse(pieces(), media_type="application/vnd.apache.parquet", headers=headers)
