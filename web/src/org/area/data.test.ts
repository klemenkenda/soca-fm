import type { OrgStation } from '../api';
import type { Alert, EventItem } from '../../api/queries';
import type { Official } from '../../components/board/official';
import type { Org } from '../context';
import { gustsOf, nearestFirst, partOf, riversNow } from '../Situation';
import { filedOf, kindOf, valuesOf, type Place, type Water } from './data';
import { besideSaid } from './items';

const NOW = Date.parse('2026-12-30T21:00:00Z');
const one = (series_id: number, quantity: string, last_value: number) => ({ series_id, quantity, last_value, last_ts: '2026-12-30T20:55:00Z', state: 'works', interval_s: 300, unit: null });
const road = (...speeds: number[]) => ({ series: [one(1, 'traffic_flow', 36), one(2, 'traffic_flow', 0), ...speeds.map((v, i) => one(3 + i, 'vehicle_speed', v))] }) as unknown as OrgStation;
const said = (station: OrgStation) => Object.fromEntries(valuesOf(station, NOW, () => false).map((v) => [v.quantity, v.value]));

test('a direction without vehicles has no speed, and does not halve that of the other', () => {
  expect(said(road(60, 0))).toEqual({ traffic_flow: 36, vehicle_speed: 60 });
  expect(said(road(60, 50))).toEqual({ traffic_flow: 36, vehicle_speed: 55 });
  expect(said(road(0, 0))).toEqual({ traffic_flow: 36 });
});

test('a level from a file is a gauge with its value, but is no value of now and no river that is calm', () => {
  const station = { series: [{ ...one(1, 'water_level', 55), state: 'off', live: false }] } as unknown as OrgStation;
  expect(said(station)).toEqual({});
  expect(filedOf(station).map((v) => [v.quantity, v.value, v.ts])).toEqual([['water_level', 55, '2026-12-30T20:55:00Z']]);
  expect(kindOf(station)).toBe('gauge');
  expect(riversNow([gauge(1, 76, { silent: true, file: true })], new Map()).state).toBe('none');
});

const gauge = (id: number, flow: number, more: object = {}) => ({ id, name: `G${id}`, kind: 'gauge', values: [{ quantity: 'discharge', series_id: 10 * id, value: flow, unit: 'm3/s', ts: '' }], silent: false, own: true, above: null, ...more }) as unknown as Place;
const water = (id: number, way: Water['way'], mark: number | null, passed = 0): [number, Water] => [id, { way, passed: mark === null ? null : passed, first: mark === null ? null : { series_id: 10 * id, value: mark } }];

test('water that rises far below its first mark is a calm river; near it, or by the forecast over it, it is news', () => {
  const state = (flow: number, mark: number | null, highest?: number) => riversNow([gauge(1, flow)], new Map([water(1, 'up', mark)]), new Map(highest === undefined ? [] : [[10, highest]])).state;
  expect(state(76, 900)).toBe('calm');
  expect(state(450, 900)).toBe('rising');
  expect(state(76, 900, 899)).toBe('calm');
  expect(state(76, 900, 900)).toBe('coming');
  expect(state(76, null)).toBe('rising'); // without a mark this is all that is known
});

test('of the gauges beside the municipality three have words: high water first, then the most water from above', () => {
  const above = { above: {}, own: false };
  const places = [gauge(1, 500), gauge(2, 5, above), gauge(3, 60, above), gauge(4, 9, above), gauge(5, 7, above), gauge(6, 1, { own: false }), gauge(7, 800, { own: false })];
  expect([...besideSaid(places, new Map([water(6, 'up', 1, 1)]))]).toEqual([6, 3, 4]);
});

test('what comes nearest to its first mark of high water is told first, and what has no mark last', () => {
  const items = [{ series_id: 1, highest: 0.7 }, { series_id: 2, highest: 900 }, { series_id: 3, highest: 32 }, { series_id: 4, highest: 578 }];
  expect(nearestFirst(items, new Map([[1, 20], [3, 80], [4, 930]])).map((s) => s.series_id)).toEqual([4, 3, 1, 2]);
});

test('the board lists the gusts of the municipality before those of its neighbours, and no other alert', () => {
  const square = (x: number) => ({ type: 'Polygon', coordinates: [[[x, 46], [x + 0.2, 46], [x + 0.2, 46.2], [x, 46.2], [x, 46]]] });
  const org = { municipality: { entity_id: 1, name: 'Example', geometry: square(14) }, neighbours: [{ entity_id: 2, name: 'Next', geometry: square(14.2) }] } as unknown as Org;
  const alert = (alert_id: number, quantity: string, lon: number) => ({ alert: { alert_id, class: 'hazard', rule: 'x', subject: 'series:1', quantity, lon, lat: 46.1 } as unknown as Alert });
  const all = [alert(1, 'wind_speed', 14.3), alert(2, 'wind_speed', 14.1), alert(3, 'discharge', 14.1), alert(4, 'wind_speed', 15.5)];
  expect(gustsOf(all, org).map((g) => [g.item.alert_id, g.area.name])).toEqual([[2, 'Example'], [1, 'Next']]);
});

test('the running bands of a portal: here and beside, the warnings of its own region only, and pages of the portal', () => {
  const square = (x: number, d = 0.2) => ({ type: 'Polygon', coordinates: [[[x, 46], [x + d, 46], [x + d, 46.2], [x, 46.2], [x, 46]]] });
  const org = { ids: [1, 2], municipality: { entity_id: 1, name: 'Example', geometry: square(14) }, neighbours: [{ entity_id: 2, name: 'Next', geometry: square(14.2) }] } as unknown as Org;
  const part = partOf(org);
  expect([14.1, 14.3, 15].map((lon) => part.here({ lon, lat: 46.1 }))).toEqual([true, true, false]);
  expect([square(13.9, 0.3), square(14.2, 0.3)].map((geometry) => part.region({ geometry } as unknown as Official))).toEqual([true, false]);
  expect([part.alertPage({ entity_id: 7 } as Alert), part.alertPage({ entity_id: null } as Alert)]).toEqual(['/entities/7', '/alerts']);
  const event = (event_id: number) => ({ event_id, type: 'closure', t_start: '2026-12-30T12:00:00Z' }) as EventItem;
  expect(part.eventPage([event(5)])).toBe('/events/5');
  expect(part.eventPage([event(5), event(6)])).toBe('/events?type=closure&from=2026-12-30&to=2026-12-30&around=1');
});
