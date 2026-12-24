"""The helper on how the system runs, and on dashboards that are not public (D-209): the model learns nothing of either."""

import json
import time

import pytest

pytest.importorskip("psycopg")

from test_chat_states import BOSS as ADMIN  # noqa: E402
from test_chat_tools import desk, twin  # noqa: E402, F401  (fixture)

from soca_fm.chat import running, talk, tools, worker  # noqa: E402


@pytest.fixture
def machines(monkeypatch):
    now = time.time()
    here = {
        "name": "one", "error": None, "age_s": 5,
        "jobs": {"SECRET_feed": {"state": "running", "health": "ok", "last_ok": now - 60},
                 "SECRET_other": {"state": "idle", "health": "critical"},
                 "dl_celje_cuts": {"state": "running", "health": "critical"}},
        "alerts": [{"key": "job:SECRET_feed", "level": "warning", "title": "SECRET_feed is late", "since": now - 600, "job": "SECRET_feed"},
                   {"key": "job:SECRET_other", "level": "critical", "title": "SECRET_other failed", "since": now - 60, "job": "SECRET_other"},
                   {"key": "x", "level": "critical", "title": "celje_cuts failed", "since": now, "job": "celje_cuts"}],
    }  # fmt: skip
    there = {"name": "two", "error": "SECRET no answer", "age_s": 9000, "jobs": None, "alerts": []}
    downloads = {
        "SECRET --all": {"job": "dl_SECRET", "state": "running"},
        "celje_cuts": {"job": "dl_celje_cuts", "state": "running"},
    }
    monkeypatch.setattr(running.report, "machines", lambda: [here, there])
    monkeypatch.setattr(running.report, "snapshot", lambda: {"downloads": downloads})


def test_operators_get_the_numbers_and_the_model_their_names(twin, machines):  # noqa: F811
    d = desk(twin, ADMIN)
    got = d.run("jobs", {})
    v = {k: x.x for k, x in d.results["r1"].values.items()}
    assert (v["jobs"], v["running"], v["in_trouble"], v["downloads"]) == (2, 1, 1, 1)
    assert (v["problems"], v["critical_problems"], v["machines_not_answering"]) == (2, 1, 1)
    assert v["gravest"] == "SECRET_other failed" and [r[0] for r in d.blocks[0]["rows"]] == [
        "SECRET_other failed",
        "SECRET_feed is late",
    ]
    assert "SECRET" not in json.dumps(got) and "in_trouble" in got["results"][0]["values_not_shown_to_you"]
    assert "what" not in v  # "the list is Jobs and downloads" came of it
    assert "celje" not in json.dumps(d.blocks) + json.dumps(got)  # also not for an admin: the words go through a model


def test_whether_there_is_a_job_of_a_name_is_not_told(twin, machines):  # noqa: F811
    d, other = desk(twin, ADMIN), desk(twin, ADMIN)
    assert d.run("jobs", {"name": "SECRET_feed"}) == other.run("jobs", {"name": "nowhere"})
    assert [r[0] for r in d.blocks[1]["rows"]] == ["SECRET_feed"] and not other.blocks[1]["rows"]


def test_others_learn_nothing_of_the_jobs(twin, machines):  # noqa: F811
    d = desk(twin)
    assert set(d.run("jobs", {})) == {"nothing"} and not d.results and not d.blocks and not d.links


def test_ones_own_dashboards_are_added_by_our_server(twin):  # noqa: F811
    for slug, title, access in (
        ("open-one", "Valley", "public"),
        ("s-one", "SECRET valley", "internal"),
        ("s-two", "celje_cuts valley", "internal"),
    ):
        twin.execute(
            "INSERT INTO dashboard (slug, title_en, spec, access_class) VALUES (%s, %s, '{}', %s)",
            [slug, title, access],
        )

    def asked(d):
        got = d.run("find", {"text": "dashboards"})
        final = talk.Final(
            outcome="answer", why=None, lang="en", text="This is there.", links=["/dashboards/open-one"], suggestions=[]
        )
        return got, worker.finish(d, final, "Which dashboards are there?", [])

    told_admin, page = asked(desk(twin, ADMIN))
    told_other, theirs = asked(desk(twin))
    assert told_admin["dashboards"] == told_other["dashboards"] and "SECRET" not in json.dumps(told_admin)
    (links,) = [b["items"] for b in page["blocks"] if b["type"] == "links"]
    assert [x["path"] for x in links] == ["/dashboards/open-one", "/dashboards/s-one"]
    assert page["why"] == "hidden" and worker.SAY["own_boards"]["en"] in page["text"]  # not told with the next question
    assert "SECRET" not in json.dumps(told_other)

    # more than are shown: said, with the way to all
    for i in range(tools.OWN_BOARDS + 1):
        twin.execute(
            "INSERT INTO dashboard (slug, title_en, spec, access_class) VALUES (%s, 'Valley', '{}', 'internal')",
            [f"t-{i:02}"],
        )
    _, page = asked(desk(twin, ADMIN))
    links = [x["path"] for b in page["blocks"] if b["type"] == "links" for x in b["items"]]
    assert page["text"].endswith("And 2 more, on the page of dashboards.") and links[-1] == "/dashboards"
    assert len([x for x in links if x.startswith(("/dashboards/s-", "/dashboards/t-"))]) == tools.OWN_BOARDS
    assert (
        "SECRET" not in json.dumps(theirs)
        and theirs["why"] is None
        and worker.SAY["own_boards"]["en"] not in theirs["text"]
    )
