"""The fuel price snapshot on the poller base (offline)."""
import gzip
import json

import pandas as pd
import pytest

from soca_fm.ingest import cli, common, goriva_si as G

STATION = {"pk": 7, "name": "Petrol Kranj", "address": "Cesta 1", "zip_code": "4000", "lat": 46.24, "lng": 14.36,
           "franchise": 1, "prices": {"95": 1.5, "dizel": None}}


class Site:
    def get(self, url, **kw):
        js = [{"pk": 1, "name": "Petrol"}] if "franchise" in url else {"results": [STATION], "next": None}
        return type("R", (), {"json": lambda s: js, "raise_for_status": lambda s: None})()


@pytest.fixture
def raw(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "RAW_DIR", tmp_path)
    monkeypatch.setattr(common, "PROVENANCE_DIR", tmp_path / "_prov")
    monkeypatch.delenv("SOCA_FM_NO_COMPACT", raising=False)
    return tmp_path / "goriva"


def poller(when):
    p = G.Snapshot(Site())
    p.now = lambda: pd.Timestamp(when, tz="UTC")
    return p


def test_snapshot_is_staged_then_one_table_per_day(raw):
    assert poller("2026-12-19 15:10").run(once=True) == {"snapshot": 1}
    assert [p.name for p in (raw / "_polls" / "20261219").glob("*")] == ["snapshot_151000.parquet"]
    kept = raw / "files" / "snapshot" / "20261219" / "search_20261219T1510.json.gz"         # the name as before
    assert json.loads(gzip.decompress(kept.read_bytes()))["results"][0]["pk"] == 7
    meta = [json.loads(x) for x in (raw / "series.jsonl").read_text(encoding="utf-8").splitlines()]
    assert meta[0]["series_id"] == "goriva:7:95:snapshot" and meta[0]["time_source"] == "fetch"
    assert meta[0]["franchise"] == "Petrol" and meta[0]["daily_series"] == "goriva:7:95"

    poller("2026-12-20 15:10").run(once=True)
    day = pd.read_parquet(common.out_path("goriva", "snapshot_20261219"))
    assert list(day["series_id"]) == ["goriva:7:95:snapshot"] and day["value"].iloc[0] == 1.5
    assert day["timestamp"].iloc[0] == day["fetched"].iloc[0] == pd.Timestamp("2026-12-19 15:10", tz="UTC")
    assert day["quality_flag"].isna().all()


def test_the_scheduled_command_still_names_the_three_products():
    products, opts = cli.parse_command(G, ["--what", "history,wob,snapshot"])
    assert products == ["history", "wob", "snapshot"]
    assert G.run("snapshot", cli.parse_command(G, ["snapshot", "--dry-run"])[1]) == []
