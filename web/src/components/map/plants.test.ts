import { readFileSync } from 'node:fs';

import { expect, test } from 'vitest';

import en from '../../i18n/locales/en.json';
import sl from '../../i18n/locales/sl.json';
import { GLYPHS } from './glyphs';
import { PLANT_GLYPHS, PLANT_KINDS } from './plants';

test('every kind of plant has a symbol of its own, also among the other types', () => {
  const others = Object.entries(GLYPHS).flatMap(([type, g]) => (type === 'power_plant' ? [] : [g.d]));
  const all = [...PLANT_KINDS.map((k) => PLANT_GLYPHS[k].d), ...others];
  expect(new Set(all).size).toBe(all.length);
});

test('every kind of plant has a word in both languages and a colour in both themes', () => {
  for (const words of [en.plantKind, en.plantKinds, sl.plantKind, sl.plantKinds]) expect(Object.keys(words)).toEqual(PLANT_KINDS);
  const tokens = readFileSync('src/tokens.css', 'utf8');
  for (const k of PLANT_KINDS) expect(tokens.split(`--plant-${k}:`)).toHaveLength(3);
});
