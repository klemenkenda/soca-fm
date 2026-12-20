import datetime as dt

from soca_fm.ingest import eles_slovenija as es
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
