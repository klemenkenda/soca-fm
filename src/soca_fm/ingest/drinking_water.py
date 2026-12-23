"""Drinking water at the tap, from the national monitoring (Monitoring pitne vode, mpv.si), D-186.

The site gives one table a year since 2013, a row per sample, and a table of the current year that is renewed now and
then. A sample is of the past: it does not say whether the water is safe today.

**People.** Most samples are taken in homes, and the tables give address, name of the point, position and notes. They
are read in memory only. Kept of a sample are the supply area with its number of users, the day, the parameters and
their values; not the sample's number either. An area with fewer than ``SMALLEST`` users is not kept with its number:
its samples count for the country only.

**Units.** The tables have a row of units, but in several years it is shifted by a column (pH in µS/cm), so it is not
used. The values of the ``MAIN`` parameters are of one size in all years, and their units are written here.

**Below detection.** "<2" is kept as the value 2 with the flag ``below_detection``, never as 0; ">100" as 100 with
``above_range``. **Bacteria are another matter:** they are counted, and "<4" says that some were found, fewer than 4. Every
such sample that has a verdict in the tables (2019 to 2026) is non-compliant. It is kept as 4 with ``fewer_than`` and is
above the limit of 0. Only "<1" says none: 0 with ``below_detection`` (there is none in the tables so far). ">0" is 1.
Of several samples of an area on one day the highest measured value is kept.

Series: ``drinking_water:<area>:<parameter>`` by day of sampling, where an area has at least ``FEWEST`` days with a value;
``drinking_water:SI:<parameter>_samples`` and ``..._above`` (share above the limit in percent) by year. The site is looked at
once a month, and a table is fetched only when its name or size on the page is new.
"""

from __future__ import annotations

import csv
import datetime as dt
import gzip
import io
import json
import logging
import re
from typing import Any
from urllib.parse import urljoin

import numpy as np
import pandas as pd
import requests

from . import updates
from .common import get_session, out_path, save_frame, save_raw, source_dir, write_series_meta
from .contract import Connector, Options, Product
from .meta import SeriesMeta
from .pis_permits import taken_back

NAME = "drinking_water"
DOMAIN = "socio"
DESCRIPTION = "Drinking water at the tap: samples of the national monitoring by supply area, since 2013"
AUTH = None
SITE = "https://mpv.si"
PAGE = SITE + "/rezultati"
PROVENANCE = dict(
    publisher="Monitoring pitne vode (national monitoring of drinking water), run by the National Laboratory of Health, "
    "Environment and Food (NLZOH) for the Ministry of Health of Slovenia",
    landing=PAGE,
    endpoints=[PAGE, SITE + "/assets/docs/"],
    docs=SITE + "/porocila",
    licence="None found on mpv.si (read on 23 Dec 2026). NLZOH, which runs it, allows only personal, non-commercial use of "
    "the content of its own site",
    licence_url="https://www.nlzoh.si/nlzoh-zasebnost-in-uporaba-spletnega-mesta/",
    attribution="Vir: Monitoring pitne vode, NLZOH in Ministrstvo za zdravje; reduced and counted by the project",
    credit="Monitoring pitne vode (NLZOH, Ministry of Health)",
    notes="mpv.si has no robots.txt (404). The tables hold addresses of homes: they are never stored.",
    watch=["the terms of mpv.si: none are published"],
    checked="2026-12-23",
)

COUNTRY = "SI"
SMALLEST = 50  # users of an area; the programme itself is for areas of 50 and more
FEWEST = 5
STILL = dt.timedelta(days=550)  # the newest sample may be this old before we say that the site stands still
# parameter -> (start of its column, title, unit, limits as (from day, value)).
# Limits: annex I of the rules on drinking water (Uradni list RS 19/04, then 61/23) as the yearly reports of the monitoring and
# the tables quote them. Turbidity has none in numbers. Lead: 25 until 31 October 2013.
MAIN: dict[str, tuple[str, str, str, list[tuple[str, float]]]] = {
    "ecoli": ("escherichia coli", "E. coli in drinking water", "CFU/100mL", [("", 0)]),
    "enterococci": ("enterokoki", "Enterococci in drinking water", "CFU/100mL", [("", 0)]),
    "turbidity": ("motnost", "Turbidity of drinking water", "NTU", []),
    "nitrate": ("nitrat", "Nitrate in drinking water", "mg/L", [("", 50)]),
    "lead": ("svinec", "Lead in drinking water", "ug/L", [("", 25), ("2013-11-01", 10)]),
    "arsenic": ("arzen", "Arsenic in drinking water", "ug/L", [("", 10)]),
    "iron": ("železo", "Iron in drinking water", "ug/L", [("", 200)]),
    "manganese": ("mangan", "Manganese in drinking water", "ug/L", [("", 50)]),
    "trihalomethanes": ("trihalometani - vsota", "Trihalomethanes in drinking water, sum", "ug/L", [("", 100)]),
    "pesticides": ("pesticidi - vsota", "Pesticides in drinking water, sum", "ug/L", [("", 0.5)]),
}
# columns that are not parameters; what is not kept is named here so that it cannot pass for one
AREA_ID, AREA, USERS, DAY = ("oo id",), ("območje", "oskrb. območje", "oskrbovalno območje"), "uporabnikov", "vzorčenj"
OTHER_COLUMNS = (
    "vzorec", "skladnost", "datum", "statistična", "zdravstvena", "regija", "nuts", "upravljavec", "vodovod", "izvor",
    "priprava", "ime mesta", "naslov", "koordinat", "opomba", "število uporabnikov",
)  # fmt: skip
COLUMNS = ["area", "area_name", "users", "day", "parameter", "value", "flag"]
BACTERIA = ("escherichia coli", "enterokoki")
_LINK = re.compile(r'href="(/assets/docs/[^"]+\.(?:xlsx?|csv))"[^>]*>(.*?)</a>', re.S)
_VALUE = re.compile(r"^([<>]?)\s*(\d+(?:[.,]\d+)?)$")
log = logging.getLogger(__name__)

SPEC = Connector(
    name=NAME,
    domain=DOMAIN,
    title=DESCRIPTION,
    auth=AUTH,
    provenance=PROVENANCE,
    products=[
        Product(
            "samples",
            mode="periodic",
            every=dt.timedelta(days=1),
            job=NAME,
            title="Drinking water (national monitoring), looked at once a month",
            timeout=dt.timedelta(minutes=30),
            late=dt.timedelta(days=3),
            chunked=False,
        )
    ],
)


def listed(page: str) -> dict[int, dict[str, str]]:
    """year -> {url, sign} of the tables on the page of results; ``sign`` changes when the table does."""
    out: dict[int, dict[str, str]] = {}
    for href, text in _LINK.findall(page):
        years = re.findall(r"20[1-9]\d", href.rsplit("/", 1)[-1])
        if not years:
            raise ValueError(f"a table without a year in its name: {href.rsplit('/', 1)[-1]}")
        said = " ".join(re.sub(r"<[^>]*>", " ", text).split())
        out[int(years[-1])] = {"url": urljoin(SITE, href), "sign": f"{href} | {said}"}
    if not out:
        raise ValueError("no table on the page of results")
    return out


def rows_of(content: bytes) -> list[list[Any]]:
    """The largest sheet of a workbook, or a table separated by semicolons."""
    if content[:2] == b"PK" or content[:4] == b"\xd0\xcf\x11\xe0":
        from python_calamine import CalamineWorkbook

        book = CalamineWorkbook.from_filelike(io.BytesIO(content))
        return max((book.get_sheet_by_name(n).to_python() for n in book.sheet_names), key=len)
    return list(csv.reader(io.StringIO(content.decode("utf-8-sig")), delimiter=";"))


def _head(cell: Any) -> str:
    return " ".join(str(cell).replace("Â°", "°").split()).lower()


def day_of(cell: Any) -> str | None:
    if isinstance(cell, dt.date):  # also a datetime
        return cell.isoformat()[:10]
    if isinstance(cell, (int, float)):
        return (dt.date(1899, 12, 30) + dt.timedelta(int(cell))).isoformat() if 36526 < cell < 73050 else None
    for form in ("%Y-%m-%d", "%d.%m.%Y"):
        try:
            return dt.datetime.strptime(str(cell).strip()[:10], form).date().isoformat()
        except ValueError:
            pass
    return None


def _number(cell: Any) -> float | None:
    try:
        return float(str(cell).strip().replace(",", "."))
    except ValueError:
        return None


def reduce(rows: list[list[Any]], year: int) -> pd.DataFrame:
    """Of a table with a row per sample: ``COLUMNS``, one row per value, and nothing that leads to a home."""
    head = [_head(c) for c in rows[0]]

    def column(*names: str) -> int | None:
        return next((i for i, h in enumerate(head) if h in names), None)

    area, key = column(*AREA), column(*AREA_ID)
    users = next((i for i, h in enumerate(head) if h.endswith(USERS)), None)
    day = next((i for i, h in enumerate(head) if DAY in h), None)
    if area is None or users is None or day is None:
        raise ValueError(f"the table of {year} has other columns than we know")
    known = (*AREA, *AREA_ID)
    values = [
        i
        for i, h in enumerate(head)
        if h and h not in known and i not in (users, day) and not h.startswith(OTHER_COLUMNS)
    ]
    missing = [p for p, (start, *_) in MAIN.items() if start not in {_column(head[i]) for i in values}]
    if missing:
        log.warning("[%s] %s: no column of %s", NAME, year, ", ".join(missing))
    out, dropped, elsewhere = [], 0, 0
    for r in rows[1:]:
        when = day_of(r[day])
        if when is None:  # the rows of units and limits
            dropped += 1
            continue
        if when[:4] != str(year):
            elsewhere += 1
            continue
        n = _number(r[users])
        number = _number(r[key]) if key is not None else None
        for i in values:
            m = _VALUE.match(str(r[i]).strip()) if i < len(r) else None
            if m:
                value, flag = _reading(m[1], float(m[2].replace(",", ".")), _column(head[i]))
                out.append(
                    ("" if number is None else str(int(number)), " ".join(str(r[area]).split()), n, when,
                     _column(head[i]), value, flag)
                )  # fmt: skip
    if elsewhere:
        log.warning("[%s] %s: %d samples of another year, left out", NAME, year, elsewhere)
    if dropped > 10:
        raise ValueError(f"{dropped} rows without a day in the table of {year}")
    df = pd.DataFrame(out, columns=COLUMNS)
    small = ~(df["users"] >= SMALLEST)  # also where the number of users is not known
    df.loc[small, ["area", "area_name"]] = ""
    df.loc[small, "users"] = np.nan
    return df


def _reading(sign: str, number: float, column: str) -> tuple[float, str]:
    """(value, flag) of what a cell says."""
    if column in BACTERIA:
        if sign == "<":
            return (0.0, "below_detection") if number <= 1 else (number, "fewer_than")
        return (max(number, 1.0), "above_range") if sign else (number, "")
    return number, {"<": "below_detection", ">": "above_range"}.get(sign, "")


def _column(head: str) -> str:
    """The parameter's column without what differs between the years."""
    return "escherichia coli" if head.startswith("escherichia coli") else head


def joined(df: pd.DataFrame) -> pd.DataFrame:
    """With the number of the area for the years 2013 and 2014, which have only its name: where one area has that name."""
    names = df[df["area"] != ""].groupby(df["area_name"].str.lower())["area"].agg(lambda s: set(s))
    one = {k: next(iter(v)) for k, v in names.items() if len(v) == 1 and k}
    without = (df["area"] == "") & (df["area_name"] != "")
    df = df.copy()
    df.loc[without, "area"] = df.loc[without, "area_name"].str.lower().map(one).fillna("")
    lost = without & (df["area"] == "")
    if lost.any():
        log.info("[%s] %d values of areas whose number is not known: for the country only", NAME, int(lost.sum()))
    return df


def limit(parameter: str, day: pd.Series) -> pd.Series:
    out = pd.Series(np.nan, index=day.index)
    for since, value in MAIN[parameter][3]:
        out[day >= since] = value
    return out


def table(df: pd.DataFrame, partial: int) -> pd.DataFrame:
    """All rows of the store. ``partial``: the year whose table is not whole yet."""
    out = []
    for p, (start, _, _, limits_) in MAIN.items():
        a = df[df["parameter"] == start]
        years = a["day"].str[:4]
        by_year = a.groupby(years)["value"].size()
        parts = {f"{COUNTRY}:{p}_samples": by_year}
        if limits_:
            # a value below a detection limit that is itself above the limit says nothing: it is not counted as above
            above = (a["value"] > limit(p, a["day"])) & (a["flag"] != "below_detection")
            parts[f"{COUNTRY}:{p}_above"] = (100 * above.groupby(years).mean()).round(3)
        for key, s in parts.items():
            t = pd.to_datetime(s.index + "-01-01")
            flag = np.where(t.year == partial, "provisional", None)
            out.append(
                pd.DataFrame({"timestamp": t, "series_id": f"{NAME}:{key}", "value": s.values, "quality_flag": flag})
            )
        a = a[a["area"] != ""]
        # the highest measured value of the day; one below detection only when nothing was measured
        a = a.assign(low=a["flag"] == "below_detection").sort_values(["low", "value"], ascending=[True, False])
        a = a.drop_duplicates(["area", "day"])
        a = a[a.groupby("area")["day"].transform("size") >= FEWEST]
        out.append(
            pd.DataFrame(
                {
                    "timestamp": pd.to_datetime(a["day"]),
                    "series_id": NAME + ":" + a["area"] + ":" + p,
                    "value": a["value"],
                    "quality_flag": a["flag"].replace("", None),
                }
            )
        )
    res = pd.concat([x.astype({"value": float, "quality_flag": object}) for x in out if len(x)], ignore_index=True)
    return res.sort_values(["series_id", "timestamp"], ignore_index=True)


def _meta(df: pd.DataFrame, keys: set[str]) -> list[SeriesMeta]:
    newest = df[df["area"] != ""].sort_values("day").drop_duplicates("area", keep="last").set_index("area")
    out = []
    for key in sorted(keys):
        _, area, variable = key.split(":")
        p, _, kind = variable.partition("_") if area == COUNTRY else (variable, "", "")
        title, unit = MAIN[p][1], MAIN[p][2]
        extra: dict[str, object] = {"title": title}
        if area == COUNTRY:
            extra |= {"region": COUNTRY}
            unit = "samples" if kind == "samples" else "%"
            extra["title"] = title + (
                ": samples in the year" if kind == "samples" else ": share of samples above the limit"
            )
        else:
            extra |= {"region": f"supply_area:{area}", "region_name": newest.at[area, "area_name"]}
            extra["users"] = int(newest.at[area, "users"])
        out.append(
            SeriesMeta(
                key,
                domain=DOMAIN,
                variable=variable,
                unit=unit,
                period="1 year" if area == COUNTRY else "1 day",
                statistic={"samples": "sum", "above": "mean"}.get(kind, "maximum"),
                time_label="local_day",
                time_source="feed",
                extra=extra,
            )
        )
    return out


def _state_file():
    return source_dir(NAME) / "_asked" / "asked.json"


def _state() -> dict[str, Any]:
    try:
        return json.loads(_state_file().read_text("utf-8"))
    except (OSError, ValueError):
        return {}


def _reduced(year: int):
    return source_dir(NAME) / "files" / f"samples_{year}.csv.gz"


def _get(sess: requests.Session, url: str) -> bytes:
    with sess.get(url, timeout=120) as r:
        if r.status_code != 200:
            raise RuntimeError(f"HTTP {r.status_code}")
        return r.content


def build(years: list[int]) -> str:
    """Make the series from the reduced tables. Returns the day of the newest sample."""
    parts = [pd.read_csv(_reduced(y), dtype={"area": str, "area_name": str, "flag": str}, keep_default_na=False,
                         na_values={"users": [""]}) for y in years]  # fmt: skip
    df = joined(pd.concat(parts, ignore_index=True))
    newest = df["day"].max()
    partial = int(newest[:4]) if newest[5:] < "12-01" else 0
    res = table(df, partial)
    path = out_path(NAME, "samples")
    before = pd.read_parquet(path) if path.exists() else res.head(0)
    save_frame(taken_back(res, before), NAME, "samples")
    write_series_meta(NAME, _meta(df, set(res["series_id"])))
    log.info("[%s] %d series, %d rows, newest sample %s", NAME, res["series_id"].nunique(), len(res), newest)
    return newest


def run(product: str, opts: Options) -> list[str]:
    """Look at the page once a month, fetch the tables that are new or changed, then make the series."""
    state, today = _state(), opts.today
    due = opts.force or state.get("month") != today.isoformat()[:7]
    if opts.dry_run:
        return ["results"] if due else []
    held: dict[str, str] = dict(state.get("tables", {}))
    if due:
        if state.get("refused") == today.isoformat() and not opts.force:
            raise RuntimeError(f"[{NAME}] refused today ({state.get('why')}): not asked again before tomorrow")
        sess = get_session(retries=0, retry_429=False)
        failed = []
        try:
            for year, t in sorted(listed(_get(sess, PAGE).decode("utf-8", "replace")).items()):
                if held.get(str(year)) == t["sign"] and _reduced(year).exists() and not opts.force:
                    continue
                content = _get(sess, t["url"])
                try:
                    df = reduce(rows_of(content), year)
                    had = len(pd.read_csv(_reduced(year), usecols=["day"])) if _reduced(year).exists() else 0
                    if len(df) < updates.SHRUNK * had and not opts.force:
                        raise ValueError(f"{len(df)} values in place of {had}; ours are kept (--force replaces them)")
                except Exception as e:  # said again every day of the month; the other years go on
                    failed.append(f"the table of {year}: {e}")
                else:
                    save_raw(gzip.compress(df.to_csv(index=False).encode(), mtime=0), NAME, _reduced(year).name)
                held[str(year)] = t["sign"]
                state = {**state, "tables": held, "built": ""}
                updates._save_state(_state_file(), state)
        except (requests.RequestException, RuntimeError, ValueError) as e:
            why = type(e).__name__ if isinstance(e, requests.RequestException) else str(e)
            updates._save_state(_state_file(), {**state, "refused": today.isoformat(), "why": why})
            raise RuntimeError(f"[{NAME}] {why}: not asked again before tomorrow") from None
        state = {**state, "month": today.isoformat()[:7], "failed": "; ".join(failed)}
        updates._save_state(_state_file(), state)
    written = []
    years = [int(y) for y in held if _reduced(int(y)).exists()]
    if years and not state.get("built"):
        state = {**state, "newest": build(years), "built": today.isoformat()}
        updates._save_state(_state_file(), state)
        written = ["samples"]
    if state.get("failed"):
        raise RuntimeError(f"[{NAME}] {state['failed']}")
    if state.get("newest") and today - dt.date.fromisoformat(state["newest"]) > STILL:
        raise RuntimeError(f"[{NAME}] the newest sample is of {state['newest']}: the site stands still")
    return written
