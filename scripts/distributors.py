"""Makes ``src/soca_fm/infra/distributors.csv``: which companies distribute electricity in each municipality.

Counted from the GURS cadastre of public infrastructure (``power_<date>.zip`` of the connector ``gurs_kgi``): the poles,
cabinets and transformer stations in the municipality, by the company that runs them. A company with less than ``LEAST`` of
them is left out. Their order says nothing: the cadastre is much thinner for some companies than for others. The database is only read (the borders). To run where the file is:

    python scripts/distributors.py > distributors.csv
"""

from __future__ import annotations

import csv
import sys
import tempfile
from collections import Counter
from pathlib import Path

import numpy as np
import shapely

from soca_fm.infra import supply, utilities
from soca_fm.store import db

LEAST = 0.05


def main() -> None:
    path = utilities.newest(Path("data"), "power")
    if path is None:
        raise SystemExit("no power_<date>.zip on disk: python -m soca_fm.ingest gurs_kgi --layers power")
    with db.connect() as conn:
        towns = conn.execute(
            "SELECT (attrs->'register'->>'code')::int, name, ST_AsBinary(ST_Transform(geom, 3794)) FROM entity "
            "WHERE type = 'municipality' AND valid_to IS NULL ORDER BY 1"
        ).fetchall()
    company, points = [], []
    with tempfile.TemporaryDirectory() as tmp:
        archive = utilities.Archive(path, tmp)
        try:
            runs = archive.managers("tocke")
            for eid, _k, _a1, _a2, _n, g in archive.objects("tocke", supply.KINDS):
                for number in runs.get(eid, set()) & utilities.DISTRIBUTION.keys():
                    company.append(utilities.DISTRIBUTION[number])
                    points.append(bytes(g))
        finally:
            archive.zip.close()
    tree = shapely.STRtree([shapely.from_wkb(bytes(g)) for _, _, g in towns])
    at, town = tree.query(shapely.force_2d(shapely.from_wkb(np.array(points, dtype=object))), predicate="intersects")
    found: dict[int, Counter[str]] = {}
    for i, k in zip(at, town, strict=True):
        found.setdefault(int(k), Counter())[company[i]] += 1
    out = csv.writer(sys.stdout, lineterminator="\n")
    out.writerow(["code", "municipality", "companies"])
    for k, (code, name, _) in enumerate(towns):
        of = found.get(k, Counter())
        out.writerow([code, name, ";".join(sorted(c for c, n in of.items() if n >= LEAST * of.total()))])


if __name__ == "__main__":
    main()
