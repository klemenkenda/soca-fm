"""ERVISS of ECDC: respiratory infections in Slovenia, week by week since June 2022.

  https://github.com/EU-ECDC/Respiratory_viruses_weekly_data (folder ``data``), renewed once a week

ERVISS is the European Respiratory Virus Surveillance Summary of ECDC and WHO/Europe; Slovenia's numbers
come from its network of sentinel practices (NIJZ). Two files are read:

  rates     ILIARIRates: consultations per 100,000 people for influenza-like illness (ILI) and acute
            respiratory infection (ARI), by age group
  viruses   sentinelTestsDetectionsPositivity: samples tested, virus found and share of positive samples,
            for influenza (with types), RSV and SARS-CoV-2

A file has all countries and all weeks (0.3 and 0.4 MB compressed). Once a day its header is asked for, and the
file is fetched only when its ETag changed; only the rows of Slovenia are kept.

A release can hold the previous one too: every row twice, but for the newest week. Where the two differ
nothing says which is the newer; those values are left out until a release settles them.

The time stamp is the Monday of the ISO week, as a calendar day.
"""

from __future__ import annotations

import datetime as dt
import io
import logging
import re

import pandas as pd

from . import common, updates
from .common import RateLimiter, get_session, parse_period, write_series_meta
from .contract import Connector, Options, Product
from .meta import SeriesMeta

NAME = "erviss"
DOMAIN = "socio"
DESCRIPTION = "ECDC ERVISS: flu-like illness and respiratory viruses in Slovenia, weekly since 2022"
AUTH = None
PAGE = "https://github.com/EU-ECDC/Respiratory_viruses_weekly_data"
API = "https://raw.githubusercontent.com/EU-ECDC/Respiratory_viruses_weekly_data/main/data"
PROVENANCE = dict(
    publisher="European Centre for Disease Prevention and Control (ECDC), with WHO/Europe; data of Slovenia from NIJZ",
    landing=PAGE,
    endpoints=[API],
    licence="CC BY 4.0",
    licence_url="https://www.ecdc.europa.eu/en/ecdc-intellectual-property-notices",
    attribution="Dataset provided by ECDC based on data provided by public health authorities of the EU/EEA "
    "countries and WHO (ERVISS), " + PAGE,
    credit="ECDC, ERVISS",
    notes="Changed by us: only Slovenia is kept, series are renamed, and values that a release gives twice and "
    "differently are left out (release of 18 December 2026: eight values of week 49, 30 November to 6 December).",
    checked="2026-12-23",
)
TABLES = {"rates": "ILIARIRates", "viruses": "sentinelTestsDetectionsPositivity"}
COUNTRY = "Slovenia"
RATES = {"ILIconsultationrate": "ili_rate", "ARIconsultationrate": "ari_rate"}
VIRUSES = {"tests": "virus_tests", "detections": "virus_detections", "positivity": "test_positivity"}
# (pathogen, type, subtype) -> (code, name)
KINDS = {
    ("Influenza", "Influenza", "total"): ("influenza", "influenza"),
    ("Influenza", "Influenza A", "A (unknown)"): ("influenza_a_unknown", "influenza A, subtype unknown"),
    ("Influenza", "Influenza A", "A(H1)pdm09"): ("influenza_a_h1pdm09", "influenza A(H1)pdm09"),
    ("Influenza", "Influenza A", "A(H3)"): ("influenza_a_h3", "influenza A(H3)"),
    ("Influenza", "Influenza B", "B (unknown)"): ("influenza_b_unknown", "influenza B, lineage unknown"),
    ("Influenza", "Influenza B", "B/Vic"): ("influenza_b_victoria", "influenza B/Victoria"),
    ("Influenza", "Influenza B", "B/Yam"): ("influenza_b_yamagata", "influenza B/Yamagata"),
    ("Influenza", "Influenza untyped", "Influenza untyped"): ("influenza_untyped", "influenza, type unknown"),
    ("RSV", "RSV", "RSV"): ("rsv", "RSV"),
    ("RSV", "RSV untyped", ""): ("rsv_untyped", "RSV, type unknown"),
    ("RSV", "RSV-A", ""): ("rsv_a", "RSV A"),
    ("RSV", "RSV-B", ""): ("rsv_b", "RSV B"),
    ("SARS-CoV-2", "SARS-CoV-2", "SARS-CoV-2"): ("sars_cov_2", "SARS-CoV-2"),
}
UNITS = {
    "ili_rate": "consultations per 100000 people per week",
    "ari_rate": "consultations per 100000 people per week",
    "virus_tests": "samples/week",
    "virus_detections": "samples/week",
    "test_positivity": "%",
}
log = logging.getLogger(__name__)

SPEC = Connector(
    name=NAME,
    domain=DOMAIN,
    title=DESCRIPTION,
    auth=AUTH,
    provenance=PROVENANCE,
    products=[
        Product(
            "weekly",
            mode="periodic",
            every=dt.timedelta(days=1),
            job="erviss",
            title="ECDC: respiratory infections, when a new week is out",
            timeout=dt.timedelta(minutes=30),
            late=dt.timedelta(days=3),
            chunked=False,
        )
    ],
)


def plan(product: str, opts: Options) -> list:
    """What is due is known from the provider's ETags: told by ``updates.refresh``."""
    return []


def _once(d: pd.DataFrame, keys: list[str], table: str) -> pd.DataFrame:
    """One row for each key; none for a key whose copies differ."""
    d = d.drop_duplicates([*keys, "value"])
    twice = d.duplicated(keys, keep=False)
    if twice.any():
        log.warning(
            "[%s] %s: %d values given twice and differently, left out", NAME, table, len(d[twice][keys].drop_duplicates())
        )
    return d[~twice]


def parse(text: str, table: str) -> tuple[pd.DataFrame, dict[str, dict]]:
    """One file -> (tidy frame, {series_id: variable, label and what else describes it})."""
    raw = pd.read_csv(io.StringIO(text), dtype=str, keep_default_na=False)
    raw = raw[raw["countryname"] == COUNTRY]
    names = RATES if table == "rates" else VIRUSES
    keys = ["yearweek", "indicator", "age"] + (
        [] if table == "rates" else ["pathogen", "pathogentype", "pathogensubtype"]
    )
    raw = _once(raw[["survtype", *keys, "value"]], ["survtype", *keys], table)
    survey = {"rates": "primary care syndromic", "viruses": "primary care sentinel"}[table]
    raw = raw[(raw["survtype"] == survey) & raw["indicator"].isin(names) & (raw["value"] != "")]
    if table == "viruses":
        raw = raw[raw["age"] == "total"]
    rows: list[tuple] = []
    about: dict[str, dict] = {}
    unknown = set()
    for r in raw.to_dict("records"):
        variable = names[r["indicator"]]
        if table == "rates":
            if not re.fullmatch(r"total|\d+-\d+|\d+\+", r["age"]):
                unknown.add(r["age"])
                continue
            code = r["age"].replace("+", "plus")
            label = "all ages" if code == "total" else f"age {r['age']}"
            more = {"age": r["age"]}
        else:
            kind = tuple("" if x == "NA" else x for x in (r["pathogen"], r["pathogentype"], r["pathogensubtype"]))
            if kind not in KINDS:
                unknown.add(" / ".join(kind))
                continue
            code, label = KINDS[kind]
            more = {"pathogen": r["pathogen"]}
        sid = f"{NAME}:si:{variable}:{code}"
        rows.append((sid, parse_period(r["yearweek"]), float(r["value"])))
        about[sid] = {"variable": variable, "label": label, **more}
    if unknown:
        log.error("[%s] %s: kinds we do not know, left out: %s", NAME, table, ", ".join(sorted(unknown)))
    df = pd.DataFrame(rows, columns=["series_id", "timestamp", "value"])
    if df["timestamp"].isna().any():
        raise ValueError(f"{table}: a week that cannot be read")
    return df, about


def meta(about: dict[str, dict], table: str) -> list[SeriesMeta]:
    out = []
    for sid, a in about.items():
        a = dict(a)
        variable = a.pop("variable")
        out.append(
            SeriesMeta(
                sid,
                domain=DOMAIN,
                variable=variable,
                unit=UNITS[variable],
                period="1 week",
                statistic="mean" if variable == "test_positivity" else "sum",
                time_label="local_day",
                time_source="feed",
                extra={"region": "SI", "dataset": table, **a},
            )
        )
    return out


def run(product: str, opts: Options) -> list[str]:
    sess, lim = get_session(), RateLimiter(1.0)
    tables = opts.items(list(TABLES))

    def listed() -> dict[str, str | None]:
        out = {}
        for t in tables:
            with lim:
                r = sess.head(f"{API}/{TABLES[t]}.csv", timeout=60)
            r.raise_for_status()
            out[t] = r.headers.get("ETag")
        return out

    def fetch(table: str) -> list[str]:
        with lim:
            r = sess.get(f"{API}/{TABLES[table]}.csv", timeout=300)
        r.raise_for_status()
        df, about = parse(r.content.decode("utf-8-sig"), table)
        if not opts.force:
            updates.check_whole(NAME, table, df)
        common.save_frame(df, NAME, table)
        write_series_meta(NAME, meta(about, table))
        return [table]

    return updates.refresh(NAME, tables, opts, listed=listed, older=lambda table, tag: True, fetch=fetch)
