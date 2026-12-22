"""Reports: a dashboard printed to PDF by a browser without a window, kept, and mailed when somebody asks (plan 16, part D).

    python -m soca_fm.reports daily                    make it: data/reports/daily/<day>.pdf
    python -m soca_fm.reports daily --to name@place    and mail it

A report shows only what a visitor sees: the browser is not logged in, so nothing that is not public can get into a mail.
Every report made and every mail is a line in data/reports/log.jsonl (how many were told, not who).

Settings: SOCA_FM_SITE_URL (the site it prints), SOCA_FM_BROWSER (Edge or Chrome, looked for if left out).
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import json
import logging
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from soca_fm.jobs import alerts as mail
from soca_fm.jobs import common as C

from .browser import Failed, printed

log = logging.getLogger("soca_fm.reports")
LOCAL = ZoneInfo("Europe/Ljubljana")
FOLDER = C.JOBS.parent / "reports"
LAG_S = 3600  # the loader may be this far behind; older data are not sent as today's


@dataclasses.dataclass(frozen=True)
class Report:
    code: str
    dashboard: str
    title: dict[str, str]
    text: dict[str, str]


REPORTS = {
    "daily": Report(
        "daily",
        "daily-situation",
        {"sl": "Stanje dneva", "en": "Situation of the day"},
        {
            "sl": "V priponki so uradna opozorila ARSO, stanje rek, vreme in zrak ob času izdelave.\n"
            "Meritve še niso preverjene. V nevarnosti upoštevajte ARSO in Civilno zaščito.\n\nSproti: {url}\n",
            "en": "Attached: the official warnings of ARSO, the rivers, the weather and the air when it was made.\n"
            "The measurements are not checked yet. In danger follow ARSO and the civil protection.\n\nLive: {url}\n",
        },
    )
}


def _get(url: str) -> Any:
    with urllib.request.urlopen(url, timeout=30) as r:
        return json.load(r)


def check(site: str, report: Report) -> int:
    """How many widgets the dashboard has for a visitor, when the site answers and its data are of now."""
    try:
        ready = _get(f"{site}/api/v1/ready")
        widgets = len(_get(f"{site}/api/v1/dashboards/{report.dashboard}")["spec"]["layout"])
    except OSError as e:
        raise Failed(f"the site does not give the dashboard: {e}") from e
    lag = ready.get("loader_lag_s")
    if not ready.get("database") or lag is None or lag > LAG_S:
        raise Failed(f"the data are not of now (loader {lag} s behind)")
    return widgets


def _note(**what: Any) -> None:
    with (FOLDER / "log.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps({"at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"), **what}) + "\n")


def make(
    code: str,
    to: list[str] | None = None,
    lang: str = "sl",
    *,
    printer: Callable[[str, str, int], bytes] = printed,
    send: Callable[..., bool] = mail.send,
) -> Path:
    """The report as a file of today, mailed to each of ``to`` by itself, so that nobody sees who else gets it."""
    report = REPORTS[code]
    site = C.setting("SOCA_FM_SITE_URL").rstrip("/")
    if not site:
        raise Failed("SOCA_FM_SITE_URL is not set")
    widgets = check(site, report)
    url = f"{site}/dashboards/{report.dashboard}"
    pdf = printer(url, lang, widgets)
    day = dt.datetime.now(LOCAL).date().isoformat()
    path = FOLDER / code / f"{day}.pdf"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(pdf)
    sent, failed = 0, 0
    for address in to or []:
        try:
            sent += send(
                f"[SOCA-DT] {report.title[lang]}, {day}",
                report.text[lang].format(url=url),
                address,
                pdf=(f"soca-dt-{code}-{day}.pdf", pdf),
            )
        except OSError as e:
            failed += 1
            log.error("[reports] %s: a mail was not sent: %s", code, type(e).__name__)
    _note(report=code, day=day, bytes=len(pdf), sent=sent, failed=failed)
    if failed:
        raise Failed(f"{failed} of {len(to or [])} mails were not sent; the report is {path}")
    return path


__all__ = ["REPORTS", "Failed", "Report", "make"]
