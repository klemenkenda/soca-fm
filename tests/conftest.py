import os
import tempfile

import pytest

# Never write into the real data directory during tests.
os.environ.setdefault("SOCA_FM_DATA_DIR", tempfile.mkdtemp(prefix="soca_fm_test_"))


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
