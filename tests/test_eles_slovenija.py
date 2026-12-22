import datetime as dt
import json
import os

import pandas as pd

from soca_fm.ingest import eles_slovenija as es
from soca_fm.ingest import common
from soca_fm.ingest.contract import default_options


def test_decode_repeats_nulls_and_dictionary():
    ds = {"ValueDicts": {"D0": ["a", "b"]}, "PH": [{"DM0": [
        {"S": [{"N": "G0"}, {"N": "G1", "DN": "D0"}, {"N": "M0"}], "C": [1, 0, "2.5"]},
        {"C": [1, 3], "R": 1}, {"C": [2], "R": 2, "Ø": 4}]}]}
    assert es.decode(ds, 3) == [[1, "a", "2.5"], [1, "b", 3], [2, "b", None]]


def test_plan_covers_every_day_once():
    opts = default_options(es.SPEC, start=dt.date(2023, 1, 1), end=dt.date(2023, 3, 10), only=("consumption",))
    plan = es.plan("data", opts)
    assert [c.name for c in plan] == ["consumption_2023_01", "consumption_2023_02", "consumption_2023_03"]
    windows = [c.item[1:] for c in plan]       # UTC days [from, until)
    assert str(windows[0][0]) == "2022-12-31" and str(windows[-1][1]) == "2023-03-11"
    assert all(x[1] == y[0] for x, y in zip(windows, windows[1:]))
    assert [c.open for c in plan] == [True, True, True]      # the last four months are open


def test_plan_closes_old_months_and_has_installed():
    plan = es.plan("data", default_options(es.SPEC, today=dt.date(2026, 12, 20)))
    by = {c.name: c for c in plan}
    assert not by["consumption_2026_08"].open and by["consumption_2026_09"].open and by["production_2026_12"].open
    assert by["installed"].open and len(plan) == 2 * 48 + 1


def fake_run(monkeypatch, tmp_path, **opts):
    """A run without the network: (names written, what was asked)."""
    asked = []

    def values(rep, dataset, a, b):
        asked.append((dataset, a, b))
        return pd.DataFrame({"series_id": ["x"], "timestamp": [pd.Timestamp(a, tz="UTC")], "value": [1.0]})

    monkeypatch.setattr(common, "source_dir", lambda source: tmp_path)
    monkeypatch.setattr(es, "Report", object)
    monkeypatch.setattr(es, "write_series_meta", lambda *a: None)
    monkeypatch.setattr(es, "quarter_hours", values)
    given = {"today": dt.date(2026, 12, 22), "only": ("consumption",), **opts}
    return es.run("data", default_options(es.SPEC, **given)), asked


def test_a_run_takes_the_last_two_days_and_the_open_months_once_a_day(monkeypatch, tmp_path):
    first, _ = fake_run(monkeypatch, tmp_path)
    assert "consumption_2026_12" in first and "recent_consumption" not in first      # the month has them
    names, asked = fake_run(monkeypatch, tmp_path)
    assert names == ["recent_consumption"]
    assert asked == [("consumption", dt.date(2026, 12, 21), dt.date(2026, 12, 23))]
    old = (dt.datetime.now() - dt.timedelta(hours=21)).timestamp()
    for p in tmp_path.glob("consumption_*"):
        os.utime(p, (old, old))
    assert fake_run(monkeypatch, tmp_path)[0] == [f"consumption_2026_{m:02d}" for m in (9, 10, 11, 12)]


def test_a_run_for_given_days_leaves_the_last_days_alone(monkeypatch, tmp_path):
    fake_run(monkeypatch, tmp_path)
    names, _ = fake_run(monkeypatch, tmp_path, start=dt.date(2026, 11, 1), end=dt.date(2026, 11, 30))
    assert not any(n.startswith("recent") for n in names)


def test_the_address_of_the_report_is_remembered_for_a_day_and_found_again_when_a_query_fails(monkeypatch, tmp_path):
    found, bad = [], []

    def find(self):
        found.append(1)
        self.remembered = False
        self.sess.headers["X-PowerBI-ResourceKey"] = "k"

    def query(self, *a):
        if bad and self.remembered:
            raise RuntimeError("Power BI query failed")
        return [["row"]]

    monkeypatch.setattr(common, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(es.Report, "_find", find)
    monkeypatch.setattr(es.Report, "_query", query)

    def remember(hours):
        when = dt.datetime.now().timestamp() - hours * 3600
        text = json.dumps({"found": when, "api": "https://x.test", "model": 7, "key": "k"})
        (tmp_path / "eles_report.json").write_text(text, encoding="utf-8")

    es.Report()
    assert len(found) == 1
    remember(1)
    rep = es.Report()
    assert (rep.api, rep.model, len(found)) == ("https://x.test", 7, 1) and rep.query({}, []) == [["row"]]
    bad.append(1)
    assert rep.query({}, []) == [["row"]] and len(found) == 2
    remember(21)
    es.Report()
    assert len(found) == 3
