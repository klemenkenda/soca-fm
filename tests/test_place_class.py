"""D-195: a new place has the class of the sources that report about it, and is public only when one of them is."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

import soca_fm
from soca_fm import registry
from soca_fm.registry import entities, normalise, series, sources
from soca_fm.registry.normalise import Place


def station(source, code="1", access=None, type_="monitoring_station", scheme="x"):
    return Place(type_, scheme, code, "A", "meteo", 46.0, 14.5, "exact", access_class=access, source=source)


def access(*places):
    (group,) = entities.clusters(places)
    return group.access()


def test_the_class_of_a_new_place(monkeypatch):
    monkeypatch.setitem(sources.ACCESS, "team", ("internal", "test"))
    assert sources.access_class("arso_hydro") == "public" and sources.access_class("goriva") == "restricted"
    assert access(station("arso_hydro")) == "public"
    assert access(station("goriva")) == "restricted"
    assert access(station("team")) == "internal"
    assert access(station("goriva"), station("arso_hydro")) == "public"  # a public source uses it too
    assert access(station("team"), station("goriva")) == "restricted"
    assert access(station("nobody_knows_it")) == "restricted" and access(station(None)) == "restricted"
    assert access(station("goriva", type_="municipality")) == "public"  # everybody knows it
    # what the place says itself goes first, whichever of its descriptions says it
    assert access(station("arso_hydro", access="restricted")) == "restricted"
    assert access(station("arso_hydro"), station("goriva", access="internal")) == "internal"


def test_the_source_comes_with_every_place():
    rec = {"series_id": "goriva:7:95", "station_id": "7", "station": "Črpalka", "lat": 46.0, "lon": 14.5}
    assert normalise.normalise("goriva", rec).place.source == "goriva"
    for source, key in (("goriva", "goriva:7:95:snapshot"), ("traffic", "nap:counter:9-1:speed_kmh"), ("ecmwf_opendata", "ecmwf:46.0_14.5:2t")):  # fmt: skip
        assert normalise.from_key(source, key).place.source == source


def classes(db):
    return dict(db.execute("SELECT attrs->>'origin', access_class FROM entity ORDER BY 1").fetchall())


def test_the_loader_makes_places_of_a_restricted_source_restricted(db):
    entities.sync_types(db)
    sources.ensure(db, "traffic")
    sources.ensure(db, "ecmwf_opendata")
    assert series.ensure(db, "traffic", ["nap:counter:9-1:speed_kmh"]) == 1
    assert series.ensure(db, "ecmwf_opendata", ["ecmwf:46.0_14.5:2t"]) == 1
    assert classes(db) == {
        "nap_counter:9": sources.access_class("traffic"),
        "ecmwf_point:46.0_14.5": sources.access_class("ecmwf_opendata"),
    }
    assert sources.access_class("traffic") == "restricted"


def test_the_places_of_nap_are_public_and_its_road_sections_are_not():
    """The owner's decision, D-108: stated by the place, so the class of the source does not count."""
    def place(dataset):
        return normalise.place_of("nap", {"series_id": f"nap:{dataset}:7:x", "dataset": dataset, "station": "7"})[0]

    assert access(place("ev")) == "public" and access(place("fcd")) == "restricted"
    assert sources.access_class("nap") == "restricted"


def test_a_place_that_exists_keeps_its_class(db, monkeypatch):
    entities.sync_types(db)
    monkeypatch.setitem(sources.ACCESS, "team", ("internal", "test"))

    def sync(*places, whole=False):
        entities.apply(db, entities.clusters(places), whole=whole)
        return classes(db)["x:1"]

    assert sync(station("goriva")) == "restricted"
    db.execute("UPDATE entity SET access_class = 'public'")  # as the places made before this rule
    assert sync(station("goriva")) == "public"
    assert sync(station("goriva", access="restricted")) == "restricted"  # it says so itself
    assert sync(station("goriva"), station("arso_hydro")) == "public"  # a public source has come to it
    assert sync(station("arso_hydro")) == "public"
    assert sync(station("team")) == "public"  # the loader, which does not see who else has series there
    assert sync(station("team"), station("goriva"), whole=True) == "public"  # shared with another: as it was
    assert sync(station("team"), whole=True) == "internal"  # nobody else has it


@pytest.mark.parametrize("other", ["public", "restricted"])
@pytest.mark.parametrize("harm", ["missing", "unreadable", "empty"])
def test_a_source_that_cannot_be_read_does_not_hide_the_places_it_shares(db, tmp_path, monkeypatch, other, harm):
    """The sync goes on without it, so the files alone would say that only the internal source has the place."""
    monkeypatch.setitem(sources.ACCESS, "arso_hydro", (other, "test"))
    assert sources.access_class("atena") == "internal"
    shared = {"arso_sifra": "7", "station": "7", "dataset": "arso_amp_2020", "variable": "level_cm", "unit": "cm"}
    records = {
        "atena": [shared | {"series_id": "atena:x:7:level_cm"}, shared | {"series_id": "atena:x:8:level_cm", "arso_sifra": "8"}],
        "arso_hydro": [{"series_id": "arso:hydro:7:level_cm", "station_id": "7", "station": "7", "variable": "level_cm", "unit": "cm"}],
    }  # fmt: skip
    for name, recs in records.items():
        (tmp_path / name).mkdir()
        (tmp_path / name / "series.jsonl").write_text("".join(json.dumps(r) + "\n" for r in recs), encoding="utf-8")
    registry.sync(tmp_path, conn=db)
    assert db.execute("SELECT count(DISTINCT source_id) FROM series JOIN entity_xref USING (entity_id) WHERE code = '7'").fetchone() == (2,)  # fmt: skip
    db.execute("UPDATE entity SET access_class = 'public' WHERE type = 'monitoring_station'")  # as they are on the server
    db.commit()

    path = tmp_path / "arso_hydro" / "series.jsonl"
    if harm == "missing":
        path.unlink()
    else:
        path.write_text("" if harm == "empty" else '{"series_id": "arso:hy', encoding="utf-8")
    registry.sync(tmp_path, conn=db, force=True)
    got = classes(db)
    assert got["arso_hydro:7"] == "public"  # its series are in the database
    assert got["arso_hydro:8"] == "internal"  # this one has nobody else


def test_a_place_of_a_register_does_not_become_internal(db, monkeypatch):
    entities.sync_types(db)
    monkeypatch.setitem(sources.ACCESS, "team", ("internal", "test"))
    entities.apply(db, entities.clusters([station("arso_hydro")]))
    db.execute("""UPDATE entity SET attrs = attrs || '{"register": {"source": "gurs_kgi"}}'""")
    entities.apply(db, entities.clusters([station("team")]), whole=True)
    assert classes(db)["x:1"] == "public"


@pytest.mark.parametrize("path", sorted((Path(soca_fm.__file__).parent).rglob("*.py")), ids=lambda p: p.name)
def test_who_makes_an_entity_says_who_may_see_it(path):
    """The table's default is ``public``: no statement may rely on it."""
    for columns in re.findall(r"INSERT INTO entity \(([^)]*)\)", path.read_text(encoding="utf-8")):
        assert "access_class" in columns, columns
