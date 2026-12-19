"""Static covariates & geometry (PROPOSAL §4.1: DEM, catchments, river network, regions).

layer        source                                                     auth
nuts         GISCO NUTS 2021 (regions, 1:1M) GeoJSON                    none
lau          GISCO LAU 2021 (212 municipalities) GeoJSON                none
dem          Copernicus DEM GLO-30 COG tiles N45–N46 × E013–E016 (AWS)  none
hydrobasins  HydroSHEDS HydroBASINS Europe lev01–12                     none
hydrorivers  HydroSHEDS HydroRIVERS Europe                              none
eobs_elev    E-OBS 0.1° elevation grid                                  none
CORINE land cover & EU-Hydro need a CLMS service key (land.copernicus.eu) →
see docs/DATA_CATALOGUE.md; DEM is also on CDSE STAC (cop-dem-glo-30-dged-cog).
Files land in raw/static/files/<layer>/ unchanged.
"""
from __future__ import annotations

import logging

from .common import get_session, record_retrieval, source_dir

NAME = "static"
DOMAIN = "static"
DESCRIPTION = "Static layers: NUTS/LAU boundaries, Copernicus DEM 30 m, HydroBASINS/HydroRIVERS, E-OBS elevation"
AUTH = None
PROVENANCE = dict(
    publisher="Eurostat GISCO (NUTS, LAU); Copernicus DEM GLO-30 (via AWS Open Data); HydroSHEDS; "
              "E-OBS elevation (C3S, ECA&D)",
    landing="https://ec.europa.eu/eurostat/web/gisco/geodata/statistical-units/territorial-units-statistics",
    endpoints=["https://gisco-services.ec.europa.eu/distribution/v2", "https://copernicus-dem-30m.s3.amazonaws.com",
               "https://data.hydrosheds.org/file/HydroBASINS/standard/hybas_eu_lev01-12_v1c.zip",
               "https://data.hydrosheds.org/file/HydroRIVERS/HydroRIVERS_v10_eu_shp.zip",
               "https://knmi-ecad-assets-prd.s3.amazonaws.com/ensembles/data/Grid_0.1deg_reg_ensemble/"
               "elev_ens_0.1deg_reg_v34.0e.nc"],
    licence="per layer: GISCO (EC re-use policy; EuroGeographics notice for administrative boundaries); "
            "Copernicus DEM licence (free); HydroSHEDS licence (scientific, educational and commercial use); "
            "E-OBS: ECA&D non-commercial policy",
    licence_short="per layer (GISCO, Copernicus DEM, HydroSHEDS, E-OBS)",
    licence_url="https://ec.europa.eu/eurostat/web/gisco/geodata/administrative-units",
    attribution="© EuroGeographics for the administrative boundaries; Copernicus DEM GLO-30 "
                "(https://doi.org/10.5270/ESA-c5d3d65); HydroSHEDS (Lehner & Grill 2013); E-OBS (see eobs)",
    products={
        "dem": "Copernicus DEM (2022). ESA. https://doi.org/10.5270/ESA-c5d3d65; licence: "
               "https://spacedata.copernicus.eu/en/web/guest/collections/copernicus-digital-elevation-model/#Licencing",
        "hydrobasins, hydrorivers": "Lehner, B., Grill, G. (2013). Global river hydrography and network routing. "
                                    "Hydrol. Process. https://doi.org/10.1002/hyp.9740; terms: "
                                    "https://www.hydrosheds.org/terms-of-use",
    },
    watch=["non-commercial only for the E-OBS elevation layer (ECA&D data policy)"],
    checked="2026-12-19",
)

GISCO = "https://gisco-services.ec.europa.eu/distribution/v2"
DEM = "https://copernicus-dem-30m.s3.amazonaws.com/Copernicus_DSM_COG_10_N{lat:02d}_00_E{lon:03d}_00_DEM/Copernicus_DSM_COG_10_N{lat:02d}_00_E{lon:03d}_00_DEM.tif"
LAYERS = {
    "nuts": [f"{GISCO}/nuts/geojson/NUTS_RG_01M_2021_4326_LEVL_{l}.geojson" for l in (0, 1, 2, 3)],
    "lau": [f"{GISCO}/lau/geojson/LAU_RG_01M_2021_4326.geojson"],
    "dem": [DEM.format(lat=la, lon=lo) for la in (45, 46) for lo in (13, 14, 15, 16)],
    "hydrobasins": ["https://data.hydrosheds.org/file/HydroBASINS/standard/hybas_eu_lev01-12_v1c.zip"],
    "hydrorivers": ["https://data.hydrosheds.org/file/HydroRIVERS/HydroRIVERS_v10_eu_shp.zip"],
    "eobs_elev": ["https://knmi-ecad-assets-prd.s3.amazonaws.com/ensembles/data/Grid_0.1deg_reg_ensemble/elev_ens_0.1deg_reg_v34.0e.nc"],
}
log = logging.getLogger(__name__)


def add_arguments(p):
    p.add_argument("--layers", default=",".join(LAYERS))
    p.add_argument("--force", action="store_true")


def run(args):
    sess = get_session()
    for layer in args.layers.split(","):
        d = source_dir(NAME) / "files" / layer
        d.mkdir(parents=True, exist_ok=True)
        for url in LAYERS[layer]:
            target = d / url.rsplit("/", 1)[-1]
            if target.exists() and not args.force:
                continue
            log.info("%s ← %s", target.name, url)
            with sess.get(url, stream=True, timeout=600) as r:
                if r.status_code == 404:
                    log.warning("404 (tile over sea / missing): %s", url)
                    continue
                r.raise_for_status()
                tmp = target.with_name(target.name + ".part")
                with tmp.open("wb") as f:
                    for chunk in r.iter_content(1 << 20):
                        f.write(chunk)
                tmp.replace(target)
                record_retrieval(NAME, target, chunk=f"files/{layer}/{target.name}")
