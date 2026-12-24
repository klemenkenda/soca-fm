"""Slovenian police traffic-accident records (policija.si open data), no auth.

  https://www.policija.si/baza/pn<YYYY>.zip   (2009→, one CSV per year, cp1250, ';')
Rows are persons involved; accidents are identified by ZaporednaStevilkaPN within
a year. Aggregated to DAILY counts:
  police:si:accidents:<class>     national, per severity class (KlasifikacijaNesrece)
  police:si:accidents:total
  police:ue:<UE>:accidents:total  per administrative unit (UpravnaEnotaStoritve)
Raw zips are kept. Licence: open data, attribution (Policija RS).
"""

from __future__ import annotations

import datetime as dt
import io
import logging
import zipfile

import pandas as pd

from . import limits
from .chunks import Chunk, run_chunks
from .common import RateLimiter, save_raw, write_series_meta
from .contract import Alias, Connector, Download, Options, Product
from .http import calm_session
from .meta import SeriesMeta, period
from .textutil import slug

NAME = "police_accidents"
DOMAIN = "mobility"
DESCRIPTION = "Police traffic accidents 2009→ → daily counts by severity (national) and per administrative unit"
AUTH = None
PROVENANCE = dict(
    publisher="Policija (Ministrstvo za notranje zadeve, Slovenian Police)",
    landing="https://podatki.gov.si/dataset/mnzpprometne-nesrece-od-leta-2009-dalje",
    endpoints=["https://www.policija.si/baza/pn<YYYY>.zip"],
    licence="CC BY 4.0 (OPSI: 'Priznanje avtorstva', no restrictions, cite the source)",
    licence_url="https://podatki.gov.si/dataset/mnzpprometne-nesrece-od-leta-2009-dalje",
    attribution="Vir: Policija RS, Prometne nesreče od leta 2009 dalje (OPSI, CC BY 4.0)",
    checked="2026-12-19",
)

URL = "https://www.policija.si/baza/pn{year}.zip"
log = logging.getLogger(__name__)


FIRST_YEAR = 2009
SETTLE = dt.timedelta(days=120)  # the police publish a year months later (in December 2026: up to June)
REFRESH_OPEN = dt.timedelta(hours=1)  # the current year: at every run (a run within the hour is the same run)

SPEC = Connector(
    name=NAME,
    domain=DOMAIN,
    title=DESCRIPTION,
    auth=AUTH,
    provenance=PROVENANCE,
    products=[Product("accidents", mode="backfill")],
    aliases=[Alias("--start-year", to="start", year=True), Alias("--end-year", to="end", year=True)],
    # the commands of the scheduler's download queue
    downloads=[
        Download("", queue="noauth:stats_energy"),
    ],
)


def _slug(s) -> str:
    return slug(s, letters="ascii")


def parse_year(content: bytes) -> pd.DataFrame:
    with zipfile.ZipFile(io.BytesIO(content)) as z:
        n = next(x for x in z.namelist() if x.lower().endswith(".csv"))
        b = limits.member(z, n)
    try:
        text = b.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = b.decode("cp1250")
    df = pd.read_csv(io.StringIO(text), sep=";", dtype=str)
    acc = df.drop_duplicates("ZaporednaStevilkaPN")
    acc = acc.assign(day=pd.to_datetime(acc["DatumPN"], format="%d.%m.%Y", errors="coerce")).dropna(subset=["day"])
    out = []
    g = acc.groupby("day").size()
    out.append(pd.DataFrame({"series_id": "police:si:accidents:total", "timestamp": g.index, "value": g.values}))
    for cls, sub in acc.groupby("KlasifikacijaNesrece"):
        g = sub.groupby("day").size()
        out.append(
            pd.DataFrame({"series_id": f"police:si:accidents:{_slug(cls)}", "timestamp": g.index, "value": g.values})
        )
    for ue, sub in acc.groupby("UpravnaEnotaStoritve"):
        g = sub.groupby("day").size()
        out.append(
            pd.DataFrame(
                {"series_id": f"police:ue:{_slug(ue)}:accidents:total", "timestamp": g.index, "value": g.values}
            )
        )
    res = pd.concat(out)
    # explicit zeros: every series gets every day of the year
    days = pd.date_range(acc["day"].min().replace(month=1, day=1), acc["day"].max(), freq="D")
    full = (
        res.set_index(["series_id", "timestamp"])["value"]
        .unstack("series_id")
        .reindex(days)
        .fillna(0)
        .stack()
        .rename("value")
        .reset_index()
    )
    full.columns = ["timestamp", "series_id", "value"]
    return full


def plan(product: str, opts: Options) -> list[Chunk]:
    """One file per year, ``accidents_<year>``. The current year (and any later one asked for) is open:
    the police add to it, so it is fetched again at every run; earlier years once."""
    first = (opts.start or dt.date(FIRST_YEAR, 1, 1)).year
    last = (opts.end or dt.date(opts.today.year, 12, 31)).year
    return [
        Chunk(f"accidents_{y}", dt.date(y, 1, 1), dt.date(y, 12, 31), open=y >= opts.today.year, item=y, settle=SETTLE)
        for y in range(first, last + 1)
    ]


def run(product: str, opts: Options) -> list[str]:
    sess, lim = calm_session(), RateLimiter(1.0)
    meta: dict[str, SeriesMeta] = {}

    def fetch_one(c: Chunk):
        with lim:
            r = sess.get(URL.format(year=c.item), timeout=120)
        if r.status_code == 404:
            return None
        r.raise_for_status()
        save_raw(r.content, NAME, f"pn{c.item}.zip")
        return parse_year(r.content)

    def after(c: Chunk, df):
        for sid in df["series_id"].unique():
            national = sid.startswith("police:si")
            meta[sid] = SeriesMeta(
                sid,
                domain=DOMAIN,
                unit="accidents/day",
                period=period("1D"),
                statistic="sum",
                time_label="local_day",
                time_source="feed",
                extra={"freq": "1D", "region": "SI" if national else sid.split(":")[2]},
            )

    try:
        return run_chunks(NAME, plan(product, opts), fetch_one, opts, refresh_open_after=REFRESH_OPEN, after=after)
    finally:
        if not opts.dry_run:
            write_series_meta(NAME, meta.values())
