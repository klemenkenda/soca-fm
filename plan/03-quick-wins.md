# 03 Quick wins: speed and exposure of the current site

**Phase 0.** Small, low-risk changes to the existing code that remove the worst waits and the most exposed endpoints while the backbone (plans 04–08) is built. Nothing here is architecture; all of it is thrown away with the old dashboard. Do not spend more than a few days.

**Suggested model:** Opus. Small changes, but to concurrent code in a live, public server (locks, background rebuilds, keep-alive, access checks). Sonnet is fine for steps 4 and 6's header and vendoring work.

## Goal

Cold sensor page under 2 s; no hourly multi-gigabyte rebuild; operational detail not readable by the whole internet.

## Read first

- CURRENT_ARCHITECTURE.md §5, §6, §9
- `src/soca_fm/ingest/common.py` (`write_series_meta`)
- `src/soca_fm/dashboard/server.py`, `sensors.py` (`refresh`, `site_last`, `warnings`, `_files`), `series_store.py` (`build`, `needs_build`, `Store.read`), `collect.py` (`Inventory.scan`, `_read`)

## Baseline to beat (measured 2026-12-19, sentinel, localhost)

| Request | Cold |
|---|---:|
| `/api/sensors/sites` | 19.7 s |
| `/api/sensors/warnings` | 7.1 s |
| `/api/status` | 1.0 s |
| series store build of `arso_meteo` | 190 s, 15 GB, about hourly |

Measure again before starting; write before and after into the pull request.

## Steps, in order of value

### 1. `write_series_meta`: write only when something changed, atomically

In `ingest/common.py`:
- Build the merged dict as now. Serialise to a string. **If the string equals the file's current content, return without writing** (this alone stops the sensor index from going cold at every poll).
- Otherwise write to `series.jsonl.<pid>.part` and replace with the retry-on-`PermissionError` pattern from `jobs/common.write_json`.
- Serialise with `allow_nan=False` after replacing NaN floats by `None`; add a test with a NaN `lat`.
- Guard concurrent writers with a lock file per source (`series.jsonl.lock`, create with `O_EXCL`, stale after 60 s). Two processes writing the same source's metadata exists today (`sos112` archive and live).
- Tests: unchanged content leaves mtime untouched; a reader never sees a partial file (write in a thread, read in a loop); two concurrent merges lose no record.

### 2. Sensor index: build off the request path

In `dashboard/sensors.py`:
- `refresh` rebuilds in a background thread and swaps the finished index in; requests are served from the previous index meanwhile ("stale while rebuilding", as `catalogue._all_series` already does). Only the very first build blocks.
- Replace the quadratic site merge (`for v in series.values(): if v["site"] == s["id"]` inside a loop over sites) by one pass that groups series by site id in a dict.
- Do not drop the warnings cache when the index object changes; key it by time only.
- `_signature()` globs every request: cache the signature for 30 s.

### 3. Series store: stop rewriting big sources

In `dashboard/series_store.py`:
- `needs_build`: for a source whose store exists, rebuild only when the changed **bytes** exceed 20 % of the source or the build is older than 24 h (now: 10 files, or any change after 6 h). New files are read as delta anyway.
- Fix the failed build: cast timestamps with an explicit floor to microseconds (plan 00 §4). Find the source in `data\logs\series_store.log`.
- `Store.read`: cache open `ParquetFile` objects per part (an LRU of 32), and select row groups by the time statistics in the footer when `start` is given (`metadata.row_group(i).column(ts).statistics`), instead of reading every row group of the series.
- Do not try to make the build incremental. Plan 06 deletes this module.

### 4. Inventory scan: footers, not columns

In `dashboard/collect.py` `_read`: take rows from `pq.ParquetFile(f).metadata.num_rows` and min/max timestamp from row-group statistics; read the `series_id` column only (needed for the id set). Skip the `rglob("*")` size walk for sources with no changed top-level file since the last scan.

### 5. HTTP basics

In `dashboard/server.py`:
- `protocol_version = "HTTP/1.1"` on the handler. Every response already sends `Content-Length`; check the 301 and CSV branches do too. Set a socket timeout (`Handler.timeout = 30`).
- Static files: `Cache-Control: public, max-age=300` with an `ETag` from (size, mtime) and `304` handling; gzip `.js`, `.css`, `.html`, `.json` once and keep the compressed bytes in a dict keyed by (path, mtime).
- JSON that is the same for everybody (`sites`, `warnings`, `heatmaps/grid`, `catalogue/sources`): keep the serialised **and gzipped** bytes with the cached object, and send `Cache-Control: public, max-age=30`.
- Parse integers from the query string with a helper that returns 400 on bad input; stop echoing `str(e)` in 500 responses (log it, return `{"error": "internal error", "id": <short id>}`).

### 6. Close the open doors

- `/api/status`, `/api/jobs/log`, `/api/rescan`, `/api/progress`, `/api/history` and the `/jobs/` page: serve only to requests from the institute's network **or** with a shared token (`SOCA_FM_OPS_TOKEN` in the secrets file, sent as a cookie set by `/ops-login?token=…`). Ask the owner which address ranges count as inside; do not guess them and do not write them into the public repository (read them from the secrets file as `SOCA_FM_OPS_NETS`).
- `/api/alerts` (collection problems shown in the banner on every page) stays public but returns only the count and the worst level to outsiders.
- `/api/rescan` becomes POST.
- Redirect port 80 to 443 except for `/.well-known/acme-challenge/`. Add `Strict-Transport-Security`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: same-origin`.
- Add `integrity` and `crossorigin` attributes to the Leaflet and uPlot tags (or vendor both files into `static/vendor/`, which also makes the site work without the CDN; preferred).
- Tiles: cap the disk cache (delete least recently used above 5 GB) and refuse zoom levels and extents outside Slovenia's bounding box.
- CSV export: cap at 200,000 rows.

### 7. `/api/status` under a second

`State.lock` is held while PowerShell runs. Compute `live_status()` in a background thread every 30 s and serve the last result; never run a subprocess while holding a lock a request waits on.

## Status of the steps (2026-12-20)

🟢 done · 🟠 partly done or being worked on · ⚪ open. Details in `docs/CHANGELOG.md`.

| Step | State | Note |
|---|---|---|
| 1 `write_series_meta` | 🟢 | Written only when changed, through a temporary file, under a lock; NaN as null. In effect on atena; on sentinel after its pollers restart |
| 2 Sensor index off the request path | 🟢 | Built in the background, kept warm, rebuilt every five minutes at most; merges are linear. A rebuild still slows requests for about ten seconds |
| 3 Series store | 🟢 | Rebuilt when a fifth of a source changed or daily; nanosecond times no longer fail the build; reads skip row groups outside the period |
| 4 Inventory scan | 🟢 | Rows and time span from Parquet footers |
| 5 HTTP basics | 🟢 | HTTP/1.1, compression, "not modified", Leaflet and uPlot served locally, no error text in answers |
| 6 Close the open doors | 🟢 | In effect since 2026-12-20 06:36: redirect to HTTPS, security headers, rescan by POST, `/ops-login`, CSV limit; outsiders no longer get log lines, process numbers and error texts (until then `/api/status` and `/api/progress` gave them out). Different from the step: `/api/status`, `/api/progress` and `/api/history` are not refused but reduced, because the public first page reads them, and `/api/jobs` still says whether the scheduler is alive, for atena. The owner's VPN range was added on sentinel on 2026-12-20. Logins with roles come with plan 17 |
| 7 `/api/status` under a second | 🟢 | 0.06 to 0.1 s normally; one 3 s answer seen during an index rebuild |

Fixed 2026-12-20 (in effect after the next restart of the `dashboard` job): connections dropped by visitors, mostly internet scanners during the TLS handshake, no longer leave tracebacks in the site's log.

## Acceptance checks

- [x] `/api/sensors/sites` and `/warnings` answer in under 2 s at any time during an hour of normal polling (script: request both every 20 s for an hour, report the maximum). *(2026-12-20, 04:55 to 05:55, both requested every 20 s from outside over the public address, 175 requests each: site list median 0.30 s, 95 % under 1.01 s, slowest 1.45 s; warnings median 0.15 s, 95 % under 0.43 s, slowest 0.84 s. None over 2 s, none failed. The hour included two deployments' supervisor reloads and the restart of three pollers.)*
- [x] `series.jsonl` mtimes of `nap` and `arso_live` do not change across three polls with unchanged metadata. *(2026-12-20, after sentinel's pollers were restarted onto the new writer: `arso_live` and `traffic` files untouched across their polls. `nap`'s file does change at most polls, and rightly: compared before and after the 05:36 poll, 45 series were added, nothing else changed. They are road segments of the floating-car feed (collected since 2026-12-18, 99,991 series so far) that report for the first time; about 630 to 940 segments report per poll, never the same set. The index is therefore still rebuilt about every 15 minutes, in the background. Left as it is: in the registry of plan 05 a new series is one inserted row.)*
- [x] `series_store.log` over 18 h shows no rebuild of `arso_meteo` unless more than 20 % changed or the build is a day old; no traceback. *(2026-12-20, 18 hours from the deployment of 2026-12-19 21:47 to 15:47: no build of `arso_meteo` (the last one was at 20:43, before the deployment; until then about hourly), no failed build (122 before the deployment), 89 good builds, 72 of them of the small `plants_live`. `nap`, the source that had failed, was built twice. The check asked for 24 hours; the owner shortened it to 18 on 2026-12-20. It also left out the daily rebuild that step 3 allows. That one is due after 20:43 and was not seen yet.)*
- [x] From an outside network (ask the owner to try from a phone): `/api/status` and `/api/jobs/log` return 403; the sensor page works. *(2026-12-20 06:38, after the deployment, asked from atena, which is not on the list: `/api/jobs/log` and POST `/api/rescan` answer 403, the sensor page works. Not as written: `/api/status` answers 200, because the public first page reads it, but without log lines, process numbers, error texts, credentials and paths. Not tried from a phone.)*
- [x] Browser network panel: second page view loads static assets from cache; responses are HTTP/1.1 with keep-alive. *(2026-12-20, in Chrome on the live sensor page: on the second view Leaflet and uPlot come from the cache without a request, our own files are only confirmed as "not modified" (headers, no body), over kept HTTP/1.1 connections.)*
- [x] `pytest -q` green, including the new tests for `write_series_meta`. *(2026-12-20, on `main`: 216 passed, 14 skipped.)*

## Pitfalls

- HTTP/1.1 keep-alive with `ThreadingHTTPServer` holds a thread per idle connection. The socket timeout is what bounds it; do not skip it.
- The TLS socket is wrapped with `do_handshake_on_connect=False`; test HTTPS, not only port 80.
- Step 6 changes what the owner sees from home. Tell them before deploying and give them the token route.
- Restart only the dashboard (`jobs restart dashboard`). Step 1 touches `ingest/common.py`, which the pollers have loaded: they pick it up at their next restart; do not restart them just for this (periodic services get it at their next run).

## Out of scope

Anything that needs the database. Rewriting pages. Heatmap speed beyond what the response cache gives.
