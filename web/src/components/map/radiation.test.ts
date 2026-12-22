import { familyOf } from '../catalogue/fields';
import { doseLevel } from './radiation';

test('a station is coloured by its newest reading, and an old reading is none', () => {
  expect(doseLevel({ value: 139, age_s: 600 })).toBe('normal');
  expect(doseLevel({ value: 250, age_s: 600 })).toBe('warning');
  expect(doseLevel({ value: 500, age_s: 600 })).toBe('alarm');
  expect(doseLevel({ value: 900, age_s: 7 * 3600 })).toBe('silent');
  expect(doseLevel({ value: null, age_s: 600 })).toBe('silent');
  expect(doseLevel(undefined)).toBe('silent');
});

test('radioactivity is a field of its own, not air', () => {
  expect(familyOf('environment')).toBe('radiation');
  expect(familyOf('aq')).toBe('air');
});
