# 07 Lake: research corpora as partitioned Parquet

**Phase 1.** Depends on 05. Independent of 06 and can run beside it.

**Suggested model:** Sonnet. The work is well specified and mostly mechanical; give the one-read-function design (step 6) to Opus if Sonnet's first version leaks backend details into callers.

## Goal

The large research sources (reanalysis, satellite statistics, national statistics, published datasets) can be read by series and time range in well under a second without a database copy and without the 19.5 GB series store. One function reads any series, whichever backend holds it.

## Read first

- `src/soca_fm/dashboard/series_store.py` (what it does well: sorted, small row groups)
- Plan 05 step 12 (the list of lake sources)
- `docs/DECISIONS.md` D-003, D-008, D-016

## Sources (backend `lake`), with rows today

`copernicus_cds` 820 M, `open_meteo` archive 82 M, `cmems` 65 M, `published` 27 M, `eobs` 15 M, `nasa_power` 13 M, `eo_sites` 3.8 M, `sistat` 2 M, `gee` 1 M, `eurostat`, `cdse_stats`, `modis_ornl`. About 1 billion rows that the twin reads rarely and the model training reads in bulk.

## Layout

```
data/lake/<source>/part-<NNNN>.parquet        sorted by (series_id, ts); zstd; row groups of 64k rows
data/lake/<source>/_manifest.json             {"version", "built_at", "files": {bronze path: sha256}, "parts": [...]}
```

- Columns: `series_id int32` (the registry id), `ts timestamp[us, UTC]`, `value float64`, `flag int16`. Forecast-shaped lake sources add `issue_time`.
- Parts are split by `series_id` ranges of about 20 M rows, so one series is in one part and its rows are contiguous: a read touches the row groups whose `series_id` min/max statistics include it.
- Built by an out-of-core sort, never by loading a source into memory.

## Steps

1. Add extra `lake = ["duckdb>=1.1", "pyarrow>=14"]`.
2. `store/lake.py: build(source)`:
   - DuckDB with `SET memory_limit='16GB'; SET temp_directory='<data>/_cache/duckdb'; SET threads=4`.
   - `CREATE TEMP VIEW raw AS SELECT * FROM read_parquet([...bronze files...], union_by_name=true)`.
   - Join to a DuckDB table of `(key, series_id)` exported from the registry; unknown keys are registered first (`registry.series.ensure`).
   - Deduplicate with `QUALIFY row_number() OVER (PARTITION BY series_id, ts ORDER BY file_order DESC) = 1` (latest file wins; `file_order` from `filename` mapped to mtime).
   - `COPY (… ORDER BY series_id, ts) TO '<tmp dir>' (FORMAT parquet, COMPRESSION zstd, ROW_GROUP_SIZE 65536, FILE_SIZE_BYTES '512MB')`.
   - Write the manifest, then swap the directory atomically (`part` files into `v<stamp>/`, update `current.json`, delete the previous version after 15 min, as the old store did).
3. `needs_build(source)`: bronze file set or hashes differ from the manifest **and** (changed bytes > 10 % or last build older than 7 days). These sources change rarely; bulk downloads in progress should not trigger daily rebuilds of 820 M rows. A `--force` flag for after a finished download campaign.
4. Until a rebuild, files newer than the manifest are read directly as a delta (same query, small).
5. Update `series.first_ts`, `last_ts`, `n_obs` for lake series from a `GROUP BY series_id` over the built parts.
6. **One read function** in `store/read.py`:
   ```python
   def read_series(series_ids: list[int], start=None, end=None, *, resolution: str | None = None,
                   mask_flags: bool = True) -> pd.DataFrame   # columns: series_id, ts, value[, min, max, n]
   ```
   It looks up `backend` per series, queries `obs` / `obs_1h` / `obs_1d` for `db`, DuckDB for `lake` (`WHERE series_id IN (…) AND ts BETWEEN …`, with `time_bucket` when a resolution is asked), `forecast_value` for `forecast` (latest run unless a run is named), and concatenates. Callers never branch on the backend.
7. Resolution choice helper: given a range and a maximum number of points, pick raw, 1 h or 1 d so that the result stays under the limit (replaces the pandas downsampling in `SensorIndex.readings`).
8. Keep one DuckDB connection per process with the lake views registered; reads are concurrent-safe on a read-only connection per thread (`con.cursor()`).
9. Service: `Service("lake", "soca_fm.store.lake build --if-needed", 360, group="system", timeout=720)`, low process priority.
10. **Training export** (used by plans 13 and 19): `python -m soca_fm.store.export --quantities … --start … --end … --out <dir>` writes Parquet in the tidy schema with the registry columns joined (`key`, quantity code, unit, entity id, lat, lon, kind, period), from both backends. This is the hand-over format to e3black; it replaces reading `data/raw` directly in any model code.

## Acceptance checks

- [ ] Reading one ERA5-Land point series for one year takes under 0.3 s warm, a full 75-year hourly series under 2 s (measure on sentinel).
- [ ] Peak memory of `build copernicus_cds` under 20 GB; wall time recorded.
- [ ] Row counts per source equal the deduplicated bronze counts (DuckDB `count(*)` over bronze with the same `QUALIFY`).
- [ ] `read_series` returns identical frames for a `db` series and for the same data loaded as a lake fixture (backend-independence test).
- [ ] `data/lake` total size recorded; expected well under the 19.5 GB of the old store for the same sources (integer ids instead of strings).

## Pitfalls

- `copernicus_cds` holds both point series (tidy) and raw grids under `files/`; only the tidy tables go to the lake.
- `published` contains projections to 2071 and annual grids kept raw (D-015, D-017); respect the `kind` in the registry and do not coerce everything into observations.
- DuckDB's `read_parquet` over 5,000 small files is slow to plan: pass an explicit file list, and build per source, not across sources.
- Windows: DuckDB temp files on `D:`; clean `_cache/duckdb` after each build.
- Do not let the dashboard process build the lake (the old store keeper did, and competed with requests). It is a separate scheduled job.

## Out of scope

Raw grids (NetCDF, GRIB) as fields. They stay in `raw/<source>/files/`; gridded serving is a later extension (PROPOSAL phase 6).
