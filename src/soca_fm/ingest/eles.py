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

Hours are labelled H01..H24 by local wall clock (H01 = 00:00-01:00 Europe/Ljubljana).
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
import time
import unicodedata

import numpy as np
import pandas as pd

from .common import get_session, save_frame, save_raw, write_series_meta

NAME = "eles"
DOMAIN = "energy"
DESCRIPTION = "ELES transmission grid: hourly production/offtake (actual + day-ahead forecast), NEK/thermal/hydro since 2015"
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
    "predvidena_proizvodnja": ("production_forecast", "known_future",
                               "Day-ahead forecast of production on the transmission grid"),
    "dejanska_proizvodnja": ("production_actual", "target",
                             "Actual production on the transmission grid"),
    "predviden_prevzem": ("offtake_forecast", "known_future",
                          "Day-ahead forecast of offtake from the transmission grid"),
    "dejanski_prevzem": ("offtake_actual", "target",
                         "Actual offtake from the transmission grid"),
    "nek": ("production_nuclear_nek", "past", "Production of NEK (Krsko nuclear plant, whole plant)"),
    "termo": ("production_thermal", "past", "Production of thermal plants on the transmission grid"),
    "hidro": ("production_hydro", "past", "Production of hydro plants on the transmission grid"),
}
log = logging.getLogger(__name__)


def fetch_csv(sess, start: dt.date, end: dt.date, url: str = URL, field: str = FIELD,
              header: str = "datum;ura;") -> str:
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
    form.update({"__EVENTTARGET": field + "btn_exportCSV", "__EVENTARGUMENT": "",
                 field + "pckDateFrom": f"{start:%d.%m.%Y}", field + "pckDateTo": f"{end:%d.%m.%Y}",
                 field + "pckDate": f"{start:%d.%m.%Y}"})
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
    ts = pd.DatetimeIndex(wall).tz_localize("Europe/Ljubljana", ambiguous=np.ones(len(wall), bool),
                                            nonexistent="NaT").tz_convert("UTC")
    frames = []
    for col, (var, _, _) in COLUMNS.items():
        if col not in df.columns:
            log.warning("ELES CSV lacks column %s", col)
            continue
        frames.append(pd.DataFrame({"series_id": f"eles:si:{var}", "timestamp": ts,
                                    "value": pd.to_numeric(df[col], errors="coerce").to_numpy()}))
    out = pd.concat(frames, ignore_index=True).dropna(subset=["timestamp", "value"])
    return out.drop_duplicates(["series_id", "timestamp"], keep="last")


def run_grid(sess, start: dt.date):
    end = dt.date.today() + dt.timedelta(days=2)  # forecasts reach into tomorrow
    text = fetch_csv(sess, start, end)
    save_raw(gzip.compress(text.encode("utf-8")), NAME, f"prevzem_proizvodnja_{start:%Y%m%d}_latest.csv.gz")
    df = parse_csv(text)
    log.info("eles: %d rows, %s .. %s", len(df), df["timestamp"].min(), df["timestamp"].max())
    for year, part in df.groupby(df["timestamp"].dt.year):
        save_frame(part, NAME, f"grid_hourly_{year}")
    write_series_meta(NAME, [
        {"series_id": f"eles:si:{var}", "domain": DOMAIN, "freq": "1h", "unit": "MW",
         "variable": var, "label": label, "region": "SI", "dataset": "transmission_grid",
         "site_name": "ELES transmission grid (Slovenia)",
         "csv_column": col, "covariate_type": cov,
         "timestamp_note": "UTC start of the hour; source hours H01..H24 are local wall clock",
         "provenance": "ELES d.o.o., https://www.eles.si/prevzem-in-proizvodnja (CSV export)"}
        for col, (var, cov, label) in COLUMNS.items()])


def line_slug(name: str) -> str:
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "_", s.removeprefix("dv ")).strip("_")


def parse_lines(text: str) -> pd.DataFrame:
    """Hourly flow per line; the source writes negative numbers as '-4 and lists lines without data first."""
    df = pd.read_csv(io.StringIO(text), sep=";", dtype=str)
    df = df[df["Ura"].str.fullmatch(r"H\d{2}", na=False)]
    wall = pd.to_datetime(df["Datum"], format="%d.%m.%Y") + pd.to_timedelta(df["Ura"].str[1:].astype(int) - 1, unit="h")
    ts = pd.DatetimeIndex(wall).tz_localize("Europe/Ljubljana", ambiguous=np.ones(len(wall), bool),
                                            nonexistent="NaT").tz_convert("UTC")
    out = pd.DataFrame({"series_id": "eles:line_flow:" + df["NazivDV"].map(line_slug), "timestamp": ts,
                        "value": pd.to_numeric(df["Vrednost"].str.lstrip("'"), errors="coerce"), "name": df["NazivDV"]})
    return out.dropna(subset=["timestamp", "value"]).drop_duplicates(["series_id", "timestamp"], keep="last")


def run_lines(sess):
    """Flows on single 110-400 kV lines. A closed archive: ELES serves 2015-01 to 2017-01-16 only."""
    text = fetch_csv(sess, dt.date(2015, 1, 1), dt.date.today(), LINES_URL, LINES_FIELD, "Datum;Ura;")
    save_raw(gzip.compress(text.encode("utf-8")), NAME, "pretoki_daljnovodi.csv.gz")
    df = parse_lines(text)
    names = df.drop_duplicates("series_id").set_index("series_id")["name"]
    for year, part in df.drop(columns="name").groupby(df["timestamp"].dt.year):
        save_frame(part, NAME, f"lines_hourly_{year}")
    write_series_meta(NAME, [
        {"series_id": sid, "domain": DOMAIN, "freq": "1h", "unit": "MW", "variable": "line_flow",
         "label": f"Flow on {n}", "region": "SI", "dataset": "line_flows",
         "site_name": "ELES transmission grid (Slovenia)", "voltage_kv": int(re.search(r"(\d+) kV", n).group(1)),
         "covariate_type": "past",
         "timestamp_note": "UTC start of the hour; the meaning of the sign is not documented by ELES",
         "provenance": f"ELES d.o.o., {LINES_URL} (CSV export)"} for sid, n in names.items()])


def add_arguments(p):
    p.add_argument("--what", default="grid", help="comma list of: grid, lines (closed archive, run once)")
    p.add_argument("--start", default=FIRST_DAY.isoformat(),
                   help="first local date to download (default: the first day ELES serves)")
    p.add_argument("--loop-minutes", type=float, default=None,
                   help="repeat every N minutes (e.g. 360 to follow the day-ahead forecasts)")


def run(args):
    sess = get_session()
    start = dt.date.fromisoformat(args.start)
    steps = {"grid": lambda: run_grid(sess, start), "lines": lambda: run_lines(sess)}
    while True:
        for what in args.what.split(","):
            try:
                steps[what.strip()]()
            except Exception as e:
                log.error("eles %s failed: %s", what, e)
                if not args.loop_minutes:
                    raise
        if not args.loop_minutes:
            break
        log.info("eles: next run in %.0f min", args.loop_minutes)
        time.sleep(args.loop_minutes * 60)
