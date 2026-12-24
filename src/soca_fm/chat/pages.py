"""The pages of the site as the helper knows them: what is where, in a sentence, in both languages.

``web/src/pages.tsx`` is the truth about paths and roles; a test holds the two together. ``words`` are what people call
the thing, for the search.
"""

from __future__ import annotations

import dataclasses


@dataclasses.dataclass(frozen=True)
class Page:
    path: str
    title_en: str
    title_sl: str
    about_en: str
    about_sl: str
    words: str = ""
    least: str | None = None  # the lowest role that may open it; None: everybody

    def title(self, lang: str) -> str:
        return self.title_sl if lang == "sl" else self.title_en

    def about(self, lang: str) -> str:
        return self.about_sl if lang == "sl" else self.about_en


PAGES = (
    Page("/", "Slovenia now", "Slovenija zdaj",
         "The state of the country now: weather, rivers, air, power, roads and warnings at a glance.",
         "Stanje v državi zdaj: vreme, reke, zrak, elektrika, ceste in opozorila na enem mestu.",
         "home overview start current domov pregled trenutno danes vreme reke zrak elektrika"),
    Page("/map", "Map", "Zemljevid",
         "Measurements, warnings and events on a map, in layers that you can switch on and off.",
         "Meritve, opozorila in dogodki na zemljevidu, po plasteh, ki jih lahko vklopite in izklopite.",
         "layers events measurements rivers stations karta plasti sloji dogodki meritve reke postaje"),
    Page("/objects", "Map of objects", "Zemljevid objektov",
         "What the twin knows and where it is, without measurements.",
         "Kaj dvojček pozna in kje je, brez meritev.",
         "objects buildings plants bridges infrastructure objekti stavbe elektrarne mostovi infrastruktura"),
    Page("/forecasts", "Forecasts", "Napovedi",
         "What the models expect in the next hours and days, and how good the models are.",
         "Kaj modeli pričakujejo v naslednjih urah in dneh in kako dobri so modeli.",
         "forecast prediction tomorrow model accuracy napoved jutri model natančnost"),
    Page("/alerts", "Alerts", "Opozorila",
         "Warnings of hazards: the official ones of ARSO, ours from the measurements and the expected ones, open and closed.",
         "Opozorila na nevarnosti: uradna opozorila ARSO, naša iz meritev in pričakovana, odprta in zaprta.",
         "warnings hazard flood storm danger nevarnost poplava neurje alarm"),
    Page("/situation", "Situation in detail", "Stanje podrobno",
         "Warnings and events of the last 24 hours with the data behind them, and the places with most people at risk.",
         "Opozorila in dogodki zadnjih 24 ur s podatki za njimi ter kraji, kjer je ogroženih največ ljudi.",
         "events incidents interventions people at risk dogodki intervencije ogroženi"),
    Page("/board", "Situation board", "Situacijska tabla",
         "The whole screen for a duty room: warnings, events and the map, without a menu.",
         "Celozaslonski pregled za dežurno sobo: opozorila, dogodki in zemljevid, brez menija.",
         "duty room wall screen dežurstvo zaslon tabla"),
    Page("/dashboards", "Dashboards", "Nadzorne plošče",
         "Pages put together from maps, charts and lists, for a place, a river or a duty.",
         "Strani, sestavljene iz zemljevidov, grafov in seznamov: za kraj, reko ali dežurstvo.",
         "dashboard charts plošča grafi"),
    Page("/licences", "Data and licences", "Podatki in licence",
         "Whose the data on this site are, and on what terms they may be used.",
         "Čigavi so podatki na tej strani in pod kakšnimi pogoji se smejo uporabljati.",
         "licence licences terms owner download reuse licenca pogoji lastnik prenos uporaba"),
    Page("/scenarios", "What-if scenarios", "Scenariji »kaj če«",
         "Who and what lies inside a flood zone or a drawn area. A computation on stated assumptions, not a forecast.",
         "Kdo in kaj leži v poplavnem območju ali v narisanem obrisu. Izračun ob navedenih predpostavkah, ne napoved.",
         "scenario flood zone residents area scenarij poplavno območje prebivalci", "viewer"),
    Page("/scenarios/roads", "Which roads matter most", "Katere ceste so najpomembnejše",
         "Where a break of a state road would affect the most residents. A calculation, not a warning.",
         "Kje bi prekinitev državne ceste prizadela največ prebivalcev. Izračun, ne opozorilo.",
         "road break detour ceste prekinitev obvoz", "viewer"),
    Page("/catalogue", "Catalogue", "Katalog",
         "Every source, quantity and series the twin holds, with a search.",
         "Vsi viri, veličine in časovne vrste, ki jih hrani dvojček, z iskanjem.",
         "sources data series variables search viri podatki vrste iskanje", "viewer"),
    Page("/account", "My account", "Moj račun",
         "Password, second factor, messages about alerts, and tokens for programs.",
         "Geslo, drugi faktor, sporočila o opozorilih in žetoni za programe.",
         "password token settings e-mail notifications geslo žeton nastavitve obvestila", "viewer"),
    Page("/ops", "Operations", "Obratovanje",
         "Whether the system works: jobs, downloads, machines and missing data.",
         "Ali sistem deluje: opravila, prenosi, stroji in manjkajoči podatki.",
         "jobs downloads status machines missing opravila prenosi stanje stroji manjkajoči", "operator"),
    Page("/ops/missing", "Missing data", "Manjkajoči podatki",
         "Which data are missing, since when and why.",
         "Kateri podatki manjkajo, od kdaj in zakaj.",
         "gaps missing completeness vrzeli manjka popolnost", "operator"),
    Page("/people", "People", "Ljudje",
         "Who has an account, with which role and groups.",
         "Kdo ima račun, s kakšno vlogo in v katerih skupinah.",
         "users roles groups uporabniki vloge skupine", "admin"),
)  # fmt: skip
