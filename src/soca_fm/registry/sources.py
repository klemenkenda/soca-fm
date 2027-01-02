"""Sources: one row per connector, from what the connector says about itself.

``NAME``, ``DOMAIN``, ``DESCRIPTION`` and the ``PROVENANCE`` dict of every ingest module become a
row of ``source``; the whole dict is kept in ``meta``.

Who may see a source's data (PLAN.md O-4) is decided here, in ``ACCESS``: one line of reason per
source, for the owner to review. A source that is not listed is ``restricted``.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import psycopg

from soca_fm import admins_only

from . import credits, rows

ADMINS_ONLY = admins_only.NAMES  # seen by admins alone, whatever is granted (D-202)

# public: an open licence and nothing left to settle (PROVENANCE["watch"] is empty)
# restricted: licence not stated, conditions to settle, or non-commercial use only: needs a login
# internal: the team only
ACCESS: dict[str, tuple[str, str]] = {
    "arso_hydro": ("public", "CC BY 4.0, listed by ARSO on OPSI"),
    "arso_live": ("public", "CC BY 4.0, listed by ARSO on OPSI"),
    "arso_meteo": ("public", "CC BY 4.0, listed by ARSO on OPSI"),
    "cdse_stats": ("public", "Copernicus Sentinel data terms: free, full and open"),
    "bike_share": ("public", "Licence Ouverte 1.0 (JCDecaux) and CC0 1.0 (nextbike), named in the feeds"),
    "cmems": ("public", "Copernicus Marine Service licence: free with attribution"),
    "copernicus_cds": ("public", "CC BY 4.0 (ERA5, CAMS) and the CEMS-FLOODS licence"),
    "ecmwf_opendata": ("public", "CC BY 4.0 and the ECMWF terms of use"),
    "eea_aq": ("public", "CC BY 4.0 (EEA; coordinates from TOAR-II)"),
    "ehyd": ("public", "CC BY 4.0, stated on data.gv.at"),
    "dhmz": ("public", "Open Licence - The Republic of Croatia, stated by DHMZ for its XML files (D-224)"),
    "styria_hydro": ("public", "CC BY 4.0, stated for the open data interface of Land Steiermark (D-226)"),
    "energy_charts": ("public", "CC BY 4.0; prices only of zones the API names as open, never HR (D-179)"),
    "icon_eu": ("public", "CC BY 4.0, stated by DWD; named as 'Quelle: Deutscher Wetterdienst' (D-178)"),
    "erviss": ("public", "CC BY 4.0, stated by ECDC (D-171)"),
    "eurostat": ("public", "CC BY 4.0"),
    "firms": ("public", "NASA open data; credit and a link to the disclaimer (D-169)"),
    "geosphere": ("public", "CC BY 4.0 for all data that need no login"),
    "gurs_rpe": ("public", "CC BY 4.0, GURS general terms"),
    "census_grid": ("public", "CC BY 4.0, Eurostat's reuse policy"),
    "drsv_hidro": ("public", "CC BY 4.0, stated in the dataset's record on OPSI"),
    "gurs_kgi": ("public", "CC BY 4.0, GURS general terms"),
    "gurs_rn": ("public", "CC BY 4.0, GURS general terms"),
    "gurs_etn": ("public", "CC BY 4.0, GURS general terms; counts and medians only, no single deals (D-159)"),
    "gurs_kn": ("public", "CC BY 4.0, GURS general terms"),
    "lightning": ("public", "CC BY 4.0 (EUMETSAT core data)"),
    "meteoalarm": ("public", "CC BY 4.0, stated for all MeteoAlarm feeds"),
    "modis_ornl": ("public", "NASA open data"),
    "nasa_power": ("public", "NASA open data"),
    "osm": ("public", "ODbL 1.0: attribution, share-alike; kept separable by origin osm:<id>"),
    "pc_fvg": ("public", "CC BY 4.0, stated in the site's terms and in the API's description"),
    "drinking_water": (
        "restricted",
        "No terms found on mpv.si; NLZOH, which runs it, allows personal, non-commercial use of its own site (D-186)",
    ),
    "pis_permits": (
        "restricted",
        "PIS terms: free use with source and date, and also 'the user's own use' (read 2026-12-23): the stricter holds (D-184)",
    ),
    "police_accidents": ("public", "CC BY 4.0 on OPSI; daily counts, no personal data"),
    "published": (
        "public",
        "stated per dataset: CC BY 4.0, and CC BY-NC 4.0 for the traffic in Nova Gorica, shown with credit",
    ),
    "seismic": ("public", "CC BY 4.0 (EMSC)"),
    "soca_rules": (
        "public",
        "the project's own rules engine: threshold exceedances; each event keeps its series' class",
    ),
    "arso_river_quality": (
        "public",
        "CC BY-ND 4.0, stated by ARSO on the pages of these data; public by the user's decision of 24 Dec 2026, "
        "whether a database is an altered version is open (D-206): change it here if ARSO objects",
    ),
    "river_quality": (
        "public",
        "CC BY 4.0, stated in the Zenodo record of GRQA 1.4; the EEA reuse policy is CC BY 4.0 too",
    ),
    "sistat": ("public", "CC BY 4.0 (SURS tables on OPSI)"),
    "sunseed": ("internal", "smart meters of households; no licence text with the data"),
    "atena": ("internal", "crawls of 2014 and 2020 with licences that were never settled"),
    "zzzs_rizddz": ("restricted", "public register by law, but the licence of its publication is not stated"),
    "zgs": ("public", "no licence named; the manual allows use when the source is named"),
    "celje_cuts": (
        "internal",
        "Elektro Celje: non-commercial only, copying only with written permission, not given yet: admins only (D-202)",
    ),
    "power_cuts": (
        "restricted",
        "non-commercial use only (Elektro Gorenjska, Elektro Primorska): with a login only (D-145)",
    ),
    "sos112": ("restricted", "licence not stated; 112 detail needs a login (O-4)"),
    "arso_potresi": ("restricted", "licence of the event feed not stated"),
    "borzen": ("restricted", "licence not stated by the publisher"),
    "eimv": ("restricted", "non-commercial use only: with a login only (D-208)"),
    "airport_reports": (
        "restricted",
        "public domain by the US sites; reuse of reports from Slovenia not settled (D-217)",
    ),
    "maribor_air": ("restricted", "licence not stated by the publisher: with a login only (D-213)"),
    "ovf_soil": ("restricted", "terms of its own, not yet confirmed by the publisher: with a login only (D-225)"),
    "siwn": ("restricted", "licence not stated by the publisher: with a login only (D-222)"),
    "gorenjska_bike": ("restricted", "licence not stated by the publisher: with a login only (D-229)"),
    "posocje": (
        "restricted",
        "use allowed by the owner for four of nine stations, public display not answered: with a login only (D-221)",
    ),
    "sensware": ("restricted", "licence not stated by the publisher: with a login only (D-220)"),
    "sora_quality": ("restricted", "licence not stated by the publisher: with a login only (D-232)"),
    "hrastnica": ("restricted", "licence not stated by the publisher: with a login only (D-239)"),
    "tes_emissions": ("restricted", "licence not stated by the publisher: with a login only (D-241)"),
    "port_koper": ("restricted", "licence not stated by the publisher: with a login only (D-211)"),
    "lpt_parking": ("restricted", "licence not stated by the publisher (D-152)"),
    "calendar": ("restricted", "OpenHolidays is ODbL (share-alike): to settle"),
    "elektro_ljubljana": ("restricted", "open data without a named licence"),
    "eles": ("restricted", "licence not stated by the publisher"),
    "eles_slovenija": ("restricted", "licence not stated by the publisher"),
    "entsoe": ("restricted", "Transparency Platform terms: conditions to settle"),
    "entsog": ("restricted", "Transparency Platform terms: conditions to settle"),
    "eo_sites": ("restricted", "Sentinel and Landsat are open; the Earth Engine terms are to settle"),
    "eobs": ("restricted", "ECA&D: non-commercial research only"),
    "gee": ("restricted", "the data are open; the Earth Engine terms are to settle"),
    "gie": ("restricted", "re-use allowed when GIE is named: wording to settle"),
    "goriva": ("restricted", "licence not stated; the price repository has no licence file"),
    "jao": ("restricted", "JAO general terms: conditions to settle"),
    "nap": ("restricted", "terms accepted at registration; no public licence"),
    "nib_buoy": ("restricted", "licence not stated by the publisher"),
    "nova_gorica_traffic": ("restricted", "licence not stated by the publisher: with a login only (D-212)"),
    "open_meteo": ("restricted", "data CC BY 4.0, but the free API is for non-commercial use (D-009)"),
    "plants_live": ("restricted", "licence not stated by DEM and NEK"),
    "radioaktivnost": ("restricted", "licence not stated by the publisher"),
    "sensor_community": ("restricted", "DbCL 1.0: attribution wording to settle"),
    "static": ("restricted", "per layer; the notice for administrative boundaries is to settle"),
    "traffic": ("restricted", "counts are CC BY 4.0, the live counters come under the NAP terms"),
}


def access_class(name: str) -> str:
    return "internal" if name in admins_only.NAMES else ACCESS.get(name, ("restricted", ""))[0]


def describe(name: str, module: Any, raw: Path | None = None) -> dict[str, Any]:
    """The row of one ingest module. ``raw``: where the files are, for the dates in its credit."""
    prov = getattr(module, "PROVENANCE", None)
    prov = credits.filled(prov if isinstance(prov, dict) else {}, Path(raw) / name if raw else None)
    cited = credits.cited(module, name, Path(raw) if raw else None)
    files = module.originals(Path(raw)) if raw and hasattr(module, "originals") else []
    text = " ".join(str(getattr(module, "DESCRIPTION", "") or name).split())
    watch = prov.get("watch") or []
    watch = [watch] if isinstance(watch, str) else list(watch)

    def one(key: str) -> str | None:
        v = prov.get(key)
        return None if v in (None, "", []) else str(v)

    return {
        "name": name,
        "title": text,
        "domain": str(getattr(module, "DOMAIN", "") or "other"),
        "publisher": one("publisher"),
        "landing_url": one("landing"),
        "licence": one("licence"),
        "licence_url": one("licence_url"),
        "attribution": one("attribution"),
        "access_class": access_class(name),
        "watch": "; ".join(str(w) for w in watch) or None,
        "meta": json.dumps(
            {
                "provenance": prov,
                "access_reason": ACCESS.get(name, ("", "not listed in registry/sources.py"))[1],
                **({"citations": cited} if cited else {}),
                **({"originals": files} if files else {}),
            },
            ensure_ascii=False,
            sort_keys=True,
            default=str,
        ),
    }


def modules() -> dict[str, Any]:
    """{source name: ingest module} of every data source."""
    from soca_fm.ingest import provenance

    return provenance.sources()


def sync(conn: psycopg.Connection[Any], mods: dict[str, Any] | None = None, raw: Path | None = None) -> int:
    """Every ingest module -> ``source``. Returns the number of rows written or changed.

    What the registry itself keeps in ``meta`` (key ``registry``) and what the loader keeps there
    (key ``loader``: when the history of the source was loaded), the known ``gaps`` (``soca_fm.events.counts``) and when
    its first data came (``added``) are left as they are."""
    n = 0
    for name, module in sorted((mods if mods is not None else modules()).items()):
        row = describe(name, module, raw)
        row["meta"] = json.loads(row["meta"])
        n += rows.write(conn, "source", "name", row, kept=("registry", "loader", "gaps", "added", "in_file"))
    return n


def ensure(conn: psycopg.Connection[Any], name: str) -> int:
    """The id of a source, made with its name alone when no ingest module describes it
    (a folder under data/raw that nothing in the code writes any more).

    Another process may be making the same row (the loader and the registry both meet a new source):
    the insert then waits for it and does nothing, and the row is read again."""
    find = "SELECT source_id FROM source WHERE name = %s"
    row = conn.execute(find, [name]).fetchone()
    if row is None:
        row = conn.execute(
            "INSERT INTO source (name, title, domain, access_class, meta) VALUES (%s, %s, 'other', %s, %s::jsonb) "
            "ON CONFLICT (name) DO NOTHING RETURNING source_id",
            [name, name, access_class(name), json.dumps({"access_reason": "no ingest module of this name"})],
        ).fetchone()
    if row is None:
        row = conn.execute(find, [name]).fetchone()
    assert row is not None
    return int(row[0])
