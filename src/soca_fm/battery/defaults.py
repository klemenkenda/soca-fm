"""What the calculator starts with, each figure with its basis (D-200). The codes are fixed: the page has its words by them.

``low`` and ``high`` are how far the slider goes. No seller and no offer is named.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

AS_OF = dt.date(2026, 12, 23)


def _row(
    code: str,
    value: float,
    unit: str,
    low: float,
    high: float,
    estimate: bool,
    en: str,
    sl: str,
    as_of: dt.date = AS_OF,
) -> dict[str, Any]:
    return {
        "code": code, "value": value, "unit": unit, "low": low, "high": high, "estimate": estimate,
        "basis_en": en, "basis_sl": sl, "as_of": as_of,
    }  # fmt: skip


DEFAULTS = (
    _row("size", 500, "kWh", 250, 2000, False,
         "Your choice.", "Vaša izbira."),
    _row("battery_price", 174, "EUR/kWh", 50, 600, True,
         "From a published offer of December 2026, with installation, reckoned without the subsidy. Whether VAT is in it is not known.",
         "Po objavljeni ponudbi iz decembra 2026, z montažo, preračunano brez subvencije. DDV ni znan."),
    _row("connection", 16, "EUR/kWh", 0, 200, True,
         "The operator of the network sets it for each place.", "Določi jo operater omrežja za vsak kraj posebej."),
    _row("subsidy", 0, "%", 0, 100, False,
         "Without a subsidy.", "Brez subvencije."),
    _row("lifetime", 15, "years", 1, 25, True,
         "Makers give a warranty of 10 to 15 years or 6,000 to 10,000 cycles.",
         "Proizvajalci dajejo garancijo za 10 do 15 let ali 6.000 do 10.000 ciklov."),
    _row("maintenance", 2.5, "% of the investment a year", 0, 10, True,
         "Upkeep and insurance.", "Vzdrževanje in zavarovanje."),
    _row("fixed_costs", 1200, "EUR a year", 0, 10000, True,
         "Metering, connection to the market, bookkeeping.", "Meritve, dostop do trga, računovodstvo."),
    _row("fees", 11, "EUR/MWh charged", 0, 50, True,
         "Excise duty 1.53, contributions about 4.6, and an estimated 5 for trading.",
         "Trošarina 1,53, prispevki okoli 4,6 in ocenjena provizija za trgovanje 5."),
    _row("capacity_loss", 2, "% a year", 0, 10, True,
         "The battery holds less every year.", "Baterija vsako leto shrani manj."),
    _row("future_income", 90, "% of the income of the last 365 days", 70, 100, True,
         "More batteries make the differences in price smaller. Nobody knows by how much, so the result is a range.",
         "Več baterij zmanjša razlike v ceni. Koliko, ne ve nihče, zato je rezultat razpon."),
)  # fmt: skip

_SOLAR_DAY = dt.date(2026, 12, 25)
# With solar panels behind the same connection (D-230). What is not here is as above
SOLAR_DEFAULTS = (
    _row("size", 1500, "kWh", 250, 5000, False,
         "Your choice.", "Vaša izbira.", _SOLAR_DAY),
    _row("battery_price", 130, "EUR/kWh", 50, 600, True,
         "A chosen starting value, not an offer.", "Izbrana začetna vrednost, ne ponudba.", _SOLAR_DAY),
    _row("solar_size", 200, "kW", 0, 3000, False,
         "Your choice.", "Vaša izbira.", _SOLAR_DAY),
    _row("solar_price", 850, "EUR/kW", 300, 2000, True,
         "An assumption, after an example in a presentation of the market operator, undated: 140 kW for 120,000 EUR.",
         "Predpostavka po primeru iz predstavitve operaterja trga, brez datuma: 140 kW za 120.000 EUR.", _SOLAR_DAY),
    _row("solar_connection", 0, "EUR/kW", 0, 300, True,
         "Not known: the operator of the network sets it for each place. Paid only where the panels have a connection of their own.",
         "Ni znano: določi jo operater omrežja za vsak kraj posebej. Plača se le, če imajo paneli svoj priključek.", _SOLAR_DAY),
    _row("solar_maintenance", 1.5, "% of the investment a year", 0, 5, True,
         "Upkeep, insurance and a new inverter once. An assumption.",
         "Vzdrževanje, zavarovanje in enkrat nov razsmernik. Predpostavka.", _SOLAR_DAY),
    _row("solar_lifetime", 25, "years", 10, 35, True,
         "Makers usually give a warranty of 25 years on the output of panels.",
         "Proizvajalci dajejo na moč panelov običajno 25 let garancije.", _SOLAR_DAY),
    _row("solar_loss", 0.5, "% a year", 0, 2, True,
         "Panels give a little less every year.", "Paneli dajejo vsako leto malo manj.", _SOLAR_DAY),
    _row("solar_future_income", 90, "% of the income of the measured year", 30, 100, True,
         "More panels in the country make the price at noon lower. Nobody knows by how much.",
         "Več panelov v državi zniža ceno opoldne. Koliko, ne ve nihče.", _SOLAR_DAY),
)  # fmt: skip
# What the rules do not say, or what we have not found in them. The page has its words by the codes
OPEN = (
    {
        "code": "least_power",
        "en": "The least agreed power is a share of the connection. The act does not say which connection counts where a "
        "solar plant and a battery share one. Reckoned with the power of the battery.",
        "sl": "Najmanjša dogovorjena moč je delež priključne moči. Akt ne pove, katera priključna moč velja, kadar imata "
        "sončna elektrarna in baterija skupen priključek. Računamo z močjo baterije.",
    },
    {
        "code": "levies",
        "en": "Energy that goes from the panels into the battery pays no network charge. Whether excise duty and "
        "contributions have to be paid for it we have not checked. Reckoned without them.",
        "sl": "Za energijo, ki gre iz panelov v baterijo, ni omrežnine. Ali je treba zanjo plačati trošarino in prispevke, "
        "nismo preverili. Računamo brez njih.",
    },
    {
        "code": "free_years",
        "en": "New batteries directly on medium voltage pay no network charge for three years (article 56.c). The act does "
        "not say whether this also holds with a solar plant behind the same connection.",
        "sl": "Nove baterije neposredno na srednji napetosti tri leta ne plačajo omrežnine (56.c člen). Akt ne pove, ali to "
        "velja tudi, kadar je za istim priključkom sončna elektrarna.",
    },
    {
        "code": "own_use",
        "en": "A solar plant of 50 kW or more pays a little for the power it takes itself, at night for example. It is not "
        "in the figures.",
        "sl": "Sončna elektrarna s 50 kW ali več plača nekaj malega za moč, ki jo jemlje sama, na primer ponoči. Tega v "
        "številkah ni.",
    },
)
