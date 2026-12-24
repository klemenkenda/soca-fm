"""ELES "Podatki Slovenija": 15-minute Slovenian electricity offtake by distribution company and production by source.

Source page: https://www.eles.si/podatki-slovenija, a public Power BI report. We send the same public
queries as the report in a browser (no login); the report id is read from the page on every run.
  consumption  MW per quarter hour, 2023-01->: net offtake of each of the five distribution networks
               (Elektro Ljubljana, Maribor, Celje, Gorenjska, Primorska) from the transmission grid, large
               customers on the transmission grid, pumping at Avce, and national totals
  production   MW per quarter hour and energy source, 2023-01->; measured on the transmission grid plus
               ELES's ESTIMATE of plants on the distribution grid (solar, small hydro, biomass, ...)
  installed    monthly installed power and number of plants per source and self-supply scheme

The distribution-company series are NOT the consumption of end users: rooftop solar lowers them, and they can be
negative on sunny days. National gross consumption (gross_est) adds the estimated self-consumption.
Timestamps are the UTC start of the interval (checked against the hourly ``eles`` source). The source has no
data for one hour on each autumn clock change. Net consumption is published about 80 days later than the
rest, so the last months are refreshed once a day. Values are kept as published, spikes included.

In between a run takes only the last two days (``recent_<dataset>``, written over each time), about 20 kB. To find
the report's address costs 140 kB, so it is remembered for a day (D-125).
"""

from __future__ import annotations

import base64
import datetime as dt
import json
import re
import time

import pandas as pd

from . import common
from .chunks import Chunk, run_chunks
from .common import RateLimiter, write_series_meta
from .contract import Connector, Options, Product
from .http import calm_session
from .meta import SeriesMeta

NAME = "eles_slovenija"
DOMAIN = "energy"
DESCRIPTION = "ELES Podatki Slovenija: 15-min offtake per distribution company and production by source, since 2023"
AUTH = None
PAGE = "https://www.eles.si/podatki-slovenija"
PROVENANCE = dict(
    publisher="ELES, d.o.o. (Slovenian electricity transmission system operator)",
    landing=PAGE,
    endpoints=[PAGE, "https://wabi-north-europe-o-primary-api.analysis.windows.net/public/reports/querydata"],
    licence="not stated by the publisher",
    licence_url=PAGE,
    attribution="Vir: ELES, d.o.o., https://www.eles.si/podatki-slovenija",
    notes="Read through the public queries of the embedded Power BI report; this is not a documented API and can "
    "change without notice. No licence or re-use terms found. Treated as research use with attribution; ask "
    "ELES before redistributing the data.",
    watch=[
        "no licence stated: research use with attribution; ask ELES before redistributing",
        "undocumented interface: can break when ELES changes the report",
    ],
    checked="2026-12-19",
)

FIRST = dt.date(2023, 1, 1)
TOP = 30000  # most rows Power BI returns for one query
SPAN_DAYS = 14  # 14 days x 96 x 12 series = 16 128 rows
REFRESH_MONTHS = 4
TABLES = {  # dataset -> (table, id column, {source id: (variable, label)})
    "consumption": (
        "Consumption",
        "ConsumptionPointId",
        {
            "PrevzemELLJizPO": (
                "offtake_elektro_ljubljana",
                "Net offtake of Elektro Ljubljana from the transmission grid",
            ),
            "PrevzemELMBizPO": ("offtake_elektro_maribor", "Net offtake of Elektro Maribor from the transmission grid"),
            "PrevzemELCEizPO": ("offtake_elektro_celje", "Net offtake of Elektro Celje from the transmission grid"),
            "PrevzemELGOizPO": (
                "offtake_elektro_gorenjska",
                "Net offtake of Elektro Gorenjska from the transmission grid",
            ),
            "PrevzemELPRIMizPO": (
                "offtake_elektro_primorska",
                "Net offtake of Elektro Primorska from the transmission grid",
            ),
            "Odjem ZDS": ("offtake_large_customers", "Offtake of large customers on the transmission grid"),
            "OdjemDistribucije": ("offtake_distribution", "Net offtake of all distribution networks"),
            "OdjemPrenosno": ("offtake_transmission", "Offtake from the transmission grid, without pumping at Avce"),
            "OcenjenDejanskiNeto": ("consumption_net", "Metered net consumption of Slovenia"),
            "OcenjenDejanskiBruto": (
                "consumption_gross_est",
                "Estimated gross consumption of Slovenia, with self-consumption",
            ),
            "ČHE Avče LOAD": ("pumping_avce", "Pumping load of the Avce pumped-storage plant"),
        },
    ),
    "production": (
        "Production",
        "EnergySourceId",
        {
            "B01": ("production_biomass", "Biomass production"),
            "B02": ("production_coal", "Coal and lignite production"),
            "B04": ("production_gas", "Natural gas production"),
            "B06": ("production_oil", "Gas oil production"),
            "B10": ("production_pumped_storage", "Avce pumped-storage production"),
            "B11": ("production_hydro", "Hydro production"),
            "B14": ("production_nuclear", "Production of NEK (Krško nuclear plant, whole plant)"),
            "B15": ("production_other_renewable", "Other renewable production"),
            "B16": ("production_solar", "Solar production"),
            "B17": ("production_waste", "Waste incineration production"),
            "B19": ("production_wind", "Wind production"),
            "B20": ("production_other_nonrenewable", "Other non-renewable production"),
            "B25": ("production_storage", "Battery storage"),
        },
    ),
}
REFRESH_OPEN = dt.timedelta(hours=20)  # the open months are asked again once a day
RECENT_DAYS = 2  # yesterday and today: more than lies between two refreshes of the open months
SPEC = Connector(
    name=NAME,
    domain=DOMAIN,
    title=DESCRIPTION,
    auth=AUTH,
    provenance=PROVENANCE,
    products=[
        Product(
            "data",
            mode="periodic",
            every=dt.timedelta(minutes=15),
            job="eles_slovenija",
            title="ELES line flows",
            timeout=dt.timedelta(minutes=360),
            late=dt.timedelta(hours=6),
        )
    ],
)  # --only picks consumption, production and installed
SCHEMES = {
    "PS.1B PS.2": "metered",
    "PS.3A": "selfsupply_individual",
    "PS.3B": "selfsupply_community",
    "Skupaj": "total",
}


def _col(alias: str, prop: str) -> dict:
    return {"Column": {"Expression": {"SourceRef": {"Source": alias}}, "Property": prop}}


def _sum(expr: dict) -> dict:
    return {"Aggregation": {"Expression": expr, "Function": 0}}


def decode(dataset: dict, ncol: int) -> list[list]:
    """Rows of a Power BI result: R = bit mask of values repeated from the row above, Ø = of nulls."""
    out, prev, schema = [], [None] * ncol, []
    dicts = dataset.get("ValueDicts", {})
    for row in dataset["PH"][0]["DM0"]:
        schema = row.get("S", schema)
        cells, rep, nul, cur = iter(row.get("C", [])), row.get("R", 0), row.get("Ø", 0), []
        for i in range(ncol):
            if nul >> i & 1:
                v = None
            elif rep >> i & 1:
                v = prev[i]
            else:
                v = next(cells)
                if schema[i].get("DN") and isinstance(v, int):
                    v = dicts[schema[i]["DN"]][v]
            cur.append(v)
        out.append(cur)
        prev = cur
    return out


class Report:
    """The public Power BI report embedded in the ELES page."""

    def __init__(self):
        self.sess, self.lim = calm_session(), RateLimiter(1.5)
        self.remembered = self._recall()
        if not self.remembered:
            self._find()

    @staticmethod
    def _memory():
        return common.CACHE_DIR / "eles_report.json"

    def _recall(self) -> bool:
        """Take the address found less than a day ago."""
        try:
            known = json.loads(self._memory().read_text(encoding="utf-8"))
            if not 0 <= time.time() - known["found"] < REFRESH_OPEN.total_seconds():
                return False
            self.api, self.model, key = known["api"], known["model"], known["key"]
        except (OSError, ValueError, KeyError, TypeError):
            return False
        self.sess.headers["X-PowerBI-ResourceKey"] = key
        return True

    def _find(self) -> None:
        self.remembered = False
        m = re.search(r"app\.powerbi\.com/view\?r=([\w=-]+)", self._get(PAGE).text)
        if not m:
            raise RuntimeError("ELES page layout changed: no Power BI report found")
        key = json.loads(base64.b64decode(m.group(1) + "=="))["k"]
        host = re.search(
            r"resolvedClusterUri\s*=\s*'([^']+)'", self._get(f"https://app.powerbi.com/view?r={m.group(1)}").text
        )
        if not host:
            raise RuntimeError("Power BI page layout changed: no cluster address found")
        self.api = host.group(1).rstrip("/").replace("-redirect", "-api") + "/public/reports"
        self.sess.headers["X-PowerBI-ResourceKey"] = key
        self.model = self._get(f"{self.api}/{key}/modelsAndExploration?preferReadOnlySession=true").json()["models"][0][
            "id"
        ]
        memory = self._memory()
        memory.parent.mkdir(parents=True, exist_ok=True)
        part = memory.with_name(memory.name + ".part")
        part.write_text(
            json.dumps({"found": time.time(), "api": self.api, "model": self.model, "key": key}), encoding="utf-8"
        )
        part.replace(memory)

    def _get(self, url):
        with self.lim:
            r = self.sess.get(url, timeout=90)
        r.raise_for_status()
        return r

    def query(self, tables: dict, select: list, where: list = ()) -> list[list]:
        try:
            return self._query(tables, select, where)
        except (OSError, ValueError, LookupError, RuntimeError):  # requests' errors are OSErrors
            if not self.remembered:
                raise
        self._find()  # the report may have moved since its address was found
        return self._query(tables, select, where)

    def _query(self, tables: dict, select: list, where: list = ()) -> list[list]:
        q = {
            "Version": 2,
            "From": [{"Name": a, "Entity": e, "Type": 0} for a, e in tables.items()],
            "Select": [{**s, "Name": f"c{i}"} for i, s in enumerate(select)],
            "Where": [{"Condition": w} for w in where],
        }
        cmd = {
            "Query": q,
            "Binding": {
                "Primary": {"Groupings": [{"Projections": list(range(len(select)))}]},
                "DataReduction": {"DataVolume": 6, "Primary": {"Window": {"Count": TOP}}},
                "Version": 1,
            },
        }
        body = {
            "version": "1.0.0",
            "cancelQueries": [],
            "modelId": self.model,
            "queries": [{"QueryId": "", "Query": {"Commands": [{"SemanticQueryDataShapeCommand": cmd}]}}],
        }
        with self.lim:
            r = self.sess.post(f"{self.api}/querydata?synchronous=true", json=body, timeout=180)
        r.raise_for_status()
        data = r.json()["results"][0]["result"]["data"]
        ds = data.get("dsr", {}).get("DS", [{}])[0]
        if "PH" not in ds:
            raise RuntimeError(f"Power BI query failed: {json.dumps(data)[:400]}")
        if "RT" in ds:  # restart token = the result was cut
            raise RuntimeError("Power BI result was truncated: use a shorter time span")
        return decode(ds, len(select))


def quarter_hours(rep: Report, dataset: str, a: dt.date, b: dt.date) -> pd.DataFrame:
    """One dataset for the UTC days [a, b)."""
    table, id_col, ids = TABLES[dataset]
    t, rows = _col("c", "DateTimeUTC"), []
    while a < b:
        e = min(a + dt.timedelta(days=SPAN_DAYS), b)
        where = [
            {"Comparison": {"ComparisonKind": k, "Left": t, "Right": {"Literal": {"Value": f"datetime'{d}T00:00:00'"}}}}
            for k, d in ((2, a), (3, e))
        ]
        rows += rep.query(
            {"d": table, "c": "calendar of Time"}, [t, _col("d", id_col), _sum(_col("d", "QtyMW"))], where
        )
        a = e
    df = pd.DataFrame(rows, columns=["t", "id", "value"])
    df["value"] = pd.to_numeric(df["value"], errors="coerce")
    df = df[df["id"].isin(list(ids))].dropna()
    return pd.DataFrame(
        {
            "series_id": [f"{NAME}:{ids[i][0]}" for i in df["id"]],
            "timestamp": pd.to_datetime(df["t"], unit="ms", utc=True),
            "value": df["value"],
        }
    )


def installed(rep: Report) -> tuple[pd.DataFrame, list[SeriesMeta]]:
    rows = rep.query(
        {"d": "InstalledPower"},
        [_col("d", c) for c in ("Date", "EnergySourceType", "MeteringSchemeId", "ratedPower", "MeterNum")],
    )
    out, meta = [], {}
    for t, src, scheme, mw, n in rows:
        if src not in TABLES["production"][2] or scheme not in SCHEMES:
            continue
        name = TABLES["production"][2][src][0].removeprefix("production_")
        for var, unit, v in (("installed_power", "MW", mw), ("plants", "count", n)):
            if v is None:
                continue
            sid = f"{NAME}:{var}:{name}:{SCHEMES[scheme]}"
            out.append((sid, pd.Timestamp(t, unit="ms", tz="UTC"), float(v)))
            meta[sid] = SeriesMeta(
                sid,
                domain=DOMAIN,
                variable=var,
                unit=unit,
                period="1 month",
                time_source="feed",
                extra={
                    "freq": "1M",
                    "label": f"{'Installed power' if unit == 'MW' else 'Number of plants'}, "
                    f"{name.replace('_', ' ')}, {SCHEMES[scheme].replace('_', ' ')}",
                    "dataset": "installed",
                    "region": "SI",
                    "covariate_type": "past",
                    "provenance": f"ELES d.o.o., {PAGE}",
                },
            )
    return pd.DataFrame(out, columns=["series_id", "timestamp", "value"]), list(meta.values())


def quarter_hour_meta(datasets) -> list[SeriesMeta]:
    return [
        SeriesMeta(
            f"{NAME}:{var}",
            domain=DOMAIN,
            variable=var,
            unit="MW",
            period="15 minutes",
            time_label="period_start",
            time_source="feed",
            extra={
                "freq": "15min",
                "label": label,
                "dataset": dataset,
                "region": "SI",
                "covariate_type": "past",
                "timestamp_note": "UTC start of the quarter hour",
                "provenance": f"ELES d.o.o., {PAGE}",
            },
        )
        for dataset in datasets
        for var, label in TABLES[dataset][2].values()
        if var != "production_storage"
    ]  # only in the installed-power table


def plan(product: str, opts: Options) -> list[Chunk]:
    """One file per dataset and month (UTC days; the first window starts on 31 December 2022, the first
    local day), and ``installed``. The last REFRESH_MONTHS months of each dataset and ``installed`` are
    open: they are asked again on every run. The window of a chunk is its ``item``: (dataset, from, until)."""
    end = (opts.end or opts.today) + dt.timedelta(days=1)
    months = pd.period_range(max(opts.start or FIRST, FIRST), end - dt.timedelta(days=1), freq="M")
    out = []
    for dataset in TABLES:
        if not opts.wants(dataset):
            continue
        for i, m in enumerate(months):
            a = m.start_time.date() - dt.timedelta(days=m.start_time.date() == FIRST)
            b = min((m + 1).start_time.date(), end)
            out.append(
                Chunk(
                    f"{dataset}_{m.year}_{m.month:02d}",
                    a,
                    b - dt.timedelta(days=1),
                    i >= len(months) - REFRESH_MONTHS,
                    (dataset, a, b),
                )
            )
    if opts.wants("installed"):
        out.append(Chunk("installed", open=True, item=("installed", None, None)))
    return out


def recent(opts: Options) -> list[Chunk]:
    """The last days of each dataset, for a run that reaches the present. They are in the open months too, so
    ``plan`` does not list them."""
    if opts.start or opts.end:
        return []
    until = opts.today + dt.timedelta(days=1)
    a = until - dt.timedelta(days=RECENT_DAYS)
    return [Chunk(f"recent_{d}", a, opts.today, True, (d, a, until)) for d in TABLES if opts.wants(d)]


def run(product: str, opts: Options) -> list[str]:
    unknown = [x for x in opts.only or () if x not in (*TABLES, "installed")]
    if unknown:
        raise SystemExit(f"{NAME}: unknown item {unknown} (known: {', '.join((*TABLES, 'installed'))})")
    chunks = plan(product, opts)
    rep: list[Report] = []  # made when the first chunk needs it
    meta: dict[str, list[SeriesMeta]] = {}

    def fetch_one(c: Chunk):
        if not rep:
            rep.append(Report())
        dataset, a, b = c.item
        if dataset == "installed":
            df, meta["installed"] = installed(rep[0])
            return df
        return quarter_hours(rep[0], dataset, a, b)

    def after(c: Chunk, df) -> None:
        if c.name == "installed":
            write_series_meta(NAME, meta.pop("installed"))

    names = run_chunks(NAME, chunks, fetch_one, opts, refresh_open_after=REFRESH_OPEN, after=after)
    # what the open months have just brought is not asked again
    late = [c for c in recent(opts) if f"{c.item[0]}_{opts.today:%Y_%m}" not in names]
    names += run_chunks(NAME, late, fetch_one, opts, refresh_open_after=dt.timedelta(0), after=after)
    if not opts.dry_run:
        write_series_meta(NAME, quarter_hour_meta([d for d in TABLES if opts.wants(d)]))
    return names
