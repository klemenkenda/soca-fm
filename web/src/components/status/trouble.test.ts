import type { Status } from '../../api/queries';
import { troubleOf } from './trouble';

const of = (components: string[], forecasts: string[] = [], feeds: string[] = []) =>
  troubleOf(
    Object.fromEntries(
      Object.entries({ components, forecasts, feeds }).map(([k, states]) => [k, states.map((state) => ({ state }))]),
    ) as unknown as Status,
  );

test('components, forecasts and live sources that are in trouble are counted, those at rest are not', () => {
  expect(of(['ok', 'off', 'unknown'], ['ok'], ['off'])).toEqual({ count: 0, state: 'ok' });
  expect(of(['warning', 'ok'], ['warning'], ['ok'])).toEqual({ count: 2, state: 'warning' });
  expect(of(['warning'], [], ['critical'])).toEqual({ count: 2, state: 'critical' });
});
