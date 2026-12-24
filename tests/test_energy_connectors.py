"""jao, entsog, gie and entsoe on the connector contract: plans, open chunks, secrets, failures (offline)."""
import datetime as dt
import logging
import os

import pandas as pd
import pytest

from soca_fm.ingest import common, entsoe, entsog, gie, jao
from soca_fm.ingest.contract import default_options
from soca_fm.semantics import lookup


class Resp:
    def __init__(self, status=200, text="", content=b"", js=None):
        self.status_code, self.text, self.content, self._js = status, text, content, js or {}
        self.ok = status < 400

    def json(self):
        return self._js

    def raise_for_status(self):
        if not self.ok:
            raise RuntimeError(f"HTTP {self.status_code}")


class Fake:
    def __init__(self, *answers):
        self.answers, self.calls = list(answers), []

    def request(self, method, url, **kw):
        self.calls.append((url, kw))
        return self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]


def opts(mod, **kw):
    return default_options(mod.SPEC, today=dt.date(2026, 12, 20), **kw)


def test_jao_month_is_open_for_five_days_after_its_end():
    o = opts(jao, only=("lta",), start=dt.date(2026, 10, 1))
    assert [(c.name, c.open) for c in jao.plan("datasets", o)] == [
        ("lta_2026_10", False), ("lta_2026_11", False), ("lta_2026_12", True)]
    o = opts(jao, only=("lta",), start=dt.date(2026, 10, 1), end=dt.date(2026, 11, 30))
    assert [c.open for c in jao.plan("datasets", o)] == [False, True]      # 30 Nov is within five days of the end
    assert jao.plan("datasets", opts(jao, only=("lta",)))[0].start == dt.date(2022, 6, 8)


def test_entsog_years_and_the_last_two_are_open():
    plan = entsog.plan("flows", opts(entsog))
    assert [c.name for c in plan] == [f"physical_flow_{y}" for y in range(2021, 2027)]
    assert [c.open for c in plan] == [False] * 4 + [True] * 2
    assert plan[0].start == dt.date(2021, 12, 22) and plan[-1].end == dt.date(2026, 12, 20)


def test_gie_plan_by_platform_zone_and_year():
    names = [c.name for c in gie.plan("daily", opts(gie, only=("alsi",), start=dt.date(2025, 1, 1)))]
    assert names == [f"alsi_{z}_{y}" for z in ("HR", "IT", "EU") for y in (2025, 2026)]
    assert gie.plan("daily", opts(gie, only=("agsi",)))[0].name == "agsi_AT_2011"
    assert gie.plan("daily", opts(gie, only=("alsi",)))[0].name == "alsi_HR_2012"


def test_entsoe_all_and_default_queries():
    default = {c.item[0] for c in entsoe.plan("queries", opts(entsoe))}
    every = {c.item[0] for c in entsoe.plan("queries", opts(entsoe, only=("all",)))}
    assert "gen_units" not in default and "gen_units" in every and default < every


# ---------------------------------------------------------------- tomorrow, for what is published the day before
class DayAhead:
    """ENTSO-E with made-up numbers: whole market days (midnight to midnight here) that touch the time asked for,
    those of tomorrow included, later ones not yet."""

    def __init__(self, today):
        self.last, self.asked = today + dt.timedelta(days=1), []

    def request(self, method, url, params=None, **kw):
        a, b = (pd.Timestamp(params[k], tz="UTC") for k in ("periodStart", "periodEnd"))
        self.asked.append((params["documentType"], params.get("processType"), a, b))
        days = pd.date_range(a.date() - dt.timedelta(days=2), b.date() + dt.timedelta(days=1)).date
        out = ""
        for d in days:
            lo, hi = (pd.Timestamp(x, tz="Europe/Ljubljana").tz_convert("UTC") for x in (d, d + dt.timedelta(days=1)))
            if d <= self.last and lo < b and hi > a:
                out += (
                    f"<TimeSeries><Period><timeInterval><start>{lo:%Y-%m-%dT%H:%MZ}</start><end>{hi:%Y-%m-%dT%H:%MZ}</end>"
                    "</timeInterval><resolution>PT60M</resolution><Point><position>1</position><price.amount>1</price.amount>"
                    "</Point></Period></TimeSeries>"
                )
        text = f'<D xmlns="urn:x">{out}</D>'
        return Resp(200, text=text, content=text.encode()) if out else Resp(400, text="No matching data found")


@pytest.mark.parametrize(
    ("today", "hours"),  # of tomorrow: 23 and 25 on the days when the clock changes
    [("2026-12-23", 24), ("2026-12-31", 24), ("2027-01-01", 24), ("2027-03-27", 23), ("2027-03-28", 24), ("2026-10-24", 25), ("2026-10-25", 24)],
)
def test_entsoe_brings_the_price_to_the_end_of_tomorrow(monkeypatch, tmp_path, today, hours):
    today = dt.date.fromisoformat(today)
    monkeypatch.setattr(common, "RAW_DIR", tmp_path)
    monkeypatch.setattr(entsoe, "get_secret", lambda name: "T")
    monkeypatch.setattr(entsoe, "RateLimiter", lambda seconds: None)
    monkeypatch.setattr(entsoe, "write_series_meta", lambda source, found: None)
    fake = DayAhead(today)
    monkeypatch.setattr(entsoe, "get_session", lambda: fake)
    o = default_options(entsoe.SPEC, today=today, only=("price_day_ahead",), start=dt.date(today.year, 1, 1) - dt.timedelta(days=60))
    written = entsoe.run("queries", o)
    ts = pd.concat([pd.read_parquet(common.out_path("entsoe", n)) for n in written])["timestamp"].dt.tz_convert("Europe/Ljubljana")
    tomorrow = today + dt.timedelta(days=1)
    assert ts.max() == pd.Timestamp(tomorrow, tz="Europe/Ljubljana") + pd.Timedelta(hours=hours - 1)
    assert (ts[ts.dt.date == tomorrow].drop_duplicates()).size == hours
    assert f"price_day_ahead_{tomorrow.year}" in written


def test_entsoe_only_what_is_known_the_day_before_reaches_into_tomorrow():
    def ends(**kw):
        plan = entsoe.plan("queries", opts(entsoe, only=("all",), start=dt.date(2026, 1, 1), **kw))
        return {(c.item[0], c.item[4]): c.end for c in plan}

    ahead = {k for k, end in ends().items() if end == dt.date(2026, 12, 21)}
    zones = {("price_day_ahead", z.lower()) for z in entsoe.NEIGHBOURS}
    assert ahead == zones | {(q, "si") for q in entsoe.DAY_AHEAD}
    assert {end for k, end in ends().items() if k not in ahead} == {dt.date(2026, 12, 19)}
    # who names an end gets that end
    assert set(ends(end=dt.date(2026, 12, 10)).values()) == {dt.date(2026, 12, 10)}


def test_entsoe_at_the_turn_of_the_year(monkeypatch, tmp_path):
    monkeypatch.setattr(common, "RAW_DIR", tmp_path)

    def parts(today, query="price_day_ahead"):
        o = default_options(entsoe.SPEC, today=today, only=(query,), start=dt.date(2025, 1, 1))
        return [(c.name.rsplit("_", 1)[1], c.start, c.end, c.open) for c in entsoe.plan("queries", o)]

    first, last = dt.date(2026, 1, 1), dt.date(2026, 12, 31)
    new = dt.date(2027, 1, 1)
    assert parts(last)[1:] == [("2026", first, last, True), ("2027", new, new, True)]
    assert parts(last, "load_actual")[1:] == [("2026", first, dt.date(2026, 12, 30), True)]
    # the old year stays open as long as before, whatever tomorrow holds, and is then whole (D-135)
    for query in ("price_day_ahead", "load_actual"):
        is_open = {d: parts(new + dt.timedelta(days=d), query)[1][3] for d in range(15)}
        assert [d for d, still in is_open.items() if still] == list(range(10)), query
    # the first of January is asked again on every run, also when 31 December found nothing of it
    monkeypatch.setattr(entsoe, "get_secret", lambda name: "T")
    monkeypatch.setattr(entsoe, "RateLimiter", lambda seconds: None)
    monkeypatch.setattr(entsoe, "get_session", lambda: Fake(Resp(400, text="No matching data found")))
    entsoe.run("queries", default_options(entsoe.SPEC, today=last, only=("price_day_ahead",), start=first))
    assert not (tmp_path / "entsoe" / "_empty" / "price_day_ahead_2027").exists()


def test_entsoe_token_never_logged_and_401_fails_the_run(monkeypatch, tmp_path, caplog):
    monkeypatch.setattr(common, "RAW_DIR", tmp_path)
    monkeypatch.setattr(entsoe, "get_secret", lambda name: "TOKEN123")
    fake = Fake(Resp(401, text="Unauthorized"))
    monkeypatch.setattr(entsoe, "get_session", lambda: fake)
    caplog.set_level(logging.DEBUG)
    with pytest.raises(RuntimeError, match="authentication"):
        entsoe.run("queries", opts(entsoe, only=("load_actual",), start=dt.date(2024, 1, 1)))
    assert len(fake.calls) == 1 and fake.calls[0][1]["params"]["securityToken"] == "TOKEN123"
    assert "TOKEN123" not in caplog.text


def test_entsoe_no_matching_data_marks_closed_chunks_empty(monkeypatch, tmp_path):
    monkeypatch.setattr(common, "RAW_DIR", tmp_path)
    monkeypatch.setattr(entsoe, "get_secret", lambda name: "T")
    monkeypatch.setattr(entsoe, "get_session", lambda: Fake(Resp(400, text="No matching data found")))
    names = entsoe.run("queries", opts(entsoe, only=("load_actual",), start=dt.date(2024, 1, 1)))
    assert names == []
    assert (tmp_path / "entsoe" / "_empty" / "load_actual_2024").exists()
    assert not (tmp_path / "entsoe" / "_empty" / "load_actual_2026").exists()      # the open year


LOAD = """<GL_MarketDocument xmlns="urn:x"><TimeSeries><outBiddingZone_Domain.mRID>Z</outBiddingZone_Domain.mRID>
<Period><timeInterval><start>2022-01-01T00:00Z</start><end>2022-01-01T02:00Z</end></timeInterval>
<resolution>PT60M</resolution><Point><position>1</position><quantity>10</quantity></Point>
<Point><position>2</position><quantity>20</quantity></Point></Period></TimeSeries></GL_MarketDocument>"""


class ByZone:
    """Answers with a made-up load, and with nothing for Italy North."""

    def __init__(self):
        self.asked = []

    def request(self, method, url, params, **kw):
        zone = next(cc for cc, eic in entsoe.NEIGHBOURS.items() if eic == params["outBiddingZone_Domain"])
        self.asked.append((zone, params["periodStart"][:4]))
        if zone == "IT_NORD":
            return Resp(400, text="No matching data found")
        return Resp(200, content=LOAD.replace("2022-", params["periodStart"][:4] + "-").encode())


def test_entsoe_load_of_the_neighbours_from_2022_and_a_zone_without_any(monkeypatch, tmp_path):
    monkeypatch.setattr(common, "RAW_DIR", tmp_path)
    monkeypatch.setattr(entsoe, "get_secret", lambda name: "T")
    monkeypatch.setattr(entsoe, "RateLimiter", lambda seconds: None)
    metas = []
    monkeypatch.setattr(entsoe, "write_series_meta", lambda source, found: metas.extend(found))

    def asked(**kw):
        fake = ByZone()
        monkeypatch.setattr(entsoe, "get_session", lambda: fake)
        entsoe.run("queries", opts(entsoe, only=("load_neighbours",), **kw))
        return fake.asked

    first = asked()
    assert len(first) == 20 and {y for _, y in first} == {"2022", "2023", "2024", "2025", "2026"}
    d = pd.read_parquet(common.out_path("entsoe", "load_actual_at_2022"))
    assert d["series_id"].unique().tolist() == ["entsoe:at:load_actual"] and d["value"].tolist() == [10, 20]
    m = next(m for m in metas if m.series_id == "entsoe:at:load_actual")
    assert (m.extra["region"], m.extra["dataset"]) == ("AT", "load_neighbours")
    row = lookup("entsoe", {"series_id": m.series_id, **m.extra})
    assert row["long_name"] == "Total load (AT)" and row["valid_max"] == 60000
    assert lookup("entsoe", {"series_id": "entsoe:si:load_actual", "dataset": "load_actual"})["valid_max"] == 5000

    for f in (tmp_path / "entsoe").glob("load_actual_*_2026.parquet"):  # a day later
        os.utime(f, (f.stat().st_mtime - 90000,) * 2)
    empty = tmp_path / "entsoe" / "_empty_open" / "load_actual_it_nord_2026"
    os.utime(empty, (empty.stat().st_mtime - 90000,) * 2)
    assert asked() == [("AT", "2026"), ("HR", "2026"), ("HU", "2026")]     # Italy North is left alone
    os.utime(empty, (empty.stat().st_mtime - 31 * 86400,) * 2)
    assert asked() == [("IT_NORD", "2026")]                                 # and asked again after 30 days


def test_entsog_busy_is_an_error_after_eight_tries(monkeypatch, tmp_path):
    waits = []
    monkeypatch.setattr(common, "RAW_DIR", tmp_path)
    fake = Fake(Resp(503))
    real = entsog.http.fetch
    monkeypatch.setattr(entsog.http, "fetch", lambda *a, **k: real(*a, **{**k, "sleep": waits.append}))
    with pytest.raises(RuntimeError, match="still busy"):
        entsog.fetch(fake, "Physical Flow", dt.date(2026, 1, 1), dt.date(2026, 1, 2))
    assert len(fake.calls) == 8 and waits == [15 * n for n in range(1, 8)]


def test_entsog_plans_on_29_february():
    from soca_fm.ingest.contract import default_options
    plan = entsog.plan("flows", default_options(entsog.SPEC, today=dt.date(2028, 2, 29)))
    assert plan[0].start == dt.date(2023, 3, 3) and plan[-1].end == dt.date(2028, 2, 29)
    plan = entsog.plan("flows", default_options(entsog.SPEC, today=dt.date(2026, 12, 20)))
    assert plan[0].start == dt.date(2021, 12, 22)                 # any other day: as before


# ------------------------------------------------------------------ ENTSO-E every hour (D-177); made-up values
def curve(tag, start, values, minutes=60):
    a = dt.datetime.fromisoformat(start)
    b = a + dt.timedelta(minutes=minutes * len(values))
    pts = "".join(f"<Point><position>{i}</position><quantity>{v}</quantity></Point>" for i, v in enumerate(values, 1))
    return (f"<TimeSeries>{tag}<Period><timeInterval><start>{a:%Y-%m-%dT%H:%MZ}</start><end>{b:%Y-%m-%dT%H:%MZ}</end></timeInterval>"
            f"<resolution>PT{minutes}M</resolution>{pts}</Period></TimeSeries>")


def document(*series):
    text = '<GL_MarketDocument xmlns="urn:x">' + "".join(series) + "</GL_MarketDocument>"
    return Resp(text=text, content=text.encode())


def line_out(end, status="A05"):
    text = (f'<Unavailability_MarketDocument xmlns="urn:x"><docStatus><value>{status}</value></docStatus><TimeSeries><businessType>A53</businessType>'
            "<start_DateAndOrTime.date>2026-12-22</start_DateAndOrTime.date><start_DateAndOrTime.time>08:00:00Z</start_DateAndOrTime.time>"
            f"<end_DateAndOrTime.date>{end[:10]}</end_DateAndOrTime.date><end_DateAndOrTime.time>{end[11:]}</end_DateAndOrTime.time>"
            "<Asset_RegisteredResource><mRID>L1</mRID><name>Line 1</name></Asset_RegisteredResource></TimeSeries></Unavailability_MarketDocument>")
    return Resp(text=text, content=text.encode())


NOTHING = Resp(400, text="No matching data found")


@pytest.fixture
def hour(monkeypatch, tmp_path):
    """Run the hourly product at a given time against given answers; returns what was asked for."""
    monkeypatch.setattr(common, "RAW_DIR", tmp_path)
    monkeypatch.setattr(entsoe, "get_secret", lambda name: "TOKEN123")
    monkeypatch.setattr(entsoe, "RateLimiter", lambda seconds: None)
    real = entsoe.http.fetch
    monkeypatch.setattr(entsoe.http, "fetch", lambda *a, **k: real(*a, **{**k, "sleep": lambda s: None}))

    def go(now, query, *answers):
        fake = Fake(*answers)
        monkeypatch.setattr(entsoe, "get_session", lambda: fake)
        monkeypatch.setattr(entsoe, "_utcnow", lambda: pd.Timestamp(now, tz="UTC"))
        written = entsoe.run("hourly", opts(entsoe, only=(query,)))
        return written, [(kw["params"]["periodStart"], kw["params"]["periodEnd"]) for _, kw in fake.calls]

    return go


def table(name):
    d = pd.read_parquet(common.out_path("entsoe", name))
    return {(s.split(":", 2)[2], f"{t:%dT%H:%M}"): v for s, t, v in zip(d["series_id"], d["timestamp"], d["value"], strict=True)}


def daily(name, rows):
    d = pd.DataFrame(rows, columns=["series_id", "timestamp", "value"])
    common.save_frame(d, "entsoe", name)


def test_the_hourly_job_stands_beside_the_daily_one():
    from soca_fm.ingest import cli

    assert cli.parse_command(entsoe, ["--queries", "all"])[0] == ["queries"]
    assert cli.parse_command(entsoe, ["hourly"])[0] == ["hourly"]
    assert entsoe.plan("hourly", opts(entsoe)) == []
    o = opts(entsoe)
    o.dry_run = True
    names = entsoe.run("hourly", o)
    assert len(names) == 12 and {"load_actual_recent", "generation_recent", "flow_HU_to_si_recent", "outage_line_recent"} <= set(names)
    with pytest.raises(SystemExit, match="gen_units"):
        entsoe.run("hourly", opts(entsoe, only=("gen_units",)))


def test_an_hour_asks_only_for_what_is_newer(hour):
    sid = "entsoe:si:load_actual"
    daily("load_actual_2026", [(sid, "2026-12-21T22:00Z", 1.0), (sid, "2026-12-21T23:00Z", 2.0)])
    written, asked = hour("2026-12-22 03:20", "load_actual", document(curve("", "2026-12-21T23:00", [9, 3, 4, 0])))
    assert written == ["load_actual_recent"] and asked == [("202612210000", "202612220315")]   # a day again
    assert table("load_actual_recent") == {("load_actual", "22T00:00"): 3, ("load_actual", "22T01:00"): 4}   # 23:00 is the daily run's
    before = common.out_path("entsoe", "load_actual_recent").stat().st_mtime_ns
    assert hour("2026-12-22 04:20", "load_actual", NOTHING) == ([], [("202612210200", "202612220415")])
    assert common.out_path("entsoe", "load_actual_recent").stat().st_mtime_ns == before


def test_an_unfinished_newest_quarter_is_not_kept_and_one_that_was_is_put_right(hour):
    """What the first run did: an unfinished 0 was stored and never asked for again. The values are made up."""
    sid = "entsoe:si:load_actual"
    q = lambda *v: document(curve("", "2026-12-23T02:30", v, minutes=15))
    stored = [(sid, "2026-12-23T02:30Z", 1000.0), (sid, "2026-12-23T02:45Z", 1010.0), (sid, "2026-12-23T03:00Z", 0.0)]
    daily("load_actual_recent", stored)
    _, asked = hour("2026-12-23 07:31", "load_actual", q(1000, 1012, 1020, 1030, 40))
    assert asked == [("202612220315", "202612230730")]     # however long the job was paused, from before the 0
    assert table("load_actual_recent") == {
        ("load_actual", "23T02:30"): 1000, ("load_actual", "23T02:45"): 1012, ("load_actual", "23T03:00"): 1020, ("load_actual", "23T03:15"): 1030}
    # nothing later yet: the 0 is taken back, and what was settled before stays
    daily("load_actual_recent", stored)
    hour("2026-12-23 03:46", "load_actual", q(1000, 1010, 0))
    assert table("load_actual_recent") == {("load_actual", "23T02:30"): 1000, ("load_actual", "23T02:45"): 1010}
    # and never kept in the first place
    common.out_path("entsoe", "load_actual_recent").unlink()
    hour("2026-12-23 03:46", "load_actual", q(1000, 1010, 0))
    assert ("load_actual", "23T03:00") not in table("load_actual_recent")


def border(hour, now, out, back, start="2026-12-09T05:00"):
    names = [q for q, *_ in entsoe.jobs_for(["flows"])]
    given = {"flow_si_to_HU": out, "flow_HU_to_si": back}
    written, _ = hour(now, "flows", *[document(curve("", start, given[n], minutes=15)) if given.get(n) else NOTHING for n in names])
    marks = {}
    for n in given:
        d = pd.read_parquet(common.out_path("entsoe", f"{n}_recent"))
        marks[n] = [f"{t:%H:%M}" for t in d.loc[d["quality_flag"] == "suspect", "timestamp"]]
        assert (d.loc[d["quality_flag"] == "suspect", "value"] == 0).all()
    return written, marks["flow_si_to_HU"], marks["flow_HU_to_si"]


def test_a_zero_both_ways_between_large_flows_is_doubtful_until_corrected(hour):
    """ENTSO-E sends single quarters as 0 both ways. The values are made up."""
    out, back = [700, 710, 0, 0, 730, 740], [0] * 6
    _, a, b = border(hour, "2026-12-09 07:00", out, back)
    assert a == b == ["05:30", "05:45"]
    # one direction is corrected: the other one's zeros are real then, though its own values are as before
    out[2:4] = [715, 725]
    written, a, b = border(hour, "2026-12-09 08:00", out, back)
    assert a == b == [] and set(written) == {"flow_si_to_HU_recent", "flow_HU_to_si_recent"}
    assert border(hour, "2026-12-09 09:00", out, back)[0] == []


@pytest.mark.parametrize("out, back, marked", [
    ([300, 40, 0, 0, 0, 0], [0, 0, 0, 30, 250, 300], []),          # the flow turns round: small before and after
    ([500, 0, 0, 0, 0, 0, 480], [0] * 7, []),                      # an hour and more: the line may be out
    ([500, 0, 0, 0, 0], [0, 0, 480, 490, 500], ["05:15"]),         # it may turn round, but not from 500 to -480 through a full 0
    ([500, 490, 0], [0, 0, 0], ["05:30"]),                         # the newest: the flow before decides
    ([0, 500, 490], [0, 0, 0], []),                                # nothing known before
])  # fmt: skip
def test_which_zeros_are_doubtful(hour, out, back, marked):
    _, a, b = border(hour, "2026-12-09 07:30", out, back)
    assert a == b == marked


def test_the_daily_run_has_the_last_word_on_a_doubtful_zero(hour):
    border(hour, "2026-12-09 07:00", [700, 0, 730], [0, 0, 0])
    for n, v in (("si_to_HU", 860.0), ("HU_to_si", 0.0)):
        daily(f"flow_{n}_2026", [(f"entsoe:si:flow_{n}", t, x) for t, x in (("2026-12-09T05:15Z", v), ("2026-12-09T23:45Z", v))])
    _, a, b = border(hour, "2026-12-10 01:00", [820, 810], [0, 0], start="2026-12-10T00:00")
    assert a == b == [] and min(pd.read_parquet(common.out_path("entsoe", "flow_si_to_HU_recent"))["timestamp"]).day == 10


class Flows:
    """ENTSO-E with made-up flows of 9 December 2026 at the border with Hungary, and nothing at the others."""

    def __init__(self, out, back, tag=""):
        self.given, self.tag = {entsoe.NEIGHBOURS["HU"]: out, entsoe.SI: back}, tag

    def request(self, method, url, params, **kw):
        if entsoe.NEIGHBOURS["HU"] not in (params["in_Domain"], params["out_Domain"]):
            return NOTHING
        return document(curve(self.tag, "2026-12-09T05:00", self.given[params["in_Domain"]], minutes=15))


def flows_of_the_day(monkeypatch, out, back, tag=""):
    """The daily run of the flows; the times it marked in each direction, and the tables it stored on the way."""
    saved, real = [], common.save_frame
    with monkeypatch.context() as m:
        m.setattr(entsoe, "get_session", lambda: Flows(out, back, tag))
        m.setattr(common, "save_frame", lambda d, source, name: (saved.append(name), real(d, source, name))[1])
        o = default_options(entsoe.SPEC, today=dt.date(2026, 12, 10), only=("flows",), start=dt.date(2026, 1, 1), force=True)
        entsoe.run("queries", o)
    marks = []
    for q in ("flow_si_to_HU", "flow_HU_to_si"):
        d = pd.read_parquet(common.out_path("entsoe", f"{q}_2026"))
        assert d["value"].tolist() == (out if q.startswith("flow_si") else back)  # a mark changes no value
        marks.append([f"{t:%H:%M}" for t in d.loc[d["quality_flag"] == "suspect", "timestamp"]])
    return marks[0], marks[1], saved


def test_the_daily_run_marks_the_same_doubtful_zeros_as_the_hourly_one(hour, monkeypatch):
    out, back = [700, 710, 0, 0, 730, 740, 0], [0] * 7
    _, a, b = border(hour, "2026-12-09 07:00", out, back)
    assert a == b == ["05:30", "05:45", "06:30"]
    assert flows_of_the_day(monkeypatch, out, back)[:2] == (a, b)
    # what comes later at the hourly job is a neighbour of the last value: the flow goes on, then it is small
    for later, last in ((900, ["06:30"]), (20, [])):
        border(hour, "2026-12-09 07:20", [later], [0], start="2026-12-09T06:45")
        assert flows_of_the_day(monkeypatch, out, back)[:2] == (["05:30", "05:45", *last],) * 2
    # the day after nothing is new: the marks stand from the first table on, none is stored a second time
    a, b, saved = flows_of_the_day(monkeypatch, out, back)
    assert a == b == ["05:30", "05:45"] and sorted(saved) == ["flow_HU_to_si_2026", "flow_si_to_HU_2026"]
    # a corrected value takes the mark away in both directions
    out[2:4] = [715, 725]
    assert flows_of_the_day(monkeypatch, out, back)[:2] == ([], [])


def test_one_direction_alone_is_not_judged(hour, monkeypatch):
    names = [q for q, *_ in entsoe.jobs_for(["flows"])]
    assert all(entsoe._mark_year(q, "2026") == {} for q in names)
    d = pd.DataFrame({"series_id": "x", "timestamp": pd.date_range("2026-12-09", periods=3, freq="15min", tz="UTC"), "value": [500.0, 0, 500]})
    assert entsoe._mark_year("flow_si_to_HU", "2026", d) == {}


def test_the_curve_type_and_what_is_filled_are_told_and_change_nothing(hour, monkeypatch, caplog):
    text = lambda tag: (
        f'<GL_MarketDocument xmlns="urn:x"><TimeSeries>{tag}<Period><timeInterval><start>2026-12-09T00:00Z</start>'
        "<end>2026-12-09T02:00Z</end></timeInterval><resolution>PT15M</resolution><Point><position>2</position><quantity>5</quantity></Point>"
        "<Point><position>4</position><quantity>0</quantity></Point></Period></TimeSeries></GL_MarketDocument>"
    )
    seen, plain = {}, entsoe.parse_xml(text(""), "load_actual")
    for tag in ("<curveType>A01</curveType>", "<curveType>A03</curveType>", ""):
        assert entsoe.parse_xml(text(tag), "load_actual", seen=seen).equals(plain)
    # eight places: the first is not known, 3 repeats a 5, 5 to 8 repeat a 0
    assert seen == {"A01": [1, 8, 5, 4], "A03": [1, 8, 5, 4], "not given": [1, 8, 5, 4]} and len(plain) == 7
    caplog.set_level(logging.INFO)
    flows_of_the_day(monkeypatch, [700, 0, 730], [0, 0, 0], tag="<curveType>A01</curveType>")
    assert "flow_si_to_HU_2026: curve type A01, 1 periods, 3 places, 0 filled, 0 of them with 0" in caplog.text
    assert "TOKEN123" not in caplog.text


def test_the_daily_run_puts_an_unfinished_quarter_right_too(hour):
    sid = "entsoe:si:load_actual"
    daily("load_actual_recent", [(sid, "2026-12-23T02:45Z", 1010.0), (sid, "2026-12-23T03:00Z", 0.0)])
    daily("load_actual_2026", [(sid, "2026-12-23T03:00Z", 1020.0), (sid, "2026-12-23T23:45Z", 1100.0)])
    hour("2026-12-24 01:30", "load_actual", document(curve("", "2026-12-24T00:00", [1090, 1080, 3], minutes=15)))
    assert table("load_actual_recent") == {("load_actual", "24T00:00"): 1090, ("load_actual", "24T00:15"): 1080}


def test_a_quarter_waits_for_all_kinds_but_not_for_one_that_is_hours_behind(hour):
    kind = lambda k, start, *v: curve(f"<MktPSRType><psrType>{k}</psrType></MktPSRType>", start, v, minutes=15)
    hour("2026-12-23 05:00", "generation", document(
        kind("B14", "2026-12-23T04:00", 700, 701, 702, 703), kind("B16", "2026-12-23T04:00", 10, 11), kind("B06", "2026-12-23T00:30", 5, 6)))
    # nuclear waits for solar at 04:15; oil ended hours ago
    assert table("generation_recent") == {
        ("generation:nuclear", "23T04:00"): 700, ("generation:solar", "23T04:00"): 10, ("generation:oil", "23T00:30"): 5}


def test_the_older_value_does_not_come_back_over_the_corrected_one(hour):
    sid = "entsoe:si:load_actual"
    hour("2026-12-22 23:30", "load_actual", document(curve("", "2026-12-22T21:00", [5, 6, 6])))
    daily("load_actual_2026", [(sid, "2026-12-22T21:00Z", 50.0), (sid, "2026-12-22T22:00Z", 60.0)])
    hour("2026-12-23 00:30", "load_actual", document(curve("", "2026-12-22T23:00", [7, 8])))
    assert table("load_actual_recent") == {("load_actual", "22T23:00"): 7}


def test_a_kind_that_lags_is_asked_again_and_one_that_ended_is_not(hour):
    kind = lambda k: f"<MktPSRType><psrType>{k}</psrType></MktPSRType>"
    sid = "entsoe:si:generation:"
    daily("generation_2026", [(sid + s, t, 1.0) for s, t in [
        ("nuclear", "2026-12-21T22:00Z"), ("nuclear", "2026-12-21T23:00Z"), ("solar", "2026-12-21T20:00Z"), ("solar", "2026-12-21T21:00Z"),
        ("oil", "2026-12-15T00:00Z"), ("oil", "2026-12-15T01:00Z")]])
    _, asked = hour("2026-12-22 02:00", "generation", document(curve(kind("B14"), "2026-12-21T23:00", [8, 9, 9]), curve(kind("B16"), "2026-12-21T22:00", [1, 2, 3, 4])))
    assert asked == [("202612202200", "202612220200")]
    assert table("generation_recent") == {
        ("generation:nuclear", "22T00:00"): 9, ("generation:solar", "21T22:00"): 1, ("generation:solar", "21T23:00"): 2, ("generation:solar", "22T00:00"): 3}


class Lines:
    """A line out from 22 June to 5 August 2016; ENTSO-E refuses Italy the third quarter, and of its months those given."""

    def __init__(self, months):
        self.months, self.asked = months, []

    def request(self, method, url, params, **kw):
        a, b, italy = params["periodStart"][:8], params["periodEnd"][:8], params.get("out_Domain") == entsoe.NEIGHBOURS["IT_NORD"]
        self.asked.append((a, b, italy))
        if italy and (a in self.months or (a, b) == ("20160701", "20161001")):
            return Resp(400, text="<Acknowledgement><Reason><text>too much, TOKEN123\n asked</text></Reason></Acknowledgement>")
        if a in ("20160401", "20160701") and params.get("out_Domain") == entsoe.NEIGHBOURS["AT"]:
            text = line_out("2016-08-05T00:00:00Z").text.replace("2026-12-22", "2016-06-22")
            return Resp(text=text, content=text.encode())
        return NOTHING


@pytest.mark.parametrize("months", [(), ("20160801",)])
def test_a_refused_quarter_of_outages_is_asked_by_months_and_then_never_again(monkeypatch, tmp_path, caplog, months):
    monkeypatch.setattr(common, "RAW_DIR", tmp_path)
    monkeypatch.setattr(entsoe, "get_secret", lambda name: "TOKEN123")
    monkeypatch.setattr(entsoe, "RateLimiter", lambda seconds: None)
    monkeypatch.setattr(entsoe, "write_series_meta", lambda source, found: None)
    fake = Lines(months)
    monkeypatch.setattr(entsoe, "get_session", lambda: fake)
    o = opts(entsoe, only=("outages",), start=dt.date(2016, 1, 1), end=dt.date(2016, 12, 31))
    assert entsoe.run("queries", o) == ["outage_line_2016"]
    asked = [x for x in fake.asked if x[2] and "20160701" <= x[0] < "20161001"]
    assert [a for a, _, _ in asked] == ["20160701", "20160701", "20160801", "20160901"]
    assert "too much, *** asked" in caplog.text and "TOKEN123" not in caplog.text
    d = pd.read_parquet(common.out_path("entsoe", "outage_line_2016"))
    of = d.groupby(d["timestamp"].dt.strftime("%m"))["value"].agg(["size", "sum"])
    # what is known to be out stays; the other hours of a refused month are left out and not called 0
    assert of.loc["08"].tolist() == ([4 * 24, 4 * 24] if months else [31 * 24, 4 * 24])
    assert of.loc["07"].tolist() == [31 * 24, 31 * 24] and of.loc["09"].tolist() == [30 * 24, 0]
    fake.asked.clear()
    entsoe.run("queries", o)
    assert fake.asked == []


class Crowded(Lines):
    """Too many outages for one answer in every time that has 20 August 2016 and more than ``days`` days. A line of
    Italy is out from 14 to 19 August, over the cut between the halves of the month."""

    def __init__(self, days):
        super().__init__(())
        self.days = days

    def request(self, method, url, params, **kw):
        if params.get("out_Domain") != entsoe.NEIGHBOURS["IT_NORD"]:
            return super().request(method, url, params, **kw)
        a, b = (dt.datetime.strptime(params[k][:8], "%Y%m%d").date() for k in ("periodStart", "periodEnd"))
        self.asked.append((f"{a:%m%d}", (b - a).days, True))
        if a <= dt.date(2016, 8, 20) < b and (b - a).days > self.days:
            return Resp(400, text="<Reason><text>The number of instances (7) exceeds the allowed maximum (5) for data item X.</text></Reason>")
        if a < dt.date(2016, 8, 19) and b > dt.date(2016, 8, 14):
            text = line_out("2016-08-19T00:00:00Z").text.replace("2026-12-22", "2016-08-14").replace("08:00:00Z", "00:00:00Z")
            return Resp(text=text, content=text.encode())
        return NOTHING


@pytest.fixture
def crowded(monkeypatch, tmp_path):
    monkeypatch.setattr(common, "RAW_DIR", tmp_path)
    monkeypatch.setattr(entsoe, "get_secret", lambda name: "T")
    monkeypatch.setattr(entsoe, "RateLimiter", lambda seconds: None)
    monkeypatch.setattr(entsoe, "write_series_meta", lambda source, found: None)

    def go(fake):
        monkeypatch.setattr(entsoe, "get_session", lambda: fake)
        o = opts(entsoe, only=("outages",), start=dt.date(2016, 1, 1), end=dt.date(2017, 3, 31))
        written = entsoe.run("queries", o)
        return written, [x[:2] for x in fake.asked if x[2] and x[0][:2] == "08"]

    return go


def in_august():
    d = pd.read_parquet(common.out_path("entsoe", "outage_line_2016"))
    assert not d.duplicated(["series_id", "timestamp"]).any()
    return d[d["timestamp"].dt.month == 8]


@pytest.mark.parametrize("days", [15, 1, 0])
def test_a_month_with_too_many_outages_is_asked_by_halves_down_to_a_day(crowded, caplog, days):
    written, asked = crowded(Crowded(days))
    assert written == ["outage_line_2016"]
    halves = [("0801", 31), ("0801", 16), ("0817", 15)]
    smaller = [("0817", 8), ("0817", 4), ("0817", 2), ("0819", 2), ("0819", 1), ("0820", 1), ("0821", 4), ("0825", 7)]
    assert asked == (halves if days == 15 else halves + smaller)
    d = in_august()
    assert d["value"].sum() == (4 + 5) * 24  # the outage over the cut once
    unknown = "2016-08-20 to 2016-08-20 cannot be had" in caplog.text
    assert unknown == (days == 0) and len(d) == (31 - unknown) * 24
    assert (d["timestamp"].dt.day == 20).any() != unknown


def test_the_year_with_a_month_given_up_is_asked_once_more_and_kept_if_that_fails(crowded, monkeypatch):
    since = dt.datetime.now(dt.UTC) - dt.timedelta(hours=2)
    monkeypatch.setattr(entsoe, "ONCE_MORE", {"outage_line_2016": since})
    crowded(Crowded(15))
    path = common.out_path("entsoe", "outage_line_2016")
    assert crowded(Crowded(15))[1] == []  # it is new enough
    d = pd.read_parquet(path)
    d[d["timestamp"].dt.month != 8].to_parquet(path)
    old = since.timestamp() - 60
    os.utime(path, (old, old))

    fails = Crowded(15)
    good = fails.request
    fails.request = lambda m, u, params, **kw: Resp(404) if params["periodStart"][:6] == "201608" else good(m, u, params, **kw)
    with pytest.raises(RuntimeError):
        crowded(fails)
    assert in_august().empty and path.stat().st_mtime == pytest.approx(old)

    assert crowded(Crowded(15))[0] == ["outage_line_2016"] and len(in_august()) == 31 * 24
    assert crowded(Crowded(15))[1] == []


def test_a_year_of_which_all_that_is_known_is_a_refusal_is_not_called_empty(monkeypatch, tmp_path):
    monkeypatch.setattr(common, "RAW_DIR", tmp_path)
    monkeypatch.setattr(entsoe, "get_secret", lambda name: "T")
    monkeypatch.setattr(entsoe, "RateLimiter", lambda seconds: None)
    monkeypatch.setattr(entsoe, "get_session", lambda: Fake(Resp(400, text="Bad request")))
    with pytest.raises(RuntimeError):
        entsoe.run("queries", opts(entsoe, only=("outages",), start=dt.date(2016, 1, 1), end=dt.date(2016, 12, 31)))
    assert not list(tmp_path.rglob("outage*"))


def test_a_failed_hour_leaves_what_is_stored_and_never_shows_the_token(hour, caplog):
    caplog.set_level(logging.DEBUG)
    hour("2026-12-22 03:20", "load_actual", document(curve("", "2026-12-22T01:00", [3, 4])))
    with pytest.raises(RuntimeError, match="all 1 queries"):
        hour("2026-12-22 04:20", "load_actual", Resp(503))
    with pytest.raises(RuntimeError, match="authentication"):
        hour("2026-12-22 04:20", "load_actual", Resp(401, text="Unauthorized"))
    assert table("load_actual_recent") == {("load_actual", "22T01:00"): 3} and "TOKEN123" not in caplog.text


def test_an_outage_going_on_ends_when_announced_and_a_withdrawn_one_goes(hour):
    from soca_fm.events import outages

    sid = "entsoe:si:outage_line:L1:planned"
    daily("outage_line_2026", [(sid, f"2026-12-21T{h:02d}:00Z", 0.0) for h in range(24)])
    path = lambda n: common.out_path("entsoe", n)
    _, asked = hour("2026-12-22 10:20", "outages", NOTHING, line_out("2026-12-24T14:30:00Z"), NOTHING)
    # units, of which the daily run has nothing, then the line over four borders
    assert asked == [("202612120000", "202612221100")] + [("202612210000", "202612221100")] * 4
    got = table("outage_line_recent")
    assert len(got) == 35 and got[("outage_line:L1:planned", "22T07:00")] == 0 and got[("outage_line:L1:planned", "22T10:00")] == 1
    (e,) = outages.parse([path("outage_line_2026"), path("outage_line_recent")]).rows.itertuples()
    assert (e.t_start, e.t_end) == (pd.Timestamp("2026-12-22 08:00", tz="UTC"), pd.Timestamp("2026-12-24 15:00", tz="UTC"))
    # the daily run has the day meanwhile, the last hours are still in the recent table: one outage
    daily("outage_line_2026", [(sid, f"2026-12-22T{h:02d}:00Z", float(h >= 8)) for h in range(24)])
    _, asked = hour("2026-12-23 01:20", "outages", NOTHING, line_out("2026-12-23T00:10:00Z"), NOTHING)
    (e,) = outages.parse([path("outage_line_2026"), path("outage_line_recent")]).rows.itertuples()
    assert (e.t_start.day, e.t_end) == (22, pd.Timestamp("2026-12-23 01:00", tz="UTC"))              # ended: no announced end
    # withdrawn: zeros over its hours, once
    hour("2026-12-23 02:20", "outages", NOTHING, line_out("2026-12-23T00:10:00Z", status="A09"), NOTHING)
    assert set(table("outage_line_recent").values()) == {0.0}
    assert outages.parse([path("outage_line_2026"), path("outage_line_recent")]).rows.empty
    assert hour("2026-12-23 03:20", "outages", NOTHING)[0] == []
