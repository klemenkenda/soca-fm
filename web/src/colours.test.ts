import { eventColour, quantityColour, quakeClass, quakeColour, shade, temperatureColour } from './colours';

const rgb = (hex: string) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16)) as [number, number, number];

test('below ten degrees no temperature has a warm colour, above twenty every one has', () => {
  for (let t = -30; t < 10; t += 0.5) {
    const [r, g, b] = rgb(temperatureColour(t));
    expect(r).toBeLessThan(Math.max(g, b));
  }
  for (let t = 20; t <= 45; t += 0.5) {
    const [r, g, b] = rgb(temperatureColour(t));
    expect(r).toBeGreaterThan(Math.max(g, b));
  }
  expect(temperatureColour(-99)).toBe(temperatureColour(-20)); // beyond the ends the end's colour
});

test('an earthquake is coloured by its magnitude, not by its kind', () => {
  expect([0.4, 1, 2.9, 3, 4, 6.1].map(quakeClass)).toEqual([0, 1, 2, 3, 4, 4]);
  expect(quakeColour(null)).toBe('var(--quake-1)');
});

test('kinds of events have colours of their own, an unknown one is grey', () => {
  const kinds = ['lightning', 'intervention', 'road_event', 'traffic_accident', 'earthquake', 'official_warning', 'roadworks', 'grid_outage', 'power_cut', 'threshold_exceedance', 'satellite_hotspot', 'satellite_heat_known'];
  expect(new Set(kinds.map(eventColour)).size).toBe(kinds.length);
  expect(eventColour('something_new')).toBe('var(--field-other)');
  expect(shade('red', 5)).toBe('red');
  expect(shade('red', 0)).toContain('28%');
});

test('a quantity has the colour of its field', () => {
  expect(quantityColour('discharge')).toBe(quantityColour('groundwater_level'));
  expect(quantityColour('water_temperature')).toBe('var(--field-water)');
  expect(quantityColour('air_temperature')).toBe('var(--field-weather)');
  expect(quantityColour('pm10')).toBe('var(--field-air)');
  expect(quantityColour('electric_load')).toBe('var(--field-energy)');
  expect(quantityColour('precipitation')).not.toBe(quantityColour('wind_speed'));
  expect(quantityColour(undefined)).toBe('var(--accent)');
});
