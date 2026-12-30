import { cornersOf } from '../area/data';
import { inOrder, lacking, says, shortOwner, toLookAt, whatOf, type Measurement, type Sensors, type Station } from './data';

const measurement = (series_id: number, state: Measurement['state']) => ({ series_id, state }) as Measurement;
const station = (name: string, state: Station['state'], series: Measurement[] = []) => ({ name, state, series }) as Station;

test('what needs a look comes first, and places of one state by name', () => {
  const list = [station('Mill', 'works'), station('Bridge 10', 'late'), station('Bridge 9', 'late'), station('Hill', 'off'), station('School', 'silent')];
  expect(inOrder(list, 'en').map((s) => s.name)).toEqual(['School', 'Bridge 9', 'Bridge 10', 'Mill', 'Hill']);
});

test('a measurement that rests is not lacking', () => {
  const s = station('Mill', 'partly', [measurement(1, 'works'), measurement(2, 'silent'), measurement(3, 'off'), measurement(4, 'late')]);
  expect(lacking(s).map((x) => x.series_id)).toEqual([2, 4]);
});

test('a place is found by a part of its name, without the marks on the letters', () => {
  expect(says('zeleznis pos', ['Železniška postaja', null])).toBe(true);
  expect(says('  ', ['Mill'])).toBe(true);
  expect(says('mill bridge', ['Mill'])).toBe(false);
});

test('what a place measures, also of one that is silent', () => {
  const of = (type: string, quantity: string | null) => whatOf({ type, kind: null, series: [{ quantity, state: 'off' }] } as unknown as Station);
  expect([of('bike_station', 'bikes_available'), of('monitoring_station', 'discharge'), of('monitoring_station', 'pm10'), of('monitoring_station', null)]).toEqual(['bikes', 'gauge', 'air', 'other']);
});

test('the corners of a city in one line: only its own, only what comes, and no price that is none', () => {
  const place = (type: string, municipality_id: number, ...series: object[]) => ({ type, municipality_id, series }) as unknown as Station;
  const bikes = (last_value: number, state = 'works') => ({ quantity: 'bikes_available', last_value, state });
  const diesel = (last_value: number) => ({ quantity: 'fuel_price', variable: 'price_dizel', last_value, state: 'works' });
  const list = [place('bike_station', 1, bikes(4), { quantity: 'docks_free', last_value: 9, state: 'works' }), place('bike_station', 1, bikes(7, 'silent')), place('bike_station', 2, bikes(50)), place('fuel_station', 1, diesel(1.64)), place('fuel_station', 1, diesel(1.86)), place('fuel_station', 1, diesel(0.001))];
  expect(cornersOf(list, 1)).toEqual({ bikes: 4, spaces: null, diesel: [1.64, 1.86] });
});

test('an owner in a few words', () => {
  expect(shortOwner('Agencija za reke (AZR, River Agency)')).toBe('Agencija za reke (AZR)');
  expect(shortOwner('fuel.example (a price portal; from a ministry); history by somebody')).toBe('fuel.example');
  expect(shortOwner('Direction of Roads (DOR); live by a portal')).toBe('Direction of Roads (DOR)');
  expect(shortOwner('(only this)')).toBe('(only this)');
});

test('places where nothing is expected do not need a look', () => {
  const totals = { stations: 9, works: 5, partly: 1, late: 1, silent: 1, off: 1 } as Sensors['totals'];
  expect(toLookAt(totals)).toBe(3);
});
