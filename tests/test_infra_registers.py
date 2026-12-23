"""The jobs that read the registers of critical places again (D-194)."""

from __future__ import annotations

import contextlib
import datetime as dt
from pathlib import Path

import pytest

from soca_fm.infra import cli, registers
from soca_fm.jobs import supervisor as S
from soca_fm.jobs.services import SERVICES
from soca_fm.store import db as store


@pytest.fixture
def steps(db, monkeypatch):
    """Connector, imports and counts replaced by a list of what was called. ``files``: what the import finds."""
    called, files = [], {"stations": "pois_1.zip", "plants": "power_1.jsonl"}

    @contextlib.contextmanager
    def connect():
        with db.transaction():
            yield db

    def load(name, register):
        def run(conn, _dir):
            called.append(name)
            held = conn.execute("SELECT file FROM register_import WHERE register = %s", [register]).fetchone()
            if held and held[0] == files[name]:
                return {"skipped": True}
            conn.execute(
                "INSERT INTO register_import (register, file, rows, imported_at) VALUES (%s, %s, 1, clock_timestamp()) "
                "ON CONFLICT (register) DO UPDATE SET file = EXCLUDED.file, imported_at = EXCLUDED.imported_at",
                [register, files[name]],
            )
            return {"file": files[name]}

        return run

    monkeypatch.setattr(store, "connect", connect)
    monkeypatch.setattr(registers, "fetch", lambda source, product: called.append(f"{source} {product}"))
    for name in files:
        source, product, _run, register = registers.REGISTERS[name]
        monkeypatch.setitem(registers.REGISTERS, name, (source, product, load(name, register), register))

    def step(what):
        return what, lambda _conn, _dir: called.append(what) or {}

    monkeypatch.setattr(registers, "AFTER", tuple(step(what) for what, _f in registers.AFTER))
    return called, files


ALL = ["supply", "road_access", "landslides", "wildfire", "exposure"]


def test_what_hangs_on_the_places_is_made_again_only_after_an_import(steps):
    called, files = steps

    def again(name):
        called.clear()
        registers.again(name, Path("."))
        return called[:]

    assert again("stations") == ["osm pois", "stations", *ALL]
    assert again("stations") == ["osm pois", "stations"]  # the same file
    assert again("plants") == ["osm power", "plants", *ALL]  # another register has a new one
    files["stations"] = "pois_2.zip"
    assert again("stations") == ["osm pois", "stations", *ALL]


def test_a_step_that_failed_is_made_up_for_without_a_new_file(steps, monkeypatch):
    called, _files = steps

    def broken(_conn, _dir):
        raise ValueError("no map")

    whole = registers.AFTER
    monkeypatch.setattr(registers, "AFTER", (*whole[:2], ("landslides", broken), *whole[3:]))
    with pytest.raises(ValueError, match="no map"):
        registers.again("stations", Path("."))
    called.clear()
    monkeypatch.setattr(registers, "AFTER", whole)
    registers.again("stations", Path("."))
    assert called == ["osm pois", "stations", *ALL]


def test_nothing_is_imported_when_the_provider_does_not_answer(steps, monkeypatch):
    called, _files = steps

    def fetch(_source, _product):
        raise RuntimeError("no answer")

    monkeypatch.setattr(registers, "fetch", fetch)
    with pytest.raises(RuntimeError, match="no answer"):
        registers.again("stations", Path("."))
    assert called == []


def test_every_register_has_a_product_and_a_job(monkeypatch):
    jobs = {s.args.split()[-1]: s for s in SERVICES if s.args.startswith("soca_fm.infra again ")}
    assert jobs.keys() == registers.REGISTERS.keys()
    asked = []
    monkeypatch.setattr(registers, "again", lambda name, _dir: asked.append(name) or {})
    for name, job in jobs.items():
        source, product, _run, _register = registers.REGISTERS[name]
        assert registers.ingest.load(source).SPEC.product(product)
        assert cli.main(job.args.split()[1:]) == 0
    assert asked == list(jobs)
    assert len({s.at.split()[0] for s in jobs.values()}) == 3  # never two on one day


def test_a_job_of_three_months_runs_every_three_months():
    def at(*x):
        return dt.datetime(*x).timestamp()

    jobs = {s.name: s for s in SERVICES}
    plants, stations = jobs["register_plants"], jobs["register_stations"]
    assert S.next_due(plants, {"known": at(2026, 12, 23)}, at(2026, 12, 23)) == at(2027, 1, 17, 4, 30)
    t, days = at(2027, 1, 17, 4, 30), []
    for _ in range(5):
        t = S.next_due(plants, {"last_start": t + 60, "last_end": t + 600}, 0)
        days.append(dt.datetime.fromtimestamp(t).strftime("%m-%d"))
    assert days == ["04-17", "07-17", "10-17", "01-17", "04-17"]
    assert S.next_due(stations, {"last_start": at(2027, 1, 15, 4, 31)}, 0) == at(2027, 2, 15, 4, 30)
    assert S.next_due(stations, {"last_start": at(2027, 2, 15, 4, 31)}, 0) == at(2027, 3, 15, 4, 30)
