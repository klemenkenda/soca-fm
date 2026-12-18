"""Build src/soca_fm/ingest/assets/eo_sites_si.geojson: land-use patches for the ``eo_sites`` source.

One-off tool (needs geopandas; stage ``attrs`` needs the Earth Engine login instead):

  python build_eo_sites.py candidates --raba RABA_new.shp --raba-old RABA_2010.shp \
         --landscape Landscape_typology_Slovenia.shp --karst ..._Fig_6.shp --out cand.geojson
  python build_eo_sites.py attrs  --inp cand.geojson --out attrs.json
  python build_eo_sites.py select --inp cand.geojson --attrs attrs.json --out eo_sites_si.geojson

Inputs
  RABA        actual agricultural and forest land use, MKGP, https://rkg.gov.si/arhiv/RABA/
  landscape   Perko & Ciglic 2024, doi 10.1594/PANGAEA.969025 (CC BY-SA 4.0), 9 landscape types
  karst       Gostincar & Stepisnik 2024, doi 10.1594/PANGAEA.965529 (CC BY 4.0), 1:100,000
  attrs (EE)  Copernicus DEM GLO-30, CORINE 2018 (forest type), ESA WorldCover 2021

Rules
  * a patch is one RABA polygon, shrunk by 15 m so border pixels do not mix in the neighbour
  * patches reaching further than 200 m from their seed (forests, meadows) are cut to that radius
  * same land-use code at >= 90 % of 16 test points in the old and the new map (stable use)
  * quota per land cover x landscape type; inside a cell the patches are spread over named
    areas, karst / non-karst, elevation and distance (farthest-point selection)
"""
from __future__ import annotations

import argparse
import json
import math

import numpy as np

# RABA code -> (cover, smallest core area in ha, candidates per landscape type, seeds far from the edge)
COVERS = {
    1100: ("arable", 1.0, 60), 1160: ("hops", 1.0, 40), 1211: ("vineyard", 0.6, 50),
    1221: ("orchard_intensive", 0.8, 40), 1222: ("orchard_extensive", 0.4, 30), 1230: ("olive_grove", 0.4, 40),
    1300: ("meadow", 1.5, 60), 1321: ("marsh_meadow", 0.8, 40), 1410: ("overgrown", 0.8, 40),
    2000: ("forest", 6.0, 220), 3000: ("built_up", 3.0, 60), 4100: ("peat_bog", 0.4, 30),
    4210: ("reed", 0.4, 30), 4220: ("other_wetland", 0.4, 30), 5000: ("dry_open_vegetated", 1.0, 40),
    6000: ("bare_open", 1.5, 40), 7000: ("water", 1.0, 60)}
# final cover -> sites per landscape type
QUOTA = {"arable": 5, "hops": 4, "vineyard": 4, "orchard_intensive": 2, "orchard_extensive": 2, "olive_grove": 4,
         "meadow": 5, "alpine_grassland": 12, "marsh_meadow": 3, "overgrown": 2, "forest_broadleaf": 5,
         "forest_conifer": 5, "forest_mixed": 4, "built_up": 4, "peat_bog": 4, "reed": 2, "other_wetland": 2,
         "dry_open_vegetated": 3, "bare_open": 10, "water": 5}
LANDSCAPE = {"Alpine mountains": "alpine_mountains", "Alpine hills": "alpine_hills", "Alpine plains": "alpine_plains",
             "Dinaric plateaus": "dinaric_plateaus", "Dinaric lowlands": "dinaric_lowlands",
             "Pannonian hills": "pannonian_hills", "Pannonian plains": "pannonian_plains",
             "Mediterranean hills": "mediterranean_hills", "Mediterranean plateaus": "mediterranean_plateaus"}
# named parts of the country: approximate centres (nearest one wins) -> a label, not a boundary
AREAS = {
    "Julijske Alpe": (46.38, 13.80), "Zgornje Posočje": (46.24, 13.62), "Bohinj": (46.28, 13.93),
    "Pokljuka": (46.34, 13.98), "Zgornjesavska dolina": (46.47, 13.83), "Karavanke": (46.44, 14.20),
    "Kamniško-Savinjske Alpe": (46.36, 14.57), "Zgornja Savinjska dolina": (46.33, 14.85),
    "Koroška": (46.53, 15.00), "Pohorje": (46.48, 15.45), "Kozjak": (46.61, 15.45), "Goričko": (46.80, 16.15),
    "Mursko polje in Ravensko": (46.64, 16.18), "Lendavsko": (46.56, 16.43), "Slovenske gorice": (46.58, 15.87),
    "Dravsko polje": (46.44, 15.72), "Ptujsko polje": (46.41, 15.97), "Ljutomersko-Ormoške gorice": (46.46, 16.15),
    "Haloze": (46.32, 15.92), "Kozjansko": (46.08, 15.55), "Savinjska ravan": (46.25, 15.15),
    "Velenjska kotlina": (46.37, 15.10), "Posavsko hribovje": (46.11, 15.05), "Krško polje": (45.90, 15.50),
    "Gorjanci": (45.76, 15.30), "Novomeška pokrajina": (45.82, 15.12), "Bela krajina": (45.58, 15.22),
    "Kočevski Rog": (45.67, 15.02), "Kočevsko": (45.60, 14.85), "Ribniško polje": (45.74, 14.72),
    "Suha krajina": (45.80, 14.88), "Dolenjsko podolje": (45.95, 14.80), "Bloke": (45.78, 14.50),
    "Snežnik": (45.59, 14.45), "Notranjsko podolje": (45.76, 14.33), "Pivka": (45.68, 14.20),
    "Hrušica in Nanos": (45.82, 14.08), "Trnovski gozd": (45.97, 13.83), "Banjšice": (46.05, 13.72),
    "Idrijsko in Cerkljansko": (46.06, 14.00), "Škofjeloško hribovje": (46.16, 14.17),
    "Polhograjsko hribovje": (46.06, 14.28), "Ljubljansko barje": (45.98, 14.44), "Ljubljansko polje": (46.08, 14.55),
    "Kranjska ravan": (46.22, 14.40), "Goriška brda": (46.00, 13.54), "Vipavska dolina": (45.87, 13.83),
    "Kras": (45.77, 13.85), "Brkini": (45.58, 14.08), "Podgorski kras": (45.52, 13.95),
    "Koprska brda": (45.50, 13.78)}
BUF, CAP = 15.0, 200.0
# not in RABA as such: sea, and karst lakes that fill and empty (JRC Global Surface Water occurrence
# checked: sea > 95 %, Cerknica 20-35 %, Pivka 10-18 %): (cover, name, area, landscape, lat, lon, elev, radius m)
SPECIAL = [
    ("sea", "Sea, Gulf of Koper", "Slovensko morje", "sea", 45.565, 13.690, 0, 200),
    ("sea", "Sea, off Izola", "Slovensko morje", "sea", 45.555, 13.620, 0, 200),
    ("sea", "Sea, Gulf of Piran", "Slovensko morje", "sea", 45.505, 13.570, 0, 200),
    ("intermittent_lake", "Cerkniško jezero, lake floor", "Notranjsko podolje", "dinaric_lowlands", 45.7465, 14.3715, 548, 150),
    ("intermittent_lake", "Cerkniško jezero, north", "Notranjsko podolje", "dinaric_lowlands", 45.7540, 14.3752, 549, 150),
    ("intermittent_lake", "Intermittent lake near Pivka", "Pivka", "dinaric_lowlands", 45.7062, 14.2278, 540, 100)]


def dist_km(a, b):
    k = math.cos(math.radians(46.1))
    return 111.2 * math.hypot(a[0] - b[0], (a[1] - b[1]) * k)


def candidates(a):
    import geopandas as gpd
    import pandas as pd
    import pyogrio
    import shapely
    rng = np.random.default_rng(42)
    land = gpd.read_file(a.landscape).to_crs(3794)[["types", "geometry"]]
    karst = gpd.read_file(a.karst).to_crs(3794)[["Karst_EN", "geometry"]]
    karst["geometry"] = karst.geometry.make_valid()
    out = []
    allr = pyogrio.read_dataframe(a.raba, columns=["RABA_PID", "RABA_ID"])
    allr = allr.to_crs(3794) if allr.crs else allr.set_crs(3794)
    allr["code"] = pd.to_numeric(allr["RABA_ID"], errors="coerce")   # stored as text
    print(allr["code"].value_counts().to_dict(), flush=True)
    for code, (cover, min_ha, n_cell) in COVERS.items():
        g = allr[(allr["code"] == code) & (allr.geometry.area >= min_ha * 1e4)].copy()
        total = len(g)
        g["geometry"] = g.geometry.make_valid().buffer(-BUF)
        g = g[~g.geometry.is_empty].explode(index_parts=False)
        g = g[g.area >= min_ha * 1e4].reset_index(drop=True)
        seeds = []
        for row in g.itertuples():   # large patches offer several seeds, in different places
            k = int(min(400, max(1, row.geometry.area / 4e6))) if code == 2000 else \
                int(min(12, max(1, row.geometry.area / 2e6)))
            if k == 1:
                seeds.append((row.Index, row.geometry.representative_point()))
                continue
            minx, miny, maxx, maxy = row.geometry.bounds
            p = shapely.points(rng.uniform(minx, maxx, k * 12), rng.uniform(miny, maxy, k * 12))
            shapely.prepare(row.geometry)
            for q in p[shapely.contains(row.geometry, p)][:k]:
                seeds.append((row.Index, q))
        s = gpd.GeoDataFrame({"gi": [i for i, _ in seeds]}, geometry=[q for _, q in seeds], crs=3794)
        s = gpd.sjoin(s, land, predicate="within").drop(columns="index_right")
        s = s.sample(frac=1, random_state=42).groupby("types").head(n_cell * 3)
        geoms = []
        for r in s.itertuples():
            part = g.geometry[r.gi].intersection(r.geometry.buffer(CAP))
            if part.geom_type != "Polygon":   # keep the piece that holds the seed
                pcs = [x for x in getattr(part, "geoms", []) if x.geom_type == "Polygon"]
                part = max(pcs, key=lambda x: x.area) if pcs else None
            geoms.append(part)
        s["seed"] = s.geometry
        s["geometry"] = gpd.GeoSeries(geoms, index=s.index, crs=3794)
        s = s[s.geometry.notna() & (s.geometry.area >= min_ha * 1e4)].copy()
        s["cover"], s["raba"], s["pid"] = cover, code, g["RABA_PID"].reindex(s["gi"]).to_numpy()
        # compact patches first: long strips (roadsides, river banks) make poor samples
        s["compact"] = 4 * math.pi * s.area / s.length ** 2
        s = s.sort_values("compact", ascending=False).groupby("types").head(int(n_cell * 2))
        out.append(s.drop(columns=["seed"]))
        print(f"{cover}: {total} polygons, {len(g)} cores, {len(s)} candidates", flush=True)
    c = gpd.GeoDataFrame(pd.concat(out, ignore_index=True), crs=3794)
    # stable land use: test points inside each patch against the old map
    if a.raba_old:
        pts, own = [], []
        for i, geom in enumerate(c.geometry):
            minx, miny, maxx, maxy = geom.bounds
            p = shapely.points(rng.uniform(minx, maxx, 200), rng.uniform(miny, maxy, 200))
            p = p[shapely.contains(geom, p)][:16]
            pts += list(p); own += [i] * len(p)
        info = pyogrio.read_info(a.raba_old)
        fld = next(f for f in info["fields"] if f.upper() in ("RABA_ID", "RABA", "VRSTA", "ID_RABA"))
        old = pyogrio.read_dataframe(a.raba_old, columns=[fld])
        old = (old.set_crs(a.old_crs, allow_override=True) if a.old_crs else old).to_crs(3794)
        j = gpd.sjoin(gpd.GeoDataFrame({"own": own}, geometry=pts, crs=3794), old, predicate="within", how="left")
        j = j[~j.index.duplicated()]
        j["ok"] = pd.to_numeric(j[fld], errors="coerce").to_numpy() == c["raba"].to_numpy()[j["own"]]
        c["stable"] = j.groupby("own")["ok"].mean().reindex(range(len(c))).fillna(0).to_numpy()
        print(c.groupby("cover")["stable"].agg(["size", lambda v: (v >= .9).sum()]).to_string())
    cen = gpd.GeoDataFrame(geometry=c.geometry.representative_point(), crs=3794)
    kj = gpd.sjoin(cen, karst, predicate="within", how="left")
    c["karst"] = kj[~kj.index.duplicated()]["Karst_EN"].reindex(c.index).fillna("unknown")
    c["area_ha"] = (c.area / 1e4).round(2)
    ll = cen.to_crs(4326).geometry
    c["lat"], c["lon"] = ll.y.round(5), ll.x.round(5)
    c["landscape"] = c["types"].map(LANDSCAPE)
    c["area"] = [min(AREAS, key=lambda n: dist_km(AREAS[n], (la, lo))) for la, lo in zip(c.lat, c.lon)]
    c["geometry"] = c.geometry.simplify(3)
    c["cid"] = range(len(c))
    c.drop(columns=["gi", "types"]).to_crs(4326).to_file(a.out, driver="GeoJSON", COORDINATE_PRECISION=6)
    print("candidates", len(c))


def attrs(a):
    from soca_fm.ingest.gee import init_ee
    ee = init_ee()
    feats = json.load(open(a.inp, encoding="utf-8"))["features"]
    box = ee.Geometry.Rectangle([13.3, 45.3, 16.7, 47.0])
    dem = (ee.ImageCollection("COPERNICUS/DEM/GLO30").filterBounds(box).select("DEM").mosaic()
           .setDefaultProjection("EPSG:32633", None, 30))
    ter = ee.Terrain.products(dem)
    clc = ee.Image("COPERNICUS/CORINE/V20/100m/2018").select("landcover")
    wc = ee.ImageCollection("ESA/WorldCover/v200").first().select("Map")
    asp = ter.select("aspect").multiply(math.pi / 180)
    img = ee.Image.cat([dem.rename("elevation"), ter.select("slope"), asp.cos().rename("north"), asp.sin().rename("east"),
                        clc.eq(311).rename("broad"), clc.eq(312).rename("conif"), clc.eq(313).rename("mixed"),
                        wc.eq(10).rename("tree"), wc.eq(30).rename("grass"), wc.eq(40).rename("crop"),
                        wc.eq(80).rename("water"), wc.eq(50).rename("built"), wc.eq(60).rename("bare")])
    res = {}
    for i in range(0, len(feats), 250):
        fc = ee.FeatureCollection([ee.Feature(ee.Geometry(f["geometry"], None, False), {"cid": f["properties"]["cid"]})
                                   for f in feats[i:i + 250]])
        got = img.reduceRegions(fc, ee.Reducer.mean(), 10, "EPSG:32633", tileScale=4) \
            .map(lambda f: f.setGeometry(None)).getInfo()["features"]
        for f in got:
            p = f["properties"]
            res[str(p.pop("cid"))] = {k: (round(v, 3) if v is not None else None) for k, v in p.items()}
        print(i + len(got), flush=True)
    json.dump(res, open(a.out, "w"))


def final_cover(p, t):
    """RABA class refined with elevation and CORINE forest type; None = reject (the maps disagree)."""
    c, e = p["cover"], t["elevation"]
    if e is None:
        return None
    if c == "forest":
        if (t["tree"] or 0) < 0.95:
            return None
        return next((f"forest_{n}" for n, k in (("broadleaf", "broad"), ("conifer", "conif"), ("mixed", "mixed"))
                     if (t[k] or 0) >= 0.95), None)
    if c in ("meadow", "dry_open_vegetated") and e >= 1400:
        return "alpine_grassland"
    if c == "water" and (t["water"] or 0) < 0.9:
        return None
    if c == "built_up" and (t["built"] or 0) < 0.4:
        return None
    if c in ("arable", "meadow", "marsh_meadow") and (t["tree"] or 0) > 0.1:
        return None
    if c == "arable" and (t["crop"] or 0) < 0.7:
        return None
    return c


def terrain(e, s):
    if s < 3:
        return "flat"
    return "gentle" if s < 10 else ("slope" if s < 25 else "steep")


def select(a):
    from collections import Counter, defaultdict
    feats = json.load(open(a.inp, encoding="utf-8"))["features"]
    att = json.load(open(a.attrs))
    cells = defaultdict(list)
    for f in feats:
        p, t = f["properties"], att.get(str(f["properties"]["cid"]))
        p["area"] = min(AREAS, key=lambda n: dist_km(AREAS[n], (p["lat"], p["lon"])))
        if not t or p.get("stable", 1) < 0.9:
            continue
        cov = final_cover(p, t)
        if cov:
            p.update(final=cov, elev=t["elevation"], slope=t["slope"], is_karst=p["karst"] != "non-karst area",
                     aspect=(math.degrees(math.atan2(t["east"] or 0, t["north"] or 0)) % 360))
            cells[(cov, p["landscape"])].append(f)
    chosen, per_cover = [], defaultdict(list)
    for (cov, ls), fs in sorted(cells.items()):
        picked = []
        while fs and len(picked) < QUOTA[cov]:
            def gain(f):   # farthest-point: distance to same-cover sites + bonuses for new conditions
                p = f["properties"]
                d = min([dist_km((p["lat"], p["lon"]), (q["lat"], q["lon"])) for q in per_cover[cov]] or [60])
                g = min(d, 60) / 60 + 0.25 * min(p["compact"], 0.8)
                if picked:
                    g += 0.5 * (p["area"] not in {q["area"] for q in picked})
                    g += 0.4 * (p["is_karst"] not in {q["is_karst"] for q in picked})
                    g += 0.4 * min(1, min(abs(p["elev"] - q["elev"]) for q in picked) / 400)
                return g if d > 1.5 else -1
            best = max(fs, key=gain)
            if gain(best) < 0:
                break
            fs.remove(best); picked.append(best["properties"])
            per_cover[cov].append(best["properties"]); chosen.append(best)
    out, n = [], Counter()
    for f in sorted(chosen, key=lambda f: (f["properties"]["final"], f["properties"]["area"], -f["properties"]["lat"])):
        p = f["properties"]
        n[p["final"]] += 1
        sid = f"{p['final']}_{n[p['final']]:02d}"
        out.append({"type": "Feature", "geometry": f["geometry"], "properties": {
            "site_id": sid, "name": f"{p['final'].replace('_', ' ').capitalize()}, {p['area']}", "cover": p["final"],
            "landscape": p["landscape"], "area": p["area"], "karst": p["karst"],
            "terrain": terrain(p["elev"], p["slope"]), "elevation": round(p["elev"]), "slope": round(p["slope"], 1),
            "aspect": round(p["aspect"]), "area_ha": p["area_ha"], "lat": p["lat"], "lon": p["lon"],
            "raba_code": p["raba"], "raba_pid": int(p["pid"])}})
    for cov, name, area, ls, lat, lon, el, rad in SPECIAL:
        n[cov] += 1
        k = math.cos(math.radians(lat))
        ring = [[round(lon + rad / 111200 / k * math.cos(math.radians(d)), 6),
                 round(lat + rad / 111200 * math.sin(math.radians(d)), 6)] for d in range(0, 360, 15)]
        out.append({"type": "Feature", "geometry": {"type": "Polygon", "coordinates": [ring + ring[:1]]}, "properties": {
            "site_id": f"{cov}_{n[cov]:02d}", "name": name, "cover": cov, "landscape": ls, "area": area,
            "karst": "fine grained sediment-covered karst" if cov == "intermittent_lake" else "non-karst area",
            "terrain": "flat", "elevation": el, "slope": 0.0, "aspect": None,
            "area_ha": round(math.pi * rad ** 2 / 1e4, 2), "lat": lat, "lon": lon, "raba_code": None, "raba_pid": None}})
    with open(a.out, "w", encoding="utf-8", newline="\n") as fh:
        fh.write('{"type": "FeatureCollection", "features": [\n')
        fh.write(",\n".join(json.dumps(x, ensure_ascii=False) for x in out) + "\n]}\n")
    ps = [x["properties"] for x in out]
    print(len(out), "sites;", len({p["area"] for p in ps}), "of", len(AREAS), "named areas; karst",
          sum(p["karst"] != "non-karst area" for p in ps))
    for k in ("cover", "landscape", "terrain", "area"):
        print(k, dict(Counter(p[k] for p in ps).most_common()))
    print("elevation", min(p["elevation"] for p in ps), max(p["elevation"] for p in ps))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("stage", choices=["candidates", "attrs", "select"])
    for o in ("raba", "raba-old", "old-crs", "landscape", "karst", "inp", "attrs", "out"):
        ap.add_argument("--" + o)
    args = ap.parse_args()
    {"candidates": candidates, "attrs": attrs, "select": select}[args.stage](args)
