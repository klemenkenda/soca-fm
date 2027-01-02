import type { Alert } from '../../api/queries';
import { onlyWorst, standsFor } from './worst';

const alert = (alert_id: number, subject: string, level: string, more: object = {}) =>
  ({ alert_id, subject, level, class: 'hazard', rule: 'x', quantity: 'wind_speed', opened_at: '2027-01-02T00:00:00Z', threshold: 20, ...more }) as Alert;
const ids = (list: Alert[]) => list.map((a) => a.alert_id);

test('of the open alerts at one series only the most serious is shown, whatever their order; it stands for the others', () => {
  const [alarm, warning, other] = [alert(3718, 'series:1', 'alarm', { threshold: 25 }), alert(3711, 'series:1', 'warning', { opened_at: '2027-01-01T23:30:00Z' }), alert(5, 'series:2', 'warning')];
  expect(ids(onlyWorst([alarm, warning, other]))).toEqual([3718, 5]);
  const [kept, alone] = onlyWorst([warning, alarm, other]);
  expect([standsFor(kept!, 3718), standsFor(kept!, 3711), standsFor(kept!, 5), standsFor(kept!, null), standsFor(alone!, 5)]).toEqual([true, true, false, false, true]);
});

test('a river above its second mark, which is a warning as the first is: the one passed later, or the higher', () => {
  const mark = (id: number, threshold: number, opened_at: string) => alert(id, 'series:9', 'warning', { quantity: 'discharge', threshold, opened_at });
  expect(ids(onlyWorst([mark(1, 100, '2027-01-01T10:00:00Z'), mark(2, 150, '2027-01-01T12:00:00Z')]))).toEqual([2]);
  expect(ids(onlyWorst([mark(2, 150, '2027-01-01T10:00:00Z'), mark(1, 100, '2027-01-01T10:00:00Z')]))).toEqual([2]);
});

test('other kinds, and alerts on the data, are left as they are', () => {
  const list = [alert(1, 'series:1', 'alarm'), alert(2, 'series:1', 'warning', { quantity: 'pm10' }), alert(3, 'series:1', 'warning', { class: 'values' }), alert(4, 'series:1', 'warning', { class: 'values' })];
  expect(onlyWorst(list)).toEqual(list);
});
