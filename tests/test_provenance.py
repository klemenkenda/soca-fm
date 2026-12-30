"""Provenance (D-021): every source documents itself, every saved file is recorded, secrets never are."""
import json

import pandas as pd
import pytest
import requests

from soca_fm.ingest import common, provenance


def _records(source):
    d = common.PROVENANCE_DIR / source
    return [json.loads(line) for f in sorted(d.glob("retrievals-*.jsonl"))
            for line in f.read_text(encoding="utf-8").splitlines() if line.strip()]


def test_every_source_has_complete_provenance():
    """Adding a source without publisher, landing page, licence, attribution and check date fails here."""
    assert provenance.registry_problems() == []
    assert len(provenance.sources()) >= 30


def test_only_a_source_that_says_why_may_leave_its_address_out(monkeypatch):
    whole = dict(publisher="P", landing="https://a.example", endpoints=["https://a.example/x"], licence="L",
                 licence_url="https://a.example/l", attribution="A", checked="2026-12-30")
    bare = {**whole, "landing": None, "endpoints": [], "licence_url": None}

    def problems(prov):
        module = type("M", (), {"PROVENANCE": prov})
        monkeypatch.setattr(provenance, "sources", lambda: {"s": module})
        return provenance.registry_problems()

    assert problems(whole) == [] and len(problems(bare)) == 3
    assert problems({**bare, "unnamed": "not announced"}) == []
    assert problems({**bare, "unnamed": "not announced", "licence": None}) == ["s: PROVENANCE['licence'] missing"]


def test_redact_url_keeps_query_but_drops_secrets():
    u = ("https://user:pw@web-api.tp.entsoe.eu/api?documentType=A65&securityToken=abc123"
         "&periodStart=202401010000&X-Amz-Signature=deadbeef&apikey=k")
    r = common.redact_url(u)
    assert "abc123" not in r and "deadbeef" not in r and "pw@" not in r and "=k" not in r
    assert r.startswith("https://web-api.tp.entsoe.eu/api?documentType=A65&securityToken=REDACTED")
    assert "periodStart=202401010000" in r                     # untouched, byte for byte
    assert common.redact_url("https://a.b/c?x=1%3A2") == "https://a.b/c?x=1%3A2"


def test_hook_records_request_and_redacts_body():
    req = requests.Request("POST", "https://eeadmz1-downloads-api-appservice.azurewebsites.net/ParquetFile/urls",
                           json={"countries": ["SI"], "password": "x"}).prepare()
    resp = requests.Response()
    resp.status_code, resp.request, resp.url = 200, req, req.url
    common._take_requests()                                    # start clean
    common._provenance_hook(resp)
    tok = requests.Request("POST", "https://identity.dataspace.copernicus.eu/auth/realms/CDSE/protocol/"
                           "openid-connect/token", data={"client_secret": "s3cret"}).prepare()
    resp2 = requests.Response()
    resp2.status_code, resp2.request = 200, tok
    common._provenance_hook(resp2)
    reqs, total = common._take_requests()
    assert total == 2
    assert reqs[0]["body"] == {"countries": ["SI"], "password": "REDACTED"}
    assert "body" not in reqs[1]                               # token endpoints: body never kept
    assert "s3cret" not in json.dumps(reqs)


def test_save_frame_save_raw_mark_empty_are_recorded():
    src = "zz_provenance_test"
    common._take_requests()
    common.note_request({"api": "cdsapi", "dataset": "reanalysis-era5-land-timeseries",
                         "request": {"variable": ["2m_temperature"], "key": "secret"}})
    df = pd.DataFrame({"series_id": ["a", "a", "b"], "value": [1.0, 2.0, 3.0],
                       "timestamp": pd.to_datetime(["2024-01-01", "2024-01-02", "2024-01-01"], utc=True)})
    path = common.save_frame(df, src, "chunk1")
    common.save_frame(df, src, "chunk1_derived")               # no request since the last record
    common.save_raw(b"payload", src, "x/raw.bin")
    common.mark_empty(src, "chunk_empty")
    recs = {r["chunk"]: r for r in _records(src)}
    r = recs["chunk1"]
    assert r["kind"] == "download" and r["rows"] == 3 and r["series"] == 2
    assert r["sha256"] == common.sha256_file(path)
    assert r["first"].startswith("2024-01-01") and r["requests"][0]["dataset"] == "reanalysis-era5-land-timeseries"
    assert r["requests"][0]["request"]["key"] == "REDACTED"
    assert recs["chunk1_derived"]["kind"] == "derived"
    assert recs["x/raw.bin"]["bytes"] == 7
    assert recs["chunk_empty"]["kind"] == "empty"
    assert all("argv" in x and "code" in x and x["written_at"].endswith("+00:00") for x in recs.values())


def test_backfill_and_report(monkeypatch):
    src = "zz_provenance_test"
    common.save_frame(pd.DataFrame({"series_id": ["a"], "timestamp": pd.to_datetime(["2024-01-01"], utc=True),
                                    "value": [1.0]}), src, "chunk_b")
    provenance.backfill({src})
    back = [json.loads(line) for f in (common.PROVENANCE_DIR / src).glob("backfill-*.jsonl")
            for line in f.read_text(encoding="utf-8").splitlines()]
    tables = [b for b in back if b["chunk"].endswith(".parquet") or b["chunk"].endswith(".csv.gz")]
    assert tables and all(len(b["sha256"]) == 64 and len(b["md5"]) == 32 for b in tables)
    s = provenance.retrieval_summary(src)
    assert s["files"] >= 1 and s["first"] and s["basis"] in ("recorded", "reconstructed + recorded")
    text = provenance.report()
    assert "## Summary" in text and "### arso_hydro" in text and "eobs" in text
    assert "non-commercial only" in text                       # E-OBS restriction surfaces
    assert f"`raw/{src}/`" in text                             # a data folder no module registers is named


@pytest.mark.network
def test_registry_links_resolve():
    """Every landing/licence/citation link answers (DOIs: at the DOI registry).
    spacedata.copernicus.eu timed out repeatedly on 2026-12-19; it is listed in the report, not hidden."""
    known = ("spacedata.copernicus.eu",)
    res = provenance.check_links()
    bad = {u: v for u, v in res.items() if (not v.get("status") or v["status"] >= 400)
           and not any(k in u for k in known)}
    assert not bad, bad
