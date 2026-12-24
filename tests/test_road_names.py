import pytest

from soca_fm.registry.road_names import slovenian
from soca_fm.registry.sections import road
from soca_fm.rules import notify


@pytest.mark.parametrize(
    ("code", "said"),
    [
        ("AC-A1", "A1"),
        ("HC-H3", "H3"),
        ("AC", "Avtocesta"),
        ("PRK-A1", "Priključek na A1"),
        ("PRK", "Priključek"),
        ("G2-106", "Glavna cesta G2-106"),
        ("R1-201", "Regionalna cesta R1-201"),
        ("RT-901", "Regionalna cesta RT-901"),
        ("LC-102120", "Lokalna cesta"),
    ],
)
def test_every_road_the_import_describes_is_said_in_slovenian(code: str, said: str) -> None:
    label, _ = road(code)
    assert slovenian(label) == said
    assert slovenian(f"{label} near Novo mesto") == f"{said}, Novo mesto"


@pytest.mark.parametrize("name", ["Cesta", "Selo - Zapuže", "LC - 130122", "Main road", "Celje near", "A1-Vič"])
def test_a_name_somebody_gave_stays(name: str) -> None:
    assert slovenian(name) == name


def test_the_title_of_an_alert_names_the_road_in_its_language() -> None:
    alert = {
        "title": "Main road G1-1 near Maribor: Travel time: no new values",
        "place": "Main road G1-1 near Maribor",
        "quantity_en": "Travel time",
        "quantity_sl": "Čas potovanja",
        "label_sl": "ni novih vrednosti",
    }
    assert notify.title(alert, "sl") == "Glavna cesta G1-1, Maribor: Čas potovanja: ni novih vrednosti"
    assert notify.title(alert, "en") == alert["title"]


def test_a_country_in_the_title_of_an_alert_has_its_slovenian_name():
    alert = {
        "place": "Slovenia",
        "quantity_en": "Electricity load",
        "quantity_sl": "Električna obremenitev",
        "label_sl": "nenadna sprememba ravni",
        "title": "Slovenia: Electricity load: a sudden change of level",
    }
    assert notify.title(alert, "sl") == "Slovenija: Električna obremenitev: nenadna sprememba ravni"
    assert notify.title(alert, "en") == alert["title"]
    assert slovenian("Maribor") == "Maribor"
