"""Slovenian calendar covariates (known-future): public holidays, work-free days,
weekends, DST state, Easter-relative days. Computed locally — no API.

Legal basis: Zakon o praznikih in dela prostih dnevih (ZPDPD).
- 2 January was NOT work-free 2013–2016 (ZPDPD-C) and again work-free from 2017.
- 14 August (dan solidarnosti) is a public holiday from 2023, not work-free.
- Some holidays (e.g. 15 Sept, 25 Oct, 23 Nov, 23 Sept, 17 Aug) are public holidays
  but not work-free; they are listed with work_free=False.
School holidays vary by year/region and come from a separate source (see
docs/DATA_SOURCES.md).

Output: raw/calendar/calendar_daily.* with one row per (series_id, date):
  cal:si:work_free, cal:si:public_holiday, cal:si:weekend, cal:si:dst,
  cal:si:days_to_easter
"""
from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

import pandas as pd

from .common import save_frame, write_series_meta

NAME = "calendar"
DOMAIN = "calendar"
DESCRIPTION = "Slovenian public holidays, work-free days, weekends, DST (computed locally)"
AUTH = None

TZ = ZoneInfo("Europe/Ljubljana")


def easter(year: int) -> dt.date:
    """Gregorian Easter Sunday (Anonymous Gregorian algorithm)."""
    a = year % 19
    b, c = divmod(year, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month, day = divmod(h + l - 7 * m + 114, 31)
    return dt.date(year, month, day + 1)


def holidays(year: int) -> list[tuple[dt.date, str, bool]]:
    """[(date, name, work_free)] for one year (1992+)."""
    E = easter(year)
    hs = [
        (dt.date(year, 1, 1), "novo leto", True),
        (dt.date(year, 1, 2), "novo leto (2. jan)", not (2013 <= year <= 2016)),
        (dt.date(year, 2, 8), "Prešernov dan", True),
        (E, "velikonočna nedelja", True),
        (E + dt.timedelta(days=1), "velikonočni ponedeljek", True),
        (dt.date(year, 4, 27), "dan upora proti okupatorju", True),
        (dt.date(year, 5, 1), "praznik dela", True),
        (dt.date(year, 5, 2), "praznik dela (2. maj)", True),
        (E + dt.timedelta(days=49), "binkoštna nedelja", True),
        (dt.date(year, 6, 25), "dan državnosti", True),
        (dt.date(year, 8, 15), "Marijino vnebovzetje", True),
        (dt.date(year, 10, 31), "dan reformacije", True),
        (dt.date(year, 11, 1), "dan spomina na mrtve", True),
        (dt.date(year, 12, 25), "božič", True),
        (dt.date(year, 12, 26), "dan samostojnosti in enotnosti", True),
        # public holidays that are not work-free
        (dt.date(year, 6, 8), "dan Primoža Trubarja", False) if year >= 2010 else None,
        (dt.date(year, 8, 17), "združitev prekmurskih Slovencev", False) if year >= 2006 else None,
        (dt.date(year, 9, 15), "vrnitev Primorske", False) if year >= 2005 else None,
        (dt.date(year, 9, 23), "dan slovenskega športa", False) if year >= 2020 else None,
        (dt.date(year, 10, 25), "dan suverenosti", False) if year >= 2015 else None,
        (dt.date(year, 11, 23), "dan Rudolfa Maistra", False) if year >= 2005 else None,
        (dt.date(year, 8, 14), "dan solidarnosti", False) if year >= 2023 else None,
    ]
    return [h for h in hs if h]


def build(start: dt.date, end: dt.date) -> pd.DataFrame:
    days = pd.date_range(start, end, freq="D")
    hol: dict[dt.date, bool] = {}
    for y in range(start.year, end.year + 1):
        for d, _, wf in holidays(y):
            hol[d] = hol.get(d, False) or wf
    rows = []
    for ts in days:
        d = ts.date()
        weekend = d.weekday() >= 5
        noon = dt.datetime(d.year, d.month, d.day, 12, tzinfo=TZ)
        dst = bool(noon.dst())
        e = easter(d.year)
        vals = {
            "public_holiday": d in hol,
            "work_free": weekend or hol.get(d, False),
            "weekend": weekend,
            "dst": dst,
            "days_to_easter": (e - d).days,
        }
        for k, v in vals.items():
            rows.append(("cal:si:" + k, ts, float(v)))
    return pd.DataFrame(rows, columns=["series_id", "timestamp", "value"])


def add_arguments(p):
    p.add_argument("--start", default="1990-01-01")
    p.add_argument("--end", default=f"{dt.date.today().year + 2}-12-31",
                   help="calendar is known-future: default extends 2 years ahead")


def run(args):
    start, end = dt.date.fromisoformat(args.start), dt.date.fromisoformat(args.end)
    df = build(start, end)
    save_frame(df, NAME, "calendar_daily")
    write_series_meta(NAME, [
        {"series_id": f"cal:si:{k}", "domain": DOMAIN, "freq": "1D", "unit": u,
         "covariate_type": "known_future", "description": desc}
        for k, u, desc in [
            ("public_holiday", "bool", "Slovenian public holiday (work-free or not)"),
            ("work_free", "bool", "weekend or work-free public holiday"),
            ("weekend", "bool", "Saturday or Sunday"),
            ("dst", "bool", "Central European Summer Time in effect at local noon"),
            ("days_to_easter", "days", "days until Easter Sunday of the same year (negative after)"),
        ]
    ])
