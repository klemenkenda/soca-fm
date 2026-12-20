"""traffic on the connector contract; the NAP counters on the poller base (offline)."""
import gzip
import json
import re
from pathlib import Path

import pandas as pd
import pytest

from soca_fm.ingest import cli, common, traffic_si as T
from soca_fm.jobs import pull_backup as B

LISTED = {n.split(".")[0] for n in (Path(__file__).parent / "fixtures" / "raw_listing" / "traffic.txt")
          .read_text(encoding="utf-8").split()}


def answer(day="19.12.2026", hour="11:20", n=5):
    return {"features": [{"id": 7, "properties": {"stevci_datum": day, "stevci_ura": hour, "stevci_stev": n,
                                                  "stevci_hit": 88, "stevci_stat": 1}}]}


class Site:
    def __init__(self, *answers):
        self.answers, self.calls = list(answers), []

    def post(self, url, **kw):
        self.calls.append("token")
        return type("R", (), {"status_code": 200, "raise_for_status": lambda s: None,
                              "json": lambda s: {"access_token": "t", "expires_in": 3600}})()

    def get(self, url, **kw):
        self.calls.append("counters")
        a = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        status = a if isinstance(a, int) else 200
        return type("R", (), {"status_code": status, "content": json.dumps(a).encode(),
                              "raise_for_status": lambda s: None})()


@pytest.fixture
def raw(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "RAW_DIR", tmp_path)
    monkeypatch.setattr(common, "PROVENANCE_DIR", tmp_path / "_prov")
    monkeypatch.delenv("SOCA_FM_NO_COMPACT", raising=False)
    monkeypatch.setenv("NAP_USERNAME", "u")
    monkeypatch.setenv("NAP_PASSWORD", "p")
    return tmp_path / "traffic"


def poller(when, *answers):
    p = T.Counters(Site(*answers))
    p.now = lambda: pd.Timestamp(when, tz="UTC")
    return p


def test_commands_in_use_and_spec():
    assert cli.parse_command(T, [])[0] == ["pldp", "bikes"]
    products, opts = cli.parse_command(T, ["--what", "nap", "--loop-minutes", "15"])
    assert products == ["nap"] and opts.every == pd.Timedelta(minutes=15) and not opts.once
    nap = T.SPEC.product("nap")
    assert nap.mode == "poll" and nap.job == "traffic_nap" and nap.critical and nap.hosts == ("sentinel", "atena")
    assert T.run("nap", cli.parse_command(T, ["nap", "--dry-run"])[1]) == []


def test_polls_are_staged_raw_kept_and_the_day_merged_into_one_table(raw):
    old = {n for n in LISTED if n.startswith("nap_")}
    assert old and all(re.fullmatch(r"nap_\d{8}T\d{4}", n) for n in old)        # one table per poll, until now
    assert poller("2026-12-19 10:22:07", answer()).run(once=True) == {"nap": 2}
    assert poller("2026-12-19 10:37:02", answer(hour="11:35", n=9)).run(once=True) == {"nap": 2}
    assert sorted(p.name for p in (raw / "_polls" / "20261219").glob("*")) == ["nap_102207.parquet", "nap_103702.parquet"]
    kept = sorted(p.name for p in (raw / "files" / "nap" / "20261219").glob("*"))
    assert kept == ["counters_20261219T1022.geojson.gz", "counters_20261219T1037.geojson.gz"]      # names as before
    assert json.loads(gzip.decompress((raw / "files" / "nap" / "20261219" / kept[0]).read_bytes())) == answer()

    common.save_frame(pd.DataFrame({"series_id": ["x"], "timestamp": [pd.Timestamp("2026-12-18", tz="UTC")], "value": [1]}),
                      "traffic", "nap_20261218T1124")                            # a table of the older code
    poller("2026-12-20 00:00:30", answer("20.12.2026", "01:00")).run(once=True)
    day = pd.read_parquet(common.out_path("traffic", "nap_20261219"))
    assert not (raw / "_polls" / "20261219").exists() and "nap_20261219" not in LISTED
    veh = day[day.series_id == "nap:counter:7:veh_per_h"].sort_values("timestamp")
    assert list(veh["value"]) == [5, 9] and list(veh["quality_flag"]) == [1, 1]
    assert veh["timestamp"].iloc[0] == pd.Timestamp("2026-12-19 10:20", tz="UTC")           # 11:20 local, winter
    assert common.out_path("traffic", "nap_20261218T1124").exists()                         # untouched


def test_counter_time_in_the_repeated_hour_and_without_a_time():
    f = pd.Timestamp("2026-10-25 01:20", tz="UTC")                   # the second pass of 02:00-03:00
    df = T._parse_nap(answer("25.10.2026", "02:15"), f)
    assert set(df["timestamp"]) == {pd.Timestamp("2026-10-25 01:15", tz="UTC")}
    df = T._parse_nap(answer("25.10.2026", "02:15"), f - pd.Timedelta(hours=1))
    assert set(df["timestamp"]) == {pd.Timestamp("2026-10-25 00:15", tz="UTC")}
    df = T._parse_nap({"features": [{"id": 1, "properties": {"stevci_stev": 3}}]}, f)
    assert list(df["timestamp"]) == [f]


def test_login_again_on_401_and_a_refusal_is_an_error(raw):
    p = poller("2026-12-19 10:22:07", 401, answer())
    assert p.run(once=True) == {"nap": 2} and p.session.calls == ["token", "counters", "token", "counters"]
    assert poller("2026-12-19 10:40:00", 403).run(once=True) == {"nap": -1}


def test_backup_in_either_layout_is_one_feed():
    t = B.parse("traffic/nap_20261219T1030.parquet")[1]
    assert B.parse("traffic/_polls/20261219/nap_103000.parquet") == ("traffic/_polls/nap", t)
    old = [f"traffic/nap_20261219T{h:02d}10.parquet" for h in range(8, 13)]        # the backup on the older code
    ours = [f"traffic/_polls/20261219/nap_{x}.parquet" for x in ("080000", "081500", "083000", "110000", "111500")]
    assert B.choose(old, ours, t + 45 * 60) == [old[1], old[2]]
    new = [f"traffic/_polls/20261219/nap_{h:02d}1000.parquet" for h in range(8, 13)]
    assert B.choose(old + new, ours, t + 45 * 60) == [new[1], new[2]]              # both there: the poll, once
    ours_old = [f"traffic/nap_20261219T{x}.parquet" for x in ("0800", "0815", "0830", "1100", "1115")]
    assert B.choose(new, ours_old, t + 45 * 60) == [new[1], new[2]]


def test_the_counters_are_described_from_the_feed(raw):
    """Each poll's answer says where a counter is; the position comes in the old national grid."""
    full = {"features": [{"geometry": {"type": "Point", "coordinates": [467134.0, 102722.0]}, "properties": {
        "id": "1001-11", "stevci_lokacija": "1001", "stevci_lokacijaOpis": "R Zadobrova(MB-LJsev)",
        "stevci_cestaOpis": "AC-A1", "stevci_odsek": "0146", "stevci_stacionaza": "678", "stevci_smerOpis": "MB-LJsev",
        "stevci_pasOpis": "(v)", "stevci_regija": "ACB Ljubljana", "stevci_geoX": "467134", "stevci_geoY": "102722",
        "stevci_vmax": "100", "stevci_datum": "19/12/2026", "stevci_ura": "11:20:00", "stevci_stev": "168",
        "stevci_hit": "91", "stevci_gap": "22,2", "stevci_occ": "14", "stevci_stat": "1"}}]}
    assert poller("2026-12-19 10:22:07", full).run(once=True) == {"nap": 4}
    recs = {r["series_id"]: r for r in map(json.loads, (raw / "series.jsonl").read_text(encoding="utf-8").splitlines())}
    assert sorted(recs) == [f"nap:counter:1001-11:{v}" for v in ("gap_s", "occupancy_x10", "speed_kmh", "veh_per_h")]
    r = recs["nap:counter:1001-11:speed_kmh"]
    assert (r["station_id"], r["station_name"], r["variable"], r["unit"], r["period"]) == (
        "counter-1001", "R Zadobrova(MB-LJsev)", "speed_kmh", "km/h", "5 minutes")
    assert r["lat"] == pytest.approx(46.06786, abs=1e-5) and r["lon"] == pytest.approx(14.570367, abs=1e-5)
    assert "3912" in r["coord_source"]
    assert (r["road"], r["direction"], r["lane"], r["lane_id"], r["vmax_kmh"]) == ("AC-A1", "MB-LJsev", "(v)", "1001-11", 100)


def test_an_answer_that_cannot_be_described_is_still_stored(raw, monkeypatch):
    monkeypatch.setattr(T, "counters_meta", lambda gj: 1 / 0)
    assert poller("2026-12-19 10:22:07", answer()).run(once=True) == {"nap": 2}
    assert list((raw / "_polls" / "20261219").glob("nap_*.parquet"))


def test_a_counter_without_a_position_is_described_without_one(raw):
    assert [(m.series_id, m.lat, m.station_id) for m in T.counters_meta(answer())] == [
        ("nap:counter:7:veh_per_h", None, "counter-7"), ("nap:counter:7:speed_kmh", None, "counter-7")]


def test_both_national_grids():
    from soca_fm.ingest.geo import grid_to_wgs84

    lat, lon = grid_to_wgs84([102722], [467134], old=True)     # NAP counter 1001-11, published in both systems
    assert lat[0] == pytest.approx(46.06786, abs=1e-5) and lon[0] == pytest.approx(14.570367, abs=1e-5)
    lat2, lon2 = grid_to_wgs84([102722 + 485], [467134 - 370], old=False)   # the new grid is shifted by about this much
    assert lat2[0] == pytest.approx(lat[0], abs=2e-4) and lon2[0] == pytest.approx(lon[0], abs=2e-4)
