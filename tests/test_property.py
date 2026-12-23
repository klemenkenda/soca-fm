"""The property market by municipality and year (D-161). All values invented."""

import datetime as dt

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient
from test_api import V1, ok, twin  # noqa: F401  (fixtures)

from soca_fm.api import models
from soca_fm.api.app import create_app


def test_an_empty_store_has_no_years(twin):  # noqa: F811
    body = ok(TestClient(create_app(listen=False)).get(f"{V1}/property"), models.Property)
    assert (body["years"], body["country"], body["places"]) == ([], None, [])


@pytest.mark.parametrize("access", ["public", "restricted"])
def test_whole_years_of_a_municipality(twin, access):  # noqa: F811
    with twin.connect() as conn:
        source = conn.execute(
            "INSERT INTO source (name, title, domain, access_class) VALUES ('gurs_etn', 'x', 'socio', %s) RETURNING source_id",
            [access],
        ).fetchone()[0]
        conn.execute(
            "INSERT INTO entity_type (code, name_en, name_sl, geom_kind) VALUES ('municipality', 'x', 'x', 'polygon') ON CONFLICT DO NOTHING"
        )
        place = conn.execute(
            "INSERT INTO entity (type, name) VALUES ('municipality', 'Izmišljena') RETURNING entity_id"
        ).fetchone()[0]

        def write(what, rows):
            number = conn.execute(
                "INSERT INTO series (key, source_id, entity_id, access_class) VALUES (%s, %s, %s, %s) RETURNING series_id",
                [f"gurs_etn:izmisljena:{what}", source, place, access],
            ).fetchone()[0]
            for (year, month), value in rows.items():
                conn.execute(
                    "INSERT INTO obs (series_id, ts, value) VALUES (%s, %s, %s)",
                    [number, dt.datetime(year, month, 1, tzinfo=dt.UTC), value],
                )

        months = [(y, m) for y in (2024, 2025) for m in range(1, 13)] + [(2026, 1), (2026, 2)]
        write("flat_sales", dict.fromkeys(months, 2))
        write("house_sales", dict.fromkeys(months, 0))
        # no median for 2024; the window that ends in November is not the year's, nor is that of the running year
        write("flat_price_m2_12m", {(2024, 11): 1500, (2025, 12): 1700, (2026, 2): 1900})
        conn.commit()
    body = ok(TestClient(create_app(listen=False)).get(f"{V1}/property"), models.Property)
    if access == "restricted":
        assert (body["years"], body["places"], body["attribution"]) == ([], [], [])
        return
    assert body["years"] == [2024, 2025]
    (one,) = body["places"]
    assert (one["entity_id"], one["name"]) == (place, "Izmišljena")
    assert one["flat_price"] == [None, 1700] and one["house_price"] == [None, None]
    assert one["flat_sales"] == [24, 24] and one["house_sales"] == [0, 0]
    assert "1500" not in str(body) and "1900" not in str(body)
    assert [c["source"] for c in body["attribution"]] == ["gurs_etn"]
