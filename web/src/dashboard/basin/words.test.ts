import { expect, test } from 'vitest';

import en from '../../i18n/locales/basin/en.json';
import sl from '../../i18n/locales/basin/sl.json';

const keys = (o: object, at = ''): string[] => Object.entries(o).flatMap(([k, v]) => (typeof v === 'object' ? keys(v as object, `${at}${k}.`) : [`${at}${k} ${[...String(v).matchAll(/{{(\w+)}}/g)].map((m) => m[1]).sort().join(' ')}`]));

// Slovenian has more forms for a number of days
const once = (o: object) => [...new Set(keys(o).map((k) => k.replace(/_(one|two|few|other) /, ' ')))];
test('both languages say the same things with the same numbers', () => expect(once(sl)).toEqual(once(en)));
