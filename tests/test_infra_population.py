"""Plan 12, B6: the Census 2021 grid (connector ``census_grid``, importer ``soca_fm.infra.population``)."""

from __future__ import annotations

import io
import zipfile

import pytest

from soca_fm.infra import population
from soca_fm.ingest import census_grid
from soca_fm.registry import entities

A, B, C = "N2562000E4660000", "N2562000E4661000", "N2563000E4660000"


def csv_of(cells, unplaced=0):
    lines = ["\ufeffDATAFLOW,STAT,SPATIAL,TIME_PERIOD,OBS_VALUE"]
    for code, counts in cells.items():
        for stat, value in zip(("T", "Y_LT15", "Y15-64", "Y_GE65", "EMP"), counts, strict=True):
            lines.append(f"x,{stat},SI_CRS3035RES1000m{code},2021,{value}")
    lines.append(f"x,T,SI_unallocated,2021,{unplaced}")
    return "\n".join(lines).encode()


def packed(name, data):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr(name, data)
    return b.getvalue()


def archive(data):
    return packed(f"Eurostat_Census-GRID_2021_V3/{census_grid.COUNTRIES}", packed(census_grid.MEMBER, data))


@pytest.fixture
def grid(tmp_path):
    data = csv_of({A: (100, 15, 65, 20, 50), B: (40, "", 30, -8888, 1), C: (0, 0, 0, 0, 0)}, unplaced=3)
    path = tmp_path / "raw" / "census_grid" / "files" / "population_2021_20260619.zip"
    path.parent.mkdir(parents=True)
    path.write_bytes(census_grid.slovenia(io.BytesIO(archive(data))))
    return tmp_path


def test_only_slovenias_file_is_kept_unchanged():
    data = csv_of({A: (1, 0, 1, 0, 0)})
    kept = census_grid.slovenia(io.BytesIO(archive(data)))
    with zipfile.ZipFile(io.BytesIO(kept)) as z:
        assert z.namelist() == [census_grid.MEMBER] and z.read(census_grid.MEMBER) == data
    assert kept == census_grid.slovenia(io.BytesIO(archive(data)))
    with pytest.raises(RuntimeError, match="holds no"):
        census_grid.slovenia(io.BytesIO(packed("other.csv", b"")))


def test_withheld_counts_are_unknown_not_zero(grid):
    cells, unplaced = population.read(population.newest(grid))
    assert unplaced == 3 and len(cells) == 3
    assert cells["CRS3035RES1000m" + B] == {"total": 40, "age_0_14": None, "age_15_64": 30, "age_65_plus": None}


def test_the_grid_is_imported_once_and_counts_the_people_of_an_area(db, grid):
    got = population.run(db, grid)
    assert (got["cells"], got["with_residents"], got["unplaced"]) == (3, 2, 3)  # an empty cell is not kept
    assert population.run(db, grid) == {"file": "population_2021_20260619.zip", "skipped": True}
    assert population.run(db, grid, again=True)["with_residents"] == 2
    n, area = db.execute("SELECT count(*), max(ST_Area(geom::geography)) FROM pop_grid").fetchone()
    assert n == 2 and area == pytest.approx(1e6, rel=0.01)
    entities.sync_types(db)
    # an area that holds cell A and the western half of cell B
    eid = db.execute(
        "INSERT INTO entity (type, name, geom) VALUES ('municipality', 'Ljubljana', "
        "ST_Transform(ST_MakeEnvelope(4659500, 2561500, 4661500, 2562999.9, 3035), 4326)) RETURNING entity_id"
    ).fetchone()[0]
    assert population.residents(db, eid) == pytest.approx(120, abs=1)
    c = population.check(db)
    assert (c["total"], c["age_0_14"], c["age_65_plus"]) == (140, 15, 20) and c["ljubljana"] == pytest.approx(
        120, abs=1
    )
