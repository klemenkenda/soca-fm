"""Arguments nobody thought of (plan 08, acceptance): whatever is sent, the API never answers 500,
and what it answers is what its OpenAPI document says.

Generated from the document by schemathesis, against the small twin. ``SOCA_FM_FUZZ_EXAMPLES`` sets
how many requests each endpoint gets (default 20; a few hundred for a thorough run by hand).
"""

import os

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("psycopg")
schemathesis = pytest.importorskip("schemathesis")

from hypothesis import HealthCheck, settings

from soca_fm.api import deps
from soca_fm.api.access import Access
from test_api import V1, app, scheduler, twin  # noqa: F401  (fixtures)

EXAMPLES = int(os.environ.get("SOCA_FM_FUZZ_EXAMPLES", "20"))
CHECKS = (schemathesis.checks.not_a_server_error, schemathesis.checks.response_schema_conformance)
FUZZ = settings(
    max_examples=EXAMPLES,
    deadline=None,
    database=None,  # nothing is written beside the tests
    suppress_health_check=[HealthCheck.function_scoped_fixture, HealthCheck.too_slow, HealthCheck.filter_too_much],
)
# somebody who may see and do everything a request can ask for
ADMIN = Access(
    user_id=1,
    login="admin",
    role="admin",
    via="token",
    scopes=frozenset({"read", "read:restricted", "write:scenarios", "ops"}),
    classes=frozenset({"public", "restricted", "internal"}),
    everything=True,
)


def _schema(app):  # noqa: F811
    """Every endpoint but logging in: those change accounts and talk to Google and GitHub, and have tests
    of their own (tests/test_api_auth.py)."""
    return schemathesis.openapi.from_asgi(f"{V1}/openapi.json", app).exclude(path_regex=f"^{V1}/auth/")


@pytest.fixture
def anonymous_api(app):  # noqa: F811
    app.state.anonymous_per_minute = 10**9  # the limit is tested elsewhere; here every request must reach its handler
    return _schema(app)


@pytest.fixture
def admin_api(app, scheduler, monkeypatch):  # noqa: F811
    app.state.authenticated_per_minute = 10**9
    monkeypatch.setattr(deps, "resolve", lambda conn, session_cookie=None, bearer=None, ip=None: ADMIN)
    return _schema(app)


anonymous = schemathesis.pytest.from_fixture("anonymous_api")
admin = schemathesis.pytest.from_fixture("admin_api")


@anonymous.parametrize()
@FUZZ
def test_nothing_an_anonymous_caller_sends_breaks_the_api(case):
    case.call_and_validate(checks=CHECKS)


@admin.parametrize()
@FUZZ
def test_nothing_an_admin_sends_breaks_the_api(case):
    case.call_and_validate(checks=CHECKS, headers={"Authorization": "Bearer fuzz"})
