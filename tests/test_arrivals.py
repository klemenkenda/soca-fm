"""When a source came, and what is made with it (D-174)."""

import datetime as dt
import os

import pytest

from test_api import app, twin  # noqa: F401
from test_api_dashboards import V1, people  # noqa: F401


def test_the_first_file_is_ours(tmp_path):
    from soca_fm.registry import added

    def file(name, at):
        path = tmp_path / name
        path.parent.mkdir(exist_ok=True)
        path.write_text("x")
        os.utime(path, (at.timestamp(), at.timestamp()))

    now = dt.datetime(2026, 12, 23, tzinfo=dt.UTC)
    assert added.first_file(tmp_path / "none", now) is None
    first = dt.datetime(2026, 12, 19, 13, 24, tzinfo=dt.UTC)
    file("files/b.zip", first)
    file("later.parquet", dt.datetime(2026, 12, 21, tzinfo=dt.UTC))
    file("files/of_the_publisher.xls", dt.datetime(2019, 5, 1, tzinfo=dt.UTC))  # the time an archive gave it
    file("wrong_clock.json", dt.datetime(2031, 1, 1, tzinfo=dt.UTC))
    assert added.first_file(tmp_path, now) == first


def test_the_first_time_is_kept(twin, tmp_path):  # noqa: F811
    from soca_fm.registry import added, sources

    with twin.connect() as conn:
        conn.execute("UPDATE ingest_file SET mtime = '2026-12-20 10:00+00' WHERE source_id = 1")
        assert added.sync(conn, tmp_path) == 1
        conn.execute("UPDATE ingest_file SET mtime = '2026-12-22 10:00+00'")
        assert added.sync(conn, tmp_path) == 0
        # a sync of the registry writes the row anew and leaves the time
        name = conn.execute("SELECT name FROM source WHERE source_id = 1").fetchone()[0]
        module = type("M", (), {"DESCRIPTION": "another title", "PROVENANCE": {}, "DOMAIN": "meteo"})
        assert sources.sync(conn, {name: module}) == 1
        title, at = conn.execute("SELECT title, meta->>'added' FROM source WHERE source_id = 1").fetchone()
    assert (title, at) == ("another title", "2026-12-20T10:00:00+00:00")


def test_every_source_has_its_words_in_both_languages():
    from soca_fm.api import uses
    from soca_fm.registry import sources

    words = uses.words()
    assert set(sources.modules()) <= set(words), "add a line to registry/plain.csv"
    for row in words.values():
        assert all(row.values()), row["source"]
        assert "—" not in "".join(row.values())


def test_every_widget_says_what_it_asks():
    from typing import get_args

    from soca_fm.api import uses
    from soca_fm.api.models import dashboards

    kinds = {get_args(m.model_fields["type"].annotation)[0] for m in get_args(get_args(dashboards.AnyWidget)[0])}
    assert kinds == set(uses._ASKS)


def test_a_run_names_its_input():
    from soca_fm.api import uses

    run = {"covariates": {"source": "ecmwf_opendata"}, "runoff": [{"source": "x"}], "n": {"sources": 3}}
    assert sorted(uses._sources_in(run)) == ["ecmwf_opendata", "x"]
    assert list(uses._sources_in(None)) == []


@pytest.fixture
def used(twin, monkeypatch):  # noqa: F811
    """A public and an internal source, each with a series on a public and on a restricted dashboard, and forecast."""
    from psycopg.types.json import Jsonb

    from soca_fm.forecast import serve

    with twin.connect() as conn:
        rows = conn.execute(
            "SELECT DISTINCT ON (so.access_class) so.name, s.series_id FROM series s JOIN source so USING (source_id) "
            "WHERE s.access_class = so.access_class ORDER BY so.access_class DESC, 2"
        ).fetchall()
        (opened, a), (closed, b) = rows
        conn.execute("UPDATE source SET publisher = coalesce(publisher, 'P')")
        conn.execute(
            "UPDATE source SET meta = coalesce(meta, '{}') || '{\"added\": \"2026-12-22T19:01:28+00:00\"}' WHERE name = %s",
            [opened],
        )
        for slug, access in (("for-all", "public"), ("secret-board", "restricted")):
            spec = {
                "filters": {},
                "widgets": {"w1": {"type": "stat", "series": a}, "w2": {"type": "stat", "series": b}},
            }
            conn.execute(
                "INSERT INTO dashboard (slug, title_en, title_sl, access_class, spec) VALUES (%s, %s, %s, %s, %s)",
                [slug, slug, f"sl {slug}", access, Jsonb(spec)],
            )
        conn.commit()
    monkeypatch.setattr(
        serve,
        "groups",
        lambda conn, access, now: [{"id": "rivers", "title": "Rivers", "model": "m", "series": [a, b]}],
    )
    return opened, closed


def test_arrivals_show_only_what_the_reader_may_see(people, used):  # noqa: F811
    opened, closed = used
    anybody = people["nobody"].get(f"{V1}/arrivals")
    assert anybody.status_code == 200
    items = {i["name"]: i for i in anybody.json()["items"]}
    assert closed not in items and "secret-board" not in anybody.text
    assert {i["access_class"] for i in items.values()} == {"public"}
    mine = items[opened]
    assert mine["added_at"].startswith("2026-12-22T19:01:28")
    assert mine["dashboards"] == [{"slug": "for-all", "title": mine["dashboards"][0]["title"]}]
    assert [(f["group"], f["role"]) for f in mine["forecasts"]] == [("rivers", "target")]

    admin = people["admin"].get(f"{V1}/arrivals?lang=sl").json()["items"]
    of = {i["name"]: i for i in admin}
    assert [d["title"] for d in of[closed]["dashboards"]] == ["sl for-all", "sl secret-board"]
    assert admin[0]["name"] == opened, "the newest first, those without a time last"
    assert all(i["added_at"] is None for i in admin[-1:])


def test_each_reader_gets_the_arrivals_in_their_own_language(people, used):  # noqa: F811
    """A browser says its language in a header, not in the address: the kept answer of one is not for the other."""

    def titles(lang):
        items = people["admin"].get(f"{V1}/arrivals", headers={"Accept-Language": lang}).json()["items"]
        return next([d["title"] for d in i["dashboards"]] for i in items if i["name"] == used[1])

    assert titles("sl") == ["sl for-all", "sl secret-board"]
    assert titles("en") != titles("sl") and not any(t.startswith("sl ") for t in titles("en"))


def test_a_source_whose_past_values_stand_in_is_named_so(people, used, monkeypatch):  # noqa: F811
    from types import SimpleNamespace

    from soca_fm.forecast import serve, targets

    opened, closed = used
    only = serve.groups(None, None, None)[0]  # type: ignore[arg-type]
    monkeypatch.setattr(serve, "groups", lambda conn, access, now: [{**only, "series": only["series"][:1]}])
    monkeypatch.setattr(targets, "load", lambda: SimpleNamespace(groups={"rivers": SimpleNamespace(history=[closed])}))
    admin = {i["name"]: i for i in people["admin"].get(f"{V1}/arrivals").json()["items"]}
    assert [f["role"] for f in admin[opened]["forecasts"]] == ["target"]
    assert [f["role"] for f in admin[closed]["forecasts"]] == ["history"]
    assert closed not in people["nobody"].get(f"{V1}/arrivals").text


def test_the_register_of_addresses_is_counted_once_per_file(twin, tmp_path):  # noqa: F811
    import zipfile

    from soca_fm.registry import added

    folder = tmp_path / "gurs_rn" / "files"
    folder.mkdir(parents=True)

    def write(name, rows):
        with zipfile.ZipFile(folder / name, "w") as z:
            z.writestr("a.csv", "\ufeffEID_HISNA_STEVILKA,STANOVANJE\n" + rows)

    def kept(conn):
        return conn.execute("SELECT meta->'in_file' FROM source WHERE name = 'gurs_rn'").fetchone()[0]

    with twin.connect() as conn:
        conn.execute(
            "INSERT INTO source (name, title, domain, access_class) VALUES ('gurs_rn', 'a', 'static', 'public') ON CONFLICT (name) DO NOTHING"
        )
        assert added.count_files(conn, tmp_path) == 0  # no file yet
        write("addresses_20261221.zip", "1,1\n1,2\n2,\n")  # two flats at one address
        assert added.count_files(conn, tmp_path) == 1
        assert kept(conn) == {"file": "addresses_20261221.zip", "n": 2}
        assert added.count_files(conn, tmp_path) == 0
        write("addresses_20270101.zip", "1,\n2,\n3,\n")
        added.sync(conn, tmp_path)
        assert kept(conn)["n"] == 3
