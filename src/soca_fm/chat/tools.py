"""What the model may choose (D-205), run on our server with the rights of the person who asks.

    desk = Desk(conn, access, "sl")
    told = desk.run("analyse", {"kind": "summary", "series_ids": [12]})     # what goes back to the model
    desk.results, desk.blocks, desk.links                                   # what our page shows

Every search is made twice: as nobody, which gives what the model may be told, and as the person. What only the person
sees is told as a made-up number of a series with its source and quantity; its real number and its values never. Sources for admins only are left
out for everybody, admins too: a language model reads the answers (as for tokens, D-202). Nothing here writes.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import re
from collections.abc import Callable, Sequence
from typing import Annotated, Any, Literal
from zoneinfo import ZoneInfo

import pandas as pd
import psycopg
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from soca_fm import admins_only
from soca_fm.auth.access import Access
from soca_fm.store import read
from soca_fm.store.existing import existing
from soca_fm.store.queries import dashboards, events, registry

from . import compute
from .pages import PAGES
from .words import Result, Value, shown, told

Conn = psycopg.Connection[Any]
Row = dict[str, Any]
ZONE = ZoneInfo("Europe/Ljubljana")
EACH = 8  # found of each kind
SERIES_SHOWN = 30
POINTS = 500  # of one line in a chart
ROWS = 60  # of a table
VALUES = 50_000  # read of one series, before means are taken
SPAN = dt.timedelta(days=30)
_NICE = ("10min", "15min", "30min", "1h", "3h", "6h", "12h", "1D", "2D", "7D", "30D", "90D", "365D")
MADE_UP = 2_000_000_000  # numbers above it stand for closed series, and count only within one question
_WRITTEN = {"Cel": "°C", "deg": "°", "1": ""}


_HEADS = {
    "what": ("What", "Kaj"), "value": ("Value", "Vrednost"), "unit": ("Unit", "Enota"), "time": ("Time", "Čas"),
    "from": ("From", "Od"), "to": ("To", "Do"), "length": ("Length", "Trajanje"), "type": ("Type", "Vrsta"),
    "count": ("Number", "Število"),
}  # fmt: skip


_BARS = {
    "mean_hour": ("mean by hour of the day, over all days", "povprečje po urah dneva, čez vse dni"),
    "mean_weekday": ("mean by day of the week, over all weeks", "povprečje po dnevih v tednu, čez vse tedne"),
    "mean_month": ("mean of the same month over all years", "povprečje istega meseca čez vsa leta"),
    "mean_year": ("mean of each year", "povprečje vsakega leta"),
    "mean_each_month": ("mean of every single month", "povprečje vsakega posameznega meseca"),
    "total_year": ("sum of each year", "vsota vsakega leta"),
    "total_each_month": ("sum of every single month", "vsota vsakega posameznega meseca"),
}  # fmt: skip


class Wrong(ValueError):
    """A tool cannot do this. The sentence is for the model, and holds nothing of the data."""


def unit(code: str | None) -> str:
    """A unit of the registry as people write it; as ``formatUnit`` of the web application."""
    if not code or re.fullmatch(r"\{.*\}", code):
        return ""
    if code in _WRITTEN:
        return _WRITTEN[code]
    text = re.sub(r"^ug\b", "µg", re.sub(r"\{[^}]*\}", "", code)).replace("Cel", "°C")
    return re.sub(r"(?<=[a-zA-Zµ])3", "³", re.sub(r"(?<=[a-zA-Zµ])2", "²", text))


def _middle(conn: Conn, access: Access, place: int) -> tuple[float, float] | None:
    """The middle of a place, as (lon, lat); also of one that has ended."""
    row: tuple[float, float] | None = conn.execute(
        "SELECT ST_X(c), ST_Y(c) FROM (SELECT ST_PointOnSurface(e.geom) AS c FROM entity e "
        f"WHERE e.entity_id = %s AND {access.clause('e.access_class')}) x WHERE c IS NOT NULL",
        [place],
    ).fetchone()
    return row


class Args(BaseModel):
    model_config = ConfigDict(extra="forbid")


Number = Annotated[int, Field(ge=1, le=2**31 - 1)]
Word = Annotated[str, Field(min_length=2, max_length=80)]
Code = Annotated[str, Field(pattern=r"^[A-Za-z0-9_]{1,60}$")]


class Find(Args):
    """Pages, dashboards, sources, places and quantities by one word or one name ("Solkan", "PM10", "licence")."""

    text: Word


class SeriesOf(Args):
    """The series of a place, a source or a quantity. With near and quantity: those within km of that place."""

    place: Number | None = None
    source: Code | None = None
    quantity: Code | None = None
    near: Number | None = None
    km: Annotated[float, Field(gt=0, le=50)] = 15


class Latest(Args):
    """The newest value of up to 20 series."""

    series_ids: Annotated[list[Number], Field(min_length=1, max_length=20)]


class Analyse(Args):
    """One analysis of 1 to 6 series between two days (both included; without them the last 30 days).

    summary: number of values, mean, lowest, highest, newest, with a chart. compare: the same for 2 to 6, and the
    difference of the first two at the same times. by: the means of each hour, weekday, month (of the calendar), year or
    single month (each_month), and which is highest and lowest. trend: change per year. correlation: how alike two series
    go and by how many hours or days the second follows the first. extremes: the highest (or lowest) days. gaps: where
    values are missing."""

    kind: Literal["summary", "compare", "by", "trend", "correlation", "extremes", "gaps"]
    series_ids: Annotated[list[Number], Field(min_length=1, max_length=6)]
    first_day: dt.date | None = None
    last_day: dt.date | None = None
    period: Literal["hour", "weekday", "month", "year", "each_month"] = "month"
    lowest: bool = False


class Events(Args):
    """How many public events there were (earthquakes, roadworks, interventions ...), by type and day."""

    type: Code | None = None
    within: Number | None = None
    first_day: dt.date | None = None
    last_day: dt.date | None = None


TOOLS: dict[str, type[Args]] = {
    "find": Find,
    "series_of": SeriesOf,
    "latest": Latest,
    "analyse": Analyse,
    "events": Events,
}
# (kind, how many series at least, how many at most)
_COUNT = {"by": (1, 1), "trend": (1, 1), "correlation": (2, 2), "extremes": (1, 1), "gaps": (1, 1), "compare": (2, 6)}


@dataclasses.dataclass
class One:
    """A series of an analysis, as the person sees it; ``open``: the model may be told of it."""

    row: Row
    open: bool
    title: str  # as the person may know it: also a place that is not public
    about: str  # as anybody may, for the model; empty for a closed series
    frame: pd.DataFrame = dataclasses.field(default_factory=pd.DataFrame)

    @property
    def id(self) -> int:
        return int(self.row["series_id"])

    @property
    def unit(self) -> str:
        return unit(self.row["unit"])

    @property
    def sums(self) -> bool:
        return self.row["statistic"] == "sum"


class Desk:
    """One question's work: what was found and computed, kept for the answer."""

    def __init__(self, conn: Conn, access: Access, lang: str, now: dt.datetime | None = None) -> None:
        self.conn, self.lang = conn, lang
        self.now = now or dt.datetime.now(dt.UTC)
        self.nobody = Access.anonymous()
        shut = conn.execute("SELECT source_id FROM source WHERE name = ANY(%s)", [list(admins_only.NAMES)]).fetchall()
        out = frozenset(int(r[0]) for r in shut)
        self.access = dataclasses.replace(
            access,
            left_out=access.left_out | out,
            restricted_sources=access.restricted_sources - out,
            internal_sources=access.internal_sources - out,
        )
        self.results: dict[str, Result] = {}
        self.blocks: list[Row] = []
        self.links: dict[str, str] = {}  # path -> title on our page
        self.names: list[str] = []  # what was told: numbers in them may stand in the words
        self.gone: dict[str, dt.date] = {}  # places that have ended, of what was read
        self._stands_for: dict[int, int] = {}  # made-up number -> the closed series
        self._sources = {r["name"]: r for r in registry.sources(conn, self.access) if not admins_only.named(r["name"])}
        self._quantities = {r["code"]: r for r in registry.quantities(conn)}

    # ------------------------------------------------------------------ the door
    def run(self, name: str, args: Any) -> Row:
        """The answer of a tool for the model. A wrong argument is an answer too, not an exception."""
        try:
            given = TOOLS[name].model_validate(args)
            steps: dict[str, Callable[[Any], Row]] = {
                "find": self.find, "series_of": self.series_of, "latest": self.latest,
                "analyse": self.analyse, "events": self.events,
            }  # fmt: skip
            return steps[name](given)
        except KeyError:
            return {"error": "there is no such tool"}
        except ValidationError as e:
            return {"error": "; ".join(f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors()[:3])[:300]}
        except Wrong as e:
            return {"error": str(e)}

    # ------------------------------------------------------------------ helpers
    def _name(self, row: Row | None, fallback: str = "") -> str:
        if row is None:
            return fallback
        return str(row.get(f"name_{self.lang}") or row.get("name_en") or fallback)

    def _open(self, row: Row) -> bool:
        source = self._sources.get(row["source"])
        return row["access_class"] == "public" and source is not None and source["access_class"] == "public"

    def _title(self, row: Row) -> str:
        what = row["name"] or self._name(self._quantities.get(row["quantity"] or ""), row["variable"] or row["key"])
        return f"{what}, {row['place']}" if row.get("place") else str(what)

    def _heads(self, *titles: str, units: dict[str, str] | None = None) -> list[Row]:
        return [{"title": _HEADS[t][self.lang == "sl"], "unit": (units or {}).get(t)} for t in titles]

    def _when(self, at: Any) -> str | None:
        return shown(Value(at, form="time"), self.lang) if at is not None else None

    def _tell(self, title: str) -> str:
        self.names.append(title)
        return title

    def _link(self, path: str, title: str) -> str:
        self.links[path] = title
        return path

    def ended(self, *places: int | None, read: bool = True) -> dict[int, str]:
        """Which of these places have ended (D-194), and the day, as the model may be told: only of public places.
        ``read``: the answer is about them, so it has to say it."""
        rows = self.conn.execute(
            "SELECT e.entity_id, e.valid_to, e.name FROM entity e "
            f"WHERE e.entity_id = ANY(%s) AND NOT ({existing('e')}) AND {self.nobody.clause('e.access_class')}",
            [[p for p in places if p is not None]],
        ).fetchall()
        for number, day, name in rows:
            if read:
                self.gone[str(name or number)] = day
            self._tell(f"{day} {day.day}. {day.month}. {day.year}")  # it may be written in either way
        return {int(i): day.isoformat() for i, day, _ in rows}

    def _with_ended(self, out: Row, ones: Sequence[One]) -> Row:
        """The answer of a tool, with those of its public series whose place has ended."""
        days = self.ended(*(o.row["entity_id"] for o in ones if o.open))
        gone = [
            {"series_id": o.id, "place_ended": days[o.row["entity_id"]]}
            for o in ones
            if o.open and o.row["entity_id"] in days
        ]
        return {**out, "of_places_that_ended": gone} if gone else out

    def _source_links(self, name: str) -> str:
        return self._link(f"/catalogue/sources/{name}", str(self._sources[name]["title"] or name))

    def _add(self, result: Result) -> str:
        key = f"r{len(self.results) + 1}"
        self.results[key] = result
        return key

    def _days(self, first: dt.date | None, last: dt.date | None) -> tuple[dt.datetime, dt.datetime]:
        """The days as instants, the end not included and never after now."""
        today = self.now.astimezone(ZONE).date()
        last = min(last or today, today)
        first = first or last - SPAN
        if first > last:
            raise Wrong("first_day is after last_day, or in the future")
        lo = dt.datetime.combine(max(first, dt.date(1850, 1, 1)), dt.time(), ZONE).astimezone(dt.UTC)
        return lo, min(dt.datetime.combine(last + dt.timedelta(days=1), dt.time(), ZONE).astimezone(dt.UTC), self.now)

    def outside(self, series_id: int) -> int:
        """The number of a series as the model gets it: of a public one its own, else a made-up one."""
        seen = registry.series_one(self.conn, self.nobody, series_id=series_id)
        return series_id if seen is not None and self._open(seen) else self._made_up(series_id)

    def _made_up(self, series_id: int) -> int:
        for number, real in self._stands_for.items():
            if real == series_id:
                return number
        number = MADE_UP + 1 + len(self._stands_for)
        self._stands_for[number] = series_id
        return number

    def ours(self, args: Any) -> Any:
        """The arguments of a tool with the real numbers, to be kept here."""
        return self._numbers(args, lambda i: self._stands_for.get(i, i))

    def theirs(self, args: Any) -> Any:
        """Kept arguments as they may leave now."""
        return self._numbers(args, self.outside)

    @staticmethod
    def _numbers(args: Any, change: Callable[[int], int]) -> Any:
        ids = args.get("series_ids") if isinstance(args, dict) else None
        return {**args, "series_ids": [change(int(i)) for i in ids]} if isinstance(ids, list) else args

    def path(self, told: str) -> str:
        """A path that the model gives back, as our page needs it."""
        m = re.fullmatch(r"/series/(\d{1,10})", told)
        return f"/series/{self._stands_for[int(m[1])]}" if m and int(m[1]) in self._stands_for else told

    def _one(self, number: int) -> One:
        series_id = self._stands_for.get(number, number)
        seen = registry.series_one(self.conn, self.nobody, series_id=series_id)
        is_open = seen is not None and self._open(seen)
        mine = registry.series_one(self.conn, self.access, series_id=series_id)
        row = seen if is_open else mine
        # a closed series called by its real number was not told by us: that it exists is not confirmed
        if row is None or row["source"] not in self._sources or (not is_open and number == series_id):
            raise Wrong(f"series {number} is not there")
        if row["kind"] == "forecast":
            raise Wrong("forecasts are not analysed here: link to /forecasts")
        path = self._link(f"/series/{series_id}", self._title(mine or row))
        assert path
        return One(row, is_open, self._title(mine or row), self._title(row) if is_open else "")

    # ------------------------------------------------------------------ find
    def find(self, a: Find) -> Row:
        words = [w for w in re.split(r"\W+", a.text.casefold()) if len(w) > 1] or [a.text.casefold()]

        def has(*texts: Any) -> bool:
            text = " ".join(str(t) for t in texts if t).casefold()
            return all(w in text for w in words)

        found: dict[str, list[Row]] = {
            "pages": [
                {"path": self._link(p.path, p.title(self.lang)), "title": p.title(self.lang), "about": p.about(self.lang)}
                for p in PAGES
                if (p.least is None or self.access.has_role(p.least))
                and has(p.title_en, p.title_sl, p.about_en, p.about_sl, p.words)
            ],
            "dashboards": [
                {"path": self._link(f"/dashboards/{d['slug']}", self._board(d)), "title": self._tell(self._board(d))}
                for d in dashboards.dashboards(self.conn, self.nobody)
                if has(d["title_en"], d["title_sl"], d["slug"])
            ],
            "sources": [
                {"name": s["name"], "title": self._tell(s["title"]), "series": s["n_series"], "licence": s["licence"],
                 "path": self._source_links(s["name"])}
                if s["access_class"] == "public"
                else {"name": s["name"], "not_public": True, "path": self._source_links(s["name"])}
                for s in self._sources.values()
                if has(s["name"], s["title"], s["publisher"], s["domain"])
            ],
            "quantities": [
                {"code": q["code"], "name": self._tell(self._name(q))}
                for q in self._quantities.values()
                if has(q["code"], q["name_en"], q["name_sl"])
            ],
            "places": [
                {"place": e["entity_id"], "type": e["type"], "name": self._tell(e["name"]),
                 "path": self._link(f"/entities/{e['entity_id']}", e["name"])}
                for e in registry.entities(self.conn, self.nobody, q=a.text.strip(), best=True, limit=EACH + 1)
                if e["name"]
            ],
        }  # fmt: skip
        out: Row = {k: v[:EACH] for k, v in found.items() if v}
        if more := [k for k, v in found.items() if len(v) > EACH]:
            out["more_of"] = more
        return out or {"nothing": "try one shorter word, or the other language"}

    def _board(self, d: Row) -> str:
        return str(d[f"title_{self.lang}"] or d["title_en"] or d["title_sl"] or d["slug"])

    # ------------------------------------------------------------------ series
    def series_of(self, a: SeriesOf) -> Row:
        if a.quantity is not None and a.quantity not in self._quantities:
            raise Wrong("no such quantity: use a code that find gives")
        if a.source is not None and a.source not in self._sources:
            raise Wrong("no such source")
        places: list[int | None] = [a.place]
        if a.near is not None:
            if a.quantity is None:
                raise Wrong("near needs a quantity")
            places = [*self._near(a.near, a.quantity, a.km)]
        elif a.place is None and a.source is None:
            raise Wrong("name a place or a source, or near with a quantity")
        rows: list[Row] = []
        closed: list[Row] = []
        for place in places:
            how: dict[str, Any] = {
                "source": a.source,
                "quantity": a.quantity,
                "entity": place,
                "limit": SERIES_SHOWN + 1,
                "of_existing": a.place is None,  # asked for by its number, an ended one still has its history
            }
            seen = {r["series_id"]: r for r in registry.series(self.conn, self.nobody, **how) if self._open(r)}
            rows += seen.values()
            mine = registry.series(self.conn, self.access, **how)
            closed += [r for r in mine if r["series_id"] not in seen and r["source"] in self._sources]
        listed = [self._series(r) for r in rows if r["kind"] != "forecast"]
        listed += [self._closed(r) for r in closed if r["kind"] != "forecast"]
        out: Row = {"series": listed[:SERIES_SHOWN]}
        if len(listed) > SERIES_SHOWN:
            out["more"] = "not all are shown: name also the quantity"
        if gone := self.ended(a.place):
            out["place_ended"] = gone[int(a.place or 0)]
        return out if listed else {"nothing": "no series there; near with a quantity finds stations around a place"}

    def _series(self, r: Row) -> Row:
        out = {
            "series_id": r["series_id"], "what": self._tell(self._title(r)), "quantity": r["quantity"],
            "unit": unit(r["unit"]), "source": r["source"], "statistic": r["statistic"], "step_s": r["period_s"],
            "first": r["first_ts"] and r["first_ts"].date().isoformat(),
            "last": r["last_ts"] and r["last_ts"].date().isoformat(),
            "path": self._link(f"/series/{r['series_id']}", self._title(r)),
        }  # fmt: skip
        return {k: v for k, v in out.items() if v not in (None, "")}

    def _closed(self, r: Row) -> Row:
        self._link(f"/series/{r['series_id']}", self._title(r))
        number = self._made_up(r["series_id"])
        return {
            "series_id": number,
            "quantity": r["quantity"],
            "source": r["source"],
            "not_public": True,
            "path": f"/series/{number}",
        }

    def _near(self, place: int, quantity: str, km: float) -> list[int]:
        got = _middle(self.conn, self.nobody, place)
        if got is None:
            raise Wrong("this place is not on the map")
        lon, lat = got
        up, side = km / 111.2, km / 77.0  # degrees at 46 N
        box = (lon - side, lat - up, lon + side, lat + up)
        around = registry.entities(self.conn, self.nobody, bbox=box, has_quantity=quantity, limit=60)
        around = [e for e in around if e["lon"] is not None]
        around.sort(key=lambda e: ((e["lon"] - lon) * 77) ** 2 + ((e["lat"] - lat) * 111.2) ** 2)
        return [int(e["entity_id"]) for e in around[:10]]

    # ------------------------------------------------------------------ values
    def latest(self, a: Latest) -> Row:
        out, rows, used, ones = [], [], [], []
        for series_id in dict.fromkeys(a.series_ids):
            one = self._one(series_id)
            ones.append(one)
            x, at = one.row["latest_value"], one.row["latest_ts"]
            values = {"last": Value(float(x), one.unit), "last_at": Value(at, form="time")} if x is not None else {}
            key = self._add(Result(one.title, one.about, values, hidden=not one.open))
            out.append(self._told(key))
            rows.append([one.title, x, one.unit, self._when(at)])
            used.append(self._item(one, at, at, 1 if x is not None else 0))
        columns = self._heads("what", "value", "unit", "time")
        self.blocks.append({"type": "table", "columns": columns, "rows": rows, "more": 0})
        self.blocks.append({"type": "method", "items": used, "how": "latest"})
        return self._with_ended({"results": out, "shown_on_the_page": ["table"]}, ones)

    def _told(self, key: str) -> Row:
        result = self.results[key]
        if not result.hidden:
            self._tell(result.about)
        return told(key, result)

    def _item(self, one: One, lo: Any, hi: Any, n: int, missing: float | None = None) -> Row:
        s = self._sources[one.row["source"]]
        return {
            "source": s["name"], "title": s["title"] or s["name"], "publisher": s["publisher"], "licence": s["licence"],
            "licence_url": s["licence_url"], "quantity": one.title, "unit": one.row["unit"],
            "from": lo and lo.isoformat(), "to": hi and hi.isoformat(), "n": n, "missing": missing,
        }  # fmt: skip

    def _read(self, one: One, lo: dt.datetime, hi: dt.datetime, finest: bool) -> None:
        how = dict(access=self.access, conn=self.conn)
        last = hi - dt.timedelta(microseconds=1)
        used = read.resolution_for([one.id], lo, last, VALUES, **how)  # type: ignore[arg-type]
        if finest and used == "1d":
            used = "1h"
        frame = read.read_series([one.id], lo, last, resolution=used, **how)  # type: ignore[arg-type]
        one.frame = compute.clean(frame)

    def _step(self, one: One) -> pd.Timedelta:
        if one.row["period_s"]:
            return pd.Timedelta(seconds=one.row["period_s"])
        apart = one.frame["ts"].diff().median() if len(one.frame) > 2 else pd.NaT
        return pd.Timedelta(hours=1) if pd.isna(apart) or apart <= pd.Timedelta(0) else apart

    def _missing(self, one: One, lo: dt.datetime, hi: dt.datetime) -> float | None:
        if not one.row["period_s"]:
            return None
        n = float(one.frame["n"].sum()) if "n" in one.frame else float(len(one.frame))
        return round(max(0.0, 1 - n * one.row["period_s"] / (hi - lo).total_seconds()), 4)

    def _lines(self, ones: Sequence[One], lo: dt.datetime, hi: dt.datetime) -> Row:
        series = []
        for one in ones:
            points: list[list[Any]] = []
            if len(one.frame):
                least = max((hi - lo) / POINTS, self._step(one))
                width = next((w for w in _NICE if pd.Timedelta(w) >= least), _NICE[-1])
                at = pd.DatetimeIndex(one.frame["ts"]).tz_convert(ZONE)
                values = pd.Series(one.frame["value"].to_numpy(float), index=at).resample(width).mean()
                points = [[t.isoformat(), None if pd.isna(v) else float(f"{v:.6g}")] for t, v in values.items()]  # type: ignore[attr-defined]
            series.append({"series_id": one.id, "name": one.title, "unit": one.row["unit"], "points": points})
        return {"type": "chart", "kind": "line", "series": series, "from": lo.isoformat(), "to": hi.isoformat()}

    # ------------------------------------------------------------------ analyses
    def analyse(self, a: Analyse) -> Row:
        ids = list(dict.fromkeys(a.series_ids))
        least, most = _COUNT.get(a.kind, (1, 6))
        if not least <= len(ids) <= most:
            raise Wrong(f"{a.kind} takes {least} to {most} different series")
        lo, hi = self._days(a.first_day, a.last_day)
        ones = [self._one(i) for i in ids]
        if a.kind != "gaps" and any(str(o.row["quantity"]).endswith("_direction") for o in ones):
            raise Wrong("a direction has no mean and no highest value: use latest")
        for one in ones:
            self._read(one, lo, hi, finest=a.kind == "gaps" or (a.kind == "by" and a.period == "hour"))
        hidden = not all(o.open for o in ones)  # one closed series closes a result that is made of two
        before = len(self.results)
        how: str = a.kind
        if a.kind in ("summary", "compare"):
            self._summaries(ones)
            if a.kind == "compare":
                self._difference(ones[0], ones[1], hidden)
            block = self._lines(ones, lo, hi)
        elif a.kind == "by":
            block, how = self._by(ones[0], a.period)
        elif a.kind == "trend":
            t = compute.trend(ones[0].frame)
            values = {"per_year": Value(t["per_year"], ones[0].unit)} if t else {}
            if "clear" in t:
                values["clear"] = Value(int(t["clear"]))
                values["years"] = Value(t["steps"])
            self._add(Result(ones[0].title, ones[0].about, values, hidden))
            block = self._lines(ones, lo, hi)
        elif a.kind == "correlation":
            block, how = self._correlation(ones[0], ones[1], hidden, lo, hi)
        elif a.kind == "extremes":
            block = self._extremes(ones[0], a.lowest)
            how = f"extremes_{'lowest' if a.lowest else 'highest'}"
        else:
            block = self._gaps(ones[0], lo, hi)
        self.blocks.append(block)
        items = []
        for o in ones:
            n = int(o.frame["n"].sum()) if "n" in o.frame else len(o.frame)
            items.append(self._item(o, lo, hi, n, self._missing(o, lo, hi)))
        notes = ["no_cause"] if a.kind == "correlation" else []
        self.blocks.append({"type": "method", "items": items, "how": how, "notes": notes})
        keys = list(self.results)[before:]
        out: Row = {"results": [self._told(k) for k in keys], "shown_on_the_page": [block["type"]]}
        empty = [o for o in ones if o.frame.empty and o.open]
        if empty:
            out["no_values_in_this_time"] = [
                {"series_id": o.id, "has_values_from": str(o.row["first_ts"])[:10], "to": str(o.row["last_ts"])[:10]}
                for o in empty
            ]
        return self._with_ended(out, ones)

    def _summaries(self, ones: Sequence[One]) -> None:
        for one in ones:
            s = compute.summary(one.frame)
            values = {"n": Value(s["n"])}
            for k in ("mean", "median", "min", "max", "first", "last"):
                if k in s:
                    values[k] = Value(s[k], one.unit)
            for k in ("min_at", "max_at", "first_at", "last_at"):
                if k in s:
                    values[k] = Value(s[k].to_pydatetime(), form="time")
            if one.sums and s["n"]:
                values["total"] = Value(s["mean"] * s["n"], one.unit)
            self._add(Result(one.title, one.about, values, hidden=not one.open))

    def _difference(self, a: One, b: One, hidden: bool) -> None:
        if a.unit != b.unit or a.frame.empty or b.frame.empty:
            return
        step = "1D" if max(self._step(a), self._step(b)) > pd.Timedelta(hours=1) else "1h"
        both = pd.concat([compute._regular(a.frame, step), compute._regular(b.frame, step)], axis=1).dropna()
        if len(both) < compute.LEAST_PAIRS:
            return
        apart = both.iloc[:, 0] - both.iloc[:, 1]
        values = {
            "first_minus_second": Value(float(apart.mean()), a.unit),
            "first_higher_share": Value(float((apart > 0).mean()), form="share"),
            "pairs": Value(len(both)),
        }
        self._add(Result(f"{a.title} / {b.title}", f"{a.about} / {b.about}", values, hidden))

    def _by(self, one: One, period: str) -> tuple[Row, str]:
        each = period == "each_month"
        rows = compute.by_month_of_year(one.frame) if each else compute.by_period(one.frame, period)
        total = one.sums and period in ("each_month", "year")  # rain of a year is a sum, not a mean of hours
        if total:
            rows = [{**r, "mean": r["mean"] * r["n"]} for r in rows]
        form = "yearmonth" if each else period
        r = compute.ranked(rows)
        values = {}
        if r:
            values = {
                "highest": Value(r["highest"], form=form), "highest_value": Value(r["highest_mean"], one.unit),
                "lowest": Value(r["lowest"], form=form), "lowest_value": Value(r["lowest_mean"], one.unit),
                "left_out": Value(r["left_out"]),
            }  # fmt: skip
        self._add(Result(one.title, one.about, values, hidden=not one.open))
        kept = rows[-POINTS:]
        points = [[shown(Value(x["key"], form=form), self.lang), float(f"{x['mean']:.6g}")] for x in kept]
        line = {"series_id": one.id, "name": self._bars(one, period, total), "unit": one.row["unit"], "points": points}
        few = [shown(Value(x["key"], form=form), self.lang) for x in kept if x["thin"]]  # drawn, but not ranked
        line["few_values"] = few
        chart = {"type": "chart", "kind": "bars", "series": [line], "category": period,
                 "from": None, "to": None}  # fmt: skip
        return chart, f"{'total' if total else 'mean'}_by_{period}"

    def _bars(self, one: One, period: str, total: bool) -> str:
        """The name of a chart of bars says what they are: "July" is the mean of all Julys, not of one."""
        if one.frame.empty:
            return one.title
        first, last = (t.astimezone(ZONE) for t in (one.frame["ts"].iloc[0], one.frame["ts"].iloc[-1]))
        if first.year != last.year:
            span = f"{first.year}\N{EN DASH}{last.year}"
        else:
            span = f"{first.day}. {first.month}. \N{EN DASH} {last.day}. {last.month}. {last.year}"
        return f"{one.title}: {_BARS[f'{"total" if total else "mean"}_{period}'][self.lang == 'sl']}, {span}"

    def _correlation(self, a: One, b: One, hidden: bool, lo: Any, hi: Any) -> tuple[Row, str]:
        daily = max(self._step(a), self._step(b)) > pd.Timedelta(hours=1) or hi - lo > dt.timedelta(days=400)
        step, most = ("1D", 14) if daily else ("1h", 72)
        c = compute.correlation(a.frame, b.frame, step, most)
        values = {}
        if c:
            days = "dni" if self.lang == "sl" else "days"
            values = {"r": Value(c["r"]), "lag": Value(c["lag"], days if daily else "h"), "pairs": Value(c["pairs"])}
            if "r_at_once" in c:
                values["r_at_once"] = Value(c["r_at_once"])
            values["lag_at_the_edge"] = Value(int(c["at_the_edge"]))
        self._add(Result(f"{a.title} → {b.title}", f"{a.about} → {b.about}", values, hidden))
        return self._lines([a, b], lo, hi), f"correlation_{'days' if daily else 'hours'}"

    def _extremes(self, one: One, lowest: bool) -> Row:
        found = compute.extremes(one.frame, 10, lowest)
        values = {}
        for i, x in enumerate(found[:3], 1):
            values[f"top{i}"] = Value(x["value"], one.unit)
            values[f"top{i}_at"] = Value(x["at"].to_pydatetime(), form="time")
        self._add(Result(one.title, one.about, values, hidden=not one.open))
        columns = self._heads("time", "value", units={"value": one.row["unit"]})
        rows = [[self._when(x["at"]), x["value"]] for x in found]
        return {"type": "table", "columns": columns, "rows": rows, "more": 0}

    def _gaps(self, one: One, lo: dt.datetime, hi: dt.datetime) -> Row:
        step = max(self._step(one), pd.Timedelta(hours=1)) if "n" in one.frame else self._step(one)
        g = compute.gaps(one.frame["ts"], step, pd.Timestamp(lo), pd.Timestamp(hi), 10) if len(one.frame) else {}
        values = {}
        if g:
            values = {"count": Value(g["count"]), "missing_share": Value(g["missing_share"], form="share")}
            if g["longest"]:
                values["longest"] = Value(g["longest"][0]["hours"], "h")
                values["longest_from"] = Value(g["longest"][0]["from"].to_pydatetime(), form="time")
        self._add(Result(one.title, one.about, values, hidden=not one.open))
        columns = self._heads("from", "to", "length", units={"length": "h"})
        rows = [[self._when(h["from"]), self._when(h["to"]), h["hours"]] for h in g.get("longest", [])]
        return {"type": "table", "columns": columns, "rows": rows, "more": max(0, g.get("count", 0) - len(rows))}

    # ------------------------------------------------------------------ events
    def events(self, a: Events) -> Row:
        """Only public ones are counted, whoever asks, so the numbers may be told."""
        kinds = {t["code"]: t for t in events.types(self.conn)}
        if a.type is not None and a.type not in kinds:
            raise Wrong(f"no such type; there are: {', '.join(sorted(kinds))}"[:900])
        lo, hi = self._days(a.first_day, a.last_day)
        types = events.with_children(self.conn, [a.type]) if a.type else None
        rows = events.counts(self.conn, self.nobody, types=types, start=lo, end=hi, within=a.within)
        by_id = {s["source_id"]: s for s in self._sources.values() if s["access_class"] == "public"}
        rows = [r for r in rows if r["source_id"] in by_id]
        by_type: dict[str, int] = {}
        for r in rows:
            by_type[r["type"]] = by_type.get(r["type"], 0) + r["n"]
        top = sorted(by_type.items(), key=lambda x: -x[1])
        found = []
        whole = "Vsi dogodki" if self.lang == "sl" else "All events"
        found.append(self._told(self._add(Result(whole, whole, {"n": Value(sum(by_type.values()))}))))
        for code, n in top[:10]:
            found.append(
                self._told(
                    self._add(Result(self._name(kinds[code], code), self._name(kinds[code], code), {"n": Value(n)}))
                )
            )
        counted = [[self._name(kinds[c], c), n] for c, n in top[:ROWS]]
        columns = self._heads("type", "count")
        self.blocks.append({"type": "table", "columns": columns, "rows": counted, "more": max(0, len(top) - ROWS)})
        items = [
            {"source": s["name"], "title": s["title"] or s["name"], "publisher": s["publisher"], "licence": s["licence"], "licence_url": s["licence_url"],
             "quantity": None, "unit": None, "from": lo.isoformat(), "to": hi.isoformat(),
             "n": sum(r["n"] for r in rows if r["source_id"] == i), "missing": None}
            for i, s in by_id.items() if any(r["source_id"] == i for r in rows)
        ]  # fmt: skip
        self.blocks.append({"type": "method", "items": items, "how": "events"})
        return {"results": found, "only_public_events": True, "shown_on_the_page": ["table"]}
