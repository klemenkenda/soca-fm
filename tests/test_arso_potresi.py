"""Offline tests for the ARSO earthquake feed parser and archive merge."""
import json

import pandas as pd

from soca_fm.ingest import arso_potresi as ap
from soca_fm.ingest.contract import default_options

T0 = pd.Timestamp("2026-12-19T10:00:00Z")


def rec(oid, time, mag=1.0, rev=0, felt=0, **kw):
    r = {"OBJECTID": oid, "TIME": time, "LAT": 46.0, "LON": 14.5, "DEPTH": 5, "MAG1": mag,
         "NSTA": 10, "VPIS": "2026-12-19T11:23:00+0100", "GEOLOC": "5 km Z od Radeč", "ORID": 1,
         "INTENZITETA": None, "EMS_NUM": None, "URL_INTENZITETA": None,
         "URL_SEIZMOGRAM": f"../doc/seizmogrami/arso_{oid}.svg", "ZAZNALI": 0, "FELT": felt,
         "REVISION": rev}
    r.update(kw)
    return r


def test_parse_current_feed_utc_and_urls():
    df = ap.parse_feed([rec(876503, "2026-12-19T05:59:08+0100", 0.6)], T0)
    r = df.iloc[0]
    assert r.time == pd.Timestamp("2026-12-19T04:59:08Z")
    assert r.updated == pd.Timestamp("2026-12-19T10:23:00Z")
    assert r.url_seismogram == "https://potresi.arso.gov.si/sc/doc/seizmogrami/arso_876503.svg"
    assert r.event_id == 876503 and r.magnitude == 0.6 and pd.isna(r.withdrawn_at)


def test_parse_2023_feed_format():
    # 2023 snapshot: strings everywhere, TIME naive UTC (dd.mm.yyyy), VPIS naive local, ODZIVI
    old = {"OBJECTID": "851903", "ORIGTIME": "2023-10-12 11:59:19", "TIME": "12.10.2023 11:59:19",
           "LAT": "46.06", "LON": "13.64", "DEPTH": "0", "MAG1": ".6", "NSTA": "8",
           "VPIS": "2023-10-12 14:20:00", "GEOLOC": "1 km JV od Anhovega", "ORID": "2583414",
           "INTENZITETA": None, "EMS_NUM": None, "URL_INTENZITETA": None,
           "URL_SEIZMOGRAM": "../doc/seizmogrami/arso_851903.svg", "ODZIVI": "3", "FELT": "1",
           "REVISION": "0"}
    r = ap.parse_feed([old], T0).iloc[0]
    assert r.time == pd.Timestamp("2023-10-12T11:59:19Z")
    assert r.updated == pd.Timestamp("2023-10-12T12:20:00Z")      # CEST
    assert r.magnitude == 0.6 and r.felt_reports == 3 and r.event_id == 851903


def test_merge_revision_first_seen_and_withdrawn():
    t1 = T0 - pd.Timedelta(days=1)
    old = ap.parse_feed([rec(1, "2026-11-10T12:00:00+0100"),            # older than new feed
                         rec(2, "2026-12-10T12:00:00+0100", mag=1.0),    # revised below
                         rec(3, "2026-12-12T12:00:00+0100")], t1)        # vanishes
    new = ap.parse_feed([rec(2, "2026-12-10T12:00:01+0100", mag=1.3, rev=1),
                         rec(4, "2026-12-01T12:00:00+0100")], T0)
    m = ap.merge_events(old, new, T0).set_index("event_id")
    assert sorted(m.index) == [1, 2, 3, 4]
    assert m.loc[2, "magnitude"] == 1.3 and m.loc[2, "revision"] == 1
    assert m.loc[2, "first_seen"] == t1 and m.loc[2, "last_seen"] == T0
    assert m.loc[3, "withdrawn_at"] == T0
    assert pd.isna(m.loc[1, "withdrawn_at"])                         # just aged out


def test_coverage_and_daily_series():
    assert ap.covered_days(T0, 28) == ("2026-11-22", "2026-12-18")
    cov = ap.merge_intervals([["2026-12-01", "2026-12-05"], ["2026-12-06", "2026-12-08"],
                              ["2026-12-03", "2026-12-04"], ["2026-12-20", "2026-12-21"]])
    assert cov == [["2026-12-01", "2026-12-08"], ["2026-12-20", "2026-12-21"]]
    ev = ap.parse_feed([rec(1, "2026-12-02T00:30:00+0100", mag=1.2, felt=1),   # = 12-01 23:30 UTC
                        rec(2, "2026-12-02T08:00:00+0100", mag=2.1),
                        rec(3, "2026-12-02T09:00:00+0100", mag=3.0),
                        rec(4, "2026-12-15T09:00:00+0100", mag=1.0)], T0)      # outside coverage
    ev.loc[ev.event_id == 3, "withdrawn_at"] = T0
    s = ap.daily_series(ev, [["2026-12-01", "2026-12-03"]])
    get = lambda sid: s[s.series_id == sid].set_index("timestamp").value.to_dict()
    day = lambda d: pd.Timestamp(d, tz="UTC")
    assert get("arso:potresi:event_count") == {day("2026-12-01"): 1, day("2026-12-02"): 1, day("2026-12-03"): 0}
    assert get("arso:potresi:felt_count") == {day("2026-12-01"): 1, day("2026-12-02"): 0, day("2026-12-03"): 0}
    assert get("arso:potresi:max_magnitude") == {day("2026-12-01"): 1.2, day("2026-12-02"): 2.1}


class _Resp:
    def __init__(self, js):
        self.content = json.dumps(js).encode()
        self._js = js

    def raise_for_status(self):
        pass

    def json(self):
        return self._js


class _Sess:
    def __init__(self, js):
        self.js = js

    def get(self, url, timeout=None):
        assert url == ap.URL
        return _Resp(self.js)


def test_run_twice_is_idempotent(monkeypatch):
    now = pd.Timestamp.now(tz="UTC")
    feed = [rec(10, (now - pd.Timedelta(days=d)).strftime("%Y-%m-%dT%H:%M:%S+0000"), mag=d / 10)
            for d in (1, 3, 20)]
    monkeypatch.setattr(ap, "get_session", lambda: _Sess(feed))
    for i, r in enumerate(feed):
        r["OBJECTID"] = 10 + i
    opts = default_options(ap.SPEC)
    assert ap.run("feed", opts) == ["daily"]
    first = ap.read_events()
    ap.run("feed", opts)
    ev = ap.read_events()
    assert len(ev) == 3 and ev.withdrawn_at.isna().all()
    assert (ev.sort_values("event_id").first_seen.values == first.sort_values("event_id").first_seen.values).all()
    cov = ap.read_coverage()
    assert len(cov) == 1
    files = list((ap.source_dir(ap.NAME) / "files" / "feed").rglob("*.json.gz"))
    assert len(files) >= 1
