"""What there is, for the helper (D-209): plants, hospitals, bridges, areas of water supply and so on, and buildings in sum.

Of a type that is public as a whole all is told. Where some object of a type is closed anywhere in the country and the person
sees it, the numbers and names stay on our page, whatever place was asked about: so nothing tells where such a one lies."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Annotated, Any, Literal

from psycopg.rows import dict_row
from pydantic import BaseModel, ConfigDict, Field

from soca_fm import admins_only
from soca_fm.store.existing import existing
from soca_fm.store.queries import exposure, plants

from . import words
from .quantities import alike, plain
from .words import Result, Value

if TYPE_CHECKING:
    from .tools import Desk

Row = dict[str, Any]
SHOWN, TOLD = 20, 10
# "open to you" would be read as the opening hours of a hospital or a pharmacy: it is the site that may show it or not
_OF_THOSE = (
    "with a count say 'of those that this site may show you' (sl: 'od tistih, ki vam jih ta stran sme pokazati'), and of the "
    "nearest 'the nearest of those that this site may show you' (sl: 'najbližja od tistih, ki vam jih ta stran sme pokazati'): "
    "there may be others. Never call an object itself open, closed or not open. No advice on where to go or whom to call"
)
_NONE = (
    "nothing that may be shown to this person. Say in this form, outcome nothing: 'This site has no pharmacy near Tolmin that it may "
    "show you' (sl: 'Na tej strani ni lekarne v bližini Tolmina, ki bi vam jo smeli pokazati'), with the type and the place asked "
    "for, and no more. Never that there are none, that the site or its register has none, or why; never call an object itself "
    "open, closed or not open; no advice on where to go or whom to call"
)
# our own sentences, for everybody and every type: [English, Slovenian]
OTHERS = ("This site may not show every object to everybody; this is said with every such answer, whatever was asked for.",
          "Vseh objektov ta stran ne sme pokazati vsakomur; to piše ob vsakem takem odgovoru, ne glede na vprašanje.")  # fmt: skip
ONLY_OPEN = ("Only objects that this site may show you are counted; there may be others.",
             "Upoštevani so samo objekti, ki vam jih ta stran sme pokazati; lahko so še drugi.")  # fmt: skip
PLANTS = {
    "solar": ("solar", "sončne"), "wind": ("wind", "vetrne"), "hydro": ("hydro", "hidroelektrarne"),
    "pumped": ("pumped storage", "črpalne"), "thermal": ("thermal", "termoelektrarne"), "nuclear": ("nuclear", "jedrske"),
    "biomass": ("biomass", "na biomaso"), "biogas": ("biogas", "na bioplin"), "waste": ("waste", "na odpadke"),
    "other": ("other or not known", "druge ali neznane"),
}  # fmt: skip
USES = {
    "residential": ("Homes", "Stanovanjske stavbe"),
    "agriculture": ("Farm buildings", "Kmetijske stavbe"),
    "garage": ("Garages", "Garaže"),
    "other": ("Other", "Drugo"),
    "industry": ("Industry", "Industrija"),
    "commerce": ("Shops and offices", "Trgovine in pisarne"),
    "culture": ("Culture and sport", "Kultura in šport"),
    "accommodation": ("Accommodation", "Nastanitve"),
    "public": ("Public administration", "Javna uprava"),
    "education": ("Schools and kindergartens", "Šole in vrtci"),
    "utilities": ("Utilities", "Komunalna infrastruktura"),
    "emergency": ("Emergency services", "Zaščita in reševanje"),
    "health": ("Health and care", "Zdravstvo in oskrba"),
    "unknown": ("Use not known", "Raba ni znana"),
}  # as on the map of objects
PLANT = {
    "solar": ("Solar plant", "Sončna elektrarna"), "wind": ("Wind plant", "Vetrna elektrarna"),
    "hydro": ("Hydropower plant", "Hidroelektrarna"), "pumped": ("Pumped storage plant", "Črpalna hidroelektrarna"),
    "thermal": ("Thermal plant", "Termoelektrarna"), "nuclear": ("Nuclear plant", "Jedrska elektrarna"),
    "biomass": ("Biomass plant", "Elektrarna na biomaso"), "biogas": ("Biogas plant", "Elektrarna na bioplin"),
    "waste": ("Waste plant", "Elektrarna na odpadke"), "other": ("Power plant", "Elektrarna"),
}  # fmt: skip
# made from a source for admins only (D-202): neither the object nor, when there is no other, its type is told to anybody here
_OPEN = """(split_part(coalesce(e.attrs->>'origin', ''), ':', 1) <> ALL(%(shut)s)
  AND coalesce(e.attrs->'register'->>'source', '') <> ALL(%(shut)s) AND coalesce(e.attrs->'power'->>'source', '') <> ALL(%(shut)s))"""
# A small plant can be called after its owner. The importer keeps the name of a hydropower plant only when it is that of a
# settlement or a stream (infra/plants.py); of the other kinds nobody checked it, so such a name is not told here.
_UNCHECKED = f"""(e.type = 'small_power_plant' AND e.attrs->>'origin' LIKE 'osm:%%'
  AND coalesce(e.attrs->'register'->>'named', 'true') = 'true' AND {plants.kind()} <> 'hydro')"""
# what people say, beside the names in the vocabulary; the first that fits
SAID = {
    ("power_plant", "small_power_plant"): "power plants, plants, power stations, elektrarne, elektrarna, elektrarn",
    ("fuel_station",): "petrol station, gas station, bencinska črpalka, bencinske črpalke, črpalka",
    ("drinking_water_area",): "water supply area, water supply, vodooskrbno območje, oskrba z vodo, vodovod",
    ("charging_site",): "charging station, ev charger, polnilnica, polnilna postaja",
    ("pharmacy",): "chemist",
    ("care_home",): "home for the elderly, dom upokojencev",
    ("fire_station",): "fire brigade, gasilski dom, gasilci",
}


class Objects(BaseModel):
    """Objects of the registers, not measurements: how many there are, which, and of power plants their power. Of the whole
    country, within a municipality or region, or around a place. type building: only sums of buildings, by use."""

    model_config = ConfigDict(extra="forbid")
    type: Annotated[str, Field(min_length=2, max_length=80)] = Field(description="as hospital, bridge, power plant")
    plant: (
        Literal["solar", "wind", "hydro", "pumped", "thermal", "nuclear", "biomass", "biogas", "waste", "other"] | None
    ) = None
    within: Annotated[int, Field(ge=1, le=2**31 - 1)] | None = Field(
        None, description="number of a municipality or region"
    )
    near: Annotated[int, Field(ge=1, le=2**31 - 1)] | None = Field(None, description="number of a place")
    km: Annotated[float, Field(gt=0, le=100)] = 25


def types_of(said: str, known: dict[str, Row]) -> list[str]:
    word = plain(said)
    for code, t in known.items():
        if word in (plain(code), plain(t["name_en"]), plain(t["name_sl"] or "")):
            return ["power_plant", "small_power_plant"] if code == "power_plant" else [code]
    for codes, phrases in SAID.items():
        if word in (plain(p) for p in phrases.split(",")):
            return list(codes)
    return [c for c, t in known.items() if alike(word, f"{plain(c)} {t['name_en']} {t['name_sl'] or ''}")]


def by_what_it_is(kind: str, town: str | None, sl: bool) -> str:
    return ", ".join(x for x in (PLANT[kind][sl], town) if x)


def untold(desk: Desk, places: list[int]) -> set[int]:
    """Those of these places that a search by name must not give: also "a solar plant in this municipality" as the answer to
    the name of a person would say that the name stands on a plant there."""
    rows = desk.conn.execute(
        f"SELECT e.entity_id FROM entity e WHERE e.entity_id = ANY(%(places)s) AND (NOT {_OPEN} OR {_UNCHECKED})",
        {"places": places, "shut": sorted(admins_only.NAMES)},
    ).fetchall()
    return {int(i) for (i,) in rows}


def _shape(desk: Desk, place: int) -> str | None:
    row = desk.conn.execute(
        f"SELECT o.geom::text FROM entity o WHERE o.entity_id = %s AND {desk.access.clause('o.access_class')}", [place]
    ).fetchone()
    return row[0] if row else None


def objects(desk: Desk, a: Objects) -> Row:
    from .tools import Wrong, _middle

    if a.within is not None and a.near is not None:
        raise Wrong("give within or near, not both")
    sl, shut_place, middle, place = desk.lang == "sl", False, None, None
    if (number := a.within or a.near) is not None:
        place, shut_place = desk._place(number)
        middle = _middle(desk.conn, desk.access, place)
        if middle is None:
            raise Wrong("there is no such place, or it has no position")
    if plain(a.type) in ("building", "buildings", "stavba", "stavbe", "stavb"):
        return _buildings(desk, a, place, shut_place)
    with desk.conn.cursor(row_factory=dict_row) as cur:
        shut = sorted(admins_only.NAMES)
        types = cur.execute(
            "SELECT t.code, t.name_en, t.name_sl FROM entity_type t WHERE NOT EXISTS (SELECT FROM entity e WHERE e.type = t.code) "
            f"OR EXISTS (SELECT FROM entity e WHERE e.type = t.code AND {_OPEN}) ORDER BY t.code",
            {"shut": shut},
        )
        known = {r["code"]: r for r in types}
        codes = types_of(a.type, known)
        if a.plant and not set(codes) & set(plants.TYPES):
            codes = list(plants.TYPES)
        if not codes:
            raise Wrong("no such type of object; there are: " + ", ".join(sorted(known))[:900])
        if len(codes) > 1 and set(codes) != set(plants.TYPES):
            raise Wrong(f"which of these types? {', '.join(codes[:12])}")
        p: Row = {"types": codes, "plant": a.plant, "place": place, "m": a.km * 1000, "shut": shut}
        what = f"e.type = ANY(%(types)s) AND {existing('e')} AND {_OPEN} AND {desk.access.clause('e.access_class')}"
        some = cur.execute(
            f"SELECT EXISTS (SELECT FROM entity e WHERE {what} AND NOT ({desk.nobody.clause('e.access_class')})) AS closed",
            p,
        ).fetchone()
        hidden = shut_place or bool(some and some["closed"])
        far = "NULL::float8"
        if a.plant:
            what += f" AND {plants.kind()} = %(plant)s"
        if a.within is not None:
            p["shape"] = _shape(desk, place) if place is not None else None
            what += " AND e.entity_id <> %(place)s AND ST_Intersects(e.geom, %(shape)s::geometry)"
        if middle is not None and a.near is not None:
            p |= {"lon": middle[0], "lat": middle[1], "deg": a.km / 70}
            here = "ST_SetSRID(ST_MakePoint(%(lon)s, %(lat)s), 4326)"
            far = f"ST_Distance(e.geom::geography, {here}::geography) / 1000"
            what += (
                f" AND e.entity_id <> %(place)s AND e.geom && ST_Expand({here}, %(deg)s) "
                f"AND ST_DWithin(e.geom::geography, {here}::geography, %(m)s)"
            )
        sums = cur.execute(
            f"SELECT {plants.kind()} AS kind, count(*) AS n, sum({plants.power()}) AS mw, count({plants.power()}) AS n_mw "
            f"FROM entity e WHERE {what} GROUP BY 1 ORDER BY 2 DESC, 1", p
        ).fetchall()  # fmt: skip
        rows = cur.execute(
            f"SELECT e.entity_id, coalesce(e.name, e.entity_id::text) AS name, {plants.power()} AS mw, {far} AS km, "
            f"{_UNCHECKED} AS unchecked, {plants.kind()} AS kind, "
            f"(SELECT u.name FROM entity u WHERE u.entity_id = e.parent_id AND u.type = 'municipality' "
            f"AND {desk.access.clause('u.access_class')}) AS town "
            f"FROM entity e WHERE {what} ORDER BY {'4, ' if a.near else ''}3 DESC NULLS LAST, 2, 1 LIMIT {SHOWN}", p
        ).fetchall()  # fmt: skip
    for r in rows:
        if r["unchecked"]:
            r["name"] = by_what_it_is(r["kind"], r["town"], sl)
    of_plants = set(codes) <= set(plants.TYPES)
    name = " / ".join(desk._name(known[c], c) for c in codes)
    if a.plant:
        name += f" ({PLANTS[a.plant][sl]})"
    n, powers = sum(r["n"] for r in sums), sum(r["n_mw"] for r in sums)
    if not n and not hidden:  # the same words whether there are none or only closed ones
        desk.none_open = True
        desk.notes.append((None, OTHERS[sl]))
        return {"nothing": _NONE}
    none = "nobeden" if sl else "none"
    values = {"n": Value(n)}
    if of_plants:
        best = max((r for r in rows if r["mw"] is not None), key=lambda r: r["mw"], default=None)
        values |= {"power": Value(float(sum(r["mw"] or 0 for r in sums)), "MW"), "with_known_power": Value(powers)}
        if a.near is None:  # around a place only the nearest are read
            values |= {"most_powerful": Value(best["name"] if best else none, form="text"),
                       "most_power": Value(float(best["mw"]) if best else 0.0, "MW")}  # fmt: skip
    if a.near is not None:
        values |= {"nearest": Value(rows[0]["name"] if rows else none, form="text"),
                   "nearest_km": Value(float(rows[0]["km"]) if rows else 0.0, "km")}  # fmt: skip
    key = desk._add(Result(name, " / ".join(codes) + (f" ({a.plant})" if a.plant else ""), values, hidden))
    out: Row = {
        "results": [desk._told(key)],
        "shown_on_the_page": ["table"],
        "path": "/objects",
        "how_to_say_it": [_OF_THOSE],
    }
    desk.notes.append((words.OF_THOSE, ONLY_OPEN[sl]))
    if of_plants:
        out["how_to_say_it"].append("say of how many the power is known: with_known_power")
        if hidden or powers < n:
            known_of = f"Moč je znana za {powers} od {n}." if sl else f"The power is known for {powers} of {n}."
            desk.notes.append((re.compile(rf"\{{{key}\.with_known_power\}}|\b{powers}\b"), known_of))
    desk._link("/objects", "Zemljevid objektov" if sl else "Map of objects")
    if not hidden:
        out["objects"] = []
        for r in rows[:TOLD]:
            one = {
                "place": r["entity_id"],
                "name": desk._tell(r["name"]),
                "path": desk._link(f"/entities/{r['entity_id']}", r["name"]),
            }
            if r["mw"] is not None:
                one["power"] = desk._tell(f"{r['mw']:g} MW")
            if r["km"] is not None:
                one["km"] = desk._count(round(r["km"], 1))
            out["objects"].append(one)
        if of_plants and a.plant is None:
            out["by_kind"] = {r["kind"]: desk._count(r["n"]) for r in sums}
    if rows:
        heads = ["what", *(["power"] if of_plants else []), *(["distance"] if a.near else [])]
        table = [[r["name"], *([r["mw"]] if of_plants else []), *([r["km"]] if a.near else [])] for r in rows]
        columns = desk._heads(*heads, units={"power": "MW", "distance": "km"})
        desk.blocks.append({"type": "table", "columns": columns, "rows": table, "more": max(0, n - SHOWN)})
    desk.blocks.append({"type": "method", "items": [], "how": "objects"})
    return out


def _buildings(desk: Desk, a: Objects, place: int | None, shut: bool) -> Row:
    """Sums per municipality, as on the page of what is exposed: single buildings are not for the helper (D-088)."""
    from .tools import Wrong

    if a.near is not None:
        raise Wrong("buildings are only counted by municipality: give within, or neither")
    if place is not None:
        town = desk.conn.execute(
            f"SELECT 1 FROM entity e WHERE e.entity_id = %s AND e.type = 'municipality' AND {desk.access.clause('e.access_class')}",
            [place],
        ).fetchone()
        if town is None:
            raise Wrong("buildings are only counted by municipality: use find for its number")
    rows = exposure.exposure(desk.conn, desk.access, hazard="flood", scenario="Q100", municipality=place)
    rows = sorted((r for r in rows if r["subject"] == "building"), key=lambda r: -r["n_all"])
    if not rows:
        return {"nothing": "buildings are not counted there"}
    title = "Stavbe" if desk.lang == "sl" else "Buildings"
    values = {"n": Value(sum(r["n_all"] for r in rows)), "area": Value(sum(r["area_all_m2"] or 0 for r in rows), "m²")}
    out: Row = {
        "results": [desk._told(desk._add(Result(title, "buildings", values, shut)))],
        "shown_on_the_page": ["table"],
    }
    if not shut:
        out["by_use"] = {r["category"]: desk._count(r["n_all"]) for r in rows}
    named = USES.get
    table = [[named(r["category"], (r["category"],) * 2)[desk.lang == "sl"], r["n_all"]] for r in rows]
    desk.blocks.append({"type": "table", "columns": desk._heads("type", "count"), "rows": table, "more": 0})
    desk.blocks.append({"type": "method", "items": [], "how": "objects"})
    return out
