"""Slovenian road-traffic counts (DRSI / DARS) — covariates for NO2 / PM.

There is NO public archive of historical hourly counter data. Options:

  pldp   Annual average daily traffic (PLDP) per counting site, OPSI dataset
         'pldp-karte-prometnih-obremenitev' (csv 2018→; xls/xlsx 1997→ stored raw).
  bikes  Daily bicycle counts at ~35 DRSI sites (OPSI 'dnevni-promet-kolesarjev-
         na-stevnih-mestih', currently 2025 only).
  nap    Real-time counters (vehicles/h, speed, gap, occupancy per lane, ~5-min
         update) from the National Access Point (b2b.nap.si). Requires a free
         B2B account at https://www.nap.si/en/registration (NAP_USERNAME = registered
         e-mail, NAP_PASSWORD) plus an approved permission for the dataset
         "Traffic counters (slovene GeoJSON)"; OAuth2 bearer token (NapAuth).
         A poller (``ingest/poller.py``): ``traffic nap`` keeps asking every 15 minutes,
         ``traffic nap --once`` asks once. Each poll is staged under ``_polls/<UTC day>/`` and a
         finished day is merged into ``nap_<day>``; the raw answer of every poll is kept.

Historical hourly counts must be requested from DRSI (gp.drsi@gov.si) / DARS;
put received files under data/raw/traffic/manual/.
Monthly motorway counts per counting place are in SiStat (2284803S/2284804S).
"""

from __future__ import annotations

import datetime as dt
import io
import json
import logging
import re
import time

import pandas as pd

from . import timeutil
from .common import get_secret, get_session, save_frame, save_raw, source_dir, write_series_meta
from .chunks import Chunk, run_chunks
from .contract import Alias, Connector, Download, Options, Product
from .meta import SeriesMeta
from .textutil import to_number
from .poller import FeedSpec, Poller

NAME = "traffic"
DOMAIN = "mobility"
DESCRIPTION = "DRSI/DARS traffic: annual PLDP per site, daily bicycle counts, real-time NAP counter poller"
AUTH = "NAP_USERNAME/NAP_PASSWORD (only for --what nap)"
PROVENANCE = dict(
    publisher="Direkcija RS za infrastrukturo (DRSI); live counters via NAP, the Slovenian National Access Point "
    "for road traffic data",
    landing="https://podatki.gov.si/dataset/pldp-karte-prometnih-obremenitev",
    endpoints=[
        "https://podatki.gov.si/api/3/action/package_show",
        "https://b2b.nap.si/uc/user/token",
        "https://b2b.nap.si/data/b2b.counters.geojson.sl_SI",
    ],
    licence="stated per dataset: CC BY 4.0 for PLDP and bicycle counts (OPSI), terms accepted at NAP B2B registration for the "
    "live counters",
    licence_url="https://podatki.gov.si/dataset/pldp-karte-prometnih-obremenitev",
    attribution="Vir: DRSI, Prometne obremenitve / Štetje kolesarjev (OPSI, CC BY 4.0); live counters: NAP, "
    "https://www.nap.si",
    notes="Bicycle counts: https://podatki.gov.si/dataset/pldp-stevna-mesta-kolesarji. See nap.PROVENANCE for NAP.",
    watch=["NAP live counters under NAP B2B registration terms"],
    checked="2026-12-19",
)

CKAN = "https://podatki.gov.si/api/3/action/package_show"
NAP_URL = "https://b2b.nap.si/data/b2b.counters.geojson.sl_SI"
log = logging.getLogger(__name__)


def _ckan_resources(sess, pkg: str) -> list[dict]:
    r = sess.get(CKAN, params={"id": pkg}, timeout=60)
    r.raise_for_status()
    return r.json()["result"]["resources"]


def _num(s: pd.Series) -> pd.Series:
    """'25.724' (Slovenian thousands separator) -> 25724; '2,5' -> 2.5."""
    s = s.astype(str).str.strip().str.replace(".", "", regex=False).str.replace(",", ".", regex=False)
    return pd.to_numeric(s, errors="coerce")


def _read_csv(src, **kw) -> pd.DataFrame:
    """OPSI CSVs come as UTF-8 (BOM), Windows-1250 or DOS cp852 depending on the year."""
    raw = src.read() if hasattr(src, "read") else open(src, "rb").read()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp1250")
        if "ćtev" in text[:2000]:  # cp852 bytes mis-decoded as cp1250 (Š -> ć)
            text = raw.decode("cp852")
    return pd.read_csv(io.StringIO(text), sep=";", dtype=str, **kw)


def _slug(s: str) -> str:
    s = re.sub(r"\s+", " ", s).strip().lower()
    return re.sub(r"[^0-9a-zčšž]+", "_", s).strip("_")


# --------------------------------------------------------------------------- #
def run_pldp(sess, force: bool):
    rows, meta = [], {}
    for res in _ckan_resources(sess, "pldp-karte-prometnih-obremenitev"):
        fname = res["url"].rsplit("/", 1)[-1]
        m = re.search(r"(19|20)\d{2}", fname)
        if not m or res["format"].lower() not in ("csv", "xls", "xlsx"):
            continue
        year = int(m.group(0))
        files_dir = source_dir(NAME) / "files"
        if force or not (files_dir / fname).exists():
            r = sess.get(res["url"], timeout=120)
            r.raise_for_status()
            save_raw(r.content, NAME, fname)
        if res["format"].lower() != "csv":
            continue  # xls(x) kept raw for pre-2018 years (needs openpyxl/xlrd to parse)
        df = _read_csv(files_dir / fname)
        df.columns = [re.sub(r"\s+", " ", c).strip() for c in df.columns]
        # fixed column layout: 1 road, 3 section, 6 site id, 7 site name, 9.. counts
        site_col, name_col = df.columns[6], df.columns[7]
        df = df[df[site_col].notna()].copy()
        df[site_col] = df[site_col].str.strip()
        val_cols = [c for c in df.columns[9:] if df[c].notna().any() and _num(df[c]).notna().mean() > 0.5]
        for c in val_cols:
            v = _num(df[c])
            sid = "drsi:pldp:" + df[site_col] + ":" + _slug(c)
            rows.append(pd.DataFrame({"series_id": sid, "timestamp": pd.Timestamp(year, 1, 1), "value": v}))
        for _, rr in df.iterrows():
            meta[rr[site_col]] = {"site_name": rr[name_col], "road": rr.iloc[1], "section": rr.iloc[3]}
    if rows:
        out = pd.concat(rows).dropna(subset=["value"]).drop_duplicates(["series_id", "timestamp"])
        save_frame(out, NAME, "pldp_annual")
        write_series_meta(
            NAME,
            [
                SeriesMeta(
                    sid,
                    domain=DOMAIN,
                    station_id=sid.split(":")[2],
                    station_name=_text(meta.get(sid.split(":")[2], {}).get("site_name")),
                    variable=sid.split(":")[3],
                    unit="vehicles/day",
                    period="1 year",
                    time_source="feed",
                    aliases={"site": "station_id", "site_name": "station_name"},
                    extra={
                        "freq": "1Y",
                        **{k: v for k, v in meta.get(sid.split(":")[2], {}).items() if k != "site_name"},
                    },
                )
                for sid in out["series_id"].unique()
            ],
        )


def _text(x) -> str | None:
    return x.strip() if isinstance(x, str) and x.strip() else None


def run_bikes(sess, opts: Options) -> list[str]:
    """One table per CSV file of the catalogue; a file whose table is on disk is not fetched again."""
    files = [
        res["url"]
        for res in _ckan_resources(sess, "dnevni-promet-kolesarjev-na-stevnih-mestih")
        if res["format"].lower() == "csv"
    ]
    todo = [Chunk("bikes_" + url.rsplit("/", 1)[-1].rsplit(".", 1)[0], item=url) for url in files]
    sites: dict[str, pd.DataFrame] = {}

    def fetch_one(c: Chunk):
        r = sess.get(c.item, timeout=120)
        r.raise_for_status()
        save_raw(r.content, NAME, c.item.rsplit("/", 1)[-1])
        df = _read_csv(io.BytesIO(r.content), header=1)
        df = df.loc[:, [col for col in df.columns if not col.startswith("Unnamed")]]
        df["Datum"] = pd.to_datetime(df["Datum"], format="%d.%m.%Y", errors="coerce")
        long = df.melt(id_vars="Datum", var_name="site", value_name="value").dropna(subset=["Datum"])
        long["site_id"] = long["site"].str.split().str[0]
        long["series_id"] = "drsi:bikes:" + long["site_id"] + ":daily"
        sites[c.name] = long.drop_duplicates("series_id")
        return long.rename(columns={"Datum": "timestamp"})[["series_id", "timestamp", "value"]]

    def after(c: Chunk, df) -> None:
        write_series_meta(
            NAME,
            [
                SeriesMeta(
                    r_["series_id"],
                    domain=DOMAIN,
                    station_id=r_["site_id"],
                    station_name=_text(" ".join(r_["site"].split()[1:])),
                    variable="daily",
                    unit="bicycles/day",
                    period="1 day",
                    time_source="feed",
                    aliases={"site": "station_id", "site_name": "station_name"},
                    extra={"freq": "1D"},
                )
                for _, r_ in sites.pop(c.name).iterrows()
            ],
        )

    return run_chunks(NAME, todo, fetch_one, opts, after=after)


# --------------------------------------------------------------------------- #
def _parse_nap(gj: dict, fetched: pd.Timestamp) -> pd.DataFrame:
    rows = []
    for f in gj.get("features", []):
        p = f.get("properties", {})
        fid = str(f.get("id") or p.get("id"))
        ts = None
        if p.get("stevci_datum") and p.get("stevci_ura"):
            ts = pd.to_datetime(f"{p['stevci_datum']} {p['stevci_ura']}", dayfirst=True, errors="coerce")
            if ts is not pd.NaT and ts is not None:  # the repeated autumn hour: the pass we are in
                ts = timeutil.local_to_utc_near(ts, fetched)
        if ts is None or pd.isna(ts):  # a counter without a time of its own
            ts = fetched
        for key, var in COUNTER_KEYS.items():
            if key in p:
                rows.append((f"nap:counter:{fid}:{var}", ts, p[key], p.get("stevci_stat")))
    return pd.DataFrame(rows, columns=["series_id", "timestamp", "value", "quality_flag"])


COUNTER_VARS = {"veh_per_h": "vehicles/h", "speed_kmh": "km/h", "gap_s": "s", "occupancy_x10": "0.1 %"}
COUNTER_KEYS = {
    "stevci_stev": "veh_per_h",
    "stevci_hit": "speed_kmh",
    "stevci_gap": "gap_s",
    "stevci_occ": "occupancy_x10",
}


def counters_meta(gj: dict) -> list[SeriesMeta]:
    """What the feed says about each counter: where it is, on which road, lane and direction.
    Positions come in the old national grid (D48/GK, EPSG:3912) and are converted."""
    from .geo import grid_to_wgs84

    feats = [
        (str(f.get("id") or f.get("properties", {}).get("id")), f.get("properties", {})) for f in gj.get("features", [])
    ]
    if not feats:
        return []
    east = [to_number(p.get("stevci_geoX")) for _, p in feats]
    north = [to_number(p.get("stevci_geoY")) for _, p in feats]
    ok = [e is not None and n is not None and e > 0 and n > 0 for e, n in zip(east, north)]
    lat, lon = grid_to_wgs84(
        [n if k else 0.0 for n, k in zip(north, ok)], [e if k else 0.0 for e, k in zip(east, ok)], old=True
    )
    out = []
    for i, (fid, p) in enumerate(feats):
        pos = ok[i] and 44.0 < float(lat[i]) < 48.0 and 12.0 < float(lon[i]) < 18.0  # in or near Slovenia
        site = _text(p.get("stevci_lokacija")) or fid.split("-")[0]
        extra = {
            "dataset": "nap_counters",
            "lane_id": fid,
            "freq": "5min",
            "road": _text(p.get("stevci_cestaOpis")),
            "road_section": _text(p.get("stevci_odsek")),
            "chainage": _text(p.get("stevci_stacionaza")),
            "direction": _text(p.get("stevci_smerOpis")),
            "lane": _text(p.get("stevci_pasOpis")),
            "region": _text(p.get("stevci_regija")),
            "vmax_kmh": to_number(p.get("stevci_vmax")),
            "quality_flag_note": "feed status code stevci_stat (0-6, not documented)",
        }
        for key, var in COUNTER_KEYS.items():
            if key in p:
                out.append(
                    SeriesMeta(
                        f"nap:counter:{fid}:{var}",
                        domain=DOMAIN,
                        station_id=f"counter-{site}",
                        station_name=_text(p.get("stevci_lokacijaOpis")) or site,
                        variable=var,
                        unit=COUNTER_VARS[var],
                        period="5 minutes",
                        lat=round(float(lat[i]), 6) if pos else None,
                        lon=round(float(lon[i]), 6) if pos else None,
                        coord_source="feed, converted from EPSG:3912" if pos else None,
                        extra={k: v for k, v in extra.items() if v is not None},
                    )
                )
    return out


NAP_TOKEN_URL = "https://b2b.nap.si/uc/user/token"


class NapAuth:
    """OAuth2 password grant per NAP 'B2B data sharing' instructions (v. 2024-04-04):
    POST grant_type=password&username=<registered e-mail>&password=… → bearer token
    (~24 h), renewed with grant_type=refresh_token, or a fresh login on 401."""

    def __init__(self, sess):
        self.sess, self.tok, self.refresh, self.expires = sess, None, None, 0.0

    def _grant(self, data: dict) -> None:
        r = self.sess.post(NAP_TOKEN_URL, data=data, timeout=60)
        if r.status_code in (400, 401):
            raise RuntimeError(
                f"NAP token request refused ({r.status_code}) — check NAP_USERNAME (registered e-mail) / NAP_PASSWORD"
            )
        r.raise_for_status()
        js = r.json()
        self.tok, self.refresh = js["access_token"], js.get("refresh_token")
        self.expires = time.time() + float(js.get("expires_in", 3600)) - 300

    def header(self, force: bool = False) -> dict:
        if force or self.tok is None:
            self._grant(
                {
                    "grant_type": "password",
                    "username": get_secret("NAP_USERNAME"),
                    "password": get_secret("NAP_PASSWORD"),
                }
            )
        elif time.time() > self.expires:
            try:
                self._grant({"grant_type": "refresh_token", "refresh_token": self.refresh})
            except Exception:
                return self.header(force=True)
        return {"Authorization": f"bearer {self.tok}"}


EVERY = dt.timedelta(minutes=15)
SPEC = Connector(
    name=NAME,
    domain=DOMAIN,
    title=DESCRIPTION,
    auth=AUTH,
    provenance=PROVENANCE,
    products=[
        Product("pldp", mode="backfill", chunked=False),  # one table, rebuilt from the yearly files
        Product("bikes", mode="backfill", chunked=False),  # one table per file of the catalogue
        Product(
            "nap",
            mode="poll",
            every=EVERY,
            critical=True,
            job="traffic_nap",
            args="--what nap --loop-minutes 15",
            title="NAP traffic counters",
            hosts=("sentinel", "atena"),
            feeds={"nap": dt.timedelta(minutes=50)},
        ),
    ],
    default=("pldp", "bikes"),
    aliases=[Alias("--what", to="product"), Alias("--loop-minutes", to="every")],
    # the commands of the scheduler's download queue
    downloads=[
        Download("--what pldp,bikes", queue="noauth:stats_energy"),
    ],
)


class Counters(Poller):
    """The NAP counters: only the present is published, so every poll and its raw answer are kept."""

    source = NAME

    def __init__(self, session=None, every: dt.timedelta = EVERY):
        self.feeds = {"nap": FeedSpec(every=every, raw_every=1)}  # the counters carry their own time
        self.session = session
        self.auth = None

    def fetch(self, feed: str) -> bytes:
        self.session = self.session or get_session()
        self.auth = self.auth or NapAuth(self.session)
        r = self.session.get(NAP_URL, headers=self.auth.header(), timeout=60)
        if r.status_code == 401:  # token revoked/expired early → log in again once
            r = self.session.get(NAP_URL, headers=self.auth.header(force=True), timeout=60)
        if r.status_code in (401, 403):
            raise RuntimeError(
                f"NAP: {r.status_code} on the counters dataset — is the permission for "
                "'Traffic counters (slovene GeoJSON)' approved in your NAP profile?"
            )
        r.raise_for_status()
        return r.content

    def parse(self, feed: str, payload: bytes, fetched_at: pd.Timestamp):
        gj = json.loads(payload)
        try:
            metas = counters_meta(gj)
        except Exception as e:  # the description must never cost a poll: the values are stored without it
            log.warning("[%s] the counters could not be described: %s: %s", NAME, type(e).__name__, e)
            metas = None
        return _parse_nap(gj, fetched_at), metas

    def raw_name(self, feed: str, fetched_at: pd.Timestamp) -> str:  # where the raw answers always went
        return f"nap/{fetched_at:%Y%m%d}/counters_{fetched_at:%Y%m%dT%H%M}.geojson.gz"


# --------------------------------------------------------------------------- #
def run(product: str, opts: Options) -> list[str] | None:
    if opts.dry_run:
        return []
    if product == "nap":
        poller = Counters(every=opts.every or EVERY)
        if not opts.once:
            poller.run()  # for ever
        stats = poller.run(once=True)
        if stats.get("nap", 0) < 0:
            raise RuntimeError("the NAP counters could not be read")
        return None
    sess = get_session()
    if product == "bikes":
        return run_bikes(sess, opts)
    run_pldp(sess, opts.force)
    return None
