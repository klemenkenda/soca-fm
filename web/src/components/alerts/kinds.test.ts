import i18n from '../../i18n';
import type { Alert } from '../../api/queries';
import { detailOf, glyphOf, measuredIn, textOfAlert, titleOfAlert } from './kinds';

const alert = (more: object) => ({ class: 'values', rule: 'jump_power_source', quantity: null, title: 'x: 4 of 23 series jumped at once', text: 'So many.', ...more }) as Alert;

test('many series of a source that jumped at once are told in the language of the page, any other title as it comes', () => {
  const crowd = alert({ subject: 'source:eles_slovenija', evidence: { together: 4, of: 23 } });
  const sl = i18n.getFixedT('sl');
  expect(titleOfAlert(crowd, sl)).toMatch(/\(ELES\): .*4 od 23$/);
  expect(textOfAlert(crowd, sl)).toMatch(/^Toliko naenkrat/);
  const one = alert({ subject: 'series:5', evidence: { from: 1, to: 9 }, title: 'Load', text: 'From 1 to 9' });
  expect([titleOfAlert(one, sl), textOfAlert(one, sl)]).toEqual(['Load', 'From 1 to 9']);
});

test('a gust is told by its strongest value, in km/h, with the limit of the project', () => {
  const gust = { class: 'hazard', rule: 'gust_area_alarm', quantity: 'wind_speed', unit: 'm/s', state: 'open', opened_at: '2026-12-26T21:30:00Z', last_value: 8, peak_value: 30, threshold: 25, evidence: {} } as unknown as Alert;
  expect(glyphOf(gust)).toBe('wind');
  expect(detailOf(gust, i18n.getFixedT('en'), 'en', Date.parse('2026-12-26T23:00:00Z'))).toMatch(/^gusts up to 108 km\/h, project's own limit 90 km\/h, since /);
  expect(detailOf(gust, i18n.getFixedT('sl'), 'sl', Date.parse('2026-12-26T23:00:00Z'))).toMatch(/^sunki do 108 km\/h, lastna meja projekta 90 km\/h, od /);
  expect(measuredIn({ quantity: 'discharge', unit: 'm3/s' }, 'en')(131)).toBe('131 m³/s');
});

test('a wind that cannot be is told in km/h only: the sentence of the API has bare numbers in m/s', () => {
  const wind = alert({ rule: 'range', subject: 'series:5', quantity: 'wind_speed', unit: 'm/s', last_value: 100, evidence: { valid_min: 0, valid_max: 75 }, text: '100 is outside 0 to 75.' });
  expect(detailOf(wind, i18n.getFixedT('en'), 'en', 0)).toMatch(/360 km\/h.*270 km\/h/);
  expect(textOfAlert(wind, i18n.getFixedT('en'))).toBeNull();
});
