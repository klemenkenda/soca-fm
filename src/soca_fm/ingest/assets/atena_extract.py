"""Extractor run ON atena.ijs.si (piped over ssh by ``soca_fm.ingest.atena``).

Python 3.8, standard library only: atena has no pandas. Reads the legacy crawl
archives in place, removes duplicates and writes ONE zip to stdout with

  data.csv     the de-duplicated records (one row per entity and time stamp)
  meta.jsonl   one record per entity (station, lane, lamp, ...), when there is one
  stats.json   counts, problems and the source files used (path, bytes, mtime UTC)

Run as ``python3 - <command> [args]`` with this file on stdin. Nothing is written
on atena. Commands: goriva, promet2020 <stem>, promet2020-list,
bundle2014 <YYYY-MM> <traffic|burja|bicikelj|parkings|events|weather>,
arso2020 <surface|ground>, miren.
"""

import base64
import bisect
import csv
import datetime as dt
import glob
import io
import json
import multiprocessing as mp
import os
import re
import subprocess
import sys
import zipfile

GORIVA = "/mnt/data/services/iot-rapids/src/data/goriva.si/"
PROMET = "/mnt/data/services/iot-rapids/src/data/opendata.si_promet/"
ARSO = {
    "surface": "/mnt/data/services/iot-rapids/src/data/arso-surfacewater/",
    "ground": "/mnt/data/services/iot-rapids/src/data/arso-groundwater/",
}
BUNDLE = "/mnt/data/backup/atena/NRG4Cast/data/traffic_slo/"
NRG4CAST_LOGS = "/mnt/data/backup/atena/NRG4Cast/www/logs/"


# --------------------------------------------------------------------------- #
# output
# --------------------------------------------------------------------------- #
def file_info(paths):
    out = []
    for p in sorted(paths):
        st = os.stat(p)
        out.append(
            {
                "path": p,
                "bytes": st.st_size,
                "mtime": dt.datetime.utcfromtimestamp(st.st_mtime).strftime("%Y-%m-%dT%H:%M:%SZ"),
            }
        )
    return out


class Out:
    """Zip written straight to stdout (zipfile streams to unseekable files)."""

    def __init__(self):
        self.zf = zipfile.ZipFile(sys.stdout.buffer, "w", compression=zipfile.ZIP_DEFLATED, allowZip64=True)

    def csv(self, name, header, rows):
        n = 0
        with self.zf.open(name, "w", force_zip64=True) as raw:
            txt = io.TextIOWrapper(raw, encoding="utf-8", newline="")
            w = csv.writer(txt)
            w.writerow(header)
            for r in rows:
                w.writerow(r)
                n += 1
            txt.flush()
            txt.detach()
        return n

    def jsonl(self, name, records):
        with self.zf.open(name, "w", force_zip64=True) as raw:
            for r in records:
                raw.write((json.dumps(r, ensure_ascii=False) + "\n").encode("utf-8"))

    def blob(self, name, data, stored=False):
        zi = zipfile.ZipInfo(name, date_time=(2014, 1, 1, 0, 0, 0))
        zi.compress_type = zipfile.ZIP_STORED if stored else zipfile.ZIP_DEFLATED
        self.zf.writestr(zi, data)

    def close(self, stats):
        self.zf.writestr("stats.json", json.dumps(stats, ensure_ascii=False, indent=1))
        self.zf.close()
        sys.stdout.buffer.flush()


def log(*a):
    print(*a, file=sys.stderr, flush=True)


def num(s):
    """'82,0' -> '82.0'; '-', '', None -> ''. Values stay text (parsed downstream)."""
    if s is None:
        return ""
    s = str(s).strip()
    if s in ("-", "", "null", "None", "NaN"):
        return ""
    return s.replace(",", ".")


def array_lines(stream):
    """Elements of a JSON array written one element per line ('[', 'x,', 'y', ']').

    The 2014 files are often cut off without the closing bracket; incomplete
    last lines are skipped (counted in ``array_lines.bad``)."""
    for line in stream:
        s = line.strip()
        if isinstance(s, bytes):
            s = s.decode("utf-8", "replace")
        if s.endswith(","):
            s = s[:-1]
        if s in ("[", "]", ""):
            continue
        try:
            yield json.loads(s)
        except ValueError:
            array_lines.bad += 1


array_lines.bad = 0


# --------------------------------------------------------------------------- #
# goriva.si price changes (iot-rapids crawler, 2019-01-29 .. 2020-09-16)
# --------------------------------------------------------------------------- #
def cmd_goriva():
    files = sorted(glob.glob(GORIVA + "*.ldjson"))
    recs, nraw = {}, 0
    for f in files:
        with open(f, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                for r in json.loads(line):
                    nraw += 1
                    recs[r["lastId"]] = r
    ids = sorted(recs)
    gaps = [(a, b) for a, b in zip(ids, ids[1:]) if b - a > 1]
    out = Out()

    def rows():
        for k in ids:
            r = recs[k]
            # activeFrom was parsed as server-local (UTC) from a Ljubljana wall-clock
            # string, so the 'Z' is wrong: keep the wall-clock part only
            yield [
                k,
                (r.get("activeFrom") or "")[:19],
                r.get("fuelCode"),
                "" if r.get("price") is None else r["price"],
                r.get("placeName"),
                r.get("placeAddress"),
                r.get("address"),
                r.get("franchise"),
            ]

    n = out.csv(
        "data.csv",
        ["last_id", "active_from_local", "fuel", "price", "place_name", "place_address", "address", "franchise"],
        rows(),
    )
    out.close(
        {
            "rows": n,
            "raw_records": nraw,
            "id_min": ids[0],
            "id_max": ids[-1],
            "id_gaps": len(gaps),
            "ids_missing": sum(b - a - 1 for a, b in gaps),
            "largest_gaps": sorted(gaps, key=lambda g: g[0] - g[1])[:20],
            "source_files": file_info(files),
        }
    )


# --------------------------------------------------------------------------- #
# opendata.si/promet/counters snapshots (2020-06-22 .. 2020-08-21, ~5 min)
# --------------------------------------------------------------------------- #
def cmd_promet2020_list():
    files = sorted(glob.glob(PROMET + "*.ldjson"))
    out = Out()
    out.close({"source_files": file_info(files)})


def cmd_promet2020(stem):
    path = PROMET + stem + ".ldjson"
    seen, rows, meta, bad, snaps = set(), [], {}, 0, set()
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            try:
                js = json.loads(line)
            except ValueError:
                bad += 1
                continue
            for c in js.get("Contents") or []:
                if c.get("ContentName") != "stevci":
                    continue
                mt = (c.get("ModifiedTime") or "")[:19] + "Z"  # UTC, 7-digit fraction dropped
                snaps.add(mt)
                for it in (c.get("Data") or {}).get("Items") or []:
                    for d in it.get("Data") or []:
                        lane = d.get("Id")
                        p = d.get("properties") or {}
                        if not lane or (lane, mt) in seen:
                            continue
                        seen.add((lane, mt))
                        rows.append(
                            [
                                lane,
                                mt,
                                num(p.get("stevci_stev")),
                                num(p.get("stevci_hit")),
                                num(p.get("stevci_gap")),
                                num(p.get("stevci_stat")),
                            ]
                        )
                        meta[lane] = {
                            "lane_id": lane,
                            "lat": it.get("y_wgs"),
                            "lon": it.get("x_wgs"),
                            "road": it.get("stevci_cestaOpis"),
                            "location": it.get("stevci_lokacijaOpis"),
                            "direction": p.get("stevci_smerOpis"),
                            "lane": p.get("stevci_pasOpis"),
                            "x_d96": it.get("X"),
                            "y_d96": it.get("Y"),
                        }
    out = Out()
    n = out.csv("data.csv", ["lane_id", "ts_utc", "veh_per_h", "speed_kmh", "gap_s", "stat"], rows)
    out.jsonl("meta.jsonl", meta.values())
    out.close(
        {
            "rows": n,
            "snapshots": len(snaps),
            "bad_lines": bad,
            "lanes": len(meta),
            "first": min(snaps) if snaps else None,
            "last": max(snaps) if snaps else None,
            "source_files": file_info([path]),
        }
    )


# --------------------------------------------------------------------------- #
# NRG4Cast traffic_slo bundle (2014-01 .. 2014-10), one rar per month
# --------------------------------------------------------------------------- #
def rar_members(rar, prefix):
    names = subprocess.run(["unrar", "lb", rar], capture_output=True, text=True).stdout.split("\n")
    return sorted(n.strip() for n in names if n.strip().split("/")[-1].startswith(prefix + "_"))


def rar_stream(rar, member):
    p = subprocess.Popen(["unrar", "p", "-inul", rar, member], stdout=subprocess.PIPE)
    for line in p.stdout:
        yield line
    p.wait()


def _drsc_shift(feed):
    """Seconds to add to the epochs of a 2014 DRSC counter feed to get UTC.

    The feed subtracted the Ljubljana offset twice. Its 'id' is its own local time
    ('10.01.2014 01:01:13') next to the epoch 'updated' (23:01:13 UTC the day before):
    read as UTC, they differ by twice the offset."""
    try:
        wall = dt.datetime.strptime(str(feed.get("id")) + " +0000", "%d.%m.%Y %H:%M:%S %z").timestamp()
        shift = round((wall - float(feed["updated"])) / 2)
    except (KeyError, TypeError, ValueError):
        return None
    return shift if shift in (3600, 7200) else None


def _second_crawler_time(s, ts):
    """UTC epoch of a station record of the second Bicikelj crawler (see cmd_bundle2014)."""
    t = str(s.get("timestamp") or "")
    if t.endswith("Z"):
        return int(dt.datetime.strptime(t[:19] + "+0000", "%Y-%m-%dT%H:%M:%S%z").timestamp())
    return int(s.get("updated") or ts)


def cmd_bundle2014(month, typ):
    rar = BUNDLE + month + ".rar"
    members = rar_members(rar, typ)
    array_lines.bad = 0
    out = Out()
    stats = {"type": typ, "month": month, "members": len(members), "source_files": file_info([rar])}
    seen, meta, rows = set(), {}, []

    if typ == "traffic":
        shifts = {}
        for m in members:
            for o in array_lines(rar_stream(rar, m)):
                feed = o.get("feed") or {}
                shift = _drsc_shift(feed)
                shifts[str(shift)] = shifts.get(str(shift), 0) + 1
                if shift is None:
                    continue
                for e in feed.get("entry") or []:
                    lane, ts = e.get("id"), e.get("updated")
                    if not lane or ts is None:
                        continue
                    ts = int(float(ts)) + shift
                    if (lane, ts) in seen:
                        continue
                    seen.add((lane, ts))
                    rows.append(
                        [
                            lane,
                            ts,
                            num(e.get("stevci_stev")),
                            num(e.get("stevci_hit")),
                            num(e.get("stevci_gap")),
                            num(e.get("stevci_occ")),
                            num(e.get("stevci_stat")),
                        ]
                    )
                    meta[lane] = {
                        "lane_id": lane,
                        "lat": e.get("stevci_geoY_wgs"),
                        "lon": e.get("stevci_geoX_wgs"),
                        "road": e.get("stevci_cestaOpis"),
                        "location": e.get("stevci_lokacijaOpis"),
                        "direction": e.get("stevci_smerOpis"),
                        "lane": e.get("stevci_pasOpis"),
                        "region": e.get("stevci_regija"),
                        "vmax_kmh": e.get("stevci_vmax"),
                        "road_section": e.get("stevci_odsek"),
                        "chainage_km": e.get("stevci_stacionaza"),
                        "site_code": e.get("stevci_lokacija"),
                        "x_d96": e.get("stevci_geoX"),
                        "y_d96": e.get("stevci_geoY"),
                    }
        stats["snapshots_by_shift_s"] = shifts
        header = ["lane_id", "ts_epoch", "veh_per_h", "speed_kmh", "gap_s", "occupancy_x10", "stat"]
    elif typ == "burja":
        for m in members:
            for o in array_lines(rar_stream(rar, m)):
                for e in (o.get("feed") or {}).get("entry") or []:
                    sid, ts = e.get("id"), e.get("updated")
                    if sid is None or ts is None or (sid, ts) in seen:
                        continue
                    seen.add((sid, ts))
                    rows.append([sid, ts, num(e.get("veter")), num(e.get("napajanje")), num(e.get("vhod1"))])
                    meta[sid] = {
                        "station_id": sid,
                        "name": e.get("title"),
                        "lat": e.get("LATITUDE"),
                        "lon": e.get("LONGITUDE"),
                    }
        header = ["station_id", "ts_epoch", "veter", "napajanje", "vhod1"]
    elif typ == "bicikelj":
        # Two crawlers wrote these files. The main one keeps the station number (text). The
        # other (Jan, Sep, Oct 2014) puts a list position (integer, not stable) in 'number',
        # so its stations are identified by name, and in Sep/Oct its 'updated' is 2 h early
        # ('timestamp' ending in Z is right). It only fills gaps of the main crawler.
        numbers, by_name, main = {}, [], {}
        for m in members:
            for o in array_lines(rar_stream(rar, m)):
                ts = o.get("updated")
                if ts is None:
                    continue
                ts = int(float(ts))
                for s in (o.get("markers") or {}).values():
                    st = s.get("station") or {}
                    vals = [
                        num(st.get("available")),
                        num(st.get("free")),
                        num(st.get("total")),
                        num(s.get("open")),
                        1 if s.get("station_valid") else 0,
                    ]
                    if not isinstance(s.get("number"), str):
                        by_name.append((s.get("name"), _second_crawler_time(s, ts), vals))
                        continue
                    sid = s["number"]
                    numbers[s.get("name")] = sid
                    if (sid, ts) not in seen:
                        seen.add((sid, ts))
                        rows.append([sid, ts] + vals)
                        main.setdefault(sid, []).append(ts)
                    meta[sid] = {
                        "station_id": sid,
                        "name": s.get("name"),
                        "address": s.get("address"),
                        "lat": s.get("lat"),
                        "lon": s.get("lng"),
                    }
        for v in main.values():
            v.sort()
        unknown, filled = set(), 0
        for name, ts, vals in by_name:
            sid = numbers.get(name)
            if sid is None:
                unknown.add(name)
                continue
            t = main.get(sid, [])
            i = bisect.bisect_left(t, ts)
            if any(abs(x - ts) <= 600 for x in t[max(i - 1, 0) : i + 1]) or (sid, ts) in seen:
                continue
            seen.add((sid, ts))
            rows.append([sid, ts] + vals)
            filled += 1
        rows.sort(key=lambda r: (int(r[0]), r[1]))
        stats.update(
            second_crawler_records=len(by_name), second_crawler_used=filled, unknown_names=sorted(map(str, unknown))
        )
        header = ["station_id", "ts_epoch", "bikes_available", "docks_free", "docks_total", "open", "valid"]
    elif typ == "parkings":
        for m in members:
            for o in array_lines(rar_stream(rar, m)):
                for p in o.get("Parkirisca") or []:
                    pid = p.get("ID_Parkirisca")
                    z = p.get("zasedenost") or {}
                    meta[pid] = {
                        "lot_id": pid,
                        "name": p.get("Ime"),
                        "capacity": p.get("St_mest"),
                        "capacity_disabled": p.get("Invalidi_St_mest"),
                        "lat": p.get("KoordinataY_wgs"),
                        "lon": p.get("KoordinataX_wgs"),
                        "operator": p.get("Upravljalec"),
                        "lot_type": p.get("Tip_parkirisca"),
                        "opening": p.get("U_splosno"),
                        "tariff": p.get("Opis"),
                    }
                    ts = z.get("Cas_timestamp")
                    if pid is None or ts is None or (pid, ts) in seen:
                        continue
                    seen.add((pid, ts))
                    rows.append([pid, ts, z.get("Cas"), num(z.get("P_kratkotrajniki")), num(p.get("St_mest"))])
        header = ["lot_id", "ts_epoch", "local_time", "p_kratkotrajniki", "capacity"]
    elif typ == "events":
        ev = {}
        for m in members:
            for o in array_lines(rar_stream(rar, m)):
                for e in (o.get("dogodki") or {}).get("dogodek") or []:
                    k = e.get("id")
                    if k is None:
                        continue
                    old = ev.get(k)
                    if old is None or (e.get("updated") or 0) >= (old.get("updated") or 0):
                        ev[k] = e
        out.jsonl("events.jsonl", (ev[k] for k in sorted(ev)))
        stats.update(events=len(ev), bad_lines=array_lines.bad)
        out.close(stats)
        return
    elif typ == "weather":
        index = []
        for m in members:
            for o in array_lines(rar_stream(rar, m)):
                try:
                    gif = base64.b64decode(o.get("picdata") or "")
                except ValueError:
                    continue
                mm = re.search(rb"InputFile:\s*(\S+)", gif)
                cr = re.search(rb"DateOfCreation:\s*([0-9-]+ [0-9:]+)", gif)
                name = mm.group(1).decode() if mm else "snap-%s" % o.get("update")
                if name in seen:
                    continue
                seen.add(name)
                out.blob("radar/" + name.replace(".srd", "") + ".gif", gif, stored=True)
                index.append(
                    {
                        "input_file": name,
                        "created_utc": cr.group(1).decode() if cr else None,
                        "fetched_epoch": o.get("update"),
                        "bytes": len(gif),
                    }
                )
        out.jsonl("meta.jsonl", index)
        stats.update(images=len(index), bad_lines=array_lines.bad)
        out.close(stats)
        return
    else:
        raise SystemExit("unknown type " + typ)

    n = out.csv("data.csv", header, rows)
    out.jsonl("meta.jsonl", meta.values())
    stats.update(rows=n, entities=len(meta), bad_lines=array_lines.bad)
    out.close(stats)


# --------------------------------------------------------------------------- #
# ARSO AMP pages crawled by iot-rapids (2020-05-23 .. 2020-09-16)
# --------------------------------------------------------------------------- #
def _arso_file(path):
    recs, n, conflicts = {}, 0, 0
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            try:
                arr = json.loads(line)
            except ValueError:
                continue
            for r in arr:
                n += 1
                t = r.get("Datum") or r.get("datum")
                if t is None:
                    continue
                if t in recs and recs[t] != r:
                    conflicts += 1
                recs[t] = r
    cols = []
    for r in recs.values():
        for k in r:
            if k not in cols and k.lower() != "datum":
                cols.append(k)
    return os.path.basename(path), recs, cols, n, conflicts


def cmd_arso2020(kind):
    files = sorted(glob.glob(ARSO[kind] + "*.ldjson"))
    with mp.Pool(min(12, len(files))) as pool:
        res = pool.map(_arso_file, files)
    allcols = []
    for _, _, cols, _, _ in res:
        for c in cols:
            if c not in allcols:
                allcols.append(c)

    def rows():
        for name, recs, _, _, _ in res:
            stem = name[len("log-") : -len("-2020.ldjson")]
            for t in sorted(recs):
                r = recs[t]
                yield [stem, t] + [num(r.get(c)) for c in allcols]

    out = Out()
    n = out.csv("data.csv", ["station_file", "ts_raw"] + allcols, rows())
    out.close(
        {
            "rows": n,
            "columns": allcols,
            "stations": len(res),
            "per_station": {
                name: {
                    "raw": nr,
                    "unique": len(recs),
                    "conflicts": cf,
                    "first": min(recs) if recs else None,
                    "last": max(recs) if recs else None,
                }
                for name, recs, _, nr, cf in res
            },
            "source_files": file_info(files),
        }
    )


# --------------------------------------------------------------------------- #
# NRG4Cast push logs: Miren (Slovenia) street lamps and the Kromberk counter
# --------------------------------------------------------------------------- #
def _payloads(fh):
    buf = []
    for line in fh:
        if not buf:
            s = line.strip()
            if not s:
                continue
            try:
                yield json.loads(s)
                continue
            except ValueError:
                pass
            if s.startswith("["):
                buf = [line]
            continue
        buf.append(line)
        if line.rstrip() in ("} ]", "]"):
            try:
                yield json.loads("".join(buf))
            except ValueError:
                pass
            buf = []


def _miren_file(path):
    recs, meta, n, conflicts = {}, {}, 0, 0
    with open(path, encoding="utf-8", errors="replace") as fh:
        for arr in _payloads(fh):
            if not isinstance(arr, list):
                continue
            for o in arr:
                node = (o or {}).get("node") if isinstance(o, dict) else None
                if not node:
                    continue
                nid = str(node.get("id") or "")
                if not (nid.startswith("miren-lamp") or nid.startswith("miren-traffic")):
                    continue  # miren-moon carries mislabelled FIR/NTUA test pushes
                for m in node.get("measurements") or []:
                    sid = str(m.get("sensorid") or "")
                    if not sid.startswith(nid):
                        continue
                    n += 1
                    k = (sid, m.get("timestamp"))
                    v = num(m.get("value"))
                    if k in recs and recs[k] != v:
                        conflicts += 1
                    recs[k] = v
                    if sid not in meta:
                        tp = m.get("type") or {}
                        meta[sid] = {
                            "sensor_id": sid,
                            "node_id": nid,
                            "lat": node.get("lat"),
                            "lon": node.get("lng"),
                            "phenomenon": tp.get("phenomenon"),
                            "uom": tp.get("UoM"),
                            "type_name": tp.get("name"),
                        }
    return os.path.basename(path), recs, meta, n, conflicts


def cmd_miren():
    files = sorted(glob.glob(NRG4CAST_LOGS + "log-*.txt"))
    with mp.Pool(12) as pool:
        res = pool.map(_miren_file, files, chunksize=1)
    recs, meta, conflicts, nraw = {}, {}, 0, 0
    for _, r, m, n, cf in res:
        nraw += n
        conflicts += cf
        for k, v in r.items():
            if k in recs and recs[k] != v:
                conflicts += 1
            recs[k] = v
        meta.update(m)
    out = Out()
    n = out.csv(
        "data.csv",
        ["sensor_id", "timestamp_raw", "value"],
        ([k[0], k[1], v] for k, v in sorted(recs.items(), key=lambda kv: (kv[0][0], str(kv[0][1])))),
    )
    out.jsonl("meta.jsonl", meta.values())
    out.close(
        {
            "rows": n,
            "raw": nraw,
            "conflicts": conflicts,
            "sensors": len(meta),
            "per_file": {name: len(r) for name, r, _, _, _ in res},
            "source_files": file_info(files),
        }
    )


# --------------------------------------------------------------------------- #
def main(argv):
    if not argv:
        raise SystemExit(__doc__)
    cmd, args = argv[0], argv[1:]
    fn = {
        "goriva": cmd_goriva,
        "promet2020": cmd_promet2020,
        "promet2020-list": cmd_promet2020_list,
        "bundle2014": cmd_bundle2014,
        "arso2020": cmd_arso2020,
        "miren": cmd_miren,
    }[cmd]
    fn(*args)


if __name__ == "__main__":
    main(sys.argv[1:])
