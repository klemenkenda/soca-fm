"""plants_live on the poller base: polls, day tables with the names on disk, the old day tables,
the backup (offline)."""

import datetime as dt
import io
import json
import re
from pathlib import Path

import pandas as pd
import pytest

from soca_fm.ingest import cli, common, plants_live
from soca_fm.jobs import pull_backup

DEM = '<div class="elektrarna-list"><a href="#">HE Fala</a><p style="x">1.308,3 <span>'
NEK = (
    "Podatki osveženi: <b>19. 12. 2026 10:00</b> Stanje elektrarne <strong>Obratuje</strong>"
    '<span id="counter2"> 5500000</span>'
)


class Site:
    def __init__(self, pages=None):
        self.pages, self.asked = pages or {"dem": DEM, "nek": NEK}, []

    def get(self, url, **kw):
        feed = next(k for k, u in plants_live.URLS.items() if u == url)
        self.asked.append(feed)
        page = self.pages[feed]
        if isinstance(page, Exception):
            raise page
        return type("R", (), {"content": page.encode("utf-8"), "raise_for_status": lambda self: None})()


@pytest.fixture
def raw(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "RAW_DIR", tmp_path)
    monkeypatch.setattr(common, "PROVENANCE_DIR", tmp_path / "_prov")
    monkeypatch.delenv("SOCA_FM_NO_COMPACT", raising=False)
    return tmp_path / "plants_live"


def poller(when: str, pages=None) -> plants_live.Plants:
    p = plants_live.Plants(Site(pages))
    p.now = lambda: pd.Timestamp(when, tz="UTC")
    return p


def test_command_line_and_spec():
    (product,), opts = cli.parse_command(plants_live, ["--pages", "nek"])
    assert product == "pages" and opts.only == ("nek",)
    prod = plants_live.SPEC.product("pages")
    assert prod.job == "plants_live" and prod.critical and prod.hosts == ("sentinel", "atena")
    assert plants_live.run("pages", cli.parse_command(plants_live, ["--dry-run"])[1]) == []
    with pytest.raises(SystemExit):
        plants_live.run("pages", cli.parse_command(plants_live, ["--pages", "x"])[1])


def test_a_poll_is_staged_and_the_day_is_merged_under_the_old_names(raw):
    listed = Path(__file__).parent / "fixtures" / "raw_listing" / "plants_live.txt"
    on_disk = {n.split(".")[0] for n in listed.read_text(encoding="utf-8").split()}
    assert on_disk and all(re.fullmatch(r"(dem|nek)_\d{8}", n) for n in on_disk)

    # a day table the older code appended to (no column 'fetched'), then two polls of the new code
    old = pd.DataFrame(
        {"series_id": ["dem:he_fala:discharge"], "timestamp": [pd.Timestamp("2026-12-19 08:00", tz="UTC")], "value": [1.0]}
    )
    common.save_frame(old, "plants_live", "dem_20261219")
    assert poller("2026-12-19 10:15:00").run(once=True) == {"dem": 1, "nek": 2}
    assert poller("2026-12-19 10:30:00").run(once=True) == {"dem": 1, "nek": 2}
    staged = sorted(p.name for p in (raw / "_polls" / "20261219").glob("*.parquet"))
    assert staged == ["dem_101500.parquet", "dem_103000.parquet", "nek_101500.parquet", "nek_103000.parquet"]
    one = pd.read_parquet(raw / "_polls" / "20261219" / "dem_101500.parquet")
    assert one["timestamp"].iloc[0] == one["fetched"].iloc[0] == pd.Timestamp("2026-12-19 10:15", tz="UTC")

    poller("2026-12-20 00:00:05").run(once=True)  # the first poll of the next day merges the day before
    assert not (raw / "_polls" / "20261219").exists()
    dem = pd.read_parquet(common.out_path("plants_live", "dem_20261219"))
    assert list(dem["value"]) == [1.0, 1308.3, 1308.3]  # the old rows stay, every poll of the page is kept
    nek = pd.read_parquet(common.out_path("plants_live", "nek_20261219"))
    assert len(nek) == 2  # the page's own time: the same hour seen twice is kept once
    assert set(nek["timestamp"]) == {pd.Timestamp("2026-12-19 09:00", tz="UTC")}  # 10:00 local, winter
    assert {"dem_20261219", "nek_20261219"} <= on_disk


def test_metadata_says_where_the_time_comes_from_and_is_written_once(raw):
    poller("2026-12-19 10:15:00").run(once=True)
    lines = (raw / "series.jsonl").read_text(encoding="utf-8").splitlines()
    meta = {r["series_id"]: r for r in map(json.loads, lines)}
    assert meta["dem:he_fala:discharge"]["time_source"] == "fetch" and meta["nek:nek:operating"]["time_source"] == "feed"
    assert meta["dem:he_fala:discharge"]["region"] == "SI" and meta["dem:he_fala:discharge"]["lat"] == 46.5559
    before = (raw / "series.jsonl").stat().st_mtime_ns
    poller("2026-12-19 10:30:00").run(once=True)
    assert (raw / "series.jsonl").stat().st_mtime_ns == before


def test_one_page_failing_does_not_stop_the_other_and_both_failing_is_a_failure(raw, monkeypatch):
    p = poller("2026-12-19 10:15:00", {"dem": ConnectionError("down"), "nek": NEK})
    assert p.run(once=True) == {"dem": -1, "nek": 2}
    broken = poller("2026-12-19 10:30:00", {"dem": "<html>", "nek": "<html>"})
    monkeypatch.setattr(plants_live, "Plants", lambda: broken)
    with pytest.raises(RuntimeError):
        plants_live.run("pages", cli.parse_command(plants_live, [])[1])


def test_repeated_autumn_hour_is_winter_time():
    page = NEK.replace("19. 12. 2026 10:00", "25. 10. 2026 02:30")
    rows, _ = plants_live.parse_nek(page, pd.Timestamp("2026-10-25 02:00", tz="UTC"))
    assert rows[0][1] == pd.Timestamp("2026-10-25 01:30", tz="UTC")


def test_backup_on_the_older_code_fills_our_holes(raw, monkeypatch):
    """atena's day table (appended by the older code) -> the polls we miss, staged as ours."""
    for hhmm in ("10:00", "10:15", "11:15"):  # we miss 10:30, 10:45, 11:00
        poller(f"2026-12-19 {hhmm}:00", {"dem": DEM, "nek": NEK}).poll(["dem"], {"feeds": {}}, due_only=False)
    t = pd.date_range("2026-12-19 10:00", "2026-12-19 11:15", freq="15min", tz="UTC")
    theirs = pd.DataFrame({"series_id": "dem:he_fala:discharge", "timestamp": t, "value": range(len(t))})
    buf = io.BytesIO()
    theirs.to_parquet(buf, index=False)
    monkeypatch.setattr(pull_backup, "fetch", lambda paths: [(p, buf.getvalue()) for p in paths])
    now = dt.datetime(2026, 12, 19, 12, tzinfo=dt.UTC).timestamp()
    paths = ["plants_live/dem_20261219.parquet", "plants_live/_polls/20261219/dem_103000.parquet"]
    assert pull_backup.fill_plants(paths, now) == 3
    staged = sorted(p.name for p in (raw / "_polls" / "20261219").glob("dem_*.parquet"))
    assert staged == [f"dem_{x}00.parquet" for x in ("1000", "1015", "1030", "1045", "1100", "1115")]
    got = pd.read_parquet(raw / "_polls" / "20261219" / "dem_104500.parquet")
    assert got["fetched"].iloc[0] == pd.Timestamp("2026-12-19 10:45", tz="UTC") and got["value"].iloc[0] == 3
    assert pull_backup.fill_plants(paths, now) == 0  # nothing twice


def test_backup_on_the_poller_code_is_one_more_feed():
    assert pull_backup.parse("plants_live/_polls/20261219/dem_103000.parquet")[0] == "plants_live/_polls/dem"
    assert pull_backup.period("plants_live/_polls/dem") == 900
    assert not pull_backup._plants_day_table("plants_live/_polls/20261219/dem_103000.parquet")
    assert pull_backup._plants_day_table("plants_live/dem_20261219.parquet")
