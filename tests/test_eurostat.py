"""D-162: the job eurostat_refresh fetches only the datasets updated since our copy."""

import datetime as dt
import os

import pandas as pd
import pytest

from soca_fm.ingest import cli, common, eurostat

HEAD = (
    '"title"\t"code"\t"type"\t"last update of data"\t"last table structure change"\t"data start"\t"data end"\t"values"'
)


class Eurostat:
    """The table of contents and the datasets, as the site answers."""

    def __init__(self):
        self.updated = {"a_m": "15.12.2026", "b_m": "18.12.2026"}
        self.values = {"a_m": [1, 2, 3], "b_m": [1, 2, 3]}
        self.asked: list[str] = []

    def get(self, url, params=None, **kw):
        r = type("R", (), {"raise_for_status": lambda s: None})()
        if url == eurostat.CONTENTS:
            self.asked.append("list")
            rows = [HEAD, '"Database by themes"\t"data"\t"folder"\t" "\t" "\t" "\t" "\t']
            for ds, day in self.updated.items():
                rows += [f'"    Title"\t"{ds}"\t"dataset"\t"{day}"\t"01.12.2026"\t"2026-01"\t"2026-11"\t3'] * 2
            r.content = ("\ufeff" + "\r\n".join(rows) + "\r\n").encode()
            return r
        ds = url.rsplit("/", 1)[-1]
        self.asked.append(ds)
        assert not [p for p in params if p[0] == "sinceTimePeriod"]  # always the whole dataset
        months = {f"2026-{i + 1:02d}": i for i in range(len(self.values[ds]))}
        body = {
            "label": ds,
            "id": ["geo", "time"],
            "size": [1, len(months)],
            "dimension": {"geo": {"category": {"index": {"SI": 0}}}, "time": {"category": {"index": months}}},
            "value": self.values[ds],
        }
        r.json = lambda: body
        return r


@pytest.fixture
def site(tmp_path, monkeypatch):
    for name in ("RAW_DIR", "CACHE_DIR", "PROVENANCE_DIR"):
        monkeypatch.setattr(common, name, tmp_path / name)
    s = Eurostat()
    monkeypatch.setattr(eurostat, "get_session", lambda: s)
    monkeypatch.setattr(eurostat, "RateLimiter", lambda n: common.RateLimiter(0))
    monkeypatch.setattr(eurostat, "DEFAULT_DATASETS", {"a_m": "", "b_m": ""})
    eurostat.run("datasets", cli.parse_command(eurostat, [])[1])
    for ds in "a_m", "b_m":  # fetched on 18 December
        at = dt.datetime(2026, 12, 18, 3).timestamp()
        os.utime(common.out_path("eurostat", ds), (at, at))
    s.asked.clear()
    return s


def refresh(site, day, *args):
    site.asked.clear()
    opts = cli.parse_command(eurostat, ["refresh", *args])[1]
    opts.today = dt.date.fromisoformat(day)
    return eurostat.run("refresh", opts)


def held(ds):
    return pd.read_parquet(common.out_path("eurostat", ds))["value"].tolist()


def test_the_default_run_stays_the_download():
    assert list(cli.parse_command(eurostat, [])[0]) == ["datasets"]


def test_only_updated_datasets_are_fetched(site):
    site.values["b_m"] = [1, 5, 3, 4]
    assert refresh(site, "2026-12-24") == ["b_m"]  # updated on the very day of our copy, perhaps after it
    assert site.asked == ["list", "b_m"] and held("b_m") == [1, 5, 3, 4]
    assert refresh(site, "2026-12-31") == [] and site.asked == ["list"]


def test_a_dataset_updated_today_is_fetched_once_more(site):
    refresh(site, "2026-12-24")
    site.updated["a_m"] = "31.12.2026"
    assert refresh(site, "2026-12-31") == ["a_m"]
    assert refresh(site, "2027-01-07") == ["a_m"]
    assert refresh(site, "2027-01-14") == []


def test_one_that_shrank_or_is_gone_fails_the_run_and_ours_stays(site):
    site.updated = {"b_m": "22.12.2026"}
    site.values["b_m"] = [9]
    with pytest.raises(RuntimeError, match="a_m: not in the list.*b_m: "):
        refresh(site, "2026-12-24")
    assert held("a_m") == held("b_m") == [1, 2, 3]
    with pytest.raises(RuntimeError, match="a_m"):
        refresh(site, "2026-12-24")
    assert site.asked == []  # not again on the same day


def test_a_changed_table_of_contents_is_an_error_and_not_a_list_without_datasets(site):
    with pytest.raises(KeyError):
        eurostat.contents('"title"\t"code"\t"type"\t"updated"\n"x"\t"a_m"\t"dataset"\t"22.12.2026"\n')
