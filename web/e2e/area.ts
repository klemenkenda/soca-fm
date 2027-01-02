// A made-up municipality with its border and measuring places, to look at its board. Every name and every number is invented.
import { ALERT, officialWarning, org, type Answer } from './api';

type P = [number, number];
const [CX, CY] = [14.7, 45.8];

const at = (x: number, y: number): P => [CX + x, CY + y];
const BORDER: P[] = Array.from({ length: 240 }, (_, i) => {
  const a = (i / 240) * 2 * Math.PI;
  const r = 1 + 0.13 * Math.sin(3 * a + 1) + 0.07 * Math.sin(7 * a) + 0.03 * Math.sin(19 * a);
  return at(0.125 * r * Math.cos(a), 0.08 * r * Math.sin(a));
});
/** The four around it, each a quarter of a ring. */
const BESIDE = ['Hribovje', 'Dolnja vas', 'Zavrh', 'Ravno polje'].map((name, k) => {
  const inner = BORDER.slice(k * 60, k * 60 + 61);
  if (k === 3) inner.push(BORDER[0]!);
  const outer = inner.map(([x, y]): P => at((x - CX) * 2.1, (y - CY) * 2.1)).reverse();
  return { entity_id: 800 + k, name, border: { type: 'Polygon', coordinates: [[...inner, ...outer, inner[0]!]] } };
});
const outline = { type: 'Polygon', coordinates: [[...BORDER, BORDER[0]!]] };

/** The portal of `org` with that municipality in place of the square. `calm`: nothing goes on, as on most days. */
export function area(table: Record<string, Answer>, calm = false): Record<string, Answer> {
  org(table);
  const now = Date.now();
  const iso = (hours: number) => new Date(now + hours * 3600_000).toISOString();
  const about = table['GET /api/v1/org/example']!.body as { municipality: { entity_id: number }; border: object; bbox: number[]; bbox_around: number[]; neighbours: object[] };
  const own = about.municipality.entity_id;
  about.border = outline;
  const [lons, lats] = [BORDER.map((p) => p[0]), BORDER.map((p) => p[1])];
  about.bbox = [Math.min(...lons), Math.min(...lats), Math.max(...lons), Math.max(...lats)];
  about.neighbours = BESIDE;
  const around = BESIDE.flatMap((n) => n.border.coordinates[0]!);
  about.bbox_around = [Math.min(...around.map((p) => p[0])), Math.min(...around.map((p) => p[1])), Math.max(...around.map((p) => p[0])), Math.max(...around.map((p) => p[1]))];
  let id = 1000;
  const series = (quantity: string, last_value: number, unit: string, more: object = {}) => ({
    series_id: id++, source: 'example', quantity, quantity_name: null, variable: null, name: null, unit, state: 'works', reason: null, last_ts: iso(-0.3), last_value, flag: null,
    interval_s: 1800, late_after_s: 7200, silent_after_s: 23400, silent_since: null, share_30d: 0.98, alerts: [], ...more,
  }); // prettier-ignore
  const station = (name: string, x: number, y: number, kind: string | null, list: object[], more: object = {}) => ({
    entity_id: id++, name, type: 'monitoring_station', kind, lon: CX + x, lat: CY + y, municipality_id: own, state: 'works', last_ts: iso(-0.3), silent_since: null,
    sources: [{ name: 'example', title: 'Example feed', publisher: 'Example owner', restricted: false }], series: list, ...more,
  }); // prettier-ignore
  const flows: [string, number, number, number, number, number][] = [
    ['Izmišljeno', -0.07, -0.038, 5.9, 122, 140], ['Zgornji Mlin', -0.062, 0.031, 4.4, 88, 150], ['Spodnji Mlin', 0.056, -0.004, 11.6, 108, 320],
  ]; // prettier-ignore
  const gauges = flows.map(([name, x, y, q, h]) => station(name, x, y, 'hydro', [series('discharge', q, 'm3/s'), series('water_level', h, 'cm'), series('water_temperature', 4.7, 'Cel')]));
  const quiet = { state: 'silent', silent_since: iso(-60), last_ts: iso(-60) };
  const stations = [
    ...gauges,
    station('Zelenka, local sensors', -0.064, -0.034, 'hydro', [series('water_temperature', 4.9, 'Cel'), series('water_oxygen', 12.1, 'mg/L'), series('water_ph', 8.1, '1')]),
    station('Old weir', 0.03, -0.045, 'hydro', [series('water_level', 47, 'cm', { state: 'off', reason: 'archive', live: false })], { state: 'off', river: 'Brook' }),
    station('Example, bus station', 0.002, 0.003, 'air_quality', [series('pm10', 24, 'ug/m3'), series('noise_level', 57, 'dB{A}')]),
    station('Podgozd', 0.088, 0.004, 'air_quality', [series('pm10', 17, 'ug/m3')]),
    station('Travnik', -0.02, -0.053, 'meteo', [series('air_temperature', -1.4, 'Cel'), series('wind_speed', 2.6, 'm/s')]),
    station('Javorje', -0.032, 0.066, 'meteo', [series('air_temperature', 0.8, 'Cel')]),
    station('Road into Example', 0.024, 0.006, null, [series('traffic_flow', 410, '{vehicles}/h'), series('vehicle_speed', 62, 'km/h')]),
    station('Well at Podgozd', 0.075, 0.018, 'groundwater', [series('groundwater_level_rel_surface', 712, 'cm')]),
    station('Kamenica', 0.083, 0.046, 'meteo', [series('air_temperature', 3, 'Cel', quiet)], quiet),
    station('Dolnja vas', -0.19, 0.03, 'hydro', [series('discharge', 1.8, 'm3/s'), series('water_level', 61, 'cm')], { municipality_id: 801 }),
    station('Ravno polje', 0.19, -0.05, 'meteo', [series('air_temperature', 1.2, 'Cel')], { municipality_id: 803 }),
    ...[0, 1, 2, 3].map((i) => station(`Bicycles ${i + 1}`, -0.012 + i * 0.009, -0.004 - i * 0.003, null, [series('bikes_available', 4 + i, '{count}')], { type: 'bike_station' })),
    station('Garage', 0.01, -0.01, null, [series('vacant_spaces', 140, '{count}')], { type: 'car_park' }),
    station('Pumps', -0.02, 0.012, null, [series('fuel_price', 1.678, 'EUR/L', { variable: 'price_dizel' })], { type: 'fuel_station' }),
  ];
  // as in life: the neighbours have many places, and some stand close around the gauges
  for (let i = 0; i < 90; i++) {
    const [a, r] = [i * 2.4, 1.15 + (i % 9) * 0.09];
    const [x, y] = i % 3 === 0 ? [-0.065 + 0.018 * Math.cos(a), 0.031 + 0.012 * Math.sin(a)] : [0.125 * r * Math.cos(a), 0.08 * r * Math.sin(a)];
    const what = i % 3 === 0 ? series('bikes_available', 3, '{count}') : i % 3 === 1 ? series('pm10', 20, 'ug/m3') : series('traffic_flow', 300, '{vehicles}/h');
    stations.push(station(`Many ${i}`, x, y, null, [what], { municipality_id: i % 3 === 0 ? own : 801 }));
  }
  // a city: dozens of counters, and more gauges around it than there is room for words
  for (let i = 0; i < 40; i++) stations.push(station(`Counter ${i}`, -0.05 + (i % 8) * 0.012, -0.03 + Math.floor(i / 8) * 0.012, null, [series('traffic_flow', i * 30, '{vehicles}/h'), series('vehicle_speed', i === 0 ? 0 : 50, 'km/h')]));
  for (let i = 0; i < 14; i++) stations.push(station(`Beside ${i}`, 0.17 * Math.cos(i), 0.11 * Math.sin(i), 'hydro', [series('discharge', 1 + i, 'm3/s'), series('water_level', 50 + i, 'cm')], { municipality_id: 803 }));
  (table['GET /api/v1/org/example/sensors']!.body as { stations: object[] }).stations = stations;
  // the forecast and the marks of high water
  const list = gauges.map((g, i) => ({ s: g.series[0] as { series_id: number; last_value: number }, h: g.series[1] as { series_id: number; last_value: number }, name: g.name, mark: flows[i]![5], top: [96, 61, 188][i]! }));
  table['GET /api/v1/forecasts/rivers/series'] = {
    body: { group: 'rivers', model: 'x', issue_time: iso(-2), attribution: [], items: list.map(({ s, name, top }) => ({ series_id: s.series_id, place: name, quantity: 'discharge', name: 'River discharge', unit: 'm3/s', measured_at: iso(-0.3), measured: s.last_value, in_6h: 8, in_24h: 40, highest: top, highest_at: iso(44), last: top, last_at: iso(70), lon: CX, lat: CY, accuracy: null })) },
  }; // prettier-ignore
  (table['GET /api/v1/forecasts/rivers/series']!.body as { items: object[] }).items.push({ series_id: id++, place: 'Dolnja vas', quantity: 'discharge', name: 'River discharge', unit: 'm3/s', measured_at: iso(-0.3), measured: 1.8, in_6h: 2, in_24h: 9, highest: 22, highest_at: iso(40), last: 20, last_at: iso(70), lon: CX - 0.19, lat: CY + 0.03, accuracy: null });
  // a brook that hardly changes, and has no mark: there is no room for it among the three
  (table['GET /api/v1/forecasts/rivers/series']!.body as { items: object[] }).items.unshift({ series_id: id++, place: 'A brook', quantity: 'discharge', name: 'River discharge', unit: 'm3/s', measured_at: iso(-0.3), measured: 0.7, in_6h: 0.7, in_24h: 0.7, highest: 0.7, highest_at: iso(1), last: 0.7, last_at: iso(70), lon: CX, lat: CY, accuracy: null });
  const above = (name: string, x: number, y: number, to: { entity_id: number; name: string }, median: number, q: number) => {
    const gauge = { entity_id: id++, name, newest: [{ quantity: 'discharge', series_id: id++, value: q, unit: 'm3/s', ts: iso(-0.5) }, { quantity: 'water_level', series_id: id++, value: 90, unit: 'cm', ts: iso(-0.5) }] };
    table[`GET /api/v1/entities/${gauge.entity_id}`] = { body: { entity_id: gauge.entity_id, type: 'monitoring_station', name, lon: CX + x, lat: CY + y, geom_quality: 'exact', attributes: {}, series: [], attribution: [] } };
    return { from_gauge: gauge, to_gauge: { entity_id: to.entity_id, name: to.name, newest: [] }, waves: 20, lower_first: 1, hours: { median, low: 2, high: 5 }, below_hours: null, spans: [] };
  };
  table['GET /api/v1/rivers/travel-times'] = { body: { step_minutes: 30, reckoned_at: iso(-20), attribution: [], items: [above('Hribi', -0.6, 0.09, gauges[1]!, 3.2, 2.1), above('Dolina', -0.18, -0.09, gauges[0]!, 2.4, 3.3)] } };
  const waters: object[] = [];
  for (const { s, h, mark } of list) {
    const marks = [1, 1.6, 2.4].map((k, i) => ({ rule: `high_water_${i + 1}`, class: 'hazard', level: i === 2 ? 'alarm' : 'warning', alerts: true, value: mark * k, unit: 'm3/s', label: `mark ${i + 1}`, compared: 'a reading', basis: 'made up', basis_url: null }));
    table[`GET /api/v1/series/${s.series_id}/rules`] = { body: { series_id: s.series_id, items: marks } };
    waters.push({ series_id: s.series_id, marks: marks.map((m) => m.value), ts: null, value: null, before_ts: null, before_value: null });
    waters.push({ series_id: h.series_id, marks: [], ts: iso(0), value: h.last_value, before_ts: iso(-2), before_value: h.last_value - (mark === 140 && !calm ? 6 : 0) });
  }
  table['GET /api/v1/rivers/now'] = { body: { items: waters, attribution: [] } };
  // what happens: a fire, a cut, and in the week before an accident and two weak earthquakes
  const event = (type: string, hours: number, to: number | null, x: number, y: number, more: object = {}) => ({
    event_id: id++, type, source: 'example', ext_id: String(id), t_start: iso(hours), t_end: to === null ? null : iso(to), lon: CX + x, lat: CY + y, geom_quality: 'exact', entity_id: own,
    severity: 1, magnitude: null, attrs: {}, first_seen: iso(hours), last_seen: iso(-0.1), ...more,
  }); // prettier-ignore
  const events = calm
    ? [event('intervention_transport', -70, -69, 0.04, 0.02)]
    : [event('intervention_fire', -0.6, null, 0.035, 0.03), event('power_cut_unplanned', -1.5, 2, -0.045, 0.015), event('intervention_transport', -30, -29, 0.02, -0.03), event('intervention_transport', -80, -79, -0.05, 0.05), event('earthquake', -52, null, -0.03, -0.02, { magnitude: 1.4 })];
  // two next to each other just now, and more of them this morning
  if (!calm) for (let i = 0; i < 9; i++) events.push(event('intervention_transport', i < 3 ? -2 - i : -8 - i, i < 3 ? -1.5 - i : -7.5 - i, 0.01 + (i % 3) * 0.006, 0.02 - i * 0.004));
  table['GET /api/v1/events'] = {
    body: (_: unknown, url: URL) => {
      const [types, start, phase] = [url.searchParams.getAll('type'), url.searchParams.get('start'), url.searchParams.get('phase')];
      const items = events.filter((e) => types.some((x) => e.type.startsWith(x)) && (!start || e.t_start >= start) && (phase === null || (phase === 'now' ? e.t_end === null || e.t_end > iso(0) : phase === 'over' && e.t_end !== null && e.t_end <= iso(0))));
      return { items, next: null, attribution: [] };
    },
  };
  // a gust above the limit at the weather station, which stands on the map already; the wind is calmer now
  const windy = stations.find((s) => s.name === 'Travnik')!;
  const gust = { ...ALERT, alert_id: 77, subject: 'series:77', level: 'warning', rule: 'gust_area_warning', quantity: 'wind_speed', unit: 'm/s', entity_id: windy.entity_id, place: windy.name, lon: windy.lon, lat: windy.lat, title: "Travnik: Wind gust above the project's own limit for a strong gust in this area", last_value: 11, peak_value: 25.5, threshold: 70 / 3.6, opened_at: iso(-1.2) };
  table['GET /api/v1/alerts'] = { body: { items: calm ? [] : [gust], next: null, attribution: [] } };
  if (!calm) table['official warnings'] = { body: { type: 'FeatureCollection', attribution: [], features: [officialWarning(91, 'warning_wind', 2, 20, 44)] } };
  return table;
}
