"""Who to credit, with the dates and years of the files we hold, and never a placeholder."""

from __future__ import annotations

import json
import re
from pathlib import Path

from soca_fm.registry import credits, licences, sources

ROOT = Path(__file__).resolve().parents[1]
# <…>, {…}, [year] and the like, our own files and code, dates left open
PLACEHOLDER = re.compile(
    r"<[^>]*>|\{[^}]*\}|\[[^\]]*\]|YYYY|series\.jsonl|PROVENANCE|provenance records|\(see \w+\)|, ,|,\s*[;.]|,\s*$| $"
)


def put(folder, *names):
    for n in names:
        (folder / n).parent.mkdir(parents=True, exist_ok=True)
        (folder / n).write_bytes(b"")


def wordings(raw):
    for name, module in sources.modules().items():
        prov = credits.filled(module.PROVENANCE, raw / name if raw else None)
        yield from ((name, k, prov[k]) for k in ("attribution", "credit") if prov.get(k))


def test_no_placeholder_reaches_a_page_when_nothing_is_known(tmp_path):
    for raw in (None, tmp_path):
        found = list(wordings(raw))
        assert len(found) > 50
        assert [w for w in found if PLACEHOLDER.search(w[2])] == []


def test_no_placeholder_reaches_a_page_when_there_are_files(tmp_path):
    for name in sources.modules():
        put(tmp_path / name, "s1_2020.parquet", "x.parquet")
        for layer in ("areas", "landslide", "x"):
            put(tmp_path / name, f"files/{layer}_20261214.zip")
    found = list(wordings(tmp_path))
    assert [w for w in found if PLACEHOLDER.search(w[2])] == []
    templates = {n for n, m in sources.modules().items() if "<" in m.PROVENANCE["attribution"]}
    assert len(templates) >= 13
    empty = {(n, k): t for n, k, t in wordings(None)}
    assert {
        n for n, k, t in found if k == "attribution" and t != empty[n, k]
    } == templates  # every gap is one we can fill


def test_what_people_read_has_no_placeholder():
    for r in licences.register():
        assert not PLACEHOLDER.search(r["attribution"] or ""), r["name"]
    for lang in ("en", "sl"):  # "{{n}}" is i18next's own, "<1>" a part of a sentence
        text = (ROOT / "web/src/i18n/locales" / f"{lang}.json").read_text(encoding="utf-8")
        assert not re.search(
            r"<(?:date|code|version|year)\b|\[(?:year|date|leto|datum)\]|YYYY", json.dumps(json.loads(text))
        )


def test_the_date_is_that_of_the_newest_file_of_each_layer(tmp_path):
    put(
        tmp_path,
        "files/areas_20260101.zip",
        "files/areas_20261214.zip",
        "files/lines_20201112.zip",
        "files/slides_19990101.zip",
    )
    assert credits.fill("A[, <date:areas>]", tmp_path) == "A, 2026-12-14"
    assert credits.fill("A[, <date:areas,lines>]", tmp_path) == "A, 2020-11-12 – 2026-12-14"
    put(tmp_path, "files/areas_20270102.zip", "files/areas_20280102.zip.part")  # the last is still being written
    assert credits.fill("A[, <date:areas>]; b", tmp_path) == "A, 2027-01-02; b"
    assert credits.fill("A[, <date:none>]; b", tmp_path) == "A; b"


def test_years_tables_and_the_day_of_fetching(tmp_path):
    put(
        tmp_path,
        "s2_ndvi_SI041_2017.parquet",
        "s5p_no2_20180101_20181231.parquet",
        "mod_2000.parquet",
        "files/a.geojson.gz",
    )
    assert credits.fill("data[ <years:s2,s5p>] x", tmp_path) == "data 2017 – 2018 x"
    assert credits.fill("data[ <years:s9>] x", tmp_path) == "data x"
    assert credits.fill("T[ <tables:mod,s2>]", tmp_path) == "T mod_2000, s2_ndvi_SI041_2017"
    assert re.fullmatch(r"A, \d{4}-\d\d-\d\d", credits.fill("A[, <fetched>]", tmp_path))


def test_a_new_file_changes_the_credit_at_the_next_sync(db, tmp_path):
    mods = {"drsv_hidro": sources.modules()["drsv_hidro"]}
    put(tmp_path / "drsv_hidro", "files/areas_20261214.zip", "files/landslide_20260413.zip")

    def held():
        return db.execute("SELECT attribution, meta->'provenance'->>'credit', meta::text FROM source").fetchone()

    sources.sync(db, mods, tmp_path)
    whole, short, meta = held()
    assert "Hidrografija, 2026-12-14; landslide map" in whole and whole.endswith("za vode, 2026-04-13")
    assert short == "Direkcija Republike Slovenije za vode, Hidrografija, 2026-12-14" and "<date" not in meta
    assert sources.sync(db, mods, tmp_path) == 0
    put(tmp_path / "drsv_hidro", "files/areas_20270301.zip")
    assert sources.sync(db, mods, tmp_path) == 1 and held()[1].endswith("2027-03-01")


def test_beside_the_data_only_what_belongs_to_them_is_credited(db):
    from types import SimpleNamespace

    from soca_fm.api import deps

    names = ("drsv_hidro", "gurs_kn")
    sources.sync(db, {n: sources.modules()[n] for n in names})
    ids = [i for (i,) in db.execute("SELECT source_id FROM source").fetchall()]
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(credits=None)))
    twin = SimpleNamespace(conn=db)
    lake, cadastre = (c["attribution"] for c in deps.credits(request, twin, ids))
    assert lake == "Direkcija Republike Slovenije za vode, Hidrografija" and "Real estate cadastre" in cadastre
    slides, same = (c["attribution"] for c in deps.credits(request, twin, ids, whole=True))
    assert "Geološki zavod Slovenije" in slides and same == cadastre
