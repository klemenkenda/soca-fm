# File names under `data/raw/<source>/` on sentinel

One file per source: the names of its top-level files (and `_empty/<chunk>` markers), listed on
2026-12-20. `tests/test_contract.py` uses them to make sure that a connector's `plan()` still gives
the chunks on disk their names: a changed name would download a provider's whole archive again.
Names only; no data.
