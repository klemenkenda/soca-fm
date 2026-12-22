"""Plan 12 step 7: vector tiles of the networks, the entities, the flood zones and the events
(``soca_fm.store.queries.tiles``, ``GET /api/v1/tiles/...``, ``soca_fm.infra.maptiles``).

A tile is checked by what its bytes hold: the layer's name and the names of its features are
strings in the protocol buffer, so a feature that is in it can be found and one that is not cannot.
"""

from __future__ import annotations

import pytest

from soca_fm.auth.access import Access
from soca_fm.infra import maptiles
from soca_fm.registry import entities
from soca_fm.store.queries import tiles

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

    return [v for _, layer in fields(mvt) for f, feat in fields(layer) if f == 2 for k, v in fields(feat) if k == 3]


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


def test_the_check_measures_every_tile_of_zoom_seven(map_data):
    c = maptiles.check(map_data)
    assert c["tiles"] == 2 and 0 < c["largest_bytes"] < c["limit_bytes"]
    assert c["per_tile"]["7/69/45"]["roads"] > 0 and c["per_tile"]["7/68/45"]["roads"] == 0
