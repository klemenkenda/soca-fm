"""Census 2021 population grid of Eurostat (GISCO): residents per cell of 1 km, Slovenia's part.

layer             file of the publisher                    size     what is kept
population_2021   Eurostat_Census-GRID_2021_V3.zip       566 MB     CENSUS_GRID_N_SI_2021.csv (41 MB): what
                                                                    SURS reported, 13 counts per cell

The archive holds all of Europe. Only Slovenia's own file is kept, byte for byte as it is in the
archive (packed again): ``raw/census_grid/files/population_2021_<yyyymmdd>.zip``, under the date the
server gives for the archive. In the merged European table a cell on the border counts the
residents of both countries; in Slovenia's file only its own, so that file is the one to use.

Cells are squares of the grid ETRS89-LAEA (EPSG:3035); ``CRS3035RES1000mN2581000E4581000`` is the
cell whose south-west corner is at N 2,581,000, E 4,581,000. The importer is ``soca_fm.infra.population``.
"""

from __future__ import annotations

import io
import logging
import tempfile
import zipfile
from typing import IO

from .common import get_session, save_raw, source_dir
from .contract import Alias, Connector, Options, Product
from .drsv_hidro import file_name, published

NAME = "census_grid"
DOMAIN = "static"
DESCRIPTION = "Census 2021 population grid (1 km) of Eurostat: residents by age group, Slovenia"
AUTH = None
PROVENANCE = dict(
    publisher="Eurostat (GISCO); the counts of Slovenia are reported by SURS",
    landing="https://ec.europa.eu/eurostat/web/gisco/geodata/population-distribution/geostat",
    endpoints=["https://gisco-services.ec.europa.eu/census/2021/"],
    docs="https://ec.europa.eu/eurostat/cache/metadata/EN/cens_21_esmscs21_si.htm",
    licence="CC BY 4.0: Eurostat's general reuse policy (Commission Decision 2011/833/EU), reuse is free when the "
    "source is named",
    licence_short="CC BY 4.0",
    licence_url="https://ec.europa.eu/eurostat/help/copyright-notice",
    attribution="Eurostat, Census 2021 population grid, version 3; data of Slovenia: SURS",
    notes="Reference day 1 January 2021. The archive of Europe is read and only Slovenia's file kept, unchanged.",
    watch=[],
    checked="2026-12-21",
)

BASE = "https://gisco-services.ec.europa.eu/census/2021/"
LAYERS = {"population_2021": "Eurostat_Census-GRID_2021_V3.zip"}
COUNTRIES = "ESTAT_Census_2021_country.csv.zip"  # inside the archive: a zip of one CSV per country
MEMBER = "CENSUS_GRID_N_SI_2021.csv"
log = logging.getLogger(__name__)

SPEC = Connector(
    name=NAME,
    domain=DOMAIN,
    title=DESCRIPTION,
    auth=AUTH,
    provenance=PROVENANCE,
    products=[Product("population", mode="backfill", chunked=False)],
    # not in the scheduler's download queue: a census is published once in ten years
    aliases=[Alias("--layers", to="only")],
)


def slovenia(archive: IO[bytes]) -> bytes:
    """Slovenia's file out of the European archive, as a zip of its own."""
    with zipfile.ZipFile(archive) as outer:
        inner = next((n for n in outer.namelist() if n.endswith("/" + COUNTRIES)), None)
        if inner is None:
            raise RuntimeError(f"[{NAME}] the archive holds no {COUNTRIES}")
        with outer.open(inner) as f, zipfile.ZipFile(f) as countries:
            data = countries.read(MEMBER)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(zipfile.ZipInfo(MEMBER), data, zipfile.ZIP_DEFLATED)  # no clock in it: the same bytes every time
    return out.getvalue()


def run(product: str, opts: Options) -> list[str]:
    """Download the archive if its version is not on disk and keep Slovenia's file. Returns the file
    names written (in a dry run: the layers that would be asked for)."""
    layers = opts.items(LAYERS)
    unknown = [x for x in layers if x not in LAYERS]
    if unknown:
        raise SystemExit(f"{NAME}: unknown layer {unknown[0]!r} (known: {', '.join(LAYERS)})")
    if opts.dry_run:
        return layers
    sess = get_session()
    written: list[str] = []
    for layer in layers:
        with sess.get(BASE + LAYERS[layer], stream=True, timeout=600) as r:
            r.raise_for_status()
            name = file_name(layer, published(r.headers))
            if (source_dir(NAME) / "files" / name).exists():
                log.info("[%s] %s: %s is on disk already", NAME, layer, name)
                continue
            with tempfile.TemporaryFile() as tmp:  # 566 MB: not in memory
                n = 0
                for block in r.iter_content(1 << 20):
                    n += tmp.write(block)
                announced = r.headers.get("Content-Length")
                if announced and int(announced) != n:
                    raise RuntimeError(f"[{NAME}] {layer}: {n} bytes read, {announced} announced")
                data = slovenia(tmp)
        save_raw(data, NAME, name)
        log.info("[%s] %s: %s, %.1f MB of an archive of %.0f MB", NAME, layer, name, len(data) / 1e6, n / 1e6)
        written.append(name)
    return written
