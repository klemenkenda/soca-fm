import { expect, test } from 'vitest';

import { missingSpans } from './YearStrip';

const years = (from: number, missing: number[]) => missing.map((m, i) => ({ year: from + i, total: 3, here: 3 - m, missing: m, open: 0, empty: 0 }));

test('the years with missing parts are told as spans', () => {
  expect(missingSpans(years(2010, [0, 1, 2, 0, 3]))).toEqual({ text: '2011–2012, 2014', more: 0 });
  expect(missingSpans(years(2010, [1, 0, 1, 0, 1, 0, 1, 1, 0, 1]))).toEqual({ text: '2010, 2012, 2014', more: 2 });
  expect(missingSpans(years(2010, [0, 0]))).toEqual({ text: '', more: 0 });
});
