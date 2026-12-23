"""The jobs that read the registers of critical places again (D-194)."""

from __future__ import annotations

import contextlib
import datetime as dt
from pathlib import Path

import pytest

from soca_fm.infra import cli, registers
from soca_fm.ingest import common, recent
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
    monkeypatch.setattr(registers, "job", lambda name, _dir, force: asked.append(name) or {})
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


def test_a_register_that_failed_is_not_asked_every_hour(steps, monkeypatch, tmp_path):
    """The scheduler tries a failed job again within the hour: a refused file would be fetched and refused all day."""
    called, files = steps
    monkeypatch.setattr(common, "RAW_DIR", tmp_path)
    now = ["04:30"]
    monkeypatch.setattr(recent, "_clock", lambda: now[0])
    day = dt.date(2027, 1, 15)

    def job(days, clock, **more):
        now[0] = clock
        called.clear()
        with contextlib.suppress(RuntimeError, ValueError):
            registers.job("stations", Path("."), today=day + dt.timedelta(days=days), **more)
        return called[:1]

    def refused(_conn, _dir):
        raise ValueError("pois_2.zip lacks 300 of the 1023 places held: not imported")

    source, product, load, register = registers.REGISTERS["stations"]
    monkeypatch.setitem(registers.REGISTERS, "stations", (source, product, refused, register))
    assert job(0, "04:30") == ["osm pois"]
    assert job(0, "04:36") == job(0, "19:40") == job(1, "00:10") == job(1, "04:29") == []
    assert job(1, "05:10") == ["osm pois"]
    monkeypatch.setitem(registers.REGISTERS, "stations", (source, product, load, register))
    assert job(1, "05:15") == [] and job(1, "05:20", force=True) == ["osm pois"]  # by hand
    assert job(31, "04:30") == ["osm pois"]


def test_a_register_that_brings_no_new_file_for_two_months_shows(steps, monkeypatch, tmp_path):
    _called, files = steps
    monkeypatch.setattr(common, "RAW_DIR", tmp_path)
    files["stations"] = "pois_20270115.zip"

    def job(day):
        return registers.job("stations", Path("."), today=day)

    job(dt.date(2027, 1, 15))
    job(dt.date(2027, 2, 15))
    with pytest.raises(RuntimeError, match="no newer value for longer than usual: stations .newest 2027-01-15"):
        job(dt.date(2027, 3, 20))
    files["stations"] = "pois_20270420.zip"
    job(dt.date(2027, 4, 20))
