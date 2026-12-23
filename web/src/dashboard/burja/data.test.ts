import { chosenOf, gustsOf, months, standing, type Storm } from './data';

const storm = (start: string, hours: number, gust: number): Storm => ({ start, end: start, hours, gust, readings: 9, gust_at: start });
const storms = [storm('2020-01-10T00:00:00Z', 60, 25), storm('2020-11-20T00:00:00Z', 10, 40), storm('2021-01-05T00:00:00Z', 5, 22), storm('2021-02-05T00:00:00Z', 5, 22)];

test('each of the chosen storms has one button', () => {
  expect(chosenOf(storms).map((c) => [c.kind, storms.indexOf(c.storm)])).toEqual([['strongest', 1], ['longest', 0], ['newest', 3]]);
  expect(chosenOf(storms.slice(0, 1))).toHaveLength(1);
  expect(chosenOf([])).toEqual([]);
});

test('a storm is compared with the others only', () => {
  expect(standing(storms[1]!, storms)).toEqual({ weaker: 3, shorter: 2, others: 3 });
  expect(gustsOf(storms)).toEqual({ middle: 23.5, most: 40 });
  expect(gustsOf([])).toBeNull();
});

test('months are counted by the years in which they were measured', () => {
  const all = months(storms, '2020-01-01T00:00:00Z', '2021-06-30T00:00:00Z');
  expect([all[0], all[1], all[10]]).toEqual([1, 0.5, 1]);
  // the station began late in July: that July is not a year of Julys
  expect(months([storm('2020-07-25T00:00:00Z', 5, 22)], '2020-07-22T00:00:00Z', '2020-12-31T00:00:00Z')[6]).toBe(0);
});
