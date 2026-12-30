"""Accounts from the command line, on the machine that holds the database.

    python -m soca_fm.auth bootstrap-admin --github NAME    the first admin, once
    python -m soca_fm.auth user add LOGIN --name "..." --org "..." [--role viewer] [--data-class public]
    python -m soca_fm.auth user list
    python -m soca_fm.auth user set LOGIN [--role R] [--data-class C] [--org ORG] [--disable | --enable]
    python -m soca_fm.auth invite LOGIN                      a one-time link, shown once
    python -m soca_fm.auth passwd LOGIN                      choose a password: it is asked for, never shown
    python -m soca_fm.auth grant SOURCE (--user LOGIN | --org ORG) [--internal]
    python -m soca_fm.auth revoke SOURCE (--user LOGIN | --org ORG)
    python -m soca_fm.auth org set FILE.json                 the portal of an organisation, as the file says (orgs.py)
    python -m soca_fm.auth org list | org remove SLUG
    python -m soca_fm.auth review [--days 90]                accounts nobody used for so long (every 6 months)
    python -m soca_fm.auth audit [--action login.] [-n 50]   the newest rows of the audit log
    python -m soca_fm.auth digest [--days 7]                 what was unusual: refusals, new addresses, changes
    python -m soca_fm.auth logout-all                        end every session and revoke every token

Whoever can run this can read the database's password, so it acts as the system and needs no login.
Every change is in the audit log with no user, action as in the application.
"""

from __future__ import annotations

import argparse
import getpass
from pathlib import Path
from typing import Any

import psycopg

from soca_fm import config
from soca_fm.store import db

from . import audit, invitations, orgs, passwords, providers, sessions, tokens, totp, users
from .access import CLASSES, ROLES, Access
from .errors import WeakPassword

Conn = psycopg.Connection[Any]
SYSTEM = Access.system()


def bootstrap_admin(conn: Conn, github: str, http: providers.Http | None = None) -> int:
    """Write the first admin: an account and its GitHub identity, by GitHub's permanent id.

    Refuses when an enabled admin exists: after the first, admins are made by admins.
    """
    existing = conn.execute("SELECT login FROM app_user WHERE role = 'admin' AND enabled LIMIT 1").fetchone()
    if existing:
        raise SystemExit(f"There is an admin already ({existing[0]}). Further admins are made by an admin.")
    subject, login = providers.github_id(github, http)
    user_id = users.create(conn, SYSTEM, login, login, "-", role="admin", data_class="internal")
    conn.execute(
        "INSERT INTO user_identity (user_id, provider, subject, login_hint) VALUES (%s, 'github', %s, %s)",
        [user_id, subject, login],
    )
    audit.write(conn, None, "identity.link", f"user:{user_id}", {"provider": "github", "how": "bootstrap"})
    return user_id


def _user(conn: Conn, login: str) -> dict[str, Any]:
    user = users.by_login(conn, login)
    if user is None:
        raise SystemExit(f"No account {login!r}.")
    return user


def invitation_link(token: str) -> str:
    base = config.get_settings().site_url or "https://<the site>"
    return f"{base}/api/v1/auth/invite/{token}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m soca_fm.auth", description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("bootstrap-admin")
    p.add_argument("--github", required=True, metavar="NAME")

    user = sub.add_parser("user").add_subparsers(dest="what", required=True)
    p = user.add_parser("add")
    p.add_argument("login")
    p.add_argument("--name", required=True)
    p.add_argument("--org", required=True)
    p.add_argument("--role", choices=ROLES, default="viewer")
    p.add_argument("--data-class", choices=CLASSES, default="public")
    user.add_parser("list")
    p = user.add_parser("set")
    p.add_argument("login")
    p.add_argument("--role", choices=ROLES)
    p.add_argument("--data-class", choices=CLASSES)
    p.add_argument("--org", help="the institution; IJS may download Parquet (D-058)")
    toggle = p.add_mutually_exclusive_group()
    toggle.add_argument("--disable", action="store_true")
    toggle.add_argument("--enable", action="store_true")
    p.add_argument("--reset-second-factor", action="store_true", help="a lost phone: enrol again at the next login")

    sub.add_parser("invite").add_argument("login")
    sub.add_parser("passwd").add_argument("login")
    for name in ("grant", "revoke"):
        p = sub.add_parser(name)
        p.add_argument("source")
        whom = p.add_mutually_exclusive_group(required=True)
        whom.add_argument("--user", metavar="LOGIN")
        whom.add_argument("--org")
        if name == "grant":
            p.add_argument("--internal", action="store_true", help="also the source's internal data")
    org = sub.add_parser("org").add_subparsers(dest="what", required=True)
    org.add_parser("set").add_argument("file", type=Path)
    org.add_parser("list")
    org.add_parser("remove").add_argument("slug")
    sub.add_parser("review").add_argument("--days", type=int, default=90)
    p = sub.add_parser("audit")
    p.add_argument("--action", help="an action, or its beginning with a dot at the end: login.")
    p.add_argument("-n", type=int, default=50)
    sub.add_parser("digest").add_argument("--days", type=int, default=7)
    sub.add_parser("logout-all")
    args = parser.parse_args(argv)

    with db.connect() as conn:
        if args.command == "bootstrap-admin":
            user_id = bootstrap_admin(conn, args.github)
            print(f"Admin {args.github} written (account {user_id}). Log in with GitHub.")
        elif args.command == "user" and args.what == "add":
            user_id = users.create(conn, SYSTEM, args.login, args.name, args.org, args.role, None, args.data_class)
            print(f"Account {args.login} made ({user_id}). Next: python -m soca_fm.auth invite {args.login}")
        elif args.command == "user" and args.what == "list":
            for u in users.list_all(conn, SYSTEM):
                state = "" if u["enabled"] else "  DISABLED"
                seen = f"{u['last_login']:%Y-%m-%d}" if u["last_login"] else "never"
                via = ",".join([*u["providers"], *(["password"] if u["has_password"] else [])]) or "not yet linked"
                print(
                    f"{u['login']:<24} {u['role']:<9} {u['data_class']:<11} {u['org'] or '':<20} {via:<16} {seen}{state}"
                )
        elif args.command == "user" and args.what == "set":
            changes: dict[str, Any] = {}
            if args.role:
                changes["role"] = args.role
            if args.data_class:
                changes["data_class"] = args.data_class
            if args.org:
                changes["org"] = args.org.strip()
            if args.disable or args.enable:
                changes["enabled"] = bool(args.enable)
            whom_id = _user(conn, args.login)["user_id"]
            users.update(conn, SYSTEM, whom_id, **changes)
            if args.reset_second_factor:
                totp.reset(conn, SYSTEM, whom_id)
                changes["second_factor"] = "reset"
            print(f"Account {args.login}: {changes or 'nothing to change'}")
        elif args.command == "invite":
            token = invitations.create(conn, SYSTEM, _user(conn, args.login)["user_id"])
            print(f"One-time link for {args.login}, valid 7 days, shown only now:\n  {invitation_link(token)}")
        elif args.command == "passwd":
            whom_id = _user(conn, args.login)["user_id"]
            first = getpass.getpass(f"New password of {args.login}: ")
            if first != getpass.getpass("Once more: "):
                raise SystemExit("The two are not the same. Nothing was changed.")
            try:
                passwords.put(conn, SYSTEM, whom_id, first)
            except WeakPassword as exc:
                raise SystemExit(
                    f"Not taken ({exc.reason}): at least {passwords.SHORTEST} characters, without the login."
                ) from None
            print(f"The password of {args.login} is set. The account's sessions ended.")
        elif args.command == "grant":
            cls = "internal" if args.internal else "restricted"
            whom_id = _user(conn, args.user)["user_id"] if args.user else None
            users.grant(conn, SYSTEM, args.source, user_id=whom_id, org=args.org, access_class=cls)
            print(f"{args.user or args.org} may see {cls} data of {args.source}.")
        elif args.command == "revoke":
            whom_id = _user(conn, args.user)["user_id"] if args.user else None
            gone = users.revoke(conn, SYSTEM, args.source, user_id=whom_id, org=args.org)
            print("Grant removed." if gone else "There was no such grant.")
        elif args.command == "org" and args.what == "set":
            try:
                slug = orgs.put_file(conn, SYSTEM, args.file)
            except (LookupError, OSError, ValueError) as exc:
                raise SystemExit(f"Nothing was changed: {exc}") from None
            print(f"The portal {slug} is written. Its group opens it; the sources it grants are open in its area only.")
        elif args.command == "org" and args.what == "list":
            for o in orgs.list_all(conn, SYSTEM):
                print(
                    f"{o['slug']:<24} {o['municipality']} and {o['neighbours']} more, group {o['group'] or '-'} "
                    f"with {o['members']} members, {'an' if o['emblem'] else 'no'} emblem, opens there: {', '.join(o['grants']) or 'nothing'}"
                )
        elif args.command == "org" and args.what == "remove":
            print("The portal is gone; its group stays." if orgs.remove(conn, SYSTEM, args.slug) else "There is none.")
        elif args.command == "review":
            unused = users.stale(conn, SYSTEM, args.days)
            for u in unused:
                seen = f"{u['last_login']:%Y-%m-%d}" if u["last_login"] else "never"
                print(f"{u['login']:<24} {u['role']:<9} {u['org'] or '':<20} last login: {seen}")
            print(f"{len(unused)} enabled accounts unused for {args.days} days. Switch off: user set LOGIN --disable")
        elif args.command == "audit":
            for row in reversed(audit.recent(conn, SYSTEM, limit=args.n, action=args.action)):
                who = row["login"] or "-"
                print(
                    f"{row['at']:%Y-%m-%d %H:%M:%S}  {who:<16} {row['action']:<18} {row['object'] or '':<12} {row['detail'] or ''}"
                )
        elif args.command == "digest":
            week = audit.digest(conn, SYSTEM, args.days)
            print(
                f"The last {week['days']} days: "
                + (", ".join(f"{n} {a}" for a, n in week["counts"].items()) or "nothing")
            )
            if week["refused"]:
                print("Refused, and tokens from new addresses (most first):")
            for r in week["refused"]:
                print(
                    f"  {r['n']:>4} {r['action']:<22} {r['ip'] or '-':<18} {r['login'] or '-':<16} last {r['last']:%Y-%m-%d %H:%M}"
                )
            if week["changes"]:
                print("Changes of accounts, grants and tokens:")
            for r in week["changes"]:
                print(
                    f"  {r['at']:%Y-%m-%d %H:%M} {r['login'] or '-':<16} {r['action']:<20} {r['object'] or '':<12} {r['detail'] or ''}"
                )
        elif args.command == "logout-all":
            n_sessions = sessions.end_all(conn)
            n_tokens = tokens.revoke_all(conn, SYSTEM)
            audit.write(conn, None, "session.end_all", detail={"n": n_sessions})
            print(f"{n_sessions} sessions ended, {n_tokens} tokens revoked.")
    return 0
