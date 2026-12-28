"""Power cuts of Elektro Celje (D-202). All notices are made up, in the form of the company's RSS."""

import gzip
import html
import json
import logging
import re

import pytest
from test_events import data, put, q, store  # noqa: F401  (fixtures)

from soca_fm.events import files as event_files
from soca_fm.ingest import celje_cuts as C
from soca_fm.ingest import common
from soca_fm.ingest.contract import default_options
from soca_fm.ingest.power_cuts import packed

WORK = "zaradi del na distribucijskem omrežju in napravah prekinjena dobava električne energije"


def notice(n=1, area="Podčetrtek z okolico", when="v sredo, 23. decembra 2026, predvidoma med 8:00 in 11:30 uro",
           station="Vas Skrita - izvod om. Skrita 9", unit="Celje", date="Wed, 23 Dec 2026 00:00:00", why=WORK):  # fmt: skip
    text = f"<p>Elektro Celje obvešča odjemalce, da bo <strong>{station}</strong>&nbsp;</p><ul class='dates-list'><li>{when}</li></ul><p>{why}</p>"
    return (
        f"<item><title>9{n}. Nadzorništvo Mestinje - Območje {area}</title>"
        f"<link>https://x:443/si/aktualno/obvestila-o-izklopih/celje/2026/12/4000{n}-9{n}-Nadzornistvo-Mestinje</link>"
        f"<description>{html.escape(text)}</description><pubDate>{date}</pubDate><category>{unit}</category></item>"
    )


def rss(*items):
    return f'<rss version="2.0"><channel><title>Obvestila o izklopih: Elektro Celje</title>{"".join(items)}</channel></rss>'.encode()


def test_what_is_kept_of_a_notice_and_what_is_not():
    cuts = C.notices(rss(notice(), notice(2, area="Izmišljena ulica 7 in 8")))
    assert cuts[0] == {
        "kind": "planned", "state": "announced", "code": "40001", "unit": "Celje", "office": "Mestinje",
        "area": "Podčetrtek z okolico", "start": "2026-12-23T08:00:00", "end": "2026-12-23T11:30:00",
        "reason": "del na distribucijskem omrežju in napravah",
    }  # fmt: skip
    assert cuts[1]["area"] == "Izmišljena ulica"
    assert "Skrita" not in json.dumps(cuts, ensure_ascii=False)  # neither the station nor the house


def test_times_as_people_type_them():
    def spans(**kw):
        return [(c["start"][5:16], c["end"][11:16]) for c in C.notices(rss(notice(**kw)))]

    two = "v sredo, 23. decembra 2026, predvidoma med 06:15 in 07:00 uro ter predvidoma med 15:00 in 16:45 uro"
    assert spans(when=two) == [("12-23T06:15", "07:00"), ("12-23T15:00", "16:45")]
    # the weekday fits the date of the notice, not the day in the text
    assert spans(when="v sredo, 20. decembra 2026, predvidoma med 7:00 in 9:00 uro") == [("12-23T07:00", "09:00")]
    # it fits neither: the day in the text
    wrong = "v petek, 28. decembra 2026, predvidoma med 5:00 in 6:00 uro"
    assert spans(when=wrong, date="Mon, 28 Dec 2026 00:00:00") == [("12-28T05:00", "06:00")]
    days = "v ponedeljek, 28. decembra 2026, med 8:00 in 9:00 uro</li><li>v torek, 29. decembra 2026, med 10:00 in 11:00 uro"
    assert spans(when=days) == [("12-28T08:00", "09:00"), ("12-29T10:00", "11:00")]


def test_a_strange_notice_is_counted_and_a_strange_answer_is_an_error(caplog):
    with caplog.at_level(logging.WARNING):
        assert (
            len(
                C.notices(
                    rss(
                        notice(),
                        notice(2, when="kmalu, pri Izmišljenih"),
                        notice(3, when="31. novembra 2026 med 8:00 in 9:00"),
                    )
                )
            )
            == 1
        )
    assert "2 of 3 notices" in caplog.text and "Izmišljen" not in caplog.text
    assert "(without number 0, title 0, time 2)" in caplog.text
    assert C.notices(rss()) == []
    for bad in (b"<html><p>Napaka", b"<rss><channel><title>Novice</title></channel></rss>", rss(notice(when="kmalu"))):
        with pytest.raises(ValueError, match="celje_cuts"):
            C.notices(bad)
    (off,) = C.notices(rss(notice(why="Izklop je odpovedan")))
    assert off["state"] == "cancelled" and off["reason"] is None


def test_a_title_with_a_long_dash_is_read_the_same(caplog):
    long_dash = notice(2).replace("Mestinje - Območje", "Mestinje \u2013 Območje")
    assert "\u2013" in long_dash
    one, two = C.notices(rss(notice(1), long_dash))
    assert {**one, "code": two["code"]} == two and "another form" not in caplog.text


def test_the_log_counts_the_part_that_is_missing(caplog):
    other_title = notice(2).replace("Nadzorništvo", "Izmišljeno")
    no_number = re.sub(r"<link>.*?</link>", "<link>https://x/izmisljeno</link>", notice(3))
    assert other_title != notice(2) and no_number != notice(3)
    with caplog.at_level(logging.WARNING):
        assert len(C.notices(rss(notice(), other_title, no_number))) == 1
    assert "2 of 3 notices" in caplog.text and "(without number 1, title 1, time 0)" in caplog.text
    assert "zmi" not in caplog.text


def test_one_request_and_a_file_only_when_the_list_changed(monkeypatch, tmp_path):
    asked = []

    class Site:
        content = rss(notice())

        def get(self, url, **kw):
            asked.append(url)
            return self

        def raise_for_status(self):
            pass

    monkeypatch.setattr(common, "RAW_DIR", tmp_path)
    monkeypatch.setattr(C, "calm_session", lambda **kw: Site())
    assert C.run("cuts", default_options(C.SPEC)) == ["cuts"] and C.run("cuts", default_options(C.SPEC)) == []
    assert asked == [C.URL] * 2
    (f,) = tmp_path.rglob("*.json.gz")
    assert common.EVENT_FILES.match(f"raw/{f.relative_to(tmp_path).as_posix()}")
    assert "Skrita" not in gzip.decompress(f.read_bytes()).decode()


def test_an_empty_list_counts_only_when_it_comes_twice_in_a_row(monkeypatch, tmp_path):
    answers = [rss(notice()), rss(), rss(notice()), rss(), rss(), rss(), rss(notice())]

    class Site:
        def get(self, url, **kw):
            self.content = answers.pop(0)
            return self

        def raise_for_status(self):
            pass

    stored = []
    monkeypatch.setattr(common, "RAW_DIR", tmp_path)
    monkeypatch.setattr(C, "calm_session", lambda **kw: Site())
    clock = iter(range(100))

    def save(content, source, name):  # a second between two files, so that their names differ
        path = tmp_path / source / "files" / name.replace("celje_", f"celje_{next(clock):02d}")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        stored.append(json.loads(gzip.decompress(content)))

    monkeypatch.setattr(C, "save_raw", save)
    did = [bool(C.run("cuts", default_options(C.SPEC))) for _ in range(7)]
    assert did == [True, False, False, False, True, False, True]
    assert [len(s) for s in stored] == [1, 0, 1]


def test_events_of_its_own_class_with_a_place_near_their_unit(store, data):  # noqa: F811
    def box(x, y):
        return f"ST_Multi(ST_MakeEnvelope({x}, {y}, {x + 0.02}, {y + 0.02}, 4326))"

    with store.connect() as conn:
        for name, x, y in (
            ("Celje", 15.26, 46.23),
            ("Podčetrtek", 15.6, 46.15),
            ("Vrata", 15.3, 46.3),
            ("Vrata", 13.6, 45.9),
        ):
            conn.execute(
                f"INSERT INTO entity (type, name, geom, geom_quality) VALUES ('settlement', '{name}', {box(x, y)}, 'exact')"
            )

    def load(stamp, *items):
        content = gzip.compress(packed(C.notices(rss(*items))))
        res = event_files.load_file(
            put(data, f"raw/celje_cuts/files/20261222/celje_20261222T{stamp}.json.gz", content), "celje_cuts"
        )
        assert res.status == "loaded", res

    load(
        "190000",
        notice(1),
        notice(2, area="Celja z okolico"),
        notice(3, area="Vrata, Izmišljeno"),
        notice(4, area="Izmišljene ulice"),
    )
    got = q(
        store,
        "SELECT attrs->>'area', round(ST_X(geom)::numeric, 2)::float, access_class, attrs->>'distributor' FROM event ORDER BY ext_id",
    )
    assert [tuple(r) for r in got] == [
        ("Podčetrtek z okolico", 15.61, "internal", "Elektro Celje"), ("Celja z okolico", 15.27, "internal", "Elektro Celje"),
        ("Vrata, Izmišljeno", 15.31, "internal", "Elektro Celje"), ("Izmišljene ulice", None, "internal", "Elektro Celje"),
    ]  # fmt: skip
    load("200000", notice(1))  # those that left the list before they began never happened
    assert [r[0] for r in q(store, "SELECT ext_id FROM event")] == ["celje:planned:40001:20261223T0700"]
