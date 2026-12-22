"""Reports (plan 16, part D): made from what a visitor sees, kept, mailed only to whom it was asked for."""

import http.server
import json
import threading
import time
from email.message import EmailMessage

import pytest

from soca_fm import reports
from soca_fm.api import dashboards as files
from soca_fm.jobs import alerts, common
from soca_fm.reports import browser

PDF = b"%PDF-1.7" + b"x" * 1000


@pytest.fixture
def site(tmp_path, monkeypatch):
    answers = {"ready": {"database": True, "loader_lag_s": 60}}
    monkeypatch.setattr(
        common, "setting", lambda name, default="": {"SOCA_FM_SITE_URL": "https://site/"}.get(name, default)
    )
    monkeypatch.setattr(reports, "FOLDER", tmp_path)
    monkeypatch.setattr(
        reports, "_get", lambda url: answers["ready"] if url.endswith("/ready") else {"spec": {"layout": [1, 2]}}
    )
    return answers


def test_every_report_prints_a_dashboard_for_everybody():
    for r in reports.REPORTS.values():
        document = json.loads((files.FOLDER / f"{r.dashboard}.json").read_text(encoding="utf-8"))
        assert document["access_class"] == "public"
        assert set(r.title) == set(r.text) == {"sl", "en"}


def test_a_report_is_kept_and_mailed_to_each_by_itself(site, tmp_path):
    sent, asked = [], []

    def send(subject, body, to, pdf):
        sent.append((to, subject, body, pdf))
        return True

    path = reports.make(
        "daily", ["a@x", "b@x"], printer=lambda url, lang, widgets: asked.append((url, lang, widgets)) or PDF, send=send
    )
    assert asked == [("https://site/dashboards/daily-situation", "sl", 2)]
    assert path.read_bytes() == PDF and path.parent == tmp_path / "daily"
    assert [s[0] for s in sent] == ["a@x", "b@x"] and sent[0][3][1] == PDF and "Stanje dneva" in sent[0][1]
    line = json.loads((tmp_path / "log.jsonl").read_text(encoding="utf-8"))
    assert (line["sent"], line["failed"]) == (2, 0) and "a@x" not in json.dumps(line)


def test_without_an_address_nothing_is_sent(site):
    reports.make("daily", printer=lambda url, lang, widgets: PDF, send=lambda *a, **k: pytest.fail("sent"))


def test_one_refused_mail_does_not_stop_the_others(site, tmp_path):
    def send(subject, body, to, pdf):
        if to == "a@x":
            raise ConnectionError
        return True

    with pytest.raises(reports.Failed, match="1 of 2"):
        reports.make("daily", ["a@x", "b@x"], printer=lambda url, lang, widgets: PDF, send=send)
    assert json.loads((tmp_path / "log.jsonl").read_text(encoding="utf-8"))["sent"] == 1


@pytest.mark.parametrize("ready", [{"database": False}, {"database": True, "loader_lag_s": 9999}, {"database": True}])
def test_old_data_are_not_sent_as_todays(site, ready):
    site["ready"] = ready
    with pytest.raises(reports.Failed, match="not of now"):
        reports.make("daily", ["a@x"], printer=lambda url, lang, widgets: pytest.fail("printed"))


PAGE = """<meta charset=utf-8><section data-type=a>Reke</section><section data-type=b id=b>Nalagam \u2026</section><script>
fetch('/api/v1/slow').then(async (r) => { document.getElementById('b').innerHTML = r.ok ? await r.text() : '<p role=alert>x' })
</script>"""


@pytest.fixture
def slow():
    """A site with a widget whose answer takes a second and a half; ``status`` and ``answered`` are the test's to use."""

    class Handler(http.server.BaseHTTPRequestHandler):
        status, answered = 200, False

        def do_GET(self):
            page = self.path == "/"
            if self.path == "/api/v1/slow":
                time.sleep(1.5)
                Handler.answered = True
            self.send_response(200 if page else Handler.status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write((PAGE if page else "<b>Litija</b>").encode())

        def log_message(self, *a): ...

    try:
        browser.find()
    except reports.Failed:
        pytest.skip("no browser on this machine")
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/", Handler
    finally:
        server.shutdown()


def test_the_page_is_printed_when_all_of_it_is_there(slow):
    url, handler = slow
    assert browser.printed(url, "sl", 2).startswith(b"%PDF")
    assert handler.answered


def test_a_widget_that_was_refused_is_no_report(slow):
    url, handler = slow
    handler.status = 500
    with pytest.raises(reports.Failed, match="500 v1/slow"):
        browser.printed(url, "sl", 2)


def test_a_widget_that_never_comes_is_no_report(slow):
    with pytest.raises(reports.Failed, match="2 of 3 widgets"):
        browser.printed(slow[0], "sl", 3, wait_s=8)


def test_the_mail_carries_the_file(monkeypatch):
    got: list[EmailMessage] = []

    class Server:
        def __init__(self, *a, **k): ...
        def __enter__(self):
            return self

        def __exit__(self, *a): ...
        def starttls(self, **k): ...
        def send_message(self, m):
            got.append(m)

    monkeypatch.setattr(alerts.smtplib, "SMTP", Server)
    assert alerts.send("s", "b", "a@x", pdf=("r.pdf", PDF))
    (part,) = got[0].iter_attachments()
    assert part.get_filename() == "r.pdf" and part.get_content() == PDF
