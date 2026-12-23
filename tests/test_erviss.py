"""ECDC's weekly files of respiratory infections (D-171); the fixtures are rows of the release of 18 December 2026."""

import logging
from pathlib import Path

import pandas as pd
import pytest

from soca_fm import semantics
from soca_fm.ingest import cli, common, erviss
from soca_fm.registry import normalise

FILES = Path(__file__).parent / "fixtures" / "erviss"
W49, W50 = pd.Timestamp("2026-11-30"), pd.Timestamp("2026-12-07")


def text(table):
    return (FILES / f"{erviss.TABLES[table]}.csv").read_text(encoding="utf-8")


def test_rates_by_age_and_only_slovenia():
    df, about = erviss.parse(text("rates"), "rates")
    assert set(df["series_id"]) == {f"erviss:si:{v}:{a}" for v in ("ili_rate", "ari_rate") for a in ("total", "0-4", "5-14", "15-64", "65plus")}
    assert len(df) == 20 and set(df["timestamp"]) == {W49, W50}  # given twice, kept once
    assert about["erviss:si:ili_rate:65plus"] == {"variable": "ili_rate", "label": "age 65+", "age": "65+"}


def test_copies_that_differ_are_left_out(caplog):
    df, about = erviss.parse(text("viruses"), "viruses")
    last, before = (set(df.loc[df["timestamp"] == w, "series_id"]) for w in (W50, W49))
    assert "erviss:si:virus_tests:influenza" not in before and {"erviss:si:virus_tests:influenza", "erviss:si:test_positivity:rsv"} <= last
    assert len(last - before) == 8 and "8 values given twice" in caplog.text
    assert not df.duplicated(["series_id", "timestamp"]).any()


def test_a_kind_without_a_name_is_an_error_and_not_a_series(caplog):
    df, _ = erviss.parse(text("viruses").replace("B/Vic", "B/New"), "viruses")
    assert not df["series_id"].str.contains("victoria").any()
    assert [r.levelno for r in caplog.records if "B/New" in r.message] == [logging.ERROR]


def test_the_series_are_understood():
    for table in erviss.TABLES:
        _, about = erviss.parse(text(table), table)
        for m in common_records(erviss.meta(about, table)):
            s = semantics.lookup("erviss", m)
            assert "{" not in s["long_name"] and m["label"] in s["long_name"]
            assert normalise.unit(m["unit"])[0]
            place, problem = normalise.place_of("erviss", m)
            assert place.type == "country" and problem is None


def common_records(records):
    from soca_fm.ingest.meta import to_records

    return to_records("erviss", records)


@pytest.fixture
def site(tmp_path, monkeypatch):
    for name in ("RAW", "CACHE", "PROVENANCE", "OUTBOX"):
        monkeypatch.setattr(common, f"{name}_DIR", tmp_path / name.lower())

    class Site:
        tags = {"rates": 'W/"1"', "viruses": 'W/"1"'}
        asked: list = []

        def answer(self, how, url):
            table = next(t for t, f in erviss.TABLES.items() if url == f"{erviss.API}/{f}.csv")
            self.asked.append((how, table))
            r = type("R", (), {"raise_for_status": lambda s: None})()
            r.headers, r.content = {"ETag": self.tags[table]}, text(table).encode()
            return r

        def head(self, url, **kw):
            return self.answer("head", url)

        def get(self, url, **kw):
            return self.answer("get", url)

    s = Site()
    s.tags, s.asked = dict(Site.tags), []
    monkeypatch.setattr(erviss, "get_session", lambda: s)
    monkeypatch.setattr(erviss, "RateLimiter", lambda n: common.RateLimiter(0))
    return s


def test_a_file_is_fetched_only_when_it_changed(site):
    run = lambda: erviss.run("weekly", cli.parse_command(erviss, [])[1])
    assert run() == ["rates", "viruses"]
    site.asked.clear()
    assert run() == [] and site.asked == [("head", "rates"), ("head", "viruses")]
    site.tags["viruses"] = 'W/"2"'
    assert run() == ["viruses"] and len(pd.read_parquet(common.out_path("erviss", "rates"))) == 20
