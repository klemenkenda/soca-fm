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

from .common import (RateLimiter, already_done, chunk_years, get_secret, get_session, mark_empty,
                     parse_date, save_frame, write_series_meta, yesterday)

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

PLATFORMS = {   # platform -> (zones, {variable: (unit, label)})
    "agsi": (("AT", "HR", "HU", "IT", "EU"), {
        "gasInStorage": ("TWh", "Gas in storage"), "full": ("%", "Storage filling level"),
        "injection": ("GWh/d", "Gas injection into storage"), "withdrawal": ("GWh/d", "Gas withdrawal from storage"),
        "workingGasVolume": ("TWh", "Storage working gas volume"),
        "injectionCapacity": ("GWh/d", "Storage injection capacity"),
        "withdrawalCapacity": ("GWh/d", "Storage withdrawal capacity")}),
    "alsi": (("HR", "IT", "EU"), {
        "inventory_gwh": ("GWh", "LNG inventory"), "sendOut": ("GWh/d", "LNG send-out into the grid"),
        "dtmi_gwh": ("GWh", "LNG maximum inventory"), "dtrs": ("GWh/d", "LNG reference send-out capacity")}),
}
COUNTRY = {"AT": "Austria", "HR": "Croatia", "HU": "Hungary", "IT": "Italy", "EU": "European Union"}
FIRST = {"agsi": dt.date(2011, 1, 1), "alsi": dt.date(2012, 1, 1)}   # earlier requests answer "invalid data"
PAGE = 300
log = logging.getLogger(__name__)


def fetch(sess, lim, key: str, platform: str, zone: str, a: dt.date, b: dt.date) -> list[dict]:
    rows, page = [], 1
    while True:
        q = {"from": a.isoformat(), "to": b.isoformat(), "size": PAGE, "page": page,
             **({"type": "eu"} if zone == "EU" else {"country": zone})}
        for attempt in range(6):   # "Try/Catch error" with HTTP 200 = busy server: retry
            with lim:
                r = sess.get(f"https://{platform}.gie.eu/api", params=q, headers={"x-key": key}, timeout=60)
            r.raise_for_status()
            j = r.json()
            if not j.get("error"):
                break
            err = str(j["error"]).replace(key, "***")   # never log j["message"]: GIE echoes the API key in it
            if "denied" in err.lower() or attempt == 5:
                raise RuntimeError(f"GIE {platform} {zone} {a} page {page}: {err}")
            log.warning("%s %s %s: %s, retrying", platform, zone, a, err)
            time.sleep(15 * (attempt + 1))
        rows += j.get("data") or []
        if page >= int(j.get("last_page") or 1):
            return rows
        page += 1


def parse(rows: list[dict], platform: str, zone: str) -> pd.DataFrame:
    out = []
    for r in rows:
        if r.get("status") == "N":
            continue
        ts = pd.Timestamp(f"{r['gasDayStart']} 06:00", tz="Europe/Ljubljana").tz_convert("UTC")
        for v in PLATFORMS[platform][1]:
            x = r.get(v)
            if v.endswith("_gwh"):
                x = r.get(v[:-4])
                x = x.get("gwh") if isinstance(x, dict) else None
            x = pd.to_numeric(x, errors="coerce")   # "-" = not reported
            if pd.notna(x):
                out.append((f"gie:{platform}:{zone}:{v}", ts, float(x), r.get("status")))
    df = pd.DataFrame(out, columns=["series_id", "timestamp", "value", "quality_flag"])
    return df.drop_duplicates(["series_id", "timestamp"], keep="last")


def add_arguments(p):
    p.add_argument("--platforms", default="agsi,alsi")
    p.add_argument("--start", default="2011-01-01")
    p.add_argument("--end", default=None)
    p.add_argument("--force", action="store_true")


def _plan(args):
    end = parse_date(args.end, yesterday())
    for pf in args.platforms.split(","):
        for zone in PLATFORMS[pf][0]:
            for a, b in chunk_years(max(parse_date(args.start), FIRST[pf]), end):
                yield pf, zone, f"{pf}_{zone}_{a.year}", a, b, a.year >= end.year - 1


def run(args):
    key = get_secret("GIE_API_KEY")
    sess, lim = get_session(), RateLimiter(1.5)
    meta = {}
    for pf, zone, name, a, b, refresh in _plan(args):
        if already_done(NAME, name) and not args.force and not refresh:
            continue
        df = parse(fetch(sess, lim, key, pf, zone, a, b), pf, zone)
        if df.empty:
            if not refresh:
                mark_empty(NAME, name)
            continue
        save_frame(df, NAME, name)
        for sid in df["series_id"].unique():
            v = sid.split(":")[-1]
            unit, label = PLATFORMS[pf][1][v]
            meta[sid] = {"series_id": sid, "domain": DOMAIN, "freq": "1D", "unit": unit, "variable": v,
                         "label": f"{label}, {COUNTRY[zone]}", "dataset": pf, "region": zone,
                         "covariate_type": "past", "timestamp_note": "UTC start of the gas day (06:00 local)",
                         "provenance": f"GIE (Gas Infrastructure Europe), {pf.upper()}"}
    write_series_meta(NAME, meta.values())


def progress(args) -> tuple[int, int]:
    plan = [name for _, _, name, *_ in _plan(args)]
    return sum(already_done(NAME, n) for n in plan), len(plan)
