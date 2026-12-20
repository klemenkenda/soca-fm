"""Hardening rules that are checked from the code (plan 17 D, step 23)."""

import re
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "src" / "soca_fm"

BOMB = b"""<?xml version="1.0"?>
<!DOCTYPE d [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;">]>
<d>&b;</d>"""
OUTSIDE = b"""<?xml version="1.0"?>
<!DOCTYPE d [<!ENTITY x SYSTEM "file:///etc/hostname">]>
<d>&x;</d>"""


def test_no_module_parses_xml_with_the_standard_parser():
    """A feed is somebody else's text. ``defusedxml`` refuses entity declarations, which the
    standard parser expands; the standard module may still be imported for the type ``Element``."""
    found = []
    for path in sorted(SRC.rglob("*.py")):
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if re.search(
                r"\b(ET|ElementTree|etree|minidom|pulldom|sax)\.(fromstring|parse|iterparse|XML|parseString)\(", line
            ):
                found.append(f"{path.relative_to(SRC)}:{n}: {line.strip()[:90]}")
    assert not found, "parse with soca_fm.ingest.xmlsafe.fromstring instead:\n" + "\n".join(found)
    users = [p.name for p in SRC.rglob("*.py") if "xmlsafe import fromstring" in p.read_text(encoding="utf-8")]
    assert len(users) >= 6 and not [
        p for p in SRC.rglob("*.py") if p.name != "xmlsafe.py" and "import defusedxml" in p.read_text(encoding="utf-8")
    ]


@pytest.mark.parametrize("payload", [BOMB, OUTSIDE])
def test_a_feed_that_declares_entities_is_refused(payload):
    from defusedxml import EntitiesForbidden

    from soca_fm.ingest import arso_live, nap, xmlsafe

    assert xmlsafe.DEFUSED, "the tests must run with defusedxml installed"

    with pytest.raises(EntitiesForbidden):
        nap._xml(payload)
    with pytest.raises(EntitiesForbidden):
        arso_live.xml_fromstring(payload)


def test_the_licence_register_lists_every_source_and_is_current():
    """Plan 17 F: no source with something to settle is public or given in bulk."""
    from soca_fm.registry import licences, sources

    rows = licences.register()
    assert {r["name"] for r in rows} == set(sources.modules()) and len(rows) > 40
    for r in rows:
        assert r["access_class"] in ("public", "restricted", "internal") and r["reason"], r["name"]
        if r["watch"]:
            assert r["access_class"] != "public" and not r["bulk"], r["name"]
        assert r["bulk"] == (r["access_class"] == "public"), r["name"]
    assert licences.current(), "run `python -m soca_fm.registry licences` and commit docs/LICENCES.md"
    text = licences.PATH.read_text(encoding="utf-8")
    assert all(f"| `{r['name']}` |" in text for r in rows)


def test_a_cache_file_can_only_hold_plain_data():
    """The dashboard's caches are pickles; reading one must not be able to run anything."""
    import pickle

    import pandas as pd

    from soca_fm.dashboard import plainpickle

    t = pd.Timestamp("2026-01-01T00:00:00.123456Z")
    times = pd.to_datetime(pd.Series(["2026-01-01T00:00Z", None]), utc=True, errors="coerce")
    cache = {
        "a.parquet": (10, 1.5, 3, t, times.max(), frozenset({"s1"})),
        "b.csv": (0, 2.0, 0, None, times[1:].min(), frozenset()),
    }
    manifest = {
        "version": "v1",
        "built": 1.0,
        "files": {"x": (1, 2.0)},
        "series": {"s": ("part-00.parquet", 0, 0, 1, 2, None, 1.5, 3)},
    }
    for kept in (cache, manifest):
        back = plainpickle.loads(pickle.dumps(kept, protocol=pickle.HIGHEST_PROTOCOL))
        assert repr(back) == repr(kept)

    class Runs:
        def __reduce__(self):
            return (print, ("this must never be printed",))

    for bad in (Runs(), {"k": Runs()}, pd.Series([1])):
        with pytest.raises(pickle.UnpicklingError):
            plainpickle.loads(pickle.dumps(bad))
    found = [
        f"{p.relative_to(SRC)}:{n}"
        for p in sorted(SRC.rglob("*.py"))
        if p.name != "plainpickle.py"
        for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1)
        if re.search(r"(?<!plain)pickle\.loads?\(|read_pickle\(|allow_pickle\s*=\s*True|\beval\(|\bexec\(", line)
    ]
    assert not found, "read cache files with dashboard.plainpickle.loads:\n" + "\n".join(found)


def test_unpacking_stops_at_a_limit():
    import gzip
    import io
    import zipfile

    from soca_fm.ingest import limits, xmlsafe

    blob = io.BytesIO()
    with zipfile.ZipFile(blob, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("big.csv", b"0" * 3_000_000)
        z.writestr("small.csv", b"a,b\n1,2\n")
    with zipfile.ZipFile(blob) as z:
        assert limits.member(z, "small.csv") == b"a,b\n1,2\n" and len(limits.member(z, "big.csv")) == 3_000_000
        with pytest.raises(limits.TooLarge):
            limits.member(z, "big.csv", max_bytes=1_000_000)
    body = gzip.compress(b"x" * 2_000_000)
    assert len(body) < 5_000 and limits.gunzip(body) == b"x" * 2_000_000
    assert limits.gunzip(gzip.compress(b"one ") + gzip.compress(b"two")) == b"one two"
    assert limits.gunzip(gzip.compress(b"")) == b"" and limits.gunzip(body, max_bytes=2_000_000) == b"x" * 2_000_000
    for small in (1_999_999, 1000):
        with pytest.raises(limits.TooLarge):
            limits.gunzip(body, max_bytes=small)
    with pytest.raises(EOFError):
        limits.gunzip(body[:-20])
    assert xmlsafe.fromstring(b"<a><b/></a>").tag == "a"
    with pytest.raises(limits.TooLarge):
        limits.check(b"x" * 11, "feed", max_bytes=10)
