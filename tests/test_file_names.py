"""Windows and Linux agree on every file name: sentinel builds on Windows, where `Map.tsx` and `map.ts` are one module."""

import subprocess
from pathlib import Path, PurePosixPath

import pytest

ROOT = Path(__file__).parents[1]


def alike(names):
    """The names that differ only in upper and lower case."""
    seen = {}
    for name in names:
        seen.setdefault(name.lower(), set()).add(name)
    return [sorted(of) for of in seen.values() if len(of) > 1]


def test_no_two_files_differ_only_in_upper_and_lower_case():
    if not (ROOT / ".git").exists():
        pytest.skip("not a git checkout")
    listed = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True).stdout
    files = [f for f in listed.decode("utf-8").split("\0") if f]
    assert len(files) > 100
    assert alike(files) == []
    # an import of code names no extension; one of a picture or of styles does
    code = [PurePosixPath(f) for f in files if f.startswith("web/src/")]
    modules = [str(f.with_suffix("")) for f in code if f.suffix in (".ts", ".tsx")]
    assert len(modules) > 100
    assert alike(modules) == []


def test_it_sees_what_stopped_the_build():
    assert alike(["power/Map", "power/map", "power/Band"]) == [["power/Map", "power/map"]]
