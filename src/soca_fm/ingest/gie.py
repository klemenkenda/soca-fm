"""Gas Infrastructure Europe: gas storage (AGSI) and LNG terminals (ALSI) around Slovenia, daily.

Slovenia has no gas storage or LNG terminal of its own; these are the neighbours it depends on:
  agsi   storage in AT, HR, HU, IT and the EU total: gas in storage (TWh, % full), injection,
         withdrawal, capacities (daily, 2011->)
  alsi   LNG terminals in HR (Krk, the only one there) and IT, and the EU total: LNG inventory, send-out
         (daily, IT 2012->, Krk since it opened in 2021)

API: https://agsi.gie.eu/api, https://alsi.gie.eu/api (free personal key, header x-key; max 300 rows a page).
A gas day runs 06:00-06:00 local time and is stored at its UTC start, like ``entsog``. A day is
published the following evening and can be revised, so the last two yearly chunks are refreshed on
every run. GIE's status (C confirmed, E estimated) is kept as the quality_flag; N (no data) is dropped.
Values are kept as published. Known source errors: single days with LNG inventory or capacity far above
the terminal's size (e.g. Krk and Italy x10 and more), and storage flows above capacity (AT, HU, IT).
"""

from __future__ import annotations

import datetime as dt
import logging
import time

import pandas as pd

from . import http, timeutil
from .chunks import Chunk, plan_years, run_chunks
from .common import RateLimiter, get_secret, get_session, write_series_meta
from .contract import Alias, Connector, Options, Product
from .meta import SeriesMeta

NAME = "gie"
DOMAIN = "energy"
DESCRIPTION = "GIE AGSI/ALSI: daily gas storage (AT, HR, HU, IT, EU) and LNG terminals (HR = Krk, IT, EU)"
AUTH = "GIE_API_KEY"
PROVENANCE = dict(
    publisher="Gas Infrastructure Europe (GIE), AGSI and ALSI transparency platforms",
    landing="https://agsi.gie.eu/",
    endpoints=["https://agsi.gie.eu/api", "https://alsi.gie.eu/api"],
    docs="https://agsi.gie.eu/account",
    licence="GIE API data usage: data can be used or repackaged in any way, naming GIE as the source is mandatory",
    licence_url="https://agsi.gie.eu/account",
    attribution="Source: GIE (Gas Infrastructure Europe), AGSI / ALSI, https://agsi.gie.eu, https://alsi.gie.eu",
    notes="GIE can deactivate the API key if the source is not credited.",
    watch=["naming GIE as the data source is mandatory"],
    checked="2026-12-19",
)

PLATFORMS = {  # platform -> (zones, {variable: (unit, label)})
    "agsi": (
        ("AT", "HR", "HU", "IT", "EU"),
        {
            "gasInStorage": ("TWh", "Gas in storage"),
            "full": ("%", "Storage filling level"),
            "injection": ("GWh/d", "Gas injection into storage"),
            "withdrawal": ("GWh/d", "Gas withdrawal from storage"),
            "workingGasVolume": ("TWh", "Storage working gas volume"),
            "injectionCapacity": ("GWh/d", "Storage injection capacity"),
            "withdrawalCapacity": ("GWh/d", "Storage withdrawal capacity"),
        },
    ),
    "alsi": (
        ("HR", "IT", "EU"),
        {
            "inventory_gwh": ("GWh", "LNG inventory"),
            "sendOut": ("GWh/d", "LNG send-out into the grid"),
            "dtmi_gwh": ("GWh", "LNG maximum inventory"),
            "dtrs": ("GWh/d", "LNG reference send-out capacity"),
        },
    ),
}
COUNTRY = {"AT": "Austria", "HR": "Croatia", "HU": "Hungary", "IT": "Italy", "EU": "European Union"}
FIRST = {"agsi": dt.date(2011, 1, 1), "alsi": dt.date(2012, 1, 1)}  # earlier requests answer "invalid data"
PAGE = 300
log = logging.getLogger(__name__)


def fetch(sess, lim, key: str, platform: str, zone: str, a: dt.date, b: dt.date, sleep=time.sleep) -> list[dict]:
    rows, page = [], 1
    while True:
        q = {
            "from": a.isoformat(),
            "to": b.isoformat(),
            "size": PAGE,
            "page": page,
            **({"type": "eu"} if zone == "EU" else {"country": zone}),
        }

        def busy(r):
            """ "Try/Catch error" with HTTP 200 = busy server: try again (not when access is denied).
            Never log j["message"]: GIE echoes the API key in it."""
            if not r.ok:
                return False
            err = str(r.json().get("error") or "").replace(key, "***")
            return False if not err or "denied" in err.lower() else err

        # six tries, 15 s longer each time; a HTTP error status is not retried
        r = http.fetch(
            sess,
            f"https://{platform}.gie.eu/api",
            params=q,
            headers={"x-key": key},
            timeout=60,
            attempts=6,
            backoff=lambda n: 15 * (n + 1),
            retry_on=(),
            retry_if=busy,
            limiter=lim,
            sleep=sleep,
        )
        r.raise_for_status()
        j = r.json()
        if j.get("error"):
            err = str(j["error"]).replace(key, "***")
            raise RuntimeError(f"GIE {platform} {zone} {a} page {page}: {err}")
        rows += j.get("data") or []
        if page >= int(j.get("last_page") or 1):
            return rows
        page += 1


def parse(rows: list[dict], platform: str, zone: str) -> pd.DataFrame:
    out = []
    # the gas day starts at 06:00 local time: never in the repeated or the skipped hour, any rule gives the same
    days = sorted({r["gasDayStart"] for r in rows if r.get("status") != "N"})
    start = dict(zip(days, timeutil.local_to_utc(pd.to_datetime([f"{d} 06:00" for d in days])))) if days else {}
    for r in rows:
        if r.get("status") == "N":
            continue
        ts = start[r["gasDayStart"]]
        for v in PLATFORMS[platform][1]:
            x = r.get(v)
            if v.endswith("_gwh"):
                x = r.get(v[:-4])
                x = x.get("gwh") if isinstance(x, dict) else None
            x = pd.to_numeric(x, errors="coerce")  # "-" = not reported
            if pd.notna(x):
                out.append((f"gie:{platform}:{zone}:{v}", ts, float(x), r.get("status")))
    df = pd.DataFrame(out, columns=["series_id", "timestamp", "value", "quality_flag"])
    return df.drop_duplicates(["series_id", "timestamp"], keep="last")


SPEC = Connector(
    name=NAME,
    domain=DOMAIN,
    title=DESCRIPTION,
    auth=AUTH,
    provenance=PROVENANCE,
    products=[
        Product(
            "daily",
            mode="periodic",
            every=dt.timedelta(minutes=720),
            job="gie",
            title="Gas storage and LNG in the region",
        )
    ],
    aliases=[Alias("--platforms", to="only")],  # agsi, alsi
)
START = dt.date(2011, 1, 1)
REFRESH_OPEN = dt.timedelta(hours=1)  # the open years are asked again on every run (the service runs twice a day)


def plan(product: str, opts: Options) -> list[Chunk]:
    """One file per platform, zone and year, ``<platform>_<zone>_<year>``; the last two years are open
    (a day can be revised)."""
    end, start = opts.end_or_yesterday(), opts.start or START
    out = []
    for pf in opts.items(PLATFORMS):
        if pf not in PLATFORMS:
            raise SystemExit(f"gie: unknown platform {pf!r} (known: {', '.join(PLATFORMS)})")
        for zone in PLATFORMS[pf][0]:
            out += plan_years(
                max(start, FIRST[pf]),
                end,
                open_last=2,
                today=opts.today,
                item=(pf, zone),
                name=lambda a, b, is_open, pf=pf, zone=zone: f"{pf}_{zone}_{a.year}",
            )
    return out


def run(product: str, opts: Options) -> list[str]:
    sess, lim = get_session(), RateLimiter(1.5)
    meta: dict[str, SeriesMeta] = {}
    key = None

    def fetch_one(c: Chunk):
        nonlocal key
        pf, zone = c.item
        key = key or get_secret("GIE_API_KEY")
        return parse(fetch(sess, lim, key, pf, zone, c.start, c.end), pf, zone)

    def after(c: Chunk, df):
        pf, zone = c.item
        for sid in df["series_id"].unique():
            v = sid.split(":")[-1]
            unit, label = PLATFORMS[pf][1][v]
            meta[sid] = SeriesMeta(
                sid,
                domain=DOMAIN,
                station_id=zone,
                station_name=COUNTRY[zone],
                variable=v,
                unit=unit,
                period="1 day",
                time_label="period_start",
                time_source="feed",
                extra={
                    "freq": "1D",
                    "label": f"{label}, {COUNTRY[zone]}",
                    "dataset": pf,
                    "region": zone,
                    "covariate_type": "past",
                    "timestamp_note": "UTC start of the gas day (06:00 local)",
                    "provenance": f"GIE (Gas Infrastructure Europe), {pf.upper()}",
                },
            )

    try:
        return run_chunks(NAME, plan(product, opts), fetch_one, opts, refresh_open_after=REFRESH_OPEN, after=after)
    finally:
        if meta:
            write_series_meta(NAME, meta.values())
