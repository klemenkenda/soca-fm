import argparse

from soca_fm.ingest import eles_slovenija as es


def test_decode_repeats_nulls_and_dictionary():
    ds = {"ValueDicts": {"D0": ["a", "b"]}, "PH": [{"DM0": [
        {"S": [{"N": "G0"}, {"N": "G1", "DN": "D0"}, {"N": "M0"}], "C": [1, 0, "2.5"]},
        {"C": [1, 3], "R": 1}, {"C": [2], "R": 2, "Ø": 4}]}]}
    assert es.decode(ds, 3) == [[1, "a", "2.5"], [1, "b", 3], [2, "b", None]]


def test_plan_covers_every_day_once():
    plan = [p for p in es._plan(argparse.Namespace(start="2023-01-01", end="2023-03-10")) if p[0] == "consumption"]
    assert [p[1] for p in plan] == ["consumption_2023_01", "consumption_2023_02", "consumption_2023_03"]
    assert str(plan[0][2]) == "2022-12-31" and str(plan[-1][3]) == "2023-03-11"
    assert all(x[3] == y[2] for x, y in zip(plan, plan[1:]))
