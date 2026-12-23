import { expect, test } from 'vitest';

import en from '../../i18n/locales/power/en.json';
import sl from '../../i18n/locales/power/sl.json';

const keys = (o: object, at = ''): string[] => Object.entries(o).flatMap(([k, v]) => (typeof v === 'object' ? keys(v as object, `${at}${k}.`) : [`${at}${k} ${[...String(v).matchAll(/{{(\w+)}}/g)].map((m) => m[1]).sort().join(' ')}`]));

test('both languages say the same things with the same numbers', () => expect(keys(sl)).toEqual(keys(en)));
