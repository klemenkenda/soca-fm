"""What a source is used for: the forecasts and the dashboards behind which it stands (D-174).

Read from what the system records: the groups of forecasts, their series and what their newest runs wrote down as
input; of the dashboards the documents, and here, per kind of widget, what it asks the API for. A new kind of widget
needs a line in ``_ASKS`` (a test says so); a widget about the system itself, or of words, names no source.
"""

from __future__ import annotations

import datetime as dt
import functools
import logging
from collections.abc import Callable, Iterator
from typing import Any

import psycopg

from soca_fm import basin, battery, burja, network_charge, power_grid, radiation, sun_price
from soca_fm.infra import cerknica
from soca_fm.registry.plain import words
from soca_fm.store.queries import arrivals as queries
from soca_fm.store.queries import exposure, registry
from soca_fm.store.queries.access import Access

log = logging.getLogger(__name__)
Conn = psycopg.Connection[Any]
SNOW = [f"arso:meteo:daily:1890:{v}" for v in ("sneg_skupni", "sneg_novi", "t2m_klima")]
KRKA = [f"arso:hydro:surface:7160:water_level_cm:{k}" for k in ("daily", "hourly", "live")]
MURA = [f"arso:hydro:surface:{g}:{v}:daily" for g in (1070, 1060) for v in ("water_level_cm", "discharge_m3s")]
BUOY = "arso:hydro:surface:9400:water_temp_c:live"
# an indicator -> the quantities it is worked out from; those that count alerts or watch the system have none
INDICATORS = {"river_state": ("discharge", "water_level"), "aq_exceedance_days": ("pm10",)}


class _Reader:
    """What one caller sees, looked up once for all the dashboards."""

    def __init__(self, conn: Conn, access: Access, ids: dict[str, int]) -> None:
        self.conn, self.access, self.ids = conn, access, ids
        self._asked: dict[str, set[int]] = {}

    def shown(self, widget: dict[str, Any], filters: dict[str, Any]) -> set[int]:
        """The sources behind one widget; the same question is asked once."""
        ask = _ASKS.get(widget["type"])
        if ask is None:
            return set()
        words = {k: v for k, v in widget.items() if not k.startswith(("title_", "md_"))}
        key = repr((sorted(words.items()), filters.get("quantity")))
        if key not in self._asked:
            self._asked[key] = ask(self, widget, filters)
        return self._asked[key]

    @functools.cached_property
    def quantities(self) -> dict[str, set[int]]:
        return queries.of_quantities(self.conn, self.access)

    @functools.cached_property
    def official(self) -> dict[str, set[int]]:
        return queries.of_quantities(self.conn, self.access, official=True)

    @functools.cached_property
    def events(self) -> dict[str, set[int]]:
        return queries.of_events(self.conn, self.access)

    def keys(self, keys: list[str]) -> set[int]:
        return queries.of_keys(self.conn, self.access, keys)

    def named(self, *names: str) -> set[int]:
        return {self.ids[n] for n in names if n in self.ids}

    def quantity(self, widget: dict[str, Any], filters: dict[str, Any]) -> set[int]:
        code = widget["quantity"]
        return self.quantities.get(str(filters.get("quantity") if code == "$quantity" else code), set())

    def series(self, widget: dict[str, Any], filters: dict[str, Any]) -> set[int]:
        number = widget.get("series")
        return set(queries.of_series(self.conn, self.access, [number]).values()) if number else set()

    def exposed(self, widget: dict[str, Any], filters: dict[str, Any]) -> set[int]:
        return self.named(*{n for of in exposure.SOURCES.values() for n in of})

    def radiates(self, widget: dict[str, Any], filters: dict[str, Any]) -> set[int]:
        part: dict[str, Callable[..., Any]] = {"snow": radiation.snow, "night": radiation.nights}
        read: Callable[..., Any] = part.get(widget.get("view") or "rain") or radiation.rain
        _, sources = read(self.conn, self.access)
        return set(sources)


def _every(r: _Reader, *_: Any) -> set[int]:
    return {n for of in r.events.values() for n in of}


def _none(*_: Any) -> set[int]:
    return set()


_ASKS: dict[str, Callable[[_Reader, dict[str, Any], dict[str, Any]], set[int]]] = {
    "map": _Reader.quantity,
    "ranking": _Reader.quantity,
    "timeseries": _Reader.series,
    "stat": _Reader.series,
    "heat_calendar": _Reader.series,
    "indicator": lambda r, w, f: {n for q in INDICATORS.get(w["code"], ()) for n in r.official.get(q, set())},
    "official_warnings": lambda r, w, f: {n for t, of in r.events.items() if t.startswith("warning_") for n in of},
    "table": _every,
    "bar": _every,
    "exposure_map": _Reader.exposed,
    "exposure_summary": _Reader.exposed,
    "exposure_ranking": _Reader.exposed,
    "exposure_buildings": _Reader.exposed,
    "buoy": lambda r, w, f: r.named("nib_buoy") | r.keys([BUOY]),
    "lake": lambda r, w, f: r.keys([cerknica.LEVEL + part for part in ("daily", "hourly", "live")]),
    "snow": lambda r, w, f: r.keys(SNOW),
    "river_bed": lambda r, w, f: r.keys(MURA),
    "property_market": lambda r, w, f: r.named("gurs_etn"),
    "river_town": lambda r, w, f: r.keys(KRKA),
    "radiation": _Reader.radiates,
    "burja": lambda r, w, f: r.keys([burja.STATION + v for v in burja.KEYS.values()]),
    "basin": lambda r, w, f: r.keys(basin.keys()),
    "power_grid": lambda r, w, f: r.keys(power_grid.keys(w.get("view") or "day")),
    "battery": lambda r, w, f: r.keys([battery.PRICE]),
    "network_charge": lambda r, w, f: r.keys(list(network_charge.KEYS)),
    "sun_price": lambda r, w, f: r.keys(sun_price.keys(w.get("view") or "day")),
    "alert_list": _none,
    "source_arrivals": _none,
    "training_data": _none,
    "text": _none,
}


def _sources_in(inputs: Any) -> Iterator[str]:
    """Every ``source`` that a run names in what it wrote down of its input."""
    if isinstance(inputs, dict):
        for key, value in inputs.items():
            if key == "source" and isinstance(value, str):
                yield value
            else:
                yield from _sources_in(value)
    elif isinstance(inputs, list):
        for value in inputs:
            yield from _sources_in(value)


def of_forecasts(conn: Conn, access: Access, ids: dict[str, int], municipalities: list[int]) -> set[int]:
    """The sources of the forecasts for places in these municipalities: of what is forecast there, and of what their
    newest runs read or the back-tests read before. ``ids``: the sources that the caller sees."""
    try:
        from soca_fm.forecast import serve, targets
    except ImportError:  # the extra "forecast" is not installed on this machine
        return set()
    known = targets.load().groups
    found: set[int] = set()
    for g in serve.groups(conn, access, dt.datetime.now(dt.UTC)):
        if here := registry.series_in(conn, access, g["series"], municipalities):
            found |= set(queries.of_series(conn, access, here).values())
            names = {*_sources_in(queries.run_inputs(conn, g["id"], g["model"]))}
            names |= set(known[g["id"]].history if g["id"] in known else ())
            found |= {ids[n] for n in names if n in ids}
    return found


def _forecasts(conn: Conn, access: Access, ids: dict[str, int]) -> dict[int, list[dict[str, str]]]:
    try:
        from soca_fm.forecast import serve, targets
    except ImportError:  # the extra "forecast" is not installed on this machine
        return {}
    known = targets.load().groups
    found: dict[int, list[dict[str, str]]] = {}
    for g in serve.groups(conn, access, dt.datetime.now(dt.UTC)):
        said = {"group": g["id"], "title": g["title"]}
        aims = set(queries.of_series(conn, access, g["series"]).values())
        for n in sorted(aims):
            found.setdefault(n, []).append({**said, "role": "target"})
        read = {ids[name] for name in _sources_in(queries.run_inputs(conn, g["id"], g["model"])) if name in ids}
        for n in sorted(read - aims):
            found.setdefault(n, []).append({**said, "role": "input"})
        past = {ids[name] for name in (known[g["id"]].history if g["id"] in known else ()) if name in ids}
        for n in sorted(past - aims - read):
            found.setdefault(n, []).append({**said, "role": "history"})
    return found


def _behind(reader: _Reader, spec: dict[str, Any]) -> set[int]:
    return {n for w in spec.get("widgets", {}).values() for n in reader.shown(w, spec.get("filters") or {})}


def sources_of(conn: Conn, access: Access, spec: dict[str, Any]) -> set[int]:
    """The sources behind the document of one dashboard."""
    ids = {r["name"]: r["source_id"] for r in registry.sources(conn, access)}
    return _behind(_Reader(conn, access, ids), spec)


def _dashboards(conn: Conn, access: Access, ids: dict[str, int], lang: str) -> dict[int, list[dict[str, str]]]:
    reader = _Reader(conn, access, ids)
    found: dict[int, list[dict[str, str]]] = {}
    for d in queries.specs(conn, access):
        first, second = ("title_sl", "title_en") if lang == "sl" else ("title_en", "title_sl")
        for n in sorted(_behind(reader, d["spec"])):
            found.setdefault(n, []).append({"slug": d["slug"], "title": d[first] or d[second] or d["slug"]})
    return found


def arrivals(conn: Conn, access: Access, lang: str) -> dict[str, Any]:
    came = queries.since(conn, access)
    rows = [r for r in registry.sources(conn, access) if r["source_id"] in came]
    ids = {r["name"]: r["source_id"] for r in rows}
    forecasts, dashboards = _forecasts(conn, access, ids), _dashboards(conn, access, ids, lang)
    items = []
    for r in rows:
        c, said = came[r["source_id"]], words().get(r["name"], {})
        firsts = [t for t in (r["first_ts"], c["first_ts"]) if t]
        lasts = [t for t in (r["last_ts"], c["last_ts"]) if t]
        items.append(
            {
                **{k: r[k] for k in ("name", "domain", "publisher", "access_class")},
                "title": said.get(f"name_{lang}") or r["title"],
                "brings": said.get(f"brings_{lang}") or None,
                "added_at": c["added_at"],
                "fetched_at": c["fetched_at"],
                "n_series": r["n_series"] + r["n_road_sections"],
                "n_events": c["n_events"],
                "n_records": c["n_records"],
                "first_ts": min(firsts, default=None),
                "last_ts": max(lasts, default=None),
                "forecasts": forecasts.get(r["source_id"], []),
                "dashboards": dashboards.get(r["source_id"], []),
            }
        )
    items.sort(key=lambda i: (i["added_at"] is None, -(i["added_at"].timestamp() if i["added_at"] else 0), i["name"]))
    return {"items": items}
