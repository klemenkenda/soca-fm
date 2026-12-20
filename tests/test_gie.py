import pandas as pd

from soca_fm.ingest import gie


def test_storage_and_lng_rows():
    d = gie.parse([{"gasDayStart": "2026-12-17", "status": "C", "gasInStorage": "2.5042", "injection": "-"},
                   {"gasDayStart": "2026-12-16", "status": "N", "gasInStorage": "0"}], "agsi", "HR")
    assert d["series_id"].tolist() == ["gie:agsi:HR:gasInStorage"] and d["value"].tolist() == [2.5042]
    assert d["timestamp"].iloc[0] == pd.Timestamp("2026-12-17 05:00", tz="UTC")   # 06:00 local, winter
    d = gie.parse([{"gasDayStart": "2026-07-01", "status": "E", "inventory": {"lng": "1", "gwh": "7"}, "sendOut": "3"}],
                  "alsi", "IT")
    assert dict(zip(d["series_id"], d["value"])) == {"gie:alsi:IT:inventory_gwh": 7.0, "gie:alsi:IT:sendOut": 3.0}


def test_key_is_never_in_errors(caplog):
    class R:
        ok, status_code = True, 200
        raise_for_status = staticmethod(lambda: None)
        json = staticmethod(lambda: {"error": "Try/Catch error SECRET", "message": "(API key: SECRET)"})

    class S:
        request = staticmethod(lambda *a, **k: R)

    tries = []
    try:
        gie.fetch(S, gie.RateLimiter(0), "SECRET", "agsi", "AT", pd.Timestamp("2020-01-01"), pd.Timestamp("2020-01-02"),
                  sleep=tries.append)
    except RuntimeError as e:
        assert "SECRET" not in str(e)
    else:
        raise AssertionError("expected an error")
    assert tries == [15, 30, 45, 60, 75]       # six tries, 15 s longer each time
    assert "SECRET" not in caplog.text
