import json
import time

import pytest

from soca_fm.ingest import _eumetsat_auth as ea


def test_parse_code():
    assert ea.parse_code(" OC-1-abcdef\r\n", "s") == "OC-1-abcdef"
    assert ea.parse_code("https://api.eumetsat.int/cli#code=OC-1-abcdef&state=s", "s") == "OC-1-abcdef"
    with pytest.raises(ValueError):
        ea.parse_code("https://api.eumetsat.int/cli#code=OC-1-abcdef&state=old", "s")


def test_short_paste_is_refused():
    with pytest.raises(ValueError):
        ea.parse_code("\x16", "s")


class Answer:
    def __init__(self, status, body):
        self.status_code, self.body = status, body
        self.text = body if isinstance(body, str) else json.dumps(body)

    def raise_for_status(self):
        if self.status_code >= 400:
            raise ea.requests.HTTPError(str(self.status_code))

    def json(self):
        return json.loads(self.text)


@pytest.fixture
def eumetsat(tmp_path, monkeypatch):
    """Their server: ``answers`` are given in order, ``sent`` is what was asked."""
    class Server:
        answers: list = []
        sent: list = []

        def post(self, url, data, **kw):
            self.sent.append(data)
            return self.answers.pop(0)

    s = Server()
    s.answers, s.sent = [], []
    monkeypatch.setattr(ea, "TOKEN_FILE", tmp_path / "private" / "t.json")
    monkeypatch.setattr(ea.requests, "post", s.post)
    return s


def saved():
    return json.loads(ea.TOKEN_FILE.read_text())


def test_renewal_replaces_both_tokens(eumetsat):
    with pytest.raises(ea.LoginNeeded):
        ea.access_token()
    ea._save({"access_token": "a1", "refresh_token": "r1", "expires_in": 10}, logged_in=5.0)
    eumetsat.answers = [Answer(200, {"access_token": "a2", "refresh_token": "r2", "expires_in": 28800})]
    assert ea.access_token() == "a2" and eumetsat.sent[0]["refresh_token"] == "r1"
    assert saved()["refresh_token"] == "r2" and saved()["logged_in"] == 5.0
    assert ea.access_token() == "a2" and len(eumetsat.sent) == 1


def test_an_hourly_job_renews_before_the_token_runs_out(eumetsat):
    ea._save({"access_token": "a1", "refresh_token": "r1", "expires_in": 3700}, None)
    eumetsat.answers = [Answer(200, {"access_token": "a2", "refresh_token": "r2"})]
    assert ea.access_token() == "a2"


def test_after_a_refusal_nothing_is_sent_until_a_new_login(eumetsat):
    ea._save({"access_token": "a1", "refresh_token": "r1", "expires_in": 10}, None)
    eumetsat.answers = [Answer(401, {"error": "invalid_grant", "error_description": "Token expired", "more": "secret"})]
    said = []
    for _ in range(3):
        with pytest.raises(ea.LoginNeeded) as e:
            ea.access_token()
        said.append(str(e.value))
    assert len(eumetsat.sent) == 1
    assert said[0].startswith("EUMETSAT refused the login (HTTP 401, invalid_grant: Token expired, on ")
    assert said == [said[0]] * 3 and "secret" not in said[0]
    assert "r1" not in ea._refusal_file().read_text()

    ea._save({"access_token": "a3", "refresh_token": "r3", "expires_in": 10}, None)  # a person logged in
    eumetsat.answers = [Answer(200, {"access_token": "a4", "refresh_token": "r4"})]
    assert ea.access_token() == "a4"


def test_a_fault_of_their_server_is_no_refusal(eumetsat):
    ea._save({"access_token": "a1", "refresh_token": "r1", "expires_in": 10}, None)
    eumetsat.answers = [Answer(503, "busy"), Answer(200, {"access_token": "a2", "refresh_token": "r2"})]
    with pytest.raises(ea.requests.HTTPError):
        ea.access_token()
    assert ea.access_token() == "a2"


@pytest.mark.parametrize(
    "body, reason",
    [
        ({"error": "invalid_grant"}, "invalid_grant"),
        ({"error": "x", "error_description": "Ticket 'RT-7-aB3 not found"}, "x: Ticket '*** not found"),
        ({"error": "x", "error_description": "eyJhbGciOiJIUzUxMiJ9.eyJzdWIiOiIxIn0.c2ln"}, "x: ***"),
        ({"error": {"a": 1}, "message": "other"}, "no reason given"),
        (["a"], "no reason given"),
        ("<html>token</html>", "no reason given"),
    ],
)
def test_the_reason_never_holds_a_token(body, reason):
    assert ea._reason(Answer(401, body)) == reason
