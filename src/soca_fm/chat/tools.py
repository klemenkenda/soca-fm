"""What the model may choose (D-205), run on our server with the rights of the person who asks.

    desk = Desk(conn, access, "sl")
    told = desk.run("analyse", {"kind": "summary", "series_ids": [12]})     # what goes back to the model
    desk.results, desk.blocks, desk.links                                   # what our page shows

Every search is made with the rights of the person (D-209), and what anybody may see is told as it is. What only the person
sees is told as a made-up number of a series, with its source and quantity, or of a place; its real number, its place and its
values never. A made-up number stays closed whatever is behind it: what lies around a closed place would tell where it is.
A result made of many series is closed when one of them is. Sources for admins only are left out for everybody, admins too:
a language model reads the answers (as for tokens, D-202). Nothing here writes.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import json
import math
import re
from collections.abc import Callable, Sequence
from typing import Annotated, Any, Literal
from zoneinfo import ZoneInfo

import pandas as pd
import psycopg
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from soca_fm import admins_only, basin
from soca_fm.auth.access import Access
from soca_fm.registry.doubtful import NOT_COMPARED
from soca_fm.registry.series_names import SAYS_LITTLE, slovenian
from soca_fm.store import read
from soca_fm.store.existing import existing
from soca_fm.store.queries import dashboards, events, registry

from . import accuracy, compute, notes, quantities, rain, registers, running, states, whatif, words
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
MADE_UP_PLACE = 2_100_000_000  # and above this one for closed places
OWN_BOARDS = 12  # links to dashboards that are not public
SHUT = "open_to_this_person_but_not_shown_to_you"
KINDS = (
    "measured",
    "reading",
    "derived",
    "statistic",
    "satellite",
    "model",
    "metadata",
)  # the first there is, is compared
AROUND_SHUT = 25.0  # km: a closed place is never told to be nearer to a public one than this
ON_RIVER = "on this river or within 25 km of it: which of the two is not known, so do not say that they are on it"
OF_PLACES = ("place", "near", "within", "first_place", "then_place")  # arguments that are numbers of places
_WRITTEN = {"Cel": "°C", "deg": "°", "1": ""}


_HEADS = {
    "what": ("What", "Kaj"), "value": ("Value", "Vrednost"), "unit": ("Unit", "Enota"), "time": ("Time", "Čas"),
    "from": ("From", "Od"), "to": ("To", "Do"), "length": ("Length", "Trajanje"), "type": ("Type", "Vrsta"),
    "count": ("Number", "Število"), "series": ("Series", "Niz"), "level": ("Level", "Stopnja"), "since": ("Since", "Od"),
    "source": ("Source", "Vir"), "place": ("Place", "Kraj"), "missing": ("Missing", "Manjka"), "reason": ("Reason", "Razlog"),
    "power": ("Power", "Moč"), "distance": ("Distance", "Oddaljenost"),
    "forecast": ("Forecast", "Napoved"), "ahead": ("How far ahead", "Koliko naprej"),
    "problem": ("Problem", "Težava"), "machine": ("Machine", "Stroj"), "job": ("Job", "Opravilo"),
    "state": ("State", "Stanje"), "last_ok": ("Last good run", "Zadnjič uspešno"),
    "limits": ("Limits of this result", "Omejitve tega izračuna"),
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
    place or near gives the stations on it; those not shown to you are on it or within 25 km of it. Without a quantity, near says what is measured around."""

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


Kind = Literal["measured", "reading", "derived", "statistic", "satellite", "model", "metadata", "forecast"]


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
    kind: Kind | None = None


class Distribution(Args):
    """How the values of one quantity lie over all places that have it, now or at one time, in one call: the range (min, max),
    the quarters (q1, median, q3), the number of places, the most common values, and a histogram on the page. For "in what
    range are", "how are they spread", "draw the distribution". quantity in any words. at: a day and time of Ljubljana,
    2026-01-31T14:00; without it the newest values. near and km: only around a place. kind: only when the person names one
    (measured, model, forecast ...); without it measured values, if there are any."""

    quantity: Word
    at: dt.datetime | None = None
    water: Literal["rivers", "lakes", "springs", "groundwater", "sea", "all"] | None = None
    source: Code | None = None
    near: Number | None = None
    km: Km = 25
    kind: Kind | None = None


class Latest(Args):
    """The newest value of up to 20 series; of a forecast the value for now."""

    series_ids: Annotated[list[Number], Field(min_length=1, max_length=20)]


class Analyse(Args):
    """One analysis of 1 to 6 series between two days (both included; without them the last 30 days).

    summary: number of values, mean, lowest, highest, newest, with a chart. compare: the same for 2 to 6, and the
    difference of the first two at the same times. by: the means of each hour, weekday, month (of the calendar), year or
    single month (each_month), and which is highest and lowest. trend: change per year. correlation: how alike two series
    go and by how many hours or days the second follows the first. extremes: the highest (or lowest) days. gaps: where
    values are missing, of 1 to 6 series in one call.
    usual: was it wetter, warmer, higher than usual: the time from first_day to last_day (a year at most) against the same
    days of all other years, of one series with a long history.
    first_hour, last_hour: only with summary and compare, for one part of one day or one night, in local time: from
    first_hour of first_day until last_hour of last_day. A morning: 6 and 10 of the same day. The night from 10 to 11 May:
    first_day 10 May, first_hour 22, last_day 11 May, last_hour 6. For the same hours of many days: by with period hour."""

    kind: Literal["summary", "compare", "by", "trend", "correlation", "extremes", "gaps", "usual"]
    series_ids: Annotated[list[Number], Field(min_length=1, max_length=6)]
    first_day: dt.date | None = None
    last_day: dt.date | None = None
    period: Literal["hour", "weekday", "month", "year", "each_month"] = "month"
    lowest: bool = False
    first_hour: Annotated[int, Field(ge=0, le=23)] | None = None
    last_hour: Annotated[int, Field(ge=1, le=24)] | None = None


class Events(Args):
    """How many events there were (earthquakes, roadworks, interventions, outages ...), by type."""

    type: Code | None = None
    within: Number | None = None
    first_day: dt.date | None = None
    last_day: dt.date | None = None


TOOLS: dict[str, type[BaseModel]] = {
    "find": Find,
    "series_of": SeriesOf,
    "latest": Latest,
    "analyse": Analyse,
    "pair": Pair,
    "ranking": Ranking,
    "distribution": Distribution,
    "events": Events,
    "alerts": states.Alerts,
    "missing": states.Missing,
    "objects": registers.Objects,
    "scenarios": whatif.Scenarios,
    "accuracy": accuracy.Accuracy,
    "jobs": running.Jobs,
}
_RUNNING, _POLLED = ":tp_12h_acc", ":rr_val"  # ARSO's live rain: the running total, and the last interval at each poll
_COUNTED = r"\{(vehicles|bicycles|persons)\}(/\{?interval\}?)?"  # the unit of what was counted in each interval
# (kind, how many series at least, how many at most)
_COUNT = {"by": (1, 1), "trend": (1, 1), "correlation": (2, 2), "extremes": (1, 1), "compare": (2, 6), "usual": (1, 1)}


@dataclasses.dataclass
class One:
    """A series of an analysis, as the person sees it; ``open``: the model may be told of it."""

    row: Row
    open: bool
    title: str  # as the person may know it: also a place that is not public
    about: str  # as anybody may, for the model; of a closed series its quantity and source
    frame: pd.DataFrame = dataclasses.field(default_factory=pd.DataFrame)
    issued: dt.datetime | None = None  # of a forecast: when its newest run was made
    until: dt.datetime | None = None  # and how far it reaches
    number: int = 0  # as the model knows it
    fell: rain.Rain | None = None  # by a running total

    @property
    def id(self) -> int:
        return int(self.row["series_id"])

    @property
    def unit(self) -> str:
        return unit(self.row["unit"])

    @property
    def forecast(self) -> bool:
        return bool(self.row["kind"] == "forecast")

    @property
    def sums(self) -> bool:
        return bool(self.row["statistic"] == "sum")

    @property
    def running(self) -> bool:
        """Is it ARSO's total of rain, which begins anew at 06 and 18 UTC? A mean or a highest value of it says nothing."""
        return str(self.row["key"]).endswith(_RUNNING)

    @property
    def adds(self) -> bool:
        """Do its values add up to a total: amounts, and what was counted in each interval; not a rate in an hour or a stock."""
        return self.sums or bool(re.fullmatch(_COUNTED, str(self.row["unit"] or "")))


class Desk:
    """One question's work: what was found and computed, kept for the answer."""

    def __init__(self, conn: Conn, access: Access, lang: str, now: dt.datetime | None = None) -> None:
        self.conn, self.lang = conn, lang
        self.now = now or dt.datetime.now(dt.UTC)
        self.nobody = Access.anonymous()
        shut = conn.execute("SELECT source_id FROM source WHERE name = ANY(%s)", [list(admins_only.NAMES)]).fetchall()
        out = frozenset(int(r[0]) for r in shut)
        self.access = dataclasses.replace(
            access.without_areas(),
            left_out=access.left_out | out,
            restricted_sources=access.restricted_sources - out,
            internal_sources=access.internal_sources - out,
        )
        self.results: dict[str, Result] = {}
        self.blocks: list[Row] = []
        self.links: dict[str, str] = {}  # path -> title on our page
        self.own_boards: dict[
            str, str
        ] = {}  # the same of dashboards that are not public: our server adds them, the model is told nothing
        self.most_boards = OWN_BOARDS
        # sentences of ours that go below the answer, but not when its words already have what the pattern finds
        self.notes: list[tuple[re.Pattern[str] | None, str]] = []
        self.names: list[str] = []  # what was told: numbers in them may stand in the words
        # that were told, or that anybody knows who knows today: they may stand in the words
        self.days: set[dt.date] = words.days_near(self.now.astimezone(ZONE).date())
        self.parts: list[tuple[frozenset[str], int, int]] = []  # which results which blocks show
        self.about: list[tuple[int, str, str, bool]] = []  # (block, note of our pages, source, may the model be told)
        self._noting: list[tuple[str, str, bool]] = []  # the same of the tool that runs
        self._hinted: set[str] = set()  # notes that the model was told
        self.counts: set[str] = set()  # numbers of things and distances that were told
        self.none_open = False  # nothing of a quantity asked for is open to this person
        self.listed: list[int] = []  # series found last that still get values, as the model knows them
        self.short: dict[str, tuple[dt.date, dt.date]] = {}  # series whose values do not fill the time asked about
        self.period: tuple[dt.date, dt.date] | None = None  # of the last analysis
        self.hours: tuple[dt.datetime, dt.datetime] | None = None  # the same, when it was of a part of a day
        self.whole_days: set[str] = set()  # results over whole days, which say nothing of a part of one
        self.hours_tried = False  # a part of a day was asked of a tool, with or without success
        self.gone: dict[str, dt.date] = {}  # places that have ended, of what was read
        self.gone_shut: dict[str, dt.date] = {}  # and those of closed series, which the model is not told
        self._names_there: dict[
            tuple[int, str, str], bool
        ] = {}  # (place, quantity, source): has it several names there?
        self._stands_for: dict[int, int] = {}  # made-up number -> the closed series
        self._places_for: dict[int, int] = {}  # made-up number -> the closed place
        self._shut_titles: set[str] = set()  # of closed series that were read: what the model cannot say of them, we do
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
                "distribution": self.distribution,
                "alerts": lambda a: states.alerts(self, a), "missing": lambda a: states.missing(self, a),
                "objects": lambda a: registers.objects(self, a), "scenarios": lambda a: whatif.scenarios(self, a),
                "accuracy": lambda a: accuracy.accuracy(self, a), "jobs": lambda a: running.jobs(self, a),
            }  # fmt: skip
            keys, start = set(self.results), len(self.blocks)
            self._noting = []
            told_ = steps[name](given)
            if len(self.blocks) > start:
                self.about += [(len(self.blocks) - 1, *x) for x in dict.fromkeys(self._noting)]
                self.parts.append((frozenset(set(self.results) - keys), start, len(self.blocks)))
            return {**told_, **self._hints()}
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
        return [self.blocks[i] for i in self._shown(used)]

    def _shown(self, used: set[str]) -> list[int]:
        if not used:
            return list(range(len(self.blocks)))
        return [i for keys, start, end in self.parts if not keys or keys & used for i in range(start, end)]

    def noted(self, used: set[str]) -> dict[str, tuple[str, bool]]:
        """The notes of our pages about the data of the answer: code -> (source, may the model be told)."""
        there = set(self._shown(used))
        out: dict[str, tuple[str, bool]] = {}
        for block, code, source, is_open in self.about:
            if block in there:
                out[code] = source, is_open and out.get(code, (source, True))[1]
        return out

    def _note(self, source: str, is_open: bool, key: str | None = None, first: dt.datetime | None = None) -> None:
        """Values of this source were read, from ``first`` on; called before the block that shows them all is there."""
        if code := notes.code_of(source, key, first):
            self._noting.append((code, source, is_open))

    def _hints(self) -> Row:
        """What the model has to know of the data just read, each note once. Of closed data nothing."""
        new = {code for _, code, _, is_open in self.about if is_open} - self._hinted
        self._hinted |= new
        said = {code: notes.text(code, "en") for code in sorted(new)}
        if not said:
            return {}
        return {
            "what_to_know_of_these_data": {
                "already_shown_below_your_answer": "do not write it, not in other words either",
                **said,
            }
        }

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
            if row["quantity"] in SAYS_LITTLE or self._several(row):
                what = slovenian(row["name"]) or f"{what} ({row['name']})"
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

    def ended(self, *places: int | None, read: bool = True, shut: bool = False) -> dict[int, str]:
        """Which of these places have ended (D-194), and the day, as the model may be told: only of public places.
        ``read``: the answer is about them, so it has to say it. ``shut``: those that the person sees, for our words."""
        who = self.access if shut else self.nobody
        rows = self.conn.execute(
            "SELECT e.entity_id, e.valid_to, e.name FROM entity e "
            f"WHERE e.entity_id = ANY(%s) AND NOT ({existing('e')}) AND {who.clause('e.access_class')}",
            [[p for p in places if p is not None]],
        ).fetchall()
        if shut:
            self.gone_shut |= {str(name or number): day for number, day, name in rows}
            return {}
        for number, day, name in rows:
            if read:
                self.gone[str(name or number)] = day
            self.days.add(day)
        return {int(i): day.isoformat() for i, day, _ in rows}

    def _with_ended(self, out: Row, ones: Sequence[One]) -> Row:
        """The answer of a tool, with those of its public series whose place has ended."""
        days = self.ended(*(o.row["entity_id"] for o in ones if o.open))
        self.ended(*(o.row["entity_id"] for o in ones if not o.open), shut=True)
        gone = [
            {"series_id": o.id, "place_ended": days[o.row["entity_id"]]}
            for o in ones
            if o.open and o.row["entity_id"] in days
        ]
        return {**out, "of_places_that_ended": gone} if gone else out

    def _source_links(self, name: str) -> str:
        return self._link(f"/catalogue/sources/{name}", str(self._sources[name]["title"] or name))

    def _add(self, result: Result, place: str | None = None, titled: bool = True) -> str:
        """``place``: its name, which stands in the words by a place holder when the result is closed. ``titled``: so does the
        title; not where it is only that of our page, as "Alerts"."""
        key = f"r{len(self.results) + 1}"
        if result.hidden:
            names = {"what": result.title if titled else None, "place": place}
            texts = {k: Value(v, form="text") for k, v in names.items() if v}
            result = dataclasses.replace(result, values={**texts, **result.values})
        self.results[key] = result
        return key

    def _days(
        self, first: dt.date | None, last: dt.date | None, ahead: dt.datetime | None = None
    ) -> tuple[dt.datetime, dt.datetime]:
        """The days as instants, the end not included and never after now; of forecasts not after ``ahead``, and from today."""
        today = self.now.astimezone(ZONE).date()
        if ahead is not None and ahead > self.now:
            first = first or min(today, last or today)
            last = min(last or dt.date.max, ahead.astimezone(ZONE).date())
            if first > last:
                raise Wrong("the forecast does not reach these days")
            ends = dt.datetime.combine(last + dt.timedelta(days=1), dt.time(), ZONE).astimezone(dt.UTC)
            return dt.datetime.combine(first, dt.time(), ZONE).astimezone(dt.UTC), ends
        last = min(last or today, today)
        first = first or last - SPAN
        if first > last:
            raise Wrong("first_day is after last_day, or in the future")
        lo = dt.datetime.combine(max(first, dt.date(1850, 1, 1)), dt.time(), ZONE).astimezone(dt.UTC)
        return lo, min(dt.datetime.combine(last + dt.timedelta(days=1), dt.time(), ZONE).astimezone(dt.UTC), self.now)

    def outside(self, series_id: int) -> int:
        """The number of a series as the model gets it: of a public one its own, else a made-up one."""
        return series_id if self.open_too(series_id) else self._made_up(series_id)

    def open_too(self, series_id: int) -> bool:
        """Is it a public series, which has a made-up number only beside closed ones?"""
        seen = registry.series_one(self.conn, self.nobody, series_id=series_id)
        return seen is not None and self._open(seen)

    def _made_up(self, series_id: int) -> int:
        for number, real in self._stands_for.items():
            if real == series_id:
                return number
        number = MADE_UP + 1 + len(self._stands_for)
        self._stands_for[number] = series_id
        return number

    def _again(self, series_id: int) -> int:
        """A new made-up number, also of a series that has one: in a ranking the old one would tell which place is first."""
        number = MADE_UP + 1 + len(self._stands_for)
        self._stands_for[number] = series_id
        return number

    def _public(self, places: Sequence[int]) -> set[int]:
        """Those of these places that anybody may see."""
        rows = self.conn.execute(
            f"SELECT e.entity_id FROM entity e WHERE e.entity_id = ANY(%s) AND {self.nobody.clause('e.access_class')}",
            [list(places)],
        ).fetchall()
        return {int(i) for (i,) in rows}

    def outside_place(self, place: int) -> int:
        """The number of a place as the model gets it."""
        if place in self._places_for or self._public([place]):
            return place
        for number, real in self._places_for.items():
            if real == place:
                return number
        number = MADE_UP_PLACE + 1 + len(self._places_for)
        self._places_for[number] = place
        return number

    def _place(self, number: int) -> tuple[int, bool]:
        """(the real number, is it closed?) of a place that the model names."""
        real = self._places_for.get(number, number)
        return real, real != number or not self._public([real])

    def ours(self, args: Any) -> Any:
        """The arguments of a tool with the real numbers, to be kept here."""
        return self._numbers(args, lambda i: self._stands_for.get(i, i), lambda i: self._places_for.get(i, i))

    def theirs(self, args: Any) -> Any:
        """Kept arguments as they may leave now."""
        return self._numbers(args, self.outside, self.outside_place)

    @staticmethod
    def _numbers(args: Any, series: Callable[[int], int], place: Callable[[int], int]) -> Any:
        if not isinstance(args, dict):
            return args
        out = {k: place(v) if k in OF_PLACES and isinstance(v, int) else v for k, v in args.items()}
        if isinstance(ids := args.get("series_ids"), list):
            out["series_ids"] = [series(int(i)) for i in ids]
        return out

    def path(self, told: str) -> str:
        """A path that the model gives back, as our page needs it."""
        m = re.fullmatch(r"/(series|entities)/(\d{1,10})", told)
        real = (self._stands_for if m[1] == "series" else self._places_for).get(int(m[2])) if m else None
        return f"/{m[1]}/{real}" if m and real else told

    def _one(self, number: int) -> One:
        series_id = self._stands_for.get(number, number)
        seen = registry.series_one(self.conn, self.nobody, series_id=series_id) if number == series_id else None
        is_open = seen is not None and self._open(seen)
        mine = registry.series_one(self.conn, self.access, series_id=series_id)
        row = seen if is_open else mine
        # a closed series called by its real number was not told by us: that it exists is not confirmed
        if row is None or row["source"] not in self._sources or (not is_open and number == series_id):
            raise Wrong(f"series {number} is not there")
        title = self._title(mine or row)
        self._link(f"/series/{series_id}", title)
        about = self._title(row) if is_open else self._kept(row)
        one = One(row, is_open, title, about, number=number)
        if one.forecast:
            one.issued, one.until = self._run(series_id)
            said = "napoved" if self.lang == "sl" else "forecast"
            if one.issued:
                said += f", {'izdana' if self.lang == 'sl' else 'issued'} {self._when(one.issued)}"
            one.title, one.about = f"{title} ({said})", f"{about} ({said if is_open else 'forecast'})"
        if not is_open:
            self._shut_titles.add(one.title)
        return one

    def _kept(self, row: Row) -> str:
        """What the model is told of a closed series."""
        return f"{row['quantity'] or 'no quantity'} ({row['source']})"

    def _run(self, series_id: int) -> tuple[dt.datetime | None, dt.datetime | None]:
        """When the newest forecast of a series was made, and until when it reaches."""
        row = self.conn.execute(
            "SELECT r.issue_time, (SELECT max(v.valid_ts) FROM forecast_value v WHERE v.run_id = r.run_id AND v.series_id = %(id)s) "
            "FROM forecast_run r WHERE r.scenario_run_id IS NULL AND r.status = 'done' AND EXISTS (SELECT FROM forecast_value v "
            "WHERE v.run_id = r.run_id AND v.series_id = %(id)s) ORDER BY r.issue_time DESC LIMIT 1",
            {"id": series_id},
        ).fetchone()
        return (row[0], row[1]) if row else (None, None)

    # ------------------------------------------------------------------ find
    def find(self, a: Find) -> Row:
        """What has the words of the text as they are; of a kind that has none, what has them with other endings."""
        parts = [w for w in re.split(r"\W+", a.text.casefold()) if len(w) > 1] or [a.text.casefold()]
        all_boards = len(parts) == 1 and parts[0].startswith(("dashboard", "plošč"))
        codes = quantities.match(a.text, self._quantities)
        codes += [c for c in quantities.ALSO.get(codes[0], ()) if c in self._quantities] if codes else []
        # beside one that is open, another of which nothing is open is not worth a word
        codes = [c for c in codes if self._has(c)] or codes

        def fits(rows: Sequence[Row], *of: str) -> list[Row]:
            texts = [" ".join(str(r[k]) for k in of if r.get(k)) for r in rows]
            exact = [r for r, text in zip(rows, texts, strict=True) if all(w in text.casefold() for w in parts)]
            return exact or [r for r, text in zip(rows, texts, strict=True) if quantities.alike(a.text, text)]

        pages = [
            {"path": p.path, "title": p.title(self.lang), "about": p.about(self.lang),
             "all": f"{p.title_en} {p.title_sl} {p.about_en} {p.about_sl} {p.words}"}
            for p in PAGES if p.least is None or self.access.has_role(p.least)
        ]  # fmt: skip
        every = dashboards.dashboards(self.conn, self.access)
        public = {d["slug"] for d in dashboards.dashboards(self.conn, self.nobody)}
        boards = [
            {**d, "about": d["spec"].get(f"about_{self.lang}") or d["spec"].get("about_en"),
             "all": f"{d['spec'].get('about_en') or ''} {d['spec'].get('about_sl') or ''}"}
            for d in every if not admins_only.named(json.dumps(d, default=str))
        ]  # fmt: skip
        shut = [d for d in boards if d["slug"] not in public]
        self.most_boards = OWN_BOARDS if all_boards else 3
        for d in shut if all_boards else fits(shut, "title_en", "title_sl", "slug"):
            self.own_boards[f"/dashboards/{d['slug']}"] = self._board(d)
        boards = [d for d in boards if d["slug"] in public]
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
            return {"name": s["name"], SHUT: True, "path": self._source_links(s["name"])}
        return {"name": s["name"], "title": self._tell(s["title"]), "series": self._count(s["n_series"]),
                "licence": self._tell(str(s["licence"] or "")), "path": self._source_links(s["name"])}  # fmt: skip

    def _measured_by(self, code: str) -> Row:
        """A quantity, with the sources that have most series of it."""
        rows = self.conn.execute(
            "SELECT so.name, count(*), array_agg(DISTINCT s.kind) FROM series s JOIN source so USING (source_id) "
            "JOIN quantity q USING (quantity_id) "
            f"WHERE q.code = %s AND {self.access.clause('s.access_class', 's.source_id')} GROUP BY 1 ORDER BY 2 DESC, 1",
            [code],
        ).fetchall()
        sources = [self._sources[name] for name, *_ in rows if name in self._sources][:5]
        kinds = sorted({k for name, _, of in rows if name in self._sources for k in of})
        few = [{k: v for k, v in self._source(s).items() if k != "series"} for s in sources]
        if not few:
            return {"code": code, "name": self._tell(self._name(self._quantities[code])), "no_series": self._none(code)}
        return {"code": code, "name": self._tell(self._name(self._quantities[code])), "sources": few, "kinds": kinds}

    def _none(self, code: str) -> str:
        """The same words whether there are none or only closed ones. That the site also holds closed data is not told here:
        the model made "closed data of this quantity" of it. Our server adds it to the answer (``worker.finish``)."""
        self.none_open = True
        return f"no series of {code} is open to this person. Do not look further; say this and no more: not why, and not that the site has none"

    def _none_measured(self, code: str) -> str:
        """As ``_none``, where the person sees only models or forecasts of it."""
        self.none_open = True
        return f"no measured series of {code} is open to this person: say so in these words, and never that none is measured or that there are no values"

    def _has(self, code: str) -> bool:
        """Is there any series of it that this person may see?"""
        row = self.conn.execute(
            "SELECT EXISTS (SELECT FROM series s JOIN quantity q USING (quantity_id) JOIN source so USING (source_id) "
            f"WHERE q.code = %s AND {self.access.clause('s.access_class', 's.source_id')} AND so.name = ANY(%s))",
            [code, list(self._sources)],
        ).fetchone()
        return bool(row and row[0])

    def _places(self, text: str) -> list[Row]:
        """Places of a name: towns and rivers of just this name, then what has values now, then what had, then the rest. Of
        a closed one the model gets a made-up number and what is measured, not its name."""
        rows = registry.entities(self.conn, self.access, q=text, best=True, limit=LOOKED)
        apart = re.split(r"\W+", text)
        if not rows and 1 < len(apart) <= 3 and all(len(w) > 2 and w.isalpha() for w in apart):  # "Soča Solkan"
            for w in apart:
                rows += registry.entities(self.conn, self.access, q=w, best=True, limit=LOOKED // 3)
        rows = list({e["entity_id"]: e for e in rows if e["name"]}.values())
        untold = registers.untold(self, [e["entity_id"] for e in rows])
        rows = [e for e in rows if e["entity_id"] not in untold]
        public = self._public([e["entity_id"] for e in rows])
        seen = self._measured([e["entity_id"] for e in rows])
        mine = self._measured([e["entity_id"] for e in rows], self.access)

        def order(e: Row) -> int:
            if e["type"] in ("settlement", "municipality", "watercourse", "water_body"):
                return 0 if e["name"].casefold() == text.casefold() else 3
            return 4 if e["entity_id"] not in mine else 1 if self._live(mine[e["entity_id"]][1]) else 2

        out = []
        for e in sorted(rows, key=order)[: EACH + 1]:
            others = [
                c for c in mine.get(e["entity_id"], ([], None))[0] if c not in seen.get(e["entity_id"], ([], None))[0]
            ]
            if e["entity_id"] not in public:
                self._link(f"/entities/{e['entity_id']}", e["name"])
                number = self.outside_place(e["entity_id"])
                every = mine.get(e["entity_id"], ([], None))[0]
                out.append({"place": number, SHUT: True, "path": f"/entities/{number}", "measures": every[:EACH]})
                continue
            row = {"place": e["entity_id"], "type": e["type"], "name": self._tell(e["name"]),
                   "path": self._link(f"/entities/{e['entity_id']}", e["name"])}  # fmt: skip
            if e["entity_id"] in seen:
                codes, last = seen[e["entity_id"]]
                row |= {"measures": codes[:EACH], "newest_value": self._day(last)}
            if others:
                row["also_measures_" + SHUT] = others[:EACH]
            out.append(row)
        return out

    def _measured(
        self, places: Sequence[int], access: Access | None = None
    ) -> dict[int, tuple[list[str], dt.datetime | None]]:
        """What series there are at each of these places, and until when: the public ones, or those that ``access`` gives."""
        who = access or self.nobody
        rows = self.conn.execute(
            "SELECT s.entity_id, array_agg(DISTINCT q.code ORDER BY q.code), max(s.last_ts) "
            "FROM series s JOIN quantity q USING (quantity_id) JOIN source so USING (source_id) "
            f"WHERE s.entity_id = ANY(%s) AND {who.clause('s.access_class', 's.source_id')} "
            f"AND {who.clause('so.access_class', 'so.source_id')} AND so.name = ANY(%s) GROUP BY 1",
            [list(places), list(self._sources)],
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
        place, shut = self._place(a.place) if a.place is not None else (None, False)
        near, near_shut = self._place(a.near) if a.near is not None else (None, False)
        far: dict[int | None, float | None] = {place: None}
        asked = a.km
        if near is not None or place is not None:
            a = a.model_copy(update={"km": self._reach(int(near or place or 0), a.km, code)})
            self._count(a.km)
            out |= self._wider(a.km, asked)
        if near is not None:
            if code is None:
                return {**out, **self._around(near, a.km, near_shut)}
            far, shut = {**self._stations(near, code, a.km)}, near_shut
        elif place is None and a.source is None:
            raise Wrong(
                "name a place or a source, or near with a quantity; ranking and distribution compare all places"
            )
        rows, closed = self._rows(far, a.source, code, shut)
        if place is not None and near is None and a.source is None and not rows and not closed:
            if _middle(self.conn, self.access, place) is None:
                return {"nothing": "no series there"}
            here = self._measured([place], self.access).get(place)
            if here:
                out["this_place_measures_only"] = here[0]
            if code is None:
                return {**out, **self._around(place, a.km, shut)}
            out["not_at_this_place"] = "these are the nearest"
            far = {**self._stations(place, code, a.km)}
            rows, closed = self._rows(far, None, code, shut)
        if closed and (near is not None or "not_at_this_place" in out) and self._river(int(near or place or 0)):
            out["those_not_shown_to_you_are"] = ON_RIVER
        listed = [(self._live(r["last_ts"]), r, True) for r in rows] + [
            (self._live(r["last_ts"]), r, False) for r in closed
        ]
        listed.sort(key=lambda x: (not x[0], x[1]["kind"] == "forecast", far.get(x[1]["entity_id"]) or 0.0))
        waters = self._waters([r["entity_id"] for r in rows if r["entity_id"] is not None])
        shown_ = [
            {
                **(self._series(r) if is_open else self._closed(r)),
                **(self._in_water(waters, r["entity_id"]) if is_open else {}),
                **(self._far(far.get(r["entity_id"])) if is_open else {}),
            }
            for _, r, is_open in listed[:SERIES_SHOWN]
        ]
        if live_ones := [s["series_id"] for (live, *_), s in zip(listed, shown_, strict=False) if live]:
            self.listed = live_ones
        out["series"] = shown_
        if len(listed) > SERIES_SHOWN:
            out["more"] = "not all are shown: name also the quantity; ranking and distribution read all places at once"
            if code is None and a.source is not None:
                out["the_source_has"] = self._codes_of(a.source)
        if gone := self.ended(place):
            out["place_ended"] = gone[int(place or 0)]
        if listed:
            self._count(len({r["entity_id"] for _, r, is_open in listed if is_open}))
            return out
        looked = near if near is not None else place
        if looked is not None and _middle(self.conn, self.access, looked) is not None:
            return {**out, **self._around(looked, a.km, near_shut or shut), "nothing": f"no {code} within {a.km:g} km"}
        return {"nothing": "no series there; near with a quantity finds stations around a place"}

    def _codes_of(self, source: str) -> list[str]:
        """What is measured in the series of a source that the person sees."""
        rows = self.conn.execute(
            "SELECT q.code FROM series s JOIN quantity q USING (quantity_id) JOIN source so USING (source_id) "
            f"WHERE so.name = %s AND {self.access.clause('s.access_class', 's.source_id')} GROUP BY 1 ORDER BY count(*) DESC, 1 LIMIT 60",
            [source],
        ).fetchall()
        return [str(c) for (c,) in rows]

    def _far(self, km: float | None) -> Row:
        return {} if km is None else {"km": self._count(round(km))}

    def _rows(
        self, places: dict[int | None, float | None], source: str | None, code: str | None, shut: bool = False
    ) -> tuple[list[Row], list[Row]]:
        """(series that anybody sees, those that only the person sees) of these places; ``None``: of all. What is at a
        closed place, or around one (``shut``), counts as closed: its place would tell where that one is."""
        rows: list[Row] = []
        closed: list[Row] = []
        public = self._public([p for p in places if p is not None])
        for place in places:
            how: dict[str, Any] = {
                "source": source,
                "quantity": code,
                "entity": place,
                "limit": SERIES_SHOWN + 1,
                "of_existing": place is None,  # asked for by its number, an ended one still has its history
            }
            mine = registry.series(self.conn, self.access, **how)
            if not mine and place is None:  # single readings come only when they are asked for
                how["kind"] = "reading"
                mine = registry.series(self.conn, self.access, **how)
            seen: dict[int, Row] = {}
            if not shut and (place is None or place in public):
                seen = {r["series_id"]: r for r in registry.series(self.conn, self.nobody, **how) if self._open(r)}
            rows += seen.values()
            closed += [r for r in mine if r["series_id"] not in seen and r["source"] in self._sources]
        return rows, closed

    def _series(self, r: Row) -> Row:
        out = {
            "series_id": r["series_id"], "what": self._tell(self._title(r)), "quantity": r["quantity"],
            "unit": unit(r["unit"]), "source": r["source"], "statistic": r["statistic"], "step_s": r["period_s"],
            "kind": None if r["kind"] == "measured" else r["kind"],
            "first": self._day(r["first_ts"]), "last": self._day(r["last_ts"]),
            "path": self._link(f"/series/{r['series_id']}", self._title(r)),
        }  # fmt: skip
        if str(r["key"]).endswith(_RUNNING):
            out["use"] = "for how much rain fell, in hours or days: analyse with summary gives the amount"
        elif str(r["key"]).endswith(_POLLED):
            out["use"] = (
                "not for amounts: it misses rain between two readings; take the series of this place since 06 or 18 UTC"
            )
        return {k: v for k, v in out.items() if v not in (None, "")}

    def _closed(self, r: Row) -> Row:
        self._link(f"/series/{r['series_id']}", self._title(r))
        number = self._made_up(r["series_id"])
        return {
            "series_id": number,
            "quantity": r["quantity"],
            "source": r["source"],
            SHUT: True,
            "path": f"/series/{number}",
            **({"kind": r["kind"]} if r["kind"] != "measured" else {}),
        }

    def _reach(self, place: int, km: float, quantity: str | None = None) -> float:
        """The distance to look within. Where a closed place is around, not less than ``AROUND_SHUT``: that something is found
        within 1 km would tell where it is."""
        if km >= AROUND_SHUT or _middle(self.conn, self.access, place) is None:
            return km
        there = [e["entity_id"] for _, e in self._near(place, AROUND_SHUT, quantity)]
        measured = set(self._measured(there, self.access))
        return AROUND_SHUT if measured - self._public(there) else km

    @staticmethod
    def _wider(km: float, asked: float) -> Row:
        return {"searched_within_km": km} if km != asked else {}

    def _near(self, place: int, km: float, quantity: str | None = None) -> list[tuple[float, Row]]:
        """Existing places within ``km`` that the person sees, the nearest first."""
        got = _middle(self.conn, self.access, place)
        if got is None:
            raise Wrong("this place is not on the map")
        lon, lat = got
        up, side = km / 111.2, km / 77.0  # degrees at 46 N
        box = (lon - side, lat - up, lon + side, lat + up)
        # all of them before the nearest are taken: they come in the order of their numbers
        rows = registry.entities(self.conn, self.access, bbox=box, has_quantity=quantity, limit=5000)
        far = [(math.hypot((e["lon"] - lon) * 77, (e["lat"] - lat) * 111.2), e) for e in rows if e["lon"] is not None]
        return sorted(((d, e) for d, e in far if d <= km), key=lambda x: x[0])

    def _stations(self, place: int, quantity: str, km: float, of: int | None = None) -> dict[int, float | None]:
        """Where ``quantity`` is measured around a place, with the distance; of a river, the stations on it, those nearest
        to ``of`` first. Stations with values now come before those without. Where nothing closed is on a river, what is closed
        around it comes last, so that a closed one does not tell that it is on the river."""
        river = self._river(place)
        beside: list[int] = []
        if river:
            middle = _middle(self.conn, self.access, of or place)
            rows = self.conn.execute(
                "SELECT e.entity_id, ST_X(c.p), ST_Y(c.p) FROM entity e CROSS JOIN LATERAL (SELECT ST_PointOnSurface(e.geom) AS p) c "
                f"WHERE {existing('e')} AND {self.access.clause('e.access_class')} AND lower(e.attrs->>'water_body') = lower(%s) "
                "AND EXISTS (SELECT FROM series s JOIN quantity q USING (quantity_id) WHERE s.entity_id = e.entity_id AND q.code = %s "
                f"AND {self.access.clause('s.access_class', 's.source_id')})",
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
            beside = self._beside(river[1], quantity, [i for i, _ in far])
        else:
            far = [(int(e["entity_id"]), d) for d, e in self._near(place, km, quantity)]
        seen = self._measured([i for i, _ in far], self.access)
        far.sort(key=lambda x: (x[0] not in seen or not self._live(seen[x[0]][1]), x[1] or 0.0))
        return {**dict(far[:STATIONS]), **dict.fromkeys(beside, 1000.0)}

    def _river(self, place: int) -> tuple[str, str] | None:
        """The name and the simplified line of a place that is a river."""
        row = self.conn.execute(
            "SELECT e.name, ST_AsEWKT(ST_Simplify(e.geom, 0.005)) FROM entity e WHERE e.entity_id = %s "
            f"AND e.type = 'watercourse' AND {self.access.clause('e.access_class')}",
            [place],
        ).fetchone()
        return (str(row[0]), str(row[1])) if row and row[0] else None

    def _beside(self, line: str, quantity: str, on_it: Sequence[int]) -> list[int]:
        """Closed ones within 25 km of a river, a few, when none is on it."""
        rows = self.conn.execute(
            "SELECT DISTINCT e.entity_id, e.entity_id = ANY(%s) FROM series s JOIN quantity q USING (quantity_id) "
            f"JOIN entity e ON e.entity_id = s.entity_id WHERE q.code = %s AND {existing('e')} "
            f"AND {self.access.clause('e.access_class')} AND {self.access.clause('s.access_class', 's.source_id')} "
            f"AND NOT ({self.nobody.clause('e.access_class')} AND {self.nobody.clause('s.access_class', 's.source_id')}) "
            "AND (e.entity_id = ANY(%s) OR ST_DWithin(e.geom, %s::geometry, 0.22)) ORDER BY 2 DESC, 1 LIMIT 3",
            [list(on_it), quantity, list(on_it), line],
        ).fetchall()
        return [] if any(on for _, on in rows) else [int(i) for i, _ in rows]

    def _around(self, place: int, km: float, shut: bool = False) -> Row:
        """What is measured around a place, with the nearest station of each quantity; of what is closed only the quantity."""
        near = self._near(place, km)
        public = set() if shut else self._public([e["entity_id"] for _, e in near])
        seen = self._measured([e["entity_id"] for _, e in near if e["entity_id"] in public])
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
        mine = self._measured([e["entity_id"] for _, e in near], self.access)
        others = sorted({c for codes, _ in mine.values() for c in codes} - set(found))
        if not found and not others:
            return {"nothing": f"nothing is measured within {km:g} km of this place"}
        out: Row = {"measured_around": list(found.values())[:25], "how_to_go_on": "series_of with near and quantity"}
        return {**out, "also_around_" + SHUT: others[:40]} if others else out

    # ------------------------------------------------------------------ values
    def latest(self, a: Latest) -> Row:
        out, rows, used, ones = [], [], [], []
        for series_id in dict.fromkeys(a.series_ids):
            one = self._one(series_id)
            ones.append(one)
            x, at = self._now(one)
            values = {"last": Value(float(x), one.unit), "last_at": Value(at, form="time")} if x is not None else {}
            if one.issued and values:
                values["issued_at"] = Value(one.issued, form="time")
            out.append({"series_id": series_id, **self._told(self._result(one, values))})
            rows.append([one.title, x, one.unit, self._when(at)])
            used.append(self._item(one, at, at, 1 if x is not None else 0))
        columns = self._heads("what", "value", "unit", "time")
        self.blocks.append({"type": "table", "columns": columns, "rows": rows, "more": 0})
        self.blocks.append({"type": "method", "items": used, "how": "latest"})
        return self._with_ended({"results": out, "shown_on_the_page": ["table"]}, ones)

    def _result(self, one: One, values: dict[str, Value]) -> str:
        """A result about one series."""
        return self._add(Result(one.title, one.about, values, hidden=not one.open), one.row.get("place"))

    def _now(self, one: One) -> tuple[Any, Any]:
        """(value, time) that holds now: of a series that reaches into the future, such as a price, not the last one."""
        if not one.forecast:
            row = next(iter(registry.series_with_latest(self.conn, self.access, [one.id])), one.row)
            return row["latest_value"], row["latest_ts"]
        got = self._at([one.id], self.now, dt.timedelta(hours=6), dt.timedelta(hours=6)).get(one.id)
        return got or (None, None)

    def _at(
        self, ids: Sequence[int], at: dt.datetime, back: dt.timedelta, ahead: dt.timedelta = dt.timedelta(0)
    ) -> dict[int, tuple[float, dt.datetime]]:
        """The value of each series nearest to a time, from ``back`` before it to ``ahead`` after it."""
        frame = compute.clean(read.read_series(ids, at - back, at + ahead, access=self.access, conn=self.conn))
        if frame.empty:
            return {}
        frame = frame.assign(apart=(frame["ts"] - pd.Timestamp(at)).abs()).sort_values("apart", kind="stable")
        return {
            int(r.series_id): (float(r.value), r.ts.to_pydatetime())
            for r in frame.drop_duplicates("series_id").itertuples()
        }

    def _compared(self, a: Ranking | Distribution, code: str, at: dt.datetime | None = None) -> tuple[list[Row], Row]:
        """The newest value of a quantity, or that at a time, at each place: rows with ``x``, ``at`` and ``shut``, and what is
        said of them. Compared is what is alike: one unit and statistic, values of about the same time, and of each closed
        source, or of all public ones, one variable. Without rows, what is said is why."""
        if a.source is not None and a.source not in self._sources:
            raise Wrong("no such source")
        if not self._has(code):
            return [], {"nothing": self._none(code)}
        near, near_shut, wider = None, False, {}
        if a.near is not None:
            centre, near_shut = self._place(a.near)
            km = self._reach(centre, a.km, code)
            wider, a = self._wider(km, a.km), a.model_copy(update={"km": km})
            self._count(km)
            near = {e["entity_id"]: d for d, e in self._near(centre, a.km, code)}
        how: dict[str, Any] = {"source": a.source, "quantity": code, "limit": 5000, "latest": True, "of_existing": True}
        why: Row = {"nothing": "no values of it there"}
        for kind in [a.kind] if a.kind else KINDS:  # one after another: a model of a grid has thousands of places
            rows = [
                r for r in registry.series(self.conn, self.access, **how, kind=kind)
                if r["source"] in self._sources and r["entity_id"] is not None and r["key"] not in NOT_COMPARED and (near is None or r["entity_id"] in near)
            ]  # fmt: skip
            if not rows:
                continue
            public = set() if near_shut else self._public([r["entity_id"] for r in rows])
            for r in rows:
                # who may not see the place either gets no name of it, so nothing is closed for them
                r["shut"] = near_shut or not self._open(r) or (r["entity_id"] not in public and r["place"] is not None)
                r["km"] = None if near is None or r["shut"] else near[r["entity_id"]]
            rows, said = self._in_waters(rows, a.water)
            said |= wider
            if not rows:
                why = said
                continue
            fresh = self._fresh(rows, at, kind == "forecast")
            if not fresh:
                days = [r["last_ts"] for r in rows if r["last_ts"] and not r["shut"]]
                why = {"nothing": "no value of the last 36 hours"}
                if days and at is None and not any(r["shut"] for r in rows):
                    why["newest_value"] = self._day(max(days))
                continue
            if kind != "measured":
                said["these_values_are"] = kind
                if a.kind is None and kind in ("model", "satellite"):
                    said["measured"] = self._none_measured(code)
            older = len({r["entity_id"] for r in rows if not r["shut"]} - {r["entity_id"] for r in fresh})
            if any(r["shut"] for r in rows):  # how many places there are is not told of closed data
                said.pop("measured_in_places", None)
            for n in said.get("measured_in_places", {}).values():
                self._count(n)
            left = sorted({r["source"] for r in rows if r["shut"]} - {r["source"] for r in fresh})
            if left:
                said["sources_not_compared_as_they_measure_otherwise_or_are_older"] = left
            if any(r["shut"] for r in fresh):
                said["sources"] = sorted({r["source"] for r in fresh})
                return fresh, said
            said["places_compared"] = self._count(len(fresh))
            said["places_left_out_as_older_or_measured_otherwise"] = self._count(older)
            return fresh, said
        if a.kind is None and registry.series(self.conn, self.access, **{**how, "limit": 1}, kind="forecast"):
            why["but"] = "there are forecasts of it: kind forecast"
        if a.kind in (None, "measured") and not registry.series(
            self.conn, self.access, **{**how, "limit": 1}, kind="measured"
        ):
            why["measured"] = self._none_measured(code)
        return [], {**wider, **why}

    def _in_waters(self, rows: list[Row], water: str | None) -> tuple[list[Row], Row]:
        """Those in the water that is asked for, else in rivers where there are any, and what is said of it."""
        waters = self._waters([r["entity_id"] for r in rows])
        if not waters:
            return rows, {}
        kinds = {r["entity_id"]: waters[r["entity_id"]][0] if r["entity_id"] in waters else "other" for r in rows}
        there = {k: sum(x == k for x in kinds.values()) for k in dict.fromkeys(kinds.values())}
        only = water or ("rivers" if "rivers" in there else "all")
        said = {"compared_are_only": only, "measured_in_places": there}
        if only != "all":
            # most gauges whose source names no water stand on a river: they are compared, and said to be not known
            also = "not_known" if only == "rivers" else only
            rows = [r for r in rows if kinds[r["entity_id"]] in (only, also)]
            if not rows:
                return [], {"nothing": f"not measured in {only}", "measured_in": list(there)}
        return rows, said

    def _fresh(self, rows: list[Row], at: dt.datetime | None, forecast: bool) -> list[Row]:
        """The rows with a value of the last 3 hours, or 36 where there are few; one of each place, all alike."""
        now, fresh = at or self.now, []
        future = [r["series_id"] for r in rows if r["latest_ts"] and r["latest_ts"] > self.now + dt.timedelta(hours=1)]
        holds = (
            {r["series_id"]: r for r in registry.series_with_latest(self.conn, self.access, future)} if future else {}
        )
        for hours in (3, 36):
            back = dt.timedelta(hours=hours)
            if at is not None or forecast:
                got = self._at([r["series_id"] for r in rows], now, back, back if forecast else dt.timedelta(0))
            else:
                got = {}
                for r in rows:
                    x = holds.get(r["series_id"], r)
                    if x["latest_value"] is None or not now - back <= x["latest_ts"] <= now + dt.timedelta(hours=1):
                        continue
                    got[r["series_id"]] = float(x["latest_value"]), x["latest_ts"]
            have = [
                {**r, "x": got[r["series_id"]][0], "at": got[r["series_id"]][1]} for r in rows if r["series_id"] in got
            ]
            fresh = self._alike(have)
            if len(fresh) >= 3:
                break
        return fresh

    @staticmethod
    def _alike(rows: list[Row]) -> list[Row]:
        def largest(of: list[Row], *by: str) -> list[Row]:
            groups: dict[tuple[Any, ...], dict[int, Row]] = {}
            for r in of:
                groups.setdefault(tuple(r[k] for k in by), {}).setdefault(r["entity_id"], r)
            return list(max(groups.values(), key=len).values()) if groups else []

        taken = largest([r for r in rows if not r["shut"]], "variable", "unit", "statistic")
        shut = [r for r in rows if r["shut"]]
        first = taken or largest(shut, "unit", "statistic")
        if not first:
            return []
        like = first[0]
        there = {r["entity_id"] for r in taken}
        shut = [r for r in shut if (r["unit"], r["statistic"]) == (like["unit"], like["statistic"])]
        for source in dict.fromkeys(r["source"] for r in shut):
            for r in largest([r for r in shut if r["source"] == source], "variable"):
                if r["entity_id"] not in there:
                    there.add(r["entity_id"])
                    taken.append(r)
        return taken

    def _origins(self, rows: Sequence[Row], code: str) -> list[Row]:
        items = []
        for name in dict.fromkeys(r["source"] for r in rows):
            of = [r for r in rows if r["source"] == name]
            one = One(of[0], not of[0]["shut"], self._name(self._quantities[code]), "")
            items.append(self._item(one, min(r["at"] for r in of), max(r["at"] for r in of), len(of)))
            for r in of:
                self._note(name, not r["shut"], r["key"], r["at"])
        return items

    def ranking(self, a: Ranking) -> Row:
        code = self._quantity(a.quantity)
        if code.endswith("_direction"):
            raise Wrong("a direction has no highest value")
        if code in ("water_level", "groundwater_level_rel_surface"):
            raise Wrong(
                "each place has a zero of its own, so levels of different places cannot be compared: say so. Rank discharge, or "
                "compare one place with its own past (usual)"
            )
        fresh, said = self._compared(a, code)
        if not fresh:
            return said
        shut = any(r["shut"] for r in fresh)  # one closed place closes the order of all
        waters = self._waters([r["entity_id"] for r in fresh])
        fresh.sort(key=lambda r: r["x"], reverse=not a.lowest)
        out, table = [], []
        for i, r in enumerate(fresh[:20]):
            title, x = self._title(r), r["x"]
            kind, name = waters.get(r["entity_id"], ("other", None))
            beside = ", ".join(x for x in (_WATERS[kind][self.lang == "sl"] if kind in _WATERS else None, name) if x)
            table.append([f"{title} ({beside})" if beside else title, x, unit(r["unit"]), self._when(r["at"])])
            if i < 5:
                values = {"last": Value(x, unit(r["unit"])), "last_at": Value(r["at"], form="time")}
                self._link(f"/series/{r['series_id']}", title)
                told_ = self._told(self._add(Result(title, code if shut else title, values, shut), r["place"]))
                if shut:
                    out.append({**told_, "series_id": self._again(r["series_id"])})
                else:
                    out.append({**told_, "path": f"/series/{r['series_id']}",
                                **self._in_water(waters, r["entity_id"]), **self._far(r["km"])})  # fmt: skip
        columns = self._heads("what", "value", "unit", "time")
        self.blocks.append({"type": "table", "columns": columns, "rows": table, "more": max(0, len(fresh) - 20)})
        self.blocks.append({"type": "method", "items": self._origins(fresh, code), "how": "ranking"})
        order = "lowest first" if a.lowest else "highest first"
        return {"order": order, "results": out, **said, "shown_on_the_page": ["table"]}

    def distribution(self, a: Distribution) -> Row:
        code = self._quantity(a.quantity)
        if code.endswith("_direction"):
            raise Wrong("a direction has no range and no middle")
        at = a.at.replace(tzinfo=ZONE) if a.at and a.at.tzinfo is None else a.at
        if at is not None and at > self.now and a.kind != "forecast":
            raise Wrong("at is in the future: that is only in a forecast (kind forecast)")
        fresh, said = self._compared(a, code, at)
        if not fresh:
            return said
        shut = any(r["shut"] for r in fresh)
        d = compute.distribution([r["x"] for r in fresh])
        of, (bars, below, above) = unit(fresh[0]["unit"]), d.pop("bars")
        ends = {"lowest_place": min(fresh, key=lambda r: r["x"]), "highest_place": max(fresh, key=lambda r: r["x"])}
        most = max(bars[below : len(bars) - above], key=lambda b: b[2])
        values = {
            "places": Value(d.pop("n")), **{k: Value(x, of) for k, x in d.items()},
            "commonest_from": Value(most[0], of), "commonest_to": Value(most[1], of),
            "commonest_share": Value(most[2] / len(fresh), form="share"),
            **{k: Value(str(r["place"] or self._title(r)), form="text") for k, r in ends.items()},
            "oldest_at": Value(min(r["at"] for r in fresh), form="time"),
            "newest_at": Value(max(r["at"] for r in fresh), form="time"),
        }  # fmt: skip
        name = self._name(self._quantities[code])
        for r in ends.values():
            self._link(f"/series/{r['series_id']}", self._title(r))
        if not shut:
            for r in ends.values():
                self._tell(str(r["place"]))
            said["paths_of_the_lowest_and_the_highest"] = [f"/series/{r['series_id']}" for r in ends.values()]
        key = self._add(Result(name, code if shut else name, values, shut))
        sl = self.lang == "sl"
        points = [[f"{words.number(lo, self.lang)} \N{EN DASH} {words.number(hi, self.lang)}" if hi > lo else words.number(lo, self.lang), n]
                  for lo, hi, n in bars]  # fmt: skip
        if below:
            points[0][0] = f"{'pod' if sl else 'below'} {words.number(bars[0][1], self.lang)}"
        if above:
            points[-1][0] = f"{'nad' if sl else 'above'} {words.number(bars[-1][0], self.lang)}"
        what = "število krajev po vrednosti" if sl else "number of places by value"
        line = {"series_id": None, "name": f"{name}: {what}{f' ({of})' if of else ''}", "unit": None, "points": points,
                "few_values": []}  # fmt: skip
        first, last = values["oldest_at"].x.isoformat(), values["newest_at"].x.isoformat()
        self.blocks.append(
            {"type": "chart", "kind": "bars", "series": [line], "category": "range", "from": first, "to": last}
        )
        self.blocks.append({"type": "method", "items": self._origins(fresh, code), "how": "distribution"})
        say = "Porazdelitev je na sliki spodaj." if sl else "The picture below shows how they are spread."
        return {"results": [self._told(key)], **said, "shown_on_the_page": ["histogram"], "say_of_the_histogram": say}

    def _waters(self, places: Sequence[int]) -> dict[int, tuple[str, str | None]]:
        """What water these places measure: (its kind, its name). What is no place of water is left out."""
        found = self.conn.execute(
            "SELECT e.entity_id, e.attrs->>'kind', e.attrs->>'water_body', e.name FROM entity e WHERE e.entity_id = ANY(%s) "
            f"AND {existing('e')} AND {self.access.clause('e.access_class')} "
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
        self._note(s["name"], one.open, one.row["key"], lo)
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
        ones = [self._one(i) for i in ids]
        reach = [o.until for o in ones if o.until is not None]
        if any(o.forecast for o in ones) and a.kind in ("gaps", "usual", "trend"):
            raise Wrong(f"{a.kind} is not for forecasts: of these only the newest run is read")
        if a.first_hour is not None or a.last_hour is not None:
            self.hours_tried = True
            if a.kind not in ("summary", "compare"):
                raise Wrong(
                    "hours are only for summary and compare; the means of each hour of the day: kind by, period hour"
                )
            lo, hi = self._hours(a, max(reach, default=None))
            return self._analysis(a, ones, lo, hi, hours=True)
        self.hours_tried |= a.kind == "by" and a.period == "hour"
        lo, hi = self._days(a.first_day, a.last_day, max(reach, default=None))
        return self._analysis(a, ones, lo, hi)

    def _hours(self, a: Analyse, ahead: dt.datetime | None) -> tuple[dt.datetime, dt.datetime]:
        """A part of a day as instants, by the clock here: on the days when it changes an hour less or more."""
        if a.first_day is None:
            raise Wrong("with hours give first_day, and for a night last_day too")
        start = dt.datetime.combine(a.first_day, dt.time(a.first_hour or 0))
        end = dt.datetime.combine(a.last_day or a.first_day, dt.time()) + dt.timedelta(hours=a.last_hour or 24)
        if end <= start:
            raise Wrong("the hours end before they begin: for a night last_day is the day after first_day")
        if end - start > dt.timedelta(days=1):
            raise Wrong(
                "hours are of one part of one day or night, 24 at most; for the same hours of many days: kind by, period hour"
            )
        lo, hi = (x.replace(tzinfo=ZONE).astimezone(dt.UTC) for x in (start, end))
        most = max(self.now, ahead) if ahead else self.now
        if lo >= most:
            raise Wrong("these hours have not come yet" if ahead is None else "the forecast does not reach these hours")
        return lo, min(hi, most)

    def _read_hours(self, one: One, lo: dt.datetime, hi: dt.datetime) -> int | None:
        """The values whose whole time lies within these hours, and how many there should be (None: not known). A value
        with the time stamp of the end of its interval belongs before it, any other after it."""
        beside = dt.timedelta(days=2)  # a series that does not say its step shows it by the values around
        frame = compute.clean(read.read_series([one.id], lo - beside, hi + beside, access=self.access, conn=self.conn))
        step = pd.Timedelta(seconds=one.row["period_s"]) if one.row["period_s"] else frame["ts"].diff().median()
        if one.row["time_label"] == "local_day" or (not pd.isna(step) and step >= pd.Timedelta(hours=23)):
            raise Wrong(
                f"series {one.number} has one value a day or fewer, so it has no hours: say so, or take a series that has them"
            )
        known = not pd.isna(step) and step > pd.Timedelta(0)
        lasts = step if known and one.row["time_label"] in ("period_start", "period_end") else pd.Timedelta(0)
        if one.row["time_label"] == "period_end":
            inside = (frame["ts"] - lasts >= lo) & (frame["ts"] <= hi) & (frame["ts"] > lo)
        else:
            inside = (frame["ts"] >= lo) & (frame["ts"] + lasts <= hi) & (frame["ts"] < hi)
        one.frame = frame[inside].reset_index(drop=True)
        return int((hi - lo) / step) if known else None

    def _of_the_hours(
        self, ones: Sequence[One], expected: Sequence[int | None], lo: dt.datetime, hi: dt.datetime
    ) -> None:
        """The results of ``_summaries`` with their hours, and how many values there are of how many."""
        for (key, r), one, most in zip(list(self.results.items())[-len(ones) :], ones, expected, strict=True):
            if one.running:
                continue
            n = len(one.frame)
            values = {k: v for k, v in r.values.items() if k != "n" or n}  # none is never 0
            values |= {"from": Value(lo, form="time"), "to": Value(hi, form="time")}
            if most:
                values["n_expected"] = Value(max(most, n))
            self.results[key] = dataclasses.replace(r, values=values)
            if n and most and n < most:
                # not when the words do not use this result, or say it themselves
                said = re.compile(rf"\A(?!.*\{{{key}\.)|\{{{key}\.n\}}", re.DOTALL)
                self.notes.append((said, words.of_expected(one.title, n, most, self.lang)))

    def _analysis(self, a: Analyse, ones: Sequence[One], lo: dt.datetime, hi: dt.datetime, hours: bool = False) -> Row:
        if a.kind != "gaps" and any(str(o.row["quantity"]).endswith("_direction") for o in ones):
            raise Wrong("a direction has no mean and no highest value: use latest")
        if a.kind in ("by", "trend", "extremes", "usual") and any(o.running for o in ones):
            raise Wrong(
                "this is a running total that begins anew at 06 and 18 UTC: use summary, it gives the rain that fell"
            )
        amounts = a.kind in ("summary", "compare")
        for one in ones:
            if one.running and a.kind != "gaps":
                one.fell = self._rain(one, lo, hi, amounts=amounts)
        expected = [None if one.running else self._read_hours(one, lo, hi) for one in ones] if hours else []
        for one in [] if hours else ones:
            if one.running and a.kind != "gaps":
                continue
            first = one.row["first_ts"] if a.kind == "usual" and one.row["first_ts"] else lo
            until = max(hi, min(one.row["last_ts"] or hi, self.now)) if a.kind == "usual" else hi
            self._read(one, min(lo, first), until, finest=a.kind == "gaps" or (a.kind == "by" and a.period == "hour"))
        ends = (hi - dt.timedelta(microseconds=1)).astimezone(ZONE).date()
        self.period = (lo.astimezone(ZONE).date(), ends)
        self.hours = (lo, hi) if hours else None
        self.days |= {*self.period}
        self.counts.add(str((ends - self.period[0]).days + 1))
        hidden = not all(o.open for o in ones)  # one closed series closes a result that is made of two
        before = len(self.results)
        how: str = a.kind
        if a.kind in ("summary", "compare"):
            self._summaries(ones)
            if hours:
                self._of_the_hours(ones, expected, lo, hi)
            else:
                self.whole_days |= set(list(self.results)[before:])
            if a.kind == "compare" and not (ones[0].running or ones[1].running):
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
            self._result(ones[0], values)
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
        own_days = self._arso_day(ones, lo, hi) if amounts and not hours else []
        told_ = [self._told(k) for k in keys]
        if a.kind in ("summary", "compare", "gaps"):  # one result of each, in this order
            told_ = [{"series_id": o.number, **t} for o, t in zip(ones, told_, strict=False)] + told_[len(ones) :]
        out: Row = {"results": told_ + own_days, "shown_on_the_page": [block["type"]]}
        if hours:
            out["these_hours"] = f"{self._clock(lo)} to {self._clock(hi)}, local time"
            if none := [o.number for o in ones if o.frame.empty and o.open and not o.running]:
                out["no_values_for_these_hours"] = none
            if few := [o.number for o, m in zip(ones, expected, strict=True) if o.open and m and 0 < len(o.frame) < m]:
                out["not_all_values_of_these_hours"] = few
        elif part := self._not_all(ones, lo, hi):
            out["values_do_not_fill_the_time"] = part
        if said := [self._of_rain(o) for o in ones if amounts and o.running and o.open]:
            out["rain"] = said
        empty = [o for o in ones if o.frame.empty and o.open]
        if empty:
            out["no_values_in_this_time"] = [
                {"series_id": o.id, "has_values_from": self._day(o.row["first_ts"]), "to": self._day(o.row["last_ts"])}
                for o in empty
            ]
        return self._with_ended(out, ones)

    def _rain(self, one: One, lo: dt.datetime, hi: dt.datetime, amounts: bool) -> rain.Rain | None:
        """What fell in this time by a running total; ``frame`` gets its readings, or for a correlation the rain of each hour."""
        frame = compute.clean(
            read.read_series([one.id], lo - rain.RUN, hi + rain.RUN, access=self.access, conn=self.conn)
        )
        one.frame = frame[(frame["ts"] >= lo) & (frame["ts"] < hi)].reset_index(drop=True)
        total = frame.set_index("ts")["value"].astype(float)
        if amounts:
            return rain.fallen(total, lo, hi)
        fell = basin.amounts(total) if len(total) else total
        fell = fell[(fell.index >= lo) & (fell.index < hi)].dropna()
        one.frame = pd.DataFrame({"ts": fell.index, "value": fell.to_numpy()})
        return None

    def _rain_result(self, one: One) -> None:
        fell, values = one.fell, dict[str, Value]()
        if fell and fell.parts:
            if fell.whole:
                values["total"] = Value(round(fell.amount, 2), one.unit)
            elif fell.amount >= 0.005:
                values["at_least"] = Value(round(fell.amount, 2), one.unit, form="at_least")
            # of several parts the outer ends would read as if all between them were known
            for name, at in (("from", fell.parts[0][0]), ("to", fell.parts[-1][1])) if len(fell.parts) == 1 else ():
                values[name] = Value(at.to_pydatetime(), form="time")
        key = self._result(one, values)
        if fell and not fell.whole:
            # not when the words take their values from other results only
            other = re.compile(rf"\A(?!.*\{{{key}\.)(?=.*\{{r\d)", re.DOTALL)
            gaps = [(x.to_pydatetime(), y.to_pydatetime()) for x, y in fell.gaps]
            place = str(one.row.get("place") or one.title)
            wet, known = fell.amount >= 0.005, bool(fell.parts)
            self.notes.append((other, words.of_rain(place, gaps, wet, known, fell.usable, self.lang)))

    def _of_rain(self, one: One) -> Row:
        """How to say what fell, for the model."""
        fell = one.fell
        if fell is None or not fell.usable:
            say = "the total of this station is not regular in this time, so no amount can be given: say so"
        elif fell.whole:
            say = "the whole time is known: total is what fell between from and to"
        elif not fell.parts:
            say = "there are no readings for this time: say so, and never 0 or that it did not rain"
        elif fell.amount >= 0.005:
            say = "part of the time is not known: at_least is what was measured in the rest. Our server names the times that are not known below: do not name times yourself, nor how much is missing"
        else:
            say = (
                "part of the time is not known, and in the rest no rain was measured: say only this, never 0 mm and never that it "
                "did not rain. Our server names the times that are not known below: do not name them yourself"
            )
        return {"series_id": one.number, "how_to_say_it": say}

    def _arso_day(self, ones: Sequence[One], lo: dt.datetime, hi: dt.datetime) -> list[Row]:
        """ARSO's own amount of a day, from 7 to 7, where it is there: beside ours for one calendar day, not in place of it."""
        day = lo.astimezone(ZONE).date()
        if hi - lo < dt.timedelta(hours=22) or (hi - dt.timedelta(microseconds=1)).astimezone(ZONE).date() != day:
            return []
        out = []
        for one in ones:
            if not (one.running and one.open and one.row["entity_id"]):
                continue
            of = registry.series(
                self.conn,
                self.nobody,
                source="arso_meteo",
                entity=one.row["entity_id"],
                variable="padavine_klima",
                limit=20,
            )
            # the value of a day is of the 24 hours to 7:00 of it, by the clock of winter
            label = dt.datetime.combine(day + dt.timedelta(days=1), dt.time(), dt.UTC)
            for r in of:
                if r["period_s"] != 86400 or not self._open(r):
                    continue
                got = compute.clean(
                    read.read_series([r["series_id"]], label, label, access=self.access, conn=self.conn)
                )
                if got.empty:
                    continue
                ends = label + dt.timedelta(hours=6)
                values = {"total": Value(float(got["value"].iloc[0]), unit(r["unit"])),
                          "from": Value(ends - dt.timedelta(days=1), form="time"), "to": Value(ends, form="time")}  # fmt: skip
                title = self._title(r)
                self._link(f"/series/{r['series_id']}", title)
                out.append({**self._told(self._add(Result(title, title, values), r["place"])),
                            "this_is": "ARSO's own daily amount, of other hours: say its hours, and do not mix it with ours"})  # fmt: skip
        return out

    @staticmethod
    def _clock(at: dt.datetime) -> str:
        return f"{at.astimezone(ZONE):%Y-%m-%d %H:%M}"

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
        """The two series that share most values, are nearest and finest, and how they go together."""
        one, two = self._quantity(a.first_quantity), self._quantity(a.then_quantity)
        lo, hi = self._days(a.first_day, a.last_day) if a.first_day or a.last_day else (None, self.now)
        for code in (one, two):
            if not self._has(code):
                return {"nothing": self._none(code)}
        sides = []
        (first, first_shut), (then, then_shut) = self._place(a.first_place), self._place(a.then_place)
        shut = first_shut or then_shut  # the nearest to a closed place would tell where it is
        km = max(self._reach(first, a.km, one), self._reach(then, a.km, two))
        wider, a = self._wider(km, a.km), a.model_copy(update={"km": km})
        self._count(km)
        for place, code, other in ((first, one, then), (then, two, first)):
            far = self._stations(place, code, a.km, of=other)
            rows, closed = self._rows({**far}, None, code, shut)
            if not rows and not closed:
                return {"nothing": f"no {code} there", **self._around(place, a.km, shut)}
            both = [{**r, "shut": False} for r in rows] + [{**r, "shut": True} for r in closed]
            both = [r for r in both if r["kind"] != "forecast" and r["first_ts"] and r["last_ts"]]
            sides.append([(r, far.get(r["entity_id"]) or 0.0) for r in both])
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
            score -= 0.1 * (x["shut"] + y["shut"])  # of two that are as good, the one that the model can tell more of
            score += 0.2 * (end > self.now - dt.timedelta(days=730)) - 0.01 * (kx + ky)
            if best is None or score > best[0]:
                best = score, x, y, start, end
        if best is None:
            have = [[self._closed(r) if r["shut"] else self._series(r) for r, _ in side[:3]] for side in sides]
            return {"error": "these series share no time", "first": have[0], "then": have[1]}
        _, x, y, start, end = best
        start = max(start, end - dt.timedelta(days=365)) if lo is None else start
        ones = [self._one(self._made_up(r["series_id"]) if r["shut"] else r["series_id"]) for r in (x, y)]
        ask = Analyse(kind="correlation", series_ids=[o.id for o in ones])
        rivers = any(r["shut"] and self._river(p) for r, p in ((x, first), (y, then)))
        return {
            **wider,
            **({"those_not_shown_to_you_are": ON_RIVER} if rivers else {}),
            "chosen": [self._closed(r) if r["shut"] else self._series(r) for r in (x, y)],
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
            if one.running:
                self._rain_result(one)
                continue
            s = compute.summary(one.frame)
            values = {"n": Value(s["n"])}
            for k in ("mean", "median", "min", "max", "first", "last"):
                if k in s:
                    values[k] = Value(s[k], one.unit)
            for k in ("min_at", "max_at", "first_at", "last_at"):
                if k in s:
                    values[k] = Value(s[k].to_pydatetime(), form="time")
            if one.adds and s["n"]:
                values["total"] = Value(s["mean"] * s["n"], one.unit)
            self._result(one, values)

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
        self._result(one, values)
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
        self._result(one, values)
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
        self._result(one, values)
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
            self._result(one, values)
            holes = g.get("longest", [])[: 10 if len(ones) == 1 else 5]
            rows += [[one.title, self._when(h["from"]), self._when(h["to"]), h["hours"]] for h in holes]
            more += max(0, g.get("count", 0) - len(holes))
        columns = self._heads("series", "from", "to", "length", units={"length": "h"})
        return {"type": "table", "columns": columns, "rows": rows, "more": more}

    # ------------------------------------------------------------------ events
    def events(self, a: Events) -> Row:
        """Counted are those that the person sees. The number of a type is closed when there are closed ones of it anywhere,
        also when none is within the place: what is closed must not tell that there is one there."""
        kinds = {t["code"]: t for t in events.types(self.conn)}
        if a.type is not None and a.type not in kinds:
            raise Wrong(f"no such type; there are: {', '.join(sorted(kinds))}"[:900])
        lo, hi = self._days(a.first_day, a.last_day)
        types = events.with_children(self.conn, [a.type]) if a.type else None
        within, shut = self._place(a.within) if a.within is not None else (None, False)
        by_id = {s["source_id"]: s for s in self._sources.values()}

        def counts(who: Access, place: int | None) -> list[Row]:
            found_ = events.counts(self.conn, who, types=types, start=lo, end=hi, within=place)
            return [r for r in found_ if r["source_id"] in by_id]

        rows = counts(self.access, within)
        # of the whole country, so that what is closed says nothing of the place
        whole_of: dict[str, int] = {}
        for r in counts(self.access, None):
            whole_of[r["type"]] = whole_of.get(r["type"], 0) + r["n"]
        for r in counts(self.nobody, None):
            if by_id[r["source_id"]]["access_class"] == "public":
                whole_of[r["type"]] -= r["n"]
        shut_types = {code for code, n in whole_of.items() if shut or n}
        by_type: dict[str, int] = {}
        for r in rows:
            by_type[r["type"]] = by_type.get(r["type"], 0) + r["n"]
        top = sorted(by_type.items(), key=lambda x: -x[1])
        # those with closed ones last, all of them and by their name: else it would be told which there are, or are many
        top_told = [(c, n) for c, n in top if c not in shut_types][:10]
        top_told += [(c, by_type.get(c, 0)) for c in sorted(shut_types)]
        whole = "Vsi dogodki" if self.lang == "sl" else "All events"
        found = [
            self._told(self._add(Result(whole, whole, {"n": Value(sum(by_type.values()))}, shut or bool(shut_types))))
        ]
        for code, n in top_told:
            name = self._name(kinds[code], code)
            found.append(self._told(self._add(Result(name, name, {"n": Value(n)}, code in shut_types))))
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
        for x in items:
            self._note(x["source"], self._sources[x["source"]]["access_class"] == "public", first=lo)
        self.blocks.append({"type": "method", "items": items, "how": "events"})
        out: Row = {"results": found, "shown_on_the_page": ["table"]}
        if shut_types and within is not None:
            out["note"] = (
                "values_not_shown_to_you are of the types that there are in the country; here the number may be 0"
            )
        return out
