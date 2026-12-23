"""D-197: approximate places for the supply areas of drinking water (``soca_fm.infra.water_places``). Names are made up."""

from __future__ import annotations

import datetime as dt

import pytest
from psycopg.types.json import Jsonb

from soca_fm.auth import Access
from soca_fm.infra import water_places as w
from soca_fm.store.queries import water

TOWNS = {"Veliko Mesto": 1, "Dolina": 2}
SETTLEMENTS = w._index(
    w.Settlement(i, name, TOWNS[town], town)
    for i, (name, town) in enumerate(
        [
            ("Veliko Mesto", "Veliko Mesto"),
            ("Zgornja Vas", "Veliko Mesto"),
            ("Brod", "Veliko Mesto"),
            ("Brod", "Dolina"),
            ("Dolina", "Dolina"),
            ("Lipa", "Dolina"),
        ],  # fmt: skip
        10,
    )
)


@pytest.mark.parametrize(
    ("name", "users", "want"),
    [
        ("ZG. VAS", 90, ("name", "Zgornja Vas")),
        ("Lipa 2", 90, ("name", "Lipa")),
        ("BROD", 90, None),  # two of that name: not guessed
        ("BROD (Dolina)", 90, ("name", "Brod")),
        ("BROD - LIPA", 90, ("municipality", "Brod")),  # both only in one municipality
        ("Veliko Mesto - Lipa", 90, None),  # in two municipalities
        ("Lipa - Neznano", 90, None),  # a part that is no settlement says that the name is of something else
        ("Lipa", 5000, None),  # large, and called after a village: perhaps after a well field
        ("VELIKO MESTO", 5000, ("name", "Veliko Mesto")),
        ("Vodarna Lipa", 90, None),
        ("", 90, None),
    ],
)
def test_a_name_counts_only_where_it_is_unique(name, users, want):
    found = w.by_name(name, users, SETTLEMENTS)
    assert (found and (found[0], found[1].name)) == want


def test_the_table_by_hand_is_whole():
    rows = w.table()
    for area, r in rows.items():
        assert area.isdigit() and dt.date.fromisoformat(r["checked"])
        if r["how"] == "none":
            assert not (r["municipality"] or r["settlement"] or r["source_url"]), area
            continue
        assert r["how"] in ("source", "middle", "municipality") and r["municipality"], area
        assert r["source_url"].startswith(("https://", "http://")), area
        assert bool(r["settlement"]) == (r["how"] != "municipality"), area
        assert ("|" in r["settlement"]) == (r["how"] == "middle"), area
    assert rows["1705"]["municipality"] == "Ljubljana"  # its name is that of a village elsewhere


def _twin(db):
    """Two municipalities, three settlements, five areas with samples, one of them old."""

    def entity(kind, name, x, parent=None, access="public"):
        return db.execute(
            """INSERT INTO entity (type, name, geom, parent_id, access_class)
               VALUES (%s, %s, CASE WHEN %s::float8 IS NOT NULL THEN ST_Multi(ST_MakeEnvelope(%s, 46, %s::float8 + 0.1, 46.1, 4326)) END, %s, %s)
               RETURNING entity_id""",
            [kind, name, x, x, x, parent, access],
        ).fetchone()[0]

    from soca_fm.registry import entities

    entities.sync_types(db)
    big, dol = entity("municipality", "Veliko Mesto", 14.0), entity("municipality", "Dolina", 15.0)
    entity("settlement", "Veliko Mesto", 14.0, big)
    entity("settlement", "Zgornja Vas", 14.2, big)
    entity("settlement", "Lipa", 15.2, dol)
    source = db.execute(
        "INSERT INTO source (name, title, domain, publisher, access_class) VALUES ('drinking_water', 'x', 'socio', 'x', 'restricted') RETURNING source_id"
    ).fetchone()[0]
    quantity = {
        q: db.execute("INSERT INTO quantity (code, name_en, unit) VALUES (%s, %s, '1') ON CONFLICT (code) DO UPDATE SET unit = '1' RETURNING quantity_id", [q, q]).fetchone()[0]
        for q in ("water_ecoli", "water_lead", "turbidity")
    }  # fmt: skip
    # the days as the loader writes them: midnight in Slovenia
    samples = {
        ("1", "ecoli"): [("2023-05-01", 9, 0), ("2024-01-01", 0, 0), ("2025-02-01", 3, 0), ("2026-03-01", 4, 9)],
        ("1", "lead"): [
            ("2026-03-01", 12, 9),
            ("2026-03-02", 12, 0),
        ],  # below a detection limit above the limit: says nothing
        ("2", "ecoli"): [("2026-03-01", 0, 0)],
        ("2", "turbidity"): [("2022-03-01", 0.2, 0), ("2022-05-01", 0.1, 9)],
        ("3", "ecoli"): [("2026-03-01", 0, 0)],
        ("4", "ecoli"): [("2026-03-01", 0, 0)],
        ("5", "ecoli"): [("2024-12-31", 0, 0)],
    }
    names = {"1": "Izvir pod goro", "2": "ZGORNJA VAS", "3": "Neznano", "4": "Lipa", "5": "Lipa"}
    ids = {c: entity("drinking_water_area", n, None, access="restricted") for c, n in names.items()}
    for c, e in ids.items():
        db.execute("INSERT INTO entity_xref (entity_id, scheme, code) VALUES (%s, 'mpv_area', %s)", [e, c])
    for (c, p), values in samples.items():
        stamps = [dt.datetime.fromisoformat(d + "T00:00+01:00") for d, _, _ in values]
        sid = db.execute(
            """INSERT INTO series (key, source_id, entity_id, quantity_id, access_class, last_ts, meta)
               VALUES (%s, %s, %s, %s, 'restricted', %s, %s) RETURNING series_id""",
            [
                f"drinking_water:{c}:{p}",
                source,
                ids[c],
                quantity[p if p == "turbidity" else f"water_{p}"],
                max(stamps),
                Jsonb({"users": 140}),
            ],
        ).fetchone()[0]
        for ts, (_, value, flag) in zip(stamps, values, strict=True):
            db.execute("INSERT INTO obs (series_id, ts, value, flag) VALUES (%s, %s, %s, %s)", [sid, ts, value, flag])
    return ids, source


HAND = """area,how,municipality,settlement,source_url,checked
1,middle,Veliko Mesto|Dolina,Veliko Mesto|Lipa,https://example.org/a,2026-12-23
4,none,,,,2026-12-23
"""


@pytest.fixture
def placed(db, tmp_path, monkeypatch):
    path = tmp_path / "hand.csv"
    path.write_text(HAND, encoding="utf-8")
    read = w.table
    monkeypatch.setattr(w, "table", lambda: read(path))
    return (db, *_twin(db))


def _areas(db, access):
    return water.areas(
        db,
        access,
        limits={"water_ecoli": 0, "water_lead": 10, "water_pesticides": 0.5, "turbidity": None},
        sampled_since=dt.date(2025, 1, 1),
        since=dt.date(2024, 1, 1),
    )


def test_places_and_days(placed):
    db, ids, _ = placed
    want = {"source": 0, "middle": 1, "municipality": 0, "name": 2, "none": 2}
    assert w.run(db) == want
    assert w.run(db) == want  # a second run changes nothing
    assert w.check(db) == {"middle": 1, "name (by name)": 2}
    got = {r["code"]: r for r in _areas(db, Access.system())}
    assert set(got) == {"1", "2", "3", "4"}  # 5 has no sample since 2025
    one = got["1"]
    assert (one["how"], one["by_source"], one["place"], one["municipality"]) == ("middle", True, None, None)
    assert (one["lon"], one["lat"], one["source_url"]) == (14.65, 46.05, "https://example.org/a")
    assert one["last_sample"] == dt.date(2026, 3, 2) and one["users"] == 140
    assert one["counts"] == [
        # the first of January counts; "<4" is above, and that it is "fewer than" is not kept
        {"quantity": "water_ecoli", "days": 3, "above": 2, "last": {"day": "2026-03-01", "value": 4, "unit": "1", "flag": "not_exact"}},
        {"quantity": "water_lead", "days": 2, "above": 1, "last": {"day": "2026-03-02", "value": 12, "unit": "1", "flag": None}},
    ]  # fmt: skip
    two = got["2"]
    assert (two["how"], two["by_source"], two["place"], two["municipality"]) == (
        "name",
        False,
        "Zgornja Vas",
        "Veliko Mesto",
    )
    assert (two["lon"], two["lat"], two["source_url"]) == (14.25, 46.05, None)
    assert two["counts"][0] == {  # no limit; the newest value is from before the days that are counted
        "quantity": "turbidity", "days": 0, "above": None,
        "last": {"day": "2022-05-01", "value": 0.1, "unit": "1", "flag": "below_detection"},
    }  # fmt: skip
    assert (one["level"], two["level"], got["4"]["level"]) == ("settlement", "settlement", None)
    # nothing clear was found by hand: no place, though a settlement has that name
    assert got["4"]["how"] is None and got["4"]["lat"] is None and got["3"]["how"] is None
    assert db.execute(
        "SELECT count(*) FROM entity WHERE entity_id = ANY(%s) AND geom IS NOT NULL", [list(ids.values())]
    ).fetchone() == (0,)


def test_the_answer_is_the_same_before_during_and_after_the_new_flags(placed):
    db, _, _ = placed
    w.run(db)
    before = _areas(db, Access.system())
    assert "not_exact" in str(before) and "below_detection" in str(before)
    bacteria = "series_id IN (SELECT series_id FROM series JOIN quantity USING (quantity_id) WHERE code = 'water_ecoli')"
    for step in (f"UPDATE obs SET flag = 7 WHERE flag = 9 AND {bacteria}", "UPDATE obs SET flag = 6 WHERE flag = 9"):
        assert db.execute(step).rowcount > 0
        assert _areas(db, Access.system()) == before
    db.execute("UPDATE obs SET flag = 8 WHERE flag = 7")
    assert _areas(db, Access.system()) == before


def test_nothing_without_the_grant(placed):
    db, _, source = placed
    w.run(db)
    assert _areas(db, Access.anonymous()) == []
    assert _areas(db, Access(user_id=1, role="viewer", via="session", restricted_sources=frozenset({source + 1}))) == []
    granted = Access(user_id=1, role="viewer", via="session", restricted_sources=frozenset({source}))
    assert len(_areas(db, granted)) == 4


def test_a_settlement_that_the_register_does_not_know_stops_the_import(placed, monkeypatch):
    db, _, _ = placed
    w.run(db)
    monkeypatch.setattr(w, "table", lambda: {"2": {"how": "source", "municipality": "Dolina", "settlement": "Nikjer", "source_url": "https://example.org", "checked": "2026-12-23"}})  # fmt: skip
    with pytest.raises(KeyError):
        w.run(db)
    assert w.check(db) == {"middle": 1, "name (by name)": 2}  # as it was
