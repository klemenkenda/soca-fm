import { expect, test } from 'vitest';

import { KIND_OF, kindOf } from './components/board/marks';
import { groupOfImportant, inWeek, isImportant } from './important';

test('all that the board shows is important, and by the same rule', () => {
  for (const type of Object.keys(KIND_OF)) {
    for (const magnitude of [null, 1.9, 2, 4]) {
      const e = { type, magnitude, severity: null };
      expect(isImportant(e), `${type} ${magnitude}`).toBe(kindOf(e) !== null);
    }
  }
});

test('the week by hour has every earthquake, the board and the rest of the page only those that are felt', () => {
  const weak = { type: 'earthquake', magnitude: 0.6, severity: 0, source: 'seismic', ext_id: 'x', attrs: {} };
  expect([inWeek([weak]).length, isImportant(weak), kindOf(weak)]).toEqual([1, false, null]);
  expect(inWeek([{ ...weak, type: 'congestion', severity: 2 }])).toEqual([]);
});

test('an earthquake that ARSO and EMSC both have counts once, and stays for who sees only EMSC', () => {
  const quake = { type: 'earthquake', magnitude: 1 };
  const arso = { ...quake, source: 'arso_potresi', ext_id: '7', attrs: { same_as: { source: 'seismic', ext_id: 'x' } } };
  const emsc = { ...quake, source: 'seismic', ext_id: 'x', attrs: { primary: false, same_as: { source: 'arso_potresi', ext_id: '7' } } };
  expect(inWeek([emsc, arso])).toEqual([arso]);
  expect(inWeek([emsc])).toEqual([emsc]);
});

test('what is left out, and what is only important when it is large', () => {
  const out = ['intervention', 'intervention_assistance', 'intervention_medical', 'intervention_false_alarm', 'intervention_other', 'roadworks', 'obstacle', 'restriction', 'road_event_other', 'lightning'];
  expect(out.filter((type) => isImportant({ type, severity: 4 }))).toEqual([]);
  expect(isImportant({ type: 'congestion', severity: null })).toBe(false);
  expect(isImportant({ type: 'congestion', severity: 3 })).toBe(true);
  expect(isImportant({ type: 'grid_outage_forced', severity: 2 })).toBe(false);
  expect(isImportant({ type: 'grid_outage_forced', severity: 4 })).toBe(true);
  for (const type of ['power_cut_planned', 'power_cut_unplanned', 'warning_wind', 'weather_condition', 'threshold_exceedance']) expect(isImportant({ type })).toBe(true);
  expect(groupOfImportant('warning_wind')).toBe('official_warning');
});
