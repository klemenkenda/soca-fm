import { inOrder, lacking, toLookAt, type Measurement, type Sensors, type Station } from './data';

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

test('places where nothing is expected do not need a look', () => {
  const totals = { stations: 9, works: 5, partly: 1, late: 1, silent: 1, off: 1 } as Sensors['totals'];
  expect(toLookAt(totals)).toBe(3);
});
