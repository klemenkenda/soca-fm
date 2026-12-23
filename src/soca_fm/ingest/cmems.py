"""Copernicus Marine (CMEMS) — northern Adriatic near Koper/Piran.

Requires ``pip install copernicusmarine`` (extra: soca-fm[marine]) and a free
account: COPERNICUSMARINE_SERVICE_USERNAME / COPERNICUSMARINE_SERVICE_PASSWORD
(env or configs/secrets.env), or a prior ``copernicusmarine login``.

Products (Mediterranean, 4.2 km model / L4 obs):
  sst_rep    cmems_SST_MED_SST_L4_REP_OBSERVATIONS_010_021   SST L4 reprocessed, daily
  sst_nrt    cmems_obs-sst_med_phy_nrt_l4-0.063deg_P1D-m     SST L4 NRT, daily
  ssh_my     cmems_mod_med_phy-ssh_my_4.2km_PT1H-m           sea-surface height reanalysis, hourly
  temp_my    cmems_mod_med_phy-temp_my_4.2km_P1D-m           temperature reanalysis, daily (top layer)
  wav_my     cmems_mod_med_wav_my_4.2km_PT1H-i               waves reanalysis, hourly
  ssh_anfc   cmems_mod_med_phy-ssh_anfc_4.2km_PT15M-i        SSH analysis/forecast, 15-min

One chunk per product and year (box 13.3–13.8E, 45.4–45.7N): the subset is kept as
NetCDF under raw/cmems/files/ and converted to tidy series, one per sea grid cell:
    cmems:<product>:<lat>_<lon>:<variable>
The job ``cmems_recent`` (weekly, D-188) first asks the catalogue when each dataset was updated. Only for one
updated since does it fetch the days after ours, and some before them (``BACK``), into ``<product>_<year>_since.nc``.

Each product's time coverage is read from the service first; years outside it are
marked empty. The in-situ Koper tide gauge is in ARSO hydro (station 9350).
License: Copernicus Marine Service (free, attribution "E.U. Copernicus Marine Service Information").
"""

from __future__ import annotations

import datetime as dt
import logging

import pandas as pd

from . import recent
from .chunks import NEVER, SKIPPED, Chunk, run_chunks
from .common import get_secret, note_request, out_path, record_retrieval, source_dir, write_series_meta
from .contract import Alias, Connector, Download, Options, Product
from .meta import SeriesMeta
from .meta import period as meta_period

NAME = "cmems"
DOMAIN = "marine"
DESCRIPTION = "Copernicus Marine Adriatic subsets near Koper: SST, sea level, sea temperature, waves (reanalysis + NRT)"
AUTH = "COPERNICUSMARINE_SERVICE_USERNAME / COPERNICUSMARINE_SERVICE_PASSWORD"
PROVENANCE = dict(
    publisher="Copernicus Marine Service (Mercator Ocean International)",
    landing="https://data.marine.copernicus.eu/products",
    endpoints=["copernicusmarine toolbox: subset() against the Copernicus Marine Data Store"],
    licence="Copernicus Marine Service licence (free; attribution required)",
    licence_short="Copernicus Marine licence",
    licence_url="https://marine.copernicus.eu/user-corner/service-commitments-and-licence",
    attribution="This study has been conducted using E.U. Copernicus Marine Service Information; each product with "
    "its DOI on the page Data and licences",
    products={
        "cmems_SST_MED_SST_L4_REP_OBSERVATIONS_010_021": "E.U. Copernicus Marine Service (2015). Mediterranean Sea - "
        "High Resolution L4 Sea Surface Temperature Reprocessed. Mercator Ocean International. "
        "https://doi.org/10.48670/moi-00173",
        "cmems_obs-sst_med_phy_nrt_l4-0.063deg_P1D-m": "E.U. Copernicus Marine Service (2015). Mediterranean Sea High "
        "Resolution and Ultra High Resolution Sea Surface Temperature Analysis (SST_MED_PHY_L4_NRT_010_004). "
        "Mercator Ocean International. https://doi.org/10.48670/moi-00172",
        "cmems_mod_med_phy-ssh_my_4.2km_PT1H-m, cmems_mod_med_phy-temp_my_4.2km_P1D-m": "E.U. Copernicus Marine "
        "Service (2025). Mediterranean Sea Physics Reanalysis (MEDSEA_MULTIYEAR_PHY_006_004). Mercator Ocean "
        "International. https://doi.org/10.48670/mds-00375",
        "cmems_mod_med_wav_my_4.2km_PT1H-i": "E.U. Copernicus Marine Service (2025). Mediterranean Sea Waves "
        "Reanalysis (MEDSEA_MULTIYEAR_WAV_006_012). Mercator Ocean International. "
        "https://doi.org/10.48670/mds-00376",
        "cmems_mod_med_phy-ssh_anfc_4.2km_PT15M-i": "E.U. Copernicus Marine Service (2025). Mediterranean Sea Physics "
        "Analysis and Forecast (MEDSEA_ANALYSISFORECAST_PHY_006_013). Mercator Ocean International. "
        "https://doi.org/10.48670/mds-00359",
    },
    held={
        "cmems_SST_MED_SST_L4_REP_OBSERVATIONS_010_021": ["sst_rep_*"],
        "cmems_obs-sst_med_phy_nrt_l4-0.063deg_P1D-m": ["sst_nrt_*"],
        "cmems_mod_med_phy-ssh_my_4.2km_PT1H-m, cmems_mod_med_phy-temp_my_4.2km_P1D-m": ["ssh_my_*", "temp_my_*"],
        "cmems_mod_med_wav_my_4.2km_PT1H-i": ["wav_my_*"],
        "cmems_mod_med_phy-ssh_anfc_4.2km_PT15M-i": ["ssh_anfc_*"],
    },
    notes="How to cite: https://help.marine.copernicus.eu/en/articles/"
    "4444611-how-to-cite-or-reference-copernicus-marine-products-and-services. "
    "Dataset-to-product mapping and DOIs from the Copernicus Marine STAC catalogue; cite the product version "
    "actually used (the dataset id is part of every retrieval record).",
    checked="2026-12-19",
)

BOX = dict(minimum_longitude=13.3, maximum_longitude=13.8, minimum_latitude=45.4, maximum_latitude=45.7)
PRODUCTS = {  # dataset id, variables, first year, depth range (m) or None, frequency
    "sst_rep": ("cmems_SST_MED_SST_L4_REP_OBSERVATIONS_010_021", ["analysed_sst"], 1982, None, "1D"),
    "sst_nrt": ("cmems_obs-sst_med_phy_nrt_l4-0.063deg_P1D-m", ["analysed_sst"], 2008, None, "1D"),
    "ssh_my": ("cmems_mod_med_phy-ssh_my_4.2km_PT1H-m", ["zos"], 1987, None, "1h"),
    "temp_my": ("cmems_mod_med_phy-temp_my_4.2km_P1D-m", ["thetao"], 1987, (0, 5), "1D"),
    "wav_my": ("cmems_mod_med_wav_my_4.2km_PT1H-i", ["VHM0", "VMDR", "VTM10"], 1993, None, "1h"),
    "ssh_anfc": ("cmems_mod_med_phy-ssh_anfc_4.2km_PT15M-i", ["zos"], 2023, None, "15min"),
}
# how late a dataset has a day: the reanalyses come a month at a time, weeks after it
SETTLE = {p: dt.timedelta(days=5 if p in ("sst_nrt", "ssh_anfc") else 60) for p in PRODUCTS}
# the days before our newest that are asked for again: they may have been corrected
BACK = {p: 10 if p in ("sst_nrt", "ssh_anfc") else 31 for p in PRODUCTS}
# days without a newer value before the job reports it; how often the reanalyses come is not known well
QUIET = {p: 13 if p in ("sst_nrt", "ssh_anfc") else 120 for p in PRODUCTS}
DEFAULT = ("sst_rep", "sst_nrt", "ssh_my", "temp_my", "wav_my")  # ssh_anfc only when asked for
log = logging.getLogger(__name__)

SPEC = Connector(
    name=NAME,
    domain=DOMAIN,
    title=DESCRIPTION,
    auth=AUTH,
    provenance=PROVENANCE,
    products=[
        Product("subsets", mode="backfill"),
        Product(
            "recent",
            mode="periodic",
            every=dt.timedelta(days=7),
            job="cmems_recent",
            args="recent",
            title="Copernicus Marine: new days of the datasets that were updated",
            at="Sun 03:10",
            timeout=dt.timedelta(hours=2),
            late=dt.timedelta(days=9),
            chunked=False,
        ),
    ],
    default=("subsets",),
    aliases=[Alias("--products", to="only")],
    # the commands of the scheduler's download queue
    downloads=[
        Download("", queue="credentials:cmems"),
    ],
)


def plan(product: str, opts: Options) -> list[Chunk]:
    """One chunk per dataset and year, ``<dataset>_<year>``, from the dataset's first year. The year of
    the end date is still growing: it is open and fetched again every run (``--start`` counts by year)."""
    end = opts.end_or_yesterday()
    out = []
    for prod in opts.items(DEFAULT):
        if prod not in PRODUCTS:
            raise SystemExit(f"cmems: unknown product {prod!r} (known: {', '.join(PRODUCTS)})")
        first = PRODUCTS[prod][2]
        for y in range(max(opts.start.year if opts.start else first, first), end.year + 1):
            out.append(
                Chunk(
                    f"{prod}_{y}",
                    dt.date(y, 1, 1),
                    min(dt.date(y, 12, 31), end),
                    y == end.year,
                    prod,
                    settle=SETTLE[prod],
                )
            )
    return out


def coverage(cm, dataset_id, user, pwd) -> tuple[pd.Timestamp, pd.Timestamp] | None:
    """Time coverage of a dataset (lazy open: metadata only)."""
    try:
        ds = cm.open_dataset(dataset_id=dataset_id, username=user, password=pwd, **BOX)
        t = pd.to_datetime(ds["time"].values)
        return t.min(), t.max()
    except Exception as e:
        log.warning("CMEMS %s: coverage unknown (%s)", dataset_id, e)
        return None


def to_tidy(nc_path, prod) -> tuple[pd.DataFrame, list[dict]]:
    df, meta = tidy(nc_path, prod)
    return df, [m.record() for m in meta]


def tidy(nc_path, prod) -> tuple[pd.DataFrame, list[SeriesMeta]]:
    import xarray as xr

    _, vars_, _, depth, freq = PRODUCTS[prod]
    frames, meta = [], []
    with xr.open_dataset(nc_path) as ds:
        if depth and "depth" in ds.dims:
            ds = ds.isel(depth=0)  # top layer
        for v in vars_:
            if v not in ds:
                continue
            da = ds[v]
            df = da.to_dataframe().reset_index().dropna(subset=[v])  # land cells are NaN
            if df.empty:
                continue
            df["series_id"] = (
                f"cmems:{prod}:"
                + df["latitude"].round(4).astype(str)
                + "_"
                + df["longitude"].round(4).astype(str)
                + f":{v}"
            )
            df["timestamp"] = pd.to_datetime(df["time"], utc=True)
            frames.append(df[["series_id", "timestamp", v]].rename(columns={v: "value"}))
            for sid, lat, lon in (
                df[["series_id", "latitude", "longitude"]].drop_duplicates("series_id").itertuples(index=False)
            ):
                meta.append(
                    SeriesMeta(
                        sid,
                        domain=DOMAIN,
                        station_id=f"{lat:.4f}_{lon:.4f}",
                        station_name=f"Adriatic {lat:.3f}N {lon:.3f}E",
                        variable=v,
                        unit=da.attrs.get("units"),
                        period=meta_period(freq),
                        lat=float(lat),
                        lon=float(lon),
                        time_source="feed",
                        aliases={"point_id": "station_id", "point_name": "station_name"},
                        extra={
                            "product": prod,
                            "dataset": PRODUCTS[prod][0],
                            "description": da.attrs.get("long_name") or da.attrs.get("standard_name"),
                            "freq": freq,
                        },
                    )
                )
    df = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=["series_id", "timestamp", "value"])
    return df, meta


REFRESH_OPEN = dt.timedelta(hours=20)  # the running year is asked again once a day at most, only by ``recent``


def _naive(t: pd.Timestamp) -> pd.Timestamp:
    return t.replace(tzinfo=None) if t.tzinfo else t


def updated(cm, dataset_id: str) -> str | None:
    """When the provider last updated a dataset, from its catalogue (no data); None if it does not say."""
    try:
        cat = cm.describe(dataset_id=dataset_id, disable_progress_bar=True)
        dates = [
            str(part.arco_updated_date)
            for p in cat.products
            for d in p.datasets
            if d.dataset_id == dataset_id
            for v in d.versions
            for part in v.parts
            if part.arco_updated_date
        ]
        return max(dates, default=None)
    except Exception as e:  # the toolbox raises its own kinds; without the date the new days are asked for
        log.warning("CMEMS %s: time of the last update unknown (%s)", dataset_id, e)
        return None


def run(product: str, opts: Options) -> list[str]:
    if product != "recent":
        return _run(plan(product, opts), opts, NEVER)
    chunks = [c for c in plan(product, opts) if c.open]
    items = opts.items(DEFAULT)

    def latest():
        last = opts.end_or_yesterday().year
        return {p: recent.newest(NAME, [f"{p}_{y}" for y in (last - 1, last)]) for p in items}

    return recent.watched(
        NAME,
        "cmems_recent",
        opts,
        lambda: _run(chunks, opts, REFRESH_OPEN),
        latest=latest,
        quiet={p: QUIET[p] for p in items},
        again=7,
    )


def _run(chunks: list[Chunk], opts: Options, refresh: dt.timedelta) -> list[str]:
    tools: dict = {}
    known = recent.read_state(NAME, "updated")  # {product: the provider's last update that we have}
    came: dict[str, str] = {}
    cov: dict = {}
    metas: dict[str, list] = {}

    def start_toolbox():
        import time
        import copernicusmarine as cm  # optional dependency

        logging.Formatter.converter = time.localtime  # the toolbox switches all log times to UTC
        out = source_dir(NAME) / "files"
        out.mkdir(parents=True, exist_ok=True)
        tools.update(
            cm=cm,
            out=out,
            user=get_secret("COPERNICUSMARINE_SERVICE_USERNAME", required=False),
            pwd=get_secret("COPERNICUSMARINE_SERVICE_PASSWORD", required=False),
        )

    def fetch_one(c: Chunk):
        if not tools:
            start_toolbox()
        cm, out, user, pwd = tools["cm"], tools["out"], tools["user"], tools["pwd"]
        prod, y = c.item, c.start.year
        ds_id, vars_, _, depth, _ = PRODUCTS[prod]
        have = recent.held(NAME, c, opts) if c.open else None
        if c.open:
            when = updated(cm, ds_id)
            if when and when == known.get(prod) and not opts.force:
                log.info("CMEMS %s: not updated since %s", prod, when)
                return SKIPPED
            if when:
                came[prod] = when
        first = recent.since(c, have, BACK[prod])
        file = f"{c.name}.nc" if first == c.start else f"{c.name}_since.nc"  # the file of the year stays whole
        if prod not in cov:  # the time coverage of a dataset is read once, when its first chunk is due
            cov[prod] = coverage(cm, ds_id, user, pwd)
        a, b = pd.Timestamp(first), pd.Timestamp(c.end) + pd.Timedelta("23:59:59")
        if cov[prod]:
            c0, c1 = (_naive(t) for t in cov[prod])
            if b < c0 or a > c1:  # outside the product's coverage
                keep_date(c)
                return None if have is None else SKIPPED
            a, b = max(a, c0), min(b, c1)
        kw = dict(
            dataset_id=ds_id,
            variables=vars_,
            start_datetime=a.strftime("%Y-%m-%dT%H:%M:%S"),
            end_datetime=b.strftime("%Y-%m-%dT%H:%M:%S"),
            output_directory=str(out),
            output_filename=file,
            overwrite=True,
            **BOX,
        )
        if depth:
            kw.update(minimum_depth=depth[0], maximum_depth=depth[1])
        if user:
            kw.update(username=user, password=pwd)
        log.info("CMEMS %s %s..%s", prod, a.date(), b.date())
        note_request(
            {
                "api": "copernicusmarine.subset",
                "dataset": ds_id,
                "request": {
                    k: v
                    for k, v in kw.items()
                    if k not in ("username", "password", "output_directory", "output_filename", "overwrite")
                },
            }
        )
        try:
            cm.subset(**kw)
        except Exception as e:  # the toolbox raises its own kinds; the chunk fails, the others go on
            raise RuntimeError(f"subset of {prod} {y} failed: {type(e).__name__}: {str(e)[:300]}") from e
        record_retrieval(NAME, out / file, chunk=file, dataset=ds_id)
        df, meta = tidy(out / file, prod)
        metas[c.name] = meta
        if not c.open:  # the whole year, once more after its end: final
            old = recent.held(NAME, c, opts)
            return df if old is None or df.empty else recent.joined(old, df, first, careful=False)
        df = recent.joined(have, df, first)
        if df is SKIPPED:
            keep_date(c)
        return df

    def keep_date(c: Chunk):
        """Only once its days are written: a run that stops before that asks for them again."""
        if c.item in came:
            known[c.item] = came.pop(c.item)
            recent.save_state(NAME, "updated", known)

    def after(c: Chunk, df):
        keep_date(c)
        if not c.open:
            (tools["out"] / f"{c.name}_since.nc").unlink(missing_ok=True)
        write_series_meta(NAME, metas.pop(c.name))
        log.info("CMEMS %s %d: %s rows, %d series", c.item, c.start.year, f"{len(df):,}", df["series_id"].nunique())

    return run_chunks(
        NAME, chunks, fetch_one, opts, refresh_open_after=refresh, recheck_empty_after=REFRESH_OPEN, after=after
    )
