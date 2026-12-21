# 15 Web application

**Phase 5, started in phase 2** as soon as the API serves `latest`, `entities` and `series/data`. Depends on 08; grows with 10–14.

**Suggested model:** Sonnet for components, pages, tests and translations (the bulk of the work). Opus for the application skeleton (step A), the map layer architecture (step C) and the dashboard engine (step D), which everything else builds on. Use the `frontend-design` and `dataviz` skills when designing pages and charts.

## Goal

One application, in Slovenian and English, that replaces the four hand-written pages and gives each audience its dashboards. New dashboards are made by configuration, not by programming. It stays fast with 100k map features and works on a control-room wall, a laptop and a phone.

## Read first

- `src/soca_fm/dashboard/static/`: all four pages (what exists and must not get worse): `sensors/sensors.js` (map, tree, drawer, chart, URL state), `sensors/heatmaps.js`, `thresholds.js` (threshold lines on charts), `catalogue/catalogue.js`, `jobs/app.js`, `style.css` (the visual language in use)
- Plan 08 (endpoints), plan 16 (the dashboards to build)
- `docs/DECISIONS.md` D-024 (heatmap display rules)

## Stack

| Concern | Choice | Note |
|---|---|---|
| Build | Vite + TypeScript (strict) | output to `web/dist`, served by Caddy |
| UI | React 18+ | function components, no class components |
| Routing | React Router | URLs are shareable state (as `#site=…` is today) |
| Data | TanStack Query | caching, polling intervals, retries; one typed client generated from `docs/openapi.json` (`openapi-typescript`) |
| Map | MapLibre GL JS | vector tiles from `/api/v1/tiles/…`; GURS background through the existing tile proxy as a raster source |
| Charts | uPlot for time series (already in use, fast); a small set of own SVG components for bars, tiles and sparklines | no heavy chart suite |
| Styling | CSS variables + CSS modules; light and dark; the existing palette as the start | no CSS framework dependency |
| i18n | `i18next`, files `web/src/locales/sl.json`, `en.json`; Slovenian is the default | numbers and dates through `Intl` with `sl-SI` |
| Tests | Vitest + Testing Library; Playwright for five end-to-end paths | run in CI |

All third-party code is bundled (no CDN), so the site works in closed networks and has no integrity-hash problem.

## Steps

### A. Skeleton

*State, 2026-12-20: built in `web/`, not served on any machine yet (D-042). Steps 1, 3, 4 and 5 are done. Of step 2 the navigation comes from the table in `web/src/pages.tsx` and there is no alert bell: `GET /dashboards` and `/alerts` do not exist yet (plans 16 and 11). The second factor is still given on the API's own plain page; the application links to it. Playwright comes with the first page that has a path to test (step B).*

1. `web/` with the stack above; `npm run dev` proxies `/api` to the local API; `npm run build` in CI; a CI check that the generated API types are current.
2. Shell: header (product name, language switch, theme switch, user menu, alert bell with count), left navigation built from `GET /dashboards` the user may see, content area. Responsive: navigation collapses under 900 px.
3. Auth: login page, session cookie, `GET /auth/me` on load; routes and navigation entries hidden by role; a 401 anywhere returns to login. Public mode (no login) shows public dashboards only.
4. Error and empty states as components used everywhere: "no data", "data older than X" (with the age), "you may not see this", "failed, retry".
5. Every number shown with unit and time; every chart and map with attribution from the API response.

### B. Core pages (ports of what exists)

*State, 2026-12-20 (D-047): the catalogue (8), the entity panel (7) and the operations page (10) are built on what the API serves today. Still open in them: threshold lines, alert state and forecast bands in the entity panel (the API has none yet: plans 11 and 13); the entity panel opens from the catalogue's search, not from a map; names of quantities come in English where the registry has no Slovenian name. The situation page (6) and the alerts page (9) wait for tiles and for plan 11. No old page is deleted yet (11).*

*State, 2026-12-21, late night (D-072): Playwright runs in CI on the built application, the API answered from `web/e2e/api.ts` in the browser: four of the five paths pass (situation → station → chart with thresholds; catalogue → CSV after the licence; acknowledge an alert; switch the language); the scenario path waits for plan 14. The size of the first load is checked in CI: 169 kB of 300 kB gzipped, the map in its own chunk. Not yet: Lighthouse timings (interactive in 2 s, 60 fps).*

*State, 2026-12-21, night (D-070): wall mode (22) without dashboards: `?kiosk=1` shows the page alone and larger, takes the overview, the alerts and the map in turn (`cycle=`, `every=`), polls while hidden, keeps the screen awake, refetches when the connection returns and says so in a red line when it is lost or the newest data are older than half an hour. A print stylesheet (25) prints the content without the menu and the controls. The places of the map are also a list for the keyboard (24); `lang` follows the language.*

*State, 2026-12-21, evening (D-068): the alerts page (9) is built: open, closed or all, by level and (operators) by kind and quantity, in the address; alerts of one series are one incident led by the highest; each opens to its basis, peak, series, place on the map and CAP; an operator acknowledges with a note. The menu entry counts the open warnings (the alert bell of step 2), red when one is an alarm. Not yet: a filter by area (the API has none).*

*State, 2026-12-21, later (D-065, D-066): charts draw the threshold lines of plan 11; the open warnings are on the overview and the map (triangles, the level in words; operators may add the alerts on the data); a series chosen in the catalogue gets a first look below the list (numbers of the last year, the spread with the warning lines, a typical day, a typical year, completeness by year); series are described by their place and statistic, with a link to the place on the map; every download asks for the licences of its sources first. Still open: the alerts page with acknowledging (9), forecast bands.*

*State, 2026-12-21 (D-062): the overview is the first page (map with layers, the last day's events, a week of events by hour) and the map page of the old site is back on Leaflet.*

*State, 2026-12-20, later at night (D-060): the whole application has a new look: light and analytical, a sidebar, the language and theme in the person's menu, fields coloured by family.*

*State, 2026-12-20, night (D-058): the catalogue (8) is a graph from field to quantity to source to variable, with the matching series, the sources and a picture of each source's variables over time. People of IJS download Parquet of what they select.*

*State, 2026-12-20, late (D-054): the operations page (10) became five pages: both machines with hardware and a day of use, the live services of both machines side by side, the processes, the jobs with their logs and downloads, the loader.*

*State, later on 2026-12-20 (D-050): by the owner's instruction the application is served at `/` on ports 443 and 80 and the old pages are removed (11), before the map exists. Port 8443 was never taken into use.*

*State, 2026-12-21 (D-087): the first page is now a board of the system's parts, forecasts, feeds and sources with a coloured sign each; the situation page (6) moved to `/now`. Forecasts have a page of their own (`/forecasts`).*

6. **Situation** (`/now`): the map, alert list, and a "now" strip (open alarms, warnings, official warnings, feeds in trouble). This replaces `/sensors/` as the landing page.
7. **Entity panel**: opens from the map or a link; name, type, position quality, the entity's series grouped by quantity with latest value, age and alert state; charts with threshold lines (texts from the API), range selector, forecast band when available, gaps drawn as gaps; relations (upstream, downstream, supplies) as links; events nearby.
8. **Catalogue** (`/catalogue`): sources with licence and coverage; search over series and entities; series page with metadata, provenance summary and download (CSV, with a row cap and the attribution text).
9. **Alerts** (`/alerts`): open and past, filters by class, level, area, quantity; incident grouping (plan 11 step 9); acknowledge with a note (operators).
10. **Operations** (`/ops`, operators only): jobs, feeds, loader lag, recent files, log tail. Or link to Grafana if that proves enough; decide after phase 1.
11. Each port is accepted against the old page side by side, then the old page is deleted.

### C. Map

12. One `<TwinMap>` component with declarative layers: `{id, kind: 'entities'|'events'|'grid'|'lines'|'zones'|'scenario', source params, style rule, legend, minzoom}`. Layers come from dashboard definitions.
13. Points are styled by data joined at render time: tiles carry only ids, type and static attributes; live values come from `GET /latest` (small JSON, cached 15 s) and are applied with `setFeatureState`. This keeps tiles cacheable for hours while values refresh in seconds.
14. Clustering below zoom 9 for dense point layers; road segments only from zoom 10; labels from zoom 11.
15. Colour rules: value ramps from the `dataviz` skill's guidance (sequential for magnitudes, diverging for anomalies), one shared legend component; alert level colours are fixed across the app and also coded by shape or icon (not colour alone).
16. Keep the D-024 rules: several event and line layers may be combined; only one whole-country field at a time.
17. Time slider: any layer whose source accepts `at=` can be scrubbed through the last 48 h and, where forecasts exist, the next 72 h.

### D. Dashboard engine

*State, 2026-12-21 (D-078): built: the document and its checks in the API (18, one schema instead of two), nine widgets (19; `scenario_compare` with plan 14), the filters period and quantity in the address (20; area waits for the API), the editor with versions (21), and dashboards in the wall mode's turn (22). The dashboards of plan 16 are to be made in it.*

18. A dashboard is a JSON document (`dashboard.spec`, plan 04) validated by a JSON Schema kept in `web/src/dashboard/schema.json` and mirrored by a Pydantic model in the API:
    ```json
    {"layout": [{"id":"w1","x":0,"y":0,"w":8,"h":6}, …],
     "filters": {"area": {"type":"municipality","default":null}, "period": {"default":"P7D"}},
     "widgets": {"w1": {"type":"map","layers":[…]},
                 "w2": {"type":"timeseries","series":{"quantity":"discharge","entities":"$area"},"show":["thresholds","forecast"]},
                 "w3": {"type":"stat","query":{"indicator":"open_alarms","area":"$area"}},
                 "w4": {"type":"alert_list","class":"hazard"},
                 "w5": {"type":"ranking","quantity":"pm10","stat":"latest","top":10},
                 "w6": {"type":"table","source":"events","columns":[…]},
                 "w7": {"type":"scenario_compare","runs":[12,15]},
                 "w8": {"type":"text","md_sl":"…","md_en":"…"}}}
    ```
19. Widget types for the first release: `map`, `timeseries`, `stat` (big number with trend and sparkline), `alert_list`, `ranking`, `table`, `bar` (by category or period), `heat_calendar`, `scenario_compare`, `text`. Each widget is a component `(config, filters) → view` with its own loading, empty and error states and a "data as of" line.
20. Dashboard filters (area, period, quantity) are in the URL and are passed to all widgets that reference them.
21. Editing: role `analyst`+ gets an edit mode (drag and resize on a 12-column grid, a form per widget generated from the schema, save with `PUT /dashboards/{slug}`). Version history: keep the last 20 specs per dashboard in a table (add in a migration).
22. Wall mode: `?kiosk=1` hides chrome, raises font sizes, cycles a list of dashboards, reconnects by itself after network loss, and shows a clear "data stale" banner when the newest data is older than expected.

### E. Quality bars

23. Performance budgets (CI with Lighthouse on the built app against a fixture API): first load under 300 kB of JS gzipped for the shell, map code split out; situation page interactive in under 2 s on a mid laptop; pan and zoom at 60 fps with all default layers.
24. Accessibility: keyboard navigation for everything except free map panning (provide a list alternative for map content), contrast AA, `lang` set per language, charts with a text summary (min, max, latest, trend).
25. Print and PDF: each dashboard has a print stylesheet; the scenario report (plan 14 step 29) uses it.
26. No free-form HTML from data: all strings rendered as text; Markdown in `text` widgets through a sanitising renderer.

## Acceptance checks

- [x] The four old pages are gone and their functions are reachable in the app; a checklist of every old feature (taken from the old JS) is ticked or explicitly dropped with the owner's agreement.
  - *With the old pages goes what only they use (owner, 2026-12-20: the old site is retired as a whole, its pages are not moved onto `/api/v1` first; the list is kept in plan 06, part F, steps 17 and 18): remove `dashboard/series_store.py`, `collect.Inventory`, the builds of `profile.py`, the threads `store_keeper`, `profile_keeper` and `scanner`, and `filecache.pkl`; delete `data\dashboard\series_store` (19.5 GB) and the pickles on sentinel, with the owner's yes at that moment; generate `docs/INVENTORY.md` from the database.*
  - *State, 2026-12-20 (D-050): the pages and what only they used are removed from the code. The directories on sentinel were deleted the same evening with the owner's yes. `docs/INVENTORY.md` is generated from the database since 2026-12-21 (`python -m soca_fm.registry inventory`). The old features:*

    | Old feature | Now |
    |---|---|
    | Catalogue: sources, series search, metadata, CSV | in the application (catalogue, series page) |
    | Chart of a series | in the application (series page, entity panel) |
    | Jobs, alerts, log tails | in the application (Operations, role operator) |
    | Sensor map, site panel | in the application (map page with its tree of layers and the panel of a place, D-062; on Leaflet, not yet the tiles of step C) |
    | Warnings above thresholds on the map | in the application (open warnings on the map and the overview, threshold lines on the charts, D-065, D-066) |
    | Heatmaps (ten layers, D-024) | nine in the application (D-081): earthquakes, lightning, interventions, accidents, serious accidents (1 day to all years), air temperature, PM10, yearly precipitation, mean temperature. **Slow traffic** is dropped for now with the owner's agreement (2026-12-21): instead *Traffic now*, the road counters and reported jams (D-099); the old layer is in the backlog of `PLAN.md` |
    | "Still to download": progress, rates, limits per command | dropped from view; the code is kept (`dashboard/progress.py`), to return through `/api/v1/ops` or go |
    | Growth of the collection over time, disk, versions | dropped; data health is plan 14 (Grafana) |
    | Catalogue: coverage picture and value profiles per source | in the application (coverage picture of a source, D-058; the profile of a series in the catalogue's first look, D-066) |
    | "Rescan now" | gone with the inventory scan; the registry job replaces it |
- [x] All user-visible strings come from the locale files (lint rule: no string literals in JSX outside tests); switching language changes every label, number and date format.
  - *2026-12-21: the lint rule `local/no-literal-text` refuses words in the markup; a test compares the keys of `en` and `sl`; Playwright switches the language and sees the menu, `lang` and the dates change. What the API names comes in the language asked for: the 132 quantities have Slovenian names (`registry/quantities.csv`, a test requires both), event types, rule labels, and the titles of alerts (built from place, quantity and label, as in the messages; the English free text of an alert is left out in Slovenian). Left in the words of their publishers, as data: titles, licences and citations of sources, and the basis of a rule.*
- [x] A new dashboard with five widgets can be created in the editor and reloaded without code changes.
  - *2026-12-21 (D-078): Playwright does it in CI: map, chart, number, warnings and text, moved with the keyboard and resized with the mouse, saved, reloaded.*
- [x] Playwright paths pass: open situation → click station → see chart with threshold; search catalogue → download CSV; acknowledge an alert; run a saved scenario and open its result; switch language.
  - *2026-12-21: all in `e2e/paths.spec.ts`, the scenario last, with answers in the form of the API of plan 14.*
- [x] Budgets in step 23 hold in CI.
  - *2026-12-21 (D-072, D-079): `npm run budget` checks the size of the first load (176 kB of 300 kB) and the map's own chunk; `e2e/budgets.spec.ts` the time until the first page can be used (under 2 s) and the frames of the map while it is moved (60 a second), with answers as heavy as the live ones.*
- [x] Works with JavaScript CDN domains blocked.
  - *2026-12-21: all code and the fonts are bundled (`web/dist` loads only its own `/assets`); the content security policy allows scripts from the site only. The background maps are pictures from Esri and OpenStreetMap: without them the map keeps the outline of the country and the places, drawn from the API.*

## Pitfalls

- Do not re-implement threshold logic, site merging or downsampling in the browser. If the API lacks something, add it there.
- 105k road segments: never as GeoJSON; tiles only.
- Polling: one interval per query key through TanStack Query; stop polling hidden tabs (`refetchIntervalInBackground: false`) except in kiosk mode.
- Slovenian plurals have four forms (one, two, few, other): use i18next's plural rules, not `n === 1`.
- Local time for display (Europe/Ljubljana), UTC in URLs and API calls. Daily values labelled by local day must not shift by a day in the browser's zone.
- Keep the old pages deployable until each is replaced; do not big-bang.

## Out of scope

Native mobile apps. A public embeddable widget service. Dashboard definitions themselves (plan 16).
