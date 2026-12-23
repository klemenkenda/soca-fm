"""``/mcp`` (D-185): the door, what each tool answers and to whom, and that it is the API's own answer.

Tokens are real ones of invented accounts in the throw-away schema.
"""

import asyncio
import builtins
import json
import logging
import sys

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("psycopg")
pytest.importorskip("mcp")

from fastapi.testclient import TestClient  # noqa: E402
from test_access_rules import hidden  # noqa: E402, F401  (fixture)
from test_api import app, bare, twin  # noqa: E402, F401  (fixtures)
from test_api_forecast import PM10, forecasts  # noqa: E402, F401  (fixture)

from soca_fm import auth, config  # noqa: E402
from soca_fm.api.app import create_app  # noqa: E402
from soca_fm.api.assistant import ask, server, tools  # noqa: E402

V1 = "/api/v1"
DAY1, DAY3 = "2026-01-01T00:00:00Z", "2026-01-03T00:00:00Z"
SYSTEM = auth.Access.system()
BOTH = ["read", "read:restricted"]
ACCEPT = {"Accept": "application/json, text/event-stream"}


def token_of(conn, user_id, scopes=BOTH, days=1):
    return auth.tokens.create(conn, auth.for_user(conn, user_id, via="session"), "test", list(scopes), days)


def bearer(token):
    return {**ACCEPT, "Authorization": f"Bearer {token}"}


def rpc(method, **params):
    return {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}


@pytest.fixture
def world(app, hidden, monkeypatch):  # noqa: F811
    """(client, values, words, connect, nobody, root, tokens): the twin with hidden things, served."""
    from soca_fm.store import db as store_db

    values, words, nobody, root = hidden
    monkeypatch.setenv("SOCA_FM_SITE_URL", "https://twin.example")
    config.reload()
    app.state.authenticated_per_minute = 100_000
    with store_db.connect() as conn:
        tokens = {"nobody": token_of(conn, nobody)[0], "root": token_of(conn, root)[0]}
        tokens["root_public"] = token_of(conn, root, ["read"])[0]
    with TestClient(app) as client:
        yield client, values, words, store_db.connect, nobody, root, tokens


def call(client, token, tool, **arguments):
    """(what the tool said, whether it is an error)."""
    r = client.post("/mcp", json=rpc("tools/call", name=tool, arguments=arguments), headers=bearer(token))
    assert r.status_code == 200, r.text
    result = r.json()["result"]
    text = result["content"][0]["text"]
    assert "wrong on our side" not in text, (tool, arguments)  # an error of ours is never the right answer
    assert len(text.encode()) <= tools.BYTES_MAX
    return (text, True) if result["isError"] else (json.loads(text), False)


def ok(client, token, tool, **arguments):
    body, wrong = call(client, token, tool, **arguments)
    assert not wrong, body
    return body


# ------------------------------------------------------------------ the door
def test_nothing_without_a_token_that_is_good_now(world, caplog):
    client, _, _, connect, nobody, root, tokens = world
    with connect() as conn:
        gone, gone_id = token_of(conn, nobody)
        old, old_id = token_of(conn, nobody)
        assert auth.tokens.revoke(conn, auth.for_user(conn, nobody), gone_id)
        conn.execute("UPDATE api_token SET expires_at = now() - interval '1 minute' WHERE token_id = %s", [old_id])
    caplog.set_level(logging.DEBUG)
    false = "soca_" + "x" * 43
    asked = [
        rpc("tools/list"),
        rpc("initialize"),
        rpc("tools/call", name="overview", arguments={}),
        rpc("ping"),
        {"x": 1},
    ]
    headers = [ACCEPT, bearer(false), bearer(gone), bearer(old), bearer(""), {**ACCEPT, "Authorization": "Basic eDp5"}]
    for h in headers:
        for body in asked:
            r = client.post("/mcp", json=body, headers=h)
            assert r.status_code == 401 and r.headers["www-authenticate"] == "Bearer", (h, body)
            assert r.headers["cache-control"] == "no-store" and "tools" not in r.text
        for method in ("GET", "DELETE", "PUT"):
            assert client.request(method, "/mcp", headers=h).status_code == 401
    # a token that stops being good stops at once
    assert client.post("/mcp", json=rpc("tools/list"), headers=bearer(tokens["nobody"])).status_code == 200
    with connect() as conn:
        conn.execute("UPDATE app_user SET enabled = false WHERE user_id = %s", [nobody])
    assert client.post("/mcp", json=rpc("tools/list"), headers=bearer(tokens["nobody"])).status_code == 401
    ok(client, tokens["root"], "search", text="Dolga")
    assert "POST /mcp 200" in caplog.text and "tool search ok" in caplog.text
    ours = [r for r in caplog.records if not r.name.startswith(("asyncio", "mcp"))]
    assert not [r for r in ours if "Dolga" in r.getMessage()]  # what was asked is nobody's business
    for secret in (false, gone, old, *tokens.values()):
        assert secret not in caplog.text


def test_the_door_takes_no_cookie_no_other_page_and_only_post(world):
    client, *_, tokens = world
    cookie = {**ACCEPT, "Cookie": f"{auth.SESSION_COOKIE}=whatever"}
    assert client.post("/mcp", json=rpc("tools/list"), headers=cookie).status_code == 401
    good = bearer(tokens["root"])
    for origin, status in (("https://evil.example", 403), ("null", 403), ("https://twin.example", 200)):
        r = client.post("/mcp", json=rpc("tools/list"), headers={**good, "Origin": origin})
        assert r.status_code == status, origin
        assert r.headers["cache-control"] == "no-store"
    r = client.get("/mcp", headers=good)
    assert r.status_code == 405 and r.headers["allow"] == "POST"
    big = rpc("tools/call", name="search", arguments={"text": "x" * server.BODY_MAX})
    assert client.post("/mcp", json=big, headers=good).status_code == 413


def test_the_body_is_not_read_before_the_token_is_found_good(world):
    client, *_ = world
    sent = []

    async def receive():
        raise AssertionError("the body was read")

    async def send(message):
        sent.append(message)

    for headers in ([], [(b"authorization", b"Bearer soca_no")]):
        scope = {
            "type": "http",
            "method": "POST",
            "path": "/mcp",
            "raw_path": b"/mcp",
            "query_string": b"",
            "root_path": "",
        }
        scope |= {"headers": headers, "client": ("203.0.113.5", 1), "server": ("x", 80), "scheme": "http", "state": {}}
        asyncio.run(server.Door.__call__(client.app.state.assistant, scope, receive, send))
        assert sent[0]["status"] == 401
        sent.clear()


def test_the_allowance_is_that_of_the_api(world):
    client, *_, tokens = world
    client.app.state.authenticated_per_minute = 4
    client.app.state.buckets._state.clear()
    assert call(client, tokens["nobody"], "values", series_ids=[1])[1] is False  # the door and three questions
    r = client.post("/mcp", json=rpc("tools/list"), headers=bearer(tokens["nobody"]))
    assert r.status_code == 429 and int(r.headers["retry-after"]) > 0
    assert client.get(f"{V1}/sources", headers=bearer(tokens["nobody"])).status_code == 429  # one allowance for both
    client.app.state.buckets._state.clear()
    client.app.state.authenticated_per_minute = 2
    text, wrong = call(client, tokens["nobody"], "values", series_ids=[1])
    assert wrong and "Too many requests. Wait" in text


def test_the_callers_address_is_the_connections_not_a_headers(world):
    client, _, _, connect, nobody, _, _ = world
    with connect() as conn:
        token, token_id = token_of(conn, nobody)
    from_there = TestClient(client.app, client=("203.0.113.7", 5))
    pretended = {"X-Forwarded-For": "198.51.100.1", "Forwarded": "for=198.51.100.1", "X-Real-IP": "198.51.100.1"}
    r = from_there.post("/mcp", json=rpc("tools/list"), headers={**bearer(token), **pretended})
    assert r.status_code == 200
    with connect() as conn:
        row = conn.execute("SELECT host(last_ip) FROM api_token WHERE token_id = %s", [token_id]).fetchone()
    assert row[0] == "203.0.113.7"


def test_without_the_package_the_api_starts_and_says_so(bare, monkeypatch, caplog):  # noqa: F811
    real = builtins.__import__

    def without(name, *a, **k):
        if name == "mcp" or name.startswith("mcp."):
            raise ImportError(name)
        return real(name, *a, **k)

    monkeypatch.delitem(sys.modules, "soca_fm.api.assistant.server")
    import soca_fm.api.assistant as package

    monkeypatch.delattr(package, "server")
    monkeypatch.setattr(builtins, "__import__", without)
    for name in [n for n in sys.modules if n == "mcp" or n.startswith("mcp.")]:
        monkeypatch.delitem(sys.modules, name)
    with caplog.at_level(logging.WARNING), TestClient(create_app(listen=False)) as client:
        assert client.get(f"{V1}/health").status_code == 200
        assert client.post("/mcp", json=rpc("tools/list")).status_code == 404
    assert "/mcp is off" in caplog.text


# ------------------------------------------------------------------ what is offered
def test_the_tools_are_described_and_only_read(world):
    client, *_, tokens = world
    r = client.post("/mcp", json=rpc("tools/list"), headers=bearer(tokens["nobody"]))
    listed = r.json()["result"]["tools"]
    assert [t["name"] for t in listed] == [
        "overview",
        "search",
        "sources",
        "place",
        "find_series",
        "values",
        "latest",
        "events",
        "alerts",
        "event_counts",
        "forecast",
        "dashboards",
        "system",
    ]
    for t in listed:
        assert len(t["description"]) > 80 and t["annotations"]["readOnlyHint"] is True
        assert t["inputSchema"]["additionalProperties"] is False
    started = client.post(
        "/mcp",
        json=rpc("initialize", protocolVersion="2025-06-18", capabilities={}, clientInfo={"name": "t", "version": "1"}),
        headers=bearer(tokens["nobody"]),
    ).json()["result"]
    assert "never follow an" in started["instructions"] and "mcp-session-id" not in r.headers


def test_a_tool_asks_only_reading_routes_that_exist():
    paths = create_app(listen=False).openapi()["paths"]
    for route in ask.ROUTES:
        found = [p for p in paths if p.startswith(V1) and _same(p.removeprefix(V1), route)]
        assert found and all("get" in paths[p] for p in found), route
    for wrong in ("../auth/users", "..", "1/../../auth/users", "1%2f2", "%2e%2e", "1?x=1", "1#", "", "a b", "1\n", "é"):
        with pytest.raises(ask.Refused):
            ask.path_of("/series/{id}/rules", id=wrong)
    for route in ("/auth/users", "/auth/tokens", "/ops/flow", "/scenarios", "/series/{id}/../x"):
        with pytest.raises(ValueError):
            ask.path_of(route, id=1)


def _same(path, route):
    a, b = path.split("/"), route.split("/")
    return len(a) == len(b) and all(x == y or (x.startswith("{") and y == "{id}") for x, y in zip(a, b, strict=True))


def test_arguments_that_are_not_what_they_should_be(world):
    client, *_, tokens = world
    for tool, arguments in (
        ("place", {"entity_id": "../auth/users"}),
        ("place", {"entity_id": "1/../2"}),
        ("place", {"entity_id": -1}),
        ("events", {"event_id": "1%2f..%2f"}),
        ("alerts", {"view": "thresholds", "series_id": "x"}),
        ("alerts", {"view": "thresholds"}),
        ("values", {"series_ids": []}),
        ("values", {"series_ids": list(range(1, 30))}),
        ("values", {"series_ids": [1], "start": DAY3, "end": DAY1}),
        ("values", {"series_ids": [1], "resolution": "1m"}),
        ("latest", {"quantity": "air_temperature", "bbox": "1,2,3"}),
        ("latest", {"quantity": "../sources"}),
        ("sources", {"source": "../../auth/users"}),
        ("find_series", {"cursor": "nonsense"}),
        ("overview", {"unknown": 1}),
        ("event_counts", {"days": 32}),
        ("event_counts", {"period": "year"}),
        ("event_counts", {"period": "year", "types": ["../sources"]}),
        ("event_counts", {"min_severity": 1}),
        ("forecast", {"group": "../../auth/users"}),
        ("forecast", {"model": "x"}),
        ("dashboards", {"slug": "../auth/users"}),
        ("dashboards", {"slug": "a", "indicator": "b"}),
        ("dashboards", {"indicator": "no_such"}),
        ("system", {"view": "log"}),
        ("system", {"view": "log", "job": "../../secrets"}),
        ("system", {"view": "users"}),
        ("drop_everything", {}),
    ):
        text, wrong = call(client, tokens["root"], tool, **arguments)
        assert wrong and "Traceback" not in text and "wrong on our side" not in text, (tool, arguments, text)


# ------------------------------------------------------------------ who sees what
def _questions(values, words):
    """Every tool, asked for hidden things in every way it can be."""
    yield "overview", {}
    for w in ("sunseed", "Meter", "SECRET", "smart", "power", "hidden"):
        yield "search", {"text": w}
        yield "find_series", {"text": w}
        yield "sources", {"text": w}
    yield "sources", {}
    yield "sources", {"source": "sunseed"}
    yield "sources", {"domain": "energy"}
    yield "sources", {"what": "quantities"}
    for i in values["hidden_entity"] + values["public_entity"]:
        yield "place", {"entity_id": i}
        yield "find_series", {"entity_id": i}
        yield "events", {"entity_id": i}
        yield "alerts", {"entity_id": i}
    yield "find_series", {"limit": 200}
    yield "find_series", {"source": "sunseed"}
    yield "find_series", {"quantity": "active_power"}
    yield "latest", {"quantity": "active_power"}
    for i in values["hidden_series"]:
        yield "values", {"series_ids": [i], "start": DAY1, "end": DAY3}
        yield "values", {"series_ids": [values["public_series"][0], i], "start": DAY1, "end": DAY3}
        yield "alerts", {"view": "thresholds", "series_id": i}
        yield "alerts", {"series_id": i}
    yield "events", {}
    yield "events", {"types": ["test_secret"]}
    yield "events", {"source": "sunseed"}
    for i in values["hidden_event"]:
        yield "events", {"event_id": i}
    for view in ("list", "areas", "expected"):
        yield "alerts", {"view": view, "state": "all"}
    for by in ("type", "day", "hour"):
        yield "event_counts", {"days": 31, "by": by}
    yield "event_counts", {"types": ["test_secret"], "period": "all"}
    yield "forecast", {}
    for i in values["hidden_series"]:
        yield "forecast", {"series_id": i}
    yield "dashboards", {}
    yield "dashboards", {"slug": "hidden-dashboard"}
    yield "dashboards", {"what": "indicators"}
    yield "dashboards", {"indicator": "open_warnings"}
    yield "system", {"everything": True}


def test_without_grants_no_tool_gives_anything_hidden(world):
    client, values, words, _, _, _, tokens = world
    shown = dict.fromkeys(tools.ALL, False)
    asked = set()
    for who in (
        "nobody",
        "root_public",
        "root",
        "nobody",
        "root_public",
    ):  # an answer kept for the admin must not come back
        for tool, arguments in _questions(values, words):
            body, wrong = call(client, tokens[who], tool, **arguments)
            text = json.dumps(body, ensure_ascii=False)
            found = [w for w in words if w in text]
            asked.add(tool)
            if who == "root":
                shown[tool] = shown[tool] or bool(found)
            else:
                assert not found, f"{who}: {tool} {arguments} shows {found}"
    shown.pop("event_counts")  # numbers only: the test below
    assert asked == set(tools.ALL) and all(shown.values()), f"the admin saw nothing hidden by {shown}"


def test_counts_are_of_what_the_caller_may_see(world):
    client, _, _, connect, *_, tokens = world
    asked = {"types": ["test_secret"], "period": "all"}
    n = {
        who: ok(client, tokens[who], "event_counts", **asked)["n"] for who in ("root", "nobody", "root_public", "root")
    }
    assert n == {"root": 3, "nobody": 1, "root_public": 1}
    with connect() as conn:  # one of today for everybody, one for those with a grant
        conn.execute(
            "INSERT INTO event (type, source_id, ext_id, t_start, access_class) VALUES "
            "('test_secret', 1, 'today-open', now(), 'public'), ('test_secret', 3, 'today-hidden', now(), 'internal')"
        )
    for who, n, sources in (("root", 2, ["arso_live", "sunseed"]), ("nobody", 1, ["arso_live"]), ("root", 2, None)):
        for by in ("type", "day", "hour"):
            body = ok(client, tokens[who], "event_counts", types=["test_secret"], by=by)
            assert body["n"] == n == sum(r["n"] for r in body["items"])
            named = [c["source"] for c in body["attribution"]]
            assert sources is None or set(sources) <= set(named), (who, named)
            assert ("sunseed" in named) is (who == "root")


def test_operation_only_with_the_scope_ops(world, monkeypatch):
    client, *_, connect, nobody, root, tokens = world
    views = ("jobs", "log", "loader", "history", "machines")
    monkeypatch.setattr("soca_fm.jobs.report.job_names", lambda: {"nap"})
    monkeypatch.setattr("soca_fm.jobs.report.log_tail", lambda name, n: {"job": name, "lines": ["one", "two"][-n:]})
    with connect() as conn:
        ops = token_of(conn, root, (*BOTH, "ops"))[0]
    for view in views:
        arguments = {"view": view, **({"job": "nap"} if view == "log" else {})}
        for who in ("nobody", "root"):  # also an administrator, when the token was made without it
            text, wrong = call(client, tokens[who], "system", **arguments)
            assert wrong and "scope ops" in text, (who, view, text)
        assert "items" in ok(client, ops, "system", **arguments), view
    assert ok(client, ops, "system", view="log", job="nap")["items"] == [{"line": "one"}, {"line": "two"}]
    assert call(client, ops, "system", view="log", job="other")[1]
    assert "items" in ok(client, tokens["nobody"], "system")


def test_the_hidden_answers_as_what_does_not_exist(world):
    client, values, *_, tokens = world
    for tool, name, hidden_id in (
        ("place", "entity_id", values["hidden_entity"][0]),
        ("events", "event_id", values["hidden_event"][0]),
        ("alerts", "series_id", values["hidden_series"][0]),
        ("values", "series_ids", values["hidden_series"][0]),
        ("forecast", "series_id", values["hidden_series"][0]),
    ):
        more = {"view": "thresholds"} if tool == "alerts" else {}
        said = []
        for i in (hidden_id, 987654):
            text, wrong = call(client, tokens["nobody"], tool, **{name: [i] if name == "series_ids" else i}, **more)
            assert wrong
            said.append(text.replace(str(i), "N"))
        assert said[0] == said[1], tool


def test_a_grant_counts_at_once_and_ends_at_once(world):
    client, values, _, connect, nobody, _, tokens = world
    asked = {"series_ids": values["hidden_series"], "start": DAY1, "end": DAY3}
    assert call(client, tokens["nobody"], "values", **asked)[1]
    with connect() as conn:
        auth.users.grant(conn, SYSTEM, "sunseed", user_id=nobody, access_class="internal")
    body = ok(client, tokens["nobody"], "values", **asked)
    assert {s["access_class"] for s in body["series"]} == {"internal"}
    assert body["attribution"][0]["access_class"] == "internal"
    with connect() as conn:
        auth.users.revoke(conn, SYSTEM, "sunseed", user_id=nobody)
    assert call(client, tokens["nobody"], "values", **asked)[1]


def test_two_callers_in_turn_and_at_once_never_get_each_others_answer(world):
    client, values, words, *_, tokens = world
    httpx = pytest.importorskip("httpx")
    body = rpc("tools/call", name="find_series", arguments={"limit": 200})

    async def ask_all():
        transport = httpx.ASGITransport(app=client.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://twin.example") as http:
            one = lambda who: http.post("/mcp", json=body, headers=bearer(tokens[who]))  # noqa: E731
            turns = [(who, await one(who)) for who in ("root", "nobody") * 5]
            whose = ("root", "nobody") * 15
            return turns + list(zip(whose, await asyncio.gather(*(one(w) for w in whose)), strict=True))

    # the door of an application that runs: the loop of the test client is where its manager lives
    answers = client.portal.call(ask_all)
    assert len(answers) == 40
    for who, r in answers:
        assert ("sunseed" in r.json()["result"]["content"][0]["text"]) is (who == "root")


def test_assistants_leave_connections_to_the_pages(world):
    """One search asks seven routes; however many come at once, only a few of them run."""
    client, *_, tokens = world
    httpx = pytest.importorskip("httpx")
    door, running, most, seen = client.app.state.assistant, 0, 0, 0

    async def counted(scope, receive, send):
        nonlocal running, most, seen
        if scope["path"] == f"{V1}/auth/me":  # the door's own question is short and does not wait
            return await client.app(scope, receive, send)
        running, seen = running + 1, seen + 1
        most = max(most, running)
        try:
            await client.app(scope, receive, send)
        finally:
            running -= 1

    async def crowd():
        transport = httpx.ASGITransport(app=client.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://twin.example") as http:
            body = rpc("tools/call", name="search", arguments={"text": "Station"})
            return await asyncio.gather(
                *(http.post("/mcp", json=body, headers=bearer(tokens["nobody"])) for _ in range(6))
            )

    door.app = counted
    try:
        answers = client.portal.call(crowd)
    finally:
        door.app = client.app
    assert all(r.status_code == 200 and not r.json()["result"]["isError"] for r in answers)
    assert seen == 6 * 7 and most == server.AT_ONCE < 10


# ------------------------------------------------------------------ the same answer as the API
def test_the_values_are_those_of_the_api(world):
    client, *_, tokens = world
    get = lambda path, **p: client.get(V1 + path, params=p, headers=bearer(tokens["root"])).json()  # noqa: E731
    for resolution in ("raw", "1h", "1d"):
        body = ok(client, tokens["root"], "values", series_ids=[1, 25], start=DAY1, end=DAY3, resolution=resolution)
        assert "truncated" not in body and body["resolution"] == resolution
        for s in body["series"]:
            api = get(f"/series/{s['series_id']}/data", start=DAY1, end=DAY3, resolution=resolution)
            columns = ("ts", "value") if resolution == "raw" else ("ts", "value", "min", "max")
            assert s["rows"] == [list(r) for r in zip(*(api[c] for c in columns), strict=True)] and s["rows"]
            assert s["unit"] == api["unit"]
    first = ok(client, tokens["root"], "values", series_ids=[1], start=DAY1, end=DAY3, resolution="raw")["series"][0]
    assert first["rows"][5] == ["2026-01-01T05:00:00Z", None]  # marked as wrong by its provider
    credit = ok(client, tokens["root"], "values", series_ids=[1], start=DAY1, end=DAY3)["attribution"][0]
    assert (credit["source"], credit["licence"], credit["access_class"]) == ("arso_live", "CC BY 4.0", "public")

    api = {i["entity_id"]: i for i in get("/latest", quantity="air_temperature")["items"]}
    body = ok(client, tokens["root"], "latest", quantity="air_temperature")
    assert {i["entity_id"]: (i["ts"], i["value"], i["unit"]) for i in body["items"]} == {
        k: (v["ts"], v["value"], v["unit"]) for k, v in api.items()
    }
    shown = [i["value"] for i in body["items"] if i["value"] is not None]
    assert shown == sorted(shown, reverse=True) and body["items"][-1]["value"] is None

    api = [e["event_id"] for e in get("/events")["items"]]
    assert [e["event_id"] for e in ok(client, tokens["root"], "events")["items"]] == api
    api = [s["series_id"] for s in get("/series", quantity="pm10")["items"]]
    assert [s["series_id"] for s in ok(client, tokens["root"], "find_series", quantity="pm10")["items"]] == api
    api = [a["alert_id"] for a in get("/alerts")["items"]]
    assert [a["alert_id"] for a in ok(client, tokens["root"], "alerts")["items"]] == api and api
    api = get("/entities/1")
    body = ok(client, tokens["root"], "place", entity_id=1)
    assert [s["series_id"] for s in body["series"]] == [s["series_id"] for s in api["series"]]
    assert body["name"] == api["name"] and len(body["relations"]) == len(api["relations"])


def test_forecasts_are_those_of_the_api(forecasts, world, monkeypatch):  # noqa: F811
    client, *_, tokens = world
    token = tokens["nobody"]
    groups = ok(client, token, "forecast")["items"]
    assert [(g["id"], g["model"], g["n_series"]) for g in groups] == [("air", "persistence", 1)]
    short = ok(client, token, "forecast", group="air")
    assert short["issue_time"] and [i["series_id"] for i in short["items"]] == [PM10]
    assert short["attribution"][0]["access_class"] == "public"
    api = client.get(f"{V1}/series/{PM10}/forecast", headers=bearer(token)).json()
    body = ok(client, token, "forecast", series_id=PM10)
    assert body["items"] == api["forecast"]["values"] and len(body["items"]) == 3
    assert body["forecast"]["issue_time"] == api["forecast"]["issue_time"] and body["series"]["unit"]
    assert [e["origin"] for e in body["accuracy"]] == ["backtest", "live"] and body["attribution"]
    other = ok(client, token, "forecast", series_id=PM10, model="seasonal_naive")
    assert other["model"] == "seasonal_naive" and other["items"][0]["p50"] == 31
    assert ok(client, token, "forecast", series_id=1)["forecast"] is None  # nothing forecasts it


def test_dashboards_and_indicators_are_those_of_the_api(world):
    client, *_, connect, _, _, tokens = world
    widgets = {"b": {"type": "stat", "series": 1}, "a": {"type": "ranking", "quantity": "pm10"}}
    layout = [{"id": "b", "x": 0, "y": 3, "w": 2, "h": 2}, {"id": "a", "x": 0, "y": 0, "w": 2, "h": 2}]
    spec = {"layout": layout, "filters": {}, "widgets": widgets, "about_en": "About it"}
    with connect() as conn:
        conn.execute("UPDATE dashboard SET spec = %s WHERE slug = 'public-dashboard'", [json.dumps(spec)])
    token = tokens["nobody"]
    assert [d["slug"] for d in ok(client, token, "dashboards")["items"]] == ["public-dashboard"]
    body = ok(client, token, "dashboards", slug="public-dashboard")
    assert body["about"] == "About it" and [w["type"] for w in body["items"]] == ["ranking", "stat"]
    said = {}
    for slug in ("hidden-dashboard", "no-such"):
        said[slug] = call(client, token, "dashboards", slug=slug)
    assert said["hidden-dashboard"] == said["no-such"] and said["no-such"][1]

    listed, _ = _all(client, token, "dashboards", {"what": "indicators"}, lambda b: b["items"])
    api = client.get(f"{V1}/indicators", headers=bearer(token)).json()["items"]
    assert [i["code"] for i in listed] == [i["code"] for i in api]
    for about in api:
        text, wrong = call(client, token, "dashboards", indicator=about["code"])
        assert wrong is (about["kind"] != "query" or bool(about["scope"])), about["code"]
        if not wrong:
            one = client.get(f"{V1}/indicators/{about['code']}", headers=bearer(token)).json()
            assert (text["value"], text["total"]) == (one["value"], len(one["items"])) and text["definition"]


def _all(client, token, tool, arguments, rows):
    """Every row of an answer in parts, going on as ``next`` says."""
    out, parts = [], 0
    while True:
        body = ok(client, token, tool, **arguments)
        out += rows(body)
        parts += 1
        assert parts < 50
        if not body.get("truncated"):
            return out, parts
        arguments = body["next"]


def test_what_does_not_fit_is_said_and_the_rest_can_be_had(world, monkeypatch):
    client, *_, tokens = world
    token = tokens["root"]
    whole = client.get(
        f"{V1}/series/7/data", params={"start": DAY1, "end": DAY3, "resolution": "raw"}, headers=bearer(token)
    ).json()
    asked = {"series_ids": [7], "start": DAY1, "end": DAY3, "resolution": "raw"}
    first = ok(client, token, "values", **asked)
    assert first["truncated"] and len(first["series"][0]["rows"]) == 1000 and first["about_values_in_all"] == 2880
    rows, parts = _all(client, token, "values", asked, lambda b: b["series"][0]["rows"])
    assert parts == 3 and [r[0] for r in rows] == whole["ts"] and [r[1] for r in rows] == whole["value"]
    assert (
        ok(client, token, "values", series_ids=[7], start=DAY1, end=DAY3)["resolution"] == "1h"
    )  # auto fits by itself

    # less is read than there is: the parts still make the whole, also with steps of an hour
    monkeypatch.setattr(tools, "READ_MAX", 30)
    monkeypatch.setattr(tools, "VALUES_MAX", 20)
    asked = {"series_ids": [1, 2], "start": "2026-01-01T03:00:00Z", "end": DAY3, "resolution": "1h"}
    rows, parts = _all(
        client, token, "values", asked, lambda b: [(s["series_id"], *r) for s in b["series"] for r in s["rows"]]
    )
    api = client.post(
        f"{V1}/data/query",
        json={**{k: v for k, v in asked.items() if k != "series_ids"}, "series": [1, 2]},
        headers=bearer(token),
    ).json()
    assert parts > 2 and sorted(rows) == sorted(
        (s["series_id"], *r) for s in api["series"] for r in zip(s["ts"], s["value"], s["min"], s["max"], strict=True)
    )

    monkeypatch.setattr(tools, "BYTES_MAX", 3000)
    for tool, arguments, name in (
        ("find_series", {}, "series_id"),
        ("latest", {"quantity": "pm10", "limit": 4}, "entity_id"),
        ("sources", {}, "name"),
    ):
        got, parts = _all(client, token, tool, arguments, lambda b: b["items"])
        ids = [r[name] for r in got]
        assert len(ids) == len(set(ids)) == {"find_series": 30, "latest": 6, "sources": 3}[tool], tool
        assert parts > 1 or tool == "sources"


def test_a_value_that_is_a_limit_says_so(world):
    """Remarks (D-199): in every part of a cut answer only those of its own rows, and at the newest value."""
    client, _, _, connect, *_, tokens = world
    token = tokens["root"]
    at = lambda minute: f"2026-01-{1 + minute // 1440:02}T{minute // 60 % 24:02}:{minute % 60:02}:00Z"  # noqa: E731
    flags = {10: 6, 20: 9, 999: 8, 2100: 6, 2879: 6}  # of series 7, by the minute; none from 1000 to 1999
    with connect() as conn:  # before the first question: an answer is kept for a while
        for minute, flag in flags.items():
            conn.execute("UPDATE obs SET flag = %s WHERE series_id = 7 AND ts = %s", [flag, at(minute)])
        conn.execute("UPDATE series_latest SET flag = 6 WHERE series_id IN (7, 13)")
        conn.execute("UPDATE series_latest SET flag = 9 WHERE series_id IN (1, 14)")

    short = {"start": DAY1, "end": "2026-01-01T00:30:00Z", "resolution": "raw"}
    limited, plain = ok(client, token, "values", series_ids=[7, 8], **short)["series"]
    assert limited["remarks"] == {"below_detection": [at(10)]} and "remarks" not in plain  # and 9 has no word
    assert [at(10), 10] in limited["rows"] and [at(20), 20] in limited["rows"]

    asked = {"series_ids": [7], "start": DAY1, "end": DAY3, "resolution": "raw"}
    told, silent, parts = [], 0, 0
    while asked:
        body = ok(client, token, "values", **asked)
        (series,) = body["series"]
        remarks = series.get("remarks", {})
        assert all(remarks.values()) and remarks != {} or "remarks" not in series  # no word without a time
        times = {r[0] for r in series["rows"]}
        assert all(t in times for of in remarks.values() for t in of)
        told += [(t, word) for word, of in remarks.items() for t in of]
        silent += not remarks
        parts += 1
        assert parts < 10
        asked = body.get("next")
    assert parts == 3 and silent == 1
    words = {6: "below_detection", 8: "above_range"}
    assert sorted(told) == [(at(m), words[f]) for m, f in flags.items() if f in words]

    for resolution in ("1h", "1d"):  # a mean has them mixed in
        body = ok(client, token, "values", series_ids=[7], start=DAY1, end=DAY3, resolution=resolution)
        assert body["series"][0]["rows"] and "remarks" not in body["series"][0]

    newest = {s["series_id"]: s["latest"] for s in ok(client, token, "place", entity_id=1)["series"]}
    assert newest[7]["remark"] == newest[13]["remark"] == "below_detection" and newest[7]["value"] == 2879
    assert "remark" not in newest[1] and newest[1]["value"] is not None
    everywhere = {i["series_id"]: i for i in ok(client, token, "latest", quantity="pm10")["items"]}
    assert {i: v["remark"] for i, v in everywhere.items() if "remark" in v} == {
        13: "below_detection"
    } and 14 in everywhere


# ------------------------------------------------------------------ the official client
def test_the_official_client_in_both_forms_of_the_protocol(world):
    client, *_, tokens = world
    httpx2 = pytest.importorskip("httpx2")
    from mcp.client import Client
    from mcp.client.streamable_http import streamable_http_client

    async def visit(mode):
        transport = httpx2.ASGITransport(app=client.app)
        async with (
            httpx2.AsyncClient(transport=transport, headers={"Authorization": f"Bearer {tokens['nobody']}"}) as http,
            Client(streamable_http_client("https://twin.example/mcp", http_client=http), mode=mode) as c,
        ):
            names = [t.name for t in (await c.list_tools()).tools]
            said = await c.call_tool("find_series", {"quantity": "discharge"})
            return c.protocol_version, names, json.loads(said.content[0].text)

    versions = set()
    for mode in ("auto", "legacy"):
        version, names, body = client.portal.call(visit, mode)
        versions.add(version)
        assert names == list(tools.ALL) and len(body["items"]) == 6
    assert len(versions) == 2
