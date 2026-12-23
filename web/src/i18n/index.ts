// Slovenian first, English beside it. Every text a person reads is in locales/*.json. A visitor loads the texts of
// the language in use only; the other one comes when it is chosen.
import i18n from 'i18next';
import { initReactI18next } from 'react-i18next';

import { setApiLanguage } from '../api/client';

export const LANGUAGES = ['sl', 'en'] as const;
export type Language = (typeof LANGUAGES)[number];
/** How each language calls itself; not translated. */
export const LANGUAGE_NAMES: Record<Language, string> = { sl: 'Slovensko', en: 'English' };

type Words = Record<string, unknown>;
/** Where the texts come from; a test puts its own here. */
export const files: Record<Language, () => Promise<{ default: Words }>> = {
  sl: () => import('./locales/sl.json'),
  en: () => import('./locales/en.json'),
};
const KEY = 'soca-dt.lang';

function stored(): Language {
  try {
    const value = window.localStorage.getItem(KEY);
    if (value === 'sl' || value === 'en') return value;
  } catch {
    // no storage (a private window): the browser's language
  }
  return navigator.language?.toLowerCase().startsWith('en') ? 'en' : 'sl';
}

function apply(lang: string): void {
  document.documentElement.lang = lang;
  setApiLanguage(lang);
}

function keep(lang: string): void {
  try {
    window.localStorage.setItem(KEY, lang);
  } catch {
    // not kept; the choice lasts for this visit
  }
}

void i18n.use(initReactI18next).init({
  resources: {},
  lng: stored(),
  fallbackLng: false, // the other language may not be there; that both have every text is tested
  interpolation: { escapeValue: false }, // React writes every string as text
});
apply(i18n.language);

i18n.on('languageChanged', (lang) => {
  apply(lang);
  keep(lang);
});

const there = new Set<Language>();

/** The texts of a language, beside what a lazy part of the application has already added to it. */
export function addWords(lang: Language, words: Words): void {
  i18n.addResourceBundle(lang, 'translation', words, true, true);
  there.add(lang);
}

async function load(lang: Language): Promise<void> {
  if (!there.has(lang)) addWords(lang, (await files[lang]()).default);
}

/** Before the first picture: the texts of the visitor's language or, if that file does not come, of the other one. */
export async function firstLanguage(): Promise<void> {
  const lang = i18n.language as Language;
  try {
    await load(lang);
  } catch {
    const other = lang === 'sl' ? 'en' : 'sl';
    await load(other);
    await i18n.changeLanguage(other);
    keep(lang); // the visitor's choice stays for the next visit
  }
}

let wanted: Language | undefined;

/** The page stays as it is until the texts are there. Of several choices the last one counts. */
export async function switchLanguage(lang: Language): Promise<void> {
  wanted = lang;
  // kept before the file is asked for, and whatever comes of it: after an update of the site the file is gone, and
  // the page loads again (reload.ts), then in this language
  keep(lang);
  try {
    await load(lang);
  } catch {
    return; // no connection: the page stays in the language it is in
  }
  if (wanted === lang) await i18n.changeLanguage(lang);
}

export default i18n;
