"""Water quality of rivers, 1995 to 2021: samples that Slovenia reported to the European Environment Agency, D-182.

The agency's own table (Waterbase) could not be had in December 2026: its service answered 503. GRQA 1.4, a global
collection of river water quality on Zenodo, holds a copy of a part of it. Its zip has 1.8 GB, so only its list of files
and seven tables are asked for, in ranges, ``PAUSE`` seconds apart as the robots.txt of zenodo.org wants, and only the
rows for Slovenia are kept. The list has size and CRC-32 of every table: they are verified when a table is read, and
noted beside our part of it (``files/tables.json``). With ``--force`` only the list is asked again, and a table only when
its size or checksum in the list, or our file, is not the one noted.

**As Slovenia reported them:** nitrate as NO3 and ammonium as NH4, where GRQA converts both to nitrogen; phosphorus and
nitrogen are the totals. A value below detection is the limit of detection with the flag ``below_detection``.

**History, not live:** 2 to 26 samples a year at a station, the newest of December 2021. No value is of today.

Series: ``river_quality:<station>:<variable>``, by day of sampling, which stands at 00:00 UTC (D-004): the hour is 00:00:00 in
every row of the source.
"""

from __future__ import annotations

import codecs
import csv
import hashlib
import io
import itertools
import json
import logging
import struct
import zipfile
import zlib
from collections.abc import Iterable, Iterator
from typing import Any

import pandas as pd
import requests

from .chunks import Archive, Chunk
from .common import RateLimiter, get_session, save_frame, save_raw, source_dir, write_series_meta
from .contract import Connector, Download, Options, Product
from .meta import SeriesMeta
from .timeutil import local_day_label

NAME = "river_quality"
DOMAIN = "hydro"
DESCRIPTION = "Water quality of rivers: samples at 24 stations reported to the EEA, 1995 to 2021"
AUTH = None
RECORD = "15335450"
URL = f"https://zenodo.org/api/records/{RECORD}/files/GRQA_source_data_v1.4.zip/content"
PROVENANCE = dict(
    publisher="University of Tartu and partners (GRQA, Global River Water Quality Archive), from Waterbase of the European "
    "Environment Agency (EEA), as reported by Slovenia",
    landing=f"https://zenodo.org/records/{RECORD}",
    endpoints=[URL],
    docs="https://doi.org/10.5194/essd-13-5483-2021",
    licence="CC BY 4.0, stated in the record of GRQA 1.4",
    licence_short="CC BY 4.0",
    licence_url="https://creativecommons.org/licenses/by/4.0/",
    attribution="GRQA 1.4 (Virro et al.), https://doi.org/10.5281/zenodo.15335450, CC BY 4.0; data: European Environment "
    "Agency (EEA), Waterbase, reported by Slovenia; stations in Slovenia selected, units as reported",
    credit="GRQA 1.4 (CC BY 4.0); European Environment Agency, Waterbase",
    notes="A closed collection: a new version of GRQA is another record. Seven of its quantities are taken. The EEA's own "
    "Waterbase reaches further; it was not to be had on 23 Dec 2026.",
    checked="2026-12-23",
)

SIZE = 1_833_526_747  # bytes of the zip
END = 300_000  # bytes at its end that hold the list of files
# zenodo.org/robots.txt, read 23 Dec 2026: "Disallow: /api", but "Allow: /api/records/*/files", and "Crawl-delay: 10"
PAUSE = 10.0  # seconds between requests
# table -> (variable, unit, unit as it is written in the table)
TABLES = {
    "NO3N": ("nitrate", "mg/L", "mg{NO3}/L"),
    "NH4N": ("ammonium", "mg/L", "mg{NH4}/L"),
    "TN": ("total_nitrogen", "mg/L", "mg{N}/L"),
    "TP": ("total_phosphorus", "mg/L", "mg{P}/L"),
    "BOD5": ("bod5", "mg/L", "mg{O2}/L"),
    "TOC": ("organic_carbon", "mg/L", "mg{C}/L"),
    "TSS": ("suspended_solids", "g/m3", "mg/L"),
}
# what is read of a table; it has more columns, which are kept in our part of it
COLUMNS = (
    "site_id",
    "site_name",
    "site_country",
    "lat_wgs84",
    "lon_wgs84",
    "obs_date",
    "source_obs_value",
    "source_unit",
    "detection_limit_flag",
)
# The names in the source are in capitals and without č, š and ž.
STATIONS = {
    "SIV1010": ("Mura", "Ceršak"),
    "SIV1082": ("Mura", "Mota"),
    "SIV2005": ("Drava", "Tribej"),
    "SIV2010": ("Drava", "Dravograd"),
    "SIV2199": ("Drava", "Ormož most"),
    "SIV3530": ("Sava", "Medno"),
    "SIV3729": ("Sava", "Podkraj"),
    "SIV3860": ("Sava", "Jesenice na Dolenjskem"),
    "SIV4360": ("Kamniška Bistrica", "izvir"),
    "SIV4750": ("Sotla", "Rakovec"),
    "SIV4753": ("Sotla", "Rigonce"),
    "SIV4818": ("Kolpa", "Osilnica"),
    "SIV4862": ("Kolpa", "Radoviči (Metlika)"),
    "SIV5110": ("Ljubljanica", "Zalog"),
    "SIV6030": ("Savinja", "Luče"),
    "SIV6210": ("Savinja", "Veliko Širje"),
    "SIV7190": ("Krka", "Krška vas"),
    "SIV8010": ("Soča", "Trenta"),
    "SIV8012": ("Soča", "Spodnja Trenta"),
    "SIV8200": ("Soča", "Solkanski jez"),
    "SIV8600": ("Vipava", "Miren"),
    "SIV8730": ("Nadiža", "Robič"),
    "SIV9050": ("Reka", "Cerkvenikov mlin"),
    "SIV9300": ("Dragonja", "Dragonja"),
}
log = logging.getLogger(__name__)

SPEC = Connector(
    name=NAME,
    domain=DOMAIN,
    title=DESCRIPTION,
    auth=AUTH,
    provenance=PROVENANCE,
    products=[Product("archive", mode="backfill")],
    downloads=[Download("archive", queue="noauth:river_quality")],
)


# ------------------------------------------------------------------ a few tables out of a very large zip
def _range(sess: requests.Session, lim: RateLimiter, start: int, end: int) -> requests.Response:
    """The answer for the bytes ``start`` to ``end`` (without it); never the whole file, nor of another file."""
    with lim:
        r = sess.get(URL, headers={"Range": f"bytes={start}-{end - 1}"}, stream=True, timeout=600)
    total = r.headers.get("Content-Range", "").rpartition("/")[2]
    if r.status_code != 206 or total != str(SIZE):
        r.close()
        raise OSError(f"HTTP {r.status_code}, {total or 'no'} bytes in all, in place of a part of the file of {SIZE}")
    return r


def _unpacked(chunks: Iterable[bytes], info: zipfile.ZipInfo) -> Iterator[str]:
    """The text of one deflated member as it arrives (local header first); its checksum is verified at the end."""
    chunks, buf, skip = iter(chunks), b"", 0
    for chunk in chunks:
        buf += chunk
        if len(buf) >= 30 and len(buf) >= (skip := 30 + sum(struct.unpack("<HH", buf[26:30]))):
            break
    else:
        raise OSError(f"{info.filename}: cut short")
    unzip, text, crc = zlib.decompressobj(-15), codecs.getincrementaldecoder("utf-8")("replace"), 0
    for chunk in itertools.chain([buf[skip:]], chunks):
        data = unzip.decompress(chunk)
        crc = zlib.crc32(data, crc)
        yield text.decode(data)  # a name of another country that is not UTF-8 does not stop the table
        if unzip.eof:
            break
    if not unzip.eof or crc != info.CRC:
        raise OSError(f"{info.filename}: checksum does not match")


def _lines(parts: Iterable[str]) -> Iterator[str]:
    rest = ""
    for part in parts:
        *whole, rest = (rest + part).split("\n")
        yield from (x + "\n" for x in whole)
    if rest:
        yield rest


def _rows(lines: Iterator[str], table: str) -> tuple[list[str], Iterator[list[str]]]:
    """The names of the columns and the rows. The tables are separated by semicolons; ours on disk by commas."""
    first = next(lines, "").removeprefix("\ufeff")
    rows = csv.reader(itertools.chain([first], lines), delimiter=";" if first.count(";") > first.count(",") else ",")
    head = next(rows, [])
    if missing := [c for c in COLUMNS if c not in head]:
        raise ValueError(f"[{NAME}] {table}: no column {', '.join(missing)}; the table begins with {first[:300]!r}")
    return head, rows


def _file(table: str):
    return source_dir(NAME) / "files" / f"{table}_SI.csv"


def _noted() -> dict[str, dict[str, Any]]:
    try:
        return json.loads((source_dir(NAME) / "files" / "tables.json").read_text("utf-8"))
    except (OSError, ValueError):
        return {}


def _sign(info: zipfile.ZipInfo, content: bytes) -> dict[str, Any]:
    """What tells that ``content`` is our part of this very table."""
    return {"bytes": info.file_size, "crc32": f"{info.CRC:08x}", "sha256": hashlib.sha256(content).hexdigest()}


def fetch(sess: requests.Session) -> list[str]:
    """Ask for the zip's list of files, and for the tables that are not on disk as the list has them. Returns those."""
    lim, first = RateLimiter(PAUSE), max(0, SIZE - END)
    with _range(sess, lim, first, SIZE) as r:
        end = r.content
    listed = {}
    # zipfile takes what stands before the list of files for something put before the zip: offsets are moved back
    with zipfile.ZipFile(io.BytesIO(end)) as z:
        for i in z.infolist():
            if i.filename.endswith("_WATERBASE.csv") and "/processed/" in f"/{i.filename}":
                listed[i.filename.rsplit("/", 1)[-1].split("_")[0]] = i
    noted, fetched = _noted(), []
    for table in TABLES:
        i, f = listed[table], _file(table)
        if f.exists() and noted.get(table) == _sign(i, f.read_bytes()):
            continue
        start = i.header_offset + first
        out = io.StringIO()
        w = csv.writer(out, lineterminator="\n")
        with _range(sess, lim, start, min(SIZE, start + i.compress_size + 2000)) as r:
            head, rows = _rows(_lines(_unpacked(r.iter_content(1 << 20), i)), table)
            country = head.index("site_country")
            w.writerow(head)
            n = 0
            for row in rows:
                if row[country] == "SI":
                    w.writerow(row)
                    n += 1
        if not n:
            raise ValueError(f"[{NAME}] no row for Slovenia in {table}")
        content = out.getvalue().encode()
        save_raw(content, NAME, f.name)
        noted[table] = _sign(i, content)
        save_raw(json.dumps(noted, indent=1), NAME, "tables.json")
        fetched.append(table)
        log.info("[%s] %s: %d rows", NAME, table, n)
    return fetched


# ------------------------------------------------------------------ the series
def build() -> tuple[pd.DataFrame, list[SeriesMeta]]:
    """All samples and what describes their series, from the tables on disk."""
    frames, meta = [], {}
    for table, (variable, unit, written) in TABLES.items():
        df = pd.read_csv(_file(table), dtype=str, keep_default_na=False)
        if set(df["source_unit"]) != {written}:
            raise ValueError(f"[{NAME}] {table}: unit {sorted(set(df['source_unit']))}, expected {written}")
        if strange := set(df["detection_limit_flag"]) - {"", "<"}:
            raise ValueError(f"[{NAME}] {table}: unknown remark {sorted(strange)}")
        df["series_id"] = f"{NAME}:" + df["site_id"] + ":" + variable
        day = pd.to_datetime(df["obs_date"], format="%Y-%m-%d")
        frames.append(
            pd.DataFrame(
                {
                    "series_id": df["series_id"],
                    "timestamp": local_day_label(day),
                    "value": df["source_obs_value"].astype(float),
                    "quality_flag": df["detection_limit_flag"].map({"<": "below_detection"}),
                }
            )
        )
        for r in df.drop_duplicates("series_id").itertuples():
            river, place = STATIONS.get(r.site_id, (None, r.site_name))
            meta[r.series_id] = SeriesMeta(
                r.series_id,
                domain=DOMAIN,
                station_id=r.site_id,
                station_name=f"{river}, {place}" if river else place,
                lat=float(r.lat_wgs84),
                lon=float(r.lon_wgs84),
                variable=variable,
                unit=unit,
                time_label="local_day",
                time_source="feed",
                extra={"site": r.site_id, "river": river},
            )
    return pd.concat(frames, ignore_index=True), list(meta.values())


def plan(product: str, opts: Options) -> list[Chunk]:
    return [Chunk("samples")]


def run(product: str, opts: Options) -> list[str]:
    """Once: a closed collection. With ``--force`` the list of files is asked again, and what differs from it."""
    if Archive(NAME, opts.today).on_disk("samples") and not opts.force:
        return []
    if opts.dry_run:
        return ["samples"]
    fetch(get_session(retry_429=False))
    df, meta = build()
    save_frame(df, NAME, "samples")
    write_series_meta(NAME, meta)
    log.info(
        "[%s] %d series, %d samples, %s to %s", NAME, len(meta), len(df), df["timestamp"].min(), df["timestamp"].max()
    )
    return ["samples"]
