import { expect, test } from 'vitest';

import en from '../../i18n/locales/assist/en.json';
import sl from '../../i18n/locales/assist/sl.json';
import type { Assessment } from '../../api/assist';
import { answerOf } from './line';
import { money } from './money';

const keys = (o: object, at = ''): string[] => Object.entries(o).flatMap(([k, v]) => (typeof v === 'object' ? keys(v as object, `${at}${k}.`) : [`${at}${k}`]));
const holes = (o: object): string[] => Object.values(o).flatMap((v) => (typeof v === 'object' ? holes(v as object) : [((v as string).match(/{{\w+}}/g) ?? []).sort().join()]));

test('both languages say the same things, with the same values in them', () => {
  expect(keys(sl)).toEqual(keys(en));
  expect(holes(sl)).toEqual(holes(en));
});

test('the price of one call is not rounded away', () => {
  expect(money(0.5, 'en')).toBe('0.50');
  expect(money(0.0092, 'en')).toBe('0.0092');
  expect(money(0, 'sl')).toBe('0,00');
});

test('the answer of a line of alerts is the newest one that holds its leading alert, and is old when the line has grown', () => {
  const of = (id: number, alert_ids: number[] | null, about = 'alert') => ({ id, about, alert_ids, outdated: false }) as Assessment;
  const all = [of(9, null, 'state'), of(8, [5]), of(7, [1, 2, 3]), of(6, [1])];
  expect(answerOf([1, 2], all)).toMatchObject({ id: 7, outdated: false });
  expect(answerOf([1, 4], all)).toMatchObject({ id: 7, outdated: true });
  expect(answerOf([2], all)?.id).toBe(7);
  expect(answerOf([4, 1], all)).toBeUndefined();
});
