"""Live smoke tests: one minimal request per no-auth source (run: pytest --network).
Credentialed sources only check that the endpoint answers with an auth error."""
import datetime as dt

import pytest

from soca_fm.ingest import (arso_hydro, arso_live, arso_meteo, arso_potresi, eea_aq, energy_charts, eurostat,
                            geo, modis_ornl, open_meteo, seismic_emsc, sistat)
from soca_fm.ingest.common import get_session, jsonstat_frame

pytestmark = pytest.mark.network
S = get_session(retries=2)
D = dt.date


def test_arso_meteo_halfhourly():
    obj, df = arso_meteo.fetch(S, arso_meteo.RateLimiter(0), "halfhourly", "2,26", "1828",
                               D(2024, 1, 1), D(2024, 1, 1))
    assert len(df) > 100


def test_arso_meteo_stations():
    st = arso_meteo.stations(S, D(2024, 1, 1), D(2024, 1, 2), "4")
    assert len(st) > 50 and {"lat", "lon", "name"} <= set(st.columns)


def test_arso_hydro_archive_and_recent():
    assert len(arso_hydro.fetch_archive(S, "surface", "9350", 2020, 2020)) > 300
    assert not arso_hydro.fetch_recent(S, "surface", "3850").empty


def test_arso_live_aq():
    import xml.etree.ElementTree as ET
    r = S.get(arso_live.FEEDS["aq"], timeout=60)
    df, meta = arso_live.parse_aq(ET.fromstring(r.content))
    assert len(df) > 1000 and meta


def test_eea_aq_urls():
    urls = eea_aq.parquet_urls(S, 2, ["NO2"], "hour", 2020)
    assert urls and urls[0].endswith(".parquet")


def test_energy_charts():
    r = S.get(f"{energy_charts.BASE}/price", params={"bzn": "SI", "start": "2024-01-01", "end": "2024-01-01"})
    assert not energy_charts.parse("price", r.json()).empty


def test_sistat_and_eurostat():
    r = S.post(f"{sistat.API}/05L1018S.px", json={"query": [{"code": "MESEC", "selection": {"filter": "top", "values": ["1"]}}],
                                                  "response": {"format": "json-stat2"}}, timeout=120)
    df, _ = jsonstat_frame(r.json(), "sistat:05L1018S", day_dim=sistat.DAY_DIM)
    assert len(df) >= 28
    js = eurostat.fetch(S, "demo_r_mwk_ts", "2025-W01")
    assert not jsonstat_frame(js, "eurostat:x")[0].empty


def test_open_meteo_archive_and_prevruns():
    pt = [p for p in geo.TOWNS if p.id == "ljubljana"]
    for api, a in [("archive", D(2024, 1, 1)), ("prevruns", D(2024, 6, 1))]:
        p = open_meteo.build_params(api, pt, a, a, "temperature_2m", open_meteo.DEFAULT_MODELS[api], [1])
        r = S.get("https://" + open_meteo.HOSTS[api], params=p, timeout=60)
        assert r.status_code == 200 and not open_meteo.parse(r.json(), pt, api).empty


def test_modis_and_seismic():
    js = modis_ornl.subset(S, "MOD13Q1", "250m_16_days_NDVI", 46.05, 14.51, "A2024001", "A2024017")
    assert js["subset"]
    assert len(seismic_emsc.fetch_year(S, 2024)) > 50


def test_arso_potresi_feed():
    r = S.get(arso_potresi.URL, timeout=60)
    r.raise_for_status()
    ev = arso_potresi.parse_feed(r.json(), arso_potresi.pd.Timestamp.now(tz="UTC"))
    assert len(ev) > 5 and ev["time"].notna().all() and ev["magnitude"].notna().all()
    span = ev["time"].max() - ev["time"].min()
    assert arso_potresi.pd.Timedelta(days=20) < span < arso_potresi.pd.Timedelta(days=35)  # ~30-day window


@pytest.mark.parametrize("url,method", [
    ("https://web-api.tp.entsoe.eu/api?documentType=A65", "get"),
    ("https://sh.dataspace.copernicus.eu/api/v1/statistics", "post"),
    ("https://cds.climate.copernicus.eu/api/retrieve/v1/processes/reanalysis-era5-land-timeseries/execution", "post"),
])
def test_credentialed_endpoints_alive(url, method):
    r = getattr(S, method)(url, timeout=60)
    assert r.status_code in (200, 400, 401, 403)
