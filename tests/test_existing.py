"""D-194: a place its register no longer has keeps its page and is not shown, counted or searched as existing."""

from __future__ import annotations

import ast
import datetime as dt
import logging
import re
from pathlib import Path

import pytest

import soca_fm
from soca_fm.auth.access import Access
from soca_fm.infra import exposure, graph, hazards
from soca_fm.registry import entities
from soca_fm.registry.normalise import Place
from soca_fm.store import existing as X
from soca_fm.store.queries import arrivals, flow, registry, tiles

ALL = Access.system()
LOG = logging.getLogger("test")
DAY = dt.date(2027, 1, 20)

# ------------------------------------------------------------------ every query of the package
# What may name an entity that has ended, and why. A whole file, or one function or constant of it.
MAY = {
    # importers and the registry's own work: they must see all entities, also to bring one back
    **dict.fromkeys(
        (
            "infra/stations.py infra/plants.py infra/units.py infra/utilities.py infra/eic.py "
            "registry/entities.py registry/fuel.py registry/sections.py registry/cli.py store/existing.py"
        ).split(),
        "writes the entities or checks the registry",
    ),
    # by the number or the series of a place: what happened there stays readable
    **dict.fromkeys(
        (
            "rules/alerts.py rules/notify.py rules/engine.py store/queries/alerts.py store/queries/scenarios.py "
            "store/queries/indicators.py store/queries/forecasts.py store/queries/market.py store/queries/demo.py "
            "store/queries/fields.py store/queries/traffic.py store/export.py forecast/runoff_fit.py forecast/targets.py "
            "forecast/weather.py forecast/wells.py"
        ).split(),
        "goes from a series, an alert or a result to its place; one with new values does not end",
    ),
    "chat/registers.py:untold": "which places that a search has found are not told, by their numbers",
    "chat/registers.py:_shape": "the outline of a place by its number, to look for others in it",
    "store/queries/missing.py:feed_places": "the name of a row of the page of missing data, also after its place has ended",
    "store/queries/missing.py:places": "names the place of a series with a gap; after its end nothing is due",
    "store/queries/missing.py:places_by_hour": "names the place of a series with a gap; after its end nothing is due",
    "store/queries/missing.py:judged_at": "the page of a place by its number",
    "completeness/count.py:_SERIES": "from a series to the end of its place, after which nothing is due",
    "training_data/count.py:_SERIES": "series, also old ones: what an ended place measured can be learnt from",
    "training_data/view.py:_ROWS": "the same series, with the name of their place",
    "training_data/export.py:_series": "the places of the series that are written, by their numbers",
    "infra/hazards.py:_EXPOSED": "``m``: the municipality asked for by its number",
    "infra/population.py:residents": "the area asked for by its number",
    "infra/rivers.py:_DOWNSTREAM": "watercourses",
    "infra/road_access.py:_write": "counts the links just made",
    "infra/supply.py:_ENTITIES": "``s``: substations",
    "infra/water_places.py:_AREAS": "supply areas of drinking water",
    "infra/water_places.py:_POINT": "a settlement or municipality, by its number",
    "infra/water_places.py:_MIDDLE": "settlements, by their numbers",
    "scenarios/breaks.py:read": "the names in a stored result, by their numbers",
    "scenarios/closure.py:_STRUCTURE": "the bridge or tunnel asked for by its number",
    "scenarios/closure.py:_asked": "the road, bridge or tunnel asked for by its number",
    "scenarios/closure.py:_POINTS": "settlements of a result, by their numbers",
    "scenarios/closure.py:_NAMES": "the facilities of a result, by their numbers",
    "scenarios/exposure.py:_SHAPE": "around the entity that was asked for by its number",
    "store/queries/exposure.py:exposure": "``m``: municipalities",
    "store/queries/events.py:counts": "``o``: the place asked for by its number, whose events stay readable",
    "store/queries/events.py:_in_towns": "``x``: from an event without a position to the place it names",
    "auth/access.py:_opened": "whether a member may see a place that is not public, also after it has ended",
    "chat/tools.py:_middle": "the place asked for by its number; those around it are listed by registry.entities",
    "chat/worker.py:_where": "the page that the person has open, by its number; the model is told that it has ended",
    "store/queries/registry.py:entity": "the page by its number",
    "store/queries/registry.py:related": "the start is asked for by its number",
    "store/queries/registry.py:entities": "``within``: an area asked for by its number",
    "store/queries/registry.py:_PLACE": "the name of the place of a series",
    "store/queries/registry.py:_MATCH": "series, also old ones, by the name of their place",
    "store/queries/registry.py:entities_of_codes": "from the code in an event to its place",
    "store/queries/registry.py:by_code": "from the code in an event to its place",
    "store/queries/registry.py:network_stations": "from series with values to their place",
    "store/queries/water.py:areas": "supply areas of drinking water, with their settlement and municipality",
}
_USE = re.compile(
    r"\b(?:FROM|JOIN)\s+entity\b(?!_)(?:\s+(?:AS\s+)?(?!(?:WHERE|JOIN|GROUP|ON|USING|LEFT|CROSS|ORDER)\b)([a-z]\w*))?"
)
_TYPE = r"{a}type\s*(?:=|IN|= ANY)\s*\(?((?:'[a-z_]+'(?:,\s*)?)+)"


def forgotten(name: str, source: str) -> list[str]:
    """The queries in ``source`` that read ``entity`` without ``existing``, unless their type never ends."""
    out = []
    for node in ast.parse(source).body:
        text = ast.get_source_segment(source, node) or ""
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            what = node.name
        elif isinstance(node, ast.Assign | ast.AnnAssign):
            what = ast.unparse(node.targets[0] if isinstance(node, ast.Assign) else node.target)
        else:
            continue
        if name in MAY or f"{name}:{what}" in MAY:
            continue
        for m in _USE.finditer(text):
            alias = m[1] or "entity"
            if re.search(rf"existing\(\\?[\"']{alias}\\?[\"']\)", text):
                continue
            of_type = re.findall(_TYPE.format(a=rf"\b{alias}\." if m[1] else r"\b(?<!\.)"), text)
            if of_type and not any(t in X.ENDING for part in of_type for t in re.findall(r"'([a-z_]+)'", part)):
                continue
            out.append(f"{name}:{what} ({alias})")
    return out


def test_no_query_forgets_that_places_end():
    root = Path(soca_fm.__file__).parent
    found = []
    for path in sorted(root.rglob("*.py")):
        found += forgotten(path.relative_to(root).as_posix(), path.read_text(encoding="utf-8"))
    assert found == [], "these list places without store.existing.existing(alias), or belong in MAY with a reason"


def test_every_exception_is_needed(monkeypatch):
    root = Path(soca_fm.__file__).parent
    for key in list(MAY):
        file, _, what = key.partition(":")
        with monkeypatch.context() as m:
            m.delitem(MAY, key)
            left = forgotten(file, (root / file).read_text(encoding="utf-8"))
        assert any(x.startswith(f"{key} " if what else f"{file}:") for x in left), key


def test_the_look_at_the_queries_finds_one_that_forgot():
    assert forgotten("a.py", 'def f():\n    "SELECT 1 FROM entity e WHERE e.name = %s"') == ["a.py:f (e)"]
    assert forgotten("a.py", 'Q = "SELECT count(*) FROM entity GROUP BY 1"') == ["a.py:Q (entity)"]
    assert forgotten("a.py", "Q = \"SELECT 1 FROM entity e WHERE e.type = 'pharmacy'\"") == ["a.py:Q (e)"]
    assert forgotten("a.py", "Q = \"SELECT 1 FROM entity m WHERE m.type = 'municipality'\"") == []
    assert forgotten("a.py", "Q = f\"SELECT 1 FROM entity e WHERE {existing('e')}\"") == []


# ------------------------------------------------------------------ ending and coming back
@pytest.fixture
def places(db):
    entities.sync_types(db)
    add = "INSERT INTO entity (type, name, geom, attrs) VALUES (%s, %s, ST_GeomFromText(%s, 4326), %s) RETURNING entity_id"
    made = {}
    for name, etype, wkt in (
        ("Dol", "municipality", "MULTIPOLYGON(((14 45.5,15 45.5,15 46.5,14 46.5,14 45.5)))"),
        ("A", "hospital", "POINT(14.5 46)"),
        ("B", "hospital", "POINT(14.6 46)"),
        ("C", "hospital", None),
    ):
        made[name] = db.execute(add, [etype, name, wkt, '{"register": {"source": "zzzs_rizddz"}}']).fetchone()[0]
    return made


def ends(db):
    rows = db.execute("SELECT name, valid_to::text FROM entity WHERE valid_to IS NOT NULL ORDER BY 1").fetchall()
    return dict(rows)


def with_series(db, entity, hours_ago):
    source = db.execute(
        "INSERT INTO source (name, title, domain, access_class) VALUES ('s', 'S', 'x', 'public') ON CONFLICT (name) DO UPDATE SET name = 's' RETURNING source_id"
    ).fetchone()[0]
    db.execute(
        "INSERT INTO series (key, source_id, entity_id, kind, access_class, last_ts) "
        "VALUES (%s, %s, %s, 'measured', 'public', now() - make_interval(hours => %s))",
        [f"k{entity}", source, entity, hours_ago],
    )


def test_what_is_lost_is_ended_by_name_and_comes_back(db, places, caplog):
    caplog.set_level(logging.INFO)
    a, b = places["A"], places["B"]
    assert X.settle(db, LOG, DAY, [b], [a])["ended"] == 1 and ends(db) == {"A": "2027-01-20"}
    assert f"no longer in the register, ended: A (hospital, {a})" in caplog.messages
    assert X.settle(db, LOG, DAY + dt.timedelta(days=30), [b], [a])["ended"] == 0  # its date stays
    assert ends(db) == {"A": "2027-01-20"}
    assert X.settle(db, LOG, DAY, [a, b], [])["back"] == 1 and ends(db) == {}


def test_two_files_in_a_row(db, places):
    a, b = places["A"], places["B"]
    later = [DAY + dt.timedelta(days=30 * i) for i in range(5)]
    assert X.settle(db, LOG, later[0], [], [a], twice=True)["missed"] == 1
    assert X.settle(db, LOG, later[0], [], [a], twice=True)["ended"] == 0  # the same file once more
    assert X.settle(db, LOG, later[1], [a], [], twice=True)["back"] == 1  # seen between: it begins anew
    assert X.settle(db, LOG, later[2], [], [a], twice=True)["ended"] == 0 and ends(db) == {}
    assert X.settle(db, LOG, later[3], [], [a], twice=True)["ended"] == 1 and ends(db) == {"A": str(later[2])}
    assert X.settle(db, LOG, later[3], [], [], doubles=[b], twice=True)["ended"] == 1  # another stands for it


def test_a_place_whose_measurements_go_on_stays(db, places, caplog):
    caplog.set_level(logging.INFO)
    a, b = places["A"], places["B"]
    with_series(db, a, hours_ago=5)
    with_series(db, b, hours_ago=24 * 100)
    got = X.settle(db, LOG, DAY, [], [a, b])
    assert (got["live"], got["ended"]) == (1, 1) and list(ends(db)) == ["B"]
    assert any("its measurements go on, so it stays: A" in m for m in caplog.messages)
    db.execute("UPDATE series SET last_ts = now() WHERE entity_id = %s", [b])
    assert X.settle(db, LOG, DAY, [], [a, b])["back"] == 1 and ends(db) == {}  # one that measures again


def test_the_date_is_that_of_the_file():
    assert X.day_of("rizddz_20261220.zip + addresses_20261219.zip") == dt.date(2026, 12, 20)
    with pytest.raises(ValueError, match="no date"):
        X.day_of("pois.zip")
    with pytest.raises(ValueError, match="alias"):
        X.existing("e; DROP")


# ------------------------------------------------------------------ who shows it
def test_an_ended_place_is_nowhere_but_on_its_own_page(db, places):
    a, b, town = places["A"], places["B"], places["Dol"]
    with_series(db, a, hours_ago=24 * 100)
    for src, dst in ((a, b), (b, a)):
        db.execute("INSERT INTO relation (src_id, dst_id, type, source) VALUES (%s, %s, 'depends_on', 'x')", [src, dst])
    db.execute(
        """INSERT INTO relation (src_id, dst_id, type, source, attrs) VALUES (%s, %s, 'supplies', 'x',
           '{"confidence": "declared", "resource": "power"}')""",
        [b, a],
    )
    db.execute(
        "INSERT INTO hazard_zone (hazard, scenario, zone_id, source, geom) SELECT 'flood', 'Q100', 1, 'x', geom FROM entity WHERE entity_id = %s",
        [town],
    )

    def seen():
        types = {t["code"]: (t["n"], t["n_placed"]) for t in registry.entity_types(db, ALL)}
        exposure.refresh(db)
        static = db.execute(
            "SELECT n, n_all FROM exposure_static WHERE subject = 'entity' AND category = 'hospital'"
        ).fetchone()
        return {
            "list": [r["name"] for r in registry.entities(db, ALL, type="hospital")],
            "search": [r["name"] for r in registry.entities(db, ALL, q="a", best=True)],
            "types": types["hospital"],
            "total": registry.totals(db)["places"],
            "sites": [r["name"] for r in registry.map_sites(db, ALL)["sites"]],
            "tile": b"hospital" in tiles.tile(db, ALL, "entities", 12, *_tile(14.5, 46.0)),
            "from B": [n["name"] for n in registry.related(db, ALL, b)["nodes"]],
            "of B": len(registry.entity(db, ALL, b)["relations"]),
            "chain": [
                r.entity_id
                for r in graph.cascade(db, [b], dt.datetime(2027, 1, 1, tzinfo=dt.UTC), dt.timedelta(days=9), False)
            ],
            "exposed": [n for _, _, n in hazards.exposed(db, town)],
            "static": static,
            "register": [r["records"] for r in flow.register_records(db, ALL)],
        }

    db.execute("INSERT INTO source (name, title, domain, access_class) VALUES ('zzzs_rizddz', 'R', 'x', 'public')")
    assert seen() == {
        "list": ["A", "B", "C"], "search": ["A"], "types": (3, 2), "total": 4, "sites": ["A"], "tile": True,
        "from B": ["B", "A"], "of B": 3, "chain": [a], "exposed": ["A", "B"], "static": (2, 2), "register": [4],
    }  # fmt: skip
    X.settle(db, LOG, DAY, [b], [a])
    assert seen() == {
        "list": ["B", "C"], "search": [], "types": (2, 1), "total": 3, "sites": [], "tile": False,
        "from B": ["B"], "of B": 0, "chain": [], "exposed": ["B"], "static": (1, 1), "register": [3],
    }  # fmt: skip
    page = registry.entity(db, ALL, a)
    assert page["valid_to"] == DAY and page["name"] == "A" and len(page["relations"]) == 3
    assert arrivals.since(db, ALL) is not None


def test_ending_and_coming_back_does_not_open_a_place_that_became_internal(db, places):
    """D-195 made some places internal; who sees only public data must not find them, whatever a register says."""
    a = places["A"]
    db.execute("UPDATE entity SET access_class = 'internal' WHERE entity_id = %s", [a])
    db.execute(
        "INSERT INTO relation (src_id, dst_id, type, source) VALUES (%s, %s, 'depends_on', 'x')", [places["B"], a]
    )

    def seen(access):
        return {
            "list": [r["name"] for r in registry.entities(db, access, type="hospital")],
            "search": [r["name"] for r in registry.entities(db, access, q="a", best=True)],
            "types": {t["code"]: t["n"] for t in registry.entity_types(db, access)}["hospital"],
            "tile": b"hospital" in tiles.tile(db, access, "entities", 12, *_tile(14.5, 46.0)),
            "from B": [n["name"] for n in registry.related(db, access, places["B"])["nodes"]],
            "page": registry.entity(db, access, a) is not None,
        }

    hidden = {"list": ["B", "C"], "search": [], "types": 2, "tile": False, "from B": ["B"], "page": False}
    assert seen(Access.anonymous()) == hidden
    assert seen(ALL)["list"] == ["A", "B", "C"] and seen(ALL)["tile"]
    X.settle(db, LOG, DAY, [], [a])
    assert seen(Access.anonymous()) == hidden and seen(ALL)["list"] == ["B", "C"]
    X.settle(db, LOG, DAY, [a], [])
    assert seen(Access.anonymous()) == hidden and seen(ALL)["list"] == ["A", "B", "C"]


def _tile(lon, lat, z=12):
    import math

    n = 2**z
    r = math.radians(lat)
    return int((lon + 180) / 360 * n), int((1 - math.log(math.tan(r) + 1 / math.cos(r)) / math.pi) / 2 * n)


def test_a_sync_of_the_registry_between_two_files_does_not_forget_the_first(db):
    """A place that also has series is written by the registry, which makes its ``attrs`` anew."""
    entities.sync_types(db)

    def sync(name):
        entities.apply(db, entities.clusters([Place("power_plant", "x", "1", name, None, 46.0, 14.5, "exact")]))
        return db.execute("SELECT entity_id, name, attrs->>'missing_since', valid_to FROM entity").fetchone()

    (number, *_rest) = sync("A")
    first, second = dt.date(2027, 1, 17), dt.date(2027, 4, 17)
    assert X.settle(db, LOG, first, [], [number], twice=True)["missed"] == 1
    assert sync("B") == (number, "B", "2027-01-17", None)
    assert X.settle(db, LOG, second, [], [number], twice=True)["ended"] == 1
    assert sync("C") == (number, "C", None, first)  # nor does a sync bring back what has ended


def test_a_file_without_many_places_of_one_kind_is_refused():
    """On 23 December 2026 the health register held 728 places: a tenth of all is more than all its hospitals."""
    held = (
        [("hospital", False)] * 31
        + [("health_centre", False)] * 60
        + [("care_home", False)] * 252
        + [("pharmacy", False)] * 385
    )

    def without(kind, n):
        k = [i for i, (t, _) in enumerate(held) if t == kind][:n]
        return [(t, i in k) for i, (t, _) in enumerate(held)]

    for kind, most in (("hospital", 5), ("health_centre", 6), ("care_home", 25), ("pharmacy", 38)):
        X.refuse_partial("f.zip", without(kind, most))
        with pytest.raises(ValueError, match=f"f.zip lacks {most + 1} of the .* {kind}.*: not imported"):
            X.refuse_partial("f.zip", without(kind, most + 1))
    # a little of each kind, but too much of all
    some = [
        (t, i % 9 == 0)
        for i, (t, _) in enumerate([("pharmacy", 0)] * 36 + [("care_home", 0)] * 36 + [("hospital", 0)] * 36)
    ]
    with pytest.raises(ValueError, match="lacks 12 of the 108 places held"):
        X.refuse_partial("f.zip", some)
    X.refuse_partial("f.zip", [])
