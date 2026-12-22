# Fitting the groundwater models

Run once a year, when ARSO's daily archive of the past year is loaded (D-121). On sentinel, never in the live
checkout's folder, and not at 02:20, 08:20, 14:20 or 20:20 UTC, when the forecasts need the GPU. LightGBM and
scikit-learn are not in the service's environment: install them into a folder of their own (`uv pip install --target lib`).

Environment: `GW_DIR` (a folder for everything made here; holds `gw_daily.pkl`, the daily levels as a table day x well,
and `eraloc.pkl`), `GW_WEATHER` (ERA5-Land at the river catchments, station rain by six hours and ECMWF's runs, as
the river net was fitted on), `SOCA_FM_DATA_DIR`, `PYTHONPATH=lib`, `DV=2`, `S0=2005`.

1. `prep.py`: the wells with a good record, their places, rain of the gauges.
2. `data.py`: rain and temperature at every well, the snow and soil balance, ECMWF as issued. Writes `data2.npz`, `const.npz`.
3. `fit.py` with `E1=2023`: fits to the end of 2023, scores 2024 and 2025, keeps the misses for the bands.
4. `fit.py` with `E1=2025`: the fit that runs.
5. `pack.py`: writes `groundwater_mix.npz`, says how well the bands hold and whether the live code answers as the fitted models.

Then put the file at `data/forecast/groundwater_mix.npz` on the machine that forecasts. The dates in the scripts (2023,
2025-12-31) move with the year. `gw.py` holds the features, the split and the score.
