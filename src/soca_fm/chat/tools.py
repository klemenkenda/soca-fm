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
import math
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

from . import compute, quantities, words
from .pages import PAGES
from .words import Result, Value, told

Conn = psycopg.Connection[Any]
Row = dict[str, Any]
ZONE = ZoneInfo("Europe/Ljubljana")
EACH = 8  # found of each kind
LOOKED = 60  # places that a name can mean, before the best are taken
STATIONS = 10  # around a place
LIVE = dt.timedelta(days=10)  # a series with a value since then goes on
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
    "count": ("Number", "Število"), "series": ("Series", "Niz"),
}  # fmt: skip


# kinds of water, beside a name in a table; a river needs no word
_WATERS = {
    "lakes": ("lake", "jezero"), "springs": ("spring", "izvir"), "groundwater": ("groundwater", "podzemna voda"),
    "sea": ("sea", "morje"), "not_known": ("water not known", "voda ni znana"),
}  # fmt: skip
_BARS = {
    "mean_hour": ("mean by hour of the day, over all days", "povprečje po urah dneva, čez vse dni"),
    "mean_weekday": ("mean by day of the week, over all weeks", "povprečje po dnevih v tednu, čez vse tedne"),
    "mean_month": ("mean of the same month over all years", "povprečje istega meseca čez vsa leta"),
    "mean_year": ("mean of each year", "povprečje vsakega leta"),
    "mean_each_month": ("mean of every single month", "povprečje vsakega posameznega meseca"),
    "mean_usual": ("mean of the same days of each year", "povprečje istih dni vsakega leta"),
    "total_usual": ("sum of the same days of each year", "vsota istih dni vsakega leta"),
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


def _short(licence: str | None) -> str | None:
    """The name of a licence without what we noted beside it; the whole of it stands on the page of the source."""
    return re.split(r"\s*[(;]", licence)[0].strip() or licence if licence else licence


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
Km = Annotated[float, Field(gt=0, le=50)]
Code = Annotated[str, Field(pattern=r"^[A-Za-z0-9_]{1,60}$")]


class Find(Args):
    """Pages, dashboards, sources, places and quantities by one word or one name ("Solkan", "PM10", "licence"). Of a place it
    says what is measured there, of a quantity which sources have it. "dashboards" gives all dashboards."""

    text: Word


class SeriesOf(Args):
    """The series of a place, a source or a quantity, those that still get values first. quantity in any words
    ("temperature", "pretok"). near: a place; gives the nearest stations within km, with their distance. A river given as
    place or near gives the stations on it. Without a quantity, near says what is measured around."""

    place: Number | None = None
    source: Code | None = None
    quantity: Word | None = None
    near: Number | None = None
    km: Km = 25


class Pair(Args):
    """How one quantity follows another ("does the river rise after the rain, and when"), in one call: finds by itself the two
    series that fit best at or near two places and computes their correlation and delay. first: the place and quantity that may
    come first (rain), then the one that may follow (flow). A river can be a place. Without days: the last year they share."""

    first_place: Number
    first_quantity: Word
    then_place: Number
    then_quantity: Word
    first_day: dt.date | None = None
    last_day: dt.date | None = None
    km: Km = 25


class Ranking(Args):
    """Where something is highest (or lowest) now: the newest values of one quantity at all places that measure it, compared in
    one call. quantity in any words. near and km: only around a place. water: which waters are compared (wells are warmer than
    rivers in winter); without it the rivers, and the answer says what else there is."""

    quantity: Word
    lowest: bool = False
    water: Literal["rivers", "lakes", "springs", "groundwater", "sea", "all"] | None = None
    source: Code | None = None
    near: Number | None = None
    km: Km = 25


class Latest(Args):
    """The newest value of up to 20 series."""

    series_ids: Annotated[list[Number], Field(min_length=1, max_length=20)]


class Analyse(Args):
    """One analysis of 1 to 6 series between two days (both included; without them the last 30 days).

    summary: number of values, mean, lowest, highest, newest, with a chart. compare: the same for 2 to 6, and the
    difference of the first two at the same times. by: the means of each hour, weekday, month (of the calendar), year or
    single month (each_month), and which is highest and lowest. trend: change per year. correlation: how alike two series
    go and by how many hours or days the second follows the first. extremes: the highest (or lowest) days. gaps: where
    values are missing, of 1 to 6 series in one call.
    usual: was it wetter, warmer, higher than usual: the time from first_day to last_day (a year at most) against the same
    days of all other years, of one series with a long history."""

    kind: Literal["summary", "compare", "by", "trend", "correlation", "extremes", "gaps", "usual"]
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
    "pair": Pair,
    "ranking": Ranking,
    "events": Events,
}
# (kind, how many series at least, how many at most)
_COUNT = {"by": (1, 1), "trend": (1, 1), "correlation": (2, 2), "extremes": (1, 1), "compare": (2, 6), "usual": (1, 1)}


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
        # that were told, or that anybody knows who knows today: they may stand in the words
        self.days: set[dt.date] = words.days_near(self.now.astimezone(ZONE).date())
        self.parts: list[tuple[frozenset[str], int, int]] = []  # which results which blocks show
        self.counts: set[str] = set()  # numbers of things and distances that were told
        self.none_open = False  # nothing of a quantity asked for is open to this person
        self.listed: list[int] = []  # series found last that still get values, as the model knows them
        self.short: dict[str, tuple[dt.date, dt.date]] = {}  # series whose values do not fill the time asked about
        self.period: tuple[dt.date, dt.date] | None = None  # of the last analysis
        self.gone: dict[str, dt.date] = {}  # places that have ended, of what was read
        self._names_there: dict[
            tuple[int, str, str], bool
        ] = {}  # (place, quantity, source): has it several names there?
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
                "analyse": self.analyse, "pair": self.pair, "ranking": self.ranking, "events": self.events,
            }  # fmt: skip
            keys, start = set(self.results), len(self.blocks)
            told_ = steps[name](given)
            if len(self.blocks) > start:
                self.parts.append((frozenset(set(self.results) - keys), start, len(self.blocks)))
            return told_
        except KeyError:
            return {"error": "there is no such tool"}
        except ValidationError as e:
            return {"error": "; ".join(f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors()[:3])[:300]}
        except Wrong as e:
            return {"error": str(e)}

    def shown(self, used: set[str]) -> list[Row]:
        """The blocks of the answer. Where its words take values from some results, what was tried beside them stays out."""
        if not used:
            return list(self.blocks)
        return [b for keys, start, end in self.parts if not keys or keys & used for b in self.blocks[start:end]]

    # ------------------------------------------------------------------ helpers
    def _name(self, row: Row | None, fallback: str = "") -> str:
        if row is None:
            return fallback
        return str(row.get(f"name_{self.lang}") or row.get("name_en") or fallback)

    def _open(self, row: Row) -> bool:
        source = self._sources.get(row["source"])
        return row["access_class"] == "public" and source is not None and source["access_class"] == "public"

    def _title(self, row: Row) -> str:
        """The registry names series in English only: in Slovenian it is the quantity, and the English name beside it where a
        place has several of it, as with fresh and total snow."""
        quantity = self._quantities.get(row["quantity"] or "")
        what = row["name"] or self._name(quantity, row["variable"] or row["key"])
        if self.lang == "sl" and row["name"] and quantity and quantity["name_sl"]:
            what = str(quantity["name_sl"])
            if self._several(row):
                what += f" ({row['name']})"
        return f"{what}, {row['place']}" if row.get("place") else str(what)

    def _several(self, row: Row) -> bool:
        if row["entity_id"] is None:
            return True
        key = (row["entity_id"], row["quantity"], row["source"])
        if key not in self._names_there:
            got = self.conn.execute(
                "SELECT count(DISTINCT s.meta->>'name') FROM series s JOIN quantity q USING (quantity_id) JOIN source so USING (source_id) "
                f"WHERE s.entity_id = %s AND q.code = %s AND so.name = %s AND {self.access.clause('s.access_class', 's.source_id')}",
                list(key),
            ).fetchone()
            self._names_there[key] = bool(got and got[0] > 1)
        return self._names_there[key]

    def _heads(self, *titles: str, units: dict[str, str] | None = None) -> list[Row]:
        return [{"title": _HEADS[t][self.lang == "sl"], "unit": (units or {}).get(t)} for t in titles]

    def _when(self, at: Any) -> str | None:
        return words.shown(Value(at, form="time"), self.lang) if at is not None else None

    def _day(self, at: Any) -> str | None:
        """A day for the model, which it may write."""
        if at is None:
            return None
        day = at.astimezone(ZONE).date() if isinstance(at, dt.datetime) else at
        self.days.add(day)
        return str(day.isoformat())

    def _count(self, x: float) -> float:
        """A number of things, or a distance, that may be written without a place holder."""
        self.counts.add(f"{x:g}")
        return x

    def _live(self, last: dt.datetime | None) -> bool:
        return last is not None and last > self.now - LIVE

    def _quantity(self, said: str) -> str:
        """The code of what the model calls a quantity in its own words."""
        codes = quantities.match(said, self._quantities)
        if len(codes) == 1:
            return codes[0]
        if not codes:
            raise Wrong("no such quantity: find it with one word, or ask what is measured around a place with near")
        names = ", ".join(f"{c} ({self._name(self._quantities[c])})" for c in codes[:EACH])
        raise Wrong(f"this can mean several quantities, call again with one of these codes: {names}")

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
            self.days.add(day)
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
        """What has the words of the text as they are; of a kind that has none, what has them with other endings."""
        parts = [w for w in re.split(r"\W+", a.text.casefold()) if len(w) > 1] or [a.text.casefold()]
        all_boards = len(parts) == 1 and parts[0].startswith(("dashboard", "plošč"))
        codes = quantities.match(a.text, self._quantities)
        codes += [c for c in quantities.ALSO.get(codes[0], ()) if c in self._quantities] if codes else []

        def fits(rows: Sequence[Row], *of: str) -> list[Row]:
            texts = [" ".join(str(r[k]) for k in of if r.get(k)) for r in rows]
            exact = [r for r, text in zip(rows, texts, strict=True) if all(w in text.casefold() for w in parts)]
            return exact or [r for r, text in zip(rows, texts, strict=True) if quantities.alike(a.text, text)]

        pages = [
            {"path": p.path, "title": p.title(self.lang), "about": p.about(self.lang),
             "all": f"{p.title_en} {p.title_sl} {p.about_en} {p.about_sl} {p.words}"}
            for p in PAGES if p.least is None or self.access.has_role(p.least)
        ]  # fmt: skip
        boards = [
            {**d, "about": d["spec"].get(f"about_{self.lang}") or d["spec"].get("about_en"),
             "all": f"{d['spec'].get('about_en') or ''} {d['spec'].get('about_sl') or ''}"}
            for d in dashboards.dashboards(self.conn, self.nobody)
        ]  # fmt: skip
        found: dict[str, list[Row]] = {
            "pages": [
                {"path": self._link(p["path"], p["title"]), "title": p["title"], "about": p["about"]}
                for p in fits(pages, "all")
            ],
            "dashboards": [
                {"path": self._link(f"/dashboards/{d['slug']}", self._board(d)), "title": self._tell(self._board(d)),
                 **({"about": self._tell(str(d["about"])[:200])} if d["about"] else {})}
                for d in (boards if all_boards else fits(boards, "title_en", "title_sl", "slug", "all"))
            ],
            "sources": [self._source(s) for s in fits(list(self._sources.values()), "name", "title", "publisher", "domain")],
            "quantities": [self._measured_by(c) for c in codes[: EACH + 1]],
            "places": self._places(a.text.strip()),
        }  # fmt: skip
        most = {"dashboards": 40} if all_boards else {}
        out: Row = {k: v[: most.get(k, EACH)] for k, v in found.items() if v}
        if more := [k for k, v in found.items() if len(v) > most.get(k, EACH)]:
            out["more_of"] = more
        return out or {"nothing": "try one shorter word, or the other language"}

    def _source(self, s: Row) -> Row:
        if s["access_class"] != "public":
            return {"name": s["name"], "not_public": True, "path": self._source_links(s["name"])}
        return {"name": s["name"], "title": self._tell(s["title"]), "series": self._count(s["n_series"]),
                "licence": self._tell(str(s["licence"] or "")), "path": self._source_links(s["name"])}  # fmt: skip

    def _measured_by(self, code: str) -> Row:
        """A quantity, with the sources that have most series of it."""
        rows = self.conn.execute(
            "SELECT so.name, count(*) FROM series s JOIN source so USING (source_id) JOIN quantity q USING (quantity_id) "
            f"WHERE q.code = %s AND {self.access.clause('s.access_class', 's.source_id')} GROUP BY 1 ORDER BY 2 DESC, 1",
            [code],
        ).fetchall()
        sources = [self._sources[name] for name, _ in rows if name in self._sources][:5]
        few = [{k: v for k, v in self._source(s).items() if k != "series"} for s in sources]
        if not few:
            return {"code": code, "name": self._tell(self._name(self._quantities[code])), "no_series": self._none(code)}
        return {"code": code, "name": self._tell(self._name(self._quantities[code])), "sources": few}

    def _none(self, code: str) -> str:
        """The same words whether there are none or only closed ones. That the site also holds closed data is not told here:
        the model made "closed data of this quantity" of it. Our server adds it to the answer (``worker.finish``)."""
        self.none_open = True
        return f"no series of {code} is open to this person. Do not look further; say this and no more: not why, and not that the site has none"

    def _has(self, code: str) -> bool:
        """Is there any series of it that this person may see?"""
        row = self.conn.execute(
            "SELECT EXISTS (SELECT FROM series s JOIN quantity q USING (quantity_id) JOIN source so USING (source_id) "
            f"WHERE q.code = %s AND s.kind <> 'forecast' AND {self.access.clause('s.access_class', 's.source_id')} "
            "AND so.name = ANY(%s))",
            [code, list(self._sources)],
        ).fetchone()
        return bool(row and row[0])

    def _places(self, text: str) -> list[Row]:
        """Places of a name: towns and rivers of just this name, then what has values now, then what had, then the rest."""
        rows = registry.entities(self.conn, self.nobody, q=text, best=True, limit=LOOKED)
        apart = re.split(r"\W+", text)
        if not rows and 1 < len(apart) <= 3 and all(len(w) > 2 and w.isalpha() for w in apart):  # "Soča Solkan"
            for w in apart:
                rows += registry.entities(self.conn, self.nobody, q=w, best=True, limit=LOOKED // 3)
        rows = list({e["entity_id"]: e for e in rows if e["name"]}.values())
        seen = self._measured([e["entity_id"] for e in rows])

        def order(e: Row) -> int:
            if e["type"] in ("settlement", "municipality", "watercourse", "water_body"):
                return 0 if e["name"].casefold() == text.casefold() else 3
            return 4 if e["entity_id"] not in seen else 1 if self._live(seen[e["entity_id"]][1]) else 2

        out = []
        for e in sorted(rows, key=order)[: EACH + 1]:
            row = {"place": e["entity_id"], "type": e["type"], "name": self._tell(e["name"]),
                   "path": self._link(f"/entities/{e['entity_id']}", e["name"])}  # fmt: skip
            if e["entity_id"] in seen:
                codes, last = seen[e["entity_id"]]
                row |= {"measures": codes[:EACH], "newest_value": self._day(last)}
            out.append(row)
        return out

    def _measured(self, places: Sequence[int]) -> dict[int, tuple[list[str], dt.datetime | None]]:
        """What public series there are at each of these places, and until when."""
        rows = self.conn.execute(
            "SELECT s.entity_id, array_agg(DISTINCT q.code ORDER BY q.code), max(s.last_ts) "
            "FROM series s JOIN quantity q USING (quantity_id) JOIN source so USING (source_id) "
            f"WHERE s.entity_id = ANY(%s) AND s.kind <> 'forecast' AND {self.nobody.clause('s.access_class', 's.source_id')} "
            f"AND {self.nobody.clause('so.access_class')} GROUP BY 1",
            [list(places)],
        ).fetchall()
        return {int(i): (list(codes), last) for i, codes, last in rows}

    def _board(self, d: Row) -> str:
        return str(d[f"title_{self.lang}"] or d["title_en"] or d["title_sl"] or d["slug"])

    # ------------------------------------------------------------------ series
    def series_of(self, a: SeriesOf) -> Row:
        code = self._quantity(a.quantity) if a.quantity is not None else None
        if a.source is not None and a.source not in self._sources:
            raise Wrong("no such source")
        if code is not None and not self._has(code):
            return {"nothing": self._none(code)}
        out: Row = {}
        far: dict[int | None, float | None] = {a.place: None}
        if a.near is not None:
            if code is None:
                return self._around(a.near, a.km)
            far = {**self._stations(a.near, code, a.km)}
        elif a.place is None and a.source is None:
            raise Wrong("name a place or a source, or near with a quantity; ranking compares all places")
        rows, closed = self._rows(far, a.source, code)
        if a.place is not None and a.near is None and a.source is None and not rows and not closed:
            if _middle(self.conn, self.nobody, a.place) is None:
                return {"nothing": "no series there"}
            here = self._measured([a.place]).get(a.place)
            if here:
                out["this_place_measures_only"] = here[0]
            if code is None:
                return self._around(a.place, a.km)
            out["not_at_this_place"] = "these are the nearest"
            far = {**self._stations(a.place, code, a.km)}
            rows, closed = self._rows(far, None, code)
        listed = [(self._live(r["last_ts"]), r, True) for r in rows] + [
            (self._live(r["last_ts"]), r, False) for r in closed
        ]
        listed.sort(key=lambda x: (not x[0], far.get(x[1]["entity_id"]) or 0.0))
        waters = self._waters([r["entity_id"] for r in rows if r["entity_id"] is not None])
        shown_ = [
            {
                **(self._series(r) if is_open else self._closed(r)),
                **(self._in_water(waters, r["entity_id"]) if is_open else {}),
                **self._far(far.get(r["entity_id"])),
            }
            for _, r, is_open in listed[:SERIES_SHOWN]
        ]
        if live_ones := [s["series_id"] for (live, *_), s in zip(listed, shown_, strict=False) if live]:
            self.listed = live_ones
        out["series"] = shown_
        if len(listed) > SERIES_SHOWN:
            out["more"] = "not all are shown: name also the quantity"
        if gone := self.ended(a.place):
            out["place_ended"] = gone[int(a.place or 0)]
        if listed:
            self._count(len({r["entity_id"] for _, r, _ in listed}))
            return out
        looked = a.near if a.near is not None else a.place
        if looked is not None and _middle(self.conn, self.nobody, looked) is not None:
            return {**out, **self._around(looked, a.km), "nothing": f"no {code} within {a.km:g} km"}
        return {"nothing": "no series there; near with a quantity finds stations around a place"}

    def _far(self, km: float | None) -> Row:
        return {} if km is None else {"km": self._count(round(km))}

    def _rows(
        self, places: dict[int | None, float | None], source: str | None, code: str | None
    ) -> tuple[list[Row], list[Row]]:
        """(public series, those that only the person sees) of these places; ``None``: of all."""
        rows: list[Row] = []
        closed: list[Row] = []
        for place in places:
            how: dict[str, Any] = {
                "source": source,
                "quantity": code,
                "entity": place,
                "limit": SERIES_SHOWN + 1,
                "of_existing": place is None,  # asked for by its number, an ended one still has its history
            }
            seen = {r["series_id"]: r for r in registry.series(self.conn, self.nobody, **how) if self._open(r)}
            rows += seen.values()
            mine = registry.series(self.conn, self.access, **how)
            closed += [r for r in mine if r["series_id"] not in seen and r["source"] in self._sources]
        return [r for r in rows if r["kind"] != "forecast"], [r for r in closed if r["kind"] != "forecast"]

    def _series(self, r: Row) -> Row:
        out = {
            "series_id": r["series_id"], "what": self._tell(self._title(r)), "quantity": r["quantity"],
            "unit": unit(r["unit"]), "source": r["source"], "statistic": r["statistic"], "step_s": r["period_s"],
            "first": self._day(r["first_ts"]), "last": self._day(r["last_ts"]),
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

    def _near(self, place: int, km: float, quantity: str | None = None) -> list[tuple[float, Row]]:
        """Existing public places within ``km``, the nearest first."""
        got = _middle(self.conn, self.nobody, place)
        if got is None:
            raise Wrong("this place is not on the map")
        lon, lat = got
        up, side = km / 111.2, km / 77.0  # degrees at 46 N
        box = (lon - side, lat - up, lon + side, lat + up)
        # all of them before the nearest are taken: they come in the order of their numbers
        rows = registry.entities(self.conn, self.nobody, bbox=box, has_quantity=quantity, limit=5000)
        far = [(math.hypot((e["lon"] - lon) * 77, (e["lat"] - lat) * 111.2), e) for e in rows if e["lon"] is not None]
        return sorted(((d, e) for d, e in far if d <= km), key=lambda x: x[0])

    def _stations(self, place: int, quantity: str, km: float, of: int | None = None) -> dict[int, float | None]:
        """Where ``quantity`` is measured around a place, with the distance; of a river, the stations on it, those nearest
        to ``of`` first. Stations with values now come before those without."""
        river = self.conn.execute(
            f"SELECT e.name FROM entity e WHERE e.entity_id = %s AND e.type = 'watercourse' AND {self.nobody.clause('e.access_class')}",
            [place],
        ).fetchone()
        if river and river[0]:
            middle = _middle(self.conn, self.nobody, of or place)
            rows = self.conn.execute(
                "SELECT e.entity_id, ST_X(c.p), ST_Y(c.p) FROM entity e CROSS JOIN LATERAL (SELECT ST_PointOnSurface(e.geom) AS p) c "
                f"WHERE {existing('e')} AND {self.nobody.clause('e.access_class')} AND lower(e.attrs->>'water_body') = lower(%s) "
                "AND EXISTS (SELECT FROM series s JOIN quantity q USING (quantity_id) WHERE s.entity_id = e.entity_id AND q.code = %s "
                f"AND {self.nobody.clause('s.access_class', 's.source_id')})",
                [river[0], quantity],
            ).fetchall()
            far: list[tuple[int, float | None]] = [
                (
                    int(i),
                    math.hypot((x - middle[0]) * 77, (y - middle[1]) * 111.2)
                    if middle and of and x is not None
                    else None,
                )
                for i, x, y in rows
            ]
        else:
            far = [(int(e["entity_id"]), d) for d, e in self._near(place, km, quantity)]
        seen = self._measured([i for i, _ in far])
        far.sort(key=lambda x: (x[0] not in seen or not self._live(seen[x[0]][1]), x[1] or 0.0))
        return dict(far[:STATIONS])

    def _around(self, place: int, km: float) -> Row:
        """What is measured around a place, with the nearest station of each quantity."""
        near = self._near(place, km)
        seen = self._measured([e["entity_id"] for _, e in near])
        found: dict[str, Row] = {}
        for live in (True, False):
            for d, e in near:
                codes, last = seen.get(e["entity_id"], ([], None))
                if self._live(last) is not live:
                    continue
                for code in codes:
                    if code not in found:
                        found[code] = {"quantity": code, "nearest": self._tell(str(e["name"])), "place": e["entity_id"],
                                       **self._far(d), "newest_value": self._day(last)}  # fmt: skip
        if not found:
            return {"nothing": f"nothing is measured within {km:g} km of this place"}
        return {"measured_around": list(found.values())[:25], "how_to_go_on": "series_of with place and quantity"}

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

    def ranking(self, a: Ranking) -> Row:
        """Of public measured series only. Compared is what is alike: one variable, one unit, values of about the same time."""
        code = self._quantity(a.quantity)
        if a.source is not None and a.source not in self._sources:
            raise Wrong("no such source")
        if code.endswith("_direction"):
            raise Wrong("a direction has no highest value")
        if code in ("water_level", "groundwater_level_rel_surface"):
            raise Wrong(
                "each place has a zero of its own, so levels of different places cannot be compared: say so. Rank discharge, or "
                "compare one place with its own past (usual)"
            )
        near = None if a.near is None else {e["entity_id"]: d for d, e in self._near(a.near, a.km, code)}
        found = registry.series(
            self.conn,
            self.nobody,
            source=a.source,
            quantity=code,
            kind="measured",
            limit=5000,
            latest=True,
            of_existing=True,
        )
        rows = [
            r for r in found
            if self._open(r) and r["latest_value"] is not None and r["latest_ts"] <= self.now + dt.timedelta(hours=1)
            and r["entity_id"] is not None and (near is None or r["entity_id"] in near)
        ]  # fmt: skip
        if not rows:
            return {"nothing": "no public newest values of it there"}
        waters = self._waters([r["entity_id"] for r in rows])
        kinds = {r["entity_id"]: waters[r["entity_id"]][0] if r["entity_id"] in waters else "other" for r in rows}
        there = {k: self._count(sum(x == k for x in kinds.values())) for k in dict.fromkeys(kinds.values())}
        only = a.water or ("rivers" if "rivers" in there else "all")
        if waters and only != "all":
            # most gauges whose source names no water stand on a river: they are compared, and said to be not known
            also = "not_known" if only == "rivers" else only
            rows = [r for r in rows if kinds[r["entity_id"]] in (only, also)]
            if not rows:
                return {"nothing": f"not measured in {only}", "measured_in_places": there}
        fresh: list[Row] = []
        for hours in (3, 36):
            since = self.now - dt.timedelta(hours=hours)
            alike: dict[tuple[Any, ...], dict[int, Row]] = {}
            for r in rows:
                if r["latest_ts"] >= since:
                    alike.setdefault((r["variable"], r["unit"], r["statistic"]), {}).setdefault(r["entity_id"], r)
            fresh = list(max(alike.values(), key=len).values()) if alike else []
            if len(fresh) >= 3:
                break
        if not fresh:
            return {
                "nothing": "no value of the last 36 hours",
                "newest_value": self._day(max(r["latest_ts"] for r in rows)),
            }
        fresh.sort(key=lambda r: float(r["latest_value"]), reverse=not a.lowest)
        out, table = [], []
        for i, r in enumerate(fresh[:20]):
            title, x = self._title(r), float(r["latest_value"])
            kind, name = waters.get(r["entity_id"], ("other", None))
            beside = ", ".join(x for x in (_WATERS[kind][self.lang == "sl"] if kind in _WATERS else None, name) if x)
            table.append([f"{title} ({beside})" if beside else title, x, unit(r["unit"]), self._when(r["latest_ts"])])
            if i < 5:
                values = {"last": Value(x, unit(r["unit"])), "last_at": Value(r["latest_ts"], form="time")}
                told_ = self._told(self._add(Result(title, title, values)))
                out.append({**told_, "path": self._link(f"/series/{r['series_id']}", title),
                            **self._in_water(waters, r["entity_id"]), **self._far(near and near[r["entity_id"]])})  # fmt: skip
        columns = self._heads("what", "value", "unit", "time")
        self.blocks.append({"type": "table", "columns": columns, "rows": table, "more": max(0, len(fresh) - 20)})
        items = []
        for name in dict.fromkeys(r["source"] for r in fresh):
            of = [r for r in fresh if r["source"] == name]
            one = One(of[0], True, self._name(self._quantities[code]), "")
            items.append(self._item(one, min(r["latest_ts"] for r in of), max(r["latest_ts"] for r in of), len(of)))
        self.blocks.append({"type": "method", "items": items, "how": "ranking"})
        older = len({r["entity_id"] for r in rows} - {r["entity_id"] for r in fresh})
        return {
            "order": "lowest first" if a.lowest else "highest first", "results": out,
            **({"compared_are_only": only, "measured_in_places": there} if waters else {}),
            "places_compared": self._count(len(fresh)), "places_left_out_as_older_or_measured_otherwise": self._count(older),
            "shown_on_the_page": ["table"],
        }  # fmt: skip

    def _waters(self, places: Sequence[int]) -> dict[int, tuple[str, str | None]]:
        """What water these places measure: (its kind, its name). What is no place of water is left out."""
        found = self.conn.execute(
            "SELECT e.entity_id, e.attrs->>'kind', e.attrs->>'water_body', e.name FROM entity e WHERE e.entity_id = ANY(%s) "
            f"AND {existing('e')} AND {self.nobody.clause('e.access_class')} "
            "AND e.attrs->>'kind' IN ('hydro', 'water_quality', 'groundwater', 'sea')",
            [list(places)],
        ).fetchall()
        out: dict[int, tuple[str, str | None]] = {}
        for i, kind, water, name in found:
            called = f"{water or ''} {name or ''}".casefold()
            if kind in ("groundwater", "sea"):
                out[int(i)] = kind, water
            elif not water:  # a buoy off Trieste came as a river: what the source does not name is not known
                out[int(i)] = "not_known", None
            elif re.search(r"\b(jezero|lake|see)\b", str(water or "").casefold()):
                out[int(i)] = "lakes", water
            else:
                out[int(i)] = "springs" if re.search(r"\bizvir", called) else "rivers", water
        return out

    def _in_water(self, waters: dict[int, tuple[str, str | None]], place: int | None) -> Row:
        if place not in waters:
            return {}
        kind, name = waters[place]
        return {"measured_in": kind, **({"water": self._tell(name)} if name else {})}

    def _told(self, key: str) -> Row:
        result = self.results[key]
        if not result.hidden:
            self._tell(result.about)
        return told(key, result)

    def _item(self, one: One, lo: Any, hi: Any, n: int, missing: float | None = None) -> Row:
        s = self._sources[one.row["source"]]
        return {
            "source": s["name"], "title": s["title"] or s["name"], "publisher": s["publisher"], "licence": _short(s["licence"]),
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
        return self._analysis(a, [self._one(i) for i in ids], lo, hi)

    def _analysis(self, a: Analyse, ones: Sequence[One], lo: dt.datetime, hi: dt.datetime) -> Row:
        if a.kind != "gaps" and any(str(o.row["quantity"]).endswith("_direction") for o in ones):
            raise Wrong("a direction has no mean and no highest value: use latest")
        for one in ones:
            first = one.row["first_ts"] if a.kind == "usual" and one.row["first_ts"] else lo
            until = max(hi, min(one.row["last_ts"] or hi, self.now)) if a.kind == "usual" else hi
            self._read(one, min(lo, first), until, finest=a.kind == "gaps" or (a.kind == "by" and a.period == "hour"))
        ends = (hi - dt.timedelta(microseconds=1)).astimezone(ZONE).date()
        self.period = (lo.astimezone(ZONE).date(), ends)
        self.days |= {*self.period}
        self.counts.add(str((ends - self.period[0]).days + 1))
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
        elif a.kind == "usual":
            block, how = self._usual(ones[0], *self.period)
            if len(ones[0].frame):
                lo = min(lo, ones[0].frame["ts"].iloc[0].to_pydatetime())
        else:
            block = self._gaps(ones, lo, hi)
        self.blocks.append(block)
        items = []
        for o in ones:
            n = int(o.frame["n"].sum()) if "n" in o.frame else len(o.frame)
            items.append(self._item(o, lo, hi, n, self._missing(o, lo, hi)))
        notes = ["no_cause"] if a.kind == "correlation" else []
        self.blocks.append({"type": "method", "items": items, "how": how, "notes": notes})
        keys = list(self.results)[before:]
        out: Row = {"results": [self._told(k) for k in keys], "shown_on_the_page": [block["type"]]}
        if part := self._not_all(ones, lo, hi):
            out["values_do_not_fill_the_time"] = part
        empty = [o for o in ones if o.frame.empty and o.open]
        if empty:
            out["no_values_in_this_time"] = [
                {"series_id": o.id, "has_values_from": self._day(o.row["first_ts"]), "to": self._day(o.row["last_ts"])}
                for o in empty
            ]
        return self._with_ended(out, ones)

    def _not_all(self, ones: Sequence[One], lo: dt.datetime, hi: dt.datetime) -> list[Row]:
        """The series whose values begin well after the time asked about, or end well before; for the words of the answer."""
        few = max(dt.timedelta(days=2), (hi - lo) * 0.03)
        out = []
        for o in ones:
            if o.frame.empty:
                continue
            first, last = o.frame["ts"].iloc[0].to_pydatetime(), o.frame["ts"].iloc[-1].to_pydatetime()
            if first - lo <= few and hi - last <= few:
                continue
            self.short[o.title] = (first.astimezone(ZONE).date(), last.astimezone(ZONE).date())
            if o.open:
                out.append({"series_id": o.id, "values_from": self._day(first), "to": self._day(last)})
        return out

    def pair(self, a: Pair) -> Row:
        """The two public series that share most values, are nearest and finest, and how they go together."""
        one, two = self._quantity(a.first_quantity), self._quantity(a.then_quantity)
        lo, hi = self._days(a.first_day, a.last_day) if a.first_day or a.last_day else (None, self.now)
        for code in (one, two):
            if not self._has(code):
                return {"nothing": self._none(code)}
        sides = []
        for place, code, other in ((a.first_place, one, a.then_place), (a.then_place, two, a.first_place)):
            far = self._stations(place, code, a.km, of=other)
            rows, _ = self._rows({**far}, None, code)
            if not rows:
                return {"nothing": f"no {code} there", **self._around(place, a.km)}
            sides.append([(r, far.get(r["entity_id"]) or 0.0) for r in rows if r["first_ts"] and r["last_ts"]])
        best: tuple[float, Row, Row, dt.datetime, dt.datetime] | None = None
        for (x, kx), (y, ky) in ((p, q) for p in sides[0] for q in sides[1]):
            start = max(x["first_ts"], y["first_ts"], lo or x["first_ts"])
            end = min(x["last_ts"], y["last_ts"], hi)
            days = (end - start) / dt.timedelta(days=1)
            if x["series_id"] == y["series_id"] or days < 10:
                continue
            full = [self._filled(r) for r in (x, y)]
            fine = all((r["period_s"] or 3600) <= 3600 for r in (x, y))
            score = min(days, 365) / 365 * full[0] * full[1] + 0.3 * fine + 0.1 * (x["official"] + y["official"])
            score += 0.2 * (end > self.now - dt.timedelta(days=730)) - 0.01 * (kx + ky)
            if best is None or score > best[0]:
                best = score, x, y, start, end
        if best is None:
            have = [[self._series(r) for r, _ in side[:3]] for side in sides]
            return {"error": "these series share no time", "first": have[0], "then": have[1]}
        _, x, y, start, end = best
        start = max(start, end - dt.timedelta(days=365)) if lo is None else start
        ones = [self._one(r["series_id"]) for r in (x, y)]
        ask = Analyse(kind="correlation", series_ids=[o.id for o in ones])
        return {
            "chosen": [self._series(x), self._series(y)],
            **self._analysis(ask, ones, start, min(end + dt.timedelta(seconds=1), hi)),
        }

    @staticmethod
    def _filled(r: Row) -> float:
        """The share of its values that a series has, as far as the registry knows."""
        if not r["n_obs"] or not r["period_s"]:
            return 0.8
        due = (r["last_ts"] - r["first_ts"]).total_seconds() / r["period_s"] + 1
        return float(min(1.0, r["n_obs"] / due))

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
        points = [[words.shown(Value(x["key"], form=form), self.lang), float(f"{x['mean']:.6g}")] for x in kept]
        line = {"series_id": one.id, "name": self._bars(one, period, total), "unit": one.row["unit"], "points": points}
        few = [words.shown(Value(x["key"], form=form), self.lang) for x in kept if x["thin"]]  # drawn, but not ranked
        line["few_values"] = few
        chart = {"type": "chart", "kind": "bars", "series": [line], "category": period,
                 "from": None, "to": None}  # fmt: skip
        return chart, f"{'total' if total else 'mean'}_by_{period}"

    def _usual(self, one: One, first: dt.date, last: dt.date) -> tuple[Row, str]:
        """A time against the same days of the other years."""
        if (last - first).days > 365:
            raise Wrong("usual takes a year at most")
        rows = compute.against_years(one.frame, first, last, one.sums)
        this = next((r for r in rows if r["key"] == first.year), None)
        others = [r for r in rows if r is not this and not r["thin"]]
        values = {}
        if this and not this["thin"]:
            values["this"] = Value(this["mean"], one.unit)
        if values and this and len(others) >= 3:
            usual = sum(r["mean"] for r in others) / len(others)
            top, low = max(others, key=lambda r: r["mean"]), min(others, key=lambda r: r["mean"])
            values |= {
                "usual": Value(usual, one.unit), "difference": Value(this["mean"] - usual, one.unit),
                "record": Value(top["mean"], one.unit), "record_year": Value(top["key"], form="year"),
                "least": Value(low["mean"], one.unit), "least_year": Value(low["key"], form="year"),
                "other_years": Value(len(others)), "years_that_were_lower": Value(sum(r["mean"] < this["mean"] for r in others)),
                "first_year": Value(min(r["key"] for r in others), form="year"),
                "last_year": Value(max(r["key"] for r in others), form="year"),
            }  # fmt: skip
        self._add(Result(one.title, one.about, values, hidden=not one.open))
        how = f"{'total' if one.sums else 'mean'}_usual"
        points = [[str(r["key"]), float(f"{r['mean']:.6g}")] for r in rows]
        line = {"series_id": one.id, "name": f"{one.title}: {_BARS[how][self.lang == 'sl']}", "unit": one.row["unit"],
                "points": points, "few_values": [str(r["key"]) for r in rows if r["thin"]]}  # fmt: skip
        return {"type": "chart", "kind": "bars", "series": [line], "category": "year", "from": None, "to": None}, how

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
            days = ("dan" if self.lang == "sl" else "day") if c["lag"] == 1 else days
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

    def _gaps(self, ones: Sequence[One], lo: dt.datetime, hi: dt.datetime) -> Row:
        """Of each series; before its first value nothing is missing."""
        rows, more = [], 0
        for one in ones:
            start = max(lo, one.row["first_ts"] or lo).astimezone(dt.UTC)
            step = max(self._step(one), pd.Timedelta(hours=1)) if "n" in one.frame else self._step(one)
            # a series that stops has no gap there: it is told from when there is nothing
            last = one.frame["ts"].iloc[-1] if len(one.frame) else None
            g = compute.gaps(one.frame["ts"], step, pd.Timestamp(start), last, 10) if last is not None else {}
            values = {}
            if g:
                values = {"gaps_count": Value(g["count"]), "missing_share": Value(g["missing_share"], form="share")}
                if g["longest"]:
                    values["longest"] = Value(g["longest"][0]["hours"], "h")
                    values["longest_from"] = Value(g["longest"][0]["from"].to_pydatetime(), form="time")
            if last is not None and pd.Timestamp(hi) - last > max(2 * step, pd.Timedelta(hours=3)):
                values["no_values_since"] = Value(last.to_pydatetime(), form="time")
            self._add(Result(one.title, one.about, values, hidden=not one.open))
            holes = g.get("longest", [])[: 10 if len(ones) == 1 else 5]
            rows += [[one.title, self._when(h["from"]), self._when(h["to"]), h["hours"]] for h in holes]
            more += max(0, g.get("count", 0) - len(holes))
        columns = self._heads("series", "from", "to", "length", units={"length": "h"})
        return {"type": "table", "columns": columns, "rows": rows, "more": more}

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
        self.period = (lo.astimezone(ZONE).date(), (hi - dt.timedelta(microseconds=1)).astimezone(ZONE).date())
        self.days |= {*self.period}
        items = [
            {"source": s["name"], "title": s["title"] or s["name"], "publisher": s["publisher"], "licence": _short(s["licence"]), "licence_url": s["licence_url"],
             "quantity": None, "unit": None, "from": lo.isoformat(), "to": hi.isoformat(),
             "n": sum(r["n"] for r in rows if r["source_id"] == i), "missing": None}
            for i, s in by_id.items() if any(r["source_id"] == i for r in rows)
        ]  # fmt: skip
        self.blocks.append({"type": "method", "items": items, "how": "events"})
        return {"results": found, "only_public_events": True, "shown_on_the_page": ["table"]}
