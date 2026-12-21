"""Official warnings (plan 12, step 14): the connector's file, the reader, what a missing message means.

The first tests need nothing; those with ``store`` need a database (see conftest).
"""

import datetime as dt
import gzip
import json

import pytest

from soca_fm.events import files as event_files
from soca_fm.events import store as event_store
from soca_fm.events import warnings
from soca_fm.ingest import common, meteoalarm
from soca_fm.ingest.contract import Options
from test_events import data, events, put, q, store  # noqa: F401  (fixtures)

UTC = dt.timezone.utc
SQUARE = "46.0,14.0 46.0,15.0 47.0,15.0 47.0,14.0 46.0,14.0"


def info(language, onset, expires, level, hazard, area, polygon=SQUARE):
    sl = language == "sl"
    return {
        "language": language,
        "senderName": "ARSO",
        "event": "Veter - zmerna ogroženost" if sl else "Moderate wind warning",
        "onset": onset,
        "effective": onset,
        "expires": expires,
        "certainty": "Likely",
        "description": "Pihal bo veter." if sl else "Wind is expected.",
        "instruction": "Pazite." if sl else "Be aware.",
        "parameter": [
            {"valueName": "awareness_level", "value": level},
            {"valueName": "awareness_type", "value": hazard},
        ],
        "area": [{"areaDesc": area, "polygon": [polygon]}],
    }


def alert(
    ident,
    sent,
    onset,
    expires,
    level="2; yellow; Moderate",
    hazard="1; wind",
    area="severovzhod",
    sender="dezurni.prognostik",
    kind="Alert",
    status="Actual",
):
    said = [info("en-GB", onset, expires, level, hazard, f"Slovenia / {area}")]
    if sender == "dezurni.prognostik":
        said.append(info("sl", onset, expires, level, hazard, f"Slovenija / {area}"))
    return {
        "uuid": ident,
        "alert": {
            "identifier": ident,
            "sent": sent,
            "sender": f"{sender}@example.org",
            "msgType": kind,
            "status": status,
            "info": said,
        },
    }


WIND = alert("w1", "2026-12-20T09:00:00+01:00", "2026-12-20T12:00:00+01:00", "2026-12-20T20:59:00+01:00")
FLOOD = alert(
    "f1",
    "2026-12-20T09:00:00+01:00",
    "2026-12-21T06:00:00+01:00",
    "2026-12-22T00:00:00+01:00",
    "3; orange; Severe",
    "12; flooding",
    "Savinja",
    "hidroprognoza.arso",
)


def feed(*alerts):
    return json.dumps({"warnings": list(alerts)}).encode()


def poll(data, stamp, *alerts):  # noqa: F811
    rel = f"raw/meteoalarm/files/{stamp[:8]}/warnings_{stamp}.json.gz"
    put(data, rel, gzip.compress(feed(*alerts)))
    return event_files.load_file(rel, "meteoalarm")


def test_a_message_becomes_an_event():
    wind, flood = sorted(warnings.rows(feed(WIND, FLOOD)), key=lambda r: r["t_start"])
    assert (wind["type"], wind["severity"], wind["ext_id"]) == (
        "warning_wind",
        1,
        "weather:1:severovzhod:20261220T1100",
    )
    assert wind["t_end"] == dt.datetime(2026, 12, 20, 19, 59, tzinfo=UTC)
    assert wind["attrs"]["headline_sl"].startswith("Veter") and wind["attrs"]["headline_en"] == "Moderate wind warning"
    assert (flood["type"], flood["severity"]) == ("warning_flood", 2) and flood["attrs"]["area"] == "Savinja"
    assert (
        flood["attrs"]["office"] == "waters" and flood["attrs"]["headline_sl"] is None
    )  # the waters write in English only
    assert wind["wkt"].startswith("MULTIPOLYGON(((14.0 46.0, 15.0 46.0")  # CAP gives latitude first
    assert "@" not in json.dumps([wind, flood], default=str)


def test_every_hazard_has_a_type():
    assert set(warnings.TYPES.values()) | {"warning_other"} <= event_store.type_codes()
    odd = warnings.rows(
        feed(alert("x", "2026-12-20T09:00:00Z", "2026-12-20T10:00:00Z", "2026-12-20T11:00:00Z", hazard="99; frogs"))
    )
    assert odd[0]["type"] == "warning_other"


def test_what_is_not_a_warning_makes_no_event():
    t = ("2026-12-20T09:00:00Z", "2026-12-20T10:00:00Z", "2026-12-20T11:00:00Z")
    assert (
        warnings.rows(
            feed(
                alert("green", *t, level="1; green; Minor"),
                alert("test", *t, status="Exercise"),
                alert("cancel", *t, kind="Cancel"),
                alert("empty", t[0], t[1], t[1]),
            )
        )
        == []
    )


def test_the_later_of_two_messages_holds():
    more = alert(
        "w2", "2026-12-20T10:00:00+01:00", "2026-12-20T12:00:00+01:00", "2026-12-20T23:59:00+01:00", "3; orange; Severe"
    )
    for order in ((WIND, more), (more, WIND)):
        got = warnings.rows(feed(*order))
        assert len(got) == 1 and got[0]["severity"] == 2 and got[0]["attrs"]["identifier"] == "w2"


def test_a_poll_is_kept_only_when_something_changed(data, monkeypatch):  # noqa: F811
    answers = [feed(WIND), feed(WIND), feed(WIND, FLOOD), b"<html>sorry</html>", b'{"error": "busy"}']

    class Session:
        def get(self, url, timeout):
            class Answer:
                content = answers.pop(0)

                def raise_for_status(self):
                    pass

            return Answer()

    monkeypatch.setattr(meteoalarm, "get_session", Session)
    clock = iter(dt.datetime(2026, 12, 20, 9, m, tzinfo=UTC) for m in range(0, 50, 10))
    monkeypatch.setattr(meteoalarm, "_now", lambda: next(clock))
    assert [meteoalarm.run("warnings", Options()) for _ in range(3)] == [["warnings"], [], ["warnings"]]
    for _ in range(2):  # an apology is an error, not "no warnings"
        with pytest.raises((ValueError, KeyError)):
            meteoalarm.run("warnings", Options())
    kept = sorted(p.name for p in (common.RAW_DIR / "meteoalarm" / "files").rglob("*.gz"))
    assert kept == ["warnings_20261220T090000.json.gz", "warnings_20261220T092000.json.gz"]


def test_a_warning_covers_an_area_and_has_no_municipality(store, data):  # noqa: F811
    with store.connect() as conn:
        conn.execute("""INSERT INTO entity (type, name, geom, geom_quality) VALUES ('municipality', 'M',
                        ST_Multi(ST_MakeEnvelope(14.2, 46.2, 14.4, 46.4, 4326)), 'exact')""")
    assert poll(data, "20261220T080500", WIND, FLOOD).rows_new == 2
    got = q(
        store,
        "SELECT type, GeometryType(geom), entity_id, access_class, geom_quality, attrs ? 'road_edge' FROM event ORDER BY type",
    )
    assert got == [
        ("warning_flood", "MULTIPOLYGON", None, "public", "approximate", False),
        ("warning_wind", "MULTIPOLYGON", None, "public", "approximate", False),
    ]


def test_a_missing_message_was_replaced_or_withdrawn(store, data):  # noqa: F811
    state = "SELECT split_part(ext_id, ':', 1), t_end, severity, (attrs->>'ended_early')::bool FROM event ORDER BY 1"
    wind_end, flood_end = dt.datetime(2026, 12, 20, 19, 59, tzinfo=UTC), dt.datetime(2026, 12, 21, 23, 0, tzinfo=UTC)
    poll(data, "20261220T080500", WIND, FLOOD)
    assert q(store, state) == [("waters", flood_end, 2, False), ("weather", wind_end, 1, False)]
    # the wind is raised to orange: the same event; the flood is taken back before it began: it never was
    raised = alert(
        "w2", "2026-12-20T13:00:00+01:00", "2026-12-20T12:00:00+01:00", "2026-12-20T20:59:00+01:00", "3; orange; Severe"
    )
    poll(data, "20261220T121000", raised)
    assert q(store, state) == [("weather", wind_end, 2, False)]
    # an old poll read late neither lowers it nor ends it
    poll(data, "20261220T100000", WIND)
    assert q(store, state) == [("weather", wind_end, 2, False)]
    # taken back while in force: it ended when the poll no longer had it
    poll(data, "20261220T150000")
    assert q(store, state) == [("weather", dt.datetime(2026, 12, 20, 15, 0, tzinfo=UTC), 2, True)]
    # it comes back with the same beginning: in force again
    poll(data, "20261220T160000", raised)
    assert q(store, state) == [("weather", wind_end, 2, False)]
    # after its time it leaves the feed: nothing changes
    poll(data, "20261225T080000")
    assert q(store, state) == [("weather", wind_end, 2, False)]


def test_warnings_in_force_can_be_asked_for(store, data):  # noqa: F811
    from soca_fm.auth import Access
    from soca_fm.store.queries import events as queries

    poll(data, "20261220T080500", WIND, FLOOD)
    with store.connect() as conn:
        kinds = queries.with_children(conn, ["official_warning"])
        ask = lambda t, **kw: [r["type"] for r in queries.events(conn, Access(), types=kinds, ends_after=t, **kw)]  # noqa: E731
        assert ask(dt.datetime(2026, 12, 20, 12, tzinfo=UTC)) == ["warning_flood", "warning_wind"]
        assert ask(dt.datetime(2026, 12, 21, 12, tzinfo=UTC)) == ["warning_flood"]
        assert ask(dt.datetime(2026, 12, 20, 12, tzinfo=UTC), bbox=(14.4, 46.4, 14.5, 46.5)) == [
            "warning_flood",
            "warning_wind",
        ]
        assert ask(dt.datetime(2026, 12, 20, 12, tzinfo=UTC), bbox=(16.0, 46.4, 16.1, 46.5)) == []
