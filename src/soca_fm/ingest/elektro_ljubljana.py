"""Elektro Ljubljana (distribution company): 15-minute network load by customer group, open data.

Dataset on podatki.gov.si, "Poraba in prevzem EE v omrezju Elektra Ljubljana ..." (2024 so far; every later
yearly edition with the same file names is picked up too):
  supply   energy taken from / returned to the transmission grid, all supply substations (RTP) TOGETHER
  groups   energy taken from / fed into the grid by customer group: A1 no generation, A2 own plant (PS2),
           A3 own plant with net-metering (self-supply), B generators connected directly to the grid

Values are kWh (kvarh) per quarter hour. Source labels are UTC and mark the END of the interval (checked
against ELES, correlation 0.995+); stored here at the UTC start. The publisher notes that places without a smart
meter are estimated. Values are kept as published; some feed-in values are clearly wrong (A1, A2 spikes).
"""
from __future__ import annotations

import io
import re

import pandas as pd

from .common import RateLimiter, already_done, get_session, save_frame, write_series_meta

NAME = "elektro_ljubljana"
DOMAIN = "energy"
DESCRIPTION = "Elektro Ljubljana: 15-min network load by customer group and supply from the transmission grid (2024)"
AUTH = None
LANDING = "https://podatki.gov.si/dataset/a5618ff9-429b-44c8-8a31-b439437ca7b4"
API = "https://podatki.gov.si/api/3/action/package_search"
PROVENANCE = dict(
    publisher="Elektro Ljubljana, d.d.",
    landing=LANDING,
    endpoints=[API],
    licence="published as open data on podatki.gov.si; no specific licence given",
    licence_url=LANDING,
    attribution="Vir: Elektro Ljubljana, d.d., podatki.gov.si",
    notes="Published for the research community. The publisher takes no responsibility for accuracy; loads of places "
          "without a smart meter are estimated.",
    watch=["no specific licence named: credit Elektro Ljubljana and podatki.gov.si"],
    checked="2026-12-19",
)

GROUPS = {"A1": "customers without generation", "A2": "customers with their own plant (PS2)",
          "A3": "customers with a self-supply plant", "B": "generators connected directly to the grid"}
SUPPLY = {"a_pos": ("supply_import", "kWh", "Energy taken from the transmission grid"),
          "a_neg": ("supply_export", "kWh", "Energy returned to the transmission grid"),
          "r_pos": ("supply_reactive_import", "kvarh", "Reactive energy taken from the transmission grid"),
          "r_neg": ("supply_reactive_export", "kvarh", "Reactive energy returned to the transmission grid")}
GROUP_VARS = {"a_pos": ("group_consumption", "kWh", "Energy taken from the grid"),
              "a_neg": ("group_feed_in", "kWh", "Energy fed into the grid")}


def parse(text: str) -> tuple[pd.DataFrame, list[dict]]:
    df = pd.read_csv(io.StringIO(text), sep=";", decimal=",")
    ts = pd.to_datetime(df["datumcas_meritve"], utc=True) - pd.Timedelta(minutes=15)
    grouped = "klas" in df.columns
    code = df["klas"].str.split(" ").str[0] if grouped else pd.Series("", index=df.index)
    if grouped and set(code) - set(GROUPS):
        raise ValueError(f"unknown customer groups {set(code) - set(GROUPS)}")
    frames, meta = [], []
    for c, (var, unit, label) in (GROUP_VARS if grouped else SUPPLY).items():
        for g in sorted(set(code)):
            m = code == g
            sid = f"{NAME}:{var}" + (f":{g}" if g else "")
            frames.append(pd.DataFrame({"series_id": sid, "timestamp": ts[m], "value": df.loc[m, c]}))
            meta.append({"series_id": sid, "domain": DOMAIN, "freq": "15min", "unit": unit, "variable": var,
                         "label": label + (f", {GROUPS[g]}" if g else ""), "customer_group": g or None,
                         "dataset": "groups" if grouped else "supply", "region": "SI",
                         "site_name": "Elektro Ljubljana distribution network", "covariate_type": "past",
                         "timestamp_note": "UTC start of the quarter hour",
                         "provenance": f"Elektro Ljubljana, {LANDING}"})
    return pd.concat(frames, ignore_index=True).dropna(subset=["value"]), meta


def add_arguments(p):
    p.add_argument("--force", action="store_true")


def run(args):
    sess, lim = get_session(), RateLimiter(1)
    with lim:
        r = sess.get(API, params={"q": "Elektra Ljubljana", "rows": 50}, timeout=60)
    r.raise_for_status()
    found = 0
    for pkg in r.json()["result"]["results"]:
        for res in pkg["resources"]:
            f = re.search(r"/(prevzemeeizprenosa|porabaeenamm)\w*?(20\d\d)\w*\.csv$", res["url"].lower())
            if not f:
                continue
            found += 1
            name = ("supply" if f.group(1).startswith("prevzem") else "groups") + f"_{f.group(2)}"
            if already_done(NAME, name) and not args.force:
                continue
            with lim:
                r = sess.get(res["url"], timeout=180)
            r.raise_for_status()
            df, meta = parse(r.content.decode("utf-8-sig"))
            save_frame(df, NAME, name)
            write_series_meta(NAME, meta)
    if not found:
        raise RuntimeError("Elektro Ljubljana dataset not found on podatki.gov.si")
