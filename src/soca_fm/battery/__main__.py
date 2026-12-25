import argparse
import datetime as dt
import logging
import sys

from soca_fm import battery
from soca_fm.auth.access import Access
from soca_fm.battery import solar
from soca_fm.jobs.common import low_priority
from soca_fm.power_grid import ZONE
from soca_fm.store import db


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    ap = argparse.ArgumentParser(prog="python -m soca_fm.battery", description=(battery.__doc__ or "").split("\n")[0])
    ap.add_argument("--force", action="store_true", help="also when no price and no rule is new")
    ap.add_argument("--solar", action="store_true", help="with solar panels behind the same connection")
    a = ap.parse_args(argv)
    if a.solar:
        low_priority()
    with db.connect() as conn:
        of = solar.refresh if a.solar else battery.refresh
        said = of(conn, Access.system(), dt.datetime.now(ZONE).date(), force=a.force)
    logging.getLogger("soca_fm.battery").info("%s", said)
    return 0


if __name__ == "__main__":
    sys.exit(main())
