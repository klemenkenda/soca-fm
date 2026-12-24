"""River quality (D-182): a few tables out of a very large zip, and their series. All numbers are made up."""

import csv
import io
import json
import zipfile
from pathlib import Path

import pandas as pd
import pytest
import requests

from soca_fm.ingest import common, river_quality
from soca_fm.ingest.contract import default_options
from soca_fm.registry import normalise
from soca_fm.store import flags

ROOT = Path(__file__).resolve().parents[1]
# the real head of the tables of GRQA 1.4, which are separated by semicolons
COLUMNS = [
    "obs_id",
    "lat_wgs84",
    "lon_wgs84",
    "obs_date",
    "obs_time",
    "obs_time_zone",
    "site_id",
    "site_name",
    "site_country",
    "upstream_basin_area",
    "upstream_basin_area_unit",
    "drainage_region_name",
    "param_code",
    "source_param_code",
    "param_name",
    "source_param_name",
    "obs_value",
    "source_obs_value",
    "detection_limit_flag",
    "param_form",
    "source_param_form",
    "unit",
    "source_unit",
    "filtration",
    "source",
    "WATERBASE_meta_procedureAnalysedMatrix",
    "WATERBASE_meta_Remarks",
]
HEAD = ";".join(COLUMNS) + "\n"
UNIT = {p: written for p, (_, _, written) in river_quality.TABLES.items()}


def row(p, site="SIV8010", name="SOCA TRENTA", country="SI", day="2001-07-02", value="1.5", flag=""):
    known = {
        "obs_id": "f0", "lat_wgs84": "46.39", "lon_wgs84": "13.75", "obs_date": day, "obs_time": "00:00:00", "site_id": site,
        "site_name": name, "site_country": country, "param_code": p, "obs_value": "7", "source_obs_value": value,
        "detection_limit_flag": flag, "unit": "mg/l", "source_unit": UNIT[p], "source": "WATERBASE",
    }  # fmt: skip
    return ";".join(known.get(c, "") for c in COLUMNS) + "\n"


def table(p):
    return (
        HEAD
        + row(p, "AT1", '"X, Y; Z"', "AT", "2001-01-01", "9")
        + row(p)
        + row(p, day="2001-12-03", value="0.2", flag="<")
    )


def big_zip(more=None):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("other/unused.bin", bytes(range(256)) * 4000, zipfile.ZIP_STORED)
        for p in river_quality.TABLES:
            z.writestr(f"GRQA/WATERBASE/processed/{p}_WATERBASE.csv", table(p) + (row(p, **more) if more else ""))
        z.writestr("GRQA/WATERBASE/processed/pH_WATERBASE.csv", HEAD)
    return out.getvalue()


class Part:
    def __init__(self, status, content=b"", total=0):
        self.status_code, self.content, self.headers = status, content, {"Content-Range": f"bytes 0-1/{total}"}

    def iter_content(self, n):
        for i in range(0, len(self.content), 7):  # smaller than a header or a line
            yield self.content[i : i + 7]

    def close(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


@pytest.fixture
def site(monkeypatch, tmp_path):
    """Zenodo with one file; ``site.asked`` are the ranges it was asked for."""
    monkeypatch.setattr(common, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(common, "PROVENANCE_DIR", tmp_path / "provenance")
    monkeypatch.setattr(river_quality, "END", 5000)
    monkeypatch.setattr(river_quality, "PAUSE", 0)

    class Site:
        files = tmp_path / "raw" / "river_quality" / "files"

        def hold(self, data, ranges=True):
            self.data, self.ranges, self.asked = data, ranges, []
            monkeypatch.setattr(river_quality, "SIZE", len(data))

        def run(self, **kw):
            self.asked = []
            return river_quality.run("archive", default_options(river_quality.SPEC, **kw))

    site = Site()

    def get(self, url, headers, **kw):
        assert url == river_quality.URL
        a, b = map(int, headers["Range"].removeprefix("bytes=").split("-"))
        site.asked.append((a, b))
        return Part(206, site.data[a : b + 1], len(site.data)) if site.ranges else Part(200, site.data)

    monkeypatch.setattr(requests.Session, "get", get)
    site.hold(big_zip())
    return site


def test_only_the_tables_are_read_and_only_the_rows_for_slovenia_kept(site):
    assert site.run() == ["samples"] and len(site.asked) == 1 + len(river_quality.TABLES)
    assert sum(b - a for a, b in site.asked) < len(site.data) / 10
    assert sorted(f.name for f in site.files.glob("*")) == sorted(
        [f"{p}_SI.csv" for p in river_quality.TABLES] + ["tables.json"]
    )
    assert set(pd.read_csv(site.files / "TP_SI.csv")["site_country"]) == {"SI"}


def test_a_table_on_disk_is_asked_again_only_when_the_list_or_the_file_differs(site):
    site.run()
    assert site.run() == [] and site.asked == []  # a closed collection
    assert site.run(force=True) == ["samples"] and len(site.asked) == 1  # the list alone: all agree
    (site.files / "TN_SI.csv").unlink()
    (site.files / "TP_SI.csv").write_text(HEAD)  # not what we wrote
    site.run(force=True)
    assert len(site.asked) == 3
    site.hold(big_zip(more={"day": "2002-01-01", "value": "3"}))  # all tables are others now
    site.run(force=True)
    assert len(site.asked) == 1 + len(river_quality.TABLES)
    noted = site.files / "tables.json"
    noted.unlink()  # a copy that nobody can vouch for
    site.run(force=True)
    assert len(site.asked) == 1 + len(river_quality.TABLES) and noted.exists()


def test_another_file_and_a_damaged_table_leave_nothing(site):
    site.hold(big_zip(), ranges=False)
    with pytest.raises(OSError, match="in place of a part"):
        site.run()
    data = big_zip()
    site.hold(data)
    site.data = data + b"x"  # another size than the one we know
    with pytest.raises(OSError, match="in place of a part"):
        site.run()
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        i = z.getinfo("GRQA/WATERBASE/processed/NO3N_WATERBASE.csv")
    at = i.header_offset + 30 + len(i.filename) + i.compress_size // 2
    site.hold(data[:at] + bytes([data[at] ^ 255]) + data[at + 1 :])
    with pytest.raises((OSError, ValueError, river_quality.zlib.error)):
        site.run()
    assert not list(site.files.parent.rglob("*.csv")) and not list(site.files.parent.glob("*.parquet"))


def test_series_of_the_rivers(site):
    site.run()
    df, meta = river_quality.build()
    assert len(meta) == 7 and len(df) == 14
    d = df[df["series_id"] == "river_quality:SIV8010:nitrate"]
    assert d["value"].tolist() == [1.5, 0.2]
    assert [str(t) for t in d["timestamp"]] == ["2001-07-01 22:00:00+00:00", "2001-12-02 23:00:00+00:00"]
    assert d["quality_flag"].isna().tolist() == [True, False] and d["quality_flag"].iloc[1] == "below_detection"
    assert flags.flag_of("river_quality", "below_detection") == (flags.BELOW_DETECTION, True)
    n = {m.variable: normalise.normalise("river_quality", m.record()) for m in meta}
    assert {k: v.review for k, v in n.items() if v.needs_review} == {}
    p = n["nitrate"].place
    assert (p.xref, p.kind, p.name) == (("eea_water", "SIV8010"), "water_quality", "Soča, Trenta")
    assert {k: (v.quantity_code, v.unit, v.backend, v.period) for k, v in n.items()} == {
        "nitrate": ("river_nitrate", "mg/L", "db", None), "ammonium": ("water_ammonium", "mg/L", "db", None),
        "total_nitrogen": ("water_total_nitrogen", "mg/L", "db", None), "bod5": ("water_bod5", "mg/L", "db", None),
        "total_phosphorus": ("water_total_phosphorus", "mg/L", "db", None),
        "organic_carbon": ("water_organic_carbon", "mg/L", "db", None),
        "suspended_solids": ("sediment_concentration", "g/m3", "db", None),
    }  # fmt: skip
    names = {v.meta["name"] for v in n.values()}
    assert {"Nitrate in the river, as NO3", "Total phosphorus in the river, as P"} < names
    for lang in ("sl", "en"):  # the page has a name of its own for each, with the form in which it is given
        words = json.loads((ROOT / "web" / "src" / "i18n" / "locales" / f"{lang}.json").read_text(encoding="utf-8"))
        assert set(words["riverQuality"]) >= set(n)


def test_no_rule_watches_a_history():
    """No alert and no missing data from samples of the past: rules of silence name their sources, others look at a day."""
    with (ROOT / "src" / "soca_fm" / "rules" / "rules.csv").open(encoding="utf-8") as f:
        for r in csv.DictReader(f):
            silent = r["kind"] in ("stale", "gap")
            assert (
                r["sources"] and "river_quality" not in r["sources"] if silent else r["max_age"] or r["quantity"] != "*"
            ), r["code"]


def test_another_unit_or_remark_is_refused(site):
    site.run()
    f = site.files / "NO3N_SI.csv"
    text = f.read_text()
    for bad in (text.replace("mg{NO3}/L", "mg{N}/L"), text.replace(",<", ",>")):
        f.write_text(bad)
        with pytest.raises(ValueError, match=r"unit|remark"):
            river_quality.build()


def test_something_else_in_place_of_a_table_is_shown_in_the_error(site):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w", zipfile.ZIP_DEFLATED) as z:
        for p in river_quality.TABLES:
            z.writestr(f"GRQA/WATERBASE/processed/{p}_WATERBASE.csv", "<html>No table today</html>\n")
    site.hold(data.getvalue())
    with pytest.raises(ValueError, match=r"NO3N: no column site_id, .*begins with '<html>No table today"):
        site.run()
    assert not list(site.files.parent.rglob("*.csv"))


def test_separator_mark_and_letters_of_the_tables():
    for text in (HEAD + row("TP"), "\ufeff" + HEAD + row("TP"), (HEAD + row("TP")).replace(";", ",")):
        head, rows = river_quality._rows(iter(text.splitlines(keepends=True)), "TP")
        assert head == COLUMNS and [dict(zip(head, r, strict=True))["site_country"] for r in rows] == ["SI"]
