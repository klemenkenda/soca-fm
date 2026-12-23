# The API

One HTTP interface for pages, dashboards, models and other institutions' systems: `/api/v1`.
The full reference is generated: `/api/v1/docs` (to read) and `/api/v1/openapi.json` (for tools); a copy of the
latter is committed as `docs/openapi.json`, so a change of the interface shows in review.

`$API` below stands for the address of the installation followed by `/api/v1`.

## Conventions

| | |
|---|---|
| Versions | Additions do not change the path. A change that breaks callers becomes `/api/v2`. |
| Identifiers | Series and entities have numeric ids. A series also has a stable text `key` (`/series/by-key?key=…`). |
| Time | ISO 8601 in UTC with `Z`, in and out. A time without a zone is read as UTC. A range has `start` inclusive and `end` exclusive. |
| Lists | `limit` (default 100, at most 1000) and `cursor`. The answer is `{"items": […], "next": "…"}`; pass `next` as `cursor` to get the following page; `null` means the end. |
| Language | `?lang=sl` or `?lang=en`, else `Accept-Language`, else English. A name that exists in one language only comes in that one. |
| Errors | Problem JSON (RFC 9457): `{"type", "title", "status", "detail", "instance"}`, `Content-Type: application/problem+json`. |
| Attribution | Answers carry `attribution`: the sources they were made from, with licence. Show it wherever the data is shown. |
| Caching | Answers carry `ETag` and `Cache-Control`. Send `If-None-Match` to get `304` when nothing changed; it counts as a request. Without a login an answer may be kept for its `max-age`; with a session or a token it may not be used again without asking. |
| Limits | 60 requests a minute without logging in, 600 with; map tiles are counted apart, five times as many. Beyond that `429` with `Retry-After`. |

## Who may see what

Without logging in a caller sees public data. A script shows an API token (`Authorization: Bearer <token>`) and
sees what its owner has been granted. Something the caller may not see answers exactly like something that does not exist: `404`. Lists
simply leave it out.

## Logging in and tokens

People log in with GitHub, Google or a password, by invitation only; nobody registers themselves. The pages are the portal's (`/login`, `/login/code`, `/account`, `/people`).

| | |
|---|---|
| `GET /auth/providers` | which of `google`, `github` are switched on |
| `GET /auth/invite/{token}` | the one-time link an invited person opens; it leads to the login page |
| `GET`, `POST /auth/invitation` | whose account the opened link is for; accept it by choosing a password |
| `POST /auth/password/login` | log in with `login` and `password`; needs the header `X-Requested-With: soca` |
| `POST /auth/password`, `GET /auth/account` | change one's own password; one's own account |
| `GET /auth/login`, `GET /auth/login/{provider}` | leads to the login page; the start of a login at the provider |
| `GET /auth/callback/{provider}` | where the provider sends the browser back; sets the session cookie |
| `GET`, `POST`, `DELETE /auth/second-factor` | whether an `operator` or `admin` owes the code of an authenticator app (with the key while none is set up); give the code; turn one's own off |
| `POST /auth/logout`, `GET /auth/me` | end the session; who the caller is (also for nobody: `anonymous`) |
| `POST /auth/link/{provider}` | a logged-in person adds the other provider |
| `GET`, `POST /auth/tokens`, `DELETE /auth/tokens/{id}` | the caller's API tokens; the token itself is shown once, when made |
| `GET`, `POST /auth/users`, `PATCH /auth/users/{id}`, `POST /auth/users/{id}/invite` | accounts and invitations: an admin who is logged in |
| `GET`, `POST /auth/groups`, `PUT`, `DELETE /auth/groups/{id}`, `PUT`, `DELETE /auth/groups/{id}/members/{user_id}` | groups of people that are granted sources together: an admin who is logged in |
| `GET`, `PUT`, `DELETE /auth/grants` | who may see which source that is not public: an admin who is logged in |
| `DELETE /auth/users/{id}/second-factor` | forget a person's second factor (a lost phone): an admin who is logged in |
| `GET /auth/audit` | who did what, newest first; `action=login.` for all that begin so, `before` for older rows, `format=csv`: an admin who is logged in |

- The session is a cookie (`__Host-sid`: `Secure`, `HttpOnly`, `SameSite=Lax`). It ends after 12 hours without a request and after 7 days in any case.
- A request that changes something and rides on the cookie must carry the header `X-Requested-With: soca`, or it is refused with 403. Requests with a token do not need it.
- A token has scopes (`read`, `read:restricted`, `write:scenarios`, `ops`) and never gives more than its owner may do. Without `read:restricted` it sees public data only. A token cannot make or revoke tokens, change accounts, save dashboards or acknowledge alerts: the only thing it can write are scenarios, with `write:scenarios`.
- A refused login always looks the same, whatever the cause.
- An `operator` or `admin` who has a second factor (or must have one, `SOCA_FM_REQUIRE_SECOND_FACTOR`) is an `analyst` until it is given in the session: `/auth/me` then has `pending_role`, and the login sends the browser to `/login/code` first.

## Endpoints

| | |
|---|---|
| `GET /health`, `GET /ready` | The process answers; the database answers and how far behind the loader is. |
| `GET /status` | The parts of the system, the forecasts, the live feeds and the sources, each `ok`, `warning`, `critical`, `off` or `unknown`. Errors in the scheduler's own words only with scope `ops`. Needs a login. |
| `GET /forecasts` | The groups that are forecast on a schedule: newest run, model, skill by lead time in the back-tests. |
| `GET /forecasts/{group}/series` | Per series of a group: measured now, forecast in 6 and in 24 hours, the highest value ahead. |
| `GET /alerts/areas` | The open hazard alerts grouped by quantity and region (`by=municipality` for municipalities): the highest level, the number of places, the alerts. |
| `GET /forecasts/warnings` | Thresholds that the forecasts expect to be passed: when, how high, how probable. Not among `/alerts`: they have not happened. |
| `GET /forecasts/{group}/curves` | A week back and a week ahead of every series of a group, in means of 3 hours, for small charts. |
| `GET /sources`, `GET /sources/{name}` | Where the data comes from: licence, attribution, number and time span of series. |
| `GET /quantities` | What is measured: code, name, canonical unit, plausible range. |
| `GET /entities` | Stations, rivers, municipalities, …: by `type`, `bbox`, `q` (name), `within` (an entity id), `has_quantity`. `format=geojson` for a FeatureCollection (up to 5000 features). |
| `GET /entities/types` | Every type of entity, with how many the caller sees and how many have a place; the credits of their registers. |
| `GET /entities/{id}` | One entity: geometry, providers' identifiers, relations, its series with their latest values. |
| `GET /entities/{id}/related` | The entities reached along relations: `type`, `depth` (1 to 5), `direction`. |
| `GET /entities/{id}/water` | The area now of a lake that comes and goes (Lake Cerknica; `attrs.water_today`): level, area and range in m2, or `why_not`. Calculated by us, not measured. |
| `GET /series` | Series by `source`, `quantity`, `entity`, `kind`, `official`, `q` (key). |
| `GET /series/{id}`, `GET /series/by-key` | One series with its latest value. |
| `GET /series/latest` | Several series (`id`, repeated, up to 100) with their latest values; what the caller may not see is left out. |
| `GET /series/{id}/data` | Its values: `start`, `end`, `resolution` (`auto`, `raw`, `1h`, `1d`), `max_points`, `format=csv`. |
| `GET /series/{id}/chart` | What a chart of it shows, in one answer: the series, its values over the last `days` before its last value (`max_points`), its thresholds and its newest forecast (up to 31 days); for a measured temperature or wind without one ECMWF's at the nearest grid point, `weather_km` away. |
| `POST /data/query` | The values of up to 50 series over one range. |
| `GET /latest` | The newest value of a `quantity` at every entity, with `bbox` and `type`: what a map draws. |
| `GET /ops/jobs`, `GET /ops/jobs/{name}/log`, `GET /ops/ingest` | For operators (scope `ops`): the scheduler's record, the end of a job's log, what the loader did lately. Never cached. |
| `GET /ops/flow` | For operators (scope `ops`): the data flow in records (a value of a series, or an event) as the nodes and links of a diagram: field of the source, how far its download is, where the record is kept, what kind it is, who may see it; with a line per source and the size of the hourly and daily aggregates. Every link names the `domain` of its source; `step:waiting` is a guess of the records the downloads still plan. |

| `GET /events` | What happened, newest first: by `type` (a type stands for the types below it), `start`, `end` (of the event's beginning), `bbox`, `source`, `entity`, `min_severity`, `open` (road events still listed). `format=geojson` for a FeatureCollection (up to 5000 features). |
| `GET /events/{id}` | One event with its geometry. |
| `GET /dashboards`, `GET /dashboards/{slug}` | The dashboards the caller may see; one with its document: `layout`, `filters`, `widgets`, `about_sl`, `about_en`, `draft` (D-078, D-090). |
| `GET /indicators`, `GET /indicators/{code}` | The indicators with their definitions; one with its value and the places behind it, as the caller may see them. 403 for one of operation without the scope `ops`, 404 for one that is a series or a widget's own count (D-110). |
| `PUT /dashboards/{slug}`, `GET /dashboards/{slug}/versions` | An analyst who is logged in saves one (`version`: the one that was edited, 0 for a new one; 409 when another was saved since; 422 when one of class `public` names a series that is not) and sees its last 20 versions. |
| `GET /map/roads` | Motorways and main roads as lines, for a map of the whole country without tiles (D-090). |
| `GET /map/grid` | The transmission lines with their voltage, the large substations and the large power plants with their power, for the view of the electricity grid (D-172). |
| `GET /demo/days`, `GET /demo/days/{day}` | A busy day of the past for the demonstration on the situation board: the events that the board draws, the gauges above a high-water level by the mean of the day, and what our model would have warned of. Empty for whoever may not see interventions (D-165). |
| `GET /exposure`, `GET /exposure/buildings` | What lies in a hazard area by municipality or by kind, with the time it was counted (`refreshed_at`) and the files behind it (`origins`: publisher, date, licence); the single buildings of one municipality, for admins only (D-080, D-090). |
| `GET /events/density` | Events of a `type` per cell of about 2 km for a `period` of `month`, `year`, `years3` or `all`, with `min_severity`. The period ends with the newest event where a source publishes months later. |
| `GET /map/fields`, `GET /map/fields/{id}` | The quantities the map can draw over the whole country, and one of them as a packed grid: air temperature and PM10 from the stations the caller may see, climate averages from SLOCLIM (D-081). |
| `GET /forecasts/models/{model}` | A forecasting model: for each group it forecasts, what it is given and how often it runs, its accuracy in the back-tests beside the other models and by quantity, its newest runs (D-100) |
| `GET /map/traffic` | Traffic now: each direction of a road counter with its speed against the usual one, and the jams reported and still open (D-099). Both sources are restricted: empty for who may not see them |
| `GET /scenario-types` | What-if computations: each type with the schema of its assumptions and its indicators (D-098). Everything about scenarios needs a login, and the right to see internal data. |
| `GET /scenario-breaks` | State roads on which one break does the most (`reading`: summer or winter; `facility`: hospital or fire_station), for people with internal data (D-196). |
| `GET /scenario-roads` | Roads, bridges and tunnels by a part of their name (`q`), to be closed in a scenario of the type `road_closure` (D-187). |
| `GET /scenarios`, `POST /scenarios`, `GET /scenarios/{id}` | Saved assumptions, the newest first; saving one needs the scope `write:scenarios`. A saved scenario is not changed. |
| `POST /scenarios/{id}/runs`, `GET /scenario-runs/{id}` | Ask for a run (409 while one is under way), then ask for it until `status` is `done` or `failed`. A done run has a `summary`: assumptions, method, totals and `limits`, which are shown wherever a number is. |
| `GET /scenario-runs/{id}/results` | The rows, per municipality or settlement and per facility: `indicator`, `format=csv` or `geojson`, both with the assumptions and limits. |
| `GET /scenario-runs/compare` | The totals of two runs `a` and `b` of one type, and their differences. |
| `GET /events/types` | The types of events, and what severity 0 to 4 means for each. |

An event carries the access class of its source: 112 interventions, NAP road events, ARSO's own earthquake list and
ENTSO-E outages need a grant; police accidents, EMSC earthquakes and lightning are public.

Alerts, forecasts, layers, tiles, dashboards and the operators' endpoints are added by the
plans that build them (11 to 15).

## Values come as columns

`/series/{id}/data` answers arrays of equal length, not one object per value:

```json
{"series_id": 412, "unit": "m3/s", "resolution": "1h",
 "start": "2026-01-01T00:00:00Z", "end": "2026-01-08T00:00:00Z",
 "ts": ["2026-01-01T00:00:00Z", "2026-01-01T01:00:00Z"],
 "value": [12.4, 12.9], "min": [12.1, 12.6], "max": [12.8, 13.3],
 "attribution": [{"source": "arso_live", "title": "…", "attribution": "…", "licence": "…", "licence_url": null}]}
```

- `resolution=auto` (the default) picks the finest of raw, hourly and daily that keeps the series under
  `max_points` (default 2000). The answer says which was used.
- With `1h` or `1d`, `ts` is the start of each bucket (UTC), `value` its mean, and `min` and `max` are added.
- A value the provider flagged as invalid is `null` in raw data and is left out of the buckets.
- Without `start` the range is the seven days before `end`; without `end` it ends now.
- One answer carries at most a million values; ask for a shorter range or a coarser resolution.

## Three examples

The newest air temperatures in a box, for a map:

```sh
curl "$API/latest?quantity=air_temperature&bbox=13.3,45.4,16.6,46.9"
```

```python
import pandas as pd, requests
latest = pd.DataFrame(requests.get(f"{API}/latest", params={"quantity": "air_temperature"}).json()["items"])
```

Find a station and read a month of one of its series:

```sh
curl "$API/entities?type=station&q=Ljubljana"
curl "$API/entities/1234"                                   # its series, each with series_id
curl "$API/series/412/data?start=2026-11-01T00:00:00Z&end=2026-12-01T00:00:00Z"
```

```python
d = requests.get(f"{API}/series/412/data",
                 params={"start": "2026-11-01T00:00:00Z", "end": "2026-12-01T00:00:00Z"}).json()
s = pd.Series(d["value"], index=pd.to_datetime(d["ts"]), name=d["unit"])
```

Several series at once, or everything as CSV:

```sh
curl -X POST "$API/data/query" -H "Content-Type: application/json" \
     -d '{"series": [412, 413], "start": "2026-12-01T00:00:00Z", "resolution": "1h"}'
curl -o series-412.csv "$API/series/412/data?start=2020-01-01T00:00:00Z&resolution=1d&format=csv"
```

```python
all_series = []
params = {"source": "arso_live", "limit": 1000}
while True:                                                 # every page of a list
    page = requests.get(f"{API}/series", params=params).json()
    all_series += page["items"]
    if not page["next"]:
        break
    params["cursor"] = page["next"]
```

## For assistants: `/mcp`

`https://<site>/mcp` (beside `/api/v1`, not under it) speaks the Model Context Protocol: Claude Code and similar programs
find places and series by themselves and read values, events and alerts. It takes the same API tokens and gives the same
data; without a token it gives nothing. With the scope `read` alone an assistant sees public data only. What it reads goes
to the provider of the assistant, also restricted data (D-185).

```sh
claude mcp add --transport http soca-dt https://<site>/mcp --header "Authorization: Bearer <token>"
```

This keeps the token as plain text in the program's settings on that computer. Tools: `overview`, `search`, `sources`,
`place`, `find_series`, `values`, `latest`, `events`, `event_counts`, `alerts`, `forecast`, `dashboards` (with the
indicators) and `system` (its state for everybody; jobs, logs, loader and machines with the scope `ops`); all only read. A long answer is cut, says `truncated`, and
gives in `next` the arguments for the rest. Each tool asks one to seven routes of the API, and each counts as a request.

## For who changes the API

- A new route is not offered to assistants by itself: `src/soca_fm/api/assistant/` lists what is asked (`ask.py`) and holds
  the tools (`tools.py`).

- A handler holds no SQL and no rule: it checks arguments, calls functions of `soca_fm.store` and serialises
  (`src/soca_fm/api/routers/`). Queries live in `src/soca_fm/store/queries/` and take the caller's `Access`.
- After any change of an endpoint or a model: `python -m soca_fm.api openapi --write`, and commit
  `docs/openapi.json`. A test fails when the committed file is not the generated one.
- The tests run against a small invented twin, `tests/fixtures/twin_small.sql`, and hold every answer against
  its model: a field that is in an answer and not in the document fails.
