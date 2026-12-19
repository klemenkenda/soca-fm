import json
import time

import pytest

from soca_fm.ingest import _eumetsat_auth as ea


def test_parse_code():
    assert ea.parse_code(" OC-1-abc ", "s") == "OC-1-abc"
    assert ea.parse_code("https://api.eumetsat.int/cli#code=OC-1-abc&state=s", "s") == "OC-1-abc"
    with pytest.raises(ValueError):
        ea.parse_code("https://api.eumetsat.int/cli#code=OC-1-abc&state=old", "s")


def test_renewal_replaces_both_tokens(tmp_path, monkeypatch):
    f = tmp_path / "private" / "t.json"
    monkeypatch.setattr(ea, "TOKEN_FILE", f)
    with pytest.raises(ea.LoginNeeded):
        ea.access_token()
    ea._save({"access_token": "a1", "refresh_token": "r1", "expires_in": 10})
    sent = {}

    class R:
        status_code = 200
        def raise_for_status(self): pass
        def json(self): return {"access_token": "a2", "refresh_token": "r2", "expires_in": 28800}
    monkeypatch.setattr(ea.requests, "post", lambda url, data, timeout: sent.update(data) or R())
    assert ea.access_token() == "a2" and sent["refresh_token"] == "r1"
    assert json.loads(f.read_text())["refresh_token"] == "r2"
    sent.clear()
    assert ea.access_token() == "a2" and not sent
