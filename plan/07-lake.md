# 07 Lake: research corpora as partitioned Parquet

**Phase 1.** Depends on 05. Independent of 06 and can run beside it.

**State, 2026-12-20:** done. The acceptance checks passed on sentinel against the real files, first with the registry in a test schema and the lake in a scratch folder (both removed afterwards), then after the deployment against the live registry and `data\lake`. Where the code differs from the steps below is said in *italics* and in `docs/DECISIONS.md` D-032.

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
data/lake/<source>/current.json                    {"version": "v<stamp>"}
data/lake/<source>/v<stamp>/part-<NNNN>.parquet    sorted by (series_id, ts); zstd; row groups of 64k rows
data/lake/<source>/v<stamp>/_series.parquet        key, series_id: the registry ids of this version
data/lake/<source>/v<stamp>/_manifest.json         {"version", "built_at", "files": {name: {sha256, bytes, mtime_ns}}, "skipped", "parts": [...]}
```

- Columns: `series_id int32` (the registry id), `ts timestamp[us, UTC]`, `value float64`, `flag int16`. *No lake source is forecast-shaped today; a file with `issue_time` is left out and belongs to the backend `forecast` (D-032).*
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
   - *As built: the files are staged one at a time into a DuckDB file (their schemas differ; the newest file wins by a number given per file), then each part is deduplicated, sorted and written on its own, so memory is bounded by a part. Rows and flags follow the loader's rules (D-031, `store/flags.py`).*
   - Write the manifest, then swap the directory atomically (`part` files into `v<stamp>/`, update `current.json`, delete the previous version after 15 min, as the old store did).
3. `needs_build(source)` (*and `build_reason`, which says why; also when the registry gives a key another id than the build has*): bronze file set or hashes differ from the manifest **and** (changed bytes > 10 % or last build older than 7 days). These sources change rarely; bulk downloads in progress should not trigger daily rebuilds of 820 M rows. A `--force` flag for after a finished download campaign.
4. Until a rebuild, files newer than the manifest are read directly as a delta (same query, small).
5. Update `series.first_ts`, `last_ts`, `n_obs` for lake series from a `GROUP BY series_id` over the built parts.
6. **One read function** in `store/read.py`:
   ```python
   def read_series(series_ids: list[int], start=None, end=None, *, resolution: str | None = None,
                   mask_flags: bool = True) -> pd.DataFrame   # columns: series_id, ts, value[, min, max, n]
   ```
   *Two more keyword arguments: `run_id` and `conn`. Buckets are whole, whatever the bounds; resolutions are `1h` and `1d`.*
   It looks up `backend` per series, queries `obs` / `obs_1h` / `obs_1d` for `db`, DuckDB for `lake` (`WHERE series_id IN (…) AND ts BETWEEN …`, with `time_bucket` when a resolution is asked), `forecast_value` for `forecast` (latest run unless a run is named), and concatenates. Callers never branch on the backend.
7. Resolution choice helper (*`choose_resolution`, and `resolution_for` which reads the periods from the registry*): given a range and a maximum number of points, pick raw, 1 h or 1 d so that the result stays under the limit (replaces the pandas downsampling in `SensorIndex.readings`).
8. Keep one DuckDB connection per process with the lake views registered; reads are concurrent-safe on a read-only connection per thread (`con.cursor()`).
9. Service: `Service("lake", "soca_fm.store.lake build --if-needed", 360, group="system", timeout=720)`, low process priority.
10. **Training export** (used by plans 13 and 19): `python -m soca_fm.store.export --quantities … --start … --end … --out <dir>` writes Parquet in the tidy schema with the registry columns joined (`key`, quantity code, unit, entity id, lat, lon, kind, period), from both backends. *Also `--sources`, `--kinds`, `--access`, `--no-mask`; the period is `period_s`, in seconds; `series.parquet` and `export.json` beside the data.* This is the hand-over format to e3black; it replaces reading `data/raw` directly in any model code.

## Acceptance checks

Measured on sentinel on 2026-12-20 from a separate worktree: the real `data\raw` read only, the registry filled into a schema of `twin_test` (169,507 series in 27 s), the lake written to a scratch folder. Schema and folder were removed afterwards. The whole run was made twice, the second time with the code as merged on top of plan 06: the same row counts for every source, the same times within a few per cent.

- [x] Reading one ERA5-Land point series for one year takes under 0.3 s warm, a full 75-year hourly series under 2 s (measure on sentinel). *(`cds:era5land_ts:ljubljana:sde`, 674,472 rows, 1950–2026. One year (8,784 rows): 0.10 s the first time, 0.022 s warm (median of six). All 77 years: 0.155 s warm. The year as daily buckets: 0.034 s; all years as daily buckets: 0.18 s. A series in the last part: 0.020 s. Twenty series of three sources for one year: 0.074 s.)*
- [x] Peak memory of `build copernicus_cds` under 20 GB; wall time recorded. *(Peak working set 4.8 GB, peak commit 5.3 GB; 236 s for 820,379,904 rows in 128 files (9.5 GB), at below-normal priority with 4 threads beside the live pollers. All twelve sources one after the other: under 7 minutes.)*
- [x] Row counts per source equal the deduplicated bronze counts (DuckDB `count(*)` over bronze with the same `QUALIFY`). *(`lake verify` stages the files again and counts the distinct (series, time) pairs on its own; equal for all twelve, table below. `copernicus_cds` holds 280.6 M duplicate rows in overlapping files; `nasa_power` is stored twice; of `open_meteo` 15.9 M rows are the "previous runs" series of the backend `forecast` or have no value.)*
- [x] `read_series` returns identical frames for a `db` series and for the same data loaded as a lake fixture (backend-independence test). *(`tests/test_lake.py::test_read_series_is_the_same_from_the_database_and_from_the_lake`: 20 combinations of range, resolution and masking, compared exactly; runs in CI's database job.)*
- [x] `data/lake` total size recorded; expected well under the 19.5 GB of the old store for the same sources (integer ids instead of strings). *(4.83 GB for 729.4 M rows of 37,350 series.)*
- [x] Definition of done (plan 00 §5), the part that needs the deployment: the job `lake` has built the sources against the live registry, `jobs status` ok on both machines. *(Checked 2026-12-20 after the deployment. The job built all twelve sources in its first run, 15:55–16:03, about 7 minutes: 729,389,766 rows of 37,350 series, the same count per source as in the trial; the registry holds 37,392 series of backend `lake`, the 42 without rows have no statistics. `lake verify` on the live lake: equal for all twelve. The ERA5-Land series read through the live registry: one year 0.021 s warm, all 77 years 0.14 s. `jobs status`: every service ok on sentinel (the job `lake` among them; the one warning is the Open-Meteo previous-runs download, which is older than this plan) and on atena, which has no part in the lake and whose checkout is still at the merge of plan 04.)*

| Source | Files | Rows in the files | Rows in the lake | Series | Parts | MB | Build, s |
|---|---:|---:|---:|---:|---:|---:|---:|
| `copernicus_cds` | 128 | 820,379,904 | 539,798,170 | 992 | 41 | 3,823 | 236 |
| `open_meteo` | 402 | 85,544,249 | 69,617,017 | 544 | 4 | 324 | 38 |
| `cmems` | 178 | 65,077,400 | 65,077,400 | 333 | 4 | 439 | 32 |
| `published` | 8 | 27,006,838 | 26,625,522 | 1,078 | 2 | 125 | 8 |
| `eobs` | 8 | 14,974,183 | 14,974,183 | 563 | 1 | 55 | 5 |
| `nasa_power` | 64 | 12,892,800 | 6,373,570 | 384 | 1 | 18 | 7 |
| `eo_sites` | 429 | 3,772,995 | 3,772,995 | 7,661 | 1 | 34 | 13 |
| `sistat` | 14 | 1,983,178 | 1,983,178 | 24,498 | 1 | 4 | 3 |
| `gee` | 2,328 | 1,001,500 | 1,001,500 | 427 | 1 | 8 | 42 |
| `eurostat` | 13 | 137,065 | 137,065 | 785 | 1 | 0.4 | 1 |
| `cdse_stats` | 120 | 28,721 | 28,336 | 84 | 1 | 0.1 | 3 |
| `modis_ornl` | 1 | 830 | 830 | 1 | 1 | 0.0 | 1 |

`build --if-needed` with nothing to do: 2.5 s for all sources. A training export of `air_temperature` from `eobs` and `nasa_power`, 2000–2020: 309 series, 2.37 M rows, 1.5 s.

## Pitfalls

- `copernicus_cds` holds both point series (tidy) and raw grids under `files/`; only the tidy tables go to the lake.
- `published` contains projections to 2071 and annual grids kept raw (D-015, D-017); respect the `kind` in the registry and do not coerce everything into observations.
- DuckDB's `read_parquet` over 5,000 small files is slow to plan: pass an explicit file list, and build per source, not across sources.
- Windows: DuckDB temp files on `D:`; clean `_cache/duckdb` after each build.
- Do not let the dashboard process build the lake (the old store keeper did, and competed with requests). It is a separate scheduled job.

## Out of scope

Raw grids (NetCDF, GRIB) as fields. They stay in `raw/<source>/files/`; gridded serving is a later extension (PROPOSAL phase 6).
