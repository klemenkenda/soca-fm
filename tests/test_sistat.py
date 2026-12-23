"""D-162: the job sistat_refresh fetches only the tables that the office updated since our copy."""

import datetime as dt
import json
import os

import pandas as pd
import pytest

from soca_fm.ingest import cli, common, sistat


class Office:
    """The list of tables and the tables, as the site of the office answers."""

    def __init__(self):
        self.updated = {"A1": "2026-12-15T10:30:00", "B2": "2026-12-15T10:30:00"}
        self.values = {"A1": [1, 2, 3], "B2": [1, 2, 3]}
        self.asked: list[str] = []
        self.broken: set[str] = set()

    def answer(self, body, status=200):
        r = type("R", (), {"status_code": status, "text": "", "json": lambda s: body})()
        r.raise_for_status = lambda: None
        return r

    def get(self, url, **kw):
        self.asked.append("list")
        return self.answer([{"id": f"{t}.px", "type": "t", "text": t, "updated": u} for t, u in self.updated.items()])

    def post(self, url, **kw):
        table = url.rsplit("/", 1)[-1].removesuffix(".px")
        self.asked.append(table)
        if table in self.broken:
            return self.answer({}, 500)
        months = [f"2026M{i + 1:02d}" for i in range(len(self.values[table]))]
        index = {m: i for i, m in enumerate(months)}
        return self.answer(
            {
                "label": table,
                "id": ["MESEC"],
                "size": [len(months)],
                "role": {"time": ["MESEC"]},
                "dimension": {"MESEC": {"category": {"index": index}}},
                "value": self.values[table],
            }
        )


@pytest.fixture
def office(tmp_path, monkeypatch):
    for name in ("RAW_DIR", "CACHE_DIR", "PROVENANCE_DIR"):
        monkeypatch.setattr(common, name, tmp_path / name)
    o = Office()
    monkeypatch.setattr(sistat, "get_session", lambda: o)
    monkeypatch.setattr(sistat, "RateLimiter", lambda s: common.RateLimiter(0))
    monkeypatch.setattr(sistat, "DEFAULT_TABLES", {"A1": "", "B2": ""})
    sistat.run("tables", cli.parse_command(sistat, [])[1])
    for t in "A1", "B2":  # fetched on 18 December
        at = dt.datetime(2026, 12, 18, 3).timestamp()
        os.utime(common.out_path("sistat", t), (at, at))
    o.asked.clear()
    return o


def refresh(office, day, *args):
    office.asked.clear()
    products, opts = cli.parse_command(sistat, ["refresh", *args])
    assert products == ["refresh"] or products == ("refresh",)
    opts.today = dt.date.fromisoformat(day)
    return sistat.run("refresh", opts)


def held(table):
    return pd.read_parquet(common.out_path("sistat", table))["value"].tolist()


def test_the_default_run_stays_the_download():
    assert list(cli.parse_command(sistat, [])[0]) == ["tables"]


def test_only_updated_tables_are_fetched(office):
    assert refresh(office, "2026-12-24") == [] and office.asked == ["list"]
    office.updated["A1"], office.values["A1"] = "2027-01-08T10:30:00", [1, 5, 3, 4]
    assert refresh(office, "2027-01-10") == ["A1"] and office.asked == ["list", "A1"]
    assert held("A1") == [1, 5, 3, 4]  # the corrected month too
    assert refresh(office, "2027-01-17") == [] and office.asked == ["list"]


def test_a_copy_older_than_the_first_check_is_fetched(office):
    office.updated["B2"] = "2026-12-19T10:30:00"
    assert refresh(office, "2026-12-24") == ["B2"]


def test_a_failure_shows_and_the_office_is_asked_again_the_next_day(office):
    office.updated.update(A1="2027-01-08T10:30:00", B2="2027-01-08T10:30:00")
    office.broken.add("A1")
    with pytest.raises(RuntimeError, match="A1"):
        refresh(office, "2027-01-10")
    assert office.asked == ["list", "A1", "B2"]  # the other table came
    office.broken.clear()
    with pytest.raises(RuntimeError, match="A1"):
        refresh(office, "2027-01-10")
    assert office.asked == []
    assert refresh(office, "2027-01-11") == ["A1"] and office.asked == ["list", "A1"]


def test_a_table_gone_from_the_list_fails_the_run(office):
    del office.updated["B2"]
    with pytest.raises(RuntimeError, match="B2: not in the list"):
        refresh(office, "2026-12-24")
    assert held("B2") == [1, 2, 3]


@pytest.mark.parametrize("came", ([], [9]))
def test_a_table_that_shrank_does_not_replace_ours(office, came):
    office.updated["A1"], office.values["A1"] = "2027-01-08T10:30:00", came
    with pytest.raises(RuntimeError, match="A1"):
        refresh(office, "2027-01-10")
    assert held("A1") == [1, 2, 3]
    empty = common.source_dir("sistat") / "_empty"
    assert not empty.exists() or not list(empty.iterdir())
    if came:
        assert "A1" in refresh(office, "2027-01-10", "--force")
        assert held("A1") == [9]


def test_a_dry_run_asks_nothing(office):
    assert refresh(office, "2027-01-10", "--dry-run") == [] and office.asked == []
    assert not (common.source_dir("sistat") / "_asked").exists()


def test_the_state_is_kept_by_table(office):
    refresh(office, "2026-12-24")
    state = json.loads((common.source_dir("sistat") / "_asked" / "updated.json").read_text("utf-8"))
    assert state == {"updated": office.updated, "day": "2026-12-24", "error": None}
