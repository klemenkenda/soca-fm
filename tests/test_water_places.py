"""D-197: approximate places for the supply areas of drinking water (``soca_fm.infra.water_places``). Names are made up."""

from __future__ import annotations

import datetime as dt
import json

import pandas as pd
import pytest

from soca_fm import registry
from soca_fm.auth import Access
from soca_fm.infra import water_places as w
from soca_fm.ingest import drinking_water as dw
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
        ("Lipa", None, None),  # perhaps large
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


def _twin(db, raw):
    """Two municipalities, three settlements, six areas with samples, one of them old, one large. The areas and series
    are made by the connector and the registry, not by hand: where the number of users stands is part of the test."""
    # the days as the loader writes them: midnight in Slovenia
    samples = {
        ("1", "ecoli"): [("2023-05-01", 9, 0), ("2024-01-01", 0, 0), ("2025-02-01", 3, 0), ("2026-03-01", 4, 9)],
        # below a detection limit above the limit: says nothing
        ("1", "lead"): [("2026-03-01", 12, 9), ("2026-03-02", 12, 0)],
        ("2", "ecoli"): [("2026-03-01", 0, 0)],
        ("2", "turbidity"): [("2022-03-01", 0.2, 0), ("2022-05-01", 0.1, 9)],
        ("3", "ecoli"): [("2026-03-01", 0, 0)],
        ("4", "ecoli"): [("2026-03-01", 0, 0)],
        ("5", "ecoli"): [("2024-12-31", 0, 0)],
        ("6", "ecoli"): [("2026-03-01", 0, 0)],
    }
    areas = {"1": ("Izvir pod goro", 140), "2": ("ZGORNJA VAS", 90), "3": ("Neznano", 90), "4": ("Lipa", 90), "5": ("Lipa", 90), "6": ("LIPA", 2453)}  # fmt: skip
    keys = {k: f"drinking_water:{k[0]}:{k[1]}" for k in samples}
    df = pd.DataFrame([(a, n, u, "2026-03-01") for a, (n, u) in areas.items()], columns=["area", "area_name", "users", "day"])  # fmt: skip
    folder = raw / "drinking_water"
    folder.mkdir(parents=True)
    lines = [json.dumps({"source": "drinking_water", **m.record()}) for m in dw._meta(df, set(keys.values()))]
    (folder / "series.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
    registry.sync(raw, conn=db)

    def entity(kind, name, x, parent=None):
        return db.execute(
            """INSERT INTO entity (type, name, geom, parent_id)
               VALUES (%s, %s, ST_Multi(ST_MakeEnvelope(%s, 46, %s::float8 + 0.1, 46.1, 4326)), %s) RETURNING entity_id""",
            [kind, name, x, x, parent],
        ).fetchone()[0]

    big, dol = entity("municipality", "Veliko Mesto", 14.0), entity("municipality", "Dolina", 15.0)
    entity("settlement", "Veliko Mesto", 14.0, big)
    entity("settlement", "Zgornja Vas", 14.2, big)
    entity("settlement", "Lipa", 15.2, dol)
    series = {k: (i, e, s) for k, i, e, s in db.execute("SELECT key, series_id, entity_id, source_id FROM series")}
    for k, values in samples.items():
        sid = series[keys[k]][0]
        stamps = [dt.datetime.fromisoformat(d + "T00:00+01:00") for d, _, _ in values]
        for ts, (_, value, flag) in zip(stamps, values, strict=True):
            db.execute("INSERT INTO obs (series_id, ts, value, flag) VALUES (%s, %s, %s, %s)", [sid, ts, value, flag])
        db.execute("UPDATE series SET last_ts = %s WHERE series_id = %s", [max(stamps), sid])
    return {k[0]: series[key][1] for k, key in keys.items()}, series[keys["1", "ecoli"]][2]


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
    return (db, *_twin(db, tmp_path / "raw"))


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
    want = {"source": 0, "middle": 1, "municipality": 0, "name": 2, "none": 3}
    assert w.run(db) == want
    assert w.run(db) == want  # a second run changes nothing
    assert w.check(db) == {"middle": 1, "name (by name)": 2}
    got = {r["code"]: r for r in _areas(db, Access.system())}
    assert set(got) == {"1", "2", "3", "4", "6"}  # 5 has no sample since 2025
    one = got["1"]
    assert (one["how"], one["by_source"], one["place"], one["municipality"]) == ("middle", True, None, None)
    assert (one["lon"], one["lat"], one["source_url"]) == (14.65, 46.05, "https://example.org/a")
    assert one["last_sample"] == dt.date(2026, 3, 2) and one["users"] == 140
    assert one["counts"] == [
        # the first of January counts; "<4" is above; with the old flag it is not known that it is "fewer than"
        {"quantity": "water_ecoli", "days": 3, "above": 2, "last": {"day": "2026-03-01", "value": 4, "unit": "{CFU}/(100.mL)", "flag": "not_exact"}},
        {"quantity": "water_lead", "days": 2, "above": 1, "last": {"day": "2026-03-02", "value": 12, "unit": "ug/L", "flag": None}},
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
        "last": {"day": "2022-05-01", "value": 0.1, "unit": "{NTU}", "flag": "below_detection"},
    }  # fmt: skip
    assert (one["level"], two["level"], got["4"]["level"]) == ("settlement", "settlement", None)
    # large and called after a village: no place. The rule needs the number of users as the registry keeps it.
    assert got["6"]["users"] == 2453 and got["6"]["how"] is None
    # nothing clear was found by hand: no place, though a settlement has that name
    assert got["4"]["how"] is None and got["4"]["lat"] is None and got["3"]["how"] is None
    assert db.execute(
        "SELECT count(*) FROM entity WHERE entity_id = ANY(%s) AND geom IS NOT NULL", [list(ids.values())]
    ).fetchone() == (0,)


def test_the_new_flags_change_the_words_and_nothing_else(placed):
    """The old flag 9 and the new ones stand beside each other for some days (D-199)."""
    db, _, _ = placed
    w.run(db)

    def told():
        """The answer without its words, and the words by quantity."""
        got, words = _areas(db, Access.system()), {}
        for area in got:
            for c in area["counts"]:
                if word := c["last"].pop("flag"):
                    words[c["quantity"]] = word
        return got, words

    before, words = told()
    assert words == {"water_ecoli": "not_exact", "turbidity": "below_detection"}
    bacteria = "series_id IN (SELECT series_id FROM series JOIN quantity USING (quantity_id) WHERE code = 'water_ecoli')"
    for step, ecoli in (
        (f"UPDATE obs SET flag = 7 WHERE flag = 9 AND {bacteria}", "fewer_than"),
        ("UPDATE obs SET flag = 6 WHERE flag = 9", "fewer_than"),
        ("UPDATE obs SET flag = 8 WHERE flag = 7", "above_range"),
    ):
        assert db.execute(step).rowcount > 0
        assert told() == (before, {"water_ecoli": ecoli, "turbidity": "below_detection"})


def test_nothing_without_the_grant(placed):
    db, _, source = placed
    w.run(db)
    assert _areas(db, Access.anonymous()) == []
    assert _areas(db, Access(user_id=1, role="viewer", via="session", restricted_sources=frozenset({source + 1}))) == []
    granted = Access(user_id=1, role="viewer", via="session", restricted_sources=frozenset({source}))
    assert len(_areas(db, granted)) == 5


def test_a_settlement_that_the_register_does_not_know_stops_the_import(placed, monkeypatch):
    db, _, _ = placed
    w.run(db)
    monkeypatch.setattr(w, "table", lambda: {"2": {"how": "source", "municipality": "Dolina", "settlement": "Nikjer", "source_url": "https://example.org", "checked": "2026-12-23"}})  # fmt: skip
    with pytest.raises(KeyError):
        w.run(db)
    assert w.check(db) == {"middle": 1, "name (by name)": 2}  # as it was


def test_without_any_number_of_users_the_import_stops(placed):
    db, _, _ = placed
    w.run(db)
    db.execute("UPDATE series SET meta = meta #- '{raw,users}'")
    with pytest.raises(ValueError, match="number of users"):
        w.run(db)
    assert w.check(db) == {"middle": 1, "name (by name)": 2}  # as it was
