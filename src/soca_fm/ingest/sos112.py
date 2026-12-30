"""SPIN: interventions of firefighters, civil protection, mountain rescue etc. (URSZR, 112 centres), no auth.

Public site: https://spin3.sos112.si/javno (behind sos112.si). Two parts:

archive (default)  report "Pregled števila intervencij po različnih kategorijah", one request per year, 2005→:
      POST /javno/PorociloApi/SteviloIntervencijPoDogodkih
  one row per unit sent to an incident: start time, type of event, municipality, regional 112 centre, unit,
  people involved, injured members of the units, cost. Units report with a delay: the last
  ``SETTLE_DAYS`` days are left out and rows of the last ``PROVISIONAL_DAYS`` days get quality_flag
  "provisional"; they are fetched again with every run.
live (product; the old ``--live``)  the list behind the public map (since about yesterday 05:00), for the hours the archive lacks:
      GET /javno/assets/data/lokacija.json

  spin:si:<group>:incidents_1h         hourly, national, per event group and "total"
  spin:si:<group|type>:incidents       daily, national
  spin:si:<group>:interventions | personnel | injured_rescuers | cost_eur      daily, national
  spin:reco:<centre>:<group>:incidents     daily, per regional 112 centre (13)
  spin:obcina:<municipality>:incidents     daily, per municipality (212)
  spin:live:<type>:live_incidents_1h   hourly, national, from the live list

An *incident* is a distinct (start time, type, municipality); an *intervention* is one unit at one incident.
The report can list many places with one shared time after a storm, so incidents undercount storms; use
interventions for their size. Interventions, personnel and cost overstate them in turn: the report lists every
unit at every place (2017-12-12, Kočevje: 303 places x each unit). Costs of 2005 and 2006 are converted from tolars.
Daily values are per local calendar day (stamped 00:00), hourly values are in UTC. Zero = nothing reported.
The live series counts what stayed on the list: the new list replaces ours, so an incident that the 112 service takes
off again is not in it. Most of those are in the report later: the series is up to about a third below the report.
The live list also has a text per incident, which can be about identifiable people: it is not stored. An incident that
the report calls help with ill people loses its point and name in our file of the list.
"""

from __future__ import annotations

import datetime as dt
import gzip
import json
import logging
from email.utils import parsedate_to_datetime

import pandas as pd

from . import timeutil
from .chunks import Chunk, run_chunks
from .common import (
    RateLimiter,
    note_events_file,
    out_path,
    save_frame,
    save_raw,
    source_dir,
    write_series_meta,
)
from .contract import Alias, Connector, Options, Product
from .http import calm_session
from .meta import SeriesMeta, period
from .textutil import slug as _slug

NAME = "sos112"
DOMAIN = "safety"
DESCRIPTION = (
    "112 / SPIN emergency interventions 2005→ (fires, storms, floods, traffic, rescue): hourly and daily counts"
)
AUTH = None
PROVENANCE = dict(
    publisher="Uprava RS za zaščito in reševanje (URSZR), Ministrstvo za obrambo",
    landing="https://spin3.sos112.si/javno/zemljevid",
    endpoints=[
        "https://spin3.sos112.si/javno/PorociloApi/SteviloIntervencijPoDogodkih",
        "https://spin3.sos112.si/javno/assets/data/lokacija.json",
    ],
    licence="not stated (public reports of a state authority; no terms of use on the site, not listed on OPSI)",
    licence_url="https://spin3.sos112.si/javno/porocilo",
    attribution="Vir: URSZR, sistem SPIN (spin3.sos112.si)",
    conditions=[
        "no licence stated on the site: research use with attribution; confirm with URSZR before redistributing",
        "data entered by 112 centres and rescue units, not revised; costs are estimates of the units",
    ],
    checked="2026-12-19",
)

SITE = "https://spin3.sos112.si/javno/"
API = SITE + "PorociloApi/"
TZ = timeutil.LOCAL
FIRST_YEAR = 2005
SETTLE_DAYS = 2
PROVISIONAL_DAYS = 30
REFRESH_OPEN = dt.timedelta(hours=1)  # an open year is read again by every run of the job (every 6 h)
ILL = 20600  # dogodekPodskupinaId: help with ill people, who get no place
SIT_PER_EUR = 239.64  # costs up to 2006 are in tolars (median 45,000 in 2006-12, 260 in 2007-01)
MEASURES = {
    "interventions": ("steviloLokacij", "interventions/day"),
    "personnel": ("lokacijaAktiviranjeEZRSodelujociSestevek", "people/day"),
    "injured_rescuers": ("lokacijaAktiviranjeEZRPoskodovaniSestevek", "people/day"),
    "cost_eur": ("lokacijaAktiviranjeEZRStroskiSestevek", "EUR/day"),
}
GROUPS = {
    -1: ("untyped", "Incidents without a type"),
    0: ("retired", "Retired event types"),
    10000: ("natural", "Natural disasters"),
    20000: ("rescue", "Rescue and other accidents"),
    30000: ("transport", "Transport accidents"),
    40000: ("fire", "Fires and explosions"),
    50000: ("hazmat", "Pollution and hazardous substances"),
    60000: ("nuclear_other", "Nuclear and other events"),
    70000: ("ordnance_supply", "Unexploded ordnance, supply failures, damaged buildings"),
    80000: ("assistance", "Technical and other assistance"),
    90000: ("false_alarm", "False alarms"),
}
TYPES = {
    10100: ("earthquake", "Earthquakes"),
    10200: ("high_tide", "High sea tides"),
    10300: ("flood", "Floods"),
    10400: ("landslide", "Landslides and avalanches"),
    10500: ("heavy_snow", "Heavy snow"),
    10600: ("hail", "Hail"),
    10800: ("strong_wind", "Strong wind"),
    10900: ("lightning_strike", "Lightning strikes"),
    11000: ("ice_storm", "Ice storms"),
    11100: ("frost", "Frost"),
    11200: ("drought", "Drought"),
    11300: ("severe_cold", "Severe cold"),
    11400: ("severe_heat", "Severe heat"),
    11500: ("natural_road_closure", "Traffic cut off by natural events"),
    11600: ("epidemic", "Epidemics"),
    20100: ("mountain", "Mountain accidents"),
    20200: ("animal_attack", "Animal attacks"),
    20300: ("sport", "Sport and leisure accidents"),
    20400: ("cableway", "Cableway accidents"),
    20500: ("work", "Accidents at work and in mines"),
    20600: ("medical_rescue", "Help with ill people"),
    20700: ("cave", "Cave accidents"),
    20800: ("water", "Accidents on and in water"),
    20900: ("missing", "Missing people, animals and things"),
    30100: ("road", "Road accidents"),
    30200: ("rail", "Rail accidents"),
    30300: ("maritime", "Maritime accidents"),
    30400: ("air", "Air accidents"),
    40100: ("building_fire", "Fires in buildings"),
    40200: ("vehicle_fire", "Vehicle fires"),
    40300: ("wildfire", "Fires in nature and outdoors"),
    40400: ("container_fire", "Fires in waste containers"),
    40500: ("explosion", "Explosions"),
    50100: ("gas_release", "Releases of dangerous gases"),
    50200: ("hazardous_substance", "Accidents with hazardous substances"),
    50300: ("air_pollution", "Air pollution"),
    60100: ("nuclear", "Nuclear or radiological danger"),
    60200: ("space_debris", "Falling objects from space"),
    60300: ("terror_unrest", "Attacks, demonstrations, mass migration, war"),
    70100: ("ordnance", "Unexploded ordnance found"),
    70200: ("supply_failure", "Unplanned supply failures"),
    70300: ("building_collapse", "Damaged or collapsed buildings"),
}
ALL = "All types"
# what the catalogue graph calls each measure; the name of a single series is in semantics.csv ({category_name}: …)
TITLES = {
    "incidents_1h": "Emergency incidents per hour (112 service)",
    "incidents": "Emergency incidents per day (112 service)",
    "live_incidents_1h": "Emergency incidents per hour (112 live list)",
    "interventions": "Emergency interventions: units sent",
    "personnel": "Emergency interventions: people involved",
    "injured_rescuers": "Emergency interventions: injured rescuers",
    "cost_eur": "Emergency interventions: cost",
}
LIVE_TYPES = {
    "Tehnična in druga pomoč": ("assistance", "Technical and other assistance"),
    "Požar, eksplozija": ("fire", "Fires and explosions"),
    "Prometna nesreča": ("transport", "Transport accidents"),
    "Onesnaženje, nesreče z nevarnimi snovmi": ("hazmat", "Pollution and hazardous substances"),
}
log = logging.getLogger(__name__)

SPEC = Connector(
    name=NAME,
    domain=DOMAIN,
    title=DESCRIPTION,
    auth=AUTH,
    provenance=PROVENANCE,
    products=[
        Product(
            "archive",
            mode="periodic",
            every=dt.timedelta(minutes=360),
            job="sos112",
            title="112 emergency interventions (SPIN archive)",
            timeout=dt.timedelta(minutes=120),
        ),
        Product(
            "live",
            mode="periodic",
            every=dt.timedelta(minutes=15),
            job="sos112_live",
            args="--live",
            title="112 emergency incidents: live list (about a day and a half)",
            timeout=dt.timedelta(minutes=15),
            chunked=False,
        ),
    ],
    default=("archive",),
    aliases=[
        Alias("--live", to="product", value="live", takes_value=False),
        Alias("--start-year", to="start", year=True),
        Alias("--end-year", to="end", year=True),
    ],
)


def _utc(local: pd.Series) -> pd.Series:
    """Local clock times -> UTC (the repeated autumn hour counts as summer time: the first pass)."""
    return timeutil.local_to_utc(
        pd.to_datetime(local, format="ISO8601"), ambiguous="first", nonexistent="shift_forward"
    )


# ------------------------------------------------------------------------- archive
def query_body(year: int, regions: list[dict], units: list[dict], large: list[dict]) -> dict:
    """The report returns nothing it is not asked for, so ask for every code of every filter."""
    ids = lambda rows, k: sorted({r[k] for r in rows})
    return {
        "coezrId": ids(regions, "coezrId"),
        "obcinaMID": ids(regions, "obcinaMID"),
        "leto": [year],
        "ezrVrstaId": ids(units, "ezrVrstaId"),
        "ezrId": ids(units, "ezrId"),
        "vecjiObsegId": [0] + ids(large, "vecjiObsegId"),
    }


def _counts(keys: pd.Series, when: pd.Series, index: pd.DatetimeIndex, cols, weight=None) -> pd.DataFrame:
    """Table index x cols with explicit zeros."""
    w = pd.Series(1.0, index=keys.index) if weight is None else weight
    g = w.groupby([when, keys]).sum().unstack() if len(keys) else pd.DataFrame()
    return g.reindex(index=index, columns=cols).fillna(0.0)


def aggregate(
    rows: list[dict],
    year: int,
    last_day: dt.date,
    regions: list[dict],
    groups: dict | None = None,
    types: dict | None = None,
) -> tuple[pd.DataFrame, dict]:
    """Rows of one year -> (tidy frame, series metadata), local days up to ``last_day``.
    ``groups`` and ``types``: code -> (slug, name), by default the tables of this module. A code they
    lack gets the name found in the rows, in a copy: the tables themselves are not changed."""
    group_of, type_of = dict(GROUPS if groups is None else groups), dict(TYPES if types is None else types)
    last = min(last_day, dt.date(year, 12, 31))
    first = dt.date(year, 1, 1)
    if last < first:
        return pd.DataFrame(), {}
    df = pd.DataFrame(rows)
    t = pd.to_datetime(df["nastanekCas"], format="ISO8601")
    keep = (t >= pd.Timestamp(first)) & (t < pd.Timestamp(last) + pd.Timedelta(days=1))
    df, t = df[keep].copy(), t[keep]
    for c in ("dogodekSkupina", "dogodekPodskupina", "dogodek"):  # 41 rows of July 2023 have no type
        df[c + "Id"] = pd.to_numeric(df[c + "Id"]).fillna(-1).astype(int)
    df["day"] = t.dt.floor("D")
    df["hour"] = _utc(df["nastanekCas"]).dt.floor("h")
    for code, name in (
        df.drop_duplicates("dogodekSkupinaId").set_index("dogodekSkupinaId")["dogodekSkupinaNaziv"].items()
    ):
        group_of.setdefault(code, (_slug(name), name))
    for code, name in (
        df.drop_duplicates("dogodekPodskupinaId").set_index("dogodekPodskupinaId")["dogodekPodskupinaNaziv"].items()
    ):
        type_of.setdefault(code, (_slug(name), name))
    df["group"] = df["dogodekSkupinaId"].map(lambda c: group_of[c][0])
    df["type"] = df["dogodekPodskupinaId"].map(lambda c: type_of[c][0])
    inc = df.drop_duplicates(["nastanekCas", "dogodekId", "obcinaMID"])
    days = pd.date_range(first, last, freq="D")
    a, b = (timeutil.local_to_utc(pd.Timestamp(d), ambiguous="first") for d in (first, last + dt.timedelta(days=1)))
    hours = pd.date_range(a, b, freq="h", inclusive="left")
    single = {80000, 90000, 0, -1}  # groups with one type only: the group series is enough
    groups = {s: n for s, n in group_of.values()}
    types = {s: n for c, (s, n) in type_of.items() if c > 1 and c // 10000 * 10000 not in single}
    out, meta = [], {}

    def add(table: pd.DataFrame, sid, variable, unit, freq, **info):
        """One series per column; ``sid`` and ``info`` values are functions of the column."""
        table = table.rename_axis(index="timestamp", columns="key")
        long = table.stack().rename("value").reset_index()
        names = {c: sid(c) for c in table.columns}
        long["series_id"] = long.pop("key").map(names)
        if long["timestamp"].dt.tz is None:
            long["timestamp"] = timeutil.local_day_label(long["timestamp"])
        out.append(long)
        for c, s in names.items():
            meta[s] = {
                "series_id": s,
                "domain": DOMAIN,
                "variable": variable,
                "freq": freq,
                "unit": unit,
                **{k: f(c) for k, f in info.items()},
            }
            meta[s].setdefault("region_name", "Slovenia")
            meta[s].update(name=f"{meta[s]['region_name']}: {meta[s]['category_name']}", table_title=TITLES[variable])

    def with_total(table):
        table = table.copy()
        table.insert(0, "total", table.sum(axis=1))
        return table

    label = {**types, **groups, "total": ALL}
    si = dict(region=lambda c: "SI", category=lambda c: c, category_name=label.get)
    add(
        with_total(_counts(inc["group"], inc["hour"], hours, list(groups))),
        lambda c: f"spin:si:{c}:incidents_1h",
        "incidents_1h",
        "incidents/h",
        "1h",
        **si,
    )
    g = with_total(_counts(inc["group"], inc["day"], days, list(groups)))
    add(g, lambda c: f"spin:si:{c}:incidents", "incidents", "incidents/day", "1D", **si)
    sub = inc[inc["type"].isin(types)]
    add(
        _counts(sub["type"], sub["day"], days, list(types)),
        lambda c: f"spin:si:{c}:incidents",
        "incidents",
        "incidents/day",
        "1D",
        **si,
    )
    for var, (col, unit) in MEASURES.items():
        w = pd.to_numeric(df[col], errors="coerce").fillna(0.0)
        if var == "cost_eur" and year <= 2006:
            w = w / SIT_PER_EUR
        add(
            with_total(_counts(df["group"], df["day"], days, list(groups), w)),
            lambda c, v=var: f"spin:si:{c}:{v}",
            var,
            unit,
            "1D",
            **si,
        )
    centres = {r["coezrId"]: r["coezrNaziv"].title() for r in regions}
    for code, name in sorted(centres.items()):
        s = inc[inc["coezrId"] == code]
        add(
            with_total(_counts(s["group"], s["day"], days, list(groups))),
            lambda c, n=name: f"spin:reco:{_slug(n)}:{c}:incidents",
            "incidents",
            "incidents/day",
            "1D",
            region=lambda c, n=name: f"reco:{_slug(n)}",
            region_name=lambda c, n=name: f"{n} (112 centre region)",
            category=lambda c: c,
            category_name=label.get,
        )
    towns = {r["obcinaMID"]: r["obcinaNaziv"] for r in regions}
    add(
        _counts(inc["obcinaMID"], inc["day"], days, sorted(towns)),
        lambda c: f"spin:obcina:{_slug(towns[c])}:incidents",
        "incidents",
        "incidents/day",
        "1D",
        region=lambda c: f"obcina:{_slug(towns[c])}",
        region_name=lambda c: f"{towns[c]} (municipality)",
        municipality_code=lambda c: int(c),
        category=lambda c: "total",
        category_name=lambda c: label["total"],
    )
    res = pd.concat(out, ignore_index=True)[["series_id", "timestamp", "value"]]
    return res, meta


def flag_provisional(df: pd.DataFrame, today: dt.date) -> pd.DataFrame:
    recent = df["timestamp"] >= pd.Timestamp(today - dt.timedelta(days=PROVISIONAL_DAYS), tz="UTC")
    df["quality_flag"] = pd.Series("", index=df.index).mask(recent, "provisional")
    return df


def _value(r):
    r.raise_for_status()
    j = r.json()
    if not isinstance(j, dict) or j.get("statusCode", 200) != 200 or not isinstance(j.get("value"), list):
        raise RuntimeError(f"SPIN answered {str(j)[:200]}")
    return j["value"]


def plan(product: str, opts: Options) -> list[Chunk]:
    """One file per year, ``archive_<year>``. The current year is always read again, last year's until June
    (units report late), the others once."""
    first = opts.start.year if opts.start else FIRST_YEAR
    last = opts.end.year if opts.end else opts.today.year
    open_from = opts.today.year - (1 if opts.today.month <= 6 else 0)
    return [
        Chunk(f"archive_{y}", dt.date(y, 1, 1), dt.date(y, 12, 31), y >= open_from, y) for y in range(first, last + 1)
    ]


def _series_meta(rec: dict) -> SeriesMeta:
    """A record of ``aggregate`` as SeriesMeta: what the module knows goes into the fixed fields, every other
    name of the record (``freq`` in its old spelling too) is written as before."""
    daily = rec["freq"] == "1D"
    return SeriesMeta(
        rec["series_id"],
        domain=rec["domain"],
        variable=rec["variable"],
        unit=rec["unit"],
        period=period(rec["freq"]),
        statistic="sum",
        time_label="local_day" if daily else "period_start",
        time_source="feed",
        extra={k: v for k, v in rec.items() if k not in ("series_id", "domain", "variable", "unit")},
    )


def run_archive(opts: Options) -> list[str]:
    today = opts.today
    sess, lim = calm_session(), RateLimiter(5.0)
    catalogue: dict[str, list] = {}
    found: dict[str, tuple[dict, int]] = {}

    def fetch_one(c: Chunk):
        y = c.item
        if not catalogue:  # only when something is to be fetched
            with lim:
                catalogue["regions"] = _value(sess.get(API + "SifrantReCOObcina", timeout=60))
            catalogue["units"] = _value(sess.get(API + "SifrantEZREZRVrsta", timeout=60))
        large = _value(sess.get(API + "SifrantVecjiObseg", params={"leto": y}, timeout=60))
        with lim:
            r = sess.post(
                API + "SteviloIntervencijPoDogodkih",
                json=query_body(y, catalogue["regions"], catalogue["units"], large),
                timeout=300,
            )
        rows = _value(r)
        if not rows:
            if y == today.year and today.timetuple().tm_yday <= 10:
                return None  # nothing reported yet in a new year
            raise RuntimeError(f"SPIN: no interventions for {y}")
        save_raw(gzip.compress(r.content, mtime=0), NAME, f"interventions_{y}.json.gz")
        df, meta = aggregate(rows, y, today - dt.timedelta(days=SETTLE_DAYS), catalogue["regions"])
        if df.empty:
            return None
        found[c.name] = (meta, len(rows))
        return flag_provisional(df, today)

    def after(c: Chunk, df):
        meta, n = found.pop(c.name)
        write_series_meta(NAME, [_series_meta(m) for m in meta.values()])
        log.info("[%s] %d: %d interventions", NAME, c.item, n)

    # an open year is read again with every scheduled run (the job runs less often than every REFRESH_OPEN)
    return run_chunks(NAME, plan("archive", opts), fetch_one, opts, refresh_open_after=REFRESH_OPEN, after=after)


# ------------------------------------------------------------------------- live list
LIVE_COLS = ["start", "reported", "type", "event", "municipality", "lat", "lon"]


def parse_live(items: list[dict]) -> pd.DataFrame:
    """Live list without the texts; places to ~1 km and none for help to ill people."""
    rows = []
    for x in items:
        ill = "obolel" in (x.get("dogodekNaziv") or "").lower()
        pos = [None if ill or x.get(k) is None else round(float(x[k]), 2) for k in ("wgsLatApprox", "wgsLonApprox")]
        rows.append(
            [
                x["nastanekCas"],
                x["prijavaCas"],
                x.get("intervencijaVrstaNaziv"),
                x.get("dogodekNaziv"),
                x.get("obcinaNaziv"),
                *pos,
            ]
        )
    df = pd.DataFrame(rows, columns=LIVE_COLS)
    if len(df):
        df["start"], df["reported"] = _utc(df["start"]), _utc(df["reported"])
    return df


def merge_live(old: pd.DataFrame | None, new: pd.DataFrame, now: pd.Timestamp) -> tuple[pd.DataFrame, pd.Timestamp]:
    """(all events, start of the period the list covers). Within that period the new list replaces ours."""
    since = max(new["reported"].min(), now - pd.Timedelta(hours=48))
    if old is None or old.empty:
        return new.reset_index(drop=True), since
    key = ["start", "municipality"]
    old = old[old["reported"] < since]
    old = old[~pd.MultiIndex.from_frame(old[key]).isin(pd.MultiIndex.from_frame(new[key]))]
    return pd.concat([old, new], ignore_index=True).sort_values("start", ignore_index=True), since


def _ill_calls(years: set[int]) -> pd.DataFrame:
    """Start and municipality of what our copy of the report calls help with ill people, in these years."""
    found = []
    for y in sorted(years):
        path = source_dir(NAME) / "files" / f"interventions_{y}.json.gz"
        if path.exists():
            rows = json.loads(gzip.decompress(path.read_bytes()))["value"]
            found += [(r["nastanekCas"], r.get("obcinaNaziv")) for r in rows if r.get("dogodekPodskupinaId") == ILL]
    d = pd.DataFrame(found, columns=["start", "municipality"])
    return d.assign(start=_utc(d["start"])) if len(d) else d


def clear_ill(events: pd.DataFrame, ill: pd.DataFrame) -> pd.DataFrame:
    """Rows whose incident the report, or another row of the list, calls help with ill people lose their point and their
    name, also where the start was corrected (same time of report). ``cleared`` tells the importer to leave them out:
    the name is part of the id of an event."""
    events = events.copy()
    before = events["cleared"] if "cleared" in events else pd.Series(False, index=events.index)
    events["cleared"] = before.eq(True)
    named = events["event"].fillna("").str.lower().str.contains("obolel")
    keys = lambda d, time: pd.MultiIndex.from_arrays([d[time], d["municipality"].fillna("")])
    own = named | events["cleared"]
    if len(ill):
        own |= keys(events, "start").isin(keys(ill, "start"))
    own |= keys(events, "start").isin(keys(events[own], "start"))
    own |= keys(events, "reported").isin(keys(events[own], "reported"))
    events.loc[own & ~named, "cleared"] = True
    events.loc[events["cleared"], "event"] = None
    events.loc[own, ["lat", "lon"]] = float("nan")
    return events


def live_series(events: pd.DataFrame, since: pd.Timestamp, now: pd.Timestamp) -> tuple[pd.DataFrame, dict]:
    """Full hours inside the covered period; the newest full hour waits, as reports come in late."""
    hours = pd.date_range(since.ceil("h"), now.floor("h") - pd.Timedelta(hours=1), freq="h", inclusive="left")
    if not len(hours):
        return pd.DataFrame(), {}
    names = {s: n for s, n in LIVE_TYPES.values()}
    slug = events["type"].map(lambda t: LIVE_TYPES[t][0] if t in LIVE_TYPES else _slug(t or "other"))
    names.update({s: t for s, t in zip(slug, events["type"]) if s not in names})
    g = _counts(slug, events["start"].dt.floor("h"), hours, list(names))
    g.insert(0, "total", g.sum(axis=1))
    names["total"] = ALL
    long = g.rename_axis(index="timestamp", columns="key").stack().rename("value").reset_index()
    long["series_id"] = "spin:live:" + long.pop("key") + ":live_incidents_1h"
    meta = {
        s: {
            "series_id": f"spin:live:{s}:live_incidents_1h",
            "domain": DOMAIN,
            "variable": "live_incidents_1h",
            "freq": "1h",
            "unit": "incidents/h",
            "region": "SI",
            "category": s,
            "category_name": n,
            "region_name": "Slovenia",
            "name": f"Slovenia: {n}",
            "table_title": TITLES["live_incidents_1h"],
        }
        for s, n in names.items()
    }
    return long, meta


def run_live(sess=None) -> int:
    sess = sess or calm_session()
    r = sess.get(SITE + "assets/data/lokacija.json", timeout=60)
    items = _value(r)
    stamp = lambda h: pd.Timestamp(parsedate_to_datetime(r.headers[h])).tz_convert("UTC")
    now = stamp("Last-Modified")  # when the list was made; our own clock is not needed
    if stamp("Date") - now > pd.Timedelta(hours=3):
        raise RuntimeError(f"SPIN: the live list is from {now}")
    if not items:
        raise RuntimeError("SPIN: the live list is empty")
    store = source_dir(NAME) / "files" / "live_events.parquet"
    store.parent.mkdir(parents=True, exist_ok=True)
    events, since = merge_live(pd.read_parquet(store) if store.exists() else None, parse_live(items), now)
    events = clear_ill(events, _ill_calls(set(events["start"].dt.tz_convert(TZ).dt.year)))
    tmp = store.with_name(store.name + ".part")
    events.to_parquet(tmp, index=False)
    tmp.replace(store)
    note_events_file(NAME, store)  # the loader makes events of it (plan 10)
    df, meta = live_series(events, since, now)
    for month, part in df.groupby(df["timestamp"].dt.strftime("%Y%m")) if len(df) else ():
        name = f"live_{month}"
        f = out_path(NAME, name)
        if f.exists():
            part = pd.concat([pd.read_parquet(f), part]).drop_duplicates(["series_id", "timestamp"], keep="last")
        save_frame(part, NAME, name)
    known = source_dir(NAME) / "series.jsonl"
    text = known.read_text(encoding="utf-8") if known.exists() else ""
    if any(f'"{s}"' not in text for s in meta):  # rarely: the archive job writes the same file
        write_series_meta(NAME, meta.values())
    return len(items)


def run(product: str, opts: Options) -> list[str] | None:
    if product == "live":
        if opts.dry_run:
            return []
        log.info("[%s] %d incidents on the live list", NAME, run_live())
        return None
    return run_archive(opts)
