import { busy, coloursOf, fieldOf, valueOf } from './fields';

const field = {
  id: 'air_temperature',
  period: 'now',
  unit: 'Cel',
  bounds: [
    [45, 13],
    [47, 17],
  ],
  nx: 2,
  ny: 1,
  min: -4,
  max: 10,
  values: btoa(String.fromCharCode(0, 255)),
  attribution: [],
};

test('a packed grid gives its steps back, and the value of each', () => {
  const p = fieldOf(field, (v) => v.toFixed(1));
  expect([...p.steps]).toEqual([0, 255]);
  expect(p.say(255)).toBe('10.0');
  expect(valueOf(field, 1)).toBe(-4);
});

test('temperature is coloured around 0 °C, the rest from little to much', () => {
  expect(coloursOf(field)).toEqual([3, 4, 5, 6, 7].map((i) => `var(--div-${i})`));
  expect(coloursOf({ ...field, min: 2 })[0]).toBe('var(--div-4)');
  expect(coloursOf({ ...field, id: 'pm10' })[0]).toBe('var(--heat-1)');
  expect(coloursOf({ ...field, id: 'precipitation_climate' })).toHaveLength(6);
});

test('one record cell does not set the scale of the others', () => {
  expect(busy([...Array.from({ length: 99 }, () => 5), 4000])).toBe(5);
  expect(busy([1])).toBe(1);
});
