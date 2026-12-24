"""Fuel stations end by the provider's list (D-194)."""

import datetime as dt
import gzip
import json
import logging

import pytest

from soca_fm.registry import entities, fuel
from soca_fm.store import existing as X

DAY0 = dt.datetime(2026, 12, 1, tzinfo=dt.UTC)


class Stations:
    def __init__(self, db, raw):
        self.db, self.raw = db, raw
        entities.sync_types(db)
        self.source = db.execute(
            "INSERT INTO source (name, title, domain, access_class) VALUES ('goriva', 'G', 'energy', 'public') RETURNING source_id"
        ).fetchone()[0]
        self.days = self.series(fuel.DAYS, None)
        self.last = {}
        for n in range(100):
            e = db.execute(
                "INSERT INTO entity (type, name, attrs) VALUES ('fuel_station', %s, '{}') RETURNING entity_id", [f"S{n}"]
            ).fetchone()[0]
            db.execute("INSERT INTO entity_xref (entity_id, scheme, code) VALUES (%s, 'goriva', %s)", [e, str(n)])
            self.last[n] = self.series(f"goriva:{n}:95", e)

    def series(self, key, entity):
        return self.db.execute(
            "INSERT INTO series (key, source_id, entity_id, kind, access_class) VALUES (%s, %s, %s, 'measured', 'public') "
            "RETURNING series_id",
            [key, self.source, entity],
        ).fetchone()[0]

    def day(self, n, without=(), unpriced=()):
        """The list and the prices of day ``n``."""
        at = DAY0 + dt.timedelta(days=n)
        on = [i for i in range(100) if i not in without]
        folder = self.raw / "goriva" / "files" / "snapshot" / f"{at:%Y%m%d}"
        folder.mkdir(parents=True)
        text = json.dumps({"results": [{"pk": i} for i in on]}).encode()
        (folder / f"search_{at:%Y%m%d}T1510.json.gz").write_bytes(gzip.compress(text))
        self.db.execute("INSERT INTO obs (series_id, ts, value, flag) VALUES (%s, %s, %s, 0)", [self.days, at, len(on)])
        priced = [self.last[i] for i in on if i not in unpriced]
        self.db.execute("UPDATE series SET last_ts = %s WHERE series_id = ANY(%s)", [at, priced])

    def ends(self):
        return dict(self.db.execute("SELECT name, valid_to::text FROM entity WHERE valid_to IS NOT NULL").fetchall())


@pytest.fixture
def stations(db, tmp_path):
    return Stations(db, tmp_path)


def test_a_station_ends_after_fourteen_lists_without_it_and_comes_back(db, stations, caplog):
    caplog.set_level(logging.INFO)
    stations.day(0)
    for n in range(1, 14):
        stations.day(n, without=[7], unpriced=[8])
    assert fuel.settle(db, stations.raw) == {"ended": 0, "back": 0}  # thirteen lists
    stations.day(20, without=[7], unpriced=[8])  # six days without a download do not count
    assert fuel.settle(db, stations.raw, dry=True)["ended"] == 1 and stations.ends() == {}
    assert "would be ended with 2026-12-01: S7" in caplog.text
    assert fuel.settle(db, stations.raw)["ended"] == 1
    assert stations.ends() == {"S7": "2026-12-01"}  # S8 is closed, but on the list
    assert fuel.settle(db, stations.raw) == {"ended": 0, "back": 0}
    shown = db.execute(f"SELECT count(*) FROM entity e WHERE type = 'fuel_station' AND {X.existing('e')}").fetchone()[0]
    assert shown == 99
    stations.day(21)
    assert fuel.settle(db, stations.raw)["back"] == 1 and stations.ends() == {}


def test_days_without_a_list_or_prices_end_nothing(db, stations):
    stations.day(0)
    stations.day(1, without=[7])
    stations.day(60, without=[7])
    assert fuel.settle(db, stations.raw)["ended"] == 0


def test_a_list_that_lacks_too_many_is_refused(db, stations):
    for n in range(14):
        stations.day(n, without=[7] if n else [])
    stations.day(14, without=range(7, 20))
    with pytest.raises(fuel.Refused, match="lacks 12 of 99"):
        fuel.settle(db, stations.raw)
    assert stations.ends() == {}


def test_those_gone_long_ago_end_at_once_however_many(db, stations):
    gone = range(30)  # not on any list we have: the first run is not stopped by the limit for one list
    db.execute("UPDATE series SET last_ts = '2024-03-22' WHERE entity_id IS NOT NULL")
    for n in range(14):
        stations.day(n, without=gone)
    assert fuel.settle(db, stations.raw)["ended"] == 30 and set(stations.ends().values()) == {"2024-03-22"}


def test_without_any_list_nothing_happens(db, stations):
    assert fuel.settle(db, stations.raw) == {"ended": 0, "back": 0}
