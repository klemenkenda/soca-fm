"""What the calculator starts with, each figure with its basis (D-200). The codes are fixed: the page has its words by them.

``low`` and ``high`` are how far the slider goes. No seller and no offer is named.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

AS_OF = dt.date(2026, 12, 23)


def _row(
    code: str, value: float, unit: str, low: float, high: float, estimate: bool, en: str, sl: str
) -> dict[str, Any]:
    return {
        "code": code, "value": value, "unit": unit, "low": low, "high": high, "estimate": estimate,
        "basis_en": en, "basis_sl": sl, "as_of": AS_OF,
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
