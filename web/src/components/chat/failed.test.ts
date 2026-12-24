import en from '../../i18n/locales/chat/en.json';
import sl from '../../i18n/locales/chat/sl.json';
import { failedKey } from './failed';

test('when the provider does not answer, the person is told to try again in a minute', () => {
  expect(failedKey('provider')).toBe('chat.error.provider');
  expect(failedKey('no_provider')).toBe('chat.error.provider');
  expect(en.error.provider).toContain('in a minute');
  expect(sl.error.provider).toContain('čez minuto');
});

test('the other reasons keep their words', () => {
  expect(['withheld', 'timeout', 'day', 'month', 'bad_answer', null].map(failedKey)).toEqual([
    'chat.error.withheld', 'chat.error.timeout', 'chat.error.limit', 'chat.error.limit', 'chat.failed', 'chat.failed',
  ]);
});
