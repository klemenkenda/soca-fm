import os
import shutil
import tempfile
from pathlib import Path

import pytest

# Never write into the real data directory during tests.
os.environ.setdefault("SOCA_FM_DATA_DIR", tempfile.mkdtemp(prefix="soca_fm_test_"))

# The region boundaries (Eurostat GISCO NUTS 2021, (c) EuroGeographics; the 12 regions of Slovenia only)
# are in the cache before any test asks for them: plans over "regions" must not need the network.
NUTS3 = Path(__file__).parent / "fixtures" / "NUTS_RG_20M_2021_4326_LEVL_3.geojson"


def seed_cache(cache_dir) -> None:
    Path(cache_dir).mkdir(parents=True, exist_ok=True)
    shutil.copyfile(NUTS3, Path(cache_dir) / NUTS3.name)


seed_cache(Path(os.environ["SOCA_FM_DATA_DIR"]) / "_cache")


def pytest_addoption(parser):
    parser.addoption("--network", action="store_true", help="run live API smoke tests")


def pytest_configure(config):
    config.addinivalue_line("markers", "network: live HTTP smoke test (run with --network)")


def pytest_collection_modifyitems(config, items):
    if config.getoption("--network"):
        return
    skip = pytest.mark.skip(reason="needs --network")
    for item in items:
        if "network" in item.keywords:
            item.add_marker(skip)
