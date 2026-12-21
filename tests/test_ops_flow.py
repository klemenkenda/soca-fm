"""The data flow of the operators' page: the counts become a diagram in which nothing is lost."""

from soca_fm.api import flow

SOURCES = [
    {"source": n, "domain": d}
    for n, d in (("arso_meteo", "meteo"), ("arso", "meteo"), ("eles", "energy"), ("new", "energy"))
]
SERIES = [
    {
        "source": "arso_meteo",
        "backend": "db",
        "kind": "measured",
        "access_class": "public",
        "series": 10,
        "records": 600,
    },
    {"source": "arso_meteo", "backend": "lake", "kind": "model", "access_class": "public", "series": 2, "records": 300},
    {"source": "eles", "backend": "db", "kind": "measured", "access_class": "restricted", "series": 3, "records": 100},
    {"source": "eles", "backend": "db", "kind": "metadata", "access_class": "restricted", "series": 1, "records": 1},
    {"source": "hidden", "backend": "db", "kind": "measured", "access_class": "internal", "series": 1, "records": 999},
]
EVENTS = [{"source": "eles", "access_class": "restricted", "records": 50}]
DOWNLOADS = {
    "a": {"job": "dl_arso_meteo_halfhourly", "plan": {"done": 3, "total": 4, "open": 0}},
    "b": {"job": "dl_arso_meteo_daily", "plan": {"done": 0, "total": 2, "open": 0}},
    "c": {"job": "dl_eles", "plan": {"done": 5, "total": 5, "open": 0}},
    "d": {"job": "dl_new", "plan": {"done": 0, "total": 9, "open": 0}},
    "e": {"job": "nap", "plan": None},
}


def test_a_download_belongs_to_the_longest_source_name_that_begins_it():
    assert flow.plans(DOWNLOADS, [s["source"] for s in SOURCES]) == {
        "arso_meteo": (3, 6),
        "eles": (5, 5),
        "new": (0, 9),
    }


def test_the_step_of_a_source_is_how_far_its_download_is():
    assert flow.step(None) == flow.step((0, 0)) == "live"
    assert flow.step((5, 5)) == "complete" and flow.step((3, 6)) == flow.step((0, 9)) == "downloading"


def test_nothing_is_lost_between_the_columns():
    out = flow.build(SERIES, EVENTS, SOURCES, DOWNLOADS, {"obs_1h": 40, "obs_1d": 4})
    facts, node = out["facts"], {n["id"]: n for n in out["nodes"]}
    assert facts | {"collected": 1051, "db": 701, "lake": 300, "events": 50, "series": 16} == facts
    assert facts | {"parts_done": 8, "parts_planned": 20, "downloading": ["arso_meteo", "new"]} == facts
    assert facts["sources"] == 4 and facts["sources_with_records"] == 2
    assert facts["hourly"] == 40 and facts["daily"] == 4
    assert node["step:downloading"]["records"] == 900 and node["step:complete"]["records"] == 151
    assert node["domain:meteo"]["records"] == 900 and node["domain:energy"]["records"] == 151
    for column in range(5):  # every record is of one field, one step, one store, one kind, seen by one class
        assert sum(n["records"] for n in out["nodes"] if n["column"] == column) == 1051, column
    assert node["kind:other"]["records"] == 1 and "kind:metadata" not in node  # a sliver joins "other"
    assert node["kind:event"]["records"] == 50 and node["access:restricted"]["records"] == 151
    into = {n: sum(x["records"] for x in out["links"] if x["target"] == n) for n in node}
    out_of = {n: sum(x["records"] for x in out["links"] if x["source"] == n) for n in node}
    for n in node:  # what enters a node leaves it, but for the two ends
        if not n.startswith(("domain:", "access:")):
            assert into[n] == out_of[n] == node[n]["records"], n
    assert "hidden" not in [s["source"] for s in out["sources"]]  # a source the caller may not see adds nothing
    first = out["sources"][0]
    assert first | {"source": "arso_meteo", "step": "downloading", "parts_done": 3, "parts_planned": 6} == first
