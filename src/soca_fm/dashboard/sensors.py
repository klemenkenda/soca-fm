"""Sensor explorer backend: sites on a map, their series, and readings straight from the archive.

Sites are built from every source's series.jsonl (rebuilt when those change). A site is one
place of one source (station, point, zone, counter); its series are the variables measured
there. Readings are read from the archive's tidy Parquet tables, located through the
dashboard inventory's per-file series sets, so new files are picked up at the next scan
(staged poller snapshots included).
"""
from __future__ import annotations

import json
import logging
import threading
import time
from pathlib import Path

import pandas as pd

from .. import semantics, thresholds
from ..ingest.common import DATA_DIR

RAW = DATA_DIR / "raw"
SIG_KEEP_S = 30           # how long the list of series.jsonl files is trusted without looking again
REBUILD_GAP_S = 300       # a rebuild is ten seconds of work that slows every request: not more often than this
WARN_KEEP_S = 120         # warnings older than this are worked out anew (behind the request)
log = logging.getLogger("soca_fm.dashboard.sensors")

# top level of the tree: what kind of "sensor" a source is
CATEGORY = {
    "arso_hydro": "In-situ sensors", "arso_live": "In-situ sensors", "arso_meteo": "In-situ sensors",
    "nap": "In-situ sensors", "eea_aq": "In-situ sensors", "traffic": "In-situ sensors",
    "published": "Published datasets",
    "copernicus_cds": "Models & reanalysis", "eobs": "Models & reanalysis", "nasa_power": "Models & reanalysis",
    "open_meteo": "Models & reanalysis", "ecmwf_opendata": "Models & reanalysis", "cmems": "Models & reanalysis",
    "lightning": "Satellite",
    "gee": "Satellite", "eo_sites": "Satellite", "cdse_stats": "Satellite", "modis_ornl": "Satellite",
    "goriva": "In-situ sensors", "plants_live": "In-situ sensors", "nib_buoy": "In-situ sensors",
    "atena": "In-situ sensors",
    "sunseed": "In-situ sensors", "radioaktivnost": "In-situ sensors", "sensor_community": "In-situ sensors",
}
SITE_KEYS = ("station_id", "point_id", "station", "zone", "site", "station_code", "region")
NAME_KEYS = ("station_name", "point_name", "zone_name", "region_name", "site_name", "name", "station_code")
GROUP_KEYS = ("dataset", "product", "kind", "api", "table")
VAR_KEYS = ("variable", "pollutant", "param", "band", "statistic")


def site_key(source: str, m: dict) -> str:
    """The place a series belongs to, within its source."""
    key = next((str(m[k]) for k in SITE_KEYS if m.get(k) not in (None, "")), None) or "SI"
    if source == "nap" and m.get("dataset"):      # DARS and DRSI number their stations independently
        return f"{m['dataset']}:{key}"
    return key


def _f(x):
    try:
        v = float(x)
        return v if v == v else None
    except (TypeError, ValueError):
        return None


def _zone_coords() -> dict[str, tuple[float, float]]:
    """NUTS3 region centroids and town points (ids as used by gee/cdse zones)."""
    out = {}
    try:
        from ..ingest.geo import TOWNS, region_centroids
        for p in list(region_centroids()) + list(TOWNS):
            out[p.id] = (p.lat, p.lon)
            if getattr(p, "name", None):
                out.setdefault(p.name, (p.lat, p.lon))
    except Exception as e:  # geo layers not cached yet
        log.warning("zone coordinates unavailable: %s", e)
    return out


class SensorIndex:
    def __init__(self, inventory=None):
        self.inventory = inventory          # collect.Inventory (per-file series sets)
        self.lock = threading.Lock()
        self.sites: dict[str, dict] = {}
        self.series: dict[str, dict] = {}   # series_id -> meta (+ site id)
        self.warn_lock = threading.Lock()
        self._sig = None
        self._zones = None
        from .series_store import Store
        self.store = Store()        # read-optimised copy (series_store.py); delta files read directly

    # ------------------------------------------------------------------ catalogue
    def _signature(self):
        hit = getattr(self, "_sig_seen", None)
        if hit and time.time() - hit[0] < SIG_KEEP_S:
            return hit[1]
        sig = self._signature_now()
        self._sig_seen = (time.time(), sig)
        return sig

    @staticmethod
    def _signature_now():
        sig = []
        for f in sorted(RAW.glob("*/series.jsonl")):
            try:
                st = f.stat()
                sig.append((f.parent.name, st.st_size, st.st_mtime))
            except OSError:
                pass
        # edits to the semantic table rebuild the index too (not a source: it has no series.jsonl)
        sig.append(("_semantics", 0, semantics.TABLE.stat().st_mtime))
        sig.append(("_thresholds", 0, thresholds.TABLE.stat().st_mtime))
        return tuple(sig)

    def refresh(self) -> None:
        """Make sure there is an index. The first one is built here; later ones are built in the
        background while requests are answered from the previous one."""
        sig = self._signature()
        if sig == self._sig:
            return
        if self._sig is None:
            with self.lock:
                if self._sig is None:
                    self._build(sig)
            return
        if time.time() - getattr(self, "_built_at", 0) < REBUILD_GAP_S:
            return
        if self.lock.acquire(blocking=False):
            def work():
                try:
                    self._build(sig)
                except Exception:
                    log.exception("sensor index not rebuilt")
                finally:
                    self.lock.release()
            threading.Thread(target=work, daemon=True, name="sensor-index").start()

    def _build(self, sig) -> None:
        t0 = time.time()
        th_rows = thresholds.rows()
        sem_table = semantics.rows()
        if self._zones is None:
            self._zones = _zone_coords()
        sites, series, metas = {}, {}, {}
        high_water = {}             # (site, variable) -> ARSO's three high-water thresholds
        for src, _, _ in sig:
            path = RAW / src / "series.jsonl"
            try:
                lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError:
                continue
            for line in lines:
                try:
                    m = json.loads(line)
                except ValueError:
                    continue
                sid = m.get("series_id")
                if not sid:
                    continue
                key = site_key(src, m)
                site_id = f"{src}:{key}"
                if src == "arso_live" and sid.startswith("arso:hydro:"):
                    site_id = f"arso_hydro:{key}"   # same station as the hydro archive: one site
                s = sites.get(site_id)
                if s is None:
                    lat, lon = _f(m.get("lat")), _f(m.get("lon"))
                    if lat is None and self._zones:
                        z = self._zones.get(key.rsplit(":", 1)[-1]) or self._zones.get(str(m.get("zone_name") or ""))
                        if z:
                            lat, lon = z
                    name = next((str(m[k]) for k in NAME_KEYS if m.get(k)), None) or key
                    if key == "SI" and name == "SI":
                        name = "Slovenia"
                    cat = CATEGORY.get(src, "National & statistics")
                    if lat is None and cat == "In-situ sensors":
                        cat = "In-situ sensors"   # stays in the tree, just not on the map
                    s = sites[site_id] = {
                        "id": site_id, "name": name, "source": src, "category": cat,
                        "domain": m.get("domain") or "other", "lat": lat, "lon": lon,
                        "elevation": _f(m.get("elevation")), "groups": set(), "leaves": set(),
                        "sources": set(), "n": 0,
                        "extra": {k: m[k] for k in ("water_body", "station_type", "road", "zone_type", "kind")
                                  if m.get(k)},
                        "approx": str(m.get("coord_source") or "").startswith("approximate"),
                    }
                if _f(m.get("lat")) is not None and (s["lat"] is None or (s.get("approx") and not
                        str(m.get("coord_source") or "").startswith("approximate"))):   # prefer official coords
                    s["lat"], s["lon"] = _f(m.get("lat")), _f(m.get("lon"))
                    s["approx"] = str(m.get("coord_source") or "").startswith("approximate")
                grp = next((str(m[k]) for k in GROUP_KEYS if m.get(k)), None) or ("live" if src == "arso_live" else "all")
                s["groups"].add(grp)
                s["leaves"].add((src, grp))
                s["sources"].add(src)
                s["n"] += 1
                var = next((str(m[k]) for k in VAR_KEYS if m.get(k)), None) or sid.rsplit(":", 1)[-1]
                sem = semantics.lookup(src, m, sem_table)   # flat: long name, quantity, setting, outdoor, kind, range
                metas[sid] = m
                series[sid] = {"id": sid, "site": site_id, "source": src, "group": grp, "variable": var,
                               "unit": sem["unit"], "freq": m.get("freq") or "",
                               "description": m.get("description") or "",
                               "statistic": m.get("statistic") or "",
                               **{k: sem[k] for k in ("long_name", "quantity", "setting", "outdoor", "kind",
                                                      "valid_min", "valid_max")}}
                if m.get("high_water"):
                    high_water[(site_id, var)] = m["high_water"]
                if (src, var) in th_rows:
                    series[sid]["thresholds"] = (src, var, m)      # resolved below
        # the live feed's high-water thresholds hold for the station's archive series as well
        for v in series.values():
            if "thresholds" in v:
                src, var, m = v["thresholds"]
                hw = m.get("high_water") or high_water.get((v["site"], var))
                v["thresholds"] = thresholds.lookup(src, var, {**m, "high_water": hw})
        # one site per physical station when sources use different codes (match by place, ~500 m):
        # ARSO live meteo (text codes) -> meteo archive; EEA air quality (EoI codes) -> ARSO live AQ
        at_site: dict[str, list] = {}       # site -> its series, so a merge does not walk all series
        for v in series.values():
            at_site.setdefault(v["site"], []).append(v)
        for frm, dom, into in (("arso_live", "meteo", "arso_meteo"), ("eea_aq", "aq", "arso_live")):
            targets = [s for s in sites.values() if s["source"] == into and s["domain"] == dom and s["lat"] is not None]
            for s in [s for s in sites.values() if s["source"] == frm and s["domain"] == dom and s["lat"] is not None]:
                best = min(targets, key=lambda a: (a["lat"] - s["lat"]) ** 2 + ((a["lon"] - s["lon"]) * 0.69) ** 2, default=None)
                if best and ((best["lat"] - s["lat"]) ** 2 + ((best["lon"] - s["lon"]) * 0.69) ** 2) ** 0.5 < 0.0055:
                    for k in ("groups", "leaves", "sources"):
                        best[k] |= s[k]
                    best["n"] += s["n"]
                    moved = at_site.pop(s["id"], [])
                    for v in moved:
                        v["site"] = best["id"]
                    at_site.setdefault(best["id"], []).extend(moved)
                    del sites[s["id"]]
        # many sites without coordinates (road segments, counters, …): one entry per source/dataset
        nogeo: dict[tuple, list] = {}
        for s in sites.values():
            if s["lat"] is None and s["category"] != "National & statistics":
                nogeo.setdefault((s["source"], min(s["groups"])), []).append(s)
        for (src, grp), members in nogeo.items():
            if len(members) <= 50:
                continue
            agg_id = f"{src}:{grp}:*"
            agg = sites[agg_id] = {
                "id": agg_id, "name": f"{src} · {grp} — {len(members):,} locations without coordinates", "source": src,
                "category": members[0]["category"], "domain": members[0]["domain"], "lat": None, "lon": None,
                "elevation": None, "groups": set(), "leaves": set(), "sources": {src}, "n": 0, "extra": {}, "approx": False,
                "members": len(members)}
            for m in members:
                agg["groups"] |= m["groups"]
                agg["leaves"] |= m["leaves"]
                agg["n"] += m["n"]
                del sites[m["id"]]
            for m in members:
                for v in at_site.pop(m["id"], []):
                    v["location"] = v["site"].split(":", 1)[1]
                    v["site"] = agg_id
        # series of one place with the same name: say what tells them apart
        names = semantics.distinguish(((v["site"], v.get("location"), v["statistic"]), v["long_name"], v["source"], metas[sid])
                                      for sid, v in series.items())
        for sid, name in names.items():
            series[sid]["long_name"] = name
        for s in sites.values():
            s["groups"] = sorted(s["groups"])
            s["leaves"] = sorted(s["leaves"])
            s["sources"] = sorted(s["sources"])
        self.sites, self.series, self._sig = sites, series, sig
        self._built_at = time.time()
        log.info("sensor index: %d sites, %d series (%.1f s)", len(sites), len(series), time.time() - t0)

    def site_last(self) -> dict[str, float]:
        """Newest reading per site (epoch s): exact per series from the series store,
        plus files newer than the store build (per file). Cached for a minute."""
        hit = getattr(self, "_last", None)
        if hit and time.time() - hit[0] < 60:
            return hit[1]
        last: dict[str, float] = {}

        def upd(sid, ts):
            m = self.series.get(sid)
            if m is not None and ts is not None and ts > last.get(m["site"], 0):
                last[m["site"]] = ts
        by_src: dict[str, list] = {}
        root = str(RAW) + ("\\" if "\\" in str(RAW) else "/")
        for path, c in list(getattr(self.inventory, "cache", {}).items()):
            if path.startswith(root) and path.endswith(".parquet"):
                by_src.setdefault(path[len(root):].replace("\\", "/").split("/")[0], []).append((path, c))
        for src, files in by_src.items():
            man = self.store.manifest(src)
            if man:
                for sid, ent in man["series"].items():
                    upd(sid, ent[4] / 1e6 if ent[4] is not None else None)
            for path, c in self.store.delta(src, files):
                if c[4] is None:
                    continue
                ts = pd.Timestamp(c[4]).timestamp()
                for sid in c[5]:
                    upd(sid, ts)
        self._last = (time.time(), last)
        return last

    def site_list(self) -> list[dict]:
        self.refresh()
        last = self.site_last()
        return [{**{k: s.get(k) for k in ("id", "name", "source", "sources", "category", "domain", "lat", "lon",
                                          "leaves", "n", "approx")},
                 "last": int(last[s["id"]]) if s["id"] in last else None}
                for s in self.sites.values()]

    def warnings(self) -> dict:
        """Series above a warning or alarm threshold now, per site. Cached for two minutes."""
        self.refresh()
        hit = getattr(self, "_warn", None)
        if hit and time.time() - hit[0] < WARN_KEEP_S:
            return hit[2]
        if hit:                                  # answer with the last result, work it out anew behind
            if self.warn_lock.acquire(blocking=False):
                def work():
                    try:
                        self._warnings()
                    except Exception:
                        log.exception("warnings not recomputed")
                    finally:
                        self.warn_lock.release()
                threading.Thread(target=work, daemon=True, name="warnings").start()
            return hit[2]
        with self.warn_lock:
            hit = getattr(self, "_warn", None)
            return hit[2] if hit else self._warnings()

    def _warnings(self) -> dict:
        series = self.series
        now = pd.Timestamp.now(tz="UTC")
        start = now - pd.Timedelta(days=5)      # three daily values, published a day or two late
        by_src: dict[str, set] = {}
        for sid, v in series.items():
            if any(t["alerts"] for t in v.get("thresholds") or ()):
                by_src.setdefault(v["source"], set()).add(sid)
        sites: dict[str, dict] = {}
        fresh = 0
        for src, ids in by_src.items():
            files = [p for p, c in self.store.delta(src, self._files(src, ids))
                     if c[4] is None or pd.Timestamp(c[4]).tz_localize(None) >= start.tz_localize(None)]
            frames = [self._read(files, ids, start)]
            for sid in ids:
                inf = self.store.info(src, sid)
                if inf and inf[1] is not None and inf[1] >= start:
                    frames.insert(0, self.store.read(src, sid, start))   # delta last: wins duplicates
            df = pd.concat([f for f in frames if f is not None and len(f)] or frames[-1:], ignore_index=True)
            for sid, g in df.groupby("series_id"):
                v = series[sid]
                g = g[g["value"].map(lambda x: semantics.check(x, v))]
                if len(g) and now - g["timestamp"].max() <= pd.Timedelta(hours=thresholds.DAILY_AGE_H):
                    fresh += 1
                r = thresholds.evaluate(g, v["thresholds"], now)
                if not r:
                    continue
                s = sites.setdefault(v["site"], {"level": "warning", "name": self.sites[v["site"]]["name"], "items": []})
                s["items"].append({"series": sid, "long_name": v["long_name"], "unit": v["unit"], "source": src, **r})
                if r["level"] == "alarm":
                    s["level"] = "alarm"
        for s in sites.values():
            s["items"].sort(key=lambda r: (-thresholds.RANK[r["level"]], -r["value"] / r["threshold"]))
        res = {"generated": now.isoformat(), "sites": sites, "fresh": fresh,
               "series": sum(len(i) for i in by_src.values())}
        self._warn = (time.time(), series, res)
        return res

    # ------------------------------------------------------------------ readings
    def _files(self, source: str, ids: set[str]) -> list[tuple[str, tuple]]:
        """(path, cache entry) of archive tables containing any of ids."""
        inv = self.inventory
        if inv is None:
            return []
        prefix = str(RAW / source) + ("\\" if "\\" in str(RAW) else "/")
        out = []
        for path, c in list(inv.cache.items()):
            if path.startswith(prefix) and path.endswith(".parquet") and not ids.isdisjoint(c[5]):
                out.append((path, c))
        return out

    @staticmethod
    def _read(paths, ids, start=None, end=None) -> pd.DataFrame:
        import pyarrow.parquet as pq
        frames = []
        flt = [("series_id", "in", list(ids))]
        for p in paths:
            try:
                cols = ["series_id", "timestamp", "value"]
                if "quality_flag" in pq.ParquetFile(p).schema_arrow.names:
                    cols.append("quality_flag")
                t = pq.read_table(p, columns=cols, filters=flt)
            except Exception as e:   # file being written / schema without 'value'
                log.debug("skip %s: %s", p, e)
                continue
            if t.num_rows:
                frames.append(t.to_pandas())
        if not frames:
            return pd.DataFrame(columns=["series_id", "timestamp", "value"])
        df = pd.concat(frames, ignore_index=True)
        df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True, errors="coerce").dt.tz_convert("UTC")
        df["value"] = pd.to_numeric(df["value"], errors="coerce")
        if "quality_flag" in df:   # flagged invalid (EEA validity -1/-99): missing for display
            df.loc[df["quality_flag"].astype(str).str.startswith("-"), "value"] = float("nan")
            df = df.drop(columns="quality_flag")
        if start is not None:
            df = df[df["timestamp"] >= start]
        if end is not None:
            df = df[df["timestamp"] <= end]
        return df.dropna(subset=["timestamp"])

    def site(self, site_id: str) -> dict | None:
        self.refresh()
        s = self.sites.get(site_id)
        if not s:
            return None
        sers = [v for v in self.series.values() if v["site"] == site_id]
        if len(sers) > 3000:   # aggregated road segments etc.: latest values for the first 3000 only
            sers = sorted(sers, key=lambda v: v["id"])[:3000]
        ids = {v["id"] for v in sers}
        files = []
        newest: dict[str, tuple] = {}
        span: dict[str, list] = {}
        latest = {}
        for src in {v["source"] for v in sers}:
            sids = {v["id"] for v in sers if v["source"] == src}
            # span and latest value of what the store holds come from its manifest
            for sid in sids:
                inf = self.store.info(src, sid)
                if inf:
                    span[sid] = [inf[0], inf[1]]
                    if inf[2] is not None:
                        latest[sid] = (inf[2].isoformat(), float(inf[3]))
            files += self.store.delta(src, self._files(src, sids))
        # delta: only files newer than the store build (or no store yet)
        for path, c in files:
            for sid in ids & c[5]:
                if c[4] is not None and (sid not in newest or c[4] > newest[sid][1][4]):
                    newest[sid] = (path, c)
                lo, hi = span.get(sid, [None, None])
                if c[3] is not None and (lo is None or pd.Timestamp(c[3]) < pd.Timestamp(lo)):
                    lo = c[3]
                if c[4] is not None and (hi is None or pd.Timestamp(c[4]) > pd.Timestamp(hi)):
                    hi = c[4]
                span[sid] = [lo, hi]
        by_file: dict[str, set] = {}
        for sid, (path, _) in newest.items():
            by_file.setdefault(path, set()).add(sid)
        for path, sids in by_file.items():
            df = self._read([path], sids)
            if df.empty:
                continue
            df = df.dropna(subset=["value"]).sort_values("timestamp").groupby("series_id").tail(1)
            for r in df.itertuples():
                if r.series_id not in latest or r.timestamp.isoformat() >= latest[r.series_id][0]:
                    latest[r.series_id] = (r.timestamp.isoformat(), float(r.value))
        out = []
        for v in sorted(sers, key=lambda v: (v["group"], v["variable"], v["id"])):
            lt = latest.get(v["id"])
            lo, hi = span.get(v["id"], [None, None])
            out.append({**v, "latest_time": lt[0] if lt else None, "latest_value": lt[1] if lt else None,
                        "latest_ok": semantics.check(lt[1], v) if lt else True,
                        "first": str(lo)[:19] if lo is not None else None,
                        "last": str(hi)[:19] if hi is not None else None})
        return {**s, "series": out}

    def readings(self, series_id: str, start: str | None = None, end: str | None = None,
                 max_points: int = 2000) -> dict | None:
        self.refresh()
        meta = self.series.get(series_id)
        if not meta:
            return None
        src = meta["source"]
        a = pd.Timestamp(start, tz="UTC") if start else None
        b = pd.Timestamp(end, tz="UTC") if end else None
        stored = self.store.read(src, series_id, a, b)
        cand = self._files(src, {series_id})
        if stored is not None:
            cand = self.store.delta(src, cand)
        files = [p for p, c in cand
                 if not ((a is not None and c[4] is not None and pd.Timestamp(c[4]).tz_localize(None) < a.tz_localize(None))
                         or (b is not None and c[3] is not None and pd.Timestamp(c[3]).tz_localize(None) > b.tz_localize(None)))]
        df = self._read(files, {series_id}, a, b)
        if stored is not None and len(stored):
            df = pd.concat([stored, df], ignore_index=True) if len(df) else stored   # delta last: wins duplicates
        df = df.drop_duplicates("timestamp", keep="last").sort_values("timestamp")
        # semantic layer: values outside the physically plausible range are errors -> hidden, counted
        lo, hi = meta.get("valid_min"), meta.get("valid_max")
        out = pd.Series(False, index=df.index)
        if lo is not None:
            out |= df["value"] < lo
        if hi is not None:
            out |= df["value"] > hi
        n_out = int(out.sum())
        if n_out:
            df = df.assign(value=df["value"].mask(out))
        n = len(df)
        res = {"series": meta, "n": n, "aggregated": False, "n_out": n_out, "valid": [lo, hi]}
        if n == 0:
            return {**res, "t": [], "v": []}
        # seconds since epoch, whatever the datetime unit (pandas 2 keeps ms/us from Parquet)
        t = (df["timestamp"] - pd.Timestamp("1970-01-01", tz="UTC")) // pd.Timedelta(seconds=1)
        if n <= max_points:
            return {**res, "t": t.tolist(), "v": [None if x != x else x for x in df["value"].tolist()]}
        # bucket to ~max_points/2 intervals: mean line + min/max band
        nb = max(1, max_points // 2)
        t0, t1 = int(t.iloc[0]), int(t.iloc[-1])
        width = max(1, (t1 - t0) // nb + 1)
        g = df.assign(b=(t - t0) // width).groupby("b")["value"]
        agg = pd.DataFrame({"v": g.mean(), "lo": g.min(), "hi": g.max()})
        tt = (t0 + agg.index.to_numpy() * width + width // 2).tolist()
        clean = lambda s: [None if x != x else float(x) for x in s.tolist()]
        return {**res, "aggregated": True, "bucket_s": int(width), "t": tt,
                "v": clean(agg["v"]), "lo": clean(agg["lo"]), "hi": clean(agg["hi"])}
