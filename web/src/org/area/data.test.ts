import type { OrgStation } from '../api';
import { valuesOf } from './data';

const NOW = Date.parse('2026-12-30T21:00:00Z');
const one = (series_id: number, quantity: string, last_value: number) => ({ series_id, quantity, last_value, last_ts: '2026-12-30T20:55:00Z', state: 'works', interval_s: 300, unit: null });
const road = (...speeds: number[]) => ({ series: [one(1, 'traffic_flow', 36), one(2, 'traffic_flow', 0), ...speeds.map((v, i) => one(3 + i, 'vehicle_speed', v))] }) as unknown as OrgStation;
const said = (station: OrgStation) => Object.fromEntries(valuesOf(station, NOW, () => false).map((v) => [v.quantity, v.value]));

test('a direction without vehicles has no speed, and does not halve that of the other', () => {
  expect(said(road(60, 0))).toEqual({ traffic_flow: 36, vehicle_speed: 60 });
  expect(said(road(60, 50))).toEqual({ traffic_flow: 36, vehicle_speed: 55 });
  expect(said(road(0, 0))).toEqual({ traffic_flow: 36 });
});
