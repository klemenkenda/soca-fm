"""CAP 1.2: a hazard alert as a Common Alerting Protocol message (plan 11, step 19).

One alert gives one message, as it stands now:

    open or acknowledged   msgType Alert, or Update when it is a higher step of an alert before it
                           (``evidence.escalated_from``): it then names that one in ``references``
    closed                 msgType Cancel, naming the message of the alert in ``references``

``status`` is ``Test`` until hazard alerts may go outside the team (``SOCA_FM_RULES_OUTBOUND``), then
``Actual``. Both languages are in the message, one ``info`` each. The area is the outline of the
municipality the station lies in, or a circle of ``RADIUS_KM`` around a station that lies in none.

The element order is the order of the schema (OASIS CAP-v1.2.xsd): the tests validate against it.
"""

from __future__ import annotations

import datetime as dt
import urllib.parse
from typing import Any
from xml.etree import ElementTree as ET
from zoneinfo import ZoneInfo

from . import gusts

NS = "urn:oasis:names:tc:emergency:cap:1.2"
MEDIA_TYPE = "application/cap+xml"
RADIUS_KM = 5
LOCAL = ZoneInfo("Europe/Ljubljana")
# CAP's categories by the setting of a quantity
CATEGORY = {"dose_rate": "CBRNE", "discharge": "Met", "water_level": "Met", "wind_speed": "Met"}
LANGUAGES = {"sl": "sl-SI", "en": "en-US"}
_IN = {"en": "{place}, municipality of {name}", "sl": "{place}, občina {name}"}
_EVENT = {
    "en": "{quantity}: {label}",
    "sl": "{quantity}: {label}",
}


def eligible(a: dict[str, Any]) -> bool:
    """Whether an alert is told as CAP: measured hazards of level warning and above. A forecast is not:
    the message says ``Observed``, and nobody has decided to announce forecasts."""
    return a["class"] == "hazard" and a["level"] in ("warning", "alarm") and a.get("kind") != "forecast_exceedance"


def sender_of(site: str) -> str:
    """CAP's ``sender``: the host of the site, or a name that says there is none."""
    host = urllib.parse.urlsplit(site).hostname if site else None
    return host or "soca-dt.invalid"


def _t(t: dt.datetime) -> str:
    """CAP's form of a time: local, with its offset, without fractions (and never 'Z')."""
    return t.astimezone(LOCAL).replace(microsecond=0).isoformat()


def identifier(sender: str, alert_id: int, kind: str) -> str:
    return f"{sender}.alert.{alert_id}.{kind.lower()}"


def message(
    a: dict[str, Any],
    texts: dict[str, tuple[str, str]],
    site: str = "",
    actual: bool = False,
    outline: tuple[str, list[list[list[float]]]] | None = None,
) -> bytes:
    """The CAP document of alert ``a``.

    ``a``: a row of ``store.queries.alerts.alert`` (``escalated_from_at``: the opening time of the
    alert it rose from, if the caller may see it). ``texts``: per language, the headline and the description.
    ``outline``: ``store.queries.alerts.outline`` of the alert's place.
    """
    a = gusts.in_words(a)
    sender = sender_of(site)
    closed = a["state"] == "closed" and a.get("closed_at") is not None
    lower = (a.get("evidence") or {}).get("escalated_from")
    kind = "Cancel" if closed else "Update" if lower and a.get("escalated_from_at") else "Alert"
    ET.register_namespace("", NS)
    root = ET.Element(f"{{{NS}}}alert")

    def add(parent: ET.Element, tag: str, text: str | None = None) -> ET.Element:
        e = ET.SubElement(parent, f"{{{NS}}}{tag}")
        if text is not None:
            e.text = text
        return e

    add(root, "identifier", identifier(sender, a["alert_id"], kind))
    add(root, "sender", sender)
    add(root, "sent", _t(a["closed_at"] if closed else a["opened_at"]))
    add(root, "status", "Actual" if actual else "Test")
    add(root, "msgType", kind)
    add(root, "scope", "Public")
    if not actual:
        add(root, "note", "Test operation of SOCA-DT: not an official warning.")
    if kind == "Cancel":
        add(root, "references", f"{sender},{identifier(sender, a['alert_id'], 'Alert')},{_t(a['opened_at'])}")
    elif kind == "Update":
        add(root, "references", f"{sender},{identifier(sender, int(lower or 0), 'Alert')},{_t(a['escalated_from_at'])}")
    threshold = (a.get("evidence") or {}).get("threshold")
    for lang, code in LANGUAGES.items():
        info = add(root, "info")
        add(info, "language", code)
        add(info, "category", CATEGORY.get(a.get("quantity") or "", "Env"))
        label = a["label_sl"] if lang == "sl" else a["label_en"]
        quantity = (a.get("quantity_sl") if lang == "sl" else None) or a.get("quantity_en") or ""
        add(info, "event", _EVENT[lang].format(quantity=quantity, label=label).strip(": "))
        add(info, "responseType", "Monitor")
        add(info, "urgency", "Past" if closed else "Immediate" if a["level"] == "alarm" else "Expected")
        add(info, "severity", "Severe" if a["level"] == "alarm" else "Moderate")
        add(info, "certainty", "Observed")
        add(info, "effective", _t(a["opened_at"]))
        if closed:
            add(info, "expires", _t(a["closed_at"]))
        add(info, "senderName", "SOCA-DT")
        headline, description = texts[lang]
        add(info, "headline", headline[:160])
        add(info, "description", description)
        if site:
            add(info, "web", f"{site.rstrip('/')}/alerts/{a['alert_id']}")
        if threshold is not None:
            p = add(info, "parameter")
            add(p, "valueName", "threshold")
            add(p, "value", f"{threshold:g}" + (f" {a['unit']}" if a.get("unit") else ""))
        area = add(info, "area")
        place = a.get("place") or "Slovenia"
        if outline and outline[1]:
            add(area, "areaDesc", _IN[lang].format(place=place, name=outline[0]))
            for ring in outline[1]:
                add(area, "polygon", " ".join(f"{lat:.5f},{lon:.5f}" for lon, lat in ring))
            continue
        add(area, "areaDesc", place)
        if a.get("lat") is not None and a.get("lon") is not None:
            add(area, "circle", f"{a['lat']:.5f},{a['lon']:.5f} {RADIUS_KM}")
    return bytes(ET.tostring(root, encoding="utf-8", xml_declaration=True))
