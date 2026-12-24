"""The service ``chat`` (D-205): answers one question after another, and forgets old conversations.

The only place of the helper that calls the model. It works with the rights that the person has at that moment, and
nothing that a tool did not allow leaves (``tools``). The answer is checked by ``words``; one that does not hold is
written by us.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import re
import time
from collections.abc import Callable
from typing import Any

import httpx
import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from soca_fm import admins_only
from soca_fm.assist import Setup, ask, bundle, model
from soca_fm.auth import access as auth_access
from soca_fm.auth.errors import AuthError
from soca_fm.config import get_settings
from soca_fm.ingest import common as ingest

from . import PROVIDER, kept, model_name, notes, setup, store, talk, words
from .pages import PAGES
from .tools import SHUT, ZONE, Desk

Conn = psycopg.Connection[Any]
Row = dict[str, Any]
Transport = httpx.BaseTransport | None
POLL_S, BEAT_S, SIDE_S = 1.0, 60.0, 3600.0
TOTAL_S = 75.0  # for one question; after it no new round begins
LOCK = 2035_0001
EARLIER = 3
AGAIN = 2  # times that an answer which cannot be used goes back to the model
TOLD_MAX = 12_000  # characters of one tool's answer
STEP = {
    "find": "find",
    "series_of": "find",
    "latest": "read",
    "analyse": "compute",
    "pair": "compute",
    "ranking": "read",
    "distribution": "compute",
    "events": "compute",
    "alerts": "read",
    "missing": "read",
    "objects": "find",
    "scenarios": "read",
    "accuracy": "read",
    "jobs": "read",
}
log = logging.getLogger("soca_fm.chat")

NOTES = 2  # of the data, whole below an answer
# what we write ourselves
SAY = {
    "more_notes": {
        "en": "What to know of these sources stands on their pages: {names}.",
        "sl": "Kaj je treba vedeti o teh virih, piše na njihovih straneh: {names}.",
    },
    "hazard": {
        "en": "I give no advice on safety and forecast nothing myself. Follow the warnings of ARSO and Civil Protection; in danger "
              "call 112. These pages show the measurements and the open alerts.",
        "sl": "O varnosti ne svetujem in sam ničesar ne napovedujem. Upoštevajte opozorila ARSO in Civilne zaščite; v nevarnosti "
              "pokličite 112. Na teh straneh so meritve in odprta opozorila.",
    },
    "only_reads": {
        "en": "I can only find and show things; I change nothing.",
        "sl": "Znam samo iskati in prikazati; ničesar ne spreminjam.",
    },
    "off_topic": {
        "en": "I can only help with this site and its data.",
        "sl": "Pomagam lahko samo pri tej strani in njenih podatkih.",
    },
    "model": {
        "en": "The model {name} ({model}) answers, through {provider}. It chooses the tools and writes the words; our server "
              "reads the data, computes, and puts in the numbers.",
        "sl": "Odgovarja model {name} ({model}) prek {provider}. Izbira orodja in piše besedilo; podatke bere, računa in "
              "številke vpiše naš strežnik.",
    },
    "nothing": {"en": "I found nothing that fits.", "sl": "Ničesar ustreznega nisem našel."},
    "none_open": {
        "en": "This site has nothing of this that it may show you.",
        "sl": "Na tej strani ni ničesar takega, kar bi vam smeli pokazati.",
    },
    "some_closed": {
        "en": "Some data on this site are not open to everybody; this is said with every such answer, whatever was asked for.",
        "sl": "Nekateri podatki na tej strani niso odprti vsem; to piše ob vsakem takem odgovoru, ne glede na vprašanje.",
    },
    "own_boards": {
        "en": "Dashboards that fit and are open to you, though not to everybody, are among the links.",
        "sl": "Med povezavami so tudi ustrezne nadzorne plošče, ki so odprte vam, ne pa vsem.",
    },
    "more_boards": {
        "en": "And {n} more, on the page of dashboards.",
        "sl": "In še {n}; vse so na strani Nadzorne plošče.",
    },
    "links": {
        "en": "I have no value that answers this. These pages are the nearest that I found.",
        "sl": "Vrednosti, ki bi odgovorila na to, nimam. Najbližje so te strani, ki sem jih našel.",
    },
}  # fmt: skip
LINKS = {"hazard": ("/alerts", "/situation", "/forecasts"), "only_reads": (), "off_topic": ()}


class Gone(Exception):
    """The person deleted the conversation while we worked."""


def _where(desk: Desk, page: str | None) -> Row | None:
    """The page the person is on, as far as it may be told."""
    if not page:
        return None
    known = next((p for p in PAGES if p.path == page), None)
    if known:
        return {
            "path": desk._link(page, known.title(desk.lang)),
            "title": known.title("en"),
            "about": known.about("en"),
        }
    m = re.fullmatch(r"/(entities|series)/(\d{1,9})", page)
    if m and m[1] == "series":
        number = desk.outside(int(m[2]))
        return {"path": f"/series/{number}", "series_id": number}
    if m:
        row = desk.conn.execute(
            f"SELECT e.name, e.type FROM entity e WHERE e.entity_id = %s AND {desk.access.clause('e.access_class')}",
            [int(m[2])],
        ).fetchone()
        if row is None:
            return None
        number = desk.outside_place(int(m[2]))
        if number != int(m[2]):
            desk._link(page, row[0])
            return {"path": f"/entities/{number}", "place": number, SHUT: True}
        out = {"path": desk._link(page, row[0]), "place": int(m[2]), "name": desk._tell(row[0]), "type": row[1]}
        gone = desk.ended(int(m[2]), read=False)
        return {**out, "place_ended": gone[int(m[2])]} if gone else out
    m = re.fullmatch(r"/catalogue/sources/([a-z0-9_]{1,60})", page)
    return {"path": page, "source": m[1]} if m and m[1] in desk._sources else None


def _earlier(conn: Conn, desk: Desk, row: Row, names: list[str]) -> list[Row]:
    """The questions before this one. Of an answer that holds closed values, or that we wrote ourselves, nothing is told."""
    with conn.cursor(row_factory=dict_row) as cur:
        found = cur.execute(
            "WITH RECURSIVE back AS (SELECT t.*, 1 AS far FROM chat_turn t WHERE turn_id = %(after)s AND user_id = %(user)s "
            "UNION ALL SELECT t.*, b.far + 1 FROM chat_turn t JOIN back b ON t.turn_id = b.after_id "
            "WHERE t.user_id = %(user)s AND b.far < %(most)s) "
            "SELECT question, text, written_by, why, calls FROM back WHERE state = 'done' ORDER BY far",
            {"after": row["after_id"], "user": row["user_id"], "most": EARLIER},
        ).fetchall()
    return [
        {
            "question": bundle.clean(r["question"], names, 500)[0],
            "answer": r["text"][:600]
            if r["written_by"] == "model" and r["why"] is None
            else "shown on the page; not repeated here",
            "tools": [{**c, "arguments": desk.theirs(c["arguments"])} for c in r["calls"][-4:]],
        }
        for r in reversed(found)
    ]


def _update(conn: Conn, turn_id: int, **what: Any) -> None:
    columns = ", ".join(f"{k} = %s" for k in what)  # names from this file only
    values = [Jsonb(v) if isinstance(v, list | dict) else v for v in what.values()]
    if not conn.execute(f"UPDATE chat_turn SET {columns} WHERE turn_id = %s", [*values, turn_id]).rowcount:
        raise Gone


def _fail(conn: Conn, turn_id: int, why: str) -> None:
    _update(conn, turn_id, state="failed", error=why, made_at=dt.datetime.now(dt.UTC))


def _links(desk: Desk, paths: Any) -> list[Row]:
    """Only paths that a tool gave in this question; the titles are ours."""
    ours = dict.fromkeys(desk.path(p) for p in paths)
    return [{"path": p, "title": desk.links[p], "note": None} for p in ours if p in desk.links][:5]


def _of_the_data(desk: Desk, used: set[str], lang: str) -> tuple[list[str], list[Row]]:
    """What our pages say of the data in the answer: the first few notes in whole, of the others where they stand."""
    # those of a set first: they do not stand on the page of its source
    found = sorted(desk.noted(used).items(), key=lambda x: x[0] == x[1][0])
    titles = {code: str(desk._sources[source]["title"] or source) for code, (source, _) in found}
    said = []
    for code, (source, _) in found[:NOTES]:
        words_ = notes.text(code, lang) or ""
        said.append(f"{titles[code]}: {words_}" if len(found) > 1 and code == source else words_)
    rest = found[NOTES:]
    links = [
        {"path": f"/catalogue/sources/{source}", "title": titles[code], "note": None} for code, (source, _) in rest
    ]
    if rest:
        said.append(SAY["more_notes"][lang].format(names="; ".join(titles[code] for code, _ in rest)))
    return said, links


def _fill(desk: Desk, text: str, results: dict[str, words.Result], question: str, known: list[str], lang: str) -> str:
    names = [*desk.names, *known]
    return words.fill(" ".join(text.split()), results, question, names, lang, desk.days, desk.counts)


def _of_whole_days(desk: Desk, text: str, question: str) -> bool:
    """The question is about a part of a day, and the words rest on results over whole days, with no try at the hours. When
    a highest or lowest value was is an answer all the same."""
    if desk.hours_tried or not desk.whole_days or not words.part_of_day(question):
        return False
    from_ = words.used(text)
    return (not from_ or bool(from_ & desk.whole_days)) and not re.search(r"\{r\d+\.(?:min|max)_at\}", text)


def _hours_left_out(desk: Desk, text: str, lang: str) -> list[str]:
    """The part of a day that the answer is about, where the model's words do not name its hours."""
    used = [(key, desk.results[key].values) for key in sorted(words.used(text)) if key in desk.results]
    spans = {(v["from"].x, v["to"].x): key for key, v in used if "from" in v and "to" in v}
    return [words.hours(*span, lang) for span, key in spans.items() if not words.says_hours(text, key, *span)]


def not_yet(
    desk: Desk, final: talk.Final, question: str, known: list[str]
) -> tuple[str, words.NotFromData | None] | None:
    """Why the model should answer once more: (what it is told, the fault in its words). None: the answer can be used, or
    asking would not help, as with a result that it must not see."""
    if final.outcome == "refused":
        return None
    if not desk.results and desk.listed and final.outcome == "nothing":
        return (
            "series with values were found and none was read: use latest, analyse or pair with them, then answer",
            None,
        )
    if words.only_public(final.text):
        return (
            "it is not so that only public data are used: every tool gives what this person may see. Leave that out, and if "
            "something was not looked for yet, look for it",
            None,
        )
    if desk.none_open and words.hints_at_closed(final.text):
        return (
            "leave out what it says of data that are closed or not open to everybody: nothing about closed data, there or not. "
            "Keep the rest; of what is not open say only that no series of it is open to this person"
        ), None
    if _of_whole_days(desk, final.text, question):
        return (
            "the question is about a part of a day, and your results are of whole days: they do not tell it. Use analyse with "
            "first_hour and last_hour",
            None,
        )
    if desk.results and final.outcome == "nothing":
        return "results were computed: answer with them, outcome answer, and say what is missing", None
    try:
        if not _fill(desk, final.text, desk.results, question, known, final.lang):
            return "the text is empty", None
    except words.NotFromData as e:
        return f"{e}: {e.what}. Write it as a place holder of a result, or leave it out; keep the rest", e
    return None


def finish(desk: Desk, final: talk.Final, question: str, known: list[str]) -> Row:
    """The answer for the page: the model's words where they hold, else ours."""
    lang, by, why = final.lang, "model", None
    hidden = any(r.hidden for r in desk.results.values())
    if final.outcome == "refused" and final.why == "model":
        used = setup().model
        text = SAY["model"][lang].format(name=model_name(used), model=used, provider=PROVIDER)
        return {"outcome": "answer", "written_by": "server", "why": None, "text": text, "suggestions": [], "blocks": []}
    if final.outcome == "refused":
        why = final.why or "off_topic"
        for path in LINKS[why]:
            page = next(p for p in PAGES if p.path == path)
            desk._link(path, page.title(desk.lang))
        links = _links(desk, LINKS[why])
        return {"outcome": "refused", "written_by": "server", "why": why, "text": SAY[why][lang], "suggestions": [],
                "blocks": [{"type": "links", "items": links}] if links else []}  # fmt: skip
    outcome = final.outcome if not desk.results else "answer"
    try:
        text = _fill(desk, final.text, desk.results, question, known, lang)
        if not text:
            raise words.NotFromData("no words")
        if words.only_public(text):
            raise words.NotFromData("it says that only public data are used")
        if desk.none_open and words.hints_at_closed(text):
            raise words.NotFromData("it says that there are closed data")
        if _of_whole_days(desk, final.text, question):
            raise words.NotFromData("it tells a part of a day from whole days")
        if final.outcome == "nothing" and (desk.results or desk.listed):
            raise words.NotFromData("it says nothing was found, and something was")
    except words.NotFromData as e:
        by, why = "server", "hidden" if hidden else "numbers"
        log.info("the words are ours: %s", e)
        if not desk.results and desk.listed:  # what was found can at least be read
            desk.run("latest", {"series_ids": desk.listed[:3]})
            why = "hidden" if any(r.hidden for r in desk.results.values()) else why
            outcome = "answer"
        nothing = outcome == "nothing" and not desk.links
        outcome = "nothing" if nothing else "answer"
        text = (
            words.own(desk.results, lang)
            or SAY["none_open" if desk.none_open else "nothing" if nothing else "links"][lang]
        )
        more = [words.only_from(name, *days, lang) for name, days in list(desk.short.items())[:5]]
        more += [words.ended(name, day, lang) for name, day in list(desk.gone.items())[:5]]
        if desk.period and desk.results:
            more.append(words.hours(*desk.hours, lang) if desk.hours else words.period(*desk.period, lang))
        text = "\n".join([text, *more])
    if by == "model":
        text = "\n".join([text, *_hours_left_out(desk, final.text, lang)])
    if by == "model" and hidden:  # the values in these words are closed: ``_earlier`` does not tell them to the model
        why = "hidden"
        more = [words.only_from(name, *days, lang) for name, days in desk.short.items() if name in desk._shut_titles][
            :5
        ]
        text = "\n".join([text, *more])
    if desk.gone_shut:
        text = "\n".join([text, *(words.ended(name, day, lang) for name, day in list(desk.gone_shut.items())[:5])])
    # one without a pattern is of a search that found nothing: not beside a result of another search
    ours = [
        said
        for has, said in dict.fromkeys(desk.notes)
        if (not (by == "model" and has.search(final.text)) if has else not desk.results)
    ]
    if ours:
        text = "\n".join([text, *ours])
    elif desk.none_open and not desk.results and (outcome == "nothing" or by == "server"):
        text = f"{text}\n{SAY['some_closed'][lang]}"
    known_of, of_sources = _of_the_data(desk, words.used(final.text) if by == "model" else set(), lang)
    text = "\n".join([text, *known_of])
    suggestions = []
    for s in final.suggestions if by == "model" else []:
        if (desk.none_open and words.hints_at_closed(s)) or words.only_public(s):
            continue
        try:
            suggestions.append(_fill(desk, s[:150], {}, question, known, lang))
        except words.NotFromData:
            continue
    links = _links(desk, final.links)
    if not links and by == "server" and not desk.results:
        links = _links(desk, list(desk.links))
    links += [x for x in of_sources if x["path"] not in {y["path"] for y in links}]
    if desk.own_boards:  # the model knows nothing of them, now or in the next question
        outcome, why = "answer", "hidden"
        text = f"{text}\n{SAY['own_boards'][lang]}"
        links += [
            {"path": p, "title": title, "note": None} for p, title in list(desk.own_boards.items())[: desk.most_boards]
        ]
        if (left := len(desk.own_boards) - desk.most_boards) > 0:
            text += " " + SAY["more_boards"][lang].format(n=left)
            if all(x["path"] != "/dashboards" for x in links):
                links.append(
                    {"path": "/dashboards", "title": "Nadzorne plošče" if lang == "sl" else "Dashboards", "note": None}
                )
    blocks = desk.shown(words.used(final.text) if by == "model" else set())
    if links:
        blocks.append({"type": "links", "items": links})
    return {
        "outcome": outcome,
        "written_by": by,
        "why": why,
        "text": text,
        "suggestions": suggestions[:3],
        "blocks": blocks,
    }


class Stopped(Exception):
    """No answer. ``why`` is for the page."""

    def __init__(self, why: str) -> None:
        super().__init__(why)
        self.why = why


def work(
    desk: Desk,
    limits: Setup,
    asked: Row,
    earlier: list[Row],
    names: list[str],
    use_id: int,
    note: Callable[..., None],
    transport: Transport = None,
) -> Row:
    """One question from beginning to end: what the page shows, with the tools chosen. ``note`` is told how it goes:
    ``step=...``, ``sent=...`` before anything leaves, and ``refused=...`` of an answer that goes back to the model.
    Raises ``Stopped``."""
    conn, began = desk.conn, time.monotonic()
    question = bundle.clean(asked["question"], names, 500)[0]
    today = dt.datetime.now(ZONE)
    first = {
        "question": question,
        "page_language": asked["lang"],
        "today": today.strftime("%Y-%m-%d, %A, %H:%M"),
        "person_is_on": _where(desk, asked["page"]),
        "earlier": earlier,
    }
    messages: list[Row] = [{"role": "user", "content": json.dumps(first, ensure_ascii=False)}]
    known = [str(today.year), *(e["answer"] for e in earlier), *(e["question"] for e in earlier)]
    calls: list[Row] = []
    again = 0
    for i in range(talk.ROUNDS + 1):  # one more only to put right the words of the last
        late = time.monotonic() - began > TOTAL_S - talk.SECONDS
        last = i >= talk.ROUNDS - 1 or late
        payload = talk.body(limits.model, messages, last)
        text = json.dumps(payload["messages"], ensure_ascii=False)
        if any(admins_only.named(part) for part in (text, question)):
            raise Stopped("withheld")
        most = talk.highest_cost(payload)
        if limit := store.reserve(conn, limits, use_id, most):
            raise Stopped(limit)
        note(sent=text)
        try:
            said = talk.say(limits, payload, transport)
        except model.Failed as e:
            store.settle(conn, use_id, most, e.cost)
            log.warning("no answer: %s", e.reason or e.code)
            raise Stopped(e.code) from None
        store.settle(conn, use_id, most, said.cost, said.tokens_in, said.tokens_out)
        if said.final is not None and not said.calls:
            fault = not_yet(desk, said.final, question, known)
            if fault:
                note(refused={"why": fault[0], "text": said.final.text})
            if fault and said.closing and i < talk.ROUNDS and not late and again < AGAIN:
                again += 1
                messages.append({"role": "assistant", "content": "", "tool_calls": [said.closing]})
                told = json.dumps({"error": fault[0]}, ensure_ascii=False)
                messages.append({"role": "tool", "tool_call_id": said.closing["id"], "content": told})
                continue
            done = finish(desk, said.final, question, known)
            note(words=said.final.text if done["written_by"] == "model" else None)
            conn.execute(
                "UPDATE chat_use SET outcome = %s, seconds = %s WHERE use_id = %s",
                [done["outcome"], time.monotonic() - began, use_id],
            )
            return {**done, "calls": calls}
        if last:
            break
        messages.append(said.message)
        for c in said.calls:
            note(step=STEP.get(c.name, "find"))
            try:
                told = desk.run(c.name, c.args)
            except psycopg.errors.QueryCanceled:
                told = {"error": "this took too long: ask for a shorter time or fewer series"}
            if "error" not in told:
                calls.append({"tool": c.name, "arguments": desk.ours(c.args)})
            text = json.dumps(told, ensure_ascii=False)
            if len(text) > TOLD_MAX:
                text = json.dumps({"error": "too much was found: name it more closely"})
            messages.append({"role": "tool", "tool_call_id": c.id, "content": text})
        note(step="write")
    raise Stopped("bad_answer")


def _answer(conn: Conn, row: Row, transport: Transport) -> None:
    turn_id, limits = row["turn_id"], setup()
    if limits.why_not:
        return _fail(conn, turn_id, limits.why_not)
    person = auth_access.for_user(conn, row["user_id"], via="session", second_factor=row["full_role"])
    names = ask.account_names(conn)

    def note(**what: Any) -> None:
        for k in ("refused", "words"):  # the words before our numbers are kept nowhere, nor those that did not hold
            what.pop(k, None)
        if what:
            _update(conn, turn_id, **what)

    desk = Desk(conn, person, row["lang"])
    earlier = _earlier(conn, desk, row, names)
    try:
        done = work(desk, limits, row, earlier, names, store.use(conn, turn_id), note, transport)
    except Stopped as e:
        return _fail(conn, turn_id, e.why)
    return _update(conn, turn_id, state="done", step=None, made_at=dt.datetime.now(dt.UTC), **done)


def answer_next(conn: Conn, transport: Transport = None) -> bool:
    """The next question. False: there is none. ``conn`` commits by itself."""
    conn.execute(
        "UPDATE chat_turn SET state = 'failed', error = 'timeout', made_at = now() "
        "WHERE state = 'queued' AND asked_at < now() - %s",
        [store.WAIT],
    )
    with conn.cursor(row_factory=dict_row) as cur:
        row = cur.execute(
            "UPDATE chat_turn SET state = 'working', step = 'find' WHERE turn_id = "
            "(SELECT turn_id FROM chat_turn WHERE state = 'queued' ORDER BY turn_id FOR UPDATE SKIP LOCKED LIMIT 1) "
            "RETURNING *"
        ).fetchone()
    if row is None:
        return False
    try:
        try:
            _answer(conn, row, transport)
        except AuthError:  # the account was closed in the meantime
            _fail(conn, row["turn_id"], "failed")
        except (psycopg.OperationalError, Gone):
            raise
        except Exception:
            log.exception("question %d", row["turn_id"])
            _fail(conn, row["turn_id"], "failed")
    except Gone:
        log.info("question %d was deleted", row["turn_id"])
    return True


def _beat(n: int) -> None:
    for hook in ingest.ON_WRITE:
        hook("chat", "heartbeat", "pass", n)


def run(poll_s: float = POLL_S, passes: int | None = None, transport: Transport = None) -> None:
    """The service."""
    url = get_settings().database_url
    if not url:
        raise RuntimeError("SOCA_FM_DATABASE_URL is not set (configs/secrets.env): no database to talk to.")
    done, beaten, side = 0, float("-inf"), float("-inf")
    while passes is None or done < passes:
        try:
            with psycopg.connect(url, autocommit=True, connect_timeout=10, application_name="soca_fm.chat") as conn:
                conn.execute("SET statement_timeout = '20s'")
                got = conn.execute("SELECT pg_try_advisory_lock(%s)", [LOCK]).fetchone()
                if not got or not got[0]:
                    raise psycopg.OperationalError("another worker of the helper is running")
                conn.execute(
                    "UPDATE chat_turn SET state = 'failed', error = 'failed', made_at = now() WHERE state = 'working'"
                )
                while passes is None or done < passes:
                    n = 0
                    while answer_next(conn, transport):
                        n += 1
                    if time.monotonic() - side >= SIDE_S:
                        side = time.monotonic()
                        store.purge(conn)
                        kept.purge()
                    done += 1
                    if n or time.monotonic() - beaten >= BEAT_S:
                        _beat(n)
                        beaten = time.monotonic()
                    if passes is None or done < passes:
                        time.sleep(poll_s)
        except psycopg.OperationalError as e:
            if passes is not None:
                raise
            log.warning("database: %s; again in 60 s", e)
            time.sleep(60)
