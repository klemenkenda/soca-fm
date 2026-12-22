"""The fields of the map (temperature, PM10, climate), the density of events, and the inventory."""

import base64
import datetime as dt

import numpy as np
import pytest

from soca_fm import fields
from soca_fm.api import models
from soca_fm.fields import climate as build
from soca_fm.registry import inventory
from test_api import V1, app, client, insider, ok, twin  # noqa: F401  (fixtures)

LAT, LON = np.linspace(46.9, 45.4, 31), np.linspace(13.3, 16.6, 34)


def averages():
    """A country whose north is 10 degrees colder than its south, and which became warmer and drier."""
    north = np.linspace(0, 1, len(LAT))[:, None] * np.ones(len(LON))
    out = {f"t_month_{m}": 10 * north + m for m in range(1, 13)}
    for i, p in enumerate(fields.CLIMATE):
        out[f"t_{p}"], out[f"pcp_{p}"] = 10 * north + i, 1500 - 500 * north - 10 * i
    out["t_1991_2020"][0, 0] = np.nan
    return {k: v.astype("float32") for k, v in out.items()} | {"lat": LAT, "lon": LON}


def cells(field):
    return np.frombuffer(base64.b64decode(field["values"]), "uint8").reshape(field["ny"], field["nx"])


def test_temperature_follows_the_usual_one_and_leaves_a_broken_station_out():
    c = averages()
    rng = np.random.default_rng(1)
    i, j = rng.integers(0, len(LAT), 40), rng.integers(0, len(LON), 40)
    v = c["t_month_1"][i, j] + 3.0  # everywhere 3 degrees warmer than usual
    v[0] += 30
    grid, used = fields.temperature(LAT[i], LON[j], v, 1, c)
    assert not used[0] and used[1:].all()
    assert np.allclose(grid, c["t_month_1"] + 3, atol=1e-3)  # between stations too, where nothing measures
    assert fields.temperature(LAT[i[:5]], LON[j[:5]], v[:5], 1, c) is None  # too few
    far = fields.temperature(np.append(LAT[i], 60.0), np.append(LON[j], 14.0), np.append(v, 1.0), 1, c)
    assert not far[1][-1]  # outside the country


def test_nothing_is_said_far_from_a_station():
    v = fields.interpolate(np.array([46.0]), np.array([14.5]), np.array([20.0]), LAT, LON, reach_km=10)
    assert np.nanmax(v) == 20 and np.isfinite(v).sum() < 20


def test_a_packed_grid_keeps_values_and_gaps():
    v = np.tile(np.linspace(0, 10, len(LON)), (len(LAT), 1))
    v[:, 0] = np.nan
    f = fields.packed(v, LAT, LON, 0, 10)
    got = cells(f)
    assert (got[:, 0] == 0).all() and (got[:, 1:] > 0).all() and got[0, -1] == 255
    (s, w), (n, e) = f["bounds"]
    assert s < 45.4 and n > 46.9 and w < 13.3 and e > 16.6


def test_averages_of_daily_grids(tmp_path):
    h5py = pytest.importorskip("h5py")
    days = np.arange(np.datetime64("1961-01-01"), np.datetime64("2025-01-01"), np.timedelta64(1, "D"))
    for var, value in (("pcp", 2.0), ("tmax", 12.0), ("tmin", 4.0)):
        with h5py.File(tmp_path / f"sloclim_v2_{var}.nc", "w") as h:
            h["time"] = days.astype("datetime64[D]").astype(int)
            h["latitude"], h["longitude"] = np.linspace(46, 45, 4), np.linspace(14, 15, 6)
            d = h.create_dataset(var, (len(days), 4, 6), chunks=(1000, 4, 6), dtype="f4", fillvalue=value)
            d[:, 0, 0] = -9999
            d[:, 2:, 4:] = -9999
    build.build(tmp_path, tmp_path / "climate.npz")
    with np.load(tmp_path / "climate.npz") as z:
        assert z["lat"].shape == (2,) and z["lon"].shape == (3,) and z["lat"][0] > z["lat"][1]
        assert z["t_month_7"][0, 1] == 8 and 728 < z["pcp_1991_2020"][0, 1] < 732
        assert np.isfinite(z["t_1961_1990"][0, 0]) and np.isnan(z["t_1961_1990"][1, 2])


@pytest.fixture
def with_climate(twin, tmp_path, monkeypatch):  # noqa: F811
    from soca_fm import config

    (tmp_path / "fields").mkdir()
    np.savez(tmp_path / "fields" / "climate.npz", **averages())
    monkeypatch.setenv("SOCA_FM_DATA_DIR", str(tmp_path))
    config.reload()
    return twin


def test_without_the_climate_averages_no_field_is_offered(twin, client, tmp_path, monkeypatch):  # noqa: F811
    from soca_fm import config

    monkeypatch.setenv("SOCA_FM_DATA_DIR", str(tmp_path))
    config.reload()
    assert ok(client.get(f"{V1}/map/fields"), models.MapFieldList)["items"] == []
    assert client.get(f"{V1}/map/fields/pm10").status_code == 404


def test_the_climate_is_on_one_scale(with_climate, client):  # noqa: F811
    listed = ok(client.get(f"{V1}/map/fields"), models.MapFieldList)["items"]
    assert [f["id"] for f in listed] == list(fields.FIELDS)
    url = f"{V1}/map/fields/temperature_climate"
    a = ok(client.get(url), models.MapField)
    b = ok(client.get(url, params={"period": "2015_2024"}), models.MapField)
    assert a["period"] == "1991_2020" and (a["min"], a["max"]) == (b["min"], b["max"])
    assert cells(a)[0, 0] == 0 and cells(b)[0, 0] > 0 and b["change"] == pytest.approx(2, abs=0.01)
    assert a["attribution"][0]["licence"] == "CC BY 4.0"
    assert client.get(url, params={"period": "now"}).status_code == 422
    assert client.get(f"{V1}/map/fields/nothing").status_code == 404


def stations(conn, source, access, first):
    """Twelve stations with a temperature of now, 3 degrees warmer than usual."""
    now = dt.datetime.now(dt.UTC)
    conn.execute("SELECT setval(pg_get_serial_sequence('entity', 'entity_id'), 5000 + %s)", [first])
    for k in range(12):
        i, j = 3 + 2 * k, 4 + 2 * ((k * 5 + first) % 13)
        value = 10 * i / (len(LAT) - 1) + now.month + 3
        e = conn.execute(
            "INSERT INTO entity (type, name, geom, access_class) VALUES ('station', %s, "
            "ST_SetSRID(ST_MakePoint(%s, %s), 4326), %s) RETURNING entity_id",
            [f"F{first}-{k}", LON[j], LAT[i], access],
        ).fetchone()[0]
        s = conn.execute(
            "INSERT INTO series (key, source_id, entity_id, quantity_id, variable, unit, kind, access_class, last_ts) "
            "SELECT %s, so.source_id, %s, q.quantity_id, 't', 'Cel', 'measured', %s, %s FROM source so, quantity q "
            "WHERE so.name = %s AND q.code = 'air_temperature' RETURNING series_id",
            [f"{source}:F{first}-{k}", e, access, now, source],
        ).fetchone()[0]
        conn.execute("INSERT INTO series_latest (series_id, ts, value, flag) VALUES (%s, %s, %s, 0)", [s, now, value])


def test_a_field_is_made_of_the_stations_the_caller_may_see(with_climate, client, insider, monkeypatch):  # noqa: F811
    from soca_fm.api.routers import maps

    monkeypatch.setitem(maps.STATIONS, "air_temperature", ["arso_live", "sunseed"])
    url = f"{V1}/map/fields/air_temperature"
    assert client.get(url).status_code == 404  # no station has reported
    with with_climate.connect() as conn:
        stations(conn, "arso_live", "public", 0)
        stations(conn, "sunseed", "internal", 100)
    client.app.state.cache.clear() if hasattr(client.app.state, "cache") else None
    everybody = ok(client.get(url), models.MapField)
    assert everybody["stations"] == 12 and {c["source"] for c in everybody["attribution"]} == {"arso_live", "published"}
    more = ok(insider.get(url), models.MapField)
    assert more["stations"] == 24 and "sunseed" in {c["source"] for c in more["attribution"]}


def test_density_counts_all_and_ends_with_the_newest_event_of_a_slow_source(with_climate, client):  # noqa: F811
    with with_climate.connect() as conn:
        conn.execute("INSERT INTO event_type (code, name_en) VALUES ('crash', 'Crash') ON CONFLICT DO NOTHING")
        for k, (day, place, severity) in enumerate(
            [
                ("2020-01-01T12:00Z", "ST_SetSRID(ST_MakePoint(14.51, 46.06), 4326)", 1),
                ("2025-05-01T12:00Z", "ST_SetSRID(ST_MakePoint(14.51, 46.06), 4326)", 3),
                ("2025-06-30T12:00Z", "ST_SetSRID(ST_MakePoint(14.52, 46.07), 4326)", 4),
                ("2025-06-01T12:00Z", "NULL", 1),
                ("2025-06-02T12:00Z", "ST_SetSRID(ST_MakePoint(20.0, 40.0), 4326)", 4),  # far away
            ]
        ):
            conn.execute(
                f"INSERT INTO event (type, source_id, ext_id, t_start, geom, severity, access_class, attrs) "
                f"VALUES ('crash', 1, %s, %s, {place}, %s, 'public', '{{}}')",
                [f"d{k}", day, severity],
            )
    url = f"{V1}/events/density"
    year = ok(client.get(url, params={"type": "crash"}), models.EventDensity)
    assert year["end"].startswith("2025-06-30") and year["n"] == 3 and year["unplaced"] == 1
    assert year["cells"] == [{"lon": 14.5, "lat": 46.05, "n": 2, "magnitude": None}]
    every = ok(client.get(url, params={"type": "crash", "period": "all"}), models.EventDensity)
    assert every["n"] == 4 and every["start"].startswith("2020-01-01")
    serious = ok(client.get(url, params={"type": "crash", "period": "all", "min_severity": 3}), models.EventDensity)
    assert serious["n"] == 2
    assert client.get(url, params={"type": "no_such"}).status_code == 404
    # earthquakes in one cell: the strongest gives it its colour
    with with_climate.connect() as conn:
        conn.execute(
            "INSERT INTO event_type (code, name_en) VALUES ('earthquake', 'Earthquake') ON CONFLICT DO NOTHING"
        )
        for k, magnitude in enumerate([1.2, 2.6, 0.4]):
            conn.execute(
                "INSERT INTO event (type, source_id, ext_id, t_start, geom, magnitude, access_class, attrs) VALUES "
                "('earthquake', 1, %s, now(), ST_SetSRID(ST_MakePoint(13.11, 45.51), 4326), %s, 'public', '{}')",
                [f"q{k}", magnitude],
            )
    quakes = ok(client.get(url, params={"type": "earthquake"}), models.EventDensity)
    assert [(c["n"], c["magnitude"]) for c in quakes["cells"] if c["lat"] == 45.5 and c["lon"] == 13.1] == [(3, 2.6)]
    assert client.get(url, params={"type": "crash", "period": "week"}).status_code == 422


def test_the_inventory_is_counted_from_the_database(twin, tmp_path):  # noqa: F811
    with twin.connect() as conn:
        text = inventory.write(conn, tmp_path / "i.md").read_text(encoding="utf-8")
        n = conn.execute("SELECT count(*) FROM series").fetchone()[0]
    assert f"**{n:,}**" in text and "| arso_live | public |" in text and "| sunseed | internal |" in text
    assert "Their size" in text and str(tmp_path) not in text
