"""Building permits in Slovenia, from the ministry's register of construction (PIS): how many become final,
how many works start and how long a permit takes, for the country and its municipalities.

  file   https://pis.eprostor.gov.si/.rest/public/analitika?appId=117&podatek=Zaključeni akti - točke UA
         the button of the page "Prenos podatkov": a zip with one GeoPackage of all finished acts since
         1 June 2015, in part older; made anew every week, about 14 MB

**One request a week**, on the first day the job runs in a week, so on a Monday. After a refusal or no answer
nothing is asked until the next day.

**No single act is kept.** The file names nobody, but a point or the number of a case leads to a plot and so to
its owner. So the file stays in memory: of an act that counts, its kind, its municipality and three dates are written
(``files/acts.csv.gz``, replaced every week), not its identifier, its number, its authority or its point. Acts of the
inspectors are not read at all. The other files of the page name plots and buildings and are never fetched.

What is written, ``monthly``, made anew from ``acts`` every week (all are counts of permits, not of buildings: the file
gives no size and no use):

    pis_permits:SI:<variable>               a month of the country
    pis_permits:SI:<variable>_year          a calendar year of the country
    pis_permits:<obcina>:<variable>_year    a calendar year of a municipality; no row for 1 to 4 permits

    permits          building permits that became final, without those for simple structures
    simple_permits   the same for simple structures ("nezahteven objekt")
    starts           permits, without the simple ones, by the reported day on which their works start; since 2019
    permit_days      median days from application to finality, of ``permits``; from at least ``FEWEST``

Changes, extensions and annulments of a permit, permits that legalise what stands, and permits for use are not in it. A permit
still waited for is not in ``permit_days``, so the newest months say nothing about those that take long.

**Zero, unknown, incomplete.** A month without an act is 0. A month after the file's date has no row. The month of the
file and the one before it are flagged ``provisional``: acts are entered late. A year is written once none of its months is
flagged. How late acts come is not known yet: ``files/counts_<date>.csv`` keeps the country's counts of each file as made,
to replace the two months by a measured number (about March 2027). What a newer file takes back is taken back here.
"""

from __future__ import annotations

import datetime as dt
import gzip
import io
import json
import logging
import re
import sqlite3
import struct
import zipfile
from collections.abc import Iterable

import numpy as np
import pandas as pd
import requests

from . import limits, updates
from .common import get_session, out_path, save_frame, save_raw, source_dir, write_series_meta
from .contract import Connector, Options, Product
from .meta import SeriesMeta
from .textutil import slug

NAME = "pis_permits"
DOMAIN = "socio"
DESCRIPTION = "Building permits (PIS): permits that became final, works started and days to a permit, by municipality"
AUTH = None
SITE = "https://pis.eprostor.gov.si"
URL = SITE + "/.rest/public/analitika"
ASK = {"appId": 117, "podatek": "Zaključeni akti - točke UA"}
PROVENANCE = dict(
    publisher="Ministry of Natural Resources and Spatial Planning of Slovenia, Spatial Information System (PIS)",
    landing=SITE + "/pis/prenos-podatkov",
    endpoints=[URL],
    docs=SITE + "/pis/opis-podatkov",
    licence="No licence is named. The terms of use (of 9 Nov 2026, read on 23 Dec 2026) give public information for free "
    "use when the source and the date of retrieval are named; the same terms say that the site is meant for the user's own use",
    licence_url=SITE + "/pis/pogoji-uporabe",
    attribution="Vir: Ministrstvo za okolje in prostor, Prostorski informacijski sistem[, <date>]; "
    "counts and medians by the project",
    credit="PIS, Ministry of Natural Resources and Spatial Planning",
    notes="'... so dane v prosto uporabo vsem uporabnikom ob pogoju, da uporabnik pravilno povzame vsebine s spletnega "
    "mesta in pri tem navede vir, datuma prevzema in morebitno avtorstvo' and 'Uporaba spletnega mesta je namenjena "
    "uporabnikovi lastni uporabi' (both read on 23 Dec 2026). The page of the download says it is for further uses. "
    "No robots.txt.",
    watch=["free use with the source named, or the user's own use only: the two sentences of the terms do not agree"],
    checked="2026-12-23",
)

LAYER, SRID = "tocke_ua_zakljuceni", 3794
OUTLINES = "municipalities.geojson.gz"  # of gurs_rpe, in the same grid
COUNTRY = "SI"
FIRST_YEAR = {"permits": 2016, "simple_permits": 2016, "starts": 2019, "permit_days": 2016}  # the first whole years
FEWEST = 5
OPEN_MONTHS = 2  # the month of the file and the one before it
LONGEST = 3653  # days from application to finality: beyond ten years it is a typing error or a case of its own
STILL = dt.timedelta(days=21)  # a weekly file not renewed for this long is an error
UNPLACED = 0.01  # a larger share of acts outside every municipality: the grid or the outlines are not what we think
VARIABLES = {
    "permits": ("Building permits that became final", "permits", "sum"),
    "simple_permits": ("Building permits for simple structures that became final", "permits", "sum"),
    "starts": ("Building permits whose works started", "permits", "sum"),
    "permit_days": ("Days from application to a final building permit, median", "days", "median"),
}
COLUMNS = ["kind", "place", "applied", "final", "started"]
_DATE = re.compile(r"\((\d{4})_(\d{2})_(\d{2})\)")
log = logging.getLogger(__name__)

SPEC = Connector(
    name=NAME,
    domain=DOMAIN,
    title=DESCRIPTION,
    auth=AUTH,
    provenance=PROVENANCE,
    products=[
        Product(
            "acts",
            mode="periodic",
            every=dt.timedelta(days=1),
            job=NAME,
            title="Building permits (PIS), a new file every week",
            timeout=dt.timedelta(minutes=30),
            late=dt.timedelta(days=3),
            chunked=False,
        )
    ],
)


def kind_of(act: str | None, procedure: str | None) -> str | None:
    """``permits``, ``simple_permits`` or None for what does not count, by the act's type and its procedure."""
    if act not in ("Gradbeno dovoljenje", "Integralni postopek"):
        return None
    p = (procedure or "").strip()
    if not p.startswith(("Gradbeno dovoljenje", "Enotno dovoljenje", "Integralni postopek")) or "rušitev" in p:
        return None  # a change, an extension, an annulment
    return "simple_permits" if "nezahtev" in p else "permits"


def _point(blob: bytes | None) -> tuple[float, float]:
    """A point in GeoPackage's own binary form; not a number where there is none."""
    if not blob or blob[:2] != b"GP" or (blob[3] >> 4) & 1:
        return float("nan"), float("nan")
    at = 8 + {0: 0, 1: 32, 2: 48, 3: 48, 4: 64}[(blob[3] >> 1) & 7]
    order = "<" if blob[at] == 1 else ">"
    if struct.unpack_from(order + "I", blob, at + 1)[0] % 1000 != 1:
        raise ValueError("a shape that is not a point")
    x, y = struct.unpack_from(order + "2d", blob, at + 5)
    return x, y


def read(content: bytes) -> pd.DataFrame:
    """The acts that count: ``kind, x, y`` and the dates as text. Nothing else is read, and nothing is written to disk."""
    with zipfile.ZipFile(io.BytesIO(content)) as z:
        name = next((n for n in z.namelist() if n.lower().endswith(".gpkg")), None)
        if name is None:
            raise ValueError(f"no GeoPackage in the file: {z.namelist()}")
        data = limits.member(z, name)
    conn = sqlite3.connect(":memory:")
    try:
        conn.deserialize(data)
        srid = conn.execute("SELECT srs_id FROM gpkg_contents WHERE table_name = ?", [LAYER]).fetchone()
        if srid != (SRID,):
            raise ValueError(f"layer {LAYER} in grid {srid}, expected {SRID}")
        types = conn.execute(f"SELECT DISTINCT VRSTUA, VRSTPOSNAZ FROM {LAYER}").fetchall()
        kinds = {t: k for t in types if (k := kind_of(*t))}
        rows = conn.execute(
            f"SELECT VRSTUA, VRSTPOSNAZ, GEOM, DATZACPOS, DATPRAVNOM, DATZACGRAD FROM {LAYER} "
            "WHERE VRSTUA IN ('Gradbeno dovoljenje', 'Integralni postopek')"
        )
        out = [(kinds[r[:2]], *_point(r[2]), *r[3:]) for r in rows if r[:2] in kinds]
    finally:
        conn.close()
    if not out:
        raise ValueError(f"no building permit among {len(types)} types of acts: other names than we know?")
    return pd.DataFrame(out, columns=["kind", "x", "y", "applied", "final", "started"])


def outlines() -> dict[str, tuple[str, list[np.ndarray]]]:
    """{slug: (name, rings)} of today's municipalities, from GURS's register on disk."""
    path = source_dir("gurs_rpe") / "files" / OUTLINES
    if not path.exists():
        raise FileNotFoundError(f"{path}: the municipalities are needed first (python -m soca_fm.ingest gurs_rpe)")
    fc = json.loads(gzip.decompress(path.read_bytes()))
    grid = str(((fc.get("crs") or {}).get("properties") or {}).get("name") or "")
    if not grid.endswith(f":{SRID}"):
        raise ValueError(f"{path.name}: coordinates in {grid or 'an unnamed grid'}, expected {SRID}")
    out = {}
    for f in fc["features"]:
        g, name = f["geometry"], str(f["properties"]["NAZIV"]).strip()
        polygons = g["coordinates"] if g["type"] == "MultiPolygon" else [g["coordinates"]]
        out[slug(name)] = (name, [np.asarray(ring, float)[:, :2] for p in polygons for ring in p])
    return out


def inside(x: np.ndarray, y: np.ndarray, rings: list[np.ndarray], block: int = 500) -> np.ndarray:
    """Which points lie in the area of these rings, holes left out: by the number of edges to their right."""
    a = np.concatenate([r[:-1] for r in rings])
    b = np.concatenate([r[1:] for r in rings])
    out = np.zeros(len(x), bool)
    for i in range(0, len(x), block):
        px, py = x[i : i + block, None], y[i : i + block, None]
        point, edge = np.nonzero((a[:, 1] > py) != (b[:, 1] > py))
        ax, ay, bx, by = a[edge, 0], a[edge, 1], b[edge, 0], b[edge, 1]
        right = px[point, 0] < ax + (py[point, 0] - ay) * (bx - ax) / (by - ay)
        out[i : i + block] = np.bincount(point[right], minlength=len(px)) % 2 == 1
    return out


def place(d: pd.DataFrame, areas: dict[str, tuple[str, list[np.ndarray]]]) -> pd.Series:
    """The municipality of every act by its point; empty outside all of them. On a common border the first counts."""
    x, y = d["x"].to_numpy(float), d["y"].to_numpy(float)
    out = np.full(len(d), "", object)
    for key, (_, rings) in areas.items():
        every = np.concatenate(rings)
        (x0, y0), (x1, y1) = every.min(axis=0), every.max(axis=0)
        near = np.nonzero((x >= x0) & (x <= x1) & (y >= y0) & (y <= y1) & (out == ""))[0]
        if len(near):
            out[near[inside(x[near], y[near], rings)]] = key
    return pd.Series(out, index=d.index)


def reduce(d: pd.DataFrame, areas: dict[str, tuple[str, list[np.ndarray]]]) -> pd.DataFrame:
    """What is kept of the acts: kind, municipality and three dates, in an order that says nothing of the file's."""
    d = d.assign(place=place(d, areas))
    lost = int((d["place"] == "").sum())
    log.info("[%s] %d permits, %d of them in no municipality", NAME, len(d), lost)
    if lost > UNPLACED * len(d):
        raise ValueError(f"{lost} of {len(d)} permits lie in no municipality: another grid, or other outlines?")
    return d[COLUMNS].sort_values(COLUMNS, ignore_index=True)


def dated(acts: pd.DataFrame, published: pd.Timestamp) -> pd.DataFrame:
    """The acts with their dates as dates. One that cannot be is left out: after the file, or before the application."""
    d = acts.copy()
    for c in ("applied", "final", "started"):
        d[c] = pd.to_datetime(d[c], format="%Y-%m-%d", errors="coerce")
        after = d[c] > published
        d.loc[after, c] = pd.NaT
        wrong = int((acts[c].fillna("").ne("") & d[c].isna()).sum())
        if wrong:
            log.warning("[%s] %s: %d dates after the file's or none at all, left out", NAME, c, wrong)
    for c in ("final", "started"):
        early = d[c] < d["applied"]
        if early.any():
            log.warning("[%s] %s: %d dates before the application, left out", NAME, c, int(early.sum()))
        d.loc[early, c] = pd.NaT
    d["days"] = (d["final"] - d["applied"]).dt.days
    d.loc[d["days"] > LONGEST, "days"] = float("nan")
    return d


def table(d: pd.DataFrame, published: pd.Timestamp, places: Iterable[str]) -> pd.DataFrame:
    """``timestamp, series_id, value, quality_flag`` from the dated acts of a file."""
    last = published.to_period("M")
    whole = (last - OPEN_MONTHS).year if (last - OPEN_MONTHS).month == 12 else (last - OPEN_MONTHS).year - 1
    every = [*sorted(places), COUNTRY]
    out = []
    for variable, first in FIRST_YEAR.items():
        kind = "simple_permits" if variable == "simple_permits" else "permits"
        day = "started" if variable == "starts" else "final"
        x = d[(d["kind"] == kind) & (d[day] >= pd.Timestamp(first, 1, 1))]
        x = x.assign(month=x[day].dt.to_period("M"), year=x[day].dt.to_period("Y"))
        months = pd.period_range(f"{first}-01", last, freq="M")
        years = pd.period_range(f"{first}", f"{whole}", freq="Y")
        both = pd.concat([x[x["place"].isin(every)], x.assign(place=COUNTRY)])
        grid = pd.MultiIndex.from_product([every, years], names=["place", "year"])
        if variable == "permit_days":
            m, y = x.groupby("month")["days"].agg(["count", "median"]), both.groupby(["place", "year"])["days"]
            month = m.loc[m["count"] >= FEWEST, "median"]
            y = y.agg(["count", "median"])
            year = y.loc[(y["count"] >= FEWEST) & y.index.isin(grid), "median"]
        else:
            month = x.groupby("month").size().reindex(months, fill_value=0)
            year = both.groupby(["place", "year"]).size().reindex(grid, fill_value=0)
            year = year[(year == 0) | (year >= FEWEST) | (year.index.get_level_values("place") == COUNTRY)]
        a = month.rename("value").rename_axis("at").reset_index().assign(series_id=f"{NAME}:{COUNTRY}:{variable}")
        a["quality_flag"] = np.where(a["at"] > last - OPEN_MONTHS, "provisional", None)
        b = year.rename("value").rename_axis(["place", "at"]).reset_index()
        b = b.assign(series_id=f"{NAME}:" + b["place"] + f":{variable}_year", quality_flag=None)
        for part in (a, b):
            out.append(
                part.assign(timestamp=part["at"].dt.to_timestamp())[["timestamp", "series_id", "value", "quality_flag"]]
            )
    df = pd.concat([p.astype({"value": float, "quality_flag": object}) for p in out if len(p)], ignore_index=True)
    return df.sort_values(["series_id", "timestamp"], ignore_index=True)


def taken_back(df: pd.DataFrame, before: pd.DataFrame) -> pd.DataFrame:
    """``df`` with a row without a value for everything that ``before`` had and it has not: the store keeps what no
    file takes back. The loader keeps such a row only when a flag says why."""
    had = before[["series_id", "timestamp"]].copy()
    had["timestamp"] = pd.to_datetime(had["timestamp"], utc=True).dt.tz_localize(None)
    gone = had[~pd.MultiIndex.from_frame(had).isin(pd.MultiIndex.from_frame(df[["series_id", "timestamp"]]))]
    if gone.empty:
        return df
    out = pd.concat([df, gone.assign(value=float("nan"), quality_flag="invalid")])
    return out.sort_values(["series_id", "timestamp"], ignore_index=True)


def _meta(names: dict[str, str], published: pd.Timestamp) -> list[SeriesMeta]:
    """Of all series, also those without any row yet: a municipality with 1 to 4 permits in every year."""
    out = []
    for key in [*sorted(names), COUNTRY]:
        for variable, (title, unit, statistic) in VARIABLES.items():
            region = {"region": COUNTRY} if key == COUNTRY else {"region": f"obcina:{key}", "region_name": names[key]}
            for yearly in (False, True) if key == COUNTRY else (True,):
                extra: dict[str, object] = {"title": title, **region, "since": FIRST_YEAR[variable]}
                if key == COUNTRY:
                    extra["database"] = f"{published:%Y-%m-%d}"
                out.append(
                    SeriesMeta(
                        f"{NAME}:{key}:{variable}" + ("_year" if yearly else ""),
                        domain=DOMAIN,
                        variable=variable + ("_year" if yearly else ""),
                        unit=unit,
                        period="1 year" if yearly else "1 month",
                        statistic=statistic,
                        time_label="local_day",
                        time_source="feed",
                        extra=extra,
                    )
                )
    return out


def _state_file():
    return source_dir(NAME) / "_asked" / "asked.json"


def _state() -> dict[str, str]:
    try:
        return json.loads(_state_file().read_text("utf-8"))
    except (OSError, ValueError):
        return {}


def _acts_file():
    return source_dir(NAME) / "files" / "acts.csv.gz"


def fetch(sess: requests.Session, held: str | None) -> tuple[str, bytes | None]:
    """(date of the provider's file, the file). None in place of a file of the date we hold: its body is not read."""
    with sess.get(URL, params=ASK, stream=True, timeout=120) as r:
        if r.status_code != 200:
            raise RuntimeError(f"HTTP {r.status_code}")
        m = _DATE.search(r.headers.get("Content-Disposition") or "")
        if not m:
            raise RuntimeError(f"no date in the file's name: {r.headers.get('Content-Disposition')!r}")
        published = "-".join(m.groups())
        return published, None if published == held else r.content


def build(published: pd.Timestamp, names: dict[str, str]) -> list[str]:
    acts = pd.read_csv(_acts_file(), dtype=str, keep_default_na=False)
    df = table(dated(acts, published), published, names)
    path = out_path(NAME, "monthly")
    before = pd.read_parquet(path) if path.exists() else df.head(0)
    save_frame(taken_back(df, before), NAME, "monthly")
    write_series_meta(NAME, _meta(names, published))
    country = df[df["series_id"].str.fullmatch(rf"{NAME}:{COUNTRY}:(?!.*_year$).*")]
    save_raw(country.to_csv(index=False, date_format="%Y-%m-%d"), NAME, f"counts_{published:%Y%m%d}.csv")
    return ["monthly"]


def run(product: str, opts: Options) -> list[str]:
    """Ask once a week, then make the table. Returns the names written (in a dry run: what would be asked for)."""
    state, today = _state(), opts.today
    week = "{}-W{:02}".format(*today.isocalendar())
    due = opts.force or state.get("week") != week
    if opts.dry_run:
        return ["acts"] if due else []
    if due:
        if state.get("refused") == today.isoformat() and not opts.force:
            raise RuntimeError(f"[{NAME}] refused today ({state.get('why')}): not asked again before tomorrow")
        areas = outlines()  # before the request: without them the file is of no use
        try:
            # no repeats by the session either: one request, whatever the answer
            published, content = fetch(
                get_session(retries=0, retry_429=False), None if opts.force else state.get("published")
            )
        except (requests.RequestException, RuntimeError) as e:
            why = str(e) if isinstance(e, RuntimeError) else type(e).__name__
            updates._save_state(_state_file(), {**state, "refused": today.isoformat(), "why": why})
            raise RuntimeError(f"[{NAME}] {why}: not asked again before tomorrow") from None
        state = {**state, "week": week, "failed": ""}
        if content is not None:
            try:
                acts = reduce(read(content), areas)
                had = len(pd.read_csv(_acts_file(), usecols=["kind"])) if _acts_file().exists() else 0
                if len(acts) < updates.SHRUNK * had and not opts.force:
                    raise ValueError(f"{len(acts)} permits in place of {had}; ours are kept (--force replaces them)")
            except Exception as e:  # said again every day until the next file: the week's request is spent
                updates._save_state(_state_file(), {**state, "failed": f"the file of {published}: {e}"})
                raise
            save_raw(gzip.compress(acts.to_csv(index=False).encode(), mtime=0), NAME, "acts.csv.gz")
            state = {**state, "published": published, "built": ""}
        updates._save_state(_state_file(), state)
    if state.get("failed"):
        raise RuntimeError(f"[{NAME}] {state['failed']}")
    if not state.get("published"):
        return []
    written = []
    if state.get("built") != state["published"]:
        names = {k: name for k, (name, _) in outlines().items()}
        written = build(pd.Timestamp(state["published"]), names)
        updates._save_state(_state_file(), {**state, "built": state["published"]})
    if today - dt.date.fromisoformat(state["published"]) > STILL:
        raise RuntimeError(
            f"[{NAME}] the newest file is of {state['published']}: the provider's weekly file stands still"
        )
    return written
