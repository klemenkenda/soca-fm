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
         Run it on a schedule (cron / Windows Task Scheduler) or with
         --loop-minutes to BUILD our own archive going forward.

Historical hourly counts must be requested from DRSI (gp.drsi@gov.si) / DARS;
put received files under data/raw/traffic/manual/.
Monthly motorway counts per counting place are in SiStat (2284803S/2284804S).
"""
from __future__ import annotations

import gzip
import io
import logging
import re
import time

import pandas as pd

from .common import (already_done, get_secret, get_session, save_frame, save_raw,
                     source_dir, write_series_meta)

NAME = "traffic"
DOMAIN = "mobility"
DESCRIPTION = "DRSI/DARS traffic: annual PLDP per site, daily bicycle counts, real-time NAP counter poller"
AUTH = "NAP_USERNAME/NAP_PASSWORD (only for --what nap)"
PROVENANCE = dict(
    publisher="Direkcija RS za infrastrukturo (DRSI); live counters via NAP, the Slovenian National Access Point "
              "for road traffic data",
    landing="https://podatki.gov.si/dataset/pldp-karte-prometnih-obremenitev",
    endpoints=["https://podatki.gov.si/api/3/action/package_show", "https://b2b.nap.si/uc/user/token",
               "https://b2b.nap.si/data/b2b.counters.geojson.sl_SI"],
    licence="CC BY 4.0 (PLDP and bicycle counts, OPSI); NAP live counters: terms accepted at NAP B2B registration",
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
        val_cols = [c for c in df.columns[9:] if df[c].notna().any()
                    and _num(df[c]).notna().mean() > 0.5]
        for c in val_cols:
            v = _num(df[c])
            sid = "drsi:pldp:" + df[site_col] + ":" + _slug(c)
            rows.append(pd.DataFrame({"series_id": sid, "timestamp": pd.Timestamp(year, 1, 1),
                                      "value": v}))
        for _, rr in df.iterrows():
            meta[rr[site_col]] = {"site_name": rr[name_col], "road": rr.iloc[1],
                                  "section": rr.iloc[3]}
    if rows:
        out = pd.concat(rows).dropna(subset=["value"]).drop_duplicates(["series_id", "timestamp"])
        save_frame(out, NAME, "pldp_annual")
        write_series_meta(NAME, [
            {"series_id": sid, "domain": DOMAIN, "freq": "1Y", "unit": "vehicles/day",
             "site": sid.split(":")[2], **meta.get(sid.split(":")[2], {})}
            for sid in out["series_id"].unique()])


def run_bikes(sess, force: bool):
    for res in _ckan_resources(sess, "dnevni-promet-kolesarjev-na-stevnih-mestih"):
        if res["format"].lower() != "csv":
            continue
        fname = res["url"].rsplit("/", 1)[-1]
        name = "bikes_" + fname.rsplit(".", 1)[0]
        if already_done(NAME, name) and not force:
            continue
        r = sess.get(res["url"], timeout=120)
        r.raise_for_status()
        save_raw(r.content, NAME, fname)
        df = _read_csv(io.BytesIO(r.content), header=1)
        df = df.loc[:, [c for c in df.columns if not c.startswith("Unnamed")]]
        df["Datum"] = pd.to_datetime(df["Datum"], format="%d.%m.%Y", errors="coerce")
        long = df.melt(id_vars="Datum", var_name="site", value_name="value").dropna(subset=["Datum"])
        long["site_id"] = long["site"].str.split().str[0]
        long["series_id"] = "drsi:bikes:" + long["site_id"] + ":daily"
        save_frame(long.rename(columns={"Datum": "timestamp"})[["series_id", "timestamp", "value"]],
                   NAME, name)
        sites = long.drop_duplicates("series_id")
        write_series_meta(NAME, [
            {"series_id": r_["series_id"], "domain": DOMAIN, "freq": "1D", "unit": "bicycles/day",
             "site": r_["site_id"], "site_name": " ".join(r_["site"].split()[1:])}
            for _, r_ in sites.iterrows()])


# --------------------------------------------------------------------------- #
def _parse_nap(gj: dict, fetched: pd.Timestamp) -> pd.DataFrame:
    rows = []
    for f in gj.get("features", []):
        p = f.get("properties", {})
        fid = str(f.get("id") or p.get("id"))
        ts = None
        if p.get("stevci_datum") and p.get("stevci_ura"):
            ts = pd.to_datetime(f"{p['stevci_datum']} {p['stevci_ura']}", dayfirst=True, errors="coerce")
            if ts is not pd.NaT and ts is not None:
                ts = ts.tz_localize("Europe/Ljubljana", ambiguous="NaT", nonexistent="NaT")
        if ts is None or pd.isna(ts):
            ts = fetched
        for key, var in [("stevci_stev", "veh_per_h"), ("stevci_hit", "speed_kmh"),
                         ("stevci_gap", "gap_s"), ("stevci_occ", "occupancy_x10")]:
            if key in p:
                rows.append((f"nap:counter:{fid}:{var}", ts, p[key], p.get("stevci_stat")))
    return pd.DataFrame(rows, columns=["series_id", "timestamp", "value", "quality_flag"])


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
            raise RuntimeError(f"NAP token request refused ({r.status_code}) — check NAP_USERNAME "
                               "(registered e-mail) / NAP_PASSWORD")
        r.raise_for_status()
        js = r.json()
        self.tok, self.refresh = js["access_token"], js.get("refresh_token")
        self.expires = time.time() + float(js.get("expires_in", 3600)) - 300

    def header(self, force: bool = False) -> dict:
        if force or self.tok is None:
            self._grant({"grant_type": "password", "username": get_secret("NAP_USERNAME"),
                         "password": get_secret("NAP_PASSWORD")})
        elif time.time() > self.expires:
            try:
                self._grant({"grant_type": "refresh_token", "refresh_token": self.refresh})
            except Exception:
                return self.header(force=True)
        return {"Authorization": f"bearer {self.tok}"}


def run_nap(sess, loop_minutes: float | None):
    auth = NapAuth(sess)
    while True:
        fetched = pd.Timestamp.now(tz="UTC").floor("min")
        try:
            r = sess.get(NAP_URL, headers=auth.header(), timeout=60)
            if r.status_code == 401:  # token revoked/expired early → log in again once
                r = sess.get(NAP_URL, headers=auth.header(force=True), timeout=60)
            if r.status_code in (401, 403):
                raise RuntimeError(f"NAP: {r.status_code} on the counters dataset — is the permission for "
                                   "'Traffic counters (slovene GeoJSON)' approved in your NAP profile?")
            r.raise_for_status()
            stamp = fetched.strftime("%Y%m%dT%H%M")
            save_raw(gzip.compress(r.content), NAME, f"nap/{fetched:%Y%m%d}/counters_{stamp}.geojson.gz")
            df = _parse_nap(r.json(), fetched)
            save_frame(df, NAME, f"nap_{stamp}")
        except Exception as e:  # keep polling
            log.error("NAP poll failed: %s", e)
            if not loop_minutes:
                raise
        if not loop_minutes:
            break
        time.sleep(loop_minutes * 60)


# --------------------------------------------------------------------------- #
def add_arguments(p):
    p.add_argument("--what", default="pldp,bikes", help="comma list of pldp, bikes, nap")
    p.add_argument("--loop-minutes", type=float, default=None,
                   help="nap: keep polling every N minutes (otherwise one snapshot)")
    p.add_argument("--force", action="store_true")


def run(args):
    sess = get_session()
    for what in args.what.split(","):
        {"pldp": lambda: run_pldp(sess, args.force),
         "bikes": lambda: run_bikes(sess, args.force),
         "nap": lambda: run_nap(sess, args.loop_minutes)}[what.strip()]()
