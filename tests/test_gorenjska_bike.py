"""Shared bikes of GORENJSKA.BIKE (``ingest/gorenjska_bike.py``). All counts here are made up."""

import json
import types

import pandas as pd
import pytest

from soca_fm import semantics
from soca_fm.ingest import common, gorenjska_bike
from soca_fm.jobs import backup
from soca_fm.registry import entities, normalise
from soca_fm.registry.series_names import slovenian
from soca_fm.registry.sources import ACCESS
from soca_fm.store import flags

NOW = pd.Timestamp("2026-12-25T20:01:07.5Z")


def station(number, name, bikes=2, docks=7, status="OPERATIONAL"):
    return {
        "bikes": [{"id": 990 + i, "name": f"XX{i:04}N", "class": "available"} for i in range(bikes)],
        "id": number,
        "name": name,
        "latitude": 46.16 + number / 1000,
        "longitude": 14.3,
        "numberOfBikes": bikes,
        "numberOfFreeBikes": bikes,
        "numberOfFreeLocks": docks,
        "numberOfLocks": 10,
        "numberOfTotalFaulty": 10 - bikes - docks,
        "status": status,
    }


def page(*stations):
    return f"<script>\n  locations = {json.dumps(stations)};\n getLocations();</script>"


LOKA, DUPLJE = station(1, "Škofja Loka -  Test"), station(2, "Naklo - Test", 0, 10, "MALFUNCTION")


def parse(*stations):
    payload = json.dumps(gorenjska_bike.counts(page(*stations))).encode()
    return gorenjska_bike.Stations(session=object()).parse("page", payload, NOW)


def test_free_bikes_and_docks_with_the_time_of_our_look():
    df, metas = parse(LOKA, DUPLJE)
    df = df.astype({"quality_flag": object}).where(df.notna(), None)
    assert [tuple(r) for r in df.itertuples(index=False)] == [
        ("gorenjska_bike:1:bikes_available", NOW.floor("s"), 2, None),
        ("gorenjska_bike:1:docks_free", NOW.floor("s"), 7, None),
        ("gorenjska_bike:2:bikes_available", NOW.floor("s"), 0, "malfunction"),
        ("gorenjska_bike:2:docks_free", NOW.floor("s"), 10, "malfunction"),
    ]
    assert flags.flag_of("gorenjska_bike", "malfunction") == (flags.SUSPECT, True)
    assert (metas[0].station_name, metas[0].time_source) == ("Škofja Loka - Test", "fetch")


def test_the_workshop_is_no_station():
    assert [s["id"] for s in gorenjska_bike.counts(page(LOKA, station(143, "Za servis CTM")))] == [1]


def test_a_page_without_stations_is_an_error():
    for wrong in ("<html>maintenance</html>", page()):
        with pytest.raises(ValueError, match="list of stations"):
            gorenjska_bike.counts(wrong)


@pytest.fixture
def site(monkeypatch, tmp_path):
    for name in ("RAW", "PROVENANCE", "OUTBOX"):
        monkeypatch.setattr(common, f"{name}_DIR", tmp_path / name.lower())
    s = types.SimpleNamespace(now=NOW, status=200, page=page(LOKA), asked=0, root=tmp_path)

    def fetch(session, url, **kw):
        assert kw["attempts"] == 1 and kw["allow_redirects"] is False
        s.asked += 1
        return types.SimpleNamespace(status_code=s.status, content=s.page.encode(), raise_for_status=lambda: None)

    monkeypatch.setattr(gorenjska_bike, "fetch", fetch)
    s.poller = gorenjska_bike.Stations(session=object())
    monkeypatch.setattr(s.poller, "now", lambda: s.now)
    s.look = lambda: s.poller.run(once=True).get("page")
    return s


def test_nothing_of_a_single_bike_is_kept(site):
    assert site.look() == 2
    assert b"XX0000N" not in site.poller.fetch("page")
    kept = [p for p in site.root.rglob("*") if p.is_file()]
    assert kept
    for p in kept:
        assert b"XX0000N" not in p.read_bytes() and p.suffix not in (".gz", ".html")
        if p.suffix == ".parquet":
            assert not pd.read_parquet(p).astype(str).apply(lambda c: c.str.contains("XX0")).any(axis=None)


def test_a_page_that_stands_still_for_a_day_gives_nothing_until_it_moves(site):
    assert site.look() == 2
    site.now = NOW + pd.Timedelta(hours=23)
    assert site.look() == 2
    site.now = NOW + pd.Timedelta(hours=24)
    assert site.look() == 0
    site.page = page(station(1, "Škofja Loka - Test", 3, 6))
    assert site.look() == 2


def test_after_a_refusal_nothing_is_asked_for_a_day(site):
    site.status = 403
    assert site.look() == -1
    site.look()
    assert site.asked == 1 and site.poller.rests()


def test_every_series_has_a_meaning_and_every_place_is_closed():
    _, metas = parse(LOKA, DUPLJE)
    table, places = semantics.rows(), []
    for m in metas:
        n = normalise.normalise("gorenjska_bike", {"source": "gorenjska_bike", **m.record()}, table)
        assert not n.needs_review, (n.key, n.review)
        assert (n.place.type, n.place.scheme) == ("bike_station", "gorenjska_bike")
        places.append(n.place)
    got = entities.clusters(places)
    assert len(got) == 2 and {c.access() for c in got} == {"restricted"}
    for name in ("Bikes available at a sharing station", "Free docks at a bike-sharing station"):
        assert slovenian(name)
    assert ACCESS["gorenjska_bike"][0] == "restricted" and "raw/gorenjska_bike" in backup.PRECIOUS
