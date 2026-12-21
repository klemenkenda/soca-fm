# 08 API: one documented, versioned HTTP interface

**Phase 1.** Depends on 04–07 for data and on **part 1 of plan 17** (the library `soca_fm/auth/` with `Access`, sessions, tokens and the Google and GitHub logins), which is merged before this plan starts. Part 2 of plan 17 comes after this plan.

**Suggested model:** Sonnet for the endpoints, models and tests (regular, well-specified work). Opus for step D (moving the old pages onto the API without breaking them) and for the caching layer. Authentication is specified in plan 17 and should be implemented or at least reviewed by Opus.

**State, 2026-12-20: done.** `/api/v1` serves the registry and the values (`health`, `ready`, `sources`, `quantities`, `entities`, `series`, `series/data`, `data/query`, `latest`), with `/auth/*` (plan 17), `/events` (plan 10) and `/ops/*`, documented in `docs/openapi.json` and `docs/API.md`, with a fuzz test and `scripts/api_latency.py`. It runs on sentinel as the job `api` on `127.0.0.1:8001`; the web server of the job `dashboard` passes `/api/v1` on to it (D-040, D-050). All five acceptance checks hold, with their numbers below. What this plan once held and does not do, each with the plan that does (D-046, D-052, D-053): the move of the old pages (dropped; they are removed and plan 15's application replaces them), Caddy in front (plan 18), the budget for `alerts` and the CAP feed and the SensorThings facade (plan 11), and the endpoints of plans 11 to 15, which come with those plans. Where the code differs from the steps below is said in `docs/DECISIONS.md` D-034, D-035, D-037, D-041, D-046, D-052 and D-053.

## Goal

Everything a page, a dashboard, a model or another institution's system needs is served by `/api/v1/…` from the store, with an OpenAPI document, stable identifiers, access control and predictable speed. The old `dashboard/server.py` shrinks to nothing. *Since D-046 it is not emptied page by page: it goes at once, when plan 15's application replaces the old site.*

## Read first

- `src/soca_fm/dashboard/server.py` (the endpoints to replace), `sensors.py` (`site_list`, `site`, `readings`, `warnings`), `catalogue.py`, `heatmaps.py`, `jobs.py`
- The JS callers: `static/sensors/sensors.js`, `catalogue/catalogue.js`, `app.js`, `jobs/app.js` (which fields they read)
- Plan 04 schema; plan 07 `read_series`

## Stack

- **FastAPI** + **uvicorn** (two worker processes on sentinel; *one since D-041, Windows*), Pydantic v2 models, `orjson` responses. Extra `api = ["fastapi>=0.115", "uvicorn>=0.30", "orjson", "python-multipart"]`. *Since D-037 without `orjson`: it has open memory-safety advisories with no fixed release; the standard `json` writes the answers.*
- Database access only through `soca_fm.store` functions, called from `def` (sync) endpoints: FastAPI runs them in its thread pool, and psycopg's pool handles the rest. Do not mix async database code in.
- **Caddy** in front: TLS with automatic certificates, HTTP/2, gzip/zstd, static files, `Cache-Control` honoured. On sentinel Caddy is a single Windows binary run as a scheduler service (`kind="loop"`); the API listens on `127.0.0.1:8001`. This replaces `tls.py`, `acme_cert.py` and the dual-port server.

## Conventions

- Base path `/api/v1`. Breaking changes mean `/api/v2`; additions do not.
- Identifiers: `series` by numeric id or by key (`/series/by-key?key=…`), entities by numeric id. Old string site ids are not carried over.
- Time: ISO 8601 UTC with `Z` in and out. Ranges are `start` inclusive, `end` exclusive.
- Lists: `limit` (default 100, max 1000) and `cursor`; response `{"items": […], "next": "…"}`.
- Errors: RFC 9457 problem JSON `{"type","title","status","detail","instance"}`; never a stack trace or an exception text.
- Language: `Accept-Language` or `?lang=sl|en` selects `name_sl` / `name_en` where both exist.
- Every response carries `attribution` for the sources involved (licence terms require it).
- Access: every query filters by the caller's allowed access classes **in SQL** (a function `allowed_classes(user)` passed as a parameter), never after fetching.

## Endpoints, first version

| Method and path | Returns | Notes |
|---|---|---|
| `GET /health`, `/ready` | liveness; database and loader lag | unauthenticated; `/ready` used by the scheduler's web check |
| `GET /sources`, `/sources/{name}` | registry sources with licence, attribution, counts, first/last | |
| `GET /quantities` | vocabulary | |
| `GET /entities` | filter by `type`, `bbox`, `q` (name search, trigram), `within` (entity id), `has_quantity` | GeoJSON with `?format=geojson` |
| `GET /entities/{id}` | entity, xrefs, relations, its series with latest values | replaces `/api/sensors/site` |
| `GET /entities/{id}/related?type=upstream_of&depth=3` | graph neighbourhood | recursive CTE with a depth cap |
| `GET /series` | filter by `source`, `quantity`, `entity`, `kind`, `official`, `q` | replaces catalogue browse |
| `GET /series/{id}` | metadata, latest, thresholds that apply | |
| `GET /series/{id}/data?start&end&max_points=2000&resolution=auto` | arrays `ts`, `value` (and `min`, `max` when aggregated), flags masked | uses `read_series`; `format=csv` streams; row cap 1 M |
| `POST /data/query` | several series in one call `{series:[…], start, end, resolution}` | for dashboards with many lines |
| `GET /latest?quantity=&bbox=&type=` | one row per entity: latest value, time, age, alert level | the map's main call; from `series_latest` join |
| `GET /events?type&start&end&bbox&min_severity` | events; GeoJSON option | plan 10 |
| `GET /alerts?state=open&class&level&bbox`, `GET /alerts/{id}`, `POST /alerts/{id}/ack` | alerts | plan 11; ack needs role operator |
| `GET /forecasts?series=&issue=latest`, `GET /forecast-runs` | quantile arrays per valid time | plan 13 |
| `GET/POST /scenarios`, `POST /scenarios/{id}/runs`, `GET /scenario-runs/{id}`, `…/results` | scenarios | plan 14 |
| `GET /layers`, `GET /layers/{id}/grid?period=` | heatmap layers | port of `heatmaps.py`; the event heatmaps keep reading the raw files (D-038) |
| `GET /tiles/{layer}/{z}/{x}/{y}.mvt` | vector tiles of entities and events | `ST_AsMVT`; plan 12, 15 |
| `GET /dashboards`, `GET/PUT /dashboards/{slug}` | dashboard definitions | plan 15 |
| `GET /ops/jobs`, `/ops/jobs/{name}/log`, `/ops/ingest` | scheduler state, log tail, loader lag and recent files | role operator; replaces `/api/status`, `/api/jobs*` |
| `GET /auth/providers`, `GET /auth/login`, `GET /auth/login/{provider}`, `GET /auth/callback/{provider}`, `GET /auth/invite/{token}`, `POST /auth/link/{provider}`, `POST /auth/logout`, `GET /auth/me`, `GET/POST /auth/tokens`, `DELETE /auth/tokens/{id}`, `GET/POST /auth/users`, `PATCH /auth/users/{id}`, `POST /auth/users/{id}/invite`, `GET/PUT/DELETE /auth/grants` | login with Google or GitHub by invitation, sessions, API tokens, accounts (role admin) | thin handlers over `soca_fm/auth/`; plan 17 B |

## Steps

### A. Skeleton

*Done (D-034, D-041).*

1. `src/soca_fm/api/`: `app.py` (factory `create_app(settings)`), `deps.py` (database connection, current user, language), `errors.py`, `models/` (Pydantic), `routers/` one file per group above, `cache.py`.
2. `python -m soca_fm.api --port 8001` starts uvicorn. Service entry: `Service("api", "soca_fm.api --port 8001", 1440, kind="loop", group="system")`.
3. Request log: one structured line per request (method, path template, status, ms, user id, bytes); slow requests (> 1 s) at warning.
4. Limits: per-IP token bucket in memory (anonymous 60 requests/min, authenticated 600), request timeout 30 s through `statement_timeout` set per connection for API roles.

### B. Read endpoints

*Done for the endpoints named in the state above; those of plans 10 to 15 come with their plans.*

5. Implement in this order, each with tests against the database fixture loaded with a small fixture dataset (`tests/fixtures/twin_small.sql`: 3 sources, 10 entities, 30 series, 2 days of data): `health`, `sources`, `quantities`, `entities`, `series`, `series/data`, `latest`, `data/query`.
6. `latest` must be one query:
   ```sql
   SELECT e.entity_id, e.name, ST_X(e.geom) lon, ST_Y(e.geom) lat, s.series_id, l.ts, l.value, s.unit
   FROM series s JOIN series_latest l USING (series_id) JOIN entity e USING (entity_id)
   WHERE s.quantity_id = %(q)s AND s.access_class = ANY(%(classes)s) AND e.geom && ST_MakeEnvelope(…)
   ```
   Budget: under 50 ms for the whole country.
7. `series/data`: choose resolution with the helper of plan 07; return column arrays, not row objects (`{"ts":[…],"value":[…]}`), which is 3–5 times smaller and faster to serialise.

### C. Caching

*Done.*

8. `cache.py`: an in-process TTL cache keyed by (path, normalised query, access classes) storing the **serialised, compressed** body and an `ETag`. TTL per route: `latest` 15 s, `alerts` 10 s, `entities` and `series` lists 5 min, `series/data` 30 s when `end` is open and 1 h when `end` is in the past. Send `Cache-Control: public, max-age=<ttl>` for public data and `private` for anything access-controlled, so Caddy and browsers share the work.
9. Invalidate on data arrival where it matters: one listener thread per process does `LISTEN obs_loaded` and drops `latest` and open-ended `series/data` entries of that source.

### D. One origin for the API and the pages

*Reduced by D-046 (2026-12-20). This step once moved the four old pages onto the API one call at a time behind a `useV1` switch (steps 11 to 13). The owner decided to retire the old site instead: warnings, the file catalogue, the heat maps and the public jobs view would each have needed an endpoint built only for a page that is going away. The pages of plan 15 read `/api/v1` from the start. Steps 11 to 13 are removed; their numbers are not reused.*

10. ~~Caddy routes `/api/v1/*` to the API and everything else to the pages, so both live under one origin.~~ *Moved to plan 18 (its step 5, the Caddyfile, and step 26, the edge), where the machine it stands on is decided (D-053). Until then the process of the job `dashboard` holds ports 443 and 80 on sentinel, serves the application and passes `/api/v1` on to the API (D-040, D-050); one origin already holds for the API and the pages.*

The age of the supervisor's last sign of life, which atena's watchdog read from the old `/api/jobs`, is in `/ready` as `supervisor_age_s`, without logging in and also when the database is down; the watchdog asks there first and the old address only if it must (D-053). The old address can so go without blinding the watchdog.

### E. Documentation and clients

*Done: `docs/openapi.json`, `docs/API.md`.*

14. OpenAPI at `/api/v1/openapi.json`, human docs at `/api/v1/docs`. Every endpoint has a summary, a description, examples and declared error responses. Add a CI check that the committed `docs/openapi.json` equals the generated one (so API changes show up in review).
15. A short `docs/API.md`: authentication, paging, time conventions, attribution, three worked examples with `curl` and with pandas.

### F. Interchange

*Moved to plan 11 part E, "Presentation and exchange" (D-053): the CAP 1.2 feed was already its step 19, and the read-only OGC SensorThings facade (once step 16 here) is listed beside it. Both come after phase 2 and neither was ever a condition of this plan. The SensorThings facade was dropped by the owner on 2026-12-21 (D-074).*

## Acceptance checks

- [x] Latency on sentinel from localhost, warm and cold alike: `latest` (whole country, one quantity) < 100 ms; `entities/{id}` < 100 ms; `series/{id}/data` for 7 days < 100 ms and for 30 years (auto resolution) < 500 ms. *Measured with `scripts/api_latency.py` on sentinel, 2026-12-20 about 20:47: 302.9 M rows compressed, aggregates filled, one worker, as nobody, 3 runs each (cold median / cold max / warm median, ms): `latest` of `water_level` at 629 entities, the most widespread quantity with current values, 21.0 / 44.2 / 3.4; one entity 12.5 / 12.7 / 3.3; 7 days 15.9 / 16.5 / 3.5; 30 years 100.9 / 101.5 / 3.6. An earlier run at 20:14 with `air_temperature` at 144 entities, inside a stall of the loader, also held (26.8, 24.3, 45.6, 124.0 cold median). The budget `alerts?state=open` < 50 ms was part of this check; the endpoint is built by plan 11 and the budget is now a check there (D-052). A day of measuring belongs to plan 20.*
- [x] No endpoint's latency depends on whether a file was just written (run the latency script during a NAP poll). *On sentinel, 2026-12-20 20:55:30 to 21:01:30: one cold request of each of the four questions every 5 s, 288 in all, while the loader loaded 12 batches (six of `nap` at 20:57:42 to 20:58:03, also `traffic`, `arso_live`, `entsoe` with 135,920 rows, `sos112`, `plants_live`). Median in ms of the requests made from 12 s before a batch was logged to 3 s after, against the rest: `latest` 51.0 against 42.7, one entity 17.5 against 17.1, 7 days 20.9 against 21.4, 30 years 65.3 against 70.5; around the `nap` batches alone 35.2, 16.9, 18.1, 63.3. The slowest single request was 386 ms (30 years, budget 500), the slowest `latest` 72 ms. Six minutes, not a day: the long version is a candidate of plan 20.*
- [x] A request with a role that may not see `internal` data gets no `sunseed` series in any list, and 404 (not 403) for its ids. *On sentinel as nobody, 2026-12-20: the 17 sources listed hold neither `sunseed` nor `atena`, and both are 404 by name; the whole list of series (37,601 in 38 pages) holds none of the 1,250 internal ones; for 12 of them `series/{id}`, its `data` and `by-key` are 404, with the same answer as for an id that does not exist; `data/query` with `sunseed` ids is 404; entities that have only `sunseed` series are 404. A logged-in account without a grant is covered by the tests on the small twin (`tests/test_api.py`, `tests/test_access_rules.py`), not on sentinel: no such account exists there yet. `sunseed` has no values loaded, so this is the registry's side.*
- [x] `schemathesis` or an equivalent fuzz run against the OpenAPI document finds no 500. *`tests/test_api_fuzz.py`, in CI with 20 requests per endpoint; by hand with 200, as nobody and as an admin, on the small twin. It found one: a NUL character in a text argument, now 422. The login endpoints are left out of it.*
- [x] `docs/openapi.json` check runs in CI (`tests/test_api.py`, in both jobs).

## Pitfalls

- uvicorn on Windows has no `uvloop` and `--workers` uses spawn: keep import time low and do not create the connection pool at import.
- Do not return 100k GeoJSON features (NAP road segments): `entities` caps at 5,000 and tells the client to use tiles.
- The in-process cache is per worker; that is fine. Do not add Redis.
- Trigram search needs `pg_trgm` and the indexes from plan 04; `ILIKE '%x%'` without them scans 170k rows per keystroke.
- Never expose `series.meta.raw` for restricted sources without filtering: it can contain owner names (smart meters).

## Out of scope

Write endpoints for observations (data enters through connectors only). GraphQL. WebSockets (the app polls with caching; server-sent events for alerts can be added in plan 15 if needed).
