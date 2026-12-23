"""The rivers of GRQA in ``published``: a few tables out of a very large zip, and their series. All numbers are made up."""

import io
import zipfile

import pandas as pd
import pytest

from soca_fm.ingest import common, published
from soca_fm.registry import normalise

HEAD = "site_id,site_name,site_country,lat_wgs84,lon_wgs84,obs_date,source_obs_value,source_unit,detection_limit_flag\n"
UNIT = {p: written for p, (_, _, written) in published.GRQA.items()}


def table(p):
    return (
        HEAD
        + f'AT1,"X, Y",AT,47,14,2001-01-01,9,{UNIT[p]},\n'
        + f"SIV8010,SOCA TRENTA,SI,46.39,13.75,2001-07-02,1.5,{UNIT[p]},\n"
        + f"SIV8010,SOCA TRENTA,SI,46.39,13.75,2001-12-03,0.2,{UNIT[p]},<\n"
    )


def big_zip():
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("other/unused.bin", bytes(range(256)) * 4000, zipfile.ZIP_STORED)
        for p in published.GRQA:
            z.writestr(f"GRQA/WATERBASE/processed/{p}_WATERBASE.csv", table(p))
        z.writestr("GRQA/WATERBASE/processed/pH_WATERBASE.csv", HEAD)
    return out.getvalue()


class Part:
    def __init__(self, status, content=b""):
        self.status_code, self.content = status, content

    def iter_content(self, n):
        for i in range(0, len(self.content), 7):  # smaller than a header or a line
            yield self.content[i : i + 7]

    def close(self):
        pass

    __enter__ = lambda self: self
    __exit__ = lambda self, *a: False


class Site:
    def __init__(self, data, ranges=True):
        self.data, self.ranges, self.asked = data, ranges, []

    def get(self, url, headers, **kw):
        a, b = map(int, headers["Range"].removeprefix("bytes=").split("-"))
        self.asked.append((a, b))
        return Part(206, self.data[a : b + 1]) if self.ranges else Part(200, self.data)


@pytest.fixture
def raw(monkeypatch, tmp_path):
    monkeypatch.setattr(common, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(common, "PROVENANCE_DIR", tmp_path / "provenance")
    monkeypatch.setattr(published, "ZIP_END", 5000)
    return tmp_path / "raw" / "published" / "files" / "grqa_rivers"


def fetch(site):
    f = {"name": "big.zip", "size": len(site.data), "url": "u"}
    return published.download_members(site, f, published.DATASETS["grqa_rivers"], "grqa_rivers", pause=0)


def test_only_the_tables_are_read_and_only_the_rows_for_slovenia_kept(raw):
    site = Site(big_zip())
    assert fetch(site)["present"] and len(site.asked) == 1 + len(published.GRQA)
    assert sum(b - a for a, b in site.asked) < len(site.data) / 10
    assert sorted(f.name for f in raw.glob("*")) == sorted(f"{p}_SI.csv" for p in published.GRQA)
    assert set(pd.read_csv(raw / "TP_SI.csv")["site_country"]) == {"SI"}
    (raw / "TN_SI.csv").unlink()
    again = Site(site.data)
    fetch(again)
    assert len(again.asked) == 2  # the list of files and the one that is missing
    done = Site(site.data)
    fetch(done)
    assert done.asked == []


def test_a_server_without_ranges_and_a_damaged_table_leave_nothing(raw):
    with pytest.raises(IOError, match="in place of a part"):
        fetch(Site(big_zip(), ranges=False))
    data = big_zip()
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        i = z.getinfo("GRQA/WATERBASE/processed/NO3N_WATERBASE.csv")
    at = i.header_offset + 30 + len(i.filename) + i.compress_size // 2
    with pytest.raises((OSError, ValueError, published.zlib.error)):
        fetch(Site(data[:at] + bytes([data[at] ^ 255]) + data[at + 1 :]))
    assert not raw.exists() or not list(raw.glob("*"))


def test_series_of_the_rivers(raw):
    fetch(Site(big_zip()))
    df, meta = published.conv_grqa_rivers(raw)
    assert len(meta) == 7 and len(df) == 14
    d = df[df["series_id"] == "published:grqa_rivers:SIV8010:nitrate"]
    assert d["value"].tolist() == [1.5, 0.2]
    assert [str(t) for t in d["timestamp"]] == ["2001-07-01 22:00:00+00:00", "2001-12-02 23:00:00+00:00"]
    assert d["quality_flag"].isna().tolist() == [True, False] and d["quality_flag"].iloc[1] == "below_detection"
    n = {m.variable: normalise.normalise("published", m.record()) for m in meta}
    assert {k: v.review for k, v in n.items() if v.needs_review} == {}
    p = n["nitrate"].place
    assert (p.xref, p.kind, p.name) == (("eea_water", "SIV8010"), "water_quality", "Soča, Trenta")
    assert (n["nitrate"].quantity_code, n["nitrate"].unit) == ("water_nitrate", "mg/L")
    assert (n["suspended_solids"].quantity_code, n["suspended_solids"].unit) == ("sediment_concentration", "g/m3")


def test_another_unit_is_refused(raw):
    fetch(Site(big_zip()))
    f = raw / "NO3N_SI.csv"
    f.write_text(f.read_text().replace("mg{NO3}/L", "mg{N}/L"))
    with pytest.raises(ValueError, match="unit"):
        published.conv_grqa_rivers(raw)
