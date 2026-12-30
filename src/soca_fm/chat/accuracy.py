"""How good our own forecasts are, for the helper (D-209): the same numbers as on the page of forecasts, from the trials on
history and over the series that the person may see."""

from __future__ import annotations

import datetime as dt
import re
from typing import TYPE_CHECKING, Annotated, Any

from pydantic import BaseModel, ConfigDict, Field

from soca_fm.store.queries import forecasts as queries

from .quantities import alike
from .words import Result, Value

if TYPE_CHECKING:
    from .tools import Desk

Row = dict[str, Any]
SHOWN = 8
# the titles of the groups are in English only; the words are also for finding them
GROUPS = {
    "power": ("Elektrika: odjem in proizvodnja (ELES)", "electricity load production elektrika poraba"),
    "rivers": ("Reke: pretok in vodostaj", "rivers discharge water level reke pretok vodostaj"),
    "air": ("Kakovost zraka", "air quality pm10 pm2.5 no2 o3 ozone zrak delci ozon"),
    "sea": ("Morje pri Kopru: gladina in temperatura", "sea level temperature morje gladina"),
    "groundwater": ("Gladina podzemne vode", "groundwater wells podzemna voda vodnjaki"),
    "lake_cerknica": ("Gladina Cerkniškega jezera", "lake cerknica jezero cerkniško"),
    "water_temperature": ("Temperatura Sore", "water temperature river sora temperatura vode reke"),
    "traffic": ("Promet na števcih", "traffic roads promet ceste"),
}


class Accuracy(BaseModel):
    """How good this site's own forecasts were in trials on history: the usual error by how far ahead, and how much smaller it is
    than that of a simple method. about: one subject (rivers, air, electricity ...); without it an overview of all."""

    model_config = ConfigDict(extra="forbid")
    about: Annotated[str, Field(min_length=2, max_length=80)] | None = None


def ahead(first: int) -> tuple[str, str]:
    """The range of lead times that begins with this hour: for the name of a value, and as people read it."""
    from soca_fm.forecast.targets import LEAD_BUCKETS

    later = [b for b in LEAD_BUCKETS if b > first]
    return (
        (f"{first}_{later[0] - 1}h", f"{first}\N{EN DASH}{later[0] - 1} h")
        if later
        else (f"from_{first}h", f"≥ {first} h")
    )


def accuracy(desk: Desk, a: Accuracy) -> Row:
    from .tools import Wrong, unit

    try:
        from soca_fm.forecast import serve
    except ImportError:  # the extra "forecast" is not installed on this machine
        raise Wrong("the accuracy of forecasts cannot be read here") from None
    sl, now = desk.lang == "sl", desk.now if isinstance(desk.now, dt.datetime) else dt.datetime.now(dt.UTC)
    seen = serve.groups(desk.conn, desk.access, now)
    if not seen:
        desk.none_open = True
        return {"nothing": "no forecasts of this site are open to this person: say this and no more, not why"}
    groups = seen
    if a.about is not None:
        groups = [g for g in seen if alike(a.about, f"{g['id']} {g['title']} {' '.join(GROUPS.get(g['id'], ()))}")]
        if not groups:
            raise Wrong("no forecasts of this; there are: " + "; ".join(g["title"] for g in seen))
    told, rows = [], []
    for g in groups[:SHOWN]:
        mine, public = (
            (
                queries.skill(desk.conn, who, g["id"], g["model"]),
                queries.typical_error(desk.conn, who, g["id"], g["model"]),
            )
            for who in (desk.access, desk.nobody)
        )
        better, errors = mine
        if not better and not errors:
            continue
        # a number over more series than anybody sees holds something of the closed ones
        hidden = [[r["n_series"] for r in part] for part in mine] != [[r["n_series"] for r in part] for part in public]
        if a.about is None:  # the overview: the first hours, where they are best, and the farthest range that we have
            better, errors = [better[0], *better[1:][-1:]] if better else [], []
        title = GROUPS[g["id"]][0] if sl and g["id"] in GROUPS else g["title"]
        values = {}
        for r in better:
            name, said = ahead(r["lead_bucket"])
            desk.counts |= set(re.findall(r"\d+", said))
            values[f"better_{name}"] = Value(100 * float(r["skill"]), "%")
            rows.append([title, said, "Napaka manjša za" if sl else "Error smaller by", 100 * float(r["skill"]), "%"])
        for r in errors:
            name, said = ahead(r["lead_bucket"])
            quantity = desk._name(desk._quantities.get(r["quantity"] or ""), r["quantity"] or "")
            values[f"error_{name}_{r['quantity'] or 'value'}"[:40]] = Value(float(r["rmse"]), unit(r["unit"]))
            rows.append(
                [
                    title,
                    said,
                    f"{'Običajna napaka' if sl else 'Usual error'}: {quantity}",
                    float(r["rmse"]),
                    unit(r["unit"]) or None,
                ]
            )
        key = desk._add(Result(title, f"accuracy of our forecasts: {g['title']}", values, hidden))
        told.append(desk._told(key))
    if not told:
        return {"nothing": "these forecasts have not been tried on history yet: say so"}
    desk.blocks.append(
        {"type": "table", "columns": desk._heads("forecast", "ahead", "what", "value", "unit"), "rows": rows, "more": 0}
    )
    desk.blocks.append({"type": "method", "items": [], "how": "accuracy"})
    desk._link("/forecasts", "Napovedi" if sl else "Forecasts")
    return {
        "results": told,
        "path": "/forecasts",
        "shown_on_the_page": ["table"],
        "what_they_are": "better_1_6h: by how many percent the error, 1 to 6 hours ahead, is smaller than that of the simple method "
        "(the value at the same time one cycle before); below zero it is larger. error_...: the usual error in the unit given, the "
        "median of the places",
        "how_to_say_it": "with every better_ of the first hours give in the same sentence that of the farthest range too, and the hours of "
        "both: the first hours alone flatter the forecasts",
        "say": "these are trials on history, no promise for the next forecast",
    }
