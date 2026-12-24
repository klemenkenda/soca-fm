"""The helper on objects of the registers (D-209): counted as the person sees them, told only where the type is public."""

import json
import re

import pytest

pytest.importorskip("psycopg")

from test_chat_tools import ADMIN, NOW, Desk, desk, twin  # noqa: E402, F401  (fixture)

from soca_fm.chat import registers, talk, words, worker  # noqa: E402

TYPES = "('power_plant', 'Power plant', 'Elektrarna'), ('small_power_plant', 'Small power plant', 'Mala elektrarna'), ('hospital', 'Hospital', 'Bolnišnica'), ('water_source', 'Water source', 'Vodni vir')"


def add(conn, type_, name, lon, lat, access="public", kind=None, mw=None, ended=None):
    register = {k: v for k, v in (("kind", kind), ("power_mw", mw)) if v is not None}
    return conn.execute(
        "INSERT INTO entity (type, name, geom, access_class, attrs, valid_to) VALUES "
        "(%s, %s, ST_SetSRID(ST_MakePoint(%s, %s), 4326), %s, %s, %s) RETURNING entity_id",
        [type_, name, lon, lat, access, json.dumps({"register": register} if register else {}), ended],
    ).fetchone()[0]


@pytest.fixture
def held(twin):  # noqa: F811
    """Municipality 7 is 14.25 to 14.65 E, 46.10 to 46.35 N."""
    twin.execute(
        f"INSERT INTO entity_type (code, name_en, name_sl, geom_kind, critical) SELECT v.*, 'point', false FROM (VALUES {TYPES}) v "
        "ON CONFLICT DO NOTHING"
    )
    add(twin, "power_plant", "HE One", 14.3, 46.2, kind="hydro", mw=30)
    add(twin, "small_power_plant", "HE Two", 14.4, 46.2, kind="hydro", mw=0.5)
    add(twin, "small_power_plant", "SE Three", 15.4, 46.2, kind="solar")
    add(twin, "small_power_plant", "HE Gone", 14.4, 46.2, kind="hydro", mw=9, ended="2025-01-01")
    add(twin, "hospital", "Hospital A", 14.5, 46.2)
    add(twin, "hospital", "Hospital B", 15.5, 46.2)
    add(twin, "water_source", "Spring open", 15.5, 46.2)
    return twin


def test_power_plants_with_their_power(held):
    d = desk(held)
    got = d.run("objects", {"type": "power plants"})
    v = got["results"][0]["values"]
    assert (
        (v["n"], v["with_known_power"]) == (3, 2) and v["power"].startswith("30.5") and v["most_powerful"] == "HE One"
    )
    assert got["by_kind"] == {"hydro": 2, "solar": 1} and "HE Gone" not in json.dumps([got, d.blocks])
    assert words.fill("{r1.n} plants, HE One has 30 MW, 2 are hydro.", d.results, "?", d.names, "en", d.days, d.counts)
    got = desk(held, lang="sl").run("objects", {"type": "elektrarne", "plant": "hydro", "within": 7})
    assert got["results"][0]["values"]["n"] == 2 and [o["name"] for o in got["objects"]] == ["HE One", "HE Two"]


def test_the_nearest_and_within_a_municipality(held):
    got = desk(held).run("objects", {"type": "bolnišnice", "near": 3, "km": 100})
    assert got["results"][0]["values"]["nearest"] == "Hospital A" and got["objects"][0]["km"] < got["objects"][1]["km"]
    assert desk(held).run("objects", {"type": "hospital", "within": 7})["results"][0]["values"]["n"] == 1
    for wrong in (
        {"type": "castle"},
        {"type": "hospital", "near": 3, "within": 7},
        {"type": "hospital", "near": 99999},
    ):
        assert "error" in desk(held).run("objects", wrong)


def test_of_a_type_with_closed_ones_nothing_is_told_wherever_they_are(held):
    asked = [
        {"type": "water source"},
        {"type": "water source", "near": 3, "km": 5},
        {"type": "water source", "within": 7},
    ]
    before = [desk(held).run("objects", a) for a in asked]
    first = add(held, "water_source", "SECRET spring", 16.0, 45.5, "internal")
    told = [json.dumps(Desk(held, ADMIN, "en", now=NOW).run("objects", a)) for a in asked]
    held.execute("UPDATE entity SET geom = ST_SetSRID(ST_MakePoint(14.3, 46.15), 4326) WHERE entity_id = %s", [first])
    assert told == [json.dumps(Desk(held, ADMIN, "en", now=NOW).run("objects", a)) for a in asked]
    assert "SECRET" not in "".join(told) and all('"values"' not in t for t in told)
    d = Desk(held, ADMIN, "en", now=NOW)
    d.run("objects", asked[2])
    assert d.results["r1"].values["n"].x == 1 and "SECRET spring" in json.dumps(d.blocks)  # the page has it
    # who has no right gets the same as before there was one
    assert [desk(held).run("objects", a) for a in asked] == before


def final(text, outcome="answer", links=(), lang="en"):
    return talk.Final(outcome=outcome, why=None, lang=lang, text=text, links=list(links), suggestions=[])


def test_nothing_open_is_not_told_as_none_there(held):
    """The same words whether there are only closed ones or none at all, and never that there are none."""
    held.execute("UPDATE entity SET access_class = 'restricted' WHERE type = 'hospital'")
    said = []
    for asked in ({"type": "hospital"}, {"type": "hospital", "near": 3, "km": 100}, {"type": "hospital", "within": 7}):
        closed = desk(held)
        got = closed.run("objects", asked)
        assert set(got) == {"nothing"} and "that it may show you" in got["nothing"] and not closed.results
        with held.transaction(force_rollback=True):
            held.execute("DELETE FROM entity WHERE type = 'hospital'")
            assert desk(held).run("objects", asked) == got
        page = worker.finish(closed, final("This site has no hospital that it may show you.", "nothing"), "?", [])
        said.append(page["text"])
    assert set(said) == {f"This site has no hospital that it may show you.\n{registers.OTHERS[0]}"}


def test_a_count_and_the_nearest_are_of_those_open_to_the_person(held):
    before = desk(held)
    got = before.run("objects", {"type": "hospital", "near": 3, "km": 100})
    assert "the nearest of those that this site may show you" in got["how_to_say_it"][0]
    add(held, "hospital", "SECRET nearer", 14.45, 46.2, "restricted")
    d = desk(held)
    assert d.run("objects", {"type": "hospital", "near": 3, "km": 100}) == got  # nothing tells of the closed one
    for text, more in (
        ("The nearest is {r1.nearest}.", f"\n{registers.ONLY_OPEN[0]}"),
        ("The nearest of those that this site may show you is {r1.nearest}.", ""),
    ):
        assert worker.finish(d, final(text), "?", [])["text"] == text.replace("{r1.nearest}", "Hospital A") + more
    assert "nearest of those that this site may show you" in words.own(d.results, "en")


def test_no_sentence_can_be_read_as_a_hospital_that_is_shut(held):
    """ "Not open to you" is what a door says: our words are of what the site may show."""
    held.execute("UPDATE entity SET access_class = 'restricted' WHERE type = 'hospital'")
    for lang, i in (("en", 0), ("sl", 1)):
        ours = [registers.OTHERS[i], registers.ONLY_OPEN[i], worker.SAY["none_open"][lang]]
        ours += [
            words._CALLED[lang]["nearest"],
            worker.finish(desk(held, lang=lang), final("{r9.n}", lang=lang), "?", [])["text"],
        ]
        d = desk(held, lang=lang)
        d.run("objects", {"type": "hospital", "near": 3, "km": 100})
        ours.append(worker.finish(d, final("{r9.n}", "nothing", lang=lang), "?", [])["text"])  # the words are ours
        assert not re.search(r"open|closed|shut|odprt|zaprt", " ".join(ours), re.IGNORECASE)
    got = desk(held).run("objects", {"type": "hospital"})["nothing"]
    assert "Never call an object itself open" in got.replace("never", "Never") and "no advice on where to go" in got
    for text in (
        "Of those that this site may show you there are 2.",
        "Od tistih, ki vam jih ta stran sme pokazati, sta 2.",
        "Med objekti, ki vam jih smemo pokazati, sta 2.",
    ):
        assert words.OF_THOSE.search(text), text
    for text in (
        "This site has no hospital near X that it may show you.",
        "Na tej strani ni bolnišnice v bližini X, ki bi vam jo smeli pokazati.",
    ):
        assert not words.hints_at_closed(text), text


def test_for_how_many_plants_the_power_is_known(held):
    d = desk(held)
    d.run("objects", {"type": "power plants"})
    text = "Of those that this site may show you {r1.n} are plants, the most powerful {r1.most_powerful}."
    assert worker.finish(d, final(text), "?", [])["text"].endswith("\nThe power is known for 2 of 3.")
    text += " The power is known for {r1.with_known_power}."
    assert worker.finish(d, final(text), "?", [])["text"].endswith("The power is known for 2.")


def test_what_is_only_for_admins_is_told_to_nobody(held):
    """Neither an object of such a source, nor the word for a type that has no others."""
    held.execute(
        "INSERT INTO entity_type (code, name_en, name_sl, geom_kind, critical) VALUES ('odd_thing', 'Odd thing', 'Čudo', 'point', false)"
    )
    for type_, attrs in (
        ("hospital", {"origin": "celje_cuts:1"}),
        ("hospital", {"register": {"source": "celje_cuts"}}),
        ("odd_thing", {"origin": "celje_cuts:2"}),
    ):
        n = add(held, type_, "SECRET", 14.3, 46.2)
        held.execute("UPDATE entity SET attrs = %s WHERE entity_id = %s", [json.dumps(attrs), n])
    for who in (ADMIN, None):
        d = Desk(held, who, "en", now=NOW) if who else desk(held)
        d.run("objects", {"type": "hospital"})
        assert d.results["r1"].values["n"].x == 2 and "SECRET" not in json.dumps(d.blocks)
        assert "odd_thing" not in d.run("objects", {"type": "castle"})["error"]
        assert "error" in d.run("objects", {"type": "odd thing"})


def test_a_name_that_may_be_the_owners_is_not_told(held):
    town = 7
    for name, kind, named in (
        ("SE Person", "solar", True),
        ("HE Log", "hydro", True),
        ("Elektrarna 5", "biogas", False),
    ):
        n = add(held, "small_power_plant", name, 14.35, 46.2)
        attrs = {"origin": f"osm:{n}", "register": {"source": "osm", "kind": kind, "named": named}}
        held.execute("UPDATE entity SET attrs = %s, parent_id = %s WHERE entity_id = %s", [json.dumps(attrs), town, n])
    d = desk(held, lang="sl")
    got = d.run("objects", {"type": "elektrarne", "within": town})
    said = json.dumps([got, d.blocks, d.links, d.names], ensure_ascii=False)
    assert "Person" not in said and "Sončna elektrarna, Velika Občina" in said
    # a search for the name finds just as much as one for a name that is nowhere
    assert desk(held).run("find", {"text": "Person"}) == desk(held).run("find", {"text": "Nobody"})
    assert "HE Log" in said and "Elektrarna 5" in said and got["results"][0]["values"]["n"] == 5


def test_buildings_only_in_sum(held):
    held.execute("DELETE FROM exposure_static")
    held.execute(
        "INSERT INTO exposure_static (hazard, scenario, level, municipality_id, subject, category, n, n_all, people, people_all, "
        "area_m2, area_all_m2) VALUES ('flood', 'Q100', 1, 7, 'building', 'residential', 5, 120, 9, 300, 500, 9000), "
        "('flood', 'Q100', 1, 7, 'building', 'other', 1, 30, 0, 0, 50, 1000)"
    )
    got = desk(held).run("objects", {"type": "stavbe", "within": 7})
    assert got["results"][0]["values"]["n"] == 150 and got["by_use"] == {"residential": 120, "other": 30}
    assert "flood" not in json.dumps(got)
    d = desk(held, lang="sl")
    d.run("objects", {"type": "stavbe", "within": 7})
    assert d.blocks[0]["rows"][0] == ["Stanovanjske stavbe", 120]
    assert "error" in desk(held).run("objects", {"type": "buildings", "near": 3})
    assert "error" in desk(held).run("objects", {"type": "buildings", "within": 3})
