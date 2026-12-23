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
        conn.execute(
            "INSERT INTO entity_type (code, name_en, name_sl, geom_kind) VALUES ('country', 'x', 'x', 'polygon') ON CONFLICT DO NOTHING"
        )

        def entity(kind, name):
            return conn.execute(
                "INSERT INTO entity (type, name) VALUES (%s, %s) RETURNING entity_id", [kind, name]
            ).fetchone()[0]

        def write(place, slug, what, rows, meta="{}"):
            number = conn.execute(
                "INSERT INTO series (key, source_id, entity_id, access_class, meta) VALUES (%s, %s, %s, %s, %s) RETURNING series_id",
                [f"gurs_etn:{slug}:{what}", source, place, access, meta],
            ).fetchone()[0]
            for (year, month), value in rows.items():
                conn.execute(
                    "INSERT INTO obs (series_id, ts, value) VALUES (%s, %s, %s)",
                    [number, dt.datetime(year, month, 1, tzinfo=dt.UTC), value],
                )

        land, place, young = (
            entity("country", "X"),
            entity("municipality", "Izmišljena"),
            entity("municipality", "Nova"),
        )
        for what in ("flat_sales_12m", "house_sales_12m"):
            write(land, "SI", what, {(2024, 12): 90, (2025, 12): 80}, '{"raw": {"database": "2026-11-21"}}')
        write(land, "SI", "flat_sales", {(2025, 12): 7})  # of a month: not asked for
        write(place, "izmisljena", "flat_sales_12m", {(2025, 12): 24})
        write(place, "izmisljena", "house_sales_12m", {(2024, 12): 0, (2025, 12): 0})
        # the window that ends in November is not the year's, nor is that of the running year
        write(place, "izmisljena", "flat_price_m2_12m", {(2024, 11): 1500, (2025, 12): 1700, (2026, 2): 1900})
        write(young, "nova", "flat_sales_12m", {(2024, 12): 0}, '{"raw": {"since": 2025}}')
        write(young, "nova", "flat_price_m2_12m", {(2024, 12): 1500})
        conn.commit()
    body = ok(TestClient(create_app(listen=False)).get(f"{V1}/property"), models.Property)
    if access == "restricted":
        assert (body["years"], body["places"], body["attribution"]) == ([], [], [])
        return
    assert body["years"] == [2024, 2025]
    assert (body["database"], body["fewest"]) == ("2026-11-21", 5)
    assert body["country"]["flat_sales"] == [90, 80] and body["country"]["flat_price"] == [None, None]
    one, new = body["places"]
    assert (one["entity_id"], one["name"]) == (place, "Izmišljena")
    assert one["flat_price"] == [None, 1700] and one["house_price"] == [None, None]
    assert one["flat_sales"] == ["<5", 24] and one["house_sales"] == [0, 0]
    assert new["flat_sales"] == [None, "<5"]  # it was no municipality in 2024
    assert new["flat_price"] == [None, None]
    assert "1500" not in str(body) and "1900" not in str(body)
    assert [c["source"] for c in body["attribution"]] == ["gurs_etn"]
