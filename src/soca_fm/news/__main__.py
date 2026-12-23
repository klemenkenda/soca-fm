"""News for people who are logged in, sent on the machine that holds the database (D-190).

    python -m soca_fm.news add --sl-title "..." --sl "..." --en-title "..." --en "..." --link /dashboards/rivers
                               --kind dashboard|source|fix|feature [--role viewer] [--source NAME] [--class public] [--quiet [--at "2026-12-22 18:40"]]
    python -m soca_fm.news add --file news.json      several at once: all of them or none
    python -m soca_fm.news list [-n 30]
    python -m soca_fm.news withdraw NUMBER

News of a source lead to /catalogue/sources/NAME and are seen by those who may see that source.
``add`` shows what would be sent and to how many accounts; it sends only with ``--yes``.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import psycopg

from soca_fm import config
from soca_fm.auth.access import CLASSES, ROLES

from . import KINDS, LOCAL, Message, Refused, moment, prepare, read, readers, withdraw, write


def main(argv: list[str] | None = None) -> int:
    doc = __doc__ or ""
    parser = argparse.ArgumentParser(
        prog="python -m soca_fm.news", description=doc, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("add")
    for name in ("sl-title", "sl", "en-title", "en", "link", "source", "at"):
        p.add_argument(f"--{name}")
    p.add_argument("--file", type=Path)
    p.add_argument("--kind", choices=KINDS)
    p.add_argument("--role", choices=ROLES, default="viewer")
    p.add_argument("--class", dest="access_class", choices=CLASSES, default="public")
    p.add_argument("--quiet", action="store_true", help="in the list, but not counted as unread")
    p.add_argument("--yes", action="store_true", help="send; without it nothing is written")
    sub.add_parser("list").add_argument("-n", type=int, default=30)
    sub.add_parser("withdraw").add_argument("number", type=int)
    args = parser.parse_args(argv)

    url = config.secret("SOCA_FM_DATABASE_OWNER_URL")
    if not url:
        raise SystemExit("SOCA_FM_DATABASE_OWNER_URL is not set: news are sent on the machine that holds the database.")
    with psycopg.connect(url, connect_timeout=10) as conn:
        if args.command == "list":
            for r in conn.execute(
                "SELECT news_id, sent_at, title_sl, link, least_role, access_class, quiet, withdrawn_at, kind FROM news "
                "ORDER BY sent_at DESC, news_id DESC LIMIT %s",
                [args.n],
            ).fetchall():
                notes = [r[8], r[4], r[5], *(["quiet"] if r[6] else []), *(["withdrawn"] if r[7] else [])]
                print(f"{r[0]:>5}  {r[1].astimezone(LOCAL):%Y-%m-%d %H:%M}  {r[2]}  {r[3]}  ({', '.join(notes)})")
            return 0
        if args.command == "withdraw":
            done = withdraw(conn, args.number)
            print(f"Message {args.number} is withdrawn." if done else f"There is no message {args.number} to withdraw.")
            return 0 if done else 1
        try:
            if args.file:
                if any(
                    (
                        args.sl_title,
                        args.sl,
                        args.en_title,
                        args.en,
                        args.link,
                        args.kind,
                        args.source,
                        args.at,
                        args.quiet,
                    )
                ):
                    raise Refused("with --file everything stands in the file")
                messages = read(args.file)
            else:
                messages = [
                    Message(
                        args.sl_title or "", args.sl or "", args.en_title or "", args.en or "", args.link or "",
                        args.kind or "",
                        at=moment(args.at) if args.at else None, quiet=args.quiet, role=args.role,
                        source=args.source, access_class=args.access_class,
                    )
                ]  # fmt: skip
            for m in messages:
                row = prepare(conn, m)
                number = write(conn, row)
                quiet = ", quiet" if m.quiet else ""
                print(f"{row['sent_at'].astimezone(LOCAL):%Y-%m-%d %H:%M}{quiet}  {row['kind']}  {row['link']}")
                print(f"  sl  {row['title_sl']}: {row['text_sl']}\n  en  {row['title_en']}: {row['text_en']}")
                print(f"  seen by {readers(conn, number)} accounts")
        except (Refused, ValueError) as why:
            conn.rollback()
            print(f"Nothing was sent: {why}.", file=sys.stderr)
            return 1
        if not args.yes:
            conn.rollback()
            print(f"Nothing was sent yet: {len(messages)} to send with --yes.")
            return 0
        print(f"Sent: {len(messages)}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
