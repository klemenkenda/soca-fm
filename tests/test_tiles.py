"""Plan 12 step 7: vector tiles of the networks, the entities, the flood zones and the events
(``soca_fm.store.queries.tiles``, ``GET /api/v1/tiles/...``, ``soca_fm.infra.maptiles``).

A tile is checked by what its bytes hold: the layer's name and the names of its features are
strings in the protocol buffer, so a feature that is in it can be found and one that is not cannot.
"""

from __future__ import annotations

import json

import pytest

from soca_fm.auth.access import Access
from soca_fm.infra import maptiles
from soca_fm.registry import entities
from soca_fm.store.queries import tiles

PUBLIC = Access.anonymous()
LJUBLJANA = (14.506, 46.051)
Z7 = (7, 69, 45)  # the tile of zoom 7 with Ljubljana
Z12 = (12, *tiles.covering(12, *LJUBLJANA, *LJUBLJANA)[0])


@pytest.fixture
def map_data(db):
    entities.sync_types(db)
    for name, cls, dx in (("AVTOCESTA A1", 1, 0.0), ("LOKALNA CESTA", 9, 0.01), ("GOZDNA POT", 17, 0.02)):
        db.execute(
            "INSERT INTO road_edge (edge_id, ext_id, part, src_node, dst_node, class, public_road, name, length_m, geom) "
            "VALUES ((SELECT coalesce(max(edge_id), 0) + 1 FROM road_edge), %s, 0, 1, 2, %s, %s, %s, 1000, "
            "ST_SetSRID(ST_MakeLine(ST_MakePoint(%s, %s), ST_MakePoint(%s, %s)), 4326))",
            [
                name,
                cls,
                cls <= 13,
                name,
                LJUBLJANA[0] + dx,
                LJUBLJANA[1],
                LJUBLJANA[0] + dx + 0.005,
                LJUBLJANA[1] + 0.005,
            ],
        )
    for etype, name, access_class in (("bridge", "MOST NA SAVI", "public"), ("hospital", "UKC LJUBLJANA", "restricted"),
                                      ("pharmacy", "LEKARNA CENTER", "public")):  # fmt: skip
        db.execute(
            "INSERT INTO entity (type, name, geom, access_class) VALUES (%s, %s, ST_SetSRID(ST_MakePoint(%s, %s), 4326), %s)",
            [etype, name, *LJUBLJANA, access_class],
        )
    db.execute(
        "INSERT INTO hazard_zone (hazard, scenario, zone_id, source, geom) VALUES ('flood', 'Q100', 'IKPN_Q100_7', 'drsv_hidro', "
        "ST_Multi(ST_Buffer(ST_SetSRID(ST_MakePoint(%s, %s), 4326), 0.002)))",
        list(LJUBLJANA),
    )
    return db


def test_the_grid_and_its_tiles():
    assert tiles.covering(7, *maptiles.SLOVENIA) == [(68, 45), (69, 45)]
    assert tiles.valid(0, 0, 0) and not tiles.valid(3, 8, 0) and not tiles.valid(17, 0, 0)
    assert tiles.pixel_m(7) == pytest.approx(76.4, abs=0.1)


def test_roads_by_zoom(map_data):
    z7 = tiles.tile(map_data, Access.anonymous(), "roads", *Z7)
    assert b"roads" in z7 and b"AVTOCESTA A1" in z7 and b"LOKALNA CESTA" not in z7
    z12 = tiles.tile(map_data, Access.anonymous(), "roads", *Z12)
    assert b"LOKALNA CESTA" in z12 and b"GOZDNA POT" not in z12  # paths from z 13
    assert b"GOZDNA POT" in tiles.tile(
        map_data,
        Access.anonymous(),
        "roads",
        13,
        *tiles.covering(13, LJUBLJANA[0] + 0.02, LJUBLJANA[1], LJUBLJANA[0] + 0.02, LJUBLJANA[1])[0],
    )


def test_entities_only_as_the_caller_may_see_them(map_data):
    anon = tiles.tile(map_data, Access.anonymous(), "entities", *Z12)
    assert b"MOST NA SAVI" in anon and b"LEKARNA CENTER" in anon and b"UKC LJUBLJANA" not in anon
    everyone = tiles.tile(map_data, Access.system(), "entities", *Z12)
    assert b"UKC LJUBLJANA" in everyone
    z7 = tiles.tile(map_data, Access.system(), "entities", *Z7)
    assert b"UKC LJUBLJANA" in z7 and b"LEKARNA CENTER" not in z7  # under z 10 only critical types
    only = tiles.tile(map_data, Access.system(), "entities", *Z12, types=["pharmacy"])
    assert b"LEKARNA CENTER" in only and b"MOST NA SAVI" not in only


def test_a_lake_that_comes_and_goes_says_so(map_data):
    lake = "INSERT INTO entity (type, name, geom, attrs) VALUES (%s, %s, ST_Multi(ST_MakeEnvelope(14.4, 46.0, 14.6, 46.1, 4326)), %s)"
    map_data.execute(lake, ["municipality", "STALNO", "{}"])
    asked = {"types": ["municipality"]}
    yes = b'"\x02\x38\x01'  # a value of a tile: true
    assert yes not in tiles.tile(map_data, Access.anonymous(), "entities", *Z7, **asked)
    map_data.execute(lake, ["municipality", "PRESIHA", '{"water_today": true}'])
    assert yes in tiles.tile(map_data, Access.anonymous(), "entities", *Z7, **asked)


def test_types_asked_for_by_name_are_there_from_afar_and_areas_too(map_data):
    map_data.execute(
        "INSERT INTO entity (type, name, geom) VALUES ('municipality', 'OBČINA', ST_Multi(ST_MakeEnvelope(14.4, 46.0, 14.6, 46.1, 4326)))"
    )
    asked = {"types": ["pharmacy", "municipality", "hospital"]}
    z7 = tiles.tile(map_data, Access.anonymous(), "entities", *Z7, **asked)
    assert b"LEKARNA CENTER" in z7 and "OBČINA".encode() in z7
    assert b"UKC LJUBLJANA" not in z7  # asking by name shows nothing the caller may not see
    assert "OBČINA".encode() not in tiles.tile(map_data, Access.anonymous(), "entities", *Z12)


def test_road_sections_by_zoom_and_only_when_asked_for(map_data):
    for name, cls in (("A2 PRI KRAJU", 1), ("REGIONALNA", 3), ("LOKALNA", 4)):
        map_data.execute(
            "INSERT INTO entity (type, name, geom, attrs) VALUES ('road_segment', %s, "
            "ST_SetSRID(ST_MakeLine(ST_MakePoint(%s, %s), ST_MakePoint(%s, %s)), 4326), "
            "jsonb_build_object('register', jsonb_build_object('class', %s::int)))",
            [name, *LJUBLJANA, LJUBLJANA[0] + 0.01, LJUBLJANA[1] + 0.01, cls],
        )
    z10 = (10, *tiles.covering(10, *LJUBLJANA, *LJUBLJANA)[0])
    for tile, seen in ((Z7, 1), (z10, 2), (Z12, 3)):
        got = tiles.tile(map_data, Access.anonymous(), "entities", *tile, types=["road_segment", "bridge"])
        assert [n in got for n in (b"A2 PRI KRAJU", b"REGIONALNA", b"LOKALNA")] == [k < seen for k in range(3)]
        assert b"MOST NA SAVI" in got
    assert b"A2 PRI KRAJU" not in tiles.tile(map_data, Access.anonymous(), "entities", *Z12)


def test_a_point_near_the_edge_is_in_the_next_tile_too(map_data):
    z, x, y = Z12
    east = (x + 1) / 2**z * 360 - 180  # the edge between this tile and the next one to the east
    unit = 360 / 2**z / tiles.EXTENT  # a unit of the tile's grid, in degrees of longitude
    for name, units in (("GASILSKI DOM OB ROBU", 50), ("GASILSKI DOM DALEČ", 3 * tiles.BUFFER)):
        map_data.execute(
            "INSERT INTO entity (type, name, geom) VALUES ('fire_station', %s, ST_SetSRID(ST_MakePoint(%s, %s), 4326))",
            [name, east - units * unit, LJUBLJANA[1]],
        )
    here = tiles.tile(map_data, Access.anonymous(), "entities", *Z12)
    assert b"GASILSKI DOM OB ROBU" in here and "GASILSKI DOM DALEČ".encode() in here
    # its symbol reaches over the edge: the next tile draws it too, else it would be cut off there
    beside = tiles.tile(map_data, Access.anonymous(), "entities", z, x + 1, y)
    assert b"GASILSKI DOM OB ROBU" in beside and "GASILSKI DOM DALEČ".encode() not in beside


def _kinds(mvt: bytes) -> list[int]:
    """The geometry types of a tile's features (1 point, 2 line, 3 area), read from the protocol buffer."""
    return _fields(mvt, 3)


def _fields(mvt: bytes, which: int) -> list:

    def fields(buf: bytes):
        i = 0
        while i < len(buf):
            key, i = _varint(buf, i)
            if key & 7 == 0:
                value, i = _varint(buf, i)
                yield key >> 3, value
            elif key & 7 == 2:
                n, i = _varint(buf, i)
                yield key >> 3, buf[i : i + n]
                i += n
            else:
                i += 8 if key & 7 == 1 else 4

    return [v for _, layer in fields(mvt) for f, feat in fields(layer) if f == 2 for k, v in fields(feat) if k == which]


def _xs(mvt: bytes) -> list[list[int]]:
    """The x of every point of each feature, in units of the tile's grid."""
    out = []
    for geometry in _fields(mvt, 4):
        numbers, i = [], 0
        while i < len(geometry):
            n, i = _varint(geometry, i)
            numbers.append(n)
        xs, x, i = [], 0, 0
        while i < len(numbers):
            command, times = numbers[i] & 7, numbers[i] >> 3
            i += 1
            for _ in range(times if command != 7 else 0):
                x += (numbers[i] >> 1) ^ -(numbers[i] & 1)
                xs.append(x)
                i += 2
        out.append(xs)
    return out


def _varint(buf: bytes, i: int) -> tuple[int, int]:
    out = shift = 0
    while True:
        b = buf[i]
        i += 1
        out |= (b & 0x7F) << shift
        shift += 7
        if not b & 0x80:
            return out, i


def test_a_reservoir_is_a_point_from_afar_and_an_area_near(map_data):
    map_data.execute(
        "INSERT INTO entity (type, name, geom) VALUES ('reservoir', 'ZADRŽEVALNIK', "
        "ST_Multi(ST_Buffer(ST_SetSRID(ST_MakePoint(%s, %s), 4326), 0.001)))",
        list(LJUBLJANA),
    )  # about 150 m across: at zoom 12 more than three pixels, less than sixteen
    asked = {"types": ["reservoir"]}
    assert _kinds(tiles.tile(map_data, Access.anonymous(), "entities", *Z12, **asked)) == [1]
    z15 = (15, *tiles.covering(15, *LJUBLJANA, *LJUBLJANA)[0])
    assert _kinds(tiles.tile(map_data, Access.anonymous(), "entities", *z15, **asked)) == [3]


def test_floods_from_zoom_ten_and_empty_tiles(map_data):
    assert tiles.tile(map_data, Access.anonymous(), "floods", *Z7) == b""
    assert b"IKPN_Q100_7" in tiles.tile(map_data, Access.anonymous(), "floods", *Z12)
    assert tiles.tile(map_data, Access.anonymous(), "floods", *Z12, scenario="Q500") == b""
    assert tiles.tile(map_data, Access.anonymous(), "roads", 12, 0, 0) == b""  # far from Slovenia
    with pytest.raises(ValueError, match="no tile"):
        tiles.tile(map_data, Access.anonymous(), "roads", 3, 9, 0)


def test_of_a_municipality_only_what_lies_in_it_and_lines_and_areas_end_at_its_border(map_data):
    lon, lat = LJUBLJANA
    border = lon + 0.0025  # in the middle of the motorway of ``map_data``
    town = map_data.execute(
        "INSERT INTO entity (type, name, geom) VALUES ('municipality', 'Example', ST_Multi(ST_MakeEnvelope(%s, %s, %s, %s, 4326))) RETURNING entity_id",
        [lon - 0.05, lat - 0.05, border, lat + 0.05],
    ).fetchone()[0]
    for etype, name, shape, args in (
        ("bridge", "BRIDGE BEYOND", "ST_MakePoint(%s, %s)", [lon + 0.004, lat]),
        ("power_line", "LINE ACROSS", "ST_MakeLine(ST_MakePoint(%s, %s), ST_MakePoint(%s, %s))", [lon, lat, lon + 0.02, lat]),
        ("power_line", "LINE BEYOND", "ST_MakeLine(ST_MakePoint(%s, %s), ST_MakePoint(%s, %s))", [border, lat, lon + 0.02, lat]),
        ("supply_area", "AREA ACROSS", "ST_MakeEnvelope(%s, %s, %s, %s)", [lon - 0.01, lat - 0.01, lon + 0.02, lat + 0.01]),
        ("supply_area", "AREA BEYOND", "ST_MakeEnvelope(%s, %s, %s, %s)", [border, lat - 0.01, lon + 0.02, lat + 0.01]),
        ("water_source", "WATER SOURCE", "ST_MakePoint(%s, %s)", [lon, lat]),
    ):  # fmt: skip
        map_data.execute(
            f"INSERT INTO entity (type, name, geom) VALUES (%s, %s, ST_SetSRID({shape}, 4326))", [etype, name, *args]
        )
    z, x, _ = Z12
    edge = ((border + 180) / 360 * 2**z - x) * tiles.EXTENT

    def of(layer, **kw):
        whole = tiles.tile(map_data, PUBLIC, layer, *Z12, **kw)
        return whole, tiles.tile(map_data, PUBLIC, layer, *Z12, municipalities=[town], **kw)

    whole, own = of("entities", types=["bridge", "power_line", "supply_area", "water_source"])
    for name in (b"MOST NA SAVI", b"LINE ACROSS", b"AREA ACROSS"):
        assert name in whole and name in own
    for name in (b"BRIDGE BEYOND", b"LINE BEYOND", b"AREA BEYOND", b"WATER SOURCE"):
        assert name in whole and name not in own
    assert max(max(xs) for xs in _xs(whole)) > edge + 100 and sorted(_kinds(own)) == [1, 2, 3]
    assert max(max(xs) for xs in _xs(own)) == pytest.approx(edge, abs=2)
    assert b"WATER SOURCE" in tiles.tile(
        map_data, Access.system(), "entities", *Z12, types=["water_source"], municipalities=[town]
    )  # an admin sees it, as in the lists
    whole, own = of("roads")
    assert b"LOKALNA CESTA" in whole and b"AVTOCESTA A1" in own and b"LOKALNA CESTA" not in own
    assert max(max(xs) for xs in _xs(own)) == pytest.approx(edge, abs=2)
    whole, own = of("floods")
    assert whole == own != b""  # it lies in the municipality
    assert tiles.tile(map_data, PUBLIC, "roads", *Z12, municipalities=[town + 10_000]) == b""


def test_the_check_measures_every_tile_of_zoom_seven(map_data):
    c = maptiles.check(map_data)
    assert c["tiles"] == 2 and 0 < c["largest_bytes"] < c["limit_bytes"]
    assert c["per_tile"]["7/69/45"]["roads"] > 0 and c["per_tile"]["7/68/45"]["roads"] == 0


def test_every_power_plant_says_what_makes_its_electricity(map_data):
    """D-163: the kind of the register, pumped storage by the name, Krško by its origin; never guessed."""
    from soca_fm.api import models
    from soca_fm.store.queries import registry

    def reg(**kw):
        return {"origin": "osm:x", "register": kw}

    plants = [
        ("small_power_plant", "SE Streha", reg(kind="solar", power_mw=0.05), "solar"),
        ("power_plant", "HE Solkan", reg(kind="hydro", power_mw=32), "hydro"),
        ("power_plant", "ČHE Avče", reg(kind="hydro", power_mw=185.0), "pumped"),
        ("power_plant", "TE-TOL", reg(kind="gas"), "thermal"),
        ("power_plant", "Nuclear power plant Krško", {"origin": "plants_live:nek"}, "nuclear"),
        ("small_power_plant", "Vetrna mesta", reg(kind="geothermal", power_mw="5 MW"), "other"),
        ("small_power_plant", "HE Neznana", {}, "other"),
        ("fire_station", "PGD Solkan", reg(kind="volunteer", power_mw=1), None),
    ]
    want = {}
    for i, (type_, name, attrs, kind) in enumerate(plants):
        row = map_data.execute(
            "INSERT INTO entity (type, name, attrs, geom) VALUES (%s, %s, %s, ST_SetSRID(ST_MakePoint(%s, 46), 4326)) "
            "RETURNING entity_id",
            [type_, name, json.dumps(attrs), 14.4 + i / 100],
        ).fetchone()
        want[row[0]] = kind
    tile = tiles.tile(map_data, PUBLIC, "entities", *Z7, types=["power_plant", "small_power_plant"])
    assert all(k.encode() in tile for k in want.values() if k) and b"geothermal" not in tile
    assert b"PGD" not in tile and b"plant" in tile and b"mw" in tile
    for i, kind in want.items():
        one = registry.entity(map_data, PUBLIC, i)
        assert one["plant_kind"] == kind
        (listed,) = registry.entities(map_data, PUBLIC, q=one["name"])
        assert models.Entity(**listed).plant_kind == kind and listed["power_mw"] == one["power_mw"]
    count = {r["code"]: {k["code"]: k["n_placed"] for k in r["kinds"]} for r in registry.entity_types(map_data, PUBLIC)}
    assert count["power_plant"] == {"hydro": 1, "nuclear": 1, "pumped": 1, "thermal": 1}
    assert count["small_power_plant"] == {"other": 2, "solar": 1} and count["fire_station"] == {}
