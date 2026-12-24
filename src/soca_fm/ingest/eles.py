"""ELES (Slovenian TSO): hourly production and offtake on the transmission grid.

Source page: https://www.eles.si/prevzem-in-proizvodnja ("Prevzem in proizvodnja na
prenosnem omrezju"). The page's "IZVOZI V CSV" button is an ASP.NET postback with a
date range; the whole history (from 2014-12-31) comes back in one ~2 MB CSV in about a
second, so every run simply re-downloads everything. No auth.

CSV columns (MW, hourly mean):
  predvidena_proizvodnja  production forecast (day-ahead)   -> production_forecast
  dejanska_proizvodnja    actual production                 -> production_actual
  predviden_prevzem       offtake forecast (day-ahead)      -> offtake_forecast
  dejanski_prevzem        actual offtake                    -> offtake_actual
  nek / termo / hidro     production of NEK (Krsko nuclear), thermal, hydro
"Production" covers ONLY units connected directly to the transmission grid (including
the Avce pumped-storage plant); small hydro, solar etc. on the distribution grid are not
in it. "Offtake" (prevzem) is what the transmission grid delivers to the distribution
grid and directly connected customers. NEK is the whole plant (half of its output
belongs to Croatia). The forecast columns already hold the next day, so a daily run
picks up a known-future forecast.

Hours are labelled H01..H24 by local wall clock of Slovenia (H01 = 00:00-01:00).
On the spring DST day H03 is absent; on the autumn day ELES gives a single 02:00 hour
(we read it as the CEST one), so that day has 24 rows, not 25. Timestamps are stored as
the UTC start of the hour. A few rows are short (trailing values missing); missing
values are left out.
"""

from __future__ import annotations

import datetime as dt
import gzip
import html
import io
import logging
import re
import unicodedata

import pandas as pd

from . import timeutil
from .chunks import Chunk, plan_years, run_chunks
from .common import save_frame, save_raw, source_dir, write_series_meta
from .contract import Alias, Connector, Download, Options, Product
from .http import calm_session
from .meta import SeriesMeta

NAME = "eles"
DOMAIN = "energy"
DESCRIPTION = (
    "ELES transmission grid: hourly production/offtake (actual + day-ahead forecast), NEK/thermal/hydro since 2015"
)
AUTH = None
PROVENANCE = dict(
    publisher="ELES, d.o.o. (Slovenian electricity transmission system operator)",
    landing="https://www.eles.si/prevzem-in-proizvodnja",
    endpoints=["https://www.eles.si/prevzem-in-proizvodnja", "https://www.eles.si/obratovanje-prenosnega-omrezja"],
    licence="not stated by the publisher",
    licence_url="https://www.eles.si/prevzem-in-proizvodnja",
    attribution="Vir: ELES, d.o.o., https://www.eles.si",
    notes="No licence or re-use terms found on eles.si. Treated as research use with attribution; ask ELES "
    "before redistributing the data.",
    watch=["no licence stated: research use with attribution; ask ELES before redistributing"],
    checked="2026-12-19",
)

URL = "https://www.eles.si/prevzem-in-proizvodnja"
FIELD = "dnn$ctr1215$View$ctl00$"
LINES_URL = "https://www.eles.si/obratovanje-prenosnega-omrezja"
LINES_FIELD = "dnn$ctr1213$View$ctl00$"
FIRST_DAY = dt.date(2014, 12, 31)
COLUMNS = {  # csv column -> (variable, covariate_type, label)
    "predvidena_proizvodnja": (
        "production_forecast",
        "known_future",
        "Day-ahead forecast of production on the transmission grid",
    ),
    "dejanska_proizvodnja": ("production_actual", "target", "Actual production on the transmission grid"),
    "predviden_prevzem": (
        "offtake_forecast",
        "known_future",
        "Day-ahead forecast of offtake from the transmission grid",
    ),
    "dejanski_prevzem": ("offtake_actual", "target", "Actual offtake from the transmission grid"),
    "nek": ("production_nuclear_nek", "past", "Production of NEK (Krško nuclear plant, whole plant)"),
    "termo": ("production_thermal", "past", "Production of thermal plants on the transmission grid"),
    "hidro": ("production_hydro", "past", "Production of hydro plants on the transmission grid"),
}
LINES_FIRST = dt.date(2015, 1, 1)
LINES_YEARS = range(2014, 2018)  # the closed archive: 2015-01-01 local (2014-12-31 UTC) to 2017-01-16
# MW by voltage (kV), well above what one line carries: the highest flows of the archive are 98, 330 and 1272
LINE_LIMIT = {110: 250, 220: 500, 400: 2000}
STATION = "ELES transmission grid (Slovenia)"
REFRESH_OPEN = dt.timedelta(hours=5)  # the service runs every 6 hours and downloads the whole history each time
log = logging.getLogger(__name__)

SPEC = Connector(
    name=NAME,
    domain=DOMAIN,
    title=DESCRIPTION,
    auth=AUTH,
    provenance=PROVENANCE,
    products=[
        Product(
            "grid",
            mode="periodic",
            every=dt.timedelta(minutes=360),
            job="eles",
            title="ELES grid: load, production, exchange",
            timeout=dt.timedelta(minutes=360),
        ),
        Product("lines", mode="import"),  # closed archive of line flows, run once
    ],
    default=("grid",),
    aliases=[
        Alias("--what", to="product"),  # grid, lines
        Alias("--loop-minutes", to="every"),
    ],
    # the commands of the scheduler's download queue
    downloads=[
        Download("--what grid,lines", queue="noauth:stats_energy"),
    ],
)


def fetch_csv(
    sess, start: dt.date, end: dt.date, url: str = URL, field: str = FIELD, header: str = "datum;ura;"
) -> str:
    """Run the page's CSV export for [start, end] (inclusive local dates)."""
    r = sess.get(url, timeout=60)
    r.raise_for_status()
    form = {}
    for tag in re.findall(r"<input[^>]+type=\"hidden\"[^>]*>", r.text):
        name = re.search(r'name="([^"]+)"', tag)
        value = re.search(r'value="([^"]*)"', tag)
        if name:
            form[name.group(1)] = html.unescape(value.group(1)) if value else ""
    if "__VIEWSTATE" not in form:
        raise RuntimeError("ELES page layout changed: no __VIEWSTATE form field")
    form.update(
        {
            "__EVENTTARGET": field + "btn_exportCSV",
            "__EVENTARGUMENT": "",
            field + "pckDateFrom": f"{start:%d.%m.%Y}",
            field + "pckDateTo": f"{end:%d.%m.%Y}",
            field + "pckDate": f"{start:%d.%m.%Y}",
        }
    )
    r = sess.post(url, data=form, timeout=300)
    r.raise_for_status()
    text = r.content.decode("utf-8-sig")
    if not text.startswith(header):
        raise RuntimeError("ELES export did not return the expected CSV (got %r...)" % text[:60])
    return text


def parse_csv(text: str) -> pd.DataFrame:
    """ELES CSV -> tidy (series_id, timestamp UTC hour start, value)."""
    df = pd.read_csv(io.StringIO(text), sep=";", dtype=str)
    df = df[df["ura"].str.fullmatch(r"H\d{2}", na=False)]
    hour = df["ura"].str[1:].astype(int) - 1
    wall = pd.to_datetime(df["datum"], format="%d.%m.%Y") + pd.to_timedelta(hour, unit="h")
    # the single 02:00 hour of the autumn day is read as the summer-time one; the skipped hour gives no time
    ts = timeutil.local_to_utc(pd.DatetimeIndex(wall), ambiguous="first", nonexistent="NaT")
    frames = []
    for col, (var, _, _) in COLUMNS.items():
        if col not in df.columns:
            log.warning("ELES CSV lacks column %s", col)
            continue
        frames.append(
            pd.DataFrame(
                {
                    "series_id": f"eles:si:{var}",
                    "timestamp": ts,
                    "value": pd.to_numeric(df[col], errors="coerce").to_numpy(),
                }
            )
        )
    out = pd.concat(frames, ignore_index=True).dropna(subset=["timestamp", "value"])
    return out.drop_duplicates(["series_id", "timestamp"], keep="last")


def line_slug(name: str) -> str:
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "_", s.removeprefix("dv ")).strip("_")


def parse_lines(text: str) -> pd.DataFrame:
    """Hourly flow per line; the source writes negative numbers as '-4 and lists lines without data first."""
    df = pd.read_csv(io.StringIO(text), sep=";", dtype=str)
    df = df[df["Ura"].str.fullmatch(r"H\d{2}", na=False)]
    wall = pd.to_datetime(df["Datum"], format="%d.%m.%Y") + pd.to_timedelta(df["Ura"].str[1:].astype(int) - 1, unit="h")
    ts = timeutil.local_to_utc(pd.DatetimeIndex(wall), ambiguous="first", nonexistent="NaT")  # as parse_csv
    out = pd.DataFrame(
        {
            "series_id": "eles:line_flow:" + df["NazivDV"].map(line_slug),
            "timestamp": ts,
            "value": pd.to_numeric(df["Vrednost"].str.lstrip("'"), errors="coerce"),
            "name": df["NazivDV"],
        }
    )
    out = out.dropna(subset=["timestamp", "value"]).drop_duplicates(["series_id", "timestamp"], keep="last")
    return out.assign(quality_flag=line_flags(out))


def line_flags(df: pd.DataFrame) -> pd.Series:
    """``invalid`` where one line would carry more than any line can (hours of -5,000,000 MW in the archive)."""
    kv = pd.to_numeric(df["series_id"].str.extract(r"^eles:line_flow:(\d+)_kv_", expand=False))
    bad = df["value"].abs() > kv.map(LINE_LIMIT)
    return pd.Series(None, index=df.index, dtype=object).mask(bad, "invalid")


def flag_lines() -> int:
    """Give the files of the closed archive on disk their flags; the values stay. Files that have them are left
    alone. Returns how many values are flagged ``invalid`` in the files written."""
    n = 0
    for path in sorted(source_dir(NAME).glob("lines_hourly_*.parquet")):
        df = pd.read_parquet(path)
        flags = line_flags(df)
        if flags.notna().any() and "quality_flag" not in df:
            save_frame(df.assign(quality_flag=flags), NAME, path.stem)
            n += int(flags.notna().sum())
    return n


def grid_meta() -> list[SeriesMeta]:
    return [
        SeriesMeta(
            f"eles:si:{var}",
            domain=DOMAIN,
            station_name=STATION,
            variable=var,
            unit="MW",
            period="1 hour",
            statistic="mean",
            time_label="period_start",
            time_source="feed",
            aliases={"site_name": "station_name"},
            extra={
                "freq": "1h",
                "label": label,
                "region": "SI",
                "dataset": "transmission_grid",
                "csv_column": col,
                "covariate_type": cov,
                "timestamp_note": "UTC start of the hour; source hours H01..H24 are local wall clock",
                "provenance": "ELES d.o.o., https://www.eles.si/prevzem-in-proizvodnja (CSV export)",
            },
        )
        for col, (var, cov, label) in COLUMNS.items()
    ]


def lines_meta(names: dict[str, str]) -> list[SeriesMeta]:
    return [
        SeriesMeta(
            sid,
            domain=DOMAIN,
            station_name=STATION,
            variable="line_flow",
            unit="MW",
            period="1 hour",
            time_label="period_start",
            time_source="feed",
            aliases={"site_name": "station_name"},
            extra={
                "freq": "1h",
                "label": f"Flow on {n}",
                "region": "SI",
                "dataset": "line_flows",
                "voltage_kv": int(re.search(r"(\d+) kV", n).group(1)),
                "covariate_type": "past",
                "timestamp_note": "UTC start of the hour; the meaning of the sign is not documented by ELES",
                "provenance": f"ELES d.o.o., {LINES_URL} (CSV export)",
            },
        )
        for sid, n in names.items()
    ]


def plan(product: str, opts: Options) -> list[Chunk]:
    """``grid``: one file per year from ``--start`` to two days ahead (forecasts reach tomorrow). Every run
    downloads the whole history again, so every year is open. ``lines``: the four years of a closed archive."""
    if product == "lines":
        return [Chunk(f"lines_hourly_{y}", dt.date(y, 1, 1), dt.date(y, 12, 31), False, y) for y in LINES_YEARS]
    start, end = opts.start or FIRST_DAY, opts.end or opts.today + dt.timedelta(days=2)
    return plan_years(start, end, name=lambda a, b, is_open: f"grid_hourly_{a.year}", open_last=10**6, today=opts.today)


def run(product: str, opts: Options) -> list[str]:
    """One request gives every year; ``fetch_one`` makes it once and hands out the years."""
    chunks = plan(product, opts)
    once: dict = {}

    def export() -> dict:
        if "error" in once:
            raise once["error"]
        if "parts" in once:
            return once
        try:
            sess = calm_session()
            if product == "lines":
                text = fetch_csv(sess, LINES_FIRST, opts.today, LINES_URL, LINES_FIELD, "Datum;Ura;")
                save_raw(gzip.compress(text.encode("utf-8")), NAME, "pretoki_daljnovodi.csv.gz")
                df = parse_lines(text)
                once["names"] = df.drop_duplicates("series_id").set_index("series_id")["name"].to_dict()
                df = df.drop(columns="name")
            else:
                start = opts.start or FIRST_DAY
                text = fetch_csv(sess, start, opts.end or opts.today + dt.timedelta(days=2))
                save_raw(gzip.compress(text.encode("utf-8")), NAME, f"prevzem_proizvodnja_{start:%Y%m%d}_latest.csv.gz")
                df = parse_csv(text)
                log.info("eles: %d rows, %s .. %s", len(df), df["timestamp"].min(), df["timestamp"].max())
        except Exception as e:  # the other years of this run get the same answer
            once["error"] = e
            raise
        once["parts"] = {int(y): part for y, part in df.groupby(df["timestamp"].dt.year)}
        return once

    names = run_chunks(
        NAME, chunks, lambda c: export()["parts"].get(int(c.name[-4:])), opts, refresh_open_after=REFRESH_OPEN
    )
    if names and not opts.dry_run:
        write_series_meta(NAME, lines_meta(once["names"]) if product == "lines" else grid_meta())
    return names
