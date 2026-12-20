"""Text helpers of all connectors: one slug, one number parser, one name normaliser (plan 09).

Series keys on disk were built with several slightly different slugs. The differences are
arguments here, so each connector states its rule in one call and no key changes.
"""
from __future__ import annotations

import html
import re
import unicodedata

import pandas as pd

_SL = str.maketrans("čšžćđČŠŽĆĐ", "cszcdCSZCD")
_TAG = re.compile(r"<[^>]+>")
_WS = re.compile(r"\s+")


def slug(s, *, letters: str = "ascii", collapse: bool = True, sep: str = "_") -> str:
    """Lower-case identifier from free text.

    ``letters``: which characters survive besides digits:
      "ascii"    a-z, with č š ž ć đ written as c s z c d (police_accidents, sos112)
      "sl"       a-z and č š ž ć đ kept (atena, published, traffic)
      "unicode"  anything ``str.isalnum`` accepts (energy_charts)
    ``collapse``: a run of other characters becomes one separator (else one each).
    Leading and trailing separators are removed."""
    s = str(s).lower()
    if collapse:
        s = _WS.sub(" ", s).strip()
    if letters == "ascii":
        s = s.translate(_SL)
        bad = r"[^0-9a-z]"
    elif letters == "sl":
        bad = r"[^0-9a-zčšžćđ]"
    elif letters == "unicode":
        out = "".join(c if c.isalnum() else sep for c in s)
        return (re.sub(f"{re.escape(sep)}+", sep, out) if collapse else out).strip(sep)
    else:
        raise ValueError(f"unknown letters: {letters!r}")
    return re.sub(bad + ("+" if collapse else ""), sep, s).strip(sep)


def to_number(x, *, decimal: str = ".", thousands: str | None = None, missing: tuple = ("", "-"),
              strip: str = ""):
    """Text -> float, or None when it is not a number.

    ``decimal``: "." or ","; with "," a "." is read as a decimal point too unless ``thousands="."``.
    ``thousands``: separator to remove first. ``missing``: codes of the provider that mean "no value".
    ``strip``: characters to remove anywhere (e.g. "<" of "<2").
    A pandas Series gives a Series of floats (NaN for no value)."""
    if isinstance(x, pd.Series):
        s = x.astype("string").str.strip()
        for ch in strip:
            s = s.str.replace(ch, "", regex=False)
        s = s.mask(s.isin(list(missing)))
        if thousands:
            s = s.str.replace(thousands, "", regex=False)
        if decimal != ".":
            s = s.str.replace(decimal, ".", regex=False)
        return pd.to_numeric(s, errors="coerce").astype(float)
    if x is None:
        return None
    if isinstance(x, bool):
        return float(x)
    if isinstance(x, (int, float)):
        v = float(x)
        return v if v == v else None
    s = str(x).strip()
    for ch in strip:
        s = s.replace(ch, "")
    s = s.strip()
    if s in missing:
        return None
    if thousands:
        s = s.replace(thousands, "")
    if decimal != ".":
        s = s.replace(decimal, ".")
    try:
        v = float(s)
    except ValueError:
        return None
    return v if v == v else None


def norm_name(s, *, keep_spaces: bool = False) -> str:
    """A name for comparing: lower case, without accents, punctuation and (unless kept) spaces."""
    s = unicodedata.normalize("NFKD", str(s or "").replace("đ", "d").replace("Đ", "D"))
    s = "".join(c for c in s if not unicodedata.combining(c)).lower()
    s = re.sub(r"[^0-9a-z]+", " ", s).strip()
    return s if keep_spaces else s.replace(" ", "")


def strip_tags(s: str) -> str:
    """Text of an HTML fragment: tags removed, entities decoded, white space collapsed."""
    return _WS.sub(" ", html.unescape(_TAG.sub("", s))).strip()
