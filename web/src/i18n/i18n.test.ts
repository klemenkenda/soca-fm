// Each test starts with a fresh copy of the module, as a visitor does: no language is loaded yet.
import { vi } from 'vitest';

const words = {
  sl: { hello: 'dober dan', deep: { a: 'prva' } },
  en: { hello: 'good day', deep: { a: 'first' } },
};
const files = { sl: vi.fn(), en: vi.fn() };

async function visit(lang: string) {
  vi.resetModules();
  localStorage.setItem('soca-dt.lang', lang);
  const app = await import('./index');
  Object.assign(app.files, files);
  return app;
}
const slow = (some: object) => new Promise((done) => setTimeout(() => done({ default: some }), 30));

beforeEach(() => {
  files.sl.mockReset().mockResolvedValue({ default: words.sl });
  files.en.mockReset().mockResolvedValue({ default: words.en });
});

test('a visit loads one language, and the other when it is chosen', async () => {
  const { default: i18n, firstLanguage, switchLanguage } = await visit('sl');
  await firstLanguage();
  expect(i18n.t('hello')).toBe('dober dan');
  expect(files.en).not.toHaveBeenCalled();
  await switchLanguage('en');
  expect(i18n.t('hello')).toBe('good day');
  expect(document.documentElement.lang).toBe('en');
  expect(localStorage.getItem('soca-dt.lang')).toBe('en');
});

test('the words of a lazy part stay, whichever comes first', async () => {
  const { default: i18n, firstLanguage, switchLanguage } = await visit('sl');
  await firstLanguage();
  for (const lang of ['sl', 'en']) i18n.addResourceBundle(lang, 'translation', { deep: { b: `b ${lang}` } }, true, false);
  expect([i18n.t('deep.a'), i18n.t('deep.b')]).toEqual(['prva', 'b sl']);
  await switchLanguage('en');
  expect([i18n.t('deep.a'), i18n.t('deep.b')]).toEqual(['first', 'b en']);
});

test('of two quick choices the last one counts', async () => {
  const { default: i18n, firstLanguage, switchLanguage } = await visit('sl');
  await firstLanguage();
  files.en.mockReturnValue(slow(words.en));
  await Promise.all([switchLanguage('en'), switchLanguage('sl')]);
  expect(i18n.language).toBe('sl');
  expect(localStorage.getItem('soca-dt.lang')).toBe('sl');
});

test('a file that does not come leaves the page as it is; at the start the other language helps out', async () => {
  const one = await visit('sl');
  await one.firstLanguage();
  files.en.mockRejectedValue(new Error('offline'));
  await one.switchLanguage('en');
  expect(one.default.t('hello')).toBe('dober dan');
  expect(localStorage.getItem('soca-dt.lang')).toBe('en'); // a reload after an update comes in the chosen language

  const two = await visit('en');
  await two.firstLanguage();
  expect(two.default.t('hello')).toBe('dober dan');
  expect(localStorage.getItem('soca-dt.lang')).toBe('en'); // the choice is kept for the next visit
});
