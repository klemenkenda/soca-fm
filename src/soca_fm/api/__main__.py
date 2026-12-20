"""``python -m soca_fm.api``: serve the API, or write its OpenAPI document."""

from __future__ import annotations

import argparse
import json
import sys

from soca_fm.config import PROJECT_ROOT

OPENAPI_FILE = PROJECT_ROOT / "docs" / "openapi.json"
# On Windows uvicorn's workers share the listening socket by inheritance, and a worker's listen() on
# it can fail with WinError 10022 at the start (seen on sentinel; uvicorn then starts another). One
# process there: handlers run in a pool of threads and the answers are cached, so it is enough (D-041).
WORKERS = 1 if sys.platform == "win32" else 2

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"plain": {"format": "%(asctime)s %(levelname)-7s %(name)s: %(message)s"}},
    "handlers": {"stderr": {"class": "logging.StreamHandler", "formatter": "plain"}},
    "root": {"level": "INFO", "handlers": ["stderr"]},
}


def openapi_text() -> str:
    """The OpenAPI document as it is committed: sorted keys, two spaces, a newline at the end."""
    from .app import create_app

    return json.dumps(create_app(listen=False).openapi(), indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m soca_fm.api", description=__doc__)
    parser.add_argument("command", nargs="?", default="serve", choices=["serve", "openapi"])
    parser.add_argument("--host", default="127.0.0.1", help="address to listen on (default: this machine only)")
    parser.add_argument("--port", type=int, default=8001)
    parser.add_argument(
        "--workers",
        type=int,
        default=WORKERS,
        help="worker processes (default: 1 on Windows, 2 elsewhere)",
    )
    parser.add_argument("--write", action="store_true", help="openapi: write docs/openapi.json")
    parser.add_argument("--check", action="store_true", help="openapi: fail if docs/openapi.json is out of date")
    args = parser.parse_args(argv)

    if args.command == "openapi":
        text = openapi_text()
        if args.write:
            OPENAPI_FILE.write_text(text, encoding="utf-8", newline="\n")
        elif args.check:
            if not OPENAPI_FILE.exists() or OPENAPI_FILE.read_text(encoding="utf-8") != text:
                print(f"{OPENAPI_FILE} is out of date: run python -m soca_fm.api openapi --write", file=sys.stderr)
                return 1
        else:
            sys.stdout.write(text)
        return 0

    import uvicorn

    uvicorn.run(
        "soca_fm.api.app:create_app",
        factory=True,
        host=args.host,
        port=args.port,
        workers=args.workers,
        proxy_headers=True,  # Caddy, on this machine, says whose request it is
        forwarded_allow_ips="127.0.0.1",
        access_log=False,  # the application writes its own line per request
        server_header=False,
        log_config=LOGGING,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
