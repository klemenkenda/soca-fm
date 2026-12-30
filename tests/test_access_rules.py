"""Nobody is given what they may not see (plan 17 C, steps 16, 17 and the second acceptance check).

Three rules checked from the code, and one walk through the running API:

- every endpoint asks who is calling, or is on a short list with the reason why not;
- every query function that reads classed tables takes ``access`` with no default and uses it;
- the endpoint modules run no SQL of their own;
- somebody without grants, and nobody at all, call every GET endpoint with the ids and names of
  hidden things: no answer carries any of them, while an admin's answers carry all of them.

A new endpoint or query function that breaks a rule fails here. When the walk does not know how to
call a new endpoint, it says what to add.
"""

import importlib
import inspect
import json
import pkgutil
import re
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("psycopg")

from fastapi.routing import APIRoute  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from test_api import DAY1, DAY3, app, twin  # noqa: E402, F401  (fixtures)

from soca_fm import auth  # noqa: E402
from soca_fm.api import PREFIX, deps, routers  # noqa: E402
from soca_fm.store import queries, read  # noqa: E402

SRC = Path(__file__).resolve().parents[1] / "src" / "soca_fm"

# ------------------------------------------------------------------ rule 1: every endpoint asks who is calling
# path -> why it needs no caller. Nothing here may return rows of a classed table.
NO_CALLER = {
    "/health": "liveness of the process; reads nothing",
    "/ready": "the schema's revision and the loader's lag; no rows of data",
    "/map/fields": "which maps of the whole country exist; no values",
    "/auth/providers": "which login providers are switched on, for the login page",
    "/auth/login": "leads to the login page",
    "/auth/password/login": "a login: the caller is not yet anybody",
    "/auth/invitation": "whose account the invitation in the cookie is for; the holder of the link knows it",
    "/auth/invite/{token}": "keeps an invitation in a cookie; who it is for is decided at login",
    "/auth/login/{provider}": "start of a login: the caller is not yet anybody",
    "/auth/callback/{provider}": "end of a login: the caller is not yet anybody",
}


def _dependencies(dependant):
    for d in dependant.dependencies:
        yield d.call
        yield from _dependencies(d)


def _routes():
    """Every endpoint, with its path below ``/api/v1``. Taken from the routers, not from the
    application: how an application keeps included routers differs between FastAPI versions."""
    found = [r for router in routers.ALL for r in router.routes]
    assert all(isinstance(r, APIRoute) for r in found)
    return found


def test_every_endpoint_asks_who_is_calling():
    routes = _routes()
    assert len(routes) > 30
    without = {r.path for r in routes if deps.get_access not in set(_dependencies(r.dependant))}
    assert without - set(NO_CALLER) == set(), (
        "these endpoints do not take the caller (deps.Caller); every endpoint that returns data must, "
        f"and must pass it to its queries: {sorted(without - set(NO_CALLER))}"
    )
    assert set(NO_CALLER) - without == set(), f"no longer needed in NO_CALLER: {sorted(set(NO_CALLER) - without)}"


# ------------------------------------------------------------------ rule 2: queries for classed tables take access
# tables whose rows have a class, or hang on rows that have one
CLASSED = (
    "source|series|series_latest|entity|entity_xref|relation|event|obs|obs_1h|obs_1d|forecast_run|forecast_value|"
    "alert|scenario|scenario_run|scenario_result|dashboard|ingest_file|water_place"
)
READS = re.compile(rf"\b(?:FROM|JOIN)\s+(?:{CLASSED})\b")
# function -> why it reads a classed table without asking who calls
NO_ACCESS = {
    "soca_fm.store.queries.system.source_credits": (
        "names and licences of all sources, used only to credit the sources of rows the caller was already given"
    ),
    "soca_fm.store.queries.arrivals.run_inputs": (
        "what a run was given, of a group whose series the caller sees; `uses` keeps of it only names of sources the caller sees"
    ),
    "soca_fm.store.queries.water.source_id": "the number of one source by its name, to ask whether the caller has its grant",
    "soca_fm.store.queries.system.loader_state": "when the loader last finished a file: one time stamp, no rows",
    "soca_fm.store.queries.registry.totals": (
        "how many sources, series, values, events, places, buildings and road sections there are in all, numbers and no row or name: the first page says "
        "which part of the whole the caller sees (owner, 2026-12-20)"
    ),
    "soca_fm.store.queries.registry.growth": "as totals, by day: numbers alone, and nothing of a source for admins only",
}


def _query_functions():
    modules = [read] + [
        importlib.import_module(f"{queries.__name__}.{m.name}") for m in pkgutil.iter_modules(queries.__path__)
    ]
    for module in modules:
        for name, fn in vars(module).items():
            if inspect.isfunction(fn) and fn.__module__ == module.__name__ and not name.startswith("_"):
                yield f"{module.__name__}.{name}", fn, module


def test_queries_for_classed_tables_take_access_and_use_it():
    wrong, seen = [], set()
    for name, fn, module in _query_functions():
        text = inspect.getsource(fn)
        # a function may build its statement from the module's own pieces (_FROM, _COLUMNS ...)
        pieces = "".join(str(v) for k, v in vars(module).items() if k.startswith("_") and k.isupper() and k in text)
        if not READS.search(text + pieces):
            continue
        seen.add(name)
        if name in NO_ACCESS:
            continue
        parameter = inspect.signature(fn).parameters.get("access")
        if parameter is None or parameter.default is not inspect.Parameter.empty:
            wrong.append(f"{name}: takes no required `access`")
        elif "access.clause(" not in text and not re.search(r"\(\s*\w+,\s*access\b|access=access", text):
            wrong.append(f"{name}: takes `access` and does not use it")
    assert not wrong, "queries that read classed tables must filter by the caller:\n" + "\n".join(wrong)
    assert len(seen) >= 12, "the walk found too few query functions: has the layout of store/queries changed?"
    assert set(NO_ACCESS) <= seen, f"no longer needed in NO_ACCESS: {sorted(set(NO_ACCESS) - seen)}"


# ------------------------------------------------------------------ rule 3: endpoints run no SQL of their own
def test_the_endpoint_modules_run_no_sql():
    found = []
    for path in sorted((SRC / "api").rglob("*.py")):
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if re.search(r"\.execute\(|fetch_df\(|\bcursor\(", line) and "set_config(" not in line:
                found.append(f"{path.relative_to(SRC)}:{n}: {line.strip()[:80]}")
    allowed = {"api/deps.py", "api/cache.py"}  # the request's settings; the listener for the loader's messages
    found = [f for f in found if f.split(":")[0].replace("\\", "/") not in allowed]
    assert not found, "SQL belongs in store/queries, behind `access`:\n" + "\n".join(found)


# ------------------------------------------------------------------ the walk
# What to put into a path. Hidden things first: the ids are filled in from the database.
PATH_VALUES = {
    "series_id": ["hidden_series", "public_series"],
    "entity_id": ["hidden_entity", "public_entity"],
    "event_id": ["hidden_event", "public_event"],
    "alert_id": ["hidden_alert", "public_alert"],
    "name": ["sunseed", "arso_live", "loader"],  # a source; a job of the scheduler
    "source": ["sunseed", "arso_live"],  # of which data are missing
    "code": ["open_warnings", "river_state", "feed_health", "data_alerts", "rows_loaded"],  # an indicator
    "provider": ["github"],
    "slug": ["hidden-dashboard", "public-dashboard", "hidden-org"],  # a dashboard, or a portal
    "token": ["a" * 43],
    "group": ["rivers", "air"],  # of forecasts
    "model": ["chronos2"],
    "id": ["air_temperature", "pm10", "temperature_climate"],  # a field of the map
    "user_id": [1],
    "token_id": [1],
    "assessment_id": [1],
    "turn_id": [1],
    # a vector tile: the tile of zoom 7 with Ljubljana, where the hidden things of this test are
    "layer": ["entities", "events", "roads", "rivers", "floods"],
    "z": [7],
    "x": [69],
    "y": [45],
    "day": ["2023-08-04", "2023-08-05"],  # of the demonstration on the board
    "scenario_id": ["hidden_scenario"],
    "run_id": ["hidden_run"],
}
# Arguments an endpoint cannot be called without.
REQUIRED = {
    "municipality": "public_entity",
    "quantity": "active_power",
    "key": "hidden_key",
    "id": "hidden_series",
    "series_id": "hidden_series",
    "type": "test_secret",
    "a": "hidden_run",
    "b": "hidden_run",
    "start": "2020-01-03T02:00:00Z",  # of a storm of burja: public, and none begins then
    "year": "2023",  # of a winter in the basin
    "date": "2016-01-01",  # of the measured flows on lines
    "q": "SECRET",
    "since": "2020-01-01",  # of the missing data of a source
    "until": "2020-02-01",
}
# Arguments that point an endpoint at hidden things; each is tried on its own.
PROBES = {
    "source": ["sunseed"],
    "entity": ["hidden_entity"],
    "municipality": ["public_town"],
    "within": ["hidden_entity", "public_entity"],
    "q": ["sunseed", "Meter", "SECRET"],
    "quantity": ["active_power"],
    "has_quantity": ["active_power"],
    "type": ["meter", "test_secret"],
    "format": ["geojson", "csv"],
    "indicator": ["people_in_area"],
    "direction": ["in"],
    "depth": [5],
    "start": [DAY1],
    "end": [DAY3],
    "resolution": ["raw"],
    "limit": [1000],
}


@pytest.fixture
def hidden(twin):  # noqa: F811
    """The small twin with events added; the ids and the words that only some may see."""
    with twin.connect() as conn:
        conn.execute("INSERT INTO event_type (code, name_en) VALUES ('test_secret', 'Test') ON CONFLICT DO NOTHING")
        conn.execute(
            "INSERT INTO event (type, source_id, ext_id, t_start, geom, entity_id, access_class, attrs) VALUES "
            "('test_secret', 3, 'SECRET-internal', '2026-01-01T10:00Z', ST_SetSRID(ST_MakePoint(14.5, 46.05), 4326), 9, 'internal', %s), "
            "('test_secret', 1, 'SECRET-restricted', '2026-01-01T11:00Z', ST_SetSRID(ST_MakePoint(14.2, 46.1), 4326), 1, 'restricted', %s), "
            "('test_secret', 1, 'open-event', '2026-01-01T12:00Z', ST_SetSRID(ST_MakePoint(14.2, 46.1), 4326), 1, 'public', '{}')",
            [json.dumps({"note": "SECRET-note-a"}), json.dumps({"note": "SECRET-note-b"})],
        )
        # alerts: a hazard on a hidden series, and a data and a system alert (for operators only)
        conn.execute(
            "INSERT INTO rule (code, class, kind, level, selector, params) VALUES ('test_data', 'data', 'range', 'warning', '{}', '{}')"
        )
        conn.execute(
            "INSERT INTO alert (rule_id, class, level, series_id, entity_id, subject, opened_at, title) "
            "SELECT r.rule_id, v.cls, 'warning', v.series_id, v.entity_id, v.subject, '2026-01-01T10:00Z', v.title "
            "FROM (VALUES ('t_high', 'hazard', (SELECT series_id FROM series WHERE access_class = 'internal' ORDER BY 1 LIMIT 1), "
            "              NULL::bigint, 'series:hidden', 'SECRET-alert-hazard'), "
            "             ('test_data', 'data', 1, 1, 'series:1', 'SECRET-alert-data'), "
            "             ('test_data', 'system', NULL, NULL, 'scheduler:disk', 'SECRET-alert-system')) "
            "     AS v(code, cls, series_id, entity_id, subject, title) JOIN rule r ON r.code = v.code"
        )

        conn.execute(
            "INSERT INTO dashboard (slug, title_en, title_sl, access_class, spec) VALUES "
            "('hidden-dashboard', 'SECRET-dashboard', 'SECRET-dashboard', 'internal', %(spec)s), "
            "('public-dashboard', 'Open', 'Open', 'public', %(spec)s)",
            {"spec": json.dumps({"layout": [], "filters": {}, "widgets": {}})},
        )

        # the portal of an organisation that nobody here belongs to
        conn.execute(
            "INSERT INTO org (slug, title_en, title_sl, municipality_id, emblem, emblem_type, emblem_alt_en, emblem_alt_sl) "
            "SELECT 'hidden-org', 'SECRET-org', 'SECRET-org', entity_id, 'SECRET-emblem'::bytea, 'image/png', 'SECRET-alt', 'SECRET-alt' "
            "FROM entity WHERE type = 'municipality' ORDER BY entity_id LIMIT 1"
        )

        # a scenario that has run: its title, its assumptions and a result
        limits = [{"code": "L", "en": "x", "sl": "x"}]
        summary = {"assumptions": {"footprint": {"kind": "zone", "scenario": "Q100"}}, "base_time": "2026-01-01T00:00:00Z",
                   "method": {"type": "exposure", "version": "1"}, "claim": "count", "experimental": True, "inputs": {},
                   "limits": limits, "headline": [], "excluded": []}  # fmt: skip
        conn.execute(
            "WITH s AS (INSERT INTO scenario (type, title, spec, owner) VALUES ('exposure', 'SECRET-scenario', %s, 'x') RETURNING scenario_id), "
            "r AS (INSERT INTO scenario_run (scenario_id, status, base_time, summary) SELECT scenario_id, 'done', now(), %s FROM s "
            "RETURNING scenario_run_id) INSERT INTO scenario_result (scenario_run_id, indicator, value, attrs, geom) "
            "SELECT scenario_run_id, 'people_in_area', 1, %s, ST_SetSRID(ST_MakePoint(14.5, 46), 4326) FROM r",
            [
                json.dumps(summary["assumptions"]),
                json.dumps(summary),
                json.dumps({"claim": "count", "use": "SECRET-result"}),
            ],
        )

        def ids(query):
            return [r[0] for r in conn.execute(query).fetchall()]

        values = {
            "hidden_series": ids("SELECT series_id FROM series WHERE access_class <> 'public' ORDER BY 1 LIMIT 2"),
            "public_series": ids("SELECT series_id FROM series WHERE access_class = 'public' ORDER BY 1 LIMIT 1"),
            "hidden_entity": ids("SELECT entity_id FROM entity WHERE access_class <> 'public' ORDER BY 1"),
            "public_entity": ids("SELECT entity_id FROM entity WHERE access_class = 'public' ORDER BY 1 LIMIT 1"),
            "public_town": ids("SELECT entity_id FROM entity WHERE type = 'municipality' ORDER BY 1 LIMIT 1"),
            "hidden_event": ids("SELECT event_id FROM event WHERE access_class <> 'public' ORDER BY 1"),
            "hidden_alert": ids("SELECT alert_id FROM alert WHERE title LIKE 'SECRET-alert-%' ORDER BY 1"),
            "public_alert": ids("SELECT alert_id FROM alert WHERE title NOT LIKE 'SECRET%' ORDER BY 1 LIMIT 1"),
            "public_event": ids("SELECT event_id FROM event WHERE access_class = 'public' ORDER BY 1"),
            "hidden_scenario": ids("SELECT scenario_id FROM scenario"),
            "hidden_run": ids("SELECT scenario_run_id FROM scenario_run"),
            "hidden_key": ids("SELECT key FROM series WHERE access_class <> 'public' ORDER BY 1 LIMIT 1"),
        }
        words = (
            ids("SELECT name FROM source WHERE access_class <> 'public'")
            + ids("SELECT name FROM entity WHERE access_class <> 'public'")
            + ids("SELECT key FROM series WHERE access_class <> 'public' ORDER BY 1 LIMIT 3")
            + ids("SELECT ext_id FROM event WHERE access_class <> 'public'")
            + [
                "SECRET-note-a",
                "SECRET-note-b",
                "SECRET-alert-hazard",
                "SECRET-alert-data",
                "SECRET-alert-system",
                "SECRET-dashboard",
                "SECRET-org",
                "SECRET-emblem",
                "SECRET-alt",
                "SECRET-scenario",
                "SECRET-result",
            ]
        )
        nobody = auth.users.create(conn, auth.Access.system(), "nobody", "No Grants", "Elsewhere")
        root = auth.users.create(conn, auth.Access.system(), "root", "Root", "Here", role="admin")
    assert all(values.values()) and len(words) >= 9
    return values, words, nobody, root


def _fill(names, table, values):
    """(values for the names, whether a hidden thing is among them). Every combination is too many:
    one call per value of each name, the others at their first value."""
    unknown = [n for n in names if n not in table]
    assert not unknown, f"the walk does not know what to put for {unknown}: add it to PATH_VALUES or REQUIRED"

    def real(v):
        return values[v] if isinstance(v, str) and v in values else [v]

    def is_hidden(option):
        return isinstance(option, str) and (option.startswith("hidden") or option == "sunseed")

    first = {n: real(table[n][0])[0] for n in names}
    yield dict(first), any(is_hidden(table[n][0]) for n in names)
    for n in names:
        for option in table[n]:
            for v in real(option):
                if v != first[n]:
                    others = any(is_hidden(table[m][0]) for m in names if m != n)
                    yield {**first, n: v}, others or is_hidden(option)


def _calls(route, values):
    """(address, arguments, whether a hidden thing is named in the path) for one GET endpoint."""
    path_names = [p.name for p in route.dependant.path_params]
    query = {p.alias: p for p in _query_params(route.dependant)}
    required = {n: None for n, p in query.items() if p.field_info.is_required()}
    missing = [n for n in required if n not in REQUIRED]
    assert not missing, f"{route.path}: the walk does not know a value for the required {missing}: add it to REQUIRED"
    base = {n: (values[REQUIRED[n]][0] if REQUIRED[n] in values else REQUIRED[n]) for n in required}
    for path_values, names_hidden in _fill(path_names, PATH_VALUES, values):
        url = PREFIX + route.path.format(**path_values)
        yield url, dict(base), names_hidden
        for name, options in PROBES.items():
            if name not in query:
                continue
            for option in options:
                for v in values[option] if isinstance(option, str) and option in values else [option]:
                    yield url, {**base, name: v}, names_hidden


def _query_params(dependant):
    yield from dependant.query_params
    for d in dependant.dependencies:
        yield from _query_params(d)


def _walk(application, client, values):
    """Call every GET endpoint; give back (address, arguments, hidden named in the path, answer, its text)."""
    out = []
    for route in _routes():
        if "GET" not in route.methods:
            continue
        for url, params, names_hidden in _calls(route, values):
            r = client.get(url, params=params)
            # a failure names the address that was asked for (`instance`): the caller's own words, not ours
            out.append((url, params, names_hidden, r, r.text.replace(url, "")))
    return out


def test_without_grants_no_get_endpoint_gives_anything_hidden(app, hidden, monkeypatch):  # noqa: F811
    values, words, nobody, root = hidden
    app.state.anonymous_per_minute = app.state.authenticated_per_minute = 100_000
    monkeypatch.setattr(auth, "login_limiter", auth.Limiter(limit=100_000))

    def resolve(conn, session_cookie=None, bearer=None, ip=None):
        return auth.for_user(conn, int(bearer), via="session")

    monkeypatch.setattr(deps, "resolve", resolve)

    def client(user_id=None):
        headers = {"Authorization": f"Bearer {user_id}"} if user_id else {}
        return TestClient(app, headers=headers, follow_redirects=False)

    # the anonymous caller and the one without grants go first, twice: an answer cached for the
    # admin in between must not come back to them
    order = [("anonymous", None), ("no grants", nobody), ("admin", root), ("anonymous", None), ("no grants", nobody)]
    seen_by_admin, n_calls = set(), 0
    for who, user_id in order:
        for url, params, names_hidden, r, text in _walk(app, client(user_id), values):
            n_calls += 1
            what = f"{who}: GET {url} {params} -> {r.status_code}"
            assert r.status_code in (200, 303, 401, 403, 404, 422), what
            if who == "admin":
                seen_by_admin |= {w for w in words if w in text}
                continue
            leaked = [w for w in words if w in text]
            assert not leaked, f"{what} shows {leaked}"
            if names_hidden and "/auth/" not in url and "/ops/" not in url:
                # 422: an argument was refused before anything was looked up, the same for any id
                allowed = (401, 404, 422) if "/scenario" in url and who == "anonymous" else (404, 422)
                assert r.status_code in allowed, f"{what}: a hidden thing must answer as one that does not exist"
            if "/scenario" in url and who == "anonymous":
                assert r.status_code == 401, what  # nothing of scenarios without a login, whatever is named
            if "/ops/" in url:
                assert r.status_code in (401, 403), what
    assert n_calls > 400
    # the walk is only worth something if it reaches the hidden things: the admin saw every one of them
    assert seen_by_admin == set(words), f"the walk never showed the admin {sorted(set(words) - seen_by_admin)}"


def test_a_grant_opens_exactly_its_source(app, hidden, monkeypatch):  # noqa: F811
    values, words, nobody, _ = hidden
    app.state.authenticated_per_minute = 100_000
    monkeypatch.setattr(deps, "resolve", lambda conn, **kw: auth.for_user(conn, nobody, via="session"))
    client = TestClient(app, headers={"Authorization": "Bearer x"})
    with twin_connection(app, hidden) as conn:
        auth.users.grant(conn, auth.Access.system(), "arso_live", user_id=nobody)  # restricted of a public source
    text = "".join(t for *_, t in _walk(app, client, values))
    assert "SECRET-restricted" in text and "SECRET-note-b" in text
    assert not [w for w in words if w in text and w not in ("SECRET-restricted", "SECRET-note-b")]


def twin_connection(application, hidden_fixture):
    from soca_fm.store import db as store_db

    return store_db.connect()


# ------------------------------------------------------------------ power cuts (D-145)
# Who reads the table of events. Alerts, messages, webhooks, reports and downloads do not, so nothing of a power cut
# reaches them. A new reader fails the test below: first see to it that it asks for ``access``, or that what it makes
# of the events is only for those who may see them; then add it here.
EVENT_READERS = {
    "store/queries/events.py": "the API's events: takes access",
    "store/queries/tiles.py": "the tiles: takes access",
    "store/queries/flow.py": "counts per source: takes access",
    "store/queries/arrivals.py": "counts and types per source: takes access",
    "store/queries/demo.py": "the day of the past on the board: takes access, and asks only for interventions",
    "store/queries/safety.py": "counts by municipality for a portal: takes access",
    "store/queries/registry.py": "the number of all events, for the front page",
    "registry/inventory.py": "a table for the repository: numbers per source",
    "infra/eic.py": "links ENTSO-E's outages to plants",
    "scenarios/breaks.py": "roads closed for the winter: served only to who sees internal data and the source of the events",
    "rules/alerts.py": "writes the events of its own alerts",
    "rules/replay.py": "rules tried on the past: a temporary table of its own",
}


def test_every_reader_of_events_is_known():
    reads = re.compile(r"\b(?:FROM|JOIN|INTO|UPDATE)\s+event\b(?!\s*=)")
    found = {p.relative_to(SRC).as_posix() for p in SRC.rglob("*.py") if reads.search(p.read_text(encoding="utf-8"))}
    found = {p for p in found if not p.startswith("events/")}  # the importers
    assert found - set(EVENT_READERS) == set(), "new readers of events: see the comment above"
    from soca_fm.events.counts import COUNTS

    assert not [
        c for c in COUNTS if c.source == "power_cuts" or c.code.startswith("power_cut")
    ]  # no public series of them


def test_a_power_cut_appears_nowhere_without_a_grant(app, hidden, monkeypatch):  # noqa: F811
    """Today's cut, in every GET endpoint: list, one event, counts, density, tiles, board, search, dashboards,
    downloads. Not its words for anybody without a grant, and no difference in what is counted or drawn."""
    from soca_fm.events import store as event_store
    from soca_fm.registry import sources

    values, _, nobody, root = hidden
    app.state.anonymous_per_minute = app.state.authenticated_per_minute = 100_000
    monkeypatch.setattr(auth, "login_limiter", auth.Limiter(limit=100_000))
    monkeypatch.setattr(
        deps,
        "resolve",
        lambda conn, session_cookie=None, bearer=None, ip=None: auth.for_user(conn, int(bearer), via="session"),
    )
    clients = {
        who: TestClient(app, headers={"Authorization": f"Bearer {uid}"} if uid else {}, follow_redirects=False)
        for who, uid in (("anonymous", None), ("no grants", nobody), ("admin", root))
    }
    counted = [
        ("/events", {"type": "power_cut"}),
        ("/events", {"phase": "now"}),
        ("/events", {"phase": "coming"}),
        ("/events", {"phase": "over"}),
        ("/events", {"type": "power_cut", "format": "geojson"}),
        ("/events/summary", {"days": 2}),
        ("/events/density", {"type": "power_cut", "period": "month"}),
        ("/tiles/events/7/69/45.mvt", {"days": 7}),
    ]

    def look(who):
        app.state.cache.clear()
        answers = [clients[who].get(PREFIX + path, params=params) for path, params in counted]
        assert [r.status_code for r in answers if r.status_code not in (200, 204)] == [], who
        return [re.sub(rb"\d{4}-\d\d-\d\dT[\d:.]+(?:Z|\+00:00)", b"T", r.content) for r in answers]

    with twin_connection(app, hidden) as conn:
        event_store.sync_types(conn)
        source_id = sources.ensure(conn, "power_cuts")
    before = {who: look(who) for who in clients}
    with twin_connection(app, hidden) as conn:
        (event_id,) = conn.execute(
            "INSERT INTO event (type, source_id, ext_id, t_start, t_end, geom, entity_id, access_class, attrs) "
            "SELECT 'power_cut_unplanned', source_id, 'maribor:SECRET-cut', now() - interval '1 hour', now() + interval '2 hours', "
            "ST_SetSRID(ST_MakePoint(14.5, 46.05), 4326), 1, access_class, %s FROM source WHERE source_id = %s RETURNING event_id",
            [json.dumps({"station": "SECRET-station", "distributor": "Elektro Maribor"}), source_id],
        ).fetchone()
        for starts in (-30, 30):  # one that is over and one that comes: each phase has something to hide
            conn.execute(
                "INSERT INTO event (type, source_id, ext_id, t_start, t_end, access_class, attrs) "
                "SELECT 'power_cut_planned', source_id, 'maribor:SECRET-cut' || %(h)s, now() + make_interval(hours => %(h)s), "
                "now() + make_interval(hours => %(h)s + 2), access_class, '{}' FROM source WHERE source_id = %(source)s",
                {"h": starts, "source": source_id},
            )
    after = {who: look(who) for who in clients}
    assert after["anonymous"] == before["anonymous"] and after["no grants"] == before["no grants"]
    assert all(a != b for a, b in zip(after["admin"], before["admin"], strict=True))  # each of them can show it

    words = ["SECRET-cut", "SECRET-station", "power_cuts"]
    with_cut = {**values, "hidden_event": [event_id]}
    for who in ("admin", "anonymous", "no grants"):  # the admin first: a cached answer must not come back to the others
        seen = set()
        for url, params, _, _, text in _walk(app, clients[who], with_cut):
            here = {w for w in words if w in text}
            seen |= here
            assert who == "admin" or not here, f"{who}: GET {url} {params} shows {here}"
        assert seen == (set(words) if who == "admin" else set()), who
