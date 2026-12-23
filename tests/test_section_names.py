# ruff: noqa: RUF001
"""Names of road sections as people write them."""

import pytest

from soca_fm.infra.section_names import readable


@pytest.mark.parametrize(
    ("cadastre", "name"),
    [
        ("KR.GORA-ERIKA", "Kranjska Gora–Erika"),
        ("ZG. KUNGOTA - ŠENTILJ", "Zgornja Kungota–Šentilj"),
        ("SL.BISTRICA-SL.GRADEC", "Slovenska Bistrica–Slovenj Gradec"),
        ("LJ (KOZARJE)-BREZOVICA", "Ljubljana (Kozarje)–Brezovica"),
        ("LJ(ČRNUČE-TOMAČEVO)", "Ljubljana (Črnuče–Tomačevo)"),
        ("LJ (MALENCE) - ŠMARJE-SAP", "Ljubljana (Malence)–Šmarje-Sap"),
        ("MB (TRŽAŠKA C.)-MIKLAVŽ", "Maribor (Tržaška cesta)–Miklavž"),
        ("MB (C. PROLETARSKIH BRIGAD-PTUJSKA C.)", "Maribor (Cesta Proletarskih Brigad–Ptujska cesta)"),
        ("ČEPOVAN-MOST NA SOČI", "Čepovan–Most na Soči"),
        ("NOVO MESTO-STARO SELO", "Novo mesto–Staro selo"),
        ("PRIKLJ. LJ VIČ", "Priključek Ljubljana Vič"),
        ("TEKAČEVO-ROGAŠKA SLAT.", "Tekačevo–Rogaška Slatina"),
        ("KRAJE", "Kraje"),  # no abbreviation inside a word
        ("K.GORICA-IG", "K.Gorica–Ig"),  # not known what it is short for
        ("Ruska cesta", "Ruska cesta"),
        ("", ""),
    ],
)
def test_names(cadastre, name):
    assert readable(cadastre) == name
