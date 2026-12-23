"""Power cuts of the distributors (D-145): what is read and what is not kept, the events, who may see them.

The addresses are invented. The first tests need nothing; those with ``store`` need a database (see conftest).
"""

import gzip
import json

import pytest
import requests

from soca_fm.events import files as event_files
from soca_fm.events import power_cuts as reader
from soca_fm.events import store as event_store
from soca_fm.ingest import common
from soca_fm.ingest import power_cuts as P
from soca_fm.ingest.contract import Options
from soca_fm.registry.sources import ACCESS
from test_events import data, events, put, q, store  # noqa: F401  (fixtures)


def planned(code=11, start="2026-12-23T08:00:00", end="2026-12-23T11:00:00", cancelled=False, feeder="I-03 OM. LIPA 101"):
    return {"id": f"mm-{code}-0", "region": "mm", "area": "Maribor mesto", "substation": "T-100 LIPA", "substationCode": str(code),
            "feeder": feeder, "reason": "Zamenjava drogov", "affectedArea": "LIPOVA ULICA 6 - 20", "startsAt": start,
            "endsAt": end, "cancelled": cancelled}  # fmt: skip


def point(code=11, out=False, start="2026-12-22T20:10:00"):
    return {"id": f"p-{code}", "code": code, "name": "T-100 LIPA", "lat": 46.5, "lng": 15.6, "status": "x", "feeder": "LIPA 101",
            "startedAt": start, "onOutageMap": out, "onPlannedMap": not out}  # fmt: skip


NOTICE = """<div class="izklopiSeznam"><div class="item visible kranj" data-time="2026-12-23" data-search="kranj lipova ulica 31 ">
<div class="value date"><img src="/i/stanje_omrezja_datum.svg"> 23.12.2026</div>
<div class="value time"><img src="/i/stanje_omrezja_cas.svg">08:00 - 11:00</div>
<div class="value location"><img src="/i/stanje_omrezja_kraj.svg">KN Kranj</div>
<div class="value station"><img src="/i/stanje_omrezja_trans.svg">Transformatorska postaja LIPA</div>
<div class="value type"><img src="/i/stanje_omrezja_type.svg">Vzdrževalna dela</div>
<div class="description"><p><strong><u>Vzrok:</u></strong> Revizija</p><p>Obveščamo odjemalce na območju postaje LIPA, da bo ...</p>
<p>KRANJ LIPOVA ULICA 31, 33 A, 35</p><p><small>* Seznam je informativen</small></p></div></div></div>"""


def row(kind="0", street="LIPOVA ULICA", start="23.12.2026 9:00", end="23.12.2026 11:00", town="Tolmin - 5220"):
    return (f"<tr data-kraj='{town}' data-ulica-naziv='{street}' data-ulica-stevilke='31, 33 A' data-start-datetime='{start}' "
            f"data-end-datetime='{end}' data-tip-value='{kind}' data-tip-naziv='x'><td>+</td></tr>")  # fmt: skip


def test_no_house_number_is_kept():
    cuts = P.maribor({"items": [planned()]}, {"points": [point()]}) + P.gorenjska(NOTICE) + P.primorska(row())
    kept = P.packed(cuts).decode()
    for number in ("31", "33 A", "35", "101", "6 - 20"):
        assert number not in kept
    assert "KRANJ LIPOVA ULICA" in kept and "LIPOVA ULICA 6" not in kept
    assert P.without_numbers("ZGORNJE JEZERSKO 28, 28 A") == "ZGORNJE JEZERSKO"


def test_what_each_distributor_says():
    m = P.maribor({"items": [planned(), planned(12, cancelled=True)]}, {"points": [point(), point(13, out=True)]}, {"12": [46.1, 15.1]})
    assert [(c["kind"], c["state"], c["lat"]) for c in m] == [
        ("planned", "announced", 46.5), ("planned", "cancelled", 46.1), ("unplanned", "announced", 46.5)]  # fmt: skip
    (g,) = P.gorenjska(NOTICE)
    assert (g["station"], g["area"], g["start"], g["reason"]) == ("LIPA", "Kranj", "2026-12-23T08:00:00", "Revizija")
    p = P.primorska(row() + row("2") + row("9") + row("1"))
    assert [(c["kind"], c["state"]) for c in p] == [("planned", "announced"), ("unplanned", "announced"), ("planned", "cancelled")]
    assert p[0]["town"] == "Tolmin" and p[0]["start"] == "2026-12-23T09:00:00"


def test_a_page_of_apology_is_not_an_empty_list():
    with pytest.raises(ValueError):
        P.gorenjska("<html>Napaka</html>")
    with pytest.raises(KeyError):
        P.maribor({"error": 1}, {"points": []})


def test_gorenjska_without_a_notice_answers_null(monkeypatch):
    class Answer:
        def __init__(self, text):
            self.text = text

    def read(text):
        monkeypatch.setattr(P, "_ask", lambda *a, **kw: Answer(text))
        return P._gorenjska(None)

    assert read('{"success":1,"msg":null,"data":null}') == []
    assert len(read(json.dumps({"success": 1, "msg": None, "data": NOTICE}))) == 1
    for bad in ('{"success":0,"msg":"Napaka","data":null}', '{"success":1,"msg":null,"data":""}'):
        with pytest.raises(ValueError):
            read(bad)


def test_an_empty_list_of_one_distributor_counts_only_twice_in_a_row(monkeypatch, tmp_path):
    monkeypatch.setattr(common, "RAW_DIR", tmp_path)
    answers = {"gorenjska": [[{"a": 1}], [], [{"a": 1}], [], []], "maribor": [[{"b": 1}]] * 5}
    monkeypatch.setattr(P, "DISTRIBUTORS", {k: (lambda _s, k=k: answers[k].pop(0)) for k in answers})
    stored = []

    def save(content, source, name):
        stored.append((name.split("/")[1].split("_")[0], json.loads(gzip.decompress(content))))
        path = tmp_path / source / "files" / name.replace(".json.gz", f"{len(stored)}.json.gz")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)

    monkeypatch.setattr(P, "save_raw", save)
    did = [bool(P.run("cuts", Options())) for _ in range(5)]
    assert did == [True, False, False, False, True]
    assert stored == [("gorenjska", [{"a": 1}]), ("maribor", [{"b": 1}]), ("gorenjska", [])]


def test_only_a_changed_list_is_stored_and_one_silent_site_stops_no_other(monkeypatch, tmp_path):
    monkeypatch.setattr(common, "RAW_DIR", tmp_path)
    lists = {"maribor": [{"a": 1}], "gorenjska": [{"b": 1}]}

    def silent(_s):
        raise requests.ConnectionError("no answer")

    monkeypatch.setattr(P, "DISTRIBUTORS", {"primorska": silent, **{k: (lambda _s, k=k: lists[k]) for k in lists}})
    files = lambda: sorted(p.name.split("_")[0] for p in tmp_path.rglob("*.json.gz"))  # noqa: E731
    with pytest.raises(RuntimeError, match="primorska"):
        P.run("cuts", Options())
    assert files() == ["gorenjska", "maribor"]
    monkeypatch.setattr(P, "DISTRIBUTORS", {k: (lambda _s, k=k: lists[k]) for k in lists})
    assert P.run("cuts", Options()) == [] and files() == ["gorenjska", "maribor"]


def test_branches_of_one_station_are_one_event_in_utc():
    cuts = P.maribor({"items": [planned(), planned(end="2026-12-23T12:30:00", feeder="I-04")]}, {"points": []})
    (e,) = reader.rows("maribor", cuts)
    assert e["type"] == "power_cut_planned" and e["ext_id"] == "maribor:planned:11:20261223T0700"
    assert (e["t_start"].isoformat(), e["t_end"].isoformat()) == ("2026-12-23T07:00:00+00:00", "2026-12-23T11:30:00+00:00")
    assert e["geom_quality"] == "unknown" and reader.rows("maribor", P.maribor({"items": [planned(cancelled=True)]}, {"points": []})) == []


def test_only_with_a_login():
    assert ACCESS["power_cuts"][0] == "restricted"


# ------------------------------------------------------------------ with a database
def stored(data, who, stamp, cuts):  # noqa: F811
    return put(data, f"raw/power_cuts/files/20261222/{who}_20261222T{stamp}.json.gz", gzip.compress(P.packed(cuts)))


def load(path):
    res = event_files.load_file(path, "power_cuts")
    assert res.status == "loaded", res


def test_a_cut_that_leaves_the_list(store, data):  # noqa: F811
    first = P.maribor({"items": [planned(1), planned(2, "2026-12-22T19:00:00", "2026-12-22T23:00:00")]}, {"points": [point(3, out=True)]})
    load(stored(data, "maribor", "190000", first))
    load(stored(data, "primorska", "190100", P.primorska(row())))
    assert q(store, "SELECT count(*) FROM event WHERE type LIKE 'power_cut%'")[0][0] == 4
    load(stored(data, "maribor", "200000", []))  # all three gone; the other distributor's stays
    left = q(store, "SELECT ext_id, to_char(t_end AT TIME ZONE 'UTC', 'HH24:MI'), attrs->>'ended_early', access_class FROM event ORDER BY ext_id")
    assert [tuple(r) for r in left] == [
        ("maribor:planned:2:20261222T1800", "20:00", "true", "restricted"),
        ("maribor:unplanned:3:20261222T1910", "20:00", "true", "restricted"),
        ("primorska:planned:Tolmin/LIPOVA ULICA:20261223T0800", "10:00", "false", "restricted"),
    ]


def test_a_place_by_name(store, data):  # noqa: F811
    box = lambda x, y: f"ST_Multi(ST_MakeEnvelope({x}, {y}, {x + 0.02}, {y + 0.02}, 4326))"  # noqa: E731
    for name, x, y in (("Tolmin", 13.7, 46.18), ("Volče", 13.72, 46.17), ("Volče", 15.0, 45.6), ("Kranj", 14.35, 46.23)):
        with store.connect() as conn:
            conn.execute(f"INSERT INTO entity (type, name, geom, geom_quality) VALUES ('settlement', '{name}', {box(x, y)}, 'exact')")
    load(stored(data, "primorska", "190000", P.primorska(row(street="VOLČE") + row(street="LIPOVA ULICA"))))
    load(stored(data, "gorenjska", "190000", P.gorenjska(NOTICE)))
    got = q(store, "SELECT attrs->'places'->>0, round(ST_X(geom)::numeric, 2), geom_quality FROM event ORDER BY 1")
    assert [(a, float(b), c) for a, b, c in got] == [
        ("KRANJ LIPOVA ULICA", 14.36, "settlement"), ("LIPOVA ULICA", 13.71, "settlement"), ("VOLČE", 13.73, "settlement")]  # fmt: skip


def test_nobody_without_a_grant_sees_a_cut(store, data):  # noqa: F811
    """No login, or a login without a grant: nothing, neither in the list, nor in the counts and the density."""
    import datetime as dt

    from soca_fm.auth import Access
    from soca_fm.store.queries import events as queries

    load(stored(data, "maribor", "190000", P.maribor({"items": [planned()]}, {"points": [point()]})))
    a, b = dt.datetime(2026, 12, 23, tzinfo=dt.UTC), dt.datetime(2026, 12, 24, tzinfo=dt.UTC)
    with store.connect() as conn:
        (source_id,) = conn.execute("SELECT source_id FROM source WHERE name = 'power_cuts'").fetchone()
        (event_id,) = conn.execute("SELECT event_id FROM event").fetchone()
        kinds = queries.with_children(conn, ["power_cut"])
        everybody, granted = Access(), Access(user_id=1, via="session", restricted_sources=frozenset({source_id}))
        for access, n in ((everybody, 0), (granted, 1)):
            assert len(queries.events(conn, access, types=kinds)) == n
            assert (queries.event(conn, access, event_id) is not None) == bool(n)
            assert ("power_cut" in str(queries.summary(conn, access, start=a, end=b))) == bool(n)
        assert not queries.density(conn, everybody, types=kinds, start=a, end=b)["cells"]


def test_what_goes_on_what_comes_and_what_is_over(store):  # noqa: F811
    """Each event is in one phase; what comes is in the order of its start, the rest the newest first; paging holds."""
    import datetime as dt

    from soca_fm.auth import Access
    from soca_fm.registry import sources
    from soca_fm.store.queries import events as queries

    now = dt.datetime(2026, 12, 23, 9, tzinfo=dt.UTC)
    at = lambda h: None if h is None else now + dt.timedelta(hours=h)  # noqa: E731
    old = {"seen": -300}
    table = [  # name, type, starts, ends (hours from now), attrs, more
        ("cut on", "power_cut_planned", -1, 3, {}, {}),
        ("cut without an end", "power_cut_unplanned", -2, None, {}, {}),
        ("cut nobody lists any more", "power_cut_unplanned", -200, None, {}, old),
        ("roadworks late with their end", "roadworks", -900, -5, {"open": True}, {}),
        ("road event of a feed that ends nothing", "obstacle", -400, None, {"open": True}, old),
        ("road event closed", "closure", -9, -4, {"open": False}, {}),
        ("fire", "intervention_fire", -3, None, {}, {}),
        ("fire of the morning", "intervention_fire", -7, None, {}, {}),
        ("quake", "earthquake", -0.1, None, {}, {}),
        ("warning", "warning_wind", -4, 20, {}, {}),
        ("cut of tomorrow", "power_cut_planned", 24, 28, {}, {}),
        ("cut of next week", "power_cut_planned", 170, 172, {}, {}),
        ("warning of tonight", "warning_snow", 10, 30, {}, {}),
    ]
    with store.connect() as conn:
        event_store.sync_types(conn)
        source_id, cuts_id = sources.ensure(conn, "arso_potresi"), sources.ensure(conn, "power_cuts")
        for name, kind, starts, ends, attrs, more in table:
            cut = kind.startswith("power_cut")
            conn.execute(
                "INSERT INTO event (type, source_id, ext_id, t_start, t_end, geom_quality, attrs, access_class, first_seen, last_seen)"
                " VALUES (%s, %s, %s, %s, %s, 'unknown', %s, %s, %s, %s)",
                [kind, cuts_id if cut else source_id, name, at(starts), at(ends), json.dumps(attrs),
                 "restricted" if cut else "public", now, at(more.get("seen", 0))],
            )  # fmt: skip
        everybody, granted = Access(), Access(user_id=1, via="session", restricted_sources=frozenset({cuts_id}))
        names = lambda who, phase, **kw: [e["ext_id"] for e in queries.events(conn, who, phase=phase, now=now, **kw)]  # noqa: E731
        want = {
            "now": ["cut on", "cut without an end", "fire", "warning", "roadworks late with their end"],
            "coming": ["warning of tonight", "cut of tomorrow", "cut of next week"],
            "over": ["quake", "fire of the morning", "road event closed", "cut nobody lists any more",
                     "road event of a feed that ends nothing"],
        }  # fmt: skip
        assert {p: names(granted, p) for p in want} == want
        assert sorted(sum(want.values(), [])) == sorted(name for name, *_ in table)
        assert {p: names(everybody, p) for p in want} == {p: [n for n in w if "cut" not in n] for p, w in want.items()}
        kinds = queries.with_children(conn, ["power_cut"])
        assert names(granted, "now", types=kinds) == ["cut on", "cut without an end"]
        assert names(granted, "now", types=["earthquake"]) == []
        for phase, all_ in want.items():  # two at a time
            got, before = [], None
            while page := queries.events(conn, granted, phase=phase, now=now, before=before, limit=2):
                got += [e["ext_id"] for e in page]
                before = (page[-1]["t_start"], page[-1]["event_id"])
            assert got == all_
        assert names(granted, None)[0] == "cut of next week"  # without a phase the order is what it was
