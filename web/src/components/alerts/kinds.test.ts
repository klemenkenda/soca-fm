import i18n from '../../i18n';
import type { Alert } from '../../api/queries';
import { textOfAlert, titleOfAlert } from './kinds';

const alert = (more: object) => ({ class: 'values', rule: 'jump_power_source', quantity: null, title: 'x: 4 of 23 series jumped at once', text: 'So many.', ...more }) as Alert;

test('many series of a source that jumped at once are told in the language of the page, any other title as it comes', () => {
  const crowd = alert({ subject: 'source:eles_slovenija', evidence: { together: 4, of: 23 } });
  const sl = i18n.getFixedT('sl');
  expect(titleOfAlert(crowd, sl)).toMatch(/\(ELES\): .*4 od 23$/);
  expect(textOfAlert(crowd, sl)).toMatch(/^Toliko naenkrat/);
  const one = alert({ subject: 'series:5', evidence: { from: 1, to: 9 }, title: 'Load', text: 'From 1 to 9' });
  expect([titleOfAlert(one, sl), textOfAlert(one, sl)]).toEqual(['Load', 'From 1 to 9']);
});
