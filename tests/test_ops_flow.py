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
    {"source": "eles", "backend": "db", "kind": "reading", "access_class": "restricted", "series": 7, "records": 0},
    {"source": "hidden", "backend": "db", "kind": "measured", "access_class": "internal", "series": 1, "records": 999},
]
EVENTS = [{"source": "eles", "access_class": "restricted", "records": 50}]
DOWNLOADS = {
    "arso_meteo --dataset halfhourly": {"job": "dl_arso_meteo_halfhourly", "plan": {"done": 3, "total": 4, "open": 0}},
    "arso_meteo --dataset daily": {"job": "dl_arso_meteo_daily", "plan": {"done": 0, "total": 2, "open": 0}},
    "eles": {"job": "dl_eles", "plan": {"done": 5, "total": 5, "open": 0}},
    "new --all": {"job": "dl_new", "plan": {"done": 0, "total": 9, "open": 0}},
    "nap": {"job": "nap", "plan": None},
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


FILES = [
    {"source": "arso_meteo", "word": "halfhourly", "files": 3, "rows": 900},
    {"source": "arso_meteo", "word": "daily", "files": 10, "rows": 20},
]


def test_what_waits_is_weighed_by_the_files_of_its_own_product():
    downloads = {
        "arso_meteo --dataset halfhourly": {"job": "dl_arso_meteo_halfhourly", "plan": {"done": 3, "total": 5}},
        "arso_meteo --dataset daily": {"job": "dl_arso_meteo_daily", "plan": {"done": 10, "total": 110}},
        "arso_meteo --dataset monthly": {"job": "dl_arso_meteo_monthly", "plan": {"done": 0, "total": 50}},
        "cds --product a": {"job": "dl_cds_a", "plan": {"done": 4, "total": 4}},
        "cds --product b": {"job": "dl_cds_b", "plan": {"done": 0, "total": 2}},
        "new": {"job": "dl_new", "plan": {"done": 0, "total": 9}},
    }
    words = {"arso_meteo": [("halfhourly", 3, 900), ("daily", 10, 20)]}
    guess, unknown = flow.waiting(downloads, {"arso_meteo": 920, "cds": 400, "new": 0}, words)
    # 2 parts of 300 rows; 100 parts of 2 rows; 50 parts of a product not seen yet, at the smallest known (2 rows)
    assert guess["arso_meteo"] == 600 + 200 + 100
    assert guess["cds"] == 200  # a source of the lake: its 400 records came in 4 parts
    assert unknown == ["new"] and "new" not in guess


def test_nothing_is_lost_between_the_columns():
    out = flow.build(SERIES, EVENTS, SOURCES, DOWNLOADS, {"obs_1h": 40, "obs_1d": 4}, FILES)
    facts, node = out["facts"], {n["id"]: n for n in out["nodes"]}
    assert facts | {"collected": 1051, "db": 701, "lake": 300, "events": 50, "series": 16} == facts
    assert facts | {"parts_done": 8, "parts_planned": 20, "downloading": ["arso_meteo", "new"]} == facts
    # halfhourly: 1 part of 300 rows; daily: 2 parts of 2 rows; "new" has nothing to go by
    assert facts["waiting"] == 304 and facts["waiting_unknown"] == ["new --all"]
    assert facts["sources"] == 4 and facts["sources_with_records"] == 2
    assert facts["hourly"] == 40 and facts["daily"] == 4
    assert node["step:downloading"]["records"] == 900 and node["step:complete"]["records"] == 151
    assert node["step:waiting"]["records"] == 304 and node["domain:meteo"]["records"] == 1204
    assert node["domain:energy"]["records"] == 151
    for column in (0, 1):  # what is here and what waits
        assert sum(n["records"] for n in out["nodes"] if n["column"] == column) == 1051 + 304, column
    for column in (2, 3, 4):  # every record that is here is in one store, of one kind, seen by one class
        assert sum(n["records"] for n in out["nodes"] if n["column"] == column) == 1051, column
    assert node["kind:other"]["records"] == 1 and "kind:metadata" not in node  # a sliver joins "other"
    assert node["kind:event"]["records"] == 50 and node["access:restricted"]["records"] == 151
    into = {n: sum(x["records"] for x in out["links"] if x["target"] == n) for n in node}
    out_of = {n: sum(x["records"] for x in out["links"] if x["source"] == n) for n in node}
    for n in node:  # what enters a node leaves it, but for the two ends and what still waits
        if not n.startswith(("domain:", "access:")) and n != "step:waiting":
            assert into[n] == out_of[n] == node[n]["records"], n
    assert [n["id"] for n in out["nodes"] if n["column"] == 1] == ["step:downloading", "step:complete", "step:waiting"]
    assert {x["domain"] for x in out["links"]} == {"meteo", "energy"}  # a band keeps the field of its source
    assert "hidden" not in [s["source"] for s in out["sources"]]  # a source the caller may not see adds nothing
    first = out["sources"][0]
    assert first | {"source": "arso_meteo", "step": "downloading", "parts_done": 3, "parts_planned": 6} == first
    assert first["waiting"] == 304


def test_forecasts_and_registers_are_records_too():
    """A forecast keeps its values apart from ``n_obs``, a register its rows in tables of its own: both count,
    and a source with only a register is downloaded whole, not collected live."""
    sources = SOURCES + [{"source": "gurs", "domain": "static"}, {"source": "ecmwf", "domain": "meteo"}]
    series = SERIES + [
        {
            "source": "ecmwf",
            "backend": "forecast",
            "kind": "forecast",
            "access_class": "public",
            "series": 4,
            "records": 0,
        }
    ]
    forecasts = [{"source": "ecmwf", "kind": "forecast", "access_class": "public", "records": 700}]
    registers = [
        {"source": "gurs", "access_class": "public", "records": 5000},
        {"source": "arso_meteo", "access_class": "public", "records": 20},  # stations of a source with series
    ]
    out = flow.build(series, EVENTS, sources, DOWNLOADS, None, FILES, forecasts, registers)
    by = {s["source"]: s for s in out["sources"]}
    assert by["ecmwf"] | {"db": 700, "step": "live"} == by["ecmwf"]
    assert by["gurs"] | {"registers": 5000, "step": "register"} == by["gurs"]
    assert by["arso_meteo"]["registers"] == 20 and by["arso_meteo"]["step"] == "downloading"
    node = {n["id"]: n for n in out["nodes"]}
    assert node["store:register"]["records"] == 5020 and node["kind:register"]["records"] == 5020
    assert node["step:register"]["records"] == 5000 and node["kind:forecast"]["records"] == 700
    assert out["facts"]["registers"] == 5020 and out["facts"]["collected"] == 1051 + 700 + 5020
    assert out["facts"]["sources_with_records"] == 4
