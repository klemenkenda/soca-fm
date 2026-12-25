"""Slovenian calendar covariates (known-future): public holidays, work-free days,
weekends, DST state, Easter-relative days. Computed locally — no API.

Legal basis: Zakon o praznikih in dela prostih dnevih (ZPDPD).
- 2 January was NOT work-free 2013–2016 (ZPDPD-C) and again work-free from 2017.
- 14 August (dan solidarnosti) is a public holiday from 2023, not work-free.
- Some holidays (e.g. 15 Sept, 25 Oct, 23 Nov, 23 Sept, 17 Aug) are public holidays
  but not work-free; they are listed with work_free=False.
Optional network sources (``--official``, ``--school``):
- OPSI official list 2000–2030 (podatki.gov.si dataset
  'seznam-praznikov-in-dela-prostih-dni-v-republiki-sloveniji') — used to
  cross-check the computed calendar (differences are logged).
- OpenHolidays API school holidays (2019→), nationwide + eastern/western
  winter-holiday split → cal:si:school_holiday, cal:si:school_holiday_{east,west}.

Output: raw/calendar/calendar_daily.* with one row per (series_id, date):
  cal:si:work_free, cal:si:public_holiday, cal:si:weekend, cal:si:dst,
  cal:si:days_to_easter
"""

from __future__ import annotations

import datetime as dt
import logging

import pandas as pd

from . import timeutil
from .chunks import Chunk, run_chunks
from .common import get_session, save_raw, write_series_meta
from .contract import Connector, Download, Opt, Options, Product
from .meta import SeriesMeta, period

log = logging.getLogger(__name__)
OPSI_HOLIDAYS = (
    "https://podatki.gov.si/dataset/ada88e06-14a2-49c4-8748-3311822e3585/resource/"
    "eb8b25ea-5c00-4817-a670-26e1023677c6/download/seznampraznikovindelaprostihdni20002030.csv"
)
OPENHOLIDAYS = "https://openholidaysapi.org/SchoolHolidays"

NAME = "calendar"
DOMAIN = "calendar"
DESCRIPTION = "Slovenian public holidays, work-free days, weekends, DST (computed locally)"
AUTH = None
PROVENANCE = dict(
    publisher="Ministrstvo za javno upravo (official holiday list, via OPSI); OpenHolidays API (school holidays)",
    landing="https://podatki.gov.si/dataset/seznam-praznikov-in-dela-prostih-dni-v-republiki-sloveniji",
    endpoints=[
        "https://podatki.gov.si/dataset/ada88e06-14a2-49c4-8748-3311822e3585/resource/",
        "https://openholidaysapi.org/SchoolHolidays",
    ],
    licence="stated per dataset: CC BY 4.0 (holiday list, OPSI), ODbL 1.0 (OpenHolidays data, share-alike for databases)",
    licence_url="https://podatki.gov.si/dataset/seznam-praznikov-in-dela-prostih-dni-v-republiki-sloveniji",
    attribution="Seznam praznikov in dela prostih dni v Republiki Sloveniji, OPSI (CC BY 4.0); "
    "school holidays: OpenHolidays API, https://www.openholidaysapi.org (ODbL 1.0, "
    "https://github.com/openpotato/openholidaysapi.data)",
    notes="Public holidays are computed locally and only validated against the OPSI list. A redistributed "
    "database containing the OpenHolidays school-holiday data must stay under ODbL.",
    watch=["share-alike: OpenHolidays data is ODbL 1.0"],
    checked="2026-12-19",
)

START = dt.date(1990, 1, 1)
# known-future: the files are built again at every run (a second run within the hour is not a new run)
REFRESH_OPEN = dt.timedelta(hours=1)

SPEC = Connector(
    name=NAME,
    domain=DOMAIN,
    title=DESCRIPTION,
    auth=AUTH,
    provenance=PROVENANCE,
    products=[Product("daily", mode="import")],
    options=[
        Opt("--official", action="store_true", help="cross-check with the official OPSI list"),
        Opt("--school", action="store_true", help="add school-holiday series (OpenHolidays, 2019→)"),
    ],
    default=("daily",),
    # the commands of the scheduler's download queue
    downloads=[
        Download("--official --school", queue="noauth:stats_energy"),
    ],
)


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
    # summer time in force at local noon (noon is never in the repeated or the skipped hour)
    noon = days + pd.Timedelta(hours=12)
    offset = noon - timeutil.utc_to_local(timeutil.local_to_utc(noon), tz="UTC")  # UTC naive
    summer = list(offset == pd.Timedelta(hours=2))
    rows = []
    for ts, dst in zip(days, summer):
        d = ts.date()
        weekend = d.weekday() >= 5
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


def check_official(sess, start: dt.date, end: dt.date) -> None:
    """Compare computed work-free holidays with the official OPSI list."""
    r = sess.get(OPSI_HOLIDAYS, timeout=60)
    r.raise_for_status()
    save_raw(r.content, NAME, "opsi_prazniki_2000_2030.csv")
    import io

    off = pd.read_csv(io.BytesIO(r.content), sep=";", encoding="utf-8-sig", dtype=str)
    off["date"] = pd.to_datetime(off["DATUM"], format="%d.%m.%Y").dt.date
    wf_col = next(c for c in off.columns if c.startswith("DELA_PROST"))
    official = {d for d, w in zip(off["date"], off[wf_col]) if str(w).strip().lower() == "da"}
    computed = {d for y in range(max(start.year, 2000), min(end.year, 2030) + 1) for d, _, wf in holidays(y) if wf}
    official = {d for d in official if start <= d <= end}
    computed = {d for d in computed if start <= d <= end}
    if official == computed:
        log.info("computed holidays match the official OPSI list (%d days)", len(official))
    else:
        log.warning(
            "holiday mismatch: only official=%s only computed=%s",
            sorted(official - computed)[:20],
            sorted(computed - official)[:20],
        )


def school_holidays(sess, start: dt.date, end: dt.date) -> pd.DataFrame:
    """Daily 0/1 series for school holidays (OpenHolidays API, 2019→)."""
    rows = []
    for y in range(max(start.year, 2019), end.year + 1):
        r = sess.get(
            OPENHOLIDAYS,
            params={
                "countryIsoCode": "SI",
                "languageIsoCode": "SL",
                "validFrom": f"{y}-01-01",
                "validTo": f"{y}-12-31",
            },
            headers={"Accept": "application/json"},
            timeout=60,
        )
        r.raise_for_status()
        for h in r.json():
            subs = [s_.get("shortName") or s_.get("code") for s_ in h.get("subdivisions", [])]
            rows.append((h["startDate"], h["endDate"], h.get("nationwide", True), ",".join(subs)))
    days = pd.date_range(max(start, dt.date(2019, 1, 1)), end, freq="D")
    flags = {k: pd.Series(0.0, index=days) for k in ("school_holiday", "school_holiday_east", "school_holiday_west")}
    for a, b, nationwide, subs in rows:
        rng = (days >= pd.Timestamp(a)) & (days <= pd.Timestamp(b))
        east = nationwide or "VR" in subs.upper() or "EAST" in subs.upper()
        west = nationwide or not east
        flags["school_holiday"][rng] = 1.0
        if east:
            flags["school_holiday_east"][rng] = 1.0
        if west:
            flags["school_holiday_west"][rng] = 1.0
    return pd.concat(
        [pd.DataFrame({"series_id": f"cal:si:{k}", "timestamp": v.index, "value": v.values}) for k, v in flags.items()]
    )


def end_of(opts: Options) -> dt.date:
    """The calendar is known-future: it reaches two years ahead unless ``--end`` says otherwise."""
    return opts.end or dt.date(opts.today.year + 2, 12, 31)


def plan(product: str, opts: Options) -> list[Chunk]:
    start, end = opts.start or START, end_of(opts)
    out = [Chunk("calendar_daily", start, end, open=True, item="calendar")]
    if opts.get("school"):
        out.append(Chunk("school_holidays_daily", max(start, dt.date(2019, 1, 1)), end, open=True, item="school"))
    return out


def _meta(rows) -> list[SeriesMeta]:
    return [
        SeriesMeta(
            f"cal:si:{k}",
            domain=DOMAIN,
            unit=u,
            period=period("1D"),
            time_label="local_day",
            extra={"freq": "1D", "covariate_type": "known_future", "description": desc},
        )
        for k, u, desc in rows
    ]


def run(product: str, opts: Options) -> list[str]:
    start, end = opts.start or START, end_of(opts)
    sess = get_session() if (opts.get("official") or opts.get("school")) and not opts.dry_run else None

    def fetch_one(c: Chunk):
        return build(start, end) if c.item == "calendar" else school_holidays(sess, start, end)

    def after(c: Chunk, df):
        if c.item == "school":
            write_series_meta(
                NAME,
                _meta(
                    [
                        ("school_holiday", "bool", "any school holiday (OpenHolidays, 2019→)"),
                        ("school_holiday_east", "bool", "school holiday incl. eastern-region winter break"),
                        ("school_holiday_west", "bool", "school holiday incl. western-region winter break"),
                    ]
                ),
            )
        else:
            write_series_meta(
                NAME,
                _meta(
                    [
                        ("public_holiday", "bool", "Slovenian public holiday (work-free or not)"),
                        ("work_free", "bool", "weekend or work-free public holiday"),
                        ("weekend", "bool", "Saturday or Sunday"),
                        ("dst", "bool", "Central European Summer Time in effect at local noon"),
                        ("days_to_easter", "days", "days until Easter Sunday of the same year (negative after)"),
                    ]
                ),
            )

    names = run_chunks(NAME, plan(product, opts), fetch_one, opts, refresh_open_after=REFRESH_OPEN, after=after)
    if opts.get("official") and not opts.dry_run:
        check_official(sess, start, end)
    return names
