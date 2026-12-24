"""The helper's list of pages (D-205) against the pages of the web application."""

from __future__ import annotations

import re
from pathlib import Path

from soca_fm.chat.pages import PAGES

WEB = Path(__file__).parents[1] / "web" / "src" / "pages.tsx"


def test_every_page_is_there_for_the_same_people():
    text = WEB.read_text(encoding="utf-8")
    text = text[text.index("PAGES: Page[]") :]
    there = {}
    for piece in re.split(r"(?=\bpath: ')", text)[1:]:
        least = re.search(r"least: '(\w+)'", piece)
        there["/" + re.match(r"path: '([^']*)'", piece)[1]] = least and least[1]
    for page in PAGES:
        assert page.path in there, f"{page.path} is not a page of the site"
        assert page.least == there[page.path], page.path
    # what stands in the menu can be found
    menu = {"/" + p for p in re.findall(r"path: '([^']*)',\s*label:", text)}
    assert menu <= {p.path for p in PAGES}


def test_both_languages_are_written():
    for p in PAGES:
        assert all((p.title_en, p.title_sl, p.about_en, p.about_sl, p.words)), p.path
    assert len({p.path for p in PAGES}) == len(PAGES)
