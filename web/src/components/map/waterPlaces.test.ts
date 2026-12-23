import { expect, test } from 'vitest';

import { howOf, kindsOf, linkOf, markOf, placesOf, sought, type WaterArea } from './waterPlaces';

const area = (more: Partial<WaterArea>): WaterArea => ({
  entity_id: 1, code: '1', name: 'Izmišljeno', users: 100, last_sample: '2026-04-01', counts: [], how: 'source', level: 'settlement', by_source: true,
  lat: 46, lon: 14, place: 'Izmišljeno', municipality: 'Občina', source_url: null, source_day: null, ...more,
}); // prettier-ignore

test('areas at one place share a mark, the largest first; one without a place has none', () => {
  const places = placesOf([area({ entity_id: 1, users: 5 }), area({ entity_id: 2, users: 90 }), area({ entity_id: 3, lat: 45 }), area({ entity_id: 4, lat: null, lon: null, how: null })]);
  expect(places.map((p) => p.areas.map((a) => a.entity_id))).toEqual([[2, 1], [3]]);
});

test('a mark is full only when a source shows the place of all its areas, square only for municipalities', () => {
  const byName = area({ how: 'name', by_source: false });
  expect(markOf([area({})])).toEqual({ square: false, full: true });
  expect(markOf([area({}), byName])).toEqual({ square: false, full: false });
  expect(markOf([area({ how: 'municipality', level: 'municipality', by_source: false })])).toEqual({ square: true, full: false });
  expect(markOf([area({ how: 'municipality', level: 'municipality' }), area({})])).toEqual({ square: false, full: true });
});

test('how a place was found: by its way, else by what the mark shows, also for a way that is new', () => {
  expect(howOf(area({ how: 'middle' }))).toEqual(['middle', 'settlementBySource']);
  expect(howOf(area({ how: 'something-new', level: 'municipality', by_source: false }))).toEqual(['something-new', 'municipalityByName']);
  expect(howOf(area({ how: null, lat: null, lon: null }))).toEqual(['none']);
});

test('the key names only the marks that are on the map', () => {
  expect(kindsOf([area({}), area({}), area({ level: 'municipality', by_source: false }), area({ lat: null, by_source: false })])).toEqual([
    { square: false, full: true },
    { square: true, full: false },
  ]);
});

test('only addresses of the web become links', () => {
  expect(linkOf('https://example.org/a.pdf')).toBe('https://example.org/a.pdf');
  expect(linkOf('javascript:alert(1)')).toBeNull();
  expect(linkOf(null)).toBeNull();
});

test('an area is found without its accents, by its name or its municipality', () => {
  const all = [area({ name: 'Črni Vrh - Smolnik', municipality: 'Dobrova' }), area({ name: 'Brest - 1', municipality: 'Ig' })];
  expect(sought(all, 'crni').length).toBe(1);
  expect(sought(all, 'brest ig').length).toBe(1);
  expect(sought(all, '').length).toBe(2);
});
