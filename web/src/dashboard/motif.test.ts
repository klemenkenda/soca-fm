import { expect, test } from 'vitest';

import { motifOf } from './motif';

const files = Object.keys(import.meta.glob('./cards/*.webp'));

test('a dashboard without a picture of its own gets that of the field most of its widgets show', () => {
  expect(motifOf(['air_temperature', 'pm10', 'no2'])).toBe('field-air');
  expect(motifOf(['water_temperature', 'air_temperature'])).toBe('field-water'); // of equals the first
  expect(motifOf(['electric_load'], 'environment')).toBe('field-energy'); // what it shows says more than its group
  expect(motifOf(['snow_depth', 'something_new'])).toBe('weather');
  expect(motifOf([], 'safety')).toBe('field-safety');
  expect(motifOf(['something_new'])).toBe('field-system');
});

test('every picture it can name is there, and so is one for each dashboard of ours', () => {
  const quantities = ['dose_rate', 'discharge', 'pm10', 'electric_load', 'traffic_flow', 'emergency_incidents', 'flat_price', 'wind_speed'];
  const motifs = [...quantities.map((q) => motifOf([q])), ...['situation', 'safety', 'environment', 'infrastructure', 'system', 'other'].map((g) => motifOf([], g))];
  const ours = Object.keys(import.meta.glob('../../dashboards/*.json')).map((f) => f.replace(/^.*\/|\.json$/g, ''));
  expect(ours.length).toBeGreaterThan(15);
  for (const name of [...motifs, ...ours, '_board', '_situation']) expect(files, name).toContain(`./cards/${name}.webp`);
});
