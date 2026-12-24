"""Noise and dust in the port of Koper (``ingest/port_koper.py``). All values are made up: restricted."""

import csv
import gzip
import json

import pandas as pd
import pytest

from soca_fm import semantics
from soca_fm.ingest import _resting, common, port_koper
from soca_fm.registry import normalise
from soca_fm.registry.sources import ACCESS

ASKED = pd.Timestamp("2026-07-01T10:12:00Z")  # 12:12 there
NOISE = {"ankaran": "11.1 dB(A)", "koper": "22.2 dB(A)", "bertoki": "33.3 dB(A)"}
DUST = {"ankaran_air": "-- &#xB5;g/m&#xB3;", "koper_air": "1,5 &#xB5;g/m&#xB3;", "markovec_air": "-- &#xB5;g/m&#xB3;"}
SEA = {
    "Temperatura morja": "--",
    "Slanost": "--",
    "Smer gibanja površinskega morskega toka": "90 ° V",
    "Hitrost gibanja površinskega morskega toka": "123 mm/s",
}


def clock(day, time):
    return (
        '<p class="fs-6">Datum zadnje posodobitve:</p> <span> <i class="fa"></i> '
        f'{day} </span> <span class="ms"> <i class="fa"></i> {time} </span> '
    )


def points(values):
    return "".join(
        f'<div id="{k}" class="mt-3"> <p class="big">{k}</p> <div class="gray"> <div data-width="1">'
        f' <span class="big"> {v} </span> </div> </div> </div>\n'
        for k, v in values.items()
    )


def page(noise="12:10", sea="12:00", dust="11:55", day="1. 7. 2026", **changed):
    rows = "".join(f'<tr> <th>{k}</th> <td class="ps-2">{v}</td> </tr>' for k, v in (SEA | changed.get("s", {})).items())
    return (
        "<html><h5>Hrup</h5>" + clock(day, noise) + points(NOISE | changed.get("n", {}))
        + "<h5>Morje</h5>" + clock(day, sea) + f"<table><tbody>{rows}</tbody></table>"
        + "<h5>Prah</h5>" + clock(day, dust) + points(DUST) + "</html>"
    )  # fmt: skip


def values(html, asked=ASKED):
    df, _ = port_koper.parse(port_koper.read(html), asked)
    return {k.removeprefix("port_koper:"): (f"{t:%H:%M}", v) for k, t, v in df.itertuples(index=False)}


def test_each_block_has_its_own_time_and_an_empty_value_is_left_out():
    assert values(page()) == {
        "noise_ankaran:noise": ("10:10", 11.1),
        "noise_koper:noise": ("10:10", 22.2),
        "noise_bertoki:noise": ("10:10", 33.3),
        "dust_koper:dust": ("09:55", 1.5),
    }


def test_what_is_not_understood_is_an_error_and_costs_only_itself(caplog):
    got = values(page(n={"ankaran": "okvara", "koper": "22.2 dB(C)"}))
    assert got.keys() == {"noise_bertoki:noise", "dust_koper:dust"}
    assert "okvara" in caplog.text and "dB(C)" in caplog.text
    assert values(page(noise="14:10")).keys() == {"dust_koper:dust"} and "ahead of ours" in caplog.text
    with pytest.raises(ValueError, match="none of the blocks"):
        port_koper.read("<html>Stran je v prenovi</html>")


def test_the_hour_that_comes_twice_is_the_last_one_that_has_been():
    for asked, utc in (("2026-10-25T00:35Z", "00:30"), ("2026-10-25T01:35Z", "01:30")):
        assert port_koper.moment("2026-10-25 02:30", pd.Timestamp(asked)).strftime("%H:%M") == utc


def test_units_words_and_places(caplog):
    _, metas = port_koper.parse(port_koper.read(page()), ASKED)
    for m in metas:
        n = normalise.normalise("port_koper", {"source": "port_koper", **m.record()}, semantics.rows())
        assert not n.needs_review, (m.series_id, n.review)
        assert n.place.access_class == "restricted" and n.place.lat is None and n.place.kind in ("noise", "dust")
    assert not caplog.records and ACCESS["port_koper"][0] == "restricted"
    with semantics.TABLE.open(encoding="utf-8", newline="") as f:
        words = {r["variable"]: r for r in csv.DictReader(f) if r["source"] == "port_koper"}
    assert words.keys() == {s.variable for b in port_koper.BLOCKS.values() for s in b.values()}
    assert words["dust"]["quantity_code"] == "airborne_dust" and "not at the houses" in words["noise"]["note"]


@pytest.fixture
def site(monkeypatch, tmp_path):
    for name in ("RAW", "PROVENANCE", "OUTBOX"):
        monkeypatch.setattr(common, f"{name}_DIR", tmp_path / name.lower())

    class Site:
        status, body, asked, clock = 200, page(), 0, ASKED

        def get(self, url, **kw):
            assert url == port_koper.URL and kw["allow_redirects"] is False
            self.asked += 1

            class Answer:
                status_code, content = self.status, self.body.encode()

                def raise_for_status(self):
                    if self.status_code >= 400:
                        raise OSError(self.status_code)

            return Answer()

    s = Site()
    monkeypatch.setattr(port_koper.Port, "now", lambda self: s.clock)
    return s


def test_reading_twice_changes_nothing_and_the_last_reading_of_a_time_counts(site):
    poller = port_koper.Port(site)
    payload = poller.fetch("page")
    (one, _), (two, _) = (poller.parse("page", payload, site.clock) for _ in range(2))
    pd.testing.assert_frame_equal(one, two)
    assert len(one) == 4
    poller.run(once=True)
    site.body, site.clock = page(n={"koper": "99 dB(A)"}), site.clock + port_koper.EVERY  # the same time on the page
    poller.run(once=True)
    site.clock += pd.Timedelta(days=1)
    poller.compact()
    day = pd.read_parquet(common.out_path(port_koper.NAME, "page_20260701"))
    noise = day[day.series_id == "port_koper:noise_koper:noise"]
    assert len(day) == 4 and noise.value.tolist() == [99.0]


def test_the_sea_is_kept_raw_with_every_look(site, tmp_path):
    poller = port_koper.Port(site)
    for sea in ("90 ° V", "80 ° V"):  # the same time on the page
        site.body = page(s={"Smer gibanja površinskega morskega toka": sea, "Nekaj novega": "1"})
        poller.run(once=True)
        site.clock += port_koper.EVERY
    kept = [json.loads(gzip.decompress(f.read_bytes())) for f in sorted((tmp_path / "raw").rglob("*.gz"))]
    assert [k["sea"][1]["Smer gibanja površinskega morskega toka"] for k in kept] == ["90 ° V", "80 ° V"]
    assert kept[0]["sea"][0] == "2026-07-01 12:00" and kept[0]["sea"][1]["Nekaj novega"] == "1"


@pytest.mark.parametrize("status", [302, 403, 429])
def test_a_refusal_rests_for_a_day_also_over_a_restart(site, status):
    site.status = status
    with pytest.raises(RuntimeError, match="nothing is asked for 24 hours"):
        port_koper.Port(site).fetch("page")
    site.clock += _resting.REST - pd.Timedelta(minutes=1)
    assert port_koper.Port(site).rests() and port_koper.Port(site).poll(["page"], {}, due_only=False) == {}
    assert site.asked == 1
    site.clock += pd.Timedelta(minutes=2)
    assert not port_koper.Port(site).rests()


def test_a_fault_of_the_site_does_not_rest(site):
    site.status = 503
    with pytest.raises(OSError):
        port_koper.Port(site).fetch("page")
    assert not port_koper.Port(site).rests()
