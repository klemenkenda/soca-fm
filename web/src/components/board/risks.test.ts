import type { Alert, ExposureItem } from '../../api/queries';
import type { Official } from './official';
import { mostAtRisk, risksNow, strengths, type RowsOf, type StandingRisk } from './risks';

const rows = (...people: number[]) => people.map((n, i) => ({ municipality_id: i + 1, people: n }) as ExposureItem);
const TABLE: Record<string, ExposureItem[]> = {
  'flood Q10': rows(100, 60, 10),
  'flood Q100': rows(200, 900, 500),
  'flood Q500': rows(2000, 1000, 600),
  'landslide very_high': rows(70, 0, 0),
  'landslide high': rows(400, 0, 0),
  'wildfire high': rows(0, 0, 700),
};
const rowsOf: RowsOf = (risk, degree) => TABLE[`${risk} ${degree}`];
// 1 and 2 are in the west, 3 in the east
const centres = new Map<number, [number, number]>([[1, [14.2, 46]], [2, [14.4, 46]], [3, [16, 46]]]);
const area = (from: number, to: number) => ({ type: 'Polygon', coordinates: [[[from, 45], [to, 45], [to, 47], [from, 47], [from, 45]]] });
const warning = (hazard: string, severity: number, geometry = area(14, 15)) => ({ hazard, severity, geometry }) as unknown as Official;
const gauge = (quantity: string, level: string) => ({ quantity, level, lon: 16, lat: 46 }) as unknown as Alert;
const at = (lon: number) => ({ entity_id: lon > 15 ? 3 : 1 });
const names = (list: StandingRisk[]) => list.map((r) => `${r.risk} ${r.degree} ${r.row.municipality_id}: ${r.row.people}`);
const now = (official: Official[], water: Alert[] = []) => names(risksNow(rowsOf, strengths(centres, official, water, at)));

test('on a quiet day no risk is on the board, though all are in the list', () => {
  expect(now([])).toEqual([]);
  expect(now([warning('avalanche', 2), warning('wind', 3)])).toEqual([]);
  expect(names(mostAtRisk(rowsOf))).toEqual([
    'flood Q100 2: 900', 'landslide high 1: 400', 'wildfire high 3: 700', 'flood Q100 3: 500', 'flood Q100 1: 200',
  ]);
});

test('the stronger the warning, the wider the extent and the more people', () => {
  expect(now([warning('flood', 1)])).toEqual(['flood Q10 1: 100', 'flood Q10 2: 60']);
  expect(now([warning('flood', 2)])).toEqual(['flood Q100 2: 900', 'flood Q100 1: 200']);
  expect(now([warning('flood', 3)])).toEqual(['flood Q500 1: 2000', 'flood Q500 2: 1000']);
  expect(now([warning('rain', 1)])).toEqual(['flood Q10 1: 100', 'landslide very_high 1: 70', 'flood Q10 2: 60']);
  expect(now([warning('fire', 2)])).toEqual([]); // 3, the one with forest, is not in the area
});

test('each municipality has the extent of the strongest warning over it', () => {
  expect(now([warning('flood', 1), warning('rain', 3, area(14.3, 15)), warning('flood', 2, area(15.5, 17))])).toEqual([
    'flood Q500 2: 1000', 'flood Q100 3: 500', 'flood Q10 1: 100',
  ]);
});

test('a high river counts in the municipality of its gauge; groundwater and air do not', () => {
  expect(now([], [gauge('discharge', 'alarm')])).toEqual(['flood Q100 3: 500']);
  expect(now([], [gauge('discharge', 'warning')])).toEqual([]); // ten people: less than the estimate can tell
  expect(now([], [gauge('groundwater_level', 'alarm'), gauge('pm10', 'alarm')])).toEqual([]);
});
