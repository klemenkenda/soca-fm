"""``python -m soca_fm.training_data judge | export``."""

import sys

from . import count, export

if __name__ == "__main__":
    what, rest = (sys.argv[1] if len(sys.argv) > 1 else ""), sys.argv[2:]
    if what == "judge":
        sys.exit(count.main(rest))
    if what == "export":
        sys.exit(export.main(rest))
    sys.exit("python -m soca_fm.training_data judge | export (each with --help)")
