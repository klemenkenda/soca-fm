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
import re
import zipfile

import pandas as pd

from .common import (RateLimiter, already_done, get_session, save_frame, save_raw,
                     write_series_meta)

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


def _slug(s) -> str:
    s = str(s).strip().lower().translate(str.maketrans("čšžćđ", "cszcd"))
    return re.sub(r"[^0-9a-z]+", "_", s).strip("_")


def parse_year(content: bytes) -> pd.DataFrame:
    with zipfile.ZipFile(io.BytesIO(content)) as z:
        n = next(x for x in z.namelist() if x.lower().endswith(".csv"))
        b = z.read(n)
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
        out.append(pd.DataFrame({"series_id": f"police:si:accidents:{_slug(cls)}", "timestamp": g.index,
                                 "value": g.values}))
    for ue, sub in acc.groupby("UpravnaEnotaStoritve"):
        g = sub.groupby("day").size()
        out.append(pd.DataFrame({"series_id": f"police:ue:{_slug(ue)}:accidents:total", "timestamp": g.index,
                                 "value": g.values}))
    res = pd.concat(out)
    # explicit zeros: every series gets every day of the year
    days = pd.date_range(acc["day"].min().replace(month=1, day=1), acc["day"].max(), freq="D")
    full = (res.set_index(["series_id", "timestamp"])["value"]
            .unstack("series_id").reindex(days).fillna(0).stack().rename("value").reset_index())
    full.columns = ["timestamp", "series_id", "value"]
    return full


def add_arguments(p):
    p.add_argument("--start-year", type=int, default=2009)
    p.add_argument("--end-year", type=int, default=dt.date.today().year)
    p.add_argument("--force", action="store_true")


def run(args):
    sess, lim = get_session(), RateLimiter(1.0)
    meta = {}
    for y in range(args.start_year, args.end_year + 1):
        name = f"accidents_{y}"
        if already_done(NAME, name) and not args.force and y < dt.date.today().year:
            continue
        with lim:
            r = sess.get(URL.format(year=y), timeout=120)
        if r.status_code == 404:
            continue
        r.raise_for_status()
        save_raw(r.content, NAME, f"pn{y}.zip")
        df = parse_year(r.content)
        save_frame(df, NAME, name)
        for sid in df["series_id"].unique():
            meta[sid] = {"series_id": sid, "domain": DOMAIN, "freq": "1D", "unit": "accidents/day",
                         "region": "SI" if sid.startswith("police:si") else sid.split(":")[2]}
    write_series_meta(NAME, meta.values())
