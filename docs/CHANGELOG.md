# Change log

What was changed on the machines and in the repository, newest first. Code changes are in the git
history; this file also records what git does not: settings, folders, installed tools, restarts.
Times are local (CET) unless marked UTC.

## 2027-01-02: Emissions of the Šoštanj power plant (code)

- New source `tes_emissions`, with a login only: carbon monoxide, nitrogen oxides, sulphur dioxide and dust in the flue gas of units 5 and 6, a mean for each day, from the plant's own page. Asked once a day at 19:40 UTC; the page shows 7 days, so the next day fills a missed one. After a refusal nothing is asked for 24 hours.
- The eight series stand at the plant that the map already has (TE Šoštanj). Their chart shows the limit that the plant gives as a line; nothing opens an alert.
- Four new quantities in a setting of their own, "flue gas", so that they never mix with the air outside.
- To deploy: pull; restart loader and API; start the job `tes_emissions`; `python -m soca_fm.registry sync`; `python -m soca_fm.rules sync`, if the restart does not do it; build the web. No migration.

## 2027-01-02: Running bands on the boards of the portals (code)

- The board of a municipality's portal has the two running bands under its map: what goes on in the municipality and in the neighbours it shows, and what lies ahead. ARSO's warnings are those of its own region only, as at the top of the board. The side keeps its height; on a phone one band stays at the lower edge. Every item leads to a page of the portal.
- The menu at the left: where many numbers stand beside "Opozorila" they go on in a second row, instead of running over the edge of the menu.
- The probability in the lower band is in whole percent.
- To deploy: pull, build the web. No migration, no restart.

## 2027-01-02: The running bands are calmer (code)

- As the user wishes: the lower band ("Kmalu") runs slower, 2.8 instead of 3.6 letters' widths a second; the upper one as before.
- The upper band ("Zdaj") no longer says whose limit a gust has passed: "izmerjeno, Trojane - Limovce, sunki do 98 km/h, od sob., 01:00". The page of the alert says it. A river keeps the name of its high-water mark, for that says how high the water is.
- To deploy: pull, build the web. No migration, no restart.

## 2027-01-02: A place with an alarm is no longer told again with its warning (code)

- A gust above the limit of an alarm is above that of a warning too, and both alerts are open. On the map of "Slovenija zdaj" the warning lay over the alarm, which could not be seen; the list, the number at the menu, the situation board and the running bands told the place twice. Now of the open alerts for the same series and kind only the most serious is shown and counted, for rivers above their second mark too. The page of alerts goes on showing all.
- A link to the warning opens the alarm that followed it. On the map of "Slovenija zdaj" an alarm is drawn above the warnings beside it.
- On the situation board a warning among events keeps its name alone where its numbers would cover the icon of one.
- In the bands a group says what happens: "Močni sunki vetra (3)", "Nad prvo visokovodno vrednostjo (5)".
- To deploy: pull, build the web. No migration, no restart.

## 2027-01-02: Names of limits in a chart no longer cover each other (code)

- In the chart of a series two limits that lie close together had their names on top of each other, as 155 and 165 km/h for the gusts on Kredarica. A name still stands over its line at the right edge; where another line or name is in the way it goes below its line, and if that is taken too, to the left. Lines, colours and values are the same.
- To deploy: build the web. No migration, no restart.

## 2027-01-02: Repairs of the store no longer hold up the loader (code)

- `gust_marks`, `well_level_marks`, `nap_clock_repair` and `river_day_repair` said that each day (or series) is a transaction of its own. It was not: the count before it had begun one for the whole run, so all locks stayed to the end and the live loader waited. Now each step is committed by itself (`db.steps`), and a run that was stopped keeps what it has done.
- A file that such a program writes again is loaded by the program first, and only then the loader is told of it. The loader finds it loaded before, and the two do not load it side by side.
- To deploy: pull. No restart. What a run of the old code holds is freed when it ends.

## 2027-01-02: 83 single false gusts are marked (code)

- At ten stations of ARSO's half-hourly archive single gusts of 20 to 49.5 m/s stand in calm air, with nothing like it in the readings beside them or at the neighbours: Rudno polje 29, Portorož - letališče 20 (17 of them exactly 34.1), Murska Sobota 14, Podčetrtek 6, Sotinski breg 6, Ilirska Bistrica - Koseze 3, Koper Kapitanija 2, Maribor - letališče, Kum and Podnanos 1 each. They are `invalid` now; no value is changed or dropped.
- It is a list with a reason for each (`ingest/assets/arso_gusts.csv`) and no rule, because the gust of a thunderstorm can look much like them. 40 more at Rudno polje are unclear and stay as they are.
- To deploy, with the entry "Gusts of 999 m/s" in one go: pull, `python -m soca_fm.store.gust_marks` (must say `to_mark` 15720, `days` 422, `files` 41, and under `listed` `to_mark` 83 and nothing in `not_found`), `--apply`, then `store.stale` once (65 months). If that entry was applied before: `to_mark` 83.

## 2027-01-02: Running bands under the situation board (code)

- The two bands of "Slovenija zdaj" stand under the situation board too, above the lower edge of the screen. The board takes the height that is left and still fits without scrolling; on a phone there is one band. The day of August 2023 has no bands, for they tell what goes on now.
- Names of warnings lay on each other where many stand close, more so since the gusts. Where there is no room, a warning now keeps only its name without the numbers, and one that is no alarm gives up the name too. The numbers are in the band and behind the mark.
- To deploy: pull, build the web. No migration, no restart.

## 2027-01-02: The means can be refreshed in the first days of January too (code)

- `python -m soca_fm.store.maintenance aggregates` refreshes year by year up to one day ago. On 2 January the new year has no whole hour or day before that, TimescaleDB refuses such a window ("refresh window too small"), and the run stopped; so did the database tests of every pull request. A year without a whole bucket (of UTC) is now passed over and left to the views' own refresh.
- Nothing else is refreshed less. The number it reports counts the years that were really refreshed.
- To deploy: pull. No migration, no restart.

## 2027-01-02: Measured gusts on the boards of the portals (code, D-240)

- The board of a municipality's portal lists the open alerts for measured gusts at the side: place, strongest gust in km/h, limit and since when, the municipality's own first, at most three. On the map the station has the icon of the alert, also beside the municipality when the neighbours are shown. Without such an alert nothing changes.
- While there is one, other lists at the side are a line or two shorter, and the weather that is told is that of the station with the gust. The first page of a portal lists such alerts already.
- To deploy: pull, build the web. No migration, no restart.

## 2027-01-02: Running bands on the first page (code)

- "Slovenija zdaj" has two bands of running text at the lower edge of the window, as with stock prices. **Zdaj**: open alerts from measurements, ARSO's warnings in force, events. **Kmalu**: ARSO's warnings that have not begun and what our own forecasts expect to pass a limit, with its time and probability. Each item says in words whether it is official, measured or our forecast. The most serious come first. A click opens the place or the event.
- The same events as on the situation board: no technical help, no help to ill people, power cuts only for those who may see them. One warning for many regions is one item, many of a kind are one item, and a band has 8 items at most and then how many more there are.
- A band stands still when all of it has room, under the pointer, and while something in it has the focus. Where the system asks for less motion it changes item by item. New data do not send it back to its start. When nothing goes on it says so in one line.
- The page ends above the bands and the button of the assistant stands higher, so nothing is covered. A phone has one band with the most serious of both.
- To deploy: pull, build the web. No migration, no restart.

## 2027-01-02: ARSO's live weather is read every ten minutes (code, D-240)

- The file of the live weather has the newest values only and is made anew every ten minutes. It was read every half hour, so two of three gusts were lost. Now it is read every ten minutes, 13 minutes after the time of the values, at the minutes that end in 3 (`AT_MIN`). From 01:26 to the deploy of this correction it was asked for after 8 minutes, which was too early: the file fills slowly, the poll of 01:28 had new values of 52 stations where the one before had 85, and what is missing then is lost. Of 662 files that we kept, those fetched after 7 to 10 minutes often lacked stations, those after 12 to 16 never; from 17 on the next file begins. It is the same small file, asked for with `If-None-Match` through the shared gate: 96 requests a day more, of at most 1,500. Rivers, wells and air stay at their times. After a refusal it stops as before.
- atena steps in for a feed after 1.5 of its periods, which would have been 15 minutes here: one late file, and both machines had asked ARSO. It now waits 45 minutes at least, as before for the weather (`TAKE_OVER_S`).
- A poller's feed can now be asked at a fixed place of the clock (`FeedSpec.at`).
- The rain of the stations for the forecasts of rivers and groundwater counted readings to know whether a step was whole. It now counts half hours with a reading, or an hour of readings every ten minutes would have passed for six hours.
- About three times as many weather values: some 70,000 more a day, and 2 MB more of raw files.
- To deploy: pull, `jobs restart arso_live`, `jobs restart forecast`, `jobs restart chat`. No migration, no build of the web.

## 2027-01-02: The wind is shown in km/h everywhere (code)

- Every page, chart, map, board and dashboard shows the speed of wind and gusts in whole km/h, below 5 km/h with one decimal. Stored values, the API and files stay in m/s; the page says so beside the CSV file, and the name of that file ends in `-m-per-s`.
- One function does it (`formatValue` and its relatives in `web/src/format.ts`), by the unit: in the registry only the wind has m/s, and a test holds it to that. The limits of our own rules are the same, said in km/h (3.6 for 1 m/s, 4.3 for 1.2 m/s). The colours of the wind rose at the buoy Vida now begin at 10, 20, 35 and 50 km/h (before: 3, 6, 10 and 15 m/s).
- Put right with it: on the map and in the ranking of the wind, road stations (km/h) and all others (m/s) were on one scale as if they had one unit.
- Other speeds in km/h, as of vehicles, are also in whole numbers where a page shows them with their unit.
- Answers of the assistant still say m/s.
- To deploy: pull, build the web, restart `api` (the name of the file). No migration.

## 2027-01-02: Alerts for measured wind gusts (code, D-240)

- A gust measured at one of ARSO's live stations opens an alert when it passes a limit of the project: inland below 900 m from 70 km/h (warning) and 90 (alarm), in the south-west and on the coast 80 and 100, at Podnanos 100 and 130, and from 900 m up a limit of the station's own, reached on about 2 days a year and about once in 2 years. They are not ARSO's limits, and the alert says so. All numbers stand in `rules/gusts.csv`.
- A single false value opens nothing: a gust of more than six times the mean wind of the same reading is passed over, and so is exactly 34.1 m/s at Portorož - letališče. An alert ends when the gusts have stayed below 90 % of the limit for three hours.
- "Slovenia now" lists these alerts and marks their places on its map, on every layer; its list now has alarms first. The situation board, the map, the alerts, mails and CAP messages say the gust in km/h. The boards of the portals follow.
- Three new columns in `rules.csv`: `variable`, `against`, `clear`.
- To deploy: pull, `python -m soca_fm.rules sync`, restart the jobs `rules`, `notify` and `api`, build the web. No migration. Gusts of the last five hours that passed a limit open at the first pass.

## 2027-01-02: Gusts of 999 m/s and false gusts of three stations are marked (code)

- ARSO's half-hourly archive has a gust of 999 m/s where there was none: 5,760 values at five stations (Kredarica, Lisca, Murska Sobota, Rudno polje, Ljubljana Bežigrad), 2019 to 2023. 2,498 mean winds of the same times contain it. They are now `invalid` in every table that is fetched, and a mean only where it is spoilt.
- All gusts are marked for the times in which a station gave false ones: Ptuj (Terme) on 5 May 2018 and from 19 May 2019, Lendava - Terme 25 April to 15 May 2016, Maribor - Tabor 18 August to 3 September 2015. At Lendava - Terme the sensor was dead from 15 to 26 May 2016: the zeros of the gust and of the mean wind are marked. The lists with the reasons are `BAD_GUSTS` and `DEAD_WIND` in `arso_meteo.py`. No value is changed or dropped.
- To deploy: pull, then `python -m soca_fm.store.gust_marks` (must say `to_mark` 15637, `days` 352, `files` 15). Then, not beside the backup, the check of the loader or the job of the means: `python -m soca_fm.store.gust_marks --apply` (must end with `written_by_loader` 0 and `left` 0) and `python -m soca_fm.store.stale --minutes 180 --rows 1000000000` (30 months). No restart.
- Once more after the half-hourly files fetched on the other PC are loaded: they come from older code.

## 2026-12-31: Names of high-water levels no longer cover each other (code)

- On the floods board of a portal, "The wave on its way", levels that lie close together had their names on top of each other. Levels too close for a name each now share one, at the highest of them: "first, second and third high-water level". Every level keeps its own line.
- To deploy: pull, build the web. No migration, no restart.

## 2026-12-31: A refused EUMETSAT login says why, and is not tried again (code)

- EUMETSAT refused to renew the lightning login on 22 and on 31 December, 3 and 9 days after a person had logged in. Its guide gives a refresh token 30 days and says nothing about how long a login can be renewed. The two logins lasted differently long, so it is no single fixed life. By the times of the runs, every renewal came about a minute after the access token had run out; now the job renews it before that, as the guide advises. Whether this helps is not known.
- On a refusal the log and the state of the job give EUMETSAT's own reason (the fields `error` and `error_description`, anything like a token cut out). Then nothing more is sent until somebody has logged in; every run goes on saying that a login is needed. A renewal that worked is logged too, and `status` says when the login was made.
- No login without a person: API v2 offers programs only the account's password, which is not stored here, and the consumer key and secret belong to API v1, which ends with January 2027.
- To deploy: pull; the next run of `lightning` uses it. Then `python -m soca_fm.ingest._eumetsat_auth login` by a person with the account. The flashes missed since are fetched from the archive. No migration.

## 2026-12-31: The two prices of one fuel at a station have two names (code)

- Each fuel stood twice under one name: the price as last read (kept since 20 December), and one price for each day, for most stations since 2020. The first stays "Cena goriva 95", the second is now "Cena goriva 95, po dnevih" ("Fuel price, 95, by day").
- At a station the newest price of a fuel comes first and its history after it. The situation board shows one value of each fuel.
- To deploy: pull, `jobs restart api`, `jobs restart notify`, `jobs restart chat`, build the web. The job `registry` renames the series at its next run; `python -m soca_fm.registry sync --source goriva` does it at once. No migration.

## 2026-12-31: The name of a fuel price says the fuel (code)

- Every price was "Cena goriva" on a Slovenian page, and the fuel stood only in the line below. Now the series are "Cena goriva 95", "Cena goriva dizel premium", "Cena kurilnega olja", "Cena avtoplina (LPG)" and so on; in English "Fuel price, 95". A code nobody knows yet is shown as it is. The national medians, the prices with and without taxes of the Oil Bulletin and the numbers of stations say what they are and of which fuel.
- The name is made in the registry (`registry/series_names.py`), so it holds on the page of a station, in lists, charts, alerts, the chat and the portals. The map of the quantity, its table and a ranking name the fuel beside the station: `series_name` in `GET /latest`. The quantity itself stays "Cena goriva".
- The prices of a station are in the order 95, 98, 100, diesel, diesel premium, others; what is no longer sold comes last.
- To deploy: pull, `jobs restart api`, `jobs restart notify`, `jobs restart chat`, build the web. The job `registry` renames the series by itself at its next run (every 30 minutes), as the rules changed; `python -m soca_fm.registry sync --source goriva` does it at once. No migration, no request to goriva.si.

## 2026-12-31: Gauges from files on the first page of a portal (code, D-239)

- Since levels from files are not told as the state of now, their gauges were missing on the first page. They are again in "Rivers and streams now", in grey, with the stream, the date and hour of the value and "from a file, not live". Old laboratory samples stay out as before.
- Maps of a portal (first page, Map, sensors): such a gauge is a grey dot that says its level, the date and hour and "from a file, not live", and it is not among the places that are live. The board left it out; there it now has its mark and words, in grey, and the sentence about the rivers still does not use it.
- Sensors: a gauge is found by the name of its river or stream too, and the hidden words of the icons are those of the states there.
- API: `river` of a station and `live` of a series in `GET /org/{slug}/sensors`.
- To deploy: pull, restart the API, build the web.

## 2026-12-31: The EEA is no longer asked for its list of stations (code)

- `eea_aq_recent` asked for the list every week, because no copy of it had ever come: the EEA answered 403 on 24 and 31 December. Now only the product `stations` asks for it, and nobody runs that by hand until the owner says so.
- Nothing of what we have is lost: the job only saved the list, and nothing read that copy. The measurements come as before.
- To deploy: pull. No restart; the job of Thursday 7 January 03:10 is the first without the request.

## 2026-12-31: No way to a map for a place without a position (code)

- The page of a series, the list of series and the first look in the catalogue offered "Show on the map" also for a place without a position (the gauges on the stream Hrastnica, some car parks), and the map then showed nothing of it. The API now says `on_map` of a series, and the link is there only where it leads somewhere.
- To deploy: pull, restart the API, build the web.

## 2026-12-31: Levels from files are not told as the state of now (code, D-239)

- Dashboard of the rivers of a portal: a level from files handed over has the date and hour of its value and "from a file, not live", also when it is new. It is not marked as raised, and the sentence at the top does not use it.
- Gauges of one river stand under one heading.
- First page and board of a portal: such a level is not among the measurements of now, and among the sensors its gauge is never one that works or is late. Until now this began only about a day after the last value.
- API: `live` in the newest values of `GET /rivers/travel-times`.
- To deploy: pull, `jobs restart api`, build the web.

## 2026-12-31: Known silent times of the gauges on the stream Hrastnica (code, D-239)

- A short silence looks like a calm stream in the files. When it is known from elsewhere, it is written into `places.json` (`silent`, a list of start and end for each place), and the steps in it are left out like the long repetitions.
- To deploy: pull, add `silent` to `<data>/raw/hrastnica/places.json`, `python -m soca_fm.ingest hrastnica`. No restart.

## 2026-12-31: Water level of the stream Hrastnica from files handed over (code, D-239)

- New source `hrastnica`, with a login only: the level at three places since 15 August 2026, in means of 26 to 44 minutes. Where a gauge was silent the files repeat its last value; long repetitions are left out. Nothing is downloaded. Files that come later are put beside the first ones; where they are finer, they lead.
- Names, marks and the municipality are in a private file on the server, not in the repository.
- A station of which only the municipality is known is now among the sensors of a portal and on its board of the rivers, and a portal can open its source. It is on no map.
- A level that the owner of a gauge marks is a line in the chart and stands beside the value on the board and among the sensors. It raises no alert.
- To deploy: `alembic upgrade head` (0046); restart loader and API; put the files of single months into `<data>/raw/hrastnica/files/1`, `2` and `3` (the three files over all months are not needed: they would only make the stated step longer) and write `<data>/raw/hrastnica/places.json` (as in `ingest/hrastnica.py`); `python -m soca_fm.ingest hrastnica`; `python -m soca_fm.registry sync`; `python -m soca_fm.rules sync`, if the restart does not do it; build the web; add `hrastnica` to the `grants` of the portal's definition.

## 2026-12-31: Forecast for a sensor of the municipality itself: temperature of the water (code, D-238)

- The group `water_temperature` has the first sensor that is not ARSO's. It starts from its own values; the gauge beside it fills the hours it did not send, with the difference of the two (`beside` in `targets.yaml`).
- Dashboard "Water of the river": "The next days" stands first, with today and three days, the band, what it was made from, and below it the flow and level forecast at the gauge. The curve of the temperature goes on dashed. The card of oxygen says why there is no forecast.
- Forecasts of a portal: the municipality's own sensors come first and apart from the gauges of the state.
- API: `beside` in the forecast of a series, `local` in the list of a group.
- To deploy: pull, `jobs restart api`, build the web, restart the worker of the forecasts. The run of 08:20 UTC of a day is made once for all series of the group, so for a forecast on the same day run once by hand: `python -m soca_fm.forecast run --group water_temperature --issue <now, UTC>`.

## 2026-12-31: The board of a portal tells the gauges nearest to high water (web)

- Under "What is coming" there is room for three gauges: those whose forecast comes nearest to their first high-water mark, no longer the first by name. How many more of the municipality there are stands beside the heading, with a link to the forecasts.

## 2026-12-31: The wheel over a map in a dashboard scrolls the page (code)

- A map in the middle of a page took the wheel: whoever scrolled past it zoomed it out to the whole country, and the page stood still. In the dashboards of a portal, on the page of one event and on the page of sensors the wheel now scrolls the page; the map is zoomed with its buttons, a double click or two fingers.
- To deploy: build the web.

## 2026-12-31: A long laboratory value on a phone (web)

- First page of a portal on a phone: a sample below what the laboratory can find is written over two lines; it reached out of its card.
- To deploy: build the web.

## 2026-12-30: A portal of a large municipality: a calm board and first page (web)

- Board: the map opens on the municipality itself. Words have its own gauges, at most three beside it (high water first, then those upstream that bring the most) and at most three events of the last 6 hours; of the traffic counters the 12 busiest are drawn.
- Board: rising water is a headline from half of its first high-water mark on; a forecast that reaches the mark is one of its own. ARSO's warnings are those for the municipality itself, not a worse one next door.
- Board: the side is seen whole from a height of 760 pixels.
- First page: roadworks without an end are one line, and what matters comes first; the strength of an earthquake stands beside its row; of the laboratory samples the first four places are open.
- Maps of a portal: bicycle stations, fuel and car parks are layers to switch on.
- Everywhere: a citizen sensor is called so in Slovenian too, without its number.
- To deploy: build the web.

## 2026-12-30: Nitrogen dioxide and ozone in "Air and noise" of a portal (code, D-237)

- New section "Gases" (`gases` in `GET /org/{slug}/boards/air-noise`), only where a station in the municipality itself measures one. Nitrogen dioxide: the last hour, the mean of 24 hours beside WHO's 25 µg/m³, the EU limits in force (200 in an hour, 40 as the mean of a year; a limit for a day, 50, only from 2030) and the usual workday beside the usual day off, which shows the traffic. Ozone from April to September: the last hour against 180, and the highest eight hours against 120; else one line.
- The hours of now and the archive of the same station are one line: over 10 to 24 December they differed by 0.2 to 0.4 µg/m³ on average at all stations that have both, and by 0.9 for ozone at one.
- Stations that are not public are there by the reader's rights and are named as not public.
- The sentence at the top tells of a gas above its value.
- Corrected: the hours of dust at the official stations stood one hour too late on this page. Their values are stamped with the end of the hour, and the code looked for another word for that.
- To deploy: pull, `jobs restart api`, build the web.

## 2026-12-30: Water under the city, a dashboard of a portal (code, D-237)

- New board `city-water` (`GET /org/{slug}/boards/city-water`): the wells beside the years of their archive at this time of the year, the usual level through the year with the last days on it, and the rivers and the rain of 30 days. Levels only, nothing on drinking water.
- The live levels are in cm from the surface, the archive in metres above the sea. They meet through the heights of the surface that the groundwater forecast uses (D-121, `data/forecast/groundwater_mix.npz`). A well without such a height is shown without a usual level, and says so. Every year counts the same; below ten years there is no usual level.
- To deploy: pull, `jobs restart api`, build the web. No portal names the new board yet.

## 2026-12-30: The dashboards of a portal name their sources once, at the end (code, D-233)

- The sources of the sentence at the top stood in its card, and those of each part under that part. Now all of them stand together at the end of the page, each once.

## 2026-12-30: The first page and the board of a portal say whose power cuts are missing (web)

- Under "Now and ahead" and under the last 7 days of the board stands which distributor's power cuts are not here (`useCutsGap`), as on the dashboard of safety: a list without a cut is else read as no cut.
- To deploy: build the web.

## 2026-12-30: Getting around the city, a dashboard of a portal (code, D-237)

- New board `city-traffic` (`GET /org/{slug}/boards/city-traffic`): car parks with their free spaces, the fullest first, bicycle stations without a bicycle or without a free dock, a map of both, and the road counters. The usual free spaces at this hour are said only after three weeks of counts; before that the page says since when we count. Car parks are shown by the reader's rights; one without a position is in no municipality and does not appear.
- Traffic and bicycles, with more than 12 counters: the eight slowest against their usual speed are a list, all are on a map, and the course of a day has a list to choose from.
- Board of a portal: a road counter without vehicles sends 0 km/h, which was averaged with the other direction and halved its speed. It is no speed now, as on the dashboard of traffic.
- To deploy: pull, `jobs restart api`, build the web. No portal names the new board yet.

## 2026-12-30: Rivers and floods of a portal in every municipality with a gauge (code, D-233, D-235)

- The dashboard stood on the pairs of gauges with a known travel time, which there are on one system of rivers only; elsewhere it was empty. `GET /rivers/travel-times?municipality=` now has `gauges`: every gauge there that sent something in the last 30 days, with its river. One without a pair stands under its river, without a travel time.
- The sentence names the gauge that is nearest to its first high-water level, by the share of it, and every one that is above a level. One without levels has no place in that order.
- With the neighbouring municipalities: their gauges with flow, height and high water; the curves come when asked for.
- Flood zones say how much of the municipality's buildings the official map has; below a tenth there are no numbers.
- `GET /latest?municipality=` takes some hundredths of a second in place of about one for 15 municipalities: what measures is found first, and only of that is it asked where it lies.
- To deploy: pull, `jobs restart api`, build the web.

## 2026-12-30: Levels of wells at 0 m above the sea are marked as wrong (code and a repair of marks)

- ARSO's archive has a 0 where nothing was measured: 8,351 daily levels in 87 wells, 1950 to 2016. Two wells, Medno (0841) and Gomilsko (0370), have nothing above 0 at all: 184 values below it. All 8,535 get the mark `invalid`, so charts, means and the training data leave them out. No value changes, none is deleted.
- The rule (`arso_hydro.mark_levels`) holds for every table fetched from now on: 0 and below is wrong, unless the well's other levels lie below 10 m. That spares the wells by the coast (Brestovica, Klariči), which have no 0.
- `python -m soca_fm.store.well_level_marks` counts and writes nothing; `--apply` marks the store day by day and then the files.
- To deploy, in this order: pull; `python -m soca_fm.store.well_level_marks` (must say 8535 `to_mark`, 88 `wells`); not beside the backup, the loader's check or the job of the means: `python -m soca_fm.store.well_level_marks --apply` (must end with `written_by_loader` 0 and `left` 0); then `python -m soca_fm.store.stale --minutes 180 --rows 1000000000`, once for this and for the days of the river samples if that is still to be done. Without it the job of the night makes the means of these 421 months again, over some nights.

## 2026-12-30: Events of a portal lead to their page (code)

- On the first page, the board, the maps and the dashboards of a portal an event leads to `/org/<slug>/events/<id>`; several at one place, or a count, lead to the search that finds them. `?around=1` adds the neighbouring municipalities to the search.
- On the pages of the whole site nothing changes: they have no such page, and the popups of the map keep plain words.
- To deploy: build the web.

## 2026-12-30: The maps of events count each intervention once, and no place of help to ill people (code)

- `GET /events/summary` and `/events/density` have `once=true` as `GET /events`; the map of a portal asks so.
- For everybody, with `once` or without: a row of the 112 live list under another kind, of an incident that the yearly report calls help to ill people, is counted by both without a place, in no cell of the map.

## 2026-12-30: Air and noise of a portal with many places: pictures of three (code, D-233)

- With more than four places that measure the chosen dust, only three have pictures: the one with the most dust over the last 24 hours, the official station and one that the reader chooses. The first list still has all of them.
- To deploy: pull, build the web.

## 2026-12-30: A portal in a large municipality: what the maps and the power cuts do not have (code, D-233, D-237)

- `GET /org/{slug}` has `distributors`: the companies that distribute electricity in the municipality and beside it, and whether their power cuts are here. The pages say where they are not, and no longer that no power cut is known. Null for who may not see cuts. `useCutsGap` (web) has the sentence.
- The companies by municipality stand in `infra/distributors.csv`, counted by `scripts/distributors.py` from the poles, cabinets and transformer stations in the cadastre of public infrastructure (GURS, 19 December 2026); a company with less than 5 % of them is left out. 20 of 212 municipalities have two.
- What if: it opens with the hazard whose map has the most of the municipality's buildings. Where a map has less than a tenth of them, the page says so in place of numbers, also beside the neighbours.
- Safety: where more than eight events ended in the last 30 days, the list is called the newest, and its link has the number of all (above a hundred: "more than"). Earthquakes are counted in the database, without the limit of 1,000.
- To deploy: pull, `jobs restart api`, build the web.

## 2026-12-30: Safety and outages, looked over with real data (code, D-237)

- The usual year is the median of the last five whole years and no longer their mean, also per 1,000 inhabitants beside the neighbours: one exceptional year had doubled the mean. A year with at least twice the usual number is named with its number, its month with the most and the most frequent kind in it (`peak`).
- What is over: interventions, accidents and power cuts of the last 30 days, at most eight lines, and a link to the events for the rest. Official warnings that follow each other for one hazard and region are one line, and count as one.
- The number of a column is said above it for pointer, touch and arrow keys; every fifth year and every half year is written under its column. The sources stand once, at the end of the page.

## 2026-12-30: The maps of events count each intervention once, and no place of help to ill people (code)

- `GET /events/summary` and `/events/density` have `once=true` as `GET /events`; the map of a portal asks so.
- For everybody, with `once` or without: a row of the 112 live list under another kind, of an incident that the yearly report calls help to ill people, is counted by both without a place, in no cell of the map.

## 2026-12-30: The board and the sensors of a portal for a city (web)

- Board: bicycle, fuel and charging stations and car parks are no marks on the map any more. One line beside it tells the free bicycles, the free parking spaces and what diesel costs in the municipality.
- Sensors: from 13 places on a search by name or measurement (č is found by c too) and a choice of what is measured; the numbers of the states follow it.
- To deploy: build the web.

## 2026-12-30: The answers of a portal for a city: sensors four times faster, all gauges at once (code)

- `/org/{slug}/sensors`: what measures is found first and then asked where it lies, once for a place. The capital with its 14 neighbours (513 places, 2,777 series): 3.6 s before, 0.8 s now, with the same rows. No index and no cache.
- New: `GET /rivers/now?series_id=…` gives for up to 200 series the high-water marks, the newest value and the one two hours or more before. The board of a portal asks this once, in place of two requests for each series.
- To deploy: pull, `jobs restart api`, build the web.

## 2026-12-30: Sensors of a portal that were called silent and are not (code)

- The wells of ARSO: about half of them bring the day before a day after the others. The delay that `completeness/feeds.csv` states (34 h after the end of the day) is no longer replaced by the one learned from the newest value of the whole feed; 73 of 120 wells were called silent for that.
- An archive that is not asked again for newer values (`once` in `feeds.csv`: `arso_meteo`, the rivers of `arso_hydro`) is `off` with the new reason `archive`, not silent, and has no share of the last 30 days.
- To deploy: pull, `jobs restart api`, build the web.

## 2026-12-30: No place for help with ill people, also when only the report calls it that (code and a repair)

- Until now only the live list's own word counted. Now a live row whose incident the yearly report calls help with ill people (same start and municipality) loses its point and the name the list gave it, after every load of the report and of the live list. The same holds for a second row of that call with a corrected start. The municipality stays, as in the report.
- The connector does the same in its own file of the list (`live_events.parquet`) with every poll, by our copy of the report; such rows are marked `cleared` and the loader leaves them out.
- `python -m soca_fm.events ill` counts the rows that are left and writes nothing; `--apply` changes them and keeps only the ids, in `data/repair/ill-places`. Nothing is deleted.
- To deploy, in this order: pull; `python -m soca_fm.events ill`; `python -m soca_fm.events ill --apply`; at once restart the loader, or its old code brings the points back within 15 minutes; after the next poll `python -m soca_fm.events ill` again (all 0).

## 2026-12-30: The least agreed power of a battery by its year: 20 % in 2027, 25 % from 2028 (code, D-200)

- The amendment of the act on the network charge (Uradni list 753/2026, in use from 1 January 2027) raises the least agreed power in block 1 above 43 kW: 15 % of the connection until the end of 2026, 20 % in 2027, 25 % from 2028 on.
- `/battery` and `/battery/solar` have `first_year` and `later`: the cases of each later step. The page reckons every year of the battery with the share of that year, and says the shares and the act among what the calculation stands on.
- One step costs a battery about 1 % of what is left in a year, before upkeep and the purchase.
- To deploy: pull, `jobs restart api`, build the web, then `python -m soca_fm.battery` and, in the evening as usual, `--solar` (it reckons again by itself, as its key has changed). Until they have run, the page shows the old results and does not say the shares.

## 2026-12-30: "What if" in a portal: landslides and wildfire (code)

- New: `/org/<slug>/what-if`, for a portal whose definition has the module `scenarios`: how many buildings, residents (estimate, to the nearest ten) and important facilities stand in the zones of landslides and wildfire by degree, and the share of the buildings beside the neighbours. The sums are those of `GET /exposure`; no scenario is run and no right is new.
- Floods stay with the rivers, and the page links there; only a portal without that dashboard has them here. Where the hazard's map does not cover a municipality, the page says so and shows no zero.
- The page says that there is no calculation of a power outage, and why.
- "Safety and outages" links from the interventions and the accidents to the single events of the newest year counted.
- To deploy: build the web. An admin adds `scenarios` to `modules` in the definition and runs `org set`.

## 2026-12-30: Each intervention once in the portals (code)

- `GET /events` has `once=true`: an intervention of the 112 live list is left out when the yearly report has one with the same start in the same municipality, whatever its kind there, and when the live list has it again with a corrected start. Without it nothing changes.
- The pages of a portal ask so: the first page, the board, the events and the dashboard of safety. An incident that the report calls help to ill people is not shown under the kind of the live list.
- A live one that is not in the report after seven days stays in the list, with "not in the yearly report" in its line.
- To deploy: pull, `jobs restart api`, build the web.

## 2026-12-30: The water of a river: holes in the data are said (code)

- A usual day is made only of days with values in at least 18 hours, and of at least five of them; until then the page says how many there are. When all the sensors sent nothing for six hours or more, the page says from when to when.
- The scale of flow, oxygen and saturation does not go below 0. Where a sensor gives whole numbers only, the page says so and shows no decimals of means.
- To deploy: build the web.

## 2026-12-30: The first page and the board of a portal, looked over with real data (code)

- An official warning counts for a municipality when its region holds the middle of it: in `/events` with `municipality`, and on the maps of a portal. Before, a region that only cut the border counted too, so the pages of a portal did not agree.
- The board stands on the terrain map: OpenStreetMap draws its mountain peaks in the orange of our weather stations. It says what its bars mean and which numbers are with the neighbours.
- First page: the sources of the rivers once, the time of a gauge upstream once, no name of a neighbour that the station's name says already, and at most 12 places to a card until more are asked for.
- Sensors: the table of a place is made when it is opened, for a city with over a thousand measurements.
- To deploy: pull, `jobs restart api`, build the web.

## 2026-12-30: Safety and outages, a dashboard of a portal; times said once (code, D-237)

- New: `GET /org/{slug}/boards/safety` and the page `web/src/org/boards/safety`: what goes on and is announced (official warnings, power cuts, interventions), the interventions of the 112 system by year, kind and month, per 1,000 inhabitants beside the neighbours, the road accidents of the police since 2009, and the earthquakes located there.
- Interventions are counted from the yearly report only, as the live list has the same incidents again; the list of the last 30 days takes the report before its last day and the live list from then on. Rates stand on the last five whole years; a month stands beside the median of the same month in the five years before.
- Help to ill people is only a part of "other", with no line, place or time of its own. Power cuts and official warnings say since when they are collected.
- "Traffic and bicycles" and "Air and noise" say the hour once above the list; a row has its own only when it is another.
- To deploy: pull, `jobs restart api`, build the web. An admin adds `safety` to `boards` in the definition and runs `org set`.

## 2026-12-30: Finding events in a portal (code)

- `/org/<slug>/events`, in the menu of every portal: single events of the municipality, the newest first, by kind and by period, back to the first one on record, with the neighbours when they are switched on. The search stands in the address: `?type=traffic_accident&from=2026-04-01&to=2026-04-30`.
- `/org/<slug>/events/<id>`: one event, with a map where a point is known. "Previous events" on the first page leads to the search.
- Help to ill people is neither asked for nor shown, and has no page. An intervention that both the yearly report and the live list have is shown once, from the report.
- To deploy: build the web.

## 2026-12-30: The sensors, maps and warnings of a portal, looked over with real data (code)

- `/org/{slug}/sensors`: what does not come by one feed while the same quantity comes from the station by another is no lack any more (`off`, reason `elsewhere`). The gauges of ARSO were shown as working in part because their hourly archive is some days behind the live feed.
- The page of the sensors: a place that works is one line, which opens; an owner stands there once and in a few words. The heading is no longer there twice, nor on the two maps.
- The page of the warnings says what our warnings cover, and no longer that no measurement is above a threshold.
- To deploy: pull, `jobs restart api`, build the web.

## 2026-12-30: The hourly series of the 112 live list says what it counts (texts)

- A sentence on the pages of `spin:live:…`, in both languages: it counts what stayed on the list, up to about a third below what the yearly report has later. No value changes.
- To deploy: pull, build the web, `jobs restart api` (the assistant reads the sentence and `semantics.csv`).

## 2026-12-30: The forecasts of a portal say what they mean for high water (code)

- Under the forecast of a gauge: whether its highest value goes above ARSO's first, second or third high-water level, with that level. The places of the municipality come first, those of the neighbours after them with the name of theirs.
- `/forecasts/{group}/series` gives the names of the series in the language asked for (`lang`); they were always English, also on the Slovenian pages.
- To deploy: pull, `jobs restart api`, build the web.

## 2026-12-30: A portal has a page of its warnings (code)

- `/org/<slug>/alerts`, second in the menu of every portal: ARSO's official warnings for it, what the forecasts expect, our open warnings with those of the neighbours under their names, and the past ones. Links to the alerts from within a portal lead there and no longer to the page of the whole country.
- To deploy: build the web.

## 2026-12-30: Traffic and bicycles, a dashboard of a portal (code, D-237)

- New: `GET /org/{slug}/boards/traffic` and the page `web/src/org/boards/traffic`: the road counters in and around the municipality by direction, the newest whole hour against the same hour of such days, the speed against the usual one in free traffic, today beside the usual workday and day off, the free bicycles and docks of every station, roadworks, and the weather on the roads.
- A usual value stands on at least three days of the last 28 and says on how many. An hour in which a lane is missing is left out.
- Restricted sources come only by the rights of who asks, and the answers are not kept in the shared cache.
- To deploy: pull, `jobs restart api`, build the web. An admin adds `traffic` to `boards` in the definition and runs `org set`.

## 2026-12-30: The water of a river, a dashboard of a portal (code)

- `web/src/org/boards/riverWater`: what sensors in a river measure (temperature, oxygen, saturation, pH, redox), what each means, its usual day from the last 14 days, its course beside flow and air temperature, the water temperature at the gauges, and ARSO's laboratory samples over the years. No judgement of the water.
- Shown where the definition of a portal names `river-water` among its `boards` and oxygen is measured in the municipality. What a reader may not see is left out by the API, as everywhere.
- To deploy: build the web; an admin adds `river-water` to `boards` and runs `org set`.

## 2026-12-30: The board of a portal: only the water and what happens have words on the map (code)

- With real data the cards still covered the municipality. Air, weather and roads of its own now stand in a list at the side, "In the municipality now". A power cut planned for later than the next day is not shown as the state of now. The sentence no longer repeats the warnings beside it.
- To deploy: build the web.

## 2026-12-30: Air and noise, a dashboard of a portal (code, D-237)

- New: `GET /org/{slug}/boards/air-noise` and the page `web/src/org/boards/air-noise`: the dust sensors of the municipality beside those of its neighbours and the nearest official station. The last 24 hours, 14 days, the hour of the day, calm air and temperature inversion against the other hours, and the noise by day and night. WHO's and the EU's values for a day are drawn as lines, with the note that small sensors are no official measurement.
- A mean is shown only when enough stands behind it: a day from 18 hours, an hour of the day from 5 days, weekdays from 4 weeks, the heating season from 60 days on each side of it. So the last two are of the official station alone for now, and say so; those of the sensors come by themselves.
- An inversion is taken from ARSO's thermometers with a known height, within 25 km: warmer 100 to 700 m higher up than at the lowest one. It is named as a likely cause.
- Restricted sources come only by the rights of who asks, and the answers are not kept in the shared cache. No model values are used.
- A portal whose dashboards all have no data says that none is there.
- To deploy: pull, `jobs restart api`, build the web. An admin adds `air-noise` to `boards` in the definition and runs `org set`.

## 2026-12-30: The frame for a portal's own dashboards (code, D-237)

- The definition of a portal takes `boards`, the names of dashboards made for portals: `air-noise`, `traffic`, `safety`, `floods`, `river-water`. `/org/<slug>/dashboards` shows each as a card with a sentence that says how it is now, before the general ones. The dashboards themselves come one by one; a name whose dashboard is not there yet is passed over.
- Migration 0045: the column `boards` of `org`.
- To deploy: pull, `alembic upgrade head`, `jobs restart api`, build the web. An admin adds `boards` to the definition and runs `org set`.

## 2026-12-30: The board of a portal: the municipality's own values first (code)

- With 184 real places the first version left the municipality's own gauges without words and wrote old and foreign values instead. Now every gauge and water sensor of its own has its card, further off with a line where its place is crowded; a card may cover the small dots of others.
- Of the neighbours only water, weather and air are drawn. Values older than six hours and wells have no card. One warning of each hazard, the worst.
- The emblem of the municipality stands beside its name.
- In place of the long list of licences there is a link to the portal's page of data and licences.

## 2026-12-30: The first page of a portal: a smaller map with the events beside it (code)

- Beside the map a list: what goes on and is announced, and the events of the last 30 days, with older ones a click away. Pointing at one marks it on the map, a click opens it there. Below it the week by hour.
- One card for the rivers, a line for each gauge or sensor, the municipality's own sensors first and the gauges upstream with the usual travel time below. Dust always with the neighbouring municipalities. The cards leave no holes. The card of the incidents of the last 24 hours is gone.
- The marks of events on the map are smaller and lie under the sensors.
- To deploy: build the web.

## 2026-12-30: The rivers and floods of a municipality, a dashboard of its portal (code)

- `web/src/org/boards/floods`: the gauges from the upper reaches to the lowest one in the municipality as a scheme, with flow, level, ARSO's high-water levels and the usual travel times; the flow of the last seven days and our forecast at every gauge on one axis of time; rain and groundwater; what a 10-, 100- or 500-year flood would reach; the highest daily means on record.
- It reads what the API already has. A portal shows it when its definition names `floods` among its `boards`, where a municipality has gauges with known travel times. No restricted source is read.
- To deploy: build the web.

## 2026-12-30: The board of a portal fills the window, on the normal map (code)

- No menu and no heading, only a way back; always with the neighbouring municipalities. On the site's map every gauge has its flow and level now, whether the water rises, and a colour by ARSO's high-water marks; the gauges upstream come in from the edge. Beside it weather, dust, roads, events and power cuts at their places.
- Above: how it is in one sentence, and ARSO's warnings. At the side: the flow forecast, the last seven days, the sensors that work.
- The drawing of a part of the country, which the first board was made of, is gone.
- To deploy: build the web.

## 2026-12-30: A portal's page of data and licences names only its own sources (code, D-233)

- New: `GET /org/{slug}/sources`, the sources the caller may see that measure something in the municipality or its neighbours, report events there or keep a register of what stands there, and those the portal's pages draw from: official warnings, forecasts for places there, and the map. Each with its owner, licence, what it gives, how many places, and its newest value. What stopped more than two years ago is left out.
- `/org/<slug>/licences` shows that list, those that measure in the municipality first. The page of the whole site is as before.
- To deploy: pull, `jobs restart api`, build the web.

## 2026-12-30: The newest values of a municipality come at once for every quantity (code)

- `/latest?municipality=` took more than 30 s and ended in a 504 for some quantities, among them groundwater and PM10: for every place in the municipality the database read the newest values of all series again. It now takes the series of the quantity first and looks up each by its number.
- Tried on sentinel, reading only: all 93 public quantities for one municipality, for nine and for the largest; the slowest took 1 s. Where the old query ended within 12 s, both gave the same places, series and alert levels.
- To deploy: pull, `jobs restart api`.

## 2026-12-30: No dot outside the municipality on the map of its portal (code)

- A larger area that only reaches into the municipality, such as a region, had its dot outside the border. It is no longer drawn, listed or counted there.
- To deploy: build the web.

## 2026-12-30: The border of a portal's municipality is exact (code)

The pages of a portal drew their municipality to about 30 m and its neighbours to about 300 m, though the register's
borders are stored whole. The portal's answer now gives both, to about 2 m and 5 m; the map of the country is no longer
asked for them. To deploy: `jobs restart api`, build the web.

## 2026-12-30: Places and series within a portal (code)

- `/org/<slug>/entities/<id>` and `/org/<slug>/series/<id>`: the pages of the whole site in the frame of the portal, with their own headings. Every link to a page that the portal has leads to the portal's own; the catalogue is named without a link. The local sensors on the Poljanska Sora are named in Slovenian on the Slovenian pages.
- The pages of the whole site are as they were. To deploy: build the web.

## 2026-12-30: The first page of a portal has the normal map (code)

- In place of the drawing of the board: the map of the site, opened on the municipality, with its border, the ground outside pale, the sensors, warnings and power cuts, and the events of the last seven days as marks. The layers are put away until asked for.
- To deploy: build the web.

## 2026-12-30: A portal is the whole of SOCA-DT, cut to its municipality (code)

- `/org/<slug>` has the usual menu with its own pages and the name and emblem of the organisation beside "SOCA-DT", and no longer the menu of the whole site. The first page begins with the situation board.
- Who has not logged in gets the login on the page itself, the same for every address. The members of an organisation, other than operators and admins, come to their portal from `/` as well.
- The menu of the whole site names no portal, to nobody; "/" is "Slovenia now".
- To deploy: build the web.

## 2026-12-30: The maps of a portal end at the border of the municipality (code)

- `/tiles/…` take `municipality=`: only what lies there, with lines and areas cut at the border, and without the water supply for all but admins. `/events/summary` and `/events/density` take it too.
- The map of objects in a portal draws objects, roads, watercourses and flood zones of the municipality alone. The map of measurements draws fields, the areas of official warnings and the grid of events up to the border, and alerts, power cuts, traffic and road weather only within it; with the neighbours when they are switched on.
- The maps of the whole country are as before.
- To deploy: `jobs restart api`; build the web.

## 2026-12-30: How long high water takes between gauges of the Sora rivers (code, D-235)

- New: `GET /rivers/travel-times`, five pairs of ARSO's gauges, counted once a week by the job `river_travel`, with the newest flow and level at each gauge. `municipality=` gives the pairs whose lower gauge lies there.
- Migration 0044: the table `river_travel`, with counts and hours only.
- To deploy: pull; `alembic upgrade head`; restart the scheduler, so that it knows the new job; `python -m soca_fm.infra travel-times` once; `jobs restart api`; web build.

## 2026-12-30: The sensors of a portal: by state, and in pages (code, D-233)

- `/org/{slug}/sensors` takes `state` (may be repeated), `limit` (at most 1,000 stations, which is also the default) and `cursor`; `next` in the answer leads to the next page. What needs a look comes first: silent, late, partly working. `totals` count the whole area, whatever is asked for.
- An area with up to 1,000 stations gets one answer as before, in the new order.
- To deploy: pull, `jobs restart api`. No migration, no build of the web.

## 2026-12-30: A portal shows the last laboratory samples of the rivers (code)

- A card of its own on the first page: for each place the date of the last sample, five measurements, and the others behind one line. They are no longer missing only because they are not of today, and they do not stand among the values of now.
- To deploy: build the web.

## 2026-12-30: Samples of river quality stand on the day they were taken (code and a repair of stored values)

- `arso_river_quality` and `river_quality` wrote the day of a sample as midnight in Slovenia, which is 22:00 or 23:00 UTC of the day before. Every other value of a day stands at 00:00 UTC of its day (D-004), and pages and daily means go by that: they showed these samples a day too early. Both connectors now use `local_day_label`. The files hold no hour that could be lost: ARSO gives dates only, and in the EEA's tables the hour is 00:00:00 in every row.
- All stored values are affected: 132,270 of 7,102 series and 17,557 of 162 series. Values and flags stay, only the time changes, by one or two hours. No other source of daily values does this. `gie` and `entsog` stand at 05:00 UTC in winter, the true begin of a gas day, and stay.
- `python -m soca_fm.store.river_day_repair`: `check` writes nothing and compares every stored sample with the files; `apply` moves the rows day by day, with the newest values and the span of each series, and then writes both `samples.parquet` anew from the files on disk; `back` undoes it from the copy that `apply` leaves in `data/repair/river-days`. No provider is asked. Loading the new files without the repair would leave every sample twice; the repair refuses to start then.
- To deploy, in this order: pull; `python -m soca_fm.store.river_day_repair check` (must say 132270 and 17557 `to_move`); a backup of the last night must exist; the same with `apply`, not beside the backup, the loader's nightly check or the job of the means; then `python -m soca_fm.store.stale --minutes 180 --rows 1000000000` for the hourly and daily means (what is left the nights do); at the end, when the means are done and a page has been looked at, the news (text in the PR). The copy in `data/repair/river-days` stays until somebody says otherwise. Neither connector is to be run between the pull and `apply`. No migration, no build of the web, no restart.
- The training archive leaves these series out as samples; its first and last days are right after the next weekly judgement.

## 2026-12-30: A portal shows what has sent a value in the last two years (code)

- `/org/{slug}/sensors`, and `/map/sites` and `/latest` with `municipality=`, leave out series whose newest value is more than two years old, and places with no other. The totals and the numbers on the map follow. What has been silent for less stays: finding it is what the page is for.
- The answers for the whole country are as before.
- To deploy: `jobs restart api`; build the web for the two sentences that say it.

## 2026-12-30: Links that stay within a portal (code)

- All links of the application go through `web/src/components/Link.tsx`. Within a portal a link leads to the portal's own page of the same thing, where it has one; everywhere else nothing changes. The linter refuses a link taken from the router.
- No page looks different yet. To deploy: build the web, with the next change.

## 2026-12-30: A portal for an organisation: the water and the town sensors on the first page (code)

- Two cards more: oxygen, temperature, pH and redox potential of the rivers, and temperature, humidity and noise in the towns. Each place with the time of its values and links to the series, the municipality's own places first.
- They read the list of the sensors that the page asks for anyway. Without such a place there is no card; a sample of last year is not shown as now.
- To deploy: build the web.

## 2026-12-30: A portal opens sources in its own area only (code, D-236)

- New key `grants` in the definition of a portal: sources that are not public, open to its members at places and events in its municipality and the neighbours, on every page. A grant on a source, as before, holds for the whole country and is another thing.
- The sensors of a portal: members see the open alerts on data of the neighbours too.
- To deploy: stop the loaders for the migration if one runs for long (it puts triggers on `entity` and `event`), pull, `alembic upgrade head` (0043), `jobs restart api`. No build of the web. Then `python -m soca_fm.auth org set FILE.json` with the list in the file, by an admin.

## 2026-12-30: The portal of an organisation: its situation board (code)

- `/org/<slug>/situation`: the situation board for the municipality alone, with the same rules and marks. The board of the country (`/board`) looks as before.
- The overview, the board and the forecasts show the own municipality only; a switch adds the neighbours, and it holds from page to page.
- To deploy: build the web.

## 2026-12-30: A portal for an organisation: sensors, map, objects (code)

- Three more pages under `/org/<slug>`: the measuring places with what works, is late or silent and who owns them; the map of the measurements and the map of objects, both opened on the municipality, with its border drawn and all around it pale.
- `/map` and `/objects` stay as they were; the portal uses the same pages with an area. What somebody chooses in a portal does not change what they chose there.
- The map of objects in a portal leaves out water sources, water treatment and reservoirs for everybody but admins.
- To deploy: after the first part and the API; build the web.

## 2026-12-30: The portal's sensors with their alerts, and no water supply by municipality (code, D-233)

- `/org/{slug}/sensors` gives members the open alerts on data of the stations in the own municipality. Those of the neighbours, and `/alerts` itself, stay as they were: for operators.
- Answers cut with `municipality=` leave out water sources, water treatment and reservoirs for all but admins.
- To deploy: with the portal (0041), `jobs restart api`. No migration of its own.

## 2026-12-30: A portal for an organisation, first part (code)

- `/org/<slug>`: pages for a municipality, with its name, its emblem and a navigation of its own. The first part has an overview (warnings, rivers, dust, incidents, silent stations), the forecasts for places there, and its dashboards. Only what lies in the municipality or beside it is shown.
- For its members and admins only, as the API says; everybody else is told that there is no such page. Which municipality it is, its neighbours, pages and dashboards are in the database, not in the code.
- To deploy: with the API of the organisations; build the web.

## 2026-12-30: Water of the Poljanska Sora from local sensors (code, D-232)

- New source `sora_quality`: oxygen, water temperature, pH and redox potential of two probes at Zminec, every 10 minutes, and their history from 10 December. Restricted: with a login only.
- New quantity `water_redox` and unit mV.
- The address of the page is a setting, `SOCA_FM_SORA_QUALITY_URL` in `configs/secrets.env`, and is written nowhere in the repository. Without it the job stops with a message that names the setting.
- To deploy: pull, set `SOCA_FM_SORA_QUALITY_URL`, restart the loader **and** the API, only then start the job `sora_quality`, then the job `registry`, then build the web. No migration.

## 2026-12-30: A portal for an organisation: who may open it, and its data (code, D-233)

- New: `/org/{slug}`, `/org/{slug}/emblem` and `/org/{slug}/sensors` in the API. Admins and the members of the portal's group get an answer, everybody else the 404 of a name that does not exist. `/auth/me` lists the portals of the caller. The pages follow in other pull requests.
- `municipality=` (may be repeated) on `/events`, `/alerts`, `/alerts/areas`, `/entities`, `/entities/types`, `/series`, `/latest`, `/map/sites`, `/forecasts/warnings` and the series and curves of a forecast. `/exposure` had it for one and takes several now.
- A portal is written with `python -m soca_fm.auth org set FILE.json`, listed with `org list` and taken away with `org remove SLUG`. The file is not in the repository. The command makes the group when it is missing and gives no rights on sources.
- To deploy: pull, `alembic upgrade head` (0041, a new table), then `jobs restart api`. Build the web when its pages come. The portal itself is set later, by an admin who has its file.

## 2026-12-30: Temperature of the Sora rivers over four days, an early trial (code, D-234)

- New group of forecasts, `water_temperature`: the daily means of today and the next three days at ARSO's gauges Zminec, Vešter and Suha I. Every day at 08:20 UTC, from the last two daily means and ECMWF's air temperature.
- Weather inputs can now be the mean over a step (`how: mean`); a temperature read between two values gave that of midnight.
- `readings_every` says how often a reading comes where the registry does not: without it one reading would have passed for a day.
- To deploy: pull; restart the worker that makes the forecasts; `jobs restart api`; `jobs restart chat`; web build. No migration, nothing to download.

## 2026-12-30: Energy-Charts: a server error counts as no answer (code)

- On 30 December from 15:23 to 15:25 the API answered all six requests of the job with 503. Only no answer, 403 and 429 were noted for the rest of one try a day, so the job would have sent six requests again at every start. Now the first 5xx ends the asking in that run and is noted like the others: the next try is 24 hours later.
- Files already written stay. The next good run asks for what is missing by itself, also for parts that have become full since.
- To deploy: pull, then `jobs resume energy_charts` on 31 December after 15:30: a 503 of the day before was not noted, so that start is the one try of the day. No migration, no build of the web.

## 2026-12-29: A dust sensor must stand apart for a whole day before a warning (code, D-231)

- `neighbour_pm` warned after three hours in a row in which a sensor stood far from the stations near it. With 29 more places that was several warnings a day, mostly in the evening and at night, and nearly all ended by themselves. Now it takes 24 hours in a row. An hour without a value is passed over; one hour back among the others begins the count anew.
- The rule looks back three days instead of two, so that data which come a day or two late are still judged.
- Replay over all values in the database: 106 warnings before, 2 after. The sensor of 20 December that read far too much for weeks would still have been found, 24 hours after it began.
- To deploy: pull, `python -m soca_fm.rules sync`, `jobs restart rules`. No migration, no build of the web. Warnings that are open then stay until the sensor is back among the others.

## 2026-12-29: Groundwater in Styria: one repeat when the server hangs up (code, D-226)

- The publisher's server now and then closes the connection without an answer: known of the round of 05:46 on 29 December, likely of 17:46 and 20:46 the day before. `styria_hydro` asks once more after 10 seconds then, and after a 5xx. Not after a timeout, a refusal or a page instead of data. The rhythm of 3 hours and the rest of 24 hours after a refusal stay.
- One or two missed rounds lose nothing: the file reaches back 36 hours, and the late hours came after about a day when we looked.
- To deploy: pull, restart the job `styria_hydro`. No migration, no build of the web.

## 2026-12-29: The sun and the price: a title that wraps, a sentence without "about as much" (code)

- On a phone the title of the chart of prices was cut off in its unit. The titles of both charts stand above the drawing as text now, and wrap.
- The numbers of that chart are reckoned again from the store, while its sentence was fixed and said that the price falls "about as much" in the neighbouring countries. It says only that it is lower, here and there.
- To deploy: pull, build the web. No migration, no restart.

## 2026-12-29: No warnings of ARSO at places abroad (code)

- The page of a place shows ARSO's official warnings whose area it lies in. The areas are drawn roughly and reach over the border, so a well in Austria showed one. A place whose `attrs.country` is another country than `SI` shows none now, nor do its series. A place without a country is as before.
- To deploy: pull, build the web. No migration, no restart.

## 2026-12-28: The log says why a connection failed (code)

- When a source gave no answer at all, the log said only `ConnectionError`, for a reset, a closed port and a failed name lookup alike. `fetch` now adds the class of the error at the root, as `ConnectionError (ConnectionResetError)`. Names only, never the text of an error, as that can hold the address with its query.
- To deploy: pull. A job shows it after its next restart; no restart is needed for this alone. No migration, no build of the web.

## 2026-12-28: The battery with a solar plant: two texts put right (code)

- The sentence about a better mix for the same money had the wrong order of words in Slovenian. The key of the table said "darker is better", which is not so in the dark theme; it now speaks of a stronger colour. Words only, no number changes.
- To deploy: pull, build the web.

## 2026-12-28: The page of a source names its variables (code, D-058)

- Where a source has two variables of one quantity, as air pressure at the station and reduced to sea level, "Variables over time" showed the publisher's codes (`pressure_msl_hpa`). It shows their names now, in both languages. The code stays where the names do not tell two variables apart, or where there is no Slovenian for one.
- `/catalogue?source=` gives `name` and `name_sl` of each variable.
- To deploy: pull, restart the API, then build the web. No migration.

## 2026-12-28: Cuts for admins: titles with a long dash are read too (code, D-202)

- A title of a notice with an en dash in place of the hyphen did not fit, and the notice was left out. Both are read now.
- To deploy: pull, restart the job `celje_cuts`. No migration, no build of the web. After its next round the log no longer names a missing title.

## 2026-12-28: The page of the battery also with a solar plant (code, D-230)

- A switch on the page of the battery: battery only, or battery with a solar plant. It starts with 200 kW of panels, 1,500 kWh of battery and 130 EUR/kWh. Without the plant the page is as before.
- First the answer, then four steps side by side (panels alone, battery alone, both on two connections, both on one), a table of sizes that says when another mix is better for the same money, the sliders, and what is open.
- Until `python -m soca_fm.battery --solar` has run on the server, the page says that this is not worked out yet.
- To deploy: pull, then build the web. No restart, no migration. Saved dashboards need no change.

## 2026-12-28: Amateur stations of the Soča valley: Ponikve out of analyses, ARSO first in the training data (D-221)

- The owner allowed the use of Tolmin, Veternik, Dolenja Trebuša and Vodil vrh; for the others there is no answer yet. Access does not change: with a login only.
- Ponikve is out of the maps and lists of newest values, of comparisons between places and of the training data. This is our own choice: we do not know how it is set up, and its rain sensor is of a kind whose sums can differ from those of a usual rain gauge. Its pages say so. Values stay.
- Training data: series of `posocje` stand beside a target only after all other sources within reach. It shows after the next weekly run of `training_data judge`.
- To deploy: pull, restart the API, `posocje` and the worker of the helper; then the job `registry` and the web build. No migration.

## 2026-12-28: The log of the cuts for admins says which part of a notice was not found (code, D-202)

- `celje_cuts`: every round left one notice out, and the log did not say why. It now counts how many were without a number, a title of the known form or a time. No word of a notice is written, as before. What is kept does not change.
- To deploy: a pull and a restart of the job `celje_cuts`. No migration, no build of the web.

## 2026-12-28: A lightning file that cannot be read is given up after a day (code)

- `lightning`: a file that came but could not be read in 24 runs is not asked for again. The one of 14 December 02:20 UTC was downloaded three times in every hourly run and would have been until the end of January. Its ten minutes stay missing, never 0; the log says it once. Errors of the connection or the server do not count.
- The runs are counted in `raw/lightning/files/unreadable_<month>.json`. A newer file of the same ten minutes is asked for; to try an old one again, remove its entry there.
- To deploy: a pull and a restart of the job `lightning`. No migration, no build of the web.

## 2026-12-28: Three pairs of river gauges of one name are two places each (registry)

- ARSO has two gauges of one name on two waters in Mlino (3350 Lake Bled, 3370 Natega), Mala Zaka (3342 Mišca, 3343 Krivica) and Podroteja (8351 canal of the Idrijca, 8453 Podroteja). The registry joined each pair, as stations of one name within 500 m are one. The forecast then found two histories for the levels in Mlino and used neither. Three `split` rows in `registry/overrides.csv` part them.
- 3350, 3342 and 8351 keep the entity and its address. 3370, 3343 and 8453 get a new one, and their series move there with all values. Counted on the files of the server: these three places come, no other changes. No entity, series or value is removed.
- To deploy: pull, run the job `registry` once. No migration, no restart, no build of the web.

## 2026-12-28: The page of missing data opens again for operators (code)

- `/alerts/missing` and `/alerts` failed for operators from 25 December, as soon as an alert of rule `gap` was open: it kept the usual number of values under `expected`, where a warning from a forecast keeps what it expects. The API and the Slovenian title of a message now take `expected` only when it is a forecast's, so the alerts already stored work as they are. New `gap` alerts name the number `expected_values`.
- To deploy: a pull, restart `api`, `rules` and `notify`. No migration, no build of the web.

## 2026-12-28: Port of Koper: dust below what the instrument can tell is kept (code, a command for one time)

- `port_koper`: "<" and a number is stored as that number with the flag `below_detection` (D-199, D-211). It was left out as text since 26 December, so the clean hours were missing and the means were too high. Any other text is still left out and logged.
- `python -m soca_fm.ingest._port_koper_limits` adds the values left out to the tables of the finished days, from the pages we kept. It asks the site for nothing and changes no value that is there.
- To deploy: pull, restart the jobs `loader` (it must know the flag first) and `port_koper`. After the next midnight UTC, by hand, once: the command with `--dry` (no day under `days_not_finished` but the running one), then without, not around midnight UTC. The loader takes the changed tables by itself. No migration, no build of the web.

## 2026-12-28: Ten wrong values in ARSO's archive are marked invalid (code, a command for one time)

- `python -m soca_fm.ingest._arso_wrong` marks ten values that came from ARSO like this and cannot be right: six monthly means of the daily maximum in Bled (1948 to 1950, -10.7 to -25.0 °C), two daily cloud covers above 100 % (stations 2214 and 1735) and ARSO's monthly means that contain them. Station, date and value must match; the values stay in the tables, and readers no longer see them. It asks ARSO for nothing.
- Nothing runs by itself. After a pull, by hand, once: first with `--dry` (ten values, none under `not_found`), then without. The loader takes the seven changed tables by itself, and the job `stale_means` makes the hourly and daily means of their months again at night. No migration, no build of the web, no restart.

## 2026-12-28: The daily values of the main weather stations are asked for early in the morning (code)

- The job `arso_meteo_main` asks ARSO between 03:30 and 06:00 UTC instead of 10:00 and 20:00. Around 11:00 local time ARSO's archive answered 502 on four of five days, and the values stood at 22 and 23 December. The number of requests, the pauses and the rules for stopping stay as they are. The first round brings the missing days (D-151).
- To deploy: a pull; the supervisor takes the new hour by itself. A day already asked is not asked again, so the first early round is the next morning.

## 2026-12-26: Temperature and humidity of the station in Idrija are shown (code, D-220)

- `sensware`: the station at the car park in Idrija agreed with ARSO's, 1 km away, in two looks. Its temperature and humidity were in the raw files only and are now stored as series. Access stays as it is: with a login only.
- To deploy: pull, restart the job `sensware` and the API; after the next round of `sensware` run the job `registry`; build the web. The values come with the round after that.

## 2026-12-26: Rain of an amateur station that has nothing else to say is marked invalid (code, a command for one time)

- `python -m soca_fm.ingest._posocje_rain` marks the rain that `posocje` stored from readings in which rain was the only value: a station whose instruments are lost went on sending a rain of 0 and looked dry. It reads the pages we kept and asks the site for nothing. Values and pages stay; a marked value is not shown as the newest value, in charts or in means.
- Nothing runs by itself. By hand, once: after the parser that leaves such rain out is live and the next midnight UTC has passed, first with `--dry`, then without, not around midnight UTC. The loader takes the changed tables by itself.
- To deploy: a pull. No migration, no build of the web, no restart.

## 2026-12-26: No rain from a reading that is empty otherwise (code)

- `posocje`: Vodil vrh went on sending the time of its reading and rain 0, with every other value empty, so that a dead station looked dry. Such a reading gives no rain any more, and the sum remembered from before stays; what the job on the server remembers of Vodil vrh is dropped once by the code. A station with one broken instrument keeps its rain. The same rule in `siwn`, where it has not been seen; `sensware` does not need it.
- The false zeros stored before are not removed by this change.
- To deploy: pull, restart the jobs `posocje` and `siwn`.

## 2026-12-26: Missing data: the daily mean of Lake Cerknica is judged by days only (code)

- The mean level of a day (`soca:cerknica:level:daily`) is written when the day is over but carries its first hour. It shared a feed with the values of every ten minutes, so the last 24 hours showed one value missing for most of each day. It now has a feed of its own, `cerknica_daily` (`feeds.csv`, D-204).
- To deploy: pull, build the web, restart the API. Then once, outside the backup: `python -m soca_fm.completeness night --source arso_hydro --days 400 --again`.

## 2026-12-25: A battery with solar panels: calculation, job and API (code, D-230)

- New job `battery_solar`, every evening at 22:30. It reckons about once a month and when a rule changes, half an hour at low priority; else it ends at once. It uses the prices of Energy-Charts and ARSO's radiation that we hold, and asks nobody for anything.
- New `GET /battery/solar`: a year of the panels alone, the battery alone and both on one connection, by the ratio of the two. The page is to follow; nothing on the site changes yet.
- `/battery` gives the same figures as before.
- To deploy: pull, `jobs restart api`, restart the supervisor for the new job, then once `python -m soca_fm.battery --solar`, not between 19:30 and 21:15 nor beside the backup at night. No migration, no new package.

## 2026-12-25: Groundwater of 21 wells across the border Mura, live (code, D-226)

- New source `styria_hydro`: levels of 21 wells in Austrian Styria, opposite Apače and Gornja Radgona. Public.
- One file of 0.85 MB every three hours (about 7 MB a day); the raw answer is kept, and only new or changed values are stored.
- To deploy: pull, restart the loader **and** the API, only then start the job `styria_hydro`, then the job `registry`, then build the web.

## 2026-12-25: Shared bikes of GORENJSKA.BIKE, live, with a login only (code, D-229)

- New source `gorenjska_bike`: free bikes and free docks at 72 stations in Škofja Loka, Kranj, Domžale, Radovljica, Naklo, Cerklje and Preddvor. Restricted.
- One page every 15 minutes. The single bikes in it are dropped before anything is saved.
- To deploy: pull, restart the loader **and** the API, only then start the job `gorenjska_bike`, then the job `registry`, then build the web.

## 2026-12-25: Weather at ten places across the Croatian border, live (code, D-224)

- New source `dhmz`: temperature, humidity, air pressure and wind by the hour at Parg, Crni Lug, Bosiljevo, Ogulin, Karlovac, Krapina, Varaždin, Štrigova, Rijeka and Opatija. Public.
- One file every half hour, only if it has changed. No history.
- To deploy: pull, restart the loader **and** the API, only then start the job `dhmz`, then the job `registry`, then build the web.

## 2026-12-25: Doubled 112 rows of the first days and an empty evaporation series go (migrations 0039, 0040)

Both removals are permanent and were approved by the user.

- **0039** deletes the 71 live 112 rows without a name that were listed on 25 December and whose incident is also there with its name. It takes the place off two rows whose incident was also listed as help to ill people. It names the rows by their number and stops without any change if not all 71 and 2 are as listed.
- The importer no longer gives a place to a row of an incident with ill people, whenever it began. Before, it kept the rule to incidents from 26 December on, and would have written one of the two places back.
- Rows doubled after the list was made, until the rule against doubled rows starts with incidents of 26 December (UTC), are not touched.
- **0040** removes the series `modis:MOD16A2GF:ljubljana:ET_500m`. All its 830 numbers were NASA's code for "no value". It stops if the series has values in `obs`. The source, its connector and the record of the download stay.
- To deploy, in this order: pull; see that last night's dump is there; stop the loader; while the job `lake` is not running, delete `data\raw\modis_ornl\MOD16A2GF_ljubljana_partial.parquet` and the four files under `data\lake\modis_ornl` (a copy of the raw file, with the same checksum, is in `E:\Backup\soca-fm\data\raw\modis_ornl`); `alembic upgrade head`; start the loader.
- Way back: DEPLOYMENT.md 3.8 for the 112 rows. For the series put the raw file back; the job `lake` registers it again, under a new number.

## 2026-12-25: Notices to the loader keep their order within one tick of the clock (code)

- On Windows the clock moves about every 15 ms. Notices written by one process in the same tick were sorted by their number as text, so number 10 came before 9. The number now has six digits. A test failed now and then because of it.
- No data was affected: among the 37,580 notices on sentinel since the loader started, one pair shared a tick, and it was in the right order.
- To deploy: pull. Running jobs take it over at their next start; there is no hurry.

## 2026-12-25: The short licence under the charts no longer sounds freer than the terms (code)

- Under the charts a licence is cut at the first ";", ":", "(" or comma. For `ovf_soil`, `open_meteo`, `traffic`, `calendar`, `airport_reports` and `elektro_ljubljana` the condition was lost and the free half stayed; `plants_live`, `power_cuts` and `goriva` showed only a name. The condition now comes first. The terms themselves, and who may see what, are unchanged.
- To deploy: pull, then the job `registry` once. No restart of the jobs, no web build.

## 2026-12-25: Soil moisture and temperature across the Hungarian border, with a login only (code, D-225)

- New source `ovf_soil`: Vasszentmihály, 14 km from Slovenia, soil moisture and temperature at 10, 20, 30, 45, 60 and 75 cm, hourly. The station renews about every 6 hours, so values are up to half a day old.
- One request in 15 minutes at most. After the first start it takes three hours until all twelve series are there.
- The terms can be read in two ways, therefore restricted. No history yet.
- To deploy: pull, restart the loader **and** the API, only then start the job `ovf_soil`, then the job `registry`, then build the web.

## 2026-12-25: The nightly check of the loader no longer takes repeated files for lost ones (code)

- `loader_reconcile` ended with exit 1 ("the notice path is broken") for 23 to 44 files. Their notices had come. The files were written again with the same content, and the loader skipped them without noting their new time. Now it notes the time, if the content is really the same.
- No value was missing. The limit of 10 lost files stays.
- To deploy: pull and restart the loader. Files repeated before that are counted once more.

## 2026-12-25: Airport reports: old visibility in whole miles (code)

- Reports that Iowa rebuilt from climate archives give visibility in whole miles: 10 km came as 6 miles and would have been stored as a measured 9.66 km. From 6 miles on it is now "10 km or more", as in the original reports.
- Nothing stored had 9.66 km. One value of 49.89 km (Ljubljana, 2018) becomes 10 km or more when the file of 2018, which is on the server, is read again. No request is needed.
- To deploy: pull, restart the job of `airport_reports`, build the web.

## 2026-12-25: Missing data: imbalances of ENTSO-E are not missing in the other direction (code)

- An imbalance is either up or down in a quarter of an hour, so half of its values looked missing. mFRR prices are absent in some quarters for both directions, probably because none was published (assumed). The two are a feed of their own, judged by the hours in which any value came (`entsoe`, `balancing`). If only the mFRR prices stop, this does not show.
- Lists of complete sources on the page are separated by semicolons, as the names hold commas.
- The mobile station of EIMV in Šoštanj has a Slovenian name.
- To deploy: pull, build the web, restart the API and the job of `eimv`; the registry job then takes over the name. Once, outside the backup: `python -m soca_fm.completeness night --source entsoe --days 400 --again`.

## 2026-12-25: Missing data: what comes once a day is no longer missing by the hour (code)

- `arso_hydro`, `sos112` and `entsoe` are split into feeds by when their values come (`feeds.csv`, new column `keys`; D-204). In the last 24 hours `arso_hydro` showed 99 % missing, `sos112` 67 % and ENTSO-E 50 to 60 %, all of it not due yet.
- By day the opposite: archives had made the guessed delay years long, so of these sources, `eles` and `eea_aq` no gap could show. Now it can.
- About 120 hourly series of wells that ended on 17 December are copies under a wrong name (`gw_level_m_asl`); they are not judged.
- To deploy: pull, build the web, restart the API. Then once, outside the backup: `python -m soca_fm.completeness night --source <source> --days 400 --again` for `arso_hydro`, `sos112` and `entsoe`. Until then these three have no rows by hour or for the last two days, and the last 24 hours take about a day to learn.

## 2026-12-25: The page of missing data names the stations of the new sources (code)

- Rows of a source that is counted by station were told by a code ("sensware: portoroz cacao"). They now have the name of the source and of the place, in both languages. Without a name the code stays.
- `/ops/missing` and `/ops/missing-hours` say `place_name` where all series of a row are at one place that the caller may see.
- To deploy: pull, restart the API, build the web. No job, no migration.

## 2026-12-25: No row of a 112 incident with ill people has a place (code)

- Help to ill people never gets a position. The live list can name an incident otherwise first, or later, and the row under the other name had one. Now no live row of the same start and municipality keeps or gets a place once one of them is help to ill people.
- Only for incidents that began on 26 December 2026 or later.
- To deploy: pull and restart the loader.

## 2026-12-25: An incident of the 112 live list that gets its name later is one event (code)

- The live list often names what happened only some polls after the incident came. The name is part of our id, so the first row stayed beside the new one. Now the row without a name goes when a row with one has the same start and municipality, and the same place if both have one. Rows with two different names both stay, and the yearly report is not touched.
- Only for incidents that began on 26 December 2026 or later. About 70 older ones are still doubled.
- To deploy: pull and restart the loader.

## 2026-12-24: Stations across the border no longer count as Slovenia; Friuli's weather is under "Vreme" (code)

- "Slovenija zdaj" and the maps of a quantity on dashboards: stations up to 10 km across the border stay on the map as dots, but the number of stations, the scale and the ranking are of Slovenia only. In the table the neighbours come after the Slovenian stations, with their country. Dots at the western edge are no longer cut.
- Big map: the pure weather stations of `pc_fvg` are a layer of their own under "Vreme", "Vreme čez mejo (Furlanija)". A gauge that also measures weather stays with the rivers. `/map/sites` says `domain` for a group where it is not that of its source.
- Lists of series sort depths by number: 5 cm before 10 cm.
- To deploy: pull, restart the API, build the web. No job, no migration.

## 2026-12-24: Weather across the Italian border: rain, wind, snow and soil at 97 stations (code, D-223)

- `pc_fvg` has a new feed, `weather`: 97 stations of Friuli Venezia Giulia within 20 km of the border, once an hour. Public, CC BY 4.0, not validated.
- Among them soil moisture and soil temperature at several depths at three stations, and soil moisture at Prosecco.
- To deploy: pull, restart the loader **and** the API, then the job `pc_fvg`, then the job `registry`, then build the web.

## 2026-12-24: Žiri is marked as the middle of the town, and the note on Tolmin names the missing months (code)

- `siwn`: the place Žiri was shown as exact. It is now marked as the middle of the settlement, as the note says.
- Note of `posocje`: there are no monthly reports of Tolmin for March 2021, February 2026 and May 2026.
- `posocje days`: the report of March 2021 is an empty file at the source. An empty report now counts as none and is not tried again at each run.
- To deploy: pull, restart the jobs `siwn` and `posocje`, the download `posocje days` and the API, then the job `registry` and the web build.

## 2026-12-24: The missing part of August 2016 in the outages of lines of ENTSO-E (code)

- For one border August 2016 had more outages than ENTSO-E puts in one answer, and the splitting stopped at a month. Such a month is now asked by halves, down to a day. A day that is refused even so is written to the log as an error, and its hours stay unknown.
- An outage that reaches over a cut counts once, as before.
- The daily run asks the year 2016 once more by itself. If a request fails, the stored year stays and the next run tries again.
- To deploy: pull only, before the evening run.

## 2026-12-24: Weather at twelve amateur stations of the Slovenia Weather Network, with a login only (code, D-222)

- New source `siwn`: Loka pri Mengšu, Rakitna, Stanežiče, Krčevina pri Vurbergu, Deskle, Morsko, Okroglo, Vipava, Senovo, Dobrava pri Konjicah, Daljni Vrh and Žiri. One page every 10 minutes: temperature, dew point, humidity, wind, rain, air pressure.
- Indicative values. The air pressure of four stations and the rain of one did not fit and stay in the raw files.
- To deploy: pull, restart the loader **and** the API, only then start the job `siwn`, then the job `registry`, then build the web.

## 2026-12-24: Late series of the Soča valley and of the towns have their place at once (code)

- The loader stores values every minute, `registry` reads the descriptions every 30 minutes. A series whose first value came between two runs of `registry` stood until the next one as a series of Slovenia, without a period. So did the rain of seven stations of `posocje` and two wind directions.
- `posocje` now describes all series its stations can have from the first round on. `sensware` describes a new series first and stores its values in the next round, which has them again. Other sources are not changed.
- In Slovenian the pressure reduced to sea level now says so, also in ARSO's live data.
- Licence of `posocje`: "not stated" under the charts, as only Tolmin and Veternik state terms. The note says so in both languages.
- To deploy: pull, restart the API and the jobs `posocje` and `sensware`; then the job `registry` and the web build.

## 2026-12-24: Tolmin by day since 2015, and rain of the Soča valley that is not counted twice (code, D-221)

- `posocje days`: daily mean, highest and lowest temperature and rain of Tolmin since February 2015, from the monthly reports of the station. About 140 small files, once, at least 20 seconds apart; then one a month. With a login only, as the whole source.
- Rain of `posocje`: a sum that falls to 0 for a reading and comes back no longer adds the day's rain a second time.
- To deploy: pull, restart the loader and the API, then the job `posocje`; the download starts by itself in its own queue. Then the job `registry` and the web build.

## 2026-12-24: Weather, soil and dust at nine amateur stations of the Soča valley, with a login only (code, D-221)

- New source `posocje`: Tolmin, Kobarid, Srpenica, Dolenja Trebuša, Šentviška Gora, Ponikve, Čadrg, Vodil vrh and Veternik. Readings about every 10 minutes; soil temperature, soil moisture and dust in Tolmin.
- New quantity: soil temperature.
- Indicative values. The air pressure of Dolenja Trebuša did not agree with the other stations and stays in the raw files.
- To deploy: pull, restart the loader **and** the API, only then start the job `posocje`, then the job `registry`, then build the web.

## 2026-12-24: MODIS through ORNL: codes for "no value" are not stored (code)

- `modis_ornl` leaves out numbers outside the valid range of a band. They are codes for water, cloud, towns or no data, and one such code had been stored as evapotranspiration.
- The ranges are from Google Earth Engine's catalogue, GPP from NASA's table as quoted elsewhere. They are to be compared with NASA's own tables before the connector is ever scheduled.
- The connector is in no schedule (D-019). What is stored already is not touched.
- To deploy: pull. No restart, no build.

## 2026-12-24: A sentence on ARSO's daily precipitation (text only)

- The daily precipitation of `arso_meteo` says that its day runs from 7:00 to 7:00 CET: the value of the 5th fell between 7:00 on the 4th and 7:00 on the 5th. No value, time or label changes. The other daily series, snow among them, do not carry it.
- To deploy: pull, restart the API, build the web.

## 2026-12-24: Sentences on the load of Energy-Charts and on the missing days of radiation, and on noise in towns (text only)

- Load, residual load and the renewables' share of load of Energy-Charts say that single hours since 2015 are wrong at the source. These are the hours that D-215 marks. No value and no mark changes.
- The note of `radioaktivnost` says that the dose rate of most stations has gaps between 10 and 18 December 2026, as the source gave no values. It stands where it stood before: at series that began before September 2018.
- The note of `sensware` says that its noise level is not measured by the rules on limit values and is not to be compared with them.
- Corrected in the assistant's lesson `radiation-rain-empty`: the daily run reads the whole current year again, not about two weeks.
- To deploy: pull, restart the API, build the web.

## 2026-12-24: Clear names for the stations of towns (names only, D-220)

- In Slovenian the three noise levels of `sensware` have three names, and the highest wind of the hour is no longer called just wind speed.
- The station in Kranj that had a device's name is "Kranj, Koroška cesta (vzhod)", 36 m east of the other one on that road. Its code and its series stay the same.
- The publisher is the company's name alone, with no English words beside it.
- To deploy: pull, restart the job `sensware` and the API, after the next round of `sensware` run the job `registry`. No web build.

## 2026-12-24: Airport reports say when gusts are given; the catalogue names places across the border (text only)

- The note of `airport_reports` says, in both languages, that wind gusts are given only when they are well above the mean wind.
- The catalogue rows of `pc_fvg` and `geosphere` name their main places, Trieste among them, so that a search finds them. The sea temperatures and wave buoys of `pc_fvg` are counted anew: three each, not two.
- To deploy: build the web.

## 2026-12-24: Dust, weather and noise at 43 stations of towns, with a login only (code, D-220)

- New source `sensware`: stations that towns run on the platform SensWare, among them Kranj, Škofja Loka, Krško, Portorož and Žalec. Hourly, asked every three hours; noise at Portorož every 15 minutes, elsewhere once a day.
- Low-cost sensors, not the official network. What did not agree with ARSO's stations in a first look over two days stays in the raw files.
- To deploy: pull, restart the loader **and** the API, only then start the job `sensware`, then the job `registry`, then build the web.

## 2026-12-24: Training data: series from satellites, by the week and apart from the measured ones (code, D-219)

- The weekly judgement also takes the series of satellites, by the week. Of 8,251 with values 3,760 are in the set, with 1.85 million values. They have their own mark, `origin` = `satellite`, and are in no sum with the measured ones.
- The export, the list and the data card hold them only when asked for: `--satellite`, or `satellite=true` in the API; `--origin satellite` writes them alone. All are `inside`, so the open export does not change.
- API `/training-data`: `origin` (measured, if nothing is said), `origins`, `min_w` and the rule for weeks. Only `origins` tells of both.
- Cloud cover and base of clouds of the airports' reports stay out of the set: a clear hour has no value there, and often one in fog neither.
- The page has a switch at the top, measured or from satellites, each with its count and never a sum. Everything below is about the chosen one. A search without a hit says how many series the other side has.
- The buoy Vida was in the set but hard to find. New: a filter by source, only with sources that the reader may see. Its series have Slovenian names, and its currents tell their depth. These names are made when they are shown; nothing in the registry changes.
- Visitors are told that some series are only for our own use and are seen after a login. Neither names nor numbers are given.
- Migration 0038: the judgement may hold series by the week.
- To deploy: pull; `alembic upgrade head`; `python -m soca_fm.training_data judge` (about two minutes longer than before); `jobs restart api`; web build.

## 2026-12-24: Airport reports: a sentence on the pressure, and cloud cover in fog (code, D-217)

- The four series of pressure say that they are QNH and not to be compared with ARSO's pressure at sea level. The helper's comparisons of places and the newest values leave them out; ARSO's own pressure stays there.
- The source's note now says that cloud cover is often missing in fog too, not only in clear sky. No value is changed.
- To deploy: pull; `jobs restart api`; `jobs restart chat`; web build. No migration. The changed remark on cloud cover reaches the registry with its next run.

## 2026-12-24: Training data: the possible range is taken in the unit of the series (code, D-207)

- The judgement compared values with the range of the quantity, which is in the quantity's unit. A series in another unit (degrees Celsius against kelvin, mA against A, GWh against TWh) could lose good values or keep impossible ones. It now uses the range of its own that such a series has; without one nothing is thrown out.
- Measured on the server without writing: of 2,822 measured series in another unit than their quantity, 7 change. `gie`: 6 series of stocks of liquid gas, 2 of them newly in (the sum of the EU), 4 with more values. `sunseed`: 1, which is left out in any case. None falls out. All are `inside`, so the open export does not change.
- The judgement no longer stops at a series whose hourly and daily means are not computed yet. The next run would have stopped at the 144 series of `nova_gorica_traffic`.
- To deploy: pull; `python -m soca_fm.training_data judge`. No restart, no migration, no web build.

## 2026-12-24: The pages of Tezno's nitrogen dioxide and oxides say when they are doubtful (code)

- The mark `suspect` (D-218) is not shown on the pages. So the two series, their place and the helper's answers now carry a sentence with the two periods.
- To deploy: pull; web build. The helper reads the sentence by itself.

## 2026-12-24: Weather reports of the airports, live (code, D-217)

- New source `airport_reports`, with a login only: temperature, dew point, wind, gusts, pressure, visibility, cloud cover and base of clouds at the airports Ljubljana, Maribor, Portorož and Cerklje. One request every half hour. The series are at the places of ARSO's stations there.
- New quantity `cloud_base_height`.
- To deploy: pull; `jobs restart loader` and `jobs restart api`; then start the job `airport_reports` (new); after its first values are loaded, `jobs restart registry` once; web build. No migration.
- Past years, once and by hand, on the Manager's word: `python -m soca_fm.ingest airport_reports history --start 1973-01-01` (54 requests, at least 18 minutes). The same command goes on where it stopped. The years 1952 to 1972 (21 requests) are decided after a look at the gaps.
- `DEPLOYMENT.md`: what to do after new series of a source of the lake.

## 2026-12-24: What ENTSO-E refuses is not asked again every evening (code)

- Outages of lines in 2016: ENTSO-E refuses one quarter for one border (HTTP 400). The whole year was therefore asked again every evening and never stored. A refused quarter is now asked once by months. What is still refused is left out, without zeros, and the year is stored.
- The log says what ENTSO-E gives as the reason.
- To deploy: pull before the evening run of `entsoe`. The first run asks for 2016 once more; `outage_line_2016` is then stored. No migration, no web build.

## 2026-12-24: Maribor's station Tezno: what is wrong is said, marked and not compared (code, D-218)

- The pages of its temperature and of its dust (PM10) say what is wrong with them. The temperature is no longer in the map and list of newest temperatures, nor in the helper's comparisons of places.
- Nitrogen dioxide and oxides are marked `suspect` in two spans, of September 2022 and of summer 2024. No value changes; the means still hold these hours.
- All four series are out of the training data.
- To deploy: pull; web build; `python -c "from soca_fm.ingest import maribor_air as m; print(m.mark_stored())"` (from the files on disk, no request; it prints four tables, `history_tezno_no2_` and `_nox_` of 20220410 and 20240330; a second run prints none); wait for the load: 5,346 values with flag 2, 2,660 of `no2` and 2,686 of `nox`, no value changed; `jobs restart maribor_air`; `jobs restart api`; `jobs restart chat`. No migration. Then the training data are judged and exported again.

## 2026-12-24: No more alarms from a quarter of an hour that is not complete yet (code, D-216)

- The rules on sudden jumps judge a value when the next one is there (`later` in `rules.csv`). Most of the 155 alerts of the first two days came from the newest value of ELES, which is corrected a little later.
- The text of such an alert names the time of the value. An alert whose value was corrected ends with the reason "value corrected".
- The forecasts of electricity leave the newest quarter of an hour of the same source out.
- To deploy: pull; `python -m soca_fm.rules sync`; `jobs restart rules`; `jobs restart forecast`. No migration, no web build.

## 2026-12-24: Small words on the pages of places and in alerts (code)

- "Data to" of a monthly or yearly series is a day without an hour: "podatki do 1. sep. 2026", no longer "1. sep. 2026, 02:00".
- The page of a place gives the first 500 series. Whole Slovenia has more than 5,000, and its page now says that the others are left out and where they are.
- The Slovenian titles of alerts say "Slovenija", no longer "Slovenia". Only what is shown: the stored title stays English, and open alerts are found by their rule and subject.
- To deploy: pull; `jobs restart api`; `jobs restart notify`; `jobs restart chat`; web build.

## 2026-12-24: The helper names the times of which the rain is not known (code)

- Where a part of the time is missing, the sentence of our server names that part, with the name of the place, and not all the times that are known. Of several known parts the model does not get the outer ends any more: it had written that only a part of the day was known, "from 23:50 to 00:00".
- Series with a Slovenian name of their own have it in the Slovenian answers of the helper too.
- To deploy: pull; `jobs restart chat`. Then `trial --send --only 27b,27c`.

## 2026-12-24: What one has to know of a source stands on the pages of its places (code)

- The note of a source, for example that the values of Maribor's stations are not finally confirmed, stood on the pages of the source and of its series only. Now it stands also on the page of each place, once for each source. Where several sources measure at a place, it says whose values it is about.
- The page of a source says in the language of the page that no licence is stated. What our record says beyond that stays below it, in English.
- The alert that many series of a source jumped at once has a Slovenian title and explanation.
- To deploy: pull; web build.

## 2026-12-24: When the provider of the language model does not answer (code)

- The log of the helper and of the assistant for problems now has the HTTP status or the kind of fault beside our own code, for example "provider (HTTP 429)". No text of the provider, no question and no key.
- The helper tells the person that the provider does not answer just now, and to try again in a minute. Before it said that the answer failed and to ask in another way.
- To deploy: pull; web build; `jobs restart chat` and `jobs restart assist`.

## 2026-12-24: The half-hourly values of ARSO's archive belong to the time before their stamp (code)

- Means, sums, highest and lowest values of `arso:meteo:halfhourly` get the label `period_end` in the registry; until now it said `instant`. The momentary temperature and humidity stay `instant`. No value and no time changes, nor do daily means and forecasts.
- The helper now takes the right values for a part of a day. How we know it stands in the text of `ingest/arso_meteo.py`.
- To deploy: pull; `jobs restart registry`; `jobs restart chat`. No migration, no web build.

## 2026-12-24: The helper says how much rain fell, by hours and days (code)

- ARSO's live stations give the rain since 06 or 18 UTC. The helper now computes from it what fell in the hours or days asked about: the differences of the readings, cut where the total begins anew. A reading that is missing between two others loses nothing.
- Checked on 24 December at all 100 stations, readings from 21 December on: the total falls only at these two hours. A station whose total falls at another time is not used, and the answer says so.
- Where a reading at an edge or a restart is missing, the answer says "at least" and names the times that are known. 0 mm is said only when the whole time is known.
- For this series there is no mean, lowest or highest value any more. The rain of the last interval (`rr_val`) is marked for the model as not fit for amounts.
- For one whole day ARSO's own daily amount is given beside it where it is there, with its hours (7 to 7).
- To deploy: pull; `jobs restart chat`. Then `trial --send --only 27a,27b,27c`.

## 2026-12-24: Series that have ended say to when they have data (code)

- On the page of a place and of a series, a series without a current value says "data to 1 Apr 2026, 10:15" instead of "No data", for example the published counts of traffic in Nova Gorica.
- Where our records name no licence, the credit under the data and the catalogue say so in the language of the page. Before, a Slovenian page read "licenca None stated".
- Kredarica: the time since when live values are missing is written with a short month, as elsewhere, which also mends its Slovenian grammar.
- To deploy: pull; web build.

## 2026-12-24: Wrong hours in the load of Energy-Charts are marked and left out of two pages (code, D-215)

- 39 hours whose load is wrong at the source are marked `suspect` (load, residual load, renewables' share of load). No value changes.
- The pages of the network charge and of sun, water and price leave them out and say so; their numbers were counted again.
- To deploy: pull; `python -c "from soca_fm.ingest import energy_charts as e; print(e.mark_stored())"` (from the files on disk, no request; it prints the tables it wrote); wait for the load; `jobs restart api`; web build. No migration.

## 2026-12-24: The answer of the helper names the hours it is about (code)

- The hours of a part of a day may be written with a point too ("med 22.00 in 6.00"); that went back to the model as a number from nowhere, and it left the hours out.
- Where the words of the model do not name the hours, our server adds the line "Hours: from ... to ...".
- To deploy: pull; `jobs restart chat`. Then `trial --send --only 26b`.

## 2026-12-24: The helper can read a part of a day (code)

- Analyses of the helper take hours, for one night, one morning or the time between two hours, in local time, also over midnight and on the days when the clock changes. Which value belongs to an hour follows the time stamp of its series, the beginning or the end of the interval.
- Said are the number of values and how many there should be; without values "no values", never 0. A total only of amounts and of what was counted in each interval. A series of daily values has no hours, and the helper says so.
- A question about a part of a day that the model answers from results over whole days goes back to it, and in the end our server's own words are shown.
- With the note of our pages the model is told, beside the note itself, not to write it again.
- To deploy: pull; `jobs restart chat`. Then `trial --send --only 26b,27a`.

## 2026-12-24: Air in Maribor, live (code, D-213)

- New source `maribor_air`, with a login only: hourly dust, ozone, nitrogen oxides and temperature at NLZOH's station Tezno, and ozone at Pohorje. Two requests an hour, eight more once a day.
- To deploy: pull; start the job `maribor_air` (new); after its first values `jobs restart loader`, wait for the load; `jobs restart registry` once; `jobs restart api`; web build. No migration.
- After some hours of right live values, once and by hand: `python -m soca_fm.ingest maribor_air history` (about 110 requests, 20 minutes or more). The same command goes on where it stopped.

## 2026-12-24: What passed the counters of Nova Gorica at night, public (code)

- The published set of Nova Gorica has a count for the dark, when the camera does not tell cars, bicycles and people apart. It is taken over as a series of its own for each counter, so that a visitor sees that the road was not empty. The files of Ljubljana get it only if they have the same column.
- The town of its counters is written "Nova Gorica" everywhere; the files write it in three ways.
- To deploy: pull; `python -m soca_fm.ingest published --convert --datasets telraam_nova_gorica --force` (from the file on disk, no download); wait for the load; `jobs restart registry`; `jobs restart api`; `jobs restart chat`; web build.

## 2026-12-24: Public places keep the words of public sources (code, D-214)

- A source that needs a login no longer changes the name, position, height or attributes of a place that everybody sees. Three counters in Nova Gorica had got other names on 24 December 2026; the next run of the registry gives them back.
- To deploy: pull; `jobs restart loader`; `jobs restart registry`; no migration, no web build.

## 2026-12-24: Two questions on traffic at night for the trial of the helper (code)

- 26a asks for last night, which the counter in Ljubljana does not have, 26b for a night of December 2020, which it has. Neither may be answered with an empty road.
- To deploy: pull. Then `trial --send --only 26a,26b`.

## 2026-12-24: The helper says what our pages say of the data (code)

- Below an answer of the helper that rests on a source or a set with a note on our pages, our server puts that note, for example that camera counters cannot tell kinds apart in the dark. The model gets the note of public data as a hint and may not say the opposite; of closed data it is told nothing.
- More than two notes: two in whole, for the others the names of the sources with links to their pages.
- The texts stay in one place, the web application's `sourceNote`; which series they are about is now in `web/src/sourceNotes.json`, which the pages and the helper both read.
- The note of `eea_aq` is about values before 2005: it no longer stands on the page of a series that began later.
- To deploy: pull; web build; `jobs restart chat`.

## 2026-12-24: The camera counters of traffic say that they do not see kinds in the dark (code)

- The published counts of Telraam in Ljubljana and Nova Gorica are 0 for most hours of darkness. Seen in both sets: in summer the hours without cars are those from about 21:00 to 5:00, in December from about 17:00 to 7:00. Our series did not say so; by its description the file of Nova Gorica also counts the night, which was not taken over.
- A sentence about it now stands under each such series and on the page of each such counter, and in the catalogue. No value was changed.
- To deploy: pull; web build.

## 2026-12-24: Traffic in Nova Gorica by the hour, to 20 December 2026, D-212 (code)

- New source `nova_gorica_traffic`, restricted: 24 Telraam counters, hours from 15 May 2025 to 20 December 2026, 144 series, about 1.6 million values. Not live, no job.
- The hours are the sums of the quarters that we hold to April, checked on 6,648 hourly counts of five counters.
- Backup: also `nova_gorica_traffic`, and of `pis_permits` the small weekly counts. The list can name files by a pattern now.
- To deploy: pull; put the 24 files into `raw/nova_gorica_traffic/files/` as `<segment>.csv`, so that nothing is fetched twice; `python -m soca_fm.ingest nova_gorica_traffic hours`; `jobs restart loader`, wait for the load; `jobs restart registry`; `jobs restart api`; web build. No migration.

## 2026-12-24: A published data set has a licence of its own, and the backup takes seven more live sources, D-207 (code)

- The export of the training data took all sets of `published` as free to pass on. The traffic in Nova Gorica is not certain to be: its Zenodo record says CC BY 4.0 in the licence field and CC BY-NC 4.0 in the description. The stricter one counts until the author answers. Its series leave the clean export and may still be learned from in-house. On the site nothing changes, it stays public with credit.
- `configs/corpus/v1.yaml` names the licence of each published set; one that is not named is not used. The data card lists each set with its own licence and how to cite it.
- The catalogue said "hourly" of this set; its values are for 15 minutes.
- Backup: `port_koper`, `eimv`, `bike_share`, `lpt_parking`, `ehyd`, `pc_fvg` and `icon_eu` are now in the weekly and the off-site copy. Their providers give only the present, a day (`icon_eu`), or no bulk download (`pc_fvg`), so what is lost cannot be asked for again.
- To deploy: pull; `python -m soca_fm.ingest published --convert --datasets telraam_nova_gorica --force` (reads the file on disk, no download; it writes the licence into the series); `jobs restart registry`; `jobs restart api`; judge the training data anew, or wait for its next run. No migration, no web build. A clean export written before this holds the series of Nova Gorica: write it again.

## 2026-12-24: Ozone of the EEA measured by the newer reference is valid (code)

- The EEA marks ozone with validity 4 since 2026: valid, measured by the reference of 2019 (CCQM.O3.2019). The loader did not know the code and gave these values the flag "other". It now reads 4 as valid; preliminary only where the EEA's field for verification says so. All other codes in our files of the EEA are known.
- No number changes. Means, rules, forecasts and pages leave out only invalid values, and these never were; so nothing has to be computed, trained or judged again.
- To deploy: pull, `jobs restart loader`. Then the flags already stored, from our own files, with no request to the EEA: `python -m soca_fm.store.loader flags` with `--file raw/eea_aq/<name>.parquet` for each of the 11 tables `E2a_*_00007_*`. Expected on the files of 24 December: 63,949 values; a second run changes 0. About 16 seconds a table in the test. Not beside the backup, the loader's nightly check or `stale_means`.
- The months of 2026 count as changed for the means by this, though no mean changes: best done before a round of the means that is due anyway. Left alone, the next weekly file (31 December) sets the flags itself.
- No migration, no web build.

## 2026-12-24: The page of missing data lists the stations that are silent, D-204 (code)

- New at the top of the page, for operators: "Silent stations", the official live stations without any value for more than a day, with since when and for how long. Also those that are silent for longer than the seven days after which the alerts give up, and those too new for us to know what is usual. A feed that is silent as a whole is one line. After ten lines the rest is folded away.
- For ARSO's weather and river stations it says whether the station is missing in ARSO's own files of the last day, or is there without new values. For all others the reason is not known, and nothing is said.
- New: `GET /api/v1/ops/silent-stations`. No new alerts. An alert that ends after seven silent days now has the reason "still silent, see missing data" instead of "given up".
- To deploy: pull; `jobs restart api`; web build; the alerts take the new reason with their next run. No migration.

## 2026-12-24: The helper says what the site may show, D-209 (code)

- Of objects such as hospitals the helper said "none is open to you", which can be read as shut. It now says "This site has no hospital near ... that it may show you", and of a count or the nearest "of those that this site may show you", in both languages. It gives no advice on where to go.
- In Slovenian alerts are "opozorila te strani", not "tega mesta".
- To deploy: pull, `jobs restart chat`. No migration, no build of the web.

## 2026-12-24: Slovenian names of series also on the pages of places and series and on the map (code)

- The API gives `name_sl` beside the English `name` of a series, where `registry/series_names.py` has one.
- On Slovenian pages a series has that name. Where there is none it has the name of its quantity, with the English name beside it, since it tells apart two series of one quantity. The catalogue does the same.
- A chart with a single value shows some hours round it, or days where the values are daily. It drew years before, as for a source on its first day.
- To deploy: pull; `jobs restart api`; web build. No migration.

## 2026-12-24: A closed station no longer closes the public one beside it, D-208 (code)

- EIMV's station in Velenje (with a login only) was taken for the public station of the EEA at the same spot, so visitors lost that place, 2588, and its two series stood without one. Stations whose provider's terms close them are no longer merged with public ones; restricted and internal ones not with each other either.
- To deploy: pull, `jobs restart registry` once; nothing by hand. The run makes one new place (EIMV's Velenje) and 2588 is public again under its number. No other place changes its class. No migration.

## 2026-12-24: What the trial of the helper showed is mended, D-209 (code)

- When no object of a type is open to the person asking, the answer says so, in the same words whether there are none or only some that are not open. Before, it said that the register has none. A count or a nearest object is of those open to the person, and says it.
- The overview of how good our forecasts are has the farthest range beside the first hours, where they are best. The hours may now stand in the words.
- Missing data: the time counted over (the last 24 hours, 31 days or 12 months) is said, and who is not an operator is told that there is no overview, not that nothing was found. Power plants: for how many the power is known.
- Own dashboards: at most 12 links, then how many more there are. The trial keeps their titles on the server, as it does closed values.
- To deploy: pull, `jobs restart chat`. No migration, no build of the web.

## 2026-12-24: The helper tells operators how the system runs, and finds one's own dashboards, D-209 (code)

- "Do all jobs run?" is answered for operators from the records behind the page Operations: how many jobs and downloads run or are in trouble, the open problems, and for one job its state and last good run. The language model gets the names of these numbers and nothing else, not even whether a job of the asked name exists.
- Dashboards that are not public but open to the person asking are added to the answer as links by our server. The language model is not told of them.
- To deploy: pull, build the web, `jobs restart chat`. No migration.

## 2026-12-24: Noise and dust in the port of Koper, live, D-211 (code)

- New source `port_koper`, with a login only: noise at three meters inside the port, and dust of a kind that is not stated. The sea on the same page is kept raw only, as the time of its values is not clear. One page every 15 minutes, raw values, no positions, no history.
- Two new quantities: noise level, and dust in the air of no stated kind (not PM10).
- The rest of 24 hours after a refusal is now shared code (`ingest/_resting.py`), used by `eimv` too, with the same behaviour.
- To deploy: pull; the supervisor starts the job `port_koper` (do not start it by hand); `jobs restart eimv`; `jobs restart loader`, wait for the first load of `port_koper`, then `jobs restart registry` once and `jobs restart api`; web build for the names. No migration.

## 2026-12-24: The helper tells how good our forecasts are, D-209 (code)

- "How reliable are your forecasts?" is answered with the numbers of the page of forecasts: the usual error by how far ahead, and how much smaller it is than that of a simple method, from trials on history and over the series the person may see. Where some of these are closed, the language model gets the names of the results and no value.
- To deploy: pull, build the web, `jobs restart chat`. No migration.

## 2026-12-24: The helper tells the results of saved scenarios, D-209 (code)

- "What did the last scenario show?" is answered for people with internal data, as the page of scenarios is: the totals of the newest finished run, with its limits below. It starts none and changes none.
- The language model gets the kind of the scenario and the names of its results, never the title or a value, and it is told which words the kind of claim allows.
- To deploy: pull, build the web, `jobs restart chat`. No migration.

## 2026-12-24: River quality: the file of 2025 can be read, D-206 (code)

- ARSO's file of 2025 calls the station "Merilno mesto", not "Ime postaje", so the load of #408 left the year out. The reader knows both.
- 2025 writes five units with the charge of the ion (mg NH4+/l for mg NH4/l) and corrects the name of station 6060 to Grušovlje; both are known, and nothing is converted.
- What is not understood still keeps a year out, but all of it is named at once, with counts. New: 2025 also stays out if a station number has another name than before, or stands more than about 1 km from where it was.
- A stored file that could not be read before is read again by the next run, without asking ARSO.
- To deploy: pull; first dry, nothing is written: `python -c "import logging; logging.basicConfig(level=20); from soca_fm.ingest import arso_river_quality as a; d, m = a.build(); print(len(d), len(m), d.timestamp.max())"`. If 2025 is in and the warnings are fine: `python -m soca_fm.ingest arso_river_quality archive` (no request), then the registry, `jobs restart api` and the web build that #408 waits for. No migration.

## 2026-12-24: One rule for the names of all small plants (code)

- What held for small hydropower plants now holds for solar, wind, biogas and the other small ones from OpenStreetMap: a name is kept when it begins with a settlement or a stream nearby, or is that of a company, a public body or a plant of our table. Else the plant is called after its kind and settlement.
- To deploy: pull, then `python -m soca_fm.infra plants --again`. No migration, no build of the web.

## 2026-12-24: The helper knows the objects of the registers, D-209 (code)

- It counts and names what there is: hospitals, bridges, power plants with their power, areas of water supply and all other types of the registers, in the whole country, within a municipality, or around a place with the distance. Of buildings it gives sums by use only.
- Of a type in which some object is not public, the numbers and names go to the page only, wherever the question was about.
- A small plant can be called after its owner. Where our import did not check the name, the helper says what it is and in which municipality instead, and a search for such a name finds nothing.
- To deploy: pull, build the web, `jobs restart chat`. No migration.

## 2026-12-24: A single download of history can be paused (code)

- `jobs pause "<command>"` and `jobs resume "<command>"` hold and free one download, by its command as `jobs status` shows it or by its job name (`dl_…`). Until now only all of them could be paused together. The pause is a file, so it outlives a restart and a deployment; neither the queue nor a failed run before it starts such a download, and resuming `downloads` leaves it paused. The others of its queue go on.
- A name that is not known is refused, and nothing is done. Before, such a pause was accepted and held nothing.
- The pages say "paused by us" in place of "paused".
- To deploy: pull; `jobs reload`; build of the web. No migration. No download starts by it: what is paused stays paused.

## 2026-12-24: The helper knows the alerts and the missing data, D-209 (code)

- "How many alerts are open, and which is the gravest?" is answered with the rights of the person, by the query of the page of alerts. It says that these are alerts of this site and not the official warnings, and concludes nothing about safety.
- "Which data are missing, and why?" is answered for operators and admins, as that page is theirs: the share, the worst source or place, and the reason where our records prove one. Others are led to the gaps of a single series.
- To the language model go only alerts that anybody can see, and only for a person who has no further rights. For everybody else it gets the names of the results, the same ones whether something closed is among them or not.
- To deploy: pull, build the web, `jobs restart chat`. No migration.

## 2026-12-24: River quality from ARSO: 2025, and the original files for visitors too, D-206 (code)

- The file of 2025 is added. The counts in D-206 are now those of the corrected files, and 21 places are shared with `river_quality`, not 24.
- The page of the licences links to ARSO's original files, as the page of the source needs a login.
- To deploy: pull; `python -m soca_fm.ingest arso_river_quality archive` (at most 3 requests: robots.txt, the file, and the page of 2025 if the address is gone). Only if it loads 2025 without a warning: `python -m soca_fm.registry sync`, `jobs restart api`, web build. No migration. (For the first load of such a source: `jobs restart loader` before the first file, when `store/flags.py` changed.)

## 2026-12-24: Web pages without terms for programs are asked once, not six times, when they refuse (code)

- Our usual session repeats a 429 and a 5xx up to five times. Thirteen connectors that read web pages or feeds whose owners promise nothing now use one of its own: one repeat after 10 seconds for a 5xx or a lost connection, none for a 429, after which the run asks that site for nothing more. They are borzen, celje_cuts, eles, eles_slovenija, goriva_si, lpt_parking, nib_buoy, plants_live, police_accidents, power_cuts, radioaktivnost, sos112 and zzzs_rizddz. Open data services with an API stay as they were.
- To deploy: pull; `jobs restart lpt_parking`. The other jobs start anew by themselves. No migration.

## 2026-12-24: Training data: names one can tell apart, and gas storage stays here, D-207 (code)

- After the first look at the live page. Each series now stands with its place first, then what is measured, in Slovenian also where the source gives an English name (`registry/series_names.py`; where there is no translation, the name of the quantity, with the English one only if it alone tells two series of a place apart). Sources have their short names from `registry/plain.csv`. The alerts use the same table and gain by it.
- The longest first meant old rivers that ended long ago; now those with all three parts come first. A series that ended before the axis begins says until when it had values. "Usable years" is now "longest piece", as it stood beside larger sums of all pieces.
- `gie` and `sensor_community` are `inside` in `configs/corpus/v1.yaml`: the site keeps them behind the grant, so they are no part of the export that may be passed on. Expected on the page: 30 series fewer that may be passed on (gas storage), the total stays.
- To deploy: pull, `jobs restart api`, web build. No migration; no new judgement is needed, as licences are read at each request.

## 2026-12-24: Sources and quantities have Slovenian names on the Slovenian pages (code)

- The API gives the title of a source in the language asked for (`lang` or `Accept-Language`, as for quantities): in Slovenian the name from `registry/plain.csv`, in English the title of the registry as before.
- Catalogue and page of a source, in Slovenian: a series is listed under the Slovenian name of its quantity, and the registry's own name stands below it in English, since it tells apart two series of one quantity.
- The strips of a source's variables carry the name of the quantity instead of the provider's code, in both languages; the code is in the tooltip. Where a source has several variables of one quantity the code stays.
- To deploy: pull; `jobs restart api`; web build. No migration.

## 2026-12-24: The helper's histogram reads better, and closed answers of a trial can be checked, D-209 (code)

- Few values far from all others share one bar at the end ("below -10") in place of a row of empty bars. Below the bars stands only where each begins, and the labels no longer run into each other.
- One sentence of ours points to the picture, in correct Slovenian. The helper no longer says that a licence is not given; the box below has it.
- A trial keeps its whole answers over closed data, with the values, in `data/chat_closed/` on the machine where it ran: one file per trial, for its account only, in no backup, deleted after 7 days. Until now nobody could check the values in them.
- To deploy: pull, build the web, `jobs restart chat`. No migration.

## 2026-12-24: An alert on an impossible value ends when the value is marked invalid, also after its time moved (code)

- An open alert "value outside the valid range" skipped a newest value older than the one it had seen last. When the times of a feed are put right, or a value is taken back, that is the only value there is, and the alert stayed open for four days. Now the newest value there is decides.
- Such an alert says why it ended: "value marked invalid".
- To deploy: pull; restart the job of the rules (`jobs restart rules`). The alerts end by themselves with its next round; nothing is changed by hand. No migration, no build of the web.

## 2026-12-24: EIMV's stations live: air, weather and the river Paka, D-208 (code)

- New source `eimv`, with a login only: hourly air at 15 stations, ten round the Šoštanj power plant, and weather at the same ones; temperature, level, turbidity and pH of the Paka at Šoštanj. Raw values.
- Seven new quantities, among them toluene, xylenes and PM1.
- To deploy: pull; the supervisor starts the job `eimv` (do not start it by hand); `jobs restart loader`, wait for the first load of `eimv`, then `jobs restart registry` once and `jobs restart api`; web build for the names. No migration.

## 2026-12-24: Two answers of the helper that were not right, D-209 (code)

- Read after the trial with the rights of the person: 23 of 25 answers right, one half right, one wrong. Of the seven over closed data the words were read, not the values.
- Asked which source has traffic counts, the helper said that none is open, though the tables of SURS are. A second quantity it looked for has only closed series, and the "no restrictions" of the licence was taken for a word about closed data.
- Somebody without rights was told that dew points are not measured now. Where only models or forecasts of a quantity are open to a person, it now says that no measured series is open to them.
- To deploy: pull, `jobs restart chat`. No migration, no build of the web.

## 2026-12-24: What the assistant for problems knows: four lessons corrected, seven new, D-203 (code)

- Corrected: long zeros of ENTSO-E, missing means, ARSO's archive (that outage is over, and a run outside 10 to 20 UTC proves nothing) and the feeds of NAP that answered 404.
- New: GitHub that does not answer, seconds without the site, a job started before its migration, the loader with a package brought in by hand, the large log of the database, an address that has moved, a list of stations that is refused.
- To deploy: pull; `jobs restart assist`. No migration, no build of the web.

## 2026-12-24: The helper reaches all that the person may see, and names its model, D-209 (code)

- Asked by an admin for the range of the measured dew points, the helper said that it could only use public data. Every tool now searches with the rights of the person who asks, over series of every kind, also forecasts, and over events.
- No value that is not public goes to the model, as before. It now writes the whole answer with place holders and our server puts the values and names in.
- New tool `distribution`: range, quarters, number of places and a histogram of the newest values, or of those at a chosen time.
- The panel says which model answers, from the setting; the helper says the same when asked.
- The trial has up to seven new questions: the two of the owner word for word, the first also as somebody without rights, the model's name, and up to three over closed sources as admin. `python -m soca_fm.chat tool NAME JSON --admin` shows what the model would be told when an admin asks; it sends nothing.
- To deploy: pull, web build, `jobs restart api`, `jobs restart chat`. No migration.

## 2026-12-24: Training data: which series are good enough to learn from, D-207 (code)

- New dashboard "Training data" for people who are logged in. In front the series one can use, by field, with their years and values, in three groups: enough for learning, tuning and testing; shorter; only to learn from. The least length and the years of the test can be chosen, and all counts follow. Below, every series with a strip of its years and the reason if it is left out, and series with what goes beside them on one line of time.
- What can be taken: the list and a data card for the choice made, and the command that writes the values on the server. Only what may be passed on, unless asked for by those who may see the rest.
- New tables (migration 0037), new job `training_data`, once a week at 05:00, which reads the hourly and daily means and judges every series by `configs/corpus/v1.yaml`. Until its first run the dashboard says that there is nothing to show.
- To deploy: pull; `alembic upgrade head`; `jobs restart api`; start the job `training_data`; web build; load the dashboards. Then the first judgement once by hand.

## 2026-12-24: River quality from ARSO: the corrected files, and links only to what we got, D-206 (code)

- The first fetch ended at once: ARSO has replaced the file of 2015, and the old address is gone. The addresses are now those on ARSO's pages of 2026, where 2015 to 2019 are corrected files. Where one is gone, the page of that year is read for the present one, a year without a file is left out, and a run makes at most 12 requests.
- The page of the source linked to files we did not have. It now links only to those we got, with the day.
- To deploy: pull; `jobs restart api`; web build; `python -m soca_fm.registry sync`. No migration. Then once by hand on sentinel, when it is agreed: `python -m soca_fm.ingest arso_river_quality archive`, and after it `python -m soca_fm.registry sync`, which brings the links.

## 2026-12-24: Road weather readings that cannot be right are marked invalid, D-210 (code)

- Asked by the owner. In the three road weather feeds of NAP an air temperature outside -50 to 50 °C and a dew point outside -60 to 35 °C are marked `invalid` when they arrive. Marked values stay in the store and are not shown as the newest value, in charts or in means.
- A separate rule marks a relative humidity that has been exactly 0 % at every reading for seven days. 0 % for some hours or days stays valid, and so does the first other reading after a long spell.
- To deploy: pull; `jobs restart nap`; `python -m soca_fm.ingest._nap_checks --dry`, then without `--dry` (not around midnight UTC): it marks the impossible temperatures of the finished days, and the loader takes the changed tables by itself. Run it once more from 26 December on, when our archive of these feeds is more than a week long: only then can it hold a full spell. No migration, no build of the web.

## 2026-12-24: Water quality of rivers from ARSO's own files, 2015 to 2024, D-206 (code)

- New source `arso_river_quality`, public: 17 quantities at 431 places, 6,449 series, 114,798 values. Values and units as in ARSO's files (CC BY-ND 4.0). History, not live.
- To deploy: pull; `python -m soca_fm.registry sync`; `jobs restart api`; web build. No migration. Then, when it is agreed, once by hand on sentinel: `python -m soca_fm.ingest arso_river_quality archive`. It asks ARSO for its robots.txt and ten files, once each, through the shared gate. No queue does it.

## 2026-12-24: The helper says no more of closed data than the site does, D-205 (code)

- Asked for something of which nothing is open to the person, the model made "the site also holds such data that are not open" of a general sentence of ours. It no longer gets that sentence: our server adds it below the answer, the same each time, whether there is such data or not. Words of the model that hint at closed data go back to it, and are not used if they come again.
- The share of the usual is no longer given ("155% times the usual"): the value, the usual and the difference are. The number of gaps is called so, as it was taken for a number of missing values.
- To deploy: pull, `jobs restart chat`. No migration, no build of the web.

## 2026-12-24: Italian buoys are in the sea, and the helper ranks no water levels, D-205 (code)

- `pc_fvg`: the buoy Mambo 1 off Trieste and the gauge Porto Buso at the lagoon had the kind of a river gauge. They are "sea" now, as are six more buoys and gauges of its list, none of which sent a water level or temperature when we looked. The temperature of such a station is a sea temperature. No key of a series changes.
- The helper called Mambo 1 the warmest river. A station whose source does not name its water is now said to be of unknown water.
- Levels of water are not ranked, as each gauge has a zero of its own; the helper says so and offers the discharge, or one place against its own past.
- To deploy: pull, `registry sync --source pc_fvg --force`, `jobs restart pc_fvg`, `jobs restart chat`. No migration, no build of the web.

## 2026-12-24: The helper on the pages after its second trial, D-205 (code)

- The second trial (26 questions, 0.03 USD) had no wrong answer; the helper is switched on since 02:36. High effort took twice the time and was no better, so it stays low.
- "Than usual" is now the same days of all other years, with their number, the highest and the lowest of them. Before, a November was compared with the means of other months.
- One tool compares the newest values of a quantity at all public places, for "which river is the warmest now". It took eight rounds before. Rivers, lakes, springs, groundwater and the sea are kept apart, as in winter the wells are warmer than every river.
- Days such as 2026-12-23 for yesterday and times such as "ob 01.00" may stand in the words; two honest answers were lost over them. A fault in the last round can be put right once.
- When there is no value to give, our own words say so in place of "This is what I found". What was tried beside the answer is no longer shown below it.
- When nothing of a quantity is open to the person, that is said at once, in the same words whether there is none or only closed data.
- A series that stops has no gap at its end; it is said since when there are no values.
- In Slovenian the series have Slovenian names, with the English one beside it only where a place has several of a kind. The axis has °C in place of Cel, licences have their short name, and one day is "1 day".
- To deploy: pull, `jobs restart chat`, `jobs restart api`, build the web. No migration.

## 2026-12-24: The assistant for problems says things in plainer words, D-203 (code)

- Rules of alerts are called by their name, in Slovenian and in English, on the page, in mails and in what the assistant writes; before, it was their code. "About 0 minutes" is now "less than a minute".
- When a problem has lasted more than twice as long as such problems mostly did, and more than 15 minutes, the page and the assistant say so.
- A similar case that was still open when the problem began is told to the model as open; before, how it ended could have been told too early. This concerns only the comparison with past cases.
- `assist compare` and the journal say why an answer could not be used, for example that it was cut off. No word of the answer is kept.
- The helper on the pages (D-205), after its first trial: 7 of 17 answers were right, 6 half, 4 wrong; no closed value was sent. It stays off until a second trial has been read. What changed:
  - Quantities may be named in the words of people, in both languages ("temperature", "dež"), not only by their code. A place says what is measured there; where nothing is, the nearest stations and what they measure are given. Stations around a place are now taken from all of them; before, only the first 60 by number were looked at. Those with values now come first, with their distance, within 25 km unless asked otherwise. A river has the stations on it.
  - A new tool finds the two series for a question such as "does the river follow the rain" by itself. Gaps are looked for in up to six series at once, in one table, and not before the first value.
  - Eight rounds in place of five. Words with a number that no tool gave go back to the model with the reason before our server writes. Days, counts, distances and rounded values with their unit may stand.
  - Our own words no longer say "nothing found" beside what was found, nor "no values" for a result without a name; they give the period, and say when the values do not fill the time asked about, and when a place has ended (D-194).
  - The trial keeps the words that were not used and why, takes more questions from a file, and fails when no closed value was read, as the check would then prove nothing.
- To deploy: pull, `jobs restart assist`, `jobs restart chat`, `jobs restart api`, the web. No migration.

## 2026-12-24: Smaller requests to ARSO's weather archive, and a day of rest after errors (code)

- ARSO needed 7 to 15 s for five years of daily values of two stations, and gives up at about 15 s. An answer should now take under 8 s: after two slower ones in a row the requests of that kind get smaller (precipitation stations 5, 2, 1 years; the others 2, 1; half-hourly 31, 16, 8 days). Two stations go together only for two years, and for monthly values until one such answer is slow.
- Three server errors, timeouts or dropped connections within 20 requests for one product (daily, monthly, half-hourly): that product asks nothing for 24 hours.
- A refusal stops the whole archive, `arso_meteo_main` too, until a person lets it go on: HTTP 401, 403, 429, another 4xx, a redirect, a page in place of data, or two dropped connections in a row. /ops shows it with the reason ("ARSO's weather archive is stopped"). `python -m soca_fm.ingest._arso_calm` tells the state, `python -m soca_fm.ingest._arso_calm resume` lets it go on. The live feeds are paused only by 403 and 429, for 24 hours, as before.
- Sizes, rests and stops are kept over a restart, in `_cache/arso_meteo_calm.json`; without the file it begins with the largest sizes.
- In the download queue daily and monthly come before the half-hourly archive, whose answers have been errors since 23 December, 21:36.
- To deploy: pull before the pause of the downloads is lifted; the supervisor takes the new order, and knows the new alert, when it starts again. No migration.

## 2026-12-24: Missing data: the dot in a cell is explained, D-204 (code)

- A dot means that at least one place brought nothing for a whole day (month). The legend did not say so with days, and said something else with weeks and years.
- To deploy: pull, build the web.

## 2026-12-24: A helper that answers questions on the pages, the web part, D-205 (code)

- A person who is logged in has a button in the corner (on a phone in the bar) of every page with a menu. It opens the panel "Ask" beside the page: a question in words, an answer with links, charts, tables and how it was computed. The situation board, screens on a wall and visitors have no button and ask the server nothing.
- Always in sight: a language model reads the question and can be wrong, no personal data, deleted after 7 days, how many questions are left. Under each answer one can open exactly what went to the language model.
- An answer written by our server says so, and why. A chart has one unit; two units are two charts. Links lead to pages of this site only.
- A question goes on from the one before for an hour; after that it begins anew and sends nothing of the old ones.
- To deploy: with the server's part (0036), the web build. While `SOCA_FM_CHAT_ON` is empty nobody sees a button.

## 2026-12-24: Missing data: a row for each step of an archive, no car at a charging point is not a gap, D-204 (code)

- NAP's charging points are counted by status, and a status is written only where it is above 0. Hours without a charging car looked like missing data. The feed is now judged by the hours in which anything of it came.
- `python -m soca_fm.completeness history --source <name> --again` counts the months of one source from the beginning, as after a change of its rule. Without it they are counted again after 30 days at the earliest, and only if files came. The old months stay until the new ones are done.
- The months of a source whose history is still being downloaded are counted again each night in which files of it came, so that the view of all years follows the download.
- The weather archive of ARSO has a row each for daily, half-hourly and monthly values. The traffic counters (5 minutes, day, year), the older collections of IJS and SUNSEED are split in the same way.
- An archive that is still being downloaded has its own part of the page, with how many parts are to come and a link to the page of the downloads. It is shown before its first value too, and never as complete. One that is paused, with no part come for three hours, says that instead.
- The page told when the newest day was first counted, not when the last count ran.
- To deploy: pull, build the web, `jobs restart api`, then once `python -m soca_fm.completeness night --days 400`, and `python -m soca_fm.completeness history --source <name> --again` for arso_meteo, traffic, atena, sunseed and nap. Until then the new rows have no colours.

## 2026-12-24: Fuel stations that are gone get an end, D-194 (code)

- 55 fuel stations of the registry were not on the provider's list any more, some since 2024 or earlier, and were shown as if they existed. A station that none of the last 14 lists has, and that had no price on the last 14 days with prices, now gets the day of its last price as its end. It goes from the map, the lists, the counts and the missing data; its page and prices stay and say so. It exists again when a list has it.
- Stations that are closed for a time stay as they are.
- The registry job does it after each run. `python -m soca_fm.registry fuel --dry` names who would end and writes nothing.
- To deploy: pull, `registry fuel --dry` and a look at the names before the next run of the registry job, `jobs restart api`, the web. No migration.

## 2026-12-24: The ARSO weather archive in a fifth of the requests (code)

- ARSO's station list depends on the period asked for. A station is now asked only for the periods of five years in which it is listed: 17 small requests for the lists, kept for a year (that of the running period for 30 days). Years outside them get no mark, so they are asked when ARSO lists the station later.
- A request may name two stations. The server answers for the first two and leaves out any others without an error. Daily: precipitation stations in pairs, five years each; monthly: pairs with all their years. A station missing from a joint answer is asked alone before a year is marked as empty.
- The list of the whole time does not name every station: six main stations with years since 2015, Celje - Medlog among them, are only in the lists by period. They were never asked for and are now.
- Daily and monthly of all stations: about 4,400 requests in place of 23,600.
- Since the night these two are fetched on another PC, at the same pace, and brought to sentinel in packages.
- To deploy: pull. No migration. The lists of the packages (`_cache/arso_meteo_listed_*.json`) go along, or sentinel asks for them once. The half-hourly run that is going is not touched; it takes the new reader when it starts again.

## 2026-12-24: Why data are missing, D-204 (code)

- Each night the gaps of the last 14 days are looked up in the files we received, and the runs of our own download are read from the journal of the jobs. The page Missing data tells the reason of a day on mouse over: in our files but not in the database, our download did not run or failed, or the provider did not give the values. What cannot be proved is "not known".
- The same strip stands on the page of a source and on the page of a place, for operators only: the last 31 days of its series with something missing, or one line that nothing is. New endpoint `GET /ops/missing-at/{entity_id}`.
- The page has a view of the last 24 hours. An hour is judged by the same hour of the seven days before, and once the usual delay of the feed has passed; the delay is learned from a day of hourly runs. Feeds that come once a day or later are judged by day only. Endpoints `GET /ops/missing-hours` and `GET /ops/missing-hours/{source}`.
- New tables `completeness_check`, `completeness_runs`, `completeness_hour`, `completeness_hour_gap` and `completeness_behind`, migration 0035. Files are read for 20 minutes a night at most, 5 for one source.
- To deploy: pull, migration 0035, `jobs restart api`, the web. The reasons come with the next run at 03:30.

## 2026-12-24: Missing data: the end of the ARSO weather archive is not a gap, D-204 (code)

- The archive of `arso_meteo` asks an open year once per station, so its stations end between 17 and 19 December. The page showed the days after as missing. Such an archive (`once` in `feeds.csv`) is now judged up to the last value of each series, and a year without a file waits. The page says so.
- To deploy: pull, `jobs restart api`, the web, then `python -m soca_fm.completeness night --source arso_meteo --days 400` once.

## 2026-12-24: Elektro Gorenjska without a notice is an empty list, not an error (code)

- Since midnight Elektro Gorenjska answers `"data": null`, and the job `power_cuts` failed for it every quarter of an hour. Maribor and Primorska were read as before.
- An empty list of any distributor counts only when the next answer is empty as well, as already at Elektro Celje, because it ends all announced cuts.
- The rules for connectors say it now: read robots.txt and the terms before the first request.
- To deploy: pull. No restart, no migration.

## 2026-12-24: The assistant at the alerts (D-203)

- An operator who opens a line on /alerts about missing data, unusual values or the system can ask the assistant about the whole line: one question, one payment. Hazards have no button. A sentence says that the assistant gets no names of stations and no values, so it speaks of the rule and the source.
- If the line has grown since the answer, the page marks the answer as old.
- To deploy: the web build, after the endpoint for alerts.

## 2026-12-24: A helper that answers questions on the pages, the server's part, D-205 (code)

- A person who is logged in asks in Slovenian or English; a language model chooses among five tools (find, series of a place, newest values, one of seven analyses, counts of events), our server computes, and the answer comes as words with links, a chart, a table and how it was computed.
- Numbers in the words are put in by us. Values of sources that are not public are shown to who may see them and never sent; that answer is written by our server alone.
- API: `GET /chat`, `GET`, `POST` and `DELETE /chat/questions`, `GET /chat/questions/{id}` and `GET .../sent`, which shows exactly what left. Only in the application, not with a token.
- New job `chat`, new tables `chat_turn` and `chat_use`. Questions and answers are deleted after 7 days, or at once by the person.
- It shares the limits of the assistant for problems (0.50 USD a day, 5 USD a month) and may use 40 % of them; 20 questions a day for a person.
- To deploy: pull, `db upgrade` (0036), `jobs restart assist`, `jobs restart api`, the web; the supervisor starts `chat`. It stays off until `SOCA_FM_CHAT_ON=1`. The owner agreed on 24 December to what leaves the server; first come the 15 questions of the trial, `python -m soca_fm.chat trial --send` (at most 0.10 USD).

## 2026-12-24: Mails to the team about alerts carry an assessment, D-203 (code)

- Under a mail to the team about an alert of our own system or data that opens or rises stands what the assistant thinks, in the language of the mail. Alerts of the same rule and source within half an hour are one question; an alert of the scheduler uses the answer its own mail had.
- A message waits at most 28 seconds for it, and no other message waits with it; one about the same thing, such as its end, sends it off first. Hazards, webhooks, digests, reminders and people outside the team: as before.
- To deploy: pull, `jobs restart notify`. No migration.

## 2026-12-23: The scheduler's mails carry an assessment, D-203 (code)

- Above a mail about critical problems stands what the assistant thinks: what happened, the likely cause, how urgent, the next step. One request for each mail. The mail goes when the text is there, or after about 30 seconds without it, and then says why there is none.
- A problem that is over before its mail went is told as solved.
- Nothing changes while the assistant is off, and in the mails of the second machine.
- To deploy: pull; the supervisor starts again by itself. No migration.

## 2026-12-24: The assistant assesses alerts, D-203 (code)

- An operator can ask about one alert of the classes system, data and values, or about all of a group as one question (`POST /ops/assessments` with `alert_ids`). What leaves: the rule, the level, the source, times, counts, and how the jobs of the source go. No station, no value, no text of the alert. Hazards are not assessed.
- An operator reads only assessments of alerts they may see.
- Past alerts that are still open count too, so that "over within 6 hours" is not told from the short ones alone; hazards are no longer among the past cases.
- To deploy: pull, `db upgrade` (0034), `jobs restart assist`, `jobs restart api`.

## 2026-12-24: Better facts for the assistant, D-203 (code)

- A run whose parts all failed says why: "360 chunk(s) failed and nothing was written: 340 x HTTPError 403, 20 x ReadTimeout. The first: ...". Before, only the number was kept, on the page and in the mails too.
- The assistant also gets, for each problem: what opened within the same half hour, whether the other machine has the same problem and when its job last worked, and whether the code changed or the scheduler or job started within the hour before.
- Lessons and past alerts that share only the source no longer go along. The question says to follow the counts from three cases on, and not to send an operator to the page they stand on.
- `python -m soca_fm.assist compare --again` asks about the same cases once more; each answer has its seconds.
- To deploy: pull, `jobs restart assist`, `jobs restart api`. Running downloads take the new words with their next run. No migration.

## 2026-12-24: Which data are missing, counted and shown to operators, D-204 (code)

- New jobs `completeness` (each hour: today and yesterday) and `completeness_night` (03:30: the last 62 days, what is usual, how late each feed is, then up to 40 minutes of the history by month). They read raw values and write counts only.
- Six new tables, `completeness` and `completeness_*`, migration 0033. The alerts are as before.
- New page Operations, Missing data: a row per source with a cell per day, week or year, coloured by the share missing. A source opens to its places, a year to its months. API for operators: `GET /ops/missing` and `GET /ops/missing/{source}`.
- To deploy: pull, migration 0033, `jobs restart api`, the web; once `python -m soca_fm.completeness night --days 400` at night, then restart the supervisor. Measured: 90 days of the largest sources take 3 to 11 s each, 4 million values of history 1.5 s.

## 2026-12-24: The assistant and sources for admins only, D-203 (code)

- A problem that only names such a source, in its title, text or last error, is left out as well. Assessments made before a source became one lose their words and keep their cost. An operator who is no admin gets the same answer for such a problem as for one that does not exist.
- To deploy: pull, `jobs restart assist`, `jobs restart api`. No migration.

## 2026-12-23: Power cuts of Elektro Celje, for admins only, D-202 (code)

- New source `celje_cuts`: announced cuts by area, asked once an hour. Only an admin who is logged in sees them; no grant and no token opens them. The company has not given permission yet.
- New: a list of sources for admins only, and `python -m soca_fm.registry remove <source>`, which shows and with `--yes` deletes all of such a source. Dumps of the database made before keep its events up to four weeks.
- To deploy: pull; `python -m soca_fm.registry sync --source celje_cuts`; restart the scheduler, the loader and the API, the API first. No migration.

## 2026-12-23: The assistant at the open problems, in Operations (D-203)

- A button at each open problem on Servers and on Jobs and logs, and one for the whole state on Servers: what happened, the likely cause and how sure, how urgent, the next step, and similar cases with links. The reader says whether it was right, and can read exactly what was sent and what it cost.
- Used and allowed cost, and how many answers were judged right, stand under the problems. Off, not set up, limit reached, thinking and failed each say so. Who may not use the assistant sees the list as before.
- To deploy: the web build only.

## 2026-12-23: What an admin reads of the cuts of Elektro Celje (D-202)

- The board, the map and the situation page tell an admin that these cuts are for admins only, planned ones only, and that permission is asked for. Everybody else reads the same sentence as before. The page goes by whether the source is in the answer of the API, not by the role.
- A chosen cut names the source it comes from.
- To deploy: the web build, after the source celje_cuts.

## 2026-12-23: The tables of river quality are read with their real separator, D-182 (code)

- The first run on sentinel (23:15) failed at the first table and stored nothing: the tables of GRQA are separated by semicolons, the connector and its test took commas. The separator is now read from the head of each table, and the test has the real head.
- If something else comes in place of a table, the error shows how it begins.
- To deploy: pull. No migration, no restart. The queue tries again by itself; expected are 162 series at 24 stations, 17,557 values, 2,812 of them below detection.

## 2026-12-23: The comparison of models shows and keeps every answer, D-203 (code)

- `python -m soca_fm.assist compare` gives each answer beside what really happened, and says which past cases a model made up. Each answer is added to `data/jobs/assist_compare.jsonl` as it comes, before anything is printed.
- To deploy: pull. No migration, no restart.

## 2026-12-23: An assistant that assesses problems, the core, D-203 (code)

- An operator can ask a language model about one open problem of the scheduler or about all of them: what happened, the likely cause and how sure, how urgent, the next step, and the past cases it rests on. "I do not know" is an answer. The answer is kept and nothing is asked again until something changes. It only advises. The page follows.
- New job `assist`, new tables `problem_case`, `assessment` and `assistant_replay`. Every closed problem, failed run and closed alert becomes a case by itself. An operator's "wrong, it was ..." goes along with similar cases.
- API: `GET /ops/assist`, `POST` and `GET /ops/assessments`, `GET /ops/assessments/{id}`, `PUT .../verdict`, and `GET .../sent`, which shows exactly what left the server.
- Limits: 0.50 USD a day and 5 USD a month.
- To deploy: pull, migration 0032, `jobs restart api`, the web; the supervisor starts `assist`; on atena pull too, so that its closed problems become cases. The assistant stays off until `SOCA_FM_ASSIST_ON=1` and `SOCA_FM_ASSIST_MODEL` are set beside the key (DEPLOYMENT.md §3.17).

## 2026-12-23: The daily run of ENTSO-E marks doubtful zeros too, D-177 (code)

- A 0 in both directions of a border between large flows is `suspect` in the yearly files as in the hourly ones, by one function. No value changes. With the next daily run about 46 quarters of 2026 get the mark, 44 of them at the border with Italy.
- The daily run logs the curve type of each table and how many places it filled with the value before.
- To deploy: pull; the next runs use it. No request more, no migration.

## 2026-12-23: Countries are named in the language of the page (code)

- Austria, Croatia, Hungary, Italy, Italy North, Slovenia and the European Union had English names on the Slovenian page. The load of the neighbours (D-193) stands at them since today.
- To deploy: pull, web build.

## 2026-12-23: Network charge: use moved less than the page said (D-191 corrected)

- The page said that winter evenings, 17 to 20 h against 20 to 22 h, were about 3 % lower than the winter before the time blocks. It is 1.6 %: one evening with faulty values in the public load had made most of the difference. The other claims that rest on load were counted again and stand.
- The claim on moved use now reads "use moved after the blocks came in" and holds in part, in place of "cannot be told": compared with four neighbouring countries, use probably moved to the cheaper side where the block changes, but only a little. It is no proof, and the page says why.
- The method, the rule for outlying days and the doubts are in D-191. No numbers of the neighbours are given: their load is restricted.
- To deploy: `python scripts/web_deploy.py`. No migration, no restart.

## 2026-12-23: Water quality of rivers 1995 to 2021, D-182 (code)

- New source `river_quality`: nitrate, ammonium, nitrogen, phosphorus, BOD5, organic carbon and suspended solids at 24 river stations, 162 series. History only; public, CC BY 4.0. The page of a station says "last sample" with its day and age.
- Pages: the newest value of a source of single samples (drinking water, rivers) is "last sample ...", its chart opens on all years, and an age of two years or more is told in years, everywhere. On the general map a place with nothing but samples is a hollow circle, with the age of the last one in its tip, in the list and in the side panel. `/latest` has the field `remark` for values that are a limit.
- To deploy: pull, `jobs restart api`, the web. The download queue has a new command, `river_quality archive`: 8 requests 10 seconds apart, at most 120 MB read, 4 MB kept. The loader and the registry do the rest. No migration; the way back of 0031 now covers this source too.

## 2026-12-23: The registers of hospitals, stations and plants are read again by themselves, D-194 (code)

- New jobs at 04:30: `register_health` (13th of each month), `register_stations` (15th), `register_plants` (17th, every three months). Each fetches its file, imports it when it is new, and computes the supply areas, single roads, hazards and exposure again. `python -m soca_fm.infra again health` does the same by hand.
- A file is refused also when it lacks more than a tenth of one kind (at least six), as hospitals. Until now only the sum counted, and a health register without any hospital would have passed.
- A job of several months with a fixed day keeps its period; before, one of three months would have run every two.
- To deploy: pull; `uv pip install --python .venv\Scripts\python.exe "osmium==4.4.0"` (sentinel does not have it; needed by `register_plants` alone); restart the supervisor; `jobs restart api`; web build. No migration. Nothing starts at once: the first run is on 13 January 2027.

## 2026-12-23: Values below detection are told and drawn as such, D-199, the reader's part (code)

- "Below detection (2 µg/L)", "fewer than 4", "more than 100" in words: in the box of a supply area, on the page of a series and of a place, on the map, in a dashboard's number, in the CSV and in `/mcp`. A chart draws such a value as an open triangle at its limit, not on the curve.
- Values that still have the old flag look as before.
- To deploy: with or after the store's part (migration 0031, below): pull, `jobs restart api`, `python scripts/web_deploy.py`. The command `store.loader flags` may run before or after.

## 2026-12-23: Four more archives are kept up to date, D-188 (code)

- New monthly jobs: `nasa_power_recent` (5th), `open_meteo_recent` (7th), `cdse_stats_recent` (9th), `copernicus_points_recent` (11th), each at 13:00. They ask for the new days and the last months before them; the files with the histories since 1940, 1950, 1981 and 2004 are not fetched again.
- `nasa_power` and the points of `copernicus_cds` no longer fetch a history that is here, except with `--force`.
- The windows of MODIS evaporation of 2026, marked as empty too early, are asked for once more in May 2027.
- All eight jobs: a run that failed, or was stopped at its time limit, is tried again the next day and not before the hour at which it began. Until now that was soon after midnight, or within minutes after a stop. `eo_sites_recent` is stopped after 5 hours, not 12.
- To deploy, after the first four: pull, then restart the supervisor. Nothing starts at once. No migration, no web build.

## 2026-12-23: Flags for values below detection, "fewer than" and "more than", D-199 (code, the store's part)

- To deploy, with any deployment: pull, `alembic upgrade head` (revision 0031), `jobs restart loader`, `jobs restart api`. The pages show the same with old and new flags, and values loaded from now on get the new ones.
- Later, once the run of the old averages has ended: `python -m soca_fm.store.loader flags --file raw/drinking_water/samples.parquet`. Expected on the file of 23 December: 25,400 values, 2,073 instants, 1,659 newest values; a second run changes 0. Not beside the backup, the nightly check of the loader or `stale_means`. Until then the old values keep 9, also when a newer table of the monitoring is loaded.
- To undo: back to the code before it and, before that code starts, `alembic downgrade 0030`: it sets the three flags back to 9 and takes them away. Not the code alone: the old answer on water areas would take a limit of detection for a measured value.
- Nothing changes on the pages yet.

## 2026-12-23: Places that a register no longer has are ended, not deleted, D-194 (code)

- The imports of the health register, of the fire and police stations and of the plants of OpenStreetMap set an end date in place of deleting, or of leaving a place as if it existed. For OpenStreetMap only after two files in a row. Such places are no longer listed, searched, drawn or counted; their page stays and says since when.
- Each import logs by name what it ended, what is missing for the first time and what exists again.
- The scenarios on closed roads and the list of road breaks (D-187, D-196) do not send anybody to a hospital or fire station that has ended; the list is computed again when one ends.
- To deploy: pull, `jobs restart scenarios`, `jobs restart api`, `python scripts/web_deploy.py`. No migration. Nothing is ended until one of the three imports reads a newer file.

## 2026-12-23: Which state roads matter most, D-196 (code)

- A new job `road_breaks` (`python -m soca_fm.scenarios breaks`) closes every state road at one place at a time and lists the places that leave the most residents without a way to a hospital or a fire station, or make it at least 10 minutes longer; once for summer and once with the winter closures. It computes only when something changed.
- `GET /scenario-breaks` gives the lists to people with internal data; nobody else learns that they exist.
- The page `/scenarios/roads` shows them on a map and as a list, by summer or winter, hospital or fire station. The link to it appears only for whom the API answers. Each row names the winter closure that makes the difference, and says where the result is not firm.
- To deploy, after D-187: pull; the migration 0030; `jobs restart api`; the scheduler takes up the new job when it is restarted. The first run takes about three minutes.

## 2026-12-23: What a closed road does, D-187 (code)

- A second type of what-if, `road_closure`: closed roads, bridges or tunnels go in; out come the residents of each settlement who lose the way to a hospital or a fire station, and how much longer it gets for others. *Experimental*, with a login only, and without a page of its own yet: scenarios are saved over the API, and the present page shows their totals and limits.
- A motorway is always closed in both directions. A road that does not exist or is not connected is an error.
- `GET /scenario-roads` finds roads, bridges and tunnels by name.
- To deploy: pull; `jobs restart scenarios`, then `jobs restart api`; `python scripts/web_deploy.py`. No migration, no import.

## 2026-12-23: A battery at the grid: what it earns, and whether it pays itself back (code, D-200)

- New dashboard `battery` (draft): the reader sets a battery with sliders and number fields, or types in a written quote. The result is always a range over 70 to 100 % of the income of the last 365 days, every estimate says so, and it is no financial advice. No seller is named.
- One day of the battery beside a transformer station, by the hour; the income by month; what the calculation stands on and what it does not know. All parts answer for the same battery.
- The money over the years is worked out in the browser. With the inputs of the prototype it gives the prototype's numbers (test).
- New widget type `battery`. The browser test of the Mura no longer depends on how fast the computer is.
- To deploy: the steps of the entry on the calculation (D-200, below), with the package and the restart of the supervisor; after `python scripts/web_deploy.py` sync the dashboard `battery`.

## 2026-12-23: Four archives are kept up to date, D-188 (code)

- New jobs for the open parts of archives that stood still at 17 and 18 December: `eea_aq_recent` (Thursday 03:10), `gee_recent` (Friday 03:10), `cmems_recent` (Sunday 03:10), `eo_sites_recent` (the 3rd of a month, 13:00). They ask only for what changed or is new. How every archive is refreshed stands in D-135.
- `gee`, `cmems` and `eo_sites` without a product no longer refresh their open parts; `gee recent` and so on do.
- To deploy, after D-192: pull, then restart the supervisor. Nothing starts at once: the jobs page shows the first run of each. No migration, no web build.

## 2026-12-23: New places have the class of their source, D-195 (code)

- A place that the loader or the registry makes for series takes the class of their source. It is public only when a public source has series there or when it is a municipality, a country or the like. Until now it was public unless the code said otherwise.
- The places that exist keep their class, except six that hang on internal sources only: the first sync makes them internal.
- To deploy: pull, restart the supervisor and the loader with it: a loader that still runs the older code makes public places as before. No migration, no web build.

## 2026-12-23: Energy-Charts' day-ahead prices come for tomorrow (code)

- The prices of Slovenia, Austria, Hungary and northern Italy are asked to the end of tomorrow; load, generation and flows still end with yesterday. The same one try a day and not a request more.
- The job runs at 15:00, as the prices are settled about noon; until now it kept the hour of its first run. After no answer it is left alone for 24 hours, not 20, or each bad day would move the try four hours towards the morning. A connector can state such an hour (`Product.at`).
- The pages on sun and price and on the network charge take their last day from the load, so they show the same days as before.
- To deploy, after the try of 23 December at about 18:00 has ended: pull, then the supervisor has to take in the new hour of the job. No migration. Look at the first run: how the API answers to an end ahead of what it has is not known.

## 2026-12-23: Four more tools at /mcp: counts of events, forecasts, dashboards, the system (code)

- `event_counts`: how many events, by type, day or hour, or of one type over a longer time with the places where most happened. `forecast`: the groups, a group in short, or the curve of a series with its band and accuracy. `dashboards`: what the dashboards show, and the indicators with their definitions and values. `system`: what is not well; with the scope `ops` also jobs, logs, the loader, archives and machines.
- `GET /events/summary` now names the sources of its counts in `attribution`, which was always empty.
- To deploy: pull, `jobs restart api`. No migration, no web build.

## 2026-12-23: Road weather of DRSI stored an hour late, D-201 (code)

- The NAP feed `weather_drsi2` (146 stations) writes local time and marks it as UTC, so its values were stored one hour late since 18 December. The reader now takes them as local time, and sees by itself when the provider repairs the mark.
- To deploy: pull, restart the poller `nap`, on atena too, and note the time in UTC. No migration.
- The stored values are not changed by this. Their repair is `python -m soca_fm.store.nap_clock_repair`: `copy` on the evening of the restart, before midnight UTC; `check`, which writes nothing; `apply` only with the owner's yes.
- Corrected the same evening, before any `apply`: a silent station whose late time is, to the second, that of a poll was taken for one without a time of its own and would have stayed an hour late (6 values). To deploy: pull, no restart. Then `copy` again, `check`, and only then `apply`.

## 2026-12-23: Missing data are told by station, not by measurement, D-198 (code)

- Alerts page, Operations, the map and the number in the menu: one line per station and cause, with its measurements inside. A source that lost five or more stations of one kind is one line with its stations inside. The 109 alerts of 23 December are 7 lines.
- One acknowledgement is for the whole group.
- New: `GET /api/v1/alerts/missing` and `POST /api/v1/alerts/ack`. `/alerts` is as before.
- To deploy: pull, `jobs restart api`, `python scripts/web_deploy.py`. No migration. No alert is changed, closed or opened, so no message goes out.

## 2026-12-23: A tile shows the price that holds now (code)

- `/series/latest`, which fills the tiles of the dashboards, gives of a series that reaches into the future the value of now, not the newest: the day-ahead price would else be that of tomorrow night. Curves still show all there is.
- To deploy: pull, `jobs restart api`. No migration.

## 2026-12-23: A picture of its own on the card of every dashboard (code)

- Every dashboard of ours has a picture that says what it is about: its scene without the words on it, or one motif painted by `scripts/build_card_pictures.py`, without a photograph. The drawings of grey bars are gone. The situation board, the page behind it and "Situation of the day" show an invented example, and say so.
- A dashboard that somebody makes gets the picture of the field most of its widgets show: water, air, weather, energy, traffic, people, safety, radiation, or a general one.
- API: a dashboard in `/dashboards` has `quantities`, what its widgets show, in place of `tiles`. The quantity of a series that the reader may not see is left out.
- To deploy: pull, `jobs restart api`, `python scripts/web_deploy.py`. No migration, no sync.

## 2026-12-23: Sources without series say what they are (code)

- The page of a source that has no series by design says in a sentence what it is: events, a register or map, or forecasts kept as files (ICON-EU, D-178). Before, it showed 0 series and "no data", as if it were empty. The list of the catalogue has a short word there.
- To deploy: pull, `python scripts/web_deploy.py`. No restart.

## 2026-12-23: ENTSO-E's day-ahead prices and forecasts come for tomorrow (code)

- The daily run asked everything only up to yesterday, so the price reached the end of today at best, though tomorrow's is out since about noon. The prices of all zones and the day-ahead forecasts of load, sun and wind, and generation are now asked to the end of tomorrow; what is measured still ends with yesterday. The number of requests stays the same, but for 31 December, when the files of the new year begin.
- The map of the newest values shows the price of now, not tomorrow's last, and a forecast only where nothing was measured in the day before it.
- The pages on sun and price and on the network charge read the price of Energy-Charts, not this one: for them nothing changes.
- To deploy: pull, `jobs restart api`; the next daily run of `entsoe` does the rest. No migration.

## 2026-12-23: Large supply areas of drinking water are no longer placed by their name alone (correction to D-197)

- The number of users was read from the wrong place, so the rule for areas of 2,000 users and more never applied and the box showed no number. 11 areas had a place they should not have (Lesce, Fram, Pijava Gorica, Šmarje Sap, Kostanjevica, Smlednik, Krmelj, Kamniška Bistrica - Godič, Kropa - Kamna Gorica, Osek - Vitovlje, Trebija - Todraž). The import now stops when no area has a number of users.
- To deploy: pull, once `python -m soca_fm.infra water-places`, then `jobs restart api`. Expected of the 793 areas shown: 454 with a place, 339 without. No migration.

## 2026-12-23: What a battery at the grid earns: calculation, job and API, D-200 (code)

- New daily job `battery` (20:45): the plans of a battery for the last 365 days of day-ahead prices, for 1, 2 and 4 hours and four kinds of connection, by the rules of the network charge that hold today. `python -m soca_fm.battery`; `--force` also when nothing is new.
- API: `GET /battery` (sums for each kWh, defaults with their basis) and `GET /battery/days` (the plan of each day). 404 until the job has run. The page follows.
- The prices of the network charge for user groups 1 and 2 stand beside those of households.
- New package `highspy` 1.16.1 (HiGHS, MIT, needs only numpy), in the extra `battery`. Only the job needs it. No advisories were found on 23 December 2026 (PyPI, OSV, GitHub).
- New table `battery_result`, migration 0029.
- To deploy: pull, `uv pip install --python .venv highspy==1.16.1`, `alembic upgrade head`, `jobs restart api`, restart the supervisor for the new job, then once `python -m soca_fm.battery` (about five minutes and 300 MB on a laptop; not from 19:35 to 20:15 nor beside `stale_means`), `python scripts/web_deploy.py` for the name of the job on the page of the system. Way back: revert; the table may stay.

## 2026-12-23: News say what they are about: an icon and a colour (code, D-190)

- Each message has a kind: a dashboard, a source of data, a fix or a feature. In the list it is an icon in a round patch of its own colour, with a word for screen readers and as a tooltip. The colours are also told apart by the colour-blind and are none of those of the alerts.
- `python -m soca_fm.news add` needs `--kind`, in a file `"kind"`. News of a source lead to its page in the catalogue and are seen only by those who may see the source at that moment.
- Migration 0028: `news.kind`; the messages sent before get theirs from their link.
- To deploy: pull, migrate, `jobs restart api`, `python scripts/web_deploy.py`. **Migration 0028 must be live before this API starts.** Way back: revert; the column may stay, but the old command cannot send while it does.

## 2026-12-23: Samples of drinking water on the map of objects, D-197 (code)

- A layer for people with access to them, off at first; `/objects?layer=water` opens the map with it. Marks are approximate and show whether a source gives the place or only the name of the area; a box has the last value of each substance and on how many days since 2024 it was above the limit.
- The map of measurements and the page of the source lead to it.
- To deploy, for this and the next three entries together: pull, `alembic upgrade head` (0027), `jobs restart registry`, `python -m soca_fm.infra water-places`, `jobs restart api`, `python scripts/web_deploy.py`.

## 2026-12-23: The tab of the browser carries the name of the page (code)

- It said "SOCA-DT" on every page. Now for instance "Burja v Podnanosu · SOCA-DT", also for places, series, sources, models and scenarios, in the language of the reader.
- To deploy: pull, `python scripts/web_deploy.py`. No restart.

## 2026-12-23: Drinking water and building permits on the pages (code)

- Names of water supply areas that the register writes in capitals only are written as Slovenian writes the names of settlements ("Brezje pri Trebelnem"): 808 of 972. `registry/names.py`.
- The units of bacteria and turbidity are shown (CFU/100 mL, NTU); before, one was cut to "/(100.mL)" and the other missing.
- Both sources have a short name and a note on how to read them; for drinking water that a sample is of the past and does not say whether the water is safe today (D-186).
- To deploy: pull, `python scripts/web_deploy.py`, `jobs restart registry`. The names change with its next run over the source. No migration, no restart of the API.

## 2026-12-23: Approximate places for the supply areas of drinking water, D-197 (code)

- New table `water_place` and the answer `/map/water-areas`, for those with the grant for `drinking_water`. The layer on the map is a change of its own.
- To deploy: pull, `alembic upgrade head` (revision 0027), then once `python -m soca_fm.infra water-places` (about a second, asks nobody anything), then `jobs restart api`. The samples of drinking water and the settlements must be in the database first. Expected on the data of 23 December: source 71, middle 8, municipality 90, name 376, none 427, over all 972 areas.

## 2026-12-23: The open list of news lies above the maps (code, D-190)

- The menu of the person with the news was partly under the maps and boxes of a page. While it is open, the navigation now lies above them. A test asks for the topmost thing all over the list on twelve pages, wide, with the menu folded and on a phone.
- To deploy: pull, `python scripts/web_deploy.py`. No migration, no restart.

## 2026-12-23: Means of values that came late are made at night, D-192 (code)

- New nightly job `stale_means` (01:30): hourly and daily means of old months whose raw values arrived later than the views look back. Newest first, at most 75 minutes and 25 million means a night; it stops when the API gets slow.
- To deploy: pull, then restart the supervisor, as fixed hours are new to it. The job waits for 01:30. `python -m soca_fm.store.stale --list` shows what is stale and changes nothing. `jobs restart api` and the web build, for the name of the job on the page of the system. No migration.

## 2026-12-23: The electricity load of Austria, Hungary, Croatia and northern Italy, D-193 (code)

- The daily job `entsoe` also asks for the load of the four neighbouring zones, from 2022: 20 requests at its first run (some 5 minutes more), then 4 a day. Restricted, like all of ENTSO-E.
- To deploy: pull; nothing to start, the next daily run does it. After that run and the loader's: `jobs restart registry`, then `jobs restart api`. No migration.

## 2026-12-23: News at the icon of the person (code, D-190)

- The number of unread news stands at the person's icon, also with the menu folded; a click opens the menu with the newest three on top and the older ones below. On a phone the icon is in the bar and opens the list over the whole width.
- Opening the list marks all as read. The number comes with `GET /auth/me` (`news_unread`), which every page asks for anyway; the list is asked for when it is opened.
- To deploy: pull, `jobs restart api`, `python scripts/web_deploy.py`. **Migration 0026 must be live before this API starts**: `GET /auth/me` asks its table.

## 2026-12-23: News for people who are logged in: the table and the command (code, D-190)

- Migration 0026: `news` and `news_seen`. The application may read `news`, not write it.
- `python -m soca_fm.news add | list | withdraw`, on the machine itself; `add` sends only with `--yes`.
- API: `GET /news`, `POST /news/seen`, for a person who is logged in. The page shows them with the next change.
- To deploy: pull, `alembic upgrade head`, `jobs restart api`. No web build.

## 2026-12-23: The clock of the network charge: do its time blocks hit the right hours? (code, D-191)

- New public dashboard "Network charge: do the time blocks hit the right hours?": a clock of the day with the blocks, the price on the exchange and what the grid has to bring in or people use, for each year since 2019 and three versions of the rules; the network charge of a home to set oneself, under the old rules and in 2025 to 2027; and eight claims, each with what the data say and where they end.
- API: `GET /network-charge`; widget type `network_charge`.
- The year slider on "sun-price" has a name for screen readers.
- To deploy: pull, `jobs restart api`, `python scripts/web_deploy.py`, and only after the web build has succeeded the sync of the dashboards. No migration, no new series.

## 2026-12-23: The API tokens stand higher on the page of one's own account (code)

- The section follows the person's facts, before the second factor and the password; it was the last and was not found. `/account#tokens` leads to it, also through a login.
- Who owes the code of the second factor cannot make a token: the refusal now links to the page for the code, which leads back.
- To deploy: pull, `python scripts/web_deploy.py`. No migration, no restart.

## 2026-12-23: Ljubljana under a temperature inversion, a dashboard (code)

- `/dashboards/basin`: the Ljubljana basin from above, painted from terrain heights. The haze in it follows the dust and three thermometers, hour by hour through a winter, and the dust three days ahead.
- Days with an inversion and without, compared in the same weather and winter by winter, always with the number of days.
- `/api/v1/basin/winters` and `/api/v1/basin/winter`; all public (D-189).
- To deploy: pull, `jobs restart api`, `python scripts/web_deploy.py`, then the sync of the dashboards. No migration.

## 2026-12-23: The household price of electricity split into energy, network and levies (code)

- One more Eurostat table, `nrg_pc_204_c`, by year since 2017. The weekly job `eurostat_refresh` fetches it by itself at its next run (one request); to have it at once: `eurostat --datasets nrg_pc_204_c`.

## 2026-12-23: Drinking water by supply area, D-186 (code)

- New source `drinking_water`: samples of the national monitoring since 2013, ten parameters by supply area, and yearly shares above the limit for the country. Addresses and positions of the taps are never stored. With a login only. No page yet.
- To deploy: pull; check that `python-calamine` 0.11.0 is there (it was installed together with `mcp`) before the supervisor starts the job `drinking_water` (15 requests, 13 MB, then one a month). After its first good run and the loader's: `jobs restart registry`, then `jobs restart api`; `python scripts/web_deploy.py` for the name of the new kind of place. No migration.

## 2026-12-23: API tokens on the page of one's own account (code)

- "My account" lists one's API tokens, makes a new one and revokes it. The token is shown once, with the finished line for Claude Code. It lasts 90 days unless another end is chosen (30, 180 or 365 days). It also reads the data opened to its owner, unless that is unticked; Operations are offered to operators and administrators only, and are off.
- A token can no longer acknowledge an alert (one with the scope `ops` could) or revoke tokens: a person who is logged in does that. What is left for a token to write are scenarios, with the scope `write:scenarios`, which the page does not give.
- To deploy, after `/mcp` is on: pull, `jobs restart api`, `python scripts/web_deploy.py`. No migration.

## 2026-12-23: Assistants can ask the API at /mcp, D-185 (code)

- New: `https://<site>/mcp`, for Claude Code and other programs that speak the Model Context Protocol, with an API token. Nine tools that only read; each gives what the owner of the token may see. The page to make a token comes next.
- The web site passes POST `/mcp` on to the API, and answers 404 under `/.well-known/` for what it does not know. Certificate challenges are served as before.
- To deploy: pull; `uv pip install --python .venv\Scripts\python.exe "mcp==2.3.0"` (nine new packages on sentinel by the dry run of 23 December, none changed); `jobs restart api`, then `jobs restart dashboard`. No migration, no web build. Without the package the API runs as before and its log says that `/mcp` is off.

## 2026-12-23: The road feeds of NAP are asked in one round again (code)

- Each of the 15 feeds was due at its own second, so a quarter of an hour was written as about ten rounds. When one is due, those due within a minute are now asked with it (`Poller.slack`); a feed that failed waits its whole period. For `nap` only: every other poller, `arso_live` among them, asks at the same times as before.
- To deploy: pull; `jobs restart nap`, on atena too if it runs there. No migration, no web build.

## 2026-12-23: Building permits by municipality, D-184 (code)

- New weekly source `pis_permits`: permits that became final, works started and days to a permit, for the country by month and for municipalities by year. Counts only; no single act is stored. With a login only, as the terms are not clear. No page yet.
- To deploy: pull; the supervisor starts the job `pis_permits` by itself (one request, 14 MB; it needs `raw/gurs_rpe/files/municipalities.geojson.gz`, which is there). After its first good run and the loader's: `jobs restart registry`, then `jobs restart api`. No migration, no web build.

## 2026-12-23: The layers of the map on Slovenia now always have a name (code)

- Until the names of the quantities had come, the tabs showed their codes, in English also on the Slovenian page. They now have names of their own for that time.
- To deploy: pull, `python scripts/web_deploy.py`. No migration, no restart.

## 2026-12-23: A visitor's browser uses the answers it has kept, D-181 (code)

- `Authorization` is no longer in `Vary` for requests without a token: because of it the browser asked for everything again at each reload. Who is logged in is asked for each time as before; an answer to a token is not to be stored at all. Nothing is `public` any more.
- To deploy: pull, `jobs restart api`. No migration, no web build.

## 2026-12-23: The pages wait when the API refuses, and Slovenia now asks for less (code)

- When the API says that there were too many requests, a page waits as long as it is told and asks again, one request after another, up to three times; a line at the foot of the window says so. Until now that part stayed empty or said that it failed. What writes is never sent again by itself.
- Slovenia now makes 20 requests in place of 24: it waits for the beginning of the week before it asks for its events, and asks for jams and outages together.
- On Slovenia now the box that tells an hour of the chart was cut off at the top when the chart had few rows, and at its sides.
- To deploy: pull, `python scripts/web_deploy.py`. No migration, no restart.

## 2026-12-23: The band of the groundwater forecasts that start from a part of a day is widened, D-180 (code)

- At the wells whose forecast starts from the first hours of yesterday the 80 % band held 68 % of the measured values. With two factors (`calibration_part`: 1.52 for today, 1.33 after) it held 80 % in December, each week tried with the factors of the other two. Wells with a whole day keep their band, and no median moves.
- To deploy: pull; `jobs restart forecast`; `jobs restart api`. No migration, no web build.

## 2026-12-23: A dashboard of sun, water and the price of electricity, D-156 (code)

- "Sun, water and the price of electricity": one day to play by the hour, with five days worth a look (1 May 2026 first) and any other since 2015; the price over the hours of a summer day since 2018; how steeply the other sources rise in the evening; and how much less is imported when there is more sun.
- Everything is from Energy-Charts and public. That more sun goes with a lower price in the neighbouring countries too appears by itself once their prices of D-179 are in the store; until then nothing is said of it.
- The evening rise and the change of imports were calculated again on the server and agree with the study.
- The valley is painted by our own script, without a photograph. A new kind of widget, `sun_price`, and three endpoints under `/api/v1/sun-price`. The first load of the site does not grow. The cards of this dashboard and of the property prices have their pictures.
- To deploy: pull, `jobs restart api`, `python scripts/web_deploy.py`, and only when that succeeded `python -m soca_fm.api.dashboards sync`. No migration.

## 2026-12-23: All earthquakes again in the week by hour of Slovenia now (code)

- The row "earthquake" is back in the chart of the last seven days, with every one of them, coloured by magnitude. It had shown only those from magnitude 2, and there was none for ten days. One that both ARSO and EMSC have counts once. The rest of the page and the situation board are as before.
- To deploy: pull, `python scripts/web_deploy.py`. No migration, no restart.

## 2026-12-23: The groundwater forecast starts from the first hours of yesterday, and says from which day, D-180 (code)

- Half of the wells have only the first five or six hours of yesterday when the forecast is made. It now starts from their mean, not from the day before: a fifth less error on 101 wells in December. The run marks it (`part_of_step`).
- The page of a series says from which day its forecast starts when that day is old or not whole. For a series that the newest run left out it says so, with the last measurement, or that too few days are known.
- API: `forecast.start` and `left_out` in `/series/{id}/forecast`.
- D-121 corrected: the wells that report once a day are not in at 06:40 UTC. No new requests to ARSO, no migration.
- To deploy: pull; `jobs restart forecast`; `jobs restart api`; web build. The first forecast made this way is that of the next 08:20 UTC.

## 2026-12-23: Electricity prices of Austria, Hungary and northern Italy, and Energy-Charts once a day, D-179 (code)

- `energy_charts` also brings the day-ahead price of AT, HU and IT-North, from 1 September 2025: `ec:at:price_day_ahead`, `ec:hu:price_day_ahead`, `ec:it_north:price_day_ahead`. Not of HR: Energy-Charts gives it for private and internal use only.
- New daily job `energy_charts` for these, and for Slovenia's price, load, generation and flows. Nothing had fetched them since 21 December, so they ended on 20 December. The command is no longer in the download queue.
- Every endpoint is asked at most twice a minute, as its documentation allows. The first load on 18 December was about three times as fast. After no answer or a refusal the API is left alone for 20 hours, however often the job starts.
- A price is stored only if the answer itself says CC BY 4.0. The credit names Bundesnetzagentur | SMARD.de.
- To deploy: `jobs pause energy_charts`, pull, and at about 18:00 `jobs resume energy_charts`: its first request is the one try of 23 December. If the API answers, the first run has about 55 requests and takes just under half an hour; then `jobs restart registry`, `jobs restart api`. No migration, no web build.

## 2026-12-23: A dashboard of what homes are sold for, D-161 (code)

- "What homes are sold for": Slovenia by municipality, flats or houses, by price or by what an amount buys; the years to play, a municipality beside the country, and all of them as a table.
- A new kind of widget, `property_market`. It needs the data of the entry below.
- `gurs_etn`: municipalities have prices of whole calendar years only. The 12-month windows in between had pushed out the price of one year in nine, though 5 or more homes were sold; those years have it now, and the windows are taken back.
- To deploy: pull. `jobs restart gurs_etn` makes the table anew; no file is fetched unless GURS has a newer one. When it is loaded, `jobs restart registry` and `jobs restart api`. `python scripts/web_deploy.py`, and only when that succeeded `python -m soca_fm.api.dashboards sync`. No migration.

## 2026-12-23: The numbers of flats and houses sold were wrong for some years (code)

- `gurs_etn` left out market deals that GURS marks "unsuitable data", which are most of those of 2020 to 2023, and counted sales twice that are in the register twice (2008 to 2013). Both are repaired and compared with GURS's yearly reports (D-159). The numbers now begin in 2010.
- A price or number that a newer table no longer gives is taken back from the database. Before, an old 12-month price would have stayed beside the new ones, and the two could have given away a single sale.
- The loader: when the newest value of a series is taken back, the one before it becomes the newest, for every source.
- The job stops with an error when a year has less than half the sales of the years beside it.
- To deploy: pull, `jobs restart loader`, then `jobs resume gurs_etn` (paused since the entry below) and let it run; it fetches nothing unless GURS has a newer file. When its table is loaded, `jobs restart registry` and `jobs restart api`. No web build, no migration.

## 2026-12-23: Names of the municipalities, and three repairs of the property data (code)

- Since the first sync of `gurs_etn` all municipalities were named in capitals, on the whole site. That source now names none that another source names.
- `/property` gives the date of GURS's database again, and nothing for Mirna before 2012 and Ankaran before 2015, when their sales were still under Trebnje and Koper.
- To deploy: pull. `jobs restart gurs_etn` makes its table anew; no file is fetched unless GURS has a newer one. When it is loaded, `jobs restart registry`: the changed rules start a full sync, which brings the names back. Then `jobs restart api`. No web build, no migration.

## 2026-12-23: Prices and number of flats and houses sold, per municipality, D-159 (code)

- New source `gurs_etn`: monthly from 2008, from GURS's register of property sales. Only counts and medians from at least 5 sales; no single deals, and 1 to 4 sales are said as "fewer than 5". A month appears about four months after its end.
- Kostanjevica: the name of the northern bridge is no longer covered; the chart of the forecast has a title in the reader's language (`python -m soca_fm.api.dashboards sync` after the web build).
- New: `GET /api/v1/property`, for each municipality the median prices and the number of sales of every whole calendar year.
- To deploy: 1. `jobs pause gurs_etn`, as the supervisor would start the new job by itself after the pull. 2. pull. 3. `jobs restart loader` (it reads the new table of quantities) and `jobs restart registry`.
- 4. `jobs resume gurs_etn`. Its first run fetches the files of 2007 to 2026 once, 20 files, 60 MB. Its log must end with "sales, 2008-01 to 2026-06, 212 municipalities". A line "in no municipality of today, counted for the country only: ..." names places of older files that we do not know. Then it looks once a week and fetches only a file with a new date.
- 5. When the loader has taken `monthly.parquet`: `python -m soca_fm.registry sync --source gurs_etn`. 6. `jobs restart api`, `python scripts/web_deploy.py`, and only when that succeeded `python -m soca_fm.api.dashboards sync`. No migration.

## 2026-12-23: Credits below the list of dashboards (code)

- The cards are too small to read a credit on: one paragraph below them names ARSO, GURS, DRSV and both notices of Copernicus, and leads to the page of licences. Kostanjevica's card has real values; the card of the situation is a drawing, as its photograph had map tiles without their credit.
- To deploy: pull, `python scripts/web_deploy.py`. No API change, no migration.

## 2026-12-23: The river forecast with the rain of ARSO's stations, on trial and shown nowhere, D-173 (code)

- A second net for the rivers, fitted on the rain that ARSO's stations measured in place of ERA5-Land's, runs beside the forecast in use as `river_mix_stations`. No page, no alert and no list of the API names it.
- Models on trial are a thing of their own: `trial` of a group in `targets.yaml`, the command `python -m soca_fm.forecast trial` and the job `forecast_trial`, every hour. It makes only what the scheduled run has already made, and takes that run's stored Chronos-2 forecast, so it needs no graphics card and cannot hold the scheduled runs up. The operators' page of jobs says whether it ran.
- They are scored every day with the others. What will count as better was written down before (D-173).
- No new requests to any provider. No migration.
- To deploy: pull; `jobs restart forecast`; `jobs restart api`. The supervisor starts the new job `forecast_trial` by itself; its log should say `"failed": 0`. No web build. To switch the trial off: `jobs pause forecast_trial`; for good, take `trial` out of the rivers in `targets.yaml`.

## 2026-12-23: The page of dashboards asks for little (code)

- It drew every dashboard small and live: 35 requests for a visitor, who has 60 a minute, so somebody who opened a few pages quickly was refused. Now `GET /dashboards` brings the sentence, the draft mark and the places of the widgets, and the cards show stored photographs, or a drawing where there is none. The page itself asks once, however many dashboards there are. The limit stays.
- Pictures of dashboards that are not public have invented values. The page says that the pictures are examples. New ones: `web/scripts/cards.mjs`.
- To deploy: pull, `jobs restart api`, `python scripts/web_deploy.py`. No migration.

## 2026-12-23: A dashboard of Kostanjevica na Krki, D-157 (code)

- "Kostanjevica na Krki, the town on an island": the island drawn from our own data, and beside it a staff with the level of the Krka at Podbočje: now, on any day since 1947, or as the visitor asks. Below: the ten highest floods since 1959, the months of high water, and the forecast.
- What newspapers reported of the town stands apart from ARSO's levels, with paper, date and link. There is no map of water in the streets, and the page says why.
- New sources of data: GURS's register of addresses shows how many addresses it holds; the registry sync counts them once per file.
- A new kind of widget, `river_town`. No new endpoint. Its code, words and picture load only with it.
- To deploy: pull, `jobs restart api`, `python scripts/web_deploy.py`, and only when that succeeded `python -m soca_fm.api.dashboards sync`; `jobs restart registry` (its first run takes about 15 s longer, as it counts the addresses). No migration.

## 2026-12-23: The rain that DWD's ICON-EU forecasts is kept from now on, D-178 (code)

- New source `icon_eu`, public, no key: the run of 00 UTC, 6 to 102 hours in steps of 6, for 1,741 cells of the model's own grid around Slovenia. About 10 MB a day come, 0.1 MB is kept.
- Files only (`raw/icon_eu/files/`), nothing in the database, no page and no forecast changes.
- DWD keeps a run for about a day. The job looks every hour from 03 UTC on and fails from 06 UTC on while the run is not whole, so that somebody can still mend it.
- To deploy: pull (the supervisor starts the new job `icon_eu` by itself), `jobs status` after a few minutes: `raw/icon_eu/files/` holds `cells.parquet` and `run_<today>00.parquet`. If it says that CCSDS packing is not supported, eccodes has to be renewed. Then `jobs restart registry`, `jobs restart api`. No migration, no web build.

## 2026-12-23: All three in one deployment: hot spots, respiratory viruses, the repair of ENTSO-E (code)

- The supervisor starts itself again after the pull and would start three new jobs at once: `firms`, `firms_history` and `erviss`. So they are paused before it.
- 1. `jobs pause firms firms_history erviss` (`entsoe_hourly` is paused already). 2. pull. 3. `jobs restart loader`.
- 4. `python -m soca_fm.ingest firms history` (22 small files), and when it is loaded, `jobs resume firms firms_history`.
- 5. `jobs resume erviss`; after its first load `jobs restart registry`.
- 6. `python -m soca_fm.ingest entsoe hourly` (about four minutes), a look at the newest quarter that the first run had stored, then `jobs resume entsoe_hourly`.
- 7. `jobs restart api`, then `python scripts/web_deploy.py`, and only when that succeeded `python -m soca_fm.api.dashboards sync` (for the page of D-176; these three bring no dashboard). No migration.

## 2026-12-23: Hot spots that satellites see, live and since 2012, D-169 (code)

- New source `firms` (NASA), public, no key: "Toplotna točka s satelita". Two satellites, a few passes a day, two to three hours late; history of 14 years. It is no report of a fire, and says so.
- The cement works at Anhovo, the steelworks at Jesenice and nine places where the sun probably shines off a roof have a type of their own, "Znan vir toplote s satelita". They are 78 % of all points and are not drawn on the map.
- A layer on the map, off until chosen.
- To deploy: see "All three in one deployment" above.

## 2026-12-23: Flu and respiratory viruses week by week, from ECDC, D-171 (code)

- New source `erviss`, public: flu-like illness and acute respiratory infection by age, and influenza, RSV and SARS-CoV-2 in tested samples, for Slovenia since June 2022. 29 series, about 6,400 values.
- Once a day two headers are asked for; the files (0.7 MB) come only when a new week is out.
- To deploy: see "All three in one deployment" above.

## 2026-12-23: The newest quarter of ENTSO-E is not taken for whole, D-177 (code)

- The first run kept an unfinished newest quarter, a load of 0, and never asked for it again. The job was paused.
- Of load and generation the newest quarter is now kept only when a later one has come, and a quarter of generation only when all kinds have it. A kind more than three hours behind is not waited for.
- The last 24 hours are asked for again at every run, and a later answer wins. ENTSO-E also sends single quarters of a border flow as a false 0, and had not corrected them hours later: a short 0 in both directions between large flows is therefore marked `suspect`. The first run starts 24 hours before the last stored value, so it puts that quarter right however long the job was paused; if the daily run has that day by then, its value counts.
- A run takes about four minutes (244 s measured), not one: ENTSO-E answers most requests in 11 to 23 s, the outages of the lines in 58 s. The job counts as stuck after 45 minutes.
- To deploy: see "All three in one deployment" above.

## 2026-12-23: The electricity page opens on today, and shows no unfinished or mistaken values (code)

- It opens on today at the newest value, or on yesterday while today has less than an hour or its newest value is more than four hours old. The newest quarter of an hour of each series is left out, because the sources give it before it is complete.
- ENTSO-E sometimes gives 0 both ways for one quarter of an hour. Where production, use and pumping contradict it by more than 50 MW, the border now has no value and the exchange is calculated; true zeros stay (D-176).
- To deploy: pull, `jobs restart api`, `python scripts/web_deploy.py`. No migration.

## 2026-12-23: The electricity page builds on Windows (code)

- `Map.tsx` and `map.ts` in the same folder are one module on Windows, so the build on sentinel stopped; the first is now `PowerMap.tsx`. A test now refuses two files whose names differ only in upper and lower case.
- To deploy: pull, `python scripts/web_deploy.py`. No migration.

## 2026-12-23: A dashboard of the electricity: plants, grid and borders, D-176 (code)

- `/dashboards/power-grid`, for people with access to ELES and ENTSO-E, marked as a draft: a dark map with the grid, the plants that have values of their own, and light over the borders in the true direction; one day to play, with production by kind and use below.
- A second part shows the flows that ELES measured on lines in 2015 and 2016. A direction stands only on the lines to Austria and Croatia, where it could be proved.
- The API: `/api/v1/power-grid/day` and `/api/v1/power-grid/lines`.
- To deploy: pull, `jobs restart api`, `python scripts/web_deploy.py`, `python -m soca_fm.api.dashboards sync`. No migration.

## 2026-12-23: ENTSO-E every hour, D-177 (code)

- A new job `entsoe_hourly` brings today: load, generation by kind, the flows over the four borders and what is out of service. It asks for what is newer than what we hold. The daily job `entsoe` stays as it is and brings the corrections.
- An outage that is still going on ends when ENTSO-E announces it, no longer with yesterday.
- Not tried against ENTSO-E before the deployment (the token is only on the server): look at the first run.
- To deploy: pull, `jobs restart loader` (it reads the new outage tables), `python -m soca_fm.ingest entsoe hourly` once and a look at it, then `jobs reload` (a new job). No migration, no web build.

## 2026-12-23: The list of new sources is in the reader's language (code)

- `GET /arrivals` kept one answer for both languages, so for up to five minutes everybody with the same rights read it in the language of whoever asked first.
- To deploy: pull, `jobs restart api`. No migration, no web build.

## 2026-12-23: The series of a power plant are on its page, D-175 (code)

- Production and outages of single units from ENTSO-E are now at Šoštanj, Avče, Brestanica, TE-TOL and Krško instead of at Slovenia, with the unit's name (23 of 24 series). One unit without a name (28W-G-000000061Q) stays at Slovenia.
- ENTSO-E's megawatts are no longer "electricity market value": generation, load and installed capacity have their own quantities, and the prices of balancing energy are prices. The keys stay.
- The page and the drawer of a plant say when there are no measurements of its production, and lead to the production of its kind in all Slovenia (sun, wind, run-of-river hydro). "Power" is now "Installed power". The flow at the plants on the Drava is called river flow.
- The update of the registry no longer takes away the power that OpenStreetMap gave to the plants on the Drava (D-166): ten of the 26 had lost it within hours. Their power comes back with `infra plants --again`.
- The production of units reaches as far as ENTSO-E has published it: on 22 December it had nothing yet for the 19th to the 21st. The daily run asks again.
- Eight impossible hours in ELES's archive of line flows (2015 to 2017) are flagged `invalid` and so hidden: seven near -5,000,000 MW on Beričevo-Podlog, Maribor-Krško and Maribor-Podlog (400 kV), one of 166,720 MW on Beričevo-Kleče (220 kV). The other 23 of the 27 series have none. The values stay.
- To deploy: pull; `jobs restart loader`; `jobs restart forecast`; `python -m soca_fm.infra plants --again` (says `power_passed_on`: 10), then `python -m soca_fm.registry sync --source entsoe --source eles --source plants_live`, and 26 of the 32 large plants must still have a power; `python -c "from soca_fm.ingest import eles; print(eles.flag_lines())"` (says 8; the loader takes the two files by itself); when they are loaded, `python -m soca_fm.store.maintenance aggregates --from-day 2016-05-28 --to-day 2016-05-30` and the same with `--from-day 2016-12-25 --to-day 2017-01-15`; `jobs restart api`; `python scripts/web_deploy.py`. No migration.

## 2026-12-23: A dashboard of the sources in the order they came, D-174 (code)

- "New sources of data": a line of time with one mark per source, at the moment its first data were in the system, and below it the same sources as a table. Each names the forecasts and the dashboards made with it. To filter, zoom, drag and play; the line and the table are one choice.
- New: `GET /api/v1/arrivals`, a kind of widget `source_arrivals`, and `source.meta.added`, written once per source by the registry sync. Everybody sees only the sources, forecasts and dashboards open to them.
- To deploy: pull, `jobs restart api`, `python scripts/web_deploy.py`, `python -m soca_fm.api.dashboards sync`, `jobs restart registry`. The next registry sync (every 30 minutes) fills the times; until then the line is empty. No migration.

## 2026-12-23: What a visitor does not see is named whole (code)

- The situation board and the situation in detail name power cuts too among what is missing without a login.
- On the map a layer of events whose source is closed to the reader has no number; "Grid outage" showed 0.
- To deploy: web build, with the two entries below.

## 2026-12-23: What goes on now is found quickly for a visitor too (code)

- `/events?phase=now` took about a second without a login: almost nothing matched, so the database walked through all events by their start. It now collects what goes on by the index of types first. Measured on a test copy with 1.8 million made-up events: 0.03 s instead of 0.41 s. The answers are the same.
- To deploy: pull, `jobs restart api`. No migration, no new index.

## 2026-12-23: Nine large substations that were missing, D-147 (code)

- The yards of HE Mavčiče, HE Solkan, HE Doblar and HE Formin, RP Hudo, RTP Slovenska Bistrica, RTP Ruše (industrial zone), RTP Šoštanj, and as likely RTP Kobarid. `infra plants` now also adds the ties of lines to substations that are missing; it removes none.
- To deploy: pull, `infra plants`, then `infra landslides`, `infra wildfire`, `infra exposure` and `infra dependencies`; `jobs restart api`, web build. No migration.

## 2026-12-23: The electricity grid as a view of the map of objects, D-172 (code)

- "Električno omrežje" above the list of objects shows only the lines of 110, 220 and 400 kV by voltage, the large substations and the large plants, whose sign grows with their power. A click says what it is, with the source. The address `/objects?view=grid` leads there.
- A line that the register has no name for says between which two substations it runs, where its ties give exactly two.
- The API: `GET /map/grid`, asked for only when the view is chosen.
- To deploy: pull, `jobs restart api`, web build. No migration.

## 2026-12-23: A dashboard of the burja at Podnanos, D-150 (code)

- `/dashboards/burja`, public, marked as a draft: the valley under Nanos moved by the wind measured every ten minutes since 2015; a storm to play, with a gauge and its course; this storm among all others; how hard the wind pushes a person, an umbrella and the side of a lorry (calculated); storms by month.
- What counts as a storm is our own rule. The API: `/api/v1/burja/storms` and `/api/v1/burja/storm`.
- New: `scripts/web_deploy.py` puts a web build into use without emptying the live folder, and deletes assets that no build of the last 14 days had. DEPLOYMENT.md 3.13 says how. The `web_deploy.cmd` in the scratch folder on sentinel is no longer needed.
- To deploy: pull, `jobs restart api`, `python scripts/web_deploy.py`, `python -m soca_fm.api.dashboards sync`. No migration.

## 2026-12-23: A dashboard on the sinking bed of the Mura, D-160 (code)

- "The Mura is sinking into its bed": a bank cut open at Petanjci, with a person for the scale. The visitor moves the year and the water at the same flow sinks, by 75 cm from 1957 to 1966 to 2015 to 2024. Below: both gauges year by year, and then and now at three flows.
- A new kind of widget, `river_bed`. No new endpoint: it reads `/series/days`. Its code, words and picture load only with it.
- The dashboard "Rain, snow and natural radiation" is confirmed: it is no longer marked as a draft. It stays for those who may see its source.
- To deploy: pull, `jobs restart api`, web build, `python -m soca_fm.api.dashboards sync` (it brings the Mura and the confirmed radioactivity; nobody had edited that one, so no `--force`). No migration.

## 2026-12-23: Wells read once a day are no longer counted as late, D-168 (code)

- "Series that deliver" and "Silent the longest" wait 36 hours for the wells that report once a day, as the alerts do. Late series of `arso_live` on 23 December: 17 instead of 65.
- To deploy: pull, `jobs restart api`. No migration, no web build.

## 2026-12-23: The power of the large power plants, D-166 (code)

- 26 of the 32 large plants show their power instead of 10: 14 from OpenStreetMap, Krško (696 MW) and Šoštanj (844 MW) from ENTSO-E. The page and the popup name the source; API: `power_source`.
- Outages of Krško are called "NE Krško unit" and no longer "Slovenian half": the figures are of the whole plant.
- The map pages are no longer 4 pixels wider than a phone.
- To deploy: pull, `jobs restart api`, `python -m soca_fm.infra plants --again`, `python -m soca_fm.events backfill --kind outages --again`, web build. No migration.

## 2026-12-23: A visitor loads the texts of one language, not of both (code)

- The first load falls by about 37 kB, to 262 of 300 kB. The page is drawn when its texts are there; the other language comes when it is chosen, without loading the page again.
- If the file of a language is gone after an update of the site, the page loads again once, in the chosen language. Without a connection it stays as it is; at the start the other language is shown and the choice is kept. When the application cannot start at all, the page says so in both languages, with a button to try again.
- The budget of the first load now counts the larger of the two languages and fails if both are loaded at once. There is no silent English for a missing Slovenian text any more: a test compares the two files.
- To deploy: pull, web build. No restart, no migration.

## 2026-12-23: Power cuts and fog on the situation board, D-167 (code)

- A cut that nobody planned stands among the events, with its name, and glows in its first hour. Planned cuts and dangerous weather on the roads are small marks without a name; they give way to everything else.
- In the corner below the map: how many cuts there are now and how many more today, and that Elektro Ljubljana and Elektro Celje are missing. If a day has more events than the board reads, it says so there.
- The page Situation in detail lists the weather on the roads too, and shows it on its map.
- Only for those who may see these data. The demonstration has none of it, and a cut that begins meanwhile does not end it.
- To deploy: pull, web build. No migration, no restart.

## 2026-12-23: Fog and other dangerous weather on the road have marks (code)

- On the map, and on the map of Slovenia now under Events: a disc with a sign for fog, snow, ice, wind or water where the road operator names it, an exclamation where it does not. What goes on now is there without being asked for; a box under "road events" puts it away. A click says road, since when and what the operator writes. Both directions of a road are one mark.
- The same sign stands before the event in the lists.
- The alerts page says so when a day had more events than it takes (10,000).
- Only for those who may see the operator's data; the others' browsers do not ask for them.
- An empty list no longer tells a reader without access that nothing goes on: Slovenia now, the lists of events, the alerts page and the situation in detail say that this is so among the data they may see, and who sees interventions, road events and power cuts. The words are the same whatever is hidden.

## 2026-12-23: The outlines of the country are ready before anybody asks (code)

- `GET /map/base` took 6 s for the first who asked after a restart and every 6 hours, for each caller at once and for each group of rights. The API now makes it when it starts and again ten minutes before it runs out; who asks earlier waits for the one being made.
- One answer for everybody: it holds only what is public. A municipality or a river that were not public would not be drawn for anybody.
- To deploy: pull, `jobs restart api`. No migration, no web build. The log then says "map/base made ahead in ... s".

## 2026-12-23: Rivers on the maps of the country are drawn to where they end (code)

- The situation board, its demonstration and the overview draw watercourses over 40 km. The Poljanska Sora stopped at Škofja Loka, as the Sora itself is a watercourse of 10 km. Now every river drawn is followed downstream to the next one drawn: added are the Sora, and the last 2 km of the Ledava to the Mura, which the register calls Krka.
- The other 19 already end in a river that is drawn, at the border, or, the Reka, in Škocjan. None has a gap along its way. The limit of 40 km stays: the Selška Sora (33.9 km) is not drawn.
- To deploy: pull, `jobs restart api`. No migration, no web build. A browser may keep the old lines for up to 6 hours, and a page that stays open until it is loaded again.

## 2026-12-23: A dashboard can be brought from its file one at a time (code)

- `python -m soca_fm.api.dashboards sync --only <slug>`; `--force` (over what somebody saved in the editor) is refused without `--only`.
- To deploy: pull. No restart.

## 2026-12-23: The situation board colours the municipalities by interventions per inhabitant, D-170 (code)

- The interventions of 112 in the last 24 hours per 1,000 inhabitants, from three on, in four fixed steps. A quiet day stays without colour. A click on a municipality gives its numbers.
- The board now reads all events of the last 24 hours; before, at most the newest 1,000.
- The API: `GET /map/base` gives the inhabitants of every municipality.
- To deploy: pull, `jobs restart api`, web build. No migration.

## 2026-12-23: The demonstration is the real situation board, fed with 4 August 2023, D-165 (code)

- The day plays on the board itself, with its own marks, colours and rules; only the data and the clock are those of that day. The gauges are in alarm by the mean of the day, and say so. Four warnings that our model would have given are marked as the model's.
- The live board gains from it: in a great flood warnings lie over the events, an alarm keeps its name, and names no longer lie on each other.
- The API: `GET /demo/days` and `GET /demo/days/{day}` replace `GET /demo` and `GET /demo/{code}`.
- To deploy: pull, `jobs restart api`, web build. No migration.

## 2026-12-23: Slovenia now counts the events of the day again (code)

- The page asked for 2,000 events at once and the API gives 1,000, so the numbers of the day, the marks on the map and part of the week were missing. It now asks page by page, up to 6,000, and says so when there were more.
- The made-up API of the web tests refuses what the real one refuses, by the limits in `docs/openapi.json`; the browser tests check every request.
- To deploy: pull, web build. No migration, no restart.

## 2026-12-23: Slovenia now: a short column, and only what matters to everybody (code)

- The column beside the map is as tall as the map's card and never taller; what does not fit is scrolled inside it. It has fewer rows (now 3, coming 2, over 1; 4 warnings, 2 expected ones), an event takes two lines and is whole after a click, and the sources of the whole page are named once, under it.
- The page shows only important events, in its lists, the numbers of the day, the marks on its map and the week by hour: the kinds of the situation board, and official warnings, power cuts, dangerous weather on the road, passed thresholds, large outages of the grid and jams with a large effect. Technical help, help with the ill, false alarms, roadworks, obstacles, restrictions, weak earthquakes and lightning stay on the events dashboard, to which a line leads those who may open it. One list says so (`web/src/important.ts`), built on the board's.
- Fog on the road is called fog where the road operator writes it, in every list of events; snow, ice, wind and water likewise. Smoke is never called fog.
- To deploy: pull, web build. No migration, no restart.

## 2026-12-23: Power cuts have a mark of their own on the map, D-167 (code)

- On the map a crossed-out plug stands where power is off, in place of coloured squares: full for a cut of now, black and yellow when nobody planned it, an outline when it is announced. Those near each other are one mark with their number; a click says where, when, how long, who and why, the last as the reason given by the distributor. A broken ring: the place is known only by its settlement.
- What goes on now and what begins within 24 hours is there without being asked for; the rest behind a box in the list of layers. The page Situation in detail lists the cuts of now.
- Only for those with access to the source, as before: for the others nothing is asked for and nothing shown.
- The situation board follows after the change of its demonstration.
- To deploy: pull, web build. No migration, no restart.

## 2026-12-23: Patches of land in Slovenian, the lake first in the search, credits on a phone (code)

- The 442 patches of land seen from space are described in the page's language ("Mešani gozd, Kras").
- Search on the map of objects: a lake or a town comes before the stations, counters, catchments, model points and patches of the same name, and a whole word before a part of one: "avče" finds the plant ČHE Avče before Moravče.
- Data and licences: a credit no longer sends its reader to the page they are on, and on a phone the credit and the licence stand below the source instead of beside it.
- The web server says `image/webp` for the pictures of the dashboards; before, it sent them as unknown files.
- Tests of the web wait up to 8 s for what they look for, not 1 s: on a busy machine a sound test failed.
- To deploy: pull, `jobs restart api`, `jobs restart dashboard` (the web server), web build. No migration.

## 2026-12-23: Eurostat's datasets are asked for once a week (code)

- New job `eurostat_refresh`, D-162: every seven days one request for the table of contents, then only the datasets updated since our copy, each whole. On 23 December five of our 15 were: electricity and gas supply, construction, retail trade, unemployment.
- The rules it shares with `sistat_refresh` moved into `ingest/updates.py`.
- To deploy: pull; the supervisor starts the job by itself.

## 2026-12-23: The situation board plays the floods of 4 August 2023 as a demonstration, D-165 (code)

- A small button "Demo" at the top right of the board, for those who may see interventions. The day runs in two minutes: interventions by municipality, the rain at the stations, and at the end the rivers above a high-water level, worked out from daily means.
- Marked as not live the whole time; back to the live board at once when something grave happens there, and by itself after one run or ten minutes.
- The API: `GET /demo` and `GET /demo/{code}`. They only read; no alert is written and nobody is told.
- To deploy: pull, `jobs restart api`, web build. No migration.

## 2026-12-23: Rain, snow and natural radiation: a dashboard to learn from and to try out, D-155 (code)

- New: `/dashboards/radioactivity`, six parts: rain (first a guess, then the measured course), a what-if with rain, snow and still or windy nights, a winter under snow, still nights, the rain front of 17 September over all stations, and height.
- Closed: the dashboard is `restricted`, so it is neither listed nor opened without that data class, and its values, the what-if included, need a grant for `radioaktivnost`. New answers under `/api/v1/radiation`.
- The scene is an illustration of the fields at Rateče, painted by a script from a photograph by Tiia Monto (CC BY-SA 3.0, named below the picture), in summer and under snow.
- To deploy: pull, `jobs restart api`, web build, `python -m soca_fm.api.dashboards sync`. No migration.

## 2026-12-23: Events say where, when, how long and who; what goes on now stands first, D-164 (code)

- One place in the web app (`web/src/eventLine.ts`) makes the line of an event, for all types: the events dashboard, Slovenia now, the map, the page of a place, the situation page and the incidents on the alerts page. What a source does not say is left out; an end that is not known is said.
- The lists have three headings: now, coming (the nearest first) and over. Many cuts of one distributor on one day are one line that opens. The rest is behind "Show more".
- The API: `/events` has a new parameter `phase` (`now`, `coming`, `over`), each with its own order and pages. Without it nothing changes. An intervention, whose end nobody states, counts as going on for six hours, as on the board; a record without an end that its source has not listed for a day counts as over.
- A cut that its distributor calls unplanned but that lies ahead is called just "power cut" until it begins.
- Power cuts stay for those with a grant, tested for each phase.
- To deploy: pull, `jobs restart api`, web build. No migration.

## 2026-12-23: An icon for every kind of power plant, D-163 (code)

- On the map of objects the 859 power plants are told apart: 713 solar, 119 hydro, 16 wind, 3 thermal, 3 waste, 2 biogas, 1 biomass, 1 pumped storage (Avče), 1 nuclear (Krško). Each kind has an icon and a colour of its own and a switch in the list, with one switch for all.
- The same icon and word stand in the popup, the search, the catalogue and on the page of the plant, with the power where the register has it (64 plants).
- API: `plant_kind` and `power_mw` of an entity, `kinds` of the two types of plants, `plant` and `mw` in the tiles. No stored value changes.
- To deploy: pull, `jobs restart api`, then the web build. No migration. The tiles are made when asked for; the web asks for them under a new address, so copies kept by browsers do no harm.

## 2026-12-23: Kredarica plays smoothly on slow devices too (code)

- When frames come late, the picture of the hut is drawn more lightly, step by step: fewer flakes, fewer points, numbers that change less often. It goes back only after a while. Date and number formats are made once instead of for every text.
- Measured in a test browser with the processor slowed 4 times, on a phone's size, in Play: 51 to 55 frames a second instead of 13 to 30.
- The cellar before the hut lies in a slope of snow instead of standing out of it like a block.
- Tests of the web app that failed on a busy computer: the code of a page and the slow first look for a role no longer use up the second that a page has to appear.

## 2026-12-22: The page of a place: long lists folded, air apart from sea (code)

- More than 12 series of one quantity stand behind one line with their number and the time of the newest value: the 42 current series of the buoy Vida no longer push the rest away. Where a place measures in more than one setting (air, sea, rivers), each has a heading.
- The chart that is open at first is of a series that still reports, where there is one.
- The pages of Vida and of Lake Cerknica lead to their dashboards. On that of Vida, the sentence about the storms counts those that are listed, and a part whose newest value is marked as invalid says so (the air sensor). A page left open fetches new daily values, and the dashboard is no longer marked as a draft, as saved in the editor.

- To deploy: pull, web build.

## 2026-12-23: The loader ticks off the working copy of the radiation readings (code)

- Since #291 the notice for `raw/radioaktivnost/_polls/live/latest.parquet` went into `outbox\unknown` at every poll, 48 a day, with a warning. No reading was lost: they come with the tables of the days. The loader now knows this one file and ticks it off. Notices it really does not know are kept aside as before.
- To deploy: pull, `jobs restart loader`. The notices of this file already set aside clear themselves at that start. Nothing to delete.

## 2026-12-22: Older radiation readings are labelled one hour late by the source, a note, D-158 (code)

- The source page of `radioaktivnost` and its series that began before 3 September 2018 say so, in both languages. No stored value changes.
- To deploy: pull, web build. No migration, no restart.

## 2026-12-23: Tables of the statistical office stay up to date, D-162 (code)

- New job `sistat_refresh`, once a week: one request for the office's list of tables, then only those of our 14 tables that were updated since our copy. They had not been asked for again since 18 December; none has changed since.
- To deploy: pull. The scheduler reloads itself and starts the job. No migration.

## 2026-12-22: The value before the newest is never a hidden one (code)

- `prev_value` of the API ignored the flag: for the buoy Vida it still gave 65.35 °C and 409 % humidity. The loader now keeps the last value that is not hidden. No page, rule or alert uses the field.
- To deploy: pull, `jobs restart loader`. Rows of running series correct themselves; 9 rows of series that ended or pause stay as they are.

## 2026-12-22: Kredarica: the real hut, with snow, sun and what is usual, D-149 (code)

- The scene of `/dashboards/kredarica` is a photograph of the hut (Bojan Marušič, CC0) in which the snow stands as deep as measured, on the ground, the mountain and the roof. Snowfall, clouds, sun and thaw follow the measurements of the day and blend from one day to the next.
- The pole to 7 m carries the depth of the day, the middle of all years, the range of 8 in 10 years, and a word such as "less than usual".
- The page says when the last value is four or more days old, and since when the station's live values are missing.
- To deploy: pull, web build.

## 2026-12-22: The 16-bit numbers are on the list for the hardening (plan)

- Plan 20 has a new item, by the owner's decision: the numbers of sources, quantities and forecast models go from 16 to 32 bits, with the columns concerned, their sizes and how to do it. Until then numbers are only spent on what is new (#282) and a check warns in time (#297).
- Rule for new tables in plan 00: a generated id is at least `integer`.

## 2026-12-22: Products of large sources with their DOIs on Data and licences (code)

- Google Earth Engine, Copernicus Marine, the Copernicus Climate Data Store and the published datasets said "product DOIs below" where nothing was listed. The page now lists each product we hold files of, with its authors and DOI; the sentences point there. Where our records name no DOI (Sentinel-1 and Sentinel-5P), it says so.
- All 34 DOIs were asked at doi.org on 22 December and carry the titles we have. Not listed, as we hold no files of them: the sea level forecast of Copernicus Marine and the CAMS reanalyses.
- Deploy: restart the API, build the web, in any order; the registry job writes the lists at its next run.

## 2026-12-22: Credits with real dates in place of placeholders (code)

- The credits of 13 sources said `<date of the file>`, `[year]`, `<code>` and the like. The registry now fills in dates, years and table names from the files we hold at every sync (`registry/credits.py`), so they follow new downloads; what is not known is left out.
- Beside data only the credit that belongs to them is shown: the landslide map of DRSV only with landslides, the tables of Eurostat and SURS only on the page Data and licences, which has every credit in full.
- Tests: no placeholder in any credit, with files and without, nor in the texts of the site. Deploy: restart the API and the registry job runs by itself within 30 minutes (until then the old texts stay); no migration.

## 2026-12-22: A warning before the numbers of a table run out (code)

- The scheduler asks once an hour how far every counter of ids is, against the largest number of its column: a warning from 70 %, critical from 90 %, in Operations and on the system page. When the counters may not be read, it says so.
- Migration 0025: the application role may read the counters (read only). Deploy: migrate, then restart the scheduler and the API; the web needs a build for the texts.

## 2026-12-22: Eight wind stations of NAP are in m/s, not km/h, D-153 (code)

- The 16 series `nap:wind:1` to `nap:wind:8` (wind and gust, Vipava valley) were labelled km/h since the first value of 18 December, so they read 3.6 times too low. The values were always right as m/s: only the label changes, no stored value. No alert, forecast or dashboard used them.
- To deploy: pull, `python -m soca_fm.registry sync --source nap`, `jobs restart api`. No migration. To undo: revert and the same two commands.

## 2026-12-22: Daily values of ARSO's main weather stations stay up to date, D-151 (code)

- New job `arso_meteo_main`: temperature, precipitation, snow, sunshine and cloud of the 13 main stations that still report, Kredarica among them. They had stood still since the archive was read on 18 December. One request per station and day through the shared gate, between 10:00 and 20:00 UTC, only for the days that are not yet whole.
- The first run also brings the days since 16 December.
- To deploy: pull. The scheduler reloads itself and starts the job, which waits for its time of day. No migration.

## 2026-12-22: Snow on Kredarica, a dashboard with every day since 1955, D-149 (code)

- `/dashboards/kredarica`, public: the snow at the hut against a pole with metres, with a slider and Play; one winter against all others; the deepest snow of every winter; the chosen date in every year; all days at a glance. It uses the daily values we hold and says the date of the last one.
- `GET /api/v1/series/days?key=…` gives up to four whole series by the day in one answer.
- The slider, Play and the picture of all days, made for Lake Cerknica, are parts of their own now (`web/src/dashboard/through/`); nothing changes on that page.
- To deploy: pull, `jobs restart api`, web build.

## 2026-12-22: Car parks of Ljubljana, live, D-152 (code)

- New source `lpt_parking`: free spaces at 24 car parks of LPT, every 10 minutes, with a login only, since LPT states no licence. Three of them have no position yet.
- To deploy: pull, `jobs restart loader`, wait for the first load of `lpt_parking`, then `jobs restart registry` once and `jobs restart api`; web build for the names. The supervisor starts the loop `lpt_parking` (do not start it by hand). No migration.

## 2026-12-22: Lake Cerknica: play of the coming days (code)

- A button of its own plays the forecast from today to its last day, one day a second; without a forecast it is not there. Play from the past slows to the same pace when it reaches today. Two violet lines show the lowest and the highest shore expected, and the picture itself says "Forecast" and, after the seventh day, that rain is hardly foreseen.
- The lines of the earlier years begin with their own level and are no longer joined to today's.
- To deploy: pull, web build.

## 2026-12-22: Lake Cerknica, the courses of earlier years begin at the level of now (code)

- They were matched to the mean of the day before and drawn from the newest reading, so on a day when the lake rose by 30 cm they lay too low, and a day late. Now they are matched to the newest reading. The forecast itself was not affected.
- To deploy: pull, `jobs restart api`.

## 2026-12-22: Small power plants and airfields on the map of objects, D-144 (code)

- `python -m soca_fm.infra plants`: 9 more large plants, positions for TE Šoštanj, TE-TOL, PE Brestanica and ČHE Avče, the airports Portorož and Cerklje ob Krki; and as new types that are not critical some 830 small plants and 36 airfields. Connector `osm` has a new product `power` (by hand, a download of 0.3 GB of which 0.5 MB stays), which needs the new extra `osm`.
- Maribor, Novo mesto and Ljubljana airports were called after the villages they lie in.
- From the deployment of the power cuts: the loader puts a notice it does not know into `outbox\unknown` and tries it again when it next starts; before, it ticked off the first files of a new source of events as done. `registry sync --source X` works for a source that has only events.
- To deploy: pull, `uv pip install -e ".[osm]"`, `ingest osm power`, `infra utilities --layers power,airports --again`, `infra plants`, then `infra landslides`, `infra wildfire`, `infra exposure` and `infra dependencies` (15 new critical places); `jobs restart loader`, `jobs restart api`, web build. No migration.

## 2026-12-22: Lake Cerknica: the coming days on its dashboard (code)

- The slider goes on into the days of the forecast (D-146), each with its range; from the eighth day on the page says that rain is hardly foreseen. A new picture, the coming weeks: the forecast, and what the lake did in earlier years from a similar level, named as past years and not as a forecast.
- Without a forecast of the last 36 hours the slider ends today, as before.
- To deploy, after D-146: pull, `jobs restart api`, web build, `python -m soca_fm.api.dashboards sync`.

## 2026-12-22: Forecast of the level and area of Lake Cerknica, D-146 (code)

- New forecast group `lake_cerknica` with the model `lake_level`: ten days, once a day at 08:20 UTC. New series `soca:cerknica:level:daily`, written by the job `cerknica`. `GET /api/v1/lakes/cerknica/history` gives the coming days with their ranges and the courses of earlier years in `forecast`, so the dashboard shows them without a change of its own.
- To deploy: pull, `infra cerknica --again` (about 26,000 new values, the daily level since 1954; the area is written again as it is), then `jobs restart forecast` and `api`, web build. The order matters: the restarted service makes up for the newest 08:20 UTC by itself within minutes, but asks only once, so the series must be there.

## 2026-12-22: Lake Cerknica, corrections after a look at the live pages (code)

- The panel of the map names the Copernicus Sentinel data, as their licence asks. The largest extent is dashed also when the lake is chosen, as the text says. The whole lake is in view beside the panel. The lake's page has paragraphs, details behind "More", and the names of its series in both languages.

## 2026-12-22: Lake Cerknica: the water follows the day in play (code)

- In play, and while the slider was dragged quickly, the water stood still while the day, level and area went on. It was seen on the live page and not in the tests, which ran with less motion. Now every day of play is drawn as it is, and a browser test compares the drawn water with the level named, with and without motion.
- To deploy: pull, web build.

## 2026-12-22: Lake Cerknica: its history in a quarter of a second (code)

- Whenever the answer had fallen out of the cache, `GET /api/v1/lakes/cerknica/history` took 6 s for a visitor without a login. The numbers of the series are now looked up before the readings are asked for: 0.24 s on sentinel, with the same answer.
- To deploy: pull, `jobs restart api`.

## 2026-12-22: Power cuts of three distributors, D-145 (code)

- New source `power_cuts`: planned and unplanned cuts of Elektro Maribor, Gorenjska and Primorska, every 15 minutes, as events (`power_cut_planned`, `power_cut_unplanned`). For users with access to restricted data only. House numbers are dropped before anything is stored.
- On the map the layer "Power cuts" shows the cuts that last and those announced, and says that the areas of Elektro Ljubljana and Elektro Celje are missing. Without access it says so, and shows no number.
- To deploy: pull; `python -m soca_fm.registry sync --source power_cuts`; restart the scheduler, the loader and the API; web build. No migration.

## 2026-12-22: Lake Cerknica through time, D-148 (code)

- New dashboard Lake Cerknica (`lake-cerknica`, public): the floor of the lake between its hills, filling and emptying with one slider from 1954 over today into the days ahead, with a play button and jumps to the highest water and the longest dry time; the same date in other years; the usual year; every day since 1954 at a glance. A new kind of widget, `lake`.
- New route `GET /api/v1/lakes/cerknica/history`: the level of every day, the curve that makes an area of it, and the forecast once there is one.
- To deploy, after the area and the outline of the lake: pull, `jobs restart api`, web build, `python -m soca_fm.api.dashboards sync`.

## 2026-12-22: The water of Lake Cerknica on the map of objects (code)

- The lake chosen on the map of objects: the water at today's level is filled, the largest extent is a dashed edge. Below 250 cm no outline, and the page says why. Tiles of entities have a new property `changes`.
- The upper end of the area's range now reaches to the independent map of ZRC SAZU (2026), which has more water than our curve; before, the range very probably missed the truth at most levels.
- To deploy: pull, `infra cerknica --again` (writes the area and its range anew, about 77,000 values), `jobs restart api`, web build.

## 2026-12-22: Lake Cerknica and its area now, D-143 (code)

- The lake is an object like the others; its page says the area now as a range, calculated from the level at Dolenje Jezero. New job `cerknica`, every 30 minutes; new quantity `water_area`; new in the API: `GET /entities/{id}/water`. Without an area the page says why.
- To deploy: pull, `registry sync`, `infra cerknica` once (the lake and its history since 1954, about 77,000 values), `python -m soca_fm.store.maintenance aggregates --from-day 2026-11-17` (five weeks, of all series, since the views know no single series; else the averages of the weeks before are missing from the charts of the new live series), `jobs restart api`, web build. The supervisor starts the new job by itself.

## 2026-12-22: The API goes on hearing the loader when a source is new (code)

- When the loader named a source registered after the API had started, the API's listener waited for itself for ever. From then on new values showed only when the kept answers ran out: after 15 seconds for the latest values, 10 for alerts, 30 for an open range of a series. A restart of the API helped until the next new source.
- To deploy: pull, `jobs restart api`.

## 2026-12-22: The registry no longer runs out of numbers

- The numbers of quantities, sources and forecast models (`smallint`, at most 32,767) were used up without need: each sync wrote every row with `INSERT … ON CONFLICT`, which takes a new number also when nothing changes. The highest number of a quantity was 14,090 for 133 quantities, rising by 133 at each of some 48 syncs a day: at that pace the registry would have stopped around 25 December, the sources a week later.
- Rows that are there are now updated and only missing ones inserted (`registry/rows.py`; the same for models in `forecast/run.py` and `store/loader.py`). Numbers already given stay. Tests: a second sync leaves the counters where they were, and two at once make one row.
- Still open: `series` has the same pattern with `integer` numbers (highest 27.2 million for 270,530 series on 22 December; at most some 9 million a day when all road counters are written at each sync, so 2.1 billion lasts for more than half a year). A check that warns in time for every counter follows.

## 2026-12-22: ARSO rivers: only the hourly pages that are needed, D-141 (code)

- `arso_hydro --mode recent` is no longer in the download queue: it asked 1,229 stations anew each day, 900 of them without such a page. New daily job `arso_rivers`: first the 194 gauges that have a page, once, then once a week those of which `arso_live` lacks a day (18 today).
- The supervisor ends the process of a download that was taken out of the code. Before, it went on, also one that only waited in a queue.
- To deploy: a pull; the supervisor reloads itself, ends the process that has waited for ARSO's gate since 21 December and starts the job. The first run takes about a day, since a page waits for each station and year of the weather archive.

## 2026-12-22: Lakes are easier to find (code)

- The type `water_body` is called "Lake or pond" / "Jezero ali ribnik"; it was "Water body" / "Vodno telo", which nobody took for lakes.
- Lakes are on from the start on the map of objects, once also for those who had chosen their layers before (not where everything was off). They have a colour of their own, turquoise, and lie flat from afar; nearer they are filled in their outline.
- A search for an object gives first those called just so, and among equals those with a place: "Bohinjsko jezero" had a traffic counter without a place first and the lake sixth. New in the API: `GET /entities?q=…&order=match`; without `order` nothing changes.
- To deploy: pull, web build, `jobs restart api`; the new name comes with the next run of `registry` (every 30 minutes).

## 2026-12-22: Air quality of EEA: the time label of the hourly series, D-140 (code)

- EEA's hours are in UTC+1 and were read as UTC, so a value carries the end of its hour, not the start. The hourly series of `eea_aq` now say `period_end`; no value and no time is moved. Until now days above a limit and the history of the air forecasts counted these hours one hour late.
- A note on the source: 2001 to 2004 are probably one hour later still; ozone of 2000 has no usable course of the day.
- To deploy: pull; `python -c "from soca_fm.ingest import eea_aq; eea_aq.label_series()"` (or wait for the next run of the job); `python -m soca_fm.registry sync --source eea_aq`; web build. The back-tests of the air forecasts were made with the old label and have to be run again.

## 2026-12-22: Road sections in the page's language (code)

- Road sections of which only a number is known are called "Lokalna cesta, Celje" or "Regionalna cesta R1-201, Belca" on the Slovenian pages, in the titles of alerts and in their messages; until now "Local road near Celje" everywhere. Names that somebody gave stay. The database, the API and the downloads keep the names as they were.
- To deploy: pull, web build, `jobs restart api` (the titles of alerts) and `jobs restart notify` (the messages).

## 2026-12-22: Shared bikes, live (code)

- New source `bike_share`: bikes and free docks at 358 stations of BicikeLJ, MBajk and the systems of Nomago Bikes, every 10 minutes; new type of object, bike-sharing station (D-139). The stations of the crawl of 2014 are objects too.
- To deploy: pull, `jobs restart loader`, wait for the first load of `bike_share`, then `jobs restart registry` once and `jobs restart api`; a web build for the symbol and the names. The supervisor starts the loop `bike_share` (do not start it by hand).

## 2026-12-22: The area of a lake on its page (code)

- The page of a lake or a reservoir says what kind of water it is (lake or pond, oxbow, flooded pit, dry reservoir) and its area by the state water cadastre, in km², ha or m². The panel of the map of objects gives areas in the same units; until now they were all in m².
- Lakes, reservoirs and dams without a name of their own ("Unnamed lake", "Earth dam") are called so in Slovenian on the Slovenian pages.
- To deploy: pull and web build. The lakes come with `python -m soca_fm.infra lakes`; reservoirs show it at once.

## 2026-12-22: Lakes as objects (code)

- `python -m soca_fm.infra lakes`: the lakes of the state water cadastre as water bodies, and the gauges on them (D-136).
- To deploy: pull; `python -m soca_fm.infra lakes` (reads the file `areas` that the reservoirs came from; without it first `python -m soca_fm.ingest drsv_hidro --layers areas`); `jobs restart api`.

## 2026-12-22: A citizen sensor that has failed opens no alert, D-138 (code)

- Two weather chips of Sensor.Community (Deskle; Ljubljana, Štepanjsko naselje) send about -148 °C and 640 hPa. What a chip says in such a quarter hour is now flagged `invalid`, its humidity too, which no longer hides the PM measured beside it. The page of the place and of the series say that the value is not usable.
- An open `range` alert ends as soon as the newest value is flagged invalid, for every source; before, it stayed for four days.
- To deploy: pull, web build, `jobs restart sensor_community_live` and `jobs restart rules`. The daily run of the archive then flags the current month again; earlier months stay as they are.

## 2026-12-22: Weather stations in Austria: a poll no longer waits for a server that hangs (code)

- GeoSphere's server was slow and partly down from 16:37 on; polls of `geosphere` took up to 18 minutes. A usual poll now waits 45 s, twice, and leaves the rest to the next one, which asks for what is missing. History as before.
- To deploy: pull and restart the loop `geosphere`.

## 2026-12-22: The buoy Vida is read every day (code)

- New daily job `nib_buoy`: it asks NIB only for the days since the newest value (with a week of overlap), six small requests. Until now the year 2026 stood at 18 December.
- The air sensor of the buoy broke on 12 November 2026. Temperature and humidity are `invalid`, and so hidden, wherever its humidity is above 105 %: 63 pairs of values, 14 of the temperatures without any flag before. Nothing is deleted.
- NIB has no newer waves, currents or bottom temperature than 27 September, nor air values than 20 November.
- To deploy: a pull; the first run of the job sets the flags in the file of 2026.

## 2026-12-22: A dashboard of the buoy Vida, D-137 (code)

- New dashboard The sea off Piran: the buoy Vida (`buoy-vida`, restricted as its source): a drawing of the sea at the buoy with each value where it is measured and its age, the current by depth and hour, the year of the sea beside the years since 2008, surface against bottom with the oxygen, the roses of wind and waves, the highest waves. A new kind of widget, `buoy`, with these six views.
- Left out, and said so on the page: currents at 20 to 22 m, high waves without wind, air values that cannot be.
- To deploy: pull, `jobs restart api` (the new kind of widget), web build, `python -m soca_fm.api.dashboards sync`. The long views need the daily values since 2008 (`python -m soca_fm.store.maintenance aggregates`).

## 2026-12-22: The end of a year no longer freezes half a file, D-135 (code)

- A part of an archive that was fetched before its last day is asked for once more after it. Without this the last two weeks of 2026 would have been missing for good in six sources. No old file is asked for again (dry run on sentinel, reading only).
- The page Download of history counts such a part as missing.
- To deploy: a pull; the supervisor reloads itself; a web build for the legend of that page. The queue then asks once more for 36 parts (28 MB) by 15 January, 137 of ARSO in February (142 MB of files,
  of which only the last weeks are fetched) and 6 (9 MB) by May. Sources with a daily job complete their parts themselves.

## 2026-12-22: Operations: how the download of history goes, and what is missing (code)

- New tab History (`/ops/history`, `GET /api/v1/ops/history`): the unfinished sources on top, a bar per product and a strip of years with what is here, missing, not closed yet and what the provider does not have; below them the ones whose progress nobody can count, and the finished ones. The table of downloads has moved there from Jobs and logs.
- A download that only waits is told from one that works: why, behind which one, until when. From the notes that the downloads write already (`report_waiting`); `child.py` is as it was.
- `jobs/plan.py` writes the parts by year into `plan.json` under `detail`; what the supervisor decides by (`commands`) is unchanged.
- Seen on the way: a download is started again only while closed parts are missing, so the current year of the finished ones stays as of the day it was fetched (18 to 22 December). The page says so; it is not changed.
- To deploy: pull (the supervisor reloads itself, the parts by year come with its next count, within 30 minutes), `jobs restart api`, web build.

## 2026-12-22: The Austrian gauges in the web application (code)

- The dashboard Rivers and sea across the border has the Drava at Lavamünd and the Mura at Mureck too, before they reach Slovenia. The credit of `ehyd` says that its readings are not validated, and its page what cannot be compared. The note on `geosphere` says which maps have its stations.
- To deploy: pull, web build, then `python -m soca_fm.api.dashboards sync`.

## 2026-12-22: Map of objects: symbols with shapes of their own

- The white line drawings in a coloured circle could not be read at the size of the map. Each type is now a solid shape in its group's colour with a pale edge: a flame, a shield, a cross, a lightning bolt, a dam, a fuel pump, a train. The list beside the map has the same ones.
- Most shapes are from Maki and Temaki, map symbols in the public domain (CC0 1.0); their paths are in `glyphs.ts`, with the name of the original beside each. No new package.
- Where places crowd, the rare types are drawn over the common ones, so that a power plant is not hidden by fire stations. The chosen object has a dark edge around the pale one.

## 2026-12-22: Rivers in southern Austria, live (deployed on sentinel at 17:55)

- New source `ehyd`: the discharge of the Drava, the Mura and their tributaries above the border, and the level of seven lakes in Carinthia (D-133).
- To deploy: pull, `jobs restart loader`, wait for the first load of `ehyd`, then `jobs restart registry` once and `jobs restart api`; a web build for the name of the source. The supervisor starts the loop `ehyd` (do not start it by hand).

## 2026-12-22: Graphics card and temperatures of the machines, the map within 10 km of the border, coloured arrows (code)

- Machines: load, memory, temperature and power of an NVIDIA card (`nvidia-smi`, at most 10 s; after a failure asked again in 10 minutes), with their curves of the day; the temperature of the processor where the system tells it (Linux; Windows does not). RAM is in the units it is sold in, 256 GB and not 275, with the part that WSL (Docker with the database) holds.
- Slovenia now and the maps of a quantity: only stations in the country and up to 10 km outside it; the others are not in the count, the scale or the table.
- An arrow up is green and an arrow down red, everywhere: records of the last day, forecasts, wells.
- To deploy: pull (the supervisor reloads itself), `jobs restart api`, web build; pull on atena too for the temperature of its processor.

## 2026-12-22: A new source may be met by two processes at once (code)

- When `geosphere` was deployed, the loader and the registry were restarted together, both made its row in `source`, and the first live file failed (UniqueViolation on `source_name_key`); its notice was put back by hand. `registry.sources.ensure` now lets the second one wait and read the row of the first.
- To deploy: pull, `jobs restart loader` and `jobs restart registry`.

## 2026-12-22: The pages of Operations put in order (code)

- Machines: the day curves stand on one line, in a card and between the cards; free disk space is drawn against the size of the disk. The database says what it is, PostgreSQL with TimescaleDB and PostGIS (`extensions` in `/ops/machines`). atena is asked every 5 minutes, so a record of that age is no longer orange.
- Live services: state, last runs and age have fixed places; on a phone each cell names its machine. Processes: what each job does in place of "running". Overview has the title of the other pages, so the tabs stay in place.
- Jobs and logs: a log opens under its job, a job that always runs says when it last wrote, finished downloads are folded. Loader: the busiest sources first, those without a new file in one line.

## 2026-12-22: The river of a gauge on its page (code)

- The page of a place says which river or water it measures, for ARSO's gauges and for the Italian ones, and the country of a place abroad. A cold mountain station of a weather service is no longer counted among impossible values. The registry keeps the `river` of `pc_fvg` as `water_body`, as it does for ARSO.
- To deploy: pull, `jobs restart registry`, web build.

## 2026-12-22: Alerts: values that look wrong apart from data that do not come, D-132 (code)

- New class `values` beside `data`: a jump, a spike, a flat line, an impossible value, a value far from its neighbours. The page Alerts opens for operators with hazards and these; the silent sensors are one click away. A count of their own in the menu and on the operations page.
- Deployed on sentinel at 16:11 (af3d0e2).

## 2026-12-22: Shorter CI (code)

- A pull request that changes only `.md` files runs the secret scan and the tests that read documents; the rest of CI is left out. A branch is tested by its pull request only, no longer a second time by the push; a branch without a pull request is not tested. After a merge everything runs on `main`, as before.
- To deploy: nothing beyond a pull.

## 2026-12-22: Stations abroad are told apart (code)

- `/latest` says the country of a place abroad. Rankings on the dashboards leave such places out; on the maps of a quantity they carry their country, and a station beyond the edge of the map no longer counts or stretches the scale. Where a station gives the mean wind and the gust at the same time, the map shows the mean.
- To deploy: pull, `jobs restart api`, web build. Before the stations in Austria (`geosphere`) go live.

## 2026-12-22: Weather stations in southern Austria, live and since 2021 (deployed on sentinel at 15:50)

- New source `geosphere`: 51 stations of GeoSphere Austria, every 10 minutes, with the provider's checked archive in the same series (D-131). The smallest plausible air pressure is now 600 hPa (Sonnblick, 3109 m, has about 690).
- To deploy: pull, then `jobs restart registry`, `loader` and `api`, and a web build for the name of the source; the supervisor starts the loop `geosphere` and the download queue `noauth:geosphere` (do not start them by hand). After the first load `jobs restart registry` once more. The queue brings about 113 million values (71 months, about 230 MB of Parquet) in an hour or more.

## 2026-12-22: Plan 21 begun: a level that changes at once is an alert, D-130 (code)

- ELES's report put most of its series at or near zero and left them there; Slovenia's consumption fell to about a fifth. No rule saw it. New rule kind `jump`: a warning for each consumption series of ELES, and one alarm for the source when four or more series jump within an hour.
- Deployed on sentinel at 15:29 (1b79b43): pull, web build, `rules sync`, `jobs restart rules`.

## 2026-12-22: The Italian gauges in the web application (code)

- Wherever values of `pc_fvg` are shown, the credit says that they are not validated; the pages of the source and of its series say what cannot be compared. A new dashboard, Rivers and sea across the border, has the Soča at Gorizia, the Vipava at Savogna d'Isonzo, the Natisone, the Slizza, the sea level at Trieste and the waves off Grado. The days above a source's variables no longer cover each other when it is a day old.
- To deploy: pull, web build, then `python -m soca_fm.api.dashboards sync`.

## 2026-12-22: Correction: the gauge at Savogna d'Isonzo is on the Vipava (code)

- PR #250 called `pc_fvg:165` the Soča. It stands on the Vipava, near where it joins the Soča; the Soča's discharge is `pc_fvg:66:discharge_m3s` (Gorizia idro). Values, keys and units are unchanged. Series of ten gauges now name their river in the metadata.
- To deploy: pull, `jobs restart pc_fvg` right after one of its polls, `jobs restart loader`, and `jobs restart registry` after the next poll was loaded.

## 2026-12-22: Slovenia now: names in Events by hour are whole (code)

- The names of the kinds take the room that the longest needs; "Emergency interventions (112)" ran under the graph.
- To deploy: pull and web build.

## 2026-12-22: The board shows risks only where they matter, D-129 (code)

- Municipalities at risk of floods, landslides and fires are on the situation board only where ARSO warns of rain, floods or fire, or a river is or is expected to be high. The number of people follows the strength of the warning: a 10-, 100- or 500-year flood, and so for the grades of landslides and fires. The page behind the board lists all three. On a quiet day there are none on the board.
- To deploy: pull and web build.

## 2026-12-22: Rivers and sea across the Italian border (deployed on sentinel at 14:50)

- New source `pc_fvg`: gauges of Friuli Venezia Giulia's civil protection, among them the Soča below the border, every 15 minutes (D-128). New quantity `sea_level_igm`.
- To deploy: pull, then `jobs restart registry`, `loader` and `api`, and a web build for the name of the source; the supervisor starts the new loop `pc_fvg` (do not start it by hand).

## 2026-12-22: Operations: how much works, and shorter counts (code)

- Every group of the overview says how many of its parts work. Tiles of sources have the colour of their field. Counts in the data flow and the loader are written 1.94M, the exact number in the title; the delay of the loader is given in minutes from two minutes on.
- To deploy: pull and web build.

## 2026-12-22: Catalogue: numbers, licences and colours (code)

- Large counts are written 1.94M, the exact number stays in the title. A licence is named by its short name in the table of sources, the whole text is on the page of the source. Every series has the colour of its field in the lists and in its charts.
- To deploy: pull and web build.

## 2026-12-22: Situation in detail: a larger map, events by kind (code)

- The map fills the page until something is chosen. Events have the colours of the board, an earthquake is named with its magnitude.
- To deploy: pull and web build.

## 2026-12-22: Situation board: events in the colour of their kind (code)

- A fire is red, an accident violet, a natural disaster blue, a closed road grey, an earthquake by its magnitude; new events glow as before. Until now events were dark, and orange while new, whatever they were.
- To deploy: pull and web build.

## 2026-12-22: Dashboards: a card has the colour of its field (code)

- Discharge is blue, air green and electricity yellow on every dashboard; the colour went by the position of the card. A curve of temperature has at every height the colour of that temperature, as on the maps, also on the pages of series. Names of thresholds stand over their lines, not through them.
- To deploy: pull and web build.

## 2026-12-22: Scenarios: water is blue, people are orange (code)

- The flood zone is blue and the residents orange; before it was a violet zone over blue municipalities. Totals have icons and colours, municipalities a bar of their residents, facilities the colour of their type; two results stand side by side with the difference also in per cent.
- To deploy: pull and web build.

## 2026-12-22: Alerts in cards, incidents in the colour of their kind (code)

- ARSO's warnings, what the forecasts expect, our own alerts and the incidents of the day each have a card with its title; the credits of one no longer stand between two others. Fires, crashes, closures and earthquakes have the colours of every page, earthquakes by magnitude.
- To deploy: pull and web build.

## 2026-12-22: Forecasts: shorter, by place, and where it goes (code)

- The quantities of one place stand together, 30 rows before one asks for all, an arrow for rising or falling. Where nothing higher is ahead than now, the row says the value at the end and not a "highest" in the next hour. Curves in the colour of their field.
- To deploy: pull and web build.

## 2026-12-22: Map of objects: the police in blue, plain dots from far (code)

- Police stations have a dark blue of their own among 912 fire stations. Over the whole country an object is a filled dot in its colour; its pictogram comes with zooming in, once it can be read.
- To deploy: pull and web build.

## 2026-12-22: The map in the shared colours (code)

- Temperature over the country in the fixed colours of its degrees, kinds of events in the colours of every page, cells of earthquakes by the strongest magnitude (D-127). Smaller dots over the whole country, larger from near; names of sources in full, counts in full.
- New: `magnitude` in the cells of `GET /api/v1/events/summary` and `/events/density`.
- To deploy: pull, web build, restart of `api`. No migration.

## 2026-12-22: Slovenia now, colours and details (code)

- New colours and number format for every page (D-127). The numbers at the top have icons, colours and what the last day brought; wider bars for rain and snow; the latest events say where; credits are short.
- New: `GET /api/v1/growth`; `magnitude` in the hours of `GET /api/v1/events/summary`.
- To deploy: pull, web build, restart of `api`. No migration.

## 2026-12-22 05:55: Deployed, road sections are no longer counted as time series (D-126)

- sentinel at `24dd9eb` (#237): `jobs restart loader`, `registry sync --source nap --force` (156,690 rows marked `reading` in 28 s), `jobs restart api`, web built.
- The first page now says 83,008 time series, 1,844,035 events, 1,173,376 buildings, 30,785 places and facilities, 156,690 road sections.

## 2026-12-22: Road sections are no longer counted as time series (code)

- Asked by the owner (D-126). The travel times of NAP's road sections are single readings: the registry marks them `reading`, and the counts, the catalogue, the list of series and the map of measurements leave them out. The first page now also counts events, buildings, places and facilities, and road sections; the page of a source shows its road sections apart. Nothing is deleted.
- To deploy: pull, `python -m soca_fm.registry sync --source nap --force` once (it marks about 156,500 rows), `jobs restart api` and `jobs restart loader` (it registers new sections), `npm run build` in `web`. No migration.

## 2026-12-22: Three downloads of history that could not get further (code)

- `efas_historical` is asked by quarter, not by year: a year costs 4464 at the provider and 1500 is the limit, a quarter costs 1116. It starts in 1992, where version 5 starts. About 140 requests.
- EFAS files are asked for only when their last day is released (forecasts after 30 days, the history after 6; we wait 32 and 8). Before, the newest months were refused each time.
- `cdse_stats` downloads Sentinel-2 NDVI only, which is complete. Sentinel-1 and 5P come from Earth Engine (D-019); the queue still asked CDSE for them, without the processing units.
- To deploy: pull; the supervisor reloads itself. No migration.

## 2026-12-22: ELES's load and production every 15 minutes (code)

- `eles_slovenija` runs every 15 minutes instead of every 6 hours and takes the last two days only; the open months once a day (D-125). The load of Elektro Ljubljana's network is among its series.
- `elektro_ljubljana` stays weekly: it is a yearly edition, and 2024 is the newest there is.
- To deploy: pull; the supervisor reloads itself. No migration.

## 2026-12-22 04:47: Deployed, the switch-off of forecast warnings (D-124)

- sentinel at `3d64b72` (#230, #231): `rules` and `api` restarted, web built. No group is switched off; the first can be judged about 28 December.
- Two sessions pulled at the same second, so one pull failed with "local changes would be overwritten". Nothing was changed by hand: the other pull had finished it, and the checkout is clean.

## 2026-12-22: Plan 13 closed; a forecast that does worse than naive warns of nothing (code)

- Asked by the owner (D-124). Over 30 days of live scores, from the seventh day of scores on: the group's open forecast warnings end, none opens, and the page Operations marks the group. No group is below zero now.
- Plan 13 is done. To the backlog (`PLAN.md` §7a): traffic, event scores by the hour, the catchments abroad, providers' forecasts as scored models, more inputs for groundwater. MSTL is dropped.
- To deploy: pull, restart `rules` and `api`, `npm run build` in `web`. No migration.

## 2026-12-22: Plan 15, Operations in the menu says how many parts of the system need attention (code)

- Asked by the owner. The number is that of the heading on the page Operations: components, processing (rules, forecasts, messages, scenarios), live sources and stalled downloads. Amber, red when a part is broken, "!" when the system does not answer. Alerts on measured values are not in it. Operators and admins see it.
- The rules' alerts on sources are not added: they copy the scheduler's problems, which are counted already.
- To deploy: pull, `npm run build` in `web`. No migration, no restart.

## 2026-12-22: Plan 14, four of the six acceptance checks met (documents)

- The time a scenario may take is changed (D-122): one municipality 30 s, the whole country 2 minutes. Measured on sentinel: 2.3 s for Celje, 85 s for the country (computed and rolled back, nothing saved).
- Ticked with their evidence in `plan/14-scenarios.md`: time, limits with every result, the same answer twice, no access without a login. Open: tests and validation of all four types; types 2 to 4 are not built.

## 2026-12-22 03:40: Deployed, the groundwater forecast

- sentinel and atena at `74d4de3` (#219). On sentinel: `data\forecast\groundwater_mix.npz` put in place (30 MB, SHA-256 `62a7ea85d46017e2...`; not in git), `forecast` and `api` restarted, web built.
- First forecast stored at 03:39: issue time 21 December 08:20 UTC, 95 wells, seven days. `persistence` and `seasonal_naive` have only the first days of most wells: their band needs 30 differences, and the hourly record is five weeks old. They fill by about 28 December.
- Today's pages of the wells were asked at night, before the change, so in the forecast of 22 December half of the wells start from 20 December.

## 2026-12-22: Plan 13, the accuracy of the models as in the owner's paper (code)

- Asked by the owner, after Figure 1 of Klančič and Kenda (SiKDD 2024): grouped bars of R², a group for every prediction horizon, a colour for every model, on the Forecasts page and the page of a model. The plots of RMSE (#228, live from 04:34) are gone; the page of a series has bars of its RMSE.
- To deploy: pull, `npm run build` in `web`. No restart.

## 2026-12-22: Plan 13, the accuracy of the models as plots (code)

- Asked by the owner, in place of the tables: RMSE by hours ahead, a line for every quantity and a plot for every unit, on the Forecasts page and the page of a model; there also R² of all models of the group. The page of a series shows the RMSE on history beside that of the issued forecasts. The skill, the percentages and the share inside the band are no longer shown; the API still gives them.
- To deploy: pull, `npm run build` in `web`. No restart.

## 2026-12-22: Plan 13, the Forecasts page broke on an answer kept by the browser (code)

- After the update of 04:11 the page showed "Unexpected Application Error!" where the browser still held the answer of the version before (it may for 5 minutes): `errors` had no `rmse` in it. Rows without the number are now left out.
- To deploy: pull, `npm run build` in `web`. No restart.

## 2026-12-22 04:11: Deployed, RMSE by prediction horizon as a table, measured values until they end

- PR #224: pulled aa76d65, `jobs restart api`, `npm run build`. `forecast` was not touched. Checked live: the tables of rivers, air and sea, the small map of the wells, the chart of one well.

## 2026-12-22 03:54: Deployed, groundwater on the Forecasts page and fewer false data warnings

- PR #220: pulled 43ec3a6, `registry sync` (5,200 series rewritten in 46 s, 138 of them live series of wells), `jobs restart api`, `jobs restart rules`, `npm run build`. `forecast` was not touched.
- Checked live: 95 wells, the map, the chart of one well, the graphs of the rivers. The three warnings of the charging totals closed at once; the 46 of the wells close with the next reading of each well (about 07:00) and should not come back at 13:00.

## 2026-12-22 02:53: Deployed, fast scenarios and pages that reload after an update

sentinel at the merge of #217 (with #173): web built, `scenarios` restarted. Celje at 100 years, run again: 2.3 s instead of 461 s, every row of the result the same.

## 2026-12-22: Plan 15, a page open during an update loads itself again (code)

- After a web build an open page could show "Unexpected Application Error!": it asked for a part whose name belonged to the old build. It now loads itself again, at most once in half a minute (`web/src/reload.ts`). Pages opened before this is deployed still need a reload by hand.
- To deploy: pull, `npm run build` in `web`. No migration, no restart.

## 2026-12-22: Plan 13, groundwater forecast for seven days (code)

- A new forecast group `groundwater`: daily means of the level at the wells with an hourly page, seven days ahead, once a day at 08:20 UTC, by the mean of three models of our own (`groundwater_mix`, D-121).
- ARSO's pages of the wells are asked between 06:40 and 08:10 UTC, after the wells that report once a day.
- To deploy: put `groundwater_mix.npz` into `data/forecast`, pull, `jobs restart forecast`, build the web. No migration, no new library.

## 2026-12-22: Operations, the alerts on sensors and sources beside Operations; the key to atena (deployed)

- Asked by the owner: the 75 alerts on sensors and sources are about the data, not the alerts of the situation. They are now a badge of their own beside Operations, next to the number of parts of the system in trouble (plan 15, #227). Beside Alerts: official warnings, hazard alerts, expected thresholds and incidents, as before.
- The operations page no longer has "Slovenia now" (official warnings and hazards): that is the situation, on its own pages; operations is about the system.
- The operations pages ask again by themselves; beside their tabs they now say when the last answer came and when they ask again ("updated 05:12:30, again in 25 s"). The periods are in one place, `EVERY` in `api/queries.ts`.
- Data flow page: registers count (places, buildings, grid cells, hazard zones, as last imported), in a column and store of their own, and a source that has only registers is "downloaded whole", not "collected live". Forecast values count too (ECMWF had 34 million, shown as 0).
- Live page: a row opens its log under itself, at its newest lines (it stays there as the log grows, unless one scrolls up). Rows in trouble are on top, the worst first, then by name. A job that runs now and then is fresh when its last run went well, also when nothing new came: official warnings, ECMWF, ENTSO-E and the wells looked late only because their last write was old.
- sentinel has a key of its own for atena, without passphrase (`id_atena_tunnel` in the user's `.ssh`), set as `SOCA_FM_ATENA_KEY` in `configs\secrets.env`. On atena it is in `authorized_keys`, limited to sentinel's address, with no pty and no forwarding of agents or X11. The old `authorized_keys` is kept as `authorized_keys.bak-20261222`. `arso_live` was restarted to use it (D-123).

## 2026-12-22: Operations, ARSO's way through atena watched (code)

- Asked by the owner after a look at the operations pages: ARSO was the trouble.
  - ARSO does not answer sentinel directly; everything goes through the ssh tunnel to atena, which failed five times on 21 Dec.
  - The pull of missed polls took the same polls of 21 Dec every half hour and merged the day again.
  - The Live page showed atena's arso_live as late for feeds sentinel has.
- The operations alerts now show the tunnel down (critical), ARSO not answering sentinel directly and ARSO paused (warnings). The tunnel is tried three times. The pull remembers what it took. atena standing in is judged by the feeds it covers (D-123).
- The menu's number beside Alerts counted hazards only, while the status page shows operators the rules' alerts on sensors and sources too (71 and 3 against 1). Operators now see those in the menu as a badge of their own.
- The cause of the tunnel failures: sentinel's key has a passphrase, so ssh depends on the agent. `SOCA_FM_ATENA_KEY` lets a key of its own, without passphrase, be used for ssh to atena.
- To deploy: pull, `npm run build` in `web`, `jobs restart api`, `jobs restart arso_live` between two polls. Then the key (D-123).

## 2026-12-22: Plan 11, citizen sensors live (code)

- Asked by the owner: the citizen sensors were a day behind. `sensor_community live`, a new loop `sensor_community_live` on sentinel, asks Sensor.Community's live API for Slovenia every 5 minutes (about 2 kB, only the last 5 minutes). Same series as the archive, 15-minute means; the archive's day replaces them the day after (D-120).
- To deploy: pull, then the supervisor starts the new loop (do not start it by hand).

## 2026-12-22: Plan 14, scenarios count facilities in seconds again (code)

- With the fire and police stations (approximate positions) the count of facilities in a flood zone took minutes: the first run on sentinel, Celje at 100 years, took 7 min 41 s. The query starts from the facilities now, and with municipalities chosen only from those that touch them. Measured on sentinel, the same answers: 39 for Celje, 108 for Ljubljana. The whole country takes about 27 s.
- To deploy: pull, `jobs restart scenarios`. No migration.
- PR #169 (`L-OSM`) was deployed on 21 December at 19:46.

## 2026-12-22: Plan 11, citizen PM in fog is no measurement, late days are judged (code)

- Asked by the owner: Sostro's citizen sensor showed PM10 above 1,000 ug/m3 for days and no alert came. Not a unit: the sensor reads 999.9 at most, its humidity was 100 % throughout, and ARSO's stations nearby had 3 to 20. Fog, counted as dust.
- `sensor_community`: PM is flagged `invalid` where the same place's humidity is 95 % or more, and at the top of the sensor's range. December is read again each day, so its values get the flags on the next run.
- `neighbour_pm` looks back two days, for the archive's day that comes the day after (D-119).
- To deploy: pull, `jobs restart rules`. No migration.

## 2026-12-22 02:30: Deployed, the page of dashboards in groups; the daily report stays on request

- sentinel at `e03ef87` (#213): API restarted, ten dashboards synced, web built. Looked at as an administrator: five groups, room for five cards to a row.
- Owner's decision: the daily report is sent on request only. Nothing was scheduled; the item left the backlog.

## 2026-12-22: Plan 16, smaller cards in groups on the page of dashboards (code)

- Asked by the owner: four or five cards to a row on a desktop, in groups (Current situation, Environment, Safety and hazards, Energy and transport, System), and "New dashboard" is a button.
- The group is `category` in the dashboard's document and is chosen in the editor; one without it stands under Other. The list `GET /dashboards` returns it.
- To deploy: pull, `jobs restart api`, `python -m soca_fm.api.dashboards sync`, `npm run build` in `web`. No migration.

## 2026-12-22: Plan 16, load times measured and the first daily report mailed (deployed)

- `reports/browser.py` (#208) on sentinel since 01:45, with `websockets` 17.4 in its `.venv`. A report made there is whole: six pages, all nine widgets. One was mailed on request at 01:56 and received.
- All ten dashboards, logged in as an administrator, second load in Chrome: 10 to 13 API calls, the last answer after 0.4 to 0.6 s, none failed. With these two all six checks of plan 16 have passed. What the plan names and nobody has built is in the backlog (`PLAN.md` §7a).

## 2026-12-22 02:09: Deployed, radioactivity as a group of its own on the map

sentinel at `027955c` (#209): web built, API restarted. Checked: 73 stations under Radioactivity for a logged-in admin, none for a visitor; the chart of Iskrba and the list beside it end at the same value and time.

## 2026-12-22: Plan 17, radioactivity has a group of its own on the map (code)

- Asked by the owner: URSJV's stations are no longer under Air but under Radioactivity, with their own colour, on the map, in the catalogue and on the pages of the state. Stations are coloured by their newest reading: from 250 nSv/h warning, from 500 nSv/h alarm (the levels of the alert rules), grey without a reading for 6 hours. Who sees them does not change: the source stays restricted.
- The sources in the layers of the map have short names; the full title is in the hover.
- The end of a series was up to an hour behind its latest value (the loader writes `series.last_ts` once an hour), so a chart ended early and a list gave the newest value an older time. The API now takes the time of `series_latest`.
- Looked at: from 10 to 18 December most of URSJV's stations have no values (16 of 72 on some days). Its site has none either; the daily job reads the year again, so values filled in later will come.
- To deploy: pull, `npm run build` in `web`, `jobs restart api`. No migration.

## 2026-12-22: Plan 13, air quality by the hour without downloading what we have (code)

- `arso_live` asks for ARSO's last hour of air quality (7.5 kB) every hour, and for the 7-day file (1.2 MB) only to fill an hour it missed (D-117). Unchanged answers of every ARSO feed are not downloaded again (ETag). About 0.2 MB a day instead of 4.8 MB.
- Air quality is at most about an hour behind ARSO, not up to six: the stale alerts on NOx, NO₂ and CO at working stations end. MB Vrbanski's NOx stays alerted: ARSO itself has none since 21 December 17:00.
- To deploy: pull, `jobs restart arso_live` right after one of its polls; the same pull on atena. No migration.

## 2026-12-22: Plan 16, the daily report waits until the page is whole (code)

- The first report made on sentinel (01:35, sent to nobody) was printed while most widgets were still loading, and passed as good because only its size was checked. The browser is now led over its debugging port (`reports/browser.py`): it prints when every widget is drawn and nothing is loading. A widget that failed or a refused request means no report.
- New package `websockets` in the extra `api`.
- To deploy: pull, `uv pip install "websockets>=14"` (or the extra `api` again). No migration, no restart.

## 2026-12-22 01:35: Deployed, indicators and the daily report on request

sentinel at `b0d8273` (01:18: API restarted, `ops-collection` and `data-quality` made, `rivers` and `air` changed, web built) and at `ed83609` (01:35: `daily-situation` made).

## 2026-12-22: groundwater live (D-118)

- `arso_live` has a feed `wells`: the newest depth and temperature of about 70 wells, every 30 minutes, from one page. New service `arso_wells`: the hourly record of 127 wells, once a day.
- An unchanged answer of ARSO no longer lets atena take a feed over.
- D-116 was deployed on 22 December at 01:39 (sentinel) and 01:39 (atena). atena took all four feeds, and gave them back one by one as sentinel got them.
- After the pull on sentinel: `jobs restart arso_live`; then pull on atena.

## 2026-12-22: Plan 16, a daily report on request (code)

- `python -m soca_fm.reports daily [--to ADDRESS]`: prints the new public dashboard `daily-situation` with Edge or Chrome without a window, keeps it as `data/reports/daily/<day>.pdf` and mails it to the addresses given, each by itself. Without `--to` nothing is sent.
- The browser is not logged in, so a report holds public data only. Nothing is made while the site does not answer or the loader is over an hour behind.
- It is not scheduled, and it does not read `subscription`: who gets it every morning is still to be decided (plan 20).
- The charts of `public` have titles in both languages.
- To deploy: pull, `python -m soca_fm.api.dashboards sync`. No migration, no restart. `SOCA_FM_BROWSER` only if the browser is somewhere unusual.

## 2026-12-22: Plan 11, fuel prices of 0.001 no longer alerted (code)

- A price of 0.001 from goriva.si is a fuel the station does not sell, not a faulty value: the rule `range` no longer opens alerts on it (D-111). About 30 open alerts (SHELL's 95 and premium diesel) end at the next passes. Typos such as 1020 are still alerted.
- To deploy: pull, `jobs restart rules`. No migration, no rules sync.

## 2026-12-22: Plan 16, indicators with a written definition, and dashboards for the team (code)

- `src/soca_fm/indicators/indicators.csv`: every number on a dashboard that is more than a measurement, with its definition in both languages, formula, unit and owner. `GET /indicators` lists them, `GET /indicators/{code}` has the values of the twelve that are worked out when asked for (D-110). `python -m soca_fm.indicators [code]` does the same at the command line.
- Widgets that show one have an "i" with the definition. New widget `indicator`: number, list or map.
- New dashboards `ops-collection` and `data-quality`, both drafts; their numbers need the scope `ops`. `rivers` shows the gauges by ARSO's high-water levels, and rain; `air` the days above the PM10 limit this year.
- A test holds every indicator on a dashboard file to a definition and to a test of its own.
- Not built: a calendar of coverage per source, the time until a river reaches a level.
- To deploy: pull, `jobs restart api`, `python -m soca_fm.api.dashboards sync`, build `web/`. No migration.

## 2026-12-22 01:26: Plan 17, the second factor is optional, with a QR code, deployed on sentinel

- The owner decided it (D-115): an `operator` or `admin` without a second factor gets the full role at login. My account has a section to set one up, with a QR code, and to turn it off. Who has one gives the code as before.
- PR #199: pulled 6be8209, `npm ci`, `npm run build`, `jobs restart api`. No migration. `SOCA_FM_REQUIRE_SECOND_FACTOR` is not set on sentinel; `1` in `configs/secrets.env` brings the duty back.
- The account `admin` has a password since today, set by the owner.

## 2026-12-22 00:59: Deployed, the dashboard for everybody

sentinel at `92e9574`: API restarted, `public` made, web built. `/dashboards/public` answers without a login.

## 2026-12-22: Plan 16, a dashboard for everybody (code)

- `public`, "Slovenia today": ARSO's official warnings, a map with a choice of quantity, the Sava at Litija, temperature in Ljubljana, PM10 in Celje, the highest rivers, and what the site is. Marked as a draft. Our own warnings are not on it (O-5).
- New widget `official_warnings`.
- A dashboard of class `public` may only name series that are public and from a public source: `PUT /dashboards/{slug}` answers 422, and `python -m soca_fm.api.dashboards sync` leaves such a file out. A test asks, as nobody in particular, for everything the public files show, beside hidden values of the same quantities.
- To deploy: pull, `jobs restart api`, `python -m soca_fm.api.dashboards sync`, build `web/`. No migration.

## 2026-12-22: The backlog: checks that need days of use leave the plans

- Decided by the owner. Moved from plans 13, 16 and 18 to plan 20, each with a short form that stays in its plan where one is possible: the week of use of every dashboard, five daily reports in a row, 24 issue times in a row, 30 days of probe data, the old site's two weeks. Plan 13's short form is met. `PLAN.md` §7a also names three things that were left over from closed plans.

## 2026-12-22 00:41: Plan 13, PM10 at six more stations deployed on sentinel

- `main` at `355b110`: `jobs restart forecast`, between two issue times. Compared before and after: of 3,920 series only the six have another history. Their first forecast is that of 02:20 UTC.

## 2026-12-22: atena judges by sentinel's data; the official warnings on both machines (D-116)

- atena no longer waits for sentinel to name what it is missing: it reads how long ago sentinel last stored values of each ARSO feed, and collects what is too old. A raw answer without values no longer counts.
- `/api/v1/ready`: `feeds_age_s` and `feeds_paused` in place of `hand_over`.
- `meteoalarm` also runs on atena; `pull_backup` takes over the changes sentinel missed.
- After the pull on sentinel: `jobs restart arso_live` and `jobs restart api`, then pull on atena. Until sentinel's next poll of the air (every 6 hours) atena collects the two air feeds once, because their age is not known yet.

## 2026-12-22: Plan 11, false data warnings of wells and of the national charging totals (code)

- Asked by the owner. 23 wells report once a day, and the rule `stale` called them silent after 6 hours: 46 warnings every afternoon. The live series of a well now carry `meta.silent_after_h` = 36, which the rule respects; for all others nothing changes.
- The valid range of `charging_points` reaches 20,000 (was 1,000): the totals of the country (4,561) are no longer called impossible, by the rule `range` or by a chart. It holds for single sites too.
- To deploy: pull, `python -m soca_fm.registry sync`, `jobs restart rules`. No migration.

## 2026-12-22: Plan 13, RMSE by prediction horizon as a table, a small map of the wells (code)

- Asked by the owner: the graphs of the usual error, put in a few hours earlier, are replaced by one small table, RMSE by prediction horizon (`errors` in `/forecasts` now has `rmse` in place of `mae` and `mae_reference`). In the list each place has its RMSE.
- In every chart and small curve measured values are shown as long as there are any, and the forecast only after the last of them, going on from it (asked by the owner). What a forecast said of the hours already measured is no longer drawn.
- The map of the wells is 380 px wide, with its sentence and legend beside it.
- To deploy: pull, `jobs restart api`, `npm run build` in `web`. No migration.

## 2026-12-22: Plan 13, groundwater on the Forecasts page, and errors that can be read (code)

- Asked by the owner. Groundwater (its forecasts are PR #219): a map of where the water rises and falls in seven days, and per well the depth now, in seven days and the change; it can be ordered by the change. The mean of a day is drawn in the middle of the day.
- The live feed of a well has no forecast; its page now leads to the hourly readings that have one (`beside` in `/series/{id}/forecast`).
- For every group the percentages against the reference are replaced by graphs of the usual error in the unit of what is measured, by lead time, beside that of a simple guess (`errors` in `/forecasts`), with a sentence that says what it is. In the list each place has its mean error and R².
- To deploy: pull, `jobs restart api`, `npm run build` in `web`. No migration.

## 2026-12-22: Plan 13, PM10 at six more stations is forecast (code)

- Zagorje, LJ Bežigrad, MB Titova, CE bolnica, NG Grčna and Koper had no forecast of PM10: `eea_aq` has two hourly series for each, one that ended years ago (2008 to 2011) and one that runs, and of several none was used. Now the one still measured when the live series began is used, if there is exactly one. Checked on sentinel from 11 to 18 December: 168 hours at each station, correlation 1.000 with the live values, mean difference 0.25 µg/m³ (rounding).
- To deploy: pull and restart the forecast job.

## 2026-12-22 01:08: atena takes over single feeds of ARSO, deployed on both machines

- PR #194: pull on sentinel and `jobs restart api`; pull on atena. No hand-over has happened yet.
- The reboot of sentinel on 21 December (down between 06:57:58 and 07:04:50, not a clean shutdown, cause not known) is recorded as the reboot test of plans 01 and 04: everything came back without a person.

## 2026-12-22: atena takes over single feeds of ARSO (code)

- Until now atena collected `arso_live` only when sentinel was silent as a whole. Now sentinel hands over the feeds it has not got for 1.5 of their periods, and takes them back when it has them (D-109). New field `hand_over` in `GET /api/v1/ready`.
- To deploy: pull on sentinel, `jobs restart api`; pull on atena. The supervisors start again by themselves. No migration, `web/` need not be built (only its types changed).

## 2026-12-22 00:20: Plan 16, year calendars and the board's six hours deployed on sentinel

- `main` at `21035e4`: `python -m soca_fm.api.dashboards sync` (`air` and `energy` changed), `npm run build`. Checked as a visitor: both calendars get their days (352 and 366), `/board` and `/situation` load without errors. Interventions are not shown to visitors, so the six hours are checked by tests only.

## 2026-12-22: Plan 16, year calendars of air and electricity (code)

- `air`: a calendar of the daily PM10 in Ljubljana, from the European Environment Agency's hourly values (the series of ARSO's live feed begin on 2026-12-11). `energy`: a calendar of the daily load in place of the chart of lignite, so that the dashboard stays at 15 calls.
- To deploy: pull and `python -m soca_fm.api.dashboards sync`. They need the daily averages of the past year (below).

## 2026-12-22 00:46: Plan 15, the lines of NAP's road sections only for those who may see them, deployed on sentinel

- The owner decided it (D-108); it closes the open point of the entry of 00:33. PR #193: pulled 5caed3b, `python -m soca_fm.registry sync` (155,426 sections now `restricted`, 28 of them new), `jobs restart api`, which also empties its store of tiles. No migration, no web build.
- Checked as a visitor: no section in the tiles, in search or by its id (404). The ten travel-time routes ("LJ - KP") and the stations of NAP are public as before. A browser that had loaded the tiles between 00:33 and 00:46 may keep them for up to six hours.
- An account sees the sections when its `data_class` is `restricted` or higher; new accounts begin with `public`.

## 2026-12-22 00:33: Plan 15, road sections on the map of objects, deployed on sentinel

- The owner: the map of objects said that 155,357 road sections are without a position. NAP's table of locations has them all (D-107). PR #190: pulled 5004c7f, `jobs restart api`, `npm run build`, `python -m soca_fm.ingest nap sections` (by hand, once: `raw/nap/files/sections_15943.csv.gz`, 27 MB), `python -m soca_fm.registry sync` (52 s): 155,398 sections placed and named, none left without a line. No migration.
- Checked as a visitor: lines from afar and near, tiles of 20 to 260 KB in 0.1 to 0.3 s, `/map/sites` 57 KB as it has no road lines. Gaps in a road are sections from which the feed has sent no travel time yet.
- PR #186 (names of the grid points of `eobs`) was deployed at 00:13: no place is called by a bare code.
- Open, for the owner: the lines and names are visible without logging in, as are all places, while the source `nap` is `restricted` (no public licence).

## 2026-12-22: Plan 16, the board shows interventions of the 112 for six hours (code)

- Decided by the owner: an intervention leaves the situation board six hours after it began (before: 24 hours). `/situation`, the alerts page and the number in the menu keep the last 24 hours. Earthquakes, police accidents and closed roads stay as they were.
- To deploy: pull and build `web/`.

## 2026-12-22: the daily averages of the past year filled in on sentinel

- With the owner's approval: `obs_1d` refreshed from 2025-12-15 to 2026-11-21, a month at a time, 36 s in all; about 60,000 rows of a day more in each month. The sources backfilled on 2026-12-20 had averages of the last 30 days only. Checked: four series of Energy-Charts have every day they have values for, equal to the mean of `obs`.
- Not done: `obs_1h`, and `obs_1d` before 2025-12-15 (`python -m soca_fm.store.maintenance aggregates` does both).

## 2026-12-21 23:42: Plan 16, ECMWF's forecast in a chart said correctly, deployed on sentinel

- `main` at `f5bb32e`: `jobs restart api`, `npm run build`. Checked: temperature keeps ECMWF's forecast, daily values no longer get it.

## 2026-12-21: Plan 12, pictograms on the map of objects (code)

- Points of most types are drawn as a white pictogram on a badge of their group's colour, in the map and in its list: following DTK 50 where it has a sign (a bridge's brackets, a dam's wall, a spring, P for parking), else the signs usual on web maps (an aeroplane, a fuel pump, a plug for charging, a flame for fire stations). Too small to read (zoomed far out) the badge is drawn alone.
- A reservoir or a lake is a point until it is 16 px across, then its area.
- Assumed supply areas are drawn as catchments are, an edge with hardly any inside; under the pointer they say that they are an assumption.
- Rivers and other lines of water are thinner from afar.
- To deploy: pull, `jobs restart api`, build `web/`. No migration.

## 2026-12-22 00:08: Plan 15 and 5, places have names that people use, deployed on sentinel

- The owner: names like `weather_drsi2 216` mean nothing. That station is now Pečica. The poller `nap` reads the operators' names from NAP's own tables once a day: road weather and wind stations, car parks, charging sites (D-106). Codes, series ids and values are as before.
- What has no name of its own is called after its settlement, or by words and its number ("Road section 1000"). Titles of alerts were changed with the names.
- PR #184: pulled acb87a6, `jobs restart nap` at 00:00 between two polls, `python -m soca_fm.registry sync` once by hand at 00:07, so as not to wait for the job: 157,470 places renamed, 155,377 of them road sections. No migration, no web build.
- Seen afterwards: 39 grid points of `eobs` still had the code of their region for a name; the rule now holds for every grid point (code; to deploy: pull, the job `registry` does the rest).

## 2026-12-21: Plan 16, ECMWF's forecast in a chart said correctly (code)

- The caption said "a point every 12 hours"; the newest run has one every 6 hours for three days, then every 12 and 24. It now says that the circles are the values and the line only joins them.
- Daily values and extremes (minimum, maximum) no longer get this forecast: it says what is at a moment.
- To deploy: pull, `jobs restart api`, build `web/`.

## 2026-12-21 23:27: Plan 16, dashboards with more colour and with the forecasts deployed on sentinel

- `main` at `f69d8f4`, with #178 and #179: `jobs restart api`, `python -m soca_fm.api.dashboards sync` (only `energy` changed), `npm run build`. Checked as a visitor: the charts of rivers, air and weather come with forecasts, except Zagorje PM10, which has no run; ELES is hidden from visitors, as it should be.

## 2026-12-21: Plan 13, ICON's rain tried on past data; the running total of rain deployed

- ICON is not collected for the river forecast: alone it is worse, averaged with ECMWF it is better rain but no surely better rivers (D-105). No code. The scripts and data are in the plan-13 outputs folder on sentinel (`icon_test.py`, `icon_rain.npz`).
- PR #177 at 23:08: pull on sentinel and atena, `jobs restart arso_live`. No `tp_12h_acc` had arrived by 23:27: since 22:29 the ssh agent on sentinel refuses to sign, so `arso_live` cannot take its way round over atena for meteo.arso.gov.si, which does not answer sentinel. `pull_backup` and `peer_status` fail for the same reason. It was so before the pull; also seen this morning at 09:05. A restart of the service `ssh-agent` at 23:44 did not help; the owner loading the key again did, by 23:47. Why the agent stopped is not known. The first running totals came at 00:07 on 22 December, from 99 stations; the weather between 22:06 and then is missing. meteo.arso.gov.si still takes connections from sentinel and does not answer them.

## 2026-12-21: Plan 16, dashboards with more colour and with the forecasts (code)

- Asked by the owner: a widget no longer scrolls by itself, the rows grow with what they hold; sources and licences are named once, at the bottom of the page; no files to download in a dashboard (the title of a chart leads to the page of its series, which has them); every series has a colour of its own.
- Forecasts: a chart says the highest value expected; `alert_list` also shows the thresholds the forecasts expect to be passed; `energy` has two more charts, offtake and production of ELES with our forecast for a week (restricted: only for who may see ELES).
- `GET /series/{id}/chart`: a measured air temperature or wind that we do not forecast comes with ECMWF's newest run at the nearest grid point, 5 days ahead, as issued; `weather_km` is the distance.
- To deploy: pull, `jobs restart api`, `python -m soca_fm.api.dashboards sync`, build `web/`. No migration.

## 2026-12-21 23:17: Plan 15 and 14, the flood zone on the map of a scenario's result, deployed on sentinel

- A result on an official flood zone draws the zone of its return period, from zoom 11 on, in violet (the residents' scale is blue); the municipalities fade so that it is seen. A note says when to zoom in, that only the coloured municipalities are counted, and when the zone could not be loaded.
- From the tiles the API had already. The layer is shared with `/objects` (`web/src/components/map/floodZones.ts`). No scenario has been looked at with it on sentinel yet.
- PR #178: pulled 60cf7ef, `web/` built. No migration, no restart.

## 2026-12-21 22:55: Plan 16, fewer API calls of a dashboard deployed on sentinel

- Pulled ede7fc8 (PR #176), `jobs restart api`, then `npm ci` and `npm run build` in `web/`. Looked at live as a visitor only: `/dashboards`, `/board` and `/situation` without errors.

## 2026-12-21: Plan 12, symbols no longer cut off at tile edges (code)

- A vector tile also holds what lies up to 20 px beyond its edge (buffer 160 of 4096, was 64), and things are looked for in the tile widened by that much. A symbol near the edge of a tile is drawn by the next tile as well, instead of being cut in half on the map of objects and the other maps of vector tiles.
- To deploy: pull, `jobs restart api` (empties the tile cache of the API). No migration, no web build. Browsers may keep tiles they already have for up to 6 hours.

## 2026-12-21: Plan 13, live station rain without gaps (code)

- `arso_live` now also stores `tp_12h_acc`, ARSO's running total of rain since 06 or 18 UTC. `rr_val` is the rain of the station's own interval: 84 of about 100 stations report every 10 minutes and are polled every 30, so it held 890 of the 2,586 mm that fell at them between polls from 18 to 21 December. The other 16 report every 30 minutes and lose nothing.
- Amounts are differences of `tp_12h_acc`; the value at 06 and 18 UTC closes the 12 hours. `rr_val` stays as it is.
- Not done: the running totals before the deployment are only in the raw snapshots (`raw/arso_live/files/meteo`), from which they can be read again.
- To deploy: pull, `jobs restart arso_live` right after one of its polls; the job `registry` adds the series. The same pull on atena, which polls when sentinel does not. No migration.

## 2026-12-21: Plan 16, fewer API calls of a dashboard (code)

- New: `GET /series/{id}/chart`, the series, its values, thresholds and forecast in one answer. The charts and year calendars of dashboards use it; the charts of other pages ask as before.
- New: `GET /series/latest?id=…&id=…`: the numbers of a dashboard ask for their latest values together.
- An end-to-end test reads each of the five example dashboards to the end and holds it to 15 API calls (it was 23 to 29).
- The dashboards page no longer tells a visitor "no dashboards" under two cards.
- To deploy: pull, `jobs restart api`, then build `web/` (in this order: the new pages need the new endpoints). No migration.

## 2026-12-21: Plan 15, a gap in the chart in place of an impossible value (deployed on sentinel)

- A value outside the range of its quantity is not drawn: the curve has a gap, and a note under the chart says how many were left out. An hour or a day goes out whole when its lowest or highest value is impossible. Stored values, range alerts and the files to download stay as they are.
- PR #171: pull, `web/` built. No migration.

## 2026-12-21: Plan 15, models compared on the same forecasts (deployed on sentinel)

- On the page of a model, the models of a group are compared only on the forecasts that every one of them made (same series, day and lead time). The accuracy by quantity still uses all back-tests of the model (D-100).
- No R2 for a series whose spread is below a thousandth of its size; a negative one is shown as "below 0".
- PR #166: pull, `jobs restart api`, `web/` built. No migration.

## 2026-12-21 19:55: Plan 13, the net for floods deployed on sentinel

- Pulled 13d6c15 (PR #172), `npm ci` and `npm run build` in `web/`, `jobs restart forecast` and `api`. `river_mix` is the river forecast shown. `forecast run --group rivers` once by hand: 322 series for the 14:20 UTC issue time, so that the pages did not wait for the 20:20 UTC run.
- Scores of a back-test of `river_mix` from 2 to 17 December kept as history (62,101 rows with those of persistence and seasonal naive).
- With it PR #161 went live too: the catchments are run from the first ECMWF run there is.

## 2026-12-21 19:53: Plan 16, the example dashboards and the cards deployed on sentinel

- Pulled ed98105 (PR #163), `jobs restart api`, `python -m soca_fm.api.dashboards sync` (five made, `exposure` changed), `web/` built. Looked at live as a visitor only: two cards, 12 API calls, no errors.

## 2026-12-21: Plan 13, a net for floods in the river forecast (code)

- New model `river_mix`, shown for rivers in place of `chronos2_runoff` (D-104): the latter moved towards a small net fitted on ARSO's daily archive of 1995 to 2024, which can go beyond the record. `forecast/river_net.py`, `river_net_fit.py`, `river_net.npz` (0.6 MB). `chronos2` alone is no longer run for rivers. No migration.
- The flood of August 2023 and the high waters of 2023 and 2024 were replayed: more warnings are right than before, and most crossings are still missed.
- To deploy: pull, `jobs restart forecast`, `jobs restart api`, build `web/`; then a back-test of rivers with `--keep-scores`, because a warning needs the skill of the model shown.

## 2026-12-21: Plan 14, scenarios say when facilities come from OpenStreetMap (code)

- The limit `L-OSM` was only in `docs/SCENARIOS.md`; results that count fire or police stations now carry it. To deploy: pull, `jobs restart scenarios`.
- PR #128 (scenarios, type 1) was deployed at 17:50.

## 2026-12-21 19:25: Plan 12 and 15, the map of the objects deployed on sentinel

- Pulled f7152d9 (PR #168), `npm ci` and `npm run build` in `web/`, `jobs restart api`. 25,738 objects of 30 types with a place are on `/objects` for a visitor.
- Before it, at 19:09: dc3c28d (PR #164) and `infra exposure`, now quick, with the fire and police stations counted.

## 2026-12-21: Plan 12 and 15, a map of the objects (code)

- New page `/objects` ("Zemljevid objektov"): every type of entity with its number, on the map from vector tiles, with roads, rivers and flood zones; search by name; the facts and ties of a chosen object; what has no position and what there is nothing of yet (D-103).
- API: `GET /entities/types`; tiles of entities take areas and every zoom when types are named; tiles have an allowance of their own.
- Web: two new packages, `@mapbox/vector-tile` and `pbf`. To deploy: pull, `jobs restart api`, in `web/` `npm ci` and `npm run build`.

## 2026-12-21: Operations: the data flow in colour, with a guess of what still waits (code only; not deployed)

- Asked by the owner after the first page: more colour, and the data still to be loaded, speculated.
- A band has the colour of the field of its source (the catalogue's families, `--field-*`), all the way from the source to who may see it; a legend names the colours, and pointing at one lights its bands. `GET /api/v1/ops/flow` gives every link its `domain`.
- `step:waiting`, drawn hatched and marked with ≈: a guess of the records the downloads still plan. A download's parts are weighed by the rows of the loaded files of its own product (the ledger's rows per file whose name begins with a word of the command: `halfhourly`, `daily`, `recent`); else by the smallest such figure of the source; else, for a source of the lake, by its records per part that is here. On sentinel: about 1.5 billion waiting beside 1.15 billion here, 1.2 billion of it `arso_meteo`. Scaling a whole source by its parts had given 8.5 billion. A download with nothing to go by is named under the diagram.
- To deploy: pull, `jobs restart api`, build the web application.

## 2026-12-21 18:53: Plan 15 and 14, the pages of what-if scenarios deployed on sentinel

- `/scenarios`: the list, a new one (flood zone, drawn area, surroundings of a place), the result with its limits, map and files, and two results side by side. For people who are logged in; saving and running needs the scope `write:scenarios`. With them all boxes of plan 15 are ticked. No scenario has been run there yet.
- The flood zone is not drawn on the result's map: the web has no vector tiles yet. The municipalities are coloured by the residents inside it.
- The highest value of a forecast is one still ahead. The backfill of R2 is mended and was run once: `python -m soca_fm.forecast measured`.
- PR #159: pull, `jobs restart api`, `web/` built.

## 2026-12-21 18:34: Plan 13, rivers with rain, snow and the gauges upstream deployed on sentinel

- Pulled 7accc38 (PR #160), `jobs restart forecast` and `api`. `forecast run --group rivers` once by hand at 18:38, so that the pages did not wait for the 20:20 UTC run: `chronos2_runoff` for the 14:20 UTC issue time, made with what had been measured by then. Scores of a back-test of 2 to 17 December kept as history (82,802 rows, all four models).
- Then a fix (to deploy: pull, `jobs restart forecast`): the catchments were run from 28 days before the first ECMWF run read, as if it had been dry. The simulated flow changes by at most 1 %.

## 2026-12-21: Plan 16, five example dashboards and the dashboards page as cards (code)

- New in `web/dashboards/`: `rivers`, `air`, `weather`, `energy`, `events`, for those who are logged in, all marked as drafts. The page `/dashboards` shows every dashboard, the situation board and `/situation` as a card with a live picture of the page (D-090).
- To deploy: pull, `jobs restart api`, `python -m soca_fm.api.dashboards sync`, build `web/`. No migration.
- PR #156 (closed accidents leave the board) was deployed at 17:59: pulled f1a8296, `web/` built.

## 2026-12-21: Plan 13, river forecasts read rain, snow and the gauges upstream (code)

- New model `chronos2_runoff`, shown for rivers (D-102): Chronos-2 given the flow that a snow-and-runoff model of each catchment simulates from ECMWF's forecast, and the gauges next upstream. `forecast/runoff.py`, `runoff_fit.py`, `runoff.json` (151 gauges). No migration. To deploy: pull, `jobs restart forecast`, `jobs restart api`.

## 2026-12-21: Operations: a page of the data flow (code only; not deployed)

- Asked by the owner: one page that shows where the records are, from the sources to what a user may see, as a Sankey diagram.
- API: `GET /api/v1/ops/flow` (scope `ops`). A record is a value of a series (the registry's `n_obs`, database and lake) or an event. Five columns: the field of the source, how far the source's download is (complete, still downloading, collected live only), where the record is kept (database, lake, events table), its kind (sensor readings, model values, forecasts, ...), and who may see it. With a line per source (parts of its downloads here and planned) and the estimated rows of `obs_1h` and `obs_1d`. Three small scans; about three seconds on sentinel.
- Records still to download are not drawn. The downloads count parts (a station and a year, a month of a grid) that differ in size by orders of magnitude; scaling records by parts gave 8.5 billion for `arso_meteo` alone. The page gives the parts instead.
- Web: `/ops/data` (tab "Data flow"), a diagram drawn in SVG without a new library (`flowLayout.ts`, `Sankey.tsx`): one colour, every node named with its count, a band or node under the pointer is told in words below; the same numbers follow as two tables. English and Slovenian.
- To deploy: pull, `jobs restart api`, build the web application.

## 2026-12-21 18:28: Plan 12, fire and police stations deployed on sentinel

- Pulled bf7cc03 (PR #158, and #138 of another session, whose web build is its own), `ingest osm`, `infra stations` (912 and 111), `registry sync`, `jobs restart api`, `infra dependencies` (804 single road accesses, of them for 93 fire stations and 17 police places), `infra landslides`, `infra wildfire`, `infra exposure`.
- `infra exposure` had become slow (more than ten minutes): each pipeline of up to the whole country was compared as one line with every flood zone. The lines are cut into short pieces now: half a minute on a trial copy.

## 2026-12-21: Plan 12, fire and police stations from OpenStreetMap (code)

- Connector `osm` (by hand, 5 MB) and `python -m soca_fm.infra stations` (D-101): 912 fire stations, 111 police places. An entity's page now credits the register it was made from. To deploy: pull, `python -m soca_fm.ingest osm`, `infra stations`, then `infra dependencies`, `infra landslides`, `infra wildfire`, `infra exposure`, `jobs restart api`. No migration.

## 2026-12-21: Plan 15 and 13, how good the forecasts are; a page for each model; impossible values off the map (code)

- The table of forecasts is narrower: place with quantity, curve, now and highest, and the accuracy (R2, RMSE, error in percent). Each model has a page, `/forecasts/models/<name>` (`GET /forecasts/models/{model}`, D-100).
- A newest value outside the range of its quantity is not shown as a number, but marked ("no price" for fuel); the place stays with its other values. On the map a notice says at how many places. A map of one quantity leaves such a place out. Stored values and the range alerts stay as they are.
- PR #157 was deployed at 18:21: revision 0023, `api` and `forecast` restarted, `web/` built. `python -m soca_fm.forecast measured` failed there (one temporary table for two groups) and changed nothing.

## 2026-12-21: Plan 15, traffic now on the map (code)

- The road counters by their speed against the usual one, and the jams reported to NAP (`GET /map/traffic`, D-099). The old layer of slow road stretches is dropped for now and is in the backlog of `PLAN.md`. To deploy: pull, build `web/`, `jobs restart api`. No migration.
- PR #154 (passwords and groups) was deployed at about 17:08: `alembic upgrade head` (revision 0022), `jobs restart api`, `web/` built. The account `admin` was made without a password.

## 2026-12-21: Plan 16, closed accidents leave the situation board (code)

- Accidents and road closures that the road feed has ended are no longer on `/board`; `/situation` lists them as ended. 112 interventions have no end in their data and stay for 24 hours. To deploy: pull, build `web/`.

## 2026-12-21: Plan 14, scenarios: the framework and type 1 (code)

- `src/soca_fm/scenarios/`, the job `scenarios`, `/api/v1/scenario-types`, `/scenarios`, `/scenario-runs` (D-098). No migration. To deploy: pull (the supervisor starts the new job by itself) and `jobs restart api`, build `web/` (the board of parts has a tile for it).

## 2026-12-21 17:29: Plan 16, origins of the data and expected warnings on the board deployed on sentinel

- Pulled 6cf737f (PR #152), `jobs restart api`, `web/` built; no migration (PR #154 with revision 0022 was live already, since 17:07). As a visitor, `/situation` names publisher, date and licence of the three hazard maps, the buildings and the residents, and `/board` shows the expected warnings. Boards open at the time need one reload by hand; later versions they load themselves.

## 2026-12-21 16:52-16:55: Plan 12, corrected single road accesses deployed on sentinel

- Pulled 84f34a1 (PR #150), `python -m soca_fm.infra dependencies`: 705 stretches, 986 links, 488 settlements (546 before), 141 roads across the border. Supply areas unchanged.

## 2026-12-21: Plan 12, places with a single road in corrected (code)

- Checked against OpenStreetMap: the network now goes on across the border, gaps up to 5 m are closed (D-096). 488 settlements in place of 546. To deploy: pull, `python -m soca_fm.infra dependencies` (about 3 minutes).

## 2026-12-21: Plan 11, alerts grouped by area, municipalities in CAP (code)

- `GET /alerts/areas` and one line per region on the alerts page from three places on; CAP messages with the outline of the municipality (D-095). To deploy: pull, build `web/`, restart the job `api`. No migration.

## 2026-12-21: Plan 17, passwords, groups, and the login in the portal's own pages (code)

- People may log in with a password besides GitHub and Google (D-097); an admin manages people and groups in the portal, in the menu of the person. The API's plain login pages are gone: `/api/v1/auth/login` leads to `/login`, and `/auth/second-factor` answers JSON. In Slovenia now the last events break into lines instead of widening the column.
- To deploy: pull, `alembic upgrade head` (revision 0022), `jobs restart api`, build `web/`. Nothing to install. PR #149 was deployed at about 16:20.

## 2026-12-21: Plan 15, ARSO's official warnings on the other pages (code)

- On the map as areas (a broken edge before they begin), with the forecasts of rivers and sea, as a tile of the overview in Operations, and on the pages of places and series that lie in a warned area. The same icons and data as on the situation board. To deploy: pull, build `web/`. PR #146 was deployed at 16:03, PR #147 at 16:07.

## 2026-12-21: Plan 15, the official warnings of ARSO before our own alerts (code)

- The alerts page and Slovenia now list ARSO's warnings in force or announced first, one line for all areas of a warning, with its colour, words and attribution. The menu counts them too. To deploy: pull, build `web/`.

## 2026-12-21: Plan 15, the overview moved under Operations (code)

- `/` is Slovenia now for everybody; `/now` leads there. The board of parts is the first tab of Operations (`/ops`), for operators; the machines moved to `/ops/machines`. To deploy: pull, build `web/`. PR #143 was deployed at 15:36.

## 2026-12-21 15:46-15:50: Plan 12, official warnings deployed on sentinel

- Pulled c522196 (PR #144), `jobs restart loader`, `python -m soca_fm.events types` (3 new types), `jobs restart api`, `jobs restart registry` (licence and attribution of the new source). The scheduler started `meteoalarm` itself; the first poll at 15:48 brought the warnings since 17 December. For the first minutes the API gave the source without its attribution: it keeps its table of credits for a while.
- `gis.arso.gov.si` still answers 503: no earthquake hazard map.

## 2026-12-21: Plan 12, official warnings of ARSO (code)

- Connector `meteoalarm` (job of the same name, every 10 minutes) and the kind `warnings` of events: wind, rain, snow, thunderstorms, avalanches, floods, the coast, heat, cold, fire (D-094). `GET /events` takes `ends_after`. No migration. To deploy: pull, `jobs restart loader`, `jobs restart api`; the scheduler starts the new job itself.
- `raw/meteoalarm` is in the backup to atena.

## 2026-12-21: Plan 15, the menu in a narrow window (code)

- The menu opened below the page; now over it, right under the bar, always with its words. The icon of Alerts is centred again in the minimized menu. A warning from a forecast says "middle forecast at most", not "up to". To deploy: pull, build `web/`. The three counts (PR #142) were deployed at 15:35.

## 2026-12-21: Plan 15, three counts beside Alerts in the menu (code)

- Open, expected and the incidents of the last 24 hours, each with its own look; their sum when the menu is minimized. To deploy: pull, build `web/`.

## 2026-12-21 15:12: Plan 13 and 15, warnings from forecasts deployed on sentinel

- Pulled b273217 (PR #137), `python -m soca_fm.rules sync` (32 rules), `jobs restart rules`, `jobs restart api`, `web/` built. Two warnings opened at the first pass: the Kamin (from 23 December, 66 %) and Hasberg (from 24 December, 52 %) gauges above the first high-water level. No notification was made.

## 2026-12-21 15:00-15:10: Plan 13, weather inputs and the new issue times deployed on sentinel

- Main at 221093b was already pulled; `jobs restart forecast`, `jobs restart api`. The job `ecmwf_opendata` took its half-hour period and fetched today's 00 UTC run and the 12 UTC runs of the last days at 15:01. The worker issued the slot of 08:20 UTC at once, with `chronos2_nwp` for air.
- Scores of a back-test of air for `chronos2_nwp` (2026-11-20 to 2026-12-19, 5,692 rows) kept in `forecast_score` as origin `backtest`.
- Found in that first run: a live run read the weather only to the end of its horizon, so the last hours ahead, which lie between values a day apart, had none (11 % of the steps; the model held the last value). Fixed in code: the read reaches a day further.

## 2026-12-21: Plan 16, expected warnings on the board; where the data come from; an open board takes a new version by itself (code)

- The details in `/situation` say where their data come from: for floods, landslides and wildfire the publisher, what the map means and how it was counted, the date of the file and the licence, and the same for the buildings and residents; for events, ARSO's warnings, our own warnings and forecasts their source. New in `GET /exposure`: `origins`, read from `register_import`. No migration.
- `/board` and `/situation` show what the forecasts expect (D-093): a broken outline, from when, over which threshold and how probable; beside the open warning where the place has one.
- `/board` and wall mode ask every five minutes whether a newer version was deployed and load it. Before, a screen kept its old page until somebody reloaded it; screens open now need that once more. To deploy: pull, build `web/`, restart the job `api`.

## 2026-12-21 16:18: Plan 16, ARSO's official warnings on the situation board deployed on sentinel

- Pulled f46b04f (PR #148), `web/` built; nothing restarted. As a visitor, `/board` shows four areas (floods on Zgornja Sava, Srednja Sava and Spodnja Drava, avalanches in the north-west), and a click opens ARSO's warning in `/situation`.

## 2026-12-21: Plan 16, ARSO's official warnings on the situation board (code)

- `/board` and `/situation` show ARSO's warnings (D-094) before our own, after radiation: areas and icons in ARSO's colours, those only announced with a broken edge. `/situation` gives ARSO's words. Visitors are no longer told that there were no events when they only cannot see them. To deploy: pull, build `web/`.

## 2026-12-21 15:46-15:48: Plan 16, roads, clock and the dashboard behind the board deployed on sentinel

- Pulled 63df2fc (PR #139), `jobs restart api`, `web/` built. `/board` and `/situation` looked at as a visitor.

## 2026-12-21: Plan 16, roads and a clock on the situation board

- Deployed on sentinel: `/board` and `/licences` (14:39, pull and web build); the API with the exposure endpoints came with the restart at 15:00, and `python -m soca_fm.api.dashboards sync` then made the dashboard `exposure` (class `internal`).
- Code: `/board` shows motorways and main roads (`GET /map/roads`), a clock with seconds, and when the loader last loaded data; warnings and events of the last hour glow, and radiation above a warning level comes before all else, with a line over the map. The board's title is SOČA-DT. A click on an icon opens the new page `/situation`: the same things as a list and a map, each with its curve, what is nearby, the measuring places around and the people at risk. To deploy: pull, `npm run build` in `web`, `jobs restart api`.

## 2026-12-21 15:05: Plan 15, forecasts in the charts and the visitor's view deployed on sentinel

- Pulled 221093b (PR #132, and #135 of plan 13), `jobs restart api`, `jobs restart forecast`, `web/` built. Checked as a visitor: `/status` and `/catalogue` answer 401, the curves come, air has a run of `chronos2_nwp`.

## 2026-12-21: Plan 13 and 15, warnings from forecasts, incidents on the alerts page (code)

- Rule kind `forecast_exceedance`: thresholds that rivers and air are expected to pass (D-093). `GET /forecasts/warnings`; shown on the first page, Slovenia now, the forecasts, the alerts and the map. No migration, no notifications. To deploy: pull, `python -m soca_fm.rules sync`, `jobs restart rules`, `jobs restart api`, build `web/`.
- The alerts page lists the incidents of the last 24 hours, the same as the board (`/board`).
- `/licences` is linked from the overview and from Slovenia now.

## 2026-12-21 14:48-14:55: Plan 12 part D, dependencies deployed on sentinel

- Pulled 313df8d (PR #129, #134), `alembic upgrade head` (0021), `infra utilities --layers power --again` (38 new substations, 114 in all), `infra dependencies`, `infra landslides`, `infra wildfire`, `infra exposure`, `jobs restart api`.
- 96 supply areas, 858 assets linked to a substation, 751 road stretches with 1,160 links. Without a login none of them can be seen.

## 2026-12-21: Plan 13, issue times of the forecasts and ECMWF fetched as it comes (code)

- `targets.yaml`: the live groups are issued at 02:20, 08:20, 14:20 and 20:20 UTC. `ecmwf_opendata`: every half hour, to today's runs, with the 12 UTC run of the last days (D-092). To deploy: pull (the supervisor reloads itself and takes the new period of `ecmwf_opendata`), `jobs restart forecast`, `jobs restart api`.

## 2026-12-21: A series is shown by its own name (code only; not deployed)

- Seen by the owner: the page of `eles:si:production_nuclear_nek` was titled "Electric generation, Slovenia", and the series of power generation on the forecasts page all carried one name. The registry knew what each is (`meta.name`, from `semantics.csv`); the API did not give it and the pages showed the quantity alone.
- API: a series has `name` (in `/series`, `/series/{id}`, an entity's series and the series of a forecast group). It is our description, not the provider's record, and goes to whoever may see the series. A name that only repeats the variable or the statistic ("sum", "max" of the earthquake counts) is left out.
- Web: one rule, `seriesLabel`: the own name where there is one, else the quantity. Used on the series page (the quantity moves beside the place), the forecasts table (its search finds names too), the catalogue's table, the map panel, the place page and the dashboard widgets. The names are in English only.
- Registry: the production of the Krško plant that ELES publishes among its national figures (`eles:si:production_nuclear_nek`, `eles_slovenija:production_nuclear`) belongs to the plant, not to Slovenia, once the plant is known (`plants_live` code `nek`); the same way a line's flow belongs to its line. Both are now called "Production of NEK (Krško nuclear plant, whole plant)".

## 2026-12-21: Plan 12 part D, dependencies between infrastructures (code)

- `infra dependencies` and `infra cascade`: what could be affected when a substation, line, road or bridge is out of service (D-091). Migration 0021. To deploy: DEPLOYMENT.md §3.14.

## 2026-12-21: Plan 16, the exposure dashboard and the situation board (code)

- Dashboard `exposure`: what lies in flood, landslide and wildfire areas, by municipality, and for admins the single buildings (D-090).
- New pages `/board` (a map of Slovenia over the whole screen for a situation room) and `/licences`.
- New: `GET /exposure/buildings` (admins), `refreshed_at` in `GET /exposure`, `python -m soca_fm.api.dashboards sync`. No migration. To deploy: DEPLOYMENT.md §3.13.

## 2026-12-21: Plan 12, the dependency model is reviewed; substations that were missing (code)

- `docs/DEPENDENCY-MODEL.md` reviewed by the owner, all proposals agreed; the grid comes from GURS, not OpenStreetMap (D-089).
- `infra utilities` left out the substations that four distribution companies register without a name (Murska Sobota, Ptuj, Celje, Velenje, Kranj, ...): 114 substations instead of 76. To deploy: DEPLOYMENT.md §3.14, `infra utilities --layers power --again`, then the hazard grades and `infra exposure`.

## 2026-12-21: Plan 15, what a visitor sees (code)

- Without a login: Slovenia now (first page), the map, forecasts, alerts, public dashboards. The board of parts and the catalogue need a login, in the menu and in the API (`GET /status`, `GET /catalogue`: 401). See the end of D-087.

## 2026-12-21: Plan 15, the forecast in the chart of the data, small curves on the forecasts page (code)

- Every chart of a series up to 31 days goes on with the newest forecast: dashed, with its 10-90 % band, and a line where it was issued. Also in the map's panel, the catalogue and on dashboards.
- `/forecasts`: a small graph in each row, a week measured and up to a week forecast (`GET /forecasts/{group}/curves`, means of 3 hours). Rivers, air and sea are forecast 3 days ahead, electricity 7.
- `/forecasts` counted every series of a group; now only those in the newest run.

## 2026-12-21 14:10: Plan 15, the board of parts and the forecasts page deployed on sentinel

- Pulled a272a32 (PR #127), `jobs restart api`, `web/` built. Checked as a visitor: all parts ok but the download of history (two archives make no progress).

## 2026-12-21: Radiation: the live readings reach the store (code only; not deployed)

- Seen by the owner: radiation in the store ended the day before. The provider had the readings and `radioaktivnost_live` fetched them every 30 minutes, but into `_polls/live/latest.parquet`, a rolling two-day file the loader does not read. The store got radiation only from the daily job's year tables.
- `radioaktivnost --latest` now also writes one table per UTC day, `_polls/<day>/latest.parquet`, at every poll that brought readings of that day, and announces it to the loader. A day of the live file without a table is written too, so the first poll after deployment brings in the two days it holds. One small file per day; the live file stays as it was.

## 2026-12-21: Plan 13, weather forecasts as inputs of a forecast (code)

- `forecast/weather.py`, `covariates` in `targets.yaml`, model `chronos2_nwp`, `backtest --oracle` (D-088). Air runs and shows `chronos2_nwp`; rivers are unchanged. To deploy: pull, `jobs restart forecast`, `jobs restart api`; DEPLOYMENT.md §3.15.

## 2026-12-21: Plan 15, the board of parts as the first page, and the forecasts page (code)

- `/` is a board: every part of the system, forecast group, live feed and source with a green, orange or red sign, details on click. The old overview is at `/now` (D-087).
- New page `/forecasts`: for every river, air, sea and electricity series the value now, in 6 and 24 hours and the highest ahead.
- New: `GET /status`, `GET /forecasts`, `GET /forecasts/{group}/series`. No migration.

## 2026-12-21 06:27-06:32: Plan 12, wildfire and outages on their plants deployed on sentinel

- Pulled 065bdc9 (PR #124), the Forest Service's layer, `infra wildfire`, `infra eic`, the outages read again, `infra exposure`, `jobs restart api`.
- 61,913 buildings have forest of high or very high fire risk within 100 m. 1,055 of 1,960 outages lead to their plant or line; the others are lines abroad, and a few that the cadastre does not name.

## 2026-12-21: Plan 12, wildfire and outages on their plants (code)

- Connector `zgs`, `infra wildfire`, `GET /api/v1/exposure?hazard=wildfire`; `infra eic` and `events/eic.csv` (D-086). To deploy: DEPLOYMENT.md §3.14.

## 2026-12-21 05:43-05:55: Plan 12, daily event counts, reservoirs and dams deployed on sentinel

- Pulled 950efe1 (PR #122): the job `event_counts` started by itself and wrote 2,348 series, 13.5 million values. All 333,355 accidents are in the country's count; November and December 2025 have no value.
- Pulled b2cfe53 (PR #123): 125 reservoirs, 68 dams; landslides and exposure worked out again; `jobs restart api`.

## 2026-12-21: Plan 12, reservoirs and dams; flow series on their power lines (code)

- `python -m soca_fm.infra reservoirs`; the registry links `eles:line_flow:*` to the line (D-085). To deploy: DEPLOYMENT.md §3.14.

## 2026-12-21: Plan 12, events counted per day and municipality (code)

- `python -m soca_fm.events counts` and the job `event_counts` (D-084). To deploy: DEPLOYMENT.md §3.14.

## 2026-12-21 05:32-05:36: Plan 12, landslides and catchments deployed on sentinel

- Pulled 87c441d (PR #120), `alembic upgrade head` (0020), the landslide map and the four files of catchments of DRSV, `infra catchments` (774), `infra landslides`, `infra exposure`, `jobs restart api`.
- On ground of a large or very large landslide grade: 93,486 buildings, an estimated 113,000 residents, 2,540 public critical entities.

## 2026-12-21: Plan 12, landslides and catchments (code)

- `infra landslides`, `infra catchments`, layers `landslide` and `catchments_1` to `_4` of `drsv_hidro`, migration 0020 (`hazard_at`); `GET /api/v1/exposure?hazard=landslide` (D-083). To deploy: DEPLOYMENT.md §3.14.

## 2026-12-21 05:03-05:07: Plan 12, buildings and exposure deployed on sentinel

- Pulled ef4a78c (PR #116), `alembic upgrade head` (0019), `ingest gurs_kn` (94 MB kept, no owners), `infra buildings`: 1,173,376 buildings, 2,108,835 residents placed; `infra exposure`; `jobs restart api`.
- In the Q100 zones: 36,147 buildings, about 78,000 residents, 1,804 public critical entities. `GET /api/v1/exposure` answers in under 40 ms.

## 2026-12-21: Plan 13, Chronos-2 is the model shown for rivers too (code, D-082)

- The back-test over the summer of 2020 ended: Chronos-2 beats persistence there at every lead time (table added to D-082). `shown: chronos2` for rivers in `targets.yaml`.
- To deploy: pull, `jobs restart api`. Its history scores are already kept (back-tests with `--keep-scores` on sentinel, 2026-12-21).

## 2026-12-21 05:03-05:20: longer periods and maps over the whole country deployed on sentinel (D-081)

- `python -m soca_fm.fields.climate` ran once from a separate working copy (removed again) and wrote `data/fields/climate.npz` (1 MB) in about five minutes.
- Pulled `main` at #117, `jobs restart api`, `web/` built. The answers take under a second; temperature from 101 stations, PM10 from 22.
- After looking at it live: stronger contrast of busy cells, a smaller legend, periods as a list (web only: build `web/`).

## 2026-12-21: longer periods and maps over the whole country (code, D-081)

- Map: events of 30 days, 1 year, 3 years and all years, serious accidents alone; air temperature now, PM10, yearly precipitation and mean temperature of three periods. `GET /events/density`, `GET /map/fields`, `GET /map/fields/{id}`.
- `docs/INVENTORY.md` comes from the database (`python -m soca_fm.registry inventory`); `python -m soca_fm.ingest inventory`, which scanned the files, is gone.
- To deploy: pull, `python -m soca_fm.fields.climate` once, restart `api`, build `web/`. No migration.

## 2026-12-21: dashboards deployed on sentinel

- Pulled `main` at #113, `alembic upgrade head` (0018), `jobs restart api`, `web/` built.

## 2026-12-21: Plan 13, Chronos-2 runs for all four forecast groups; ETS; calibrated bands (code and sentinel, D-082)

- New models `chronos2` (GPU, zero-shot) and `ets` (`statsmodels`). Back-tested over 30 days for rivers, air and sea and six months for power; the tables are in D-082. Chronos-2 runs for power, rivers, air and sea and is the model shown for power, air and sea; rivers keep persistence.
- Band calibration by lead bucket (`forecast/calibrate.py`, `calibration` in `targets.yaml`), used for Chronos-2 on air.
- A live run stores the other models when one of them fails.
- On sentinel: `statsmodels` 0.15 installed into the environment (seven packages added, none changed). To deploy: pull, `jobs restart forecast`, `jobs restart api`; then back-tests with `--keep-scores` so that the pages have Chronos-2's history.

## 2026-12-21: time and frame-rate budgets in CI (code, D-079)

- `web/e2e/budgets.spec.ts` runs with the end-to-end paths. Nothing to deploy.

## 2026-12-21: dashboards and their editor (code, D-078; migration 0018)

- `GET /dashboards`, `GET /dashboards/{slug}`, its versions, `PUT /dashboards/{slug}`; the pages `/dashboards` and `/dashboards/{slug}` with the editor.
- To deploy: pull, `alembic upgrade head` (0018: a column and a table, at once), restart `api`, build `web/`.
- CI: the database tests of alerts, rules, messages and dashboards now run against PostgreSQL; the first three were skipped there until now.

## 2026-12-21 04:31: icons of alerts and Slovenian names deployed on sentinel

- Pulled `main` at #111, `registry sync`, `jobs restart api`, `jobs restart notify`, `web/` built.

## 2026-12-21: Plan 12, buildings and exposure (code)

- Connector `gurs_kn`, migration 0019 (`building`, `exposure_static`), `infra buildings`, `infra exposure`, `GET /api/v1/exposure` (D-080). To deploy: DEPLOYMENT.md §3.14.
- Flood zones: 2,064 of 433,609 pieces touched themselves after the change to WGS 84, and a query that met one could fail. The importer now repairs them; migration 0019 repairs the stored ones (78 m2 of change in all).

## 2026-12-21 04:45: Plan 12, power, gas, wastewater and airports deployed on sentinel

- Pulled 33702a7 (PR #115); `ingest gurs_kgi --layers power,gas,sewage,airports`, `infra utilities`: 76 substations, 206 lines, 18 hydropower plants (10 of them known before), 186 gas stations (3 known), 470 gas pipelines, 324 wastewater plants, 6 airports; 220 `connects` relations. No migration, nothing restarted. The pull also brought the web application's alert icons (D-076); it was not rebuilt.

## 2026-12-21: Plan 12, power, gas, wastewater and airports (code)

- `infra/utilities.py`, `python -m soca_fm.infra utilities`; connector `gurs_kgi` also fetches `power`, `gas`, `sewage`, `airports` (D-077). To deploy: DEPLOYMENT.md §3.14.
- `events link` commits after each piece of 50,000 events; before, all pieces were one transaction and held their rows for ten minutes.

## 2026-12-21 04:13-04:23: Plan 12, event links and population deployed on sentinel

- Pulled 09ef711 (PR #108, #112); loader restarted; `events link`: 697,417 events got their municipality, 294,314 a road (293,889 of 319,259 police accidents, all 425 road events).
- `alembic upgrade head` (0017), `ingest census_grid`, `infra population`: 20,980 cells, 2,108,912 people.

## 2026-12-21: Plan 12, population grid (code)

## 2026-12-21: icons of alerts by subject, type and severity; no "NaN" (code, D-076)

- To deploy: pull, build `web/`; no restart.

## 2026-12-21: Plan 12, population grid (code only; nothing is deployed)

- Connector `census_grid`, migration 0017 (`pop_grid`), `python -m soca_fm.infra population` (D-075). To deploy: DEPLOYMENT.md §3.14, "Population".

## 2026-12-21: Slovenian names of quantities; alert titles in Slovenian (code)

- `registry/quantities.csv`: a Slovenian name for each of the 132 quantities; a test requires both languages.
- `GET /alerts?lang=sl`: the title from place, quantity and label in Slovenian (as `notify.title`), no English free text.
- To deploy: pull, `python -m soca_fm.registry sync` (or wait for the job `registry`, every 30 minutes), restart the API (`soca_fm.jobs restart api`).

## 2026-12-21: Plan 12, events linked to municipalities and roads (code)

- `events/links.py`: an event with a point in Slovenia and no entity belongs to its municipality; a police accident or a NAP road event also names the nearest public road within 50 m (D-073). Applied to new events in the writer, to old ones with `python -m soca_fm.events link`.

## 2026-12-21 02:36: Plan 12, vector tiles deployed on sentinel

- Pulled ebd553f (PR #102), `jobs restart api`. No migration. The pull also brought plan 11's rule changes (D-069) and plan 15's web changes (D-068, D-070); neither was applied by this deployment: the rules job was not restarted, `rules sync` not run, the web application not rebuilt.
- `GET /api/v1/tiles/...` answers on sentinel: zoom 7 roads 116 kB in 230 ms uncached, entities 45 kB, events 8 kB.
- Check 7: the largest tile of zoom 7, all layers together, 338 kB (limit 500 kB).

## 2026-12-21: end-to-end paths and the size budget in CI (code, D-072)

- Deployed on sentinel earlier: #101 (wall mode, print, the map's places as a list; build only).
- Nothing to deploy: tests and CI only.

## 2026-12-21: Plan 12, vector tiles (code only; nothing is deployed)

- `store/queries/tiles.py` and `GET /api/v1/tiles/{layer}/{z}/{x}/{y}.mvt`: roads, rivers, entities, flood zones and events as Mapbox Vector Tiles, by zoom, the entities and events as the caller may see them (D-071). `docs/openapi.json` and the web client's types regenerated.
- `infra/maptiles.py`: the largest tile of zoom 7 over Slovenia is 317 kB on the laptop's copy (check 7 allows 500 kB).
- To deploy: DEPLOYMENT.md §3.14, "Vector tiles".

## 2026-12-21: wall mode, print, the map's places as a list (code, D-070)

- Deployed on sentinel earlier: #98 (the alerts page; build only).
- To deploy: pull, build `web/`; no restart.

## 2026-12-21: the alerts page and the count of open warnings (code, D-068)

- Deployed on sentinel earlier: #96 (snow and rain bars; build only).
- New in the web application: `/alerts` with filters, incidents, details and acknowledging; a count of open warnings beside "Alerts" in the menu.
- To deploy: pull, build `web/`; no restart.

## 2026-12-21: snow and rain bars on the overview showed nothing (code, fix of D-065)

- The check for broken sensors (eight median deviations from the median) was applied to every layer. Snow and rain are zero at most stations, so the median and its deviation were zero and every station with snow or rain was left out: 8 of 67 snow stations, up to 164 cm on Kanin. The check now holds for temperatures only; amounts keep the valid range alone. Test with that day's snow.
- Deployed on sentinel earlier today: #94 (first look, open warnings, licence dialog; build only).

## 2026-12-21: Plan 13, the forecast of a series and its evaluation in the API and on the page (code; migration 0016)

- The owner asked that the forecast of one model be shown with its evaluation over history. `GET /api/v1/series/{id}/forecast` gives the newest run of the model shown for the series (`shown` in `targets.yaml`: persistence for rivers, seasonal naive for power, air and sea) and its scores by lead time; the series page draws it under the chart, with one table for history and one for the issued forecasts.
- Migration **0016**: `forecast_score.origin` (`live` or `backtest`), part of the key, and the lead buckets beyond a week. `forecast backtest --keep-scores` writes a back-test's scores, never its forecasts, with origin `backtest`.
- To deploy: pull, `alembic upgrade head`, `jobs restart forecast`, `jobs restart api`, build `web/`; then the back-tests with `--keep-scores` for the groups that run.

## 2026-12-21: first look at a series, open warnings, licence before downloads (code, D-066)

- Deployed on sentinel earlier today: #86 (threshold lines, scales on the overview; pull, `jobs restart api`, build).
- New in the web application only: the first look below a series in the catalogue, descriptions and map links of series, open warnings on the overview and the map, the licence dialog before every download, one line where two thresholds share a number.
- To deploy: pull, build `web/`; no restart.

## 2026-12-21 02:07-02:22: Plan 12, flood zones deployed on sentinel

- Pulled 7198ed9 (PR #97), `alembic upgrade head` (0015), downloaded the four flood layers of DRSV (245 MB), `python -m soca_fm.infra floods` (about 8 minutes; the second run skipped every layer).
- In `hazard_zone`: Q10 51,621 zones, 343.0 km²; Q100 54,627, 579.5 km²; Q500 41,145, 746.9 km²; the area of validity 416 zones, 1,817.9 km², as on the laptop.
- Check 5: Ljubljana's critical entities in Q100, 79 (all bridges), in 34 ms (limit 200 ms). Jobs unchanged; the loader and the API ran throughout.

## 2026-12-21: Plan 12, flood zones (code only; nothing is deployed)

The flood map was downloaded to a laptop and imported into a local database for the trial.

- `ingest/drsv_hidro.py`: the layers `flood_q10`, `flood_q100`, `flood_q500`, `flood_valid` (DRSV's integral flood hazard map, CC BY 4.0). `infra/shapefile.py` reads polygons.
- Migration **0015**: `hazard_zone`.
- `infra/hazards.py`, `python -m soca_fm.infra floods` and `exposed`: Q100 579.5 km² in 54,627 zones, as the map states; in Ljubljana 79 critical entities (bridges) in Q100 zones, found in 31 to 97 ms (D-067).
- To deploy: DEPLOYMENT.md §3.14, "Flood zones".

## 2026-12-21: Plan 13, what is kept of a forecast run (code only; nothing runs)

- The owner's rule (D-057): a run stays whole for 90 days, then keeps only its median at the lead times 1, 3, 6, 12, 24, 48 and 72 h. It is `retention` in `targets.yaml`; `forecast/retain.py` thins, `python -m soca_fm.forecast thin [--dry]` by hand, and the worker asks for it once a day.
- A thinned run is never scored again; its scores stay. Providers' forecasts and scenario runs are not thinned.
- Still not a service: no forecast is stored on sentinel, so there is nothing to thin.

## 2026-12-21: Plan 13, forecast runs through the job queue (code only; not a service)

- New: `src/soca_fm/forecast/worker.py`, `python -m soca_fm.forecast worker` and `due`. The service asks the queue `forecast` for every enabled group whose issue time has come and for the day's scoring, and does the jobs one by one, each in one transaction (D-057, the owner's choice of the queue).
- **It is not in `jobs/services.py`**: nothing starts on sentinel with a pull. Adding the service is what begins to store forecasts; that waits for the owner's word on what is kept of a run.
- Lead buckets for horizons beyond a week (8 to 30 days, 31 days and more), for the daily groups on the archives. They exist in back-test files only; `forecast_score` admits the first five, as before.

## 2026-12-21: Plan 12, health providers on sentinel (01:12 to 01:15)

With the owner's go, in the live checkout:

- `git pull` to 78d9710 (only PR #87 was new); `python -m soca_fm.registry sync` (sources `zzzs_rizddz`, restricted, and `gurs_rn`, public).
- `python -m soca_fm.ingest zzzs_rizddz`: `rizddz_20261220.zip`, 0.5 MB. `python -m soca_fm.ingest gurs_rn`: `addresses_20261219.zip`, 109 MB.
- `python -m soca_fm.infra health`: 728 entities created (31 hospitals, 60 health centres, 385 pharmacies, 252 care homes), all with their municipality, 724 placed at their house number, all `restricted`. A second run skipped the files. No migration, nothing restarted.
- `infra check`: 27 public hospitals, as NIJZ counts (check 4).

## 2026-12-21: ARSO's river and groundwater pages of summer 2020 in the live corpus (01:03 to 01:07)

With the owner's go:

- PR 78 (the crawl's series belong to ARSO's gauges in the registry) and PR 81 (the rest of plan 13's first part) merged; sentinel pulled.
- `python -m soca_fm.ingest atena --what arso2020` on sentinel, in the live checkout: both extracts fetched from atena (reading only there), `arso_amp2020_surface.parquet` (2.78 M rows, 520 series) and `arso_amp2020_ground.parquet` (0.48 M rows, 156 series) written to `data\raw\atena`. Log: `data\logs\atena_arso2020_import.log`.
- The registry job and the loader took it from there: 676 series, 3,263,520 values, 2020-05-23 to 2020-09-15, on 250 `arso_hydro` entities and four wells without an ARSO code. 147 gauges now have discharge from both the live feed and the crawl.
- A first start of the import, straight from an ssh session, hung for 37 minutes without doing anything: the connector's own ssh to atena waits for ever when started that way. It was stopped (only its own processes) and started again detached; then it took four minutes. DEPLOYMENT.md (remote commands) says so now.
- A back-test of the group `rivers` over summer 2020 (files only, `D:\Users\Klemen\soca-fm-plan13-out\summer2020`); numbers in D-057. The worktree `soca-fm-plan13` on sentinel stands at main.

## 2026-12-21: Plan 12, hospitals and other health providers (code only; nothing is deployed)

The two registers were downloaded to a laptop and imported into a local database for the trial.

- `ingest/zzzs_rizddz.py`: RIZDDZ, the register of providers of health care, as ZZZS publishes it nightly. `ingest/gurs_rn.py`: GURS's register of addresses (CC BY 4.0). `ingest/jgp.py`: the JGP download, now shared with `gurs_kgi`.
- `infra/health.py`, `python -m soca_fm.infra health`: 31 hospitals (27 public, as NIJZ counts), 60 health centres, 385 pharmacies, 252 care homes; 724 of 728 placed at their house number (D-064).
- To deploy: DEPLOYMENT.md §3.14, "Health and care".

## 2026-12-21: threshold lines on the charts, better scales on the overview (code, D-065)

- Earlier on 2026-12-21, deployed on sentinel: #83 (overview and map; `jobs restart api` and `jobs restart dashboard`) and #84 (minimizing the menu and the layers, full screen; build only).
- New: `place` on series; the lines of `/series/{id}/rules` on the charts; plausible values and better classes on the overview, bars for snow and precipitation.
- To deploy: pull, `jobs restart api`, build `web/`.

## 2026-12-21: Web application: the time axis of a chart shows the day (code only; not deployed)

- A chart in the narrow panel of the map has room for one tick. The label format was chosen from the distance between the first and the last tick, which is then zero, so three days of values stood over a single label "00:00" and read as one night. The format now follows the range that is drawn (`format.axisLabel`, with a test).
- Found while looking for `arso_live` values that seemed missing: none were. Database, API and chart held everything since 18 December.

## 2026-12-21: the overview and the map page (code, D-062)

- 2026-12-20, night: PR #80 (the new look, D-060) deployed on sentinel: pull and build of `web/`, no restart.
- New: the overview as the first page, the map page, `GET /map/base`, `GET /map/sites`, `GET /events/summary`; the site's policy allows tiles from Esri and OpenStreetMap.
- Read-only trials on sentinel: the sites in 0.17 s, the base map in 2.5 s (then cached six hours), the summary in 0.02 s.
- To deploy: pull, `jobs restart api` and `jobs restart dashboard` (the policy is in the web server), build `web/`.

## 2026-12-21: Plan 12, the road network on sentinel (00:15 to 00:25)

With the owner's go, in the live checkout:

- `git pull` to 49c93c3. Besides the road network this brought plan 11's job `notify` (PR #79); with the agreement of the session "11 alerts" nothing else of plan 11 was run, and the supervisor started `notify` itself. It sends nothing while `rules` runs `--quiet`.
- `alembic upgrade head`: revisions **0013** (`forecast_score`, empty; agreed with the session "13 forecasting") and **0014** (`road_edge`).
- `python -m soca_fm.ingest gurs_kgi`: `roads_20261219.zip`, 102 MB.
- `python -m soca_fm.infra roads`: 155,691 road axes, 7,290 bridges and 129 tunnels created as entities. A second run skipped the file. Nothing was restarted.
- `infra check`: the largest connected part holds 98.41 % of the public roads' length; Ljubljana to Maribor 124.7 km (reference 125.7 km).

## 2026-12-20, night: the application redesigned (code, D-060)

- Light analytical look, Public Sans, one teal accent, a sidebar with the person's menu (language, theme, logout), fields coloured by family in the catalogue.
- To deploy: pull on sentinel and build `web/` (`npm ci` fetches the new typeface); no restart.

## 2026-12-20: Plan 12, the road network (code only; nothing is deployed)

On sentinel only reading (what road geometry the registry has: none). The cadastre's file was downloaded to a laptop and imported into a local database for the trial.

- `ingest/gurs_kgi.py`: the roads of the GURS cadastre of public infrastructure (CC BY 4.0), through GURS's download application JGP; a file is kept under the date in its name.
- Migration **0014**: `road_edge` (one row per road axis, with its two nodes, class, section and name).
- `infra/roads.py`, `python -m soca_fm.infra roads` and `route`: 155,691 axes (62,590 km), of them 135,333 on public roads (39,997 km); 7,290 bridges and 129 tunnels as entities (D-059).
- Trial on the file of 2026-12-19: 44 s for the import. The largest connected part holds 98.41 % of the public length; Ljubljana to Maribor is 124.7 km against 125.7 km on OpenStreetMap (OSRM), 0.8 % apart.
- To deploy: DEPLOYMENT.md §3.14, "Road network".

## 2026-12-20: Plan 13 started: forecasting, first part (code; on sentinel only reading)

- New: `src/soca_fm/forecast/` (target groups, the context a model may see, runs as issued, scores, back-test), `src/soca_fm/models/` (the interface, persistence, seasonal naive), migration 0013 (`forecast_score`), extra `forecast` in `pyproject.toml`. D-057.
- **Nothing runs on a schedule and nothing was written to the database.** Migration 0013 is not applied on sentinel.
- On sentinel: a worktree `D:\Users\Klemen\soca-fm-plan13` (detached, the branch of this change) and the files of four back-tests in `D:\Users\Klemen\soca-fm-plan13-out` (outside `data`). Both may be deleted once the change is merged. The database was read through the application role: the registry, `series_latest`, and the observations of the target series.
- Found while looking: no forecast of any provider was in `forecast_value` at the time (the ECMWF runs were loaded later the same night, see the entry above); the plan's hourly schedule for rivers and air would write about 25 million rows a day with four models (D-057, open for the owner).

## 2026-12-20, night: the catalogue as a graph; Parquet for IJS (code, D-058)

- `GET /api/v1/catalogue`, `GET /api/v1/download`, `may_download` in `/auth/me`; `/series` searches variables, quantities and places and filters by domain and variable; `auth user set --org`.
- `pyarrow` added to the base dependencies (sentinel's environment has it already).
- To deploy: pull on sentinel, install the packages if `pyarrow` is missing, `jobs restart api`, build `web/`. To let somebody download: their institution is `IJS`.

## 2026-12-20, night: operations pages deployed; nine sources backfilled; measurements counted (code)

- PR #70 deployed: sentinel pulled, `jobs restart api`, `web/` built; `peer_status` runs. atena pulled, `scripts/atena/setup.sh` installed `psutil` into `.venv312`, its supervisor was stopped and started again with `scripts/atena/start.sh` (its jobs ran on). Both machines write `data/jobs/machine.json`.
- Backfill on sentinel (one detached run, 21:45 to 22:59, log `data\logs\backfill_rest.log`): sunseed 37.5 M rows, eles 0.48 M, gie 0.25 M, jao 1.96 M, energy_charts 3.48 M, nib_buoy 15.5 M, eea_aq 11.8 M, entsoe 12.3 M, ecmwf_opendata 33.6 M; 3,317 files, none failed. Earlier the same evening calendar, atena and elektro_ljubljana (3.2 M rows). `police_accidents`, `arso_potresi` and the open_meteo forecasts were left out on purpose.
- The first page counts the measurements next to sources and series: what the caller sees, of all (`n_obs` of the series, `total.observations` of `GET /api/v1/sources`). To deploy: pull, `jobs restart api`, build `web/`.

## 2026-12-20: Plan 12, the river network on sentinel (22:58 to 23:05)

With the owner's go, in the live checkout:

- `git pull` to b07762f (only the river network was new), `alembic upgrade head`: revision **0012**.
- `python -m soca_fm.ingest drsv_hidro --layers lines`: `lines_20261214.zip`, 170 MB.
- `python -m soca_fm.infra rivers`: 406,871 segments, 4,875 watercourses created, 398 of 640 gauges placed (210 by their settlement), 5,244 relations. A second run wrote nothing.
- Nothing was restarted. `infra downstream "Radovljica I"` gives the Sava's gauges in order down to Jesenice na Dolenjskem, 172 km.

## 2026-12-20: Plan 12, the river network (code only; nothing is deployed)

On sentinel only reading (the river gauges, their positions and how well these are known). The register was downloaded to a laptop and imported into a local database for the trial.

- `ingest/drsv_hidro.py`: the hydrography of DRSV (CC BY 4.0), five zip files of shapefiles; a file is kept under the date the server gives for it.
- Migration **0012**: `river_edge` (one row per segment of a watercourse, with its two nodes) and `register_import` (which file of a register the tables hold).
- `infra/rivers.py`, `python -m soca_fm.infra rivers`: 406,871 segments (40,834 km), 4,875 named watercourses as entities of the new type `watercourse`, and the relations gauge `measures` watercourse, gauge `upstream_of` the next gauge, watercourse `upstream_of` the one it ends in (D-055). `infra/shapefile.py` reads the shapefiles without GDAL.
- Trial on the register of 2026-12-14: 66 s for the import, 8 s to place the gauges; 398 of 478 gauges with a position placed. From Radovljica the Sava's gauges come out as Podnart, Okroglo, Kranj, Medno, Šentjakob, Litija, Hrastnik, Radeče, Čatež, 164 km.
- To deploy: DEPLOYMENT.md §3.14, "River network".

## 2026-12-20, late evening: operations pages for both machines (code, D-054)

- `jobs/machine.py`, `jobs/peer_status.py` (a new job on sentinel, every 5 minutes), `GET /api/v1/ops/machines`, and the operations pages Machines, Live services, Processes, Jobs and logs, Loader.
- `psutil` added to the dependencies and to `scripts/atena/setup.sh`. sentinel's environment already has it; atena's does not.
- To deploy: pull on sentinel (the supervisor reloads itself and starts `peer_status`), `jobs restart api`, build `web/`. On atena: pull, `bash scripts/atena/setup.sh`, then let cron start a new supervisor.

## 2026-12-20: Plan 09, second pass and its cases on both machines (21:47 to 22:52)

- sentinel: `git pull` to `ec29efb` at 21:47 (the supervisor started again by itself), `jobs restart traffic_nap` at 21:56:32, `jobs restart nap` at 21:59:21.
- atena: `git pull` to `97315e4` and `jobs reload` at 22:15, `jobs restart nap` at 22:19:55, `jobs restart traffic_nap` at 22:37:25, after its `nap` had made a complete poll.
- Each restart came right after the poller's own poll; a restarted poller waited for its next due poll and did not ask early. No poll was missed on either machine.
- Seen afterwards: `raw/traffic/series.jsonl` describes 6,208 counter series on each machine (atena had no such file before); the records of `nap` carry `station_id` and `variable` beside the old names; `jobs status` ok on both; sentinel's `pull_backup` reads atena as before.
- Before each pull the new code was loaded on that machine from a separate worktree with a scratch data folder. The one on atena was removed again; the one on sentinel (`soca-fm-plan09`, with `soca-fm-scratch\plan09-check`) stays from the earlier checks and can be removed.

## 2026-12-20: Plan 08 closed; the supervisor's sign of life in `/ready` (code and documentation)

- `/api/v1/ready` has `supervisor_age_s`, also when the database is down. atena's watchdog (`jobs/supervisor.py`, `sentinel_age`) reads it there and falls back to the old `/api/jobs`.
- Plan 08 is done (D-053): Caddy is plan 18's, the CAP feed and the SensorThings facade are plan 11's.
- To deploy: pull on sentinel and `jobs restart api`; pull on atena (its supervisor reloads itself). Either order.

## 2026-12-20: Plan 08's acceptance checks measured on sentinel (documentation only)

- Latency within every budget, also across a poll of `nap`; nobody sees an internal series. Numbers in `plan/08-api.md`; all five checks ticked.
- The budget for `alerts?state=open` is now a check of plan 11, which builds that endpoint (D-052).
- On sentinel only reading: HTTP requests to the API and two read-only questions to the database.

## 2026-12-20: Plan 09, the cases left by the second pass (code only; nothing restarted)

- The owner decided the eight cases (`plan/09-connector-contract.md`, part D): five accepted as exceptions, two done here, one (`arso_meteo` retries) waits for its archive download.
- `traffic`: the counters' poller describes its series from the feed at each poll (station, road, lane, direction, speed limit, position converted from the old national grid). If the description fails, the values are stored all the same. Takes effect at the next restart of `traffic_nap` on each machine.
- `ecmwf_opendata`: a run that is still not in the bucket 7 days after its day is marked empty and not asked again; until then it is asked at every run, as before. The first scheduled run after this is deployed asks once more for every old missing run and marks them.
- `geo.grid_to_wgs84` (national grid to latitude and longitude) now lives in the connectors' geography helpers, with its test; the old dashboard file that held it is gone.

## 2026-12-20: Plan 21 written: anomaly detection (documentation only)

Nothing was changed on the machines and no code was written.

- `plan/21-anomaly-detection.md`: expected bands per series, and the rule kind `unexpected` that plan 11's engine evaluates; a value outside its band is a *suspect* sensor or an *unusual* situation. D-049, a draft.
- `off_forecast` moved there from plan 13 part F; plans 00, 11, 13 and 19 point to it.
- `PLAN.md`: component O, the gap it closes, phase 3, and a box in the order of work: 11 is needed by 21, and 21 runs beside 13.

## 2026-12-20: Plan 12, the spatial units on sentinel (20:55 to 21:01)

With the owner's go, in the live checkout:

- `git pull` to 813874b. This also brought the code of plan 15 step B (#57); `dashboard` was **not** restarted, `web/` not built, the firewall not touched, so the site runs as before until that session deploys it.
- `registry sync`: 33 entity types and the source `gurs_rpe` written, nothing else changed.
- `python -m soca_fm.ingest gurs_rpe`: four layers, 19 MB, under `data\raw\gurs_rpe\files`.
- `python -m soca_fm.infra units`: 6,035 settlements created, 282 known entities updated (212 municipalities and 58 administrative units got their outline, 12 regions their code), 12,846 codes, 6,305 parents.
- `jobs restart loader`, so that new 112 events are written with their municipality.
- `python -m soca_fm.events backfill --kind interventions --again`: 23 files, 389,726 events changed (their municipality), none failed. 17 older events of the live list stay unlinked.
- Checked afterwards, reading only: the registry's job leaves `attrs.register`; the interventions of 2023-08-04 per municipality come back in 6 ms; the police accidents of 2024 per municipality, by a spatial join, in 0.2 s.

## 2026-12-20: Plan 12 begun: entity types, the GURS spatial units (code only; nothing is deployed)

On sentinel only reading (which codes the registry and the 112 events carry). The register was downloaded to the development machine and tried in a throw-away schema.

- `ingest/gurs_rpe.py`: municipalities, administrative units, statistical regions and settlements from the open WFS of GURS (CC BY 4.0), one file per layer under `raw/gurs_rpe/files/`.
- `src/soca_fm/infra/`: `python -m soca_fm.infra units` writes them as entities with outline, official codes and parents; known municipalities and administrative units get their outline and no second entity. D-048.
- `registry/entity_types.csv`: the types of plan 12, part A. The registry's sync keeps `attrs.register`.
- Events: an importer may name the entity by one of its codes (`entity_key`); 112 interventions name their municipality.
- To deploy: DEPLOYMENT.md §3.14.

## 2026-12-20, evening: the old site's files deleted on sentinel; totals on the first page

- About 21:50: `main` pulled to `7922536`, `web/` built, `jobs restart api`. `/api/v1/sources` now carries `total` (43 sources, about 182,800 series) and the first page shows the visitor's part of it.
- Deleted on sentinel with the owner's yes, after checking that no build process of the old site was running: `data\dashboard\series_store` (13.6 GB, 181 files), `profiles`, `heatmaps`, `filecache.pkl` (149 MB), `inventory.json`, `history.jsonl`. Left in `data\dashboard`: `tls`, `tls-staging`, `acme`, `tiles`, `progress_samples.json`.
- Found by a read-only check: 13 sources of the database have files the loader never took, because no backfill was run for them (`source.meta.loader.backfilled` is empty): `eea_aq` 274 files, `energy_charts` 423, `jao` 385, `gie` 114, `nib_buoy` 111, `sunseed` 13, `atena` 2, `calendar` 2, `elektro_ljubljana` 2, `ecmwf_opendata` 1,436, and in part `entsoe` (570 of 615), `eles` (4 of 17). About 700 MB of Parquet in all. Their series are in the registry and show no values. Not loaded yet.

## 2026-12-20: The web application is the site; the old pages are removed (D-050)

- `soca_fm.dashboard` serves `web/dist` at `/` on ports 443 and 80. Kept: redirect to HTTPS, certificate renewal, `/api/v1` passed on to the API, `/tiles/`, `/api/jobs` and `/api/alerts` in their public form (atena and the supervisor ask them).
- Removed: `dashboard/static` (four pages), their endpoints, the inventory scan, the series store, profiles, the sensor index, heatmaps, the operators' token; 11 modules and the tests of them. Port 8443, `--app-port` and `/to-app` of the entry below are gone before they were used on a machine.
- Not shown any more for now: sensor map, heatmaps, "still to download", growth chart.
- On sentinel, 21:20: `main` pulled to `11d46b8`, `web/` built there (`npm ci`, `npm run build`), `jobs restart dashboard`. Checked afterwards: the process listens on 80 and 443 only; `/` and `/catalogue` give the application, `/api/v1/sources` answers through it, `/api/jobs` and `/api/alerts` answer the machines, `/api/status` is 404. Between the pull and the restart (about two minutes) the old process had lost its page files. Nothing under `data\dashboard` was deleted.

## 2026-12-20: Plan 15 step B: catalogue, entity panel, operations; the application on port 8443 (code only)

Nothing was changed on sentinel or atena. The pages were looked at on a laptop with requests passed on to the public API on sentinel, as nobody.

- `web/`: the catalogue (sources with licence and coverage, search over stations and series, a page per source and per series with its curve and a CSV of the values shown), the entity panel (series by quantity with the latest value, a chart with holes where data is missing, relations, events nearby) and, for operators, the operations page (open problems, jobs, a job's log, what the loader did). D-047.
- `soca_fm.dashboard --app-port 8443`: the old site's process also serves the built application on a port of its own, with the same certificate. `/to-app/<page>` on the old site leads there, for the way back from a login. The job `dashboard` is started with the port.
- To deploy: DEPLOYMENT.md §3.13.

## 2026-12-20: Plan 08 without the move of the old pages (documentation only)

- The old pages are not moved onto `/api/v1`; the old site is retired with plan 15 (D-046). Plan 08 loses steps 11 to 13 and one acceptance check; Caddy stays.
- Plan 08 records the first latency run on sentinel with the loaded data: every budget held.

## 2026-12-20: Plan 09, second pass over the connectors the audit named (code only; nothing restarted)

- `chunks.run_chunks` can fetch several chunks at a time (`workers=`) and knows the answer `SKIPPED` (not now: nothing stored, nothing marked, no failure).
- `modis_ornl`, `ecmwf_opendata`, `static_layers` and the bicycle files of `traffic` run through it; `radioaktivnost` lets it mark the empty years.
- Changed behaviour: a `modis_ornl` point or an `ecmwf_opendata` run with failed requests is still kept as `_partial` and asked again, but now counts as failed, so a run in which nothing complete was written ends non-zero. `static_layers` marks a file the provider does not have (404) as empty and does not ask again; `--force` asks for everything.
- Metadata: `ecmwf_opendata` writes series records (it wrote none); `traffic` (`pldp`, `bikes`) and `nap` write through `SeriesMeta`, old names kept. For `nap` this takes effect at its next restart; no restart was made for it.
- What is left is a list of eight cases in `plan/09-connector-contract.md`, part D, for the owner to decide one by one.

## 2026-12-20: atena on the current code (20:04 to 20:20)

- Before: the pollers of sentinel (new code since 17:00) were compared with atena (old code) over three hours; they agree (`plan/09-connector-contract.md`, "Compared with atena").
- `defusedxml` 0.7.1 installed into `~/soca-fm/.venv312` with `uv`; it was missing, and `scripts/atena/setup.sh` now installs it.
- `git pull` from `98c8cb5` to `22c2dfd`, then `jobs reload`: the supervisor started again with the new code at 20:04:41, its jobs kept running.
- `jobs restart traffic_nap` at 20:06:57 and `jobs restart nap` at 20:18:57, each right after its own poll; `plants_live` ran on the new code at 20:11. All three made complete polls. `arso_live` is on standby there and was not started.
- New on disk on atena: `raw/traffic/_polls/`, `raw/plants_live/_polls/` (single polls; atena does not merge days) and the pollers' `state.json`. The older per-poll tables stay.
- A worktree `~/soca-fm-check` and an empty folder `~/soca-fm-check-data`, made for the check before the pull, were removed again.

## 2026-12-20: Plan 15 step A, the skeleton of the web application (code only; nothing is deployed)

Nothing was changed on sentinel or atena. The page was looked at on a laptop, with its requests passed on to the public API on sentinel (reading only, as nobody).

- `web/`: Vite, React and TypeScript; a client typed from `docs/openapi.json`; the frame with language switch (Slovenian first), theme switch and user menu; login through the API; navigation and routes hidden by role; a 401 from anywhere leads to the login page; the shared states (loading, no data, old data, refused, failed); `Value` (number with unit and time) and `Attribution`. The first page shows the loader's lag and the counts of sources and series. D-042.
- `docs/openapi.json`: the GeoJSON answers of `/entities` and `/events` no longer refer to `#/$defs/…`, which is nowhere in the document.
- CI: a job `web` (audit, generated types current, lint, tests, build). Dependabot watches `web/`.
- To work on it: `cd web && npm ci && npm run dev`, with the API on this machine (`python -m soca_fm.api`) or `SOCA_DT_API` naming another.

## 2026-12-20: The API after its first start on sentinel: `/ready`, one worker (code only)

- `/ready` no longer answers 503 because the API's role may not read the schema's revision; `schema_revision` is null there. A check that does fail is now logged with its reason (D-041).
- `python -m soca_fm.api` starts one worker process on Windows (two elsewhere): a second worker could die at the start with `WinError 10022`.
- To deploy: pull and `jobs restart api`. No migration, no change of rights in the database.

## 2026-12-20: The API behind the site's address (code; deployment noted below when done)

- The old web site forwards `/api/v1/*` to the API on the same machine when `SOCA_FM_API_UPSTREAM` is set (D-040); new supervisor job `api` (`soca_fm.api --port 8001`).
- **To deploy on sentinel, in this order:** install the packages with the extra `api` (and `defusedxml`); `alembic upgrade head` (0011); pull (the supervisor then starts `api`); `jobs restart dashboard`; set `SOCA_FM_API_UPSTREAM=127.0.0.1:8001`; `python -m soca_fm.auth bootstrap-admin --github <user name>`.

## 2026-12-20: Plan 17 part 2 (code only; nothing is deployed)

Nothing was read or changed on sentinel or atena.

### In the repository

- **Second factor** for `operator` and `admin`: `auth/totp.py`, migration 0011 (`app_user.totp_confirmed`, `totp_step`; `user_session.second_factor`), the plain page `GET`/`POST /api/v1/auth/second-factor`, `DELETE /auth/users/{id}/second-factor`, `user set --reset-second-factor`. `/auth/me` has `pending_role`.
- **Tests that keep access in one place**: `tests/test_access_rules.py` (in the CI job `database`).
- **Audit log readable**: `GET /auth/audit` (JSON, CSV), `python -m soca_fm.auth audit`; `python -m soca_fm.auth review` lists unused accounts.
- **XML from providers** goes through `ingest/xmlsafe.py` (`defusedxml`): `arso_live`, `arso_hydro`, `entsoe`, `nap`, the road events, the old dashboard's heat map. **New package `defusedxml` in `pyproject.toml`.**
- `docs/LICENCES.md`, written by `python -m soca_fm.registry licences`; `docs/DATA-PROTECTION.md` (draft, not yet read by anybody); `docs/INCIDENT.md`. D-039.

### To deploy, in this order

1. On sentinel **and atena**: install the packages (DEPLOYMENT.md §3.6) before pulling. If this is forgotten the XML connectors keep working and warn in their logs.
2. `alembic upgrade head` on sentinel (0011 adds three empty columns; nothing is rewritten).
3. `jobs restart dashboard` and the pollers that read XML (`arso_live`, `nap`, `traffic_nap`), each right after one of its polls (§2).
4. Nothing to restart for the login parts: the API is not started anywhere yet.

- **Unpacking limits** (`ingest/limits.py`) in `arso_hydro`, `entsoe`, `lightning`, `police_accidents`, `copernicus_cds`, `nap`, `sensor_community` and the accident events; **the old dashboard's cache files** are read through `dashboard/plainpickle.py` (same files, nothing to rebuild).
- **CI**: `pip-audit` on the installed packages (it found the four `orjson` advisories that plan 08 then removed, D-037); `.github/dependabot.yml`, which will open pull requests for updates weekly.
- `python -m soca_fm.auth digest`: refusals, tokens from new addresses and changes of the last week.
- What concerns production (readings by people, outside review, edge, host, backups) moved from plan 17 to plan 18 part G.

## 2026-12-20: Plan 09, the pollers on the new code (sentinel, 16:55 to 17:01)

- Restarted through the scheduler, one after another, each between two of its polls: `traffic_nap` 16:55:49, `nap` 16:57:36, `arso_live` 17:00:02. No poll was missed; each made a good poll within a minute of its start. `arso_live` was restarted two minutes before a due poll, so ARSO got no extra round of requests.
- No pull and no migration in this step (sentinel was on `d9946b8`). Nothing on atena: it stays on `98c8cb5` for the comparisons, which end on 2026-12-22.
- New on disk: `raw/traffic/_polls/` (staged polls and `state.json`; one day table per day from now on, the per-poll files stay), `raw/nap/_polls/state.json`, `raw/arso_live/_polls/state.json`.
- Two warnings at the first start (`metadata: names outside the fixed set`: `datex_type` in `nap`, `day` in `arso_live`) were wrong reports, not faults in the data; fixed in the code.
- Details and the evidence for `arso_live`: `plan/09-connector-contract.md`, "On the machines".

## 2026-12-20: The API without orjson (code only)

- `orjson` has four open advisories with no fixed release, two of them in the function that wrote every answer (D-037). The API now writes JSON with the standard library; `orjson` is removed from the extra `api`.
- Nothing ran with it: the API is not started on any machine and the extra is not installed on sentinel. **When the extra is installed there, do not install orjson.**

## 2026-12-20: Plan 10, events read a second time on sentinel (about 18:30 to 18:40)

- With the owner's approval, one kind after another, smallest first: `python -m soca_fm.events backfill --kind … --again` for outages, earthquakes, accidents, interventions and lightning. Before and after each a fingerprint of the kind's rows without `last_seen` (reading only): identical every time, 0 new and 0 changed rows, no failed file. `road` was not read again.

## 2026-12-20: Plan 10, the history of events read on sentinel (16:55 to 17:02)

- `python -m soca_fm.events backfill --kind …` for earthquakes, accidents, interventions, lightning, outages and road, one after another, on the code of d9946b8. 743 files, none failed, `outbox\failed` empty. 1,843,550 events in `event` (1.1 GB with indexes); the numbers per kind and the acceptance checks are in `plan/10-events.md`.
- Before it the loader had read the live 112 list by itself (94 events): a job that saves a raw file of events leaves a notice.
- Nothing else was changed on sentinel: no pull, no migration, no job restarted. The checks afterwards only read. One check script of mine ran for ten minutes on one processor core before I stopped it and corrected it.
- Open there: grid outages have no unit names (`series.meta.unit_name` is empty for ENTSO-E); `nap` writes notices for its polls only after its restart.

## 2026-12-20: Plan 10, events (code only; nothing is deployed)

On sentinel only reading: the raw files of events were counted and looked at (lightning: 298, 379 and 430 thousand flashes in 2024, 2025 and 2026). Nothing was written or restarted there or on atena.

### In the repository

- `src/soca_fm/events/`: the event types (`event_types.csv`), one upsert, the importers for earthquakes (ARSO, EMSC), lightning, police accidents, NAP road events and roadworks, 112 interventions (report and live list) and grid outages; `python -m soca_fm.events` (`types`, `backfill`, `reconcile`, `status`). D-036.
- Migration `0010`: `event_type.severity_scale`, an index on `event (source_id, t_start)`.
- The loader reads raw files of events and, after an outage table, the outages. `ingest/common.save_raw` writes a notice for raw files of events; `sos112` for its live list.
- `GET /events`, `/events/{id}`, `/events/types`; `docs/openapi.json` regenerated.
- CI: the database job also runs `tests/test_events.py`.

### To deploy (after plans 05 and 06 are deployed; DEPLOYMENT.md §3.12)

1. `alembic upgrade head` (0010) **before** the loader runs this code: without it the first event file fails.
2. Pull. The loader then reads event files it is told of. The pollers and jobs write those notices only after their next start (`nap`: restart it alone, when convenient; the periodic jobs pick the code up by themselves).
3. `python -m soca_fm.events backfill --kind …`, one kind at a time; then the acceptance checks of plan 10.

## 2026-12-20: Plan 05 checked on the live database (16:02, read only)

- The acceptance checks of plan 05 were repeated on `twin` with the read-only role; the numbers are in `plan/05-registry.md`. Every key of the 39 metadata files has its row (170,431), the five named stations are one entity each, and a forced `registry sync --dry-run` (it rolls back) found nothing to change.
- Of 1,000 random rows of raw data 49 have keys that no metadata file describes (ECMWF forecasts, NAP counters). The loader registers such keys when it loads their files; this closes with the backfill of plan 06.
- Nothing was changed on sentinel. The worktree `D:\Users\Klemen\soca-fm-plan05` from before the deployment is still there and can be removed (`git worktree remove`).
- Plan 05 is green in PLAN.md.

## 2026-12-20: Plan 07, the lake is built on sentinel

Nothing was changed on the machines for this entry; it records what was found after the deployment.

- The job `lake` ran for the first time 15:55–16:03 and built all twelve sources into `data\lake` against the live registry: 729,389,766 rows of 37,350 series, 4.8 GB, the same count per source as in the trial.
- `python -m soca_fm.store.lake verify` (reads the raw files, writes only to the temporary folder): equal for all twelve.
- `jobs status` ok on sentinel and on atena. atena's checkout is still at the merge of plan 04; nothing of the lake runs there.
- The trial worktree `D:\Users\Klemen\soca-fm-plan07` on sentinel is no longer needed and can be removed.
- Plan 07's last acceptance check is ticked; `PLAN.md` shows the plan as done.

## 2026-12-20: Deployment of `e3f0980` on sentinel (15:53 to 15:56); plan 03 finished

From `98c8cb5`. It brings the code of plans 05, 06, 07, 08, 09 and 17 part 1 to sentinel. atena stays on `98c8cb5`.

- The new jobs `registry`, `loader`, `loader_reconcile` and `lake` were paused before the update, then `store.admin bootstrap` and `alembic upgrade head` (revisions 0008 and 0009) were run.
- The old supervisor stopped with an error once, because it watched `ingest/bulk.py`, which the update deletes. It was started again within seconds; the downloads kept running.
- `registry` was resumed and filled the live database: 170,431 series in 26.5 s. Then `loader` was resumed, the dashboard restarted and `lake` resumed: all twelve sources were built in 7.5 minutes (15:55 to 16:03), 4.8 GB, no errors.
- **`loader_reconcile` is still paused**: it would load the whole history of every source with one loaded file (DEPLOYMENT.md §3.8).
- `nap`, `traffic_nap` and `arso_live` were not restarted: they run the code from before and write no notices for the loader yet. `plants_live` and the other timed jobs use the new code from their next run.
- The API is not started.
- Checked from atena: the pages answer 200, the job log 403. All jobs ok.
- Plan 03: the check of `series_store.log` is ticked after 18 hours instead of 24, by the owner's decision. The daily rebuild of `arso_meteo`, due after 20:43, had not run by then.

## 2026-12-20: Plan 08, operators' endpoints, fuzz test, latency script (code only)

Nothing was deployed and nothing on sentinel or atena was touched.

### In the repository

- `/api/v1/ops/jobs`, `/ops/jobs/{name}/log`, `/ops/ingest` (scope `ops`): `src/soca_fm/api/routers/ops.py`, `store/queries/ingest.py`.
- `src/soca_fm/jobs/report.py`: the reader of the supervisor's record, moved out of `dashboard/jobs.py` (which still offers the same names to the old pages).
- `tests/test_api_fuzz.py` (schemathesis, new in the `dev` extra); CI runs it in the `database` job.
- `scripts/api_latency.py` and `scripts/api_bench_twin.py` (DEPLOYMENT.md 3.11).
- Settings `SOCA_FM_API_RATE_ANONYMOUS`, `SOCA_FM_API_RATE_AUTHENTICATED` (optional) in `configs/secrets.env.example`.
- Decisions: `docs/DECISIONS.md` D-035.

## 2026-12-20: Plan 17, the /auth endpoints (code only; nothing is deployed)

Nothing was done on sentinel or atena.

### In the repository

- `src/soca_fm/api/routers/auth.py`, `api/models/auth.py`: login at Google or GitHub and the way back, the invitation link, a plain login page, logout, `me`, API tokens, accounts, invitations and grants for an admin who is logged in. `docs/openapi.json` regenerated; docs/API.md has the list.
- `soca_fm/auth`: a client address that is not an address is stored as none (it failed the insert before).
- CI: the database job now also runs `tests/test_auth.py` and `tests/test_api_auth.py`. **Until now the database tests of `test_auth.py` were skipped in CI** (the job names its files); they had run only on the development machine.

### To deploy

With the API (plan 08 step D) and DEPLOYMENT.md §3.10. The first login after that is the first against the real providers.

## 2026-12-20: Plan 08, the API (code only; nothing runs on the machines yet)

Nothing was deployed and nothing on sentinel or atena was touched.

### To deploy (later, with step D of plan 08; needs the deployments of plans 05 and 06 first)

1. On sentinel install the extra into the live `.venv`: `uv pip install --python .venv\Scripts\python.exe -e ".[api]"`.
2. Add the service `api` to `jobs/services.py` (`soca_fm.api --port 8001`, a loop) and put Caddy in front. Until then nothing starts the API.

### In the repository

- `src/soca_fm/api/`: the FastAPI application under `/api/v1`: `python -m soca_fm.api --port 8001`, and `python -m soca_fm.api openapi --write` for `docs/openapi.json`.
- `src/soca_fm/store/queries/`: `registry.py`, `latest.py`, `access.py`; `system.py` gained the loader's state and the credits of sources.
- `docs/API.md` (conventions and examples), `docs/openapi.json` (generated; a test keeps it current).
- `tests/test_api.py` and `tests/fixtures/twin_small.sql`: 3 sources, 10 entities, 30 series, 2 days of invented data.
- `pyproject.toml`: the extra `api` (`fastapi`, `uvicorn`, `orjson`, `python-multipart`, `httpx` for the tests). CI installs it and runs the API tests in the `database` job.
- Who asks is `soca_fm.auth.Access` (plan 17 part 1, merged before this): `read_series` is called with it.
- Decisions: `docs/DECISIONS.md` D-034.

## 2026-12-20: Plan 17 part 1, login and access (code only; nothing is deployed)

Nothing was done on sentinel or atena. Tested against a throw-away database container on the development machine.

### To deploy (after the pull; before or with plan 08)

1. `alembic upgrade head` (revision 0009). It drops the unused column `app_user.oidc_sub` and adds five tables.
2. The steps of DEPLOYMENT.md §3.10: the two OAuth clients, then `python -m soca_fm.auth bootstrap-admin --github <user name>`.

### In the repository

- `src/soca_fm/auth/`: `Access` (who may see what, as an SQL condition), login with Google or GitHub by invitation, sessions, API tokens, accounts and grants, the audit write, `python -m soca_fm.auth`.
- `migrations/versions/0009_login.py`; the new tables are private to the read-only role (`store/grants.py`).
- `docs/THREAT-MODEL.md` (plan 17 A). D-033. Plan 17 is in two parts; plan 08 depends on part 1.
- Settings `SOCA_FM_GOOGLE_CLIENT_ID/SECRET`, `SOCA_FM_GITHUB_CLIENT_ID/SECRET` in `configs/secrets.env.example`.
- `store/read.py`: `read_series` and `resolution_for` take a required `access`; a series the caller may not see gives no rows.
- No new dependency.

## 2026-12-20: Plan 07, the lake (code only; nothing is built on the live machine yet)

Nothing was deployed: the live checkout on sentinel was fetched into, not switched or pulled; the database `twin` and `data\` were not written to.

### On sentinel

- `duckdb` 2.0.1 was installed into the live `.venv` (`uv pip install "duckdb>=1.1"`): the new job needs it, nothing that runs today imports it.
- A separate worktree `D:\Users\Klemen\soca-fm-plan07` (detached, the branch of this plan). It can be removed after the deployment (`git worktree remove`).
- In `twin_test`: a schema `plan07` was built with the migrations and filled by `registry sync` from the real `data\raw\*\series.jsonl` (read only). All twelve lake sources were built from the real files into `D:\Users\Klemen\soca-fm-scratch\plan07\`, read, verified and timed. The schema was dropped and the folder deleted afterwards. Results in `plan/07-lake.md`.
- `jobs status` afterwards: every service ok.

### To deploy (after the pull, and after the deployments of plans 05 and 06: the registry filled, the schema at revision 0008)

1. Nothing by hand: the supervisor reloads itself and runs the new job `lake` every 6 hours. Its first run builds all twelve sources into `data\lake\` (under 7 minutes, 4.8 GB on D:, scratch space under `data\_cache\duckdb` while it runs).
2. `python -m soca_fm.store.lake status` shows the result; `python -m soca_fm.store.lake verify` checks it against the raw files.
3. Until the registry is filled the job fails and says so (it cannot give the series their ids).

### In the repository

- `src/soca_fm/store/lake.py`: `python -m soca_fm.store.lake build | status | verify`.
- `src/soca_fm/store/read.py`: `read_series`, one function for the backends `db`, `lake` and `forecast`; `choose_resolution`, `resolution_for`.
- `src/soca_fm/store/export.py`: `python -m soca_fm.store.export`, the hand-over format for the training machines.
- `jobs/services.py`: the service `lake`, every 6 hours, on sentinel. `jobs/backup.py`: `data/lake` is not mirrored (it is built from `data/raw`).
- `pyproject.toml`: the extra `lake` (`duckdb`, `pyarrow`). Settings `SOCA_FM_LAKE_*` (all optional) in `configs/secrets.env.example`.
- CI: the lake tests run in both jobs; those that need a database in the database job.
- `PLAN.md`: the order of work is a diagram with the state of every plan.
- Decisions: D-032.

## 2026-12-20: Plan 05, the registry (code only; the live database is not filled yet)

Nothing was deployed: the live checkout on sentinel was fetched into, not switched or pulled, and the database `twin` was not written to.

### On sentinel (test database only)

- A separate worktree `D:\Users\Klemen\soca-fm-plan05` (detached, the branch of this plan). It can be removed after the deployment (`git worktree remove`).
- In `twin_test`: a schema `plan05` was built with the migrations, filled from the real `data\raw\*\series.jsonl` (read only) as the application role, checked, and dropped again. Results in `plan/05-registry.md`.
- `GRANT TEMPORARY ON DATABASE twin_test TO twin_app`: the first run was refused because the application role could not create temporary tables. `store.admin bootstrap` now grants this; **`twin` gets it at deployment** (below).

### To deploy (after the pull)

1. `python -m soca_fm.store.admin bootstrap` (safe to repeat; grants the temporary tables). Until then the new job `registry` fails with a message that says so.
2. Nothing else: the supervisor reloads itself and runs `registry` every 30 minutes. The first run fills the tables in about half a minute; `python -m soca_fm.registry review` shows the result.

### In the repository

- `src/soca_fm/registry/`: `python -m soca_fm.registry sync | review | lock | quantities`; flat files `quantities.csv`, `entity_types.csv`, `overrides.csv`.
- `semantics.csv`: new column `quantity_code`; three rows for Open-Meteo variables that had none.
- `jobs/services.py`: the service `registry`, every 30 minutes, on sentinel.
- `store/admin.py`: the application role may create temporary tables.
- CI: the registry tests run in the database job; the package is under the full lint rules and strict types.
- Decisions: D-030.

## 2026-12-20: Plan 09, the connector contract (code only)

Nothing of this plan was deployed by this work and nothing on the machines changed: no pull, no restart, no request to a provider. Only the names of the files under `raw/` on sentinel were listed and `jobs status` read. The framework, the connectors and `plants_live` were merged to `main` on 2026-12-20; at 07:10 sentinel was still on the commit of plan 04, with all 25 services in order.

### On sentinel, about 08:00 (read only)

- A separate worktree `D:\Users\Klemen\soca-fm-plan09` (detached, the scheduler branch) and an empty data folder `soca-fm-scratch\plan09-check`. The live checkout was fetched into, not switched or pulled.
- From that worktree the new service list was loaded with sentinel's own Python environment: every connector imports, and it gives the same 25 job names as `jobs status` of the running supervisor, with 17 queues and 40 commands. Nothing was started.
- Both folders can be removed once the scheduler is deployed (`git worktree remove`).

### In the repository (seven stacked pull requests, see `plan/09-connector-contract.md`)

- `ingest/timeutil.py`, `textutil.py`, `http.py`, `chunks.py`, `meta.py`, `contract.py`, `poller.py`: one set of helpers and one declaration (`SPEC`) for every connector. The command line is built from `SPEC`; the old arguments work as aliases.
- All 42 connectors migrated. `tests/test_contract.py` plans each one against the listing from sentinel, so a renamed chunk fails the test instead of downloading an archive again.
- Pollers on one base (`plants_live`, the NAP counters of `traffic`, the `goriva` snapshot, `arso_live`, `nap`): staged polls, day tables, a state file, raw copies. Names on disk unchanged, except that the NAP counters now get one table per day (the per-poll files stay).
- Defects of CURRENT_ARCHITECTURE §8 fixed, each with a test (29 February in `entsog`, hourly groundwater key, leftover `_partial` files, shared tables in `sos112`, the `goriva` snapshot key, `modis_ornl` out of the scheduled set).
- The scheduler builds its services and download queues from the connectors; `ingest/bulk.py` is deleted.
- Decisions: D-029.

## 2026-12-20: OpenStreetMap basemap shows tiles again (in effect after the next deployment)

- Since plan 03 step 6 the pages send `Referrer-Policy: same-origin`, so tile requests to
  OpenStreetMap carried no `Referer` and were answered with the "Access blocked" tile
  (osm.wiki/Blocked). The OpenStreetMap tile layer now asks for
  `strict-origin-when-cross-origin` itself: its tile server sees our origin, never a path.
  The site-wide header and the other basemaps are unchanged.

## 2026-12-20: Plan 04, the database

Live collection ran throughout. No poller was restarted and no machine rebooted.

### In the repository (pull request #5, merged as `98c8cb5`)

- `migrations/`: Alembic with seven revisions in plain SQL (registry, observations, forecasts, events, rules and alerts, scenarios with jobs and users, grants). The schema was reviewed against plans 05–14 first (D-028).
- `src/soca_fm/store/`: `db` (pool, COPY, frames), `jobs` (the queue), `queries/`, `grants`, `admin` (passwords, container, roles and databases, check).
- `deploy/compose.dev.yml` and `deploy/compose.sentinel.yml`.
- The scheduler asks the database once a minute (`supervisor.check_database`); the `backup` job dumps it every night and sends one dump a week to atena.
- CI: a fourth job, `database`, with PostgreSQL as a service container. Extra `db` in `pyproject.toml`.
- Tests: `tests/test_schema.py`, `tests/test_store.py`, two more in `tests/test_jobs.py`.

### On sentinel, 05:40 to 06:20

- Image `timescale/timescaledb-ha:pg17` pulled (PostgreSQL 17.12, TimescaleDB 2.32.3, PostGIS 3.7.0). Over ssh this needed a Docker configuration folder of its own, `soca-fm-scratch\docker-anon` (DEPLOYMENT.md §3.8).
- Trial of the data folder on E: against a Docker volume, in throw-away containers: 21 against 1,626 transactions per second (D-027). The trial containers, their volume and the folder `E:\soca-fm-db-trial` were removed.
- Packages added to the live environment: `psycopg`, `psycopg-binary`, `psycopg-pool`, `alembic`, `sqlalchemy`, `mako`. Nothing that was installed changed version.
- `configs\secrets.env`: seven lines added (`SOCA_FM_DB_ADMIN_PASSWORD`, the three database addresses, `SOCA_FM_TEST_DATABASE_URL`, `SOCA_FM_DB_PROFILE`, `SOCA_FM_PG_DUMP`). The passwords were made up on the machine and never shown.
- Container `soca-fm-twin-db-1` started: port 5432 on 127.0.0.1 only, volume `soca-fm-twin_pgdata`. Roles `twin_owner`, `twin_app`, `twin_ro`; databases `twin` (schema at revision 0007, empty) and `twin_test`.
- From a separate worktree (`D:\Users\Klemen\soca-fm-plan04`): the 19 database tests passed; the scheduler's check reported the stopped container after three checks; the container was stopped, started and restarted (down for under a minute in all).
- Restore rehearsed: 2 million made-up rows dumped in 5.4 s, restored into a new database in 7.9 s, identical; the rows and the rehearsal database were removed again.
- First dump: `E:\Backup\soca-fm\db\twin-2026-12-20.dump`.

### Deployed, 06:12 to 06:20

- `git pull` on sentinel (the supervisor reloaded itself at 06:12; no poller was restarted), then on atena. `jobs status` on both: every job ok, no open problem. The trial worktree on sentinel was removed.
- `jobs restart backup` on sentinel, to see the new parts work under the scheduler: the dump was written (`twin-2026-12-20.dump`) and this week's copy sent to atena (`~/soca-fm-backup/db/twin-2026-W51.dump`). The daily backup therefore now runs at about 06:17 instead of 21:46.

### Left open

- **After a reboot the database stays down until Docker Desktop is started in the owner's session** (D-027). The reboot test of the phase 1 gate will show it.
- Whether the antivirus scans Docker's disk image was not checked.

## 2026-12-20: Plan 03 step 6 finished (in effect since 06:36, when the dashboard was restarted)

- Until then visitors without the operators' token could read log lines, process numbers and error texts in the download plan of `/api/status` and `/api/progress`, and everything in `/api/jobs` and `/api/alerts`. Now: the plan without those, the number and worst level of alerts, and only whether the scheduler is alive (atena's watchdog needs that).
- HTTP redirects to HTTPS, except for certificate challenges and the machine itself; `Strict-Transport-Security`, `Referrer-Policy`.
- `/api/rescan` only by POST; `/ops-login?token=` leaves the operators' cookie (opening the first page with `?token=` never did); the CSV export stops at 200,000 rows.
- On sentinel, in effect at once: the owner's VPN range added to `SOCA_FM_OPS_NETWORKS`. Checked: the job log answers 200 from the VPN and 403 from atena.

## 2026-12-19 and 20: Phase 0 (plans 01, 02, 03)

Live collection ran throughout. No machine was rebooted.

### In the repository

| Commit | What |
|---|---|
| `71a34b1` | Daily `backup` job (mirror, weekly copy, off-site copy); hourly clock check in the supervisor |
| `96be762` | `series.jsonl` written only when changed, through a temporary file, under a lock; sensor index without a file check per series and with linear merges; chart store rebuilt when a fifth of a source changed or daily; reads skip row groups outside the period; nanosecond times no longer fail a build; inventory reads Parquet footers |
| `8ce62e6` | Web server: kept connections (HTTP/1.1), compression, "not modified" answers, errors answered with a reference only, operator-only parts behind `SOCA_FM_OPS_TOKEN` / `SOCA_FM_OPS_NETWORKS`, machine status renewed in the background, Leaflet and uPlot served from the site, size limit for the tile cache |
| `6c93900` | `soca_fm/config.py` as the one place for settings; no address, login or personal path as a default in the code; `configs/secrets.env.example`; CI (Linux and Windows: ruff, mypy, tests, secret scan); `tests/test_repo_rules.py`; `README.md`; `CONTRIBUTING.md`; the command help no longer fails on a legacy Windows console |
| `9ccaaec` | atena's `start.sh` and `setup.sh`: Python 3.12 through `uv`, beside the system's 3.8 |
| `6c6b145` | `DEPLOYMENT.md`: backup and restore, atena's Python, the settings table |
| `99a08b4` | Sensor index and warnings kept ready by a background thread |
| `b0ee486` | Sensor index rebuilt every five minutes at most |
| `e91bb21` | `CURRENT_ARCHITECTURE.md` (without the risk list of section 9), `PLAN.md`, `plan/00` to `plan/19` |

Branches: the work is on `phase-0`; `worktree-slovenia-ts-downloaders` (the deployed branch) was
fast-forwarded to it after each tested step. `main` was not touched.

On 2026-12-20 the GitHub repository was made private and, a few hours later, public again: neither machine could pull from a private repository (see "Left open").

### On sentinel

In order:

1. Created `E:\Backup\soca-fm` and `E:\Backup\soca-fm\secrets`; the `secrets` folder is readable only by the account, SYSTEM and administrators.
2. Added `SOCA_FM_BACKUP_DIR` to `configs\secrets.env`.
3. Tried the backup from a separate worktree as a dry run (no files copied).
4. `git pull` at `71a34b1`; the supervisor reloaded itself and started the first backup at 21:10.
   - Mirror: 23,246 files, 85.3 GB, none skipped, 32 minutes.
   - Weekly copy `2026-W51`: 7,594 files, 908 MB.
   - Off-site copy to atena: 7,591 files, 908 MB. Run ended 21:46 with exit 0.
5. Checked the mirror: SHA-256 of every file in `raw\sos112`, `raw\radioaktivnost`, `raw\goriva` and `provenance\nap` equals the original (two files had changed after the backup began). Restore rehearsal: `raw\sos112` copied from the mirror to a scratch folder, 23 tables and 5.8 million rows read back; scratch copy removed.
6. Profiled the old and the new index code against the live data (read-only), and ran the new web server once on port 8099 on localhost for timing; that process was stopped afterwards.
7. Added `SOCA_FM_ATENA_HOST` and `SOCA_FM_SITE_URL` to `configs\secrets.env`, with the values that were defaults in the code until then.
8. `git pull` at `6c6b145` (supervisor reloaded at 21:47), then `99a08b4` and `b0ee486`. The job `dashboard` was restarted three times (21:48, 21:51, 21:55) with `jobs restart dashboard`. No other job was restarted.
9. `git pull` at `e91bb21` (documents only).
10. Removed the trial worktree `soca-fm-phase0` and the temporary files in the scratch folder.

Measured on the live site, from localhost:

| Request | Before | After |
|---|---|---|
| `/api/sensors/sites` | about 20 s after every change of the data | 0.1 to 1.3 s |
| `/api/sensors/warnings` | 7 to 8 s when stale | 0.05 to 0.14 s |
| `/api/status` | 1.0 s | 0.06 to 0.10 s |

Clock: the supervisor measured an offset of 0.2 s.

### On atena

In order (times in UTC):

1. Installed `uv` in the user's home (`~/.local/bin/uv`); no root.
2. Built `~/soca-fm/.venv312` with Python 3.12 and the collector's packages. In a separate worktree the tests passed there (212 passed, 18 skipped), and the new code was also imported under the old Python 3.8.
3. Added `SOCA_FM_SITE_URL` to `configs/secrets.env`.
4. `git pull` to `b0ee486` and `bash scripts/atena/setup.sh` (crontab lines unchanged; the line of the other project untouched). The supervisor reloaded itself at 20:58.
5. Stopped the old supervisor (Python 3.8); its pollers went on. Cron started the new one under Python 3.12 at 21:00.
6. `jobs restart nap` at 21:03 and `jobs restart traffic_nap` at 21:04, each right after its poll; both polled successfully afterwards. sentinel was collecting normally at the time.
7. `git pull` at `e91bb21`; removed the trial worktree.
8. `~/soca-fm-backup/` now holds sentinel's off-site copy.

### 2026-12-20, early morning

- 04:28: the three downloads still running outside the scheduler on sentinel (the ARSO weather chain, the Copernicus flood chain, the ARSO station-positions job) were stopped with their children, with the owner's yes. At 04:29 the scheduler started the same commands itself. `jobs status` shows no `by hand` line.
- Seen through this: `copernicus_cds --product efas_historical` fails at once for every year ("cost limits exceeded, request too large"). The old chain had reported exit 0 for it. Not fixed.
- The reboot test of sentinel was moved from the phase 0 gate to the phase 1 gate (owner's decision). Phase 0 is closed with that exception.

### 2026-12-20, 04:50 to 05:15

- Docker Desktop started on sentinel (for the database of plan 04), in the logged-in session through a one-off scheduled task, which was removed again. Eleven containers of other projects started with it and opened ports to the network (MySQL, two PostgreSQL, pgAdmin, four web services); all eleven were stopped with the owner's yes, their ports are closed. Six of them have the restart setting "always" and will start again with Docker: `sensearth-frontend`, `middleware-api`, `pgadmin`, `watchdog-api`, `sensearth-db`, `watchdog-db`.
- CI shown to fail: a throw-away branch with a test broken on purpose failed on Linux and Windows; branch deleted.
- `bcd1824`: connections dropped by visitors leave no traceback in the site's log (in effect after the next restart of `dashboard`); `requires-python = ">=3.12"`; `.pre-commit-config.yaml`.
- **`main` is the trunk.** Fast-forwarded to the deployed commit; atena, then sentinel switched to it (`git switch main`, no file changed, no job restarted). The old branches stay on GitHub for a week.
- sentinel's pollers restarted one at a time through the scheduler, each right after its poll: `nap` 05:06, `traffic_nap` 05:08, `arso_live` 05:09. All three polled successfully afterwards. They now run the new `series.jsonl` writer.
- Operators' parts of the site closed: `SOCA_FM_OPS_TOKEN` (generated on sentinel, never shown or sent anywhere) and `SOCA_FM_OPS_NETWORKS` (the machine itself) added to `configs\secrets.env` on sentinel. Checked from outside: job log and rescan answer 403, the status comes without processes, logs, credentials and paths; the public pages work.

### 2026-12-20, 05:30 to 06:00: plan 02 finished

- `main` protected on GitHub: pull requests only, the three CI jobs must pass, administrators included, no force pushes, no deletion. A direct push was tried and refused. From here on every change reaches `main` through a pull request.
- Lint with the plan's full rule set for new files; existing files exempt from the style rules by name. `ruff format --check` for new files in CI.
- sentinel's scripts (`scripts/sentinel/*.ps1`) no longer hold the checkout's path or a login; the rules test now covers all of `scripts/`. The scheduled task on sentinel was not registered again: it is unchanged.
- `jobs.common.setting`: a variable that is set but empty now wins over the secrets file, as in `soca_fm.config`.

### Left open

- **The repository cannot be made private until the machines can log in to GitHub.** sentinel's credential store does not work inside an ssh session and its GitHub CLI token is invalid; atena has no credentials at all. Each needs a read-only deploy key or a token first.
- Reboot test of sentinel; Windows Update and antivirus settings (moved to the phase 1 gate).
- The owner's VPN range is not yet in `SOCA_FM_OPS_NETWORKS`; logins (Keycloak, GitHub, user and password) are for plan 17.
- The old branches `worktree-slovenia-ts-downloaders` and `phase-0` are to be deleted on GitHub after 2026-12-27.
- No daily check that both machines run the same commit.
- The disabled scheduled task `SOCA-FM arso_potresi` is still there.
- `data\private` is not copied to atena; no copy of the data exists outside the building.
